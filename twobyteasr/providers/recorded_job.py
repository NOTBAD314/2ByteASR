"""One paid chunk inside the existing owned cloud worker. Never retry a POST here."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import time
import wave
from urllib.parse import quote, unquote

from ..storage.durable import locked, put
from .cloud_http_post import post_streaming
from .response_json import loads


def clean_terms(terms, limit):
    if isinstance(terms, str):
        raise ValueError("请提供术语列表。")
    words = list(dict.fromkeys(v.strip() for v in terms or [] if v.strip()))
    if len(words) > limit:
        raise ValueError(f"该模型一次最多接受 {limit} 条术语。")
    return words


def timed(item, speaker=None, *, milliseconds=False):
    start, end = (("start_time", "end_time") if milliseconds else ("start", "end"))
    a, b = item.get(start), item.get(end)
    if not all(type(t) in (int, float) and math.isfinite(t) for t in (a, b)) or not 0 <= a <= b:
        raise ValueError("云端返回了缺失或无效的时间戳。")
    text = item.get("text")
    if not isinstance(text, str):
        raise ValueError("云端返回的字词缺少文本。")
    unit = 1000 if milliseconds else 1
    row = dict(text=text, start=a / unit, end=b / unit)
    if speaker is not None:
        row["speaker"] = str(speaker)
    return row


class Rejected(RuntimeError):
    """A submission was explicitly refused. A caller may later try again."""


def public_reason(value, key):
    """The provider's own words, short enough to show, without the key (whole, encoded or in part) or any address."""
    from .provider_diagnostics import redact_diagnostics
    text = " ".join(str(value or "").split())
    for form in {key, quote(key, safe=""), json.dumps(key)[1:-1]}:
        text = text.replace(form, "***")
    text = re.sub(r"https?(?::|%3A)\S+", "[链接]", text, flags=re.I)
    text = re.sub(r"[\w.+/=~-]{6,}", lambda found: "***" if found[0] in key else found[0], text)
    return redact_diagnostics(text)[:200]


def refusal(headers, body, key):
    """(code, message, trace id) of a reply that is not a result, from its headers or its small JSON body."""
    data = {}
    try:
        data = loads(body) if body.strip() else {}
    except (ValueError, RecursionError):
        pass
    code, message = headers.get("X-Api-Status-Code", ""), headers.get("X-Api-Message", "")
    if isinstance(data, dict):
        for part in (data, *(data.get(name) for name in ("header", "detail", "error"))):
            if isinstance(part, str):
                part = dict(message=part)
            if isinstance(part, dict):
                code = code or part.get("status") or part.get("code") or ""
                message = message or part.get("message") or ""
    trace = headers.get("X-Tt-Logid", "")
    code, trace = (str(v) if re.fullmatch(r"[\w.-]{1,80}", str(v)) and (len(str(v)) < 6 or str(v) not in key) else ""
                   for v in (code, trace))
    return code, public_reason(message, key) if isinstance(message, str) else "", trace


