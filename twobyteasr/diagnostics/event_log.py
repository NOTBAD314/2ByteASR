"""Versioned local diagnostic events. No Qt, model imports or network access.

The producer only copies the fields and enqueues them (no regex, no JSON on the
calling thread). One writer thread scrubs, serializes and appends batches to
events.jsonl, and owns rotation and snapshot barriers. The human-readable log
is rendered from those rows only when a support bundle is exported. Payloads
never carry subtitle bodies; explicit content attachments live in the report UI.
"""
from __future__ import annotations

from collections import Counter, deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache
import base64
import hashlib
import zlib
import hmac
import itertools
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import traceback
from urllib.parse import urlsplit
import uuid

FORMAT_VERSION = 1
MAX_EVENT_BYTES = 16 * 1024
FILE_BYTES = 2 * 1024 * 1024
SEGMENTS = 6
RETENTION_DAYS = 14
TOTAL_BYTES = 200 * 1024 * 1024
_CONTEXT = ContextVar("diagnostic_context", default={})
_FALLBACK_SALT = secrets.token_bytes(32)
_TOKEN = re.compile(r"(?i)(?:\b(?:sk|sk-proj|sk-ant|xai|ghp|gho|github_pat|glpat|gsk)[-_][A-Za-z0-9_-]{5,}|\b(?:AIza|LTAI|ya29\.)[A-Za-z0-9_.-]{10,}|\beyJ[A-Za-z0-9_.-]{16,})")
_SECRET = re.compile(r'''(?ix)(["']?(?:authorization|proxy-authorization|cookie|set-cookie|api[_-]?key|access[_-]?key(?:id|secret)?|(?:access|refresh|id)?[_-]?token|password|passwd|secret|signature|x-amz-signature)["']?\s*[:=]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;}]+)''')
_PRIVATE_KEY = re.compile(r"(?i)(?:^|_)(?:text|preedit|commit_string|secret|token|password|api_key|access_key|subscription_key|private_key|client_secret|body|messages|content|prompt|response_body|raw_response|payload|cookie|authorization|description)(?:_|$)")
_SECRET_ALIASES = {"apikey","xapikey","accesstoken","refreshtoken","idtoken","authtoken",
                   "sessiontoken","proxyauthorization","proxycredentials","proxypassword",
                   "clientsecret","privatekey","secretkey","accesskey","accesskeyid","accesskeysecret",
                   "subscriptionkey","ocpapimsubscriptionkey","setcookie"}
_PRIVATE_HEADER_LINE = re.compile(r'''(?im)((?:proxy[-_]?authorization|authorization|set[-_]?cookie|cookie)["']?\s*[:=]\s*)[^\r\n]*''')
_PUBLIC_HEADERS = {"contenttype","contentlength","requestid","xrequestid","xmsrequestid",
                   "xamznrequestid","xcorrelationid","traceparent","date","retryafter"}
_PLAIN = re.compile(r"[^\s:=/\\@]*")
_PATH = re.compile(r'''(?i)(?:[a-z]:[\\/]|\\\\)[^\r\n"<>|]*|(?<![\w:])/(?:home|Users|tmp|var|mnt|media|opt)/[^\r\n"<>|]*''')
_LABELS = {
    "window.motion": "窗口移动与位置修正",
    "session.start": "診斷會話開始", "session.end": "診斷會話結束",
    "operation.start": "開始操作", "operation.end": "操作結束",
    "command.received": "收到應用程式命令", "command.result": "命令處理結果",
    "data.begin": "開始修改工程資料", "data.commit": "工程資料已提交",
    "data.rollback": "資料驗證失敗，已回復", "view.applied": "畫面已套用資料變化",
    "view.failed": "資料已提交，但畫面更新失敗", "view.snapshot": "畫面狀態快照",
    "problem.marked": "使用者標記事發時間", "background.start": "背景任務開始",
    "background.result": "背景結果歸屬判定", "project.open": "開啟工程",
    "project.save": "儲存工程", "project.loaded": "工程資料載入完成",
    "player.command": "播放器命令", "player.state": "播放器狀態改變",
    "ai.validation": "AI 資料檢查與後續處置", "process.start": "子程序啟動",
    "process.end": "子程序結束", "process.failure": "子程序失敗",
    "python.exception": "Python 例外", "thread.exception": "背景執行緒例外",
    "async.exception": "非同步任務例外", "qt.message": "Qt 診斷訊息",
    "diagnostics.loss": "診斷記錄有截斷或遺失", "diagnostics.mode": "詳細診斷模式改變",
    "export.start": "開始匯出診斷包", "export.end": "診斷包匯出結束",
    "timing.validation": "時間範圍檢查", "translation.links": "原文與譯文關聯變化",
    "project.saved": "工程已完成原子寫入", "player.intent": "收到播放／暫停意圖",
    "report.dialog": "問題回報窗口狀態", "diagnostics.observer": "部分診斷上下文無法取得",
}
_ACTIONS={"cue.select":"選取字幕","cue.add":"新增字幕","cue.edit":"修改字幕","cue.merge_pair":"合併字幕",
          "cue.split":"拆分字幕","cue.delete":"刪除字幕","cue.ripple_qw":"Q／W 邊界操作","cue.drag_commit":"拖動／修剪字幕",
          "project.load":"讀取工程","project.save":"儲存工程","project.save_revision":"寫入工程快照",
          "view.refresh":"刷新工作台","subtitle.export":"匯出字幕","subtitle.export_readback":"回讀檢查字幕",
          "player.play_pause":"播放／暫停","player.seek":"定位播放位置"}
_RESULTS={"started":"開始","completed":"完成","failed":"失敗","cancelled":"取消","skipped":"跳過",
          "not_run":"未執行","waiting":"等待","unknown":"未知","observed":"已記錄","accepted":"接納",
          "partial":"部分完成","received":"已收到"}
