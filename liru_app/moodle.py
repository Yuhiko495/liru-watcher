"""砺儒云（Moodle）会话、课程目录与视频进度协议客户端。

只使用当前用户已登录的会话进行同源请求，不处理统一身份认证密码。
"""

from __future__ import annotations

import html as html_lib
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

DEFAULT_BASE = "https://moodle.scnu.edu.cn"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)


class MudError(RuntimeError):
    """Base error for this module."""


class AuthError(MudError):
    """Session is absent, expired or rejected by the server."""


class ApiError(MudError):
    """Moodle returned an unexpected application-level response."""


class NetworkError(MudError):
    """Network or HTTP transport failed after retries."""


class MoodleClient:
    """A small, dependency-light client for the endpoints used by Lilu."""

    def __init__(
        self,
        cookie: str,
        base_url: str = DEFAULT_BASE,
        *,
        timeout: float = 25.0,
        retries: int = 3,
        opener: urllib.request.OpenerDirector | None = None,
    ):
        self.cookie = cookie.strip()
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = max(1, retries)
        self.sesskey: str | None = None
        self.user_id: int | None = None
        self._opener = opener or urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        )
        self._local = threading.local()

    # ------------------------------------------------------------------ HTTP
    def _request(
        self,
        path_or_url: str,
        *,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        send_cookie: bool = True,
        timeout: float | None = None,
        retries: int | None = None,
    ) -> tuple[int, str, dict[str, str], str]:
        url = urllib.parse.urljoin(self.base + "/", path_or_url)
        hdrs = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        if send_cookie:
            hdrs["Cookie"] = self.cookie
        if headers:
            hdrs.update(headers)
        attempts = max(1, retries if retries is not None else self.retries)
        last: Exception | None = None
        for attempt in range(attempts):
            req = urllib.request.Request(url, data=data, headers=hdrs)
            try:
                with self._opener.open(req, timeout=timeout or self.timeout) as resp:
                    raw = resp.read()
                    charset = resp.headers.get_content_charset() or "utf-8"
                    return (
                        resp.status,
                        resp.geturl(),
                        {k.lower(): v for k, v in resp.headers.items()},
                        raw.decode(charset, "replace"),
                    )
            except urllib.error.HTTPError as exc:
                raw = exc.read()
                charset = exc.headers.get_content_charset() or "utf-8"
                text = raw.decode(charset, "replace")
                if exc.code in (408, 425, 429, 500, 502, 503, 504) and attempt + 1 < attempts:
                    last = exc
                    time.sleep(0.8 * (attempt + 1))
                    continue
                return exc.code, exc.geturl(), {k.lower(): v for k, v in exc.headers.items()}, text
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last = exc
                if attempt + 1 < attempts:
                    time.sleep(0.8 * (attempt + 1))
                    continue
        raise NetworkError(f"网络请求失败：{last}")

    def get(self, path_or_url: str, *, allow404: bool = False) -> tuple[int, str, str]:
        status, final_url, _, text = self._request(
            path_or_url, headers={"Accept": "text/html,application/xhtml+xml"}
        )
        parsed = urllib.parse.urlparse(final_url)
        if "/login/" in parsed.path or parsed.path.endswith("/login/index.php"):
            raise AuthError("登录会话已过期，请重新登录砺儒云。")
        if status == 404 and allow404:
            return status, final_url, text
        if status >= 400:
            raise NetworkError(f"GET {parsed.path} 返回 HTTP {status}")
        return status, final_url, text

    # --------------------------------------------------------------- session
    def init(self) -> "MoodleClient":
        """Validate the session and capture a fresh ``sesskey``."""
        _, _, html = self.get("/my/courses.php")
        cfg_match = re.search(r"M\.cfg\s*=\s*(\{.*?\});\s*var yui", html, re.S)
        if not cfg_match:
            raise ApiError("砺儒云页面结构异常，无法读取会话信息。")
        try:
            cfg = json.loads(cfg_match.group(1))
        except json.JSONDecodeError as exc:
            raise ApiError("砺儒云会话信息格式异常。") from exc
        user_id = int(cfg.get("userId") or 0)
        sesskey = str(cfg.get("sesskey") or "")
        # Moodle's built-in guest account has userId=1 and still exposes a
        # sesskey.  Its page keeps the guest notice (class="logininfo").
        # A stale Chrome cookie therefore looks authenticated unless guest
        # sessions are rejected explicitly; accepting one makes the login
        # worker close the helper window and breaks the following refresh.
        guest_notice = re.search(
            r'class=["\'][^"\']*\blogininfo\b[^"\']*["\'][^>]*>\s*[^<]*(?:访客|guest)',
            html,
            re.I,
        )
        if not user_id or not sesskey or user_id <= 1 or guest_notice:
            raise AuthError("当前不是有效的登录会话。")
        self.user_id = user_id
        self.sesskey = sesskey
        return self

    # ------------------------------------------------------------------- AJAX
    def call(
        self,
        method: str,
        args: dict[str, Any] | None = None,
        *,
        info: str | None = None,
    ) -> Any:
        if not self.sesskey:
            raise RuntimeError("请先调用 init()")
        url = (
            f"{self.base}/lib/ajax/service.php?sesskey={urllib.parse.quote(self.sesskey)}"
            f"&timestamp={int(time.time() * 1000)}&info={urllib.parse.quote(info or method)}"
        )
        body = json.dumps(
            [{"index": 0, "methodname": method, "args": args or {}}],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        status, final_url, _, text = self._request(
            url,
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{self.base}/my/courses.php",
            },
        )
        if "/login/" in urllib.parse.urlparse(final_url).path:
            raise AuthError("登录会话已过期，请重新登录砺儒云。")
        if status >= 400:
            raise NetworkError(f"{method} 返回 HTTP {status}")
        try:
            parsed = json.loads(text)
            item = parsed[0]
        except (ValueError, IndexError, TypeError) as exc:
            if "<!DOCTYPE" in text[:500].upper() or "<HTML" in text[:500].upper():
                raise AuthError("会话已失效（接口返回了登录页面）。") from exc
            raise NetworkError(f"{method} 返回了无法解析的数据。") from exc
        if item.get("error"):
            exc_obj = item.get("exception") or {}
            code = str(exc_obj.get("errorcode") or "")
            msg = str(exc_obj.get("message") or "未知错误")
            if code in {
                "invalidtoken", "servicerequireslogin", "requireslogin", "sessionerror",
                "usernotloggedin", "invalidlogin",
            } or "login" in code.lower():
                raise AuthError("登录会话已失效，请重新登录砺儒云。")
            raise ApiError(f"Moodle 接口错误（{code}）：{msg}")
        if "data" not in item:
            raise ApiError(f"{method} 响应缺少 data。")
        return item["data"]

    # -------------------------------------------------------------- catalogue
    def get_enrolled_courses(self) -> list[dict[str, Any]]:
        """List every enrolled course, following Moodle's offset paging."""
        result: list[dict[str, Any]] = []
        seen: set[int] = set()
        offset = 0
        for _ in range(60):
            data = self.call(
                "core_course_get_enrolled_courses_by_timeline_classification",
                {
                    "offset": offset,
                    "limit": 0,
                    "classification": "all",
                    "sort": "fullname",
                    "customfieldname": "",
                    "customfieldvalue": "",
                },
            )
            courses = data.get("courses") or []
            if not courses:
                break
            for c in courses:
                try:
                    cid = int(c["id"])
                except (KeyError, TypeError, ValueError):
                    continue
                if cid in seen:
                    continue
                seen.add(cid)
                result.append(c)
            next_offset = int(data.get("nextoffset") or 0)
            if next_offset <= offset or not courses:
                break
            offset = next_offset
        return result

    def get_course_state(self, course_id: int) -> dict[str, Any]:
        """Complete section/module map from the course format web service."""
        data = self.call("core_courseformat_get_state", {"courseid": int(course_id)})
        if isinstance(data, str):
            try:
                state = json.loads(data)
            except json.JSONDecodeError as exc:
                raise ApiError("课程结构数据格式异常。") from exc
        elif isinstance(data, dict):
            state = data
        else:
            raise ApiError("课程结构数据类型异常。")
        if not isinstance(state, dict):
            raise ApiError("课程结构数据格式异常。")
        state.setdefault("section", [])
        state.setdefault("cm", [])
        return state

    # -------------------------------------------------------------- video page
    def fetch_view(self, cmid: int) -> str:
        _, _, html = self.get(f"/mod/fsresource/view.php?id={int(cmid)}")
        return html

    def fetch_text(self, url: str, *, timeout: float = 20.0) -> str:
        """Fetch a signed HLS playlist without logging its URL or token."""
        status, _, _, text = self._request(
            url,
            headers={"Accept": "*/*", "Referer": self.base + "/"},
            send_cookie=False,
            timeout=timeout,
            retries=2,
        )
        if status >= 400:
            raise NetworkError(f"媒体播放列表返回 HTTP {status}")
        return text

    def set_time(
        self,
        cmid: int,
        fsresourceid: int,
        seconds: int,
        *,
        finish: int,
        progress: float,
        unique: str,
    ) -> dict[str, Any]:
        if not self.sesskey:
            raise RuntimeError("请先调用 init()")
        url = (
            f"{self.base}/lib/ajax/service.php?timestamp={int(time.time() * 1000)}"
            f"&sesskey={urllib.parse.quote(self.sesskey)}&info=mod_fsresource_set_time"
        )
        body = json.dumps(
            [{
                "index": 0,
                "methodname": "mod_fsresource_set_time",
                "args": {
                    "fsresourceid": int(fsresourceid),
                    "time": int(seconds),
                    "finish": int(finish),
                    "progress": progress,
                    "unique": unique,
                },
            }],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        status, final_url, _, text = self._request(
            url,
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{self.base}/mod/fsresource/view.php?id={int(cmid)}",
            },
            # POST retries reuse the same unique id, so a retry is idempotent
            # as far as duplicate-report handling is concerned.
            retries=2,
        )
        if "/login/" in urllib.parse.urlparse(final_url).path:
            raise AuthError("登录会话已过期，请重新登录砺儒云。")
        if status >= 400:
            raise NetworkError(f"进度上报返回 HTTP {status}")
        try:
            item = json.loads(text)[0]
        except (ValueError, IndexError, TypeError) as exc:
            raise NetworkError("进度上报返回了无法解析的数据。") from exc
        if item.get("error"):
            exc_obj = item.get("exception") or {}
            code = str(exc_obj.get("errorcode") or "")
            msg = str(exc_obj.get("message") or "")
            if code in {"invalidtoken", "servicerequireslogin", "requireslogin", "sessionerror"}:
                raise AuthError("登录会话已失效，请重新登录砺儒云。")
            raise ApiError(f"进度上报失败（{code}）：{msg}")
        data = item.get("data")
        if not isinstance(data, dict):
            raise ApiError("进度上报响应缺少 data。")
        return data


