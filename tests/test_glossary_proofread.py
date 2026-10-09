"""AI glossary proofreading workspace (2026-10-09, M14).

Terms are organised on the left, real suggestions reviewed on the right, and
only ticked suggestions are written back — as one saved project change the
completion preview, Studio and exports all read.
"""
from __future__ import annotations

import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont, QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr.glossary_proofread import parse_term_lines, window_text  # noqa: E402

APP = QApplication.instance() or QApplication([])


def test_term_lines_accept_canonicals_and_misheard_spellings():
    assert parse_term_lines("CHICHOO\n球球 → CHICHOO\nAutumn、Nobody=nobody\n\nCHICHOO") == [
        (None, "CHICHOO"), ("球球", "CHICHOO"), (None, "Autumn"), ("Nobody", "nobody")]
    assert parse_term_lines("a -> a") == [(None, "a")]
    assert parse_term_lines("  \n ") == []


def test_long_text_keeps_the_changed_span_visible():
    metrics = QFontMetrics(QFont())
    text = "前" * 40 + "CHIOCHOO" + "后" * 40
    start = text.index("CHIOCHOO")
    prefix, middle, suffix = window_text(text, start, start + 8, metrics, 260)
    assert middle == "CHIOCHOO"
    assert prefix.startswith("…") and suffix.endswith("…")
    assert metrics.horizontalAdvance(prefix + middle + suffix) <= 260 + metrics.horizontalAdvance("…")
    assert window_text("短句", 0, 1, metrics, 400) == ("", "短", "句")


def _wait(page, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if page._worker is None:
            for _ in range(5):
                APP.processEvents()
            return True
        time.sleep(0.02)
    return False


def test_added_terms_suggest_untick_and_write_back_only_ticked(tmp_path):
    import subtitle_core as legacy
    from PySide6.QtCore import Qt
    from twobyteasr.glossary_proofread import GlossaryProofreadPage
    from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    path = tmp_path / "proof.2byteproj"
    save_project(SubtitleProject(media=StudioMedia(path=str(tmp_path / "missing.mp4"), duration_ms=6000), cues=[
        StudioCue("c1", 0, 2000, "还是在等autumn出结果"),
        StudioCue("c2", 2000, 4000, "而且CHIOCHOO能奶自己"),
        StudioCue("c3", 4000, 6000, "非常尴尬的一幕")]), path)
    window = SimpleNamespace(studio_page=None, _prepare_glossary_for_task=lambda: True)
    page = GlossaryProofreadPage(window)
    try:
        page.open_task(str(path), load_project(path))
        assert _wait(page)
        assert not page._entries  # nothing selected yet: no guessing
        page.term_input.setPlainText("CHIOCHOO → CHICHOO\nAutumn")
        page.target_combo.setEditText("测试选手")
        page._add_terms()
        assert _wait(page)
        assert any(term.canonical == "CHICHOO" for library in page._snapshot.libraries for term in library.terms)
        names = [page.library_list.item(i).text() for i in range(page.library_list.count())]
        assert names[0] == "测试选手"  # the library added to is selected and listed first
        assert page.library_list.item(0).checkState() == Qt.CheckState.Checked
        suggestions = {entry["after"] for entry in page._entries if entry["kind"] == "hit"}
        assert suggestions == {"还是在等Autumn出结果", "而且CHICHOO能奶自己"}
        assert all(entry["checked"] for entry in page._entries)
        # Untick one: only the ticked change is written back.
        autumn = next(entry for entry in page._entries if "Autumn" in entry["after"])
        autumn["checked"] = False
        page._selection_changed()
        assert page.apply_button.isEnabled() and "1" in page.apply_button.text()
        applied = []
        page.applied.connect(applied.append)
        page._apply()
        assert applied == [str(path)]
        saved = {cue.id: cue.text for cue in load_project(path).cues}
        assert saved == {"c1": "还是在等autumn出结果", "c2": "而且CHICHOO能奶自己", "c3": "非常尴尬的一幕"}
        project = load_project(path)
        assert project.glossary_ids == [page._library_ids[0]]
        receipts = project.generation_metadata.get("glossary_review_jobs") or []
        assert receipts and receipts[-1]["applied_cue_ids"] == ["c2"]
        assert _wait(page)
        assert {entry["after"] for entry in page._entries} == {"还是在等Autumn出结果"}
        assert "已写回 1 处修改" in page.status_label.text()
        assert legacy.glossary_catalog()  # the library persisted in the (isolated) term store
    finally:
        page.shutdown()
        page.deleteLater()
        APP.processEvents()


def test_changed_subtitles_are_never_overwritten_by_a_stale_review(tmp_path):
    from twobyteasr.glossary_proofread import GlossaryProofreadPage
    from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    import subtitle_core as legacy
    legacy.add_learned_mapping("陈旧检查", "CHIOCHOO", "CHICHOO", category="选手 ID", origin="手动")
    identity = next(row["id"] for row in legacy.glossary_catalog() if row["name"] == "陈旧检查")
    path = tmp_path / "stale.2byteproj"
    project = SubtitleProject(media=StudioMedia(path="", duration_ms=2000),
                              cues=[StudioCue("c1", 0, 2000, "而且CHIOCHOO能奶自己")])
    project.glossary_ids = [identity]
    save_project(project, path)
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None, _prepare_glossary_for_task=lambda: True))
    try:
        page.open_task(str(path), load_project(path))
        assert _wait(page)
        assert [entry["after"] for entry in page._entries] == ["而且CHICHOO能奶自己"]
        page._project.cues[0].text = "用户刚刚改过这一句"
        page._apply()
        assert "重新生成建议" in page.status_label.text()
        assert load_project(path).cues[0].text == "而且CHIOCHOO能奶自己"
    finally:
        page.shutdown()
        page.deleteLater()
        APP.processEvents()


