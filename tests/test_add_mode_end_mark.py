"""添加标点: editors and batch replace see the automatic 、。, one caption's final mark can be deleted (2026-12-13).

User report: under 添加标点 every caption ends with 。 on the picture, but the edit card did
not show it, it could not be deleted, and batch replace found no 。 to replace.
"""
from __future__ import annotations

import os
from time import monotonic

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.subtitle_rules.punctuation_style import (
    NO_END_MARK_KEY, add_pause_punctuation, cue_end_mark, state_value, stored_from_display, style_cues,
)

TEXTS = ["行こう やみたいなの言ってたんで", "そうなんだ", "明日 また来るね", "いいよ"]


# ------------------------------------------------------------------ rules

@pytest.mark.parametrize("manuscript,end_mark,displayed,expected", [
    # Deleting the automatic final mark turns it off for this caption only.
    ("行こう やみたいなの言ってたんで", True, "行こう、やみたいなの言ってたんで", ("行こう やみたいなの言ってたんで", False)),
    # Changing other characters keeps the automatic marks out of the manuscript.
    ("行こう やみたいなの言ってたんで", True, "行こう、よみたいなの言ってたんで。", ("行こう よみたいなの言ってたんで", True)),
    # A deleted automatic comma takes its pause space with it.
    ("行こう やみたいなの言ってたんで", True, "行こうやみたいなの言ってたんで。", ("行こうやみたいなの言ってたんで", True)),
    # Typing the final mark back on turns the automatic one on again; nothing is baked in.
    ("行こう やみたいなの言ってたんで", False, "行こう、やみたいなの言ってたんで。", ("行こう やみたいなの言ってたんで", True)),
    # A caption without its final mark stays without it when other characters change.
    ("そうなんだ", False, "そうなんだよ", ("そうなんだよ", False)),
    ("hello world", True, "hello world", ("hello world", False)),
    ("大家好 今天", True, "大家好，今天！", ("大家好 今天！", True)),
    ("あ い", True, "か、き。", ("か き", True)),
])
def test_displayed_text_goes_back_to_the_manuscript(manuscript, end_mark, displayed, expected):
    assert stored_from_display(manuscript, displayed, end_mark=end_mark) == expected
    text, mark = expected
    assert add_pause_punctuation(text, end_mark=mark).text == displayed


def test_unchanged_display_is_the_same_manuscript():
    shown = add_pause_punctuation("行こう やみたいなの").text
    assert shown == "行こう、やみたいなの。"
    assert stored_from_display("行こう やみたいなの", shown) == ("行こう やみたいなの", True)


def test_trailing_spaces_keep_their_place_after_the_final_mark():
    styled = add_pause_punctuation("好 的\n")
    assert styled.text == "好，的。\n"
    assert styled.text[styled.index_map[3]] == "\n"


def test_only_the_flagged_caption_loses_its_final_mark():
    project = _project()
    project.cues[0].appearance_override[NO_END_MARK_KEY] = True
    shown = [cue.text for cue in style_cues(project, project.cues)]
    assert shown == ["行こう、やみたいなの言ってたんで", "そうなんだ。", "明日、また来るね。", "いいよ。"]
    assert not cue_end_mark(project.cues[0]) and cue_end_mark(project.cues[1])


def test_writing_into_the_manuscript_respects_the_flag():
    from twobyteasr.studio.studio_punctuation import permanent_changes
    project = _project()
    project.cues[1].appearance_override[NO_END_MARK_KEY] = True
    changes = {cue_id: styled for cue_id, _old, styled in permanent_changes(project)}
    assert changes["c1"] == "行こう、やみたいなの言ってたんで。"
    assert "c2" not in changes


