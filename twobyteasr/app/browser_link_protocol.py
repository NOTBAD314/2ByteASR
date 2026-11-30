"""Wire format for the browser helper. Secrets never enter launch arguments."""
from __future__ import annotations

import json
import re
import struct
import time
from urllib.parse import parse_qs, urlsplit

from ..media.link_authorization import from_browser
from ..media.link_catalog import BILIBILI_HOSTS, YOUTUBE_HOSTS, media_url

HOST_NAME = "org.twobyteasr.helper"
PROTOCOL_VERSION = 2
REQUEST_MAX_AGE = 60
NATIVE_LIMIT = 64 * 1024
LEGACY_MODES = {"both", "subtitles", "recognize"}
MODES = LEGACY_MODES | {"video", "audio"}
PING_BROWSERS = {"Chrome", "Edge", "Brave", "Firefox"}


class UnsupportedProtocol(ValueError):
    pass


def browser_video_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 4096:
        raise ValueError("视频链接无效。")
    parsed = urlsplit(value)
    if any(key.casefold() in {"cookie", "cookies", "set-cookie"} for key in parse_qs(parsed.query, keep_blank_values=True)):
        raise ValueError("请通过助手授权传递 Cookie。")
    host = parsed.hostname or ""
    permitted_aliases = YOUTUBE_HOSTS | BILIBILI_HOSTS | {"b23.tv"}
    if host not in permitted_aliases and any(
            marker in host for marker in ("youtube.com.", "youtu.be.", "bilibili.com.", "b23.tv.")):
        raise ValueError("视频域名无效。")
    return media_url(value)


def validate(data, *, allow_ping=False):
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        raise ValueError("助手消息无效。")
    version = data["version"]
    if version not in {1, PROTOCOL_VERSION}:
        raise UnsupportedProtocol("助手协议版本不相容。")
    if allow_ping and data.get("action") == "ping" and set(data) <= {"version", "action", "browser"}:
        browser = data.get("browser")
        reply = {"version": version, "action": "ping"}
        if browser is None:
            return reply
        if isinstance(browser, str) and browser in PING_BROWSERS:
            return {**reply, "browser": browser}
        raise ValueError("助手操作无效。")
    expected = {"version", "action", "url", "mode", "cookies"}
    receipt = {}
    if version == PROTOCOL_VERSION:
        expected |= {"request_id", "issued_at"}
        request_id, issued_at = data.get("request_id"), data.get("issued_at")
        now = time.time()
        if (not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id)
                or type(issued_at) is not int or not -5 <= now - issued_at <= REQUEST_MAX_AGE):
            raise ValueError("助手请求已过期或编号无效。")
        receipt = {"request_id": request_id, "issued_at": issued_at}
    modes = MODES if version == PROTOCOL_VERSION else LEGACY_MODES
    if (data.get("action") != "download" or set(data) - expected
            or not isinstance(data.get("mode"), str) or data["mode"] not in modes):
        raise ValueError("助手操作无效。")
    url = browser_video_url(data.get("url"))
    clean = dict(version=version, action="download", url=url, mode=data["mode"], **receipt)
    if "cookies" in data:
        target = urlsplit(url)
        if target.scheme != "https" or target.netloc not in {"www.youtube.com", "www.bilibili.com"}:
            raise ValueError("此网站尚未接入助手授权。")
        from_browser(url, data["cookies"])
        clean["cookies"] = data["cookies"]
    return clean


def public_protocol(value):
    match = re.fullmatch(r"2byteasr://video/([A-Za-z0-9_-]{11})(?:\?mode=(both|subtitles|recognize))?", value)
    if not match:
        raise ValueError("助手链接无效。")
    return validate(dict(version=1, action="download", url="https://www.youtube.com/watch?v=" + match[1],
                         mode=match[2] or "both"))


def _read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError()
        data.extend(chunk)
    return data


def serve(source, sink, deliver):
    """One bounded message per browser-launched process."""
    try:
        size = struct.unpack("<I", _read_exact(source, 4))[0]
        if not 1 <= size <= NATIVE_LIMIT:
            raise ValueError("助手消息超过大小限制。")
        message = validate(json.loads(_read_exact(source, size)), allow_ping=True)
        result = deliver(message)
    except UnsupportedProtocol:
        result = {"ok": False, "code": "incompatible", "protocol": PROTOCOL_VERSION}
    except (EOFError, TypeError, ValueError, RecursionError):
        result = {"ok": False, "code": "invalid_message"}
    except (OSError, RuntimeError):
        result = {"ok": False, "code": "desktop_unavailable"}
    reply = json.dumps(result, separators=(",", ":")).encode("ascii")
    sink.write(struct.pack("<I", len(reply)) + reply)
    sink.flush()
