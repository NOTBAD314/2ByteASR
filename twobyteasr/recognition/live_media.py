"""Read a bounded, append-only snapshot of a recording without holding up OBS."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Callable

import av
import numpy as np

RATE = 16_000
FORMATS = {".mkv": "matroska", ".flv": "flv", ".ts": "mpegts"}


class IncompleteRecording(Exception):
    """No usable header, missing stream or a broken final packet."""


@dataclass(frozen=True)
class AudioWindow:
    pcm: np.ndarray
    eof: bool
    width: int
    height: int
    video_end_ms: int
    reported_ms: int
    damaged_tail: bool


def writer_closed(path: Path) -> bool:
    """Probe for open writers after the quiet period. Never lock out a writer while decoding."""
    if os.name != "nt":
        # Other platforms use the quiet interval or a recorder-supplied callback.
        return True
    import ctypes
    from ctypes import wintypes as win

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE]
    create.restype = win.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [win.HANDLE]
    close.restype = win.BOOL
    # GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, OPEN_EXISTING.
    handle = create(str(path), 0x80000000, 5, None, 3, 0, None)
    if handle in (None, win.HANDLE(-1).value):
        return False
    close(handle)
    return True


class _Snapshot:
    """Present precisely the byte range observed at poll time, including on AVSEEK_SIZE."""

    def __init__(self, handle, size: int):
        self.handle = handle
        self.size = size

    def read(self, size: int) -> bytes:
        remaining = max(0, self.size - self.handle.tell())
        return self.handle.read(min(size, remaining) if size >= 0 else remaining)

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == os.SEEK_END:
            return self.handle.seek(self.size + offset)
        return self.handle.seek(offset, whence)

    def tell(self) -> int:
        return self.handle.tell()


class _RetryFromHeader(Exception):
    pass


def read_window(path: Path, size: int, start: int, length: int, *, audio_index: int = 0,
                cancelled: Callable[[], bool] = lambda: False, home_selection=None) -> AudioWindow:
    """Decode mono 16 kHz in media sample coordinates, retaining timestamp holes.

    Use a short preroll. A growing Matroska file may not have a seek table yet,
    so an unsupported/imprecise seek is retried from the header. Only the
    requested slice is held in memory.
    """
    if start < 0 or length < 1 or length > 180 * RATE or audio_index < 0:
        raise ValueError("invalid audio window")
    for seek in ([True, False] if start >= 2 * RATE else [False]):
        try:
            with path.open("rb") as handle:
                with av.open(_Snapshot(handle, size), format=FORMATS.get(path.suffix.lower()),
                             options={"protocol_whitelist": "file", "probesize": "2097152",
                                      "analyzeduration": "2000000"}) as file:
                    if len(file.streams.audio) <= audio_index:
                        raise IncompleteRecording("audio stream")
                    stream = file.streams.audio[audio_index]
                    video = file.streams.video[0] if file.streams.video else None
                    origin = (file.start_time or 0) / av.time_base
                    if home_selection is not None:
                        # Home recognition aligns every selected stream with the
                        # first audio stream, even if the video started earlier.
                        expected = home_selection.get("audio_stream_index")
                        if ((expected is not None and int(expected) != stream.index)
                                or len(file.streams.audio) > 1 and "audio_stream" not in home_selection):
                            raise IncompleteRecording("unknown home stream")
                        first = file.streams.audio[0]
                        if first.start_time is not None:
                            origin = max(origin, float(first.start_time * first.time_base))
                    if seek:
                        try:
                            file.seek(int((origin + start / RATE - 1) / stream.time_base),
                                      stream=stream, backward=True)
                        except (av.FFmpegError, ValueError, OverflowError):
                            raise _RetryFromHeader from None
                    return _decode(file, stream, video, origin, start, length, seek, cancelled)
        except _RetryFromHeader:
            continue
        except av.FFmpegError as error:
            if not seek:
                raise IncompleteRecording("demux") from error
    raise IncompleteRecording("seek")


def _decode(file, stream, video, origin, start, length, seek, cancelled):
    pcm = np.zeros(length, dtype=np.float32)
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=RATE)
    cursor = None
    written = video_end = 0
    damaged = False
    eof = True
    last_packet_end = 0

    def place(frame):
        nonlocal written, cursor
        if frame.pts is None or frame.time_base is None:
            if seek and cursor is None:
                raise _RetryFromHeader
            at = cursor or 0
        else:
            at = round((float(frame.pts * frame.time_base) - origin) * RATE)
        if cursor is None and seek and at > start:
            raise _RetryFromHeader
        if cursor is not None and abs(at - cursor) <= RATE // 500:
            at = cursor  # millisecond quantization in Matroska/FLV
        if cursor is not None and at < cursor - RATE // 4:
            raise IncompleteRecording("backward timestamp")
        cursor = at + frame.samples
        lo, hi = max(start + written, at), min(start + length, cursor)
        if hi > lo:
            pcm[lo - start:hi - start] = frame.to_ndarray()[0, lo - at:hi - at]
            written = hi - start
        elif at >= start + length:
            written = length  # the entire window falls in a timestamp hole

    try:
        for packet in file.demux([stream, video] if video is not None else [stream]):
            if cancelled():
                raise InterruptedError
            if packet.is_corrupt:
                damaged = True
                break
            if packet.stream.index != stream.index:
                if packet.pts is not None:
                    end = (packet.pts + (packet.duration or 0)) * packet.time_base
                    video_end = max(video_end, round((float(end) - origin) * 1000))
                continue
            if packet.pts is not None:
                last_packet_end = max(last_packet_end, round(
                    (float((packet.pts + (packet.duration or 0)) * packet.time_base) - origin) * RATE))
            for frame in packet.decode():
                if frame.is_corrupt:
                    damaged = True
                    break
                for output in resampler.resample(frame):
                    place(output)
            if damaged or written == length:
                eof = False
                break
        if eof and cursor is not None and not damaged:
            for output in resampler.resample(None):
                place(output)
    except av.FFmpegError:
        damaged = True
    if seek and (cursor is None or (damaged and written < length)):
        raise _RetryFromHeader
    if eof and not damaged and cursor is not None and last_packet_end > cursor + RATE // 8:
        damaged = True
    if not np.isfinite(pcm[:written]).all():
        raise IncompleteRecording("non-finite audio")
    return AudioWindow(pcm[:written], eof, video.width if video else 0, video.height if video else 0,
                       video_end, round((file.duration or 0) / 1000), damaged)

def _ebml_number(file, *, keep_width=False):
    head = file.read(1)
    if not head or not head[0]:
        raise IncompleteRecording("partial EBML number")
    width = 9 - head[0].bit_length()
    tail = file.read(width - 1)
    if len(tail) != width - 1:
        raise IncompleteRecording("partial EBML number")
    raw = int.from_bytes(head + tail, "big")
    if keep_width:
        return raw
    mask = (1 << (7 * width)) - 1
    return None if raw & mask == mask else raw & mask


def complete_envelope(path: Path, size: int) -> bool:
    """Reject a torn container tail even if FFmpeg reports ordinary EOF.

    A whole packet on a live stream cannot prove the recorder intended no
    more content. Pair this structural check with writer closure and quiescence.
    """
    with path.open("rb") as file:
        fmt = path.suffix.lower()
        if fmt == ".ts":
            first = file.read(min(size, 5 * 204))
            for width, pos in ((188, 0), (192, 4), (204, 0)):
                if size % width or size < 3 * width:
                    continue
                if all(first[i * width + pos] == 0x47 for i in range(min(5, size // width))):
                    file.seek(size - width + pos)
                    return file.read(1) == b"\x47"
            return False
        if fmt == ".flv":
            if size < 28 or file.read(3) != b"FLV":
                return False
            file.seek(size - 4)
            count = int.from_bytes(file.read(4), "big")
            if not 11 <= count <= size - 17:
                return False
            file.seek(size - 4 - count)
            tag = file.read(4)
            return len(tag) == 4 and tag[0] & 31 in (8, 9, 18) and int.from_bytes(tag[1:], "big") == count - 11
        if fmt == ".mkv":
            # A finalized Segment has a declared byte count. For streaming
            # unknown-length Segments/Clusters walk the immediate child sizes.
            try:
                segment = False
                while file.tell() < size:
                    kind = _ebml_number(file, keep_width=True)
                    length = _ebml_number(file)
                    if kind == 0x18538067:
                        segment = True
                    if length is None:
                        if kind not in (0x18538067, 0x1F43B675):
                            return False
                    elif file.tell() + length > size:
                        return False
                    else:
                        file.seek(length, os.SEEK_CUR)
                return segment and file.tell() == size
            except IncompleteRecording:
                return False
    return False
