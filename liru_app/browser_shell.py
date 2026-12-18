"""Local-only HTTP shell for the packaged Windows executable.

The single-file release deliberately avoids shipping pythonnet/.NET helpers.
Instead the EXE starts a tiny loopback HTTP bridge and opens the same polished
UI in an isolated Chrome ``--app`` window (no tabs, no address bar).  Every API
call is protected by a random per-launch token and the server only listens on
127.0.0.1.
"""

from __future__ import annotations

import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import APP_NAME, VERSION
from .controller import AppController
from .paths import resource_path
from .session import ChromeLoginLauncher

API_METHODS = {
    "get_snapshot", "open_login", "import_cookie", "refresh_courses",
    "start_task", "pause_task", "resume_task", "stop_task",
    "clear_session", "open_data_dir", "open_external", "app_version",
}
STATIC = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "application/javascript"),
    "/bridge.js": ("bridge.js", "application/javascript"),
    "/demo.js": ("demo.js", "application/javascript"),
    "/icon.png": ("icon.png", "image/png"),
}


class _Handler(BaseHTTPRequestHandler):
    server_version = "LiRuWatcher"
    protocol_version = "HTTP/1.1"
    controller: AppController
    token: str
    web_root: Path

    def log_message(self, fmt: str, *args: Any) -> None:  # never log tokens/queries
        return

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path
        if route == "/favicon.ico":
            route = "/icon.png"
        if route not in STATIC:
            self._send(404, b"Not found", "text/plain")
            return
        name, ctype = STATIC[route]
        path = self.web_root / name
        if not path.is_file():
            self._send(404, b"Not found", "text/plain")
            return
        data = path.read_bytes()
        if name == "index.html":
            data = data.replace(b"</head>", b'<meta name="theme-color" content="#0d1b2e"></head>')
        self._send(200, data, ctype + "; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if not parsed.path.startswith("/api/"):
            self._send(404, b"Not found", "text/plain")
            return
        if not secrets.compare_digest(self.headers.get("X-Liru-Token", ""), self.token):
            self._send(403, json.dumps({"__error": "invalid token"}).encode(), "application/json")
            return
        method = parsed.path[5:]
        if method not in API_METHODS:
            self._send(404, json.dumps({"__error": "unknown method"}).encode(), "application/json")
            return
        # The UI polls get_snapshot twice a second. It also acts as a liveness
        # heartbeat: Chrome's launcher may fork and exit immediately, so waiting
        # on the original Popen handle is not a reliable indicator.
        self.server.last_seen = time.time()  # type: ignore[attr-defined]
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length > 2_000_000:
            self._send(413, b'{"__error":"too large"}', "application/json")
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            args = payload.get("args") or []
            if not isinstance(args, list):
                raise ValueError("args must be a list")
            target = getattr(self.controller, method)
            if method == "app_version":
                result: Any = VERSION
            elif method == "open_external":
                result = self.controller.open_external(str(args[0]))
            else:
                result = target(*args)
            body = json.dumps({"result": result}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
        except Exception as exc:
            try:
                body = json.dumps({"__error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False).encode("utf-8")
                self._send(500, body, "application/json; charset=utf-8")
            except Exception:
                pass


def run_browser_ui(data_dir: Path, *, debug: bool = False) -> int:
    controller = AppController(data_dir)
    web_root = resource_path("web")
    token = secrets.token_urlsafe(32)

    class Handler(_Handler):
        pass

    Handler.controller = controller
    Handler.token = token
    Handler.web_root = web_root
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    except OSError as exc:
        controller.shutdown()
        print(f"无法启动本地界面服务：{exc}", file=sys.stderr)
        return 2
    server.daemon_threads = True
    port = server.server_address[1]
    server.last_seen = time.time()  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, name="liru-http-shell", daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/?token={token}"
    chrome = ChromeLoginLauncher.find_chrome()
    proc: subprocess.Popen[bytes] | None = None
    try:
        # Open in the user's existing Chrome via the Windows URL association.
        # The loopback server + token bridge makes this a self-contained GUI.
        opener = subprocess.Popen(["cmd.exe", "/c", "start", "", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        controller._log("info", f"已请求系统在 Chrome 中打开学习面板（launcher={opener.pid}）。")
        launched = time.time()
        while True:
            time.sleep(0.5)
            if time.time() - server.last_seen > 15 and time.time() - launched > 5:  # type: ignore[attr-defined]
                controller._log("warn", "界面页面未连接本地服务，v程序退出。")
                break
    except Exception as exc:
        print(f"无法打开界面窗口：{exc}", file=sys.stderr)
        return 1
    finally:
        controller.shutdown()
        server.shutdown()
        server.server_close()
    return 0
