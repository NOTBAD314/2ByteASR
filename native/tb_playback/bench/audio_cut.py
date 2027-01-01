"""Measure the actual W10 transport using only its process-tree WASAPI loopback."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
from pathlib import Path

import numpy as np
from residual import find_old
from score import distribution, signals
from source_match import locate, similarity


def collect(examples, ffmpeg, folder, count):
    folder.mkdir(parents=True, exist_ok=False)
    media = folder.parent / "media/cuts-tagged.mp4"
    assert media.is_file()
    options = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    with (folder / "audio.stderr").open("wb") as err, subprocess.Popen(
        [examples / "audio_cut.exe", media, ffmpeg, str(count)], stderr=err,
        env=dict(os.environ, TWOBYTEASR_MEDIA_RUNTIME="1"), **options,
    ) as app:
        timer = threading.Timer(60, app.kill)
        timer.start()
        try:
            assert app.stdout.readline().strip() == b"READY"
            with subprocess.Popen(
                [examples / "process_loopback.exe", str(app.pid), "50000", folder / "loopback"],
                stderr=err, **options,
            ) as monitor:
                try:
                    assert monitor.stdout.readline().strip() == b"READY"
                    app.stdin.write(b"play\n")
                    app.stdin.flush()
                    raw = app.stdout.readline()
                    (folder / "result.json").write_bytes(raw)
                    monitor.communicate(b"stop\n", timeout=10)
                    assert monitor.returncode == 0
                    app.communicate(b"exit\n", timeout=5)
                    assert app.returncode == 0
                finally:
                    if monitor.poll() is None:
                        monitor.kill()
                        monitor.wait(timeout=5)
        finally:
            timer.cancel()
            if app.poll() is None:
                app.kill()
                app.wait(timeout=5)


def clock_audit(row, times, packets, expected, last):
    """Keep capture QPC, packet receipt, stream ticks and hardware frames separate."""
    c = row["clock"]
    before, after = c["before_stop"], c["after_stop"]
    assert c["epoch"] == row["old_epoch"] and c["frequency"] > 0
    assert before["stream_status"] == after["stream_status"] == 0
    submitted, pending, retired = c["submitted"], c["pending"], c["retired"]
    assert submitted - pending == retired == round(row["cut_ms"] * 48)
    # IAudioClock units are not samples. Position is stream-relative,
    # IAudioClock2's device counter has a different, endpoint-wide origin.
    play = round(before["stream_ticks"] * 48000 / c["frequency"])
    stop = round(after["stream_ticks"] * 48000 / c["frequency"])
    assert 0 <= play <= submitted and stop == retired
    corresponding = expected - retired + play
    assert 0 <= corresponding < len(times) and 0 < last < len(times)
    # Find the packet actually containing the final retained sample.
    packet = next(p for p in packets if p["offset_frames"] <= last - 1 < p["offset_frames"] + p["frames"])
    assert packet["flags"] & 5 == 0
    return dict(
        submitted_frames=submitted, pending_frames=pending, retired_frames=retired,
        stream_before_stop_frames=play, stream_after_stop_frames=stop,
        retired_ahead_of_stream_ms=(retired - play) / 48,
        # Compare the same position in the non-repeating stereo tag on
        # the render stream and in the process recording. Never subtract
        # the difference from the measured loopback-tail acceptance number.
        capture_minus_stream_ms=(times[corresponding] - before["stream_qpc_100ns"] / 1e7) * 1000,
        packet_received_after_first_ms=(packet["received_100ns"] - packet["qpc_100ns"]) / 1e4,
        packet_received_after_tail_ms=(packet["received_100ns"] / 1e7 - times[last]) * 1000,
        device_status=before["device_status"], device_frame=before["device_frame"],
        device_qpc_100ns=before["device_qpc_100ns"],
        capture_tail_qpc_100ns=round(times[last] * 1e7), received_100ns=packet["received_100ns"],
    )


def score(folder):
    rows = json.loads((folder / "result.json").read_bytes())["cuts"]
    times, pcm, bad = signals(folder)
    packets = json.loads((folder / "loopback.json").read_bytes())["packets"]
    source = np.fromfile(folder.parent / "media/reference.f32", "<f4").reshape(-1, 2).astype(float)
    ref = source[:, 0] - source[:, 1]
    wave = pcm[:, 0] - pcm[:, 1]
    checks = []
    for row in rows:
        state = row["state"]
        edge = row["old_source_ms"] * 48 + round(row["cut_ms"] * 48)
        target = row["new_source_ms"] * 48
        start, end = row["begin"], row["returned"]
        previous, before = locate(times, wave, ref, edge - 4800, start - .100)
        fresh, after = locate(times, wave, ref, target + 1440, end + .03, -.03, .16)
        result = dict(index=row["index"], prior=before, fresh=after, valid=False,
                      acknowledged=state["cut_quiet_epoch"] == row["old_epoch"],
                      stop_submit_us=state["cut_quiet_us"], queue_remaining=state["cut_queue_remaining"],
                      command_ms=(end - start) * 1000, ack_ms=(row["ack"] - start) * 1000)
        checks.append(result)
        if previous is None or fresh is None or before < .80 or after < .80:
            continue
        expected, onset = previous + 4800, fresh - 1440
        lo, hi = expected - 864, onset + 4800
        if not 0 <= lo < onset < hi < len(times) or any(times[previous] < bad_time < times[hi] for bad_time in bad):
            continue
        # Estimate the end of the tagged prior stream, subtracting the expected
        # new voice so that a short seam cannot look like an old tail.
        tagged = ref[edge - 4800:edge - 3120]
        scale = (tagged @ wave[previous:previous + 1680]) / (tagged @ tagged)
        new = np.zeros(hi - lo)
        # Mixer::next ramps the incoming generation over its first 96
        # samples. An unramped reference creates false sub-ms old tags.
        new[onset - lo:] = ref[target:target + 4800] * np.minimum(np.arange(4800) / 96., 1.)
        actual = wave[lo:hi]
        prior = scale * ref[edge - 864:edge - 864 + len(actual)]
        residual = actual - scale * new
        fit = np.r_[0., np.cumsum(prior * prior - 2 * prior * residual)]
        last = lo + int(np.argmin(fit))
        # Direct 1 ms matched windows plus a separate residual test over all
        # 5 ms excerpts of the region removed by this command.
        matches = []
        for j in range(0, min(hi - expected, target - edge) - 47, 48):
            if similarity(ref[edge + j:edge + j + 48], wave[expected + j:expected + j + 48]) > .70:
                matches.append(j // 48)
        begin = expected - lo
        search = find_old(actual[begin:], new[begin:], ref[edge:target], scale)
        result.update(valid=True, source_end_delta_samples=last - expected,
                      deleted_windows_ms=matches, residual=search,
                      tail_from_input_ms=max(0., (times[last] - start) * 1000),
                      tail_from_return_ms=max(0., (times[last] - end) * 1000),
                      new_onset_ms=(times[onset] - end) * 1000)
        if "clock" in row:
            result["clock"] = clock_audit(row, times, packets, expected, last)
        if row["index"] == 1:
            injected = actual[-960:].copy()
            injected[240:720] += .25 * scale * ref[edge:edge + 480]
            assert find_old(injected, new[-960:], ref[edge:target], scale)["hits"], "positive control missed"
            result["injected_control_detected"] = True
    good = [r for r in checks if r["valid"]]
    summary = dict(
        cuts=len(checks), valid=len(good), invalid=[x["index"] for x in checks if not x["valid"]],
        command_ack_missing=[x["index"] for x in checks if not x["acknowledged"]],
        queue_remaining=sum(x["queue_remaining"] for x in checks),
        wrong_source=[x["index"] for x in good if x["deleted_windows_ms"] or x["residual"]["hits"]],
        positive_end_delta=[x["index"] for x in good if x["source_end_delta_samples"] > 0],
        observed_period_mismatch=[r["index"] for r in rows if "observed_frames" in r and
                                  (r["observed_frames"] != r["state"]["period"]["current_frames"] or
                                   r["observed_rate"] != r["state"]["period"]["current_rate"])],
        endpoint=rows[-1]["state"]["period"], buffer_frames=rows[-1]["state"]["buffer_frames"],
        ack_timeouts=rows[-1]["state"]["cut_ack_timeouts"],
        underruns=rows[-1]["state"]["underruns"],
        **{k: distribution(x[k] for x in checks if x["acknowledged"])
           for k in ("stop_submit_us", "command_ms", "ack_ms")},
        **{k: distribution(x[k] for x in good)
           for k in ("tail_from_input_ms", "tail_from_return_ms", "new_onset_ms", "source_end_delta_samples")})
    if good and all("clock" in x for x in good):
        summary["clock"] = {name: distribution(x["clock"][name] for x in good) for name in (
            "submitted_frames", "pending_frames", "retired_frames", "stream_before_stop_frames",
            "stream_after_stop_frames", "retired_ahead_of_stream_ms", "capture_minus_stream_ms",
            "packet_received_after_first_ms", "packet_received_after_tail_ms")}
        summary["device_clock_ok"] = sum(x["clock"]["device_status"] == 0 for x in good)
    (folder / "score.json").write_text(json.dumps(dict(summary=summary, checks=checks), indent=1), encoding="utf8")
    print(json.dumps(summary, indent=1))
    assert good and not summary["invalid"] and not summary["command_ack_missing"]
    assert summary["queue_remaining"] == 0 and not summary["wrong_source"] and not summary["positive_end_delta"]
    assert not summary["observed_period_mismatch"]
    assert summary["stop_submit_us"]["p95"] <= 2000
    endpoint = summary["endpoint"]
    if endpoint["current_frames"] and endpoint["current_frames"] * 1000 < endpoint["current_rate"] * 10:
        assert summary["tail_from_input_ms"]["p95"] <= 10


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("examples", type=Path)
    parser.add_argument("ffmpeg", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--count", type=int, default=24)
    parser.add_argument("--score-only", action="store_true")
    arg = parser.parse_args()
    if not arg.score_only:
        collect(arg.examples, arg.ffmpeg, arg.folder, arg.count)
    score(arg.folder)
