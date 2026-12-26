"""快速匯出直接複製未改動的畫面：每一格都要是該放的那一格，而且只能複製能獨立播放的完整段落。"""
import os
import random
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import av
import pytest

from twobyteasr.exports import smart_gop as smart
from twobyteasr.exports.studio_render import RenderSettings

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")


def test_every_output_picture_is_either_the_right_copy_or_encoded():
    pick = random.Random(3)
    copied = refused = 0
    for _ in range(400):
        boundaries = [0]
        while boundaries[-1] < 200:
            boundaries.append(boundaries[-1] + pick.randint(1, 30))
        intervals, at = [], 0
        for _clip in range(pick.randint(1, 4)):
            length = pick.randint(1, 90)
            intervals.append((at, at + length, pick.randint(0, boundaries[-1] - length)))
            at += length
        effects = [(begin, begin + pick.randint(1, 12)) for begin in (pick.randrange(at) for _n in range(pick.randint(0, 3)))]
        wanted = {frame: source + frame - left for left, right, source in intervals for frame in range(left, right)}
        touched = {frame for begin, stop in effects for frame in range(begin, stop)}
        # 裁判：某段原片完整落在同一個片段裡、而且沒有任何特效碰到，就應該能直接複製。
        reusable = {}
        for left, right, source in intervals:
            for first, stop in zip(boundaries, boundaries[1:]):
                frames = {left + n - source: n for n in range(first, stop)}
                if min(frames) >= left and max(frames) < right and not touched & frames.keys():
                    reusable.update(frames)
        if not reusable:
            with pytest.raises(smart.GopUnavailable):
                smart.timeline_runs(boundaries, intervals, effects)
            refused += 1
            continue
        runs = smart.timeline_runs(boundaries, intervals, effects)
        assert [run.first for run in runs] == [0, *[run.stop for run in runs[:-1]]] and runs[-1].stop == at
        got = {}
        for run in runs:
            assert run.stop > run.first
            if run.source is not None:
                got.update({frame: run.source + frame - run.first for frame in range(run.first, run.stop)})
                assert run.source in boundaries and run.source + run.stop - run.first in boundaries
        assert got == reusable and all(wanted[frame] == source for frame, source in got.items())
        assert not any(a.source is None and b.source is None for a, b in zip(runs, runs[1:]))
        copied += 1
    assert copied > 100 and refused > 30


def test_a_cut_outside_the_material_is_refused():
    bounds = [0, 30, 60]
    for first, stop in ((-1, 30), (0, 61), (30, 30), (40, 30)):
        with pytest.raises(smart.GopUnavailable):
            smart.runs(bounds, first, stop)
    assert smart.runs(bounds, 0, 60) == [smart.Run(0, 60, 0)]
    assert smart.runs(bounds, 1, 60) == [smart.Run(0, 29), smart.Run(29, 59, 30)]
    for interval in ((0, 60, 1), (0, 30, -1)):
        with pytest.raises(smart.GopUnavailable):
            smart.timeline_runs(bounds, [interval], ())


def test_too_many_pieces_are_not_attempted():
    bounds = list(range(0, 3000, 10))
    effects = [(n, n + 1) for n in range(5, 2990, 20)]
    with pytest.raises(smart.GopUnavailable, match="too many"):
        smart.timeline_runs(bounds, [(0, 2990, 0)], effects)
    assert len(smart.timeline_runs(bounds, [(0, 1280, 0)], effects)) == 128


SETTINGS = RenderSettings(encoder="libx264", width=160, height=90, fps=30, audio_codec="none", gop=15)


def encode(path, *options, rate=30, seconds=3, size="160x90"):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={rate}:d={seconds}", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", *options, str(path)], check=True, timeout=60)
    return path


def pictures(path):
    with av.open(str(path)) as mux:
        return [frame.to_ndarray(format="gray").tobytes() for frame in mux.decode(video=0)]


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    return encode(tmp_path_factory.mktemp("film") / "a.mp4", "-g", "15", "-keyint_min", "15", "-sc_threshold", "0", "-bf", "2", "-flags", "+cgop")