def test_commands_store_and_undo_the_flag():
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand, SetCueFieldsCommand
    project = _project()
    stack = QUndoStack()
    stack.push(SetCueFieldsCommand(project, "c1", {"text": project.cues[0].text}, "删句号", end_mark=False))
    assert not cue_end_mark(project.cues[0]) and project.cues[0].text == TEXTS[0]
    stack.undo()
    assert cue_end_mark(project.cues[0])
    stack.push(BatchReplaceTextCommand(project, {"c2": "そうなんだ", "c3": "明日 また来るよ"}, needle="。",
                                       end_marks={"c2": False, "c3": False}))
    assert [cue_end_mark(c) for c in project.cues] == [True, False, False, True]
    assert project.cues[2].text == "明日 また来るよ"
    stack.undo()
    assert all(cue_end_mark(c) for c in project.cues) and project.cues[2].text == TEXTS[2]


def test_saved_flag_survives_reopening_and_reaches_every_export_file(tmp_path):
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.projects.studio_project import load_project
    project = _project(tmp_path)
    project.cues[0].appearance_override[NO_END_MARK_KEY] = True
    saved = load_project(save_project(project, tmp_path / "flag.2byteproj"))
    assert [cue_end_mark(c) for c in saved.cues] == [False, True, True, True]
    assert [c.text for c in saved.cues] == TEXTS
    formats = frozenset({"srt", "ass", "txt", "vtt", "json"})
    artifacts = export_subtitle_artifacts(saved, tmp_path / "out", "字幕", SubtitleExportOptions(formats=formats))
    assert {a.format for a in artifacts} == formats
    for artifact in artifacts:
        body = artifact.path.read_text(encoding="utf-8-sig")
        if artifact.format == "json":
            import json
            body = json.dumps(json.loads(body), ensure_ascii=False)
        assert "行こう、やみたいなの言ってたんで" in body, artifact.format
        assert "行こう、やみたいなの言ってたんで。" not in body, artifact.format
        assert "そうなんだ。" in body and "明日、また来るね。" in body, artifact.format


def test_translations_are_shown_and_found_as_stored():
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.subtitle_rules.punctuation_style import MODE_ADD, style_translation
    from twobyteasr.studio.subtitle_text_targets import displayed_entries, iter_text_entries
    project = _project()
    st.set_manual(project, "c1", "走吧 走吧", target="zh-Hans")
    st.set_manual(project, "c2", "我们 走吧", target="zh-Hans")
    # 添加标点 leaves translations as they are, so their editors already show the picture.
    assert style_translation("我们 走吧", MODE_ADD) == "我们 走吧"
    entries = tuple(iter_text_entries(project, mode="translation"))
    assert sorted(e.text for e in entries) == sorted(["走吧 走吧", "我们 走吧"])
    assert displayed_entries(project, entries) == entries
    both = displayed_entries(project, tuple(iter_text_entries(project, mode="both")))
    assert {e.text for e in both if e.target.layer != "original"} == {"走吧 走吧", "我们 走吧"}
    assert "行こう、やみたいなの言ってたんで。" in {e.text for e in both if e.target.layer == "original"}


# ------------------------------------------------------------------ studio

from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit  # noqa: E402

@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    path = save_project(_project(tmp_path), tmp_path / "studio.2byteproj")
    studio = SubtitleStudioPage()
    studio.resize(1600, 950)
    app.processEvents()
    studio.open_project(path)
    studio.show()  # the list's row editor is open only while visible
    app.processEvents()
    yield studio
    studio.close_page()
    studio.deleteLater()
    app.processEvents()


def test_every_editor_opens_with_the_marks_on_the_picture(app, page):
    cue = page.session.project.cues[0]
    shown = "行こう、やみたいなの言ってたんで。"
    model = page.cue_model
    assert model.original_text(cue) == shown
    index = model.index(model.row_for_cue_id(cue.id), 3)
    assert model.data(index, Qt.ItemDataRole.EditRole) == shown
    page.timeline._open_inline_editor(cue, False, cue.text)
    assert page.timeline._inline_editor.toPlainText() == shown
    page.timeline._cancel_inline_edit()
    assert begin_list_inline_edit(page, cue.id, "original")
    assert page._list_inline_editor.fields["original"].toPlainText() == shown
    page._list_inline_editor.cancel()
    assert page._bind_caption_editor(page._resolve_caption_edit_target(cue.id, "original"))
    assert page.subtitle_edit_input.toPlainText() == shown


