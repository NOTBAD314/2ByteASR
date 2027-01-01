"""Shared FFmpeg ASS burn-in pipeline for preview and final Studio renders."""

from __future__ import annotations

import os
import queue
import json
import math
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import replace
from functools import lru_cache
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable
from .cut_frames import HALF, frame_count
from ..playback.unified_render import enabled as unified_enabled
from .export_preview import PREVIEW_SCALE
from .export_failure import can_retry_render_route
from .export_scratch import scratch_folder
from .export_validation import record_completion, publish_output, notify_after_publication, published_output_path

from ..system.processes import (
    CommandLineTooLong,
    hidden_subprocess_kwargs,
    popen_hidden_subprocess,
    run_hidden_subprocess,
)


# 2026-11-22 (user: only this year's NVIDIA drivers accelerate; machines
# without an NVIDIA card burn on the CPU): the bundled FFmpeg 9 builds NVENC
# against a new SDK, so older drivers fail its probe. Media Foundation ("_mf")
# reaches the same GPU through the encoder the display driver itself installs
# (NVIDIA, AMD and Intel all ship one), with no SDK version to match. It comes
# after the vendor encoders and before software; "-hw_encoding 1" keeps it
# off Microsoft's CPU-only encoder.
VIDEO_ENCODERS = {
    "h264": ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf", "libx264"),
    "hevc": ("hevc_nvenc", "hevc_qsv", "hevc_amf", "hevc_mf", "libx265"),
    "av1": ("av1_nvenc", "av1_qsv", "av1_amf", "av1_mf", "libsvtav1", "libaom-av1"),
}
HARDWARE_ENCODERS = {
    name for names in VIDEO_ENCODERS.values() for name in names if not name.startswith("lib")
}
# libsvtav1 only accepts integer presets (-2..13, lower is slower and better);
# FFmpeg rejects x264 names such as "medium" before encoding starts.
SVT_AV1_SPEED_PRESETS = {"fastest": "12", "fast": "10", "balanced": "8", "quality": "6", "best": "4"}
_SVT_AV1_NAMED_PRESETS = {
    "ultrafast": "12", "superfast": "11", "veryfast": "11", "faster": "10", "fast": "10",
    "medium": "8", "slow": "6", "slower": "4", "veryslow": "3", "placebo": "2",
    # AMF speed names survive a hardware-to-software fallback.
    "speed": "10", "balanced": "8", "quality": "6",
}
PROBE_FRAME_SIZE = "640x360"
# 4: Media Foundation hardware encoders joined the scan; older caches never
# probed them, so they are scanned again once.
CAPABILITY_SCHEMA = 5
_ENCODER_SCANS = {}
_ENCODER_SCAN_LOCK = threading.Lock()
_SOFTWARE_ONLY_TTL = 1800


def _encoder_devices():
    """Machine-local identity without spawning a hardware probe on the GUI thread."""
    import platform
    result = []
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DEVICEMAP\VIDEO') as active:
                for i in range(winreg.QueryInfoKey(active)[1]):
                    name, path, _ = winreg.EnumValue(active, i)
                    if not name.startswith(r'\Device\Video') or not isinstance(path, str):
                        continue
                    fields = [path.casefold()]
                    try:
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path[len('\\Registry\\Machine\\'):]) as device:
                            for key in ('DriverDesc','DriverVersion','MatchingDeviceId'):
                                try:
                                    fields.append(str(winreg.QueryValueEx(device, key)[0]))
                                except OSError:
                                    pass
                    except OSError:
                        pass
                    result.append('|'.join(fields))
        except OSError:
            pass
    elif platform.system() == 'Linux':
        for card in sorted(Path('/sys/class/drm').glob('card[0-9]*/device')):
            try:
                device = card.resolve()
                version = device/'driver/module/version'
                result.append('|'.join((str(device), (device/'vendor').read_text().strip(),
                     (device/'device').read_text().strip(), version.read_text().strip() if version.is_file() else '')))
            except OSError:
                pass
    return sorted(result) + [platform.system() + ':' + platform.release()]


def encoder_device_arguments(encoder: str) -> list[str]:
    """Options that keep an encoder on the GPU (probe and render alike)."""
    if encoder.endswith('_videotoolbox'):
        return ['-allow_sw', '0']
    return ["-hw_encoding", "1"] if str(encoder).endswith("_mf") else []


def encoder_accepts_profile_level(encoder: str) -> bool:
    # Media Foundation chooses profile and level itself and rejects names
    # such as "high" ("Unable to parse profile option value").
    return not str(encoder).endswith("_mf")


def encoder_pixel_format(encoder: str, pixel_format: str) -> str:
    # Both formats are 8-bit 4:2:0. Some hardware MFTs accept only the
    # semiplanar NV12 layout even though FFmpeg also advertises yuv420p.
    if encoder.endswith(("_mf", "_videotoolbox")) and pixel_format == "yuv420p":
        return "nv12"
    return pixel_format


CONTAINER_CODECS = {
    "mp4": ("h264", "hevc", "av1"),
    "mkv": ("h264", "hevc", "av1"),
    "mov": ("h264", "hevc"),
    "webm": ("av1",),
    "flv": ("h264",),
}

STAGE_PREPARE_PROJECT = "prepare_project"
STAGE_COMPOSE_VIDEO = "compose_video"
STAGE_PREPARE_SUBTITLES = "prepare_subtitles"
STAGE_ADVANCED_RENDER = "advanced_render"
STAGE_ENCODE = "encode"
STAGE_MUX = "mux"
STAGE_VALIDATE = "validate"
STAGE_ORDER = (
    STAGE_PREPARE_PROJECT,
    STAGE_COMPOSE_VIDEO,
    STAGE_PREPARE_SUBTITLES,
    STAGE_ADVANCED_RENDER,
    STAGE_ENCODE,
    "validate",
    STAGE_MUX,
    STAGE_VALIDATE,
)
STAGE_LABELS = {
    STAGE_PREPARE_PROJECT: "准备工程",
    STAGE_COMPOSE_VIDEO: "视频轨合成",
    STAGE_PREPARE_SUBTITLES: "准备字幕",
    STAGE_ADVANCED_RENDER: "高级样式渲染",
    STAGE_ENCODE: "视频编码",
    STAGE_MUX: "封装收尾",
    STAGE_VALIDATE: "检查成片",
    "publish": "发布成片",
}


def export_progress(
    stage: str,
    *,
    message: str = "",
    percent: float | None = None,
    indeterminate: bool | None = None,
    out_time_us: int | str | None = None,
    duration_seconds: float | None = None,
    frame: str = "",
    fps: str = "",
    speed: str = "",
    **extra: object,
) -> dict[str, str]:
    """Build a stage-aware export progress payload.

    Encode is the only stage that should carry a media-time percentage.
    Earlier stages prefer an explicit busy/indeterminate flag over a fake 0%.
    """
    busy = bool(indeterminate) if indeterminate is not None else (
        percent is None and out_time_us is None
    )
    payload: dict[str, str] = {
        "stage": str(stage),
        "stage_label": STAGE_LABELS.get(str(stage), str(stage)),
        "message": str(message or ""),
        "indeterminate": "1" if busy else "0",
    }
    if percent is not None:
        payload["percent"] = f"{max(0.0, min(100.0, float(percent))):.3f}"
    if out_time_us is not None:
        payload["out_time_ms"] = str(out_time_us)
    if duration_seconds is not None:
        payload["duration_seconds"] = f"{float(duration_seconds):.6f}"
    if frame:
        payload["frame"] = str(frame)
    if fps:
        payload["fps"] = str(fps)
    if speed:
        payload["speed"] = str(speed)
    for key, value in extra.items():
        if value is not None:
            payload[str(key)] = str(value)
    return payload


def parse_ffmpeg_out_time_seconds(payload: dict) -> float | None:
    """Parse FFmpeg ``out_time_ms`` / ``out_time`` into seconds, or None."""
    if payload.get('video_time_seconds') not in (None, ''):
        try: return float(payload['video_time_seconds'])
        except (ValueError, TypeError): return None
    raw = str(payload.get("out_time_us") or payload.get("out_time_ms") or payload.get("out_time") or "")
    if not raw:
        return None
    try:
        if ":" in raw:
            parts = raw.split(":")
            while len(parts) < 3:
                parts.insert(0, "0")
            hours, minutes, seconds = (float(part) for part in parts[:3])
            return hours * 3600.0 + minutes * 60.0 + seconds
        return float(raw) / 1_000_000.0
    except (TypeError, ValueError):
        return None


def windows_subprocess_kwargs() -> dict:
    """Return no-console subprocess flags shared by every FFmpeg probe."""
    return {"shell": False, **hidden_subprocess_kwargs()}


def _capability_cache_path() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return root / "2ByteASR" / "SubtitleStudio" / "encoder-capabilities.json"


