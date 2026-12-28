"""匯出時把整片字幕疊成一條圖片流：每一格看到的都要和「把那一刻該出現的字幕逐張疊起來」完全一樣；不重複壓同一張圖；取消會停；片段開頭只往前多讀一點點，但一定讀得到要的那一格。"""
import math
import random
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from twobyteasr.exports.static_caption_clock import Presentation, Window
from twobyteasr.exports.static_caption_timeline import build_caption_timeline, caption_section
from twobyteasr.exports.video_seek_window import SeekPacketReader, video_seek_window
from twobyteasr.system.platform_media import ffmpeg_tool

FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")


def layer(folder, index, start, end, x, y, *, color=None, **extra):
    path = folder / f"圖{index}.png"
    if not path.exists():
        Image.new("RGBA", (6, 4), color or (40 * index % 256, 200, 90, 120 + index * 10)).save(path)
    return dict(path=str(path), start=start, end=end, bounds=(x, y, x + 6, y + 4), **extra)


def wanted(layers, frame, rate, box):
    left, top, right, bottom = box
    picture = Image.new("RGBA", (right - left, bottom - top))
    for item in layers:
        first, last = item.get("first_frame", math.ceil(Fraction(str(item["start"])) * rate)), item.get("last_frame", math.ceil(Fraction(str(item["end"])) * rate))
        if first <= frame < last:
            picture.alpha_composite(Image.open(item["path"]).convert("RGBA"), (item["bounds"][0] - left, item["bounds"][1] - top))
    return np.asarray(picture)


@pytest.mark.parametrize("seed, fps", [(1, "25"), (2, "30000/1001"), (3, "24"), (4, "60"), (5, "29.97")])
def test_every_frame_shows_exactly_the_lines_of_that_moment(tmp_path, seed, fps):
    pick, rate = random.Random(seed), Fraction(fps).limit_denominator(100100)
    layers = []
    for index in range(9):
        start = round(pick.uniform(-.3, 3.2), 3)
        layers.append(layer(tmp_path, index % 6, start, round(start + pick.choice([.01, .2, .9, 2]), 3), pick.randrange(20), pick.randrange(12)))
    layers.append(layer(tmp_path, 3, 0, 0, 2, 2, first_frame=5, last_frame=9))
    made = build_caption_timeline(layers, tmp_path, fps=fps, duration="3.3")
    count = math.ceil(Fraction("3.3") * rate)
    left, top, right, bottom = made["bounds"]
    assert (left, top) == (min(item["bounds"][0] for item in layers), min(item["bounds"][1] for item in layers)) and right == max(item["bounds"][2] for item in layers) and bottom == max(item["bounds"][3] for item in layers)
    assert made["entries"][0][0] == 0 and made["entries"][-1][1] == count and all(a[1] == b[0] and a[0] < a[1] for a, b in zip(made["entries"], made["entries"][1:]))
    pictures = {name: np.asarray(Image.open(tmp_path / name).convert("RGBA")) for _first, _last, name in made["entries"]}
    for first, last, name in made["entries"]:
        for frame in range(first, last):
            assert np.array_equal(pictures[name], wanted(layers, frame, rate, made["bounds"])), frame
    shown = {frame for first, last, _path in made["spans"] for frame in range(first, last)}
    assert shown == {frame for frame in range(count) if wanted(layers, frame, rate, made["bounds"]).any()}
    lines = made["path"].read_text("utf8").splitlines()
    lengths = [float(line.split()[1]) for line in lines if line.startswith("duration")]
    assert lengths == pytest.approx([float(Fraction(last - first) / rate) for first, last, _name in made["entries"]], abs=1e-9)
    assert [line[6:-1] for line in lines if line.startswith("file ")] == [name for _first, _last, name in made["entries"]] + [made["entries"][-1][2]]


