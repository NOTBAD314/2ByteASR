"""錄影檔的時間：每一格的時間要和檔案裡寫的一樣；壞掉、不完整、時間不規則的檔案不能當成規則的來用。"""
import random
import shutil
import struct
import subprocess
from fractions import Fraction

import av
import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_every_exported_picture_comes_from_the_right_moment import FFMPEG, needs_ffmpeg
from twobyteasr.exports import native_frame_windows as native
from twobyteasr.exports.cuda_effect_route import Unsupported
from twobyteasr.exports.mp4_frame_clock import sample_grid
from twobyteasr.exports.static_caption_clock import windows
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.video_seek_window import SeekPacketReader, video_seek_window

pytestmark = needs_ffmpeg


def ffmpeg(*arguments):
    subprocess.run([FFMPEG, "-v", "error", "-y", *map(str, arguments)], check=True, capture_output=True)


def picture(seconds, fps):
    return "-f", "lavfi", "-i", f"testsrc2=s=64x36:r={fps}:d={seconds}"


H264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", 15)
FILMS = {
    # 名稱：(寫檔的參數, 幀率, 時間是否完全規則)
    "一般": ((*picture(2, 30), *H264, "-bf", 0), 30, True),
    "前後參考": ((*picture(2, 30), *H264, "-bf", 3), 30, True),
    "負的位移": ((*picture(2, 30), *H264, "-bf", 3, "-movflags", "negative_cts_offsets"), 30, True),
    "電影幀率": ((*picture(2, "24000/1001"), *H264, "-bf", 2), Fraction(24000, 1001), True),
    "毫秒刻度": ((*picture(3, 30), *H264, "-bf", 2, "-video_track_timescale", 1000), 30, False),
    "聲音先開始": (("-f", "lavfi", "-i", "sine=d=3", "-itsoffset", "0.5", *picture(2, 30), "-map", "0:a", "-map", "1:v", *H264, "-bf", 2), 30, None),
}


@pytest.fixture(scope="module")
def films(tmp_path_factory):
    folder = tmp_path_factory.mktemp("films")
    for name, (arguments, _, _) in FILMS.items():
        ffmpeg(*arguments, folder / f"{name}.mp4")
    return folder


def times(path):
    """每一格真正的時間（秒，依顯示順序），直接問解碼函式庫。"""
    with av.open(str(path)) as mux:
        return sorted(packet.pts * packet.time_base for packet in mux.demux(video=0) if packet.pts is not None)


def grid(path, rate, frames=None, **options):
    found = sample_grid(str(path), path.stat().st_size, Fraction(rate), frames or len(times(path)), **options)
    return found and [Fraction(int(tick), found[0]) for tick in found[1]]


@pytest.mark.parametrize("name", FILMS)
def test_the_times_are_those_in_the_file(films, name):
    path, rate, regular = films / f"{name}.mp4", *FILMS[name][1:]
    real = times(path)
    real = [time - real[0] for time in real]
    assert len(real) >= 47
    assert grid(path, rate, recording=True) == real
    assert grid(path, rate) == (real if regular else None), "不完全規則的影片不能當成規則的來算"
    for wrong in (len(real) - 1, len(real) + 1):
        assert grid(path, rate, wrong, recording=True) is None, "格數對不上"


def test_a_very_large_film_is_read_the_same_way(films, tmp_path):
    """超過 4 GB 的檔案用另一種寫法記錄大小；這裡把小檔案改寫成那種寫法。"""
    data = (films / "前後參考.mp4").read_bytes()
    at = data.index(b"mdat") - 4
    size, = struct.unpack(">I", data[at:at + 4])
    assert data[at - 8:at] == struct.pack(">I", 8) + b"free"
    large = tmp_path / "大.mp4"
    large.write_bytes(data[:at - 8] + struct.pack(">I4sQ", 1, b"mdat", size + 8) + data[at + 8:])
    assert times(large) == times(films / "前後參考.mp4")
    assert grid(large, 30) == grid(films / "前後參考.mp4", 30) and grid(large, 30)


