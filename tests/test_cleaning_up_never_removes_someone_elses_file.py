"""清理匯出暫存與快取時，只刪程式自己放的東西；名字一樣、位置奇怪、內容多出來的，一律留著。"""
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_cache_maintenance_safety import add, service  # noqa: F401  (fixture)
from twobyteasr.exports.export_scratch import recover, temporary_artifact
from twobyteasr.exports.parallel_video_export import release_private_media

OCR = "f" * 64


@pytest.fixture(scope="module")
def ended():
    """一個確定已經結束的程序編號。"""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(30)
    return process.pid


@pytest.fixture
def abandoned(tmp_path, ended):
    """程式當掉後留下的一份匯出暫存與它的紀錄；changes 改紀錄內容。"""
    def make(made="partial", token="a" * 32, **changes):
        output = tmp_path / "成品.mp4"
        path = tmp_path / (f".成品.{token}.partial.mp4" if made == "partial" else ".video-composition-" + token)
        if made == "partial":
            path.write_bytes(b"half")
        else:
            path.mkdir()
            (path / "video.mkv").write_bytes(b"half")
        info = path.lstat()
        record = dict(output=str(output), path=str(path), kind=made, identity=[info.st_dev, info.st_ino], host=socket.gethostname(), pid=ended)
        record.update(changes)
        notes = tmp_path / "notes"
        notes.mkdir(exist_ok=True)
        (notes / (token + ".json")).write_text(json.dumps(record), encoding="utf-8")
        return path, notes
    return make


@pytest.mark.parametrize("kind", ["partial", "composition"])
def test_what_a_crashed_export_left_is_cleared(abandoned, kind):
    path, notes = abandoned(kind)
    recover(notes=notes)
    assert not path.exists() and not list(notes.iterdir())


@pytest.mark.parametrize("changes", [dict(host="另一台電腦"), dict(output="成品.mp4"), dict(path="/別的地方/成品.mp4"), dict(identity=[1, 2]), dict(identity=[1, 0]), dict(kind="unknown"), dict(pid=os.getpid())],
                         ids=["other computer", "relative place", "other path", "replaced file", "no identity", "unknown kind", "still running"])
def test_a_record_that_does_not_match_deletes_nothing(abandoned, changes):
    path, notes = abandoned(**changes)
    before = [item.read_bytes() for item in notes.iterdir()]
    recover(notes=notes)
    assert path.read_bytes() == b"half" and [item.read_bytes() for item in notes.iterdir()] == before


def test_one_bad_record_does_not_stop_the_others(abandoned):
    good, notes = abandoned(token="b" * 32)
    for name, text in (("a" * 32, "{"), ("0" * 32, "[]"), ("c" * 32, "{}"), ("筆記", '{"path": "x"}')):
        (notes / (name + ".json")).write_text(text, encoding="utf-8")
    recover(notes=notes)
    assert not good.exists() and len(list(notes.iterdir())) == 4


def test_a_folder_or_link_with_an_expected_name_is_not_ours(tmp_path):
    """暫存資料夾裡名叫 audio.wav 的資料夾、名叫 video.mkv 的捷徑都不是程式放的：整個暫存資料夾原封不動。"""
    mine = tmp_path / "我的影片.mkv"
    mine.write_bytes(b"mine")
    for strange in ("folder", "link"):
        notes = tmp_path / ("notes-" + strange)
        with temporary_artifact(tmp_path / "成品.mp4", "composition", notes=notes) as work:
            (work / "video.stderr").write_text("log", encoding="utf-8")
            if strange == "folder":
                (work / "audio.wav").mkdir()
            else:
                try:
                    (work / "video.mkv").symlink_to(mine)
                except OSError:
                    pytest.skip("這台電腦不能建立捷徑")
        assert (work / "video.stderr").read_text(encoding="utf-8") == "log" and len(list(work.iterdir())) == 2
        assert list(notes.glob("*.json")), "還留著紀錄，之後看得到有東西沒清"
    assert mine.read_bytes() == b"mine"


def test_the_record_names_the_export_it_belongs_to(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.exports import export_run_log
    monkeypatch.setattr(export_run_log, "current_export_log", lambda: SimpleNamespace(job=SimpleNamespace(export_context=dict(job_id="匯出一", queue_job_id="排隊三"))))
    with temporary_artifact(tmp_path / "成品.mp4", "partial", notes=tmp_path / "notes") as path:
        record, = (json.loads(item.read_text(encoding="utf-8")) for item in (tmp_path / "notes").glob("*.json"))
        assert (record["job_id"], record["queue_job_id"], record["path"], record["pid"]) == ("匯出一", "排隊三", str(path), os.getpid())
    assert not path.exists() and not list((tmp_path / "notes").iterdir())


def test_a_part_that_cannot_be_released_yet_is_only_noted(tmp_path, monkeypatch):
    """暫存檔被別的程式占住時匯出照常；真的放掉了才說放掉了。"""
    from twobyteasr.exports import export_run_log
    notes = []
    monkeypatch.setattr(export_run_log, "note_export", lambda event, details: notes.append((event, details)))
    part = tmp_path / "part.mkv"
    part.write_bytes(b"12345")
    assert release_private_media(part, "video", "joined") is True and not part.exists()
    assert notes == [("temporary_media_released", dict(role="video", bytes=5, reason="joined"))]
    assert release_private_media(part, "video", "joined") is False
    assert notes[1][0] == "temporary_media_release_deferred"


def picture(service, folder=OCR, producer="visual_ocr", category="thumbnail", root=None):
    path = (root or service.paths.cache_root / "visual-ocr-v1") / folder / "frame.jpg"
    source = service.paths.user_data_root / "影片.mp4"
    source.write_bytes(b"movie")
    return add(service, path, source, category, producer)


def clean(service, path):
    """照使用者在設定頁按「清理」：只清這一個檔。"""
    item, = (entry for entry in service.scan(include_models=False).items if entry.path == str(path))
    result = service.clean([item])
    assert [record["path"] for record in result.deleted] == [str(path)]
    return result.empty_dirs_removed


def test_an_emptied_picture_folder_goes_with_its_last_picture(service):
    path = picture(service)
    assert clean(service, path) == 1 and not path.parent.exists()


@pytest.mark.parametrize("case", ["other name", "other producer", "other kind", "other place", "not empty"])
def test_an_empty_folder_we_did_not_make_stays(service, case):
    """資料夾就算空了，不是程式建的那一種就留著。"""
    path = {"other name": lambda: picture(service, folder="我的圖"), "other producer": lambda: picture(service, producer="別的"),
            "other kind": lambda: picture(service, category="preview"), "other place": lambda: picture(service, root=service.paths.cache_root / "pictures"),
            "not empty": lambda: picture(service)}[case]()
    if case == "not empty":
        (path.parent / "筆記.txt").write_text("留著", encoding="utf-8")
    assert clean(service, path) == 0 and path.parent.is_dir()
