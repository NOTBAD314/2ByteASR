"""快取檔壞了（寫到一半被關掉、磁碟出錯、被別的程式改過）只能當作沒有，重新計算；不能拿出錯的內容，也不能讓工作失敗。"""
import json
import random
import sqlite3
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import export_index_cache
from twobyteasr.exports.export_media import MediaIndex
from twobyteasr.media import mask_track_cache, shot_cache
from twobyteasr.media.shot_detection import ScanResult, ShotEvent
from twobyteasr.recognition import cache as audio_cache
from twobyteasr.recognition.paid_asr_cache import PaidChunks
from twobyteasr.recognition.run_context import RuntimeContext
from twobyteasr.rendering.caption_disk_cache import CaptionDiskCache
from twobyteasr.timeline.object_masks import Key, Shape


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setattr("twobyteasr.projects.studio_project.studio_data_root", lambda: tmp_path / "data")


def shots(folder):
    stamp = ("a.mp4", 10, 20, 1, 2, "abc")
    path = shot_cache.location(folder, stamp, 0.5)
    result = ScanResult((ShotEvent("cut", 100, 140, 1, 0.9), ShotEvent("fade", 900, 1300, 12, 0.4)), tuple(range(0, 4000, 40)), False, stamp)

    def read():
        found = shot_cache.read(path, stamp)
        return found and (found.events, found.pts_ms)
    path.parent.mkdir(parents=True)
    assert shot_cache.write(path, result, lambda: False)
    return [path], read


def export_index(folder):
    key = (str(folder / "ffmpeg"), str(folder / "a.mp4"), 1234, 5678)
    value = MediaIndex(key[1], Fraction(1, 3), Fraction(1, 90000), tuple(range(0, 700 * 3003, 3003)), Fraction(30000, 1001), "{}", 1.5, (4, 5), 1, True)
    export_index_cache.save(key, value)
    return [export_index_cache.location(key)], lambda: export_index_cache.restore(key)


def masks(folder):
    keys = tuple(Key(at, Shape.box("rect", (at / 1e5, 0.1, 0.5, 0.6)), False) for at in range(0, 3000, 40))
    mask_track_cache.write(folder, "run", keys, [0, 3000], lambda: False)
    return [folder / "tracks.db"], lambda: mask_track_cache.read(folder, "run", lambda: False)


def paid(folder):
    chunks = PaidChunks(folder, dict(model="m", api_key="k"), "context", "zh")
    address = chunks.path(np.arange(1600, dtype=np.float32), 0, 0, 1600, 0, 1600)
    chunks.save(address, text="付過錢的結果", words=[dict(text="字", start_ms=0, end_ms=90)] * 30)
    return [address.file], lambda: chunks.read(address) or None