@pytest.mark.parametrize("part", [0.3, 0.6, 0.95])
def test_a_film_that_was_cut_off_is_not_trusted(films, tmp_path, part):
    """索引在前面的檔案只下載了一半：索引完整，畫面不在。"""
    whole, half = tmp_path / "整.mp4", tmp_path / "半.mp4"
    ffmpeg("-i", films / "一般.mp4", "-c", "copy", "-movflags", "+faststart", whole)
    frames = len(times(whole))
    assert grid(whole, 30, frames)
    half.write_bytes(whole.read_bytes()[:int(whole.stat().st_size * part)])
    for recording in (False, True):
        assert grid(half, 30, frames, recording=recording) is None


def test_pictures_that_were_dropped_while_recording_are_noticed(tmp_path):
    path = tmp_path / "掉格.mp4"
    ffmpeg(*picture(3, 30), "-vf", "select='not(between(n,40,44))'", "-fps_mode", "passthrough", *H264, "-bf", 0, path)
    assert len(times(path)) == 85
    assert grid(path, 30, recording=True) is None


# ---- 匯出的每一格對到錄影的哪一格 ---------------------------------------------------------------------------------

def order(path, seconds, *, start=0, fps=30, clips=None, others=()):
    graph = None
    if clips is not None:
        pool = [dict(asset_id=str(n), canonical_source=str(file), duration_ms=60_000) for n, file in enumerate((path, *others))]
        rows = [dict(dict(id=f"c{n}", timeline_in_ms=at, timeline_out_ms=at + length, source_in_ms=source, source_out_ms=source + length, asset_id=asset, effects={}, transform={}, playback_rate=1.),
                     **extra) for n, (at, length, source, asset, extra) in enumerate(clips)]
        graph = dict(video_tracks=[dict(id="V1", clips=rows)], fps=fps, width=64, height=36, clip_transitions=[], audio_mix=[], media_pool=pool)
    return RenderJob(str(path), "", "out.mp4", RenderSettings(encoder="h264_nvenc", width=64, height=36, fps=fps), start_seconds=start, duration_seconds=seconds, direct_video_graph=graph)


def shown(job, rate):
    """每一格輸出畫面取自哪個檔案的哪一刻（檔案開頭算 0 秒）。"""
    rows = []
    for part in windows(job, FFMPEG, Fraction(rate)):
        assert part.first == len(rows)
        rows += [(part.path, part.stamp(index)) for index in range(part.first, part.last)]
    return rows


def nearest(path, moment):
    with av.open(str(path)) as mux:
        opened = Fraction(mux.start_time or 0, 1_000_000)
    real = [time - opened for time in times(path)]
    near = min(abs(time - moment) for time in real)
    return {time for time in real if abs(time - moment) == near}


