"""詞庫檔可能同時被別的程式改過；匯出的暫存檔可能被換成別的東西。兩種情況都不能蓋掉或刪掉別人的內容。"""
import json
import os
import subprocess
import sys

import pytest

from twobyteasr.exports import export_scratch as scratch
from twobyteasr.storage import guarded_publish as guard


@pytest.fixture
def words(tmp_path):
    target = tmp_path / "詞庫.json"
    target.write_text("原本的詞庫", "utf-8")
    return target


def fresh(target, text):
    path = target.with_name("新的.tmp")
    path.write_text(text, "utf-8")
    return path


def everything(folder):
    return sorted(path.read_text("utf-8") for path in folder.iterdir())


def test_an_undisturbed_file_is_replaced_and_leaves_nothing_behind(words):
    with guard.protect(words):
        assert guard.publish_if_guarded(fresh(words, "第一次修改"), words) is True
        assert guard.publish_if_guarded(fresh(words, "第二次修改"), words) is True                    # 自己剛寫的不算別人改的
        with guard.protect(words):
            assert guard.publish_if_guarded(fresh(words, "第三次修改"), words) is True
    assert everything(words.parent) == ["第三次修改"]


def test_a_change_made_elsewhere_wins_and_ours_is_refused(words):
    with guard.protect(words):
        words.write_text("別的程式的修改", "utf-8")
        with pytest.raises(ValueError, match="别处修改"):
            guard.publish_if_guarded(fresh(words, "我們的修改"), words)
        assert words.read_text("utf-8") == "別的程式的修改"
    with guard.protect(words):                                                                             # 重新讀取之後就可以提交
        assert guard.publish_if_guarded(fresh(words, "讀過之後的修改"), words)
    assert words.read_text("utf-8") == "讀過之後的修改"


def test_a_file_that_was_removed_elsewhere_is_not_brought_back(words):
    with guard.protect(words):
        words.unlink()
        with pytest.raises(ValueError):
            guard.publish_if_guarded(fresh(words, "我們的修改"), words)
    assert not words.exists()


def test_a_change_in_the_very_last_moment_is_put_back(words, monkeypatch):
    real, calls = guard._exchange, []

    def exchange(new, target, backup):
        if not calls:
            words.write_text("最後一刻的修改", "utf-8")
        calls.append(target)
        real(new, target, backup)

    monkeypatch.setattr(guard, "_exchange", exchange)
    with guard.protect(words), pytest.raises(ValueError):
        guard.publish_if_guarded(fresh(words, "我們的修改"), words)
    assert words.read_text("utf-8") == "最後一刻的修改" and everything(words.parent) == ["最後一刻的修改"]


def test_two_changes_in_the_last_moment_are_both_still_on_disk(words, monkeypatch):
    real, calls = guard._exchange, []

    def exchange(new, target, backup):
        if not calls:
            words.write_text("第一個人的修改", "utf-8")
        calls.append(target)
        real(new, target, backup)
        if len(calls) == 1:
            words.write_text("第二個人的修改", "utf-8")

    monkeypatch.setattr(guard, "_exchange", exchange)
    with guard.protect(words), pytest.raises(ValueError):
        guard.publish_if_guarded(fresh(words, "我們的修改"), words)
    assert words.read_text("utf-8") == "第二個人的修改" and "第一個人的修改" in everything(words.parent)


def test_a_new_file_never_replaces_one_that_appeared_meanwhile(tmp_path, monkeypatch):
    target = tmp_path / "詞庫.json"
    with guard.protect(target):
        assert guard.publish_if_guarded(fresh(target, "全新的詞庫"), target)
        assert everything(tmp_path) == ["全新的詞庫"]
    target.unlink()
    with guard.protect(target):
        target.write_text("別人先建好的", "utf-8")
        with pytest.raises(ValueError):
            guard.publish_if_guarded(fresh(target, "我們的"), target)
    target.unlink()
    name = "rename" if os.name == "nt" else "link"
    real = getattr(os, name)

    def appear(source, destination, *rest, **options):
        target.write_text("最後一刻建好的", "utf-8")
        return real(source, destination, *rest, **options)

    monkeypatch.setattr(guard.os, name, appear)
    with guard.protect(target), pytest.raises(OSError):
        guard.publish_if_guarded(fresh(target, "我們的"), target)
    assert target.read_text("utf-8") == "最後一刻建好的"