def _ffmpeg_signature(ffmpeg_path: str | os.PathLike[str]) -> dict[str, int | str]:
    path = Path(ffmpeg_path).resolve()
    stat = path.stat()
    return {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _run_probe(command: list[str], *, timeout: float = 20, cancelled=None,
               purpose="ffmpeg capability probe") -> subprocess.CompletedProcess:
    if cancelled is not None:
        if cancelled():
            raise InterruptedError("encoder capability scan cancelled")
        child = popen_hidden_subprocess(
            command, purpose=purpose, own_process_tree=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace",
        )
        deadline = time.monotonic() + timeout
        drained = False
        try:
            while not cancelled():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                try:
                    out, err = child.communicate(timeout=min(.1, remaining))
                except subprocess.TimeoutExpired:
                    continue
                drained = True
                return subprocess.CompletedProcess(command, child.returncode, out, err)
            raise InterruptedError("encoder capability scan cancelled")
        finally:
            job = getattr(child, "_request_job", None)
            if job is not None:
                job.close(timeout=2)
            elif child.poll() is None:
                child.kill()
            if not drained:
                child.communicate(timeout=1)
    return run_hidden_subprocess(
        command,
        purpose=purpose,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        shell=False,
    )


@dataclass
class RenderSettings:
    container: str = "mp4"
    codec: str = "h264"
    encoder: str = "auto"
    quality_mode: str = "crf"
    quality: int = 20
    bitrate_kbps: int = 8000
    max_bitrate_kbps: int = 12000
    width: int = 0
    height: int = 0
    fps: float = 0.0
    audio_codec: str = "copy"
    audio_bitrate_kbps: int = 192
    audio_sample_rate: int = 0
    audio_channels: int = 0
    preset: str = "medium"
    profile: str = ""
    level: str = ""
    pixel_format: str = "yuv420p"
    gop: int = 0
    b_frames: int = -1
    font_directory: str = ""
    output_kind: str = "video"
    audio_bit_depth: int = 16
    incremental: bool = False

    def validate(self) -> None:
        self.container = self.container.lower()
        if self.output_kind == 'audio':
            from .audio_delivery import validate_audio_settings
            validate_audio_settings(self)
            return
        if self.output_kind != 'video':
            raise ValueError('unknown output kind')
        self.codec = self.codec.lower()
        self.quality_mode = self.quality_mode.lower()
        if self.container not in CONTAINER_CODECS:
            raise ValueError("unsupported container")
        if self.codec not in VIDEO_ENCODERS:
            raise ValueError("codec must be h264, hevc or av1")
        if self.codec not in CONTAINER_CODECS[self.container]:
            raise ValueError(f"{self.codec} is not supported in {self.container}")
        if self.quality_mode not in {"crf", "cq", "vbr", "cbr", "target", "limited"}:
            raise ValueError("unsupported quality mode")
        if self.quality_mode in {"crf", "cq"}:
            if self.quality is None or not 0 <= int(self.quality) <= 63:
                raise ValueError("quality must be between 0 and 63")
        if self.quality_mode in {"vbr", "cbr", "target", "limited"}:
            if self.bitrate_kbps is None or int(self.bitrate_kbps) <= 0:
                raise ValueError("bitrate must be positive")
        if self.quality_mode in {"vbr", "limited"}:
            if self.max_bitrate_kbps is None or int(self.max_bitrate_kbps) <= 0:
                raise ValueError("maximum bitrate must be positive")
            if int(self.max_bitrate_kbps) < int(self.bitrate_kbps):
                raise ValueError('maximum bitrate must not be below the average target')
        if self.width is None or self.height is None:
            raise ValueError("width and height use 0 for source dimensions, not None")
        if (int(self.width) < 0 or int(self.height) < 0) or bool(self.width) != bool(self.height):
            raise ValueError("width and height must both be source or positive")
        if self.audio_codec not in {"copy", "aac", "opus", "none"}:
            raise ValueError("unsupported audio codec")
        if int(self.audio_bitrate_kbps) <= 0:
            raise ValueError("audio bitrate must be positive")
        if int(self.audio_sample_rate) not in {0, 32000, 44100, 48000, 96000}:
            raise ValueError("unsupported audio sample rate")
        if int(self.audio_channels) not in {0, 1, 2, 6, 8}:
            raise ValueError("unsupported audio channel count")


@dataclass
class RenderJob:
    media_path: str
    ass_path: str
    output_path: str
    settings: RenderSettings = field(default_factory=RenderSettings)
    start_seconds: float | None = None
    duration_seconds: float | None = None
    overwrite_existing: bool = False
    # Source (in, out) seconds in edited play order. Empty = original file.
    edit_segments: tuple[tuple[float, float], ...] = ()
    # Immutable job-owned media graph; queued jobs never reread a live editor.
    video_graph: dict | None = None
    audio_graph: dict | None = None
    direct_video_graph: dict | None = None
    composition_resolved: bool = False
    completion_preview_path: str = ''
    completion_metadata: dict = field(default_factory=dict, repr=False)
    preview_callback: Callable | None = field(default=None, repr=False)
    preview_url: str = ''
    # Serialized immutable subtitle/style dependencies for queued exports.
    export_project_data: dict | None = None
    # Optional internal export identity; old queue entries use the default.
    export_context: dict = field(default_factory=dict)


def validate_export_config(job: RenderJob) -> None:
    """Validate required values while preserving None for optional full-range fields."""
    job.settings.validate()
    for name, value in (("start_seconds", job.start_seconds), ("duration_seconds", job.duration_seconds)):
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be numeric or None") from exc
        if not math.isfinite(number):
            raise ValueError(f"{name} must be finite")
        if name == "start_seconds" and number < 0:
            raise ValueError("start_seconds must not be negative")
        if name == "duration_seconds" and number <= 0:
            raise ValueError("duration_seconds must be positive")


def _session_probe(command, *, media=False, **kwargs):
    """Cache only static capability or stream queries, never live device load."""
    from .export_probes import session
    probes = session()
    if probes is None:
        return _run_probe(command, **kwargs)
    return probes.get(command, _run_probe, media=media, **kwargs)


def available_encoders(ffmpeg_path: str | os.PathLike[str]) -> set[str]:
    from .export_probes import session
    if session() is not None:
        return _list_encoders(ffmpeg_path)
    return _available_outside_export(ffmpeg_path)


@lru_cache(maxsize=8)
def _available_outside_export(ffmpeg_path):
    return _list_encoders(ffmpeg_path)


def _list_encoders(ffmpeg_path, cancelled=None):
    completed = _session_probe(
        [str(ffmpeg_path), "-hide_banner", "-encoders"],
        timeout=20, cancelled=cancelled,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-1200:])
    names = set()
    for line in completed.stdout.splitlines():
        match = re.match(r"^\s*[A-Z\.]{6}\s+(\S+)", line)
        if match:
            names.add(match.group(1))
    return names


def cached_encoder_choices(
    ffmpeg_path: str | os.PathLike[str], codec: str
) -> list[str] | None:
    """Cache-only encoder lookup. ``None`` means no capability cache yet."""
    return encoder_choices_from_snapshot(load_encoder_capabilities(ffmpeg_path), codec)


def encoder_choices_from_snapshot(cached, codec: str) -> list[str] | None:
    if cached is None:
        return None
    values = cached.get("available_by_codec", {}).get(str(codec).lower(), [])
    if not isinstance(values, list):
        return None
    return [str(value) for value in values]


def encoder_choices(ffmpeg_path: str | os.PathLike[str], codec: str) -> list[str]:
    cached = cached_encoder_choices(ffmpeg_path, codec)
    if cached is not None:
        return cached
    available = available_encoders(ffmpeg_path)
    return [
        name
        for name in VIDEO_ENCODERS[str(codec).lower()]
        if name in available and probe_encoder(str(Path(ffmpeg_path).resolve()), name)
    ]


def _nvidia_driver_info(
    cancelled: Callable[[], bool] | None = None,
) -> str:
    if cancelled is not None and cancelled():
        raise InterruptedError("encoder capability scan cancelled")
    try:
        completed = _run_probe(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                               timeout=8, cancelled=cancelled)
        if completed.returncode == 0:
            return (completed.stdout or "").strip().splitlines()[0] if completed.stdout else ""
    except InterruptedError:
        raise
    except (OSError, subprocess.TimeoutExpired, IndexError):
        pass
    return ""


def probe_encoder_detail(
    ffmpeg_path: str,
    encoder: str,
    *,
    listed: bool = True,
    cancelled: Callable[[], bool] | None = None,
    settings: RenderSettings | None = None,
    include_driver: bool = True,
) -> dict[str, object]:
    """Functional probe; optionally check the actual export geometry/format.

    The small UI discovery probe does not promise that 4K/10-bit/profile/level
    combinations work. Diagnostics can pass settings and retain the exact argv.
    """
    if cancelled is not None and cancelled():
        raise InterruptedError("encoder capability scan cancelled")
    null_target = "NUL" if os.name == "nt" else "/dev/null"
    if settings is not None:
        settings.validate()
    frame_size = (f'{settings.width}x{settings.height}' if settings and settings.width and settings.height else PROBE_FRAME_SIZE)
    pixel_format = encoder_pixel_format(encoder, settings.pixel_format if settings else 'yuv420p')
    rate = settings.fps if settings and settings.fps else 24
    command = [
        ffmpeg_path, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c=black:s={frame_size}:r={rate:.12g}",
        "-frames:v", "8", "-an", "-pix_fmt", pixel_format, "-c:v", encoder,
        *encoder_device_arguments(encoder),
    ]
    if settings is not None:
        preset = encoder_preset(encoder, settings.preset)
        if preset:command += ['-preset', preset]
        if encoder_accepts_profile_level(encoder):
            if settings.profile:command += ['-profile:v', settings.profile]
            if settings.level:command += ['-level:v', settings.level]
    command += ['-f', 'null', null_target]
    result: dict[str, object] = {
        "encoder": encoder,
        "listed": bool(listed),
        "functional": False,
        "returncode": None,
        "stderr": "",
        "pixel_format": pixel_format,
        "frame_size": frame_size,
        "command": command,
        "elapsed_ms": 0,
        "driver": (
            _nvidia_driver_info(cancelled)
            if include_driver and encoder.endswith("_nvenc")
            else ""
        ),
    }
    if not listed:
        result["stderr"] = "not listed by this FFmpeg build"
        return result
    if encoder.startswith("lib") and settings is None:
        result["functional"] = True
        result["returncode"] = 0
        return result
    started = time.perf_counter()
    try:
        if cancelled is not None and cancelled():
            raise InterruptedError("encoder capability scan cancelled")
        completed = _session_probe(command, purpose="ffmpeg encoder probe", cancelled=cancelled)
        result["returncode"] = completed.returncode
        result["stderr"] = (completed.stderr or "")[-2000:]
        result["functional"] = completed.returncode == 0
        if cancelled is not None and cancelled():
            raise InterruptedError("encoder capability scan cancelled")
    except InterruptedError:
        raise
    except subprocess.TimeoutExpired as exc:
        result["returncode"] = -1
        result["stderr"] = f"timeout: {exc}"
    except OSError as exc:
        result["returncode"] = -1
        result["stderr"] = str(exc)
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return result


def probe_encoder(ffmpeg_path: str, encoder: str) -> bool:
    from .export_probes import session
    if session() is not None:
        return bool(probe_encoder_detail(ffmpeg_path, encoder, include_driver=False).get("functional"))
    return _probe_outside_export(ffmpeg_path, encoder)


