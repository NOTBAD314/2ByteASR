"""Aggregate the checked Windows trials. Missing/failed points remain explicit."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
from score import distribution, signals


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def events(folder):
    data = read(folder / "result.json")
    samples, channels, bad = signals(folder)
    audio = channels.mean(axis=1)
    result = []
    previous = None
    for row in data["events"]:
        tag = row["tag"]
        if tag in ("rate-start", "shuttle-start"):
            previous = row
            continue
        if tag in ("rate-stop", "shuttle-stop"):
            dt = row["qpc"] - previous["qpc"]
            s0, s1 = previous["state"], row["state"]
            begin, finish = previous["qpc"] + 0.08, row["qpc"] - 0.08
            region = audio[(begin <= samples) & (samples < finish)]
            spec = abs(np.fft.rfft(region * np.hanning(len(region)), n=48000))
            frequencies = [f - 50 + int(np.argmax(spec[f - 50 : f + 50])) for f in (997, 1601)]
            trace = row["trace"]
            ids = [point[1] for point in trace if point[1] >= 0]
            rms = float(np.sqrt(np.mean(region**2)))
            active = rms > 2.0
            result.append(
                {
                    "command": row.get("key", row.get("wanted")),
                    "seconds": dt,
                    "measured_rate": (s1["position_ms"] - s0["position_ms"]) / (dt * 1000),
                    "ui_rate": (row["timeline_ms"] - previous["timeline_ms"]) / (dt * 1000),
                    "raw_rms": rms,
                    "frequencies": frequencies if active else [],
                    "first_code": ids[0],
                    "last_code": ids[-1],
                    "observed_changes": int(np.count_nonzero(np.diff(ids))),
                    "backwards": int(np.count_nonzero(np.diff(ids) < 0)),
                    "forwards": int(np.count_nonzero(np.diff(ids) > 0)),
                    "meter": s1["audio"].get("meters"),
                    "underruns": s1["audio"].get("underruns"),
                    "drop_delta": s1.get("dropped_frames", 0) - s0.get("dropped_frames", 0),
                    "packet_gap": any(begin < b < finish for b in bad),
                }
            )
        if tag in ("scrub", "step-left", "step-right", "after-scrub"):
            begin = row.get("requested_at", row["qpc"] - 0.2)
            end = begin + (0.145 if tag == "scrub" else 0.18)
            region = audio[(samples >= begin) & (samples < end)]
            result.append(
                {
                    "command": tag,
                    "code": row["code"],
                    "point": row["timeline_ms"],
                    "dragging": row.get("dragging"),
                    "scrub": row["state"]["audio"].get("scrubbing"),
                    "packet_gap": any(begin < b < end for b in bad),
                    "rms": float(np.sqrt(np.mean(region**2))),
                }
            )
    return result


def seams(data):
    trace = data["trace"]

    def first(test):
        return next(i for i, r in enumerate(trace) if test(r))

    a = first(lambda p: p[1] > 180)
    b = first(lambda p: p[1] == 0 and p[0] - data["started"] > 1.5)
    c = first(lambda p: p[1] >= 330)

    def edge(i):
        return {"before": trace[i - 1][1], "after": trace[i][1], "ms": (trace[i][0] - trace[i - 1][0]) * 1000}

    return {
        "cut": edge(a),
        "enter": edge(b),
        "observed_gap_ms": 1000 * (trace[c][0] - trace[b][0]),
        "exit": edge(c),
        "frames": [[row["ms"], row["code"]] for row in data["events"] if "ms" in row],
    }


def summarize(root):
    details = {}
    seek_samples = []
    for path in sorted(root.glob("*/result.json")):
        run = path.parent.name
        raw = read(path)
        info = details[run] = {
            "kind": raw["kind"],
            "native": raw["flag"] == "1",
            "open_ms": raw.get("open_ms"),
            "advance_ms": (raw.get("first_play") or {}).get("advanced_ms"),
            "errors": raw["errors"],
            "close_dispatch_ms": raw.get("close_dispatch_ms"),
        }
        receipt = path.parent / "exit.json"
        if receipt.is_file():
            info["exit"] = read(receipt)
        for key, item in raw["resources"].items():
            fields = {k: item[k] for k in ("count", "handles", "threads", "gpu_counter_error")}
            fields.update(
                {
                    k + "_MiB": round(item[k] / 2**20, 3)
                    for k in ("rss", "dedicated", "committed", "shared")
                    if k in item
                }
            )
            fields["dxgi_host_local_MiB"] = item.get("dxgi_host", {}).get("local")
            if fields["dxgi_host_local_MiB"] is not None:
                fields["dxgi_host_local_MiB"] /= 2**20
            fields["roles"] = [p["role"] for p in item["processes"]]
            info.setdefault("resources", {})[key] = fields
        seeks = raw.get("seeks")
        if seeks:
            for x in seeks:
                seek_samples.append(
                    dict(
                        run=run,
                        **{
                            k: x.get(k)
                            for k in (
                                "request_ms",
                                "expected",
                                "actual",
                                "dispatch_ms",
                                "match_ms",
                                "observer_ms",
                                "gui_after_ms",
                            )
                        },
                    )
                )
            info["timings"] = {
                field: distribution(x.get(field) for x in seeks)
                for field in ("dispatch_ms", "match_ms", "observer_ms", "gui_after_ms")
            }
            info["failed_points"] = [
                x["request_ms"] for x in seeks if x.get("match_ms") is None or x["expected"] != x["actual"]
            ]
            info["slowest"] = sorted(
                [(x["match_ms"], x["request_ms"]) for x in seeks if x["match_ms"]], reverse=True
            )[:3]
            info["samples"] = len(seeks)
            if "probe" in raw:
                info["probe"] = raw["probe"]
        if raw["kind"] == "gap" and raw.get("trace"):
            info["seams"] = seams(raw)
        if raw["kind"] == "keys" and run.startswith("final"):
            info["signals"] = events(path.parent)
        if raw["kind"] == "layers":
            info["mask"] = raw.get("mask_rgb")
            info["scene"] = raw.get("scene")
        if raw.get("cuts"):
            cuts = raw["cuts"]
            info["cut"] = {
                "count": len(cuts),
                "changed": sum(op["count"] == 1 for op in cuts),
                "dispatch_ms": distribution(op["dispatch_ms"] for op in cuts),
                "advance_50_ms": distribution(op["resumed_ms"] for op in cuts if "resumed_ms" in op),
                "max_ack_timeouts": max(
                    op.get("resumed", {}).get("audio", {}).get("cut_ack_timeouts", 0) for op in cuts
                ),
                "max_ack_wait_us": max(
                    op.get("resumed", {}).get("audio", {}).get("cut_wait_us", 0) for op in cuts
                ),
                "cut_minus_ui_ms": [op["cut"] - op["point"] for op in cuts],
                "max_underruns": max(
                    op.get("resumed", {}).get("audio", {}).get("underruns") or 0 for op in cuts
                ),
            }
        for name in ("source-correlation", "correlation", "mixed-correlation"):
            measured = path.parent / (name + ".json")
            if measured.is_file():
                report = read(measured)
                info[name] = report.get("summary") or {k: v for k, v in report.items() if k != "cases"}
        if raw.get("events"):
            info["last"] = raw["events"][-1]["state"]
    with (root / "seek-samples.csv").open("w", newline="", encoding="utf8") as out:
        if seek_samples:
            writer = csv.DictWriter(out, list(seek_samples[0]))
            writer.writeheader()
            writer.writerows(seek_samples)
    (root / "trials.json").write_text(json.dumps(details, indent=2, ensure_ascii=False), encoding="utf8")
    accepted = [(k, x) for k, x in details.items() if x.get("exit")]
    print(
        "trials",
        len(details),
        "with exit receipt",
        len(accepted),
        "unclosed",
        [k for k, x in accepted if x["exit"]["still_alive"]],
    )
    for tag, x in accepted:
        if x["errors"] or x.get("failed_points"):
            print("review", tag, x.get("failed_points"), x["errors"])


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
