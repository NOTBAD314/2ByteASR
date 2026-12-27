# SPDX-License-Identifier: GPL-3.0-only
"""Retained standalone mpv IPC boundary; Windows Studio keeps its HWND.

Mac Studio now selects the video-only Qt adapter. The native mpv arguments
and UNIX socket remain available for independent diagnostics, without
claiming that a cross-process Cocoa window embeds in a Qt NSView.
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
from pathlib import Path

from ..runtime_paths import in_container


def preview_surface(platform: str | None = None) -> str:
    selected=platform or sys.platform
    return "embedded-hwnd" if selected=="win32" else "embedded-qt-video-sink" if selected=="darwin" else "external-window"


# Playback preview sizes the user can pick (full, 1/2, 1/4 of the source).
PREVIEW_SCALES = (1.0, 0.5, 0.25)


def preview_scale_value(value: object) -> float:
    """Nearest offered preview scale; anything unreadable means full size."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    return min(PREVIEW_SCALES, key=lambda scale: abs(scale - number))


def preview_scale_filter(scale: float, *, hwdec: str = "", platform: str | None = None) -> str:
    """mpv `vf` value that shrinks decoded frames before rendering; "" is full size.

    The filter follows the decoder (2026-10-21, bundled mpv 0.41, 4K clips):
    zero-copy d3d11va frames are scaled on the GPU by d3d11vpp (render pass
    0.40 -> 0.08-0.15 ms, CPU unchanged); lavfi scale cannot touch them.
    Software-decoded frames use lavfi scale: d3d11vpp would first upload every
    full frame and raised mpv's CPU 2-3x, while lavfi scale stayed level.
    Unknown (before the first frame) on Windows assumes d3d11va, the usual
    auto-safe choice; Studio re-posts once mpv reports its decoder.
    Subtitles and overlays are drawn at window size either way.
    """
    actual = preview_scale_value(scale)
    if actual >= 1.0:
        return ""
    selected = str(hwdec or "").strip().lower()
    zero_copy = selected == "d3d11va" or (not selected and (platform or sys.platform) == "win32")
    if zero_copy and (platform or sys.platform) == "win32":
        return f"d3d11vpp=scale={actual:g}"
    return f"scale=w=trunc(iw*{actual:g}/2)*2:h=-2:flags=fast_bilinear"


def native_video_arguments(window_id: int, *, platform: str | None = None) -> list[str]:
    platform = platform or sys.platform
    if platform == "win32":
        if int(window_id) <= 0:
            raise ValueError("window_id must be a positive native HWND")
        return ["--gpu-api=d3d11", f"--wid={int(window_id)}"]
    if in_container(platform):
        if int(window_id) <= 0:
            raise ValueError("window_id must be a positive X11 window")
        return ["--vo=x11", "--hwdec=no", f"--wid={int(window_id)}"]
    # A native Qt winId on Cocoa is not a cross-process NSView. Never pass it
    # to --wid. Linux also defaults to a separate window, avoiding the same
    # assumption under Wayland. Studio retains playback/PCM ownership.
    return (["--gpu-api=auto", "--gpu-context=macvk"] if platform == "darwin"
            else ["--gpu-api=auto"])


def unix_ipc_path() -> str:
    # macOS sockaddr_un.sun_path is short; TMPDIR is frequently much longer
    # than /tmp. A random 0700 subdirectory also prevents another local user
    # from controlling the un-authenticated mpv JSON IPC endpoint.
    directory = Path(tempfile.mkdtemp(prefix="2basr-mpv-", dir="/tmp"))
    directory.chmod(0o700)
    return str(directory / "ipc.sock")


def cleanup_unix_ipc(path: str) -> None:
    candidate = Path(path)
    if candidate.name != "ipc.sock" or not candidate.parent.name.startswith("2basr-mpv-"):
        return
    try:
        candidate.unlink(missing_ok=True)
        candidate.parent.rmdir()
    except OSError:
        # Another file is never recursively deleted; a leftover private
        # directory is safer than deleting something we no longer own.
        pass


class UnixIPCStream:
    """Unbuffered socket endpoint matching the actor's duplex stream API."""
    def __init__(self, path: str, timeout: float = 1.0):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.socket.settimeout(max(0.01, timeout))
            self.socket.connect(path)
            self.socket.settimeout(None)
        except BaseException:
            self.socket.close()
            raise

    def write(self, value: bytes) -> int:
        self.socket.sendall(value)
        return len(value)

    def fileno(self) -> int:
        return self.socket.fileno()

    def close(self) -> None:
        self.socket.close()


class WindowsIPCStream:
    """One outstanding event-driven read per actor connection."""
    def __init__(self, path):
        from threading import Lock
        import _winapi as win
        self._handle_lock = Lock()
        self.handle = win.CreateFile(path, win.GENERIC_READ | win.GENERIC_WRITE, 0, 0,
                                     win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED, 0)
        self.pending = None

    def _begin_read(self):
        import _winapi as win
        with self._handle_lock:
            if self.handle is None:
                raise BrokenPipeError('mpv IPC closed')
            if self.pending is None:
                self.pending, _ = win.ReadFile(self.handle, 65536, True)
            return self.pending

    def wait_activity(self, wake_event, timeout):
        import _winapi as win
        import math
        operation = self._begin_read()
        win.WaitForMultipleObjects([wake_event, operation.event], False, max(0, math.ceil(timeout*1000)))

    def read_ready(self, timeout):
        import _winapi as win
        import math
        operation = self._begin_read()
        if win.WaitForSingleObject(operation.event, max(0, math.ceil(timeout*1000))) == win.WAIT_TIMEOUT:
            return None
        with self._handle_lock:
            if self.pending is not operation:
                raise BrokenPipeError('mpv IPC closed during read')
            count, error = operation.GetOverlappedResult(True)
            self.pending = None
        if error not in (0, win.ERROR_MORE_DATA) or not count:
            raise BrokenPipeError(error, 'mpv IPC read failed')
        return bytes(operation.getbuffer())

    def write(self, data):
        import _winapi as win
        with self._handle_lock:
            if self.handle is None:
                raise BrokenPipeError('mpv IPC closed')
            operation, _ = win.WriteFile(self.handle, data, True)
        if win.WaitForSingleObject(operation.event, 1500) == win.WAIT_TIMEOUT:
            operation.cancel()
            operation.GetOverlappedResult(True)
            raise TimeoutError('mpv IPC write timed out')
        count, error = operation.GetOverlappedResult(True)
        if error or count != len(data):
            raise BrokenPipeError(error, 'mpv IPC short write')
        return count

    def close(self):
        import _winapi as win
        with self._handle_lock:
            handle, pending = self.handle, self.pending
            self.handle = self.pending = None
        if handle is None:
            return
        try:
            if pending is not None:
                pending.cancel()
                pending.GetOverlappedResult(True)
        finally:
            win.CloseHandle(handle)


def open_mpv_ipc(path: str, *, timeout: float = 1.0):
    if os.name == "nt":
        return WindowsIPCStream(path)
    return UnixIPCStream(path, timeout)
