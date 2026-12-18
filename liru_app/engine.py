"""Concurrent, throttling-aware background learning engine.

Platform facts established against the live service:
  * one progress report carries at most 59 seconds (60 is ignored);
  * reports for the same video are throttled, while different videos keep
    independent cooldowns;
  * the final report carries finish=1 and progress=100;
  * some courses track activity completion (已完成/未完成), others only expose
    a percentage, so both cases are handled.
"""

from __future__ import annotations

import concurrent.futures
import copy
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from .moodle import AuthError, MoodleClient, is_done, parse_view


@dataclass
class EngineConfig:
    chunk_max: int = 59
    safety: float = 1.0
    min_send_interval: float = 0.04
    verify_workers: int = 8


def _number(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def new_unique() -> str:
    return f"{int(time.time() * 1000)}_{secrets.randbelow(10**9) / 10**9:.9f}"


def compute_runtime_progress(runtime: dict[str, Any]) -> tuple[int, int, float]:
    """Return completed count, total count and weighted percent."""
    items = list((runtime.get("items") or {}).values())
    total = len(items)
    completed = 0
    target_sum = 0.0
    watched_sum = 0.0
    for v in items:
        target = max(1, int(v.get("target_seconds") or 1))
        target_sum += target
        if v.get("done"):
            completed += 1
            watched_sum += target
        else:
            watched_sum += max(0.0, min(float(target), _number(v.get("server_total"), 0.0)))
    percent = 100.0 * watched_sum / target_sum if target_sum else 100.0
    return completed, total, round(percent, 1)


class LearningEngine:
    ACTIVE = {"running", "paused", "stopping", "verifying"}

    def __init__(
        self,
        client: MoodleClient,
        runtime: dict[str, Any],
        *,
        log: Callable[[str, str], None],
        on_finished: Callable[[dict[str, Any]], None] | None = None,
        config: EngineConfig | None = None,
    ):
        self.client = client
        self.runtime = runtime
        self.log = log
        self.on_finished = on_finished
        self.config = config or EngineConfig()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._gate = threading.Event()
        self._gate.set()  # running; cleared while paused
        self._thread: threading.Thread | None = None

    # --------------------------------------------------------------- controls
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_guarded, name="liru-learn-engine", daemon=True)
        self._thread.start()

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def active(self) -> bool:
        with self._lock:
            return self.is_running() and self.runtime.get("status") in self.ACTIVE | {"starting"}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.runtime)

    def pause(self) -> tuple[bool, str]:
        with self._lock:
            if self.runtime.get("status") != "running":
                return False, "当前没有正在运行的学习任务。"
            self._gate.clear()
            self.runtime["status"] = "paused"
            self.runtime["message"] = "任务已暂停，服务端进度已保留。"
        self.log("info", "学习任务已暂停。")
        return True, "已暂停"

    def resume(self) -> tuple[bool, str]:
        with self._lock:
            if self.runtime.get("status") != "paused":
                return False, "任务当前不在暂停状态。"
            self.runtime["status"] = "running"
            self.runtime["message"] = "正在继续后台推进…"
            self._gate.set()
        self.log("info", "继续学习任务。")
        return True, "已继续"

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            status = self.runtime.get("status")
            if not self.is_running() or status not in self.ACTIVE | {"starting"}:
                return False, "当前没有可停止的任务。"
            self._stop.set()
            self._gate.set()
            if status in {"running", "paused"}:
                self.runtime["status"] = "stopping"
                self.runtime["message"] = "正在安全停止并保存进度…"
        return True, "正在停止"

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    # ------------------------------------------------------------------ runner
    def _set(self, **patch: Any) -> None:
        with self._lock:
            self.runtime.update(patch)

    def _run_guarded(self) -> None:
        try:
            self._loop()
        except AuthError as exc:
            self._set(status="auth_required", message=str(exc), finished_at=time.time())
            self.log("warn", f"登录会话已失效：{exc}")
        except Exception as exc:  # keep thread failures visible to the UI
            self._set(status="error", message=f"任务异常：{exc}", finished_at=time.time())
            self.log("error", f"任务异常终止：{type(exc).__name__}: {exc}")
        finally:
            snap = self.snapshot()
            if self.on_finished:
                try:
                    self.on_finished(snap)
                except Exception as exc:
                    self.log("warn", f"保存任务结果时出错：{exc}")

    def _loop(self) -> None:
        items: list[dict[str, Any]] = list(self.runtime["items"].values())
        pending_total = sum(1 for v in items if not v.get("done"))
        if pending_total == 0:
            self._set(status="completed", message="所选课程的视频均已完成。", finished_at=time.time())
            self.log("success", "所选课程的视频已经全部完成。")
            return
        self._set(
            status="running",
            message=f"后台推进中 · {pending_total} 个视频待完成",
            accepted_reports=0,
            rejected_reports=0,
            focus_cmid=None,
        )
        self.log("info", f"开始后台学习：共 {len(items)} 个视频，其中 {pending_total} 个待完成。")
        last_heartbeat = time.monotonic()
        was_paused = False
        while True:
            if self._stop.is_set():
                self._set(status="cancelled", message="任务已停止，已完成的服务端进度会保留。", finished_at=time.time())
                self.log("warn", "学习任务已手动停止。")
                return
            if not self._gate.is_set():
                if not was_paused:
                    was_paused = True
                self._gate.wait(0.25)
                continue
            if was_paused:
                was_paused = False
                with self._lock:
                    if self.runtime.get("status") == "running":
                        self.runtime["message"] = "后台推进中…"
            with self._lock:
                all_items = list(self.runtime["items"].values())
                pending = [v for v in all_items if not v.get("done")]
            if not pending:
                break
            now = time.time()
            due = [v for v in pending if _number(v.get("next_ready"), 0.0) <= now]
            if not due:
                nxt = min(_number(v.get("next_ready"), now + 1.0) for v in pending)
                time.sleep(max(0.02, min(0.25, nxt - time.time())))
                if time.monotonic() - last_heartbeat >= 60:
                    with self._lock:
                        done_count, total_count, pct = compute_runtime_progress(self.runtime)
                    self.log(
                        "info",
                        f"进度心跳：{done_count}/{total_count} 个视频已完成，按目标时长 {pct:.1f}%。",
                    )
                    last_heartbeat = time.monotonic()
                continue

            v = min(due, key=lambda x: (int(x.get("order", 0)), _number(x.get("next_ready"))))
            cmid = int(v["cmid"])
            fsrid = int(v["fsresourceid"])
            total_before = int(v.get("server_total") or 0)
            target = max(1, int(v.get("target_seconds") or 1))
            duration = max(0.001, float(v.get("duration") or 1.0))
            tracked = bool(v.get("tracked"))
            remaining = max(0, target - total_before)
            if remaining == 0:
                seconds = 1
                finish = 1
                progress_arg: float | int = 100
            else:
                seconds = min(int(self.config.chunk_max), remaining)
                finish = 1 if total_before + seconds >= target else 0
                expected_total = total_before + seconds
                progress_arg = (
                    100 if finish else round(min(99.99, 100.0 * expected_total / duration), 2)
                )
            with self._lock:
                v["last_requested"] = seconds
                v["last_report_at"] = time.time()
            try:
                data = self.client.set_time(
                    cmid,
                    fsrid,
                    seconds,
                    finish=finish,
                    progress=progress_arg,
                    unique=str(v["unique"]),
                )
            except AuthError:
                raise
            except Exception as exc:
                with self._lock:
                    v["rejected_reports"] = int(v.get("rejected_reports") or 0) + 1
                    v["consecutive_rejects"] = int(v.get("consecutive_rejects") or 0) + 1
                    v["next_ready"] = time.time() + min(8.0, 1.0 + v["consecutive_rejects"])
                    self.runtime["rejected_reports"] = int(self.runtime.get("rejected_reports") or 0) + 1
                self.log("warn", f"上报异常，稍后重试「{v['title']}」：{exc}")
                time.sleep(0.15)
                continue

            new_total = int(_number(data.get("totaltime"), -1.0))
            raw_progress = data.get("progress")
            new_progress = _number(raw_progress, float(v.get("progress") or 0.0)) if raw_progress not in (None, "") else float(v.get("progress") or 0.0)
            comp = str(data.get("completion") or "")
            counted = new_total > total_before
            # Courses without activity-completion tracking only return progress.
            if tracked:
                done_now = comp == "已完成"
            else:
                done_now = bool(finish == 1 and (new_progress >= 99.99 or comp == "已完成"))
            accepted_at = time.time()
            if counted or done_now:
                with self._lock:
                    if counted:
                        v["server_total"] = new_total
                        delta = max(0, new_total - total_before)
                    else:
                        delta = 0
                    v["progress"] = 100.0 if done_now else new_progress
                    if comp:
                        v["completion"] = comp
                    if done_now:
                        v["done"] = True
                        v["progress"] = 100.0
                        if not v.get("completion"):
                            v["completion"] = "已完成"
                        v["next_ready"] = None
                        if v["server_total"] < target:
                            # Normally the final report also adds the remaining
                            # seconds; keep a consistent target-based estimate.
                            v["server_total"] = max(int(v["server_total"]), target)
                    else:
                        v["next_ready"] = accepted_at + seconds + self.config.safety
                        v["completion"] = v.get("completion") if comp else ("未完成" if tracked else "")
                    v["last_accept"] = accepted_at
                    v["accepted_reports"] = int(v.get("accepted_reports") or 0) + 1
                    v["consecutive_rejects"] = 0
                    self.runtime["accepted_reports"] = int(self.runtime.get("accepted_reports") or 0) + 1
                    self.runtime["focus_cmid"] = cmid
                    done_count, total_count, pct = compute_runtime_progress(self.runtime)
                tail = "  ✓ 已完成" if done_now else ""
                shown = 100.0 if done_now else min(99.9, 100.0 * v["server_total"] / duration)
                self.log("success" if done_now else "info",
                         f"{v['title']}  +{delta}s → {shown:.1f}%{tail}")
                last_heartbeat = time.monotonic()
            else:
                with self._lock:
                    v["rejected_reports"] = int(v.get("rejected_reports") or 0) + 1
                    v["consecutive_rejects"] = int(v.get("consecutive_rejects") or 0) + 1
                    backoff = min(4.0, 0.8 + 0.35 * v["consecutive_rejects"])
                    v["next_ready"] = time.time() + backoff
                    self.runtime["rejected_reports"] = int(self.runtime.get("rejected_reports") or 0) + 1
            time.sleep(self.config.min_send_interval)

        if self._stop.is_set():
            self._set(status="cancelled", message="任务已停止，已完成的服务端进度会保留。", finished_at=time.time())
            self.log("warn", "学习任务已手动停止。")
            return
        self._set(status="verifying", message="正在逐页核验服务端观看状态…")
        self.log("info", "所有上报已完成，正在向砺儒云逐页核验最终状态…")
        self._verify()
        with self._lock:
            done_count, total_count, pct = compute_runtime_progress(self.runtime)
            remaining = total_count - done_count
            if remaining == 0:
                self.runtime["status"] = "completed"
                self.runtime["message"] = f"全部 {total_count} 个视频均已完成并核验。"
                self.runtime["finished_at"] = time.time()
            else:
                self.runtime["status"] = "partial"
                self.runtime["message"] = f"已完成 {done_count}/{total_count} 个，仍有 {remaining} 个未完成，可再次开始续跑。"
                self.runtime["finished_at"] = time.time()
        if remaining == 0:
            self.log("success", f"核验通过：{done_count}/{total_count} 个视频已完成。")
        else:
            self.log("warn", f"核验结束：{done_count}/{total_count} 个视频已完成，仍有 {remaining} 个待完成。")

    def _verify(self) -> None:
        with self._lock:
            plans = [(int(v["cmid"]), str(v["unique"])) for v in self.runtime["items"].values()]

        def check(pair: tuple[int, str]) -> tuple[int, dict[str, Any] | None, str | None]:
            cmid, _ = pair
            try:
                html = self.client.fetch_view(cmid)
                return cmid, parse_view(html, cmid), None
            except AuthError:
                raise
            except Exception as exc:
                return cmid, None, str(exc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.config.verify_workers) as pool:
            futures = [pool.submit(check, plan) for plan in plans]
            for fut in concurrent.futures.as_completed(futures):
                try:
                    cmid, parsed, error = fut.result()
                except AuthError:
                    for other in futures:
                        other.cancel()
                    raise
                if parsed is None:
                    self.log("warn", f"核验视频 {cmid} 失败：{error}")
                    continue
                with self._lock:
                    v = self.runtime["items"][str(cmid)]
                    if parsed.get("watched") is not None:
                        v["server_total"] = int(parsed["watched"])
                    if parsed.get("progress") is not None:
                        v["progress"] = float(parsed["progress"])
                    tracked = bool(parsed.get("tracked"))
                    v["tracked"] = tracked
                    if tracked:
                        v["completion"] = parsed.get("completion") or ""
                    done = is_done(parsed)
                    v["done"] = done
                    if done:
                        v["progress"] = 100.0
                        if not v.get("completion"):
                            v["completion"] = "已完成"
                        v["next_ready"] = None
                    else:
                        v["next_ready"] = time.time() + 1.0
