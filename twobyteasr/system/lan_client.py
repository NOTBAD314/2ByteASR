"""Signed, resumable transfers to one trusted 2ByteASR node.

No proxies, redirects or user-supplied server paths. HTTP authenticates bytes
but does not hide them. Use the HTTPS option on a shared or untrusted LAN.
"""

from __future__ import annotations

import argparse
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import hmac
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

CHUNK = 4 << 20
KEY_ENV = "TWOBYTEASR_LAN_KEY"
_HEX = re.compile("[0-9a-f]{64}")
_PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
TERMINAL = {"cancelled", "failed", "done"}


class LanError(RuntimeError):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class _WaitExpired(TimeoutError):
    """An explicit user deadline, distinct from socket.timeout."""


class DownloadInterrupted(LanError):
    """A later client with the same key can resume this result, even in a new process."""

    def __init__(self, job_id, resume_from, offset):
        self.job_id = job_id
        self.resume_from = resume_from
        self.offset = offset
        super().__init__(503, f"Download interrupted. Job {job_id}, {offset} bytes received, "
                         f"resume_from={resume_from}")


def _publish_new(temporary: Path, target: Path):
    if os.name == "nt":
        os.rename(temporary, target)  # Exclusive on Windows, including volumes without hard links.
    elif sys.platform == "darwin":
        # macOS removable volumes need not support hard links.
        import ctypes
        if ctypes.CDLL(None, use_errno=True).renamex_np(os.fsencode(temporary), os.fsencode(target), 4):
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), target)
    else:
        os.link(temporary, target)
        temporary.unlink()


def lan_address(host: str) -> str:
    ip = ipaddress.IPv4Address("127.0.0.1" if host == "localhost" else host)
    if not (ip.is_loopback or any(ip in network for network in _PRIVATE)):
        raise ValueError("Use a specific loopback or RFC 1918 IPv4 address")
    return str(ip)


def file_digest(path: Path, cancelled=None) -> str:
    with path.open("rb") as source:
        return _stream_digest(source, cancelled)


def _stream_digest(source, cancelled=None):
    digest = hashlib.sha256()
    for chunk in iter(lambda: source.read(CHUNK), b""):
        if cancelled and cancelled():
            raise InterruptedError("transfer cancelled")
        digest.update(chunk)
    return digest.hexdigest()


def _mac(key: bytes, *fields) -> str:
    return hmac.digest(key, "\n".join(map(str, fields)).encode("ascii"), "sha256").hex()


def request_signature(key, epoch, stamp, nonce, method, target, length, digest):
    return _mac(key, "2byte-lan-request-v1", epoch, stamp, nonce, method, target, length, digest)


def response_signature(key, request_mac, status, body):
    return _mac(key, "2byte-lan-response-v1", request_mac, status, hashlib.sha256(body).hexdigest())


def signed_headers(key: bytes, epoch: str, method: str, target: str, body: bytes) -> dict:
    stamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    digest = hashlib.sha256(body).hexdigest()
    return {
        "Content-Length": str(len(body)),
        "Content-Type": "application/octet-stream" if method == "PUT" else "application/json",
        "X-TB-Epoch": epoch,
        "X-TB-Time": stamp,
        "X-TB-Nonce": nonce,
        "X-TB-SHA256": digest,
        "X-TB-Signature": request_signature(key, epoch, stamp, nonce, method, target, len(body), digest),
    }


