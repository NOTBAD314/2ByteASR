"""Post-encode checks on synthetic media. Run from the native crate directory."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


def run(command: list[str], env: dict[str, str] | None = None) -> bytes:
    return subprocess.run(
        command, check=True, timeout=90, stdout=subprocess.PIPE, env=env
    ).stdout


def expected_yuv(frame: int) -> list[int]:
    counter = [(1.0, 1.0, 1.0) if frame >> bit & 1 else (0.0, 0.0, 0.0) for bit in range(8)]
    bars = [(i & 1, i >> 1 & 1, i >> 2) for i in range(8)]
    y, u, v = [], [], []
    for r, g, b in counter + bars:
        gray = 0.2126 * r + 0.7152 * g + 0.0722 * b
        y.append(round(16 + 219 * gray))
        u.append(round(128 + 112 * (b - gray) / (1 - 0.0722)))
        v.append(round(128 + 112 * (r - gray) / (1 - 0.2126)))
    return y + u + v


def decode_samples(path: Path, count: int) -> dict:
    # Sample individual planes after decoding to avoid a second chroma
    # downsampling step at the boundaries of the eight colour bars.
    graph = (
        "[0:v]extractplanes=y+u+v[y0][u0][v0];"
        "[y0]scale=8:2:flags=neighbor[y];"
        "[u0]scale=8:2:flags=neighbor[u];"
        "[v0]scale=8:2:flags=neighbor[v];"
        "[y][u][v]vstack=inputs=3[out]"
    )
    samples = run([
        "ffmpeg", "-v", "error", "-xerror", "-threads", "4", "-i", str(path),
        "-filter_complex_threads", "1", "-filter_complex", graph, "-map", "[out]",
        "-fps_mode", "passthrough", "-pix_fmt", "gray", "-f", "rawvideo", "-",
    ])
    if len(samples) != 48 * count:
        raise ValueError(f"expected {count} frames, got {len(samples) / 48}")
    results = []
    for n in range(count):
        actual = list(samples[48 * n : 48 * (n + 1)])
        counter = sum(1 << bit for bit, y in enumerate(actual[:8]) if y > 125)
        peak = max(abs(a - b) for a, b in zip(actual, expected_yuv(n), strict=True))
        results.append({"n": n, "counter": counter, "peak": peak, "yuv": actual})
    path.with_suffix(".samples.json").write_text(json.dumps(results), encoding="utf-8")
    bad = [r for r in results if r["counter"] != r["n"] % 256 or r["peak"] > 3]
    if bad:
        raise ValueError(f"{len(bad)} incorrect frames, first {bad[0]}")
    return {"decoded": count, "max_yuv_error": max(row["peak"] for row in results)}


def check(probe: Path, out: Path, fmt: str, count: int, motion: bool) -> dict:
    stream = out / f"{fmt}.h264"
    mp4 = stream.with_suffix(".mp4")
    env = os.environ.copy()
    env.pop("TB_PROBE_MOTION", None)
    if motion:
        env["TB_PROBE_MOTION"] = "1"
    env.pop("TB_PROBE_RGBA", None)
    if fmt == "rgba":
        env["TB_PROBE_RGBA"] = "1"
    log = run([str(probe), str(stream), str(count), "3840", "2160"], env)
    stream.with_suffix(".log").write_bytes(log)
    lines = log.decode().splitlines()
    times = json.loads(next(row.split("=", 1)[1] for row in lines if row.startswith("submit_us=")))
    if len(times) != count:
        raise ValueError("missing producer timing samples")
    stream.with_suffix(".timings.json").write_text(json.dumps([
        {"frame": i, "same_encoder": i % 2 == 0, "submit_us": elapsed}
        for i, elapsed in enumerate(times)
    ]), encoding="utf-8")
    # This process starts after the Rust producer exits. Only compressed
    # packets enter the muxer. Do not depend on Annex B fps guessing.
    run([
        "ffmpeg", "-v", "error", "-xerror", "-n", "-r", "60", "-f", "h264",
        "-i", str(stream), "-c:v", "copy", "-bsf:v",
        "setts=pts=N:dts=N:duration=1:time_base=1/60", "-video_track_timescale", "60",
        str(mp4),
    ])
    details = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams",
        "-show_packets", "-of", "json", str(mp4),
    ]))
    mp4.with_suffix(".probe.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
    video = details["streams"][0]
    for field, value in {
        "width": 3840, "height": 2160, "has_b_frames": 0, "codec_name": "h264",
        "pix_fmt": "yuv420p", "color_range": "tv", "color_primaries": "bt709",
        "color_transfer": "bt709", "color_space": "bt709", "chroma_location": "center",
        "avg_frame_rate": "60/1", "time_base": "1/60", "nb_frames": str(count),
    }.items():
        if video.get(field) != value:
            raise ValueError(f"{field}: wanted {value}, got {video.get(field)}")
    if len(details["packets"]) != count:
        raise ValueError("wrong packet count")
    for i, packet in enumerate(details["packets"]):
        if (packet["pts"], packet["dts"], packet["duration"]) != (i, i, 1):
            raise ValueError(f"packet timing mismatch at {i}: {packet}")
    return {
        "format": fmt,
        "annex_b_bytes": stream.stat().st_size,
        "annex_b_sha256": hashlib.sha256(stream.read_bytes()).hexdigest(),
        "packets": count,
        "duration": video["duration"],
        "keyframes": [i for i, pkt in enumerate(details["packets"]) if "K" in pkt["flags"]],
        **decode_samples(mp4, count),
        "producer": [row for row in lines if not row.startswith("submit_us=")],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("probe", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--frames", type=int, default=180)
    parser.add_argument("--motion", action="store_true", help="add animated gradients outside the test strips")
    args = parser.parse_args()
    if not 1 <= args.frames <= 3600:
        parser.error("choose 1–3600 frames")
    args.out.mkdir(parents=True, exist_ok=False)
    cases = [check(args.probe.resolve(), args.out, fmt, args.frames, args.motion) for fmt in ("bgra", "rgba")]
    report = json.dumps(cases, indent=2)
    (args.out / "results.json").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
