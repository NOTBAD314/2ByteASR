"""叫兔白把一句字幕改成「新的人」說：不管以前隱藏過、刪掉過誰，這句都要照樣看得見，也要在匯出的字幕裡。"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.studio_layers import studio
from twobyteasr.app import bunny_readback
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand

APP = QApplication.instance() or QApplication([])


def delivered(project, folder):
    """匯出的 SRT 裡有哪幾句。"""
    folder.mkdir(exist_ok=True)
    done = export_subtitle_artifacts(project, folder, "字幕", SubtitleExportOptions(frozenset({"srt"})))
    text = "\n".join(path.read_text("utf-8-sig") for path in sorted(folder.rglob("*.srt")))
    assert done and text
    return [cue.text for cue in project.cues if cue.text in text]


GONE = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "隱藏後刪掉的字幕軌，「隱藏」留在工程裡；兔白新增的人拿到同一個編號，那句字幕就看不見、也不在匯出的檔案裡，時間軸上卻顯示為開著"))


@pytest.mark.parametrize("before", ["nobody left", "a visible track was deleted", pytest.param("a hidden track was deleted", marks=GONE)])
def test_the_line_is_shown_and_exported(tmp_path, monkeypatch, before):
    lines = [StudioCue(f"c{i}", i * 200, i * 200 + 150, f"第{i}句", f"S0{i % 2}") for i in range(4)]
    with studio(tmp_path, monkeypatch, cues=lines) as page:
        project, stack = page.project, page.undo_stack
        project.speakers = [StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "观众")]
        if before == "a hidden track was deleted":
            page._subtitle_visibility_changed("S01", False)
            assert delivered(project, tmp_path / "hidden") == ["第0句", "第2句"]
        if before != "nobody left":
            stack.push(DeleteSubtitleTracksCommand(project, ["S01"], page))
        everyone = [cue.text for cue in project.cues]
        assert delivered(project, tmp_path / "before") == everyone
        person, command = bunny_readback.assign(page, project.cues[-1], "嘉宾")
        stack.push(command)
        assert person.name == "嘉宾" and project.cues[-1].speaker_id == person.id
        assert person.id not in page.timeline.hidden_speakers                          # 時間軸上的眼睛是開著的
        assert delivered(project, tmp_path / "after") == everyone