class RecordedJob:
    """``explain(status, code, message)`` turns a refusal into a ServiceProblem the window can show, or None."""

    def __init__(self, model, wav, key, params, checkpoint, cancel, timeout, explain=lambda status, code, message: None):
        if not isinstance(key, str) or not key.strip() or not key.isascii() or any(c.isspace() for c in key):
            raise ValueError("请检查 API Key。")
        self.path = Path(checkpoint)
        self.key = key
        self.cancel = cancel
        self.explain = explain
        if not math.isfinite(float(timeout)):
            raise ValueError("请设置有限的超时时间。")
        self.deadline = time.monotonic() + min(3600, float(timeout))
        self.check()
        if Path(wav).stat().st_size > 64 * 1024 * 1024:
            raise ValueError("请先将长音频切成较小的识别段。")
        with wave.open(str(wav), "rb") as f:
            if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (16000, 1, 2) or f.getnframes() < 1600:
                raise ValueError("需要至少 100 ms 的 16 kHz 单声道 PCM16 WAV。")
        self.audio = Path(wav).read_bytes()
        shape = json.dumps([model, params, key], sort_keys=True, ensure_ascii=False).encode()
        h = hashlib.sha256(shape)
        h.update(self.audio)
        self.identity = h.hexdigest()
        self.lock = locked(self.path, timeout=1.0)
        self.state = {}

    def __enter__(self):
        self.lock.__enter__()
        try:
            self.check()
            if self.path.exists():
                self.state = loads(self.path.read_bytes())
                self.safe(self.state)
                if not isinstance(self.state, dict) or self.state.get("identity") != self.identity:
                    raise RuntimeError("识别记录不匹配，已阻止重复提交。")
            return self
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise

    def __exit__(self, *exc):
        self.lock.__exit__(*exc)

    @property
    def done(self):
        return self.state.get("done")

    def safe(self, value):
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
        # A diagnostic may contain a URL-encoded nested request.
        for text in (payload, unquote(payload)):
            if (json.dumps(self.key)[1:-1] in text
                    or re.search(r'https?://[^\s"]*\?|(?:x-oss-signature|x-amz-signature)=', text, re.I)):
                raise ValueError("响应含敏感字段，拒绝保存。")
        return payload

    def save(self, **fields):
        new = dict(self.state, identity=self.identity, **fields)
        raw = self.safe(new).encode("utf8")
        put(self.path, raw)
        self.state = new

    def check(self):
        if self.cancel and self.cancel():
            raise InterruptedError("本地等待已取消，已提交的远端任务可能继续。")
        if time.monotonic() >= self.deadline:
            raise TimeoutError("本地等待超时，已提交的远端任务可能继续。")

    def pause(self, delay):
        until = time.monotonic() + delay
        while True:
            self.check()
            left = until - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(left, .1))

    def refused(self, kind, what, status, code, message, trace):
        """An error that says what the service said (2026-12-31: a 401 showed nothing but its number)."""
        said = "：".join(v for v in (code, message) if v)
        error = kind(f"{what}{'（' + said + '）' if said else ''}，未自动重发。{'请求编号 ' + trace if trace else ''}")
        error.status, error.code, error.problem = status, code, self.explain(status, code, message)
        return error

    def http(self, method, url, *, headers, wait_for_transcript=False, **kwargs):
        import requests

        self.check()
        left = max(.01, self.deadline - time.monotonic())
        args = dict(headers=headers, timeout=(min(left, 10), min(left, 180)),
                    allow_redirects=False, stream=True)
        try:
            if method == "POST":
                reply = post_streaming(url, check=self.check, **args, **kwargs)
            else:
                reply = requests.get(url, **args)
            with reply:
                status = reply.status_code
                if wait_for_transcript and status in (202, 404):
                    return "", None
                code = reply.headers.get("X-Api-Status-Code", "")
                body = bytearray()
                if not 200 <= status < 300:
                    try:
                        for piece in reply.iter_content(4096):
                            body.extend(piece)
                            if len(body) > 16384:
                                break
                    except Exception:
                        pass  # The status alone is still an answer.
                    self.said = refusal(reply.headers, bytes(body[:16384]), self.key)
                else:
                    self.said = refusal(reply.headers, b"", self.key)
                    for piece in reply.iter_content(65536):
                        # Finish an accepted sync reply before acting on a late local cancel.
                        if len(body) + len(piece) > 32 * 1024 * 1024 or time.monotonic() >= self.deadline:
                            raise TimeoutError()
                        body.extend(piece)
        except Exception:
            self.check()
            raise RuntimeError("云端网络异常，未自动重发。请核查已有任务。") from None
        if not 200 <= status < 300:
            error = Rejected if status in (400, 401, 403, 413, 415, 422, 429) else RuntimeError
            raise self.refused(error, f"云端识别 HTTP {status}", status, *self.said)
        try:
            data = loads(body) if body.strip() else {}
            if not isinstance(data, dict):
                raise ValueError()
            # Reject reflected credentials and signed URLs, even in a success envelope.
            self.safe(data)
            return code, data
        except Exception:
            raise RuntimeError("云端响应格式异常或含敏感字段，已拒绝保存。") from None
