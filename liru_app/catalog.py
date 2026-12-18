"""Dynamic discovery of enrolled courses and their real video resources."""

from __future__ import annotations

import concurrent.futures
import math
import threading
import time
import urllib.parse
from typing import Any, Callable

from .moodle import (
    ApiError,
    AuthError,
    MoodleClient,
    NetworkError,
    is_done,
    m3u8_duration,
    parse_view,
    playlist_variant,
    strip_tags,
)

AUDIO_EXTENSIONS = (
    ".mp3", ".wav", ".wma", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".amr", ".mid",
)


def empty_catalog() -> dict[str, Any]:
    return {
        "schema": 2,
        "updated_at": None,
        "courses": [],
    }


def _course_base(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(raw["id"]),
        "fullname": str(raw.get("fullname") or raw.get("fullnamedisplay") or f"课程 {raw['id']}").strip(),
        "shortname": str(raw.get("shortname") or ""),
        "category": str(raw.get("coursecategory") or "未分类"),
        "summary": strip_tags(str(raw.get("summary") or ""))[:280],
        "visible": bool(raw.get("visible", True)),
        "hidden": bool(raw.get("hidden", False)),
        "moodle_progress": raw.get("progress"),
        "hasprogress": bool(raw.get("hasprogress", False)),
        "startdate": raw.get("startdate"),
        "enddate": raw.get("enddate"),
        "scanned": False,
        "scan_error": None,
        "has_videos": False,
        "video_count": 0,
        "completed_count": 0,
        "duration": 0.0,
        "watched": 0,
        "target_seconds": 0,
        "watched_capped": 0,
        "videos": [],
    }


def recalculate_course(course: dict[str, Any]) -> None:
    videos = course.get("videos") or []
    course["video_count"] = len(videos)
    course["has_videos"] = bool(videos)
    course["completed_count"] = sum(1 for v in videos if v.get("done"))
    course["duration"] = round(sum(float(v.get("duration") or 0.0) for v in videos), 3)
    course["watched"] = sum(int(v.get("watched") or 0) for v in videos)
    course["target_seconds"] = sum(int(v.get("target_seconds") or 0) for v in videos)
    course["watched_capped"] = sum(
        int(v.get("target_seconds") or 0) if v.get("done")
        else min(int(v.get("target_seconds") or 0), int(v.get("watched") or 0))
        for v in videos
    )


def catalog_totals(courses: list[dict[str, Any]]) -> dict[str, Any]:
    video_courses = [c for c in courses if c.get("video_count")]
    total_target = sum(int(c.get("target_seconds") or 0) for c in video_courses)
    watched_capped = sum(int(c.get("watched_capped") or 0) for c in video_courses)
    total_videos = sum(int(c.get("video_count") or 0) for c in video_courses)
    completed = sum(int(c.get("completed_count") or 0) for c in video_courses)
    return {
        "total_courses": len(courses),
        "video_courses": len(video_courses),
        "no_video_courses": len(courses) - len(video_courses),
        "total_videos": total_videos,
        "completed_videos": completed,
        "remaining_videos": total_videos - completed,
        "overall_target": total_target,
        "overall_watched": watched_capped,
        "overall_percent": round(100.0 * watched_capped / total_target, 1) if total_target else 0.0,
    }