_FREQUENT_COMMANDS = {"player.state", "player.seek", "player.toggle", "play_pause", "forward",
                      "backward", "cue.deselect"}
_ROUTINE_POSITION = {"cached_video_frame", "local_pause_state",
                     "heartbeat", "property_change"}
_HOT_PLAYBACK = {"MEDIA_CLOCK_POSITION", "POSITION_MUTATION", "AUDIO_SYNC_FORWARD",
                 "audio.endpoint.lifecycle", "player.ipc", "player.command",
                 "player.state", "player.intent"}
_SAMPLED = {"INPUT_RECEIVED", "INPUT_PAINT", "INPUT_METHOD_QUERY", "STUDIO_STATE", "GC_PAUSE",
            "PLAYHEAD", "PLAYBACK_TICK", "POSITION_CHANGED", "TIMELINE_PAINT"}
_BOUNDARIES={'operation.start','operation.end','data.begin','data.commit','data.rollback','view.failed',
             'project.loaded','project.saved','problem.marked','background.start','background.result','session.start','session.end'}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


_COUNT_SUFFIXES = ("_count", "_characters", "_bytes", "_included", "_tokens")
_OMITTED_KEYS = {"message", "error", "error_message", "stderr", "stdout", "command", "original_command", "args",
                 "request", "response", "reason_text", "speaker_name", "project_name", "label", "window_title", "title"}
_PROJECT_KEYS = {"project_id", "origin_project_id", "current_project_id", "source_project_id"}
_HASH_KEYS = {"snapshot_hash", "text_hash", "source_text_hash", "cue_digest", "caption_hash"}


