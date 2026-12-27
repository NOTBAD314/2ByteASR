"""分段匯出：每一格畫面都要來自時間軸那一刻的片段；沒字幕的段落才可以不畫字幕；分段接回來一格不少、時間不跳。"""
import os
import random
import shutil
import subprocess
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import av
import pytest

from twobyteasr.exports import native_frame_windows as native
from twobyteasr.exports import parallel_video_export as parallel
from twobyteasr.exports.roughcut_windows import encoding_batches, prepare_timeline
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")


@pytest.fixture
def cut(tmp_path, monkeypatch):
    """建立一條影片軌的剪輯；素材的規格由測試給定，不需要真的顯示卡。"""
    monkeypatch.setattr(native, "_chroma_location", lambda *_args: "left")
    monkeypatch.setattr("twobyteasr.exports.gpu_vulkan_device.vulkan_index", lambda _ffmpeg: 0)
    sources = [tmp_path / f"{name}.mp4" for name in "ab"]
    for path in sources:
        path.touch()

    def make(rows, *, fps=30, start=0, seconds=None, ass=""):
        rate = Fraction(str(fps)).limit_denominator(100100)
        monkeypatch.setattr(native, "_stream_shape", lambda *_args: (384, 216, Fraction(600), 1, rate, True, (1, 1, 1, 1)))
        clips = [dict(id=f"c{n}", asset_id="ab"[n % 2], timeline_in_ms=at, timeline_out_ms=at + length, source_in_ms=source, source_out_ms=source + length,
                      effects={}, transform={}, playback_rate=1.) for n, (at, length, source) in enumerate(rows)]
        graph = dict(video_tracks=[dict(id="V1", clips=clips)], fps=fps, width=384, height=216, clip_transitions=[], audio_mix=[],
                     media_pool=[dict(asset_id=path.stem, canonical_source=str(path), duration_ms=600_000) for path in sources])
        end = Fraction(rows[-1][0] + rows[-1][1], 1000)
        job = RenderJob(str(sources[0]), str(ass), str(tmp_path / "out.mp4"), RenderSettings(encoder="h264_nvenc", width=384, height=216, fps=fps),
                        start_seconds=start, duration_seconds=seconds or float(end - Fraction(str(start))))
        return job, graph, sources[0]
    return make


def near_an_edge(ms, start, rate):
    """切點離格邊不到 1 毫秒時，算前一格或後一格都說得過去；這裡不替產品決定。"""
    place = (Fraction(ms, 1000) - start) * rate
    return abs(place - round(place)) / rate < Fraction(1, 1000)