class LanClient:
    """Use a new client after a server restart. One request owns one connection."""

    def __init__(self, url: str, key: str, *, timeout=20, retries=5, cafile=None):
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or parsed.username is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("Use http[s]://private-ip:port")
        self.host = lan_address(parsed.hostname or "")
        self.port = parsed.port or 8848
        self.context = ssl.create_default_context(cafile=cafile) if parsed.scheme == "https" else None
        if cafile and not self.context:
            raise ValueError("A CA file requires HTTPS")
        if not key or retries < 0 or timeout <= 0:
            raise ValueError("Missing key or invalid retry settings")
        self._key = key.encode("ascii")
        self.timeout = timeout
        self.retries = retries
        self._epoch = ""

    def _once(self, method, target, body):
        epoch = "" if target == "/v1/session" else self._epoch
        headers = signed_headers(self._key, epoch, method, target, body)
        if self.context:
            connection = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=self.context)
        else:
            connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            connection.request(method, target, body, headers)
            with connection.getresponse() as response:
                if response.status == 401:
                    raise LanError(401, "Pairing failed. Check the key, node session and both clocks.")
                if response.length is None or not 0 <= response.length <= CHUNK:
                    raise LanError(502, "Invalid response length")
                data = response.read()
                signature = response.getheader("X-TB-Signature", "")
                expected = response_signature(self._key, headers["X-TB-Signature"], response.status, data)
                if not _HEX.fullmatch(signature) or not hmac.compare_digest(expected, signature):
                    raise LanError(502, "Response authentication failed")
                if response.status != 200:
                    raise LanError(response.status, json.loads(data)["error"])
                return data
        finally:
            connection.close()

    def _request(self, method, target, body=b"", *, binary=False):
        if not self._epoch and target != "/v1/session":
            self._epoch = self._request("GET", "/v1/session")["epoch"]
        for attempt in range(self.retries + 1):
            try:
                data = self._once(method, target, body)
                return data if binary else json.loads(data)
            except ssl.SSLError:
                raise
            except (OSError, http.client.HTTPException):
                if attempt == self.retries:
                    raise
                # Re-sign with a new nonce, reuse the exact job ID or byte offset.
                time.sleep(min(2, .15 * 2**attempt))

    def capabilities(self) -> dict:
        return self._request("GET", "/v1/capabilities")

    def upload(self, source, *, chunk_size=CHUNK, progress=None, cancelled=None) -> str:
        """Return the full SHA-256. Call again with the same file to resume."""
        path = Path(source)
        if not path.is_file() or not 0 < chunk_size <= CHUNK:
            raise ValueError("Expected a regular file and a supported chunk size")

        def version(info):
            return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

        with path.open("rb") as stream:
            original = version(os.fstat(stream.fileno()))
            size = original[2]
            if not size:
                raise ValueError("Expected a non-empty file")
            digest = _stream_digest(stream, cancelled)
            target = f"/v1/blobs/{digest}/{size}"
            offset = self._request("GET", target)["offset"]
            if progress:
                progress(offset, size)
            while offset < size:
                if cancelled and cancelled():
                    raise InterruptedError("Upload cancelled")
                stream.seek(offset)
                chunk = stream.read(min(chunk_size, size-offset))
                if not chunk:
                    raise OSError("Input file changed while uploading")
                suffix = f"/{offset}/{hashlib.sha256(chunk).hexdigest()}"
                reply = self._request("PUT", target + suffix, chunk)
                if not offset < reply["offset"] <= size:
                    raise LanError(502, "Invalid upload receipt")
                offset = reply["offset"]
                if progress:
                    progress(offset, size)
            # Also check deduplication hits. An editor may have published a
            # different file at this path while the node answered.
            if version(os.fstat(stream.fileno())) != original or version(path.stat()) != original:
                raise OSError("Input file changed while uploading")
        return digest

    def submit(self, kind: str, media: str, *, subtitles="", encoder="auto", model="", job_id=None) -> str:
        """media and optional UTF-8 SRT subtitles are IDs returned by upload()."""
        job_id = job_id or secrets.token_hex(16)
        spec = dict(kind=kind, media=media, subtitles=subtitles, encoder=encoder, model=model)
        return self._request("POST", f"/v1/jobs/{job_id}", json.dumps(spec).encode())["id"]

    def submit_gop(self, media: str, recipe: str, *, job_id=None) -> str:
        """Two verified blob IDs only. The worker constructs the encoder locally."""
        job_id = job_id or secrets.token_hex(16)
        if (not _HEX.fullmatch(media) or not _HEX.fullmatch(recipe)
                or not re.fullmatch("[0-9a-f]{32}", job_id)):
            raise ValueError("Expected uploaded master and GOP recipe IDs")
        spec = dict(kind="gop", media=media, recipe=recipe)
        result = self._request("POST", f"/v1/jobs/{job_id}", json.dumps(spec).encode())
        if not isinstance(result, dict) or result.get("id") != job_id or result.get("kind") != "gop":
            raise LanError(502, "GOP submission receipt mismatch")
        return job_id

    def status(self, job_id) -> dict:
        return self._request("GET", f"/v1/jobs/{job_id}")

    def cancel(self, job_id) -> dict:
        return self._request("POST", f"/v1/jobs/{job_id}/cancel")

    def wait(self, job_id, *, timeout=21600, on_event=None, interval=.25) -> dict:
        """Poll the bounded event log. On timeout, the job can still be resumed or cancelled."""
        end = time.monotonic() + timeout
        seen = 0
        while True:
            status = self.status(job_id)
            if on_event:
                for event in status["events"]:
                    if event["seq"] > seen:
                        on_event(event)
                        seen = event["seq"]
            if status["state"] in TERMINAL:
                return status
            if time.monotonic() >= end:
                raise _WaitExpired(f"LAN job {job_id} is still active")
            time.sleep(interval)

    def download(self, job_id, destination, *, result=None, chunk_size=CHUNK, progress=None,
                 resume_from=None) -> Path:
        """Pass DownloadInterrupted.resume_from to continue a verified local prefix."""
        if not 0 < chunk_size <= CHUNK:
            raise ValueError("Invalid chunk size")
        output = Path(destination)
        try:
            status = self.status(job_id)
        except (OSError, http.client.HTTPException) as exc:
            raise LanError(503, f"Could not retrieve job {job_id}. Try download again.") from exc
        if result is None:
            result = status["kind"]
            if result == "asr":
                result = "project" if output.suffix.lower() == ".2byteproj" else "srt"
        if result not in status["results"]:
            raise LanError(409, f"LAN job {job_id} has no {result} result ({status['state']})")
        receipt = status["results"][result]
        if output.exists():
            raise FileExistsError(output)
        output.parent.mkdir(exist_ok=True, parents=True)

        def partial_name(stream):
            # The signed name binds the local file, destination, exact result
            # and full prefix. Never adopt a file merely because it ends in .part.
            info = os.fstat(stream.fileno())
            stream.seek(0)
            binding = json.dumps([str(output.resolve()), job_id, result, receipt["sha256"], receipt["size"],
                                  info.st_dev, info.st_ino, info.st_size, _stream_digest(stream)])
            return ".lan-" + _mac(self._key, "download-prefix-v1", binding) + ".part"

        if resume_from is None:
            handle, name = tempfile.mkstemp(prefix=".lan-", dir=output.parent)
            temporary, stream = Path(name), os.fdopen(handle, "w+b")
        else:
            temporary = Path(resume_from)
            info = temporary.lstat()
            if (temporary.parent.resolve() != output.parent.resolve() or not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1 or info.st_size > receipt["size"]
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or not re.fullmatch(r"\.lan-[0-9a-f]{64}\.part", temporary.name)):
                raise ValueError("Invalid download prefix")
            stream = temporary.open("r+b")
        owned = resume_from is None
        interrupted = None
        try:
            with stream:
                if not owned:
                    if not hmac.compare_digest(temporary.name, partial_name(stream)):
                        raise ValueError("Download prefix does not belong to this job and destination")
                    owned = True
                offset = stream.tell()
                while offset < receipt["size"]:
                    target = f"/v1/jobs/{job_id}/results/{result}/{offset}/{chunk_size}"
                    try:
                        data = self._request("GET", target, binary=True)
                    except (OSError, http.client.HTTPException) as exc:
                        interrupted = exc
                        break
                    if not data or offset + len(data) > receipt["size"]:
                        raise LanError(502, "Invalid result chunk")
                    stream.write(data)
                    offset += len(data)
                    if progress:
                        progress(offset, receipt["size"])
                stream.flush()
                os.fsync(stream.fileno())
                if interrupted:
                    retained = temporary.with_name(partial_name(stream))
            if interrupted:
                if temporary != retained:
                    _publish_new(temporary, retained)
                owned = False
                raise DownloadInterrupted(job_id, retained, offset) from interrupted
            if not hmac.compare_digest(file_digest(temporary), receipt["sha256"]):
                raise LanError(502, "Result SHA-256 mismatch")
            _publish_new(temporary, output)
            owned = False
            return output
        finally:
            if owned:
                temporary.unlink(missing_ok=True)

    def offload(self, kind, source, destination, *, subtitles=None, encoder="auto", model="",
                on_event=None, timeout=21600) -> Path:
        """Upload, queue, monitor and return the verified local result."""
        if Path(destination).exists():
            raise FileExistsError(destination)
        suffixes = {"asr": (".srt", ".2byteproj"), "render": (".mp4",), "proxy": (".mp4",)}
        if Path(destination).suffix.lower() not in suffixes.get(kind, ()):
            raise ValueError("Choose ASR (.srt or .2byteproj), render or proxy (.mp4)")
        if ((subtitles or encoder != "auto") and kind != "render") or (model and kind != "asr"):
            raise ValueError("Only render accepts captions/encoder. Only ASR accepts a model.")
        caps = self.capabilities()
        if kind == "asr":
            if not model:
                model = next((name for name in caps["asr_models"] if name != "test"), "")
            if model not in caps["asr_models"]:
                raise LanError(422, "No matching local speech model on the selected node")
        if kind == "render" and (not caps["encoders"] or encoder != "auto" and encoder not in caps["encoders"]):
            raise LanError(422, "No matching encoder on the selected node")
        media = self.upload(source)
        captions = self.upload(subtitles) if subtitles else ""
        job_id = secrets.token_hex(16)
        try:
            self.submit(kind, media, subtitles=captions, encoder=encoder, model=model, job_id=job_id)
            state = self.wait(job_id, timeout=timeout, on_event=on_event)
        except (KeyboardInterrupt, _WaitExpired):
            try:
                self.cancel(job_id)
            except (OSError, http.client.HTTPException, LanError) as exc:
                raise LanError(503, f"Cancellation unconfirmed. Check job {job_id} before submitting again.") from exc
            raise
        except (OSError, http.client.HTTPException) as exc:
            raise LanError(503, f"Connection lost. Check job {job_id} before submitting again.") from exc
        if state["state"] != "done":
            raise LanError(409, f"Job {job_id} {state['state']}: {state['events'][-1]['message']}")
        return self.download(job_id, destination)