# ---------------------------------------------------------------------------
# Pure parsers (also covered by unit tests)
# ---------------------------------------------------------------------------

def strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_view(html: str, cmid: int | None = None) -> dict[str, Any]:
    """Parse a ``mod_fsresource/view.php`` document.

    Video resources contain a ``playerdata`` object. Non-video fsresource
    modules (PPTX, DOCX, XLSX, ...) contain an iframe instead.
    """
    result: dict[str, Any] = {
        "cmid": int(cmid) if cmid is not None else None,
        "title": None,
        "has_player": False,
        "fsresourceid": None,
        "sources": {},
        "progress": None,
        "watched": None,
        "completion": None,
        "tracked": False,
        "required_percent": 100.0,
    }
    title_m = re.search(r'<h1[^>]*class="[^"]*fsresource-media-title[^"]*"[^>]*>(.*?)</h1>', html, re.S)
    if title_m:
        result["title"] = strip_tags(title_m.group(1))
    def grab(pattern: str) -> str | None:
        m = re.search(pattern, html, re.S)
        return strip_tags(m.group(1)) if m else None
    raw_progress = grab(r'class="[^"]*num-bfjd[^"]*"[^>]*>\s*(?:<span[^>]*>)?\s*([^<]+)')
    raw_watched = grab(r'class="[^"]*num-gksc[^"]*"[^>]*>\s*(?:<span[^>]*>)?\s*([^<]+)')
    if raw_progress is not None:
        try:
            result["progress"] = float(raw_progress.replace("%", "").strip())
        except ValueError:
            result["progress"] = None
    if raw_watched is not None:
        m = re.search(r"-?\d+(?:\.\d+)?", raw_watched)
        if m:
            result["watched"] = int(float(m.group(0)))
    completion = grab(r'class="[^"]*tips-completion[^"]*"[^>]*>(.*?)</span>')
    if completion is not None:
        result["completion"] = completion
        result["tracked"] = True
    req_m = re.search(r"需要达到[^<]*<span[^>]*>\s*([0-9.]+)\s*%", html)
    if not req_m:
        req_m = re.search(r"需要达到\s*([0-9.]+)\s*%", html)
    if req_m:
        try:
            result["required_percent"] = float(req_m.group(1))
        except ValueError:
            pass

    pos = html.find("var playerdata")
    if pos < 0:
        return result
    part = html[pos : pos + 7000]
    if not re.search(r"var\s+playerdata\s*=", part):
        return result
    result["has_player"] = True
    fsv = re.search(r"'fsresourceid'\s*:\s*(\d+)", part)
    if fsv:
        result["fsresourceid"] = int(fsv.group(1))
    # Playerdata is a JS object literal. `source` is a JSON-encoded string and
    # is normally followed by `'width'`; tolerate other following keys too.
    src_m = re.search(r"'source'\s*:\s*'(.*?)'\s*(?=,\s*'|\s*\})", part, re.S)
    if src_m:
        try:
            sources = json.loads(src_m.group(1).replace("\\/", "/").replace('\\"', '"'))
            if isinstance(sources, dict):
                result["sources"] = {str(k): str(v) for k, v in sources.items() if isinstance(v, str) and v}
        except (ValueError, TypeError):
            result["sources"] = {}
    return result


def is_done(parsed: dict[str, Any]) -> bool:
    """Platform completion when tracked, otherwise displayed 100% progress."""
    if parsed.get("tracked"):
        return parsed.get("completion") == "已完成"
    return float(parsed.get("progress") or 0.0) >= 100.0


def m3u8_duration(text: str) -> float:
    """Sum EXTINF values; playlists here are single-rendition media playlists."""
    return round(sum(float(x) for x in re.findall(r"#EXTINF:\s*([0-9.]+)", text)), 3)


def playlist_variant(text: str, base_url: str) -> str | None:
    """If ``text`` is a master playlist, return its first variant URL."""
    if "#EXT-X-STREAM-INF" not in text:
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
            return urllib.parse.urljoin(base_url, lines[i + 1])
    return None