@lru_cache(maxsize=32)
def _probe_outside_export(ffmpeg_path, encoder):
    return bool(probe_encoder_detail(ffmpeg_path, encoder, include_driver=False).get("functional"))


def load_encoder_capabilities(
    ffmpeg_path: str | os.PathLike[str],
) -> dict | None:
    """Load a cache only when it belongs to this exact FFmpeg binary."""
    try:
        payload = json.loads(_capability_cache_path().read_text(encoding="utf-8"))
        if (payload.get("schema") != CAPABILITY_SCHEMA or payload.get("ffmpeg") != _ffmpeg_signature(ffmpeg_path)
                or payload.get('devices') != _encoder_devices()):
            return None
        by_codec = payload.get('available_by_codec')
        if not isinstance(by_codec, dict):
            return None
        age = time.time() - float(payload['scanned_at'])
        if not any(name in HARDWARE_ENCODERS for group in by_codec.values() for name in group) and not 0 <= age <= _SOFTWARE_ONLY_TTL:
            return None
        return payload
    except (KeyError, OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return None


def scan_encoder_capabilities(
    ffmpeg_path: str | os.PathLike[str],
    *,
    cancelled: Callable[[], bool] | None = None,
) -> dict:
    """Detect listed and genuinely usable encoders, then persist the result."""
    def ensure_active() -> None:
        if cancelled is not None and cancelled():
            raise InterruptedError("encoder capability scan cancelled")

    path = str(Path(ffmpeg_path).resolve())
    ensure_active()
    version = _session_probe([path, "-hide_banner", "-version"], cancelled=cancelled)
    if version.returncode != 0:
        raise RuntimeError(version.stderr[-1200:])
    ensure_active()
    muxers = _session_probe([path, "-hide_banner", "-muxers"], cancelled=cancelled)
    ensure_active()
    encoders = _list_encoders(path, cancelled) if cancelled else available_encoders(path)
    ensure_active()
    hwaccels = _session_probe([path, "-hide_banner", "-hwaccels"], cancelled=cancelled)
    available_by_codec: dict[str, list[str]] = {}
    failures: dict[str, str] = {}
    probes: dict[str, dict[str, object]] = {}
    for codec, candidates in VIDEO_ENCODERS.items():
        working = []
        for encoder in candidates:
            ensure_active()
            detail = probe_encoder_detail(
                path,
                encoder,
                listed=encoder in encoders,
                cancelled=cancelled,
            )
            probes[encoder] = detail
            if detail["functional"]:
                working.append(encoder)
            else:
                failures[encoder] = str(detail.get("stderr") or "functional probe failed")[:400]
        available_by_codec[codec] = working
    audio_encoders = sorted(
        name for name in encoders if name in {"aac", "libopus", "opus", "flac", "pcm_s16le"}
    )
    payload = {
        "schema": CAPABILITY_SCHEMA,
        "scanned_at": int(time.time()),
        "ffmpeg": _ffmpeg_signature(path),
        "ffmpeg_version": (version.stdout.splitlines() or [""])[0],
        "muxers": sorted(set(re.findall(r"^\s*[D\.][E\.]\s+(\S+)", muxers.stdout, re.MULTILINE))),
        "video_encoders": sorted(encoders),
        "audio_encoders": audio_encoders,
        "hwaccels": [line.strip() for line in hwaccels.stdout.splitlines()[1:] if line.strip()],
        "available_by_codec": available_by_codec,
        "probe_failures": failures,
        "probes": probes,
        "probe_frame_size": PROBE_FRAME_SIZE,
        "nvidia_driver": _nvidia_driver_info(cancelled),
        "devices": _encoder_devices(),
    }
    ensure_active()
    target = _capability_cache_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    from ..storage.atomic_files import write_text_atomic
    write_text_atomic(target, json.dumps(payload, ensure_ascii=False, indent=2))
    return payload


def cancel_encoder_scans():
    """Signal shared startup and workspace scans at app exit, join outside the lock."""
    with _ENCODER_SCAN_LOCK:
        workers = [worker for worker, _ in _ENCODER_SCANS.values()]
        for worker in workers:
            worker.cancel_event.set()
    return workers


def pending_auto_nvenc(ffmpeg_path, cancelled=None):
    """A submitted H.264 turbo request may race the page's first scan.

    Join that scan on the export worker only, never launch a second scan
    or cancel the one serving other windows. Recheck the binary on return.
    """
    key = str(_capability_cache_path()), str(Path(ffmpeg_path).resolve())
    with _ENCODER_SCAN_LOCK:
        scan = _ENCODER_SCANS.get(key)
    if scan and threading.current_thread() not in (threading.main_thread(), scan[0]):
        deadline = time.monotonic() + 20.
        while scan[0].is_alive() and time.monotonic() < deadline:
            if cancelled and cancelled():
                raise InterruptedError('export cancelled during encoder detection')
            scan[0].join(.1)
    if cancelled and cancelled():
        raise InterruptedError('export cancelled during encoder detection')
    choices = cached_encoder_choices(ffmpeg_path, 'h264') or []
    return next((item for item in choices if not item.startswith('lib')), '') == 'h264_nvenc'


def start_encoder_capability_scan(ffmpeg_path, *, cancel_event=None, on_ready=None):
    """Share one scan per binary/profile; notify open workspaces when it completes."""
    cached = load_encoder_capabilities(ffmpeg_path)
    if cached is not None:
        if on_ready:
            on_ready(cached)
        return None
    key = str(_capability_cache_path()), str(Path(ffmpeg_path).resolve())
    with _ENCODER_SCAN_LOCK:
        if key in _ENCODER_SCANS:
            worker, listeners = _ENCODER_SCANS[key]
            if on_ready:
                listeners.append(on_ready)
            return worker
        listeners = [on_ready] if on_ready else []
        cancellation = cancel_event or threading.Event()

        def work():
            try:
                try:
                    result = scan_encoder_capabilities(ffmpeg_path, cancelled=cancellation.is_set)
                except (InterruptedError, OSError, RuntimeError, subprocess.TimeoutExpired):
                    return
                for callback in listeners:
                    if cancellation.is_set() or result is None:
                        break
                    try:
                        callback(result)
                    except RuntimeError:
                        pass  # export page closed during discovery
            finally:
                with _ENCODER_SCAN_LOCK:
                    _ENCODER_SCANS.pop(key, None)
        worker = threading.Thread(target=work, daemon=True, name="encoder-capability-scan")
        worker.cancel_event = cancellation
        _ENCODER_SCANS[key] = worker, listeners
        worker.start()
        return worker


def select_encoder(ffmpeg_path: str | os.PathLike[str], settings: RenderSettings) -> str:
    if (sys.platform == 'darwin' and unified_enabled() and settings.codec in ('h264', 'hevc')
            and settings.encoder == settings.codec + '_videotoolbox'):
        if (settings.encoder in available_encoders(ffmpeg_path)
                and probe_encoder(str(Path(ffmpeg_path).resolve()), settings.encoder)):
            return settings.encoder
        raise RuntimeError(f"encoder is not available: {settings.encoder}")
    if settings.encoder != "auto":
        # A concrete selection needs one functional probe, not discovery of
        # every other vendor. In particular two workers must not concurrently
        # open NVENC and then probe AMF/QSV while their video is starting.
        cached = cached_encoder_choices(ffmpeg_path, settings.codec)
        working = (settings.encoder in cached if cached is not None else
                   settings.encoder in VIDEO_ENCODERS[settings.codec]
                   and settings.encoder in available_encoders(ffmpeg_path)
                   and probe_encoder(str(Path(ffmpeg_path).resolve()), settings.encoder))
        if not working:
            raise RuntimeError(f"encoder is not available: {settings.encoder}")
        return settings.encoder
    choices = encoder_choices(ffmpeg_path, settings.codec)
    if not choices:
        raise RuntimeError(f"no FFmpeg encoder is available for {settings.codec}")
    return choices[0]


def media_has_audio(ffmpeg_path: str | os.PathLike[str], media_path: str | os.PathLike[str], *, cancelled=None) -> bool:
    if cancelled and cancelled():
        raise InterruptedError('audio probe cancelled')
    from .export_probes import session
    probes = session()
    if probes is not None and probes.known_pcm(media_path):
        return True
    probe = Path(ffmpeg_path).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not probe.is_file():
        return True
    completed = _session_probe(
        [
            str(probe), "-v", "error", "-select_streams", "a",
            "-show_entries", "stream=index", "-of", "csv=p=0", str(media_path),
        ], media=True, cancelled=cancelled, purpose="export audio stream presence",
    )
    return bool(str(getattr(completed, "stdout", "") or "").strip())


def video_input_acceleration(job):
    """Try hardware decode for NVENC while keeping CPU filter frames.

    FFmpeg automatic device selection can fall back to software when a device
    cannot decode the input. Benchmarks can request CUDA or software explicitly.
    Composed input retains software decode.
    """
    backend = job.export_context.get('decode_backend') or (
        'auto' if str(job.settings.encoder or '').endswith('_nvenc') else 'software')
    if backend in ('auto', 'cuda') and not job.composition_resolved:
        return ['-hwaccel', backend]
    return []


def build_concat_filter_complex(
    slices: list[tuple[float, float]],
    ass_filter: str,
    *,
    has_audio: bool,
    scale: str = "",
    ass_origin: float = 0.0,
) -> tuple[str, str, str | None]:
    """One-graph trim/setpts/concat + ASS. Never re-encodes each slice first."""
    if not slices:
        raise ValueError("edit slices must not be empty")
    parts: list[str] = []
    for index, (start, end) in enumerate(slices):
        start = max(0.0, float(start))
        end = max(start + 0.05, float(end))
        parts.append(
            f"[0:v]trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS[v{index}]"
        )
        if has_audio:
            parts.append(
                f"[0:a]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS[a{index}]"
            )
    count = len(slices)
    if has_audio:
        interleaved = "".join(f"[v{index}][a{index}]" for index in range(count))
        parts.append(f"{interleaved}concat=n={count}:v=1:a=1[vcat][acat]")
        audio_label = "[acat]"
    else:
        video_refs = "".join(f"[v{index}]" for index in range(count))
        parts.append(f"{video_refs}concat=n={count}:v=1:a=0[vcat]")
        audio_label = None
    chain = []
    if ass_origin and ass_origin > 0.001:
        chain.append(f"settb=AVTB,setpts=PTS+{round(float(ass_origin) * 1000000) + 1}")
    chain.append(ass_filter)
    if ass_origin and ass_origin > 0.001:
        chain.append("setpts=PTS-STARTPTS")
    if scale:
        chain.append(scale)
    parts.append(f"[vcat]{','.join(chain)}[vout]")
    return ";".join(parts), "[vout]", audio_label


def _filter_path(path: str | os.PathLike[str]) -> str:
    from .ffmpeg_paths import filter_path
    return filter_path(path)


def encoder_preset(encoder: str, preset: str) -> str:
    """Return a ``-preset`` value the selected encoder accepts ("" = encoder default)."""
    value = str(preset or "").strip()
    if str(encoder).endswith(("_mf", "_videotoolbox")):
        return ""  # Media Foundation has no speed presets.
    if encoder != "libsvtav1" or not value:
        return value
    try:
        int(value)
    except ValueError:
        return _SVT_AV1_NAMED_PRESETS.get(value.lower(), SVT_AV1_SPEED_PRESETS["balanced"])
    return value


def _quality_arguments(encoder: str, settings: RenderSettings) -> list[str]:
    mode = settings.quality_mode
    if encoder.endswith('_videotoolbox'):
        if mode in {'cq', 'crf'}:
            return ['-q:v', str(max(1, round(100*(51-float(settings.quality))/51)))]
        args = ['-b:v', f'{settings.bitrate_kbps}k']
        if mode in {'limited', 'vbr'}:
            args.extend(['-maxrate', f'{settings.max_bitrate_kbps}k'])
        if mode == 'cbr':
            args.extend(['-constant_bit_rate', '1'])
        return args
    if encoder.endswith("_nvenc"):
        if mode in {"cq", "crf"}:
            return ["-rc", "vbr", "-cq", str(settings.quality), "-b:v", "0"]
        if mode in {"vbr", "limited"}:
            return [
                "-rc", "vbr", "-b:v", f"{settings.bitrate_kbps}k",
                "-maxrate", f"{settings.max_bitrate_kbps}k",
            ]
        if mode == 'target':
            return ["-rc", "vbr", "-b:v", f"{settings.bitrate_kbps}k"]
        return ["-rc", "cbr", "-b:v", f"{settings.bitrate_kbps}k"]
    if encoder.endswith("_qsv"):
        if mode in {"cq", "crf"}:
            return ["-global_quality", str(settings.quality)]
        if mode == "cbr":
            return ["-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.bitrate_kbps}k"]
        if mode == "target":
            return ["-b:v", f"{settings.bitrate_kbps}k"]
        return ["-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k"]
    if encoder.endswith("_amf"):
        if mode in {"cq", "crf"}:
            return ["-rc", "cqp", "-qp_i", str(settings.quality), "-qp_p", str(settings.quality)]
        if mode == "cbr":
            return ["-rc", "cbr", "-b:v", f"{settings.bitrate_kbps}k"]
        if mode == "target":
            return ["-rc", "vbr_peak", "-b:v", f"{settings.bitrate_kbps}k"]
        return ["-rc", "vbr_peak", "-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k"]
    if encoder.endswith("_mf"):
        if mode in {"cq", "crf"}:
            # MF quality runs 0-100 (higher is better); hardware encoders map
            # it onto QP 51..0, so the CQ number keeps the same picture.
            quality = round((51 - float(settings.quality)) * 100 / 51)
            return ["-rate_control", "quality", "-quality", str(max(1, min(100, quality)))]
        if mode == "cbr":
            return ["-rate_control", "cbr", "-b:v", f"{settings.bitrate_kbps}k"]
        if mode == "target":
            return ["-rate_control", "u_vbr", "-b:v", f"{settings.bitrate_kbps}k"]
        return ["-rate_control", "pc_vbr", "-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k"]
    if mode in {"crf", "cq"}:
        return ["-crf", str(settings.quality)]
    if mode == "target":
        return ["-b:v", f"{settings.bitrate_kbps}k"]
    if mode == "cbr":
        return ["-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.bitrate_kbps}k", "-bufsize", f"{int(settings.bitrate_kbps) * 2}k"]
    return ["-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k", "-bufsize", f"{int(settings.max_bitrate_kbps) * 2}k"]


# FFmpeg gives the letters video-range colours, as the script says ("YCbCr Matrix: TV.709"), whatever the picture
# is. On an RGB or full-range picture they come out washed out: white is 236 there.
CAPTION_PICTURE = 'scale=out_range=tv,format=yuv420p|yuv422p|yuv444p|yuv420p10le|yuv422p10le|yuv444p10le'


@lru_cache(maxsize=64)
def _in_video_range(probe, path, size, modified):
    try:
        found = _run_probe([probe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=pix_fmt,color_range",
                            "-of", "json", path])
        stream = json.loads(found.stdout)["streams"][0]
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError):
        return True
    pixels = str(stream.get("pix_fmt") or "yuv420p")
    return pixels.startswith(("yuv4", "yuva4", "nv", "p0", "p2", "p4")) and stream.get("color_range") != "pc"


