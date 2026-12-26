"""匯出剪輯：每一刀都要接到正確的那一格原片；不能精確切開時要改走較慢但正確的路，不能硬切。"""
import shutil
import subprocess
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_every_exported_picture_comes_from_the_right_moment import FFMPEG, needs_ffmpeg
from twobyteasr.exports import native_frame_windows as native
from twobyteasr.exports.roughcut_windows import source_playlist

FPS, KEY_EVERY = 25, 5


def ffmpeg(*arguments, **options):
    return subprocess.run([FFMPEG, "-v", "error", "-y", *map(str, arguments)], check=True, capture_output=True, **options).stdout


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """四秒，每一格灰階都不同；每五格一個完整畫面，沒有前後參考的畫面。"""
    path = tmp_path_factory.mktemp("cuts") / "影片 一.mp4"
    ffmpeg("-f", "lavfi", "-i", f"nullsrc=s=64x36:r={FPS}:d=4,geq=lum='20+N*2':cb=128:cr=128", "-c:v", "libx264", "-qp", 4, "-bf", 0, "-g", KEY_EVERY,
           "-keyint_min", KEY_EVERY, "-sc_threshold", 0, "-pix_fmt", "yuv420p", "-video_track_timescale", 12_800, path)
    return path


def job(start="0"):
    return SimpleNamespace(settings=SimpleNamespace(fps=FPS), export_context=dict(_native_start=str(start)))


def piece(path, first, count, frame, start=0):
    """從輸出的第 ``first`` 格起放 ``count`` 格，內容是原片的第 ``frame`` 格起。"""
    return first, first + count, dict(path=str(path), offset=Fraction(frame, FPS) - Fraction(start) - Fraction(first, FPS))


def shown(playlist):
    raw = ffmpeg("-f", "concat", "-safe", 0, "-segment_time_metadata", 1, "-auto_convert", 0, "-copyts", "-i", playlist, "-vf", "select=concatdec_select", "-fps_mode", "passthrough",
                 "-f", "rawvideo", "-pix_fmt", "gray", "-")
    return [round((np.median(row) * 219 / 255 + 16 - 20) / 2) for row in np.frombuffer(raw, np.uint8).reshape(-1, 64 * 36)]


@needs_ffmpeg
@pytest.mark.parametrize("cuts", [[(0, 10)], [(10, 7), (40, 13)], [(60, 20), (5, 5), (95, 5)], [(0, 100)]])
@pytest.mark.parametrize("start", [0, 2])
def test_one_reader_plays_exactly_the_kept_pictures(film, tmp_path, cuts, start):
    """幾段都來自同一個檔案、每段都從完整畫面開始：用一個解碼器讀，一格不多一格不少。"""
    batch, at = [], 100
    for frame, count in cuts:
        # 這一批在匯出中從第 100 格開始；時間以 _native_start 為準
        batch.append((at, at + count, dict(path=str(film), offset=Fraction(frame, FPS) - start - Fraction(at - 100, FPS))))
        at += count
    playlist = source_playlist(batch, job(start), tmp_path)
    assert playlist and shown(playlist) == [frame + step for frame, count in cuts for step in range(count)]


@needs_ffmpeg
@pytest.mark.parametrize("frame, fine", [(10, True), (11, False), (9, False), (99, False), (100, False), (105, False)])
def test_a_cut_that_does_not_begin_on_a_whole_picture_takes_the_careful_way(film, tmp_path, frame, fine):
    assert bool(source_playlist([piece(film, 0, 5, 0), piece(film, 5, 5, frame)], job(), tmp_path)) is fine


@needs_ffmpeg
def test_what_one_reader_cannot_play_is_refused(film, tmp_path):
    good = piece(film, 0, 5, 10)
    assert source_playlist([good], job(), tmp_path)
    other = tmp_path / "另一片.mp4"
    shutil.copy(film, other)
    quoted = tmp_path / "it's.mp4"
    shutil.copy(film, quoted)
    folded = tmp_path / "前後參考.mp4"
    ffmpeg("-i", film, "-c:v", "libx264", "-bf", 2, "-g", KEY_EVERY, "-sc_threshold", 0, folded)
    half = (5, 10, dict(path=str(film), offset=Fraction(1, 1000)))
    for batch in ([good, piece(other, 5, 5, 10)], [good, (5, 8, None)], [(0, 5, None)], [good, (5, 8, "raster")], [piece(quoted, 0, 5, 10)], [piece(folded, 0, 5, 10)], [good, half]):
        assert source_playlist(batch, job(), tmp_path) is None, batch
    proxy = piece(other, 5, 5, 20)
    proxy[2].update(path=str(film), decode_path=str(film))
    assert source_playlist([good, proxy], job(), tmp_path)
    proxy[2]["decode_path"] = str(other)
    assert source_playlist([good, proxy], job(), tmp_path) is None, "實際解碼的是另一個檔案"