class _GopJournal:
    """One small atomic receipt per content key. Never persist pairing material or paths."""

    def __init__(self, directory):
        from ..storage.portable_transfer import local_path
        self.directory = local_path(Path(directory) / "gop-v1", base=Path.cwd())
        self.directory.mkdir(parents=True, exist_ok=True)

    def lease(self):
        from ..recognition.task_journal import FileLease
        return FileLease(self._path("writer.lock"))

    def _path(self, name):
        from ..storage.portable_transfer import local_path
        return local_path(self.directory / name)

    def segment(self, key):
        return self._path(key + ".mp4")

    def read(self, key):
        try:
            with self._path(key + ".json").open("rb") as stream:
                raw = stream.read(4097)
            if len(raw) <= 4096:
                record = json.loads(raw)
                stamp = record.pop("checksum")
                if (record["key"] == key and record["version"] == 1
                        and self._stamp(record) == stamp
                        and type(record["attempts"]) is int and record["attempts"] > 0
                        and re.fullmatch("[0-9a-f]{32}", record["job"])):
                    return record
        except (FileNotFoundError, KeyError, TypeError, ValueError, RecursionError, AttributeError):
            pass
        return {}

    @staticmethod
    def _stamp(record):
        return hashlib.sha256(json.dumps(record, sort_keys=True, allow_nan=False).encode()).hexdigest()

    def save(self, record):
        from ..storage.atomic_files import write_text_atomic
        data = dict(record, checksum=self._stamp(record))
        write_text_atomic(self._path(record["key"] + ".json"), json.dumps(data))

    def recover(self, task, cancelled):
        from ..exports.gop_incremental_render import validate_segment
        record = self.read(task.key)
        if record.get("state") != "verified":
            return None
        segment = self.segment(task.key)
        try:
            if record.get("sha256") == validate_segment(task, segment, cancelled=cancelled):
                return record
        except InterruptedError:
            raise
        except (OSError, ValueError):
            pass
        return None

    def install(self, task, verified, cancelled):
        """Copy into the renderer's disposable work directory without sharing a mutable inode."""
        source, target = self.segment(task.key), Path(task.output)
        if os.path.lexists(target):
            raise FileExistsError(target)
        digest = hashlib.sha256()
        with tempfile.TemporaryDirectory(prefix=".gop-copy-", dir=target.parent) as staging:
            tmp = Path(staging) / "segment"
            with source.open("rb") as reader, tmp.open("xb") as output:
                while chunk := reader.read(CHUNK):
                    if cancelled():
                        raise InterruptedError("GOP assembly cancelled")
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != verified:
                raise ValueError("Verified GOP changed during assembly")
            _publish_new(tmp, target)


