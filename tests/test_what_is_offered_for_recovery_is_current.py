"""工程檔的讀寫把關：別的程式改過就不蓋掉、而且說得出來；要復原的備份必須是這支工程、這個檔、而且之後沒再變過；存檔用的複本和原本完全脫離，裡面不夾帶活的畫面物件。"""
import copy
import os
import threading
import time
from pathlib import Path

import pytest

from twobyteasr.projects import project_disk
from twobyteasr.projects.project_disk import SaveConflictError, Publication, before_replace, check_version, in_use, read_for_studio, release_open, write_lock, writing
from twobyteasr.projects.project_read_cache import identity
from twobyteasr.projects.project_recovery_inspection import inspect_recovery
from twobyteasr.projects.project_snapshot import copy_json_value, document_snapshot
from twobyteasr.projects.studio_project import ProjectValidationError, StudioCue, StudioMedia, SubtitleProject, autosave_fingerprint_sidecar, load_project, save_autosave, save_project


def backdate(path, seconds=5):
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns - seconds * 10**9))


@pytest.fixture
def saved(tmp_path):
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "正式的")])
    path = tmp_path / "片.2byteproj"
    save_project(project, path)
    (tmp_path / "autosave").mkdir()
    return project, path


# --- 復原的備份 -------------------------------------------------------------

@pytest.mark.parametrize("changed", [True, False])
@pytest.mark.parametrize("receipt", ["fresh", "none", "other", "damaged"])
def test_whether_a_backup_holds_anything_new_is_decided_by_its_content(saved, changed, receipt):
    project, path = saved
    if changed:
        project.cues[0].text = "還沒存的"
    backup = Path(save_autosave(project, path))
    backdate(path)
    note = backup.with_name(backup.stem + ".fingerprint.json")
    if receipt == "none":
        note.unlink(missing_ok=True)
    elif receipt != "fresh":
        note.write_text("{" if receipt == "damaged" else '{"content_fingerprint":"別的"}', encoding="utf-8")
    official = load_project(path)
    found = inspect_recovery(path, official)
    assert found.equivalent is (not changed) and not found.invalid and found.candidate == str(backup.resolve()) and found.official_path == str(path.resolve())
    if changed:
        assert found.recovered.cues[0].text == "還沒存的" and official.cues[0].text == "正式的"
    elif receipt == "fresh" and autosave_fingerprint_sidecar(backup):
        assert found.recovered is None                                                                           # 內容相同就不必整份讀進來


def test_a_prepared_answer_is_only_for_this_project_this_file_and_this_backup(saved, tmp_path):
    project, path = saved
    project.cues[0].text = "還沒存的"
    backup = Path(save_autosave(project, path))
    backdate(path)
    official = load_project(path)
    found = inspect_recovery(path, official)
    assert found.matches(path, official) and found.matches(path, official, backup) and not found.matches(path, official, tmp_path / "autosave" / "別的.2byteproj")
    twin = tmp_path / "複本.2byteproj"
    twin.write_bytes(path.read_bytes())
    assert not found.matches(twin, official)
    other = copy.copy(official)
    other.project_id = "另一支"
    assert not found.matches(path, other)
    backup.write_bytes(backup.read_bytes() + b" ")
    assert not found.matches(path, official)


def test_a_damaged_backup_is_said_to_be_damaged(saved):
    project, path = saved
    project.cues[0].text = "還沒存的"
    backup = Path(save_autosave(project, path))
    backup.write_bytes(b'{"broken":')
    backup.with_name(backup.stem + ".fingerprint.json").unlink(missing_ok=True)
    backdate(path)
    found = inspect_recovery(path, load_project(path))
    assert found is None or (found.invalid and found.recovered is None and not found.equivalent)
    assert load_project(path).cues[0].text == "正式的"


# --- 誰可以寫 ---------------------------------------------------------------

