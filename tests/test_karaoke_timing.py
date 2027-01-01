"""K-axis (karaoke) timing, ASS \\k export and the K 轴编辑 window (2026-12-09)."""
import os
import re
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import karaoke_timing as kt

TEXT = "きょうはいい天気"
WORDS = [kt.WordTime(0, 4, 100, 900), kt.WordTime(4, 6, 1000, 1400), kt.WordTime(6, 8, 1500, 2300)]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_project(texts=(TEXT, "二つ目の字幕")):
    project = SubtitleProject(
        media=StudioMedia(path="synthetic.mp4", duration_ms=60_000),
        cues=[StudioCue(f"c{i}", 1000 + i * 4000, 3500 + i * 4000, text, speaker_id="S00")
              for i, text in enumerate(texts)],
        speakers=[StudioSpeaker("S00", "主播")])
    project.validate()
    return project


def timed(project, cue_id="c0", split="kana", words=WORDS):
    cue = next(c for c in project.cues if c.id == cue_id)
    cue.transform = dict(cue.transform, karaoke=kt.realign(project, cue, split, words=words))
    return cue


def test_split_modes_keep_punctuation_with_a_letter():
    pieces = lambda text, mode: [text[a:b] for a, b in kt.split_units(text, mode)]   # noqa: E731
    assert pieces("シャッター、ちょっと！", "char") == ["シ", "ャ", "ッ", "タ", "ー、", "ち", "ょ", "っ", "と！"]
    assert pieces("シャッター、ちょっと！", "kana") == ["シャ", "ッ", "タ", "ー、", "ちょ", "っ", "と！"]
    assert pieces("「我爱你」 I love you", "char") == ["「我", "爱", "你」 ", "I ", "love ", "you"]
    assert pieces("karaoke singing tonight", "syllable") == ["ka", "rao", "ke ", "sin", "ging ", "to", "night"]
    for mode in kt.SPLIT_MODES:
        spans = kt.split_units("こんにちは、world!", mode)
        assert spans[0][0] == 0 and spans[-1][1] == len("こんにちは、world!")
        assert all(a[1] == b[0] for a, b in zip(spans, spans[1:]))


def test_measure_spreads_words_and_falls_back_to_even():
    spans = kt.split_units(TEXT, "kana")
    marks, source = kt.measure(TEXT, spans, 2500, WORDS)
    assert source == "words"
    # きょ う は (word 0, 100–900 ms, 4 letters: 2 / 1 / 1), いい (1000–1400), 天気 (1500–2300).
    assert marks == [100, 500, 700, 1000, 1200, 1500, 1900, 2300]
    marks, source = kt.measure(TEXT, spans, 2500, [kt.WordTime(4, 6, 1000, 1400)])
    assert source == "words" and marks[3:6] == [1000, 1200, 1400]        # neighbours share the rest
    assert marks[0] == 0 and marks[-1] == 2500
    marks, source = kt.measure(TEXT, spans, 2500, ())
    assert source == "even" and marks[0] == 0 and marks[-1] == 2500
    assert all(b - a >= kt.MIN_UNIT_MS for a, b in zip(marks, marks[1:]))


def test_status_rescale_and_drag():
    project = make_project()
    cue = timed(project)
    assert kt.status(cue) == "ok" and kt.status(project.cues[1]) == "none"
    cue.end_ms += 500
    assert kt.status(cue) == "duration_changed"
    scaled = kt.rescale(kt.timing_of(cue), cue.end_ms - cue.start_ms)
    assert scaled["marks"][-1] == round(2300 * 3000 / 2500) and scaled["duration_ms"] == 3000
    cue.end_ms -= 500
    cue.text = TEXT + "ね"
    assert kt.status(cue) == "text_changed"
    marks = [0, 100, 200, 300]
    assert kt.drag(marks, 1, 250, 400) == [0, 190, 200, 300]
    assert kt.drag(marks, 3, 999, 400) == [0, 100, 200, 400]
    assert kt.drag(marks, 0, -50, 400) == [0, 100, 200, 300]


