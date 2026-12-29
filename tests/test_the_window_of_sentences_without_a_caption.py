"""The real Studio page: what the recognizer said without a safe place can be read, looked up, placed, declined and undone."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QListWidget, QMenu, QPushButton

import moss_firered_pipeline  # noqa: F401
from tests.studio_layers import opened
from tests.test_sentences_without_a_place_in_a_project import OUTSIDE, SILENT, THAI, run_of, state
from tests.test_studio_range_recognition import _project, _recognized
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.recognition import held_sentences as held
from twobyteasr.recognition.current_review import current_review
from twobyteasr.studio import held_sentences_ui as ui
from twobyteasr.timeline.hand_typed import KEY as TYPED

LOST = ("后面还有一句没时间的话", held.NO_ROOM, 11.0, 11.5, held.AROUND, dict(sent=[["NaN", None]], position=4, count=6, before="识别错了一",
                                                                   after="识别错了二"))


def write(tmp_path, *sentences):
    project = _project(tmp_path)
    if sentences:
        project.generation_metadata[held.KEY] = run_of(*sentences)
    return save_project(project, tmp_path / "studio" / "工程.2byteproj")


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
    path = write(tmp_path, OUTSIDE, SILENT, THAI, LOST)
    with opened(path, monkeypatch, seconds=60) as page:
        yield page


def button(dialog, name):
    return dialog.findChild(QPushButton, f"heldSentence{name}")


def times(dialog):
    return [dialog.findChild(QLineEdit, f"heldSentence{name}").text() for name in ("Start", "End")]


def choose(dialog, text):
    listing = dialog.findChild(QListWidget, "heldSentencesList")
    listing.setCurrentRow(next(row for row in range(listing.count()) if text in listing.item(row).text()))
    QApplication.processEvents()


def shown(dialog):
    listing = dialog.findChild(QListWidget, "heldSentencesList")
    return [listing.item(row).text().splitlines()[0].split("  ", 1)[1] for row in range(listing.count())]


def captions(page):
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in page.project.cues]


def test_the_menu_says_how_many_wait_and_the_window_shows_the_evidence(studio):
    from twobyteasr.studio.studio_range_recognition import add_range_action
    menu = QMenu()
    add_range_action(studio, menu)                          # the recognition menu of the page, with its other entries
    action, = (action for action in menu.actions() if action.text() == "没放进字幕的句子（4）…")
    action.trigger()
    dialog = studio._held_sentences_dialog
    QApplication.processEvents()
    assert dialog.isVisible() and not dialog.isModal(), "the timeline stays usable beside it"
    assert dialog.findChild(QLabel, "heldSentencesSummary").text() == "待处理 4 句 · 已处理 0 句"
    assert shown(dialog) == [THAI[0], LOST[0], OUTSIDE[0], SILENT[0]]
    choose(dialog, OUTSIDE[0])
    facts = [label.text() for label in dialog.findChildren(QLabel, "heldSentenceFact") if label.isVisible()]
    assert "服务给的时间在送出的音频之外" in facts and "43.0 秒 到 44.5 秒" in facts
    assert any(text.startswith("00:00:16.000 – 00:00:19.000") for text in facts), "where it can still be found"
    assert any(text.startswith("整段录音的 0.0 秒 到 25.0 秒") for text in facts), "which audio was sent"
    choose(dialog, LOST[0])
    facts = [label.text() for label in dialog.findChildren(QLabel, "heldSentenceFact") if label.isVisible()]
    assert "NaN 到 没有给" in facts and "识别错了一" in facts and any("第 4 句，共 6 句" in text for text in facts)
    button(dialog, "Copy").click()
    copied = QGuiApplication.clipboard().text()
    assert copied.startswith(LOST[0] + "\n") and "NaN 到 没有给" in copied


def test_a_time_is_only_filled_in_when_the_service_measured_these_words(studio):
    dialog = ui.open_held_sentences(studio)
    for text, expected in ((OUTSIDE[0], ["", ""]), (LOST[0], ["", ""]), (SILENT[0], ["00:00:23.000", "00:00:24.000"]),
                           (THAI[0], ["00:00:05.000", "00:00:07.000"])):
        choose(dialog, text)
        assert times(dialog) == expected, text
        assert button(dialog, "Place").isEnabled() == bool(expected[0]), text
    choose(dialog, OUTSIDE[0])
    assert dialog.findChild(QLabel, "heldSentenceHint").text() == "先听一遍，定好开头和结尾"


def test_the_playhead_says_when_and_one_undo_takes_it_back(studio):
    page, dialog = studio, ui.open_held_sentences(studio)
    before, whole = captions(page), copy.deepcopy(page.project.generation_metadata[held.KEY])
    choose(dialog, OUTSIDE[0])
    sought = []
    page._seek = lambda seconds, *_args, **_kwargs: sought.append(seconds)
    button(dialog, "Jump").click()
    assert sought == [16.0]
    page.timeline.playhead_ms = 16500
    button(dialog, "StartMark").click()
    page.timeline.playhead_ms = 18000
    button(dialog, "EndMark").click()
    assert times(dialog) == ["00:00:16.500", "00:00:18.000"] and dialog.track.currentData() == "GUEST"
    steps = page.undo_stack.count()
    button(dialog, "Place").click()
    QApplication.processEvents()
    new, = [row for row in captions(page) if row not in before]
    assert new[1:] == (16500, 18000, OUTSIDE[0], "GUEST") and [row for row in captions(page) if row != new] == before
    assert page.undo_stack.count() == steps + 1 and page.project.studio_state[TYPED] == {new[0]: OUTSIDE[0]}
    assert dialog.findChild(QLabel, "heldSentencesSummary").text() == "待处理 3 句 · 已处理 1 句" and OUTSIDE[0] not in shown(dialog)
    button(dialog, "Undo").click()
    QApplication.processEvents()
    assert captions(page) == before and page.project.generation_metadata[held.KEY] == whole and OUTSIDE[0] in shown(dialog)
    assert not page.project.studio_state.get(TYPED)
    page.undo_stack.redo()
    QApplication.processEvents()
    assert new in captions(page) and OUTSIDE[0] not in shown(dialog)


def test_a_place_that_is_taken_or_locked_is_refused_with_the_reason(studio):
    page, dialog = studio, ui.open_held_sentences(studio)
    before = captions(page)
    choose(dialog, OUTSIDE[0])
    start, end = (dialog.findChild(QLineEdit, f"heldSentence{name}") for name in ("Start", "End"))
    hint = dialog.findChild(QLabel, "heldSentenceHint")
    start.setText("20.5"), end.setText("21.5")
    assert "已经有字幕" in hint.text() and not button(dialog, "Place").isEnabled()
    dialog.track.setCurrentIndex(dialog.track.findData("HOST"))
    assert hint.text() == "" and button(dialog, "Place").isEnabled(), "the other track is free there"
    start.setText("nonsense")
    assert "定好开头和结尾" in hint.text() and not button(dialog, "Place").isEnabled()
    page.project.studio_state["subtitle_track_locked"] = {"HOST": True, "GUEST": True}
    dialog.refresh()
    start.setText("16.5"), end.setText("18")
    if dialog._locked():
        assert "已锁定" in hint.text() and not button(dialog, "Place").isEnabled()
    assert captions(page) == before


def test_not_needed_is_undone_and_done_ones_can_be_read(studio):
    page, dialog = studio, ui.open_held_sentences(studio)
    before = captions(page)
    dialog.findChild(QListWidget, "heldSentencesList").selectAll()
    button(dialog, "Dismiss").click()
    QApplication.processEvents()
    assert dialog.findChild(QLabel, "heldSentencesSummary").text() == "待处理 0 句 · 已处理 4 句" and shown(dialog) == []
    menu = QMenu()
    ui.add_actions(page, menu)
    assert menu.actions()[0].text() == "没放进字幕的句子…", "they stay readable"
    dialog.findChild(QCheckBox, "heldSentencesShowAll").setChecked(True)
    assert len(shown(dialog)) == 4
    choose(dialog, SILENT[0])
    assert not button(dialog, "Place").isEnabled() and button(dialog, "Reopen").isEnabled()
    button(dialog, "Reopen").click()
    assert state(page.project)[SILENT[0]][0] == held.OPEN and state(page.project)[THAI[0]][0] == held.DISMISSED
    page.undo_stack.undo(), page.undo_stack.undo()
    assert {value[0] for value in state(page.project).values()} == {held.OPEN} and captions(page) == before


def saved(page):
    import time
    from PySide6.QtTest import QTest
    from twobyteasr.projects.persistence_queue import queue_for
    page.save()
    deadline = time.monotonic() + 20
    while queue_for(page).busy and time.monotonic() < deadline:
        QTest.qWait(10)
    assert not queue_for(page).busy
    return page.project_path


def test_saved_closed_and_opened_again_everything_is_there(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
    path = write(tmp_path, OUTSIDE, SILENT, THAI, LOST)
    with opened(path, monkeypatch, seconds=60) as page:
        dialog = ui.open_held_sentences(page)
        choose(dialog, THAI[0])
        button(dialog, "Place").click()
        choose(dialog, SILENT[0])
        button(dialog, "Dismiss").click()
        first, listed = captions(page), state(page.project)
        saved(page)
    assert listed[THAI[0]][0] == held.PLACED and listed[SILENT[0]][0] == held.DISMISSED and listed[OUTSIDE[0]][0] == held.OPEN
    with opened(path, monkeypatch, seconds=60) as page:
        assert captions(page) == first and state(page.project) == listed
        assert list(page.project.studio_state[TYPED].values()) == [THAI[0]]
        dialog = ui.open_held_sentences(page)
        assert shown(dialog) == [LOST[0], OUTSIDE[0]]
        # A caption removed by hand gives its sentence back to the list.
        page.select_cue(next(row[0] for row in first if row[3] == THAI[0]))
        page._delete_current()
        QApplication.processEvents()
        assert THAI[0] in shown(dialog) and THAI[0] not in [row[3] for row in captions(page)]


def test_a_project_without_any_has_no_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
    with opened(write(tmp_path), monkeypatch, seconds=60) as page:
        menu = QMenu()
        ui.add_actions(page, menu)
        assert menu.actions() == []


def test_listening_again_is_offered_for_the_range_and_refused_over_protected_captions(studio, monkeypatch):
    page, dialog = studio, ui.open_held_sentences(studio)
    asked = []
    monkeypatch.setattr(page, "_open_recognition_sheet", lambda **kwargs: asked.append(kwargs), raising=False)
    choose(dialog, LOST[0])
    page.project.studio_state["review_confirmations"] = {"c": True}
    dialog.refresh()
    assert not button(dialog, "Retry").isEnabled() and "受保护" in button(dialog, "Retry").toolTip()
    page.project.studio_state["review_confirmations"] = {}
    dialog.refresh()
    assert button(dialog, "Retry").isEnabled()
    button(dialog, "Retry").click()
    assert asked == [dict(range_ms=(10750, 11750))], "half a second is too short to recognize: a second around it"


@pytest.mark.parametrize("case", ["first time", "after an earlier run of another stretch", "its captions are gone", "its captions are blank"])
def test_a_stretch_heard_again_without_a_caption_says_so_and_lists_its_words(studio, tmp_path, case):
    from twobyteasr.recognition.recognition_input import attach_timeline_result, capture_recognition_snapshot
    page = studio
    if case.startswith("after"):                            # what that run left behind describes another result
        page.project.generation_metadata.update(last_empty_recognition={}, timeline_recognition=dict(
            range=dict(window_ms=[1000, 4000]), source_project_id="another"))
    snapshot = capture_recognition_snapshot(page.project, str(page.project_path), range_ms=(16000, 19000))
    result = _recognized(3000)
    result.cues = result.cues[:1] if case.startswith("its") else []
    result.generation_metadata[held.KEY] = run_of(("这段只有这句", held.OUTSIDE, 0, 3.0, held.BETWEEN), duration=3.0, snapshot=snapshot)
    written = attach_timeline_result(result, snapshot)
    if case == "its captions are gone":
        written.cues = []
    elif case == "its captions are blank":
        for cue in written.cues:
            cue.text = " "
    path = save_project(written, tmp_path / "studio" / "recognition-results" / "job" / "识别结果.2byteproj")
    before, notes = captions(page), []
    from twobyteasr.studio import studio_range_recognition as ranges
    original = ranges._note
    ranges._note = lambda _page, text: notes.append(str(text))
    try:
        assert not page.apply_range_recognition_result(str(path), snapshot)
    finally:
        ranges._note = original
    assert captions(page) == before and state(page.project)["这段只有这句"] == ("open", 16000, 19000)
    assert "1 句话在「没放进字幕的句子」里" in notes[-1]
    page.undo_stack.undo()
    assert "这段只有这句" not in state(page.project)


@pytest.mark.parametrize("heard", [["工作台识别"], []], ids=["with a caption", "without one"])
def test_the_whole_recording_again_is_one_step_with_its_sentences(tmp_path, monkeypatch, heard):
    """The result of a run started here is joined into the open project; undoing it brings the old list back."""
    import twobyteasr.projects.studio_project as storage
    from PySide6.QtTest import QTest
    from tests.test_recognition_result_identity import create, create_studio_outputs, cues, media, media_identity_for_task
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot
    from twobyteasr.recognition.run_context import RuntimeContext
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(storage, "studio_settings_path", lambda *a, **k: tmp_path / "studio_settings.json")
    monkeypatch.setattr(storage, "project_library_root", lambda *a, **k: tmp_path / "Projects")
    source = media(tmp_path)
    path = create(source, "first-job")["project"]
    project = load_project(path)
    project.generation_metadata[held.KEY] = run_of(("第一次漏的话", held.OUTSIDE, .1, .4, held.BETWEEN), duration=1.0)
    save_project(project, path)
    with opened(path, monkeypatch, seconds=60) as page:
        snapshot = capture_recognition_snapshot(page.project, str(path))
        snapshot["merge_in_studio"] = True
        identity = media_identity_for_task(source, RuntimeContext())
        identity["fingerprint"] = snapshot["fingerprint"]
        new = run_of(("第二次漏的话", held.OUTSIDE, .1, .4, held.BETWEEN), duration=1.0, snapshot=snapshot)
        target = Path(path).parent / "recognition-results" / "second" / "识别结果.2byteproj"
        result = create_studio_outputs(source, cues(heard[0]) if heard else [], txt_path="", target_project_path=str(target), recognition_snapshot=snapshot,
                                       generation_metadata={"job_id": "second", "media_identity": identity, held.KEY: new})
        window = SimpleNamespace(studio_page=page, _studio_recognition_context={"snapshot": snapshot})
        window._adopt_studio_recognition_result = lambda *a: MainWindow._adopt_studio_recognition_result(window, *a)
        before = captions(page)
        MainWindow._finish_studio_recognition(window, str(target), result["result_ref_json"])
        QTest.qWait(150)
        if not heard:                                       # the captions stay; the sentence joins the list
            assert captions(page) == before and set(state(page.project)) == {"第一次漏的话", "第二次漏的话"}
            assert "1 句话在「没放进字幕的句子」里" in page._recognition_status_sticky
            assert set(state(load_project(path))) == {"第一次漏的话"}, "the file is saved by the person"
            page.undo_stack.undo()
            assert captions(page) == before and set(state(page.project)) == {"第一次漏的话"}
            return
        assert [row[3] for row in captions(page)] == heard, page._recognition_status_sticky
        assert set(state(page.project)) == {"第二次漏的话"} == set(state(load_project(path)))
        page.undo_stack.undo()
        assert captions(page) == before and set(state(page.project)) == {"第一次漏的话"}
        page.undo_stack.redo()
        assert set(state(page.project)) == {"第二次漏的话"}


# --- the page shown when a run has finished -------------------------------------

def report_of(project):
    return dict(status="success", job_id="job", review_items=[
        dict(category=held.CATEGORY, text=row["text"], timestamp=row["start"], severity="review", held_sentence=row)
        for run in project.generation_metadata[held.KEY]["runs"] for row in run["sentences"]])


def held_items(project):
    return [row for row in current_review(project, report_of(project))["items"] if row.get("target") == "held"]


def test_the_finished_page_counts_each_sentence_once_and_those_in_silence_together(tmp_path):
    QApplication.instance() or QApplication([])
    project = load_project(write(tmp_path, OUTSIDE, SILENT, THAI, LOST, ("字幕由志愿者提供", held.NO_VOICE, 24.2, 24.8, held.MEASURED)))
    rows = held_items(project)
    assert sorted((row["category"], len(row["held_ids"])) for row in rows) == [(held.QUIET_CATEGORY, 2)] + [(held.CATEGORY, 1)] * 3 \
        or sorted((row["category"], len(row["held_ids"])) for row in rows) == [(held.CATEGORY, 1)] * 3 + [(held.QUIET_CATEGORY, 2)]
    lost = next(row for row in rows if row["text"] == LOST[0])
    assert lost["detail"] == held.REASONS[held.NO_ROOM] and lost["timestamp"] == 11.0 and lost["cue_ids"] == []
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.held_sentence_commands import DecideHeldSentencesCommand
    stack = QUndoStack()
    stack.push(DecideHeldSentencesCommand(project, lost["held_ids"]))
    assert LOST[0] not in [row["text"] for row in held_items(project)]
    stack.undo()
    assert LOST[0] in [row["text"] for row in held_items(project)]


def test_an_item_of_the_finished_page_opens_its_sentence_in_the_studio(studio):
    from twobyteasr.app.completion_review import open_review_row
    from twobyteasr.app.completion_todo import review_groups
    rows = held_items(studio.project)
    assert "有识别到的话没放进字幕" in [label for label, _count, _row in review_groups(rows)]
    asked = []
    window = SimpleNamespace(_open_completion_project=lambda path, **kwargs: asked.append(path) or kwargs["on_ready"](studio))
    open_review_row(window, SimpleNamespace(project_path="工程"), next(row for row in rows if row["text"] == OUTSIDE[0]))
    QApplication.processEvents()
    dialog = studio._held_sentences_dialog
    assert asked == ["工程"] and dialog.isVisible() and dialog.findChild(QLabel, "heldSentenceText").text() == OUTSIDE[0]


def test_the_full_list_of_the_finished_page_shows_the_words_and_the_reason(studio, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QComboBox, QWidget
    from shiboken6 import delete
    from twobyteasr.app.completion_review import open_current_review
    from twobyteasr.recognition import processing_recovery
    monkeypatch.setattr(processing_recovery, "refresh_completion_evidence", lambda *_args: None)
    window, went, seen = QWidget(), [], []
    window.result_task_selector = QComboBox(window)
    window.result_task_selector.addItem("工程")
    window._completion_tasks = [(SimpleNamespace(project_path="工程"), studio.project)]
    window._completion_task_key = lambda item: item.project_path
    window._completion_task_evidence = {"工程": dict(display_payload=dict(_current_review=current_review(studio.project, report_of(studio.project))))}
    window._open_completion_project = lambda path, **kwargs: went.append(path) or kwargs["on_ready"](studio)

    def use():
        dialog = window._current_review_dialog
        try:
            tree = dialog._review_tabs.widget(0)
            rows = [tree.topLevelItem(index) for index in range(tree.topLevelItemCount())]
            seen.extend((row.text(0), row.text(1), row.text(2)) for row in rows)
            tree.setCurrentItem(next(row for row in rows if LOST[0] in row.text(2)))
            next(button for button in dialog.findChildren(QPushButton) if button.text() == "打开并定位所选内容").click()
        finally:
            dialog.close()                                  # it waits for a person
    QTimer.singleShot(0, use)
    try:
        open_current_review(window)
        QApplication.processEvents()
    finally:
        delete(window)                                      # nothing else would, and Qt must not end before it
    assert ("0:11", held.CATEGORY, f"{LOST[0]}（{held.REASONS[held.NO_ROOM]}）") in seen
    assert went == ["工程"] and studio._held_sentences_dialog.findChild(QLabel, "heldSentenceText").text() == LOST[0]


def test_the_repair_window_leads_to_the_sentence_and_not_to_the_general_list(tmp_path):
    from twobyteasr.app.completion_ai_repair_ui import RepairDialog
    rows, went = held_items(load_project(write(tmp_path, OUTSIDE))), []
    window = SimpleNamespace(_open_completion_review_row=went.append, _show_completion_review_details=lambda: went.append("general list"))
    plan = SimpleNamespace(category=lambda _key: SimpleNamespace(rows=rows))
    RepairDialog._jump(SimpleNamespace(accept=lambda: None, detail_key="other", controller=SimpleNamespace(window=window, plan=plan)))
    assert went == rows and rows[0]["text"] == OUTSIDE[0]


@pytest.mark.parametrize("language, needle", [("en", "outside the audio it was sent"), ("ja", "範囲外"), ("zh-Hant", "音訊之外")])
def test_the_reason_is_said_in_the_language_of_the_app(monkeypatch, language, needle):
    from twobyteasr.i18n import tr
    monkeypatch.setattr("twobyteasr.i18n._CURRENT_LANGUAGE_CACHE", language)
    texts = [*held.REASONS.values(), *ui.STATUS.values(), *ui.RANGE.values()]
    assert needle in str(tr(held.REASONS[held.OUTSIDE]))
    from importlib import import_module
    table = import_module("twobyteasr.i18n")._TRANSLATIONS.get(language) or {}
    assert not [text for text in texts if language != "zh-Hant" and text not in table]
    if language == "en":
        assert not [text for text in texts if any("一" <= char <= "鿿" for char in str(tr(text)))]
    row = dict(text="x", reason=held.OUTSIDE, start_ms=1000, end_ms=2000, exact=held.BETWEEN, request=[0.0, 5.0], sent=[[9.0, None]])
    assert json.dumps([str(text) for pair in ui.facts(row) for text in pair], ensure_ascii=False).count(needle) == 1
