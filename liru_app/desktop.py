"""pywebview desktop shell and JS bridge."""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
from pathlib import Path
from typing import Any

from . import APP_NAME, APP_SLUG, VERSION
from .controller import AppController
from .paths import default_data_dir, resource_path


class Api:
    """Methods here become ``window.pywebview.api.<name>()`` in JavaScript."""

    def __init__(self, controller: AppController):
        self._c = controller

    def get_snapshot(self) -> dict[str, Any]:
        return self._c.get_snapshot()

    def open_login(self) -> dict[str, Any]:
        return self._c.open_login()

    def import_cookie(self, raw_cookie: str) -> dict[str, Any]:
        return self._c.import_cookie(raw_cookie)

    def refresh_courses(self) -> dict[str, Any]:
        return self._c.refresh_courses()

    def start_task(self, course_ids: list[int]) -> dict[str, Any]:
        return self._c.start_task(course_ids)

    def pause_task(self) -> dict[str, Any]:
        return self._c.pause_task()

    def resume_task(self) -> dict[str, Any]:
        return self._c.resume_task()

    def stop_task(self) -> dict[str, Any]:
        return self._c.stop_task()

    def clear_session(self) -> dict[str, Any]:
        return self._c.clear_session()

    def open_data_dir(self) -> dict[str, Any]:
        return self._c.open_data_dir()

    def open_external(self, url: str) -> dict[str, Any]:
        return self._c.open_external(url)

    def app_version(self) -> str:
        return VERSION


def _set_windows_app_id() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"Yuhiko495.{APP_SLUG}.{VERSION}")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{VERSION}")
    parser.add_argument("--data-dir", help="自定义数据目录（默认 %%LOCALAPPDATA%%\\LiRuWatcher）")
    parser.add_argument("--debug", action="store_true", help="开启 WebView 调试模式")
    parser.add_argument("--version", action="store_true", help="显示版本后退出")
    args = parser.parse_args(argv)
    if args.version:
        print(f"{APP_NAME} {VERSION}")
        return 0
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    _set_windows_app_id()
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else default_data_dir()
    if not (resource_path("web") / "index.html").exists():
        print("找不到 web/index.html，无法启动界面。", file=sys.stderr)
        return 2
    if getattr(sys, "frozen", False):
        # Packaged build uses the lightweight Chrome --app shell; no .NET or
        # pythonnet runtime is required on the target computer.
        from .browser_shell import run_browser_ui
        return run_browser_ui(data_dir, debug=args.debug)
    controller = AppController(data_dir)
    try:
        import webview  # type: ignore
    except Exception as exc:
        print(f"缺少图形界面依赖 pywebview：{exc}", file=sys.stderr)
        controller.shutdown()
        return 2
    api = Api(controller)
    url = resource_path("web", "index.html").as_uri()
    window = webview.create_window(
        f"{APP_NAME}",
        url=url,
        js_api=api,
        width=1280,
        height=840,
        min_size=(1080, 720),
        resizable=True,
        background_color="#F4F7FB",
        text_select=True,
    )

    def _closed() -> None:
        controller.shutdown()

    try:
        window.events.closed += _closed
    except Exception:
        pass
    try:
        webview.start(
            gui="edgechromium" if os.name == "nt" else None,
            debug=args.debug,
            private_mode=False,
            storage_path=str(data_dir / "webview"),
        )
    finally:
        controller.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
