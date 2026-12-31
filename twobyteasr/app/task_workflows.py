"""Local deliverables only. These workers never need an open Studio document."""
import json
import threading
from pathlib import Path
import subprocess
import tempfile
import time
import wave

from ..exports.srt_codec import parse_srt
from ..storage.atomic_files import write_text_atomic
from ..system.platform_media import ffmpeg_tool
from ..system.processes import popen_hidden_subprocess, stop_process_tree, run_hidden_subprocess
from ..system.task_center import Task, fingerprint

MEDIA = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wav", ".mp3", ".m4a", ".flac", ".ts"}
STEPS = {"audio": ("提取音频", ".wav"), "thumbnail": ("生成缩略图", ".jpg"),
         "wave": ("分析波形", ".peaks.json"), "encode": ("转码 H.264", ".mp4"),
         "quality": ("检查 SRT 字幕", ".check.txt"), "text": ("导出字幕文稿", ".txt")}


def media(ctx):
    task = ctx.task
    options = {
        "audio": ["-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le"],
        "thumbnail": ["-frames:v", "1", "-vf", "scale=min(640\\,iw):-2", "-update", "1"],
        "encode": ["-c:v", "libx264", "-crf", "18", "-preset", "fast", "-c:a", "aac"],
    }
    label = STEPS[task.kind][0]
    ctx.report(label)
    args = [ffmpeg_tool(), "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-protocol_whitelist", "file", "-threads", "1", "-filter_threads", "1", "-i", task.input,
            *options[task.kind], "-threads", "1", "-progress", "pipe:1", ctx.target]
    duration = 0.
    if task.kind != "thumbnail":
        try:
            probe = run_hidden_subprocess(
                [ffmpeg_tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
                 "-show_entries", "format=duration", "-of", "csv=p=0", task.input],
                purpose="Task center duration", capture_output=True, timeout=3)
            duration = float(probe.stdout.strip())
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    ctx.report(label)
    with tempfile.TemporaryFile() as log:
        proc = popen_hidden_subprocess(args, purpose="Task center FFmpeg", own_process_tree=True,
                                      stdout=subprocess.PIPE, stderr=log, stdin=subprocess.DEVNULL)
        seconds = 0.

        def drain():
            nonlocal seconds
            with proc.stdout:
                for line in proc.stdout:
                    if line.startswith(b"out_time_us="):
                        try:
                            seconds = float(line.partition(b"=")[2]) / 1e6
                        except ValueError:
                            continue

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        try:
            start = time.monotonic()
            while proc.poll() is None:
                ctx.report(f"{label}  {int(seconds)}s", seconds/duration if duration>0 else 0.)
                if time.monotonic() - start > 36000:
                    raise TimeoutError("转码超时")
                ctx.stop.wait(.1)
            if proc.returncode or not ctx.target.exists() or not ctx.target.stat().st_size:
                log.seek(max(0, log.tell() - 320))
                raise ValueError("FFmpeg 未生成有效文件 " + log.read().decode(errors="replace"))
        finally:
            if proc.poll() is None:
                stop_process_tree(proc)
                proc.wait(timeout=3)
            reader.join(timeout=1)


def waveform(ctx):
    import numpy as np
    path, digest = ctx.inputs[ctx.task.params["audio"]]
    peaks = []
    with wave.open(path) as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (16000, 1, 2):
            raise ValueError("需要 16 kHz 单声道 PCM")
        total = stream.getnframes()
        if ctx.checkpoint.exists():
            saved = json.loads(ctx.checkpoint.read_text(encoding="utf-8-sig"))
            if saved["digest"] == digest:
                peaks = saved["peaks"]
                stream.setpos(min(total, len(peaks) * 1600))
        while stream.tell() < total:
            ctx.report("分析波形", stream.tell() / total)
            raw = stream.readframes(1600 * 600)
            if not raw:
                raise ValueError("音频不完整")
            values = np.frombuffer(raw, dtype="<i2").astype("int32")
            padded = np.pad(values, (0, -len(values) % 1600))
            peaks.extend(np.abs(padded.reshape(-1, 1600)).max(axis=1).tolist())
            write_text_atomic(ctx.checkpoint, json.dumps(dict(digest=digest, peaks=peaks)))
    ctx.target.write_text(json.dumps(dict(interval_ms=100, peaks=peaks)), encoding="utf8")


def subtitle(ctx):
    ctx.report("解析字幕")
    path = Path(ctx.task.input)
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("请分段检查大于 16 MB 的字幕")
    rows, errors = parse_srt(path.read_text(encoding="utf-8-sig"))
    if ctx.task.kind == "text":
        if errors or not rows:
            raise ValueError("字幕格式有误，请先检查 SRT")
        text = "\n".join(r.text for r in rows)
    else:
        for i, row in enumerate(rows):
            if i and row.start_ms < rows[i - 1].end_ms:
                errors.append((i + 1, "与前一条重叠"))
            if not row.text.strip():
                errors.append((i + 1, "空字幕"))
        text = f"{len(rows)} 条字幕，{len(errors)} 个问题\n"
        text += "\n".join(f"第 {n} 条  {msg}" for n, msg in errors)
    ctx.target.write_text(text, encoding="utf8")


HANDLERS = dict(audio=media, thumbnail=media, encode=media, wave=waveform, quality=subtitle, text=subtitle)


def files(paths):
    for name in paths:
        path = Path(name)
        for item in path.iterdir() if path.is_dir() else [path]:
            if item.suffix.lower() in MEDIA | {".srt"} and item.is_file() and ".tb-" not in item.name:
                yield item.resolve()


def workflow(path, steps, stop=None):
    """Plan in displayed order. Only wave actually consumes audio."""
    import hashlib
    identity = fingerprint(path, stop)
    group = hashlib.sha256(json.dumps([str(path), identity, 1]).encode()).hexdigest()
    audio = ""
    for i, kind in enumerate(steps):
        if (path.suffix.lower() == ".srt") != (kind in ("quality", "text")):
            raise ValueError(f"{path.name} 不适用于{STEPS[kind][0]}")
        if kind == "wave" and not audio:
            raise ValueError("请将「提取音频」放在「分析波形」之前")
        key = group + "-" + kind
        if kind == "audio":
            audio = key
        target = path.with_name(path.name + ".tb-" + kind + STEPS[kind][1])
        yield Task(key, kind, group, parent=audio if kind == "wave" else "",
                   deps=(audio,) if kind == "wave" else (), priority=-i, input=str(path),
                   identity=identity, output=str(target), params={"audio": audio} if kind == "wave" else {},
                   recovery="checkpoint" if kind == "wave" else "restart",
                   needs=dict(cpu=1, disk=1, ram=512, space=32 if kind != "encode" else 256))
