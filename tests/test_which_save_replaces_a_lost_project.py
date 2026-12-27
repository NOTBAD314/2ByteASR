"""工程檔打不開時：怎麼稱呼它的狀況、先給哪一份、換回去之前有沒有核對。"""
import os
from pathlib import Path

import pytest

from twobyteasr import runtime_paths
from twobyteasr.projects import damaged_project, studio_project
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                project_backup_path, save_autosave, save_project)


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path / "local" / "2ByteASR"))
    monkeypatch.setattr(runtime_paths, "_CACHE", None)
    project = SubtitleProject(StudioMedia("clip.wav", duration_ms=60000), speakers=[StudioSpeaker("s")],
                              cues=[StudioCue(f"c{n}", n * 2000, n * 2000 + 1500, f"第 {n} 句", speaker_id="s") for n in range(3)])
    path = Path(save_project(project, tmp_path / "work" / "task.2byteproj"))
    project.cues[0].text = "第二版"
    save_project(project, path)
    return project, path


def test_a_deleted_file_a_lost_drive_and_a_broken_file_are_told_apart(saved, tmp_path):
    """說錯會叫使用者去修一個其實只是網路硬碟沒接上的工程。"""
    _project, path = saved
    path.write_bytes(b"broken")
    assert damaged_project.state(path) == "damaged"
    path.unlink()
    assert damaged_project.state(path) == "missing"
    assert damaged_project.state(tmp_path / "drive that is gone" / "task.2byteproj") == "busy"
    assert damaged_project.state(path.parent) == "busy"


@pytest.mark.parametrize("newer", ["autosave", "previous"])
def test_the_newest_of_all_saves_is_offered_whichever_kind_it_is(saved, newer):
    project, path = saved
    project.cues[0].text = "自動保存的"
    autosave = Path(save_autosave(project, path))
    now = 2 * 10**9
    for kind, file in (("autosave", autosave), ("previous", project_backup_path(path))):
        at = now + (100 if kind == newer else 0)
        os.utime(file, (at, at))
    path.write_bytes(b"\0" * 100)
    found = damaged_project.newest_readable(path)
    assert (found.kind, found.project.cues[0].text) == (("自动保存", "自動保存的") if newer == "autosave" else ("上一次保存", "第 0 句"))


def test_a_copy_that_lost_lines_does_not_replace_anything(saved, monkeypatch):
    """磁碟滿了之類的原因讓寫出來的那份少了字幕：保留原檔，並說出來。"""
    _project, path = saved
    path.write_bytes(b"broken")
    found = damaged_project.newest_readable(path)
    real = studio_project.save_project

    def loses_a_line(project, target, *args, **kwargs):
        import copy
        shorter = copy.deepcopy(project)
        del shorter.cues[-1]
        return real(shorter, target, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(studio_project, "save_project", loses_a_line)
        with pytest.raises(ValueError):
            damaged_project.put_back(path, found)
    assert path.read_bytes() == b"broken" and not list(path.parent.glob(".restore-*")) and not list(path.parent.glob("*.damaged-*"))
    assert damaged_project.put_back(path, found).read_bytes() == b"broken"
    assert len(load_project(path).cues) == 3
