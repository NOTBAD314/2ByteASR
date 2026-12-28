"""拼接匯出前要確認每格畫面的時間都正確；匯出後要能發現壞掉、重疊或缺少的資料。全部用真的影片檔核對。"""
import shutil
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pytest

av = pytest.importorskip("av")

from twobyteasr.exports import av_validation as check
from twobyteasr.exports.mp4_frame_clock import regular_video_samples, sample_grid
from twobyteasr.system.platform_media import ffmpeg_tool

FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")
if not FFMPEG:
    pytest.skip("這台電腦沒有 ffmpeg", allow_module_level=True)


def film(path, rate="30", frames=60, *, b_frames=2, sound=False, extra=(), gop=15):
    command = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=96x64:r={rate}"]
    if sound:
        command += ["-f", "lavfi", "-i", f"sine=sample_rate=48000:duration={float(frames / Fraction(rate))}", "-c:a", "aac"]
    subprocess.run([*command, *extra, "-frames:v", str(frames), "-c:v", "libx264", "-bf", str(b_frames), "-g", str(gop), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)],
                   check=True, capture_output=True, timeout=60)
    return path


def grid(path, rate, frames, **options):
    return sample_grid(path, path.stat().st_size, Fraction(rate), frames, **options)


def shown(path):
    """PyAV 讀到的顯示時間（從第一格算起），和被測的程式無關。"""
    with av.open(str(path)) as mux:
        stream = mux.streams.video[0]
        times = sorted(packet.pts for packet in mux.demux(stream) if packet.size)
    return [time - times[0] for time in times]


@pytest.mark.parametrize("rate", ["24000/1001", "25", "30", "60000/1001"])
@pytest.mark.parametrize("b_frames", [0, 2])
def test_a_regular_film_has_exactly_the_times_a_player_uses(tmp_path, rate, b_frames):
    path = film(tmp_path / "a.mp4", rate, 47, b_frames=b_frames)
    scale, ticks = grid(path, rate, 47)
    assert ticks.tolist() == shown(path) and [Fraction(int(t), scale) for t in ticks] == [i / Fraction(rate) for i in range(47)]
    assert regular_video_samples(path, path.stat().st_size, Fraction(rate), 47)


def test_one_picture_alone_is_a_film_too(tmp_path):
    path = film(tmp_path / "a.mp4", "25", 1)
    assert grid(path, 25, 1)[1].tolist() == [0]


@pytest.mark.parametrize("rate, frames", [(30, 46), (30, 48), (25, 47), (Fraction(30000, 1001), 47), (30, 0), (30, -1), (0, 47), (30, 5_000_000)])
def test_a_film_that_is_not_what_was_expected_is_refused(tmp_path, rate, frames):
    path = film(tmp_path / "a.mp4", "30", 47)
    assert grid(path, 30, 47) is not None and grid(path, rate, frames) is None


@pytest.mark.parametrize("missing", ["not(eq(n\\,20))", "not(between(n\\,20\\,22))"])
@pytest.mark.parametrize("recording", [False, True])
def test_a_film_with_a_missing_picture_is_never_called_regular(tmp_path, missing, recording):
    path = film(tmp_path / "a.mp4", "30", 40, extra=("-vf", f"select='{missing}'", "-fps_mode", "vfr"))
    assert len(shown(path)) == 40 and grid(path, 30, 40, recording=recording) is None


def test_a_recording_may_be_a_little_uneven_and_keeps_its_own_times(tmp_path):
    path = film(tmp_path / "a.mp4", "30", 40, extra=("-vf", "settb=1/90000,setpts='N*3000+if(mod(N,2),700,0)'", "-fps_mode", "passthrough", "-enc_time_base", "1/90000", "-video_track_timescale", "90000"))
    assert grid(path, 30, 40) is None                                                                   # 一般片段要求完全規律
    scale, ticks = grid(path, 30, 40, recording=True)
    assert ticks.tolist() == shown(path) and ticks.tolist()[:4] == [0, 3700, 6000, 9700] and len({b - a for a, b in zip(ticks.tolist(), ticks.tolist()[1:])}) == 2
    with pytest.raises(ValueError):
        ticks[0] = 5                                                                                           # 共用的時間表不能被改掉


