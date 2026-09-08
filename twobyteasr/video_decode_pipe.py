"""Clock-demand driven ffmpeg video decoder; no Qt Multimedia objects.

One controller thread owns one child and a single completed-frame mailbox.
The pipe supplies backpressure. Requests carry an epoch; cancelled reads may
finish, but cannot publish into a newer epoch. No independent playback clock.
"""
from __future__ import annotations

import json
import math
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .processes import popen_hidden_subprocess
from .runtime_paths import get_runtime_paths


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float


@dataclass(frozen=True)
class DecodeRequest:
    epoch: int
    path: str
    source_ms: int
    generation: int
    paused: bool
    rate: float


@dataclass(frozen=True)
class PipeFrame:
    epoch: int
    generation: int
    path: str
    requested_ms: int
    pts_ms: int
    width: int
    height: int
    pixels: bytes


def decode_command(ffmpeg: Path, request: DecodeRequest, info: VideoInfo) -> list[str]:
    # Uniform output timestamps make rawvideo self describing once the session
    # header (size/fps/start) is known. fps handles VFR and repeated frames too.
    return [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin",
            "-threads", "2", "-ss", f"{request.source_ms / 1000:.6f}",
            "-i", request.path, "-map", "0:v:0", "-an", "-sn", "-dn",
            "-vf", f"fps={info.fps:.9f}:start_time=0,scale={info.width}:{info.height},setsar=1",
            "-filter_threads", "1", "-threads", "1", "-pix_fmt", "bgra",
            "-f", "rawvideo", "pipe:1"]


