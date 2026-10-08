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