@pytest.mark.parametrize("late", [1400, 1600])
def test_a_recording_with_a_jump_of_half_a_picture_is_refused(tmp_path, late):
    path = film(tmp_path / "a.mp4", "30", 40, b_frames=0, extra=("-vf", f"settb=1/90000,setpts='N*3000+if(gte(N,20),{late},0)'", "-fps_mode", "passthrough", "-enc_time_base", "1/90000", "-video_track_timescale", "90000"))
    assert (grid(path, 30, 40, recording=True) is not None) is (late < 1500)


def box(data, *names):
    """某個 MP4 盒子內容開始的位置。"""
    at, end = 0, len(data)
    for name in names:
        while data[at + 4:at + 8] != name:
            at += struct.unpack(">I", data[at:at + 4])[0]
            assert at < end
        at += 8
    return at


TABLE = (b"moov", b"trak", b"mdia", b"minf", b"stbl")


@pytest.mark.parametrize("name, offset, value", [
    (b"stts", 4, 0), (b"stts", 4, 2), (b"stts", 8, 46), (b"stts", 8, 0), (b"stts", 12, 0), (b"stts", 0, 1),
    (b"ctts", 4, 0), (b"ctts", 8, 7), (b"ctts", 0, 1),
], ids=["no-rows", "too-many-rows", "one-less", "nothing", "no-time", "unknown", "order-empty", "order-count", "order-unknown"])
def test_a_damaged_time_table_is_refused(tmp_path, name, offset, value):
    path = film(tmp_path / "a.mp4", "30", 47)
    data = bytearray(path.read_bytes())
    at = box(data, *TABLE, name) + offset
    data[at:at + 4] = struct.pack(">I", value)
    path.write_bytes(data)
    assert grid(path, 30, 47) is None


@pytest.mark.parametrize("damage", [
    lambda data: data[:40], lambda data: b"", lambda data: data[:4] + b"zzzz" + data[8:200], lambda data: data.replace(b"mdhd", b"xxxx"),
    lambda data: data.replace(b"moov", b"xxxx"), lambda data: struct.pack(">I", 4) + data[4:], lambda data: struct.pack(">I", len(data) + 1) + data[4:],
], ids=["cut", "empty", "other", "no-clock", "no-tables", "tiny-box", "box-past-the-end"])
def test_something_that_is_no_film_is_refused_quietly(tmp_path, damage):
    path = film(tmp_path / "a.mp4", "30", 47)
    path.write_bytes(damage(path.read_bytes()))
    assert sample_grid(path, path.stat().st_size, Fraction(30), 47) is None


def test_a_film_that_starts_with_a_gap_is_only_accepted_as_a_recording(tmp_path):
    path = film(tmp_path / "a.mp4", "30", 40, extra=("-output_ts_offset", "0.5"))
    assert grid(path, 30, 40) is None and grid(path, 30, 40, recording=True)[1].tolist() == shown(path)


# --- 匯出後的檢查 -----------------------------------------------------------

def test_the_report_describes_the_film_that_was_written(tmp_path):
    path = film(tmp_path / "a.mp4", "25", 50, sound=True, gop=10)
    report = check.read_metadata(path, sample_index=True)
    video, sound = report["streams"]
    assert (video["codec_type"], video["codec_name"], video["width"], video["height"], video["pix_fmt"], video["nb_frames"]) == ("video", "h264", 96, 64, "yuv420p", "50")
    assert Fraction(video["avg_frame_rate"]) == 25 and float(video["duration"]) == pytest.approx(2, abs=0.05)
    assert (sound["codec_type"], sound["codec_name"]) == ("audio", "aac") and float(sound["duration"]) == pytest.approx(2, abs=0.05)
    assert report["format"]["size"] == str(path.stat().st_size) and float(report["format"]["duration"]) == pytest.approx(2, abs=0.05)
    with av.open(str(path)) as mux:
        packets = [(packet.stream.type, packet.dts, packet.is_keyframe) for packet in mux.demux() if packet.size]
    assert report["_sample_keys"] == [dts for kind, dts, key in packets if kind == "video" and key] and len(report["_sample_keys"]) == 5
    assert report["indexed_packets"] >= len(packets)
    assert check.read_metadata(path)["_sample_keys"] == [] and check.read_metadata(path.rename(tmp_path / "a.mkv")) is None


