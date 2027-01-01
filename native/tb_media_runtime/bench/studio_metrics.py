"""Metrics from real W15 submissions, W9 events, Qt and process-only WASAPI."""
from __future__ import annotations

from collections import Counter
from itertools import pairwise
import math
import json


def distribution(values):
    rows = sorted(values)
    if not rows:
        return {"n": 0}

    def at(p):
        return rows[math.ceil(len(rows) * p) - 1]
    return dict(n=len(rows), p50=at(.50), p95=at(.95), p99=at(.99), maximum=rows[-1])


def gaps(rows):
    return distribution((b["qpc"] - a["qpc"]) * 1000 for a, b in pairwise(rows))


def loopback(out):
    # W10 signals() validates scope, sample format and the packet QPC clock.
    from score import signals
    import numpy as np

    times, pcm, bad = signals(out)
    windows = len(pcm) // 4800
    frames = pcm[:windows*4800].reshape(windows, 4800, 2).mean(axis=2)
    spectrum = 2 * abs(np.fft.rfft(frames * np.hanning(4800), axis=1)) / 2400
    # Magnitudes in 16-bit PCM units. The controls are centred on 997 and
    # 1601 Hz; include both adjacent bins for a 100 ms FFT.
    tones = {}
    for hz in (997, 1601):
        amplitudes = spectrum[:, hz//10-1:hz//10+3].max(axis=1)
        tones[hz] = dict(peak=float(amplitudes.max(initial=0)),
                         positive_windows=int(np.count_nonzero(amplitudes > 5.0)),
                         amplitudes=amplitudes.tolist())
    return dict(scope="process_tree", windows=windows, qpc=times[:windows*4800:4800].tolist(),
                bad_qpc=bad, tones=tones)


def measure(report, traces, samples, signals, observed):
    start, end = report["play_qpc"], report["end_qpc"]
    seconds = end-start
    shown = [r for r in traces if r["presented"]]
    # One presentable project frame per transport epoch. Never count a
    # swapchain redraw, a decoder completion or a requested frame as progress.
    by_id = {}
    for row in shown:
        key = row["stamp"]["generation"], row["stamp"]["frame"]
        by_id.setdefault(key, row)
    frames = list(by_id.values())
    ids = [r["stamp"]["frame"] for r in frames]
    unique = set(ids)
    reversals = [[a, b] for a,b in pairwise(ids) if b <= a]
    steady = [r for r in frames if start+1 <= r["qpc"] < end]
    full_count = 600 if report["full_run"] else math.floor(report["seconds"] * 60)
    missing = sorted(set(range(full_count))-unique)
    late = [s for s in samples if s["state"].get("presented_frame") is not None
            and s["state"]["frame"] - s["state"]["presented_frame"] > 2]
    native = bool(frames) and all(r.get("submitted_at_us") is not None for r in frames)
    def delta(a,b):
        if native:
            return (b["submitted_at_us"]-a["submitted_at_us"])/1000
        return (b["qpc"]-a["qpc"])*1000
    ft = [{"from": a["stamp"]["frame"], "to": b["stamp"]["frame"],
           "ms": delta(a,b)} for a,b in pairwise(frames)
          if a["stamp"]["generation"] == b["stamp"]["generation"]]
    stable = [row for row in ft if row["from"] >= 60]
    elapsed = sum(row["ms"] for row in stable) / 1000
    # Map the independent screen code to the actual V1 PTS, not to project
    # frames: 1.25x can legitimately skip a source number, 0.8x can repeat it.
    source_codes = {2048+round(src["pts_us"]*60/1_000_000) for f in frames
                    for src in f["stamp"]["sources"] if src["track"] == "V1"}
    timeline_painted = []
    previous = report["first"]["native_frames"]
    for row in samples:
        if row["native_frames"] > previous:
            timeline_painted.append(row)
            previous = row["native_frames"]
    matched = []
    for row in samples:
        if not row.get("timeline") or not row.get("state", {}).get("ready"):
            continue
        state = row["state"]
        stamp, requested, pts, actual, ms, follow = row["timeline"]
        if not follow:
            continue
        expected = [row["session"], state["presented_project"], state["presented_revision"],
                    state["presented_epoch"], state["presented"]]
        ok = (list(stamp) == expected and actual == state["presented_frame"]
              and pts == state["pts_us"] and ms == (actual*1000+30)//60)
        # A repeated presentation serial can keep the first requested frame
        # while the audio clock advances. Record both observations verbatim.
        matched.append(dict(qpc=row["qpc"], ok=ok, requested=requested,
                            now_requested=state["frame"], presented=actual))
    paint_offsets = [abs(r["paint"]["project_ms"] - r["timeline"][4])
                     for r in timeline_painted if r["native_active"] and r["timeline"]
                     and r["timeline"][5] and r.get("paint") and "project_ms" in r["paint"]]
    counts = Counter(len(r["stamp"]["sources"]) for r in frames)
    changes = []
    for t, code in observed:
        if code >= 0 and start <= t < end and (not changes or changes[-1]["code"] != code):
            changes.append(dict(qpc=t, code=code))
    return dict(wall_s=seconds, presents=len(shown), distinct_epoch_frames=len(frames),
                distinct_frame_numbers=len(unique), redraws=len(shown)-len(frames),
                missing_project_frames=missing, reversed_or_repeated=reversals,
                stale_observations=len(late),
                largest_follow_gap=max((s["state"]["frame"] - s["state"]["presented_frame"]
                                        for s in late), default=0),
                first_frame=ids[0] if ids else None, last_frame=ids[-1] if ids else None,
                fps=len(frames)/seconds,
                steady_after_first_second_fps=len(steady)/(seconds-1) if seconds > 1 else None,
                intervals_ms=distribution(row["ms"] for row in ft),
                steady_intervals_ms=distribution(row["ms"] for row in stable),
                # Do not report a healthy cadence for a partial presentation
                # series if the audio clock carried on alone through EOF.
                steady_span_fps=len(stable)/elapsed if elapsed>0 and not missing else None,
                intervals_over_two_frames=sum(row["ms"]>2000/60 for row in ft),
                drain_interval_ms=gaps(frames), qt_position_intervals_ms=gaps(signals),
                qt_timeline_observation_intervals_ms=gaps(timeline_painted),
                timing_source=("monotonic submitted_at_us of the native presenter, per generation" if native
                               else "QPC at trace drain; entries drained together share their observation time"),
                slowest=sorted(ft, key=lambda x: -x["ms"])[:20],
                delivery_batches=dict(Counter(Counter(r["qpc"] for r in shown).values())),
                stages_us={key: distribution(r["stages_us"][key] for r in frames)
                           for key in frames[0]["stages_us"]} if frames else {},
                layer_counts=dict(counts), levels=dict(Counter(r["level"] or "gap" for r in frames)),
                cpu_frame_uploads=sum(r["video_uploads"] for r in shown),
                captions_drawn=sum(r["caption_drawn"] for r in frames),
                timeline_follow_samples=len(matched),
                latest_timeline_paint_delta_ms=distribution(paint_offsets),
                timeline_mismatches=[r for r in matched if not r["ok"]],
                timeline_active=sum(r["native_active"] for r in samples),
                timeline_observations=len(samples),
                timeline_presents=report["last"]["native_frames"]-report["first"]["native_frames"],
                audio_clock_samples=sum(r["state"].get("clock") == "audio" for r in samples),
                desktop_probe=dict(samples=len(observed), visible_code_changes=len(changes),
                                   expected_distinct_v1=len(source_codes),
                                   measured_distinct_v1=len(source_codes.intersection(c["code"] for c in changes)),
                                   out_of_source=sorted({c["code"] for c in changes if c["code"] and c["code"] not in source_codes}),
                                   black_samples=sum(code==0 for t,code in observed if start<=t<end),
                                   ambiguous_samples=sum(code<0 for t,code in observed if start<=t<end),
                                   intervals_ms=gaps(changes),
                                   note="Source numbers can repeat under slow motion; not project FPS."))


def validate_trace(scene, traces):
    """Cross-check each actual frame against the independent frozen projection.

    The 60 Hz fixtures have known PTS. A fractional rate requests an instant
    inside a sample, so compare the chosen PTS to the floor, not the request.
    """
    ir = json.loads((scene/"frames.json").read_text(encoding="utf8"))
    cues = json.loads((scene/"captions.json").read_text(encoding="utf8"))["cues"]
    mismatches, seen, levels = [], set(), Counter()
    source_count = cue_count = 0
    for row in traces:
        stamp = row["stamp"]
        n = stamp["frame"]
        key = stamp["generation"], n
        if not row["presented"] or key in seen:
            continue
        seen.add(key)
        if not 0 <= n < len(ir):
            mismatches.append([n, "out of range"])
            continue
        t = (n*1_000_000+30)//60
        expected = [(c["id"], t-c["start_us"]+c["offset_us"], c["offset_us"])
                    for c in cues if c["start_us"] <= t < c["end_us"]]
        actual = [(c["id"], c["local_us"], c["cut_phase_us"]) for c in stamp["captions"]]
        cue_count += len(actual)
        if expected != actual or not expected and row["caption_drawn"]:
            mismatches.append([n, "caption", actual, expected])
        layers = ir[n]["inputs"]
        if len(stamp["sources"]) != len(layers):
            mismatches.append([n, "layer count", len(stamp["sources"]), len(layers)])
        for src, layer in zip(stamp["sources"], layers):
            source_count += 1
            levels[(src["track"],src["level"])] += 1
            target = layer["source_us"]
            pts = (((target + 1)*60//1_000_000)*1_000_000+30)//60
            if (json.loads(layer["layer_id"]) != [src["track"],src["clip"]]
                    or src["request_us"] != target or abs(pts-src["pts_us"]) > 1
                    or src["color"]["spec"] != layer["color"]):
                mismatches.append([n, "video", src, layer, pts])
    return dict(frames=len(seen), source_samples=source_count, cue_samples=cue_count,
                levels={f"{track}-{level}": count for (track,level),count in levels.items()},
                mismatches=mismatches)


def playback_gates(report):
    m = report["summary"]
    final = report["last"]["state"]
    return dict(
        continuous_coverage=not m["missing_project_frames"] and not m["reversed_or_repeated"],
        terminal_frame=(not report["full_run"] or
                        (final["eof"] and final["frame"] == final["presented_frame"]
                         == m["last_frame"] == 599)),
        audio_complete=(not report["full_run"] or final["audio"]["played_frames"] == 480000),
        no_underruns=not final["audio"]["underruns"] and not final["audio"]["error"],
    )
