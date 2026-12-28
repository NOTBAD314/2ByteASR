"""波形要畫在聲音真正發生的時間：放到多大、讀哪一段、生成到一半、取消後重來都一樣。用真的 ffmpeg（Linux 也會跑）。"""
import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import psutil
import pytest

from twobyteasr.playback.waveform_cache import (WaveformCache, WaveformGenerationError, generate_waveform_cache,
                                                generate_waveform_cache_incremental)

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
RATE = 16000
BEEPS = {2000: .25, 9500: .8, 41_230: .5}  # 開始毫秒：音量；每聲 300 毫秒


def recording(path, seconds=60, beeps=BEEPS):
    sound = np.zeros(RATE * seconds)
    for at, level in beeps.items():
        count = RATE * 300 // 1000
        first = RATE * at // 1000
        sound[first:first + count] = np.sin(2 * np.pi * 500 * np.arange(count) / RATE) * level
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(RATE)
        file.writeframes((sound * 32767).astype("<i2").tobytes())
    return path


def loud_spans(cache, start, end, width, threshold=.05):
    """畫面上看得到聲音的時間段。"""
    level, pairs = cache.read_window(start, end, width)
    step, origin = level.milliseconds_per_frame, cache.window_first_ms(level, start)
    loud = np.flatnonzero(pairs[:, 1] > threshold)
    spans = []
    for index in loud:
        if spans and index == spans[-1][1]:
            spans[-1][1] = index + 1
        else:
            spans.append([index, index + 1])
    return step, [(origin + a * step, origin + b * step, float(pairs[a:b, 1].max())) for a, b in spans]


@pytest.fixture(params=["at once", "piece by piece"])
def make(request):
    return generate_waveform_cache if request.param == "at once" else generate_waveform_cache_incremental


@pytest.mark.parametrize("width", [60, 700, 4000, 60_000])
def test_every_zoom_shows_each_sound_at_its_time(tmp_path, make, width):
    cache = WaveformCache(make(recording(tmp_path / "聲音.wav"), FFMPEG, cache_root=tmp_path / "cache"))
    assert not cache.metadata.incomplete and abs(cache.metadata.duration_ms - 60_000) <= 32
    step, spans = loud_spans(cache, 0, 60_000, width)
    assert step <= max(16, 2 * 60_000 / width) and len(spans) == len(BEEPS)
    for (at, level), (begin, end, height) in zip(BEEPS.items(), spans):
        assert at - step <= begin <= at and at + 300 <= end <= at + 300 + step, "一格的誤差以內"
        assert abs(height - level) < .01, "縮小看也不可以把尖峰抹平"


@pytest.mark.parametrize("start, end, expected", [(9400, 10_000, [9500]), (1999, 2001, [2000]), (2310, 9480, []), (30_000, 60_000, [41_230]), (59_000, 90_000, [])])
def test_a_part_reads_the_same_as_the_whole(tmp_path, make, start, end, expected):
    cache = WaveformCache(make(recording(tmp_path / "聲音.wav"), FFMPEG, cache_root=tmp_path / "cache"))
    step, spans = loud_spans(cache, start, end, 3000)
    found = [begin for begin, _, _ in spans]
    assert len(found) == len(expected)
    for begin, at in zip(found, expected):
        assert abs(begin - max(at, cache.window_first_ms(cache.choose_level(start, end, 3000), start))) <= step


def test_what_is_ready_can_be_drawn_while_the_rest_is_read(tmp_path):
    seen = []

    def ready(folder, coverage):
        cache = WaveformCache(folder)
        if cache.metadata.incomplete:
            _, spans = loud_spans(cache, 0, int(coverage), int(coverage))
            seen.append((coverage, [round(begin) for begin, _, _ in spans]))
    generate_waveform_cache_incremental(recording(tmp_path / "長.wav", 600, {**BEEPS, 500_000: .5}), FFMPEG, cache_root=tmp_path / "cache",
                                        snapshot_interval_ms=1, snapshot_min_wall_ms=0, on_snapshot=ready)
    assert len(seen) > 3 and [c for c, _ in seen] == sorted({c for c, _ in seen})
    for coverage, begins in seen:
        wanted = [at for at in (*BEEPS, 500_000) if at + 300 < coverage]
        assert len(begins) >= len(wanted) and all(abs(a - b) <= 32 for a, b in zip(begins, wanted))


@pytest.mark.parametrize("when", ["before", "halfway"])
def test_cancelling_stops_the_work_and_a_retry_is_complete(tmp_path, when):
    media, now = recording(tmp_path / "長.wav", 900), [when == "before"]
    with pytest.raises(InterruptedError):
        generate_waveform_cache_incremental(media, FFMPEG, cache_root=tmp_path / "cache", cancelled=lambda: now[0], snapshot_interval_ms=1,
                                            snapshot_min_wall_ms=0, on_snapshot=lambda folder, coverage: now.__setitem__(0, True))
    assert not [p for p in psutil.Process().children(recursive=True) if "ffmpeg" in p.name().lower()]
    for folder in (tmp_path / "cache").glob("*/metadata.json"):
        assert WaveformCache(folder.parent).metadata.incomplete, "做到一半的波形不可以標成完成"
    again = WaveformCache(generate_waveform_cache_incremental(media, FFMPEG, cache_root=tmp_path / "cache"))
    fresh = WaveformCache(generate_waveform_cache_incremental(media, FFMPEG, cache_root=tmp_path / "other"))
    assert not again.metadata.incomplete
    for width in (900, 90_000):
        assert np.array_equal(again.read_window(0, 900_000, width)[1], fresh.read_window(0, 900_000, width)[1])


def test_a_changed_file_gets_a_new_waveform_and_an_unchanged_one_is_reused(tmp_path, make):
    media = recording(tmp_path / "聲音.wav")
    first = make(media, FFMPEG, cache_root=tmp_path / "cache")
    written = (first / "metadata.json").stat().st_mtime_ns
    assert make(media, FFMPEG, cache_root=tmp_path / "cache") == first and (first / "metadata.json").stat().st_mtime_ns == written
    recording(media, 60, {20_000: .6})
    os.utime(media, ns=(written + 10**10, written + 10**10))
    cache = WaveformCache(make(media, FFMPEG, cache_root=tmp_path / "cache"))
    step, spans = loud_spans(cache, 0, 60_000, 6000)
    assert len(spans) == 1 and abs(spans[0][0] - 20_000) <= step


def test_the_chosen_sound_track_is_the_one_drawn(tmp_path, make):
    one, two, both = recording(tmp_path / "一.wav", 20, {3000: .5}), recording(tmp_path / "二.wav", 20, {12_000: .5}), tmp_path / "兩條.mka"
    subprocess.run([FFMPEG, "-v", "error", "-i", str(one), "-i", str(two), "-map", "0:a", "-map", "1:a", "-c", "copy", str(both)], check=True)
    for stream, at in ((0, 3000), (1, 12_000)):
        step, spans = loud_spans(WaveformCache(make(both, FFMPEG, cache_root=tmp_path / "cache", audio_stream=stream)), 0, 20_000, 2000)
        assert len(spans) == 1 and abs(spans[0][0] - at) <= step


def test_a_file_without_sound_is_an_error_and_not_an_empty_waveform(tmp_path, make):
    broken = tmp_path / "壞.wav"
    broken.write_bytes(b"not a sound" * 1000)
    with pytest.raises(WaveformGenerationError):
        make(broken, FFMPEG, cache_root=tmp_path / "cache")
    for folder in (tmp_path / "cache").glob("*/metadata.json"):
        assert WaveformCache(folder.parent).metadata.incomplete