class _DispatchStop:
    def __init__(self, *checks):
        self.checks = [check for check in checks if check]
        self.event = threading.Event()

    def __call__(self):
        return self.event.is_set() or any(check() for check in self.checks)

    def check(self):
        if self():
            raise InterruptedError("GOP dispatch cancelled")


def _gop_status(client, job):
    """Only a complete, authenticated result may advance the local journal."""
    status = client.status(job)
    if (not isinstance(status, dict) or status.get("id") != job or status.get("kind") != "gop"
            or status.get("state") not in ("queued", "running", "cancelling", "done", "failed", "cancelled")):
        raise LanError(502, "Malformed GOP job receipt")
    if status["state"] == "done":
        results = status.get("results")
        row = results.get("gop") if isinstance(results, dict) else None
        if (not isinstance(row, dict) or not isinstance(row.get("sha256"), str)
                or not _HEX.fullmatch(row["sha256"]) or type(row.get("size")) is not int or row["size"] <= 0):
            raise LanError(502, "Incomplete GOP output receipt")
    return status


class LanGopDispatcher:
    """Callable for render_incremental(dispatch=...) and DeliveryQueue.run(dispatch=...).

    One slot per paired node. A failed node is retired for this invocation.
    Recreate the dispatcher with the same directory and fresh paired clients
    to resume even when no old worker process or renderer temp folder remains.
    """

    def __init__(self, clients, directory, *, timeout=600, interval=.15, cancelled=None, on_event=None):
        self.clients = tuple(clients)
        self.endpoints = tuple((c.host, c.port) for c in self.clients)
        if not self.clients or len(self.clients) > 64 or len(set(self.endpoints)) != len(self.clients):
            raise ValueError("Choose 1 to 64 distinct paired nodes")
        if not all(math.isfinite(v) and v > 0 for v in (timeout, interval)):
            raise ValueError("Expected positive LAN time limits")
        self.timeout, self.interval = timeout, interval
        self.cancelled, self.on_event = cancelled, on_event
        self.journal = _GopJournal(directory)
        self._events = threading.Lock()
        self.last_run = {}

    def _emit(self, phase, node, task, **detail):
        if self.on_event:
            with self._events:
                self.on_event(dict(phase=phase, node=node, key=task.key,
                                   start=task.start, stop=task.stop, **detail))

    def _one(self, index, task, expected, uploads, halt):
        from ..exports.gop_incremental_render import _engine, validate_segment
        client = self.clients[index]
        halt.check()
        if not uploads:
            caps = client.capabilities()
            if not isinstance(caps, dict) or caps.get("gop_engine") != _engine():
                raise LanError(422, "Node lacks a matching closed-GOP encoder")
        if expected not in uploads:
            media = client.upload(task.source, cancelled=halt)
            if media != expected:
                raise ValueError("Master changed during upload")
            uploads.add(media)
        recipe = client.upload(task.recipe, cancelled=halt)
        endpoint = hashlib.sha256(repr(self.endpoints[index]).encode()).hexdigest()
        receipt = self.journal.read(task.key)
        # A lost POST response is harmless. The exact ID and job body are
        # idempotent for this session, including a ready but undownloaded job.
        same = (receipt.get("state") == "issued" and receipt.get("node") == endpoint
                and receipt.get("epoch") == client._epoch and receipt.get("recipe") == recipe)
        job = receipt["job"] if same else secrets.token_hex(16)
        attempt = dict(version=1, key=task.key, source=expected, recipe=recipe, node=endpoint,
                       epoch=client._epoch, job=job, state="issued", attempts=receipt.get("attempts", 0)+1)
        self.journal.save(attempt)
        halt.check()
        client.submit_gop(expected, recipe, job_id=job)
        self._emit("submitted", index, task, job=job, attempt=attempt["attempts"])
        deadline = time.monotonic() + self.timeout
        prior = ""
        try:
            while True:
                halt.check()
                status = _gop_status(client, job)
                state = status["state"]
                if state != prior:
                    self._emit(state, index, task, job=job)
                    prior = state
                if state in TERMINAL:
                    if state != "done":
                        self.journal.save(dict(attempt, state=state))
                        raise LanError(409, "Node did not finish its GOP")
                    break
                if time.monotonic() >= deadline:
                    raise _WaitExpired("GOP deadline reached")
                halt.event.wait(self.interval)
            halt.check()
            with tempfile.TemporaryDirectory(prefix=".receive-", dir=self.journal.directory) as temp:
                path = Path(temp) / "segment.mp4"
                try:
                    client.download(job, path, result="gop", progress=lambda *_: halt.check())
                except (TypeError, AttributeError, KeyError) as exc:
                    raise LanError(502, "Invalid GOP result") from exc
                digest = validate_segment(task, path, cancelled=halt)
                if digest != status["results"]["gop"]["sha256"]:
                    raise LanError(502, "Node changed the result receipt")
                # A crash between these two writes leaves a receipt that fails
                # recovery. An earlier result is never accepted for a new key.
                self.journal.save(dict(attempt, state="verified", sha256=digest))
                path.replace(self.journal.segment(task.key))
            self._emit("verified", index, task, job=job, sha256=digest)
            return digest
        except (InterruptedError, _WaitExpired):
            try:
                client.cancel(job)
                self.journal.save(dict(attempt, state="cancelled"))
            except (LanError, OSError, http.client.HTTPException):
                pass
            raise

    def __call__(self, tasks):
        self.dispatch_gops(tasks)

    def dispatch_gops(self, tasks, *, cancelled=None):
        from ..exports.gop_incremental_render import validate_recipe
        tasks = tuple(tasks)
        with self.journal.lease():
            halt = _DispatchStop(cancelled, self.cancelled)
            pending, ready, sources, targets = deque(), {}, {}, set()
            uploads = [set() for _ in self.clients]
            summary = self.last_run = dict(requested=len(tasks), recovered=0, verified=0,
                                           failures=[], completed_by={}, reassigned=[])
            seen = set()
            for task in tasks:
                halt.check()
                if not _HEX.fullmatch(task.key) or task.key in seen or task.output.resolve() in targets:
                    raise ValueError("Duplicate or invalid GOP request")
                if os.path.lexists(task.output) or task.output.resolve().is_relative_to(self.journal.directory):
                    raise ValueError("GOP outputs must be new and separate from the journal")
                seen.add(task.key)
                targets.add(task.output.resolve())
                if task.source not in sources:
                    sources[task.source] = file_digest(task.source, halt)
                if validate_recipe(task.recipe, source_sha256=sources[task.source]) != task.key:
                    raise ValueError("Stale recipe for the requested GOP")
                recovered = self.journal.recover(task, halt)
                if recovered:
                    ready[task.key] = recovered["sha256"]
                    summary["recovered"] += 1
                    self._emit("recovered", None, task)
                else:
                    pending.append(task)
            free, running = deque(range(len(self.clients))), {}
            with ThreadPoolExecutor(max_workers=len(self.clients), thread_name_prefix="LAN GOP") as pool:
                try:
                    while pending or running:
                        halt.check()
                        while pending and free:
                            halt.check()
                            task, node = pending.popleft(), free.popleft()
                            future = pool.submit(self._one, node, task, sources[task.source], uploads[node], halt)
                            running[future] = node, task
                        if not running:
                            raise LanError(503, f"No matching node left. {len(ready)}/{len(tasks)} GOPs verified. "
                                           f"Resume with the same journal: {self.journal.directory}")
                        completed, _ = wait(running, timeout=self.interval, return_when=FIRST_COMPLETED)
                        for future in completed:
                            node, task = running.pop(future)
                            try:
                                digest = future.result()
                            except InterruptedError:
                                raise
                            except (LanError, OSError, ValueError, http.client.HTTPException) as exc:
                                summary["failures"].append(dict(node=node, key=task.key, error=type(exc).__name__))
                                self._emit("retired", node, task, error=str(exc))
                                pending.appendleft(task)
                                if running or free:
                                    summary["reassigned"].append(task.key)
                                continue
                            ready[task.key] = digest
                            summary["completed_by"][task.key] = node
                            summary["verified"] += 1
                            free.append(node)
                except BaseException:
                    halt.event.set()
                    raise
            for source, identity in sources.items():
                if file_digest(source, halt) != identity:
                    raise ValueError("Master changed while nodes were encoding")
            for task in tasks:
                halt.check()
                self.journal.install(task, ready[task.key], halt)