class VideoDecodePipe:
    """Bounded transport, also usable by tests without a QApplication."""

    def __init__(self, ffmpeg: Path | None = None, *, max_size=(1920, 1080), sample_fps: float | None = None) -> None:
        self.ffmpeg = ffmpeg or get_runtime_paths().install_root / "tools/ffmpeg/bin/ffmpeg.exe"
        self.max_size = max_size
        self.sample_fps = sample_fps
        self._condition = threading.Condition()
        self._epoch = 0
        self._request: DecodeRequest | None = None
        self._frame: PipeFrame | None = None
        self._process = None
        self._closed = False
        self._metadata: dict[str, VideoInfo] = {}
        self._session: DecodeRequest | None = None
        self._last_pts = -1
        self._failures = 0
        self._progress_at = time.monotonic()
        self._stats = dict(backend="ffmpeg-pipe", starts=0, decoded=0, skipped=0,
                           replaced=0, failures=0, error="", eof=False,
                           read_ms=0.0, state="IDLE")
        self._thread = threading.Thread(target=self._run, name="studio-video-pipe", daemon=True)
        self._thread.start()

    def request(self, path: str, source_ms: int, generation: int, paused: bool, rate: float) -> int:
        with self._condition:
            old = self._request
            discontinuity = (old is None or path != old.path or generation != old.generation
                             or abs(rate - old.rate) > .001
                             or (paused and old.paused and abs(source_ms-old.source_ms) > 50))
            if not hasattr(self, '_requests'):
                self._requests = deque(maxlen=128)
            if discontinuity:
                self._epoch += 1
                self._frame = None
                self._failures = 0
                self._stats.update(error="", eof=False)
                self._kill_locked()
            self._requests.append({'at':time.perf_counter(), 'source_ms':source_ms,
                'generation':generation,'epoch':self._epoch,'paused':paused,'rate':rate,
                'restart':discontinuity})
            self._request = DecodeRequest(self._epoch, path, max(0, source_ms), generation, paused, rate)
            self._condition.notify_all()
            return self._epoch

    def cancel(self) -> None:
        with self._condition:
            self._epoch += 1
            self._request = None
            self._frame = None
            self._kill_locked()
            self._condition.notify_all()

    def take_frame(self) -> PipeFrame | None:
        with self._condition:
            frame, self._frame = self._frame, None
            return frame

    def snapshot(self) -> dict:
        with self._condition:
            process = self._process
            return {**self._stats, "pid": process.pid if process and process.poll() is None else None,
                    "epoch": self._epoch, "pts_ms": self._last_pts,
                    "mailbox_frames": int(self._frame is not None),
                    "recent_requests":list(getattr(self, '_requests', ())),
                    "thread_alive": self._thread.is_alive()}

    def watchdog(self) -> None:
        # Only kill while a read/probe is actually outstanding. A paused pipe
        # blocked by backpressure is healthy and must keep its current frame.
        with self._condition:
            if self._stats["state"] in {"READING", "PREPARING"} and time.monotonic() - self._progress_at > 5:
                self._stats["error"] = "decoder timeout"
                self._kill_locked()

    def close(self, timeout: float = 1.0) -> bool:
        with self._condition:
            self._closed = True
            self._request = None
            self._frame = None
            self._kill_locked()
            self._condition.notify_all()
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _kill_locked(self) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def _spawn(self, command: list[str], epoch: int):
        process = popen_hidden_subprocess(command, purpose="Studio video decoder",
                                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, bufsize=0)
        with self._condition:
            self._process = process
            self._progress_at = time.monotonic()
            if self._closed or epoch != self._epoch:
                self._kill_locked()
        return process

    def _dispose(self, process) -> None:
        if process is None:
            return
        if process.poll() is None:
            process.kill()
        process.wait(timeout=1)
        if process.stdout:
            process.stdout.close()
        with self._condition:
            if self._process is process:
                self._process = None

    def _info(self, request: DecodeRequest) -> VideoInfo:
        if request.path not in self._metadata:
            command = [str(self.ffmpeg.with_name("ffprobe.exe" if self.ffmpeg.suffix == ".exe" else "ffprobe")),
                       "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", request.path]
            process = self._spawn(command, request.epoch)
            try:
                output, _ = process.communicate(timeout=4)
                stream = json.loads(output)["streams"][0]
                width, height = int(stream["width"]), int(stream["height"])
                sar_text = str(stream.get("sample_aspect_ratio") or "1:1")
                sar = float(Fraction(sar_text.replace(":", "/"))) if sar_text != "N/A" else 1.
                width = round(width * sar) if sar > 0 else width
                rotation = next((int(x.get("rotation", 0)) for x in stream.get("side_data_list", []) if "rotation" in x), 0)
                if abs(rotation) % 180 == 90:
                    width, height = height, width
                scale = min(1., self.max_size[0] / max(1, width), self.max_size[1] / max(1, height)) if self.max_size else 1.
                fps = float(Fraction(str(stream.get("avg_frame_rate") or "30/1")))
                self._metadata[request.path] = VideoInfo(max(2, round(width * scale)), max(2, round(height * scale)),
                                                         fps if math.isfinite(fps) and fps > 0 else 30.)
                # Warm decoders retain a bounded number of source headers.
                if len(self._metadata) > 8:
                    self._metadata.pop(next(iter(self._metadata)))
            finally:
                self._dispose(process)
        info = self._metadata[request.path]
        return VideoInfo(info.width, info.height, self.sample_fps or min(info.fps, 60 / max(.25, request.rate)))

    def _run(self) -> None:
        process = None
        try:
            while True:
                with self._condition:
                    if self._closed:
                        break
                    request = self._request
                    if request is None or self._failures >= 3:
                        self._condition.wait(.1)
                        continue
                try:
                    if self._session is None or request.epoch != self._session.epoch or process is None:
                        self._dispose(process)
                        process = None
                        self._stats["state"] = "PREPARING"
                        self._progress_at = time.monotonic()
                        info = self._info(request)
                        with self._condition:
                            if self._closed or request.epoch != self._epoch:
                                continue
                        process = self._spawn(decode_command(self.ffmpeg, request, info), request.epoch)
                        self._session = request
                        index = 0
                        self._stats.update(starts=self._stats["starts"] + 1, eof=False)
                    pts = self._session.source_ms + round(index * 1000 / info.fps)
                    # Integer PTS can straddle a half-frame target (333/367
                    # around 350 at 30fps). Rounding the tolerance down would
                    # reject one neighbour and wait forever before the other.
                    half_frame_ms = math.ceil(500 / info.fps)
                    with self._condition:
                        # Read at most one sampling interval ahead of demand.
                        if index and pts > request.source_ms + half_frame_ms:
                            self._stats["state"] = "READY"
                            if process.poll() not in (None, 0):
                                raise RuntimeError(f"ffmpeg exited ({process.returncode})")
                            self._condition.wait(.02)
                            continue
                        self._stats["state"] = "READING"
                        self._progress_at = time.monotonic()
                    started = time.perf_counter()
                    size = info.width * info.height * 4
                    payload = bytearray(size)
                    view = memoryview(payload)
                    offset = 0
                    while offset < size:
                        count = process.stdout.readinto(view[offset:])
                        if not count:
                            break
                        offset += count
                    self._stats["read_ms"] = round((time.perf_counter() - started) * 1000, 3)
                    if offset != size:
                        if offset or process.wait(timeout=1) != 0:
                            raise RuntimeError(f"ffmpeg incomplete frame ({offset}/{size})")
                        with self._condition:
                            if request.epoch == self._epoch:
                                self._stats.update(eof=True, state="EOF")
                                self._condition.wait(.05)
                        continue
                    index += 1
                    with self._condition:
                        latest = self._request
                        if self._closed or latest is None or request.epoch != self._epoch:
                            continue
                        self._stats["decoded"] += 1
                        self._last_pts = pts
                        if pts < latest.source_ms - half_frame_ms:
                            self._stats["skipped"] += 1
                            continue
                        if self._frame is not None:
                            self._stats["replaced"] += 1
                        self._frame = PipeFrame(request.epoch, request.generation, request.path,
                                                latest.source_ms, pts, info.width, info.height, bytes(payload))
                        self._stats["state"] = "READY"
                except Exception as exc:
                    self._dispose(process)
                    process = None
                    self._session = None
                    with self._condition:
                        if request.epoch == self._epoch and not self._closed:
                            self._failures += 1
                            self._stats.update(failures=self._stats["failures"] + 1,
                                               error=str(exc), state="FAILED")
                            self._condition.wait(.15 * self._failures)
        finally:
            self._dispose(process)
            self._stats["state"] = "RELEASED"
