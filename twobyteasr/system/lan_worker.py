"""Session-scoped 2ByteASR node. One GPU queue, bounded HTTP, no HTTP file paths.

Only locally selected executables/models are usable. Each run owns a fresh
private directory; uploaded content and completed results last until shutdown.
The paired clients of one node form one trust domain.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import signal
import ssl
import stat
import sys
import tempfile
import threading
import time

from .lan_client import (CHUNK, KEY_ENV, TERMINAL, LanError, file_digest, lan_address,
                         request_signature, response_signature)
from .processes import popen_hidden_subprocess, sanitized_child_environment

_SHA = r"[a-f0-9]{64}"
_ID = r"[a-f0-9]{32}"
_SIZE = r"[0-9]{1,12}"
_BLOB = rf"/v1/blobs/({_SHA})/({_SIZE})"
_JOB = rf"/v1/jobs/({_ID})"
_SKEW = 60
_RESULTS = {"render": {"render": "movie.mp4"}, "proxy": {"proxy": "proxy.mp4"},
            "gop": {"gop": "segment.mp4"},
            "asr": {"srt": "subtitles.srt", "project": "subtitles.2byteproj"}}
_SOURCE = Path(__file__).resolve().parents[2]


def _checked(path: Path) -> Path:
    """Reject aliases even in private storage. All names come from fixed sets or hex IDs."""
    if path.resolve() != path:
        raise LanError(403, "Invalid storage entry")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise LanError(403, "Invalid storage entry")
    return path


class _Auth:
    def __init__(self, key):
        if (not re.fullmatch(r"[\w-]{43,128}", key, re.ASCII) or len(set(key)) < 12):
            raise ValueError(f"{KEY_ENV} must be a random secret, generate it with secrets.token_urlsafe(32)")
        self.key = key.encode("ascii")
        self.epoch = secrets.token_hex(16)
        self.used = set()
        self.expiration = deque()
        self.lock = threading.Lock()

    def accept(self, method, target, length, headers):
        def one(name, pattern):
            values = headers.get_all("X-TB-" + name, [])
            if len(values) != 1 or not re.fullmatch(pattern, values[0]):
                raise LanError(401, "Authentication required")
            return values[0]

        epoch = one("Epoch", rf"(?:{_ID})?")
        stamp = one("Time", r"[0-9]{10,11}")
        nonce = one("Nonce", _ID)
        digest = one("SHA256", _SHA)
        signature = one("Signature", _SHA)
        expected_epoch = "" if (method, target) == ("GET", "/v1/session") else self.epoch
        if (epoch != expected_epoch or abs(time.time() - int(stamp)) > _SKEW
                or not hmac.compare_digest(signature, request_signature(
                    self.key, epoch, stamp, nonce, method, target, length, digest))):
            raise LanError(401, "Authentication failed")
        with self.lock:
            now = time.monotonic()
            while self.expiration and self.expiration[0][0] < now:
                self.used.discard(self.expiration.popleft()[1])
            if nonce in self.used or len(self.used) >= 65536:
                raise LanError(401, "Replay or rate limit")
            self.used.add(nonce)
            self.expiration.append((now + 2*_SKEW + 1, nonce))
        return digest, signature


@dataclass
class _Upload:
    size: int
    offset: int = 0
    digest: object = field(default_factory=hashlib.sha256)


class _Blobs:
    def __init__(self, folder, limit):
        self.folder = folder
        self.limit = limit
        self.uploads = {}
        self.lock = threading.Lock()

    def completed(self, digest):
        if not re.fullmatch(_SHA, digest):
            raise LanError(403, "Expected content ID")
        path = _checked(self.folder / digest)
        if not path.is_file():
            raise LanError(404, "Upload not complete")
        return path

    def transfer(self, digest, size, offset=None, body=None):
        if not re.fullmatch(_SHA, digest):
            raise LanError(403, "Expected content ID")
        if not 0 < size <= self.limit:
            raise LanError(413, "Invalid file size")
        with self.lock:
            complete = _checked(self.folder / digest)
            if complete.exists():
                if complete.stat().st_size != size:
                    raise LanError(409, "Size conflict")
                return {"offset": size}
            upload = self.uploads.get(digest)
            if upload and upload.size != size:
                raise LanError(409, "Upload already has a different size")
            if offset is None:
                return {"offset": upload.offset if upload else 0}
            if not body or offset + len(body) > size:
                raise LanError(422, "Invalid chunk")
            part = _checked(self.folder / (digest + ".part"))
            if not upload:
                if offset != 0:
                    raise LanError(409, "Resume from the server offset")
                if (len(self.uploads) >= 4096 or size + sum(u.size for u in self.uploads.values()) > self.limit
                        or size > shutil.disk_usage(self.folder).free - (256 << 20)):
                    raise LanError(507, "Session upload quota or disk limit reached")
                self.uploads[digest] = upload = _Upload(size)
            if offset > upload.offset:
                raise LanError(409, "Resume from the server offset")
            if offset < upload.offset:
                # Lost reply, or two clients sending identical content in different chunk sizes.
                with part.open("rb") as stream:
                    stream.seek(offset)
                    count = min(len(body), upload.offset - offset)
                    if stream.read(count) != body[:count]:
                        raise LanError(409, "Conflicting chunk")
                return {"offset": upload.offset}
            try:
                with part.open("ab" if offset else "xb") as stream:
                    if stream.tell() != offset:
                        raise OSError("Upload length changed")
                    stream.write(body)
                upload.digest.update(body)
                upload.offset += len(body)
                if upload.offset == size:
                    if upload.digest.hexdigest() != digest:
                        raise LanError(422, "Full SHA-256 mismatch")
                    part.replace(complete)
            except (OSError, LanError):
                self.uploads.pop(digest)
                part.unlink(missing_ok=True)
                raise
            return {"offset": upload.offset}


@dataclass
class _Job:
    id: str
    spec: dict
    state: str = "queued"
    events: deque = field(default_factory=lambda: deque(maxlen=100))
    stop: threading.Event = field(default_factory=threading.Event)
    results: dict = field(default_factory=dict)

    def log(self, message, **detail):
        seq = self.events[-1]["seq"] + 1 if self.events else 1
        self.events.append(dict(id=self.id, seq=seq, time_ms=time.time_ns() // 1000000, message=message, **detail))

    def snapshot(self):
        return dict(id=self.id, kind=self.spec["kind"], state=self.state,
                    events=list(self.events), results=self.results)


def _run_child(job, work, spec, lock, timeout):
    """No client options enter argv. The job owns all descendants before execution starts."""
    task = work / "task.json"
    task.write_text(json.dumps(spec), encoding="utf-8")
    env = sanitized_child_environment()
    env.pop(KEY_ENV, None)
    env.update(TWOBYTEASR_TEST_ROOT=str(work / "tmp"), HF_HUB_OFFLINE="1",
               TRANSFORMERS_OFFLINE="1", MODELSCOPE_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    events = work / "events"
    events.touch()
    module = "twobyteasr.system.lan_worker" if spec["kind"] == "gop" else "twobyteasr.system.lan_worker_cli"
    command = [sys.executable, "-B", "-X", "utf8", "-m", module, "--run-job", str(task)]
    end = time.monotonic() + timeout
    next_space_check = 0
    with events.open("rb") as log:
        process = popen_hidden_subprocess(command, purpose="LAN media task", env=env, cwd=str(_SOURCE),
                                          own_process_tree=True, start_new_session=os.name != "nt")
        try:
            while True:
                code = process.poll()
                while True:
                    pos = log.tell()
                    line = log.readline()
                    if not line.endswith(b"\n"):
                        log.seek(pos)
                        break
                    with lock:
                        job.log(**json.loads(line))
                if code is not None:
                    if code:
                        raise RuntimeError("Task failed")
                    break
                if job.stop.wait(.08):
                    raise InterruptedError()
                now = time.monotonic()
                if now >= end:
                    raise TimeoutError()
                if now >= next_space_check:
                    if shutil.disk_usage(work).free < 128 << 20:
                        raise OSError("Low disk space")
                    next_space_check = now + 1
        finally:
            if os.name == "nt":
                process._request_job.close(timeout=5)
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            process.wait(timeout=5)


class _Jobs:
    def __init__(self, folder, blobs, capabilities, settings, timeout):
        self.folder, self.blobs = folder, blobs
        self.capabilities, self.settings, self.timeout = capabilities, settings, timeout
        self.jobs = {}
        self.lock = threading.Lock()
        self.pending = queue.Queue()
        self.closed = False
        self.worker = threading.Thread(target=self._loop, name="LAN GPU queue")
        self.worker.start()

    def submit(self, key, body):
        if not re.fullmatch(_ID, key):
            raise LanError(403, "Expected job ID")
        try:
            spec = json.loads(body)
        except (ValueError, RecursionError) as exc:
            raise LanError(400, "Invalid JSON") from exc
        fields = {"kind", "media", "subtitles", "encoder", "model"}
        if isinstance(spec, dict) and spec.get("kind") == "gop":
            fields = {"kind", "media", "recipe"}
        if (type(spec) is not dict or set(spec) != fields
                or any(type(value) is not str for value in spec.values())):
            raise LanError(403, "Only task type, content IDs, encoder and model are allowed")
        if spec["kind"] not in _RESULTS:
            raise LanError(422, "Unsupported job")
        self.blobs.completed(spec["media"])
        if spec["kind"] == "gop":
            recipe = self.blobs.completed(spec["recipe"])
            if not self.capabilities.get("gop_engine") or recipe.stat().st_size > 16 << 20:
                raise LanError(422, "GOP encoder unavailable or recipe too large")
            # Decode and validate the entire bounded recipe only in the
            # isolated task process. The request thread never loads pixels.
            spec.update(encoder="auto", subtitles="", model="")
        if spec["subtitles"]:
            if spec["kind"] != "render" or self.blobs.completed(spec["subtitles"]).stat().st_size > 8 << 20:
                raise LanError(422, "Expected an SRT under 8 MiB for rendering")
        encoders = self.capabilities["encoders"]
        if spec["encoder"] != "auto" and (spec["kind"] != "render" or spec["encoder"] not in encoders):
            raise LanError(422, "Requested encoder unavailable")
        if spec["kind"] == "render" and not encoders:
            raise LanError(422, "No working H.264 encoder")
        if spec["kind"] == "asr":
            if spec["model"] not in self.capabilities["asr_models"]:
                raise LanError(422, "Select a configured local model")
        elif spec["model"]:
            raise LanError(422, "Model requires ASR")
        with self.lock:
            job = self.jobs.get(key)
            if job:
                if job.spec != spec:
                    raise LanError(409, "Job ID conflict")
                return job.snapshot()
            waiting = sum(entry.state == "queued" for entry in self.jobs.values())
            if self.closed or len(self.jobs) >= 4096 or waiting >= 64:
                raise LanError(503, "Session or queue full")
            self.jobs[key] = job = _Job(key, spec)
            job.log("queued")
            self.pending.put(job)
            return job.snapshot()

    def status(self, key, cancel=False):
        with self.lock:
            job = self.jobs.get(key)
            if not job:
                raise LanError(404, "Unknown job")
            if cancel and job.state in ("queued", "running"):
                job.stop.set()
                job.state = "cancelled" if job.state == "queued" else "cancelling"
                job.log(job.state)
            return job.snapshot()

    def inventory(self):
        with self.lock:
            states = [job.state for job in self.jobs.values()]
            return dict(self.capabilities, queue={"waiting": states.count("queued"),
                                                 "active": states.count("running") + states.count("cancelling")})

    def result(self, key, result, offset, count):
        if not 0 < count <= CHUNK:
            raise LanError(416, "Invalid chunk size")
        receipt = self.status(key)["results"].get(result)
        if receipt is None:
            raise LanError(404, "No such result")
        if offset >= receipt["size"]:
            raise LanError(416, "Offset out of range")
        with _checked(self.folder / f"{key}-{result}").open("rb") as stream:
            stream.seek(offset)
            return stream.read(count)

    def _loop(self):
        while (job := self.pending.get()) is not None:
            with self.lock:
                if job.stop.is_set():
                    continue
                job.state = "running"
                job.log("running")
            try:
                self._execute(job)
            except Exception as exc:
                with self.lock:
                    job.state = "failed"
                    previous = job.events[-1]["message"]
                    job.log(f"{type(exc).__name__} during {previous}")

    def _execute(self, job):
        results = {}
        outputs = []
        try:
            with tempfile.TemporaryDirectory(dir=self.folder, prefix="run-") as directory:
                work = Path(directory)
                spec = dict(job.spec, ffmpeg=self.settings["ffmpeg"])
                spec["source"] = str(self.blobs.completed(spec["media"]))
                if spec["kind"] == "gop":
                    spec["recipe_path"] = str(self.blobs.completed(spec["recipe"]))
                if spec["subtitles"]:
                    spec["subtitles"] = str(self.blobs.completed(spec["subtitles"]))
                if spec["kind"] == "asr":
                    spec.update(python=self.settings["python"],
                                model_dir=self.settings["models"][spec["model"]])
                elif spec["kind"] == "render" and spec["encoder"] == "auto":
                    spec["encoder"] = self.capabilities["encoders"][0]
                _run_child(job, work, spec, self.lock, self.timeout)
                for name, filename in _RESULTS[job.spec["kind"]].items():
                    source = _checked(work / filename)
                    target = _checked(self.folder / f"{job.id}-{name}")
                    size = source.stat().st_size
                    if size <= 0 or size > self.blobs.limit:
                        raise ValueError("Invalid output size")
                    results[name] = dict(size=size, sha256=file_digest(source, job.stop.is_set))
                    source.replace(target)
                    outputs.append(target)
            with self.lock:
                if not job.stop.is_set():
                    job.results = results
                    job.state = "done"
                    job.log("verified", percent=100)
                    return
        except InterruptedError:
            if not job.stop.is_set():
                raise
        finally:
            if not job.results:
                for path in outputs:
                    path.unlink(missing_ok=True)
        with self.lock:
            job.state = "cancelled"
            job.log("cancelled")

    def close(self):
        with self.lock:
            self.closed = True
            for job in self.jobs.values():
                if job.state not in TERMINAL:
                    job.stop.set()
            self.pending.put(None)
        self.worker.join(timeout=20)
        if self.worker.is_alive():
            raise TimeoutError("Node still cleaning up an active job")


class _Handler(BaseHTTPRequestHandler):
    timeout = 15

    def setup(self):
        if self.server.tls:
            self.request.settimeout(self.timeout)
            self.request = self.connection = self.server.tls.wrap_socket(self.request, server_side=True)
        super().setup()

    def log_message(self, *args):
        # No URLs, errors from tools or request headers in HTTP logs.
        pass

    def _dispatch(self, body):
        method, target = self.command, self.path
        if method == "GET":
            if target == "/v1/session":
                return {"epoch": self.server.auth.epoch}
            if target == "/v1/capabilities":
                return self.server.jobs.inventory()
            if match := re.fullmatch(_BLOB, target):
                return self.server.blobs.transfer(match[1], int(match[2]))
            if match := re.fullmatch(_JOB, target):
                return self.server.jobs.status(match[1])
            if match := re.fullmatch(_JOB + rf"/results/(srt|project|proxy|render|gop)/({_SIZE})/({_SIZE})", target):
                return self.server.jobs.result(match[1], match[2], int(match[3]), int(match[4]))
        elif method == "PUT":
            if match := re.fullmatch(_BLOB + rf"/({_SIZE})/({_SHA})", target):
                if match[4] != self.headers["X-TB-SHA256"]:
                    raise LanError(422, "Chunk SHA-256 mismatch")
                return self.server.blobs.transfer(match[1], int(match[2]), int(match[3]), body)
        elif method == "POST":
            if match := re.fullmatch(_JOB, target):
                return self.server.jobs.submit(match[1], body)
            if not body and (match := re.fullmatch(_JOB + "/cancel", target)):
                return self.server.jobs.status(match[1], cancel=True)
        raise LanError(403, "Forbidden route")

    def _request(self):
        signature = None
        self.close_connection = True
        try:
            lengths = self.headers.get_all("Content-Length", ["0"])
            if (len(lengths) != 1 or not re.fullmatch("[0-9]{1,10}", lengths[0])
                    or "Transfer-Encoding" in self.headers or "Expect" in self.headers):
                raise LanError(400, "Invalid framing")
            if (not self.path.isascii() or len(self.path) > 256
                    or self.requestline.split()[1] != self.path):
                raise LanError(403, "Forbidden route")
            length = int(lengths[0])
            digest, signature = self.server.auth.accept(self.command, self.path, length, self.headers)
            if length > {"PUT": CHUNK, "POST": 4096}.get(self.command, 0):
                raise LanError(413, "Invalid body size")
            body = self.rfile.read(length)
            if len(body) != length or not hmac.compare_digest(hashlib.sha256(body).hexdigest(), digest):
                raise LanError(422, "Body SHA-256 mismatch")
            payload, code = self._dispatch(body), 200
        except LanError as exc:
            payload, code = {"error": str(exc)}, exc.status
        except Exception:
            payload, code = {"error": "Node request failed"}, 500
        binary = isinstance(payload, bytes)
        data = payload if binary else json.dumps(payload).encode()
        try:
            self.send_response_only(code)
            self.send_header("Content-Type", "application/octet-stream" if binary else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            if signature:
                self.send_header("X-TB-Signature", response_signature(self.server.auth.key, signature, code, data))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass  # A retry is safe even if the reply was lost after committing.

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_OPTIONS = _request


class LanServer(ThreadingHTTPServer):
    """Owned by the CLI. Run in a fresh private directory, never an HTTP document root."""

    daemon_threads = False
    allow_reuse_address = False

    def __init__(self, address, key, folder, capabilities, settings, *, timeout=21600, limit=256 << 30, tls=None):
        host, port = address
        self.auth = _Auth(key)
        self.tls = tls
        self.slots = threading.BoundedSemaphore(16)
        super().__init__((lan_address(host), port), _Handler)
        self.blobs = _Blobs(folder, limit)
        try:
            from ..exports.gop_incremental_render import _engine
            engine = _engine()
        except (ImportError, OSError, RuntimeError):
            engine = ""  # A W14 node may still run proxy, render and ASR.
        self.jobs = _Jobs(folder, self.blobs, dict(capabilities, gop_engine=engine), settings, timeout)

    def verify_request(self, request, client_address):
        try:
            lan_address(client_address[0])
        except ValueError:
            return False
        return self.slots.acquire(blocking=False)

    def handle_error(self, request, client_address):
        # Expected disconnects and failed TLS handshakes carry no useful task diagnostics.
        if not isinstance(sys.exc_info()[1], (ssl.SSLError, TimeoutError, ConnectionError)):
            super().handle_error(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def server_close(self):
        try:
            if hasattr(self, "jobs"):
                self.jobs.close()
        finally:
            super().server_close()


def _gop_job(descriptor):
    """Consume a worker-owned descriptor, never paths or commands from the client."""
    from .lan_worker_cli import _log, _require_profile
    from ..exports.gop_incremental_render import encode_gop, validate_recipe
    _require_profile(descriptor.parent / "tmp")
    spec = json.loads(descriptor.read_text(encoding="utf8"))
    os.chdir(descriptor.parent)
    _log("GOP input verification")
    source, recipe = _checked(Path(spec["source"])), _checked(Path(spec["recipe_path"]))
    if (spec["kind"] != "gop" or source.name != spec["media"] or recipe.name != spec["recipe"]
            or file_digest(recipe) != spec["recipe"]):
        raise ValueError("GOP input changed")
    validate_recipe(recipe, source_sha256=spec["media"])
    # encode_gop recomputes the actual master digest, checks the source video
    # contract and only then opens an independent IDR encoder.
    _log("GOP encoding")
    encode_gop(source, recipe, Path("segment.mp4"))
    _log("GOP output verification")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--run-job":
        raise SystemExit("Start a node with python -m twobyteasr.system.lan_worker_cli")
    _gop_job(Path(sys.argv[2]))
