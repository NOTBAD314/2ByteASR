"""Synthetic coded pictures and independent quiet calibration tones, no project inputs."""

from __future__ import annotations

import hashlib
import json
import subprocess as sp
import sys
from pathlib import Path


def make(root, tools):
    root.mkdir(parents=True, exist_ok=True)
    ffmpeg, ffprobe = (str(tools / (name + ".exe")) for name in ("ffmpeg", "ffprobe"))
    calls = []

    def encode(name, args):
        path = root / name
        cmd = [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-filter_threads",
            "3",
            *args,
            str(path),
        ]
        calls.append(cmd)
        if not path.is_file():
            print(name, flush=True)
            sp.run(cmd, timeout=90, check=True)
        if (root / (name + ".json")).is_file():
            return
        metadata = json.loads(
            sp.check_output(
                [ffprobe, "-loglevel", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                timeout=10,
            )
        )
        metadata["frames"] = json.loads(
            sp.check_output(
                [
                    ffprobe,
                    "-loglevel",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_frames",
                    "-show_entries",
                    "frame=key_frame,pts,pts_time,duration_time",
                    "-of",
                    "json",
                    str(path),
                ],
                timeout=30,
            )
        )["frames"]
        metadata["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        (root / (name + ".json")).write_text(json.dumps(metadata, indent=1), encoding="utf-8")
        print(metadata["sha256"][:12], len(metadata["frames"]), metadata["format"]["start_time"], flush=True)

    def primary(name, size, codec, secs, *, vfr=False, shift=False, matrix="bt709", full=False, cadence="60"):
        # top 1/8 has 12 luma bits including the zero-th frame. Source id is the
        # ORIGINAL 60 Hz counter, so an irregular PTS schedule remains checkable.
        chain = ["drawbox=x=0:y=0:w=iw:h=ih/8:c=black:t=fill"]
        chain.extend(
            f"drawbox=x=iw*{b}/12:y=0:w=iw/12:h=ih/8:c=white:t=fill:enable='bitand(n,{1 << b})'"
            for b in range(12)
        )
        if vfr:
            chain.append("select='if(lt(mod(t,2),1),not(mod(n,3)),1)'")
        chain.append("format=yuv420p")
        args = ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate={cadence}:duration={secs}"]
        for hz in (997, 1601):
            args += ["-f", "lavfi", "-i", f"sine=frequency={hz}:sample_rate=48000:duration={secs}"]
        args += [
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-map",
            "2:a:0",
            "-vf",
            ",".join(chain),
            "-af",
            "volume=0.12",
            "-fps_mode",
            "passthrough",
            "-c:v",
            codec,
            "-g",
            "30",
            "-bf",
            "2",
            "-preset",
            "p3" if codec.endswith("nvenc") else "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "pc" if full else "tv",
            "-colorspace",
            matrix,
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ac",
            "2",
            "-threads",
            "3",
            "-video_track_timescale",
            "60000",
            "-movflags",
            "+faststart",
        ]
        if codec.endswith("nvenc"):
            args += ["-rc", "constqp", "-qp", "19"]
        if codec.startswith("hevc"):
            args += ["-tag:v", "hvc1"]
        if shift:
            args += ["-output_ts_offset", "2.000"]
        encode(name, args)

    primary("h264.mp4", "1920x1080", "h264_nvenc", 10)
    primary("hevc.mp4", "3840x2160", "hevc_nvenc", 6)
    primary("vfr.mp4", "1280x720", "libx264", 7, vfr=True)
    primary("nonzero.mov", "960x540", "libx264", 3, shift=True)
    primary("av1.mp4", "1280x720", "av1_nvenc", 3)
    primary("bt601.mp4", "720x480", "libx264", 2, matrix="smpte170m")
    primary("full.mp4", "960x540", "libx264", 2, full=True)
    primary("ntsc.mp4", "960x540", "libx264", 3, cadence="30000/1001")
    primary("film.mp4", "960x540", "libx264", 3, cadence="24")
    for name, codecs in [
        ("h264.mkv", ["-c", "copy"]),
        ("h264.flv", ["-c", "copy"]),
        (
            "vp9-opus.webm",
            [
                "-c:v",
                "libvpx-vp9",
                "-deadline",
                "realtime",
                "-cpu-used",
                "6",
                "-threads",
                "3",
                "-g",
                "20",
                "-c:a",
                "libopus",
            ],
        ),
        ("vp9-vorbis.mkv", ["-c:v", "copy", "-c:a", "libvorbis"]),
    ]:
        source = "vp9-opus.webm" if "vorbis" in name else "vfr.mp4"
        encode(name, ["-i", str(root / source), "-t", "3", "-map", "0:v:0", "-map", "0:a:0", *codecs])
    # The carrier changes after every W cut. The stereo difference signal is
    # a non-repeating sample identifier, permitting measurement of the actual
    # source range heard independently of process-loopback transport delay.
    make_cuts(root, tools, calls[0])
    (root / "commands.json").write_text(json.dumps(calls, indent=1), encoding="utf-8")


def make_cuts(root, tools, first):
    import numpy as np

    exe = str(tools / "ffmpeg.exe")
    untagged = root / "cuts.mp4"
    base = first.copy()
    base[base.index("testsrc2=size=1920x1080:rate=60:duration=10")] = (
        "testsrc2=size=1920x1080:rate=60:duration=26"
    )
    base[base.index("sine=frequency=997:sample_rate=48000:duration=10")] = (
        "aevalsrc=exprs='0.16*sin(2*PI*t*if(gte(mod(t,1),0.72),2203,if(lt(mod(t,2),1),997,1601)))':s=48000:d=26"
    )
    base[base.index("sine=frequency=1601:sample_rate=48000:duration=10")] = (
        "sine=frequency=347:sample_rate=48000:duration=26"
    )
    base[-1] = str(untagged)
    if not untagged.exists():
        sp.run(base, timeout=90, check=True)
    target = root / "cuts-tagged.mp4"
    if not target.exists():
        t = np.arange(26 * 48000) / 48000.0
        carrier = 0.014 * np.sin(
            2 * np.pi * t * np.where(t % 1 >= 0.72, 2203, np.where(t % 2 < 1, 997, 1601))
        )
        tag = 0.006 * np.random.default_rng(10010).standard_normal(len(t))
        source = np.column_stack((carrier + tag, carrier - tag)).astype("<f4")
        sp.run(
            [
                exe,
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(untagged),
                "-f",
                "f32le",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-i",
                "pipe:0",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-map",
                "0:a:1",
                "-c",
                "copy",
                "-c:a:0",
                "aac",
                "-b:a:0",
                "320k",
                "-movflags",
                "+faststart",
                str(target),
            ],
            input=source.tobytes(),
            timeout=35,
            check=True,
        )
    sp.run(
        [
            exe,
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(target),
            "-map",
            "0:a:0",
            "-f",
            "f32le",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(root / "reference.f32"),
        ],
        check=True,
        timeout=20,
    )


if __name__ == "__main__":
    make(Path(sys.argv[1]), Path(sys.argv[2]))
