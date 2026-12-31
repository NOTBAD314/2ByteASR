"""Reliable range downloader for large model files.

Completed chunks are kept beside the destination as ``.part.NNN`` files, so
closing the setup window or losing the network does not discard downloaded
data.  The final file is published atomically only after size and SHA-256
validation succeed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import random
import re
import sys
import threading
import time
import shutil
import builtins
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from twobyteasr.local_models.download_diagnostics import AnonymousAuth, public_url, redact, category, retryable, require_isolated_download_path


def print(*args, **kwargs):
    """Never put signed URLs or credentials into the GUI's retained output."""
    builtins.print(*(redact(value) if isinstance(value, str) else value for value in args), **kwargs)

DEFAULT_THREADS = 4
# Attempts that make no progress (blocked host, DNS poisoning, refused range)
# get one retry so AUTO can move to the next source quickly.  An interruption
# after real progress resumes from the break point instead, a bounded number of
# times, so a multi-GB file survives a flaky line without switching origin.
RETRIES = 2
PROGRESS_RESUMES = 8
MAX_RETRY_AFTER = 30
MODELSCOPE_LARGE_FILE_THREADS = 4
MODELSCOPE_LARGE_FILE_THRESHOLD = 2 * 1024**3
BLOCK_SIZE = 1 << 20
DEFAULT_MIN_PARALLEL_SIZE = 8 << 20
DEFAULT_STALL_TIMEOUT = 90
# More pieces than connections: connections take the next piece when done, so a
# slow connection near the end holds back one small piece, not a quarter of a
# multi-GB file (measured 2026-10-14: the last of 4 static chunks ran alone at
# 3-23 MB/s while 4 connections had made 60-70 MB/s).
PIECES_PER_CONNECTION = 8
MIN_PIECE_BYTES = 64 << 20
PIECE_LAYOUT = 2  # part of the resume identity: old partials never meet a new layout
CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", re.IGNORECASE)

_metrics_lock = threading.Lock()
_network_bytes = 0
_request_count = 0
_actual_hosts = set()
_process_started = time.monotonic()
_first_request_at = None
_last_body_at = None
_reused_bytes = 0
_retry_count = 0
_attempt_context = None
_http_events = []
_last_failure = None
# Hugging Face / hf-mirror / ModelScope answer a file URL with a redirect to a
# signed CDN URL. Pieces reuse the CDN URL found while probing, so 32 pieces do
# not each wait on the redirector (hf-mirror.com took 3-20 s per answer from a
# mainland line on 2026-10-14 and one slow answer failed a 2 GB file). An
# expired or refused signed URL falls back to the original URL once.
_resolved_urls: dict[str, str] = {}
_REFRESH_STATUSES = (401, 403, 404, 410)
# Once a piece of this file has received data the source is known to work, so a
# piece gets more no-progress retries before the file is given up.
_file_progress = threading.Event()
RETRIES_AFTER_FILE_PROGRESS = 5


class MeasuredSession(requests.Session):
    def rebuild_auth(self, prepared_request, response):
        # These are public model assets; no origin credentials go to a CDN.
        prepared_request.headers.pop('Authorization', None)

    def send(self, request, **kwargs):
        global _request_count, _first_request_at
        with _metrics_lock:
            _request_count += 1
            if _first_request_at is None:
                _first_request_at = time.monotonic()
        started = time.monotonic()
        try:
            response = super().send(request, **kwargs)
        except Exception as exc:
            with _metrics_lock:
                _http_events.append(dict(host=urlparse(request.url).hostname, stage='request', category=category(exc), elapsed_s=round(time.monotonic()-started, 3)))
            raise
        with _metrics_lock:
            _actual_hosts.add(urlparse(response.url).hostname or '')
        if getattr(response, '_twobyte_measured', False):
            return response
        response._twobyte_measured = True
        with _metrics_lock:
            _http_events.append(dict(host=urlparse(request.url).hostname, final_host=urlparse(response.url).hostname,
                status=response.status_code, headers_s=round(time.monotonic()-started, 3), range=request.headers.get('Range', '')))
        original = response.iter_content
        def measured(*args, **kw):
            global _network_bytes, _last_body_at
            for block in original(*args, **kw):
                with _metrics_lock:
                    _network_bytes += len(block)
                    _last_body_at = time.monotonic()
                yield block
        response.iter_content = measured
        return response


def emit_progress(*, percent: float, downloaded: int, total: int, speed: float, phase: str,
                  file: str = "", file_index: int | None = None, file_total: int | None = None) -> None:
    payload = {
        "percent": round(max(0.0, min(float(percent), 100.0)), 2),
        "downloaded": int(downloaded),
        "total": int(total),
        "speed": round(max(0.0, float(speed)), 1),
        "phase": str(phase),
    }
    if file:
        payload["file"] = str(file)
    if file_index is not None:
        payload["file_index"] = int(file_index)
    if file_total is not None:
        payload["file_total"] = int(file_total)
    print(
        "[2BYTEASR_PROGRESS] " + json.dumps(payload, ensure_ascii=False),
        flush=True,
    )
    if _attempt_context is not None:
        _record_attempt('RUNNING', checkpoint=True)


