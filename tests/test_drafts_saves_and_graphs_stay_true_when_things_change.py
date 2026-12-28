"""自動保存的檔案被清掉、草稿剛救回來、片段只有部分字有時間、影片換成比較短的：存下來與畫面上的都還是真的。"""
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from tests.test_editor_draft_file_is_never_lost_or_revived import drafts, saved  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import needs_ffmpeg
from tests.test_keyframe_motion_phase3 import graph_panel, keyed_panel, movie, studio_masks  # noqa: F401  (fixtures)
from tests.test_locks_hold_for_every_edit import app, project, second_track  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for


# ---- 自動保存 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("problem", ["", "gone", "replaced"])
def test_an_autosave_is_whole_again_after_its_file_was_removed(app, tmp_path, monkeypatch, problem):  # noqa: F811
    """平常只寫有改到的部分。底下那份完整的檔案不見或被換掉時，下一次要整份重寫，否則當掉後什麼都救不回來。"""
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    monkeypatch.setattr(sp, "studio_data_root", lambda *_args: tmp_path / "data")
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=400_000), cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, f"第{n}句") for n in range(300)])
    p.validate()
    store = StudioRevisionStore(p)
    state_for(p).subscribe(store.consume)
    keep = lambda number: sp.save_autosave_revision(store.refresh_persistence(number), tmp_path / "a.2byteproj", tmp_path / "auto", session_id="s")[0]
    path = keep(1)
    if problem == "gone":
        path.unlink()
    elif problem == "replaced":
        path.write_text("{}", "utf-8")
    SetCueFieldsCommand(p, "c7", {"text": "剛剛改的"}, "字幕").redo()
    assert keep(2) == path
    texts = {cue.id: cue.text for cue in load_project(path).cues}
    assert len(texts) == 300 and texts["c7"] == "剛剛改的" and texts["c299"] == "第299句"


# ---- 打到一半的草稿 ----------------------------------------------------------------------------------------------

def test_a_rescued_draft_is_replaced_by_the_new_one_and_not_offered_twice(app, drafts, monkeypatch):  # noqa: F811
    """救回草稿後繼續打字：新的草稿寫好了，舊的那份就要刪掉，不然下次又問一次；保存次序要往前走。"""
    from PySide6.QtWidgets import QPlainTextEdit
    from tests.test_editor_draft_file_is_never_lost_or_revived import target
    from twobyteasr.projects import editor_recovery
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("c", 0, 1000, "原句")])
    p.project_id = "p"
    p.validate()
    page = QWidget()
    page.project, page.project_path, page.selected_cue_id = p, "/工程/a.2byteproj", None
    page._cue_lookup = {cue.id: cue for cue in p.cues}
    page.subtitle_edit_input, page._canvas_editor, page._caption_draft = QPlainTextEdit(page), None, None
    page._autosave_worker_running, page._autosave_generation, asked = False, 5, []
    recovery = page._draft_recovery = editor_recovery.DraftRecovery(page)

    def worker(generation, draft_only=False):
        asked.append(generation)
        recovery.persist(recovery.snapshot(), "auto.2byteproj")

    def opened(key, layer):
        page.selected_cue_id, page._canvas_editor = key, page.subtitle_edit_input
        page._caption_draft = SimpleNamespace(target=target(key, layer), before="原句")
        page.subtitle_edit_input.setPlainText("原句")
        recovery.changed()
    page._start_autosave_worker, page._open_caption_editor, page.select_cue = worker, opened, lambda key: None
    saved(drafts, "one")
    row, = editor_recovery.candidates("p")
    assert editor_recovery.restore_into_editor(page, row) and Path(row["_file"]).is_file()
    page.subtitle_edit_input.setPlainText("改到一半的句子又多了")
    recovery.changed()
    recovery._tick()
    recovery.timer.stop()
    left = editor_recovery.candidates("p")
    assert [item["text"] for item in left] == ["改到一半的句子又多了"] and not Path(row["_file"]).exists()
    assert asked == [6]


# ---- 字的時間 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("precision, expected", [("segment_onset", ["see", "you"]), ("estimated", []), ("shared_segment", []), ("row_start", [])])
def test_a_guessed_start_is_never_used_as_the_time_of_a_word(precision, expected):
    """下載字幕裡有的起點是推算的：不能當成量到的逐字時間，寧可退回整句。"""
    from twobyteasr.timeline.link_timing import onset_words
    anchors = [dict(char_start=0, char_end=3, start_ms=1000, precision="segment_onset"), dict(char_start=4, char_end=7, start_ms=1500, precision=precision)]
    assert [word["text"] for word in onset_words("see you", anchors, 1000, 2000, "r")] == expected


