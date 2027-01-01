"""Recover the actual source position of audio from a non-repeating stereo marker.
A carrier alone cannot tell a deleted source sample from delayed retained sound.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import correlate
from score import distribution, signals

RATE = 48000


def similarity(a, b):
    energy = float(a @ a) * float(b @ b)
    return float(a @ b / np.sqrt(energy)) if energy > 0 else 0.0


def locate(times, output, reference, expected, at, before=-0.13, after=0.25):
    """Find the sample containing a known 35 ms source tag around a QPC instant."""
    source = reference[expected : expected + 1680]
    if len(source) != 1680:
        return None, 0.0
    a, b = np.searchsorted(times, (at + before, at + after))
    raw = output[a:b]
    if len(raw) < len(source):
        return None, 0.0
    seq = correlate(raw, source, mode="valid", method="fft")
    idx = int(a + np.argmax(seq))
    score = similarity(source, output[idx : idx + len(source)])
    return idx, score


def audit(folder):
    data = json.loads((folder / "result.json").read_text(encoding="utf8"))
    if "cuts-tagged.mp4" not in (folder / "plan.json").read_text(encoding="utf8"):
        raise ValueError("this job needs the tagged fixture")
    times, wave, bad = signals(folder)
    ref = np.fromfile(folder.parent / "media/reference.f32", "<f4").reshape(-1, 2).astype(np.float64)
    ref = ref[:, 0] - ref[:, 1]
    output = wave[:, 0] - wave[:, 1]
    results = []
    for row in data["cuts"]:
        n = row["n"]
        start, stop, first, source_stop = row["old"]
        assert source_stop - first == stop - start
        boundary = int((first + row["cut"] - start) * 48)
        target = int(row["next_source"] * 48)
        t = row["returned"]
        old, control = locate(times, output, ref, boundary - 4800, t - 0.1)
        new, positive = locate(times, output, ref, target + 960, t + 0.02, -0.05, 0.55)
        if old is None or new is None:
            results.append({"op": f"W{n + 1}", "valid": False})
            continue
        edge = old + 4800
        ideal = times[edge]
        onset = times[new - 960]
        # Compare each 1 ms section of the deleted region to the waveform
        # that left the endpoint. Record the whole curve, including misses.
        curve = {
            str(ms): round(
                similarity(
                    ref[boundary + ms * 48 : boundary + (ms + 1) * 48],
                    output[edge + ms * 48 : edge + (ms + 1) * 48],
                ),
                5,
            )
            for ms in range(-18, 124)
        }
        hits = [int(j) for j, c in curve.items() if c >= 0.70]
        last = max(hits, default=-19) + 1
        # Sub-ms check: estimate the end of the known stereo difference signal
        # against silence. Compare all candidate boundaries at 48 kHz and keep
        # the signed least-square residual in samples. This is an estimate,
        # not a device cursor; the one-millisecond threshold remains separate.
        control_source = ref[boundary - 4800 : boundary - 3120]
        gain = (control_source @ output[old : old + 1680]) / (control_source @ control_source)
        x = gain * ref[boundary - 864 : boundary + 5952]
        y = output[edge - 864 : edge + 5952]
        fit = np.r_[0.0, np.cumsum(x * x - 2 * x * y)]
        end_sample = int(np.argmin(fit)) - 864
        # Also search for repeats/restarts of discarded PCM after the new
        # marker, without assuming it is continuous with the previous tone.
        follow = output[new - 960 : new - 960 + 4800]
        removed = ref[boundary : boundary + 48 * min(stop - row["cut"], 300)]
        high = 0.0
        for j in range(0, len(follow) - 239, 120):
            part = follow[j : j + 240]
            if part @ part < 240 * 4 or len(removed) < len(part):
                continue
            similarity_map = correlate(removed, part, mode="valid", method="fft")
            offset = int(np.argmax(similarity_map))
            high = max(high, similarity(part, removed[offset : offset + len(part)]))
        gaps = any(times[old] < b < times[new] + 0.035 for b in bad)
        valid = (
            control > 0.80
            and positive > 0.80
            and not gaps
            and row["count"] == 1
            and row["playing"]
            and first + 100 <= first + row["cut"] - start < source_stop - 120
            and row["next_source"] == source_stop
        )
        results.append(
            {
                "op": f"W{n + 1}",
                "valid": bool(valid),
                "control": control,
                "positive": positive,
                "bad_packet": gaps,
                "source_cut_ms": boundary / 48,
                "source_in_ms": target / 48,
                "qpc_cut_minus_return_ms": (ideal - t) * 1000,
                "deleted_ms": max(0, last),
                "last_correlated_ms": last,
                "sample_end_delta": end_sample,
                "after_new_max": high,
                "first_new_ms": (onset - t) * 1000,
                "seam_gap_ms": (onset - ideal) * 1000 - last,
                "correlation": curve,
            }
        )
    q = data["paused_Q"]
    original = data["cuts"][-1]["next_source"]
    reference = (original + q["point"] - q["after"]) * 48
    # Use the actual committed PCM edge, including the retained edit's
    # sub-frame rounding on the original transport.
    graph = json.loads((folder / "edits.json").read_text(encoding="utf8"))
    actual = next((c["source_in_ms"] for c in graph["video"] if c["timeline_in_ms"] == q["after"]), None)
    if actual is not None:
        reference = actual * 48
    aligned, confidence = locate(times, output, ref, reference + 960, q["play"], -0.02, 0.55)
    q_result = {"command": q, "source_ms": reference / 48, "positive": confidence}
    if aligned is not None:
        onset = times[aligned - 960]
        window = output[np.searchsorted(times, q["play"]) : aligned - 960 - 96]
        q_result.update(
            onset_ms=(onset - q["play"]) * 1000,
            pre_marker_peak=float(abs(window).max(initial=0)),
            valid=bool(
                q["count"] == 1
                and q["paused"]
                and confidence > 0.80
                and not any(q["play"] < b < onset + 0.05 for b in bad)
            ),
        )
    good = [r for r in results if r["valid"]]
    summary = {
        "valid": len(good),
        "invalid": [r["op"] for r in results if not r["valid"]],
        "deleted_ms": distribution(r["deleted_ms"] for r in good),
        "over_3ms": sum(r["deleted_ms"] > 3 for r in good),
        "sample_end": distribution(r["sample_end_delta"] for r in good),
        "after_new": sum(r["after_new_max"] > 0.70 for r in good),
        "delay_ms": distribution(r["first_new_ms"] for r in good),
        "gap_ms": distribution(r["seam_gap_ms"] for r in good),
        "Q": q_result,
    }
    (folder / "source-correlation.json").write_text(
        json.dumps({"summary": summary, "rows": results}, indent=1), encoding="utf8"
    )
    print(folder.name, summary)
    print(
        "index, prior correlation, next correlation, deleted ms",
        [
            (r["op"], round(r.get("control", 0), 3), round(r.get("positive", 0), 3), r.get("deleted_ms"))
            for r in results
        ],
    )


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        audit(Path(arg))