def open_asr_project(result, source, *, media_service=None):
    """Bind the original locally in memory, keeping the verified download byte-for-byte."""
    from ..media.media_service import GLOBAL_MEDIA_SERVICE
    from ..projects.studio_project import hydrate_media_contract, load_project
    from ..timeline.studio_edit_sequence import identity_sequence, store_sequence

    project = load_project(result)
    receipt = project.generation_metadata.get("lan_asr") or {}
    original = Path(source).resolve(strict=True)
    if project.media_pool or receipt.get("media_sha256") != file_digest(original):
        raise ValueError("Not an unbound LAN project for this exact source")
    identity = (media_service or GLOBAL_MEDIA_SERVICE).metadata(original).to_dict()
    hydrate_media_contract(project, identity, source_path=original)
    project.validate()
    # A detached, subtitle-only download starts with a zero-length sequence.
    # Hydration fills the graph, but the live sequence can still refer to
    # an empty source. Rebuild its identity before the first projection.
    view = identity_sequence(project.media)
    if project.video_tracks and project.video_tracks[0].clips:
        view.segments[0].id = project.video_tracks[0].clips[0].id
        view.video_track_locked = project.video_tracks[0].locked
    store_sequence(project, view)
    return project


def main():
    parser = argparse.ArgumentParser(description=f"2ByteASR LAN client. Set {KEY_ENV} before use.")
    parser.add_argument("url")
    parser.add_argument("action", choices=("capabilities", "render", "asr", "proxy", "status", "cancel", "download"))
    parser.add_argument("source", nargs="?", help="Media file, or job ID for status/cancel/download")
    parser.add_argument("destination", nargs="?")
    parser.add_argument("--subtitles", help="UTF-8 SRT to burn in")
    parser.add_argument("--model", default="")
    parser.add_argument("--encoder", default="auto")
    parser.add_argument("--cafile")
    parser.add_argument("--resume-from", type=Path, help="Verified .part path from a previous download")
    args = parser.parse_args()
    if not os.environ.get(KEY_ENV):
        parser.error(f"Set {KEY_ENV} to the pairing key")
    client = LanClient(args.url, os.environ.pop(KEY_ENV), cafile=args.cafile)
    if args.resume_from and args.action != "download":
        parser.error("--resume-from is only valid for download")
    if args.action == "capabilities":
        print(json.dumps(client.capabilities(), indent=2))
    elif args.action in ("status", "cancel"):
        if not args.source:
            parser.error("Provide a job ID")
        action = client.status if args.action == "status" else client.cancel
        print(json.dumps(action(args.source), indent=2))
    else:
        if not args.source or not args.destination:
            parser.error("Provide source or job ID, and destination")
        if args.action == "download":
            print(client.download(args.source, args.destination, resume_from=args.resume_from))
        else:
            print(client.offload(args.action, args.source, args.destination, subtitles=args.subtitles,
                                 encoder=args.encoder, model=args.model, on_event=print))


if __name__ == "__main__":
    try:
        main()
    except (LanError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