@needs_ffmpeg
def test_copied_pictures_are_identical_and_start_at_zero(film, tmp_path):
    with av.open(str(film)) as mux:
        bounds = smart.index_gops(mux, Fraction(30), SETTINGS, None)
    assert bounds == [0, 15, 30, 45, 60, 75, 90]
    original = pictures(film)
    for first, count in ((0, 15), (15, 30), (75, 15), (0, 90)):
        smart.copy_run(film, tmp_path / f"{first}.mp4", first, count, Fraction(30), None)
        assert pictures(tmp_path / f"{first}.mp4") == original[first:first + count]
        with av.open(str(tmp_path / f"{first}.mp4")) as mux:
            stamps = sorted(packet.pts * packet.time_base for packet in mux.demux(video=0) if packet.size)
        assert stamps == [Fraction(n, 30) for n in range(count)]


@needs_ffmpeg
@pytest.mark.parametrize("first, count", [(7, 15), (15, 20), (75, 30), (90, 15)])
def test_a_piece_that_cannot_play_on_its_own_is_never_copied(film, tmp_path, first, count):
    with pytest.raises(smart.GopUnavailable):
        smart.copy_run(film, tmp_path / "out.mp4", first, count, Fraction(30), None)


@needs_ffmpeg
def test_files_with_another_rhythm_or_shape_are_not_copied(film, tmp_path):
    from dataclasses import replace
    with av.open(str(film)) as mux:
        for rate, settings in ((Fraction(25), SETTINGS), (Fraction(30), replace(SETTINGS, width=320)), (Fraction(30), replace(SETTINGS, height=180)),
                               (Fraction(30), replace(SETTINGS, pixel_format="yuv420p10le"))):
            with pytest.raises(smart.GopUnavailable):
                smart.index_gops(mux, rate, settings, None)
    uneven = tmp_path / "uneven.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=2", "-vf", "select='not(eq(n,20))'", "-fps_mode", "vfr",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "15", str(uneven)], check=True, timeout=60)
    late = tmp_path / "late.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-itsoffset", "0.5", "-i", str(film), "-c", "copy", str(late)], check=True, timeout=60)
    # 開放式段落：後一段開頭的畫面要靠前一段才能解開。
    joined = encode(tmp_path / "open.mp4", "-x264-params", "keyint=15:min-keyint=1:scenecut=0:open-gop=1:bframes=2:b-adapt=0")
    for path in (uneven, late):
        with av.open(str(path)) as mux, pytest.raises(smart.GopUnavailable):
            smart.index_gops(mux, Fraction(30), SETTINGS, None)
    with av.open(str(joined)) as mux:
        assert smart.index_gops(mux, Fraction(30), SETTINGS, None) == [0, 90], "只有第一格能獨立解開，整支只能當一段"


@needs_ffmpeg
def test_stopping_is_noticed_while_reading(film, tmp_path):
    with av.open(str(film)) as mux, pytest.raises(InterruptedError):
        smart.index_gops(mux, Fraction(30), SETTINGS, lambda: True)
    with pytest.raises(InterruptedError):
        smart.copy_run(film, tmp_path / "o.mp4", 0, 15, Fraction(30), lambda: True)
    with pytest.raises(InterruptedError):
        smart.seal_encoded_source(film, FFMPEG, SETTINGS, lambda: True)


@needs_ffmpeg
def test_only_a_file_this_program_made_with_the_same_settings_is_trusted(film, tmp_path, monkeypatch):
    from dataclasses import replace
    monkeypatch.setattr(smart, "_receipts", smart.OrderedDict())
    assert not smart.has_receipts()
    keys = [smart.seal_encoded_source(film, FFMPEG, SETTINGS) for _ in range(33)]
    assert smart.has_receipts() and len(set(keys)) == 33 and len(smart._receipts) == 32 and keys[0] not in smart._receipts
    same = smart._contract(FFMPEG, SETTINGS)
    for change in (dict(quality=5), dict(preset="slow"), dict(gop=30), dict(b_frames=3), dict(fps=25), dict(width=320), dict(height=180),
                   dict(profile="high"), dict(level="4.1"), dict(pixel_format="yuv422p"), dict(encoder="h264_nvenc")):
        assert smart._contract(FFMPEG, replace(SETTINGS, **change)) != same, change
    other = tmp_path / "ffmpeg-other"
    other.write_bytes(b"x")
    assert smart._contract(other, SETTINGS) != same
