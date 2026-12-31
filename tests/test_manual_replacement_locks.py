"""Batch replacements must respect locks, empty manual translations and history."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.studio.studio_find_replace import apply_occurrences
from twobyteasr.studio.studio_text_tools import TextOccurrence
from twobyteasr.studio.subtitle_text_targets import text_entries
from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual


@pytest.fixture
def sample(tmp_path):
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(
        media=StudioMedia("", duration_ms=9000),
        speakers=[StudioSpeaker("open", "甲"), StudioSpeaker("held", "乙")],
        cues=[StudioCue(f"c{i}", i*1000, i*1000+800, "嗯", speaker_id=speaker)
              for i, speaker in enumerate(("open", "held", "open"))],
    )
    project.validate()
    for cue in project.cues:
        set_manual(project, cue.id, "嗯")
    assert set(records_of(project)) == {"c0", "c1", "c2"}
    view = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    view._project = project
    view._project_path = str(tmp_path / "source.2byteproj")
    view._standalone = _StandalonePage(project)
    view._bind_stack(view._standalone.session.undo_stack)
    view._build_rows(project, start_checks=False)
    try:
        yield project, view
    finally:
        app.processEvents()
        view._save_timer.stop()
        view._rematch_timer.stop()
        view._live_stack().clear()
        view.shutdown()
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()


def select_layer(view, layer):
    view.text_targets.mode.setCurrentIndex(view.text_targets.mode.findData(layer))
    assert view.text_targets.mode_value() == layer


def test_proofread_clear_keeps_manual_empty_and_locked_translation(sample, tmp_path):
    project, view = sample
    set_manual(project, "c2", "")
    assert records_of(project)["c2"]["cleared"]
    project.studio_state["locked_speakers"] = ["held"]
    view._build_rows(project, start_checks=False)
    select_layer(view, "translation")
    view.start_batch_replace("嗯", "")
    view._refresh_replace_count()
    plan = view.replace_plan()
    assert (plan["hits"], plan["locked"]) == (1, 1)
    stack = view._live_stack()
    before = stack.index()
    view._replace_enter()
    assert stack.index() == before
    view._replace_enter()
    assert stack.index() == before + 1

    def verify(p):
        records = records_of(p)
        for key in ("c0", "c2"):
            assert records[key]["origin"] == "manual"
            assert records[key]["cleared"] and records[key]["text"] == ""
        assert records["c1"]["text"] == "嗯"
        assert [c.text for c in p.cues] == ["嗯"] * 3

    verify(project)
    stack.undo()
    assert records_of(project)["c0"]["text"] == "嗯"
    assert records_of(project)["c2"]["cleared"]
    stack.redo()
    verify(load_project(save_project(project, tmp_path / "copy.2byteproj")))


def test_proofread_counts_only_effective_translation_hits(sample):
    project, view = sample
    set_manual(project, "c1", "甲嗯嗯乙")
    view._build_rows(project, start_checks=False)
    select_layer(view, "translation")
    view.start_batch_replace("嗯", " 嗯 ")
    view._refresh_replace_count()
    plan = view.replace_plan()
    assert (plan["hits"], plan["captions"]) == (2, 1)
    view._replace_enter()
    assert records_of(project)["c1"]["text"] == "甲 嗯  嗯 乙"
    assert len(view._last_text_edit_result.changed) == 1


@pytest.mark.parametrize("layer", ["original", "translation"])
def test_find_rechecks_locks_before_the_first_write(sample, layer):
    project, view = sample
    page = view._standalone
    entries = list(text_entries(project, mode=layer))
    assert len(entries) == 3
    hits = [TextOccurrence(e.target.cue_id, e.start_ms, "嗯", "", (0, 1), target=e.target) for e in entries]
    page.timeline = SimpleNamespace(locked_speakers={"held"})
    before = page.session.undo_stack.index()
    assert apply_occurrences(page, hits, title="clear") == (0, 0)
    assert page.session.undo_stack.index() == before
    assert [e.text for e in text_entries(project, mode=layer)] == ["嗯"] * 3


def test_translation_lock_leaves_originals_available(sample):
    project, view = sample
    project.studio_state.update(locked_speakers=["translation"], locked_cue_ids=["c1"])
    select_layer(view, "translation")
    view.start_batch_replace("嗯", "")
    assert not view.replace_plan()["values"]
    select_layer(view, "original")
    assert set(view.replace_plan()["values"]) == {"c0", "c2"}