@pytest.mark.parametrize("fps", [30, 25, 60, 29.97, 23.976])
def test_every_picture_belongs_to_the_clip_at_that_moment(cut, fps):
    pick = random.Random(int(fps * 10))
    rate = Fraction(str(fps)).limit_denominator(100100)
    checked = blanks = 0
    for _ in range(25):
        rows, at, start = [], pick.choice([0, 0, 137, 2003]), Fraction(pick.choice([0, 0, 1503]), 1000)
        for _clip in range(pick.randint(2, 7)):
            length = pick.randint(45, 1500)
            rows.append((at, length, pick.randint(0, 9000)))
            at += length + pick.choice([0, 0, 0, 7, 77, 400])
        if at / 1000 <= start + 1:
            continue
        job, graph, tool = cut(rows, fps=fps, start=float(start))
        spec = native.candidate(job, graph, tool)
        windows = list(spec["windows"].items())
        count = -(-(Fraction(str(job.duration_seconds)) * rate) // 1)
        assert windows[0][0][0] == 0 and windows[-1][0][1] == count
        assert all(left[0][1] == right[0][0] for left, right in zip(windows, windows[1:]))
        for (first, last), (kind, single, local) in windows:
            for frame in range(first, last):
                moment = start + Fraction(frame) / rate
                showing = [n for n, (begin, length, _source) in enumerate(rows) if Fraction(begin, 1000) <= moment < Fraction(begin + length, 1000)]
                if any(near_an_edge(edge, moment, rate) for row in rows for edge in (row[0], row[0] + row[1]) if abs(Fraction(edge, 1000) - moment) < 1 / rate):
                    continue
                checked += 1
                if not showing:
                    # 不滿一格的空隙由下一個片段補上，不可以閃黑；一格以上的空隙才是黑畫面。
                    if kind != "gap":
                        opening = next(row for row in rows if Fraction(row[0], 1000) > moment)
                        assert Fraction(opening[0], 1000) - moment < 1 / rate
                        assert abs(moment + local["offset"] - Fraction(opening[2], 1000)) < Fraction(1, 1000), "補上的是片段自己的第一格"
                    else:
                        blanks += 1
                    continue
                begin, _length, source = rows[showing[0]]
                assert kind == "native" and single["video_tracks"][0]["clips"][0]["id"] == f"c{showing[0]}"
                shown = moment + local["offset"]
                assert -Fraction(1, 1000) < shown - (moment - Fraction(begin, 1000) + Fraction(source, 1000)) < 1 / rate
                assert Path(local["path"]).stem == "ab"[showing[0] % 2]
    assert checked > 2000 and blanks > 40


def ass_file(folder, *spans):
    def clock(ms):
        return f"{ms // 3_600_000}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms // 10 % 100:02}"
    path = folder / "caption.ass"
    path.write_text("[Script Info]\nScriptType: v4.00+\n[Events]\nFormat: Layer, Start, End, Style, Text\n"
                    + "".join(f"Dialogue: 0,{clock(a)},{clock(b)},Default,字\n" for a, b in spans), "utf-8")
    return path


def test_a_caption_is_drawn_on_every_picture_that_should_have_it(cut, tmp_path):
    pick = random.Random(8)
    skipped = 0
    for _ in range(40):
        rows, at = [], 0
        for _clip in range(pick.randint(3, 9)):
            rows.append((at, pick.randint(200, 1500), pick.randint(0, 3000)))
            at += rows[-1][1]
        spans = sorted((begin * 10, begin * 10 + pick.randint(3, 180) * 10) for begin in (pick.randrange(at // 10) for _n in range(pick.randint(1, 4))))
        start = pick.choice([0, 0.4])
        job, graph, tool = cut(rows, start=start, ass=ass_file(tmp_path, *spans))
        spec = native.candidate(job, graph, tool)
        ready = prepare_timeline(job, graph, spec, tmp_path)
        windows = ready.export_context["native_windows"]["windows"]
        for (first, last), (_kind, _graph, local) in windows.items():
            covered = [frame for frame in range(first, last)
                       if any(a <= (Fraction(str(start)) + Fraction(frame, 30)) * 1000 < b for a, b in spans)]
            if local is not None and not local.get("captions", True):
                skipped += 1
                assert not covered
            if local is not None and covered:
                assert local["captions"]
    assert skipped > 40


def test_work_is_split_without_losing_or_repeating_a_picture():
    pick = random.Random(5)
    for _ in range(300):
        windows, at = {}, 0
        for _n in range(pick.randint(1, 40)):
            stop = at + pick.randint(1, 200)
            kind = pick.choice(["native", "native", "native", "gap", "raster", "masked"])
            local = None if kind in ("gap", "raster") else dict(geometry=False, mask={"x": 1} if kind == "masked" else None, name=at)
            windows[at, stop] = ("native" if kind == "masked" else kind, None, local)
            at = stop
        workers, inline = pick.randint(1, 6), pick.random() < .5
        parts = encoding_batches(windows, workers, inline_raster=inline)
        bounds = list(parts)
        assert bounds[0][0] == 0 and bounds[-1][1] == at and all(a[1] == b[0] for a, b in zip(bounds, bounds[1:]))
        for (first, last), (kind, pieces, _spec) in parts.items():
            if kind != "batch":
                source = [windows[key] for key in windows if key[0] < last and first < key[1]]
                assert all(entry[0] == kind for entry in source)
                continue
            assert pieces[0][0] == first and pieces[-1][1] == last and len(pieces) <= 12
            assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:])) and sum(piece[2] == "raster" for piece in pieces) <= 1
            for a, b, local in pieces:
                for frame in range(a, b):
                    kind, _graph, wanted = next(entry for key, entry in windows.items() if key[0] <= frame < key[1])
                    assert (local == "raster" and kind == "raster") or (local is wanted and kind in ("native", "gap"))


def segment(path, first, count, *options, rate=30):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=160x90:r={rate}:d=10", "-vf", f"trim=start_frame={first}:end_frame={first + count},setpts=PTS-STARTPTS",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-qp", "0", "-video_track_timescale", "90000", *options, str(path)], check=True, timeout=60)
    return path


