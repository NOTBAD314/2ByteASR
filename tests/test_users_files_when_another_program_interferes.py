"""使用者自己的檔案（設定、樣式、記憶…）損壞、被別的程式占用、或剛寫到一半時會怎樣。

不依賴 Windows 金鑰加密，任何平台都能跑；直接用每一種設定檔共用的讀寫函式。
"""
import json
from pathlib import Path

import pytest

from twobyteasr.storage import kept_copy


@pytest.fixture
def path(tmp_path):
    return tmp_path / "presets.json"


@pytest.fixture
def clock(monkeypatch):
    """可以往前撥的時鐘；等待不花真的時間。"""
    now = [1000.0]
    monkeypatch.setattr(kept_copy.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(kept_copy.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    return now


def hold(patch, path, times=None):
    """別的程式占用 `path`：讀取被拒絕，`times` 次之後放開（None 表示一直不放）。"""
    real, left = Path.read_bytes, [times]

    def read(self):
        if self == path and left[0] != 0:
            left[0] = left[0] and left[0] - 1
            raise PermissionError(13, "sharing violation")
        return real(self)
    patch.setattr(Path, "read_bytes", read)


def damaged_copies(path):
    return sorted(path.parent.glob(path.name + ".damaged-*"))


@pytest.mark.parametrize("broken", [b"", b"\0" * 64, b'{"presets": [', b"[]", b"null", b'"text"'])
def test_the_user_is_told_once_that_a_damaged_file_was_replaced(path, broken):
    kept_copy.write_json(path, {"presets": ["mine"]})
    path.write_bytes(broken)
    assert kept_copy.load(path) == {"presets": ["mine"]}
    aside, = damaged_copies(path)
    assert aside.read_bytes() == broken and json.loads(path.read_bytes()) == {"presets": ["mine"]}
    assert kept_copy.take_notice(path) == (aside, True)
    assert kept_copy.take_notice(path) is None, "只說一次"
    assert kept_copy.load(path) == {"presets": ["mine"]} and damaged_copies(path) == [aside]


def test_the_user_is_told_when_nothing_could_be_restored(path):
    path.write_bytes(b'{"presets": ["only copy')
    with pytest.raises(ValueError):
        kept_copy.load(path)
    kept_copy.write_json(path, {"presets": []})
    aside, = damaged_copies(path)
    assert aside.read_bytes() == b'{"presets": ["only copy' and kept_copy.take_notice(path) == (aside, False)


def test_an_ordinary_save_says_nothing(path):
    for number in range(3):
        kept_copy.write_json(path, {"presets": [number]})
        assert kept_copy.load(path) == {"presets": [number]}
    assert kept_copy.take_notice(path) is None and damaged_copies(path) == []


@pytest.mark.parametrize("name", ["other.json.damaged-1", "../presets.json.damaged-1", "presets.json.damaged-1/../../secret"])
def test_a_notice_about_some_other_file_is_not_shown(path, name):
    kept_copy.notice_path(path).write_text(name + "\nrestored", "utf-8")
    assert kept_copy.take_notice(path) is None


def test_no_file_is_not_a_damaged_file(path):
    assert kept_copy.load(path) is None
    assert kept_copy.take_notice(path) is None and damaged_copies(path) == []


def test_what_another_version_saved_is_what_comes_back(path):
    """舊版程式或同步工具直接改了檔案：讀過一次之後，備份就是那份新的。"""
    import os
    kept_copy.write_json(path, {"presets": ["old"]})
    spare = kept_copy.good_path(path)
    os.utime(spare, ns=(10**18, 10**18))
    path.write_text('{"presets": ["newer"]}', "utf-8")
    assert kept_copy.load(path) == {"presets": ["newer"]}
    path.write_bytes(b"")
    assert kept_copy.load(path) == {"presets": ["newer"]}


def test_a_file_that_is_held_is_answered_from_the_copy_and_left_alone(path, monkeypatch, clock):
    kept_copy.write_json(path, {"presets": ["mine"]})
    with monkeypatch.context() as patch:
        hold(patch, path)
        assert kept_copy.load(path) == {"presets": ["mine"]}
    assert damaged_copies(path) == [] and kept_copy.take_notice(path) is None
    kept_copy.write_json(path, {"presets": ["mine", "another"]})
    assert kept_copy.load(path) == {"presets": ["mine", "another"]}


def test_a_short_lock_is_waited_out(path, monkeypatch, clock):
    kept_copy.write_json(path, {"presets": ["mine"]})
    kept_copy.good_path(path).unlink()
    began = clock[0]
    with monkeypatch.context() as patch:
        hold(patch, path, times=4)
        assert kept_copy.load(path) == {"presets": ["mine"]}
    assert .3 <= clock[0] - began <= .5, "等得夠久讓掃毒放手，但不會卡住視窗"


def test_without_a_copy_a_held_file_is_an_error_not_an_empty_one(path, monkeypatch, clock):
    """當成沒有檔案的話，下一次儲存就會用預設值蓋掉裡面的東西。"""
    path.write_text('{"presets": ["mine"]}', "utf-8")
    with monkeypatch.context() as patch:
        hold(patch, path)
        with pytest.raises(OSError):
            kept_copy.load(path)
    with pytest.raises(OSError, match="占用"):
        kept_copy.write_json(path, {"presets": []})
    assert json.loads(path.read_bytes()) == {"presets": ["mine"]}


@pytest.mark.parametrize("now", ["the same", "damaged", "gone"])
def test_once_it_was_read_again_saving_works(path, monkeypatch, clock, now):
    path.write_text('{"presets": ["mine"]}', "utf-8")
    with monkeypatch.context() as patch:
        hold(patch, path)
        with pytest.raises(OSError):
            kept_copy.load(path)
    clock[0] += 60
    if now == "damaged":
        kept_copy.remember(path, b'{"presets": ["mine"]}')
        path.write_bytes(b"\0")
    elif now == "gone":
        path.unlink()
    assert kept_copy.load(path) == (None if now == "gone" else {"presets": ["mine"]})
    path.write_text('{"presets": ["changed by a sync tool"]}', "utf-8")
    kept_copy.write_json(path, {"presets": ["mine", "another"]})
    assert kept_copy.load(path) == {"presets": ["mine", "another"]}


def test_a_file_that_is_just_being_written_is_not_taken_for_damaged(path, monkeypatch):
    """不用原子替換的程式正寫到一半：等一下再讀，就是完整的新內容。"""
    kept_copy.write_json(path, {"presets": ["old"]})
    path.write_text('{"presets": ["new', "utf-8")
    monkeypatch.setattr(kept_copy.time, "sleep", lambda _seconds: path.write_text('{"presets": ["new"]}', "utf-8"))
    assert kept_copy.load(path) == {"presets": ["new"]}
    assert damaged_copies(path) == [] and kept_copy.take_notice(path) is None


def test_an_old_damaged_file_is_restored_without_waiting(path, monkeypatch):
    import os
    kept_copy.write_json(path, {"presets": ["mine"]})
    path.write_bytes(b"\0")
    os.utime(path, (10**9, 10**9))
    waited = []
    monkeypatch.setattr(kept_copy.time, "sleep", waited.append)
    assert kept_copy.load(path) == {"presets": ["mine"]} and waited == []
