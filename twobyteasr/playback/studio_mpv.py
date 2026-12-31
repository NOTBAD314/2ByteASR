"""Independent mpv process: Windows HWND/pipe, POSIX window/socket IPC."""

from __future__ import annotations

import ctypes
import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ..system.processes import popen_hidden_subprocess, sanitized_child_environment
from ..diagnostics.playback_probe import mark as playback_mark
from . import seek_margin
from .player_commands import PlayerCommands
from .platform_mpv import (
    native_video_arguments, open_mpv_ipc, unix_ipc_path, cleanup_unix_ipc,
    preview_scale_filter, preview_scale_value,
)

# mpv bitmap slots compose in ascending order, above native ASS (ADR-0006).
VIDEO_OVERLAY_ID = 0
ADVANCED_OVERLAY_ID = 1
TRANSFORM_OVERLAY_ID = 2
VIDEO_TRANSFORM_OVERLAY_ID = 3
SEEK_COVER_OVERLAY_ID = 4
NO_END = float('inf')        # post_seek(source_out_ms=NO_END): what follows runs to the end of the file
LANDS_EARLY_S = .005         # an exact seek is answered with the first picture from this long before the place
# 2026-11-30: outlines of the Studio redaction editor.
REDACTION_OVERLAY_ID = 5
# How far after the container start an unprobed recording may put its first
# video picture (FLV leads seen: 64 ms, ~1 s).
UNPROBED_FIRST_PICTURE_LIMIT_S = 1.5


_WAITING_FOR_FILE = object()


class MpvUnavailableError(RuntimeError):
    pass


class _RetiredPlayerCommand(Exception):
    """A revoked operation has no reply and must not publish applied state."""


class MpvIPCTimeoutError(RuntimeError):
    pass


class MpvStartingError(RuntimeError):
    """The new process has not made its connection yet; it is not an outage."""


class MpvRecoveryExhaustedError(RuntimeError):
    """The owner must replace this instance after its bounded IPC recovery."""


def ipc_error_category(error):
    if isinstance(error, MpvRecoveryExhaustedError):
        return 'transport_budget_exhausted'
    if isinstance(error, MpvIPCTimeoutError):
        return 'transport_timeout'
    if isinstance(error, (BrokenPipeError, OSError)):
        return 'transport_disconnected'
    if isinstance(error, MpvCommandError):
        return 'property_unavailable' if error.error == 'property unavailable' else 'command_rejected'
    return 'transport_failed'


class MpvCommandError(RuntimeError):
    """A valid mpv response rejecting a command, not an IPC transport fault."""

    def __init__(self, command: Iterable[Any], error: object) -> None:
        self.command = tuple(command)
        self.error = str(error)
        super().__init__(f"mpv command failed: {self.error}")


def find_mpv_executable(
    project_root: str | os.PathLike[str] | None = None,
    environ: dict[str, str] | None = None,
) -> Path | None:
    env = environ if environ is not None else os.environ
    candidates: list[Path] = []
    override = str(env.get("TWOBYTEASR_MPV") or "").strip()
    if override:
        candidates.append(Path(override))
    root = Path(project_root) if project_root else Path(__file__).resolve().parents[2]
    binary_name = "mpv.exe" if os.name == "nt" else "mpv"
    candidates.append(root / "tools" / "mpv" / binary_name)
    local_app_data = str(env.get("LOCALAPPDATA") or "").strip()
    if local_app_data:
        candidates.append(
            Path(local_app_data)
            / "2ByteASR"
            / "SubtitleStudioPreview"
            / "tools"
            / binary_name
        )
    on_path = (shutil.which("mpv.exe") or shutil.which("mpv")) if os.name == "nt" else shutil.which("mpv")
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def mpv_startup_arguments(
    executable: str | os.PathLike[str],
    window_id: int,
    ipc_path: str,
    *,
    log_path: str = "",
    scripts: Iterable[str | os.PathLike[str]] = (),
    graphics: tuple[str, int] | None = None,
) -> list[str]:
    video_arguments = native_video_arguments(window_id)
    if graphics is not None:
        from .mpv_graphics import arguments as graphics_arguments
        graphics_args = graphics_arguments(*graphics)
    from ..runtime_paths import detect_install_root
    caption_fonts = detect_install_root() / 'assets' / 'fonts'
    arguments = [
        str(executable),
        "--no-config",
        "--idle=yes",
        "--keep-open=yes",
        # A new player shows its first picture and waits for Play. Running from
        # the first load, it left the position the page was waiting for.
        "--pause=yes",
        "--hr-seek-demuxer-offset=0.35",
        # With automatic probing mpv may treat the MP4 edit-list origin
        # as zero, while PyAV/ffprobe rebase to the container start.
        "--demuxer-lavf-probe-info=yes",
        "--force-window=yes",
        "--terminal=no",
        "--input-default-bindings=no",
        "--osc=no",
        "--osd-level=0",
        # Studio owns the editable subtitle track. Prevent mpv from loading
        # an adjacent/embedded SRT before the generated ASS is attached.
        "--sid=no",
        "--sub-auto=no",
        # Subtitle Studio owns the ASS style pipeline. mpv's default ASS
        # override can replace FontSize and make 52/500 appear nearly equal.
        "--sub-ass-override=no",
        # Qt font registration is process-local. Native libass must load the
        # same shipped faces as the authoring, measurement and export paths.
        f"--sub-fonts-dir={caption_fonts}",
        *(graphics_args if graphics is not None else ["--hwdec=auto-safe"]),
        "--vo=gpu-next",
        "--dscale=lanczos",
        "--dscale-antiring=0.15",
        "--correct-downscaling=yes",
        # 2026-12-15 (user: "纯白"): behind a transparent file (a text layer at the bottom, a ProRes 4444
        # clip) mpv lays near-white tiles. The canvas, like the export, is black there.
        "--background=color",
        video_arguments[0],
        # Audio belongs to Studio's separate PCM sink. Display-sync may retime
        # video to a misreported monitor refresh rate without changing that
        # audio (even while mpv's speed property remains 1). With aid=no,
        # "audio" uses the system clock and preserves source timestamp cadence,
        # including VFR sections; captions follow those same video timestamps.
        "--video-sync=audio",
        "--audio-pitch-correction=yes",
        # All audible lanes share Studio's PCM mix; mpv never opens WASAPI.
        "--aid=no",
        *video_arguments[1:],
        f"--input-ipc-server={ipc_path}",
        # 2026-12-09: Studio's own scripts only (--no-config loads none of the user's).
        *(f"--script={script}" for script in scripts),
    ]
    # Explicit, process-local diagnostic comparisons; never persisted settings.
    hwdec = os.environ.get("TWOBYTEASR_DIAGNOSTIC_HWDEC", "")
    vo = os.environ.get("TWOBYTEASR_DIAGNOSTIC_VO", "")
    if hwdec in {"auto-safe", "no"}:
        arguments = [f"--hwdec={hwdec}" if v.startswith("--hwdec=") else v for v in arguments]
    if vo in {"gpu-next", "gpu"}:
        arguments = [f"--vo={vo}" if v.startswith("--vo=") else v for v in arguments]
    if log_path:
        arguments.extend(["--msg-level=all=warn", f"--log-file={log_path}"])
    return arguments


# The bundled Windows mpv.exe imports vulkan-1.dll, which only GPU drivers
# install. Without one, Windows refuses to start mpv (2026-10-17: VMs, remote
# desktops, basic display drivers). Studio renders through D3D11 and never
# creates a Vulkan instance, so a bundled Khronos loader only has to exist.
# Installs carry it in third_party/vulkan-loader (the 主程序 update component);
# a source tree gets it in tools/vulkan-loader from scripts/collect_tools.ps1.
VULKAN_LOADER_FOLDERS = (("third_party", "vulkan-loader"), ("tools", "vulkan-loader"))


def vulkan_loader_fallback_dir(root: str | os.PathLike[str] | None = None) -> Path | None:
    if root is None:
        from ..runtime_paths import detect_install_root
        root = detect_install_root()
    for parts in VULKAN_LOADER_FOLDERS:
        folder = Path(root).joinpath(*parts)
        if (folder / "vulkan-1.dll").is_file():
            return folder
    return None


def mpv_environment(
    environ: Mapping[str, str] | None = None,
    *,
    root: str | os.PathLike[str] | None = None,
    windows: bool | None = None,
) -> dict[str, str]:
    """mpv's child environment, with the bundled Vulkan loader LAST on PATH.

    Windows looks for a DLL in mpv.exe's folder, then System32, and only then
    along PATH. A GPU driver's own loader therefore always wins; the bundled
    one is used only on PCs that have none.
    """
    env = sanitized_child_environment(None if environ is None else dict(environ))
    if not (os.name == "nt" if windows is None else windows):
        return env
    folder = vulkan_loader_fallback_dir(root)
    if folder is None:
        return env
    entries = [part for part in env.get("PATH", "").split(os.pathsep) if part]
    if os.path.normcase(str(folder)) not in {os.path.normcase(part) for part in entries}:
        entries.append(str(folder))
    env["PATH"] = os.pathsep.join(entries)
    return env


# NTSTATUS exit codes of a Windows child the loader could not start. mpv never
# ran any of its own code, so waiting or restarting it cannot help.
_STARTUP_FAILURES = {
    0xC0000135: "播放器缺少需要的运行库（通常是显卡驱动带的 vulkan-1.dll），无法启动（{code}）。请重新安装 2ByteASR，或安装显卡驱动。",
    0xC0000139: "播放器需要的系统文件版本不对（多半是旧的 vulkan-1.dll），无法启动（{code}）。请更新显卡驱动；仍不行请安装最新的 Vulkan Runtime。",
    0xC000007B: "播放器文件损坏或与这台电脑不兼容，无法启动（{code}）。请重新安装 2ByteASR。",
    0xC000012F: "播放器文件损坏或与这台电脑不兼容，无法启动（{code}）。请重新安装 2ByteASR。",
}


# A Windows child inherits its parent's hard-error mode. Studio started from
# Explorer or a shortcut has system error boxes on, so an mpv that Windows
# cannot load waited on a "找不到 vulkan-1.dll" box instead of exiting, and the
# readiness gate only saw a 30 s timeout (2026-10-17, Server 2019 VM).
_SEM_FAILCRITICALERRORS = 0x0001


def _kernel32():
    return ctypes.windll.kernel32 if os.name == "nt" else None


@contextmanager
def _without_system_error_boxes():
    """Start children with SEM_FAILCRITICALERRORS so a load failure just exits."""
    kernel32 = _kernel32()
    if kernel32 is None:
        yield
        return
    previous = kernel32.GetErrorMode()
    kernel32.SetErrorMode(previous | _SEM_FAILCRITICALERRORS)
    try:
        yield
    finally:
        kernel32.SetErrorMode(previous)


def startup_failure_message(returncode: object) -> str:
    """User-facing reason for an mpv that Windows could not load, else ''."""
    if not isinstance(returncode, int):
        return ""
    code = returncode & 0xFFFFFFFF
    source = _STARTUP_FAILURES.get(code)
    if source is None:
        return ""
    from ..i18n import tr
    return tr(source, code=f"0x{code:08X}")


def _ipc_pipe_name() -> str:
    if os.name != "nt":
        return unix_ipc_path()
    from ..system.windows_ipc import in_app_container
    namespace = 'LOCAL\\' if in_app_container() else ''
    return rf"\\.\pipe\{namespace}2byteasr-studio-{os.getpid()}-{uuid.uuid4().hex}"


class _MpvActorRequest:
    """One actor-owned IPC operation with optional latest-wins identity."""

    __slots__ = (
        "callback", "coalesce_key", "foreground", "deferred", "done",
        "result", "error", "on_discard",
        "submitted_at", "cancelled",
    )

    def __init__(
        self,
        callback: Callable[[], Any],
        *,
        coalesce_key: str = "",
        foreground: bool = False,
        deferred: bool = False,
        wait: bool = False,
        on_discard=None,
    ) -> None:
        self.callback = callback
        self.submitted_at = time.perf_counter()
        self.coalesce_key = str(coalesce_key)
        self.foreground = bool(foreground)
        self.deferred = bool(deferred)
        self.done = threading.Event() if wait else None
        self.result: Any = None
        self.error: BaseException | None = None
        self.on_discard = on_discard
        self.cancelled = False

    def discard(self):
        if self.on_discard is not None:
            callback,self.on_discard = self.on_discard,None
            try: callback()
            except Exception: pass


