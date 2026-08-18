"""Shared FFmpeg ASS burn-in pipeline for preview and final Studio renders."""

from __future__ import annotations

import os
import json
import re
import subprocess
import threading
import time
import uuid
from dataclasses import replace
from functools import lru_cache
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable


VIDEO_ENCODERS = {
    "h264": ("h264_nvenc", "h264_qsv", "h264_amf", "libx264"),
    "hevc": ("hevc_nvenc", "hevc_qsv", "hevc_amf", "libx265"),
    "av1": ("av1_nvenc", "av1_qsv", "av1_amf", "libaom-av1"),
}
CONTAINER_CODECS = {
    "mp4": ("h264", "hevc", "av1"),
    "mkv": ("h264", "hevc", "av1"),
    "mov": ("h264", "hevc"),
    "webm": ("av1",),
    "flv": ("h264",),
}


def windows_subprocess_kwargs() -> dict:
    """Return no-console subprocess flags shared by every FFmpeg probe."""
    if os.name != "nt":
        return {"shell": False}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    return {
        "shell": False,
        "startupinfo": startupinfo,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }


def _capability_cache_path() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return root / "2ByteASR" / "SubtitleStudio" / "encoder-capabilities.json"


def _ffmpeg_signature(ffmpeg_path: str | os.PathLike[str]) -> dict[str, int | str]:
    path = Path(ffmpeg_path).resolve()
    stat = path.stat()
    return {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _run_probe(command: list[str], *, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        **windows_subprocess_kwargs(),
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

    def validate(self) -> None:
        self.container = self.container.lower()
        self.codec = self.codec.lower()
        self.quality_mode = self.quality_mode.lower()
        if self.container not in CONTAINER_CODECS:
            raise ValueError("unsupported container")
        if self.codec not in VIDEO_ENCODERS:
            raise ValueError("codec must be h264, hevc or av1")
        if self.codec not in CONTAINER_CODECS[self.container]:
            raise ValueError(f"{self.codec} is not supported in {self.container}")
        if self.quality_mode not in {"crf", "cq", "vbr", "bitrate"}:
            raise ValueError("unsupported quality mode")
        if not 0 <= int(self.quality) <= 63:
            raise ValueError("quality must be between 0 and 63")
        if int(self.bitrate_kbps) <= 0 or int(self.max_bitrate_kbps) <= 0:
            raise ValueError("bitrate must be positive")
        if (self.width < 0 or self.height < 0) or bool(self.width) != bool(self.height):
            raise ValueError("width and height must both be source or positive")
        if self.audio_codec not in {"copy", "aac", "opus"}:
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


@lru_cache(maxsize=8)
def available_encoders(ffmpeg_path: str | os.PathLike[str]) -> set[str]:
    completed = _run_probe(
        [str(ffmpeg_path), "-hide_banner", "-encoders"],
        timeout=20,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-1200:])
    names = set()
    for line in completed.stdout.splitlines():
        match = re.match(r"^\s*[A-Z\.]{6}\s+(\S+)", line)
        if match:
            names.add(match.group(1))
    return names


def encoder_choices(ffmpeg_path: str | os.PathLike[str], codec: str) -> list[str]:
    cached = load_encoder_capabilities(ffmpeg_path)
    if cached is not None:
        values = cached.get("available_by_codec", {}).get(str(codec).lower(), [])
        if isinstance(values, list):
            return [str(value) for value in values]
    available = available_encoders(ffmpeg_path)
    return [
        name
        for name in VIDEO_ENCODERS[str(codec).lower()]
        if name in available and probe_encoder(str(Path(ffmpeg_path).resolve()), name)
    ]


@lru_cache(maxsize=32)
def probe_encoder(ffmpeg_path: str, encoder: str) -> bool:
    if encoder.startswith("lib"):
        return True
    null_target = "NUL" if os.name == "nt" else "/dev/null"
    try:
        completed = subprocess.run(
            [
                ffmpeg_path,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=size=64x64:rate=1",
                "-frames:v",
                "1",
                "-an",
                "-c:v",
                encoder,
                "-f",
                "null",
                null_target,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=12,
            **windows_subprocess_kwargs(),
        )
        return completed.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def load_encoder_capabilities(
    ffmpeg_path: str | os.PathLike[str],
) -> dict | None:
    """Load a cache only when it belongs to this exact FFmpeg binary."""
    try:
        payload = json.loads(_capability_cache_path().read_text(encoding="utf-8"))
        if payload.get("ffmpeg") == _ffmpeg_signature(ffmpeg_path):
            return payload
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return None


def scan_encoder_capabilities(ffmpeg_path: str | os.PathLike[str]) -> dict:
    """Detect listed and genuinely usable encoders, then persist the result."""
    path = str(Path(ffmpeg_path).resolve())
    version = _run_probe([path, "-hide_banner", "-version"])
    if version.returncode != 0:
        raise RuntimeError(version.stderr[-1200:])
    muxers = _run_probe([path, "-hide_banner", "-muxers"])
    encoders = available_encoders(path)
    hwaccels = _run_probe([path, "-hide_banner", "-hwaccels"])
    available_by_codec: dict[str, list[str]] = {}
    failures: dict[str, str] = {}
    for codec, candidates in VIDEO_ENCODERS.items():
        working = []
        for encoder in candidates:
            if encoder not in encoders:
                failures[encoder] = "not listed by this FFmpeg build"
            elif probe_encoder(path, encoder):
                working.append(encoder)
            else:
                failures[encoder] = "synthetic 1-frame probe failed"
        available_by_codec[codec] = working
    audio_encoders = sorted(
        name for name in encoders if name in {"aac", "libopus", "opus", "flac", "pcm_s16le"}
    )
    payload = {
        "schema": 1,
        "scanned_at": int(time.time()),
        "ffmpeg": _ffmpeg_signature(path),
        "ffmpeg_version": (version.stdout.splitlines() or [""])[0],
        "muxers": sorted(set(re.findall(r"^\s*[D\.][E\.]\s+(\S+)", muxers.stdout, re.MULTILINE))),
        "video_encoders": sorted(encoders),
        "audio_encoders": audio_encoders,
        "hwaccels": [line.strip() for line in hwaccels.stdout.splitlines()[1:] if line.strip()],
        "available_by_codec": available_by_codec,
        "probe_failures": failures,
    }
    target = _capability_cache_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)
    return payload


def start_encoder_capability_scan(ffmpeg_path: str | os.PathLike[str]) -> threading.Thread | None:
    """Warm the persistent cache without delaying first paint."""
    if load_encoder_capabilities(ffmpeg_path) is not None:
        return None

    def work() -> None:
        try:
            scan_encoder_capabilities(ffmpeg_path)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            pass

    worker = threading.Thread(target=work, daemon=True, name="encoder-capability-scan")
    worker.start()
    return worker


def select_encoder(ffmpeg_path: str | os.PathLike[str], settings: RenderSettings) -> str:
    choices = encoder_choices(ffmpeg_path, settings.codec)
    if settings.encoder != "auto":
        if settings.encoder not in choices:
            raise RuntimeError(f"encoder is not available: {settings.encoder}")
        return settings.encoder
    if not choices:
        raise RuntimeError(f"no FFmpeg encoder is available for {settings.codec}")
    return choices[0]


def _filter_path(path: str | os.PathLike[str]) -> str:
    value = str(Path(path).resolve()).replace("\\", "/")
    value = value.replace(":", r"\:").replace("'", r"\'")
    return f"'{value}'"


def _quality_arguments(encoder: str, settings: RenderSettings) -> list[str]:
    mode = settings.quality_mode
    if encoder.endswith("_nvenc"):
        if mode in {"cq", "crf"}:
            return ["-rc", "vbr", "-cq", str(settings.quality), "-b:v", "0"]
        if mode == "vbr":
            return [
                "-rc", "vbr", "-b:v", f"{settings.bitrate_kbps}k",
                "-maxrate", f"{settings.max_bitrate_kbps}k",
            ]
        return ["-rc", "cbr", "-b:v", f"{settings.bitrate_kbps}k"]
    if encoder.endswith("_qsv"):
        if mode in {"cq", "crf"}:
            return ["-global_quality", str(settings.quality)]
        return ["-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k"]
    if encoder.endswith("_amf"):
        if mode in {"cq", "crf"}:
            return ["-rc", "cqp", "-qp_i", str(settings.quality), "-qp_p", str(settings.quality)]
        return ["-rc", "vbr_peak", "-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k"]
    if mode in {"crf", "cq"}:
        return ["-crf", str(settings.quality)]
    return ["-b:v", f"{settings.bitrate_kbps}k", "-maxrate", f"{settings.max_bitrate_kbps}k"]


def build_render_command(
    ffmpeg_path: str | os.PathLike[str],
    job: RenderJob,
) -> list[str]:
    settings = job.settings
    settings.validate()
    media = Path(job.media_path).resolve()
    ass = Path(job.ass_path).resolve()
    output = Path(job.output_path).resolve()
    if not media.is_file():
        raise FileNotFoundError(media)
    if not ass.is_file():
        raise FileNotFoundError(ass)
    if output.suffix.lower() != f".{settings.container}":
        raise ValueError("output extension does not match container")
    encoder = select_encoder(ffmpeg_path, settings)
    command = [str(Path(ffmpeg_path).resolve()), "-hide_banner", "-loglevel", "warning", "-y"]
    if job.start_seconds is not None:
        command.extend(["-ss", f"{max(0.0, float(job.start_seconds)):.3f}"])
    command.extend(["-i", str(media)])
    if job.duration_seconds is not None:
        command.extend(["-t", f"{max(0.05, float(job.duration_seconds)):.3f}"])
    ass_filter = f"ass=filename={_filter_path(ass)}"
    if settings.font_directory:
        ass_filter += f":fontsdir={_filter_path(settings.font_directory)}"
    filters = [ass_filter]
    if settings.width and settings.height:
        filters.append(f"scale={settings.width}:{settings.height}")
    command.extend(["-map", "0:v:0", "-map", "0:a?", "-vf", ",".join(filters)])
    command.extend(["-c:v", encoder, *_quality_arguments(encoder, settings)])
    if settings.preset:
        command.extend(["-preset", settings.preset])
    if settings.profile:
        command.extend(["-profile:v", settings.profile])
    if settings.level:
        command.extend(["-level:v", settings.level])
    if settings.pixel_format:
        command.extend(["-pix_fmt", settings.pixel_format])
    if settings.fps > 0:
        command.extend(["-r", f"{settings.fps:g}"])
    if settings.gop > 0:
        command.extend(["-g", str(settings.gop)])
    if settings.b_frames >= 0:
        command.extend(["-bf", str(settings.b_frames)])
    if settings.audio_codec == "copy":
        command.extend(["-c:a", "copy"])
    else:
        command.extend(["-c:a", settings.audio_codec, "-b:a", f"{settings.audio_bitrate_kbps}k"])
        if settings.audio_sample_rate:
            command.extend(["-ar", str(settings.audio_sample_rate)])
        if settings.audio_channels:
            command.extend(["-ac", str(settings.audio_channels)])
    if settings.container in {"mp4", "mov"}:
        command.extend(["-movflags", "+faststart"])
    command.extend(["-progress", "pipe:1", "-nostats", str(output)])
    return command


def _software_encoder(codec: str) -> str:
    return {"h264": "libx264", "hevc": "libx265", "av1": "libaom-av1"}[codec]


def render_fallback_job(job: RenderJob, error: BaseException) -> tuple[RenderJob, str] | None:
    """Return one conservative retry for a known encoder or audio-copy failure."""
    message = str(error).lower()
    encoder = str(job.settings.encoder or "")
    hardware_markers = (
        "nvenc", "qsv", "amf", "no capable", "device setup", "cannot load",
        "initializing output stream", "function not implemented",
    )
    if encoder.endswith(("_nvenc", "_qsv", "_amf")) and any(
        marker in message for marker in hardware_markers
    ):
        software = _software_encoder(job.settings.codec)
        return (
            replace(job, settings=replace(job.settings, encoder=software)),
            f"硬件编码不可用，已自动改用 {software}。",
        )
    audio_markers = (
        "codec not currently supported", "could not find tag", "muxer does not support",
        "audio codec", "incorrect codec parameters",
    )
    if job.settings.audio_codec == "copy" and any(marker in message for marker in audio_markers):
        return (
            replace(job, settings=replace(job.settings, audio_codec="aac")),
            "源音频不能直接复制，已自动改用 AAC。",
        )
    return None


def _run_render_attempt(
    ffmpeg_path: str | os.PathLike[str],
    job: RenderJob,
    *,
    progress: Callable[[dict[str, str]], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    output = Path(job.output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(
        f".{output.stem}.{uuid.uuid4().hex}.partial{output.suffix}"
    )
    command = build_render_command(
        ffmpeg_path,
        replace(job, output_path=str(temporary)),
    )
    startupinfo = None
    creationflags = 0
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        startupinfo=startupinfo,
        creationflags=creationflags,
    )
    current: dict[str, str] = {}
    stderr_chunks: list[str] = []

    def drain_stderr() -> None:
        if process.stderr:
            for line in process.stderr:
                stderr_chunks.append(line)
                if len(stderr_chunks) > 400:
                    del stderr_chunks[:100]

    stderr_thread = threading.Thread(
        target=drain_stderr, daemon=True, name="studio-render-stderr"
    )
    stderr_thread.start()
    try:
        while True:
            if cancelled and cancelled():
                raise InterruptedError("render cancelled")
            line = process.stdout.readline() if process.stdout else ""
            if not line:
                if process.poll() is not None:
                    break
                continue
            key, separator, value = line.strip().partition("=")
            if separator:
                current[key] = value
                if key == "progress" and progress:
                    progress(dict(current))
                    current.clear()
        return_code = process.wait()
        stderr_thread.join(timeout=2.0)
        if return_code != 0:
            raise RuntimeError(f"FFmpeg render failed: {''.join(stderr_chunks)[-2000:]}")
    except BaseException:
        if process.poll() is None:
            process.kill()
            process.wait()
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    if not temporary.is_file() or temporary.stat().st_size <= 0:
        raise RuntimeError("FFmpeg completed without a playable output file")
    os.replace(temporary, output)
    return output


def run_render_job(
    ffmpeg_path: str | os.PathLike[str],
    job: RenderJob,
    *,
    progress: Callable[[dict[str, str]], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    output = Path(job.output_path).resolve()
    if output.exists() and not job.overwrite_existing:
        raise FileExistsError(f"输出文件已存在: {output}")
    current = job
    attempted: set[tuple[str, str]] = set()
    while True:
        key = (current.settings.encoder, current.settings.audio_codec)
        if key in attempted:
            raise RuntimeError("render fallback repeated the same settings")
        attempted.add(key)
        try:
            return _run_render_attempt(
                ffmpeg_path, current, progress=progress, cancelled=cancelled
            )
        except InterruptedError:
            raise
        except Exception as exc:
            fallback = render_fallback_job(current, exc)
            if fallback is None:
                raise
            current, notice = fallback
            if progress:
                progress({"notice": notice})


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
