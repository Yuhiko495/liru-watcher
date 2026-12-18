"""Application controller: catalog, login, background task and UI snapshots."""

from __future__ import annotations

import copy
import json
import os
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from . import APP_NAME, GITHUB_REPO, VERSION
from .catalog import CatalogScanner, catalog_totals, empty_catalog, recalculate_course
from .engine import EngineConfig, LearningEngine, compute_runtime_progress, new_unique
from .moodle import AuthError, MudError, MoodleClient, NetworkError
from .session import (
    ChromeLoginLauncher,
    SessionError,
    SessionStore,
    normalize_cookie,
)


def idle_runtime() -> dict[str, Any]:
    return {
        "status": "idle",
        "message": "选择含视频的课程，然后开始后台学习。",
        "selected_course_ids": [],
        "started_at": None,
        "finished_at": None,
        "elapsed_seconds": 0,
        "total": 0,
        "completed": 0,
        "pending": 0,
        "percent": 0.0,
        "accepted_reports": 0,
        "rejected_reports": 0,
        "eta_seconds": 0,
        "focus_cmid": None,
        "items": {},
    }


class AppController:
    def __init__(
        self,
        data_dir: Path,
        *,
        base_url: str = "https://moodle.scnu.edu.cn",
        auto_boot: bool = True,
        engine_config: EngineConfig | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.base_url = base_url.rstrip("/")
        self.engine_config = engine_config or EngineConfig()
        self._lock = threading.RLock()
        self._shutdown = threading.Event()
        self.session_store = SessionStore(self.data_dir / "session.dpapi")
        self.launcher = ChromeLoginLauncher(
            self.data_dir / "chrome-profile",
            self.data_dir / "chrome_login.json",
            login_url=self.base_url + "/login/index.php",
        )
        self.client: MoodleClient | None = None
        self.engine: LearningEngine | None = None
        self.catalog: dict[str, Any] = self._load_json("catalog.json", empty_catalog())
        if not isinstance(self.catalog, dict) or not isinstance(self.catalog.get("courses"), list):
            self.catalog = empty_catalog()
        duration_cache = self._load_json("duration_cache.json", {})
        self.duration_cache: dict[str, float] = duration_cache if isinstance(duration_cache, dict) else {}
        self.logs: deque[dict[str, Any]] = deque(maxlen=350)
        self.auth: dict[str, Any] = {
            "authenticated": False,
            "checking": True,
            "user_id": None,
            "message": "正在检查本地会话…",
            "expired": False,
        }
        self.login: dict[str, Any] = {
            "active": False,
            "state": "idle",
            "message": "",
        }
        self.scan: dict[str, Any] = {
            "active": False,
            "done": 0,
            "total": 0,
            "files_done": 0,
            "files_total": 0,
            "current": "",
            "message": "",
        }
        self._login_cancel: threading.Event | None = None
        self._preferred_chunk = min(59, max(1, int(self.engine_config.chunk_max)))
        self._log("info", f"{APP_NAME} v{VERSION} 已启动。")
        if auto_boot:
            threading.Thread(target=self._boot, name="liru-boot", daemon=True).start()

    # ------------------------------------------------------------- persistence
    def _path(self, name: str) -> Path:
        return self.data_dir / name

    def _load_json(self, name: str, default: Any) -> Any:
        path = self._path(name)
        if not path.exists():
            return copy.deepcopy(default)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return copy.deepcopy(default)

    def _write_json_locked(self, name: str, obj: Any) -> None:
        path = self._path(name)
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    def _log(self, level: str, message: str) -> None:
        entry = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "level": level if level in {"info", "success", "warn", "error"} else "info",
            "message": str(message),
        }
        with self._lock:
            self.logs.append(entry)
        try:
            with self._path("app.log").open("a", encoding="utf-8") as fh:
                fh.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [{entry['level']}] {entry['message']}\n")
        except OSError:
            pass

    # --------------------------------------------------------------------- boot
    def _boot(self) -> None:
        cookie: str | None = None
        try:
            cookie = self.session_store.load()
        except SessionError as exc:
            with self._lock:
                self.auth.update(authenticated=False, checking=False, user_id=None, message=str(exc), expired=True)
            return
        if not cookie:
            with self._lock:
                self.auth.update(authenticated=False, checking=False, user_id=None,
                                 message="首次使用需要连接砺儒云会话。", expired=False)
            return
        client = MoodleClient(cookie, self.base_url)
        try:
            client.init()
        except AuthError as exc:
            with self._lock:
                self.auth.update(authenticated=False, checking=False, user_id=None, message=str(exc), expired=True)
            self._log("warn", "保存的登录会话已过期，需要重新登录。")
            return
        except MudError as exc:
            with self._lock:
                self.auth.update(authenticated=False, checking=False, user_id=None,
                                 message=f"暂时无法连接砺儒云：{exc}", expired=False)
            self._log("warn", f"启动时连接砺儒云失败：{exc}")
            return
        with self._lock:
            self.client = client
            self.auth.update(authenticated=True, checking=False, user_id=client.user_id,
                             message="会话有效", expired=False)
        self._log("success", "已恢复本机加密保存的砺儒云会话。")
        if not self._shutdown.is_set():
            self.refresh_courses()

    # ------------------------------------------------------------------ snapshots
    def _overlay_runtime(self, catalog: dict[str, Any], rs: dict[str, Any] | None) -> None:
        if not rs or not rs.get("items"):
            return
        by_course = {int(c["id"]): c for c in catalog.get("courses", [])}
        touched: set[int] = set()
        for item in rs["items"].values():
            cid = int(item.get("course_id") or 0)
            course = by_course.get(cid)
            if course is None:
                continue
            for v in course.get("videos", []):
                if int(v["cmid"]) == int(item["cmid"]):
                    v["watched"] = int(item.get("server_total") or 0)
                    v["progress"] = float(item.get("progress") or 0.0)
                    v["completion"] = str(item.get("completion") or "")
                    v["tracked"] = bool(item.get("tracked", v.get("tracked", False)))
                    v["done"] = bool(item.get("done"))
                    touched.add(cid)
                    break
        for cid in touched:
            recalculate_course(by_course[cid])

    def _runtime_view(self, rs: dict[str, Any] | None) -> dict[str, Any]:
        if rs is None:
            return idle_runtime()
        rs = copy.deepcopy(rs)
        now = time.time()
        completed, total, pct = compute_runtime_progress(rs)
        started = rs.get("started_at")
        finished = rs.get("finished_at")
        if rs.get("status") in {"starting", "running", "paused", "stopping", "verifying"} and started:
            elapsed = max(0.0, now - float(started))
        elif started and finished:
            elapsed = max(0.0, float(finished) - float(started))
        elif started:
            elapsed = max(0.0, now - float(started))
        else:
            elapsed = 0.0
        eta = 0
        if rs.get("status") in {"running", "paused"}:
            pending = [v for v in rs["items"].values() if not v.get("done")]
            if pending:
                eta = max(
                    0,
                    max(int(v.get("target_seconds") or 0) - int(v.get("server_total") or 0) for v in pending),
                )
        rs.update(
            total=total,
            completed=completed,
            pending=max(0, total - completed),
            percent=100.0 if total and completed == total else pct,
            elapsed_seconds=int(elapsed),
            eta_seconds=eta,
        )
        return rs

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            auth = copy.deepcopy(self.auth)
            login = copy.deepcopy(self.login)
            scan = copy.deepcopy(self.scan)
            catalog = copy.deepcopy(self.catalog)
            logs = list(self.logs)
            engine = self.engine
        rs_raw = engine.snapshot() if engine is not None else None
        runtime = self._runtime_view(rs_raw)
        self._overlay_runtime(catalog, rs_raw)
        totals = catalog_totals(catalog.get("courses", []))
        catalog.update(totals)
        return {
            "app": {
                "name": APP_NAME,
                "version": VERSION,
                "repo_url": GITHUB_REPO,
                "platform": "砺儒云课堂",
                "chunk_max": self._preferred_chunk,
            },
            "now": time.time(),
            "auth": auth,
            "login": login,
            "scan": scan,
            "catalog": catalog,
            "runtime": runtime,
            "logs": logs,
        }

    # ---------------------------------------------------------------- scanning
    def _scan_status(self, patch: dict[str, Any]) -> None:
        with self._lock:
            self.scan.update(patch)

    def refresh_courses(self) -> dict[str, Any]:
        with self._lock:
            if not self.auth.get("authenticated") or self.client is None:
                return {"ok": False, "message": "尚未登录砺儒云，请先完成登录。"}
            if self.scan.get("active"):
                return {"ok": True, "message": "正在刷新课程，请稍候…"}
            if self.engine is not None and self.engine.active():
                return {"ok": False, "message": "后台学习任务正在运行，完成或停止后再刷新课程。"}
            client = self.client
            self.scan.update(active=True, done=0, total=0, files_done=0, files_total=0,
                             current="", message="正在读取我的课程名单…")
        self._log("info", "开始刷新我的课程与视频资源…")
        threading.Thread(target=self._scan_worker, args=(client,), name="liru-catalog-scan", daemon=True).start()
        return {"ok": True, "message": "已开始刷新课程。"}

    def _scan_worker(self, client: MoodleClient) -> None:
        scanner = CatalogScanner(
            client,
            duration_cache=self.duration_cache,
            on_status=self._scan_status,
            on_log=self._log,
        )
        try:
            catalog = scanner.scan()
        except AuthError as exc:
            self._handle_auth_loss(str(exc))
            with self._lock:
                self.scan.update(active=False, message="会话已过期，请重新登录。")
            return
        except Exception as exc:
            self._log("error", f"刷新课程失败：{exc}")
            with self._lock:
                self.scan.update(active=False, message=f"刷新失败：{exc}")
            return
        with self._lock:
            # Merge any finished/runtime state if a task ended while scanning
            # (normal UI prevents that, but background completion can race).
            if self.engine is not None:
                self._overlay_runtime(catalog, self.engine.snapshot())
            self.catalog = catalog
            self._write_json_locked("catalog.json", catalog)
            self._write_json_locked("duration_cache.json", self.duration_cache)
            totals = catalog_totals(catalog["courses"])
            self.scan.update(
                active=False,
                done=totals["total_courses"],
                total=totals["total_courses"],
                current="",
                message=f"已同步 {totals['total_courses']} 门课程，其中 {totals['video_courses']} 门含视频。",
            )
        self._log(
            "success",
            f"刷新完成：{totals['total_courses']} 门课程，{totals['video_courses']} 门含视频，"
            f"共 {totals['total_videos']} 个视频，已完成 {totals['completed_videos']} 个。",
        )

    # ------------------------------------------------------------------- login
    def _set_login(self, **patch: Any) -> None:
        with self._lock:
            self.login.update(patch)

    def open_login(self) -> dict[str, Any]:
        with self._lock:
            if self.login.get("active"):
                return {"ok": True, "message": "登录窗口已打开。"}
            if not self.launcher.find_chrome():
                self.login.update(active=False, state="error",
                                  message="未找到 Google Chrome。请安装 Chrome，或点击下方「手动导入会话」。")
                return {"ok": False, "message": self.login["message"]}
            cancel = threading.Event()
            self._login_cancel = cancel
            self.login.update(active=True, state="opening", message="正在打开专属 Chrome 登录窗口…")
            self._log("info", "正在打开 Chrome 登录窗口（应用专属配置，不影响日常浏览器）。")
        threading.Thread(target=self._login_worker, args=(cancel,), name="liru-chrome-login", daemon=True).start()
        return {"ok": True, "message": "正在打开 Chrome 登录窗口。"}

    def _close_helper_browser(self) -> None:
        try:
            self.launcher.close()
        except Exception:
            pass

    def _cancel_login(self) -> None:
        with self._lock:
            ev = self._login_cancel
            if ev is not None:
                ev.set()
        self._close_helper_browser()

    def _login_worker(self, cancel: threading.Event) -> None:
        try:
            try:
                port = self.launcher.launch()
            except SessionError as exc:
                if cancel.is_set() or self._shutdown.is_set():
                    return
                self._set_login(active=False, state="error", message=str(exc))
                self._log("error", f"无法打开 Chrome 登录窗口：{exc}")
                return
            if cancel.is_set():
                self._close_helper_browser()
                return
            self._set_login(active=True, state="waiting",
                            message="请在弹出的 Chrome 窗口内完成统一身份认证，应用会自动检测登录结果。")
            self._log("info", "Chrome 登录窗口已打开，等待用户完成登录。")
            deadline = time.time() + 600
            last_candidate: str | None = None
            validated_invalid: set[str] = set()
            while time.time() < deadline:
                if cancel.is_set() or self._shutdown.is_set():
                    return
                if not self.launcher.is_alive():
                    if cancel.is_set() or self._shutdown.is_set():
                        return
                    self._set_login(active=False, state="error",
                                    message="登录窗口已关闭，还没有检测到有效会话。请重试，或使用手动导入。")
                    return
                try:
                    candidate = self.launcher.read_cookie_header()
                except SessionError:
                    candidate = None
                if candidate and candidate != last_candidate and candidate not in validated_invalid:
                    last_candidate = candidate
                    self._set_login(active=True, state="validating", message="已检测到登录会话，正在验证…")
                    client = MoodleClient(candidate, self.base_url, timeout=18.0)
                    try:
                        client.init()
                    except AuthError:
                        validated_invalid.add(candidate)
                        last_candidate = None
                        if not cancel.is_set():
                            self._set_login(active=True, state="waiting",
                                            message="已打开登录窗口，请完成统一身份认证；登录成功后会自动继续。")
                        time.sleep(0.8)
                        continue
                    except MudError:
                        last_candidate = None
                        time.sleep(1.0)
                        continue
                    if cancel.is_set() or self._shutdown.is_set():
                        return
                    self.session_store.save(candidate)
                    with self._lock:
                        self.client = client
                        self.auth.update(authenticated=True, checking=False, user_id=client.user_id,
                                         message="会话有效", expired=False)
                        self.login.update(active=False, state="success", message="登录成功，会话已加密保存。")
                        self._login_cancel = None
                    self._log("success", f"Chrome 登录成功，已加密保存会话（用户 ID {client.user_id}）。")
                    self._close_helper_browser()
                    if not self._shutdown.is_set():
                        self.refresh_courses()
                    return
                time.sleep(0.6)
            if not cancel.is_set():
                self._set_login(active=False, state="error", message="等待登录超时，请重新点击「打开 Chrome 登录」。")
                self._log("warn", "等待 Chrome 登录超时。")
        except Exception as exc:
            if not cancel.is_set():
                self._set_login(active=False, state="error", message=f"登录过程出现异常：{exc}")
                self._log("error", f"登录过程出现异常：{exc}")

    def import_cookie(self, raw_cookie: str) -> dict[str, Any]:
        try:
            cookie = normalize_cookie(raw_cookie)
        except SessionError as exc:
            return {"ok": False, "message": str(exc)}
        self._cancel_login()
        self._set_login(active=True, state="validating", message="正在验证手动导入的会话…")
        try:
            client = MoodleClient(cookie, self.base_url, timeout=20.0)
            client.init()
        except AuthError as exc:
            self._set_login(active=False, state="error", message=str(exc))
            return {"ok": False, "message": str(exc)}
        except MudError as exc:
            msg = f"网络异常，暂时无法验证会话：{exc}"
            self._set_login(active=False, state="error", message=msg)
            return {"ok": False, "message": msg}
        try:
            self.session_store.save(cookie)
        except Exception as exc:
            msg = f"会话有效，但本机加密保存失败：{exc}"
            self._set_login(active=False, state="error", message=msg)
            return {"ok": False, "message": msg}
        with self._lock:
            self.client = client
            self.auth.update(authenticated=True, checking=False, user_id=client.user_id,
                             message="会话有效", expired=False)
            self.login.update(active=False, state="success", message="会话验证成功，已加密保存。")
            self._login_cancel = None
        self._log("success", f"手动导入会话成功（用户 ID {client.user_id}），已用 DPAPI 加密保存。")
        self.refresh_courses()
        return {"ok": True, "message": "会话验证成功，正在刷新课程名单。"}

    def clear_session(self) -> dict[str, Any]:
        with self._lock:
            if self.engine is not None and self.engine.active():
                return {"ok": False, "message": "后台学习任务正在运行，请先停止任务再退出登录。"}
        self._cancel_login()
        self.session_store.clear()
        with self._lock:
            self.client = None
            self.auth.update(authenticated=False, checking=False, user_id=None,
                             message="已清除本机登录会话。", expired=False)
            self.login.update(active=False, state="idle", message="")
        self._log("info", "已清除本机加密保存的登录会话。")
        return {"ok": True, "message": "已退出登录并清除本机会话。"}

    def _handle_auth_loss(self, message: str) -> None:
        with self._lock:
            was_authenticated = bool(self.auth.get("authenticated"))
            self.auth.update(authenticated=False, checking=False, message=message, expired=True)
            self.login.update(active=False, state="idle", message=message)
        if was_authenticated:
            self._log("warn", f"会话已失效：{message}")

    # ---------------------------------------------------------------- learning
    def start_task(self, course_ids: list[int] | None) -> dict[str, Any]:
        with self._lock:
            if not self.auth.get("authenticated") or self.client is None:
                return {"ok": False, "message": "尚未登录砺儒云，请先登录。"}
            if self.scan.get("active"):
                return {"ok": False, "message": "正在刷新课程，请等待扫描完成。"}
            if self.engine is not None and self.engine.is_running():
                return {"ok": False, "message": "已有后台学习任务正在运行。"}
            wanted: list[int] = []
            for raw in course_ids or []:
                try:
                    cid = int(raw)
                except (TypeError, ValueError):
                    continue
                if cid not in wanted:
                    wanted.append(cid)
            by_id = {int(c["id"]): c for c in self.catalog.get("courses", [])}
            selected = [by_id[cid] for cid in wanted if cid in by_id and by_id[cid].get("has_videos")]
            if not selected:
                return {"ok": False, "message": "请至少选择一门包含视频的课程。"}
            now = time.time()
            items: dict[str, dict[str, Any]] = {}
            order = 0
            for course in selected:
                for v in sorted(course.get("videos", []), key=lambda x: int(x.get("order") or 0)):
                    order += 1
                    cmid = int(v["cmid"])
                    items[str(cmid)] = {
                        "order": order,
                        "cmid": cmid,
                        "course_id": int(course["id"]),
                        "course_title": course["fullname"],
                        "fsresourceid": int(v["fsresourceid"]),
                        "title": v["title"],
                        "duration": float(v["duration"]),
                        "target_seconds": int(v["target_seconds"]),
                        "unique": new_unique(),
                        "server_total": int(v.get("watched") or 0),
                        "progress": float(v.get("progress") or 0.0),
                        "completion": str(v.get("completion") or ""),
                        "tracked": bool(v.get("tracked", False)),
                        "done": bool(v.get("done", False)),
                        "last_requested": self._preferred_chunk,
                        "last_accept": None,
                        "next_ready": now,
                        "accepted_reports": 0,
                        "rejected_reports": 0,
                        "consecutive_rejects": 0,
                        "last_report_at": None,
                    }
            pending = sum(1 for v in items.values() if not v["done"])
            if pending == 0:
                return {"ok": False, "message": "所选课程的视频已全部完成，无需再次运行。"}
            runtime = {
                "status": "starting",
                "message": f"正在准备 {pending} 个待完成视频…",
                "selected_course_ids": [int(c["id"]) for c in selected],
                "started_at": now,
                "finished_at": None,
                "accepted_reports": 0,
                "rejected_reports": 0,
                "focus_cmid": None,
                "items": items,
            }
            engine = LearningEngine(
                self.client,
                runtime,
                log=self._log,
                on_finished=self._on_engine_finished,
                config=self.engine_config,
            )
            self.engine = engine
        engine.start()
        return {"ok": True, "message": f"已开始后台学习：{len(selected)} 门课程，{pending} 个视频待完成。"}

    def pause_task(self) -> dict[str, Any]:
        engine = self.engine
        if not engine:
            return {"ok": False, "message": "当前没有运行中的任务。"}
        ok, message = engine.pause()
        return {"ok": ok, "message": message}

    def resume_task(self) -> dict[str, Any]:
        engine = self.engine
        if not engine:
            return {"ok": False, "message": "当前没有暂停的任务。"}
        ok, message = engine.resume()
        return {"ok": ok, "message": message}

    def stop_task(self) -> dict[str, Any]:
        engine = self.engine
        if not engine:
            return {"ok": False, "message": "当前没有运行中的任务。"}
        ok, message = engine.stop()
        return {"ok": ok, "message": message}

    def _on_engine_finished(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            self._overlay_runtime(self.catalog, snapshot)
            self._write_json_locked("catalog.json", self.catalog)

    # -------------------------------------------------------------------- misc
    def open_data_dir(self) -> dict[str, Any]:
        try:
            if os.name == "nt":
                os.startfile(str(self.data_dir))  # type: ignore[attr-defined]
            else:
                webbrowser.open(self.data_dir.as_uri())
            return {"ok": True, "message": "已打开数据目录"}
        except Exception as exc:
            return {"ok": False, "message": f"无法打开数据目录：{exc}"}

    def open_external(self, url: str) -> dict[str, Any]:
        if url not in {GITHUB_REPO, GITHUB_REPO + "/releases"}:
            return {"ok": False, "message": "仅支持打开项目官方页面。"}
        try:
            webbrowser.open(url)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def shutdown(self) -> None:
        self._shutdown.set()
        ev = self._login_cancel
        if ev is not None:
            ev.set()
        engine = self.engine
        if engine is not None and engine.is_running():
            try:
                engine.stop()
            except Exception:
                pass
        self._close_helper_browser()
