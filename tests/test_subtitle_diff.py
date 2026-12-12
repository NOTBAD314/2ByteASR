"""External subtitle diff / merge and the retime window (2026-12-09)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_diff as sd
from twobyteasr.subtitle_rules import subtitle_sync as ss
from twobyteasr.timeline.studio_commands import ReplaceCuesCommand

TEXTS = ["大家好", "今天我们打第三章", "这个Boss很难", "注意左边", "好险", "终于过了", "下次见"]
STARTS = [1000, 3500, 7200, 9000, 13800, 16000, 21000]
ENDS = [2800, 6500, 8600, 12500, 15200, 19800, 23000]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_project():
    cues = [StudioCue(f"c{index}", STARTS[index], ENDS[index], text, speaker_id="T1")
            for index, text in enumerate(TEXTS)]
    cues.append(StudioCue("other", 1500, 2500, "别的轨道", speaker_id="T2"))
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=60_000), cues=cues,
                              speakers=[StudioSpeaker("T1", "中文"), StudioSpeaker("T2", "备注")])
    project.validate()
    return project


def external_lines(shift=0):
    rows = []
    for index, text in enumerate(TEXTS):
        start, end = STARTS[index], ENDS[index]
        if text == "这个Boss很难":
            text = "这个 Boss 好难"                            # text only
        if text == "注意左边":
            start, end = start + 400, end + 300                # time only
        if text == "好险":
            text, start = "好险啊", start - 250                # both
        if text == "终于过了":
            continue                                           # deleted in external
        rows.append(sd.Line(start + shift, end + shift, text))
    rows.append(sd.Line(24_500 + shift, 25_500 + shift, "（掌声）"))   # added
    return rows


def test_align_classifies_every_kind():
    project = make_project()
    current = [sd.Line(c.start_ms, c.end_ms, c.text, c.id) for c in project.cues if c.speaker_id == "T1"]
    items = sd.align(current, external_lines())
    kinds = {(item.current.text if item.current else item.external.text): item.kind for item in items}
    assert kinds["大家好"] == sd.SAME and kinds["今天我们打第三章"] == sd.SAME
    assert kinds["这个Boss很难"] == sd.TEXT
    assert kinds["注意左边"] == sd.TIME
    assert kinds["好险"] == sd.BOTH
    assert kinds["终于过了"] == sd.DELETED
    assert kinds["（掌声）"] == sd.ADDED
    time_item = next(item for item in items if item.kind == sd.TIME)
    assert (time_item.start_delta, time_item.end_delta) == (400, 300)
    assert sd.seconds_delta(400) == "+0.400 s" and sd.seconds_delta(-250) == "−0.250 s"
    old, new = sd.char_diff_html("这个Boss很难", "这个 Boss 好难")
    assert "line-through" in old and "很" in old and "好" in new and "font-weight:600" in new


def test_one_inserted_line_does_not_shift_later_pairs():
    words = ["开场", "打招呼", "第三章", "补给", "左边有怪", "回血", "大招", "差一点", "再来", "过了",
             "看弹幕", "谢谢礼物", "下一关", "存档", "Boss", "二阶段", "躲开", "赢了", "结算", "下播"]
    current = [sd.Line(i * 2000, i * 2000 + 1500, words[i], f"c{i}") for i in range(20)]
    external = list(current[:5]) + [sd.Line(10_100, 10_900, "插入的一句")] + [
        sd.Line(l.start_ms + 2000, l.end_ms + 2000, l.text) for l in current[5:]]
    items = sd.align(current, [sd.Line(l.start_ms, l.end_ms, l.text) for l in external], window_ms=8000)
    assert sum(item.kind == sd.ADDED for item in items) == 1
    assert all(item.kind in (sd.SAME, sd.TIME, sd.ADDED) for item in items)
    assert sum(item.kind == sd.TIME for item in items) == 15


def test_dialog_presyncs_filters_accepts_and_undoes_in_one_step(app):
    from twobyteasr.studio.subtitle_diff_ui import FILTERS, SubtitleDiffDialog
    project = make_project()
    before = [(c.id, c.start_ms, c.end_ms, c.text) for c in project.cues]
    stack = QUndoStack()
    pushed = []

    def apply(cues, title):
        command = ReplaceCuesCommand(project, cues, title)
        stack.push(command)
        pushed.append(title)

    # The external file is 3.2 s late overall; pre-sync removes that before comparing.
    dialog = SubtitleDiffDialog(project=project, track_id="T1", external=external_lines(shift=3200),
                                path="ext.srt", apply=apply)
    assert dialog.mapping is not None and abs(dialog.mapping.offset_ms + 3200) <= 60
    counts = sd.counts(dialog.items)
    assert counts[sd.TEXT] == 1 and counts[sd.TIME] == 1 and counts[sd.BOTH] == 1
    assert counts[sd.ADDED] == 1 and counts[sd.DELETED] == 1
    keys = [key for key, _label in FILTERS]
    dialog.filter.setCurrentIndex(keys.index(sd.TIME))
    assert dialog.table.rowCount() == 1 and "起 +0.400 s" in dialog.table.item(0, 3).text()
    dialog.filter.setCurrentIndex(keys.index("changes"))
    assert dialog.table.rowCount() == 5
    dialog.table.item(1, 0).setCheckState(Qt.CheckState.Checked)        # one row (the time change) by hand
    dialog.filter.setCurrentIndex(keys.index(sd.ADDED))
    dialog.accept_visible.click()                                        # a whole kind at once
    dialog.filter.setCurrentIndex(keys.index(sd.DELETED))
    dialog.accept_visible.click()
    dialog.filter.setCurrentIndex(keys.index(sd.TEXT))
    dialog.accept_visible.click()
    dialog.keep_visible.click()                                          # …and back
    assert len(dialog.accepted) == 3
    dialog.apply_button.click()
    assert pushed and stack.count() == 1
    texts = [c.text for c in project.cues if c.speaker_id == "T1"]
    assert "终于过了" not in texts and "（掌声）" in texts and "这个Boss很难" in texts
    assert next(c for c in project.cues if c.id == "c3").start_ms == 9400
    assert next(c for c in project.cues if c.id == "other").text == "别的轨道"
    stack.undo()
    assert [(c.id, c.start_ms, c.end_ms, c.text) for c in project.cues] == before


def test_sync_dialog_two_points_and_offset_apply_as_one_undo_step(app):
    from twobyteasr.studio.subtitle_sync_ui import MODES, SubtitleSyncDialog
    project = make_project()
    before = [(c.id, c.start_ms, c.end_ms) for c in project.cues]
    stack = QUndoStack()

    def apply(cues, title):
        stack.push(ReplaceCuesCommand(project, cues, title))

    dialog = SubtitleSyncDialog(project=project, track_id="T1", apply=apply, playhead=lambda: 30_000)
    keys = [key for key, _label in MODES]
    assert not dialog.apply_button.isEnabled()                          # auto: nothing detected yet
    dialog.mode.setCurrentIndex(keys.index("offset"))
    dialog.offset.setValue(1.5)
    assert dialog.apply_button.isEnabled() and "+1.500" in dialog.preview.text()
    dialog.mode.setCurrentIndex(keys.index("two_point"))
    dialog.offset.setValue(0)
    a, b = dialog.points
    a["target"].setValue(2.0)                                             # first line 1.0 s → 2.0 s
    b["target"].setValue(30.0)                                            # last line 21.0 s → 30.0 s
    mapping = dialog.mapping()
    assert mapping(1000) == 2000 and mapping(21_000) == 30_000
    dialog.apply_button.click()
    assert stack.count() == 1
    moved = {c.id: c for c in project.cues}
    assert moved["c0"].start_ms == 2000 and moved["c6"].start_ms == 30_000
    assert moved["other"].start_ms == 1500                                # other tracks untouched
    stack.undo()
    assert [(c.id, c.start_ms, c.end_ms) for c in project.cues] == before


def test_sync_dialog_auto_detect_uses_the_speech_source(app):
    from twobyteasr.studio.subtitle_sync_ui import SubtitleSyncDialog
    project = make_project()
    track = [(c.start_ms, c.end_ms) for c in project.cues if c.speaker_id == "T1"]
    speech = ss.cue_activity([(s + 700, e + 700) for s, e in track], 1000)
    dialog = SubtitleSyncDialog(project=project, track_id="T1", speech_source=lambda: speech, apply=lambda *_: None)
    dialog._detected(speech, ss.estimate(speech, track, detect_rate=False), "")
    assert dialog.auto_map is not None and abs(dialog.auto_map.offset_ms - 700) <= 60
    assert "往后挪 0.7" in dialog.auto_label.text()
    assert dialog.apply_button.isEnabled()