def test_a_file_changed_by_someone_else_is_not_overwritten(tmp_path):
    path = tmp_path / "檔"
    path.write_text("一")
    base = identity(path)
    with writing(path, base) as ticket:
        fresh = tmp_path / "新"
        fresh.write_text("二二")
        before_replace(fresh, path)
        os.replace(fresh, path)
        after = ticket.receipt()
    assert after[1:] == identity(path)[1:]
    path.write_text("別的程式寫的")
    with pytest.raises(SaveConflictError):
        with writing(path, after):
            pytest.fail("不該開始寫")
    now = identity(path)
    with pytest.raises(SaveConflictError):
        with writing(path, (project_disk.path_key(path), *now[1:])):
            path.write_text("寫到一半被別人換掉了")
            fresh.write_text("三")
            before_replace(fresh, path)
            pytest.fail("不該換上去")
    assert path.read_text() == "寫到一半被別人換掉了"
    path.unlink()
    with pytest.raises(SaveConflictError):
        check_version(path, now)


def test_a_new_file_never_replaces_one_that_is_already_there(tmp_path):
    path = tmp_path / "檔"
    with writing(path, None, exclusive=True) as ticket:
        path.write_text("我")
        ticket.incoming = identity(path)
        assert ticket.receipt() == identity(path)
        path.write_text("別人緊接著又換了")
        with pytest.raises(SaveConflictError):
            ticket.receipt()                                                                                     # 不能把別人的版本當成自己寫的
    with pytest.raises(SaveConflictError):
        with writing(path, None, exclusive=True):
            pytest.fail("已經有檔了")
    with writing(path, None):                                                                                    # 使用者明確要覆蓋
        pass
    assert Publication(path, ("別的路徑", 1, 2)).expected is None


def test_two_writers_of_one_file_take_turns_and_other_files_do_not_wait(tmp_path):
    path, inside, order = tmp_path / "檔", threading.Event(), []

    def second():
        with writing(tmp_path / "." / "檔", None):
            order.append("後")
    with writing(path, None):
        thread = threading.Thread(target=second)
        thread.start()
        with writing(tmp_path / "另一個", None):
            inside.set()
        time.sleep(.1)
        order.append("先")
    thread.join(10)
    assert order == ["先", "後"] and inside.is_set() and write_lock(path) is not write_lock(tmp_path / "另一個")


def test_an_open_project_is_known_to_be_in_use(saved):
    _project, path = saved
    assert not in_use(path)
    opened = read_for_studio(path, load_project)
    if getattr(opened, "_studio_disk_version", None):
        assert in_use(path) and in_use(str(path)) and not in_use(path.with_name("別的.2byteproj"))
        release_open(opened)
    assert not in_use(path)


# --- 存檔用的複本 -----------------------------------------------------------

def test_a_copy_shares_nothing_with_the_original():
    class Text(str):
        pass
    shared = [1, {"b": 2}]
    value = {"a": shared, "again": shared, "pair": (1, [2, 3]), "名": Text("字"), "n": None, "空": [], "bytes": b"x"}
    value["自己"] = value["a"]
    for probe in (value, {**value, "Text": Text("x")}):
        made = copy_json_value(probe)
        assert made == probe and made["a"] is not shared and made["a"][1] is not shared[1] and made["pair"][1] is not value["pair"][1]
        made["a"][1]["b"] = 9
        assert shared[1]["b"] == 2


def test_screen_values_become_plain_and_live_objects_are_refused_by_name():
    from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QSize, Qt
    from PySide6.QtGui import QColor
    given = {"色": QColor("#336699"), "半透明": QColor(1, 2, 3, 4), "無效": QColor(), "列": [QPoint(1, 2), QPointF(.5, 1), {"大小": QSize(3, 4)}], "框": (QRect(1, 2, 3, 4),), "對齊": Qt.AlignmentFlag.AlignLeft}
    assert copy_json_value(given) == {"色": "#336699", "半透明": "#04010203", "無效": "", "列": [[1, 2], [.5, 1], {"大小": [3, 4]}], "框": ([1, 2, 3, 4],), "對齊": 1}
    with pytest.raises(ProjectValidationError, match=r"設定\.列\[1\]\.甲"):
        copy_json_value({"列": [0, {"甲": QObject()}]}, field="設定")


def test_the_copy_for_saving_does_not_change_when_the_user_goes_on(saved):
    project, _path = saved
    project.studio_state["筆記"] = {"清單": [1]}
    made = document_snapshot(project)
    before = copy.deepcopy(made.to_dict())
    project.cues[0].text, project.studio_state["筆記"]["清單"] = "之後才打的", [1, 2]
    project.cues.append(StudioCue("b", 2000, 3000, "之後才加的"))
    assert made.to_dict() == before and before["cues"][0]["text"] == "正式的"