def test_caption_card_deletes_one_final_mark_and_undo_brings_it_back(app, page):
    project = page.session.project
    assert page._bind_caption_editor(page._resolve_caption_edit_target("c1", "original"))
    page.subtitle_edit_input.setPlainText("行こう、やみたいなの言ってたんで")
    assert page._submit_caption_draft_impl()
    cue = project.cues[0]
    assert cue.text == TEXTS[0] and not cue_end_mark(cue)
    assert page.cue_model.original_text(cue) == "行こう、やみたいなの言ってたんで"
    assert page.cue_model.original_text(project.cues[1]) == "そうなんだ。"
    page.session.undo_stack.undo()
    assert cue_end_mark(project.cues[0]) and project.cues[0].text == TEXTS[0]


def test_editing_other_characters_keeps_automatic_marks_out_of_the_manuscript(app, page):
    project = page.session.project
    page.cue_controller.timeline_text_edited("c3", False, "明日、また来るよ。")
    assert project.cues[2].text == "明日 また来るよ" and cue_end_mark(project.cues[2])
    assert begin_list_inline_edit(page, "c2", "original")
    page._list_inline_editor.fields["original"].setPlainText("そうなんだ")
    assert page._list_inline_editor.commit(restore_focus=False)
    assert project.cues[1].text == "そうなんだ" and not cue_end_mark(project.cues[1])


def _hear(monkeypatch, heard):
    """Another recognizer heard ``heard`` for c1."""
    from twobyteasr.recognition import asr_source_evidence
    from twobyteasr.subtitle_rules import studio_qc
    from twobyteasr.subtitle_rules.studio_qc import QCCandidate
    monkeypatch.setattr(studio_qc, "review_candidates", lambda project, cue, **_: (
        (QCCandidate(cue.text, ("Current",)), QCCandidate(heard, ("Paraformer",))) if cue.id == "c1"
        else (QCCandidate(cue.text, ("Current",)),)))
    monkeypatch.setattr(asr_source_evidence, "cue_source_hypotheses", lambda project, cue, **_: (
        [dict(model="Paraformer", text=heard, reference="r1", start_ms=cue.start_ms, end_ms=cue.end_ms,
              context_only=False, cue_text_start=0, cue_text_end=len(cue.text), cue_text_length=len(cue.text))]
        if cue.id == "c1" else []))
    return heard


@pytest.fixture
def other_reading(monkeypatch):
    """「ので」 where c1 has 「んで」."""
    return _hear(monkeypatch, "行こう やみたいなの言ってたので")


@pytest.fixture
def reading_across_pause(monkeypatch):
    """「行こうよ」 where c1 has 「行こう や」: the difference holds the pause, a 「、」 on the card."""
    return _hear(monkeypatch, "行こうよみたいなの言ってたんで")


def _open_card(page, cue_id="c1"):
    assert page._bind_caption_editor(page._resolve_caption_edit_target(cue_id, "original"))
    page._refresh_editor_suggestions()
    return page._caption_draft


def test_card_marks_and_applies_another_reading_on_the_shown_text(app, page, other_reading):
    project = page.session.project
    draft = _open_card(page)
    shown = page.subtitle_edit_input.toPlainText()
    assert shown == "行こう、やみたいなの言ってたんで。"
    rows = [row for row in draft.suggestions if row.kind == "model"]
    assert rows, "the other recognizer's reading is not underlined"
    row = rows[0]
    assert shown[row.start:row.end] == row.original and "ん" in row.original
    assert page._apply_editor_suggestion(draft.suggestions.index(row), 0)
    assert page.subtitle_edit_input.toPlainText() == "行こう、やみたいなの言ってたので。"
    QTest.keyClick(page.subtitle_edit_input, Qt.Key.Key_Return)
    app.processEvents()
    assert project.cues[0].text == other_reading and cue_end_mark(project.cues[0])


