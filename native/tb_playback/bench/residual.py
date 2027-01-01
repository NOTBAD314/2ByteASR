"""Check moved or mixed discarded PCM across the seam using the full deleted region.

Same source as source_match.py. The difference signal carries a non-repeating
tag. Regress away fresh audio in each window to test for a previous voice
under the new voice, including when the stale carrier is not dominant.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import correlate
from score import signals
from source_match import locate

RATE = 48000
STEP = 48
WIDTH = 240


def gain(x, y):
    return (x @ y) / max(float(x @ x), 1.0e-10)


def find_old(y, next_tag, removed, amplitude):
    highest = 0.0
    strongest = 0.0
    hits = []
    # Fixed five ms templates, advanced one ms. Normalize each possible
    # reference section independently and test both signs.
    partial = np.cumsum(np.r_[0.0, removed * removed])
    energy = partial[WIDTH:] - partial[:-WIDTH]
    for i in range(0, len(y) - WIDTH + 1, STEP):
        part = y[i : i + WIDTH]
        fresh = next_tag[i : i + WIDTH]
        residual = part - gain(fresh, part) * fresh
        power = residual @ residual
        if power < WIDTH * 4:
            continue
        scores = correlate(removed, residual, mode="valid", method="fft")
        normalized = np.abs(scores) / np.sqrt(np.maximum(energy * power, 1.0e-14))
        j = int(normalized.argmax())
        ratio = abs(float(scores[j] / max(energy[j] * amplitude, 1.0e-14)))
        similarity = float(normalized[j])
        highest = max(highest, similarity)
        if similarity > 0.70:
            strongest = max(strongest, ratio)
            if ratio > 0.10:
                hits.append([i, j, round(ratio, 4), round(similarity, 5)])
    return {"max_r": highest, "max_ratio_at_r_above_070": strongest, "hits": hits}


def analyze(folder):
    data = json.loads((folder / "result.json").read_text(encoding="utf8"))
    times, pcm, bad = signals(folder)
    source = np.fromfile(folder.parent / "media/reference.f32", dtype="<f4").astype(float).reshape(-1, 2)
    reference = source[:, 0] - source[:, 1]
    signal = pcm[:, 0] - pcm[:, 1]
    checks = []

    def measure(name, target, begin, removed, control, valid):
        new, positive = locate(times, signal, reference, target + 1440, begin + 0.03, -0.03, 0.54)
        record = {"op": name, "positive": positive, "valid": False}
        checks.append(record)
        if new is None or positive < 0.8 or not valid:
            return
        onset = new - 1440
        # For Q no portion before the new onset is assumed to be the new
        # stream. Separate measurements retain pause and restart timestamps.
        start = control if control is not None else onset
        end = onset + 4800
        if start > end - WIDTH or any(times[start] < b < times[end - 1] for b in bad):
            return
        expected = np.zeros(end - start)
        a = max(start, onset)
        expected[a - start :] = reference[target + a - onset : target + end - onset]
        output = signal[start:end]
        amplitude = gain(reference[target + 1440 : target + 3120], signal[new : new + 1680])
        if amplitude < 1:
            return
        result = find_old(output, expected, removed, amplitude)
        record.update(valid=True, onset_ms=(times[onset] - begin) * 1000, **result)
        if name in ("W1", "Q", "quick-Q1"):
            # Offline positive control in a copy of a 20ms window. Original PCM
            # and all pass/fail measurements remain untouched.
            y = output[-960:].copy()
            y[240:720] += 0.25 * amplitude * removed[:480]
            test = find_old(y, expected[-960:], removed, amplitude)
            record["injected_positive"] = bool(test["hits"])
            assert test["hits"], "injected 25% old signal was missed"

    if "cuts" in data:
        for row in data["cuts"]:
            start, _stop, first, source_stop = row["old"]
            edge = round((first + row["cut"] - start) * 48)
            target = row["next_source"] * 48
            old, control = locate(times, signal, reference, edge - 4800, row["returned"] - 0.1)
            measure(
                "W" + str(row["n"] + 1),
                target,
                row["returned"],
                reference[edge : source_stop * 48],
                None if old is None else old + 4800,
                control > 0.8 and row["count"] == 1 and row["playing"],
            )
        q = data["paused_Q"]
        graph = json.loads((folder / "edits.json").read_text(encoding="utf8"))
        target = next(c["source_in_ms"] for c in graph["video"] if c["timeline_in_ms"] == q["after"]) * 48
        measure(
            "Q",
            target,
            q["play"],
            reference[data["cuts"][-1]["next_source"] * 48 : target],
            None,
            q["paused"] and q["count"] == 1,
        )
    else:
        for row in data["immediate"]:
            target = round(row["source_ms"] * 48)
            removed = reference[2 * row["n"] * RATE : target]
            measure(
                "quick-Q" + str(row["n"] + 1),
                target,
                row["q_return"],
                removed,
                None,
                row["command_count"] == 1 and row["paused"] and row["playing"] and row["was_playing"],
            )
            checks[-1]["pause_to_Q_ms"] = (row["q_return"] - row["paused_at"]) * 1000
    report = {
        "checked": sum(x["valid"] for x in checks),
        "invalid": [x["op"] for x in checks if not x["valid"]],
        "leak": [x["op"] for x in checks if x.get("hits")],
        "max_r": max((x.get("max_r", 0.0) for x in checks), default=0.0),
        "cases": checks,
    }
    (folder / "mixed-correlation.json").write_text(json.dumps(report, indent=1), encoding="utf8")
    print(folder.name, {k: v for k, v in report.items() if k != "cases"}, flush=True)


if __name__ == "__main__":
    for item in sys.argv[1:]:
        analyze(Path(item))