def test_a_pause_added_to_a_line_reaches_its_final_text_too(monkeypatch):
    """補上停頓空格時，最後要用的文字也要跟著改；使用者另外定稿過的不動。"""
    from tests.test_each_syllable_lights_when_it_is_sung import SNAPSHOT, answering
    from twobyteasr.subtitle_rules import pause_marks as pm
    from tests.test_each_syllable_lights_when_it_is_sung import pm as same
    assert same is pm
    rows = [SimpleNamespace(segment_id=n, text="今天天氣很好我們出去走走吧", final_text=final, start=n * 5., end=n * 5. + 4, speaker="S1", words=[], moss_text="", firered_text="", qwen_asr_text="") for n, final in enumerate(("今天天氣很好我們出去走走吧", "另外定稿的一句"))]
    made = pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(lambda lines: [dict(id=row["id"], text=row["text"].replace("很好我們", "很好，我們")) for row in lines]))
    assert "今天天氣很好 我們出去走走吧" == made[0].text == made[0].final_text
    assert made[1].text == made[0].text and made[1].final_text == "另外定稿的一句" and rows[0].final_text == "今天天氣很好我們出去走走吧"


# ---- 刪除、快取、讀聲音 ------------------------------------------------------------------------------------------

def test_delete_removes_the_picture_that_is_selected_and_not_a_caption(project):  # noqa: F811
    from twobyteasr.timeline.studio_track_delete import delete_current
    page, asked = QWidget(), []
    page.project, page.undo_stack, page.save_state = project, QUndoStack(page), QLabel(page)
    page._changed = page._refresh = page._seek = lambda *_args, **_more: None
    page._editing_has_focus = lambda: False
    page.cue_controller = SimpleNamespace(delete_current=lambda: asked.append("caption"))
    first, second = second_track(project).clips
    page.timeline = SimpleNamespace(playhead_ms=0, selected_segment_id="", selected_track_id="", hasFocus=lambda: True, selected_gap=None, selected_track_header=None, selected_segment_ids=set(), selected_video_clip_id=first.id,
                                    refresh_media_graph=lambda: None, set_playhead=lambda _at: None, update=lambda: None)
    captions = [cue.id for cue in project.cues]
    delete_current(page)
    assert [clip.id for clip in second_track(project).clips] == [second.id] and [cue.id for cue in project.cues] == captions and asked == []
    page.timeline.selected_video_clip_id = "已經不在了"
    delete_current(page)
    assert asked == ["caption"] and len(second_track(project).clips) == 1


@needs_ffmpeg
def test_preparing_sound_that_is_no_longer_wanted_stops_and_leaves_no_files(tmp_path, monkeypatch):
    """播放位置已經跳走：準備到一半的聲音要停下來，暫存資料夾也要刪掉。"""
    import shutil
    import subprocess
    import tempfile
    from twobyteasr.playback.rolling_audio_cache import prepare_audio
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    sound = str(tmp_path / "sound.mkv")
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "sine=sample_rate=48000:duration=6", "-c:a", "aac", "-ac", "2", sound], check=True, timeout=60)
    left = lambda: list((tmp_path / "temp").iterdir())

    class After(Event):
        """問到第幾次時改變主意。"""
        asked = 0

        def is_set(self):
            self.asked += 1
            return self.asked > self.limit
    for limit in (0, 1, 40):
        wanted = After()
        wanted.limit = limit
        with pytest.raises(InterruptedError):
            prepare_audio(((sound, 0, 0, 5000),), wanted)
        assert left() == [], limit
        assert wanted.asked == limit + 1, "知道不要了就馬上停"
    ready = prepare_audio(((sound, 0, 0, 5000),), Event())
    assert len(left()) == 1 and len(ready.spans) == 1
    ready.directory.cleanup()
    assert left() == []


# ---- 速度圖 ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("side, percent", [
    ("out", 60), ("in", 60),
])
@pytest.mark.xfail(strict=True, reason="產品缺陷：只調一端的緩動時，速度圖在另一端顯示 0，那裡其實最快")
def test_the_speed_graph_shows_the_speed_at_the_end_that_was_not_eased(graph_panel, side, percent):  # noqa: F811
    """直線的一段只在一端加緩動：另一端的速度把手要在曲線上，也就是緊鄰那一刻的速度。"""
    from twobyteasr.studio.keyframe_graph import speed_at
    from twobyteasr.timeline import easing
    _page, panel, clip = graph_panel
    curve = getattr(easing, f"with_{side}")("linear", percent)
    clip.effects = dict(clip.effects, video_keyframes={"rotation": [[0, 0., curve], [400, 90., "linear"]]})
    panel.invalidate()
    index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == "rotation")
    panel.selector.setCurrentIndex(index)
    QApplication.processEvents()
    plot, lane = panel.curve, panel.rows[index]
    points = plot.shown_points(lane)
    other, just_inside = (1., 399.9) if side == "out" else (0., .1)
    assert speed_at(points, just_inside) > 300
    assert plot.speed_level(lane, 0, other) == pytest.approx(speed_at(points, just_inside), rel=.02)