class Sanitizer:
    def __init__(self, salt=None):
        self.salt = salt or _FALLBACK_SALT
        self._key_cache = {}
        # 2026-11-19: what a field name means and what a short text becomes are worked out once
        # and remembered. Both depend only on the name / the text (and this salt). Scrubbing a
        # record spent most of its time normalizing the same few hundred names and re-running
        # every pattern over the same short values ("INFO", "MainThread", ...).
        self._info_cache = {}
        self._string_cache = {}

    def _key_info(self, key):
        """What a field name means to ``clean``: (a count, headers, never kept, a project id, a
        content hash, a path)."""
        normal = str(key).casefold().replace("-", "_").replace(".", "_").replace(" ", "_")
        info = (normal.endswith(_COUNT_SUFFIXES),
                "headers" in normal,
                bool(_PRIVATE_KEY.search(normal) or normal.replace("_", "") in _SECRET_ALIASES or normal in _OMITTED_KEYS),
                normal in _PROJECT_KEYS,
                normal in _HASH_KEYS,
                normal.endswith("path") or normal in {"file", "filename"})
        if type(key) is str:
            if len(self._info_cache) >= 8192: self._info_cache.clear()
            self._info_cache[key] = info
        return info

    def key(self, value):
        value=str(value)
        cached=self._key_cache.get(value)
        if cached is not None:return cached
        cleaned=self.string(value)[:100]
        # A Studio session uses ~730 field names (2026-10-28 log); at 256 the
        # cache was wiped every few hundred events and each name re-ran
        # every redaction pattern on the GUI thread.
        if len(self._key_cache)>=4096:self._key_cache.clear()
        self._key_cache[value]=cleaned
        return cleaned

    def alias(self, value, kind="path"):
        if not value:
            return None
        value = str(value)
        if re.fullmatch(r"(?:project|path|source|fingerprint)-[a-f0-9]{16}(?:\.[a-z0-9]{1,10})?", value):
            return value
        digest = hmac.new(self.salt, value.replace("\\", "/").encode("utf8", "replace"), hashlib.sha256).hexdigest()[:16]
        ext = ""
        if kind in {"path", "source"}:
            match = re.search(r"(\.[a-zA-Z0-9]{1,10})$", value)
            if match:
                ext = match[1].lower()
        return kind + "-" + digest + ext

    def string(self, value):
        if type(value) is str and len(value) <= 96:
            cached = self._string_cache.get(value)
            if cached is None:
                cached = self._string(value)
                if len(self._string_cache) >= 16384: self._string_cache.clear()
                self._string_cache[value] = cached
            return cached
        return self._string(value)

    def _string(self, value):
        value = str(value)[:12000]
        if _PLAIN.fullmatch(value):
            # Without whitespace, ':', '=', '/', '\\' or '@' no header, URL,
            # path, e-mail or key=value pattern below can match; only a bare
            # token can.
            return _TOKEN.sub("<credential>", value)[:2000]
        for _ in range(3):
            value = value.replace('\\"', '"').replace("\\'", "'")
        # KEY-{5}: same pattern, written so a scan for committed private keys does not flag it.
        value = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-{5}.*?(?:-----END [^-]*PRIVATE KEY-{5}|$)", "<credential>", value, flags=re.S)
        value = _PRIVATE_HEADER_LINE.sub(r"\1<credential>", value)
        value = re.sub(r"(?i)\bBearer\s+[^\s,'\";]+", "Bearer <credential>", value)
        value = _TOKEN.sub("<credential>", value)
        value = _SECRET.sub(r"\1<credential>", value)
        def url(match):
            try:
                return (urlsplit(match[0]).scheme + "://" + (urlsplit(match[0]).hostname or "unknown") + "/<redacted>")
            except ValueError:
                return "<url>"
        value = re.sub(r"(?i)https?://[^\s<>\"']+", url, value)
        value = _PATH.sub(lambda m: self.alias(m[0].strip(), "path"), value)
        value = re.sub(r"[\w.+-]+@[\w.-]+\.\w+", "<email>", value)
        return value[:2000]

    def clean(self, value, key="", depth=0):
        if depth > 8:
            return "<depth-limit>"
        info = self._info_cache.get(key) if type(key) is str else None
        if info is None:
            info = self._key_info(key)
        countish, headers, omitted, project, fingerprint, pathish = info
        if countish and isinstance(value,(int,float,bool)):
            return value if not isinstance(value,float) or math.isfinite(value) else None
        if headers:
            def header_value(name, item):
                flat=re.sub(r"[^a-z0-9]","",str(name).casefold())
                return self.clean(item,"",depth+1) if flat in _PUBLIC_HEADERS else "<omitted>"
            if isinstance(value,dict):
                result={self.key(k):header_value(k,v) for k,v in itertools.islice(value.items(),80)}
                if len(value)>80:result["_omitted_headers"]=len(value)-80
                return result
            if isinstance(value,(list,tuple)):
                result=[]
                for item in value[:64]:
                    if isinstance(item,dict):
                        name=item.get("key") or item.get("name")
                        result.append({"name":self.string(name),"value":header_value(name,item.get("value"))})
                    elif isinstance(item,(list,tuple)) and len(item)==2:
                        result.append({"name":self.string(item[0]),"value":header_value(item[0],item[1])})
                    else:result.append("<omitted>")
                if len(value)>64:result.append({"_omitted_items":len(value)-64})
                return result
            return None if value is None else "<omitted>"
        if omitted:
            return "<omitted>"
        if project:
            return self.alias(value, "project")
        if fingerprint:
            return self.alias(value, "fingerprint")
        # The plain types first (nearly every value); the rules and their order are the ones below.
        kind = type(value)
        if kind is str:
            return self.alias(value, "path") if pathish else self.string(value)
        if value is None or kind is int or kind is bool:
            return value
        if kind is float:
            return value if math.isfinite(value) else None
        if kind is dict:
            return self._clean_mapping(value, depth)
        if kind is list:
            return self._clean_items(value, depth)
        if isinstance(value, (Path, os.PathLike)) or (isinstance(value, str) and pathish):
            return self.alias(value, "path")
        if isinstance(value, dict):
            return self._clean_mapping(value, depth)
        if isinstance(value, (list, tuple, deque, set, frozenset)):
            return self._clean_items(value, depth)
        if isinstance(value, str):
            return self.string(value)
        if isinstance(value, (bool, int)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        return type(value).__name__

    def _clean_mapping(self, value, depth):
        # Some transports expose headers/parameters as {name|key, value}
        # records instead of a mapping keyed by the actual header name.
        value_key=value.get("key") or value.get("name")
        if "value" in value:
            for candidate in (value.get("key"),value.get("name")):
                if not isinstance(candidate,str):continue
                normalized=candidate.casefold().replace("-","_").replace(".","_").replace(" ","_")
                if _PRIVATE_KEY.search(normalized) or normalized.replace("_","") in _SECRET_ALIASES:
                    value_key=candidate
                    break
        result = {self.key(k): self.clean(v, value_key if k=="value" and isinstance(value_key,str) else str(k), depth+1)
                  for k, v in itertools.islice(value.items(), 80)}
        if len(value) > 80:
            result["_omitted_fields"] = len(value)-80
        return result

    def _clean_items(self, value, depth):
        result = [self.clean(v, "", depth+1) for v in itertools.islice(iter(value), 64)]
        if len(value) > 64:
            result.append({"_omitted_items": len(value)-64})
        return result


def exception_info(exc):
    """No locals/source lines/arbitrary exception bodies (may contain subtitles)."""
    chain, seen = [], set()
    while exc is not None and id(exc) not in seen and len(chain) < 6:
        seen.add(id(exc))
        frames = []
        for f in traceback.extract_tb(exc.__traceback__)[-24:]:
            normalized = f.filename.replace("\\", "/")
            location = "twobyteasr/" + normalized.split("/twobyteasr/", 1)[1] if "/twobyteasr/" in normalized else Path(normalized).name
            frames.append(dict(module=location, line=f.lineno, function=f.name))
        chain.append(dict(type=type(exc).__name__, errno=getattr(exc, "errno", None),
                          frames=frames, detail="例外正文預設排除；依錯誤代碼與檢查欄位定位"))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return {"chain": chain}


def current_context():
    return dict(_CONTEXT.get())


@contextmanager
def context(**fields):
    token = _CONTEXT.set({**_CONTEXT.get(), **fields})
    try:
        yield
    finally:
        _CONTEXT.reset(token)


@lru_cache(maxsize=1)
def _diagnostics_module():
    from . import editor_diagnostics
    return editor_diagnostics


def recorder():
    return _diagnostics_module()._INSTANCE


def emit(event_name, *, level="INFO", result="observed", message=None, **fields):
    instance = recorder()
    if instance is not None:
        instance.record(event_name, dict(level=level, result=result, **fields), message=message)


@contextmanager
def operation(action, *, module="studio", **fields):
    operation_id = "op-" + uuid.uuid4().hex[:16]
    parent = _CONTEXT.get().get("operation_id")
    started = time.perf_counter()
    details = {"action": action, "module": module, "parent_operation_id": parent, **fields}
    with context(operation_id=operation_id, **{k: v for k,v in fields.items() if k in {"project_id", "task_id", "revision_before", "source"}}):
        emit("operation.start", result="started", **details)
        outcome = {"result": "completed"}
        try:
            yield outcome
        except BaseException as exc:
            outcome.update(result="failed", exception=exception_info(exc))
            raise
        finally:
            elapsed = round((time.perf_counter()-started)*1000, 3)
            emit("operation.end", level="ERROR" if outcome["result"] == "failed" else "WARN" if elapsed > 250 else "INFO",
                 **details, **outcome, duration_ms=elapsed, slow=elapsed > 250)


def readable(row):
    return (f"{row['time']} [{row['level']}] {row['message']} · {_ACTIONS.get(row.get('action'),row.get('action') or row['event_name'])} · {_RESULTS.get(row['result'],row['result'])}"
            f" · {row.get('operation_id') or '—'} · {row.get('duration_ms') if row.get('duration_ms') is not None else '—'} ms\n"
            + json.dumps({k:v for k,v in row.items() if k not in {'message','time','level','event_name'}}, ensure_ascii=False, separators=(",", ":")) + "\n")


# 2026-12-06: the producer (often the GUI thread) only copies the fields and
# queues them. Scrubbing, the envelope, the size limit and JSON all happen on
# the writer thread, in batches of up to BATCH_EVENTS or every FLUSH_INTERVAL.
BATCH_EVENTS = 64
FLUSH_INTERVAL = 0.1
FLUSH_EVERY = 1.0
_MISSING = object()
_RESERVED = ("format_version", "time", "monotonic_ms", "session_id", "pid", "thread_id", "thread",
             "sequence", "event_name", "kind", "level", "message")
_NULL_DEFAULTS = ("project_id", "task_id", "operation_id", "revision_before", "revision_after",
                  "duration_ms", "source")
_TRUNCATED_KEEP = ("format_version","time","monotonic_ms","session_id","pid","thread_id","thread","event_name",
                   "kind","level","message","result","module","project_id","task_id","operation_id","duration_ms",
                   "revision_before","revision_after","sequence")
_MEDIA_EVENTS = {"media", "p74c.t1.media.pool", "media.contract.probe.ready"}
_DEFAULT_LEVELS = {}
_EVENT_NAMES = {}


# Private on-disk layout only. Never reorder the V1 table. Public search
# keys stay at the top level, and the report reader expands the payload
# before validation, indexing and export. Old plain JSONL remains readable.
_JOURNAL_V1 = ("format_version", "monotonic_ms", "pid", "thread_id", "thread", "module",
               "source", "message", "revision_before", "revision_after", "duration_ms")
_JOURNAL_ADAPTER_V1 = ("format_version", "time", "monotonic_ms", "session_id", "pid", "thread_id",
                       "thread", "sequence", "event_name", "kind", "level", "message")
_JOURNAL_MARKERS = {"@j1", "@z1", "@r1"}
_JOURNAL_INDEX = frozenset(("time", "sequence", "kind", "event_name", "level", "result",
                           "session_id", "project_id", "task_id", "operation_id", "action",
                           "error_code", "command_id", "request_id", "phase"))
_JOURNAL_KINDS = _HOT_PLAYBACK | _SAMPLED | {"command.result", "operation.start", "operation.end",
                  "PLAYBACK_HEALTH", "SeekTrace", "ROUTE_PREPARE", "SEEK_HOLD_BEGIN", "SEEK_HOLD_END"}


def _journal_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8", "replace")


def _journal_line(row, disk):
    if (row["kind"] in _JOURNAL_KINDS and row["level"] == "INFO"
            and _JOURNAL_MARKERS.isdisjoint(row)):
        # Legacy adapters can carry an original envelope alongside ours.
        # Store its field names once, referring to equal values by bit.
        if "reported_time" in disk:
            present = shared = 0
            extra = []
            for i, key in enumerate(_JOURNAL_ADAPTER_V1):
                alias = "reported_" + key
                if alias in disk:
                    present |= 1 << i
                    value = disk.pop(alias)
                    if type(value) is type(row[key]) and value == row[key]:
                        shared |= 1 << i
                    else:
                        extra.append(value)
            disk["@r1"] = [present, shared, *extra]
        for key in _JOURNAL_V1:
            disk.pop(key, None)
        disk["@j1"] = [row[key] for key in _JOURNAL_V1]
        # Keep uncommon fields directly readable unless the nested state
        # alone is large enough to benefit from compression.
        if row["kind"] in ("PLAYBACK_HEALTH", "STUDIO_STATE", "player.intent", "command.result"):
            payload = {k: v for k, v in disk.items() if k not in _JOURNAL_MARKERS and k not in _JOURNAL_INDEX}
            raw = _journal_bytes(payload)
            if 384 <= len(raw) <= MAX_EVENT_BYTES:
                packed = base64.b64encode(zlib.compress(raw, 1))
                if len(packed) + 16 < len(raw) <= 16 * len(packed):
                    for key in payload:
                        del disk[key]
                    disk["@z1"] = packed.decode("ascii")
    return _journal_bytes(disk) + b"\n"


def expand_journal(row):
    header = row.pop("@j1", None)
    if type(header) is not list or len(header) != len(_JOURNAL_V1) or header[0] != FORMAT_VERSION:
        raise ValueError("invalid journal header")
    if not row.keys().isdisjoint(_JOURNAL_V1):
        raise ValueError("duplicate journal header")
    row.update(zip(_JOURNAL_V1, header))
    if "@r1" in row:
        values = row.pop("@r1")
        if (type(values) is not list or len(values) < 2
                or any(type(v) is not int or not 0 <= v < 1 << len(_JOURNAL_ADAPTER_V1) for v in values[:2])):
            raise ValueError("invalid adapter header")
        present, shared, *extra = values
        if shared & ~present or len(extra) != (present ^ shared).bit_count():
            raise ValueError("invalid adapter snapshot")
        for i, key in enumerate(_JOURNAL_ADAPTER_V1):
            if present & (1 << i):
                if key not in row or "reported_" + key in row:
                    raise ValueError("invalid adapter key")
                row["reported_" + key] = row[key] if shared & (1 << i) else extra.pop(0)
    if "@z1" not in row:
        return
    packed = row.pop("@z1")
    if type(packed) is not str or len(packed) > MAX_EVENT_BYTES:
        raise ValueError("invalid snapshot length")
    decoder = zlib.decompressobj()
    try:
        limit = min(MAX_EVENT_BYTES, len(packed) * 16)
        raw = decoder.decompress(base64.b64decode(packed, validate=True), limit + 1)
        if len(raw) > limit or not decoder.eof or decoder.unused_data:
            raise ValueError("invalid compressed snapshot")
        payload = json.loads(raw)
    except (zlib.error, RecursionError) as exc:
        raise ValueError("invalid snapshot") from exc
    if (not isinstance(payload, dict) or not row.keys().isdisjoint(payload)
            or not _JOURNAL_INDEX.isdisjoint(payload) or not _JOURNAL_MARKERS.isdisjoint(payload)):
        raise ValueError("invalid snapshot fields")
    row.update(payload)


def _iso(wall):
    return datetime.fromtimestamp(wall, timezone.utc).isoformat(timespec="milliseconds")


_PLAIN_VALUES = frozenset({str, int, float, bool, type(None)})


def _snapshot(value, depth):
    kind = type(value)
    if kind in _PLAIN_VALUES or depth > 8:
        return value
    if isinstance(value, dict):
        return {k: _snapshot(v, depth+1) for k, v in value.items()}
    if kind is list or kind is tuple or kind is set or kind is deque:
        return kind(_snapshot(v, depth+1) for v in value)
    if isinstance(value, (list, set, deque)):
        return [_snapshot(v, depth+1) for v in value]
    return value


def snapshot_fields(fields):
    """The caller's fields as they are now. Mappings, lists, tuples, sets and
    deques are copied (to the depth the scrubber reads), so a caller that
    reuses or mutates them after the call cannot change, or break, what the
    writer thread scrubs later. Plain values cost one type check each; other
    objects are kept by reference, and the scrubber only ever takes their type
    name or, for a path, its alias."""
    copy = dict(fields)
    for key, value in copy.items():
        if type(value) not in _PLAIN_VALUES:
            copy[key] = _snapshot(value, 1)
    return copy


def _default_level(kind):
    level = _DEFAULT_LEVELS.get(kind)
    if level is None:
        upper = str(kind).upper()
        level = ("ERROR" if any(s in upper for s in ("EXCEPTION", "FAILED", "FAILURE"))
                 else "WARN" if "STALL" in upper else "INFO")
        if len(_DEFAULT_LEVELS) < 8192: _DEFAULT_LEVELS[kind] = level
    return level


def _event_name(kind):
    name = _EVENT_NAMES.get(kind)
    if name is None:
        name = str(kind).lower().replace("_", ".")[:100]
        if len(_EVENT_NAMES) < 8192: _EVENT_NAMES[kind] = name
    return name


class _Barrier:
    __slots__ = ("done", "box", "cutoff")

    def __init__(self, done, box, cutoff):
        self.done, self.box, self.cutoff = done, box, cutoff


def _critical(level, event_name, fields):
    return (level in {"WARN", "ERROR", "CRITICAL"} or event_name in _BOUNDARIES
            or fields.get("result") == "failed"
            or bool(fields.get("error") or fields.get("error_code") or fields.get("exception") or fields.get("slow"))
            or any(type(v) in (float, int) and v >= 100
                   for v in (fields.get("duration_ms"), fields.get("total_ms"))))


def _priority(level, kind, event_name, fields):
    if _critical(level, event_name, fields):
        return "urgent"
    return "low" if level == "DEBUG" or kind in _SAMPLED else "normal"


_PLAYBACK_STATE_FIELDS = ("paused", "requested_paused", "previous_paused", "value", "generation",
                          "source_generation", "source_epoch", "transport_generation", "endpoint_generation",
                          "session_generation", "playback_generation", "media_epoch", "connection_generation",
                          "instance_id", "startup_state", "startup_play_requested", "buffered_pending")


def _routine_observation(kind, fields):
    reason = fields.get("reason")
    if kind != "POSITION_MUTATION":
        return not reason
    if reason and (not isinstance(reason, str) or reason not in _ROUTINE_POSITION):
        return False
    delta = fields.get("delta", fields.get("delta_ms"))
    if delta is None and not reason:
        return True
    return type(delta) in (int, float) and abs(delta) <= 250


class EventStore:
    def __init__(self, root, *, capacity=2048, file_bytes=FILE_BYTES):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        salt_path = self.root / ".alias-key"
        try:
            fd = os.open(str(salt_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            salt = salt_path.read_bytes()
            # A peer may have created the file and not yet finished the 32-byte
            # write. Wait only during initialization, never on an event producer.
            for _ in range(10):
                if len(salt)==32:break
                time.sleep(.005);salt=salt_path.read_bytes()
        else:
            salt = secrets.token_bytes(32)
            with os.fdopen(fd, "wb") as stream:
                stream.write(salt)
        if len(salt) != 32:
            raise ValueError("invalid diagnostic alias key")
        self.sanitizer = Sanitizer(salt)
        self.session_id = "session-" + uuid.uuid4().hex
        self.directory = self.root / self.session_id
        self.directory.mkdir()
        self._recent = deque(maxlen=2048)
        self.latencies = deque(maxlen=2048)
        # Raw entries from producers (and snapshot barriers), in sequence order.
        self._pending = deque()
        # Scrubbed (row, line) pairs and barriers waiting for the file.
        self._cooked = deque()
        self._cook_lock = threading.Lock()
        self._wake = False
        # How many queued entries may give way when the queue is full: DEBUG or
        # sampled ones, and plain INFO ones. A full queue with none of them drops
        # the incoming event without looking through the queue.
        self._queued_low = self._queued_info = 0
        self._condition = threading.Condition()
        self._capacity = max(8, capacity)
        self.file_bytes = file_bytes
        self._sequence = 0
        self._stop = threading.Event()
        self._finished = False
        self._start = time.perf_counter()
        self._detail_until = 0.0
        self._rates = {}
        self._command_context = threading.local()
        try:
            self.inherited_context = json.loads(os.environ.get("TWOBYTEASR_DIAGNOSTIC_PARENT", "{}"))
        except (ValueError, TypeError):
            self.inherited_context = {}
        self.inherited_context = {k:v for k,v in self.inherited_context.items() if k in {"parent_session_id","task_id","operation_id","project_id"}}
        self.losses = Counter()
        self.write_error = None
        self.session = dict(format_version=FORMAT_VERSION, session_id=self.session_id, pid=os.getpid(),
                            started=now(), status="running", previous_exit="unknown")
        self._write_session()
        self.thread = threading.Thread(target=self._write, name="diagnostic-writer", daemon=True)
        self.thread.start()

    @property
    def recent(self):
        """Scrubbed rows, newest last (a copy). Events still queued are scrubbed
        here first, so a reader always sees what it just recorded."""
        self._cook_pending()
        return list(self._recent)

    @property
    def dropped(self):
        return sum(v for k,v in self.losses.items() if "drop" in k or "failed" in k)

    @dropped.setter
    def dropped(self, value):
        self.losses["legacy_dropped"] = value

    @property
    def detailed(self):
        if self._detail_until and time.monotonic() >= self._detail_until:
            self._detail_until = 0
            self.record("diagnostics.mode", {"result":"completed", "mode":"standard", "reason":"expired"})
        return self._detail_until > 0

    def set_detailed(self, seconds=600):
        self._detail_until = time.monotonic()+min(900,max(0,seconds)) if seconds else 0
        self.record("diagnostics.mode", {"result":"completed", "mode":"detailed" if seconds else "standard", "expires_after_s":min(900,seconds), "content_included":False})

    def _write_session(self):
        target = self.directory / "session.json"
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(self.sanitizer.clean(self.session), ensure_ascii=False, indent=2), encoding="utf8")
        for attempt in range(4):
            try:
                os.replace(temp,target)
                break
            except PermissionError:
                if attempt==3:raise
                time.sleep(.01)

    def record(self, kind, fields, *, message=None):
        """O(1) on the calling thread: copy, gate and queue. No scrubbing, no JSON."""
        try:
            if type(fields) is not dict:
                fields = dict(fields)
            level = fields.get("level", _MISSING)
            level = _default_level(kind) if level is _MISSING else str(level).upper()
            if level == "WARNING":
                level = "WARN"
            event_name = _event_name(kind)
            priority = _priority(level, kind, event_name, fields)
            urgent = priority == "urgent"
            if kind in {"operation.start", "command.received", "command.result", "operation.end"}:
                op_id = fields.get("operation_id") or _CONTEXT.get().get("operation_id")
                active = getattr(self._command_context, "active", None)
                if active is None:
                    active = self._command_context.active = {}
                if op_id and kind == "operation.start" and fields.get("action") in _FREQUENT_COMMANDS:
                    if len(active) >= 32:
                        active.clear()
                    active[op_id] = (fields.get("action"), None)
                elif op_id and kind in {"operation.end", "command.result"}:
                    _, prior = active.pop(op_id, (None, None))
                    if prior is not None:
                        fields = {**fields, "before": prior}
            if (not urgent and kind in {"command.received", "command.result"} and not self.detailed
                    and fields.get("action") in _FREQUENT_COMMANDS
                    and fields.get("level", "INFO") == "INFO"
                    and fields.get("result", "observed") in ("observed", "completed")
                    and not any(fields.get(k) for k in ("error", "exception", "error_code", "slow"))):
                # The operation boundary already identifies the action, caller
                # and revision. Do not serialize the entire timeline mapping,
                # render state and selected cues twice per playback callback.
                side = "before" if kind == "command.received" else "after"
                state = fields.get(side)
                if type(state) is dict:
                    compact = {key: state[key] for key in ("project_playhead_ms", "paused", "revision",
                               "selected_subtitle_id") if key in state and state[key] != ""}
                    player = state.get("player")
                    if type(player) is dict:
                        compact["player"] = {key: player[key] for key in ("position", "source_generation")
                                             if key in player}
                    if (side == "before" and op_id and op_id in active
                            and active[op_id][0] == fields.get("action") and not fields.get("target_ids")):
                        # operation.start is queued before dispatch. Carry
                        # its state to command.result (or failure boundary).
                        active[op_id] = (fields["action"], snapshot_fields(compact))
                        self.losses["coalesced_snapshots"] += 1
                        return
                    fields = {**fields, side: compact, "snapshot_compact": True}
            if not urgent and kind in _HOT_PLAYBACK and not self.detailed:
                if (fields.get("level", "INFO") in ("INFO", "DEBUG")
                        and fields.get("result", "observed") in
                        ("observed", "started", "submitted", "received")
                        and not fields.get("error_code") and not fields.get("error")
                        and fields.get("command_id") not in ("loadfile", "stop", "frame-step", "frame-back-step")
                        and not (kind == "player.ipc" and fields.get("command_id") == "seek"
                                 and fields.get("request_id") is not None)
                        and not fields.get("exception") and not fields.get("slow")
                        and _routine_observation(kind, fields)
                        and (kind != "player.state" or fields.get("phase") in ("property-change", "playback-restart"))
                        and (kind != "audio.endpoint.lifecycle" or fields.get("phase") in
                             ("output_device_open", "media_open", "first_pcm", "first_consumption"))):
                    # A submitted command must not silence its receipt, an
                    # unrelated command or a playback-restart observation.
                    key = (kind, fields.get("command_id"), fields.get("phase"),
                           fields.get("property_id") or fields.get("property"), fields.get("result"))
                    stamp = time.monotonic()
                    # Compare with the last observation, not a bucket per
                    # value: play -> pause -> play must keep both edges.
                    state = () if kind == "POSITION_MUTATION" else tuple(
                        tuple(v) if type(v) is list else v
                        for v in (fields.get(name) for name in _PLAYBACK_STATE_FIELDS))
                    previous, saved_at = self._rates.get(key, (None, -100))
                    if state == previous and stamp - saved_at < 10:
                        self.losses["sampled_events"] += 1
                        return
                    self._rates[key] = (state, stamp)
            if not urgent and kind in _SAMPLED and not self.detailed:
                stamp = time.monotonic()
                if stamp - self._rates.get(kind, -100) < (5 if kind == "STUDIO_STATE" else 1):
                    self.losses["sampled_events"] += 1
                    return
                self._rates[kind] = stamp
            if not urgent and level == "DEBUG" and not self.detailed:
                self.losses["debug_not_collected"] += 1
                return
            # Gated first: an event that is not kept costs no copy.
            fields = snapshot_fields(fields)
            fields.pop("level", None)
            # Errors retain the first few occurrences, then an explicit storm counter.
            if level in {"ERROR", "WARN"}:
                rate_key = (event_name, str(fields.get("error_code", "")))
                stamp, count = self._rates.get(rate_key, (0, 0))
                current = time.monotonic()
                count = count+1 if current-stamp < 1 else 1
                self._rates[rate_key] = (stamp if current-stamp < 1 else current, count)
                if count > 20:
                    self.losses["storm_suppressed"] += 1
                    return
            latency = float(fields.get("total_ms", 0)) if kind == "INPUT_PAINT" else None
            entry = [0, level, kind, event_name, message, fields, _CONTEXT.get(), time.time(), time.perf_counter(),
                     threading.get_ident(), threading.current_thread().name, priority]
            with self._condition:
                self._sequence += 1
                entry[0] = self._sequence
                if latency is not None:
                    self.latencies.append(latency)
                if self._stop.is_set():
                    self.losses["after_close_dropped"] += 1
                    return
                if len(self._pending) >= self._capacity:
                    pending = self._pending
                    victim = None
                    if self._queued_low:
                        victim = next((i for i,v in enumerate(pending) if type(v) is list and v[-1] == "low"), None)
                        if victim is not None: self._queued_low -= 1
                    elif urgent and self._queued_info:
                        victim = next((i for i,v in enumerate(pending) if type(v) is list and v[-1] == "normal"),None)
                        if victim is not None: self._queued_info -= 1
                    if victim is None:
                        self.losses["critical_dropped" if urgent else "queue_dropped"] += 1
                        return
                    del pending[victim]
                    self.losses["evicted_dropped"] += 1
                if priority == "low":
                    self._queued_low += 1
                elif priority == "normal":
                    self._queued_info += 1
                self._pending.append(entry)
                if urgent or len(self._pending) >= BATCH_EVENTS:
                    self._wake = True
                    self._condition.notify()
        except Exception:
            self.losses["format_failed"] += 1

    def _cook(self, entry):
        """One queued entry -> (row, encoded line). Writer thread (or a reader of
        ``recent``); the same envelope, scrub and size limit as before."""
        sequence, level, kind, event_name, message, fields, context, wall, perf, thread_id, thread, _priority_tag = entry
        if event_name in _MEDIA_EVENTS:
            if "duration_ms" in fields:
                fields["media_duration_ms"] = fields.pop("duration_ms")
            for key in ("sample_rate", "channels"):
                if fields.get(key) == 0:
                    fields[key] = None
        sanitizer = self.sanitizer
        data = sanitizer.clean({**self.inherited_context, **context, **fields})
        # Legacy adapters may supply their own time/kind/sequence. They are
        # payload evidence, never allowed to replace the journal envelope.
        for key in _RESERVED:
            if key in data:
                data["reported_"+key] = data.pop(key)
        row = dict(format_version=FORMAT_VERSION, time=_iso(wall), monotonic_ms=round((perf-self._start)*1000,3),
                   session_id=self.session_id, pid=os.getpid(), thread_id=thread_id,
                   thread=sanitizer.string(thread), project_id=None, task_id=None, operation_id=None,
                   revision_before=None, revision_after=None, duration_ms=None, source=None, module="legacy", result="observed")
        row.update(data)
        if not isinstance(row["result"], str):
            row["reported_result"] = row["result"]
            row["result"] = "observed"
        task_id = row["task_id"]
        if task_id is not None and not isinstance(task_id, str):
            row["reported_task_id"] = task_id
            row["task_id"] = str(task_id) if type(task_id) is int else None
        row.update(event_name=event_name, kind=str(kind), level=level,
                   message=sanitizer.string(message or _LABELS.get(event_name, "技術狀態記錄")), sequence=sequence)
        # Only the local journal is sparse. Rehydrate the nullable envelope
        # when reading the report. Always retain differing adapter evidence.
        disk = row.copy()
        for key in _NULL_DEFAULTS:
            if disk[key] is None:
                del disk[key]
        line = _journal_line(row, disk)
        if len(line) > MAX_EVENT_BYTES:
            self.losses["truncated_events"] += 1
            row = dict({k:row[k] for k in _TRUNCATED_KEEP}, truncated=True, original_fields=list(row)[:64])
            line = _journal_bytes(row) + b"\n"
        return row, line

    def _cook_pending(self, share=False):
        """Scrub every queued entry, in order, and hand the lines to the writer.
        ``share``: let a waiting thread run between entries. The writer passes it,
        so a batch never keeps the interpreter from the GUI thread for longer than
        one event takes (otherwise up to the 5 ms switch interval)."""
        with self._cook_lock:
            with self._condition:
                if not self._pending:
                    return
                batch = list(self._pending)
                self._pending.clear()
                self._queued_low = self._queued_info = 0
            out = []
            for item in batch:
                if share: time.sleep(0)
                if type(item) is not list:
                    out.append(item)
                    continue
                try:
                    cooked = self._cook(item)
                except Exception:
                    self.losses["format_failed"] += 1
                    continue
                self._recent.append(cooked[0])
                out.append(cooked)
            with self._condition:
                self._cooked.extend(out)

    def flush_pending(self, timeout=2.0):
        """Wait until everything recorded so far is scrubbed and handed to the
        file (tests, benchmarks). Unlike ``snapshot`` it reads nothing back."""
        if not self.thread.is_alive():
            return False
        done = threading.Event()
        with self._condition:
            self._pending.append(_Barrier(done, {}, None))
            self._wake = True
            self._condition.notify()
        return done.wait(timeout)

    def _rotate(self):
        oldest = self.directory / f"events.{SEGMENTS}.jsonl"
        if oldest.exists():
            self.losses["rotated_files"] += 1
            self.losses["rotated_bytes"] += oldest.stat().st_size
            oldest.unlink()
        for i in range(SEGMENTS-1, -1, -1):
            old = self.directory / (f"events.{i}.jsonl" if i else "events.jsonl")
            if old.exists():
                os.replace(old, self.directory / f"events.{i+1}.jsonl")

    def _read_snapshot(self, cutoff):
        files={}
        for path in self.directory.iterdir():
            if path.name == "session.json" or path.name.startswith("events") and path.suffix == ".jsonl":
                with path.open("rb") as stream:
                    files[path.name] = stream.read(self.file_bytes + MAX_EVENT_BYTES)
        return dict(files=files, cutoff=cutoff, losses=dict(self.losses), write_error=self.write_error)

    def snapshot(self, timeout=8):
        if not self.thread.is_alive():
            return self._read_snapshot(self._sequence)
        done = threading.Event()
        box = {}
        with self._condition:
            if any(type(item) is _Barrier and item.cutoff is not None
                   for queue in (self._pending, self._cooked) for item in queue):
                raise RuntimeError("diagnostic queue busy; retry export")
            self._pending.append(_Barrier(done,box,self._sequence))
            self._wake = True
            self._condition.notify()
        if not done.wait(timeout):
            raise TimeoutError("diagnostic snapshot barrier timed out")
        if "error" in box:
            raise OSError(box["error"])
        return box["snapshot"]

    def _open_events(self):
        stream = (self.directory/"events.jsonl").open("ab")
        return stream, stream.seek(0, os.SEEK_END)

    def _write(self):
        stream = None
        size = 0
        last_flush = time.monotonic()
        try:
            while True:
                with self._condition:
                    if not self._wake and not self._stop.is_set():
                        # Gather a batch; a full batch, a WARN/ERROR or boundary
                        # event, a snapshot or close wakes the writer early.
                        self._condition.wait(FLUSH_INTERVAL)
                    self._wake = False
                self._cook_pending(share=True)
                with self._condition:
                    items = list(self._cooked)
                    self._cooked.clear()
                    finished = self._stop.is_set() and not self._pending
                urgent = False
                for item in items:
                    if type(item) is _Barrier:
                        try:
                            if stream: stream.flush()
                            last_flush = time.monotonic()
                            if item.cutoff is None:
                                continue  # flush_pending: nothing to read back
                            self.session.update(losses=dict(self.losses), write_error=self.write_error)
                            self._write_session()
                            item.box["snapshot"] = self._read_snapshot(item.cutoff)
                        except Exception as exc:
                            item.box["error"] = type(exc).__name__
                        finally:
                            item.done.set()
                        continue
                    row, line = item
                    try:
                        if stream is None:
                            stream, size = self._open_events()
                        if size >= self.file_bytes:
                            stream.close(); stream = None
                            self._rotate()
                            stream, size = self._open_events()
                        stream.write(line)
                        size += len(line)
                        # Error boundaries reach the disk with this batch, not line by line.
                        if row["level"] in {"WARN","ERROR"} or row.get("result") in {"completed","failed"}:
                            urgent = True
                    except Exception as exc:
                        self.write_error = type(exc).__name__
                        self.losses["write_failed"] += 1
                        try:
                            if stream: stream.close()
                        except OSError: pass
                        stream = None
                if stream and (urgent or not items or time.monotonic()-last_flush >= FLUSH_EVERY):
                    try:
                        stream.flush()
                    except OSError as exc:
                        self.write_error = type(exc).__name__
                        self.losses["write_failed"] += 1
                    last_flush = time.monotonic()
                if finished and not items:
                    break
        except Exception as exc:
            self.write_error=type(exc).__name__
            self.losses["writer_failed"] += 1
        finally:
            try:
                if stream: stream.close()
            except OSError: pass

    def close_store(self, *, clean=False, timeout=2):
        self.record("session.end", dict(result="completed" if clean else "failed", clean=clean, losses=dict(self.losses)))
        self._stop.set()
        with self._condition:
            self._wake = True
            self._condition.notify_all()
        self.thread.join(timeout)
        self.session.update(status="clean" if clean and not self.thread.is_alive() else "not_cleanly_ended",
                            ended=now(), losses=dict(self.losses), write_error=self.write_error,
                            shutdown_timeout=self.thread.is_alive())
        try: self._write_session()
        except OSError: pass


class DiagnosticLogHandler(logging.Handler):
    """Default evidence without leaking interpolated subtitle/prompt strings."""
    def emit(self, record):
        try:
            fields = dict(module=record.name, level=record.levelname, source="python.logging",
                          log_line=record.lineno, log_function=record.funcName,
                          message_chars=len(str(record.msg)), formatted_message_included=False)
            if record.exc_info and record.exc_info[1]:
                fields["exception"] = exception_info(record.exc_info[1])
            emit("python.log", **fields)
        except Exception:
            pass


def install_asyncio(loop):
    """Explicit per-loop hook; preserves any installed/default exception handler."""
    previous=loop.get_exception_handler()
    def handler(active, details):
        exc=details.get("exception")
        emit("async.exception",level="ERROR",result="failed",exception=exception_info(exc) if exc else None)
        if previous: previous(active,details)
        else: active.default_exception_handler(details)
    loop.set_exception_handler(handler)
    return handler