def decoded(path):
    with av.open(str(path)) as mux:
        return [(frame.pts * frame.time_base, frame.to_ndarray(format="gray").tobytes()) for frame in mux.decode(video=0)]


@needs_ffmpeg
@pytest.mark.parametrize("bframes", ["0", "2"])
def test_joined_parts_play_every_picture_once_and_on_time(tmp_path, bframes):
    parts = [(0, 40), (40, 41), (41, 100), (100, 135)]
    files = [segment(tmp_path / f"{n}.mp4", first, last - first, "-bf", bframes) for n, (first, last) in enumerate(parts)]
    whole = decoded(segment(tmp_path / "whole.mp4", 0, 135))
    sound = tmp_path / "sound.m4a"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=f=440:r=48000:d=4.5", "-c:a", "aac", "-movflags", "+faststart", str(sound)], check=True, timeout=60)
    parallel._join_video_packets(files, parts, Fraction(30), tmp_path / "out.mp4", 0, None, {})
    assert decoded(tmp_path / "out.mp4") == whole and [at for at, _picture in whole] == [Fraction(n, 30) for n in range(135)]
    parallel._join_video_packets(files, parts, Fraction(30), tmp_path / "both.mp4", 1 << 20, None, {}, dict(path=sound, mode="continuous_encode"))
    assert decoded(tmp_path / "both.mp4") == whole

    def packets(path):
        with av.open(str(path)) as mux:
            return [(packet.pts, bytes(packet)) for packet in mux.demux(audio=0) if packet.size]
    assert packets(tmp_path / "both.mp4") == packets(sound)


@needs_ffmpeg
def test_a_part_with_missing_or_extra_pictures_is_refused(tmp_path):
    files = [segment(tmp_path / "a.mp4", 0, 20), segment(tmp_path / "b.mp4", 20, 20)]
    for parts in ([(0, 20), (20, 41)], [(0, 20), (20, 39)], [(0, 21), (21, 41)]):
        with pytest.raises(ValueError):
            parallel._join_video_packets(files, parts, Fraction(30), tmp_path / "out.mp4", 0, None, {})
    with pytest.raises(ValueError):
        parallel._join_video_packets(files, [(0, 20), (20, 40)], Fraction(7), tmp_path / "out.mp4", 0, None, {})
    with pytest.raises(InterruptedError):
        parallel._join_video_packets(files, [(0, 20), (20, 40)], Fraction(30), tmp_path / "out.mp4", 0, lambda: True, {})
    for frames, good in ((20, True), (19, False), (21, False)):
        if good:
            assert parallel._segment_metadata(FFMPEG, files[0], frames, Fraction(30), None)["width"] == 160
        else:
            with pytest.raises(RuntimeError, match="帧数"):
                parallel._segment_metadata(FFMPEG, files[0], frames, Fraction(30), None)
    with pytest.raises(RuntimeError, match="时长"):
        parallel._segment_metadata(FFMPEG, files[0], 20, Fraction(24), None)


def test_room_kept_at_the_front_is_always_enough():
    for seconds in (60, 61.5, 600, 3599.9):
        for fps in (24, 30, 60):
            needed = (seconds * fps + seconds * 48000 / 960) * 64
            size = parallel.reserved_moov_bytes(seconds, fps)
            assert size == 0 or (size >= needed + 1024 ** 2 and size % 1024 ** 2 == 0 and size - needed < 2.1 * 1024 ** 2)
    assert parallel.reserved_moov_bytes(600, 30) and parallel.reserved_moov_bytes(59.9, 60) == 0 and parallel.reserved_moov_bytes(100_000, 60) == 0
