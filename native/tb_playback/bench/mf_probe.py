"""Run one fresh process per MF component. The driver does not open any media."""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import threading
import time
from pathlib import Path

import psutil


def measure(exe, media, mode, count, out, warmup, idle_seconds=0):
    log = []
    path = out / f"{media.stem}-{mode}.json"
    with path.with_suffix(".stderr").open("wb") as err, subprocess.Popen(
        [str(exe), mode, str(media), str(count + warmup)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, creationflags=subprocess.CREATE_NO_WINDOW
    ) as child:
        proc = psutil.Process(child.pid)
        timeout = threading.Timer(min(580, (count + warmup) * 4 + idle_seconds + 20), child.kill)
        timeout.start()
        try:
            for line in child.stdout:
                row = json.loads(line)
                row["threads"] = proc.num_threads()
                if row["phase"] != "open":
                    row["thread_ids"] = [entry.id for entry in proc.threads()]
                row["children"] = [[p.name(), p.pid, p.num_threads()] for p in proc.children(recursive=True)]
                row["warmup"] = row["round"] <= warmup
                row["elapsed_s"] = time.monotonic()
                log.append(row)
                if idle_seconds and row["phase"] == "closed" and row["round"] == warmup:
                    # No decoder exists and the probe waits on stdin. Observe
                    # the already-open device's own time-dependent worker pools.
                    started = time.monotonic()
                    with path.with_suffix(".idle.jsonl").open("x", encoding="utf8") as trace:
                        for second in range(5, idle_seconds + 1, 5):
                            time.sleep(max(0., started + second - time.monotonic()))
                            trace.write(json.dumps({
                                "elapsed_s": time.monotonic() - started,
                                "handles_including_sentinel": proc.num_handles(),
                                "thread_ids": [t.id for t in proc.threads()],
                                "children": [[p.name(), p.pid] for p in proc.children(recursive=True)]
                            }) + "\n")
                            trace.flush()
                child.stdin.write(b"\n")
                child.stdin.flush()
            if child.wait(timeout=5) or not log or log[-1]["phase"] != "settled":
                raise RuntimeError(f"{mode}: inspect {path.with_suffix('.stderr')}")
        finally:
            timeout.cancel()
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            path.write_text(json.dumps(log, indent=1), encoding="utf8")
    return summarize(log, mode, count)


def summarize(log, mode, count):
    """Keep absolute peaks separate from sustained growth after warmup."""
    assert log[0]["phase"] == "startup" and log[-1]["phase"] == "settled"
    rows = [r for r in log if r["phase"] == "closed" and not r["warmup"]]
    assert len(rows) == count
    inherited = {pid for _, pid, _ in log[0]["children"]}
    result = {"backend": next(r["backend"] for r in log if r["phase"] in ("open","decoded")), "opens": count,
              "startup_children": log[0]["children"],
              "extra_children_after_close": sum(sum(pid not in inherited for _, pid, _ in r["children"]) for r in rows)}
    for field in ("handles", "semaphores", "threads", "local", "nonlocal"):
        values = [r[field] for r in rows]
        result[field] = dict(first=values[0], low=min(values), high=max(values), last=values[-1], settled=log[-1][field])
    if mode in ("runtime","session") and result["backend"] == "mf-hevc-isolated-d3d11-gpu-copy":
        opened = [r for r in log if r["phase"] == "open" and not r["warmup"]]
        assert len(opened) == count and all(
            len([c for c in r["children"] if c[0] == "tb_hevc_worker.exe"]) == 1 for r in opened)
        baseline = next((r for r in log if r["phase"] == "device"), log[0])
        result["device_baseline"] = {k:baseline[k] for k in ("local","nonlocal")}
        # A transient driver-pool peak is reported even when it unwinds.
        # In addition to endpoints, compare edge deciles and the median
        # pairwise slope (robust to unrelated short OS pool fluctuations).
        for field in ("handles", "semaphores", "threads"):
            values = [r[field] for r in rows]
            width = max(1, count // 10)
            result[field]["edge_delta"] = statistics.median(values[-width:]) - statistics.median(values[:width])
            result[field]["median_slope"] = statistics.median(
                (v - values[i]) / (j - i) for j, v in enumerate(values) for i in range(j)
            ) if count > 1 else 0
        result["new_threads_settled"] = sorted(set(log[-1]["thread_ids"]) - set(log[0]["thread_ids"]))
        result["recovery_pass"] = (
            not result["extra_children_after_close"]
            and not result["new_threads_settled"]
            and all(result[k]["high"] <= baseline[k] and result[k]["settled"] == 0 for k in ("local","nonlocal"))
            and all(result[k]["last"] <= result[k]["first"] and
                    result[k]["settled"] <= result[k]["first"] and
                    result[k]["edge_delta"] <= 0 and result[k]["median_slope"] <= 0
                    for k in ("threads", "semaphores", "handles"))
        )
        result["strict_pass"] = (
            not result["extra_children_after_close"]
            and all(result[k]["high"] <= baseline[k] and result[k]["settled"] == 0 for k in ("local","nonlocal"))
            and all(result[k]["high"] <= result[k]["first"] and
                    result[k]["settled"] <= result[k]["first"] for k in ("threads", "semaphores", "handles"))
        )
    print(mode, result, flush=True)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("exe", type=Path)
    ap.add_argument("media", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("modes", nargs="+")
    ap.add_argument("--count", type=int, default=6)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--strict", action="store_true", help="also fail on a temporary peak above the first close")
    ap.add_argument("--recheck", action="store_true", help="evaluate existing traces without rewriting them")
    ap.add_argument("--observe-idle", type=int, default=0, help="observe host-only seconds after warmup, before the measured opens")
    args = ap.parse_args()
    if args.observe_idle not in range(0,181,5) or (args.observe_idle and not args.warmup):
        ap.error("idle observation needs warmup and 0..180 seconds in multiples of five")
    if not 1 <= args.count <= 500 or not 0 <= args.warmup <= 100:
        ap.error("invalid count or warmup")
    args.out.mkdir(exist_ok=True, parents=True)
    summary = {}
    errors = []
    for mode in args.modes:
        try:
            if args.recheck:
                log = json.loads((args.out / f"{args.media.stem}-{mode}.json").read_text(encoding="utf8"))
                summary[mode] = summarize(log, mode, args.count)
            else:
                summary[mode] = measure(args.exe, args.media, mode, args.count, args.out, args.warmup, args.observe_idle)
            if not summary[mode].get("recovery_pass", True):
                errors.append(f"{mode}: resources have not recovered")
            if args.strict and not summary[mode].get("strict_pass", True):
                errors.append(f"{mode}: strict resource recovery failed")
        except Exception as exc:
            errors.append(str(exc))
            print(exc, flush=True)
        suffix = "rechecked" if args.recheck else "summary"
        (args.out / f"{args.media.stem}-{suffix}.json").write_text(json.dumps(summary, indent=1), encoding="utf8")
    if errors:
        raise RuntimeError(errors)


if __name__ == "__main__":
    main()
