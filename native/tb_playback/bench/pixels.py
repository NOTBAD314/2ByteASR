"""Use the exporter's rational clock and encoded IDs as independent oracles.

Checks every frame of a cut sequence and a 60/24/30000:1001/VFR sequence.
The render target here is headless. Desktop scanout is checked in desktop.py.
"""

from __future__ import annotations

import bisect
import json
import os
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path

import numpy as np


def wait(player, generation):
    stop = time.perf_counter() + 6
    while time.perf_counter() < stop:
        state = player.poll_state()
        if state["error"]:
            raise RuntimeError(state["error"])
        if state["ready"] and state["presented_epoch"] == generation:
            return state
        time.sleep(0.001)
    raise TimeoutError(state)


def picture(player):
    w, h, data = player.grab_frame(video_only=True)
    array = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4)
    bits = array[h // 16, [(2 * i + 1) * w // 24 for i in range(12)], :3].mean(axis=1)
    code = sum(int(b > 127) << i for i, b in enumerate(bits))
    return array, code


def timeline(folder, player, data, name):
    from twobyteasr.exports import cut_frames

    table = metadata(folder)
    project_fps = Fraction(*data["fps"])
    start = Fraction(0)
    count = cut_frames.frame_count(Fraction(data["duration_ms"], 1000), project_fps)
    clips = cut_frames.in_slices(data["video"])
    windows = []
    cursor = 0
    for c in clips:
        first, last = cut_frames.clip_frames(c, start, project_fps, count, cursor)
        cursor = max(cursor, last)
        windows.append((first, last, c))
    player.load_plan(json.dumps({**data, "audio": []}))
    results = []
    for index in range(count):
        t = index / project_fps
        state = wait(player, player.seek_ms(float(1000 * t)))
        img, code = picture(player)
        layer = next(((first, c) for first, last, c in windows if first <= index < last), None)
        if layer is None:
            expected = 0
            pts = None
            match = not img[:, :, :3].any()
            path = None
            source = None
        else:
            first, c = layer
            path = Path(c["path"]).name
            entry = table[path]
            asset = {
                "video_metadata": {"fps": float(Fraction(*c["source_fps"])) if c["source_fps"][0] else None},
                "canonical_source": c["path"],
            }
            source, tolerance = cut_frames.snapped_source(
                c, asset, t, project_fps, Fraction(str(c.get("playback_rate", 1))), begun=first / project_fps
            )
            boundary = min(round((source + tolerance) * 1_000_000), c["source_out_ms"] * 1000 - 1)
            targets = entry["pts"]
            k = bisect.bisect_right(targets, boundary) - 1
            pts = targets[k] if k >= 0 else None
            expected = entry["ids"][k] if k >= 0 else 0
            match = code == expected
        results.append(
            {
                "index": index,
                "actual_index": state["presented_frame"],
                "source": path,
                "expected_code": expected,
                "code": code,
                "expected_us": pts,
                "observed_us": state["pts_us"],
                "target": None if source is None else str(source),
                "route": state["backend"],
                "ok": bool(match and index == state["presented_frame"] and state["pts_us"] == pts),
            }
        )
    errors = [r for r in results if not r["ok"]]
    (folder / (name + ".json")).write_text(json.dumps(results, indent=1), encoding="utf8")
    print(name, len(results), "frames, mismatches", len(errors), errors[:3], flush=True)
    return {"frames": count, "mismatch": errors}


def metadata(folder):
    result = {}
    for path in (folder.parent / "media").glob("*.*.json"):
        doc = json.loads(path.read_text(encoding="utf8"))
        if "frames" not in doc:
            continue
        name = path.name[:-5]
        origin = round(float(doc["format"]["start_time"]) * 1e6)
        times = [round(float(f["pts_time"]) * 1e6) - origin for f in doc["frames"]]
        rate = {"ntsc.mp4": 30000 / 1001, "film.mp4": 24}.get(name, 60.0)
        result[name] = {"pts": times, "ids": [round((t - times[0]) * rate / 1.0e6) for t in times]}
    return result


def mixed(media):
    items = []
    for name, first, last, start, fps in [
        ("h264.mp4", 0, 673, 33, [60, 1]),
        ("film.mp4", 673, 1300, 125, [24, 1]),
        ("ntsc.mp4", 1300, 2103, 67, [30000, 1001]),
        ("nonzero.mov", 2103, 2917, 50, [60, 1]),
        ("vfr.mp4", 2917, 3690, 1700, [0, 0]),
    ]:
        items.append(
            {
                "path": str(media / name),
                "track_id": "V1",
                "asset_id": name,
                "timeline_in_ms": first,
                "timeline_out_ms": last,
                "source_in_ms": start,
                "source_out_ms": start + last - first,
                "source_fps": fps,
            }
        )
    return {"video": items, "duration_ms": 3690, "fps": [60000, 1001]}


def formats(folder, engine, ffmpeg):
    import psutil

    outcomes = []
    for name, entry in sorted(metadata(folder).items()):
        path = folder.parent / "media" / name
        frame_rate = {"ntsc.mp4": [30000, 1001], "film.mp4": [24, 1]}.get(name, [60, 1])
        data = {
            "duration_ms": 1800,
            "fps": frame_rate,
            "video": [
                {
                    "path": str(path),
                    "timeline_in_ms": 0,
                    "timeline_out_ms": 1800,
                    "source_fps": frame_rate,
                    "source_out_ms": 1800,
                }
            ],
        }
        engine.load_plan(json.dumps(data))
        row = {"name": name, "requests": []}
        try:
            for t in (0.0, 500.0, 1350.0, 150.0, 750.0):
                state = wait(engine, engine.seek_ms(t))
                frame, code = picture(engine)
                target = state["source_target_us"] + (540 if name.endswith((".flv", ".mkv", ".webm")) else 40)
                i = bisect.bisect_right(entry["pts"], target) - 1
                pts = entry["pts"][i] if i >= 0 else None
                expected = entry["ids"][i] if i >= 0 else 0
                row["requests"].append(
                    {
                        "ms": t,
                        "code": code,
                        "expected": expected,
                        "actual_us": state["pts_us"],
                        "expected_us": pts,
                        "backend": state["backend"],
                        "fallback": state["fallback_reason"],
                        "ok": pts == state["pts_us"] and code == expected,
                    }
                )
                if t == 500 and name in ("h264.mp4", "bt601.mp4", "full.mp4", "hevc.mp4"):
                    matrix = "bt601" if name == "bt601.mp4" else "bt709"
                    rng = "full" if name == "full.mp4" else "limited"
                    filt = f"scale=in_color_matrix={matrix}:in_range={rng}:out_range=full:flags=bilinear+full_chroma_int+accurate_rnd"
                    cmd = [
                        str(ffmpeg),
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-threads",
                        "4",
                        "-ss",
                        "0.5",
                        "-i",
                        str(path),
                        "-map",
                        "0:v:0",
                        "-vf",
                        filt,
                        "-pix_fmt",
                        "bgra",
                        "-frames:v",
                        "1",
                        "-f",
                        "rawvideo",
                        "pipe:1",
                    ]
                    raw = subprocess.check_output(cmd, timeout=15)
                    ref = np.frombuffer(raw, np.uint8).reshape(frame.shape)
                    diff = np.abs(frame[:, :, :3].astype("i2") - ref[:, :, :3])
                    h, w, _ = diff.shape
                    bars = diff[round(h * 0.62), [round(w * (i + 0.25) / 6) for i in range(6)]]
                    row["color"] = {
                        "matrix": matrix,
                        "range": rng,
                        "mae": float(diff.mean()),
                        "p95": float(np.percentile(diff, 95)),
                        "p99": float(np.percentile(diff, 99)),
                        "max": int(diff.max()),
                        "six_color_samples": bars.tolist(),
                        "cmd": cmd,
                    }
            row["children"] = [p.name() for p in psutil.Process().children(recursive=True)]
        except (RuntimeError, TimeoutError, ValueError, OSError, subprocess.SubprocessError) as exc:
            row["error"] = str(exc)
        outcomes.append(row)
        print(
            name,
            "mismatch",
            sum(not r["ok"] for r in row["requests"]),
            row.get("error"),
            "kids",
            row.get("children"),
            "color",
            row.get("color", {}).get("mae"),
            flush=True,
        )
    return outcomes


def run(dest):
    dest.mkdir(exist_ok=False)
    project = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(project))
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(dest)
    from twobyteasr.playback.native_engine import create_engine

    media = dest.parent / "media"
    ffmpeg = dest.parents[2] / "tools/ffmpeg/bin/ffmpeg.exe"
    engine = create_engine(ffmpeg=ffmpeg)
    report = {}
    try:
        source = json.loads((dest.parent / "gap-n3/plan.json").read_text(encoding="utf8"))
        for name, data in [("gap", source), ("mixed", mixed(media))]:
            report[name] = timeline(dest, engine, data, name)
        report["formats"] = formats(dest, engine, ffmpeg)
    finally:
        engine.close()
        (dest / "summary.json").write_text(json.dumps(report, indent=1), encoding="utf8")
    return int(
        bool(
            report["gap"]["mismatch"]
            or report["mixed"]["mismatch"]
            or any("error" in r or not all(x["ok"] for x in r["requests"]) for r in report["formats"])
        )
    )


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1]).resolve()))