def test_rows_show_the_speaker_display_name_and_separate_source_from_review(tmp_path):
    """The proofreading row names the speaker as Studio does (display name
    of the stable identity), and says where a suggestion came from apart
    from what a person has done with it (2026-10-09, M15)."""
    import subtitle_core as legacy
    from twobyteasr.glossary_proofread import GlossaryProofreadPage, review_state
    from twobyteasr.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                           load_project, save_project)
    legacy.add_learned_mapping("说话人显示", "autumn", "Autumn", category="选手 ID", origin="手动")
    identity = next(row["id"] for row in legacy.glossary_catalog() if row["name"] == "说话人显示")
    project = SubtitleProject(media=StudioMedia(path="", duration_ms=2000),
                              cues=[StudioCue("c1", 0, 2000, "还是在等autumn出结果", speaker_id="S01")],
                              speakers=[StudioSpeaker("S01", "主播")])
    project.glossary_ids = [identity]
    path = tmp_path / "speaker.2byteproj"
    save_project(project, path)
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None, _prepare_glossary_for_task=lambda: True))
    try:
        page.open_task(str(path), load_project(path))
        assert _wait(page)
        [entry] = page._entries
        assert entry["speaker"][0] == "主播"  # never the raw identity key
        assert entry["source"] == "词库匹配" and "没有核对原音" in entry["source_tip"]
        assert review_state(entry) == ("待你复核", False)  # ticked by default, not reviewed
        entry["listened"] = True
        assert review_state(entry) == ("已试听 · 待复核", False)
        entry["reviewed"] = True
        assert review_state(entry) == ("你已勾选", True)
    finally:
        page.shutdown()
        page.deleteLater()
        APP.processEvents()