def test_card_ignore_is_remembered_against_the_manuscript(app, page, other_reading):
    project = page.session.project
    draft = _open_card(page)
    mark = next(n for n, row in enumerate(draft.suggestions) if row.kind == "model")
    page.caption_suggestion_text.selected = (mark, 0)
    page._ignore_editor_suggestion()
    assert not [row for row in draft.suggestions if row.kind == "model"]
    QTest.keyClick(page.subtitle_edit_input, Qt.Key.Key_Return)
    app.processEvents()
    assert project.cues[0].text == "行こう やみたいなの言ってたんで"
    draft = _open_card(page)
    assert page.subtitle_edit_input.toPlainText() == "行こう、やみたいなの言ってたんで。"
    assert not [row for row in draft.suggestions if row.kind == "model"], "the ignored reading came back"
    page._finish_caption_draft()
    # 审核模式 reads the manuscript: the ignore made on the card holds there too.
    from twobyteasr.subtitle_rules import studio_qc
    cue = project.cues[0]
    assert not [row for row in page._review_suggestions_for(cue, studio_qc.review_candidates(project, cue))
                if row.kind == "model"], "审核模式 still offers the ignored reading"


def test_card_marks_and_applies_a_reading_across_the_pause(app, page, reading_across_pause):
    project = page.session.project
    draft = _open_card(page)
    shown = page.subtitle_edit_input.toPlainText()
    rows = [row for row in draft.suggestions if row.kind == "model"]
    assert rows, "the reading across the pause is not underlined"
    row = rows[0]
    assert shown[row.start:row.end] == row.original and "、" in row.original
    assert page._apply_editor_suggestion(draft.suggestions.index(row), 0)
    assert page.subtitle_edit_input.toPlainText() == "行こうよみたいなの言ってたんで。"
    QTest.keyClick(page.subtitle_edit_input, Qt.Key.Key_Return)
    app.processEvents()
    assert project.cues[0].text == reading_across_pause and cue_end_mark(project.cues[0])


def test_card_ignore_across_the_pause_is_remembered(app, page, reading_across_pause):
    project = page.session.project
    draft = _open_card(page)
    mark = next(n for n, row in enumerate(draft.suggestions) if row.kind == "model")
    page.caption_suggestion_text.selected = (mark, 0)
    page._ignore_editor_suggestion()
    QTest.keyClick(page.subtitle_edit_input, Qt.Key.Key_Return)
    app.processEvents()
    assert project.cues[0].text == TEXTS[0]
    draft = _open_card(page)
    assert not [row for row in draft.suggestions if row.kind == "model"], "the ignored reading came back"
    page._finish_caption_draft()
    from twobyteasr.subtitle_rules import studio_qc
    cue = project.cues[0]
    assert not [row for row in page._review_suggestions_for(cue, studio_qc.review_candidates(project, cue))
                if row.kind == "model"], "审核模式 still offers the ignored reading"


def test_timeline_ctrl_enter_splits_the_manuscript_where_the_cursor_is(app, page):
    project = page.session.project
    cue = project.cues[0]
    page.timeline._open_inline_editor(cue, False, cue.text)
    editor = page.timeline._inline_editor
    assert editor.toPlainText() == "行こう、やみたいなの言ってたんで。"
    cursor = editor.textCursor()
    cursor.setPosition(4)  # after the automatic 、
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    plan = page._last_text_split_plan
    assert (plan.left_text.strip(), plan.right_text.strip()) == ("行こう", "やみたいなの言ってたんで"), plan
    # No word times in this project: the menu offers an estimated cut at the cursor.
    menu = page._text_split_menu
    action = next(a for a in menu.actions() if a.text().startswith("仍在这里切"))
    menu.hide()
    action.trigger()
    app.processEvents()
    assert [c.text.strip() for c in project.cues[:2]] == ["行こう", "やみたいなの言ってたんで"]