class CatalogScanner:
    def __init__(
        self,
        client: MoodleClient,
        *,
        duration_cache: dict[str, float] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
        on_log: Callable[[str, str], None] | None = None,
        workers: int = 9,
    ):
        self.client = client
        self.duration_cache = duration_cache if duration_cache is not None else {}
        self.on_status = on_status
        self.on_log = on_log
        self.workers = max(2, workers)
        self._lock = threading.Lock()

    def _status(self, **patch: Any) -> None:
        if self.on_status:
            self.on_status(patch)

    def _log(self, level: str, message: str) -> None:
        if self.on_log:
            self.on_log(level, message)

    def _duration(self, sources: dict[str, str]) -> float:
        if not sources:
            return 0.0
        url = None
        for key in ("SD", "HD", "OD", "FD", "LD"):
            if sources.get(key):
                url = sources[key]
                break
        if not url:
            url = next(iter(sources.values()))
        for _ in range(2):
            text = self.client.fetch_text(url, timeout=18.0)
            variant = playlist_variant(text, url)
            if variant and variant != url:
                url = variant
                continue
            return m3u8_duration(text)
        return 0.0

    def _scan_module(self, task: tuple[dict[str, Any], dict[str, Any], int]) -> dict[str, Any]:
        course_id, cm, order_hint = task
        cmid = int(cm["id"])
        hint = strip_tags(str(cm.get("name") or ""))
        out: dict[str, Any] = {"course_id": course_id, "cmid": cmid, "video": None, "error": None, "kind": "other"}
        try:
            view = self.client.fetch_view(cmid)
            parsed = parse_view(view, cmid)
            if not parsed.get("has_player") or parsed.get("fsresourceid") is None:
                return out
            title = parsed.get("title") or hint or f"视频 {cmid}"
            lower = title.lower()
            if lower.endswith(AUDIO_EXTENSIONS):
                out["kind"] = "audio"
                return out
            fsrid = int(parsed["fsresourceid"])
            cache_key = str(fsrid)
            with self._lock:
                cached = self.duration_cache.get(cache_key)
            duration: float
            if isinstance(cached, (int, float)) and cached > 0:
                duration = float(cached)
            else:
                duration = self._duration(parsed.get("sources") or {})
                if duration > 0:
                    with self._lock:
                        self.duration_cache[cache_key] = duration
            if duration <= 0:
                out["kind"] = "audio" if lower.endswith(AUDIO_EXTENSIONS) else "unsupported"
                if out["kind"] != "audio":
                    out["error"] = "播放器缺少可识别的视频源或无法读取时长"
                return out
            tracked = bool(parsed.get("tracked"))
            done = is_done(parsed)
            watched = int(parsed.get("watched") or 0)
            progress = float(parsed.get("progress") or 0.0)
            # Full duration target, with +1s rounding margin. Even for a module
            # configured with a lower completion threshold, reaching real 100%
            # is safe and matches the platform's displayed progress.
            target = int(math.ceil(duration)) + 1
            video = {
                "order": int(order_hint),
                "cmid": cmid,
                "fsresourceid": fsrid,
                "title": title,
                "section": cm.get("sectionnumber"),
                "section_title": "",
                "duration": round(duration, 3),
                "target_seconds": target,
                "watched": watched,
                "progress": progress,
                "completion": parsed.get("completion") or "",
                "tracked": tracked,
                "done": bool(done),
            }
            out["video"] = video
            out["kind"] = "video"
            return out
        except AuthError:
            raise
        except Exception as exc:  # one broken resource must not abort the entire scan
            out["error"] = str(exc)[:180]
            return out

    def scan(self) -> dict[str, Any]:
        t0 = time.time()
        self._status(active=True, done=0, total=0, files_done=0, files_total=0,
                     current="", message="正在读取我的课程名单…")
        raw_courses = self.client.get_enrolled_courses()
        courses: list[dict[str, Any]] = []
        for raw in raw_courses:
            try:
                courses.append(_course_base(raw))
            except Exception:
                continue
        total_courses = len(courses)
        self._status(active=True, done=0, total=total_courses, files_done=0, files_total=0,
                     current="", message=f"已读取 {total_courses} 门课程，正在分析章节结构…")
        self._log("info", f"课程名单：共 {total_courses} 门已选课程。")

        by_id = {c["id"]: c for c in courses}
        states: dict[int, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(1, total_courses))) as pool:
            futs = {pool.submit(self.client.get_course_state, c["id"]): c for c in courses}
            for fut in concurrent.futures.as_completed(futs):
                c = futs[fut]
                try:
                    states[c["id"]] = fut.result()
                except AuthError:
                    for other in futs:
                        other.cancel()
                    raise
                except Exception as exc:
                    c["scan_error"] = f"章节结构读取失败：{exc}"[:220]
                    self._log("warn", f"《{c['fullname']}》结构读取失败：{exc}")

        tasks: list[tuple[dict[str, Any], dict[str, Any], int]] = []
        for c in courses:
            state = states.get(c["id"])
            if state is None:
                continue
            sections = {str(s.get("id")): s for s in state.get("section", []) if isinstance(s, dict)}
            section_titles = {
                sid: strip_tags(str(s.get("title") or s.get("rawtitle") or ""))
                for sid, s in sections.items()
            }
            c["_section_titles"] = section_titles
            order = 0
            for cm in state.get("cm", []):
                if not isinstance(cm, dict):
                    continue
                if cm.get("module") != "fsresource" and "fsresource" not in str(cm.get("url") or ""):
                    continue
                if cm.get("uservisible") is False or cm.get("visible") is False:
                    continue
                if not str(cm.get("id") or "").isdigit():
                    continue
                order += 1
                tasks.append((c, cm, order))

        files_total = len(tasks)
        files_done = 0
        pending_per_course: dict[int, int] = {}
        for c in courses:
            if c["id"] in states:
                pending_per_course[c["id"]] = sum(1 for t in tasks if t[0]["id"] == c["id"])
                if pending_per_course[c["id"]] == 0:
                    c["scanned"] = True
                    c["scan_error"] = None if not c.get("scan_error") else c["scan_error"]
                    self._log("info", f"《{c['fullname']}》：未发现视频模块。")
        done_courses = sum(
            1 for c in courses
            if c["id"] in states and pending_per_course.get(c["id"], 0) == 0
        )
        self._status(active=True, done=done_courses, total=total_courses, files_done=0, files_total=files_total,
                     message=f"正在识别视频资源（{files_done}/{files_total}）…")

        errors: list[str] = []
        if tasks:
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.workers) as pool:
                futs = {pool.submit(self._scan_module, task): task for task in tasks}
                for fut in concurrent.futures.as_completed(futs):
                    task_course, task_cm, _hint = futs[fut]
                    c = task_course
                    try:
                        result = fut.result()
                    except AuthError:
                        for other in futs:
                            other.cancel()
                        raise
                    video = result.get("video")
                    if video is not None:
                        video["section_title"] = c.get("_section_titles", {}).get(str(task_cm.get("sectionid")), "")
                        c["videos"].append(video)
                    if result.get("error"):
                        errors.append(f"视频模块 {result['cmid']}：{result['error']}")
                    files_done += 1
                    pending_per_course[c["id"]] = max(0, pending_per_course.get(c["id"], 0) - 1)
                    if pending_per_course[c["id"]] == 0:
                        c["scanned"] = True
                        c["scan_error"] = None if not c.get("scan_error") else c["scan_error"]
                        c["videos"].sort(key=lambda v: v["order"])
                        for i, v in enumerate(c["videos"], 1):
                            v["order"] = i
                        recalculate_course(c)
                        done_courses += 1
                        if c["video_count"]:
                            self._log(
                                "info",
                                f"扫描完成《{c['fullname']}》：{c['video_count']} 个视频，"
                                f"已完成 {c['completed_count']} 个。",
                            )
                        else:
                            self._log("info", f"扫描完成《{c['fullname']}》：没有视频资源。")
                    if files_done % 8 == 0 or files_done == files_total:
                        self._status(
                            active=True, done=done_courses, total=total_courses,
                            files_done=files_done, files_total=files_total,
                            current=c["fullname"],
                            message=f"正在识别视频资源（{files_done}/{files_total}）· {c['fullname']}",
                        )

        for c in courses:
            c.pop("_section_titles", None)
            c.pop("_scan_error", None)
            if c["id"] not in states:
                c["scanned"] = False
                recalculate_course(c)
                continue
            if not c["scanned"]:
                # Every requested worker returned unless cancelled; mark scanned.
                c["scanned"] = True
                c["videos"].sort(key=lambda v: v["order"])
                for i, v in enumerate(c["videos"], 1):
                    v["order"] = i
                recalculate_course(c)
            if c["id"] not in pending_per_course:
                c["scanned"] = False
            c["watched"] = sum(int(v.get("watched") or 0) for v in c["videos"])

        catalog = {
            "schema": 2,
            "updated_at": time.time(),
            "scan_seconds": round(time.time() - t0, 1),
            "errors": errors[:30],
            "courses": courses,
        }
        self._status(active=False)
        return catalog