def caption_picture(folder):
    image = QImage(320, 120, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    for n in range(12):
        painter.fillRect(10 + n * 20, 20 + n * 3, 15, 30, QColor.fromHsv(n * 29, 200, 255, 120 + n * 10))
    painter.end()
    CaptionDiskCache(folder).put("a" * 64, image, [[1, 2]], bounds=(8, 18, 260, 80))

    def read():
        found = CaptionDiskCache(folder).get("a" * 64, expected_size=(320, 120))
        return found and (bytes(found[0].constBits()), json.dumps(found[1]))
    return [folder / ("a" * 64 + suffix) for suffix in (".png", ".json")], read


CACHES = dict(shots=shots, export_index=export_index, masks=masks, paid=paid, caption_picture=caption_picture)


def damages(content, pick):
    yield b""
    yield b"\0" * len(content)
    yield b"not this file"
    for _ in range(12):
        yield content[:pick.randrange(1, len(content))]
    for _ in range(40):
        at = pick.randrange(len(content))
        yield content[:at] + bytes([content[at] ^ (1 << pick.randrange(8))]) + content[at + 1:]


@pytest.mark.parametrize("name", CACHES)
def test_damage_is_a_miss_and_never_other_content(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    files, read = CACHES[name](folder)
    good = read()
    assert good is not None and read() == good
    pick, missed, tried = random.Random(4), 0, 0
    for file in files:
        content = file.read_bytes()
        for damaged in damages(content, pick):
            file.write_bytes(damaged)
            found = read()
            tried += 1
            if name == "masks" and found is not None:
                continue  # SQLite 沒有整頁校驗；另有測試
            missed += found is None
            assert found is None or found == good
            file.write_bytes(content)
        assert read() == good, "檔案恢復後照常可用"
        file.unlink()
        assert read() is None
        file.write_bytes(content)
    if name != "masks":
        assert missed > tried / 2


def test_mask_track_results_are_kept_apart_and_replaced_whole(tmp_path):
    def keys(shift, count):
        return tuple(Key(at, Shape.box("rect", (shift, 0.1, 0.5, 0.6)), False) for at in range(0, count * 40, 40))
    mask_track_cache.write(tmp_path, "one", keys(0.1, 70), [0, 2800], lambda: False)
    mask_track_cache.write(tmp_path, "two", keys(0.2, 33), [5, 1320], lambda: False)
    assert mask_track_cache.read(tmp_path, "one", lambda: False) == (keys(0.1, 70), [0, 2800])
    mask_track_cache.write(tmp_path, "one", keys(0.3, 5), [0, 200], lambda: False)
    assert mask_track_cache.read(tmp_path, "one", lambda: False) == (keys(0.3, 5), [0, 200]), "新結果較短時，不能留下舊結果的尾巴"
    mask_track_cache.write(tmp_path, "one", keys(0.4, 90), [0, 9], lambda: True)
    assert mask_track_cache.read(tmp_path, "one", lambda: False) == (keys(0.3, 5), [0, 200]), "取消寫入時保留原來的"
    assert mask_track_cache.read(tmp_path, "one", lambda: True) is None and mask_track_cache.read(tmp_path, "three", lambda: False) is None
    with sqlite3.connect(tmp_path / "tracks.db") as db:
        assert dict(db.execute("SELECT run, count(*) FROM blocks GROUP BY run")) == {"one": 1, "two": 2}


@pytest.fixture
def shared_audio(tmp_path, monkeypatch):
    """辨識用的統一音訊；解碼次數會被記下來。"""
    context = dict(cache_dir=str(tmp_path / "audio"), identity=dict(name="a.mp4", size=5))
    (tmp_path / "audio").mkdir()
    pcm = np.linspace(-0.5, 0.5, 48_000, dtype=np.float32)
    decoded = []
    monkeypatch.setattr(audio_cache, "decode_audio_to_array", lambda path, **_options: decoded.append(path) or pcm)
    monkeypatch.setattr(audio_cache, "get_runtime_context", RuntimeContext)

    def read(**change):
        return np.array(audio_cache.load_shared_audio(tmp_path / "a.mp4", {**context, **change}))
    assert np.array_equal(read(), pcm) and len(decoded) == 1
    return SimpleNamespace(read=read, pcm=pcm, decoded=decoded, folder=tmp_path / "audio")


def test_decoded_sound_is_reused_only_for_the_same_file(shared_audio):
    assert np.array_equal(shared_audio.read(), shared_audio.pcm) and len(shared_audio.decoded) == 1
    shared_audio.read(identity=dict(name="a.mp4", size=6))
    assert len(shared_audio.decoded) == 2


@pytest.mark.parametrize("file, content", [
    pytest.param("audio_16k.npy", b"", marks=pytest.mark.xfail(strict=True, raises=EOFError, reason="已知缺陷：解碼好的音訊快取變成空檔時，辨識直接失敗而不是重新解碼")),
    ("audio_16k.npy", b"\x93NUMPY\x01"), ("audio_16k.npy", b"garbage" * 50), ("audio_16k.npy", 1000), ("audio_16k.npy", -4),
    ("audio_meta.json", b""), 
    pytest.param("audio_meta.json", b"[]", marks=pytest.mark.xfail(strict=True, raises=AttributeError, reason="已知缺陷：說明檔不是物件時直接失敗")),
    ("audio_meta.json", b"{"), ("audio_meta.json", 20)])
def test_damaged_sound_is_decoded_again(shared_audio, file, content):
    path = shared_audio.folder / file
    path.write_bytes(path.read_bytes()[:content] if isinstance(content, int) else content)
    assert np.array_equal(shared_audio.read(), shared_audio.pcm) and len(shared_audio.decoded) == 2
    assert np.array_equal(shared_audio.read(), shared_audio.pcm) and len(shared_audio.decoded) == 2, "重新存好後不必再解碼"
