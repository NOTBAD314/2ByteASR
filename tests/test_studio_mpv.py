import json
from pathlib import Path

import pytest

from twobyteasr.studio_mpv import (
    MpvController,
    MpvUnavailableError,
    find_mpv_executable,
    mpv_startup_arguments,
)


class _RunningProcess:
    def poll(self):
        return None


class _Pipe:
    def __init__(self):
        self.responses = iter(
            (
                b'{"event":"property-change"}\n',
                b'{"request_id":1,"error":"success","data":12.5}\n',
            )
        )
        self.written = b""

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def write(self, value):
        self.written += value

    def readline(self):
        return next(self.responses, b"")


def test_find_mpv_prefers_explicit_override(tmp_path):
    explicit = tmp_path / "custom" / "mpv.exe"
    bundled = tmp_path / "project" / "tools" / "mpv" / "mpv.exe"
    explicit.parent.mkdir(parents=True)
    bundled.parent.mkdir(parents=True)
    explicit.write_bytes(b"explicit")
    bundled.write_bytes(b"bundled")

    found = find_mpv_executable(
        tmp_path / "project", {"TWOBYTEASR_MPV": str(explicit)}
    )

    assert found == explicit.resolve()


def test_find_mpv_uses_bundled_tool(tmp_path):
    bundled = tmp_path / "tools" / "mpv" / "mpv.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"mpv")

    assert find_mpv_executable(tmp_path, {}) == bundled.resolve()


def test_mpv_arguments_use_native_hwnd_gpu_decode_and_isolated_config(tmp_path):
    args = mpv_startup_arguments(
        tmp_path / "mpv.exe",
        12345,
        r"\\.\pipe\studio-test",
        log_path=str(tmp_path / "mpv.log"),
    )

    assert "--wid=12345" in args
    assert "--hwdec=auto-safe" in args
    assert "--vo=gpu-next" in args
    assert "--gpu-api=d3d11" in args
    assert "--no-config" in args
    assert any(item.startswith("--input-ipc-server=") for item in args)


def test_mpv_arguments_reject_non_native_window_id(tmp_path):
    with pytest.raises(ValueError, match="positive native HWND"):
        mpv_startup_arguments(tmp_path / "mpv.exe", 0, "pipe")


def test_ipc_skips_event_before_matching_command_response(monkeypatch, tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    controller = MpvController(executable)
    controller._process = _RunningProcess()
    controller._pipe_path = r"\\.\pipe\test"
    pipe = _Pipe()
    monkeypatch.setattr("builtins.open", lambda *_args, **_kwargs: pipe)

    assert controller.get_property("time-pos") == 12.5
    assert json.loads(pipe.written)["command"] == ["get_property", "time-pos"]


def test_subtitle_load_does_not_remove_missing_track(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    subtitle = tmp_path / "subtitle.ass"
    subtitle.write_text("[Script Info]", encoding="utf-8")
    controller = MpvController(executable)
    commands = []

    def send(command, timeout=2.0):
        commands.append(command)
        return {"data": "no"} if command == ["get_property", "sid"] else {}

    controller._send = send
    controller.set_subtitle_file(subtitle)
    assert commands == [
        ["get_property", "sid"],
        ["sub-add", str(subtitle.resolve()), "select"],
    ]


def test_subtitle_reload_removes_only_the_selected_track(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    subtitle = tmp_path / "subtitle.ass"
    subtitle.write_text("[Script Info]", encoding="utf-8")
    controller = MpvController(executable)
    commands = []

    def send(command, timeout=2.0):
        commands.append(command)
        return {"data": 3} if command == ["get_property", "sid"] else {}

    controller._send = send
    controller.set_subtitle_file(subtitle)
    assert commands == [
        ["get_property", "sid"],
        ["sub-remove", 3],
        ["sub-add", str(subtitle.resolve()), "select"],
    ]


def test_subtitle_load_treats_temporarily_unavailable_sid_as_empty(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    subtitle = tmp_path / "subtitle.ass"
    subtitle.write_text("[Script Info]", encoding="utf-8")
    controller = MpvController(executable)
    commands = []

    def send(command, timeout=2.0):
        commands.append(command)
        if command == ["get_property", "sid"]:
            raise RuntimeError("mpv command failed: property unavailable")
        return {}

    controller._send = send
    controller.set_subtitle_file(subtitle)
    assert commands == [
        ["get_property", "sid"],
        ["sub-add", str(subtitle.resolve()), "select"],
    ]


def test_playback_speed_supports_premiere_style_eight_x_limit(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    controller = MpvController(executable)
    commands = []
    controller._send = lambda command, timeout=2.0: commands.append(command) or {}

    controller.set_speed(8.0)
    controller.set_speed(12.0)

    assert commands == [
        ["set_property", "speed", 8.0],
        ["set_property", "speed", 8.0],
    ]
