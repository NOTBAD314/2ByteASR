"""來源波形的快取：不管壞成什麼樣、能不能刪、能不能存，都要重新算出波形；一個檔案出錯，不能連累後面的。"""
import io
import os
import subprocess

import numpy as np
import pytest

from twobyteasr.studio import source_media_cache as module

from .test_studio_peak_source import FFMPEG, app, cache, loudness, sound, wait  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")


def npy(array):
    out = io.BytesIO()
    np.lib.format.write_array(out, array)
    return out.getvalue()


def huge_header():
    """檔頭完整，但聲稱有好幾 TB 的資料。"""
    out = io.BytesIO()
    np.lib.format.write_array_header_1_0(out, {"descr": "<f4", "fortran_order": False, "shape": (4 * 10 ** 12, 2)})
    return out.getvalue() + bytes(64)


def shows(answer, level):
    assert not isinstance(answer, dict), answer
    assert abs(loudness(answer)[10:-10] - level).max() < 0.03


@pytest.mark.parametrize("damage", [
    bytes(4096), b"PK\x03\x04" + bytes(60), b"PK\x05\x06" + bytes(18), huge_header(),
    npy(np.zeros((2, 4000), np.float32)), npy(np.zeros(8000, np.float32)), npy(np.zeros((4000, 2), np.int32)),
], ids=["zeros", "broken zip", "empty zip", "terabytes", "wrong way round", "one row", "whole numbers"])
def test_any_other_damage_is_made_again_and_saved_whole(cache, tmp_path, monkeypatch, damage):
    path, first = sound(tmp_path / "a.wav", 0.6), cache()
    saved = first.root / f"{first.key(path, 0, 0, 1000)}.peaks"
    saved.parent.mkdir(parents=True)
    saved.write_bytes(damage)
    key, _ = first.request(path, 0, 0, 1000)
    shows(wait(first, key), 0.6)
    assert [item.name for item in first.root.iterdir()] == [saved.name]
    second = cache()
    monkeypatch.setattr(second, "_decode", lambda *_args: pytest.fail("重新算好的已經存起來，不必再解碼"))
    second.request(path, 0, 0, 1000)
    shows(wait(second, key), 0.6)


def test_a_half_written_file_never_has_the_final_name(cache, tmp_path, monkeypatch):
    """寫到一半時，正式檔名還不存在；寫不下去時，波形照樣顯示，也不留下半個檔案。"""
    path, one, seen = sound(tmp_path / "a.wav", 0.6), cache(), []

    from twobyteasr.storage import atomic_files

    def full_disk(file, array, **_options):
        file.write(npy(array)[:-400])
        file.flush()
        seen.append([item.name for item in one.root.iterdir()])
        raise OSError(28, "No space left on device")
    def fail_replace(temporary, target):
        assert temporary != target and not target.exists()
        with temporary.open('wb') as stream:
            full_disk(stream, np.zeros((200, 2), np.float32))

    monkeypatch.setattr(atomic_files, "replace_atomic", fail_replace)
    key, _ = one.request(path, 0, 0, 1000)
    shows(wait(one, key), 0.6)
    assert len(seen) == 1 and len(seen[0]) == 1 and seen[0][0] != f"{key}.peaks"
    assert list(one.root.iterdir()) == []


def test_a_saved_file_that_cannot_be_read_removed_or_replaced_does_not_matter(cache, tmp_path):
    """別的程式占住檔案時，讀、刪、換都會失敗；同名的資料夾在每個系統上都有一樣的結果。"""
    path, one = sound(tmp_path / "a.wav", 0.6), cache()
    blocked = one.root / f"{one.key(path, 0, 0, 1000)}.peaks"
    (blocked / "in use").mkdir(parents=True)
    key, _ = one.request(path, 0, 0, 1000)
    shows(wait(one, key), 0.6)
    assert list(one.root.iterdir()) == [blocked]


@pytest.mark.parametrize("surprise", [subprocess.TimeoutExpired(["ffmpeg", "secret path"], 5), KeyError("x"), MemoryError()],
                         ids=["timeout", "KeyError", "MemoryError"])
def test_an_unexpected_error_is_shown_once_and_the_next_request_works(cache, tmp_path, monkeypatch, caplog, surprise):
    path, other, one = sound(tmp_path / "a.wav", 0.6), sound(tmp_path / "b.wav", 0.3), cache()

    def fails(*_args):
        raise surprise
    with monkeypatch.context() as patch:
        patch.setattr(one, "_decode", fails)
        key, _ = one.request(path, 0, 0, 1000)
        assert wait(one, key) == {"error": "波形解码失败"}
    assert any(record.exc_info and record.exc_info[1] is surprise for record in caplog.records), "要留下記錄，才查得到原因"
    next_key, _ = one.request(other, 0, 0, 1000)
    shows(wait(one, next_key), 0.3)
    del one.answers[key]
    assert one.request(path, 0, 0, 1000) == (key, None)
    shows(wait(one, key), 0.6)


def test_parts_left_by_a_killed_program_are_cleared_with_the_oldest(cache, tmp_path):
    path, one = sound(tmp_path / "a.wav", 0.6), cache()
    one.root.mkdir(parents=True)
    for number in range(1030):
        part = one.root / f"{number:064x}.peaks.0123456789abcdef0123456789abcdef.tmp"
        part.write_bytes(b"")
        os.utime(part, (number + 1, number + 1))
    key, _ = one.request(path, 0, 0, 1000)
    shows(wait(one, key), 0.6)
    left = {item.name for item in one.root.iterdir()}
    assert len(left) == 1024 and f"{key}.peaks" in left and f"{6:064x}.peaks.0123456789abcdef0123456789abcdef.tmp" not in left and f"{7:064x}.peaks.0123456789abcdef0123456789abcdef.tmp" in left
