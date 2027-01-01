"""Match calibration tones in the process loopback trace on the same QPC clock."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np


def distribution(values):
    ordered = sorted(float(v) for v in values if v is not None)
    if not ordered:
        return {"n": 0}
    return {
        "n": len(ordered),
        "p50": ordered[math.ceil(0.50 * len(ordered)) - 1],
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "maximum": ordered[-1],
    }


def signals(folder):
    log = json.loads((folder / "loopback.json").read_text(encoding="utf8"))
    assert log["scope"] == "process_tree" and not log["noise_floor_only"] and log["sample_rate"] == 48000
    pcm = np.fromfile(folder / "loopback.pcm", dtype="<i2").reshape(-1, 2).astype(np.float64)
    assert len(pcm) == log["total_frames"]
    qpc = np.empty(len(pcm))
    bad = []
    for packet in log["packets"]:
        offset = packet["offset_frames"]
        size = packet["frames"]
        edge = packet["qpc_100ns"] / 1e7
        qpc[offset : offset + size] = edge + np.arange(size) / 48000
        if packet["flags"] & 5 or abs(packet["gap_100ns"] or 0) > 209:
            bad.append(edge)
    assert np.all(qpc[1:] > qpc[:-1])
    return qpc, pcm, bad


def match(samples, tones=(997, 1601, 2203), width_ms=4):
    # Complex correlations are phase-independent. A Hann window suppresses
    # a neighbour's sidelobes. One window per millisecond, each channel separate.
    n = 48 * width_ms
    window = np.hanning(n)
    wave = np.exp(-2j * np.pi * np.arange(n)[:, None] * np.array(tones)[None, :] / 48000)
    kernel = wave * window[:, None] * 2 / window.sum()
    idx = np.arange(0, len(samples) - n + 1, 48)
    return idx + n // 2, np.stack(
        [abs(np.lib.stride_tricks.sliding_window_view(channel, n)[::48] @ kernel) for channel in samples.T],
        axis=1,
    )


def score(folder):
    data = json.loads((folder / "result.json").read_text(encoding="utf8"))
    times, pcm, bad = signals(folder)
    idx, amps = match(pcm)
    times = times[idx]

    def interval(t, lo, hi):
        return ((times - t) >= lo / 1000) & ((times - t) < hi / 1000)

    result = []
    for op in data["cuts"] + [data["paused_Q"]]:
        if "n" in op:
            n = op["n"]
            old = n % 2
            new = 1 - old
            valid = op["count"] == 1 and op["playing"] and op["next_source"] == (n + 1) * 1000
            t = op["returned"]
            name = f"W{n + 1}"
            reference = np.median(amps[interval(op["begin"], -90, -15), :, old], axis=0)
            valid = valid and bool((reference > 3.0).all())
            until = min(
                0.45, (data["cuts"][n + 1]["begin"] - t - 0.035) if n + 1 < len(data["cuts"]) else 0.27
            )
        else:
            name = "Q"
            old = len(data["cuts"]) % 2
            new = 2
            t = op["play"]
            valid = op["count"] == 1 and op["paused"] and abs(op["point"] - op["target"]) <= 1
            reference = np.median(amps[interval(data["cuts"][0]["begin"], -90, -15), :, 0], axis=0)
            until = 0.175
        valid = valid and not any(op["begin"] - 0.1 < b < t + until for b in bad)
        mask = interval(t, 0, until * 1000)
        rel = (times[mask] - t) * 1000
        old_amp = amps[mask, :, old]
        new_amp = amps[mask, :, new]
        limit = np.maximum(2.5, reference * 0.20)

        def on(a, b, limit=limit):
            return (a > limit) & (a > b * 3)

        # Require both channels for a valid positive control, either for leakage.
        new_ids = np.where(on(new_amp, old_amp).all(axis=1))[0]
        onset = float(rel[new_ids[0]]) if new_ids.size else None
        valid = bool(valid and new_ids.size >= 15)
        stale = on(old_amp, new_amp).any(axis=1)
        tail = rel[stale]
        old_after = float(tail.max()) if len(tail) else 0.0
        leaked = bool(np.any(stale & (rel >= 3.0))) if valid else None
        post = bool(np.any(stale & (rel > onset))) if valid else None
        cut = times[interval(op["begin"], -45, 0)]
        old_before = amps[interval(op["begin"], -45, 0), :, old]
        old_before_present = (old_before > limit).all(axis=1)
        last_pre = float((cut[old_before_present][-1] - t) * 1000) if old_before_present.any() else None
        while_dispatch = interval(op["begin"], 0, (t - op["begin"]) * 1000)
        during = times[while_dispatch][(amps[while_dispatch, :, old] > limit).any(axis=1)]
        latest = old_after if old_after > 0 else float((during[-1] - t) * 1000) if len(during) else last_pre
        result.append(
            {
                "op": name,
                "valid": valid,
                "reference": reference.tolist(),
                "old_last_ms_from_return": latest,
                "old_last_ms_from_key": None if latest is None else latest + 1000 * (t - op["begin"]),
                "old_after_3ms": leaked,
                "old_after_new": post,
                "new_onset_ms": onset,
                "old_peak_after": float(old_amp.max(initial=0)),
                "new_peak": float(new_amp.max(initial=0)),
                "matches": int(new_ids.size),
            }
        )
    summary = {
        "valid": sum(r["valid"] for r in result),
        "invalid": [r["op"] for r in result if not r["valid"]],
        "old_after_3ms": sum(r["old_after_3ms"] is True for r in result),
        "old_after_new": sum(r["old_after_new"] is True for r in result),
        "onset_ms": distribution(r["new_onset_ms"] for r in result if r["valid"]),
        "old_end_ms": distribution(r["old_last_ms_from_return"] for r in result if r["valid"]),
        "dispatch_ms": distribution(r["dispatch_ms"] for r in data["cuts"]),
        "to_50ms": distribution(r.get("resumed_ms") for r in data["cuts"]),
        "bad_packets": bad,
    }
    (folder / "correlation.json").write_text(
        json.dumps({"summary": summary, "rows": result}, indent=2), encoding="utf8"
    )
    print(folder.name, summary)
    return result


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        score(Path(arg))