@pytest.mark.parametrize("name", FILMS)
@pytest.mark.parametrize("start, seconds", [(0, 1.5), (0.4, 1.1), (Fraction(1003, 1000), 0.5)])
def test_every_exported_picture_is_the_nearest_one_in_the_recording(films, name, start, seconds):
    path, rate, _ = films / f"{name}.mp4", *FILMS[name][1:]
    if name == "電影幀率" and isinstance(start, Fraction):
        start = Fraction(24 * 1001, 24000)
    rows = shown(order(path, float(seconds), start=float(start), fps=float(rate)), rate)
    begin = Fraction(str(float(start)))
    assert len(rows) == -(-Fraction(str(float(seconds))) * Fraction(rate) // 1)
    for index, (file, moment) in enumerate(rows):
        assert file == str(path) and moment in nearest(path, begin + index / Fraction(rate)), (index, moment)


@pytest.fixture(scope="module")
def pair(films):
    return films / "一般.mp4", films / "前後參考.mp4"


CUTS = [(0, 500, 200, "0", {}), (500, 300, 1000, "1", {}), (800, 700, 100, "0", {})]


@pytest.mark.parametrize("seed", range(3))
def test_a_cut_recording_shows_each_clip_from_its_own_place(pair, seed):
    clips = list(CUTS)
    random.Random(seed).shuffle(clips)
    for start, seconds in ((0, 1.5), (0.6, 0.5), (0, 0.5)):
        rows = shown(order(pair[0], seconds, start=start, clips=clips, others=pair[1:]), 30)
        assert len(rows) == round(seconds * 30)
        for index, (file, moment) in enumerate(rows):
            now = Fraction(str(start)) + Fraction(index, 30)
            at, _, source, asset, _ = next(row for row in CUTS if row[0] <= now * 1000 < row[0] + row[1])
            assert file == str(pair[int(asset)]) and moment in nearest(file, now + Fraction(source - at, 1000)), index


@pytest.mark.parametrize("why, clips, seconds", [
    ("中間有空隙", [CUTS[0], (533, 267, 1000, "1", {})], 0.8),
    ("開頭有空隙", [CUTS[1]], 0.8),
    ("結尾沒有畫面", CUTS[:2], 1.0),
    ("有一段停用", [CUTS[0], (*CUTS[1][:4], dict(enabled=False)), CUTS[2]], 1.5),
    ("有一段變速", [CUTS[0], (*CUTS[1][:4], dict(source_out_ms=1600)), CUTS[2]], 1.5),
    ("有一段轉場", [CUTS[0], (*CUTS[1][:4], dict(envelopes=[1])), CUTS[2]], 1.5),
    ("超過影片結尾", [CUTS[0], (500, 700, 1500, "1", {})], 1.2)])
def test_what_this_fast_way_cannot_draw_is_refused(pair, why, clips, seconds):
    """這條快速路徑只會接畫面；做不到的要拒絕，由完整的繪製來做。"""
    with pytest.raises(Unsupported):
        shown(order(pair[0], seconds, clips=clips, others=pair[1:]), 30)


def test_a_track_that_is_off_or_a_second_track_is_refused(pair):
    for change in (dict(enabled=False), None):
        job = order(pair[0], 1.5, clips=CUTS, others=pair[1:])
        tracks = job.direct_video_graph["video_tracks"]
        tracks[0].update(change or {})
        if change is None:
            tracks.append(dict(tracks[0], id="V2"))
        with pytest.raises(Unsupported):
            shown(job, 30)


def test_films_with_different_colours_are_not_joined_blindly(pair, tmp_path):
    other = tmp_path / "另一種顏色.mp4"
    ffmpeg("-i", pair[1], "-c:v", "libx264", "-bf", 0, "-colorspace", "smpte170m", "-color_primaries", "smpte170m", "-color_trc", "smpte170m", "-color_range", "tv", other)
    same = tmp_path / "同一種顏色.mp4"
    shutil.copy(other, same)
    assert len(shown(order(other, 1.5, clips=CUTS, others=[same]), 30)) == 45
    with pytest.raises(Unsupported):
        shown(order(pair[0], 1.5, clips=CUTS, others=[other]), 30)


# ---- 從長片中間開始 ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def long(tmp_path_factory):
    """三十秒；10 到 20 秒每秒 25 格，之後每三秒才一格（靜止畫面的錄影）。"""
    path = tmp_path_factory.mktemp("long") / "長片.mp4"
    ffmpeg(*picture(30, 25), "-vf", "select='lt(t,20)+not(mod(n,75))'", "-fps_mode", "passthrough", *H264, "-bf", 2, path)
    return path


@pytest.mark.parametrize("source, begin", [(5., 0.), (10., 0.), (15., 14.), (15.02, 14.02), (19., 18.), (19.5, 18.5), (23.5, 13.5), (22., 12.), (24.02, 14.02), (27.5, 17.5)])
def test_reading_starts_close_only_where_pictures_are_dense(long, source, begin):
    """往前多讀一秒就夠的條件：這一秒裡和後面一秒裡都真的有畫面。兩種查法要給一樣的答案。

    剛好在疏密交界（20 秒附近）時產品可以選擇保守的十秒，那不算錯，所以不列在這裡。"""
    real = [float(time) for time in times(long)]
    close = source > 10 and any(source - .95 <= time <= source for time in real) and any(source <= time <= source + 1 for time in real)
    assert begin == pytest.approx(source - 1 if close else max(0, source - 10))
    with SeekPacketReader() as reader:
        for how in (None, reader):
            assert video_seek_window(FFMPEG, order(long, 1), str(long), source, reader=how) == pytest.approx(begin), how
