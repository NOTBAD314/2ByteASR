"""Encode identical moving pixels, then decode the compressed files independently."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess

WIDTH, HEIGHT, FRAMES = 960, 540, 24


def run(cmd, env=None):
    return subprocess.run(cmd, check=True, timeout=30, stdout=subprocess.PIPE, env=env).stdout


def samples():
    """Reference the motion shader at a grid of pixel centres outside its test strips."""
    for n in range(FRAMES):
        t = n / 60
        for row in range(4, HEIGHT, 16):
            if abs((2 * (row + 0.5) / HEIGHT) % 1 - 0.5) < 0.09:
                continue
            y = (row + 0.5) / 12 + t * 4
            for col in range(4, WIDTH, 16):
                x = (col + 0.5) / 8 + t * 7
                wave = math.sin(x * 0.05 + t) * 8 + math.cos(y * 0.03 - t) * 12
                r, g, b = (
                    round(127.5 * (1 + math.sin((coord + wave) * scale))) / 255
                    for coord, scale in ((x, 0.29), (y, 0.43), (x+y, 0.67))
                )
                yield (n * HEIGHT + row) * WIDTH + col, round(16 + 219 * (0.2126*r + 0.7152*g + 0.0722*b))


def encode(probe, path, options, reference):
    env = dict(os.environ, TB_PROBE_MOTION="1")
    env.pop("TB_PROBE_RGBA", None)
    report = run([str(probe), str(path), str(FRAMES), str(WIDTH), str(HEIGHT), *options], env)
    path.with_suffix(".log").write_bytes(report)
    if options and b"rate_control=Some" not in report:
        raise ValueError("probe does not support rate control")
    info = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]))["streams"][0]
    for k, expected in {"codec_name": "h264", "profile": "High", "has_b_frames": 0,
                        "width": WIDTH, "height": HEIGHT, "pix_fmt": "yuv420p"}.items():
        if info.get(k) != expected:
            raise ValueError((k, info.get(k)))
    # The GPU encoder has exited. Diagnostic readback here is of the
    # independently decoded stream, never an input to the encoder.
    luma = run(["ffmpeg", "-v", "error", "-xerror", "-threads", "3", "-i", str(path),
                "-vf", "extractplanes=y", "-fps_mode", "passthrough", "-pix_fmt", "gray",
                "-f", "rawvideo", "-"])
    if len(luma) != FRAMES * WIDTH * HEIGHT:
        raise ValueError("unexpected decoded frame count")
    return {
        "options": options,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "decoded_y_sha256": hashlib.sha256(luma).hexdigest(),
        "decoded_frames": FRAMES,
        "sampled_y_mae": sum(abs(luma[i] - y) for i, y in reference) / len(reference),
        "samples": len(reference),
    }


def main():
    args = argparse.ArgumentParser()
    args.add_argument("probe", type=Path)
    args.add_argument("out", type=Path)
    args.add_argument("--prior", type=Path, help="optional pre-change probe for byte-level CBR comparison")
    opts = args.parse_args()
    opts.out.mkdir(parents=True, exist_ok=False)
    reference = list(samples())
    modes = {
        "new": [], "constant": ["cbr", "60000000"],
        "vbr": ["vbr", "6000000", "0"], "capped": ["vbr", "6000000", "9000000"],
        "cq14": ["cq", "14"], "cq35": ["cq", "35"],
        "cq1": ["cq", "1"], "cq51": ["cq", "51"],
    }
    results = {
        tag: encode(opts.probe.resolve(), opts.out / f"{tag}.h264", params, reference)
        for tag, params in modes.items()
    }
    if opts.prior:
        results["prior"] = encode(opts.prior.resolve(), opts.out / "prior.h264", [], reference)
    report = json.dumps(results, indent=2)
    (opts.out / "results.json").write_text(report, encoding="utf8")
    for tag, row in results.items():
        print(tag, row["bytes"], row["sha256"], round(row["sampled_y_mae"], 4))
    for tag in ("constant", "prior"):
        if tag in results and results[tag]["sha256"] != results["new"]["sha256"]:
            raise ValueError("CBR output changed")
    fine, coarse = results["cq14"], results["cq35"]
    if (fine["bytes"] <= coarse["bytes"] or fine["decoded_y_sha256"] == coarse["decoded_y_sha256"]
            or fine["sampled_y_mae"] >= coarse["sampled_y_mae"]):
        raise ValueError("quality setting did not change decoded detail and bitrate as expected")


if __name__ == "__main__":
    main()