def test_ass_tags_line_breaks_and_lyrics_words():
    timing = kt.realign(None, SimpleNamespace(text=TEXT, start_ms=0, end_ms=2500, transform={}), "kana", words=WORDS)
    tagged = kt.karaoke_ass_text(timing, "kf")
    assert tagged.startswith("{\\k10}{\\kf40}きょ{\\kf20}う")
    assert sum(cs for _tag, cs, _text in kt.ass_karaoke_units(tagged)) == 230
    assert kt.karaoke_ass_text(timing, "ko", shown_text="きょうはい\nい天気").count("\\N") == 1
    assert kt.karaoke_ass_text(timing, "k", shown_text="别的字幕") is None
    with pytest.raises(ValueError):
        kt.karaoke_ass_text(timing, "kx")

    project = make_project(("I love you",))
    from twobyteasr.projects.subtitle_import import IMPORT_KEY
    project.generation_metadata[IMPORT_KEY] = {"cues": {"c0": {"role": "lyrics", "words": [
        {"start_ms": 1100, "end_ms": 1300, "posterior": .9}, {"start_ms": 1400, "end_ms": 2000, "posterior": .9},
        {"start_ms": 2100, "end_ms": 3000, "posterior": .9}]}}}
    words, source = kt.measured_words(project, project.cues[0])
    assert source == "lyrics" and [(w.char_start, w.char_end, w.start_ms) for w in words] == [
        (0, 1, 100), (2, 6, 400), (7, 10, 1100)]


@pytest.mark.parametrize("tag", ["kf", "k", "ko"])
def test_ass_export_writes_karaoke_for_matching_captions_only(tmp_path, tag):
    project = make_project()
    timed(project)
    stale = timed(project, "c1", words=())
    stale.text = "二つ目の字幕（改）"
    artifacts = export.export_subtitle_artifacts(project, tmp_path, "卡拉",
                                                 export.SubtitleExportOptions(frozenset({"ass"}), "combined",
                                                                              karaoke_tag=tag))
    content = artifacts[0].path.read_text(encoding="utf-8")
    dialogues = [line for line in content.splitlines() if line.startswith("Dialogue:")]
    first = next(line for line in dialogues if "きょ" in line)
    units = kt.ass_karaoke_units(first.split(",", 9)[-1])
    assert [u[0] for u in units][1:] == [tag] * 7 and "".join(u[2] for u in units) == TEXT
    assert "\\2c" in first and "\\1c" in first
    second = next(line for line in dialogues if "二つ目" in line)
    assert not re.search(r"\\k[fo]?\d", second)
    plain = export.export_subtitle_artifacts(project, tmp_path / "plain", "卡拉",
                                             export.SubtitleExportOptions(frozenset({"ass"}), "combined"))
    assert not re.search(r"\\k[fo]?\d", plain[0].path.read_text(encoding="utf-8"))


def fake_page(project):
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), timeline=SimpleNamespace(playhead_ms=0),
                           video=SimpleNamespace(_paused=True), _changed=None, seeks=[], toggles=[])
    page._seek = lambda seconds: page.seeks.append(round(seconds * 1000))
    page._toggle_playback = lambda: (page.toggles.append(1), setattr(page.video, "_paused", not page.video._paused))
    return page