def test_conflicting_spellings_are_decided_per_project_without_touching_glossaries(tmp_path):
    import subtitle_core as legacy
    from twobyteasr.glossary_proofread import GlossaryProofreadPage
    from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    from twobyteasr.terminology import snapshot_glossaries
    legacy.add_learned_mapping("冲突甲", "CHIOCHOO", "CHIOCHOO", category="选手 ID", origin="手动")
    legacy.add_learned_mapping("冲突乙", "CHICHOO", "CHICHOO", category="选手 ID", origin="手动")
    legacy.add_learned_mapping("冲突乙", "CHIOCHOO", "CHICHOO", category="选手 ID", origin="手动")
    ids = {row["name"]: row["id"] for row in legacy.glossary_catalog()}
    first, second = ids["冲突甲"], ids["冲突乙"]
    project = SubtitleProject(media=StudioMedia(path="", duration_ms=2000),
                              cues=[StudioCue("c1", 0, 2000, "而且CHIOCHOO能奶自己")])
    project.glossary_ids = [first, second]
    path = tmp_path / "conflict.2byteproj"
    save_project(project, path)
    before = snapshot_glossaries(legacy, [first, second]).digest
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None, _prepare_glossary_for_task=lambda: True))
    try:
        page.open_task(str(path), load_project(path))
        assert _wait(page)
        # Shown, not silently skipped: one conflict, both spellings named.
        assert not page._entries
        assert not page.conflicts.isHidden()
        [row] = page._conflict_rows
        assert row["key"] == "chiochoo" and row["count"] == 1
        assert {option["target"]: option["library_ids"] for option in row["options"]} == {
            "CHICHOO": (second,), "CHIOCHOO": (first,)}
        assert "冲突待处理" in page.library_summary.text()
        # Use the second library's spelling for this project.
        page._conflict_chosen("chiochoo", (second, "CHICHOO"))
        assert _wait(page)
        assert [entry["after"] for entry in page._entries] == ["而且CHICHOO能奶自己"]
        page._apply()
        assert load_project(path).cues[0].text == "而且CHICHOO能奶自己"
        receipt = load_project(path).generation_metadata["glossary_review_jobs"][-1]
        assert receipt["spelling_choices"] == [{"key": "chiochoo", "library_id": second, "target": "CHICHOO",
                                                "scope": "project_proofreading"}]
        # The decision is remembered for this project; the glossaries are unchanged.
        reopened = GlossaryProofreadPage(SimpleNamespace(studio_page=None, _prepare_glossary_for_task=lambda: True))
        try:
            reopened.open_task(str(path), load_project(path))
            assert _wait(reopened)
            assert reopened._conflict_choices == {"chiochoo": (second, "CHICHOO")}
        finally:
            reopened.shutdown()
            reopened.deleteLater()
        assert snapshot_glossaries(legacy, [first, second]).digest == before
    finally:
        page.shutdown()
        page.deleteLater()
        APP.processEvents()


def test_completion_title_pill_is_a_button_only_with_an_action():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    from twobyteasr.completion_widgets import CompletionTitle
    title = CompletionTitle("字幕已生成 · 部分AI校对未完成")
    title.resize(900, 80)
    clicks = []
    title.qualifier_clicked.connect(lambda: clicks.append(1))

    def press():
        pill = title.pill_rect()
        point = QPointF(pill.center())
        title.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, point, point, Qt.MouseButton.LeftButton,
                                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    press()
    assert clicks == []  # a status label without an action
    plain = title.pill_rect().width()
    title.set_qualifier_action("去 AI 校对 ›", "tip")
    assert title.pill_rect().width() > plain  # the action is visible in the pill
    press()
    assert clicks == [1]


def test_completion_task_line_names_a_changed_project_count():
    from twobyteasr.completion_summary import completion_summary
    outcome = SimpleNamespace(final_cues=49, polish_status="completed", polish_label="", core_errors=(),
                              review_issue_count=0, search_label="")
    same = completion_summary({}, outcome, project_loaded=True, project_cues=49)
    assert "49 条字幕 · 字幕工程已保存并载入" in same.task_lines
    changed = completion_summary({}, outcome, project_loaded=True, project_cues=9)
    assert "识别产出 49 条字幕 · 工程当前 9 条 · 字幕工程已保存并载入" in changed.task_lines
