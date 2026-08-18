"""Win32 HWND embedding and JSON IPC control for Subtitle Studio mpv."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable


class MpvUnavailableError(RuntimeError):
    pass


def find_mpv_executable(
    project_root: str | os.PathLike[str] | None = None,
    environ: dict[str, str] | None = None,
) -> Path | None:
    env = environ if environ is not None else os.environ
    candidates: list[Path] = []
    override = str(env.get("TWOBYTEASR_MPV") or "").strip()
    if override:
        candidates.append(Path(override))
    root = Path(project_root) if project_root else Path(__file__).resolve().parents[1]
    candidates.append(root / "tools" / "mpv" / "mpv.exe")
    local_app_data = str(env.get("LOCALAPPDATA") or "").strip()
    if local_app_data:
        candidates.append(
            Path(local_app_data)
            / "2ByteASR"
            / "SubtitleStudioPreview"
            / "tools"
            / "mpv.exe"
        )
    on_path = shutil.which("mpv.exe") or shutil.which("mpv")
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
) -> list[str]:
    if int(window_id) <= 0:
        raise ValueError("window_id must be a positive native HWND")
    arguments = [
        str(executable),
        "--no-config",
        "--idle=yes",
        "--keep-open=yes",
        "--force-window=yes",
        "--terminal=no",
        "--input-default-bindings=no",
        "--osc=no",
        "--osd-level=0",
        "--hwdec=auto-safe",
        "--vo=gpu-next",
        "--gpu-api=d3d11",
        f"--wid={int(window_id)}",
        f"--input-ipc-server={ipc_path}",
    ]
    if log_path:
        arguments.extend(["--msg-level=all=warn", f"--log-file={log_path}"])
    return arguments


def _ipc_pipe_name() -> str:
    return rf"\\.\pipe\2byteasr-studio-{os.getpid()}-{uuid.uuid4().hex}"


class MpvController:
    """Own one mpv child process and serialize commands through its named pipe."""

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
        self._pipe_path = ""
        self._request_id = 0
        self._lock = threading.RLock()

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, window_id: int, *, log_path: str = "") -> None:
        if self.running:
            return
        self._pipe_path = _ipc_pipe_name()
        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._process = self._process_factory(
            mpv_startup_arguments(
                self.executable, window_id, self._pipe_path, log_path=log_path
            ),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startupinfo=startupinfo,
            creationflags=creationflags,
        )

    def _send(self, command: Iterable[Any], timeout: float = 2.0) -> dict[str, Any]:
        if not self.running:
            raise RuntimeError("mpv is not running")
        with self._lock:
            self._request_id += 1
            payload = {
                "command": list(command),
                "request_id": self._request_id,
            }
            deadline = time.monotonic() + max(0.1, timeout)
            last_error: OSError | None = None
            while time.monotonic() < deadline:
                try:
                    with open(self._pipe_path, "r+b", buffering=0) as pipe:
                        pipe.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
                        response = pipe.readline()
                        parsed = json.loads(response.decode("utf-8")) if response else {}
                        while parsed.get("request_id") != self._request_id:
                            response = pipe.readline()
                            if not response:
                                break
                            parsed = json.loads(response.decode("utf-8"))
                    if parsed.get("error") not in {None, "success"}:
                        raise RuntimeError(f"mpv command failed: {parsed.get('error')}")
                    return parsed
                except OSError as exc:
                    last_error = exc
                    time.sleep(0.025)
            raise RuntimeError(f"mpv IPC pipe did not become ready: {last_error}")

    def load(self, media_path: str | os.PathLike[str]) -> None:
        self._send(["loadfile", str(Path(media_path).resolve()), "replace"])

    def set_subtitle_file(self, ass_path: str | os.PathLike[str]) -> None:
        path = str(Path(ass_path).resolve())
        try:
            current_sid = self.get_property("sid")
        except RuntimeError:
            current_sid = None
        if current_sid not in {None, False, "no"}:
            self._send(["sub-remove", current_sid])
        self._send(["sub-add", path, "select"])

    def set_paused(self, paused: bool) -> None:
        self._send(["set_property", "pause", bool(paused)])

    def seek(self, seconds: float, *, accurate: bool = True) -> None:
        mode = "absolute+exact" if accurate else "absolute+keyframes"
        self._send(["seek", max(0.0, float(seconds)), mode])

    def frame_step(self, backwards: bool = False) -> None:
        self._send(["frame-back-step" if backwards else "frame-step"])

    def set_volume(self, value: float) -> None:
        self._send(["set_property", "volume", min(100.0, max(0.0, float(value)))])

    def set_speed(self, value: float) -> None:
        self._send(["set_property", "speed", min(8.0, max(0.1, float(value)))])

    def get_property(self, name: str, default: Any = None) -> Any:
        response = self._send(["get_property", str(name)])
        return response.get("data", default)

    def close(self) -> None:
        process = self._process
        self._process = None
        if process is None:
            return
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=2.0)

    def __enter__(self) -> "MpvController":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()
