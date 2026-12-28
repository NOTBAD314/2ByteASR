"""匯出完成前的成片檢查：好的影片一定放行、寫出的資訊正確；少一段、多一段、壞一塊、少了聲音的影片不能當成完成。"""
import json
import shutil
import subprocess
from fractions import Fraction

import av
import pytest

from twobyteasr.exports.export_validation import output_validation_options, publish_output, validate_output, validation_windows
from twobyteasr.system.platform_media import ffmpeg_tool


FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")
if not FFMPEG:
    pytest.skip("這台電腦沒有 ffmpeg", allow_module_level=True)


def version():
    first = subprocess.run([FFMPEG, "-version"], capture_output=True, text=True, timeout=30).stdout.split()[2]
    return int("".join(character if character.isdigit() else " " for character in first).split()[0])


MADE = {}


def film(path, *, seconds=8, fps="30", video=("-c:v", "libx264", "-preset", "ultrafast", "-g", "30"), audio=("-c:a", "aac"), tracks=1, extra=()):
    wanted = path.suffix, seconds, fps, video, audio, tracks, extra
    if wanted in MADE:                                     # 同樣的影片只編碼一次
        path.write_bytes(MADE[wanted])
        return path
    command = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=160x90:r={fps}:d={seconds}"]
    for number in range(tracks):
        command += ["-f", "lavfi", "-i", f"sine=duration={seconds}:sample_rate=48000:frequency={300 + number * 200}"]
    for number in range(tracks + 1):
        command += ["-map", str(number)]
    subprocess.run([*command, *video, "-threads", "2", *(audio if tracks else ()), *extra, str(path)], check=True, capture_output=True, timeout=60)
    MADE[wanted] = path.read_bytes()
    return path


def check(path, **options):
    return validate_output(FFMPEG, path, **options)


FAST = ("-c:v", "libx264", "-preset", "ultrafast")
FILMS = {
    "plain.mp4": {}, "reordered.mp4": dict(video=("-c:v", "libx264", "-g", "48", "-bf", "3")), "every picture.mov": dict(video=(*FAST, "-g", "1")),
    "one start.mp4": dict(video=(*FAST, "-g", "9999", "-keyint_min", "9999")), "quiet.mp4": dict(tracks=0), "two sounds.mp4": dict(tracks=2),
    "ntsc.mp4": dict(fps="30000/1001"), "slow.mp4": dict(fps="5"), "fast.mp4": dict(fps="120", seconds=2), "short.mp4": dict(seconds=0.2), "box.mkv": {},
    "web.webm": dict(video=("-c:v", "libvpx", "-deadline", "realtime", "-g", "30"), audio=("-c:a", "libopus")), "raw sound.mov": dict(audio=("-c:a", "pcm_s16le")),
    "index first.mp4": dict(extra=("-movflags", "+faststart")), "pieces.mp4": dict(extra=("-movflags", "+frag_keyframe+empty_moov"))}


@pytest.mark.parametrize("name", FILMS)
@pytest.mark.parametrize("mode", ["quick", "full"])
@pytest.mark.parametrize("again", [False, True])
def test_a_good_film_is_let_through_with_the_right_facts(tmp_path, name, mode, again):
    wanted = FILMS[name]
    path = film(tmp_path / name, **wanted)
    seconds, fps, tracks = wanted.get("seconds", 8), Fraction(wanted.get("fps", "30")), wanted.get("tracks", 1)
    cuts = [seconds * part for part in (0.1, 0.33, 0.34, 0.77, 0.999)]
    found = check(path, duration=seconds, fps=float(fps), mode=mode, expected_audio=bool(tracks), cut_points=cuts, reuse_decoders=again)
    kinds = [stream["codec_type"] for stream in found["streams"]]
    assert kinds.count("video") == 1 and kinds.count("audio") == tracks
    picture = found["streams"][kinds.index("video")]
    assert (picture["width"], picture["height"]) == (160, 90) and Fraction(picture["avg_frame_rate"]) == pytest.approx(fps, rel=3e-3)
    assert int(found["format"]["size"]) == path.stat().st_size and float(found["format"]["duration"]) == pytest.approx(seconds, abs=0.1)
    seen = found["validation"]
    assert seen["mode"] == mode and seen["full_decode"] is (mode == "full")
    windows = seen["windows"]
    if mode == "full":
        assert [row["decoded_video_frames"] for row in windows] == [round(seconds * fps)]
    assert all(row["decoded_video_frames"] > 0 for row in windows)
    for point in (0, seconds / 4, seconds / 2, seconds * 3 / 4, *cuts):                 # 開頭、中段、每個剪接點都看過
        assert any(row["start_seconds"] <= point + 0.05 and point <= row["end_seconds"] + 0.05 for row in windows), point
    assert windows[-1]["end_seconds"] == pytest.approx(seconds, abs=0.05)