# ---- 畫面時間不規則的影片 ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def uneven(tmp_path_factory):
    """遊戲錄影常見：畫面間隔不固定。這裡只留下第 0、1、2、5、9、14… 格，時間保持原樣。"""
    path = tmp_path_factory.mktemp("uneven") / "錄影.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=64x36:r=25:d=8", "-vf", "select='not(mod(n*n,7))+lt(n,3)'", "-fps_mode", "passthrough", "-c:v", "libx264", "-bf", 0, "-g", 10,
           "-pix_fmt", "yuv420p", "-video_track_timescale", 12_800, path)
    return path


@needs_ffmpeg
def test_whether_a_moment_has_its_own_picture_is_read_from_the_file(uneven):
    """只看平均幀率不夠：每一刻是不是剛好有一格，要看檔案裡真正的時間。"""
    import av
    with av.open(str(uneven)) as mux:
        real = {Fraction(packet.pts) * packet.time_base for packet in mux.demux(video=0) if packet.pts is not None}
    assert 20 < len(real) < 100
    identity = (uneven.stat().st_size, uneven.stat().st_mtime_ns)
    found = {Fraction(n, 25) for n in range(200) if native.has_sample(str(uneven), identity, Fraction(n, 25))}
    assert found == real
    assert not native.has_sample(str(uneven), identity, Fraction(1, 25) + Fraction(1, 100_000)), "落在兩個時間刻度之間"
    assert not native.has_sample(str(uneven), identity, Fraction(1000))


# ---- 顯示卡出問題之後 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message, avoided", [
    ("No matching devices found", True), ("Device creation failed: -1", True), ("Cannot load nvcuda.dll", True), ("Vulkan is not supported", True), ("No such file or directory", False), ("Conversion failed!", False)])
def test_a_missing_graphics_card_is_not_asked_again_for_a_minute(monkeypatch, message, avoided):
    """顯示卡用不了：一分鐘內不再試。一般的匯出錯誤和顯示卡無關，不能因此停用。"""
    now = [1000.]
    monkeypatch.setattr(native, "_unavailable", {})
    monkeypatch.setattr(native.time, "monotonic", lambda: now[0])
    spec = dict(device_key=("ffmpeg", 1, "cuda"), decode_path="a", path="a", masks=[], geometry=False)
    legacy = lambda: native.legacy_device_spec(spec)
    assert legacy()["shader_gpu"] is False
    native.remember_device_failure(dict(spec, windows={}), message)
    assert legacy(), "分段匯出由各段自己記"
    native.remember_device_failure(spec, RuntimeError(message))
    assert (legacy() is None) is avoided
    now[0] += 59
    assert (legacy() is None) is avoided
    now[0] += 1
    assert legacy()["device_key"] == ("ffmpeg", 1, "cuda")


@needs_ffmpeg
def test_where_the_colour_samples_sit_is_read_from_the_film(film, tmp_path):
    left, top = tmp_path / "left.mp4", tmp_path / "topleft.mp4"
    for path, place in ((left, "left"), (top, "topleft")):
        ffmpeg("-f", "lavfi", "-i", "testsrc=s=64x36:r=25:d=0.2", "-vf", f"format=yuv420p,setparams=chroma_location={place}", "-c:v", "libx264", "-x264-params", f"chromaloc={0 if place == 'left' else 2}", path)
        assert native._chroma_location(FFMPEG, str(path), (path.stat().st_size, 1)) == place
    assert native._chroma_location(FFMPEG, str(tmp_path / "沒有.mp4"), (0, 0)) is None
    assert native._chroma_location(str(tmp_path / "ffmpeg"), str(left), (1, 1)) is None
