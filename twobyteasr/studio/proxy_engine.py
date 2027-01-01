"""Opt-in CPU preview. No proxy path ever crosses into project or export objects."""

from __future__ import annotations

import json
import mmap
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import OrderedDict, deque
from pathlib import Path

import psutil

from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR as governor
from ..system.resource_governor import ResourceKind
from ..i18n import tr

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
    subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0
)
SEG = 2_000_000


def invoke(exe, **job):
    result = subprocess.run(
        [exe],
        input=json.dumps(job).encode(),
        capture_output=True,
        creationflags=FLAGS,
        timeout=90,
        check=False,
    )
    if result.returncode:
        raise OSError(result.stderr.decode(errors="replace")[-500:])
    return json.loads(result.stdout)


class Reader:
    def __init__(self, exe, cache, binding):
        self.binding = binding
        tag = "tubai-picture-" + uuid.uuid4().hex
        self.buf = mmap.mmap(-1, 8 * 1024 * 1024, tagname=tag)
        self.proc = None
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).with_name("proxy_decode.py"))],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.send({"tag": tag, "exe": str(exe), "cache": str(cache), "binding": binding})
        except BaseException:
            self.close()
            raise

    def send(self, job):
        self.proc.stdin.write((json.dumps(job) + chr(10)).encode())
        self.proc.stdin.flush()

    def decode(self, *request):
        self.send(request)
        row = self.proc.stdout.readline()
        if not row:
            raise OSError(tr("预览工作进程离线，已回原片"))
        result = json.loads(row)
        if not isinstance(result, list) or len(result) != 5 or any(type(v) is not int for v in result):
            return None
        w, h, stride, size, pts = result
        us, lo, hi = request
        # The shared slot keeps its previous contents on a failed decode.
        # Only a complete RGB row set for this request may cover the original.
        if not (w > 0 and h > 0 and stride >= w * 3 and stride * h <= size <= len(self.buf)
                and lo <= pts <= us < hi):
            return None
        return (w, h, stride, self.buf[:size]), pts

    def interrupt(self):
        # A blocking pipe read cannot observe Engine.stop. Only signal our
        # own decoder here. Its reader thread retains ownership of the slot.
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                if proc.poll() is None:
                    raise

    def close(self):
        proc, self.proc = self.proc, None
        try:
            if proc is None:
                return
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(0.3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(2)
        finally:
            try:
                if proc is not None:
                    proc.stdout.close()
            finally:
                self.buf.close()


def busy():
    snapshot = governor.snapshot()
    return (
        governor.should_yield(ResourceKind.PROXY)
        or snapshot.active.get("EXPORT", 0)
        or snapshot.active.get("ASR", 0)
        or psutil.cpu_percent() > 80
        or psutil.virtual_memory().available < 2 * 1024**3
    )


class Engine:
    """Independent latest-only decoder and cooperative, single-segment builder."""

    def __init__(
        self, exe, cache, deliver, notify, cap=8 << 30, mode="auto", fill=False
    ):
        self.exe = exe
        self.cache = Path(cache)
        self.cap = cap
        self.mode = mode
        self.fill = fill
        self.deliver = deliver
        self.notify = notify
        self.cv = threading.Condition()
        self.stop = False
        self.paused = True
        self.intent = None
        self.pending = None
        self.version = 0
        self.ops = deque(maxlen=8)
        self.discard = False
        self.released = threading.Event()
        self.seeks = {}
        self.plans = {}
        self.thresholds = {}
        self.admitted = set()
        self.metrics = deque(maxlen=512)
        self.ready = set()
        self.background = None
        self.job = None
        self.readers = OrderedDict()
        self._reading = None
        self.threads = [
            threading.Thread(target=fn, daemon=True, name="preview-" + fn.__name__)
            for fn in (self.decode, self.build)
        ]
        for t in self.threads:
            t.start()

    def request(self, token, path, us, lo, hi, drag):
        with self.cv:
            self.intent = (token, path, us, lo, hi, drag, time.perf_counter())
            self.pending = self.intent
            self.cv.notify_all()

    def cancel(self):
        with self.cv:
            self.intent = self.pending = None
            self.cv.notify_all()

    def control(self, op):
        with self.cv:
            if op in ("clear", "off"):
                self.background = None
                self.mode = "off"
                self.released.clear()
                self.discard = True
            if op in ("off", "auto", "fast"):
                self.mode = op
            elif op == "rebuild":
                self.mode = "fast"
                self.background = True
            elif op == "fill":
                self.fill = not self.fill
            else:
                self.ops.append(op)
            self.version += 1
            self.pending = self.intent
            self.cv.notify_all()

    def observe(self, path, ms):
        with self.cv:
            self.seeks.setdefault(path, deque(maxlen=8)).append(ms)
            self.cv.notify_all()

    def eligible(self, path):
        values = tuple(self.seeks.get(path, ()))
        if self.mode == "auto" and len(values) >= 2:
            threshold = self.thresholds.get(path, 130)
            if sum(v >= threshold for v in values) >= 2:
                self.admitted.add(path)
        return self.mode == "fast" or (self.mode == "auto" and path in self.admitted)

    def source_plan(self, path):
        # Media Index owners may supply an already verified binding and a GOP hint
        # via register(). Never deserialize them from a project or its attachments.
        if path in self.plans:
            return self.plans[path]
        if os.environ.get("TWOBYTE_MEDIA_INDEX") == "1":
            from .index_backend import verified_identity
            verified = verified_identity(path)
            if verified:
                def check():
                    current = verified_identity(path)
                    if not current or (current["stamp"],current["digest"]) != (verified["stamp"],verified["digest"]):
                        raise OSError("media index retired during proxy binding")
                from types import SimpleNamespace
                live = SimpleNamespace(info=verified["info"], path=path,
                                       id=verified["digest"], check=check)
                return self.register_index(live)
        strong = (
            os.environ.get("TUBAI_PROXY_PORTABLE") == "1"
            or os.stat(path).st_size <= 64 << 20
        )
        policy = "fast" if self.cap >= 4 << 30 else "small"
        plan = invoke(
            self.exe, op="plan", source=path, mode=policy, segment_us=SEG, strong=strong
        )
        return self.register(path, plan)

    def register_index(self, media, gop_ms=0):
        """Before requests, on the Media Index owner thread. No second hash or probe."""
        from fractions import Fraction

        media.check()
        blocks = getattr(media, "blocks", None)
        if blocks is not None:
            blocks.check()
            if not blocks.verified:
                raise ValueError("session-only identity; wait for verified SHA-256")
        digest = blocks.verified if blocks is not None else media.id
        path = str(media.path)
        if path in self.readers:
            raise ValueError("register the index before starting a preview")
        info = media.info
        video = next(v for v in info["streams"] if v["type"] == "video")
        base = Fraction(video["time_base"])
        stream = {
            "codec_type": "video",
            "codec_name": video["codec"],
            "height": video["height"],
        }
        for key, field in (("duration_ticks", "duration"), ("start_pts", "start_time")):
            if video.get(key) is not None:
                stream[field] = str(float(base * video[key]))
        probe = {
            "format": {
                "duration": str(info["duration_us"] / 1e6),
                "start_time": str(info["origin_us"] / 1e6),
            },
            "streams": [stream],
        }
        plan = invoke(
            self.exe,
            op="plan",
            source=path,
            mode="fast" if self.cap >= 4 << 30 else "small",
            segment_us=SEG,
            live_index={"probe": probe, "sha256": digest},
        )
        media.check()
        if blocks is not None:
            blocks.check()
        return self.register(path, plan, gop_ms)

    def register(self, path, plan, gop_ms=0):
        binding = plan["binding"]
        video = next(v for v in plan["media"]["streams"] if v["codec_type"] == "video")
        if not os.path.samefile(path, binding["source"]) or binding[
            "segment_us"
        ] != min(SEG, binding["duration_us"]):
            raise ValueError("media binding mismatch")
        network = path.startswith(("//", chr(92) * 2))
        costly = (
            video["height"] > 1080
            or video["codec_name"] in ("av1", "hevc")
            or gop_ms > 2000
            or network
        )
        self.thresholds[path] = 85 if costly else 130
        self.plans[path] = binding
        return binding

    def decode(self):
        try:
            while True:
                with self.cv:
                    self.cv.wait_for(lambda: self.stop or self.pending or self.discard)
                    if self.stop:
                        return
                    discard, self.discard = self.discard, False
                    req, self.pending = self.pending, None
                    version = self.version
                if discard:
                    for reader in self.readers.values():
                        reader.close()
                    self.readers.clear()
                    self.released.set()
                if not req:
                    continue
                token, path, us, lo, hi, _drag, sent = req
                if self.mode == "off":
                    continue
                start = time.perf_counter()
                try:
                    if path not in self.readers:
                        # Probe and I/O always run off the GUI thread.
                        binding = self.source_plan(path)
                        self.readers[path] = Reader(self.exe, self.cache, binding)
                        if len(self.readers) > 4:
                            self.readers.popitem(last=False)[1].close()
                    self.readers.move_to_end(path)
                    reader = self.readers[path]
                    with self.cv:
                        if self.stop:
                            return
                        self._reading = reader
                    try:
                        result = reader.decode(us, lo, hi)
                    finally:
                        with self.cv:
                            self._reading = None
                    with self.cv:
                        if self.stop or version != self.version or self.intent is not req:
                            continue
                        if result is not None:
                            self.ready.add((path, us // SEG))
                        elif self.intent is req:
                            self.ready.discard((path, us // SEG))
                        if result is not None and self.intent is req and self.mode != "off":
                            rgb, pts = result
                            if token is not None:
                                self.metrics.append(
                                    (us, pts, (time.perf_counter() - start) * 1000)
                                )
                            self.deliver(token, rgb, pts, sent)
                except (
                    ValueError,
                    OSError,
                    RuntimeError,
                    subprocess.SubprocessError,
                ) as exc:
                    self.ready.discard((path, us // SEG))
                    self.plans.pop(path, None)
                    reader = self.readers.pop(path, None)
                    if reader:
                        reader.close()
                    if not self.stop and version == self.version and req is self.intent:
                        self.notify(str(exc))
        finally:
            while self.readers:
                reader = self.readers.popitem()[1]
                try:
                    reader.close()
                except (OSError, subprocess.SubprocessError) as error:
                    if not self.stop:
                        self.notify(str(error))

    def run_segment(self, binding, us, rebuild, version, *, request=None):
        self._repaired = False
        if shutil.disk_usage(self.cache).free < 2 * 1024**3 + 16 * 1024**2:
            raise OSError(tr("磁盘可用空间不足 2 GiB"))
        job = {
            "op": "build",
            "binding": binding,
            "cache": str(self.cache),
            "source_us": us,
            "limit": 1,
            "cap_bytes": self.cap,
            "rebuild": rebuild,
        }
        with subprocess.Popen(
            [self.exe],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=FLAGS,
        ) as proc:
            self.job = proc
            try:
                proc.stdin.write(json.dumps(job).encode())
                proc.stdin.close()
                start = time.monotonic()
                while proc.poll() is None:
                    if (
                        self.stop
                        or version != self.version
                        or time.monotonic() - start > 60
                    ):
                        proc.kill()
                        proc.wait(3)
                        return False
                    if (
                        not self.paused
                        or governor.should_yield(ResourceKind.PROXY)
                        or governor.snapshot().active.get("EXPORT", 0)
                    ):
                        # The encoder is already below normal. Pause only our child,
                        # never mpv or the Studio process.
                        try:
                            for child in psutil.Process(proc.pid).children():
                                child.nice(psutil.IDLE_PRIORITY_CLASS)
                        except psutil.Error:
                            pass
                    time.sleep(0.1)
                if proc.returncode:
                    raise OSError(proc.stderr.read().decode(errors="replace")[-350:])
                receipt = json.loads(proc.stdout.read())
                if not isinstance(receipt, dict) or receipt.get("complete") is not True:
                    return False
                if not all(type(receipt.get(key)) is int and receipt[key] == 1
                           for key in ("verified", "completed", "scheduled")):
                    raise OSError(tr("代理未通过完整性检查，继续使用原片"))
                if request is not None and (request is not self.intent or self.plans.get(request[1]) is not binding):
                    return False
                self._repaired = bool(receipt.get("repaired"))
                if self._repaired and request is None and not self.stop and version == self.version:
                    self.notify(tr("已隔离损坏的代理，重建并校验通过"))
                return not self.stop and version == self.version
            finally:
                self.job = None

    def build(self):
        recent = deque(maxlen=6)
        last = None
        attempted = set()
        owner = None
        while not self.stop:
            with self.cv:
                self.cv.wait(0.18)
                req = self.intent
                op = self.ops.popleft() if self.ops else None
                version = self.version
            if self.stop:
                return
            block = None
            try:
                if op in ("list", "clear"):
                    if op == "clear":
                        if not self.released.wait(3):
                            raise OSError(tr("读取器仍在使用，未清除"))
                        invoke(self.exe, op="trim", cache=str(self.cache), cap_bytes=0)
                        self.ready.clear()
                    entries = invoke(self.exe, op="list", cache=str(self.cache))
                    if not self.stop and version == self.version:
                        self.notify(tr("{count} 段 · {size:.1f} MiB · 损坏 {damaged}", count=len(entries),
                                       size=sum(e['bytes'] for e in entries) / 2**20,
                                       damaged=sum(not e['valid'] for e in entries)))
                    continue
                if not req or self.mode == "off" or not self.paused or busy():
                    continue
                _, path, us, _lo, _hi, drag, at = req
                if (
                    req[0] is None
                    or drag
                    or time.perf_counter() - at < 0.65
                    or not self.eligible(path)
                ):
                    continue
                b = self.plans.get(path)
                if b is None:
                    continue
                if owner is None or owner[0] is not req or owner[1] != version or owner[2] is not b:
                    owner = (req, version, b)
                    attempted.clear()
                center = us // SEG
                if last != (path, center):
                    recent.appendleft((path, center))
                    last = (path, center)
                force = bool(self.background)
                # A verified segment can legitimately contain no frame inside
                # this exact cut. A second miss must not start a rebuild loop.
                if center in attempted and (force or (path, center) not in self.ready):
                    continue
                order = [
                    center,
                    *[x for p, x in recent if p == path],
                    center + 1,
                    center - 1,
                ]
                count = (b["duration_us"] + SEG - 1) // SEG
                if self.fill:
                    from itertools import chain

                    order = chain(order, range(count))
                block = next(
                    (
                        n
                        for n in order
                        if 0 <= n < count and n not in attempted and (force or (path, n) not in self.ready)
                    ),
                    None,
                )
                if block is None:
                    continue
                self.notify(tr("准备代理 · {seconds} s", seconds=block * 2))
                with governor.lease(
                    ResourceKind.PROXY,
                    cancelled=lambda version=version, req=req: (
                        self.stop or version != self.version or req is not self.intent
                    ),
                ) as granted:
                    if not granted:
                        continue
                    attempted.add(block)
                    self.cache.mkdir(parents=True, exist_ok=True)
                    if not self.run_segment(b, block * SEG, force, version, request=req):
                        if (not self.stop and version == self.version and req is self.intent
                                and self.plans.get(path) is b):
                            self.notify(tr("代理未生成，继续使用原片。可重新定位或手动重建。"))
                        continue
                with self.cv:
                    if self.stop or version != self.version or self.plans.get(path) is not b or req is not self.intent:
                        continue
                    self.ready.add((path, block))
                    self.background = None
                    if center == block:
                        self.pending = req
                        self.cv.notify_all()
                self.notify(tr("已隔离损坏的代理，重建并校验通过") if getattr(self, "_repaired", False)
                            else tr("代理可用 · {seconds} s", seconds=block * 2))
            except (
                OSError,
                ValueError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as exc:
                if self.stop or version != self.version or req is not self.intent:
                    continue
                if block is not None and owner is not None and req is owner[0] and block in attempted:
                    self.ready.discard((req[1], block))
                self.notify(str(exc))
                with self.cv:
                    self.cv.wait(2)

    def close(self):
        with self.cv:
            self.stop = True
            self.intent = self.pending = None
            active = self._reading
            self.cv.notify_all()
        if active is not None:
            active.interrupt()
        for t in self.threads:
            if t is not threading.current_thread():
                t.join(0.4)