def _emit_file_start(name: str, total_bytes: int, index: int | None = None, total: int | None = None) -> None:
    payload = {"file": str(name), "size": int(total_bytes)}
    if index is not None:
        payload["index"] = int(index)
    if total is not None:
        payload["total"] = int(total)
    print("[2BYTEASR_FILE] " + json.dumps(payload, ensure_ascii=False), flush=True)


def _session() -> requests.Session:
    session = MeasuredSession()
    session.auth = AnonymousAuth()
    session.headers['Accept-Encoding'] = 'identity'
    session.headers["User-Agent"] = "2ByteASR-downloader/1.1"
    return session


_last_hash = None


def _hash_identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _sha256(path: Path) -> str:
    global _last_hash
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        before = _hash_identity(os.fstat(handle.fileno()))
        for block in iter(lambda: handle.read(BLOCK_SIZE), b""):
            digest.update(block)
        if before != _hash_identity(os.fstat(handle.fileno())):
            raise OSError('模型文件在校验中变化')
    result = digest.hexdigest()
    _last_hash = (before, result)
    return result


def _valid_file(path: Path, size: int, expected_sha256: str | None) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    return bool(expected_sha256) and _sha256(path).lower() == expected_sha256.lower()


def _validate_download_response(response, expected_name: str = "") -> None:
    response.raise_for_status()
    content_type = str(response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    content_length = response.headers.get("Content-Length")
    if content_length is not None and int(content_length or 0) <= 0:
        raise RuntimeError("来源返回空响应")
    suffix = Path(expected_name).suffix.lower()
    if content_type in {"text/html", "application/xhtml+xml"}:
        raise RuntimeError(f"来源返回 HTML，而不是模型文件（{response.url}）")
    if content_type in {"application/json", "application/problem+json"} and suffix != ".json":
        raise RuntimeError(f"来源返回 API JSON，而不是模型文件（{response.url}）")


def fetch_size(
    url: str,
    timeout: tuple[int, int] = (20, 45),
    expected_name: str = "",
) -> tuple[int, bool]:
    global _retry_count
    for attempt in range(RETRIES):
        try:
            return _fetch_size_once(url, timeout, expected_name)
        except Exception as exc:
            if attempt + 1 == RETRIES or not retryable(exc): raise
            _retry_count += 1
            time.sleep(.5 * (attempt + 1))


def _fetch_size_once(url, timeout, expected_name):
    """Return (size, range_supported) without relying on HEAD.

    ModelScope's repository endpoint accepts GET but rejects HEAD, so probe
    with a one-byte range request and close the body immediately.
    """
    with _session().get(
        url,
        headers={"Range": "bytes=0-0"},
        stream=True,
        allow_redirects=True,
        timeout=timeout,
    ) as response:
        _validate_download_response(response, expected_name)
        if response.history and response.url and response.url != url:
            _resolved_urls[url] = response.url
        # ModelScope currently preserves Content-Range but rewrites HTTP 206 to
        # HTTP 200 on its public API gateway.  A valid Content-Range is therefore
        # a stronger signal than the status code here.
        match = CONTENT_RANGE.fullmatch(response.headers.get("Content-Range", "").strip())
        if match and (int(match.group(1)) != 0 or int(match.group(2)) != 0 or match.group(3) == '*' or int(match.group(3)) <= 0):
            raise RuntimeError('探测 Content-Range 与 bytes=0-0 不匹配')
        if response.status_code == 206 and not match:
            raise RuntimeError('206 响应缺少 Content-Range')
        if match:
            return int(match.group(3)), True
        length = response.headers.get("Content-Length")
        if not length:
            # Hugging Face hosts (and hf-mirror.com) answer a small git-stored
            # file with a redirect that states the size, then stream the body
            # chunked without a length or range support. Take the size from the
            # redirect and download in one stream; the locked SHA still decides.
            for hop in reversed(response.history):
                stated = CONTENT_RANGE.fullmatch(hop.headers.get("Content-Range", "").strip())
                if stated and stated.group(3) != '*' and int(stated.group(3)) > 0:
                    return int(stated.group(3)), False
                linked = str(hop.headers.get("X-Linked-Size", "")).strip()
                if linked.isdigit() and int(linked) > 0:
                    return int(linked), False
            raise RuntimeError("服务器未返回文件大小")
        return int(length), False


def rank_sources(urls: list[str]) -> list[tuple[str, int, bool]]:
    """Probe candidate mirrors concurrently and return the responsive ones fastest-first."""
    unique_urls = list(dict.fromkeys(urls))
    if len(unique_urls) == 1:
        size, range_supported = fetch_size(unique_urls[0])
        return [(unique_urls[0], size, range_supported)]

    print(f"[择源] 正在并行测速 {len(unique_urls)} 个候选源…", flush=True)

    results: queue.Queue[tuple[str, str, int | BaseException, bool, float]] = queue.Queue()

    def probe(url: str) -> None:
        started = time.monotonic()
        try:
            size, range_supported = fetch_size(url, timeout=(3, 8))
            results.put(("ok", url, size, range_supported, time.monotonic() - started))
        except BaseException as exc:
            results.put(("error", url, exc, False, time.monotonic() - started))

    for url in unique_urls:
        threading.Thread(target=probe, args=(url,), daemon=True).start()

    # A blocked official source must not add eight seconds for every tiny config
    # file.  Once one source answers, allow a short settling window for a faster
    # mirror to finish, then start the real transfer. Probe workers are daemons.
    ranked: list[tuple[str, int, bool, float]] = []
    pending = len(unique_urls)
    hard_deadline = time.monotonic() + 8.5
    settle_deadline: float | None = None
    while pending and time.monotonic() < hard_deadline:
        deadline = min(hard_deadline, settle_deadline) if settle_deadline else hard_deadline
        try:
            status, url, value, range_supported, elapsed = results.get(
                timeout=max(deadline - time.monotonic(), 0.01)
            )
        except queue.Empty:
            break
        pending -= 1
        if status == "ok":
            ranked.append((url, int(value), range_supported, elapsed))
            print(f"  [可用] {elapsed:.2f}s  {url}", flush=True)
            if settle_deadline is None:
                settle_deadline = time.monotonic() + 0.7
        else:
            print(f"  [跳过] {url}：{value}", file=sys.stderr, flush=True)
    ranked.sort(key=lambda item: item[3])
    if ranked:
        print(f"[择源] 优先使用：{ranked[0][0]}", flush=True)
    return [(url, size, range_supported) for url, size, range_supported, _ in ranked]


def _host_token(host: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", str(host or "unknown")).strip("_") or "unknown"


def _legacy_part_path(out_file: Path, index: int) -> Path:
    return out_file.with_name(f"{out_file.name}.part.{index:03d}")


def _host_part_path(out_file: Path, host: str, index: int) -> Path:
    return out_file.with_name(f"{out_file.name}.part.{_host_token(host)}.{index:03d}")


def _part_path(out_file: Path, index: int, host: str = "") -> Path:
    """Unsigned historical chunks cannot establish a matching file identity."""
    if not host:
        return _legacy_part_path(out_file, index)
    return _host_part_path(out_file, host, index)


def _stream_part_path(out_file: Path, host: str = "") -> Path:
    if not host:
        return out_file.with_name(f"{out_file.name}.part")
    return out_file.with_name(f"{out_file.name}.part.{_host_token(host)}")


def reuse_matching_parts(out_file, part_host, resume_root, expected_sha256):
    """Recover identical per-file chunks after unrelated manifest entries change.

    Caller holds the model lock. Identity includes origin URL, size, SHA and
    range layout; only same-source sibling stages are searched.
    """
    if not resume_root or not expected_sha256:
        return
    root = Path(resume_root).resolve()
    if not out_file.resolve().is_relative_to(root):
        raise ValueError('续传目录必须包含当前模型暂存路径')
    prefix = out_file.name + '.part.' + _host_token(part_host)
    for candidate in root.rglob(prefix + '*'):
        if candidate.parent == out_file.parent or not candidate.is_file() or candidate.is_symlink():
            continue
        if not candidate.resolve().is_relative_to(root):
            continue
        suffix = candidate.name[len(prefix):]
        if suffix and not re.fullmatch(r'\.\d{3}', suffix):
            continue
        target = out_file.parent / candidate.name
        if not target.exists() or target.stat().st_size < candidate.stat().st_size:
            os.replace(candidate, target)
            print(f'[恢复分片] {target.name}：{target.stat().st_size} 字节', flush=True)


def _measurement_payload(*, host, source_mode, size, sha256, url):
    return {
        "schema_version": 1,
        "source_mode": source_mode,
        "host": host,
        "size": int(size),
        "sha256": sha256 or "",
        "url": public_url(url),
        "network_payload_bytes": _network_bytes,
        "reused_bytes": _reused_bytes,
        "retry_count": _retry_count,
        "elapsed_s": round(time.monotonic()-_process_started, 6),
        "network_phase_s": round(max(0,(_last_body_at or _process_started)-(_first_request_at or _process_started)), 6),
        "network_mib_per_s": round(_network_bytes / max(.001,(_last_body_at or _process_started)-(_first_request_at or _process_started)) / 1024**2, 6),
        "http_requests": _request_count,
        "actual_hosts": sorted(_actual_hosts),
        "http_events": list(_http_events),
        "measurement": "response payload bytes consumed including retries; network phase is first request to last body byte, excludes later verification and TLS/HTTP framing",
    }


def _record_attempt(status, *, checkpoint=False, detail=''):
    if _attempt_context is None:
        return
    out_file, context = _attempt_context
    payload = _measurement_payload(**context)
    payload.update(status=status, detail=redact(detail), recorded_at=time.time(),
                   complete_measurement=status != 'RUNNING')
    try:
        if checkpoint:
            target=out_file.with_name(out_file.name+'.attempt.json')
            temporary=target.with_suffix('.tmp')
            temporary.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf8')
            os.replace(temporary,target)
        else:
            with out_file.with_name(out_file.name+'.attempts.jsonl').open('a',encoding='utf8') as stream:
                stream.write(json.dumps(payload,ensure_ascii=False)+'\n')
    except OSError as exc:
        print(f'[测量记录失败] {exc}',file=sys.stderr,flush=True)


def write_download_meta(out_file: Path, *, host: str, source_mode: str, size: int, sha256: str | None, url: str) -> None:
    meta = out_file.with_name(f"{out_file.name}.download.json")
    meta.write_text(json.dumps(_measurement_payload(host=host,source_mode=source_mode,
        size=size,sha256=sha256,url=url), ensure_ascii=False), encoding="utf-8")


def _download_chunk(
    url: str,
    part: Path,
    start: int,
    end: int,
    errors: dict[int, BaseException],
    index: int,
    stop_event: threading.Event,
    expected_name: str = "",
    total_size: int | None = None,
) -> None:
    global _retry_count
    if stop_event.is_set():
        return
    expected_length = end - start + 1
    existing_length = part.stat().st_size if part.is_file() else 0
    if existing_length == expected_length:
        print(f"  [复用分片] {index + 1}")
        return
    if existing_length > expected_length:
        part.unlink(missing_ok=True)

    failures = resumes = attempt = 0
    while True:
        attempt += 1
        existing_length = part.stat().st_size if part.is_file() else 0
        try:
            if existing_length == expected_length:
                print(f"  [续传完成] {index + 1}")
                return
            if existing_length > expected_length:
                part.unlink(missing_ok=True)
                existing_length = 0
            resume_start = start + existing_length
            with _get_with_resolved(
                url,
                headers={"Range": f"bytes={resume_start}-{end}"},
                stream=True,
                allow_redirects=True,
                timeout=(30, 45),
            ) as response:
                _validate_download_response(response, expected_name or part.name)
                match = CONTENT_RANGE.fullmatch(response.headers.get("Content-Range", "").strip())
                if (not match or int(match.group(1)) != resume_start or int(match.group(2)) != end
                        or total_size is not None and match.group(3) != str(total_size)):
                    raise RuntimeError(
                        f"服务器未按范围返回数据（HTTP {response.status_code}，Content-Range 不匹配）"
                    )
                with part.open("ab" if existing_length else "wb") as handle:
                    for block in response.iter_content(BLOCK_SIZE):
                        if stop_event.is_set():
                            raise RuntimeError("当前源已停止")
                        if block:
                            if handle.tell() + len(block) > expected_length:
                                raise RuntimeError('分片响应长度超过请求范围')
                            if resume_start == 0 and handle.tell() == 0:
                                _validate_body_prefix(block)
                            handle.write(block)
                            _file_progress.set()
            if part.stat().st_size != expected_length:
                raise RuntimeError(
                    f"分片长度不正确：{part.stat().st_size}/{expected_length} 字节"
                )
            return
        except BaseException as exc:  # keep worker failures visible to the caller
            if stop_event.is_set():
                return
            progressed = (part.stat().st_size if part.is_file() else 0) > existing_length
            if progressed:
                resumes += 1
            else:
                failures += 1
            budget = RETRIES_AFTER_FILE_PROGRESS if _file_progress.is_set() else RETRIES
            if failures >= budget or resumes > PROGRESS_RESUMES or not retryable(exc):
                errors[index] = exc
                return
            delay = _retry_delay(exc, failures + resumes)
            state = "已有进展，从断点续传" if progressed else "没有进展"
            print(f"  分片 {index + 1} 第 {attempt} 次中断（{state}），{delay:.1f} 秒后重试：{exc}", file=sys.stderr)
            with _metrics_lock:
                _retry_count += 1
            stop_event.wait(delay)


def _retry_delay(exc, retry_number: int) -> float:
    """Exponential backoff with jitter; honour a short Retry-After on 429/503."""
    response = getattr(exc, 'response', None)
    if getattr(response, 'status_code', None) in (429, 503):
        try:
            return min(MAX_RETRY_AFTER, max(1.0, float(response.headers.get('Retry-After', ''))))
        except (TypeError, ValueError):
            pass
    return min(8.0, 0.5 * 2 ** max(0, retry_number - 1)) + random.uniform(0, 0.5)


def _get_with_resolved(url, **kwargs):
    """GET the cached CDN URL for ``url``; re-resolve once if it was refused or expired."""
    target = _resolved_urls.get(url, url)
    response = _session().get(target, **kwargs)
    if target != url and response.status_code in _REFRESH_STATUSES:
        response.close()
        _resolved_urls.pop(url, None)
        response = _session().get(url, **kwargs)
    if response.history and response.url and response.url != url:
        _resolved_urls[url] = response.url
    return response


def _validate_body_prefix(block):
    prefix = block[:256].lstrip().lower()
    if prefix.startswith((b'<!doctype html', b'<html', b'<head', b'<body')):
        raise RuntimeError('来源返回伪装成模型的 HTML 错误页')
    if prefix.startswith(b'version https://git-lfs.github.com/spec/'):
        raise RuntimeError('来源返回 Git LFS 指针，不是实际权重')


def _effective_threads(threads_requested: int, size: int, source_mode: str) -> int:
    threads = min(threads_requested, size)
    if (
        source_mode.upper() == "MODELSCOPE"
        and size >= MODELSCOPE_LARGE_FILE_THRESHOLD
    ):
        threads = min(threads, MODELSCOPE_LARGE_FILE_THREADS)
    return threads


def _publish_parts(
    out_file: Path,
    parts: list[Path],
    size: int,
    expected_sha256: str | None,
) -> None:
    assembling = out_file.with_name(f"{out_file.name}.assembling")
    assembling.unlink(missing_ok=True)
    try:
        with assembling.open("wb") as target:
            for part in parts:
                with part.open("rb") as source:
                    while block := source.read(BLOCK_SIZE):
                        target.write(block)
        if assembling.stat().st_size != size:
            raise RuntimeError(f"合并后大小不正确：{assembling.stat().st_size}/{size} 字节")
        if expected_sha256:
            actual = _sha256(assembling)
            if actual.lower() != expected_sha256.lower():
                for part in parts:
                    part.unlink(missing_ok=True)
                raise RuntimeError(f"SHA-256 不匹配：应为 {expected_sha256}，实际为 {actual}")
        os.replace(assembling, out_file)
    finally:
        assembling.unlink(missing_ok=True)
    for part in parts:
        part.unlink(missing_ok=True)


def stream_download(
    url: str,
    out_file: Path,
    size: int,
    expected_sha256: str | None,
    host: str = "",
) -> int:
    global _reused_bytes, _retry_count, _last_failure
    """Single-stream downloader with a resumable ``.part`` file."""
    partial = _stream_part_path(out_file, host)
    failures = resumes = attempt = 0
    # A process can stop after its last byte and before atomic publication.
    # Requesting bytes=size- then returns 416 although the locked file is done.
    if expected_sha256 and partial.is_file() and _valid_file(partial, size, expected_sha256):
        _reused_bytes = size
        os.replace(partial, out_file)
        emit_progress(percent=100, downloaded=size, total=size, speed=0, phase='verify')
        return 0
    while True:
        attempt += 1
        offset = partial.stat().st_size if partial.is_file() else 0
        # Without a locked digest, retries must never splice two revisions.
        # A full invalid partial cannot be resumed at EOF either.
        if offset and (not expected_sha256 or offset >= size):
            partial.unlink(missing_ok=True)
            offset = 0
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        try:
            started_at = time.monotonic()
            last_report_at = started_at
            last_reported_bytes = offset
            with _get_with_resolved(
                url,
                headers=headers,
                stream=True,
                allow_redirects=True,
                timeout=(20, 45),
            ) as response:
                _validate_download_response(response, out_file.name)
                content_range = CONTENT_RANGE.fullmatch(
                    response.headers.get("Content-Range", "").strip()
                )
                if content_range:
                    if (int(content_range.group(1)) != offset or int(content_range.group(2)) != size - 1
                            or content_range.group(3) != str(size)):
                        raise RuntimeError('续传 Content-Range 与请求范围或总大小不匹配')
                elif response.status_code == 206:
                    raise RuntimeError('206 响应缺少 Content-Range')
                resumed = bool(
                    offset
                    and content_range
                    and int(content_range.group(1)) == offset
                    and content_range.group(3) != "*"
                    and int(content_range.group(3)) == size
                )
                if offset and not resumed:
                    partial.unlink(missing_ok=True)
                    offset = last_reported_bytes = 0
                if attempt == 1 or not resumed:
                    _reused_bytes = offset
                mode = "ab" if resumed else "wb"
                with partial.open(mode) as handle:
                    for block in response.iter_content(BLOCK_SIZE):
                        if block:
                            if handle.tell() + len(block) > size:
                                raise RuntimeError('响应长度超过声明的文件大小')
                            if handle.tell() == 0:
                                _validate_body_prefix(block)
                            handle.write(block)
                            current = handle.tell()
                            now = time.monotonic()
                            if now - last_report_at >= 1.0:
                                speed = max(current - last_reported_bytes, 0) / max(now - last_report_at, 0.001)
                                emit_progress(
                                    percent=current * 100 / size,
                                    downloaded=current,
                                    total=size,
                                    speed=speed,
                                    phase="download",
                                )
                                last_report_at = now
                                last_reported_bytes = current
            if partial.stat().st_size != size:
                raise RuntimeError(f"下载大小不正确：{partial.stat().st_size}/{size} 字节")
            if expected_sha256:
                actual = _sha256(partial)
                if actual.lower() != expected_sha256.lower():
                    partial.unlink(missing_ok=True)
                    raise RuntimeError(f"SHA-256 不匹配：应为 {expected_sha256}，实际为 {actual}")
            os.replace(partial, out_file)
            emit_progress(percent=100, downloaded=size, total=size, speed=0, phase="verify")
            return 0
        except BaseException as exc:
            _last_failure = exc
            progressed = bool(expected_sha256) and (partial.stat().st_size if partial.is_file() else 0) > offset
            if progressed:
                resumes += 1
            else:
                failures += 1
            if failures >= RETRIES or resumes > PROGRESS_RESUMES or not retryable(exc):
                print(f"下载失败：{exc}", file=sys.stderr)
                return 1
            delay = _retry_delay(exc, failures + resumes)
            state = "已有进展，保留断点续传" if progressed else "没有进展"
            if not expected_sha256:
                state = "未锁定 SHA-256，从头重试"
            print(f"第 {attempt} 次中断（{state}），{delay:.1f} 秒后重试：{exc}", file=sys.stderr)
            _retry_count += 1
            time.sleep(delay)


def download_from_source(
    url: str,
    out_file: Path,
    size: int,
    range_supported: bool,
    threads_requested: int,
    expected_sha256: str | None,
    min_parallel_size: int,
    stall_timeout: int,
    host: str = "",
    source_mode: str = "",
    resume_root: Path | None = None,
) -> int:
    """Download one candidate source; return non-zero so the caller can switch mirrors."""
    global _reused_bytes
    if _valid_file(out_file, size, expected_sha256):
        _reused_bytes += size
        print(f"[复用] {out_file} 已完整并通过校验（{size} 字节）")
        return 0
    # A changed revision, hash, range layout or origin never reuses old bytes.
    # Keep old partials for diagnosis; identity separates them without deletion.
    identity = hashlib.sha256(json.dumps([url,size,expected_sha256,threads_requested,PIECE_LAYOUT],sort_keys=True).encode()).hexdigest()[:12]
    if not expected_sha256:
        # URL, size and ETag alone do not prove byte identity after restart.
        identity += uuid.uuid4().hex[:8]
    part_host = host + '-' + identity
    reuse_matching_parts(out_file, part_host, resume_root, expected_sha256)
    if shutil.disk_usage(out_file.parent).free < size * 2 + 256 * 1024**2:
        raise OSError('磁盘空间不足：下载分片与原子合并需要额外空间')
    if out_file.exists():
        print(f"[重下] 已有文件大小或哈希不正确：{out_file}", file=sys.stderr)

    print(f"[下载] {url}")
    print(f"       大小 {size / 1024 / 1024:.0f} MB")
    # Structured marker so the GUI can show the real current file immediately
    try:
        print("[2BYTEASR_FILE] " + json.dumps({
            "file": out_file.name,
            "size": int(size),
        }, ensure_ascii=False), flush=True)
    except Exception:
        pass
    if not expected_sha256 or not range_supported or size < min_parallel_size:
        if expected_sha256:
            reason = "小文件" if range_supported else "服务器不支持并行分片"
            print(f"       {reason}，使用可续传单流下载")
        else:
            print("       未锁定 SHA-256，使用单流下载，中断后从头重试")
        result = stream_download(url, out_file, size, expected_sha256, host=part_host)
        if result == 0:
            write_download_meta(
                out_file, host=host, source_mode=source_mode, size=size,
                sha256=expected_sha256, url=url,
            )
        return result

    threads = _effective_threads(threads_requested, size, source_mode)
    pieces = max(threads, min(threads * PIECES_PER_CONNECTION, -(-size // MIN_PIECE_BYTES)))
    print(f"       {threads} 线程、{pieces} 个分片；中断后会复用已完成分片")
    chunk_size = (size + pieces - 1) // pieces
    ranges = [
        (index, index * chunk_size, min(size - 1, (index + 1) * chunk_size - 1))
        for index in range(pieces)
        if index * chunk_size < size
    ]
    parts = [_part_path(out_file, index, part_host) for index, _, _ in ranges]
    _file_progress.clear()
    if any(part.is_file() and part.stat().st_size for part in parts):
        _file_progress.set()  # resuming pieces this source already served
    _reused_bytes = sum(min(p.stat().st_size, end-start+1) if p.is_file() else 0
                        for p, (_, start, end) in zip(parts, ranges))
    errors: dict[int, BaseException] = {}
    stop_event = threading.Event()
    work: queue.Queue = queue.Queue()
    for item in ranges:
        work.put(item)

    def connection() -> None:
        while not stop_event.is_set() and not errors:
            try:
                index, start, end = work.get_nowait()
            except queue.Empty:
                return
            _download_chunk(url, parts[index], start, end, errors, index, stop_event, out_file.name, size)

    pool = [threading.Thread(target=connection, daemon=True) for _ in range(min(threads, len(ranges)))]
    started_at = time.monotonic()
    last_report_at = started_at
    last_reported_bytes = sum(p.stat().st_size if p.is_file() else 0 for p in parts)
    for worker in pool:
        worker.start()
    last_progress_at = started_at
    highest_downloaded_bytes = 0
    while any(worker.is_alive() for worker in pool):
        for worker in pool:
            worker.join(timeout=0.2)
        now = time.monotonic()
        downloaded_bytes = sum(
            min(part.stat().st_size, end - start + 1) if part.is_file() else 0
            for part, (_, start, end) in zip(parts, ranges)
        )
        if downloaded_bytes > highest_downloaded_bytes:
            highest_downloaded_bytes = downloaded_bytes
            last_progress_at = now
        if now - last_progress_at >= stall_timeout:
            print(
                f"下载连续 {stall_timeout} 秒没有有效进展，停止当前源并准备切换。",
                file=sys.stderr,
                flush=True,
            )
            stop_event.set()
            for worker in pool:
                worker.join(timeout=50)
            print("已完成分片会保留；不会删除可续传内容。", file=sys.stderr, flush=True)
            return 1
        if now - last_report_at >= 1:
            interval = max(now - last_report_at, 0.001)
            speed = max(downloaded_bytes - last_reported_bytes, 0) / interval
            percent = min(downloaded_bytes * 100 / size, 100)
            print(
                f"[进度] {percent:5.1f}%  "
                f"{downloaded_bytes / 1024 / 1024:.1f}/{size / 1024 / 1024:.1f} MB  "
                f"{speed / 1024 / 1024:.2f} MB/s",
                flush=True,
            )
            emit_progress(
                percent=percent,
                downloaded=downloaded_bytes,
                total=size,
                speed=speed,
                phase="download",
            )
            last_report_at = now
            last_reported_bytes = downloaded_bytes

    elapsed = max(time.monotonic() - started_at, 0.001)
    downloaded_bytes = sum(
        min(part.stat().st_size, end - start + 1) if part.is_file() else 0
        for part, (_, start, end) in zip(parts, ranges)
    )
    print(
        f"[分片结束] {downloaded_bytes / 1024 / 1024:.1f} MB，耗时 {elapsed:.1f} 秒",
        flush=True,
    )

    if errors:
        global _last_failure
        _last_failure = next(iter(errors.values()))
        for index, exc in sorted(errors.items()):
            print(f"分片 {index + 1} 下载失败：{exc}", file=sys.stderr)
        print("已完成的分片会保留；正在尝试下一个源。", file=sys.stderr)
        return 1
    try:
        emit_progress(percent=100, downloaded=size, total=size, speed=0, phase="verify")
        _publish_parts(out_file, parts, size, expected_sha256)
        write_download_meta(
            out_file, host=host, source_mode=source_mode, size=size,
            sha256=expected_sha256, url=url,
        )
    except BaseException as exc:
        _last_failure = exc
        print(f"文件合并或校验失败：{exc}", file=sys.stderr)
        return 1
    print(f"[完成] {out_file}（{size} 字节）")
    return 0


def _emit_source_line(url: str, source_mode: str, attempt: int, total: int, status: str) -> None:
    host = urlparse(url).hostname or ""
    try:
        from types import SimpleNamespace
        from twobyteasr.download_sources import SOURCE_LABELS, emit_source_event

        # A class body cannot read this function's ``host``/``url`` when it
        # assigns names of the same name; that silently fell back to the
        # label-less line below. SimpleNamespace carries the label.
        resolved = SimpleNamespace(mode=source_mode or "AUTO", host=host, url=url,
                                   label=SOURCE_LABELS.get(source_mode or "AUTO", source_mode or "自动"))
        print(emit_source_event(resolved, attempt=attempt, total=total, status=status), flush=True)
    except Exception:
        print(
            "[2BYTEASR_SOURCE] "
            + json.dumps(
                {
                    "mode": source_mode or "AUTO",
                    "host": host,
                    "url": url,
                    "attempt": attempt,
                    "total": total,
                    "status": status,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )


def _report_source_failure(exc: BaseException, url: str, source_mode: str) -> str:
    try:
        from twobyteasr.download_sources import (
            DownloadSourceError,
            classify_error_text,
            hostname_of,
            user_facing_error,
        )

        wrapped = DownloadSourceError(
            classify_error_text(str(exc)),
            source_mode=source_mode or "AUTO",
            host=hostname_of(url),
            detail=str(exc),
            url=url,
        )
        error = user_facing_error(wrapped)
        print(error.message, file=sys.stderr, flush=True)
        print(error.next_action, file=sys.stderr, flush=True)
        print(f"source_unavailable={error.category}" if error.category == "source_unavailable" else f"category={error.category}", flush=True)
        return error.category
    except Exception:
        print(f"当前来源失败：{exc}", file=sys.stderr, flush=True)
        return "unknown"


def main() -> int:
    global _network_bytes, _request_count, _actual_hosts, _process_started
    global _first_request_at, _last_body_at, _reused_bytes, _retry_count, _attempt_context
    global _http_events, _last_failure
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", action="append", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS)
    parser.add_argument("--sha256")
    parser.add_argument("--source-mode", default="")
    parser.add_argument("--resume-root", type=Path)
    parser.add_argument(
        "--min-parallel-size",
        type=int,
        default=DEFAULT_MIN_PARALLEL_SIZE,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--stall-timeout",
        type=int,
        default=DEFAULT_STALL_TIMEOUT,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()

    if args.threads < 1 or args.threads > 32:
        parser.error("--threads 必须在 1 到 32 之间")
    if args.stall_timeout < 10:
        parser.error("--stall-timeout 不能小于 10 秒")
    if args.sha256 and not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256):
        parser.error("--sha256 必须是 64 位十六进制字符串")

    out_file = Path(args.out).resolve()
    require_isolated_download_path(out_file)
    if not out_file.parent.is_dir():
        print(f"输出目录不存在：{out_file.parent}", file=sys.stderr)
        return 1

    source_mode = (args.source_mode or "").strip().upper()
    allow_fallback = source_mode in {"", "AUTO"}
    urls = list(dict.fromkeys(args.url))
    if not allow_fallback:
        urls = urls[:1]

    last_category = "unknown"
    for index, url in enumerate(urls, start=1):
        host = urlparse(url).hostname or ""
        _network_bytes=_request_count=_reused_bytes=_retry_count=0
        _actual_hosts=set()
        _http_events=[]
        _last_failure=None
        _process_started=time.monotonic()
        _first_request_at=_last_body_at=None
        context=dict(host=host,source_mode=source_mode or 'AUTO',size=0,sha256=args.sha256,url=url)
        _attempt_context=(out_file,context)
        _emit_source_line(url, source_mode or "AUTO", index, len(urls), "trying")
        try:
            size, range_supported = fetch_size(url, expected_name=Path(args.out).name)
            context['size']=size
        except BaseException as exc:
            _record_attempt('FAIL',detail=str(exc))
            print('[2BYTEASR_ERROR] '+json.dumps(dict(category=category(exc),phase='weights_downloading',host=host,
                source=source_mode,detail=redact(str(exc))),ensure_ascii=False),flush=True)
            last_category = _report_source_failure(exc, url, source_mode or "AUTO")
            if not allow_fallback:
                print("当前指定源不可用，不会自动改用其他源。", file=sys.stderr)
                print("请更换下载源后重试；已完成分片会保留。", flush=True)
                return 1
            print(f"[回退] {host or url} 不可用，按顺序尝试下一源。", flush=True)
            continue
        if index > 1:
            print(f"[回退] 第 {index}/{len(urls)} 个源：{host}", flush=True)
        try:
            result = download_from_source(
                url,out_file,size,range_supported,args.threads,args.sha256,
                args.min_parallel_size,args.stall_timeout,host=host,
                source_mode=source_mode or 'AUTO',resume_root=args.resume_root)
        except Exception as exc:
            if isinstance(exc,PermissionError) or '磁盘空间不足' in str(exc):
                _record_attempt('FAIL',detail=str(exc))
                failure_category='permission' if isinstance(exc,PermissionError) else 'disk_space'
                print('[2BYTEASR_ERROR] '+json.dumps(dict(category=failure_category,phase='weights_downloading',detail=str(exc)),ensure_ascii=False),flush=True)
                return 1
            _report_source_failure(exc,url,source_mode or 'AUTO')
            _last_failure=exc
            result=1
        _record_attempt('PASS' if result==0 else 'FAIL',detail='' if result==0 else str(_last_failure or 'See downloader stderr'))
        if result == 0:
            if args.sha256 and _last_hash:
                identity = _hash_identity(out_file.stat())
                if identity[1] and _last_hash == (identity, args.sha256.lower()):
                    print('[2BYTEASR_VERIFIED] ' + json.dumps(dict(identity=identity, sha256=_last_hash[1])), flush=True)
            _emit_source_line(url, source_mode or "AUTO", index, len(urls), "selected")
            return 0
        failure = _last_failure or RuntimeError('下载未完成')
        last_category = category(failure)
        print('[2BYTEASR_ERROR] '+json.dumps(dict(category=last_category,phase='weights_downloading',host=host,
            source=source_mode,detail=redact(str(failure))),ensure_ascii=False),flush=True)
        _report_source_failure(failure, url, source_mode or 'AUTO')
        if not allow_fallback:
            print("当前指定源下载失败，不会自动改用其他源。", file=sys.stderr)
            print("请更换下载源后重试；已完成分片会保留。", flush=True)
            return 1
    print("所有候选下载源均失败；已完成分片仍会保留。", file=sys.stderr)
    if last_category == "source_unavailable":
        print("source_unavailable", flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