def test_editor_drag_preview_save_undo_and_mismatch(app, monkeypatch):
    from twobyteasr.studio import karaoke_editor_ui as ui
    project = make_project()
    monkeypatch.setattr(kt, "recognition_words", lambda _project, _cue: list(WORDS))
    page = fake_page(project)
    dialog = ui.open_karaoke_editor(page, "c0", exec_dialog=False)
    assert dialog.timing["source"] == "words" and dialog.split.currentData() == "char"
    dialog.split_segments.buttons[dialog.split.findData("kana")].click()
    assert len(dialog.timing["spans"]) == 7 and dialog.ass_preview.text().startswith("{\\k10}{\\kf40}きょ")
    dialog.resize(700, 300)
    dialog.show()
    QApplication.processEvents()
    lane = dialog.lane
    x = lane.x_of(lane.marks[1])
    QTest.mousePress(lane, Qt.MouseButton.LeftButton, pos=QPointF(x, lane.height() / 2).toPoint())
    QTest.mouseMove(lane, QPointF(lane.x_of(650), lane.height() / 2).toPoint())
    QTest.mouseRelease(lane, Qt.MouseButton.LeftButton, pos=QPointF(lane.x_of(650), lane.height() / 2).toPoint())
    assert abs(dialog.timing["marks"][1] - 650) <= 10 and dialog.timing["source"] == "manual"
    # Live preview follows the Studio playhead and 播放本句 seeks to the caption.
    page.timeline.playhead_ms = 1000 + 800
    dialog._follow_playhead()
    assert lane.playhead == 800
    dialog.play_button.click()
    assert page.seeks[-1] == 1000 and page.toggles and page.video._paused is False
    page.timeline.playhead_ms = 3600
    dialog._follow_playhead()
    assert page.video._paused is True
    dialog._save()
    assert ui.apply_timing(page, "c0", dialog.result)
    saved = kt.timing_of(project.cues[0])
    assert saved["split"] == "kana" and saved["source"] == "manual" and kt.status(project.cues[0]) == "ok"
    page.undo_stack.undo()
    assert kt.timing_of(project.cues[0]) is None
    page.undo_stack.redo()
    assert kt.status(project.cues[0]) == "ok"

    project.cues[0].text = TEXT + "ね"
    second = ui.open_karaoke_editor(page, "c0", exec_dialog=False)
    assert not second.warning.isHidden() or second.warning.text()
    assert "不匹配" in second.warning.text() and second.timing["text"] == TEXT + "ね"
    second._clear()
    assert second.cleared
    assert ui.apply_timing(page, "c0", None) and kt.timing_of(project.cues[0]) is None
    dialog.close()
    second.close()


def test_cue_menu_offers_the_editor(app):
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio.studio_translation_edit import build_cue_list_menu
    project = make_project()
    page = fake_page(project)
    menu = QMenu()
    build_cue_list_menu(page, menu, "c0")
    assert "K 轴编辑…" in [action.text() for action in menu.actions()]
    timed(project).text = "改过"
    menu = QMenu()
    build_cue_list_menu(page, menu, "c0")
    assert "K 轴编辑（需重新对齐）…" in [action.text() for action in menu.actions()]


def test_real_worker_process_receives_jianying_and_karaoke_choices(tmp_path):
    """The export runs in a worker process; both new choices must reach it (found in the real-window check)."""
    import psutil
    from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
    from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
    from twobyteasr.subtitle_rules import subtitle_translation as st
    project = make_project()
    timed(project)

    class Provider:
        provider_id = model = "stand-in"

        def structured_complete(self, messages, schema, **kwargs):
            import json
            payload = json.loads(messages[-1]["content"])
            return {"items": [{"id": line["id"], "translation": "译" + line["id"]}
                              for line in payload["lines"] if line["translate"]]}
    st.apply_translation_result(project, st.translate(project, ["c0", "c1"], Provider(), target="zh-Hans"))
    task = SubtitleExportTask(SubtitleSnapshot.capture(project), tmp_path, "worker", frozenset({"ass", "jianying"}), (),
                              "combined", True, export.export_subtitle_artifacts, export.export_language_layers,
                              jianying_mode="bilingual", karaoke_tag="ko")
    task.start()
    assert task.done.wait(60), task.details
    assert task.error is None, task.details
    assert not psutil.pid_exists(task.worker_pid)
    files = {a.format: a.path for a in task.artifacts}
    assert r"{\ko" in files["ass"].read_text(encoding="utf-8")
    from twobyteasr.exports import subtitle_formats_extra as extra
    assert {row.track for row in extra.parse_jianying(files["jianying"].read_text(encoding="utf-8"))} == {"原文", "译文"}