def washes_captions(ffmpeg_path, job: RenderJob) -> bool:
    """Whether a source of this job is RGB or uses all 256 levels (many phones, action cameras, screen recorders)."""
    probe = Path(ffmpeg_path).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not probe.is_file():
        return False
    graph = job.direct_video_graph
    for path in {asset.get("canonical_source") for asset in graph.get("media_pool", ())} if graph else {job.media_path}:
        try:
            identity = os.stat(path)
        except (OSError, TypeError):
            continue
        if not _in_video_range(str(probe), str(path), identity.st_size, identity.st_mtime_ns):
            return True
    return False


def native_ass_filter(job: RenderJob) -> str:
    """The libass filter for this job's captions, or ``null`` without captions."""
    if not job.ass_path:
        return 'null'
    # Qt's application fonts are process-local. libass in FFmpeg cannot see
    # them unless the same bundled bytes are explicitly supplied here.
    font_directory = job.settings.font_directory or str(Path(__file__).resolve().parents[2] / 'assets/fonts')
    return f"ass=filename={_filter_path(Path(job.ass_path).resolve())}:fontsdir={_filter_path(font_directory)}"


def build_render_command(
    ffmpeg_path: str | os.PathLike[str],
    job: RenderJob,
    *, selected_encoder: str | None = None,
) -> list[str]:
    if job.export_context.get('cuda_effects_stream'):
        # The picture was composited and encoded on the card; FFmpeg copies it and adds the audio.
        from .cuda_effect_route import render_command
        return render_command(ffmpeg_path, job)
    settings = job.settings
    validate_export_config(job)
    if job.export_context.get('raw_video_input'):
        from .video_export import wait_for_pcm
        wait_for_pcm(job)
    media = Path(job.media_path).resolve()
    ass = Path(job.ass_path).resolve()
    output = Path(job.output_path).resolve()
    if not job.direct_video_graph and not media.is_file():
        raise FileNotFoundError(media)
    if job.ass_path and not ass.is_file():
        raise FileNotFoundError(ass)
    if output.suffix.lower() != f".{settings.container}":
        raise ValueError("output extension does not match container")
    if job.export_context.get('native_windows') and settings.encoder in VIDEO_ENCODERS[settings.codec]:
        # Opening the actual NVENC session verifies this concrete selection.
        encoder = settings.encoder
    else:
        encoder = selected_encoder or select_encoder(ffmpeg_path, settings)
    command = [str(Path(ffmpeg_path).resolve()), "-hide_banner", "-loglevel", "level+info", "-xerror", "-y"]
    # In full recovery mode the feeder already witnesses every video frame.
    # Intermittent AAC errors on the remaining audio inputs may be skipped.
    if job.export_context.get('damage_recovery') and job.export_context.get('effect_stream'):
        command.remove('-xerror')
    slices = [(float(start), float(end)) for start, end in (job.edit_segments or ())]
    ass_filter = native_ass_filter(job)
    if job.ass_path and not job.export_context.get('native_windows') and washes_captions(ffmpeg_path, job):
        ass_filter = f'{CAPTION_PICTURE},{ass_filter}'
    scale = f"scale={settings.width}:{settings.height}" if settings.width and settings.height else ""
    canvas = (job.export_context or {}).get('caption_canvas', {})
    if scale and canvas.get('relayout') and not job.direct_video_graph:
        # The caption was laid out for the output canvas. Burning it into the
        # old-aspect source and stretching afterwards squashes the glyphs.
        # Normal Studio media graphs already perform this contain/pad step.
        fit = (f'{scale}:force_original_aspect_ratio=decrease,'
               f'pad={settings.width}:{settings.height}:(ow-iw)/2:(oh-ih)/2,setsar=1')
        ass_filter = f'{fit},{ass_filter}'
        scale = ''
    static_ffmpeg = job.export_context.get('static_ffmpeg')
    transition_cuda = job.export_context.get('transition_cuda')
    if transition_cuda:
        from .transition_cuda import arguments
        command.extend(arguments(job))
    elif static_ffmpeg:
        from .static_caption_ffmpeg import arguments
        command.extend(arguments(job))
    elif job.direct_video_graph:
        from .export_filtergraph import compile_video_filtergraph, script_long_filtergraph
        command = script_long_filtergraph(command + compile_video_filtergraph(ffmpeg_path, job, ass_filter))
    elif slices:
        command.extend([*video_input_acceleration(job), "-i", str(media)])
        has_audio = settings.audio_codec != "none" and media_has_audio(ffmpeg_path, media)
        graph, video_label, audio_label = build_concat_filter_complex(
            slices,
            ass_filter,
            has_audio=has_audio,
            scale=scale,
            ass_origin=float(job.start_seconds or 0.0),
        )
        command.extend(["-filter_complex", graph, "-map", video_label])
        from .command_budget import HEADROOM, too_long
        if too_long(command, headroom=HEADROOM):
            from .export_filtergraph import script_long_filtergraph
            command = script_long_filtergraph(command)
        if audio_label and settings.audio_codec != "none":
            command.extend(["-map", audio_label])
        elif settings.audio_codec == "none" or not has_audio:
            command.append("-an")
        if job.duration_seconds is not None:
            command.extend(["-t", f"{max(0.05, float(job.duration_seconds)):.3f}"])
    else:
        raw = (job.export_context or {}).get('raw_video_input')
        audio_map = '0:a?'
        if raw:
            # Composed frames arrive on stdin; the prepared PCM track is input 1.
            command.extend(['-f', 'rawvideo', '-pix_fmt', raw.get('wgpu_format', 'bgra'), '-s',
                            f"{int(raw['width'])}x{int(raw['height'])}", '-framerate', f"{float(raw['fps']):.9f}",
                            '-thread_queue_size', '4' if 'wgpu_format' in raw else '64', '-i', 'pipe:0'])
            if raw.get('audio'):
                command.extend(['-i', str(media)])
                audio_map = '1:a?'
            else:
                audio_map = None
        elif job.start_seconds is not None and not job.composition_resolved:
            command.extend(["-ss", f"{max(0.0, float(job.start_seconds)):.3f}"])
        if not raw:
            command.extend([*video_input_acceleration(job), "-i", str(media)])
        if job.duration_seconds is not None:
            command.extend(["-t", f"{max(0.05, float(job.duration_seconds)):.3f}"])
        # Input seeking resets the encoded segment to a zero-based timeline. Put
        # the original media timestamp back while libass evaluates cue times, then
        # normalize again for the output container. This keeps In/Out exports in
        # subtitle sync without rewriting the canonical ASS file.
        filters = []
        # Match the rounded cut clock of raw compositions. Native video
        # retains the one-tick correction for libass whole milliseconds.
        origin = max(0, round(float(job.start_seconds or 0) * 1_000_000)) + 1
        if raw:
            origin += int(HALF * 1_000_000)
        filters.append(f'settb=AVTB,setpts=PTS+{origin}')
        if raw and raw.get('wgpu_format') in ('nv12', 'yuv420p'):
            # Already converted on the GPU. A second RGB/YUV pass would
            # resample chroma and could override the source matrix.
            _, matrix, primaries, transfer = job.export_context['_roughcut_color']
            filters.append(f'setparams=range=limited:colorspace={matrix}:color_primaries={primaries}:color_trc={transfer}')
        elif raw:
            from .native_frame_windows import painter_yuv
            filters.append(painter_yuv(job) + 'format=yuv444p')
        filters.append(ass_filter)
        filters.append('setpts=PTS-STARTPTS' if origin > 1 else 'setpts=PTS-1')
        if scale:
            filters.append(scale)
        audio_maps = ['-map', audio_map] if audio_map else []
        if job.preview_url:
            chain = '[0:v]' + ','.join(filters) + ',split=2[vfinal][previewfull];[previewfull]fps=2:round=up:start_time=0:eof_action=pass,'+PREVIEW_SCALE+'[exportpreview]'
            command.extend(['-filter_complex', chain, '-map', '[vfinal]', *audio_maps])
        else:
            command.extend(["-map", "0:v:0", *audio_maps, "-vf", ",".join(filters)])
        if raw and not audio_map:
            command.append('-an')
    command.extend(["-c:v", encoder, *encoder_device_arguments(encoder), *_quality_arguments(encoder, settings)])
    preset = encoder_preset(encoder, settings.preset)
    if preset:
        command.extend(["-preset", preset])
    if settings.profile and encoder_accepts_profile_level(encoder):
        command.extend(["-profile:v", settings.profile])
    if settings.level and encoder_accepts_profile_level(encoder):
        command.extend(["-level:v", settings.level])
    roughcut_color = job.export_context.get('_roughcut_color')
    native_spec = job.export_context.get('native_windows') or {}
    if native_spec.get('shader_gpu'):
        _, matrix, primaries, transfer = native_spec['color_signature']
        roughcut_color = (1, 5 if matrix==2 else matrix, primaries, transfer)
    if roughcut_color:
        for option, value, unspecified in zip(('-color_range','-colorspace','-color_primaries','-color_trc'),
                                              roughcut_color,(0,2,2,2)):
            if value != unspecified:
                command.extend([option, str(int(value))])
    if settings.pixel_format:
        pixel_format = "cuda" if "-hwaccel_output_format" in command and job.export_context.get("native_windows") and not job.export_context["native_windows"]["geometry"] else encoder_pixel_format(encoder, settings.pixel_format)
        if ((job.export_context.get('raw_video_input') or {}).get('wgpu_format') == 'nv12'
                and pixel_format == 'yuv420p' and encoder.endswith(('_nvenc', '_qsv', '_amf'))):
            pixel_format = 'nv12'  # Already interleaved. Do not split and re-interleave chroma.
        native = job.export_context.get('native_windows') or {}
        if native.get('batch') and not native.get('caption_hwdecode'):
            pixel_format = 'cuda'
        if (native.get('geometry') and not job.ass_path) or native.get('caption_hwdecode'):
            pixel_format = 'nv12'
        if transition_cuda or static_ffmpeg or native.get('shader_gpu'):
            pixel_format = 'cuda'
        command.extend(["-pix_fmt", pixel_format])
    if static_ffmpeg or (transition_cuda and transition_cuda.get('sparse')):
        from .gpu_caption_layers import bitstream_filter
        size = dict(zip(('width','height'),transition_cuda['padded'])) if transition_cuda else static_ffmpeg
        command.extend(bitstream_filter(encoder, size, settings.width, settings.height))
    if native_spec.get('caption_layers'):
        from .gpu_caption_layers import bitstream_filter
        command.extend(bitstream_filter(encoder, native_spec['caption_layers'], native_spec['width'], native_spec['height']))
    if settings.fps > 0:
        direct_cfr = ('-hwaccel_output_format' in command and '-filter_complex' not in command
                      and (job.export_context.get('native_windows') or {}).get('regular'))
        if direct_cfr:
            command.extend(['-fps_mode','passthrough'])
        else:
            command.extend(["-r", f"{settings.fps:.12g}"])
    batch = (job.export_context.get('native_windows') or {}).get('batch')
    if batch and len(batch)>1:
        # Former per-clip encoders started every cut with an independently
        # seekable frame. Preserve that property inside a shared encoder.
        first = batch[0][0]
        cuts = ','.join(f'{(begin-first)/settings.fps:.9f}' for begin,_,_ in batch[1:])
        command.extend(['-force_key_frames',cuts,'-forced-idr','1'])
    if settings.gop > 0:
        command.extend(["-g", str(settings.gop)])
    if settings.b_frames >= 0:
        command.extend(["-bf", str(settings.b_frames)])
    if (settings.audio_codec == "none" or (slices and "-an" in command)):
        if "-an" not in command:
            command.append("-an")
    else:
        mapped_audio = any(command[i] == '-map' and command[i+1].endswith(':a:0')
                           for i in range(len(command)-1))
        command.extend(audio_codec_arguments(settings, mixed=bool(slices or job.direct_video_graph) and not mapped_audio))
    if job.composition_resolved:
        from .video_export import composed_video_frame_count
        frames = composed_video_frame_count(job)
        if frames is not None:
            command.extend(["-frames:v", str(frames)])
    if settings.container in {"mp4", "mov"}:
        command.extend(["-movflags", "+faststart"])
    command.extend(["-progress", "pipe:1", "-nostats", str(output)])
    if job.preview_url:
        if job.duration_seconds:
            command.extend(['-t', f'{job.duration_seconds:.9f}'])
        command.extend(['-map', '[exportpreview]', '-an', '-c:v', 'rawvideo', '-pix_fmt', 'bgra',
                        '-threads', '1', '-f', 'nut', job.preview_url])
    return command