class _MpvCommandActor:
    """The only production owner of the persistent mpv IPC connection.

    GUI callers post mutation commands without waiting. Synchronous startup and
    diagnostics calls are serialized through the same queue. Property changes
    are observed on the persistent client connection; one lightweight heartbeat
    drains those events instead of the GUI polling six properties in sequence.
    """

    QUEUE_LIMIT = 64
    RESERVED = frozenset({'seek', 'pause', 'loadfile', 'source-out', 'speed', 'audio-output',
                          'frame-readiness', 'subtitle-media-ready', 'volume', 'video-mask', 'failure-park',
                          *(f'overlay:{slot}' for slot in range(REDACTION_OVERLAY_ID + 1))})
    MAX_TRANSPORT_FAILURES = 3
    OUTAGE_BUDGET_S = 4.0
    # Silence this long is worth a question on the second connection.
    QUIET_S = 0.5
    # The process answers but its core does not. Time the card takes from it
    # is not charged to OUTAGE_BUDGET_S; these only end a player that never
    # comes back: on a card nobody can read, and on one known to be short.
    UNREADABLE_CARD_BUDGET_S = 15.0
    # Also for a core that is seen running, a machine too crowded to answer at
    # once, and a file the core has to leave while it is still being read.
    SHORT_CARD_BUDGET_S = 60.0
    # A new process has to load and create its device before it can listen.
    START_BUDGET_S = 15.0

    # Halves of one question: since when something is unanswered with nothing
    # heard, and since when the process itself is known to live through it.
    controller = None
    _probe = None
    _transport_failures = 0
    _outage_started = None
    _asked_at = None
    _busy_since = None
    _liveness = None
    _activity = None
    _looked_at = _ran_at = _core_ran_at = float('-inf')
    _seek_left_at = float('-inf')                 # until the player says again whether it stands at an end
    # Asking again for a picture that is still unproven.
    _frame_owed_for = _settled_frame = None
    _frame_due = 0.0
    _frame_wait = FRAME_AGAIN_S = 0.25
    _heard_at = 0.0
    _last_restart = 0.0
    _active_late = None
    _seek_reply_due: int | None = None  # -1 while setting pause/out, then the matching IPC id
    _opening: dict[int, str] = {}                 # what was sent to be opened, by the question it was sent with
    _given_up: dict[int, tuple] = {}              # replaced, never changed in place
    _standing: dict[str, Any] = {}                # of the player, not of one of its files
    _awaiting = False
    _starting = False
    _created_at = 0.0
    _card_short = False
    _busy_budget = UNREADABLE_CARD_BUDGET_S
    _excused_for = 0.0

    OBSERVED_PROPERTIES = (
        "video-out-params",
        "duration",
        "pause",
        "speed",
        "eof-reached",
        "idle-active",
        "seeking",
        "time-pos",
        "playback-time",
        "core-idle",
        "paused-for-cache",
        "video-frame-info",
        "video-codec",
        "hwdec-current",
        "current-vo", "display-fps", "estimated-display-fps", "container-fps",
        "video-sync", "mpv-version", "video-params",
        "hwdec-interop",
        "audio-pts",
        "avsync",
        "audio-delay",
        "display-sync-active",
        "video-speed-correction",
        "estimated-frame-number",
        "sid",
        "sub-visibility",
        "track-list",
        "path",
        # [PlaybackPerf] 窗口增量来源。mpv v0.41 实测：decoder-frame-drop-count /
        # frame-drop-count / vo-delayed-frame-count / estimated-vf-fps 有效；
        # 旧代码的 drop-frame-count、vo-drop-frame-count 在该版本不存在（恒
        # property not found），mistimed-frame-count 依赖 vsync 上下文（拿不到记 N/A）。
        "decoder-frame-drop-count",
        "frame-drop-count",
        "vo-delayed-frame-count",
        "mistimed-frame-count",
        "estimated-vf-fps",
    )

    def __init__(self, controller: "MpvController") -> None:
        self.controller = controller
        self._condition = threading.Condition()
        self._requests: deque[_MpvActorRequest] = deque()
        self._stopping = False
        self._pipe = None
        self._read_buffer = b""
        self._ever_connected = False
        self._probe = None
        self._probe_timeouts = 0
        self._rejected_count = 0
        self._degraded = False
        self._reconnect_attempts = 0
        self._last_error = ""
        self._command_error_count = 0
        self._last_command_error = ""
        self._transport_failures = 0
        self._outage_started = None
        self._connection_generation = 0
        self._observation_media_epoch = controller._subtitle_binding_epoch
        self._active_request = None
        self._init_request_metrics()
        self._properties: dict[str, Any] = {}
        self._properties_lock = threading.Lock()
        self._property_sequence = 0
        # Monotonic timestamp of the last completed IPC exchange. A live pipe
        # completes the 75 ms heartbeat constantly; a wedged process leaves
        # this stale even though the OS still reports the process as running.
        self._last_exchange_ok_ts = time.monotonic()
        self._created_at = time.perf_counter()
        self._source_generation = self.controller.source_epoch
        self._seek_target: float | None = None
        self._seek_poll_until = 0.0
        self._position_observation: dict[str, Any] = {
            "source": "unobserved",
            "source_generation": 0,
            "actor_sequence": 0,
            "observed_monotonic_ts": time.monotonic(),
            "position": None,
        }
        self._frame_observation: dict[str, Any] = {'status': 'unobserved'}
        self._frame_witness_request = None
        self._frame_ack_before_seek = None
        self._wake_event = None
        if os.name == 'nt':
            from .windows_poll_timer import _TimerAPI
            self._wake_api = _TimerAPI()
            self._wake_event = self._wake_api.event(manual=False)
        self._next_heartbeat = time.perf_counter()
        self._start_thread()

    def _start_thread(self):
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="studio-mpv-actor",
        )
        self._thread.start()

    def _wake_actor_locked(self):
        self._condition.notify_all()
        event = getattr(self, '_wake_event', None)
        if event is not None:
            self._wake_api.signal(event)

    def is_actor_thread(self) -> bool:
        return threading.current_thread() is self._thread

    def _init_request_metrics(self):
        self._request_samples = deque(maxlen=512)
        self._ipc_sleep_samples = deque(maxlen=1200)
        self._ipc_sleep_count = 0
        self._ipc_timer_samples = deque(maxlen=1200)
        self._ipc_timer_count = 0
        self._poll_wait_requested = os.environ.get('TWOBYTEASR_MPV_POLL_WAIT','sleep').strip().lower()
        self._poll_timer = None
        self._poll_timer_error = ''
        if self._poll_wait_requested not in {'sleep','highres_timer'}:
            self._poll_timer_error='unrecognized poll wait option; retaining time.sleep'
        elif self._poll_wait_requested=='highres_timer' and os.name!='nt':
            self._poll_timer_error='high-resolution poll timer unsupported on this platform'
        self._last_poll_wait_kind = 'not_sampled'
        self._submitted_count = self._coalesced_count = self._completed_count = 0
        self._queue_peak = 0

    def post(
        self,
        callback: Callable[[], Any],
        *,
        coalesce_key: str = "",
        foreground: bool = False,
        deferred: bool = False,
        on_discard=None,
    ) -> bool:
        request = _MpvActorRequest(
            callback,
            coalesce_key=coalesce_key,
            foreground=foreground,
            deferred=deferred,
            on_discard=on_discard,
        )
        with self._condition:
            if self._stopping:
                request.discard()
                return False
            if request.coalesce_key:
                for item in self._requests:
                    if item.done is None and item.coalesce_key == request.coalesce_key:
                        self._coalesced_count += 1
                        item.discard()
                self._requests = deque(
                    item
                    for item in self._requests
                    if item.done is not None or item.coalesce_key != request.coalesce_key
                )
            # Each transport key occupies at most one slot. Reserve those
            # slots even during an overlay/diagnostic flood.
            if len(self._requests) >= self.QUEUE_LIMIT and request.coalesce_key not in self.RESERVED:
                self._rejected_count += 1
                request.discard()
                return False
            if request.foreground:
                insert_at = next(
                    (
                        index
                        for index, item in enumerate(self._requests)
                        if not item.foreground
                    ),
                    len(self._requests),
                )
                self._requests.insert(insert_at, request)
            elif request.deferred:
                self._requests.append(request)
            else:
                insert_at = next(
                    (
                        index
                        for index, item in enumerate(self._requests)
                        if item.deferred
                    ),
                    len(self._requests),
                )
                self._requests.insert(insert_at, request)
            self._submitted_count += 1
            self._queue_peak = max(self._queue_peak,len(self._requests))
            self._wake_actor_locked()
        return True

    def call(self, callback: Callable[[], Any], timeout: float) -> Any:
        if self.is_actor_thread():
            return callback()
        request = _MpvActorRequest(callback, wait=True)
        with self._condition:
            if self._stopping:
                raise RuntimeError("mpv actor is stopping")
            if len(self._requests) >= self.QUEUE_LIMIT:
                self._rejected_count += 1
                raise RuntimeError('mpv actor queue full')
            self._requests.append(request)
            self._submitted_count += 1
            self._queue_peak = max(self._queue_peak,len(self._requests))
            self._wake_actor_locked()
        if request.done is None or not request.done.wait(max(0.1, timeout) + 0.5):
            with self._condition:
                request.cancelled = True
                request.error = MpvIPCTimeoutError("mpv actor request timed out")
                if request in self._requests:
                    self._requests.remove(request)
            request.discard()
            if request.done is not None:
                request.done.set()
            raise RuntimeError("mpv actor request timed out")
        if request.error is not None:
            raise request.error
        return request.result

    def property(self, name: str, default: Any = None) -> Any:
        with self._properties_lock:
            return self._properties.get(str(name), default)

    def properties(self) -> dict[str, Any]:
        with self._properties_lock:
            return dict(self._properties)

    def position_observation(self) -> dict[str, Any]:
        with self._properties_lock:
            return dict(self._position_observation)

    def status(self) -> dict[str, Any]:
        return {
            "degraded": self._degraded,
            "reconnect_attempts": self._reconnect_attempts,
            "last_error": self._last_error,
            "command_error_count": self._command_error_count,
            "last_command_error": self._last_command_error,
            "thread_alive": self._thread.is_alive(),
            "pipe_open": self._pipe is not None,
            "source_generation": self._source_generation,
            "actor_sequence": self._property_sequence,
            "seconds_since_exchange": round(time.monotonic() - self._last_exchange_ok_ts, 3),
            "last_exchange_ok_ts": self._last_exchange_ok_ts,
            "instance_id": self.controller.instance_id,
            "connection_generation": self._connection_generation,
            "media_epoch": self.controller._subtitle_binding_epoch,
            "transport_failures": self._transport_failures,
            "heartbeat_timeouts": self._probe_timeouts,
            "queue_rejections": self._rejected_count,
            "active_command_id": getattr(getattr(self, '_active_ticket', None), 'command_id', None),
            "queue_depth": len(self._requests),
            "queue_peak": self._queue_peak,
            "heartbeat_pending": self._probe is not None,
            "recovery_exhausted": self.recovery_exhausted(),
            "busy": self._busy_since is not None or self._starting,
            "busy_seconds": round(time.perf_counter() - self._busy_since, 3) if self._busy_since is not None else 0.0,
            "core_ran_at": self._core_ran_at if self._core_ran_at > 0 else None,
            "last_media_progress": getattr(self, '_last_media_progress', None),
            "last_restart": self._last_restart,
            "last_file_loaded": getattr(self, '_last_file_loaded', None),
        }

    def recovery_exhausted(self):
        started = getattr(self, '_outage_started', None)
        busy = self._busy_since
        # A readable card with room excuses nothing: only OUTAGE_BUDGET_S counts there.
        return (getattr(self, '_transport_failures', 0) >= self.MAX_TRANSPORT_FAILURES
                or started is not None and time.monotonic() - started >= self.OUTAGE_BUDGET_S
                or busy is not None and time.perf_counter() - busy >= self._busy_budget)

    # ---- slow or gone
    def _player_time(self):
        clock = getattr(getattr(self.controller, 'transport', None), 'clock', None)
        return time.monotonic() if clock is None else clock.now()

    def _tell(self, data):
        self._pipe.write(data)
        if self._asked_at is None:
            self._asked_at = time.perf_counter()

    def _heard(self, payload):
        """Whatever arrives, the player's core lives: nothing speaks for it."""
        path = self._opening.pop(payload.get('request_id'), None)
        if path is not None:
            self.controller._note_entry(payload, path)
        self._late_reply(payload)
        now = self._heard_at = time.perf_counter()
        self._asked_at = now if self._probe is not None or self._awaiting else None
        if getattr(getattr(self, '_active_request', None), 'coalesce_key', '') == 'failure-park':
            return  # The canvas has given this player up; its last pause does not bring it back.
        self._transport_failures = 0
        self._outage_started = None
        if 'event' not in payload:
            self.mark_exchange_ok()
        self._end_busy('answered')

    def _late_reply(self, payload):
        """What mpv answers after its question was given up, it did. Do not have it done again."""
        given = self._given_up.get(payload.get('request_id')) if self._given_up else None
        if given is None or payload.get('error') not in (None, 'success'):
            return
        self._given_up = {key: value for key, value in self._given_up.items() if key != payload['request_id']}
        ticket, late = given
        if self.controller.transport.answered_late(ticket):
            if self._seek_reply_due == payload['request_id']:
                self._seek_reply_due = None
            late(payload)

    def _end_busy(self, result):
        self._starting = False
        busy, self._busy_since = self._busy_since, None
        clock = getattr(getattr(self.controller, 'transport', None), 'clock', None)
        if clock is not None:
            clock.release()
        liveness, self._liveness = self._liveness, None
        if liveness is not None:
            liveness.close()
        if busy is not None:
            from ..diagnostics.event_log import emit
            emit('player.busy', module='mpv', result=result, card_short=self._card_short,
                 duration_ms=round((time.perf_counter() - busy) * 1000),
                 instance_id=getattr(self.controller, 'instance_id', None))

    def _judge(self):
        """Ask the process itself when its core has been silent for a while.

        True while the process answers for a silent core, or is seen running.
        Then the queue rests: what mpv has been sent it will still do, so
        nothing goes behind it, and newer requests replace older ones here.
        Only a process that does neither, or a core that stands still for no
        reason known here, is on OUTAGE_BUDGET_S.
        """
        now = time.perf_counter()
        asked = self._asked_at
        if self._pipe is None or asked is None or now - asked < self.QUIET_S:
            return False
        from . import card_pressure
        liveness = self._liveness                  # closing, on another thread, takes it away
        if liveness is None:
            from .player_liveness import PlayerLiveness
            card_pressure.current(fresh=True)
            liveness = self._liveness = PlayerLiveness(lambda: open_mpv_ipc(self.controller._pipe_path, timeout=.05))
            self._ran_at = self._core_ran_at = self._looked_at = float('-inf')
        if self._outage_started is None:
            self._outage_started = time.monotonic() - (now - asked)
        clock = getattr(getattr(self.controller, 'transport', None), 'clock', None)
        answered = liveness.poll(now)
        if now - self._looked_at >= .25:
            self._look_at_process(now)
        if not answered and now - self._ran_at > liveness.FRESH_S:
            if self._busy_since is not None:
                self._busy_since = None
                if clock is not None:
                    clock.release()
            return False
        card = card_pressure.current()
        self._card_short = card.short
        excused = (card.short or not card.known or not answered or liveness.slow(now)
                   or now - self._core_ran_at <= liveness.FRESH_S
                   or getattr(self.controller, 'old_file_holds', float)() > 0.0)
        if self._busy_since is None:
            self._excused_for = 0.0
        if excused:
            # What excused the silence at its start may be over before the silence is.
            self._excused_for = max(self._excused_for, self.SHORT_CARD_BUDGET_S if card.short
                                    else self.UNREADABLE_CARD_BUDGET_S)
        self._busy_budget = self._excused_for if excused else float('inf')
        if self._busy_since is None:
            self._busy_since = asked
            self._transport_failures = 0
            if clock is not None:
                clock.hold(now - asked)
            from ..diagnostics.event_log import emit
            emit('player.busy', module='mpv', result='started', card_short=card.short,
                 card_free_bytes=card.free, card_load=card.load,
                 instance_id=getattr(self.controller, 'instance_id', None))
        if excused:
            # Only the time since it last showed that it lives counts.
            lived = max(self._ran_at, liveness.answered_at if answered else asked)
            self._outage_started = max(self._outage_started, time.monotonic() - (now - lived))
        if now - asked >= 2 * self.QUIET_S:
            self.mark_degraded('mpv core busy')
        return True

    def _look_at_process(self, now):
        """Cycles tell a process that waits for its turn from one that stands still."""
        self._looked_at = now
        activity = self._activity
        if activity is None:
            activity = self._activity = self.controller.process_activity()
        ran = activity.ran()
        if ran is not None:
            if ran[0]:
                self._ran_at = now
            if ran[1]:
                self._core_ran_at = now

    def _resting(self):
        """The core is behind, or the process is not listening yet."""
        return (self._busy_since is not None or self._starting) and not self.recovery_exhausted()

    def invalidate_observations(self, reason='transport_invalid'):
        self._frame_witness_request = None
        if reason == 'media_changed':
            self._observation_media_epoch = -1
            self._frame_restart_evidence = None
            self._reconnect_frame_anchor = None
            self._proven_frame_identity = None
        with self._properties_lock:
            self._properties.clear()
            self._position_observation = {'source': reason, 'position': None,
                'source_generation': self.controller.source_epoch,
                'actor_sequence': self._property_sequence,
                'observed_monotonic_ts': time.monotonic()}
            self._frame_observation = {'status': reason}

    def mark_exchange_ok(self) -> None:
        self._last_exchange_ok_ts = time.monotonic()

    def seconds_since_exchange(self) -> float:
        return time.monotonic() - self._last_exchange_ok_ts

    def mark_degraded(self, message: str) -> None:
        self._degraded = True
        self._last_error = str(message)

    def _remember_property(
        self,
        name: str,
        value: Any,
        *,
        source: str = "property_change",
    ) -> None:
        notification=None
        with self._properties_lock:
            self._property_sequence += 1
            self._properties[str(name)] = value
            if name in ('pause', 'speed'):
                self._standing = {**self._standing, name: value}
            if str(name) in {"time-pos", "playback-time"} and value is not None:
                changed=self._position_observation.get('position')!=value or self._position_observation.get('source_generation')!=self._source_generation
                playback_mark("mpv_time_pos", media_ms=float(value)*1000, generation=self._source_generation)
                self._position_observation = {
                    "source": str(source),
                    "source_generation": self._source_generation,
                    "instance_id": getattr(self.controller, 'instance_id', None),
                    "connection_generation": getattr(self, '_connection_generation', 0),
                    "actor_sequence": self._property_sequence,
                    "observed_monotonic_ts": time.monotonic(),
                    "observed_perf_counter_ts": time.perf_counter(),
                    "position": value,
                    "seek_target": self._seek_target,
                    "seek_completed": (getattr(self, '_seek_event_generation', -1) == self._source_generation
                                       and getattr(self, '_seek_completed_generation', -1) == self._source_generation),
                    "paused": bool(self._properties.get('pause', self._standing.get('pause', True))),
                    "playback_rate": self.controller.current_speed(),
                    "seeking": bool(self._properties.get('seeking', False)),
                }
                if changed:notification=dict(self._position_observation)
        observer=getattr(self.controller,'_position_observer',None)
        boundary=getattr(self.controller,'_caption_boundary_publisher',None)
        if notification is not None and boundary is not None:boundary.observe(notification)
        if notification is not None and callable(observer):
            try:observer(notification)
            except RuntimeError:pass  # A closed Qt recipient cannot revive playback.

    def begin_seek(self, generation: int, target: float) -> None:
        """Advance the controller-owned epoch before the matching command."""
        self._frame_ack_before_seek = self.controller.applied_seek_state().get('perf_counter')
        self.controller._advance_source_epoch(int(generation))
        self._source_generation = self.controller.source_epoch
        self._seek_target = max(0.0, float(target))
        self._seek_event_generation = -1
        self._seek_completed_generation = -1
        self._seek_reply_due = -1 if getattr(self, '_active_ticket', None) is not None else None
        self._seek_left_at = time.monotonic()
        self._seek_poll_until = self._seek_left_at+.35
        self._frame_witness_request = None
        self._frame_restart_evidence = None
        self._reconnect_frame_anchor = None
        self._proven_frame_identity = None
        with self._properties_lock:
            self._frame_observation = {'status': 'awaiting_restart',
                                      'source_generation': self._source_generation}

    def stands_at_end(self) -> bool:
        """At the end of the file or its out-point, and not on the way to another place.

        2027-01-01: at a seam the seek to the next clip was 12 ms old when play was asked for. The player had not
        yet said that it had left the end, so play went back to the old end: over a second of deleted film."""
        return bool(self.properties().get('eof-reached')) and time.monotonic() - self._seek_left_at > 1.

    def _enforce_source_out(self, witness):
        """A seek tolerance or a settled restart cannot extend a half-open clip."""
        if witness.get('status') != 'ready':
            return
        # The GUI can shorten this file while an IPC query is in flight,
        # before the actor applies file-local-options/end. A new load has
        # its own media epoch. An explicit (epoch, None) removes the limit.
        limit = (getattr(self.controller, '_source_out_request', None)
                 or getattr(self.controller, '_source_out_applied', None))
        if not limit or limit[0] != witness.get('media_epoch') or limit[1] is None:
            return
        if float(witness['position']) >= limit[1] / 1000:
            witness.update(status='outside_source_out', source_out_ms=limit[1])

    def frame_observation(self) -> dict[str, Any]:
        with self._properties_lock:
            # Recheck cached evidence too. Once rejected it needs a fresh query.
            self._enforce_source_out(self._frame_observation)
            return dict(self._frame_observation)

    def _queue_frame_witness(self) -> None:
        """Start a bounded witness after a real, acknowledged restart."""
        request = self._frame_request()
        if request is None:
            return
        self._frame_restart_evidence = dict(request)
        self._frame_witness_request = request
        self._schedule_frame_witness(request)

    def _frame_request(self):
        """What the picture has to belong to.

        An event received before the matching seek/load ACK cannot certify
        that request. The queued query is fenced again before and after IPC.
        """
        generation = self._source_generation
        media_epoch = self.controller._subtitle_binding_epoch
        seek = self.controller.applied_seek_state()
        restarted = time.perf_counter()
        if (getattr(self, '_stopping', False) or seek.get('generation') != generation
                or not seek.get('perf_counter')
                or seek.get('perf_counter') == getattr(self, '_frame_ack_before_seek', None)):
            return None
        request = dict(generation=generation, media_epoch=media_epoch, seek=seek,
                       restarted=restarted, attempts=0, queued=False, signature=None,
                       connection_generation=getattr(self, '_connection_generation', 0))
        if getattr(self, '_proven_frame_identity', None) == (generation, media_epoch, seek['perf_counter']):
            # Ordinary pause/rebuffer restarts do not describe a new seek.
            # Revalidate this media's current position, without borrowing a
            # previous load's proof or weakening the first-target check.
            request['reconnect_target'] = self.property('time-pos', None)
        return request

    def _ask_for_owed_frame(self):
        """Nothing but this proof ends the wait for a picture, so it may not depend on one answer.

        Events bring it at once. When an answer was lost to a stall, or the
        event came before its command was acknowledged, a paused player says
        nothing more by itself: ask again, less and less often.
        """
        now = time.perf_counter()
        if now < self._frame_due:
            return
        self._frame_due = now + self.FRAME_AGAIN_S
        if self.frame_observation().get('status') == 'ready' or not self.controller._subtitle_media_path:
            return
        request = getattr(self, '_frame_witness_request', None)
        if request is None or not self._frame_witness_current(request):
            request = self._frame_request()
        if request is None:
            return
        owed = request['generation'], request['media_epoch'], request['seek']['perf_counter']
        if owed != self._frame_owed_for:
            self._frame_owed_for, self._frame_wait = owed, self.FRAME_AGAIN_S
            return
        if request['queued'] or not self._picture_reported():
            return
        request['attempts'] = min(request['attempts'], self.FRAME_WITNESS_QUERY_LIMIT-1)
        self._frame_witness_request = request
        self._schedule_frame_witness(request)
        self._frame_due = now + self._frame_wait
        self._frame_wait = min(2.0, self._frame_wait * 2)

    FRAME_WITNESS_QUERY_LIMIT = 4

    def _frame_witness_current(self, request):
        applied = self.controller.applied_seek_state()
        return (not getattr(self, '_stopping', False)
                and getattr(self, '_frame_witness_request', None) is request
                and request['generation'] == self._source_generation == self.controller.source_epoch
                and request['media_epoch'] == self.controller._subtitle_binding_epoch
                and request.get('connection_generation', 0) == getattr(self, '_connection_generation', 0)
                and applied.get('generation') == request['generation']
                and applied.get('perf_counter') != getattr(self, '_frame_ack_before_seek', None)
                and applied.get('perf_counter') == request['seek'].get('perf_counter'))

    def _schedule_frame_witness(self, request):
        if not self._frame_witness_current(request):
            if getattr(self, '_frame_witness_request', None) is request:
                self._frame_witness_request = None
            return
        if request['queued'] or request['attempts'] >= self.FRAME_WITNESS_QUERY_LIMIT:
            return
        def query():
            request['queued'] = False
            if not self._frame_witness_current(request):
                if getattr(self, '_frame_witness_request', None) is request:
                    self._frame_witness_request = None
                return
            # Count work at execution, not each coalesced property notification.
            request['attempts'] += 1
            self._capture_frame_witness(request['generation'], request['media_epoch'],
                                        request['seek'], request['restarted'],
                                        reconnect_target=request.get('reconnect_target'))
            if (self.frame_observation().get('status') == 'ready'
                    or request['attempts'] >= self.FRAME_WITNESS_QUERY_LIMIT
                    or not self._frame_witness_current(request)):
                if getattr(self, '_frame_witness_request', None) is request:
                    self._frame_witness_request = None
        request['queued'] = True
        # This proof gates the current picture. It must not sit behind remote
        # prefetch/optional overlay work while a user is waiting on a seek.
        if not self.post(query, coalesce_key='frame-readiness', deferred=False):
            request['queued'] = False
            if getattr(self, '_frame_witness_request', None) is request:
                self._frame_witness_request = None

    def _refresh_frame_witness(self):
        """A late frame/property may finish an earlier qualified restart.

        Cached metadata merely schedules a fresh actor query; it never marks
        ready. No polling, screenshots, or new restart/seek attribution.
        """
        request = getattr(self, '_frame_witness_request', None)
        if request is None:
            return
        if not self._frame_witness_current(request):
            self._frame_witness_request = None
            return
        signature = self._picture_reported()
        if signature and signature != request['signature']:
            request['signature'] = signature
            self._schedule_frame_witness(request)

    def _picture_reported(self):
        """What the player last said about its picture; None while it says that there is none."""
        state = self.properties()
        frame = state.get('video-frame-info')
        from .frame_readiness import same_media_path
        if (not isinstance(frame, dict) or not frame or state.get('seeking')
                or state.get('time-pos') is None
                or not same_media_path(state.get('path'), self.controller._subtitle_media_path)):
            return None
        return state.get('path'), state.get('time-pos'), repr(frame)

    def _capture_frame_witness(self, generation, media_epoch, seek, restarted, *, reconnect_target=None):
        connection_generation = getattr(self, '_connection_generation', 0)
        def current():
            applied = self.controller.applied_seek_state()
            return (not getattr(self, '_stopping', False)
                    and generation == self._source_generation == self.controller.source_epoch
                    and media_epoch == self.controller._subtitle_binding_epoch
                    and connection_generation == getattr(self, '_connection_generation', 0)
                    and applied.get('generation') == generation
                    and applied.get('perf_counter') != getattr(self, '_frame_ack_before_seek', None)
                    and applied.get('perf_counter') == seek.get('perf_counter'))
        if not current():
            return
        started = time.perf_counter()
        witness = {'status': 'unavailable', 'source_generation': generation,
            'instance_id': getattr(self.controller, 'instance_id', None),
            'connection_generation': getattr(self, '_connection_generation', 0),
            'media_epoch': media_epoch, 'seek_target': seek.get('target'),
            'command_ack_at': seek['perf_counter'], 'restart_at': restarted,
            'measurement': 'playback-restart + current VO frame metadata; ready to present, not scanout'}
        try:
            state = {name: self.exchange(['get_property', name], timeout=.5).get('data')
                     for name in ('path', 'seeking', 'time-pos', 'video-frame-info')}
            witness.update(path=state['path'], position=state['time-pos'],
                           seeking=state['seeking'], frame_info=state['video-frame-info'])
            position = state['time-pos']
            frame = state['video-frame-info']
            from .frame_readiness import same_media_path
            fps = float(self.property('container-fps') or self.property('estimated-vf-fps') or 24.)
            tolerance = max(.050, 1.5/max(1., fps))
            if not self.property('pause', True):
                tolerance += max(0., time.perf_counter()-seek['perf_counter']) * float(self.property('speed',1.) or 1.)
            witness['target_tolerance_seconds'] = tolerance
            # 2026-10-28 (user's 20-minute FLV, 准备超时 after 34 s): an exact
            # seek before the first picture lands on it. Bilibili FLVs start
            # video 64 ms (some ~1 s) after audio, so a seek to 0 showed 0.064
            # forever and never counted as this target's frame.
            # A proven paused image may have advanced since its last seek.
            # Reconnecting revalidates that checkpoint with fresh IPC; it
            # does not demand that playback jump back to the old seek target.
            target = float(seek['target'] if reconnect_target is None else reconnect_target)
            if reconnect_target is not None:
                witness['reconnect_position'] = target
            lookup = getattr(self.controller, 'first_picture_seconds', None)
            first = lookup(state['path']) if callable(lookup) else None
            landing = target if first is None else max(target, first)
            witness['landing_target'] = landing
            on_target = position is not None and abs(float(position)-landing) <= tolerance
            if not on_target and first is None and position is not None and target <= tolerance:
                # Unprobed source (proxy, older project): a seek to the file
                # start shows its first picture wherever a recording puts it.
                on_target = target <= float(position) <= target + UNPROBED_FIRST_PICTURE_LIMIT_S
            shown = (isinstance(frame, dict) and frame and position is not None and not state['seeking']
                     and same_media_path(state['path'], self.controller._subtitle_media_path))
            if shown and not on_target:
                # A player that still shows the same command settled a second
                # later has nothing nearer: the film's last picture, or the
                # next one of a recording with gaps between its pictures.
                command = generation, media_epoch, seek['perf_counter']
                settled = self._settled_frame
                if settled is None or settled[0] != command:
                    self._settled_frame = command, started
                elif started - settled[1] >= 1.0:
                    on_target = True
                    witness['landed'] = position
            if shown and on_target:
                witness['status'] = 'ready'
            else:
                witness['status'] = 'frame_or_target_not_ready'
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            witness['error'] = str(exc)
        witness['queried_at'] = time.perf_counter()
        witness['query_ms'] = (witness['queried_at']-started)*1000
        if current():
            with self._properties_lock:
                self._enforce_source_out(witness)
                self._frame_observation = witness
                if witness['status'] == 'ready':
                    self._proven_frame_identity = (generation, media_epoch, seek['perf_counter'])
            wake = getattr(self.controller, '_seek_frame_ready', None)
            if witness['status'] == 'ready' and wake is not None:
                try:
                    wake(self.controller, generation)
                except RuntimeError:
                    pass  # retired Qt receiver

    def _handle_event(self, payload: dict[str, Any]) -> None:
        name=payload.get('event')
        if name=='file-loaded':
            # Receiving a complete event proves the pipe progressed. Allow
            # the queued, path-verified bind to run before an old timeout can
            # retire this actor; this alone never declares a frame ready.
            self._last_file_loaded=dict(monotonic=time.monotonic(),
                media_epoch=self.controller._subtitle_binding_epoch,source_generation=self._source_generation)
            self._transport_failures=0
            self._outage_started=None
            self._degraded=False
            self.mark_exchange_ok()
        if name == 'playback-restart':
            self._last_restart = time.monotonic()
        if name in {'start-file', 'file-loaded', 'end-file'}:
            self.controller._note_file_event(name, payload.get('playlist_entry_id'))
        if name in {'file-loaded', 'playback-restart'}:
            actual = str(self.property('path', '') or '')
            intended = str(self.controller._subtitle_media_path or '')
            if (actual and intended and os.path.normcase(os.path.abspath(actual)) == os.path.normcase(os.path.abspath(intended))
                    and self._observation_media_epoch == self.controller._subtitle_binding_epoch):
                self._last_media_progress = dict(monotonic=time.monotonic(),
                    media_epoch=self.controller._subtitle_binding_epoch, source_generation=self._source_generation)
                self._transport_failures=0
                self._outage_started=None
                self._degraded=False
                self.controller._needs_media_reload=False
                self.mark_exchange_ok()
        if name == 'end-file' and payload.get('reason') == 'error':
            self.controller._last_media_failure = dict(media_epoch=self.controller._subtitle_binding_epoch,
                                                      category='media_read_failed')
        prepared = getattr(self.controller, '_gap_prepared', None)
        if prepared is not None and prepared['sent'] and name in {'seek', 'playback-restart'}:
            # 'seek' then 'playback-restart' of the hidden seek, in that order.
            if name == 'seek':
                prepared['started'] = True
            elif prepared['started']:
                prepared['ready'] = True
        # During a replacement, the player can still be draining events from
        # its preceding seek. They cannot certify this generation's position.
        if name == 'seek' and self._seek_reply_due is None:
            self._seek_event_generation = self._source_generation
            self._seek_completed_generation = -1
        elif (name == 'playback-restart' and self._seek_reply_due is None
              and getattr(self, '_seek_event_generation', -1) == self._source_generation):
            self._seek_completed_generation = self._source_generation
        if name in {'start-file','file-loaded','end-file','shutdown','playback-restart'} or (name=='property-change' and payload.get('name') in {'pause','idle-active','speed','mute'}):
            from ..diagnostics.event_log import emit
            emit('player.state',module='mpv',phase=name,property=payload.get('name'),value=payload.get('data') if name=='property-change' else None,
                 reason=payload.get('reason'),result='failed' if payload.get('error') else 'observed',source_epoch=self.controller.source_epoch,
                 instance_id=getattr(self.controller, 'instance_id', None),
                 connection_generation=getattr(self, '_connection_generation', 0),
                 media_epoch=self.controller._subtitle_binding_epoch)
        if payload.get('event') == 'file-loaded':
            self.controller._subtitle_file_loaded()
        if name == 'playback-restart':
            self._queue_frame_witness()
        if payload.get("event") == "property-change" and payload.get("name"):
            if payload['name'] == 'eof-reached':
                self._seek_left_at = float('-inf')
            self._remember_property(
                str(payload["name"]), payload.get("data"), source="property_change"
            )
            if payload['name'] in {'video-frame-info', 'seeking', 'time-pos', 'path'}:
                self._refresh_frame_witness()

    def _open_pipe(self, timeout: float) -> None:
        if self._pipe is not None:
            return
        if self.recovery_exhausted():
            raise MpvRecoveryExhaustedError('mpv transport recovery budget exhausted')
        reconnected = self._ever_connected
        budget = min(1.5, max(0.1, timeout))
        give_up = time.monotonic() + budget
        last_error: OSError | None = None
        while time.monotonic() < give_up and not self._stopping:
            try:
                self._pipe = open_mpv_ipc(self.controller._pipe_path, timeout=max(0.01, give_up - time.monotonic()))
                break
            except OSError as exc:
                last_error = exc
                time.sleep(0.025)
        if self._pipe is None:
            waited = time.perf_counter() - self._created_at
            if not self._ever_connected and self.controller.running and waited < self.START_BUDGET_S:
                self._starting = True
                self.controller.transport.clock.hold(waited)
                raise MpvStartingError('mpv is still starting')
            self._starting = False
            raise RuntimeError(f"mpv IPC pipe did not become ready: {last_error}")
        self._connection_generation += 1
        self._seek_event_generation = self._seek_completed_generation = -1
        self._read_buffer = b''
        self._given_up = {}
        self._asked_at = None
        failures, outage = self._transport_failures, self._outage_started
        deadline = self._player_time() + budget
        try:
            self._subscribe_properties(deadline)
            if self._ever_connected:
                self.controller._restore_desired_state(self, deadline=deadline)
            self._ever_connected = True
            self._degraded = False
            self._last_error = ""
            evidence = getattr(self, '_frame_restart_evidence', None)
            if evidence is not None:
                anchor = getattr(self, '_reconnect_frame_anchor', None)
                checkpoint = (anchor.get('position') if anchor is not None
                    and anchor.get('media_epoch') == self.controller._subtitle_binding_epoch
                    and anchor.get('generation') == self._source_generation else None)
                request = dict(evidence, connection_generation=self._connection_generation,
                               queued=False, attempts=0, signature=None, reconnect_target=checkpoint)
                self._frame_witness_request = request
                self._schedule_frame_witness(request)
            elif reconnected and self.controller._subtitle_media_path:
                self.controller._needs_media_reload = True
        except BaseException:
            self._drop_pipe()
            # Half a handshake is no recovery: the next try is on the same bill.
            self._transport_failures, self._outage_started = failures, outage
            raise

    def _subscribe_properties(self, deadline):
        """Submit one observer batch, verifying every acknowledgement on this pipe."""
        pending = {}
        messages = []
        for observer_id, name in enumerate(self.OBSERVED_PROPERTIES, start=1):
            self.controller._request_id += 1
            request_id = self.controller._request_id
            command = ["observe_property", observer_id, name]
            pending[request_id] = command
            messages.append(json.dumps({"command": command, "request_id": request_id}).encode("utf-8") + b"\n")
        if not messages:
            return
        previous, self._awaiting = self._awaiting, True
        try:
            self._tell(b"".join(messages))
            self._read_subscriptions(pending, deadline)
        finally:
            self._awaiting = previous

    def _read_subscriptions(self, pending, deadline):
        while pending:
            remaining = deadline - self._player_time()
            if remaining <= 0:
                raise MpvIPCTimeoutError("mpv connection handshake timed out")
            line = self._readline_with_timeout(remaining, deadline=deadline)
            if not line:
                raise BrokenPipeError("mpv IPC pipe closed during connection")
            payload = json.loads(line.decode("utf-8"))
            self._heard(payload)
            request = pending.pop(payload.get("request_id"), None)
            if request is not None:
                self.mark_exchange_ok()
                if payload.get("error") not in {None, "success"}:
                    raise MpvCommandError(request, payload.get("error"))
            elif "event" in payload:
                self._handle_event(payload)

    def _drop_pipe(self) -> None:
        pipe = self._pipe
        self._probe = None
        self._pipe = None
        self._asked_at = None
        self._end_busy('disconnected')
        self._read_buffer = b""
        with self._properties_lock:
            frame = self._frame_observation
            position = self._properties.get('time-pos')
            if (frame.get('status') == 'ready' and position is not None
                    and frame.get('media_epoch') == self.controller._subtitle_binding_epoch):
                self._reconnect_frame_anchor = dict(position=float(position),
                    media_epoch=frame['media_epoch'], generation=self._source_generation)
        self.invalidate_observations()
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass

    def _readline_with_timeout(self, timeout: float, *, deadline=None) -> bytes:
        pipe = self._pipe
        if pipe is None:
            raise RuntimeError("mpv IPC pipe is not open")
        if deadline is None:
            deadline = self._player_time() + max(0.01, timeout)
        while not self._stopping:
            active = getattr(self, '_active_request', None)
            if active is not None and active.cancelled:
                raise MpvIPCTimeoutError('mpv IPC request cancelled after caller timeout')
            if b"\n" in self._read_buffer:
                line, self._read_buffer = self._read_buffer.split(b"\n", 1)
                return line + b"\n"
            # Counted in player time, which rests while the process answers
            # for a busy core: the reply is on its way, behind the card.
            if self._judge() and self.recovery_exhausted():
                raise MpvRecoveryExhaustedError('mpv core did not come back')
            remaining = deadline - self._player_time()
            if remaining <= 0:
                raise MpvIPCTimeoutError(f"mpv IPC response timed out after {timeout:.3f}s")
            if hasattr(pipe, 'read_ready'):
                chunk = pipe.read_ready(min(remaining, 0.05))
                if chunk:
                    self._read_buffer += chunk
                continue
            try:
                descriptor = pipe.fileno()
            except (AttributeError, OSError):
                # Test doubles and legacy non-Windows streams are already
                # in-memory/nonblocking; keep their direct readline contract.
                return pipe.readline()
            if os.name == "nt":
                import msvcrt

                available = ctypes.c_ulong(0)
                handle = msvcrt.get_osfhandle(descriptor)
                ok = ctypes.windll.kernel32.PeekNamedPipe(
                    ctypes.c_void_p(handle), None, 0, None,
                    ctypes.byref(available), None,
                )
                if not ok:
                    raise OSError(ctypes.get_last_error(), "PeekNamedPipe failed")
                if available.value:
                    chunk = os.read(descriptor, int(available.value))
                    if not chunk:
                        raise BrokenPipeError("mpv IPC pipe closed")
                    self._read_buffer += chunk
                    continue
            else:
                ready, _write, _error = select.select([descriptor], [], [], min(0.025, remaining))
                if ready:
                    chunk = os.read(descriptor, 65536)
                    if not chunk:
                        raise BrokenPipeError("mpv IPC pipe closed")
                    self._read_buffer += chunk
                    continue
            # Poll only while one IPC response is in flight. A 5 ms quantum is
            # visible twice in the Native-off -> Advanced-overlay ownership
            # handoff; 1 ms keeps that acknowledged swap within the live gate
            # without adding any idle polling.
            self._sleep_for_response(min(0.001, remaining))
        raise RuntimeError("mpv actor is stopping")

    def _sleep_for_response(self, requested):
        """One bounded poll quantum; the optional timer is not pipe readiness."""
        if getattr(self,'_poll_wait_requested','sleep') == 'highres_timer' and os.name == 'nt':
            from .windows_poll_timer import HighResolutionPollTimer, TimerCancelled
            if self._poll_timer is None:
                try:self._poll_timer=HighResolutionPollTimer()
                except OSError as error:
                    self._poll_timer_error=f'{type(error).__name__}: {error}'
                    self._poll_timer=False
            if self._poll_timer is not False:
                started=time.perf_counter()
                try:
                    outcome=self._poll_timer.wait(requested)
                except TimerCancelled:
                    self._record_timer_poll(started,requested,'cancelled')
                    raise
                except OSError as error:
                    self._record_timer_poll(started,requested,'failed')
                    self._poll_timer_error=f'{type(error).__name__}: {error}'
                    self._poll_timer.close()
                    self._poll_timer=False
                else:
                    self._record_timer_poll(started,requested,outcome)
                    return
        started = time.perf_counter()
        time.sleep(requested)
        finished = time.perf_counter()
        samples = getattr(self, '_ipc_sleep_samples', None)
        if samples is not None:
            samples.append((started, (finished-started)*1000, requested*1000))
            self._ipc_sleep_count += 1
        self._last_poll_wait_kind='time_sleep'
        receipt = getattr(self, '_active_poll_receipt', None)
        if receipt is not None:
            elapsed = (finished-started)*1000
            receipt['calls'] += 1
            receipt['wall_ms'] += elapsed
            receipt['requested_ms'] += requested*1000
            receipt['max_wall_ms'] = max(receipt['max_wall_ms'], elapsed)

    def _record_timer_poll(self,started,requested,outcome):
        wall=(time.perf_counter()-started)*1000
        self._ipc_timer_samples.append((started,wall,requested*1000,outcome))
        self._ipc_timer_count+=1
        self._last_poll_wait_kind='highres_timer_poll'
        receipt=getattr(self,'_active_poll_receipt',None)
        if receipt is not None:
            receipt['timer_poll_calls']+=1
            receipt['timer_poll_wall_ms']+=wall
            receipt['timer_poll_requested_ms']+=requested*1000
            receipt['timer_poll_max_wall_ms']=max(receipt['timer_poll_max_wall_ms'],wall)
            receipt['timer_poll_last_outcome']=outcome

    @staticmethod
    def _poll_summary(attempts):
        if not attempts:
            return dict(status='not_sampled', attempts=[], calls=None, wall_ms=None,
                        requested_ms=None, max_wall_ms=None,timer_poll_calls=None,
                        timer_poll_wall_ms=None,timer_poll_requested_ms=None,timer_poll_max_wall_ms=None)
        return dict(status='measured', attempts=[dict(row) for row in attempts],
                    calls=sum(row['calls'] for row in attempts),
                    wall_ms=sum(row['wall_ms'] for row in attempts),
                    requested_ms=sum(row['requested_ms'] for row in attempts),
                    max_wall_ms=max(row['max_wall_ms'] for row in attempts),
                    wait_measurements='calls/wall_ms are time.sleep; timer_poll_* are timer polling, not pipe readiness',
                    timer_poll_calls=sum(row.get('timer_poll_calls',0) for row in attempts),
                    timer_poll_wall_ms=sum(row.get('timer_poll_wall_ms',0.) for row in attempts),
                    timer_poll_requested_ms=sum(row.get('timer_poll_requested_ms',0.) for row in attempts),
                    timer_poll_max_wall_ms=max(row.get('timer_poll_max_wall_ms',0.) for row in attempts))

    @contextmanager
    def _poll_attempt_scope(self, attempts):
        previous = getattr(self, '_poll_attempt_sink', None)
        self._poll_attempt_sink = attempts
        try:
            yield
        finally:
            self._poll_attempt_sink = previous

    def _exchange_on_pipe(
        self,
        command: Iterable[Any],
        *,
        timeout: float = 2.0,
    ) -> dict[str, Any]:
        pipe = self._pipe
        if pipe is None:
            raise RuntimeError("mpv IPC pipe is not open")
        self.controller._request_id += 1
        request_id = self.controller._request_id
        values = list(command)
        payload = {"command": values, "request_id": request_id}
        category = values[0] if values and values[0] in {
            'overlay-add', 'overlay-remove', 'get_property', 'set_property',
            'loadfile', 'seek', 'stop'} else 'other'
        receipt = dict(request_id=request_id, category=category, status='failed',
                       calls=0, wall_ms=0., requested_ms=0., max_wall_ms=0.,
                       timer_poll_calls=0,timer_poll_wall_ms=0.,timer_poll_requested_ms=0.,
                       timer_poll_max_wall_ms=0.,poll_wait_requested=getattr(self,'_poll_wait_requested','sleep'))
        previous = getattr(self, '_active_poll_receipt', None)
        self._active_poll_receipt = receipt
        # Named-pipe reads are blocking, but mpv always returns one response for
        # every command. The actor owns that wait; the GUI never does for posts.
        deadline=self._player_time()+max(.01,timeout)
        tracked = values[:1] in (['loadfile'], ['seek'], ['stop'])
        from ..diagnostics.event_log import emit
        identity = dict(command_id=values[0] if values else 'unknown', request_id=request_id,
            instance_id=getattr(self.controller, 'instance_id', None),
            connection_generation=getattr(self, '_connection_generation', 0),
            media_epoch=getattr(self.controller, '_subtitle_binding_epoch', None))
        ticket = getattr(self, '_active_ticket', None)
        if ticket is not None:
            identity.update(transport_id=ticket.command_id, revision=ticket.revision, source_epoch=ticket.source_epoch)
        if tracked:
            emit('player.ipc', module='mpv', result='submitted', **identity)
        if tracked and values[0] == 'loadfile':
            self._opening = dict([*self._opening.items(), (request_id, values[1])][-16:])
        if category in {'seek', 'loadfile'}:
            self._seek_reply_due = request_id
            self._seek_event_generation = self._seek_completed_generation = -1
        waiting, self._awaiting = self._awaiting, True
        try:
            self._tell((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            while True:
                if self._player_time()>=deadline:
                    raise MpvIPCTimeoutError(f'mpv response deadline expired after {timeout:.3f}s')
                response = self._readline_with_timeout(timeout,deadline=deadline)
                parsed = json.loads(response.decode("utf-8")) if response else {}
                if not response:
                    raise BrokenPipeError('mpv IPC pipe closed')
                probed = self._accept_probe(parsed)
                self._heard(parsed)
                if self._player_time()>=deadline:
                    raise MpvIPCTimeoutError(f'mpv response deadline expired after {timeout:.3f}s')
                if probed:
                    continue
                if parsed.get("request_id") == request_id:
                    self.mark_exchange_ok()
                    self.controller.transport.progressed()
                    if parsed.get("error") not in {None, "success"}:
                        error = MpvCommandError(values, parsed.get("error"))
                        self._command_error_count += 1
                        self._last_command_error = str(error)
                        raise error
                    if self._seek_reply_due == request_id:
                        self._seek_reply_due = None
                    receipt['status'] = 'acknowledged'
                    if tracked:
                        emit('player.ipc', module='mpv', result='completed', **identity)
                    return parsed
                if 'event' in parsed:
                    self._handle_event(parsed)
        except (OSError, RuntimeError, ValueError) as exc:
            late = self._active_late
            if late is not None and ticket is not None and isinstance(exc, MpvIPCTimeoutError):
                self._given_up = dict([*self._given_up.items(), (request_id, (ticket, late))][-16:])
            if not isinstance(exc, MpvCommandError) or tracked:
                emit('player.ipc', module='mpv', result='failed',
                     error_code=ipc_error_category(exc), **identity)
            raise
        finally:
            self._awaiting = waiting
            self._active_poll_receipt = previous
            sink = getattr(self, '_poll_attempt_sink', None)
            if sink is not None:
                sink.append(dict(receipt))

    def exchange(
        self,
        command: Iterable[Any],
        *,
        timeout: float = 2.0,
    ) -> dict[str, Any]:
        if not self.is_actor_thread():
            raise RuntimeError("mpv IPC exchange attempted outside actor")
        values = list(command)
        if (getattr(getattr(self, '_active_request', None), 'coalesce_key', '') == 'failure-park'
                and values == ['set_property', 'pause', True]):
            # One bounded stop on the existing pipe, even if normal retry
            # credit is exhausted. Never reconnect or replay other commands.
            return self._exchange_on_pipe(values, timeout=timeout)
        attempts = []
        ticket = getattr(self, '_active_ticket', None)
        fallback = None
        if values[:1] == ['loadfile']:
            guard = getattr(self.controller, '_decode_guard', None)
            if guard is not None:
                values, fallback = guard.prepare(values)
        for attempt in range(2):
            sent_on = None
            if ticket is not None and not self.controller.transport.current(ticket):
                raise _RetiredPlayerCommand
            try:
                if self.recovery_exhausted():
                    raise MpvRecoveryExhaustedError('mpv transport recovery budget exhausted')
                active = getattr(self, '_active_request', None)
                if active is not None and active.cancelled:
                    raise MpvIPCTimeoutError('mpv actor request was cancelled')
                with self._poll_attempt_scope(None):
                    self._open_pipe(timeout)
                # Reconnect replay in _open_pipe has its own commands. Only
                # this exchange's attempts belong to its independent receipt.
                if ticket is not None:
                    if not self.controller.transport.current(ticket):
                        raise _RetiredPlayerCommand
                    timeout = min(timeout, max(.01, ticket.deadline - self._player_time()))
                sent_on = self._pipe
                with self._poll_attempt_scope(attempts):
                    response = self._exchange_on_pipe(values, timeout=timeout)
                if fallback is not None:
                    guard.accepted(fallback, self._observation_media_epoch)
                if values[:1] == ["get_property"] and len(values) > 1:
                    self._remember_property(
                        str(values[1]), response.get("data"), source="heartbeat"
                    )
                self._degraded = False
                self._last_error = ""
                self._last_exchange_ok_ts = time.monotonic()
                self._transport_failures = 0
                self._outage_started = None
                return {**response, '_ipc_poll_receipt': self._poll_summary(attempts)}
            except MpvCommandError as exc:
                # The pipe delivered a complete response. Reconnecting cannot
                # make a command valid (for example, seeking while mpv is
                # idle at EOF) and would starve later actor requests.
                exc._ipc_poll_receipt = self._poll_summary(attempts)
                self.mark_exchange_ok()
                self._transport_failures = 0
                self._outage_started = None
                self._degraded = False
                raise
            except (MpvRecoveryExhaustedError, MpvStartingError):
                # Queued work cannot spend the outage budget again or revoke
                # the last probe while the canvas is confirming a failure.
                raise
            except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
                if isinstance(exc, MpvIPCTimeoutError) and sent_on is not None and self._pipe is sent_on:
                    # Delivery is ambiguous. Retire only this command. Keep
                    # the duplex stream for the probe and never repeat a
                    # mutation or infer a dead child from its 2 s deadline.
                    self.mark_degraded('mpv command deadline expired')
                    if self._outage_started is None:
                        self._outage_started = time.monotonic()
                    self._probe = None
                    exc._ipc_poll_receipt = self._poll_summary(attempts)
                    raise
                self._degraded = True
                self._last_error = f"{type(exc).__name__}: {exc}"
                self._transport_failures = getattr(self, '_transport_failures', 0) + 1
                if getattr(self, '_outage_started', None) is None:
                    self._outage_started = time.monotonic()
                self._drop_pipe()
                active = getattr(self, '_active_request', None)
                if (attempt or self._stopping or not self.controller.running or self.recovery_exhausted()
                        or active is not None and active.cancelled):
                    exc._ipc_poll_receipt = self._poll_summary(attempts)
                    raise
                self._reconnect_attempts += 1
                time.sleep(0.05)
        raise RuntimeError("mpv IPC retry exhausted")

    def _accept_probe(self, reply):
        probe = getattr(self, '_probe', None)
        if probe is None or reply.get('request_id') != probe[0]:
            return False
        self._probe = None
        _, deadline, epoch, generation, sequence = probe
        # A complete reply proves liveness, even after a deadline. Never
        # rewind the clock from a late or superseded heartbeat.
        self.mark_exchange_ok()
        self._degraded = False
        self._outage_started = None
        self._transport_failures = 0
        self._last_error = ''
        if (reply.get('error') == 'success' and time.monotonic() < deadline
                and epoch == self.controller._subtitle_binding_epoch == self._observation_media_epoch
                and generation == self.controller.source_epoch == self._source_generation
                and sequence == self.position_observation().get('actor_sequence')):
            self._remember_property('time-pos', reply.get('data'), source='heartbeat')
        return True

    def _send_probe(self, observation):
        # An in-flight get_property must not serialize a seek behind a
        # decoder stall. Both the idle drain and regular IPC match its ID.
        now = time.monotonic()
        if self._probe is not None:
            if now < self._probe[1] or self._busy_since is not None:
                return
            self._probe_timeouts += 1
            # The actor may have been occupied by another command. A more
            # recent acknowledged exchange already proves this pipe alive.
            if (self._last_exchange_ok_ts <= self._probe[1] - .5
                    and time.perf_counter() - self._heard_at >= self.QUIET_S):
                # An unanswered question is time that passed, not a broken
                # connection: _judge decides what the silence means.
                if self._outage_started is None:
                    self._outage_started = now
                if self._asked_at is not None and time.perf_counter() - self._asked_at >= 2 * self.QUIET_S:
                    self.mark_degraded('mpv heartbeat timed out')
                if self.recovery_exhausted():
                    # A late final probe can still veto the pending rebuild.
                    # Its expired position will never enter the clock.
                    return
        self.controller._request_id += 1
        request_id = self.controller._request_id
        self._probe = (request_id, now + .5, self.controller._subtitle_binding_epoch,
                       self._source_generation, observation.get('actor_sequence'))
        try:
            self._tell((json.dumps(dict(command=['get_property', 'time-pos'],
                                        request_id=request_id)) + "\n").encode())
        except OSError as exc:
            self.mark_degraded(str(exc))
            self._transport_failures += 1
            if self._outage_started is None:
                self._outage_started = now
            self._drop_pipe()

    def _heartbeat(self) -> None:
        if not self.controller.running:
            self.mark_degraded("mpv process exited")
            self._drop_pipe()
            return
        if self.recovery_exhausted():
            return  # The canvas serializes bounded process replacement.
        try:
            # _run drains observations before calling us. A current time-pos
            # event already answered the question, even while seeking. Keep a
            # periodic round trip to check that writes still work.
            observation = self.position_observation()
            if (self._pipe is not None and not self._degraded
                    and observation.get("source") == "property_change"
                    and observation.get("position") is not None
                    and observation.get("source_generation") == self._source_generation
                    and time.monotonic() - observation["observed_monotonic_ts"] < .035
                    and self.seconds_since_exchange() < .25):
                return
            if callable(getattr(self._pipe, 'write', None)):
                self._send_probe(observation)
            else:
                # Initial connection and broken pipes retain the bounded
                # handshake and desired-state replay on the actor thread.
                self.controller._send(["get_property", "time-pos"], timeout=0.5)
        except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
            pass

    def _drain_property_events(self) -> None:
        """Read already available events without a request or a blocking read.

        Previously an idle command queue held frame observations in the pipe
        until the next 75 ms heartbeat, dating old events as if they were new.
        """
        if self._pipe is None:return
        try:
            if hasattr(self._pipe, 'read_ready'):
                self._read_buffer += self._pipe.read_ready(0) or b''
            elif os.name=='nt':
                descriptor = self._pipe.fileno()
                import msvcrt
                available=ctypes.c_ulong()
                if not ctypes.windll.kernel32.PeekNamedPipe(ctypes.c_void_p(msvcrt.get_osfhandle(descriptor)),
                    None,0,None,ctypes.byref(available),None):return
                if available.value:self._read_buffer+=os.read(descriptor,int(available.value))
            elif select.select([self._pipe.fileno()],[],[],0)[0]:
                self._read_buffer+=os.read(self._pipe.fileno(),65536)
            while b'\n' in self._read_buffer:
                line,self._read_buffer=self._read_buffer.split(b'\n',1)
                if line:
                    event = json.loads(line.decode('utf8'))
                    if 'event' in event:
                        self._heard(event)
                        self._handle_event(event)
                    else:
                        self._accept_probe(event)
                        self._heard(event)
        except (OSError,ValueError,AttributeError):
            return  # The existing heartbeat performs transport recovery.

    def _run(self) -> None:
        # Python 3.10's Windows sleep(1ms) otherwise measured ~15.2ms.
        # Scope the matching request/release to the live IPC actor; this also
        # avoids a full timer quantum on every PNG -> mpv acknowledgement.
        timer_period = False
        if os.name == 'nt':
            timer_period = ctypes.windll.winmm.timeBeginPeriod(1) == 0
        try:
            self._run_loop()
        finally:
            timer=getattr(self,'_poll_timer',None)
            try:
                if timer is not None and timer is not False:timer.close()
            finally:
                with self._condition:
                    if self._wake_event is not None:
                        self._wake_api.close(self._wake_event)
                        self._wake_event = None
                if timer_period:
                    ctypes.windll.winmm.timeEndPeriod(1)

    def _run_loop(self) -> None:
        while self._step():
            pass
        self._drop_pipe()

    def _idle_wait(self, pipe, timeout):
        """Sleep until the player speaks, a request arrives or ``timeout`` ends."""
        if pipe is None:
            interval = .004 if self._pipe is not None and not self.property('pause', True) else .075
            with self._condition:
                if not self._requests and not self._stopping:
                    self._condition.wait(min(interval, timeout))
            return
        try:
            pipe.wait_activity(self._wake_event, timeout)
        except OSError:
            self._drop_pipe()

    def _step(self) -> bool:
        """One turn: at most one request, then whatever the player has said."""
        request = None
        resting = self._resting()
        with self._condition:
            if self._requests and not resting:
                request = self._requests.popleft()
            elif self._stopping:
                return False
        if request is None:
            # Paced on perf_counter. monotonic() moves in 15.6 ms steps here,
            # so an 8 ms cadence measured with it repeats or skips whole steps.
            timeout = max(0.0, self._next_heartbeat - time.perf_counter())
            pipe = self._pipe if self._wake_event is not None and hasattr(self._pipe, 'wait_activity') else None
            self._idle_wait(pipe, timeout)
            with self._condition:
                if self._stopping or self._requests and not resting:
                    return True
        else:
            self._execute(request)
        self._drain_property_events()
        self._judge()
        if not self._resting():
            self._ask_for_owed_frame()
        # A frame event can enqueue a prepared caption while draining.
        # Publish that foreground work before an otherwise due heartbeat
        # starts another blocking IPC exchange in front of it.
        with self._condition:
            if self._requests and self._requests[0].foreground and not self._resting():
                return True
        interval = .008 if time.monotonic() < self._seek_poll_until else .075
        # A new seek shortens a pending idle wait. It never makes a probe
        # due at once: a prompt reply would then send the next one, and
        # this thread would hold the interpreter against the window.
        now = time.perf_counter()
        self._next_heartbeat = min(self._next_heartbeat, now + interval)
        if now >= self._next_heartbeat and not self._stopping:
            self._heartbeat()
            self._next_heartbeat = time.perf_counter() + interval
        return True

    def _execute(self, request):
        started = time.perf_counter()
        try:
            # A newer media event may already be waiting in the pipe.
            # Consume it before an old GUI raster's valid_when guard.
            self._drain_property_events()
            self._active_request = request
            if not request.cancelled:
                request.result = request.callback()
        except BaseException as exc:
            request.error = exc
            request.discard()
        finally:
            self._active_request = None
            ended = time.perf_counter()
            with self._condition:
                self._completed_count += 1
                self._request_samples.append((1000*(started-request.submitted_at),
                    1000*(ended-started), request.error is not None))
            if request.done is not None:
                request.done.set()

    def request_metrics(self, *, include_raw=False):
        from ..diagnostics.playback_metrics import distribution
        from ..diagnostics import playback_probe
        with self._condition:
            samples=list(self._request_samples)
            waits=list(self._ipc_sleep_samples.copy())
            timer_waits=list(self._ipc_timer_samples.copy())
            counters=dict(submitted=self._submitted_count,completed=self._completed_count,
                coalesced=self._coalesced_count,queue_depth=len(self._requests),queue_peak=self._queue_peak,
                retained_samples=len(samples),sample_capacity=self._request_samples.maxlen)
        return {**counters,'clock':'perf_counter / QPC',
            'ipc_read_transport':'windows-peek-sync' if os.name=='nt' else 'posix-select',
            'poll_wait_requested':self._poll_wait_requested,
            'poll_wait_last_observed':self._last_poll_wait_kind,
            'poll_timer_error':self._poll_timer_error or None,
            'queue_ms':distribution([r[0] for r in samples]),
            'execute_ack_ms':distribution([r[1] for r in samples]),
            'ipc_response_poll_sleep_ms':distribution([r[1] for r in waits]),
            'ipc_response_poll_sleep_calls':self._ipc_sleep_count,
            'ipc_response_poll_sleep_capacity':self._ipc_sleep_samples.maxlen,
            'ipc_timer_poll_wait_ms':distribution([r[1] for r in timer_waits]),
            'ipc_timer_poll_calls':self._ipc_timer_count,
            'ipc_timer_poll_capacity':self._ipc_timer_samples.maxlen,
            'ipc_timer_poll_measurement':'high-resolution timer quantum; not pipe readiness',
            'ipc_timer_poll_samples':[dict(at=r[0],wall_ms=r[1],requested_ms=r[2],outcome=r[3]) for r in timer_waits]
                if include_raw and playback_probe.ENABLED and not playback_probe.LIGHT else None,
            'ipc_response_poll_sleep_samples':[
                {'at':r[0],'wall_ms':r[1],'requested_ms':r[2]} for r in waits]
                if include_raw and playback_probe.ENABLED and not playback_probe.LIGHT else None,
            'ipc_response_poll_sleep_raw_status': ('sampled' if include_raw and playback_probe.ENABLED
                and not playback_probe.LIGHT else 'not_requested'),
            'sample_errors':sum(r[2] for r in samples)}

    def close(self) -> None:
        self._frame_witness_request = None
        with self._condition:
            self._stopping = True
            pending = tuple(self._requests)
            self._requests.clear()
            self._wake_actor_locked()
        timer=getattr(self,'_poll_timer',None)
        if timer is not None and timer is not False:
            try:timer.close()
            except (OSError,RuntimeError) as error:self._poll_timer_error=f'close: {error}'
        self._drop_pipe()
        active = getattr(self, '_active_request', None)
        if active is not None:
            active.cancelled = True
            active.error = RuntimeError('mpv actor stopped')
            if active.done is not None:
                active.done.set()
        for request in pending:
            request.error = RuntimeError("mpv actor stopped")
            request.discard()
            if request.done is not None:
                request.done.set()
        if self._thread.is_alive() and not self.is_actor_thread():
            self._thread.join(timeout=1.0)
        activity, self._activity = self._activity, None
        if activity is not None:
            activity.close()


class MpvController:
    """Own one mpv child process and serialize commands through its named pipe."""

    # Which file mpv has open, by the number it gives every load, and the one
    # the page waits for.
    _load_entry = _open_entry = _loaded_entry = None
    _entry_paths: dict[int, str] = {}
    _leaving_since: float | None = None

    def __init__(
        self,
        executable: str | os.PathLike[str] | None = None,
        *,
        project_root: str | os.PathLike[str] | None = None,
        process_factory: Callable[..., subprocess.Popen] = subprocess.Popen,
    ) -> None:
        resolved = Path(executable).resolve() if executable else find_mpv_executable(project_root)
        if resolved is None or not resolved.is_file():
            raise MpvUnavailableError(
                "Subtitle Studio 需要 mpv 预览运行时。请重新运行安装器修复，"
                "或通过 TWOBYTEASR_MPV 指向可信的 mpv.exe。"
            )
        self.executable = resolved
        self._process_factory = process_factory
        self._process: subprocess.Popen | None = None
        self.instance_id = uuid.uuid4().hex
        self.transport = PlayerCommands(self.instance_id)
        self.graphics_level = None
        self._decode_guard = None
        self.graphics_adapter = ("", "")
        self.graphics_proven = False
        self.graphics_proven_at = None
        self.graphics_failure = None  # adapter, crashed mode, and whether it crashed twice
        self.graphics_probe = False  # explicitly trying a higher mode on a recovery
        self._pipe_path = ""
        self._request_id = 0
        self._actor: _MpvCommandActor | None = None
        self._studio_subtitle_sid: int | str | None = None
        self._studio_subtitle_path = ""
        self._subtitle_binding_epoch = 0
        self._subtitle_media_path = ''
        self._subtitle_media_ready = False
        self._first_pictures: dict[str, float] = {}
        self._desired_subtitle_path = ''
        self._subtitle_visible = True
        self._desired_commands: dict[str, list[Any]] = {}
        self._desired_lock = threading.RLock()
        # Seek-observation epoch owned by the controller; it survives actor
        # and pipe restarts. Replacement PlaybackClocks sync to it so seek
        # acknowledgements stay comparable across projects.
        self._source_epoch = 0
        self._visual_apply_lock = threading.Lock()
        self._visual_apply_sequence = 0
        self._visual_applied: dict[str, Any] = {
            "subtitle": {"visible": None, "sequence": 0},
            "overlays": {},
        }
        # Per slot: number of pictures handed over, and how many of those the
        # last executed remove covered. See overlay_may_show().
        self._overlay_offered: dict[int, int] = {}
        self._overlay_cleared: dict[int, int] = {}
        self._overlay_owed: dict[int, int] = {}         # removes a newer picture took the place of in the queue, and what was offered then
        self._seek_apply_lock = threading.Lock()
        self._seek_applied: dict[str, Any] = {}
        # Picture decoded under the gap mask for the clip after the gap.
        self._gap_prepared: dict[str, Any] | None = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def process_activity(self):
        from .process_activity import ProcessActivity
        return ProcessActivity(self._process)

    def _note_file_event(self, name, entry) -> None:
        if name == 'start-file':
            self._open_entry, self._leaving_since = entry, None
        elif name == 'file-loaded':
            self._loaded_entry = self._open_entry
        elif entry == self._open_entry:
            self._open_entry = self._leaving_since = None

    def _load_accepted(self, reply) -> None:
        self._load_entry = (reply.get('data') or {}).get('playlist_entry_id')

    def _note_entry(self, reply, path) -> None:
        """Which file mpv gave this number to: also one the user has left since, for mpv may hang in that one."""
        entry = (reply.get('data') or {}).get('playlist_entry_id')
        if entry is not None:
            self._entry_paths = {known: kept for known, kept in self._entry_paths.items()
                                 if known in (self._open_entry, self._load_entry)}
            self._entry_paths[entry] = path

    def old_file_holds(self) -> float:
        """Seconds since mpv was asked to leave the file that it still has open.

        mpv ends a file only after that file's last read has returned. Reading
        slowly shows here too, so this alone does not say that the player is lost.
        """
        since = self._leaving_since
        return 0.0 if since is None or self._open_entry is None else max(1e-3, time.perf_counter() - since)

    def opens_other_file(self) -> bool:
        """What is asked for now reads nothing that the file mpv cannot leave reads."""
        old, new = self._entry_paths.get(self._open_entry), self._subtitle_media_path
        if not old or not new:
            return False
        if self._compared[:2] != (old, new):
            from .media_sources import files_of
            self._compared = old, new, files_of(old).isdisjoint(files_of(new))
        return self._compared[2]

    _compared = None, None, False

    def old_file_is_readable(self) -> bool:
        """The file that mpv cannot leave can be read by somebody else, so the hang is mpv's own."""
        now, check = time.perf_counter(), self._file_check
        if check is None or check.asked < (self._leaving_since or 0.0) or (
                check.readable is False and now - check.asked >= 5.0):
            path = self._entry_paths.get(self._open_entry)
            if not path or '://' in path:
                return False
            from .media_sources import FileCheck, files_of
            check = self._file_check = FileCheck(files_of(path))
        # mpv gets a moment too, should the drive have just come back.
        return bool(check.readable) and now - check.asked >= 1.0

    _file_check = None

    def shows_wanted_file(self) -> bool:
        """The film asked for last is the one mpv is in; its place on the time axis can be believed."""
        return not self.transport.waiting('load') and (self._load_entry is None or self._loaded_entry == self._load_entry)

    def at_rest(self) -> bool:
        """mpv has done what it was asked, as far as it says: nothing is opening, seeking or under way."""
        return ((self._load_entry is None or self._loaded_entry == self._load_entry)
                and not self.transport.waiting() and not self.observed_properties().get('seeking'))

    @property
    def exit_code(self) -> int | None:
        """The child's exit status once it has exited; None before that."""
        process = self._process
        return None if process is None else process.poll()

    def source_alive(self, *, max_silence_s: float = 5.0) -> bool:
        """True while the child lives AND the IPC pipe still answers.

        A wedged process (lost D3D device, blocked core) keeps ``running``
        True while every exchange times out. The actor heartbeat exchanges
        every 75 ms, so a healthy pipe never approaches the silence budget.
        """
        if not self.running or self._actor is None:
            return False
        actor = self._actor
        if not actor._thread.is_alive() or actor.recovery_exhausted():
            return False
        return (actor._busy_since is not None or actor._starting
                or not actor._degraded and actor.seconds_since_exchange() <= max_silence_s)

    @property
    def source_epoch(self) -> int:
        return self._source_epoch

    def _advance_source_epoch(self, generation: int) -> None:
        self._source_epoch = max(self._source_epoch, int(generation))

    def start(self, window_id: int, *, log_path: str = "") -> None:
        if self.running:
            return
        self._pipe_path = _ipc_pipe_name()
        if log_path:
            path = Path(log_path)
            log_path = str(path.with_name(path.stem+'-'+self.instance_id[:10]+path.suffix))
        self._log_path = str(log_path)
        self._decode_guard = None
        graphics = None
        if sys.platform == "win32":
            from .mpv_graphics import adapter, remembered
            self.graphics_adapter = adapter()
            if self.graphics_level is None:
                self.graphics_level = remembered(self.graphics_adapter)
            graphics = self.graphics_adapter[0], self.graphics_level
            if self.graphics_level == 0 and log_path and not os.environ.get('TWOBYTEASR_DIAGNOSTIC_HWDEC'):
                from .mpv_decode_guard import DecodeGuard
                self._decode_guard = DecodeGuard(log_path)
        from .mpv_motion import script_path as motion_script_path
        motion_script = motion_script_path()
        self.motion_script_loaded = motion_script is not None
        self.motion_table_active = False
        args = mpv_startup_arguments(
            self.executable, window_id, self._pipe_path, log_path=log_path,
            scripts=() if motion_script is None else (motion_script,), graphics=graphics,
        )
        from .owned_frames import Frames, enabled
        self._retire_frame_mapping()
        self.owned_frames = Frames() if enabled() and window_id else None
        try:
            if self.owned_frames:
                args = self.owned_frames.command(args, log_path)
            with _without_system_error_boxes():
                self._process = popen_hidden_subprocess(
                    args,
                    purpose="mpv studio preview",
                    ends_with_program=True,     # a hung one does not notice that its window is gone
                    process_factory=self._process_factory,
                    env=mpv_environment(),
                    cwd=str(self.executable.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except BaseException:
            self._retire_frame_mapping()
            if os.name != "nt":
                cleanup_unix_ipc(self._pipe_path)
            raise
        self._actor = _MpvCommandActor(self)

    def _send_ticket(self, command: Iterable[Any], late) -> dict[str, Any]:
        """``late`` is called with the reply should it come after this gave it up, if the command still counts."""
        actor = self._actor
        if actor is None:
            return self._send(command)
        actor._active_late = late
        try:
            return self._send(command)
        finally:
            actor._active_late = None

    def _send(self, command: Iterable[Any], timeout: float = 2.0) -> dict[str, Any]:
        if not self.running:
            if self._actor is not None:
                self._actor.mark_degraded("mpv process exited")
            raise RuntimeError("mpv is not running")
        values = list(command)
        from ..diagnostics.event_log import emit
        if values and (values[0] in {"loadfile","seek","stop","frame-step","frame-back-step"} or
                       values[0] in {"set","set_property"} and len(values)>1 and values[1] in {"pause","speed","mute"}):
            import inspect
            emit("player.command", result="started", source=inspect.currentframe().f_back.f_code.co_name,
                 command_id=values[0], property_id=values[1] if values[0] in {"set","set_property"} else None,
                 value=values[2] if values[0] in {"set","set_property"} and len(values)>2 else None,
                 source_seconds=values[1] if values[0]=="seek" else None,
                 media_path=values[1] if values[0]=="loadfile" else None,
                 player_pid=getattr(self._process,"pid",None), source_epoch=getattr(self,"_source_epoch",None))
        actor = self._actor
        if actor is None:
            # start() always creates the actor; only a half-constructed
            # controller (tests) can get here.
            raise RuntimeError("mpv actor is not running")
        started = time.perf_counter()
        try:
            def perform():
                frames = getattr(self, 'owned_frames', None)
                if frames and values[0] in ('loadfile', 'seek'):
                    epoch = frames.begin()
                    # Serialize the fence and command on the existing actor connection.
                    actor.exchange(['script-message', 'studio-frame-epoch', str(epoch)], timeout=timeout)
                if values[:1] == ['loadfile']:
                    actor._observation_media_epoch = self._subtitle_binding_epoch
                if values[0] in ('loadfile', 'stop') and self._open_entry is not None and self._leaving_since is None:
                    self._leaving_since = time.perf_counter()
                return actor.exchange(values, timeout=timeout)
            return actor.call(perform, timeout)
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            if elapsed >= 20:
                from ..diagnostics.editor_diagnostics import record
                record("MPV_COMMAND", command=str(values[0]), duration_ms=round(elapsed, 3),
                       gui_thread=threading.current_thread() is threading.main_thread())

    def _post(
        self,
        callback: Callable[[], Any],
        *,
        coalesce_key: str,
        foreground: bool = False,
        deferred: bool = False,
        on_discard=None,
        any_media: bool = False,
        ticket=None,
        load_target=None,
    ) -> bool:
        """Run ``callback`` on the player's thread while it is about the film it was asked for; with ``any_media``
        also after the next film began to load."""
        from ..diagnostics.event_log import context, current_context
        submitted_context = current_context()
        actor = self._actor
        media_epoch = self._subtitle_binding_epoch
        original_callback = callback
        if ticket is None and coalesce_key in {'loadfile', 'pause', 'speed', 'frame-step'}:
            kind = coalesce_key
            if kind == 'loadfile':
                kind = 'load' if self._subtitle_media_path else 'clear'
            ticket = self.transport.issue(kind, self.source_epoch, target_seconds=load_target)
        if ticket is not None:
            original_discard = on_discard
            def on_discard():
                self.transport.finish(ticket, 'cancelled')
                if original_discard is not None:
                    original_discard()

        def callback():
            if (self._actor is not actor or media_epoch != self._subtitle_binding_epoch and not any_media
                    or ticket is not None and not self.transport.current(ticket)):
                if on_discard is not None:
                    on_discard()
                return None
            with context(**submitted_context):
                try:
                    if ticket is not None and isinstance(actor, _MpvCommandActor):
                        actor._active_ticket = ticket
                    result = original_callback()
                    if ticket is not None and result is not _WAITING_FOR_FILE:
                        self.transport.finish(ticket, 'completed')
                    return result
                except _RetiredPlayerCommand:
                    if on_discard is not None:
                        on_discard()
                    return None
                except (OSError, RuntimeError, ValueError) as exc:
                    from ..diagnostics.event_log import emit
                    if ticket is not None:
                        self.transport.finish(ticket, 'timeout' if isinstance(exc, MpvIPCTimeoutError) else 'failed')
                    if media_epoch == self._subtitle_binding_epoch:
                        self._last_async_failure = dict(media_epoch=media_epoch,
                            category=ipc_error_category(exc), command_id=coalesce_key)
                    emit('player.async_failed', module='mpv', result='failed',
                         instance_id=self.instance_id, media_epoch=media_epoch,
                         error_code=ipc_error_category(exc), command_id=coalesce_key)
                    raise
                finally:
                    if ticket is not None and isinstance(actor, _MpvCommandActor):
                        actor._active_ticket = None
        if actor is None:
            if on_discard is not None: on_discard()
            return False
        if not self.running:
            actor.mark_degraded("mpv process exited")
            if on_discard is not None: on_discard()
            return False
        return actor.post(
            callback,
            coalesce_key=coalesce_key,
            foreground=foreground,
            deferred=deferred,
            on_discard=on_discard,
        )

    def _observations_valid(self):
        actor = self._actor
        return (actor is not None and self.running and not getattr(actor, '_degraded', False)
                and getattr(actor, '_observation_media_epoch', self._subtitle_binding_epoch) == self._subtitle_binding_epoch)

    def observed_property(self, name: str, default: Any = None) -> Any:
        actor = self._actor
        return actor.property(name, default) if self._observations_valid() else default

    def observed_properties(self) -> dict[str, Any]:
        actor = self._actor
        return actor.properties() if self._observations_valid() else {}

    def observed_position(self) -> dict[str, Any]:
        actor = self._actor
        return actor.position_observation() if self._observations_valid() else {
            "source": "unobserved",
            "source_generation": 0,
            "actor_sequence": 0,
            "observed_monotonic_ts": time.monotonic(),
            "position": None,
        }

    def observed_frame(self) -> dict[str, Any]:
        actor = self._actor
        return actor.frame_observation() if self._observations_valid() else {'status': 'transport_or_media_invalid'}

    def set_first_picture(self, media_path, seconds: float | None) -> None:
        """Record where a source's first video picture sits on mpv's clock.

        mpv rebases time to the container start (``demuxer-start-time``) and
        exposes no stream start, so the probe's video start minus container
        start is the earliest position an exact seek can land on.
        """
        key = os.path.normcase(os.path.abspath(str(media_path)))
        if seconds is None:
            self._first_pictures.pop(key, None)
        else:
            self._first_pictures[key] = max(0.0, float(seconds))

    def first_picture_seconds(self, media_path) -> float | None:
        if not media_path:
            return None
        return self._first_pictures.get(os.path.normcase(os.path.abspath(str(media_path))))

    def _record_visual_applied(self, target: str | int, visible: bool) -> None:
        """Record compositor state only after mpv acknowledges the mutation."""
        with self._visual_apply_lock:
            self._visual_apply_sequence += 1
            acknowledged_at = time.perf_counter()
            state = {
                "visible": bool(visible),
                "sequence": self._visual_apply_sequence,
                "monotonic": acknowledged_at,
                "perf_counter": acknowledged_at,
            }
            if target == "subtitle":
                self._visual_applied["subtitle"] = state
            else:
                self._visual_applied["overlays"][int(target)] = state

    def _offer_overlay(self, overlay: int) -> None:
        with self._visual_apply_lock:
            self._overlay_offered[overlay] = self._overlay_offered.get(overlay, 0) + 1

    def overlay_may_show(self, overlay_id: int) -> bool:
        """False only when every picture ever handed to this slot was removed.

        Counted when a picture is queued, not when mpv acknowledges it: a
        publisher thread may be waiting for that acknowledgement right now,
        and skipping the remove then would leave its picture on screen.
        """
        overlay = int(overlay_id)
        with self._visual_apply_lock:
            return (self._overlay_offered.get(overlay, 0) > self._overlay_cleared.get(overlay, 0)
                    or bool(self._visual_applied["overlays"].get(overlay, {}).get("visible")))

    def applied_visual_state(self) -> dict[str, Any]:
        """Return acknowledged subtitle/overlay state for ownership evidence."""
        with self._visual_apply_lock:
            return {
                "sequence": self._visual_apply_sequence,
                "subtitle": dict(self._visual_applied["subtitle"]),
                "overlays": {
                    int(overlay_id): dict(state)
                    for overlay_id, state in self._visual_applied["overlays"].items()
                },
            }

    def applied_seek_state(self) -> dict[str, Any]:
        with self._seek_apply_lock:
            return dict(self._seek_applied)

    def actor_status(self) -> dict[str, Any]:
        actor = self._actor
        if actor is not None:
            guard = self._decode_guard
            return dict(actor.status(), transport=self.transport.status(),
                        software_rebinds=guard.count if guard is not None else 0,
                        last_software_rebind_epoch=guard.last_epoch if guard is not None else None)
        return {
            "transport": self.transport.status(),
            "degraded": not self.running,
            "reconnect_attempts": 0,
            "last_error": "mpv actor unavailable",
            "thread_alive": False,
            "pipe_open": False,
        }

    def recovery_diagnostics(self):
        """Bounded metadata, collected by the recovery worker before shutdown.

        Raw native logs remain local. Only closed-vocabulary error categories
        from their tail enter the privacy-filtered event bundle.
        """
        snapshot = dict(actor=self.actor_status(), instance_id=self.instance_id,
                        player_pid=getattr(self._process, 'pid', None))
        try:
            import psutil
            process = psutil.Process(self._process.pid)
            snapshot['resources'] = dict(threads=process.num_threads(), handles=process.num_handles(),
                                         rss_bytes=process.memory_info().rss)
        except Exception:
            snapshot['resources_unavailable'] = True
        path = getattr(self, '_log_path', '')
        if path:
            snapshot['native_log_path'] = path
            try:
                with open(path, 'rb') as stream:
                    stream.seek(0, 2)
                    size = stream.tell()
                    stream.seek(max(0, size-8192))
                    tail = stream.read(8192).decode('utf8', errors='replace').lower()
                snapshot['native_log_bytes'] = size
                snapshot['native_tail_categories'] = {name+'_count': tail.count(token) for name, token in (
                    ('device_removed', 'device removed'), ('device_lost', 'device lost'),
                    ('d3d11', 'd3d11'), ('hardware_decode', 'hwdec'), ('decode_error', 'decode error'),
                    ('file_error', 'failed to open'), ('error', 'error')) if token in tail}
            except OSError:
                snapshot['native_tail_unavailable'] = True
        return snapshot

    def requested_speed(self):
        with self._desired_lock:
            command = self._desired_commands.get('speed')
            return float(command[-1]) if command else None

    def current_speed(self):
        """What it plays at, or will as soon as it reads the last command. mpv names a value only when it changes."""
        wished = self.requested_speed()
        if wished is not None and self.transport.waiting('speed'):
            return wished
        actor = self._actor
        known = getattr(actor, '_standing', {}).get('speed')
        return float(known or wished or 1.0)

    def requested_volume(self):
        with self._desired_lock:
            command = self._desired_commands.get('volume')
            return float(command[-1]) if command else None

    def requested_pause(self):
        with self._desired_lock:
            command = self._desired_commands.get('pause')
            return bool(command[-1]) if command else None

    def _remember_desired(self, key: str, command: Iterable[Any]) -> None:
        with self._desired_lock:
            self._desired_commands[str(key)] = list(command)

    # Only transport-neutral state is safe to replay after an IPC reconnect:
    # the mpv process kept its media and position, so replaying a remembered
    # seek/loadfile would yank playback back to a stale target (one source of
    # the packaged-EXE backward-seek loop). Seek, subtitle-file, and overlay
    # commands are therefore never stored here — only the keys below are
    # replayed by _restore_desired_state.
    _REPLAYABLE_DESIRED_KEYS = frozenset({
        "pause", "speed", "volume", "audio-output", "subtitle-visibility",
        "preview-scale",
    })

    def _restore_desired_state(self, actor: _MpvCommandActor, *, deadline=None) -> None:
        epoch = self._subtitle_binding_epoch
        with self._desired_lock:
            desired = tuple(self._desired_commands.items())
        for key, command in desired:
            if epoch != self._subtitle_binding_epoch:
                return
            if str(key) not in self._REPLAYABLE_DESIRED_KEYS:
                continue
            if key == 'pause' and not command[-1]:
                # The canvas owns resume and its PCM/frame gate. Reconnecting
                # the same child does not authorize an old unpause.
                continue
            try:
                remaining = .75 if deadline is None else min(.75, deadline - actor._player_time())
                if remaining <= 0:
                    raise MpvIPCTimeoutError('mpv desired-state restore timed out')
                actor._exchange_on_pipe(command, timeout=remaining)
            except MpvCommandError:
                # Desired state can contain media-dependent commands. At EOF
                # they may be temporarily invalid, but they must not abort
                # reconnection or block speed/pause state.
                continue

    def post_seek(
        self,
        seconds: float,
        *,
        accurate: bool = True,
        generation: int = 0,
        source_out_ms: int | None = None,
        _ticket=None,
    ) -> bool:
        mode = "absolute+exact" if accurate else "absolute+keyframes"
        target = max(0.0, float(seconds))
        command = ["seek", target, mode]
        epoch = self._subtitle_binding_epoch
        if generation and int(generation) < self.source_epoch:
            return False
        generation = max(int(generation), self.source_epoch)
        self._advance_source_epoch(generation)
        ticket = _ticket or self.transport.issue('seek', generation, target_seconds=target,
                                                  source_out_ms=source_out_ms)
        if not self.transport.current(ticket):
            return False
        if _ticket is not None:
            self.transport.file_open(_ticket)
        self._gap_prepared = None
        sent = self._seek_sent = threading.Event()
        limited = source_out_ms is not None and self._subtitle_media_ready
        end_ms = None if source_out_ms == NO_END else source_out_ms
        limit_key = (epoch, end_ms)
        if limited:
            self._source_out_request = limit_key
            self._source_out_epoch = epoch
        def discard_limit():
            # A replacement may request the same end on the same file.
            # Only release the reservation made by this particular seek.
            if limited and getattr(self, '_source_out_request', None) is limit_key:
                self._source_out_request = None

        def applied(_reply=None):
            with self._seek_apply_lock:
                if epoch != self._subtitle_binding_epoch or generation != self.source_epoch:
                    return False
                self._seek_applied = {
                    "generation": int(generation),
                    "target": target,
                    "command_id": ticket.command_id,
                    "revision": ticket.revision,
                    "perf_counter": time.perf_counter(),
                }
            return True

        def perform_seek() -> dict[str, Any]:
            if epoch != self._subtitle_binding_epoch or generation < self.source_epoch:
                return {}
            if self._subtitle_media_path and not self._subtitle_media_ready:
                self._pending_media_seek = (epoch, target, bool(accurate), generation, ticket, source_out_ms)
                self.transport.wait_for_file(ticket)
                return _WAITING_FOR_FILE
            actor = self._actor
            if actor is not None:
                actor.begin_seek(generation, target)
            # 2026-09-02 修复（EOF 二段）：EOF 后 mpv 停机（eof-reached），直接 seek 有时
            # 不出新帧（画面停在最后帧/黑屏）。先暂停再 seek，并强制步进一帧。
            # 注意 ``set`` 命令只接受字符串值（JSON 布尔会被 mpv 拒收并抛
            # MpvCommandError，把后面的 seek 一起吞掉）——恢复分支必须用
            # ``set_property`` 且不得让辅助命令的失败中断主 seek。
            eof = False
            try:
                eof = bool(actor.properties().get("eof-reached")) if actor is not None else False
            except Exception:
                eof = False
            if limited:
                # Pause, move the file-local out-point and seek as a single
                # actor request. Otherwise mpv can either display deleted
                # frames or park at the previous file-local EOF.
                try:
                    self._send(["set_property","pause",True])
                    if getattr(self, '_source_out_applied', None) != limit_key:
                        self._send(self._source_out_command(end_ms))
                        self._source_out_applied = limit_key
                except (OSError,RuntimeError,ValueError):
                    self._source_out_applied = None
                    discard_limit()
                    raise
            elif eof:
                try:
                    self._send(["set_property", "pause", True])
                except Exception:
                    pass
            if not self.transport.current(ticket):
                return {}
            result = self._send_ticket(command, applied)
            sent.set()
            if not self.transport.current(ticket):
                return {}
            if eof and not limited:
                try:
                    self._send(["frame-step"])
                except Exception:
                    pass
            return result if self.transport.current(ticket) and applied() else {}

        return self._post(
            perform_seek,
            ticket=ticket,
            coalesce_key="seek",
            on_discard=discard_limit,
        )

    def let_seek_go(self, seconds=.006):
        """Lend the interpreter to the player's thread until the last seek is with the player.

        A window busy with an edit takes the interpreter back at every reply
        that thread waits for: the seek then left 15 to 30 ms after it was
        posted, all of it standstill. Not answering in time changes nothing.
        """
        sent = getattr(self, '_seek_sent', None)
        actor = self._actor
        return bool(sent is not None and actor is not None and not actor.is_actor_thread() and sent.wait(seconds))

    def _load_output_options(self, options=None, source_audio_stream=None):
        """Read last user intent at execution, not at queued-load creation."""
        value = dict(options or {})
        with self._desired_lock:
            desired = dict(self._desired_commands)
        audio = desired.get('audio-output')
        if audio:
            value['aid'] = 'no' if audio[-1] == 'no' else (str(int(source_audio_stream)+1) if source_audio_stream is not None else str(audio[-1]))
        elif source_audio_stream is not None:
            value['aid'] = str(int(source_audio_stream)+1)
        for key, option in (('volume', 'volume'), ('pause', 'pause')):
            command = desired.get(key)
            if command:
                raw = command[-1]
                value[option] = ('yes' if raw else 'no') if isinstance(raw, bool) else str(raw)
        return value

    def post_load(self, media_path: str | os.PathLike[str]) -> bool:
        target = os.path.abspath(os.fspath(media_path))
        self._begin_subtitle_media(target)
        epoch = self._subtitle_binding_epoch
        def perform_load():
            if epoch != self._subtitle_binding_epoch:
                return None
            result = self._send_ticket(['loadfile', target, 'replace', -1,
                                        self._load_output_options(seek_margin.option(target))],
                                       self._load_accepted)
            self._load_accepted(result)
            return result
        return self._post(
            perform_load,
            coalesce_key="loadfile",
            foreground=True,
        )

    def post_load_at(
        self,
        media_path: str | os.PathLike[str],
        seconds: float,
        *,
        generation: int,
        paused: bool | None = None,
        keep_paused: bool | None = None,
        source_audio_stream: int | None = None,
        streaming: bool = False,
        stream_audio: bool = False,
        subtitle_delay: float = 0.,
    ) -> bool:
        """Load a new source at its mapped time in one mpv command.

        A separate ``loadfile`` followed by ``seek`` races mpv's asynchronous
        file initialization. The seek can be rejected before ``file-loaded``
        and leave PlaybackClock waiting forever for an acknowledgement.

        ``paused`` holds the file now playing as well. ``keep_paused`` is what
        the user last asked for, whose own command this load may overtake.
        """

        if streaming:
            import re
            source = os.fspath(media_path)
            if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}/[a-f0-9]{48}', source):
                raise ValueError('invalid local preview stream')
        else:
            source = os.path.abspath(os.fspath(media_path))
        self._begin_subtitle_media(source)
        epoch = self._subtitle_binding_epoch
        target = max(0.0, float(seconds))
        generation = max(int(generation), self.source_epoch)
        self._advance_source_epoch(generation)
        command = [
            "loadfile",
            source,
            "replace",
            -1,
            ({'cache': 'yes', 'cache-secs': '1.2', 'demuxer-readahead-secs': '1.0',
              'cache-pause': 'no', 'force-seekable': 'no',
              'sub-delay': f'{subtitle_delay:.6f}'} if streaming else {"start": f"{target:.6f}"}),
        ]
        if not streaming and source.lower().endswith('.edl'):
            # Decode across the next GOP while the VO presents queued pictures.
            # File-local: editing a normal source retains low-latency seeks.
            command[-1].update({'vd-queue-enable': 'yes', 'vd-queue-max-samples': '12',
                                'vd-queue-max-bytes': '192MiB', 'vd-queue-max-secs': '0.20',
                                'hwdec-extra-frames': '14'})
            from . import card_pressure
            if card_pressure.current().memory_short:
                # Ten 4K surfaces are 120 MB a full card would have to evict.
                # The next load on a card with room reads ahead as usual.
                command[-1].update({'vd-queue-max-samples': '4', 'vd-queue-max-bytes': '64MiB',
                                    'hwdec-extra-frames': '6'})
        if paused is not None:
            self._remember_desired('pause', ['set_property', 'pause', bool(paused)])
        elif keep_paused is not None:
            self._remember_desired('pause', ['set_property', 'pause', bool(keep_paused)])
        if source_audio_stream is not None:
            command[-1].update(aid=str(int(source_audio_stream) + 1), sid='no', pause='yes')

        def applied(reply):
            with self._seek_apply_lock:
                if epoch != self._subtitle_binding_epoch or generation != self.source_epoch:
                    return False
                self._load_accepted(reply)
                self._seek_applied = {
                    "generation": int(generation),
                    "target": target,
                    "perf_counter": time.perf_counter(),
                    "command": "loadfile-start",
                }
            return True

        def perform_load_at() -> dict[str, Any]:
            if epoch != self._subtitle_binding_epoch:
                return {}
            actor = self._actor
            if actor is not None:
                actor.begin_seek(generation, target)
            if paused is not None:
                self._clear_owned_overlays()
                self._send(['set_property', 'pause', bool(paused)])
            if epoch != self._subtitle_binding_epoch:
                return {}
            command[-1] = self._load_output_options(
                command[-1] if streaming else {**command[-1], **seek_margin.option(source)}, source_audio_stream)
            if streaming:
                # Choose the single PCM lane as part of the new source load.
                # A preceding aid property change applies to the retiring file.
                command[-1]['aid'] = '1' if stream_audio else 'no'
            result = self._send_ticket(command, applied)
            ticket = getattr(actor, '_active_ticket', None)
            if ticket is not None and not self.transport.current(ticket) or not applied(result):
                return {}
            return result

        return self._post(
            perform_load_at,
            load_target=target,
            coalesce_key="loadfile",
            foreground=True,
        )

    def post_clear_media(self) -> bool:
        self._begin_subtitle_media('')
        self._desired_subtitle_path = ''
        epoch = self._subtitle_binding_epoch
        masked, self._video_masked = getattr(self, '_video_masked', False), False
        def clear():
            if epoch != self._subtitle_binding_epoch:
                return None
            self._clear_owned_overlays()
            if masked:
                self._send_video_mask(False)
            return self._send(['stop'])
        return self._post(
            clear,
            coalesce_key="loadfile",
            foreground=True,
        )

    # Video equalizer at -100/-100 renders black on gpu-next without touching
    # the decoder; OSD overlays (captions, compositor layers) draw on top.
    def _send_video_mask(self, masked: bool) -> None:
        value = -100 if masked else 0
        for name in ('brightness', 'contrast'):
            self._send(['set_property', name, value])

    def post_park_media(self) -> bool:
        """Timeline gap keep-alive: keep the file and decoder, show black.

        2026-12-06: ``stop`` in a gap unloaded the file and the hardware
        decoder. Leaving the gap cost a full loadfile (968 ms in the user's
        log) and a deferred rebind left the preview an empty gray surface.
        Paused + black keeps the demuxer/decoder warm for a plain seek.
        """
        if not self._subtitle_media_path or not self._subtitle_media_ready:
            return False
        epoch = self._subtitle_binding_epoch
        self._video_masked = True
        self._gap_prepared = None
        self._remember_desired('pause', ['set_property', 'pause', True])

        def park():
            if epoch != self._subtitle_binding_epoch:
                return None
            self._clear_owned_overlays()
            self._send(['set_property', 'pause', True])
            self._send_video_mask(True)
            return {}
        return self._post(park, coalesce_key='loadfile', foreground=True)

    #: A prepared picture serves an exit at most this far past its own time:
    #: the project clock ticks every 16 ms, so the exit is a little late.
    GAP_PREPARED_WINDOW_S = 0.034

    def post_prepare_gap_exit(self, seconds: float) -> bool:
        """Decode the picture after the gap while the parked file is hidden.

        2026-12-07: an exact seek costs 120-150 ms of decoding. A gap knows
        its next clip in advance, so that work is done under the black mask
        and the exit only lifts the mask and unpauses.
        """
        if (not getattr(self, '_video_masked', False) or not self._subtitle_media_path or not self._subtitle_media_ready
                or self._actor is None):
            return False
        target = max(0.0, float(seconds))
        prepared = {'target': target, 'sent': False, 'started': False, 'ready': False, 'connection': None}
        self._gap_prepared = prepared

        def prepare():
            actor = self._actor
            if self._gap_prepared is not prepared or actor is None:
                return None  # the gap ended, or another clip is next now
            prepared['connection'] = actor._connection_generation
            reply = self._send(['seek', target, 'absolute+exact'])
            prepared['sent'] = True
            return reply
        # Not foreground: must stay behind the park command posted just before.
        return self._post(prepare, coalesce_key='gap-prepare')

    def _take_gap_prepared(self, target: float) -> dict[str, Any] | None:
        prepared, self._gap_prepared = self._gap_prepared, None
        actor = self._actor
        if (prepared is None or actor is None or not prepared['ready']
                or prepared['connection'] != actor._connection_generation
                or not -0.001 <= target - prepared['target'] <= self.GAP_PREPARED_WINDOW_S):
            return None
        return prepared

    def post_unpark_at(self, seconds: float, *, generation: int, paused: bool) -> bool:
        """Leave a gap on the still-loaded file: no loadfile, and no seek
        either when the first picture was already decoded during the gap."""
        if not self._subtitle_media_path or not self._subtitle_media_ready:
            return False
        epoch = self._subtitle_binding_epoch
        target = max(0.0, float(seconds))
        generation = max(int(generation), self.source_epoch)
        self._advance_source_epoch(generation)
        self._remember_desired('pause', ['set_property', 'pause', bool(paused)])
        prepared = self._take_gap_prepared(target)
        if paused and prepared is not None and target != prepared['target']:
            # The running handover allowance may span two 60 fps pictures.
            # A paused frame must land at the exact requested position.
            prepared = None
        if prepared is not None:
            self._video_masked = False  # lifted by the same actor request below

        def unpark() -> dict[str, Any]:
            if epoch != self._subtitle_binding_epoch:
                return {}
            actor = self._actor
            if prepared is not None and actor is not None:
                return self._show_prepared_picture(actor, prepared['target'], generation, paused)
            if actor is not None:
                actor.begin_seek(generation, target)
            result = self._send(['seek', target, 'absolute+exact'])
            self._send(['set_property', 'pause', bool(paused)])
            with self._seek_apply_lock:
                self._seek_applied = {
                    "generation": int(generation),
                    "target": target,
                    "perf_counter": time.perf_counter(),
                    "command": "unpark-seek",
                }
            return result
        return self._post(unpark, coalesce_key='loadfile', foreground=True)

    def _show_prepared_picture(self, actor, target: float, generation: int, paused: bool) -> dict[str, Any]:
        actor.begin_seek(generation, target)
        # This seek already ran and finished during the gap; no further
        # 'playback-restart' will arrive to say so.
        actor._seek_reply_due = None
        actor._seek_event_generation = actor._seek_completed_generation = actor._source_generation
        self._send_video_mask(False)
        result = self._send(['set_property', 'pause', bool(paused)])
        with self._seek_apply_lock:
            self._seek_applied = {
                "generation": int(generation),
                "target": target,
                "perf_counter": time.perf_counter(),
                "command": "unpark-prepared",
            }
        actor._remember_property('pause', bool(paused), source='gap_prepared')
        position = self._send(['get_property', 'time-pos']).get('data')
        if position is not None:
            actor._remember_property('time-pos', position, source='gap_prepared')
        actor._queue_frame_witness()
        return result

    def post_set_video_masked(self, masked: bool) -> bool:
        value = bool(masked)
        self._video_masked = value
        return self._post(lambda: self._send_video_mask(value),
                          coalesce_key='video-mask', foreground=True)

    def post_failure_park(self) -> bool:
        # _post fences both the actor instance and the media epoch. This
        # dedicated key carries no queue deadline: the final pause must run
        # after an already-sent unpause, even if the decoder took seconds.
        command = ['set_property', 'pause', True]
        self._remember_desired('pause', command)
        return self._post(lambda: self._send(command), coalesce_key='failure-park', foreground=True)

    def post_set_paused(self, paused: bool, *, position_seconds: float | None = None) -> bool:
        value = bool(paused)
        command = ["set_property", "pause", value]
        media = self._subtitle_binding_epoch
        source_epoch = self.source_epoch

        def perform() -> dict[str, Any]:
            # 2026-09-02 修复：EOF 停机态下解除暂停不会重启解码（黑屏无声）。
            # 播放请求时若已 eof：先回到当前显示位置（或片头）再播放。
            # 恢复命令用 set_property（set 只收字符串值，布尔会抛
            # MpvCommandError 并连带吞掉真正的主命令）。
            if not value:
                actor = self._actor
                eof = False
                try:
                    eof = actor is not None and actor.stands_at_end()
                except Exception:
                    eof = False
                if eof:
                    try:
                        position = float(
                            (actor.properties().get("time-pos") or 0.0)
                        )
                    except Exception:
                        position = 0.0
                    try:
                        self._send(["set_property", "pause", True])
                        self._send(["seek", max(0.0, position - 0.05), "absolute+exact"])
                    except Exception:
                        pass
            result = self._send_ticket(command, lambda _reply: self._post(hold_here, coalesce_key='pause-position'))
            hold_here()
            playback_mark("mpv_pause_applied",paused=value,source_epoch=self._source_epoch)
            return result

        def hold_here():
            # 2026-11-26 修复：离开工作台或重开工程时，stop/clear 之后才执行到
            # 这条暂停任务；mpv 已空载（idle-active），对齐 seek 必被拒绝
            # （command_rejected），整条暂停任务随之记成失败。没有已加载
            # 媒体就只设暂停，不再补 seek；下一次 loadfile 会自带起点。
            # 2026-12-23（诊断包：剪辑点换源后 1–55 毫秒内按暂停，seek 被拒绝）：
            # loadfile 会马上返回，文件还没打开，这时的 seek 必被拒绝，画面不会对齐到
            # 暂停的位置。与 post_seek 一样先记着，文件打开后补一次；已换成别的媒体就不补。
            if (value and position_seconds is not None and self._subtitle_media_path
                    and media == self._subtitle_binding_epoch and source_epoch == self.source_epoch):
                target = max(0., position_seconds)
                if self._subtitle_media_ready:
                    self._send(["seek", target, "absolute+exact"])
                elif not (self._pending_media_seek and self._pending_media_seek[0] == media):
                    self._pending_media_seek = (media, target, True, self.source_epoch)

        self._remember_desired("pause", command)
        return self._post(
            perform,
            coalesce_key="pause",
        )

    @staticmethod
    def _source_out_command(milliseconds):
        end = 'none' if milliseconds is None else f'{max(0, milliseconds * 1000 - 1) / 1_000_000:.6f}'
        return ['set_property','file-local-options/end',end]

    def post_source_out(self, milliseconds: int | None) -> bool:
        """Keep the decoder inside a half-open edit interval, even when Qt is busy."""
        epoch = self._subtitle_binding_epoch
        key = (epoch, milliseconds)
        pending = getattr(self, '_source_out_request', None)
        if pending == key:
            return True
        if milliseconds is None and getattr(self, '_source_out_epoch', None) != epoch:
            return True  # mpv resets file-local options on loadfile.
        self._source_out_request = key
        self._source_out_epoch = epoch
        def discarded():
            if self._source_out_request is key:
                self._source_out_request = None
        def apply():
            if epoch != self._subtitle_binding_epoch or self._source_out_request != key:
                return {}
            try:
                result = self._send(self._source_out_command(milliseconds))
                self._source_out_applied = key
                return result
            except (OSError, RuntimeError, ValueError):
                self._source_out_applied = None
                discarded()
                raise
        # A queued out-point must never overtake a pause/seek at the same cut.
        accepted = self._post(apply, coalesce_key='source-out', on_discard=discarded)
        if not accepted:
            discarded()
        return accepted

    def post_set_speed(self, value: float) -> bool:
        actual = min(8.0, max(0.1, float(value)))
        command = ["set_property", "speed", actual]
        self._remember_desired("speed", command)
        return self._post(
            lambda: self._send_ticket(command, lambda _reply: None),
            coalesce_key="speed",
        )

    def post_video_geometry(self, geometry):
        """Post a single replaceable pan/scale job; IPC never waits on the GUI."""
        names = ('video-scale-x', 'video-scale-y', 'video-pan-x', 'video-pan-y')
        geometry = tuple(geometry)
        binding = self._subtitle_binding_epoch
        if (geometry == getattr(self, '_requested_geometry', (1., 1., 0., 0.))
                and getattr(self, '_geometry_binding', binding) == binding):
            return True
        def apply():
            for name, value in zip(names, geometry):
                self._send(['set_property', name, value])
        accepted = self._post(apply, coalesce_key='video-geometry')
        if accepted:
            self._requested_geometry = geometry
            self._geometry_binding = binding
        return accepted

    def post_motion_table(self, payload: str | None) -> bool:
        """Hand mpv's motion script a table of per-frame geometry (``None``: stop; mpv_motion).

        While a table is active mpv sets the four geometry properties itself on each
        frame; the next ``post_video_geometry`` after stopping always sends its values.
        """
        from .mpv_motion import SCRIPT_NAME
        if not getattr(self, 'motion_script_loaded', False):
            return False
        if payload is None and not getattr(self, 'motion_table_active', False):
            return True
        command = ['script-message-to', SCRIPT_NAME, 'off'] if payload is None else \
            ['script-message-to', SCRIPT_NAME, 'table', str(payload)]
        accepted = self._post(lambda: self._send(command), coalesce_key='video-motion-table')
        if accepted:
            self.motion_table_active = payload is not None
            self._requested_geometry = None   # mpv's values are the script's now
        return accepted

    def post_set_preview_scale(self, scale: float) -> bool:
        """Shrink decoded frames for a lighter preview (1, 0.5 or 0.25).

        The `vf` option survives loadfile; the filter suits the decoder mpv
        last reported, and Studio posts again when that decoder changes.
        """
        self._preview_scale_requested = preview_scale_value(scale)
        return self._post_video_filters()

    def post_set_redaction_filter(self, filters: str) -> bool:
        """2026-11-30: redaction boxes drawn on the playing source (``""`` = none).

        Studio builds the value with ``media.redaction.mpv_redaction_filter``;
        it runs ahead of the preview-scale filter in the same ``vf`` list.
        """
        filters = str(filters or "")
        if filters == getattr(self, "_redaction_filters", ""):
            return True
        self._redaction_filters = filters
        return self._post_video_filters()

    def _post_video_filters(self) -> bool:
        redaction = getattr(self, "_redaction_filters", "")
        scale = getattr(self, "_preview_scale_requested", 1.0)
        # The redaction graph downloads hardware frames, so a following
        # preview scale must be the software scaler, not d3d11vpp.
        hwdec = "no" if redaction else str(self.observed_property("hwdec-current", "") or "")
        value = ",".join(item for item in (redaction, preview_scale_filter(scale, hwdec=hwdec)) if item)
        command = ["set_property", "vf", value]
        self._remember_desired("preview-scale", command)
        return self._post(
            lambda: self._send(command),
            coalesce_key="preview-scale",
        )

    def post_set_volume(self, value: float) -> bool:
        actual = min(100.0, max(0.0, float(value)))
        command = ["set_property", "volume", actual]
        self._remember_desired("volume", command)
        return self._post(
            lambda: self._send(command),
            coalesce_key="volume",
        )

    def post_set_audio_enabled(self, enabled: bool) -> bool:
        """Enable or fully disable mpv audio decoding/output asynchronously."""

        value = "auto" if bool(enabled) else "no"
        command = ["set_property", "aid", value]
        self._remember_desired("audio-output", command)
        return self._post(
            lambda: self._send(command),
            coalesce_key="audio-output",
        )

    def post_subtitle_file(self, ass_path: str | os.PathLike[str], *, before_visibility: bool = False) -> bool:
        path = str(Path(ass_path).resolve())
        # Store this session's intent before a same-project proxy rebind can
        # advance the media epoch. Only clear_media clears subtitle ownership.
        self._desired_subtitle_path = path
        epoch = self._subtitle_binding_epoch
        def bind():
            if epoch != self._subtitle_binding_epoch:
                return
            # A foreground enable can otherwise overtake the replacement file
            # and flash the old, now-hidden track over still-visible captions.
            if before_visibility and self._subtitle_media_ready:
                self._send(["set_property", "sub-visibility", False])
            self.set_subtitle_file(path)
        return self._post(bind, coalesce_key="subtitle-file", foreground=before_visibility)

    def post_set_subtitle_visible(self, visible: bool) -> bool:
        value = bool(visible)
        # Store intent synchronously: a reconnect between post and execution
        # must still replay the latest visibility, not the previous one.
        command = ["set_property", "sub-visibility", value]
        self._subtitle_visible = value
        self._remember_desired("subtitle-visibility", command)
        return self._post(
            lambda: self.set_subtitle_visible(value),
            coalesce_key="subtitle-visibility",
            foreground=True,
        )

    def post_raw_overlay(
        self,
        overlay_id: int,
        path: str | os.PathLike[str],
        valid_when=None,
        on_applied=None,
        on_started=None,
        on_metrics=None,
        coalesce_key=None,
        **geometry: Any,
    ) -> bool:
        overlay = int(overlay_id)
        target = os.path.abspath(path)
        command: list[Any] = [
            "overlay-add", overlay, int(geometry["x"]), int(geometry["y"]),
            target, 0, str(geometry.get("pixel_format", "bgra")),
            max(1, int(geometry["width"])), max(1, int(geometry["height"])),
            max(4, int(geometry["stride"])),
        ]
        if geometry.get("display_width") is not None or geometry.get("display_height") is not None:
            command.extend([
                max(1, int(geometry.get("display_width") or geometry["width"])),
                max(1, int(geometry.get("display_height") or geometry["height"])),
            ])
        self._offer_overlay(overlay)
        media_epoch = self._subtitle_binding_epoch
        def publish():
            applied=False
            receipt=None
            try:
                boundary=getattr(self,'_caption_boundary_publisher',None)
                cue_id=geometry.get('cue_id')
                if (media_epoch != self._subtitle_binding_epoch or valid_when is not None and not valid_when()
                        or overlay!=SEEK_COVER_OVERLAY_ID and boundary is not None and cue_id and not boundary.allows(cue_id)):
                    # Too late to be shown. The remove it took the place of still has to happen, or the picture
                    # before it stands over the film for good (2026-12-23).
                    if (offered := self._overlay_owed.pop(overlay, None)) is not None:
                        self.remove_overlay(overlay, offered=offered)
                    return
                if on_started is not None:on_started()
                response = self._send(command)
                receipt = response.get('_ipc_poll_receipt') if isinstance(response, dict) else None
                self._overlay_owed.pop(overlay, None)
                self._record_visual_applied(overlay, True)
                applied=True
            except BaseException as error:
                receipt = getattr(error, '_ipc_poll_receipt', None)
                raise
            finally:
                try:
                    if on_metrics is not None:on_metrics(receipt)
                finally:
                    if on_applied is not None:on_applied(applied)
        def discarded():
            try:
                if on_metrics is not None:on_metrics(None)
            finally:
                if on_applied is not None:on_applied(False)
        return self._post(
            publish,
            coalesce_key=coalesce_key or f"overlay:{overlay}",
            foreground=overlay in {ADVANCED_OVERLAY_ID,SEEK_COVER_OVERLAY_ID},
            deferred=overlay not in {ADVANCED_OVERLAY_ID,SEEK_COVER_OVERLAY_ID},
            on_discard=discarded if on_applied is not None or on_metrics is not None else None,
            any_media=True,             # ``publish`` looks itself: after the next film it only does the owed remove
        )

    def post_remove_overlay(self, overlay_id: int, *, cue_id=None) -> bool:
        overlay = int(overlay_id)
        offered = self._overlay_offered.get(overlay, 0)
        media_epoch = self._subtitle_binding_epoch
        def remove_current():
            if media_epoch != self._subtitle_binding_epoch and offered != self._overlay_offered.get(overlay, 0):
                return          # the next film has handed this slot a picture since: that one replaces the old
            boundary=getattr(self,'_caption_boundary_publisher',None)
            if overlay!=SEEK_COVER_OVERLAY_ID and boundary is not None and cue_id and not boundary.allows(cue_id):return
            self.remove_overlay(overlay, offered=offered)
        return self._post(
            remove_current,
            coalesce_key=f"overlay:{overlay}",
            foreground=overlay in {ADVANCED_OVERLAY_ID,SEEK_COVER_OVERLAY_ID},
            deferred=overlay not in {ADVANCED_OVERLAY_ID,SEEK_COVER_OVERLAY_ID},
            # The canvas forgets the slot when it asks: dropped, the picture would stand on the next film for good.
            any_media=True,
            on_discard=lambda: self._overlay_owed.__setitem__(overlay, offered),
        )

    def load(self, media_path: str | os.PathLike[str]) -> None:
        source=os.path.abspath(os.fspath(media_path))
        self._begin_subtitle_media(source)
        self._send(["loadfile", source, "replace"])

    def _begin_subtitle_media(self, source):
        self._gap_prepared = None
        self._subtitle_binding_epoch += 1
        self.transport.bind(self._subtitle_binding_epoch, bool(source))
        self._subtitle_media_path = source
        self._subtitle_media_ready = False
        self._pending_media_seek = None
        self._load_entry = None
        self._studio_subtitle_sid = None
        self._studio_subtitle_path = ""
        self._desired_subtitle_path = ''
        with self._desired_lock:
            self._desired_commands.clear()
        self._last_async_failure = None
        self._last_media_failure = None
        self._needs_media_reload = False
        with self._seek_apply_lock:
            self._seek_applied = {}
        actor = self._actor
        if callable(getattr(actor, 'invalidate_observations', None)):
            actor.invalidate_observations('media_changed')

    def _clear_owned_overlays(self):
        for overlay in (VIDEO_OVERLAY_ID, ADVANCED_OVERLAY_ID, TRANSFORM_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID,
                        REDACTION_OVERLAY_ID):
            try:
                self._send(['overlay-remove', overlay])
            except MpvCommandError:
                pass  # Missing reserved slots are a valid, already empty state.

    def _subtitle_file_loaded(self):
        # Events are read during IPC exchanges. Queue work instead of nesting
        # another synchronous exchange inside the pipe reader.
        epoch = self._subtitle_binding_epoch
        source = self._subtitle_media_path
        def bind():
            if (epoch != self._subtitle_binding_epoch or not source
                    or self._load_entry is not None and self._loaded_entry != self._load_entry):
                return  # The file that opened was replaced meanwhile; its own event follows.
            actual = str(self.get_property('path', '') or '')
            if (epoch != self._subtitle_binding_epoch or not actual
                    or os.path.normcase(os.path.abspath(actual)) != os.path.normcase(os.path.abspath(source))):
                return
            self._subtitle_media_ready = True
            self._needs_media_reload = False
            actor=self._actor
            if actor is not None:
                actor._last_media_progress=dict(monotonic=time.monotonic(),media_epoch=epoch,
                    source_generation=self.source_epoch)
                actor._degraded=False
                actor._transport_failures=0
                actor._outage_started=None
                actor.mark_exchange_ok()
            pending=getattr(self,'_pending_media_seek',None)
            self._pending_media_seek=None
            if pending is not None and pending[0] == epoch and pending[3] == self.source_epoch:
                ticket, limit = pending[4:] if len(pending) > 4 else (None, None)
                if ticket is None or self.transport.current(ticket):
                    self.post_seek(pending[1], accurate=pending[2], generation=pending[3],
                                   source_out_ms=limit, _ticket=ticket)
            if self._desired_subtitle_path:
                self.set_subtitle_file(self._desired_subtitle_path)
        self._post(bind, coalesce_key='subtitle-media-ready')

    def set_subtitle_file(self, ass_path: str | os.PathLike[str]) -> None:
        path = str(Path(ass_path).resolve())
        self._desired_subtitle_path = path
        if not self._subtitle_media_ready:
            return
        epoch = self._subtitle_binding_epoch
        # mpv can discover sidecar subtitle files after loadfile even when an
        # earlier build omitted --sub-auto=no. Remove every external subtitle
        # track before attaching Studio's generated ASS; embedded tracks may
        # remain available, but are never selected in editable preview mode.
        try:
            tracks = self.get_property("track-list", [])
        except RuntimeError:
            tracks = []
        if epoch != self._subtitle_binding_epoch:
            return
        if isinstance(tracks, list):
            for track in tracks:
                if not isinstance(track, dict) or track.get("type") != "sub":
                    continue
                track_id = track.get("id")
                external = bool(
                    track.get("external")
                    or track.get("external-filename")
                )
                if external and track_id not in {None, False, "no"}:
                    self._send(["sub-remove", track_id])
        # Cached sid belongs to a previous load. A valid empty track-list is
        # authoritative; removing that unloaded id would abort the new sub-add.
        if epoch != self._subtitle_binding_epoch:
            return
        # Initialising libass for a header-only Studio preview can occupy
        # the sole player IPC actor for hundreds of milliseconds. Retire
        # the old external track above, but never attach an empty one.
        if path.lower().endswith('.ass'):
            try:
                with open(path, 'rb') as stream:
                    header = stream.read(4097)
            except OSError:
                header = b''
            if (len(header) <= 4096 and b'; Generated by 2ByteASR Subtitle Studio' in header
                    and b'[Events]' in header and b'dialogue:' not in header.lower()):
                if epoch == self._subtitle_binding_epoch:
                    self._send(['set_property', 'sid', 'no'])
                    self._studio_subtitle_sid = None
                    self._studio_subtitle_path = path
                return
        self._send(["sub-add", path, "select"])
        try:
            sid = self.get_property("sid")
        except RuntimeError:
            sid = None
        if epoch != self._subtitle_binding_epoch:
            return
        self._studio_subtitle_sid = sid if sid not in {False, "no"} else None
        self._studio_subtitle_path = path

    def set_subtitle_visible(self, visible: bool) -> None:
        value = bool(visible)
        self._subtitle_visible = value
        self._remember_desired(
            "subtitle-visibility", ["set_property", "sub-visibility", value]
        )
        self._send(["set_property", "sub-visibility", value])
        self._record_visual_applied("subtitle", value)

    def clear_media(self) -> None:
        """Enter mpv idle state without terminating or replacing the child."""
        # mpv's ``stop`` command stops playback *and clears the playlist*.
        # With --idle=yes the same process remains ready for Undo/restoration.
        # Extra pause/playlist-clear round trips made last-segment Delete wait
        # for three named-pipe responses with no additional state guarantee.
        self._begin_subtitle_media('')
        self._desired_subtitle_path = ''
        self._send(["stop"])
        self._studio_subtitle_sid = None
        self._studio_subtitle_path = ""

    def subtitle_diagnostics(self) -> dict[str, Any]:
        """Return debug state for the single Studio-owned subtitle track."""
        result: dict[str, Any] = {
            "studio_subtitle_sid": self._studio_subtitle_sid,
            "studio_subtitle_path": self._studio_subtitle_path,
            "subtitle_visible": self._subtitle_visible,
        }
        for name in ("sid", "track-list"):
            try:
                result[name] = self.get_property(name)
            except RuntimeError as exc:
                result[name] = f"unavailable: {exc}"
        return result

    def set_paused(self, paused: bool) -> None:
        self._send(["set_property", "pause", bool(paused)])

    def seek(self, seconds: float, *, accurate: bool = True) -> None:
        mode = "absolute+exact" if accurate else "absolute+keyframes"
        self._send(["seek", max(0.0, float(seconds)), mode])

    def frame_step(self, backwards: bool = False) -> None:
        self._send(["frame-back-step" if backwards else "frame-step"])

    def post_frame_step(self, backwards=False, *, intent):
        """One cancellable actor request; a held key never builds a FIFO."""
        def perform():
            if intent.get('cancelled'):
                return
            # Pause acknowledgement can precede its cached time-pos event.
            # Read the paused frame in the actor before issuing a step.
            baseline=self._send(['get_property','time-pos']).get('data')
            if intent.get('cancelled') or intent.get('source_epoch',self.source_epoch)!=self.source_epoch:
                return
            if baseline is None:
                intent['error']='frame position unavailable'
                return
            observation = self.observed_position()
            intent.update(started=True, baseline_sequence=int(observation.get('actor_sequence', 0)),
                source_generation=int(observation.get('source_generation', 0)),
                baseline_position=float(baseline))
            try:
                self.frame_step(backwards)
            except (OSError, RuntimeError, ValueError) as exc:
                intent['error'] = str(exc)
                raise
        # Stay behind a queued pause. Jumping ahead lets its hold-position
        # seek run after frame-step and restore the previous picture.
        return self._post(perform, coalesce_key='frame-step', foreground=False,
            on_discard=lambda: intent.update(cancelled=True))

    def set_volume(self, value: float) -> None:
        self._send(["set_property", "volume", min(100.0, max(0.0, float(value)))])

    def set_audio_enabled(self, enabled: bool) -> None:
        self._send(["set_property", "aid", "auto" if bool(enabled) else "no"])

    def set_speed(self, value: float) -> None:
        self._send(["set_property", "speed", min(8.0, max(0.1, float(value)))])

    def redraw(self) -> None:
        """Draw the current picture again at the window's present size (2026-11-23).

        A paused picture was left at its old size after Studio resized the video window (a side
        panel opened or closed): a crop of the larger frame, or a small one in the corner. A
        change of video-zoom makes mpv render again; the first step is far below a pixel and
        the second puts it back (the app sets video-zoom nowhere else)."""
        def redraw_frame():
            self._send(["set_property", "video-zoom", 0.0001])
            self._send(["set_property", "video-zoom", 0.0])

        self._post(redraw_frame, coalesce_key="resize-redraw", deferred=True)

    def set_raw_overlay(
        self,
        overlay_id: int,
        path: str | os.PathLike[str],
        *,
        x: int,
        y: int,
        width: int,
        height: int,
        stride: int,
        display_width: int | None = None,
        display_height: int | None = None,
        pixel_format: str = "bgra",
    ) -> None:
        """Publish one raw bitmap inside mpv's own D3D composition plane.

        Qt alien children cannot reliably paint above an externally rendered
        native ``--wid`` surface on Windows.  The Studio still owns the visual
        and interaction widgets; this command only carries their pixels across
        that native composition boundary.
        """
        command: list[Any] = [
            "overlay-add",
            int(overlay_id),
            int(x),
            int(y),
            str(Path(path).resolve()),
            0,
            str(pixel_format),
            max(1, int(width)),
            max(1, int(height)),
            max(4, int(stride)),
        ]
        if display_width is not None or display_height is not None:
            command.extend([
                max(1, int(display_width or width)),
                max(1, int(display_height or height)),
            ])
        self._offer_overlay(int(overlay_id))
        self._send(command)
        self._record_visual_applied(int(overlay_id), True)

    def remove_overlay(self, overlay_id: int, *, offered: int | None = None) -> None:
        """``offered``: pictures queued before this remove was (default: now)."""
        overlay = int(overlay_id)
        if offered is None:
            offered = self._overlay_offered.get(overlay, 0)
        self._send(["overlay-remove", overlay])
        self._overlay_owed.pop(overlay, None)
        self._record_visual_applied(overlay, False)
        with self._visual_apply_lock:
            self._overlay_cleared[overlay] = max(offered, self._overlay_cleared.get(overlay, 0))

    def screenshot_to_file(
        self,
        path: str | os.PathLike[str],
        *,
        mode: str = "window",
        fast: bool = False,
    ) -> None:
        """Ask mpv to capture the composed video/subtitle/bitmap plane."""
        if fast and self._actor is not None:
            actor=self._actor
            def capture():
                previous=actor.exchange(['get_property','screenshot-png-compression'],timeout=.5).get('data')
                changed=False
                try:
                    actor.exchange(['set_property','screenshot-png-compression',0],timeout=.5);changed=True
                    actor.exchange(['screenshot-to-file',str(Path(path).resolve()),str(mode)],timeout=2.)
                finally:
                    if changed and previous is not None:
                        try:actor.exchange(['set_property','screenshot-png-compression',previous],timeout=.5)
                        except RuntimeError:pass  # A retired player has no setting to restore.
            actor.call(capture,timeout=4.)
            return
        self._send(["screenshot-to-file", str(Path(path).resolve()), str(mode)])

    def get_property(self, name: str, default: Any = None) -> Any:
        response = self._send(["get_property", str(name)])
        return response.get("data", default)

    def close_soon(self) -> None:
        """End the process now and wait for that elsewhere: for the UI thread."""
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass  # close() has its own second way
        threading.Thread(target=self.close, name='studio-player-close', daemon=True).start()

    def _retire_frame_mapping(self) -> None:
        frames = getattr(self, 'owned_frames', None)
        self.owned_frames = None
        if frames is not None:
            frames.close()

    def close(self) -> None:
        self.transport.close()
        self._retire_frame_mapping()
        self._position_observer=None
        boundary=getattr(self,'_caption_boundary_publisher',None)
        if boundary is not None:boundary.close();self._caption_boundary_publisher=None
        actor = self._actor
        self._actor = None
        if actor is not None:
            actor.close()
        process = self._process
        self._process = None
        self._studio_subtitle_sid = None
        self._studio_subtitle_path = ""
        if process is None:
            if os.name != "nt":
                cleanup_unix_ipc(self._pipe_path)
            return
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    # Ended, but one of its threads is inside a read of a drive
                    # that does not answer. The next player does not need it gone.
                    from ..diagnostics.event_log import emit
                    emit('player.process', module='mpv', result='lingering', instance_id=self.instance_id,
                         player_pid=getattr(process, 'pid', None))
                    threading.Thread(target=process.wait, name='studio-player-reaper', daemon=True).start()
        if os.name != "nt":
            cleanup_unix_ipc(self._pipe_path)

    def __enter__(self) -> "MpvController":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()


def create_preview_controller(canvas=None, *, platform=None):
    """Select Mac's embedded Qt video; Windows retains its mpv/pipe owner."""
    import sys
    if (platform or sys.platform) == 'darwin':
        from ..studio.studio_qt_preview import QtEmbeddedVideoController
        return QtEmbeddedVideoController(canvas)
    return MpvController()