@pytest.mark.parametrize("wrong", [dict(duration=7.5), dict(duration=8.5), dict(duration=16), dict(duration=8, fps=29), dict(duration=8, fps=60), dict(expected_audio=False)])
@pytest.mark.parametrize("name", ["plain.mp4", "box.mkv"])
def test_a_film_that_is_not_what_was_asked_for_is_stopped(tmp_path, name, wrong):
    path = film(tmp_path / name)
    if name == "box.mkv" and "fps" in wrong:
        pytest.skip("MKV 沒有記錄總格數，只能比長度")
    with pytest.raises(RuntimeError):
        check(path, **wrong)
    assert path.exists() and [item.name for item in tmp_path.iterdir()] == [name]             # 檢查用的紀錄檔都收走


@pytest.mark.parametrize("name", ["plain.mp4", "box.mkv"])
def test_a_missing_picture_or_sound_is_stopped(tmp_path, name):
    quiet, only_sound = film(tmp_path / name, tracks=0), tmp_path / ("sound " + name)
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=duration=8", str(only_sound)], check=True, timeout=30)
    with pytest.raises(RuntimeError):
        check(quiet, duration=8, fps=30, expected_audio=True)
    with pytest.raises(RuntimeError):
        check(only_sound, duration=8, expected_audio=True)
    assert check(quiet, duration=8, fps=30, expected_audio=None)["streams"]


# ---------------------------------------------------------------- 中間壞掉一塊

def old_ffmpeg_checks_nothing(name):
    if version() < 7 and not name.endswith((".mp4", ".mov")):
        pytest.skip("ffmpeg 6 遇到壞資料會停下來，卻仍回報成功；產品附的是 9")


def damage(path, kind, start, end, *, from_key=False):
    """這段時間裡的畫面（或聲音）全部變成亂碼，檔案大小與索引都不變。"""
    with av.open(str(path)) as mux:
        rows = [(float(item.pts * item.time_base), bytes(item), item.is_keyframe, item.pos or 0) for item in mux.demux(getattr(mux.streams, kind)[0]) if item.size]
    if from_key:                                           # 連同這一段畫面賴以還原的那張完整畫面
        start = max(at for at, _, key, _ in rows if key and at <= start + 1e-6)
    data, count = bytearray(path.read_bytes()), 0
    for at, content, _, near in rows:
        if start - 1e-6 <= at < end:
            position = data.index(content, near)                      # 內容一樣的聲音很多，從它自己的位置找起
            data[position:position + len(content)] = b"\xff" * len(content)
            count += 1
    assert count
    path.write_bytes(data)


