"""來源素材的波形：畫的是那個檔案、那條音軌、那段時間；檔案換了要重畫；快取壞了要重新算，不能從此畫不出來。"""
import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer
from PySide6.QtWidgets import QApplication

from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
from twobyteasr.studio import source_media_cache as module

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
RATE = 8000


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "studio_data_root", lambda: tmp_path / "data")
    monkeypatch.setattr(type(GLOBAL_MEDIA_SERVICE), "ffmpeg_path", property(lambda _self: Path(FFMPEG)), raising=False)
    made = []

    def make():
        one = module.SourceWaveCache()
        one.answers = {}
        one.ready.connect(lambda key, value: one.answers.__setitem__(key, value))
        made.append(one)
        return one
    yield make
    for one in made:
        one.close()
        one.worker.join(5)


def sound(path, *levels, seconds=1.0):
    """每一段是固定音量的方波；``levels`` 依序是每 ``seconds`` 秒的音量。"""
    samples = np.concatenate([np.tile(np.repeat([level, -level], 4), int(RATE * seconds) // 8) for level in levels])
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(RATE)
        out.writeframes((samples * 32767).astype("<i2").tobytes())
    return path


def wait(cache, key, seconds=20):
    clock = QElapsedTimer()
    clock.start()
    while key not in cache.answers:
        QCoreApplication.processEvents()
        assert clock.elapsed() < seconds * 1000, "波形一直沒有回來"
        assert cache.worker.is_alive(), "負責畫波形的執行緒死掉了，之後全部素材都不會有波形"
    return cache.answers[key]


def loudness(peaks):
    return np.maximum(-peaks[:, 0], peaks[:, 1])


def test_each_part_shows_its_own_loudness(cache, tmp_path):
    path, one = sound(tmp_path / "a.wav", 0.1, 0.8, 0.3), cache()
    key, nothing = one.request(path, 0, 0, 3000)
    assert nothing is None
    whole = wait(one, key)
    assert whole.shape[1] == 2 and 2900 < len(whole) <= 4096 and (whole[:, 0] < 0).all() and (whole[:, 1] > 0).all()
    third = len(whole) // 3
    for part, level in zip((whole[20:third - 20], whole[third + 20:2 * third - 20], whole[2 * third + 20:-20]), (0.1, 0.8, 0.3)):
        assert abs(loudness(part) - level).max() < 0.03
    key, _ = one.request(path, 0, 1200, 1800)
    zoomed = wait(one, key)
    assert abs(loudness(zoomed) - 0.8).max() < 0.03 and 2300 < len(zoomed) <= 4096, "放大後只解碼看得見的那一段，而且更細"
    assert one.request(path, 0, 1200, 1800)[1] is zoomed


def test_each_sound_track_has_its_own_waveform(cache, tmp_path):
    quiet, loud = sound(tmp_path / "q.wav", 0.1), sound(tmp_path / "l.wav", 0.7)
    both, one = tmp_path / "both.mkv", cache()
    subprocess.run([FFMPEG, "-v", "error", "-i", str(quiet), "-i", str(loud), "-map", "0", "-map", "1", "-c", "copy", str(both)], check=True, timeout=30)
    for stream, level in ((0, 0.1), (1, 0.7)):
        key, _ = one.request(both, stream, 0, 1000)
        assert abs(loudness(wait(one, key))[10:-10] - level).max() < 0.03


def test_a_replaced_file_is_drawn_again(cache, tmp_path):
    path, one = sound(tmp_path / "a.wav", 0.2), cache()
    key, _ = one.request(path, 0, 0, 1000)
    wait(one, key)
    sound(path, 0.9)
    os.utime(path, ns=(1, 10 ** 18))
    fresh, old = one.request(path, 0, 0, 1000)
    assert fresh != key and old is None
    assert abs(loudness(wait(one, fresh))[10:-10] - 0.9).max() < 0.03


def test_the_next_start_reuses_what_was_saved(cache, tmp_path, monkeypatch):
    path, first = sound(tmp_path / "a.wav", 0.4), cache()
    key, _ = first.request(path, 0, 0, 1000)
    peaks = wait(first, key)
    second = cache()
    monkeypatch.setattr(second, "_decode", lambda *_args: pytest.fail("已經算過的不必再解碼"))
    assert second.request(path, 0, 0, 1000) == (key, None)
    assert np.array_equal(wait(second, key), peaks)


def test_a_file_that_cannot_be_played_says_so_and_others_still_work(cache, tmp_path):
    broken, one = tmp_path / "broken.wav", cache()
    broken.write_bytes(b"not a sound")
    key, _ = one.request(broken, 0, 0, 1000)
    assert "失败" in wait(one, key)["error"]
    good = sound(tmp_path / "a.wav", 0.5)
    key, _ = one.request(good, 0, 0, 1000)
    assert abs(loudness(wait(one, key))[10:-10] - 0.5).max() < 0.03
    assert one.request(broken, 0, 0, 1000)[1] is None, "失敗的不當成結果記住"


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="已知缺陷：來源波形的快取檔壞掉後不會重新計算；空檔案還會讓畫波形的執行緒死掉")
@pytest.mark.parametrize("damage", [b"", b"\x93NUMPY\x01", None], ids=["empty", "cut in the header", "cut in the middle"])
def test_a_damaged_saved_waveform_is_made_again(cache, tmp_path, damage):
    """程式在寫入途中被關掉，會留下不完整的快取檔。"""
    path, first = sound(tmp_path / "a.wav", 0.6), cache()
    key, _ = first.request(path, 0, 0, 1000)
    wait(first, key)
    saved = first.root / f"{key}.npy"
    saved.write_bytes(saved.read_bytes()[:-400] if damage is None else damage)
    second = cache()
    second.request(path, 0, 0, 1000)
    peaks = wait(second, key)
    assert not isinstance(peaks, dict), peaks
    assert abs(loudness(peaks)[10:-10] - 0.6).max() < 0.03


def test_stopping_drops_waiting_work_and_a_later_request_still_works(cache, tmp_path):
    long, one = sound(tmp_path / "long.wav", *[0.5] * 60), cache()
    keys = [one.request(long, 0, start, start + 5000)[0] for start in range(0, 50_000, 5000)]
    one.reset()
    key, _ = one.request(long, 0, 0, 60_000)
    wait(one, key)
    assert len(set(keys) & one.answers.keys()) <= 1
    last = one.request(long, 0, 100, 900)[0]
    assert abs(loudness(wait(one, last)) - 0.5).max() < 0.03
    one.close()
    one.worker.join(5)
    assert not one.worker.is_alive() and one.request(long, 0, 7, 77)[1] is None
