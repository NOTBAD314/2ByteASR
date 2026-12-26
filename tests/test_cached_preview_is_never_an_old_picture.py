"""預覽快取：只要畫面會不一樣，就不能拿舊的那塊來播；畫面沒變的地方不必重算。

用正式的繪圖程式當裁判：每種修改都真的畫出前後兩張圖，有任何一點不同，快取編號就必須不同。
"""
import copy
import json
import math
import os
import random
import threading
from fractions import Fraction

import av
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QColor, QGuiApplication, QImage

from twobyteasr.exports.render_cache_worker import available, write_chunk
from twobyteasr.exports.render_chunks import chunks, pictures
from twobyteasr.playback import render_cache_verify

WIDE, HIGH = 64, 36


@pytest.fixture(scope="module", autouse=True)
def app():
    return QGuiApplication.instance() or QGuiApplication([])


def movie(path, colour, frames=30):
    """每一格顏色都不一樣，畫錯一格就看得出來。"""
    with av.open(str(path), "w") as out:
        stream = out.add_stream("ffv1", rate=30)
        stream.width, stream.height, stream.pix_fmt = WIDE, HIGH, "bgra"
        for number in range(frames):
            data = np.zeros((HIGH, WIDE, 4), np.uint8)
            data[:, :WIDE // 2], data[:, WIDE // 2:] = [*colour, 255], [number * 8, 255 - number * 8, 90, 255]
            out.mux(stream.encode(av.VideoFrame.from_ndarray(data, format="bgra")))
        out.mux(stream.encode())
    return str(path)


def clip(key, asset, start, end, **more):
    return dict(id=key, asset_id=asset, timeline_in_ms=start, timeline_out_ms=end, source_in_ms=0, source_out_ms=end - start, playback_rate=1,
                transform={}, effects={}, **more)


@pytest.fixture
def graph(tmp_path):
    """底下兩段滿版，上面一段縮小的畫中畫只蓋住 200–400 毫秒。"""
    for name, colour in (("a", (20, 90, 200)), ("b", (200, 40, 30))):
        movie(tmp_path / f"{name}.mkv", colour)
    picture = QImage(WIDE, HIGH, QImage.Format.Format_ARGB32)
    picture.fill(QColor("#ffcc00"))
    assert picture.save(str(tmp_path / "back.png"))
    over = clip("over", "b", 200, 400)
    over["transform"] = {"scale_x": .5, "scale_y": .5, "position_x": .5, "position_y": .5}
    return dict(width=WIDE, height=HIGH, fps="30", media_pool=[
        dict(asset_id=key, canonical_source=str(tmp_path / f"{key}.mkv"), video_metadata=dict(width=WIDE, height=HIGH, fps=30)) for key in "ab"],
        video_tracks=[dict(id="V1", z_index=0, clips=[clip("one", "a", 0, 200), clip("two", "a", 200, 600)]), dict(id="V2", z_index=1, clips=[over])])


def blocks(graph, renderer="test"):
    return {(block.first, block.first + block.frames): block for block in chunks(graph, 0, 600, renderer)}


def shots(block):
    return [np.frombuffer(image.constBits(), np.uint8).copy() for image in pictures(block.program, lambda: False)]


def clips(graph, track=0):
    return graph["video_tracks"][track]["clips"]


CHANGES = {
    "smaller": lambda g: clips(g)[0]["transform"].update(scale_x=.5, scale_y=.5),
    "moved": lambda g: clips(g, 1)[0]["transform"].update(position_x=.3),
    "see-through": lambda g: clips(g, 1)[0]["transform"].update(opacity=.4),
    "turned": lambda g: clips(g, 1)[0]["transform"].update(rotation=30),
    "other part of the source": lambda g: clips(g)[1].update(source_in_ms=100, source_out_ms=500),
    "other source": lambda g: clips(g)[1].update(asset_id="b"),
    "faster": lambda g: clips(g)[1].update(source_out_ms=800, playback_rate=2),
    "upper track hidden": lambda g: g["video_tracks"][1].update(enabled=False),
    "upper track below": lambda g: g["video_tracks"][1].update(z_index=-1),
    "clip switched off": lambda g: clips(g, 1)[0].update(enabled=False),
    "clip removed": lambda g: clips(g, 1).clear(),
    "clip longer": lambda g: clips(g, 1)[0].update(timeline_out_ms=500, source_out_ms=300),
    "clip later": lambda g: clips(g, 1)[0].update(timeline_in_ms=300, timeline_out_ms=500),
    "background colour": lambda g: (clips(g)[0]["transform"].update(scale_x=.5, scale_y=.5), g.update(canvas_background=dict(mode="color", colors=["#00ff00"], blur=60, dim=0, image=""))),
}


def pixels(graph):
    """整條時間軸每一格的畫面。"""
    result = {}
    for block in blocks(graph).values():
        for number, picture in enumerate(shots(block)):
            result[block.first + number] = picture
    return result


@pytest.mark.parametrize("name", CHANGES)
def test_every_visible_change_gets_a_new_cache_key(graph, name):
    before, old = blocks(graph), pixels(graph)
    changed = copy.deepcopy(graph)
    CHANGES[name](changed)
    after, new = blocks(changed), pixels(changed)
    keys = lambda parts: {frame: block.key for (first, last), block in parts.items() for frame in range(first, last)}
    old_keys, new_keys = keys(before), keys(after)
    different = {frame for frame in range(18) if (frame in old) != (frame in new) or frame in old and not np.array_equal(old[frame], new[frame])}
    assert different, "這個修改必須真的看得見，測試才有意義"
    assert all(old_keys.get(frame) != new_keys.get(frame) for frame in different)
    assert "" not in old_keys.values()


def test_the_untouched_part_keeps_its_cache(graph):
    before = blocks(graph)
    changed = copy.deepcopy(graph)
    clips(changed, 1)[0]["transform"].update(opacity=.4)
    after = blocks(changed)
    assert list(before) == list(after) == [(0, 6), (6, 12), (12, 18)]
    assert [before[part].key == after[part].key for part in before] == [True, False, True]


def test_equal_keys_mean_equal_pictures(graph):
    """隨機改來改去：任何兩次得到相同編號的區塊，畫面一定一模一樣。"""
    pick, seen = random.Random(5), {}
    for _ in range(40):
        version = copy.deepcopy(graph)
        for name in pick.sample(list(CHANGES), pick.randint(0, 2)):
            if name != "clip removed":
                try:
                    CHANGES[name](version)
                except IndexError:
                    pass
        for block in blocks(version).values():
            if block.key:
                drawn = shots(block)
                known = seen.setdefault(block.key, drawn)
                assert len(known) == len(drawn) and all(map(np.array_equal, known, drawn))
    assert len(seen) > 20


def test_replacing_a_file_under_the_same_name_makes_its_cache_useless(graph, tmp_path):
    graph["canvas_background"] = dict(mode="image", image=str(tmp_path / "back.png"), blur=60, dim=0, colors=["#000000"])
    before = {part: block.key for part, block in blocks(graph).items()}
    assert all(before.values())
    picture = QImage(WIDE, HIGH, QImage.Format.Format_ARGB32)
    picture.fill(QColor("#0000ff"))
    picture.save(str(tmp_path / "back.png"))
    os.utime(tmp_path / "back.png", ns=(1, 1))
    second = {part: block.key for part, block in blocks(graph).items()}
    assert not set(before.values()) & set(second.values())
    movie(tmp_path / "b.mkv", (1, 2, 3))
    os.utime(tmp_path / "b.mkv", ns=(2, 2))
    third = {part: block.key for part, block in blocks(graph).items()}
    assert [second[part] == third[part] for part in second] == [True, False, True], "只有用到這個檔案的那一段要重算"


@pytest.mark.parametrize("missing", ["b.mkv", "back.png"])
def test_nothing_is_cached_while_a_file_is_missing(graph, tmp_path, missing):
    graph["canvas_background"] = dict(mode="image", image=str(tmp_path / "back.png"), blur=60, dim=0, colors=["#000000"])
    os.unlink(tmp_path / missing)
    keys = [block.key for block in blocks(graph).values()]
    assert [bool(key) for key in keys] == ([True, False, True] if missing == "b.mkv" else [False] * 3)


def test_a_new_program_version_does_not_reuse_old_pictures(graph):
    old, new = blocks(graph), blocks(graph, "next version")
    assert not {b.key for b in old.values()} & {b.key for b in new.values()}


@pytest.mark.parametrize("fps", ["24", "30", "60", "30000/1001", "60000/1001"])
def test_blocks_cover_every_frame_once(graph, fps):
    graph["fps"] = fps
    clips(graph)[1].update(timeline_out_ms=9000, source_out_ms=8800)
    rate = Fraction(fps)
    for start, end in ((0, 9000), (733, 6101), (0, 1), (5000, 5000)):
        found = list(chunks(graph, start, end, "test"))
        frames = [frame for block in found for frame in range(block.first, block.first + block.frames)]
        assert frames == list(range(math.ceil(start * rate / 1000), math.ceil(end * rate / 1000)))
        assert all(1 <= block.frames <= 60 and block.first // 60 == (block.first + block.frames - 1) // 60 for block in found)


def test_a_rejected_picture_is_drawn_again_but_only_that_one(graph, tmp_path):
    root = tmp_path / "cache"
    first, second, _ = blocks(graph).values()
    paths = [write_chunk(root, block, "test", lambda: False) for block in (first, second)]
    assert [available(root, block.key, block.frames) for block in (first, second)] == paths
    render_cache_verify.reject_receipt(paths[0], second.key)
    assert available(root, first.key, first.frames) == paths[0], "檔案和編號對不上：不是這一塊的問題"
    render_cache_verify.reject_receipt(paths[0], first.key)
    assert not available(root, first.key, first.frames) and available(root, second.key, second.frames) == paths[1]
    assert json.loads(paths[0].with_suffix(".json").read_text("utf-8"))["quality_ok"] is False and not list(root.rglob("*.partial"))
    render_cache_verify.reject_receipt(tmp_path / "gone.mkv", "x")


class Worker:
    pass


def verdicts(path, block, image, moment, *, worker=None, stop=None, **state):
    told, token = [], stop or threading.Event()
    values = dict(verify_block=(path, block.key, block.first, block.frames, 30., token, lambda *a: told.append(a[1:])), base=True, size=(WIDE, HIGH))
    render_cache_verify.verify(worker or Worker(), {**values, **state}, moment, image)
    for thread in threading.enumerate():
        if thread.name == "verify-preview-block":
            thread.join(20)
    return told


def test_a_wrong_or_broken_cached_picture_is_noticed_while_playing(graph, tmp_path):
    _, block, _ = blocks(graph).values()
    path = write_chunk(tmp_path / "cache", block, "test", lambda: False)
    images = pictures(block.program, lambda: False)
    right = QImage(next(images))
    images.close()
    wrong = QImage(right)
    wrong.fill(QColor("white"))
    (key, mean, psnr, peak), = verdicts(path, block, right, 200)
    assert key == block.key and render_cache_verify.acceptable("exact", None, mean, psnr, peak)
    (_, mean, psnr, peak), = verdicts(path, block, wrong, 200)
    assert not render_cache_verify.acceptable("exact", None, mean, psnr, peak)
    for moment in (167, 233, 1200):
        assert verdicts(path, block, wrong, moment) == [], "不在這一塊、或不是抽查的那一格"
    stopped = threading.Event()
    stopped.set()
    assert verdicts(path, block, wrong, 200, stop=stopped) == [] == verdicts(path, block, wrong, 200, base=False) == verdicts(path, block, wrong, 200, size=(1, 1))
    path.write_bytes(b"broken")
    assert verdicts(path, block, right, 200) == [(block.key, 255., 0., 255.)]


def test_the_same_moment_is_checked_once_and_checking_can_go_on(graph, tmp_path):
    parts = list(blocks(graph).values())
    paths = [write_chunk(tmp_path / "cache", block, "test", lambda: False) for block in parts[:2]]
    worker, stop, image = Worker(), threading.Event(), QImage(WIDE, HIGH, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    assert len(verdicts(paths[0], parts[0], image, 0, worker=worker, stop=stop)) == 1
    assert verdicts(paths[0], parts[0], image, 0, worker=worker, stop=stop) == []
    assert len(verdicts(paths[1], parts[1], image, 200, worker=worker, stop=stop)) == 1


@pytest.mark.parametrize("profile, encoder, mean, psnr, peak, good", [
    ("exact", None, 1, 45, 255, True), ("exact", None, 1.01, 60, 0, False), ("exact", None, .5, 44.9, 0, False),
    ("small", "hevc_nvenc", 4, 0, 48, True), ("small", "hevc_nvenc", 4.1, 99, 1, False), ("small", "hevc_nvenc", 1, 99, 49, False),
    ("small", "libx264", 5, 0, 64, True), ("small", "libx264", 5.1, 99, 1, False), ("small", "libx264", 1, 99, 65, False),
])
def test_how_different_a_cached_picture_may_be(profile, encoder, mean, psnr, peak, good):
    assert render_cache_verify.acceptable(profile, encoder, mean, psnr, peak) is good
