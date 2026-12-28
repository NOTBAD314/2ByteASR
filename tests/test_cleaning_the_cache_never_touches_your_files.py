"""自動清理快取：該清的清掉、還會用到的留下，使用者自己放進去的、換過內容的、用連結指到別處的東西一律不碰。"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from tests.test_cache_maintenance_safety import add, audio, service  # noqa: F401 - 同一個隔離的資料夾
from twobyteasr.storage import storage_service
from twobyteasr.storage.storage_service import _UNTRACKED_ACTIVE

DAY = 86400


def clean(service, *, items=None, **options):
    scan = service.scan(include_models=False)
    return service.clean(service.recommended(scan) if items is None else items, automatic=True, **options)


def gone(result):
    return {Path(row["path"]).name for row in result.deleted}


def picture(service, name="a" * 24 + "-t50-128x72-lod1-srgb3.jpg", source="gone.mp4", **more):
    return add(service, service.roots[1] / "filmstrip-v3" / name, service.paths.user_data_root / source, "thumbnail", "video_filmstrip", **more)


def wave(service, name="lod0.f32", folder="b" * 32 + "-a1", source="gone.mov", **more):
    return add(service, service.roots[1] / "waveform-cache" / folder / name, service.paths.user_data_root / source, "waveform", "waveform_cache", **more)


# ---------------------------------------------------------------- 只有自己做的、過期的、能重做的

@pytest.mark.parametrize("name, ours", [
    ("a" * 24 + "-t50-128x72-lod1-srgb3.jpg", True), ("a" * 24 + "-missing-t0-1x72-lod0-srgb3.json", True), ("我的照片.jpg", False),
    ("a" * 24 + "-t50-128x72-lod1-srgb3.png", False), ("a" * 23 + "-t50-128x72-lod1-srgb3.jpg", False), ("a" * 24 + "-t50-128x72-lod1-srgb3.jpg.bak", False)])
def test_only_pictures_the_program_made_are_removed(service, name, ours):
    path = picture(service, name)
    assert gone(clean(service)) == ({name} if ours else set())
    assert path.exists() is not ours


@pytest.mark.parametrize("name, folder, ours", [("lod0.f32", "b" * 32, True), ("outline.f32", "b" * 32 + "-a12", True), ("metadata.json", "b" * 32, True),
                                                ("notes.txt", "b" * 32, False), ("lod0.f32", "我的錄音", False), ("lod0.f32", "b" * 32 + "-copy", False)])
def test_only_waveforms_the_program_made_are_removed(service, name, folder, ours):
    path = wave(service, name, folder)
    assert gone(clean(service)) == ({name} if ours else set())
    assert path.exists() is not ours


@pytest.mark.parametrize("age, removed", [(6.9, False), (7.1, True)])
def test_the_retention_period_is_kept(service, age, removed):
    path = picture(service, age=age)
    assert path.exists()
    clean(service)
    assert path.exists() is not removed


def test_a_longer_period_chosen_by_the_user_is_kept(service):
    path = picture(service, age=20)
    service.save_policy({"retention_days": 30})
    clean(service)
    assert path.exists()
    service.save_policy({"retention_days": 15})
    clean(service)
    assert not path.exists()


def test_the_oldest_goes_first_and_only_until_there_is_room(service):
    source = service.paths.user_data_root / "here.mp4"
    source.write_bytes(b"movie")
    names = [f"{n:024x}-t50-128x72-lod1-srgb3.jpg" for n in range(5)]
    for number, name in enumerate(names):
        path = service.roots[1] / "filmstrip-v3" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 100)
        picture(service, name, "here.mp4", age=5 - number)
    service.save_policy({"budget_bytes": 300})
    assert gone(clean(service)) == set(names[:2])
    service.save_policy({"budget_bytes": 299})
    assert gone(clean(service)) == {names[2]}


# ---------------------------------------------------------------- 正在用、剛換過

def test_what_changed_since_the_scan_is_left_alone(service):
    replaced, used_again, moved = picture(service), wave(service), wave(service, folder="c" * 32)
    items = service.recommended(service.scan(include_models=False))
    assert len(items) == 3
    replaced.write_bytes(b"something new here")
    service.touch(used_again)
    service.register(moved, "waveform", producer="waveform_cache", source=str(service.paths.user_data_root / "another.mov"))
    result = clean(service, items=items)
    assert not result.deleted and len(result.skipped) == 3
    assert replaced.read_bytes() == b"something new here" and used_again.exists() and moved.exists()


def test_a_file_in_use_waits_and_a_dead_program_does_not_hold_it_forever(service):
    path = picture(service)
    items = service.recommended(service.scan(include_models=False))
    with service.lease(path):
        assert not clean(service, items=items).deleted and path.exists()
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    owner = storage_service._pid_identity(done.pid)
    done.wait()
    with service._db() as db:
        db.execute("INSERT INTO leases VALUES(?,?,?)", (str(path), owner, "crashed"))
        db.execute("UPDATE entries SET used=? WHERE path=?", (time.time() - 8 * DAY, str(path)))
    assert gone(clean(service)) == {path.name}


@pytest.mark.parametrize("name", ["lod0.f32", "lod9.f32"])
def test_a_folder_still_being_written_is_not_taken_away(service, monkeypatch, name):
    """資料庫一時寫不進去時，正在用的檔案只記在記憶體裡；同資料夾的東西也要等。"""
    path = wave(service)
    monkeypatch.setitem(_UNTRACKED_ACTIVE, str(path.with_name(name)), 1)
    result = clean(service)
    assert path.parent.exists() and result.empty_dirs_removed == 0
    assert path.exists() is (name == path.name)


# ---------------------------------------------------------------- 連結

@pytest.mark.skipif(os.name == "nt", reason="Windows 建立連結需要權限")
def test_links_never_lead_to_the_users_files(service, tmp_path):
    mine = tmp_path / "珍藏"
    mine.mkdir()
    (mine / "lod0.f32").write_bytes(b"mine")
    folder = service.roots[1] / "waveform-cache"
    folder.mkdir(parents=True)
    (folder / ("d" * 32)).symlink_to(mine, target_is_directory=True)
    strip = service.roots[1] / "filmstrip-v3"
    strip.mkdir()
    linked = strip / ("a" * 24 + "-t50-128x72-lod1-srgb3.jpg")
    linked.symlink_to(mine / "lod0.f32")
    hard = strip / ("b" * 24 + "-t50-128x72-lod1-srgb3.jpg")
    os.link(mine / "lod0.f32", hard)
    os.utime(hard, (time.time() - 9 * DAY,) * 2)
    stamp = time.time() - 9 * DAY
    with service._db() as db:                                                    # 就算紀錄裡已經有它們
        for path, kind, maker in ((folder / ("d" * 32) / "lod0.f32", "waveform", "waveform_cache"), (linked, "thumbnail", "video_filmstrip"), (hard, "thumbnail", "video_filmstrip")):
            db.execute("INSERT INTO entries VALUES (?,?,?,?,'local','',?)", (str(path), kind, maker, str(tmp_path / "gone.mp4"), stamp))
    assert not clean(service).deleted
    assert (mine / "lod0.f32").read_bytes() == b"mine" and linked.is_symlink() and hard.exists()
    assert service.register(folder / ("d" * 32) / "new.f32", "waveform", producer="waveform_cache") is False
    assert service.register(mine / "lod0.f32", "waveform", producer="waveform_cache") is False


@pytest.mark.parametrize("folder, name", [("SubtitleStudioPreview", "settings.json"), ("SubtitleStudioPreview", "settings.json.last-good"), ("SubtitleStudioPreview", "library-index.json")])
def test_settings_are_never_a_cache(service, folder, name):
    path = service.paths.user_data_root / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    assert service.register(path, "preview", producer="fixture") is False
    with service._db() as db:
        db.execute("INSERT INTO entries VALUES (?,'preview','fixture','','local','',?)", (str(path), time.time() - 90 * DAY))
    assert not clean(service).deleted and path.exists()


# ---------------------------------------------------------------- 原影片不見時的識別音訊：可能是唯一一份

def rescued(service, tmp_path, *, age=8):
    """原影片換了位置，新位置的內容一模一樣，也已經識別過。"""
    source = tmp_path / "old.wav"
    source.write_bytes(b"original")
    payload = audio(service, source, age=age)
    source.unlink()
    copy = tmp_path / "moved.wav"
    copy.write_bytes(b"original")
    audio(service, copy, age=1)
    return payload, copy


def rewrite(path, content):
    path.write_bytes(content) if isinstance(content, bytes) else np.save(path, content)
    os.utime(path, (time.time() - 8 * DAY,) * 2)


def test_a_copy_of_the_sound_goes_when_the_same_recording_is_still_here(service, tmp_path):
    payload, copy = rescued(service, tmp_path)
    result = clean(service)
    assert gone(result) == {"audio_16k.npy", "audio_meta.json"} and not payload.parent.exists()
    assert copy.read_bytes() == b"original" and result.empty_dirs_removed == 1


@pytest.mark.parametrize("content", [np.zeros(4, dtype="float64"), np.zeros((2, 2), dtype="float32"), np.zeros(4, dtype="int16"), b"\x93NUMPY\x01\x00", b"", b"notes"],
                         ids=["wrong numbers", "a table", "whole numbers", "cut short", "empty", "text"])
def test_something_else_in_its_place_is_kept(service, tmp_path, content):
    payload, _ = rescued(service, tmp_path)
    rewrite(payload, content)
    clean(service)
    assert payload.exists() and payload.with_name("audio_meta.json").exists()


def test_a_cut_off_sound_file_is_kept(service, tmp_path):
    payload, _ = rescued(service, tmp_path)
    rewrite(payload, payload.read_bytes()[:-4])
    clean(service)
    assert payload.exists()


@pytest.mark.parametrize("change", [{"sample_rate": 48000}, {"schema": 2}, {"dependency_hash": "0" * 64}, {"identity": None}])
def test_a_sound_with_an_unknown_origin_is_kept(service, tmp_path, change):
    payload, _ = rescued(service, tmp_path)
    meta = payload.with_name("audio_meta.json")
    rewrite(meta, json.dumps(dict(json.loads(meta.read_text("utf8")), **change)).encode())
    clean(service)
    assert payload.exists() and meta.exists()


def test_a_recording_replaced_after_the_check_does_not_count_as_a_copy(service, tmp_path):
    payload, copy = rescued(service, tmp_path)
    copy.write_bytes(b"ORIGINAL")                      # 大小一樣、內容不同
    clean(service)
    assert payload.exists()


def test_the_sound_stays_while_the_video_is_only_out_of_reach(service, tmp_path, monkeypatch):
    """外接硬碟沒權限讀，不等於檔案刪掉了。"""
    payload, _ = rescued(service, tmp_path)
    real = os.lstat

    def unreadable(name, *args, **options):
        if str(name).endswith("old.wav"):
            raise PermissionError(name)
        return real(name, *args, **options)
    monkeypatch.setattr(os, "lstat", unreadable)
    clean(service)
    monkeypatch.undo()
    assert payload.exists()


# ---------------------------------------------------------------- 忘掉已經不在的紀錄

def test_forgetting_removes_records_only_and_can_be_limited(service):
    here = picture(service)
    lost = [picture(service, f"{n:024x}-t50-128x72-lod1-srgb3.jpg") for n in range(5)]
    for path in lost:
        path.unlink()
    assert service.forget_missing(limit=0) == 0
    assert service.forget_missing(limit=2) == 2
    assert service.forget_missing() == 3 and service.forget_missing() == 0
    assert here.exists() and set(service._registered()[0]) == {str(here)}


def test_a_record_that_is_still_being_made_is_not_forgotten(service, monkeypatch):
    path = picture(service)
    path.unlink()
    monkeypatch.setitem(_UNTRACKED_ACTIVE, str(path), 1)
    assert service.forget_missing() == 0
    monkeypatch.undo()
    service.busy = lambda: True
    assert service.forget_missing() == 0
    service.busy = lambda: False
    assert service.forget_missing() == 1