def test_a_film_cut_off_anywhere_after_its_tables_is_reported(tmp_path):
    whole = film(tmp_path / "a.mp4", "25", 50, sound=True, gop=10).read_bytes()
    for keep in (len(whole) - 1, len(whole) - 200, len(whole) * 3 // 4):
        path = tmp_path / "cut.mp4"
        path.write_bytes(whole[:keep])
        for options in ({}, {"sample_index": True}):
            with pytest.raises(RuntimeError):
                check.read_metadata(path, **options)


def test_two_pictures_never_share_the_same_bytes(tmp_path):
    path = film(tmp_path / "a.mp4", "25", 50, sound=True, gop=10)
    data = bytearray(path.read_bytes())
    at = box(data, *TABLE, b"stco")
    blocks, first = struct.unpack(">II", data[at + 4:at + 12])
    assert blocks > 1 and check.read_metadata(path, sample_index=True)
    data[at + 12:at + 16] = struct.pack(">I", first + 1)                                                    # 第二塊畫面指到第一塊裡面
    path.write_bytes(data)
    with pytest.raises(RuntimeError, match="重叠"):
        check.read_metadata(path, sample_index=True)


def anchors(path, windows, cancelled=None):
    with av.open(str(path)) as mux, ThreadPoolExecutor(2) as pool:
        keys = check.read_metadata(path, sample_index=True)["_sample_keys"]
        return check.decode_indexed_anchors(mux, keys, windows, pool, cancelled)


WINDOWS = [(0.0, 0.2), (0.9, 1.1), (1.8, 2.0), (3.7, 3.9)]


@pytest.mark.parametrize("b_frames", [0, 2])
def test_every_checked_stretch_is_really_decoded_from_the_picture_before_it(tmp_path, b_frames):
    path = film(tmp_path / "a.mp4", "25", 100, sound=True, gop=10, b_frames=b_frames)
    found = anchors(path, WINDOWS)
    assert [(row["start_seconds"], row["end_seconds"]) for row in found] == WINDOWS
    for row, (start, _end) in zip(found, WINDOWS):
        assert row["first_video_seconds"] <= start < row["first_video_seconds"] + 0.4 + 0.001 and row["decoded_video_frames"] == 2
        assert row["first_video_seconds"] == pytest.approx(int(start / 0.4 + 1e-9) * 0.4, abs=0.001)


@pytest.mark.parametrize("keep", [0, 60], ids=["wiped", "wrong-inside"])
@pytest.mark.parametrize("b_frames", [0, 2])
def test_a_ruined_picture_in_a_checked_stretch_is_found(tmp_path, b_frames, keep):
    path = film(tmp_path / "a.mp4", "25", 100, sound=True, gop=10, b_frames=b_frames)
    with av.open(str(path)) as mux:
        spots = [(packet.pos, packet.size, float(packet.pts * packet.time_base)) for packet in mux.demux(mux.streams.video[0]) if packet.size and packet.is_keyframe]
    data = bytearray(path.read_bytes())
    for start, size, seconds in spots:
        if 0.7 < seconds < 0.9:
            data[start + keep:start + size] = b"\xff" * (size - keep) if keep else bytes(size)
    path.write_bytes(data)
    assert len(anchors(path, [WINDOWS[0], WINDOWS[3]])) == 2                                               # 沒檢查到的地方不受影響
    with pytest.raises((RuntimeError, ValueError)):
        if anchors(path, [WINDOWS[1]]) is None:                                                              # 快速檢查認不出這格時，改用一般檢查
            check.decode_sample(path, WINDOWS[1], None)


def test_checking_stops_when_asked(tmp_path):
    path = film(tmp_path / "a.mp4", "25", 100, sound=True, gop=10)
    with pytest.raises(InterruptedError):
        anchors(path, WINDOWS, cancelled=lambda: True)
    with pytest.raises(InterruptedError):
        check.decode_sample(path, (0.5, 0.7), lambda: True)


@pytest.mark.parametrize("b_frames", [0, 2])
@pytest.mark.parametrize("window, pictures", [((0, 0.2), None), ((1.0, 1.2), None), ((3.96, 4.2), 1)])
def test_an_ordinary_check_starts_inside_the_stretch(tmp_path, window, pictures, b_frames):
    path = film(tmp_path / "a.mp4", "25", 100, sound=True, gop=10, b_frames=b_frames)
    found = check.decode_sample(path, window, None)
    assert window[0] - 1e-6 <= found["first_video_seconds"] < window[1] and 1 <= found["decoded_video_frames"] <= (pictures or 5)


def test_a_stretch_after_the_end_has_no_picture(tmp_path):
    path = film(tmp_path / "a.mp4", "25", 100)
    with pytest.raises(RuntimeError):
        check.decode_sample(path, (4.5, 4.7), None)