@pytest.mark.parametrize("name", ["plain.mp4", "reordered.mp4", "one start.mp4", "every picture.mov", "box.mkv"])
@pytest.mark.parametrize("kind", ["video", "audio"])
@pytest.mark.parametrize("where", [0.0, 2.0, 4.0, 6.0, 7.75])
def test_damage_where_the_quick_check_looks_is_found(tmp_path, name, kind, where):
    old_ffmpeg_checks_nothing(name)
    path = film(tmp_path / name, **FILMS[name])
    damage(path, kind, where - (0.05 if kind == "audio" else 0), where + 0.3, from_key=kind == "video")
    for again in (False, True):
        with pytest.raises(RuntimeError):
            check(path, duration=8, fps=30, expected_audio=True, reuse_decoders=again)


@pytest.mark.parametrize("name", ["plain.mp4", "box.mkv"])
def test_damage_at_a_cut_is_found_because_the_cut_is_looked_at(tmp_path, name):
    old_ffmpeg_checks_nothing(name)
    path = film(tmp_path / name)
    damage(path, "video", 3.0, 3.3)
    with pytest.raises(RuntimeError):
        check(path, duration=8, fps=30, cut_points=[3.0])


@pytest.mark.parametrize("name", ["plain.mp4", "reordered.mp4", "box.mkv"])
@pytest.mark.parametrize("kind", ["video", "audio"])
@pytest.mark.parametrize("where", [1.0, 3.3, 5.1])
def test_the_full_check_finds_damage_anywhere(tmp_path, name, kind, where):
    old_ffmpeg_checks_nothing("full")
    path = film(tmp_path / name, **FILMS[name])
    damage(path, kind, where, where + 0.1)
    with pytest.raises(RuntimeError):
        check(path, duration=8, fps=30, mode="full", expected_audio=True)


@pytest.mark.parametrize("name", ["plain.mp4", pytest.param("box.mkv", marks=pytest.mark.xfail(strict=True, reason=(
    "已知缺陷：完整檢查數出了實際格數，卻沒有和應有的格數比；MKV 中間少了一整秒畫面仍算完成")))])
def test_a_film_with_a_second_of_pictures_missing_is_not_complete(tmp_path, name):
    path = film(tmp_path / name, video=(*FAST, "-g", "30", "-vf", "select=not(between(t\\,3\\,3.99))", "-fps_mode", "passthrough"))
    with pytest.raises(RuntimeError):
        check(path, duration=8, fps=30, mode="full", expected_audio=True)


@pytest.mark.parametrize("name", ["plain.mp4", "index first.mp4", "box.mkv", "pieces.mp4"])
@pytest.mark.parametrize("keep", [0, 100, 0.3, 0.9, -1])
def test_a_file_that_was_cut_off_is_stopped(tmp_path, name, keep):
    path = film(tmp_path / name, **FILMS[name])
    data = path.read_bytes()
    path.write_bytes(data[:int(len(data) * keep) if 0 < abs(keep) < 1 else keep])
    if keep == -1 and name != "index first.mp4":
        return                                                                    # 最後一個位元組只屬於尾端索引，畫面和聲音都完整
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        check(path, duration=8, fps=30, expected_audio=True)


def test_cancelling_the_check_leaves_nothing(tmp_path):
    for name in ("plain.mp4", "box.mkv"):
        path, asked = film(tmp_path / name), []
        for limit in (0, 1, 3, 8):
            asked.clear()
            with pytest.raises(InterruptedError):
                check(path, duration=8, fps=30, cancelled=lambda: asked.append(1) or len(asked) > limit, preview_path=str(tmp_path / "poster.jpg"))
    assert {item.name for item in tmp_path.iterdir()} <= {"plain.mp4", "box.mkv", "poster.jpg"}
    with pytest.raises(ValueError):
        check(path, mode="careful")


def test_the_cover_is_the_first_picture_that_is_not_black(tmp_path):
    path = tmp_path / "fade.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=1", "-f", "lavfi", "-i", "color=red:s=160x90:r=30:d=2", "-filter_complex",
                    "[0][1]concat=n=2", "-c:v", "libx264", str(path)], check=True, timeout=30)
    check(path, duration=3, fps=30, preview_path=str(tmp_path / "poster.jpg"))
    with av.open(str(tmp_path / "poster.jpg")) as image:
        red, green, blue = next(image.decode(video=0)).to_ndarray(format="rgb24")[45, 80]
    assert red > 200 and green < 60 and blue < 60