def test_the_same_picture_is_made_once_and_a_finished_one_is_used_as_it_is(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    ready = layer(folder, 1, .4, .8, 0, 0)
    made = build_caption_timeline([ready, dict(ready, start=1.2, end=1.6)], folder, fps=25, duration=2)
    assert made["scenes"] == 2 and made["intervals"] == 5 and [name for _first, _last, name in made["entries"]][1] == "圖1.png"
    empty = build_caption_timeline([], folder, fps=25, duration=1)
    assert empty["spans"] == [] and empty["bounds"] == (0, 0, 1, 1) and empty["entries"][0][:2] == (0, 25)
    for nothing in (0, -1):
        with pytest.raises(ValueError):
            build_caption_timeline([], folder, fps=25, duration=nothing)


def test_cancelling_stops_and_progress_reaches_the_end(tmp_path):
    layers, seen, asked = [layer(tmp_path, index % 6, index * .1, index * .1 + .05, index, 0) for index in range(20)], [], []
    build_caption_timeline(layers, tmp_path, fps=50, duration=3, progress=lambda done, total: seen.append((done, total)))
    assert seen[-1][0] == seen[-1][1] and all(done <= total for done, total in seen)

    def cancelled():
        asked.append(1)
        return len(asked) > 3
    (tmp_path / "二").mkdir()
    with pytest.raises(InterruptedError):
        build_caption_timeline(layers, tmp_path / "二", fps=50, duration=3, cancelled=cancelled)
    assert len(list((tmp_path / "二").glob("*.png"))) <= 3 and not (tmp_path / "二" / "captions.ffconcat").exists()


@pytest.mark.parametrize("first, count", [(0, 75), (0, 10), (12, 20), (40, 35), (9, 1)])
def test_one_part_of_the_film_gets_exactly_its_own_part(tmp_path, first, count):
    rate = Fraction(25)
    layers = [layer(tmp_path, 1, .3, 1, 0, 0), layer(tmp_path, 2, .8, 2.2, 4, 3)]
    whole = build_caption_timeline(layers, tmp_path, fps=25, duration=3)
    part = caption_section(whole, first, count, rate)
    lines = part["path"].read_text("utf8").splitlines()
    names, lengths = [line[6:-1] for line in lines if line.startswith("file ")], [round(float(line.split()[1]) * 25) for line in lines if line.startswith("duration")]
    shown = [name for name, frames in zip(names, lengths) for _ in range(frames)]
    assert shown == [next(name for left, right, name in whole["entries"] if left <= frame < right) for frame in range(first, first + count)] and names[-1] == shown[-1]
    assert part["end"] == count / 25
    for outside in ((first, 0), (70, 6)):
        with pytest.raises(ValueError):
            caption_section(whole, *outside, rate)


# --- 時鐘 -------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(4))
def test_the_picture_nearest_to_a_moment_is_found(seed):
    pick = random.Random(seed)
    ticks = np.cumsum([0] + [pick.choice([500, 512, 1000]) for _ in range(60)])
    clock = Presentation(12800, ticks, Fraction(pick.choice([0, 512]), 12800), Fraction(0))
    for _ in range(300):
        at = Fraction(pick.randrange(-2000, int(ticks[-1]) + 3000), 12800) + Fraction(pick.randrange(3), 25600)
        found = clock.nearest(at)
        best = min(abs(clock.stamp(index) - at) for index in range(len(ticks)))
        assert abs(clock.stamp(found) - at) == best
    middle = (clock.stamp(0) + clock.stamp(1)) / 2
    assert clock.nearest(middle) == 1                                                                            # 正中間取後一張


def test_a_part_that_starts_before_the_picture_or_ends_after_it_holds_the_nearest_one():
    clock = Presentation(1000, np.array([0, 40, 80, 120]), Fraction(0), Fraction(0))
    window = Window(10, 20, "x", (0, 0, 0, 0, Fraction(25), 0, 0, clock), 1, Fraction(0), lead=2)
    assert [window.stamp(index) for index in range(10, 17)] == [Fraction(value, 1000) for value in (40, 40, 40, 80, 120, 120, 120)]
    plain = Window(10, 20, "x", (0, 0, 0, 0, Fraction(25)), 5, Fraction(0))
    assert plain.stamp(10) == Fraction(5, 25) and plain.stamp(13) == Fraction(8, 25)


# --- 從哪裡開始讀 -----------------------------------------------------------

@pytest.fixture(scope="module")
def film(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("沒有 ffmpeg")
    path = tmp_path_factory.mktemp("film") / "片.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=64x48:r=25:d=30", "-c:v", "libx264", "-g", "250", "-bf", "2", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def ask(path, source, **context):
    return video_seek_window(FFMPEG, SimpleNamespace(export_context=dict(context)), str(path), source)


def shown(path, seek, source):
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{seek:.9f}", "-i", str(path), "-vf", f"trim=start={source - seek:.9f},setpts=PTS-STARTPTS", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], check=True, stdout=subprocess.PIPE).stdout
    return raw


@pytest.mark.parametrize("source", [10.04, 12., 19.98, 25.4, 29.])
def test_reading_starts_close_by_and_still_gets_the_same_picture(film, source):
    seek = ask(film, source)
    assert seek == pytest.approx(source - 1) and shown(film, seek, source) == shown(film, 0, source) and len(shown(film, 0, source)) == 64 * 48 * 3
    with SeekPacketReader() as reader:
        job = SimpleNamespace(export_context={})
        assert video_seek_window("沒有這個程式", job, str(film), source, reader=reader) == pytest.approx(source - 1)
        assert video_seek_window("沒有這個程式", job, str(film), source) == pytest.approx(source - 1)               # 問過就記得


def test_when_unsure_it_reads_from_further_back(film, tmp_path):
    assert ask(film, 8.) == 0 and ask(film, 10.) == 0 and ask(film, 20., video_preroll="legacy") == 10. and ask(film, 45.) == 35.
    assert ask(tmp_path / "x.flv", 50.) == 0 and ask(tmp_path / "x.mkv", 50.) == 40.
    broken = tmp_path / "壞.mp4"
    broken.write_bytes(b"not a film" * 100)
    assert ask(broken, 50.) == 40.
    with SeekPacketReader() as reader:
        assert reader.evidence(str(broken), 49., 50.) is None and reader.evidence(str(broken), 49., 50.) is None and reader.evidence("//server/x.mp4", 1., 2.) is None
        assert reader.evidence(str(film), 19., 20.) is not None                                                    # 壞的那支不影響下一支
