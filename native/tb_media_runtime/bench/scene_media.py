"""Generated 4K SDR fixtures only. No microphone, playback or system volume controls."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


WIDTH, HEIGHT, RATE, SECONDS = 3840, 2160, 60, 12
SOURCES = {"h264": 997, "hevc": 1601}


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def save(path, value):
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if path.exists():
        if path.read_text(encoding="utf8") != payload:
            raise RuntimeError(f"Frozen fixture changed, choose a new empty output directory: {path}")
        return
    with path.open("x", encoding="utf8", newline="\n") as stream:
        stream.write(payload)


def run(args, timeout):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True).stdout


def command(codec, output):
    # Diagnostic luma codes in the top 270 rows. Little endian left to right:
    # 10 frame bits, 1 codec bit, 1 white synchronization bit.
    filters = ["hflip", "hue=h=115"] if codec == "hevc" else []
    filters.append("drawbox=x=0:y=0:w=iw:h=ih/8:c=black:t=fill")
    for bit in range(12):
        if bit == 10 and codec != "hevc":
            continue
        gate = f":enable='bitand(n,{1 << bit})'" if bit < 10 else ""
        filters.append(f"drawbox=x=iw*{bit}/12:y=0:w=iw/12:h=ih/8:c=white:t=fill{gate}")
    font = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts/consola.ttf"
    font_path = font.as_posix().replace(":", r"\:")
    filters.append(f"drawtext=fontfile='{font_path}':text='{codec.upper()}   %{{n}}':x=180:y=355:"
                   "fontsize=110:fontcolor=white:box=1:boxcolor=black@0.8:boxborderw=18")
    # Encode quiet, distinguishable arbitrary test signals into the fixtures.
    # Each original audio track peaks below -40 dBFS before mixing.
    tone = f"aevalsrc=0.009*sin(2*PI*{SOURCES[codec]}*t):s=48000:d={SECONDS}"
    return [shutil.which("ffmpeg") or "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-n",
            "-filter_threads", "3", "-f", "lavfi", "-i",
            f"testsrc2=size={WIDTH}x{HEIGHT}:rate={RATE}:duration={SECONDS}",
            "-f", "lavfi", "-i", tone, "-map", "0:v:0", "-map", "1:a:0",
            "-vf", ",".join(filters), "-fps_mode", "passthrough",
            "-c:v", f"{codec}_nvenc", "-preset", "p4", "-g", "60", "-bf", "2",
            "-rc", "constqp", "-qp", "19", "-pix_fmt", "yuv420p", "-color_range", "tv",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-tag:v", "hvc1" if codec == "hevc" else "avc1",
            "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-ac", "2", "-threads", "3",
            "-video_track_timescale", "60000", "-movflags", "+faststart", str(output)]


def verify_pts(path):
    # Demux only. Check individual presentation times as well as the declared
    # average cadence (B-frames arrive in decode order).
    result = json.loads(run([shutil.which("ffprobe") or "ffprobe", "-v", "error",
                            "-select_streams", "v:0", "-show_packets", "-show_entries",
                            "packet=pts,duration:stream=time_base", "-of", "json", str(path)], 25))
    timeline = sorted((packet["pts"], packet["duration"]) for packet in result["packets"])
    if result["streams"][0]["time_base"] != "1/60000" or timeline != [
            (n*1000, 1000) for n in range(SECONDS*RATE)]:
        raise RuntimeError(f"Source cadence mismatch: {path}")
    return dict(frames=len(timeline), first=timeline[0][0], last=timeline[-1][0],
                duration=1000, time_base="1/60000")


def verify(path, codec):
    # Run the diagnostic decoder independently of every timed GPU path.
    probe = json.loads(run([shutil.which("ffprobe") or "ffprobe", "-v", "error",
                            "-show_streams", "-count_packets", "-of", "json", str(path)], 25))
    v, a = probe["streams"]
    required = dict(codec_name=codec, width=WIDTH, height=HEIGHT, avg_frame_rate=f"{RATE}/1",
                    pix_fmt="yuv420p", color_range="tv", color_space="bt709", color_transfer="bt709",
                    color_primaries="bt709", nb_read_packets=str(RATE * SECONDS))
    if any(v.get(k) != value for k, value in required.items()):
        raise RuntimeError(f"Unexpected source video {path}: {v}")
    if a["codec_name"] != "aac" or a["channels"] != 2 or int(a["sample_rate"]) != 48000:
        raise RuntimeError(f"Unexpected source audio {path}: {a}")
    if float(a["duration"]) != SECONDS or float(v["duration"]) != SECONDS:
        raise RuntimeError("The fixture was truncated")
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    bits = run([ffmpeg, "-nostdin", "-v", "error", "-threads", "3", "-filter_threads", "2",
                "-i", str(path), "-map", "0:v:0", "-an", "-vf",
                "crop=3840:16:0:128,scale=12:1:flags=area,format=gray",
                "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"], 120)
    if len(bits) != RATE * SECONDS * 12:
        raise RuntimeError("Unexpected source frame count")
    for n in range(RATE * SECONDS):
        row = bits[n * 12:(n + 1) * 12]
        code = sum((v > 128) << i for i, v in enumerate(row))
        if code != n + (3072 if codec == "hevc" else 2048):
            raise RuntimeError(f"Source frame code error {codec} at {n}: {code}, {row!r}")
    import numpy as np
    raw = run([ffmpeg, "-nostdin", "-v", "error", "-threads", "2", "-i", str(path),
               "-map", "0:a:0", "-vn", "-t", "1", "-ac", "1", "-ar", "48000", "-f", "f32le", "pipe:1"], 20)
    samples = np.frombuffer(raw, "<f4")
    peak = float(np.abs(samples).max())
    frequency = int(np.abs(np.fft.rfft(samples)).argmax())
    if len(samples) != 48000 or frequency != SOURCES[codec] or not .001 < peak < .02:
        raise RuntimeError(f"Audio ID check failed: {frequency} Hz, {peak} peak")
    return dict(streams=probe["streams"], frame_codes_checked=RATE * SECONDS,
                audio_peak=peak, tone_hz=frequency, sha256=digest(path))


def make(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    records = {}
    for codec in SOURCES:
        path = out / f"{codec}.mp4"
        meta = out / f"{codec}.json"
        if meta.exists():
            record = json.loads(meta.read_text(encoding="utf8"))
            if not path.is_file() or digest(path) != record["sha256"]:
                raise RuntimeError(f"Frozen asset missing or changed: {path}")
        else:
            pending = out / f"{codec}.pending.mp4"
            args = command(codec, pending)
            # Some NVENC builds ignore transfer/primaries on a lavfi source.
            # Seal VUI and container metadata without a second video encode.
            tagged = out / f"{codec}.tagged.mp4"
            seal = [args[0], "-nostdin", "-hide_banner", "-v", "error", "-n",
                    "-i", str(pending), "-map", "0", "-c", "copy", "-bsf:v",
                    f"{codec}_metadata=video_full_range_flag=0:colour_primaries=1:"
                    "transfer_characteristics=1:matrix_coefficients=1",
                    "-tag:v", "hvc1" if codec == "hevc" else "avc1",
                    "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
                    "-video_track_timescale", "60000", "-movflags", "+faststart", str(tagged)]
            if not path.exists():
                created_here = not pending.exists()
                if created_here:
                    print(f"Generating {codec} 3840×2160 at 60 fps", flush=True)
                    try:
                        run(args, 180)
                    except subprocess.CalledProcessError as exc:
                        raise RuntimeError(exc.stderr.decode("utf8", "replace")) from exc
                if not tagged.exists():
                    run(seal, 40)
                record = verify(tagged, codec)
                tagged.rename(path)
                if created_here:
                    pending.unlink()
            else:
                record = verify(path, codec)
            record.update(command=args, seal=seal, frame_codes="12 luma cells at y=135, x=160+i*320, "
                          "LSB first, bits 0..9 frame, 10 HEVC, 11 white sync")
            save(meta, record)
        if (record["frame_codes_checked"] != RATE*SECONDS or
                record["tone_hz"] != SOURCES[codec] or not .001 < record["audio_peak"] < .02):
            raise RuntimeError(f"Source receipt mismatch: {path}")
        save(out/f"{codec}-pts.json", verify_pts(path))
        records[codec] = record
        print(path.name, record["sha256"], flush=True)
    return records