# ---------------------------------------------------------------- 看哪裡、要求什麼

@pytest.mark.parametrize("duration", [0.05, 0.2, 0.3, 1, 7.31, 3600])
@pytest.mark.parametrize("cuts", [(), (0.1,), (0.5, 0.6, 0.7), tuple(range(1, 3000, 7)), (-5, 0, 10 ** 6)])
def test_the_places_looked_at_are_few_ordered_and_inside_the_film(duration, cuts):
    windows = validation_windows(duration, 30, cuts)
    assert 1 <= len(windows) <= 24 and windows[0][0] == 0 and windows[-1][1] == pytest.approx(duration)
    assert all(0 <= start < end <= duration + 1e-9 for start, end in windows)
    assert all(left[1] < right[0] for left, right in zip(windows, windows[1:]))
    assert sum(end - start for start, end in windows) <= min(duration, 24 * 0.5) + 1e-6
    inside = sorted({cut for cut in cuts if 0 < cut < duration})
    for cut in ([inside[0], inside[-1]] if inside else []):
        assert any(start <= max(0, cut - 1 / 30) + 1e-9 and min(duration, cut + 1 / 30) <= end + 1e-9 for start, end in windows)


class Job:
    def __init__(self, *, codec="aac", graph=None, direct=None, start=0, **context):
        self.settings = type("Settings", (), {"audio_codec": codec})()
        self.direct_video_graph, self.video_graph, self.export_context, self.start_seconds = direct, graph, context, start


def clip(start, end, **more):
    return dict(dict(timeline_in_ms=start, timeline_out_ms=end), **more)


def test_the_check_asks_for_what_this_export_should_contain():
    graph = {"audio_mix": [1], "video_tracks": [{"clips": [clip(0, 1500), clip(1500, 4000, enabled=False)]}, {"enabled": False, "clips": [clip(2222, 3333)]}, {"clips": [clip(5000, 6000)]}]}
    options = output_validation_options(Job(graph=graph, start=1))
    assert options["expected_audio"] is True and sorted(options["cut_points"]) == [-1, 0.5, 4, 5] and options["mode"] == "quick"
    assert output_validation_options(Job(graph=graph, codec="none"))["expected_audio"] is False
    assert output_validation_options(Job(graph=dict(graph, audio_mix=[]), expected_output_audio=True))["expected_audio"] is False
    assert output_validation_options(Job(expected_output_audio=True))["expected_audio"] is True
    assert output_validation_options(Job())["expected_audio"] is None and output_validation_options(Job())["cut_points"] == []
    assert output_validation_options(Job(graph=graph, direct={"video_tracks": []}, validation_mode="full")) == dict(mode="full", expected_audio=None, cut_points=[])


def test_the_receipt_describes_the_file_that_was_delivered(tmp_path):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    staged, output = film(tmp_path / "staged.mp4"), tmp_path / "成片.mp4"
    job = RenderJob(str(staged), "", str(output), RenderSettings(), 8.0)
    job.overwrite_existing = False
    job.export_context["media_progress"] = {"frame": "240", "fps": "90", "speed": "3x", "out_time_us": "8000000", "out_time_ms": "8000000", "bitrate": "x"}
    publish_output(staged, output, job, check(staged, duration=8, fps=30))
    receipt = json.loads(json.dumps(job.completion_metadata, default=str))
    assert receipt["output_path"] == str(output) == receipt["format"]["filename"] and output.stat().st_size == int(receipt["format"]["size"])
    assert receipt["encoding_statistics"] == {"frame": "240", "fps": "90", "speed": "3x", "out_time_us": "8000000", "out_time_ms": "8000000"}
