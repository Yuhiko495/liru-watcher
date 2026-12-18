"""Session protection and a dedicated, automation-friendly Chrome login window."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


class SessionError(RuntimeError):
    pass


def _dpapi():
    try:
        import win32crypt  # type: ignore
    except ImportError as exc:  # pragma: no cover - Windows bundle includes pywin32
        raise SessionError("当前系统缺少 Windows DPAPI 支持（需要 pywin32）。") from exc
    return win32crypt


def protect_session(cookie: str, description: str = "LiRuWatcher session") -> bytes:
    win32crypt = _dpapi()
    return win32crypt.CryptProtectData(cookie.encode("utf-8"), description, None, None, None, 0)


def unprotect_session(blob: bytes) -> str:
    win32crypt = _dpapi()
    return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1].decode("utf-8")


def normalize_cookie(text: str) -> str:
    """Accept ``document.cookie`` output, a raw Cookie header or a single line."""
    if not isinstance(text, str):
        raise SessionError("Cookie 必须是文本。")
    cleaned = " ".join(part.strip() for part in text.strip().splitlines() if part.strip()).strip()
    if cleaned.lower().startswith("cookie:"):
        cleaned = cleaned[7:].strip()
    if cleaned.startswith(("{", "[")):
        raise SessionError("请粘贴 document.cookie 的字符串结果，而不是 JSON。")
    if "MoodleSession=" not in cleaned:
        raise SessionError("没有找到 MoodleSession，请在已登录的砺儒云页面重新复制完整 document.cookie。")
    if len(cleaned) > 16384 or any(ch in cleaned for ch in "\r\n\x00"):
        raise SessionError("Cookie 格式异常或过长。")
    return cleaned


class SessionStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def exists(self) -> bool:
        return self.path.exists() and self.path.stat().st_size > 0

    def save(self, cookie: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = protect_session(cookie)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, self.path)

    def load(self) -> str | None:
        if not self.exists():
            return None
        try:
            return normalize_cookie(unprotect_session(self.path.read_bytes()))
        except SessionError:
            raise
        except Exception as exc:
            raise SessionError("本地加密会话无法解密，请重新登录。") from exc

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(),
    )


class ChromeLoginLauncher:
    """Launch a dedicated Chrome profile and read its cookies via local CDP.

    Chrome 136+ intentionally ignores ``--remote-debugging-port`` for the
    default profile.  A small, app-owned profile under the data directory is
    therefore used for the one-time login. It never touches the user's normal
    Chrome profile. After login the session is encrypted with DPAPI and the
    helper browser can be closed.
    """

    def __init__(
        self,
        profile_dir: Path,
        state_file: Path,
        *,
        login_url: str = "https://moodle.scnu.edu.cn/login/index.php",
        headless: bool | None = None,
    ):
        self.profile_dir = Path(profile_dir)
        self.state_file = Path(state_file)
        self.login_url = login_url
        self.headless = os.environ.get("LIRU_CHROME_HEADLESS") == "1" if headless is None else headless
        self.port: int | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._opener = _no_proxy_opener()

    @staticmethod
    def find_chrome() -> str | None:
        env = os.environ.get("LIRU_CHROME_PATH")
        if env and Path(env).exists():
            return env
        candidates: list[Path] = []
        for name in ("chrome.exe", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            hit = shutil.which(name)
            if hit:
                candidates.append(Path(hit))
        for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                candidates.extend([
                    Path(base) / "Google/Chrome/Application/chrome.exe",
                    Path(base) / "Google/Chrome Beta/Application/chrome.exe",
                    Path(base) / "Chromium/Application/chrome.exe",
                ])
        for path in candidates:
            try:
                if path.is_file():
                    return str(path)
            except OSError:
                continue
        return None

    def _version(self, port: int | None = None) -> dict[str, Any] | None:
        port = port or self.port
        if not port:
            return None
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/json/version")
            with self._opener.open(req, timeout=1.5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

    def is_alive(self) -> bool:
        return self._version() is not None

    def _free_port(self) -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _save_state(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps({"port": self.port, "pid": self._proc.pid if self._proc else None}, ensure_ascii=False),
            encoding="utf-8",
        )

    def launch(self) -> int:
        if self.is_alive():
            return int(self.port)  # type: ignore[arg-type]
        # Adopt a helper window left over from a previous interrupted attempt.
        if self.state_file.exists():
            try:
                old = json.loads(self.state_file.read_text(encoding="utf-8"))
                old_port = int(old.get("port") or 0)
                if old_port and self._version(old_port):
                    self.port = old_port
                    return old_port
            except Exception:
                pass
            try:
                self.state_file.unlink(missing_ok=True)
            except OSError:
                pass
        chrome = self.find_chrome()
        if not chrome:
            raise SessionError("没有找到 Google Chrome。请安装 Chrome，或使用「手动导入会话」。")
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        port = self._free_port()
        args = [
            chrome,
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-popup-blocking",
            "--disable-features=ChromeWhatsNewUI",
            "--window-size=1220,900",
        ]
        if self.headless:
            args += ["--headless=new", "--disable-gpu"]
        args += ["--new-window", self.login_url]
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            self._proc = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise SessionError(f"无法启动 Chrome：{exc}") from exc
        deadline = time.time() + 18
        while time.time() < deadline:
            if self._version(port):
                self.port = port
                self._save_state()
                return port
            if self._proc.poll() is not None:
                # Chrome may hand off to an already running instance of our
                # dedicated profile; try reading its saved debug port.
                if self.state_file.exists():
                    try:
                        old = json.loads(self.state_file.read_text(encoding="utf-8"))
                        adopted = int(old.get("port") or 0)
                        if adopted and self._version(adopted):
                            self.port = adopted
                            return adopted
                    except Exception:
                        pass
                raise SessionError("Chrome 登录窗口未能启动调试端口。请关闭残留的登录窗口后重试。")
            time.sleep(0.25)
        raise SessionError("等待 Chrome 登录窗口启动超时，请重试。")

    def _cdp(self, method: str, params: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
        import websocket  # type: ignore
        if not self.is_alive():
            raise SessionError("登录窗口已关闭。")
        ws_url = None
        if method.startswith("Browser."):
            info = self._version() or {}
            ws_url = info.get("webSocketDebuggerUrl")
        else:
            # Cookie methods live on the page target; the browser-level target
            # returned by /json/version does not implement Network.getAllCookies.
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/list")
                with self._opener.open(req, timeout=2.0) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                pages = [
                    t for t in targets
                    if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                ]
                pages.sort(key=lambda t: 0 if "scnu.edu.cn" in str(t.get("url") or "") else 1)
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
            except Exception:
                ws_url = None
            if not ws_url:
                ws_url = (self._version() or {}).get("webSocketDebuggerUrl")
        if not ws_url:
            raise SessionError("无法连接到 Chrome 登录窗口。")
        ws = None
        try:
            ws = websocket.create_connection(
                ws_url,
                timeout=timeout,
                suppress_origin=True,
                http_no_proxy=["127.0.0.1", "localhost"],
                enable_multithread=False,
            )
            ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
            deadline = time.time() + timeout
            while time.time() < deadline:
                msg = json.loads(ws.recv())
                if msg.get("id") == 1:
                    if msg.get("error"):
                        raise SessionError(f"Chrome 调试接口错误：{msg['error'].get('message', msg['error'])}")
                    return msg.get("result") or {}
            raise SessionError("读取 Chrome 会话超时。")
        except SessionError:
            raise
        except Exception as exc:
            raise SessionError(f"无法读取 Chrome 会话：{exc}") from exc
        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass

    def read_cookie_header(self) -> str | None:
        """Return a Cookie header for moodle.scnu.edu.cn, or None if not logged in yet."""
        try:
            result = self._cdp("Network.getAllCookies")
        except SessionError:
            raise
        cookies = result.get("cookies") or []
        now = time.time()
        parts: list[str] = []
        names: set[str] = set()
        for c in cookies:
            if not isinstance(c, dict):
                continue
            domain = str(c.get("domain") or "").lower().lstrip(".")
            if domain != "moodle.scnu.edu.cn" and domain != "scnu.edu.cn" and not domain.endswith(".scnu.edu.cn"):
                continue
            expires = c.get("expires", -1)
            try:
                if float(expires) > 0 and float(expires) < now:
                    continue
            except (TypeError, ValueError):
                pass
            name = str(c.get("name") or "")
            value = str(c.get("value") or "")
            if not name or not value or name in names:
                continue
            # Only host cookies that are valid for the portal itself.
            if not (domain == "moodle.scnu.edu.cn" or domain == "scnu.edu.cn" or c.get("domain", "").startswith(".") and "moodle.scnu.edu.cn".endswith(domain)):
                continue
            if name == "MoodleSession" or domain == "moodle.scnu.edu.cn":
                parts.append(f"{name}={value}")
                names.add(name)
        if "MoodleSession" not in names:
            return None
        return "; ".join(parts)

    def close(self, *, timeout: float = 3.0) -> None:
        port = self.port
        if port and self._version(port):
            try:
                self._cdp("Browser.close", timeout=2.0)
            except Exception:
                pass
            deadline = time.time() + timeout
            while time.time() < deadline and self._version(port):
                time.sleep(0.15)
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._proc = None
        self.port = None
        try:
            self.state_file.unlink(missing_ok=True)
        except OSError:
            pass