def test_only_the_protected_file_is_guarded(words):
    other = words.with_name("別的檔.json")
    assert guard.publish_if_guarded(fresh(words, "x"), words) is False
    with guard.protect(words):
        assert guard.publish_if_guarded(fresh(words, "x"), other) is False
        with guard.protect(other):
            assert guard.publish_if_guarded(fresh(words, "另一個檔"), other) is True
        assert guard.publish_if_guarded(fresh(words, "回到原本的檔"), words) is True
    assert (words.read_text("utf-8"), other.read_text("utf-8")) == ("回到原本的檔", "另一個檔")


# --- 匯出的暫存檔 -----------------------------------------------------------

def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(30)
    return child.pid


@pytest.fixture
def left(tmp_path):
    """上一次匯出中途當掉：暫存檔和清理紀錄都還在，那個程序已經不在了。"""
    notes = tmp_path / "紀錄"

    def make(kind="partial"):
        manager = scratch.temporary_artifact(tmp_path / "成品.mp4", kind, notes=notes)
        path = manager.__enter__()
        record = next(item for item in notes.glob("*.json") if json.loads(item.read_text("utf-8"))["path"] == str(path))
        data = json.loads(record.read_text("utf-8"))
        record.write_text(json.dumps({**data, "pid": dead_pid()}), "utf-8")
        make.kept.append(manager)                                                                          # 不讓它自己收尾
        return path, record

    make.kept, make.notes = [], notes
    return make


def test_what_a_crashed_export_left_behind_is_removed(left, tmp_path):
    (tmp_path / "成品.mp4").write_bytes(b"finished")
    partial, first = left()
    partial.write_bytes(b"half a film")
    folder, second = left("composition")
    for name in ("video.mkv", "audio.wav", "video.stderr"):
        (folder / name).write_bytes(b"x")
    scratch.recover(notes=left.notes)
    assert not partial.exists() and not folder.exists() and not first.exists() and not second.exists()
    assert (tmp_path / "成品.mp4").read_bytes() == b"finished"


def test_one_unreadable_record_does_not_stop_the_rest(left):
    partial, record = left()
    for number, text in enumerate(("", "[]", "{}", "不是 JSON", json.dumps({"host": 1}))):
        (left.notes / (f"{number}" * 32 + ".json")).write_text(text, "utf-8")
    (left.notes / "使用者的筆記.json").write_text("別動我", "utf-8")
    scratch.recover(notes=left.notes)
    assert not partial.exists() and not record.exists() and (left.notes / "使用者的筆記.json").read_text("utf-8") == "別動我"


def test_something_else_at_the_same_place_is_left_alone(left):
    partial, record = left()
    keep = partial.with_name("先佔住舊的編號")
    os.link(partial, keep)
    partial.unlink()
    partial.write_bytes(b"someone else's film")
    folder, second = left("composition")
    (folder / "我的影片.mov").write_bytes(b"mine")
    (folder / "video.mkv").write_bytes(b"x")
    scratch.recover(notes=left.notes)
    assert partial.read_bytes() == b"someone else's film" and record.exists()
    assert (folder / "我的影片.mov").read_bytes() == b"mine" and (folder / "video.mkv").exists() and second.exists()


@pytest.mark.parametrize("change", [dict(host="另一台電腦"), dict(pid=os.getpid()), dict(kind="folder"), dict(output="成品.mp4"), dict(identity=[0, 0])],
                         ids=["other-computer", "still-running", "unknown-kind", "no-folder", "no-identity"])
def test_a_record_that_does_not_fit_removes_nothing(left, change):
    partial, record = left()
    record.write_text(json.dumps({**json.loads(record.read_text("utf-8")), **change}), "utf-8")
    scratch.recover(notes=left.notes)
    assert partial.exists() and record.exists()


def test_the_cleaning_also_happens_when_the_program_starts(left, monkeypatch):
    partial, record = left()
    monkeypatch.setattr(scratch, "_notes", lambda: left.notes)
    import threading
    before = set(threading.enumerate())
    scratch.recover_background()
    for thread in set(threading.enumerate()) - before:
        thread.join(20)
    assert not partial.exists() and not record.exists()