def test_confirming_unchanged_editors_adds_no_undo_step(app, page):
    project = page.session.project
    cue = project.cues[0]
    before = page.undo_stack.index(), cue.text, dict(cue.appearance_override or {})
    page.timeline._open_inline_editor(cue, False, cue.text)
    QTest.keyClick(page.timeline._inline_editor, Qt.Key.Key_Return)
    app.processEvents()
    assert begin_list_inline_edit(page, cue.id, "original")
    QTest.keyClick(page._list_inline_editor.fields["original"], Qt.Key.Key_Return)
    app.processEvents()
    assert page._bind_caption_editor(page._resolve_caption_edit_target(cue.id, "original"))
    QTest.keyClick(page.subtitle_edit_input, Qt.Key.Key_Return)
    app.processEvents()
    cue = project.cues[0]
    assert (page.undo_stack.index(), cue.text, dict(cue.appearance_override or {})) == before


def test_card_split_cuts_the_manuscript_where_the_cursor_is(app, page):
    project = page.session.project
    page.select_cue("c1")
    page._open_caption_editor("c1", "original")
    page._lock_caption_editor()
    editor = page.subtitle_edit_input
    assert editor.toPlainText() == "行こう、やみたいなの言ってたんで。"
    cursor = editor.textCursor()
    cursor.setPosition(4)  # after the automatic 、
    editor.setTextCursor(cursor)
    assert page._split_caption_at_cursor(), page.subtitle_edit_card.split_status.text()
    assert [c.text.strip() for c in project.cues[:2]] == ["行こう", "やみたいなの言ってたんで"]
    assert editor.toPlainText() == "やみたいなの言ってたんで。"


def test_batch_replace_finds_and_removes_the_automatic_final_marks(app, page):
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    project = page.session.project
    dialog = FindReplaceDialog(page, page)
    try:
        dialog.show()
        app.processEvents()
        dialog.find_edit.setText("。")
        dialog.replace_edit.setText("")
        _await(lambda: not dialog._search_pending and dialog.preview.count() == 4)
        assert dialog.all_button.text() == "替换 4 处"
        QTest.keyClick(dialog.find_edit, Qt.Key.Key_Enter)
        _await(lambda: page.session.undo_stack.count() == 1 and not dialog._search_pending)
        assert [c.text for c in project.cues] == TEXTS
        assert [page.cue_model.original_text(c) for c in project.cues] == [
            "行こう、やみたいなの言ってたんで", "そうなんだ", "明日、また来るね", "いいよ"]
        page.session.undo_stack.undo()
        assert all(cue_end_mark(c) for c in project.cues)
    finally:
        dialog.close()


def test_batch_replace_finds_the_automatic_comma(app, page):
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    project = page.session.project
    dialog = FindReplaceDialog(page, page)
    try:
        dialog.show()
        app.processEvents()
        dialog.find_edit.setText("、")
        dialog.replace_edit.setText("，")
        _await(lambda: not dialog._search_pending and dialog.preview.count() == 2)
        QTest.keyClick(dialog.find_edit, Qt.Key.Key_Enter)
        _await(lambda: page.session.undo_stack.count() == 1 and not dialog._search_pending)
        assert page.cue_model.original_text(project.cues[2]) == "明日，また来るね。"
        assert all(cue_end_mark(c) for c in project.cues)
    finally:
        dialog.close()


# ------------------------------------------------------------------ helpers

def _project(tmp_path=None):
    media = StudioMedia(path=str(tmp_path / "video.mp4") if tmp_path else "video.mp4", duration_ms=60_000)
    project = SubtitleProject(media=media, cues=[
        StudioCue(f"c{i + 1}", i * 3000, i * 3000 + 1500, text, speaker_id="S01") for i, text in enumerate(TEXTS)])
    project.studio_state["punctuation"] = state_value("add")
    project.generation_metadata["language"] = "ja"
    return project


def _await(predicate):
    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        QTest.qWait(10)
    assert predicate()