def audio_codec_arguments(settings: RenderSettings, *, mixed: bool) -> list[str]:
    """Audio encoder options. A mixed (filtered) track cannot be stream-copied: AAC, or Opus in WebM."""
    audio_codec = settings.audio_codec
    if mixed and audio_codec == "copy":
        audio_codec = "opus" if settings.container == "webm" else "aac"
    if audio_codec == "none":
        return ["-an"]
    if audio_codec == "copy":
        return ["-c:a", "copy"]
    arguments = ["-c:a", "libopus" if audio_codec == "opus" else audio_codec, "-b:a", f"{settings.audio_bitrate_kbps}k"]
    if settings.audio_sample_rate:
        arguments.extend(["-ar", str(settings.audio_sample_rate)])
    if settings.audio_channels:
        arguments.extend(["-ac", str(settings.audio_channels)])
    return arguments


def _software_encoder(codec: str) -> str:
    return {"h264": "libx264", "hevc": "libx265", "av1": "libsvtav1"}[codec]


def hardware_encoders_for(codec: str, ffmpeg_path: str | os.PathLike[str]) -> list[str]:
    return [name for name in encoder_choices(ffmpeg_path, codec) if not name.startswith("lib")]


def render_fallback_job(job: RenderJob, error: BaseException) -> tuple[RenderJob, str] | None:
    """Return one conservative retry for a known encoder or audio-copy failure."""
    message = str(error).lower()
    encoder = str(job.settings.encoder or "")
    hardware_markers = (
        "nvenc", "qsv", "amf", "mft", "no capable", "device setup", "cannot load",
        "initializing output stream", "function not implemented", "format negotiation failed",
    )
    if encoder.endswith(("_nvenc", "_qsv", "_amf", "_mf")) and any(
        marker in message for marker in hardware_markers
    ):
        software = _software_encoder(job.settings.codec)
        preset = str(job.settings.preset or '')
        if preset.startswith('p') and preset[1:].isdigit():
            preset = 'fast'
        return (
            replace(job, export_context=dict(job.export_context, cpu_retry_from=encoder),
                settings=replace(job.settings, encoder=software,
                preset=encoder_preset(software, preset))),
            f"硬件编码不可用，可选择改用 {software}。",
        )
    audio_markers = (
        "codec not currently supported", "could not find tag", "muxer does not support",
        "audio codec", "incorrect codec parameters",
    )
    if job.settings.audio_codec == "copy" and any(marker in message for marker in audio_markers):
        return (
            replace(job, settings=replace(job.settings, audio_codec="aac")),
            "源音频不能直接复制，可选择改用 AAC。",
        )
    return None


def _run_render_attempt(
    ffmpeg_path: str | os.PathLike[str],
    job: RenderJob,
    *,
    progress: Callable[[dict[str, str]], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    trace: Callable[[str, object], None] | None = None,
) -> Path:
    output = Path(job.output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    from .export_scratch import temporary_artifact
    with temporary_artifact(output, 'partial') as temporary:
        return _encode_to_partial(ffmpeg_path, job, output, temporary, progress, cancelled, trace)


def _encode_to_partial(ffmpeg_path, job, output, temporary, progress, cancelled, trace):
    if progress and job.ass_path:
        progress(export_progress(
            STAGE_PREPARE_SUBTITLES,
            message="正在准备 Native ASS 字幕烧录…",
        ))
    command = build_render_command(
        ffmpeg_path,
        replace(job, output_path=str(temporary)),
    )
    if trace:
        trace("command_created", command)
    from ..rendering.advanced_renderer import _run_streaming_process
    from .export_failure import ffmpeg_failure
    current = {}
    def on_line(line):
        key, separator, value = line.partition('=')
        if separator:
            current[key] = value
            if key == 'progress':
                payload = dict(current, stage=STAGE_ENCODE, stage_label=STAGE_LABELS[STAGE_ENCODE],
                    message='正在编码视频…', indeterminate='0', encoder=job.settings.encoder)
                if trace: trace('progress_received', payload)
                if progress: progress(payload)
                current.clear()
    if progress:
        progress(export_progress(STAGE_ENCODE, message='正在编码视频…',
            duration_seconds=float(job.duration_seconds or 0) or None))
    try:
        from .export_performance import export_phase
        from .video_export import composed_stream_feeder
        feeder = composed_stream_feeder(job)
        if cancelled and cancelled():
            raise InterruptedError('render cancelled before encoder start')
        with export_phase("final_pipeline", overlaps="decode+filters+encode+audio+mux+faststart"
                          + ("+raster composition on stdin" if feeder else "")):
            code, output_log = _run_streaming_process(command, on_line=on_line, cancelled=cancelled,
                                                      purpose="ffmpeg studio render", stdin_feeder=feeder)
        if not code and (job.export_context.get('native_windows') or {}).get('shader_gpu'):
            from .gpu_window_command import check_shader_result
            check_shader_result(output_log)
        if trace: trace('exit_code', code)
        from .export_run_log import note_export
        note_export('encoding_finished', dict(returncode=code, includes_mux_and_faststart=True))
        if code:
            encoder = command[command.index('-c:v')+1]
            raise ffmpeg_failure(code, output_log, encoder=encoder, fps=job.settings.fps)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        if '-/filter_complex' in command:
            from .finished_film import drop
            drop(Path(command[command.index('-/filter_complex')+1]))
    if not temporary.is_file() or temporary.stat().st_size <= 0:
        raise RuntimeError("FFmpeg completed without a playable output file")
    if progress:
        progress(export_progress("validate", message="检查成片…"))
    try:
        from .export_validation import validate_output, output_validation_options
        if "expected_output_audio" not in job.export_context:
            job.export_context["expected_output_audio"] = job.settings.audio_codec != "none" and media_has_audio(ffmpeg_path, job.media_path)
        metadata = validate_output(ffmpeg_path,temporary,duration=job.duration_seconds,fps=job.settings.fps,cancelled=cancelled,preview_path=job.completion_preview_path, **output_validation_options(job))
        if job.export_context.get('native_windows'):
            from fractions import Fraction
            from .native_frame_windows import NativeRouteUnavailable
            spec=job.export_context['native_windows']
            if spec.get('shader_gpu'):
                current=Path(spec['path']).stat()
                if (current.st_size,current.st_mtime_ns)!=spec['identity']:
                    raise RuntimeError('GPU 压制期间源媒体已改变，已停止发布')
            stream = next(s for s in metadata['streams'] if s['codec_type']=='video')
            rate = Fraction(str(job.settings.fps)).limit_denominator(100100)
            if int(stream.get('nb_frames',0)) != frame_count(job.duration_seconds, rate):
                raise NativeRouteUnavailable('output sample count differs from the requested frame grid')
        from .precise_export import audio_plan
        if not any(s['codec_type']=='audio' for s in metadata['streams']):
            metadata['audio_plan'] = 'AUDIO_NONE'
        elif '-c:a' in command:
            audio = 'copy' if command[command.index('-c:a')+1]=='copy' else 'mix'
            metadata['audio_plan'] = audio_plan(audio, job.direct_video_graph or job.video_graph or {})
        if (job.export_context.get('raw_video_input') or {}).get('wgpu_format'):
            from .video_export import check_raster_sources, composed_video_frame_count
            check_raster_sources(feeder)
            stream = next(s for s in metadata['streams'] if s['codec_type'] == 'video')
            if stream.get('nb_frames') not in (None, 'N/A') and int(stream['nb_frames']) != composed_video_frame_count(job):
                raise RuntimeError('统一渲染的成片帧数与剪口时钟不一致，已停止发布')
        if trace: trace('validated_output',metadata)
        from .smart_gop import remember_output
        remember_output(temporary, ffmpeg_path, job, cancelled)
        publish_output(temporary, output, job, metadata, cancelled=cancelled)
    finally:
        from .finished_film import drop
        drop(temporary)
    if progress:
        notify_after_publication(job, progress, export_progress(
            STAGE_VALIDATE,
            message="封装完成",
            percent=100,
            indeterminate=False,
        ))
    if trace:
        notify_after_publication(job, trace, "output_verified", {"exists": output.is_file(), "size": output.stat().st_size})
    return output


@record_completion
def run_render_job(
    ffmpeg_path: str | os.PathLike[str],
    job: RenderJob,
    *,
    progress: Callable[[dict[str, str]], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    trace: Callable[[str, object], None] | None = None,
) -> Path:
    if cancelled and cancelled():
        raise InterruptedError('render cancelled before route selection')
    if job.settings.output_kind == 'audio':
        from .audio_delivery import run_audio_job
        return run_audio_job(ffmpeg_path, job, progress=progress, cancelled=cancelled, trace=trace)
    if job.video_graph:
        from .timeline_media import resolve_video_graph, export_range_graph
        graph = job.video_graph if job.export_context.get('effects_prepared') else export_range_graph(job.video_graph, job.start_seconds, job.duration_seconds)
        from .native_frame_windows import candidate, prepare, NativeRouteUnavailable
        from .effect_stream import has_video_effects
        from .export_failure import ExportFailure
        mode = job.export_context.get('delivery_mode')
        if mode in ('auto', 'smart', 'lossless', 'full'):
            if not job.settings.fps and graph.get('fps') in (23.976, 29.97, 59.94):
                from .precise_clock import reference_rate
                graph = dict(graph, fps=reference_rate(graph, job.media_path))
                job = replace(job, video_graph=graph)
            output = Path(job.output_path).resolve()
            sources = [a['canonical_source'] for a in graph.get('media_pool', ())]
            sources.extend(a['source_path'] for a in job.video_graph.get('audio_mix', ()))
            if any(output == Path(p).resolve() or (output.exists() and Path(p).exists() and output.samefile(p))
                   for p in sources if p):
                raise ValueError('不能覆盖输入素材')
            if mode == 'lossless' and (job.ass_path or has_video_effects(graph)):
                raise ValueError('烧录或特效需要完整重新编码，请返回修改导出方式')
        from .delta_export import wants_transition
        delta_seam = wants_transition(job, graph)
        if not job.export_context.get('effects_prepared') and (has_video_effects(graph) or delta_seam):
            # Even the first (GPU or sparse-window) effect renderer may hold
            # frames at EOF. Never apply that policy to physically missing bytes.
            from ..media.media_availability import export_sources
            from .export_media import ExportMediaError
            from .mp4_source_ranges import truncation_check
            missing = truncation_check(graph, job)
            for source in {*export_sources(graph, 0, float('inf')),
                           *(layer['source_path'] for layer in graph.get('audio_mix', ()) if layer.get('source_path'))}:
                if missing(source):
                    raise ExportMediaError('TRUNCATED_SOURCE', {'path': source}, '素材已截断，索引指向文件末尾之外')
        if mode in ('auto', 'smart', 'lossless') and not job.export_context.get('effects_prepared'):
            validate_export_config(job)
            if output.exists() and not job.overwrite_existing:
                raise FileExistsError(output)
            if job.ass_path and mode != 'lossless':
                from .smart_gop import try_caption_delivery
                result = try_caption_delivery(ffmpeg_path, job, graph, progress, cancelled, trace)
                if result is not None:
                    return result
            from .precise_export import attempt
            result = attempt(ffmpeg_path, job, graph, progress, cancelled, trace)
            if result is not None:
                return result
            job = replace(job, export_context=dict(job.export_context, delivery_mode='full'))
        if job.settings.encoder == 'auto':
            job = replace(job, settings=replace(job.settings, encoder=select_encoder(ffmpeg_path, job.settings)))
        if os.environ.get("TWOBYTEASR_MEDIA_RUNTIME") == "1":
            from .unified_export import attempt_runtime
            result = attempt_runtime(ffmpeg_path, job, progress=progress, cancelled=cancelled, trace=trace)
            if result is not None:
                return result
        from .gpu_flv_index import sources_to_index, prepare_indexes
        flvs = sources_to_index(job,graph)
        if flvs:
            parent=Path(job.output_path).resolve().parent
            parent.mkdir(parents=True,exist_ok=True)
            with scratch_folder('.gpu-index-', parent) as stage:
                indexes=prepare_indexes(flvs,stage,job.settings.fps or graph.get('fps') or 30,cancelled)
                staged=replace(job,export_context=dict(job.export_context,_gpu_input_indexes=indexes))
                return run_render_job(ffmpeg_path,staged,progress=progress,cancelled=cancelled,trace=trace)
        from .delta_export import eligible
        spec = None if eligible(job) and not has_video_effects(graph) else candidate(job, graph, ffmpeg_path)
        if spec:
            output_dir = Path(job.output_path).resolve().parent
            output_dir.mkdir(parents=True, exist_ok=True)
            try:
                with scratch_folder('.native-effects-', output_dir) as folder:
                    native = prepare(job, graph, spec, folder, cancelled)
                    try:
                        try:
                            result = run_render_job(ffmpeg_path, native, progress=progress, cancelled=cancelled, trace=trace)
                        except (ExportFailure, NativeRouteUnavailable) as error:
                            prepared_spec = native.export_context['native_windows']
                            from .gpu_window_command import transfer_failure
                            if (transfer_failure(prepared_spec, error) and not (cancelled and cancelled())
                                    and not job.completion_metadata.get('published_monotonic')):
                                from .export_run_log import note_export
                                reason = str(error)[:500]
                                retry_spec = dict(prepared_spec, host_bridge=True)
                                retry = replace(native, export_context=dict(native.export_context,
                                                                            native_windows=retry_spec))
                                note_export('gpu_effect_transfer_retry', dict(reason=reason))
                                job.completion_metadata['gpu_effect_transfer'] = dict(
                                    host_bridge=True, fallback=True, reason=reason)
                                return run_render_job(ffmpeg_path, retry, progress=progress,
                                                      cancelled=cancelled, trace=trace)
                            if not can_retry_render_route(error):
                                raise
                            if (('caption_layers' in prepared_spec or 'cut_blends' in prepared_spec)
                                    and not (cancelled and cancelled())):
                                # Captions laid on the card did not work here: the usual libass route, unchanged.
                                from .export_run_log import note_export
                                from .gpu_caption_layers import remember_failure as layers_failed
                                layers_failed(ffmpeg_path)
                                note_export('caption_layers_fallback', dict(reason=str(error)[:2000]))
                                native.completion_metadata['caption_route'] = dict(route='cpu', reason='start_failed')
                                if prepared_spec.get('cut_parallel'):
                                    native.completion_metadata['cut_overlay'] = dict(mode='software_ass', reason='start_failed')
                                native = replace(native, export_context=dict(native.export_context,
                                    native_windows={key: value for key, value in prepared_spec.items() if key not in ('caption_layers', 'cut_blends')}))
                                result = run_render_job(ffmpeg_path, native, progress=progress, cancelled=cancelled, trace=trace)
                                if 'parallel_selection' in native.completion_metadata:
                                    job.export_context['parallel_decision'] = native.completion_metadata['parallel_selection']
                                return result
                            if 'caption_strip' not in prepared_spec or (cancelled and cancelled()):
                                raise
                            # The caption rectangle on the card did not work here: the previous route, unchanged.
                            from .export_run_log import note_export
                            from .gpu_caption_strip import remember_failure
                            remember_failure(ffmpeg_path)
                            note_export('caption_strip_fallback', dict(reason=str(error)[:2000]))
                            native = replace(native, export_context=dict(native.export_context,
                                native_windows={key: value for key, value in prepared_spec.items() if key != 'caption_strip'}))
                            result = run_render_job(ffmpeg_path, native, progress=progress, cancelled=cancelled, trace=trace)
                    except ExportFailure as error:
                        reason = str(error).lower()
                        if (spec.get('shader_gpu') or not (spec['geometry'] or native.export_context['native_windows'].get('caption_guard')) or (cancelled and cancelled()) or not any(word in reason for word in
                                ('map frame','mapping','hwmap','device setup failed','no device available for decoder'))):
                            raise
                        fallback_spec = dict(native.export_context['native_windows'],download=True,software_input=True)
                        retry = replace(native,export_context=dict(native.export_context,native_windows=fallback_spec))
                        result = run_render_job(ffmpeg_path,retry,progress=progress,cancelled=cancelled,trace=trace)
                    if spec.get('shader_gpu'):
                        from .gpu_shader_cache import retain_programs
                        retain_programs(ffmpeg_path,folder)
                    if 'parallel_selection' in native.completion_metadata:
                        job.export_context['parallel_decision'] = native.completion_metadata['parallel_selection']
                    return result
            except (ExportFailure, NativeRouteUnavailable) as error:
                if cancelled and cancelled():
                    raise InterruptedError('render cancelled') from error
                if not can_retry_render_route(error):
                    raise
                from .export_run_log import note_export
                from .native_frame_windows import remember_device_failure
                from .gpu_vulkan_device import relearn, failure_notice
                if (spec.get('shader_gpu') and not job.export_context.get('_legacy_gpu_effects')
                        and not job.export_context.get('_vulkan_retried')
                        and relearn(ffmpeg_path, spec.get('vulkan_index', 0))):
                    # Vulkan device 0 was not the NVIDIA card; the listing names the right one. One retry.
                    note_export('native_effects_retry', dict(reason=str(error)))
                    retry = replace(job, export_context=dict(job.export_context, _vulkan_retried=True))
                    return run_render_job(ffmpeg_path, retry, progress=progress, cancelled=cancelled, trace=trace)
                remember_device_failure(spec,error)
                note_export('native_effects_fallback', dict(reason=str(error)))
                job.export_context.setdefault('gpu_effects_notice', failure_notice(error))
                if spec.get('shader_gpu') and not job.export_context.get('_legacy_gpu_effects'):
                    from .native_frame_windows import legacy_device_spec
                    if legacy_device_spec(spec):
                        recovery=replace(job,export_context=dict(job.export_context,_legacy_gpu_effects=True))
                        return run_render_job(ffmpeg_path,recovery,progress=progress,cancelled=cancelled,trace=trace)
                graph = export_range_graph(job.video_graph, job.start_seconds, job.duration_seconds)
        from ..exports.effect_stream import has_video_effects, prepared_effect_job
        if not job.export_context.get('effects_prepared') and (has_video_effects(graph) or delta_seam):
            # Without the Vulkan route, keyframes, masks and the foreground guard can still be
            # composited on the NVIDIA card with CUDA; any doubt or failure lands on the CPU route below.
            from .cuda_effect_route import attempt as cuda_attempt
            exported = cuda_attempt(ffmpeg_path, job, graph, progress=progress, cancelled=cancelled, trace=trace)
            if exported is not None:
                job.export_context.pop('gpu_effects_notice', None)
                return exported
            if unified_enabled() and not delta_seam:
                # Match the original graph, before the legacy effect route
                # splits it into clean sources and sparse raster windows.
                from .unified_export import attempt as unified_attempt
                result = unified_attempt(ffmpeg_path, job, graph, progress=progress, cancelled=cancelled, trace=trace)
                if result is not None:
                    return result
            notice = job.export_context.pop('gpu_effects_notice', '')
            if notice:
                # The GPU effect route was wanted and could not be used: say so on the export page.
                from .export_run_log import note_export
                note_export('gpu_effects_notice', dict(text=notice))
                if progress:
                    progress({'notice': notice, 'fallback': '1'})
            try:
                with prepared_effect_job(ffmpeg_path, job, cancelled=cancelled, progress=progress, advanced=False, ranged=graph, resolve_clean=True,
                                         include_seam=delta_seam) as prepared:
                    if job.settings.incremental:
                        from .delta_export import bind_transition
                        bind_transition(prepared, graph)
                    return run_render_job(ffmpeg_path, prepared, progress=progress, cancelled=cancelled, trace=trace)
            except (ExportFailure, CommandLineTooLong) as error:
                if cancelled and cancelled():
                    raise InterruptedError('render cancelled')
                if not can_retry_render_route(error) or job.export_context.get('damage_recovery'):
                    raise
                # Rebuild from the original effect graph. Retrying its stripped
                # FFmpeg graph would silently lose effects and foreground masks.
                recovery = replace(job, export_context=dict(job.export_context, damage_recovery=True))
                if progress:
                    progress({'notice': '效果压制失败，已改用逐帧合成重新压制。', 'fallback': '1'})
                with prepared_effect_job(ffmpeg_path, recovery, cancelled=cancelled, progress=progress,
                                         advanced=False, ranged=graph, resolve_clean=True) as prepared:
                    return run_render_job(ffmpeg_path, prepared, progress=progress, cancelled=cancelled, trace=trace)
        job = replace(job, video_graph=resolve_video_graph(graph, ffmpeg_path, cancelled=cancelled,
                seekable=not job.export_context.get('effects_prepared')))
        validate_export_config(job)
        from ..media.media_availability import export_sources, probe_sources, recent_results, require_available
        start_ms = (job.start_seconds or 0) * 1000
        end_ms = start_ms + job.duration_seconds * 1000 if job.duration_seconds else float('inf')
        sources = export_sources(job.video_graph, start_ms, end_ms)
        from .native_frame_windows import verified_source
        sources = [p for p in sources if not verified_source(job.export_context.get('native_windows'),p)]
        if cancelled and cancelled():
            raise InterruptedError('render cancelled')
        if sources:
            # A recent probe can save FFprobe, but age alone cannot authorize a file.
            require_available(probe_sources(sources, decode=True, timeout=6, cancel_check=cancelled,
                                            previous=recent_results(sources, decode=True), require_current=True))
        if Path(job.output_path).exists() and not job.overwrite_existing:
            raise FileExistsError(f"输出文件已存在: {job.output_path}")
        from .export_filtergraph import simple_video_clips
        if simple_video_clips(job.video_graph) is not None:
            from .export_run_log import note_export
            route = dict(route='direct_filtergraph', reason='concatenated default-geometry clips and FFmpeg overlay layers', intermediate_video=False)
            note_export('export_route', route)
            if trace:
                trace('export_route', route)
            graph = job.video_graph
            source_fps = graph.get('fps')
            if not source_fps and not job.settings.fps:
                from fractions import Fraction
                result = _run_probe([str(Path(ffmpeg_path).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')),
                    '-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate','-of','json',job.media_path])
                source_fps = float(Fraction(json.loads(result.stdout)['streams'][0]['avg_frame_rate']))
            prepared = replace(job, direct_video_graph=graph, video_graph=None, edit_segments=(),
                               duration_seconds=job.duration_seconds or graph['duration_ms']/1000-(job.start_seconds or 0),
                               settings=replace(job.settings, fps=job.settings.fps or source_fps))
            try:
                return run_render_job(ffmpeg_path, prepared, progress=progress, cancelled=cancelled, trace=trace)
            except Exception as error:
                # The direct graph runs FFmpeg with -xerror; damaged recordings
                # (bad packets) stop it. The raster compositor skips damaged
                # packets like players do, so retry the export there once.
                if isinstance(error, InterruptedError) or (cancelled and cancelled()):
                    raise
                from .export_failure import ExportFailure
                from .parallel_video_export import SplitSegmentMismatch
                unjoined = isinstance(error, SplitSegmentMismatch)
                if (not unjoined and (not isinstance(error, ExportFailure) or error.evidence.get('category') != 'input_media')
                        or job.export_context.get('effects_prepared') or job.export_context.get('damage_recovery')):
                    raise
                from .mp4_source_ranges import truncation_check
                if not unjoined and any(map(truncation_check(job.video_graph, job), sources)):
                    raise  # preserve the original decoder evidence for a file physically cut short
                fallback = dict(route='raster_compositor', reason='split_mismatch' if unjoined else 'input_media', attempt=1, limit=1,
                                direct_error=str(error)[:2000])
                job = replace(job, export_context=dict(job.export_context, damage_recovery=True))
                note_export('export_route_fallback', fallback)
                if trace:
                    trace('export_route_fallback', fallback)
                if progress:
                    progress({'notice': '分段编码规格不同，已改用逐帧合成重新压制。' if unjoined else
                              '直接压制遇到源视频解码错误，已改用逐帧合成路线重新压制。', 'fallback': '1'})
        if 'windows' in (job.export_context.get('native_windows') or {}):
            raise NativeRouteUnavailable('resolved graph requires full composition')
        from .video_export import prepared_video_job
        if cancelled and cancelled():
            raise InterruptedError('render cancelled before raster preflight')
        if unified_enabled() and not job.export_context.get('effects_prepared'):
            from .unified_export import attempt as unified_attempt
            result = unified_attempt(ffmpeg_path, job, job.video_graph, progress=progress, cancelled=cancelled, trace=trace)
            if result is not None:
                return result
        # Native captions burn in the same final encode: stream composed
        # frames into it instead of writing and re-reading a lossless file.
        with prepared_video_job(ffmpeg_path, job, cancelled=cancelled, progress=progress, stream=True) as prepared:
            return run_render_job(ffmpeg_path, prepared, progress=progress, cancelled=cancelled, trace=trace)
    output = Path(job.output_path).resolve()
    if output.exists() and not job.overwrite_existing:
        raise FileExistsError(f"输出文件已存在: {output}")
    if progress and not job.composition_resolved:
        progress(export_progress(
            STAGE_PREPARE_PROJECT,
            message="正在解析工程并检查输入文件…",
        ))
    current = job
    if current.settings.encoder == 'auto':
        current = replace(current, settings=replace(current.settings,
            encoder=select_encoder(ffmpeg_path, current.settings)))
    from .smart_gop import has_receipts
    short = current.export_context.get('_short_command')
    if not short and not current.export_context.get('delivery_mode') and (current.export_context.get('smart_gop_receipt') or has_receipts()):
        from .smart_gop import attempt as try_smart_gop
        result = try_smart_gop(ffmpeg_path,current,progress=progress,cancelled=cancelled,trace=trace)
        if result is not None:
            return result
    if current.direct_video_graph and not short:
        # The short, direct FFmpeg graph bypasses fitted_command entirely.
        # Prepare its dry tracks before choosing a serial or parallel encode.
        # A replaced track is already on the project clock and has rate 1.
        sound = current.direct_video_graph.get('audio_mix')
        if sound and current.settings.audio_codec != 'none':
            from .tempo_delivery import prepared_mix
            with prepared_mix(ffmpeg_path, current, sound, cancelled, progress) as staged:
                if staged is not sound:
                    graph = dict(current.direct_video_graph, audio_mix=staged)
                    return run_render_job(ffmpeg_path, replace(current, direct_video_graph=graph),
                                          progress=progress, cancelled=cancelled, trace=trace)
        from .transition_cuda import attempt as try_device
        result = try_device(ffmpeg_path,current,progress=progress,cancelled=cancelled,trace=trace)
        if result is not None:
            return result
        from .command_budget import fitted_job, overflows
        native = current.export_context.get('native_windows') or {}
        if 'windows' not in native and overflows(ffmpeg_path, current):
            # One process cannot be given this many files. Sum the sound first;
            # if the picture alone is still too long, encode it in ranges.
            with fitted_job(ffmpeg_path, current, cancelled=cancelled, progress=progress) as fitted:
                if fitted.export_context['_split_command']:
                    effect = current.export_context.get('effect_stream') or {}
                    if native:
                        from .native_frame_windows import NativeRouteUnavailable
                        raise NativeRouteUnavailable('command line too long')
                    if effect and not effect.get('sliceable'):
                        raise CommandLineTooLong()
                return run_render_job(ffmpeg_path, fitted, progress=progress, cancelled=cancelled, trace=trace)
    from .parallel_video_export import NativeSegmentMismatch, parallel_native_supported, render_parallel_native
    parallel = parallel_native_supported(current,ffmpeg_path)
    spec = current.export_context.get('native_windows') or {}
    needs_windows = len(spec.get('runs',())) > 1 or any(b-a>8192 for a,b,_ in spec.get('runs',()))
    selection = current.export_context.get('parallel_decision', {})
    disk_ready = selection.get('free_disk_bytes',0) >= selection.get('required_bytes',float('inf'))
    workspace_ready = disk_ready and selection.get('available_memory_bytes',0) >= selection.get('required_memory_bytes',float('inf'))
    # The windows of a rough cut run one after another when a single session is all there is. Every other route
    # opens all the cuts at once and needs more memory, so a short budget is no reason to leave this one.
    one_by_one = 'windows' in spec and disk_ready
    split = bool(current.export_context.get('_split_command'))
    from .delta_export import plan
    delta = plan(ffmpeg_path, current, cancelled)
    if delta:
        current = replace(current, export_context=dict(current.export_context, _delta_index=delta))
    elif progress and current.settings.incremental:
        reason = current.completion_metadata['delta']['reason']
        progress({'notice':'不能续算，改为完整渲染：'+reason, 'recovery_reason':reason, 'fallback':'1'})
    if delta or parallel or split or one_by_one or (needs_windows and workspace_ready):
        try:
            return render_parallel_native(ffmpeg_path, current, progress=progress, cancelled=cancelled, trace=trace)
        except NativeSegmentMismatch as error:
            if delta:
                from .delta_export import fallback
                fallback(current, '分段编码规格不一致')
                current.export_context.pop('_delta_index', None)
            decision = current.export_context['parallel_decision']
            decision.update(segments=1, reason=str(error))
            current.completion_metadata.update(parallel_selection=decision,parallel_segments=1)
            if progress:
                progress({'notice':'分段编码规格不同，已改用连续单路编码。',
                          'recovery_reason':'分段规格或帧时钟不一致，不能安全拼接', 'fallback':'1'})
        except Exception as error:
            # A driver can exhaust its session budget after the initial target
            # probe. Retry only that resource failure, after all children and
            # private files have been closed by the parallel route.
            from .parallel_video_export import session_exhausted
            if (selection.get('segments') == 1 or not session_exhausted(error)
                    or current.completion_metadata.get('published_monotonic')
                    or (cancelled and cancelled())):
                raise
            from .export_run_log import note_export
            note_export('parallel_retry', dict(segments=1, reason='NVENC concurrent session budget exhausted', error=str(error)))
            from .export_acceleration import note_session_failure
            try:note_session_failure(current)
            except (OSError,ValueError,TypeError):pass
            if progress: progress({'notice':'显卡并行编码会话不足，已改为单路重试。', 'fallback': '1'})
            decision=current.export_context.get('parallel_decision', {})
            decision.update(segments=1,reason='NVENC concurrent session budget exhausted; single-session retry')
            current.completion_metadata['parallel_selection']=decision
            current.completion_metadata['parallel_segments']=1
            current = replace(current, export_context=dict(current.export_context, parallel_segments=1))
            if split or delta:
                # Lower concurrency only. Keep the exact segment plan and
                # reread the windows already committed by this attempt.
                return render_parallel_native(ffmpeg_path, current, progress=progress, cancelled=cancelled, trace=trace)
    if 'windows' in (current.export_context.get('native_windows') or {}):
        from .native_frame_windows import NativeRouteUnavailable
        raise NativeRouteUnavailable('rough cut requires compatible parallel sessions')
    decision = current.export_context.get('parallel_decision', {})
    if decision.get('requested_segments', 1) > 1 and decision.get('segments') == 1 and progress:
        progress({'notice':'当前路线或可用内存、临时磁盘不满足双路条件，本次使用单路；选择原因已记录。'})
    preview = None
    try:
        if current.preview_callback and not current.edit_segments:
            from .export_preview import ExportPreview
            preview = ExportPreview(current.preview_callback, current.start_seconds or 0, job=current,
                warning=(lambda text:progress({'notice':text})) if progress else None)
            current = replace(current, preview_url=preview.url)
        return _run_render_attempt(ffmpeg_path, current, progress=progress, cancelled=cancelled, trace=trace)
    finally:
        if preview:
            preview.close()


def preview_job(
    media_path: str,
    ass_path: str,
    output_path: str,
    settings: RenderSettings,
    playhead_seconds: float,
    media_duration_seconds: float = 0.0,
) -> RenderJob:
    duration = 10.0 if media_duration_seconds <= 0 else min(10.0, media_duration_seconds)
    start = max(0.0, float(playhead_seconds) - duration / 2)
    if media_duration_seconds > 0:
        start = min(start, max(0.0, media_duration_seconds - duration))
    return RenderJob(
        media_path,
        ass_path,
        output_path,
        settings,
        start,
        duration,
        overwrite_existing=True,
    )
