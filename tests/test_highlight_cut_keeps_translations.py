"""Translations of the captions a highlight cut leaves out (2026-12-27).

「生成剪辑」 put the left-out captions aside without their translations, so
「返回完整录播」 brought back the original text only and the translations were
lost for good. A caption cut in two showed the left-out captions' translations
on its second half.
"""
from __future__ import annotations

import copy
import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.studio_layers import save_page
from tests.test_six_usage_fixes import _independent_project
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.studio_caption_timeline import STASH_KEY
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of, store_sequence

APP = QApplication.instance() or QApplication([])

LINES = {"a": "first line", "b": "one in between", "c": "across the cut"}
CUTS = {
    "one whole line kept": [(9_000, 13_000)],
    "a line cut short": [(9_000, 13_000), (44_000, 45_000)],
    "only a line cut short": [(9_000, 13_000), (29_000, 33_000), (44_000, 45_000)],
    "the middle of a line cut out": [(9_000, 11_000), (11_500, 13_000)],
    "nothing said is kept": [(20_000, 25_000)],
}


def recording(translate=True):
    """A minute of film with three captions (a 10 s, b 30 s, c 44 s), every word measured."""
    project = _independent_project()
    project.asr_evidence = {"e": dict(text="第一句话中间一句跨越剪点", start_ms=0, end_ms=60_000)}
    if translate:
        for cue_id, text in LINES.items():
            st.set_manual(project, cue_id, text)
    return project


def cut(project, *ranges):
    return generate_edit_command(project, [HighlightCandidate(f"h{i}", "x", start, end, 0.9, status="accepted")
                                           for i, (start, end) in enumerate(ranges)])


def shown(project):
    """What the caption list shows: text, translation and its status, in film order."""
    states, view = st.statuses(project), project.generation_metadata.get("translations", {})
    return [(cue.id, cue.text, view.get(cue.id), states[cue.id]) for cue in project.cues]


def stored(project):
    return copy.deepcopy([[vars(cue) for cue in project.cues], project.generation_metadata, project.studio_state.get(STASH_KEY)])


@pytest.mark.parametrize("ranges", CUTS.values(), ids=CUTS)
def test_the_full_recording_comes_back_with_every_translation(ranges):
    project, stack = recording(), QUndoStack()
    before, records = shown(project), copy.deepcopy(st.records_of(project))
    assert [row[2:] for row in before] == [(text, "manual") for text in LINES.values()]
    states = [stored(project)]
    for make in (lambda: cut(project, *ranges), lambda: restore_full_sequence_command(project)):
        stack.push(make())
        states.append(stored(project))
    assert shown(project) == before
    assert st.records_of(project) == records
    for index in (1, 0):
        stack.undo()
        assert stored(project) == states[index]
    for index in (1, 2):
        stack.redo()
        assert stored(project) == states[index]


def test_translations_survive_saving_during_the_cut_and_after(tmp_path):
    project = recording()
    before = shown(project)
    cut(project, *CUTS["a line cut short"]).redo()
    during = shown(project)
    project = load_project(save_project(project, tmp_path / "cut.2byteproj"))
    assert shown(project) == during
    restore_full_sequence_command(project).redo()
    assert shown(project) == before
    assert shown(load_project(save_project(project, tmp_path / "back.2byteproj"))) == before


@pytest.mark.parametrize("ranges", CUTS.values(), ids=CUTS)
def test_no_caption_shows_the_translation_of_another(ranges):
    project = recording()
    cut(project, *ranges).redo()
    for cue_id, _text, translation, _state in shown(project):
        parent = cue_id.split("-part-")[0]
        assert translation == (LINES[parent] if cue_id == parent else None)


def test_each_kind_of_translation_comes_back_as_it_was():
    """A finished machine translation, a failed one and none at all are three different things."""
    project = recording()
    records = st.records_of(project)
    records["a"].update(origin="ai", model="some-model")
    records["b"].update(origin="ai", status="failed", last_error="no answer")
    del records["c"], project.generation_metadata["translations"]["c"]
    before, kept = shown(project), copy.deepcopy(records)
    assert [row[3] for row in before] == ["done", "failed", "untranslated"]
    cut(project, *CUTS["nothing said is kept"]).redo()
    assert not project.cues and not st.records_of(project)
    restore_full_sequence_command(project).redo()
    assert shown(project) == before and st.records_of(project) == kept


def test_a_translation_changed_during_the_cut_is_kept():
    project = recording()
    cut(project, *CUTS["a line cut short"]).redo()
    st.set_manual(project, "a", "a better first line")
    restore_full_sequence_command(project).redo()
    assert [row[2] for row in shown(project)] == ["a better first line", LINES["b"], LINES["c"]]


def test_a_line_that_is_whole_again_has_the_translation_of_the_whole_line():
    """What was typed for the half left in the cut goes with that half, as its text does; it stays among the older ones."""
    project, stack = recording(), QUndoStack()
    before = shown(project)
    stack.push(cut(project, *CUTS["only a line cut short"]))
    st.set_manual(project, "c", "across")
    during = stored(project)
    assert shown(project)[-1][1:] == ("跨越", "across", "manual")
    stack.push(restore_full_sequence_command(project))
    assert shown(project) == before
    assert st.records_of(project)["c"]["previous"][0]["text"] == "across"
    stack.undo()
    assert stored(project) == during


def test_a_translation_first_made_during_the_cut_is_kept():
    project = recording()
    del st.records_of(project)["c"], project.generation_metadata["translations"]["c"]
    cut(project, *CUTS["only a line cut short"]).redo()
    st.set_manual(project, "c", "across")
    restore_full_sequence_command(project).redo()
    assert shown(project)[-1] == ("c", "跨越剪点", "across", "needs_update")


def test_a_film_without_translations_gets_none():
    project = recording(translate=False)
    metadata = copy.deepcopy(project.generation_metadata)
    cut(project, *CUTS["a line cut short"]).redo()
    assert all("translation" not in entry for entry in project.studio_state[STASH_KEY]["entries"])
    restore_full_sequence_command(project).redo()
    assert [row[1:] for row in shown(project)] == [
        ("第一句话", None, "untranslated"), ("中间一句", None, "untranslated"), ("跨越剪点", None, "untranslated")]
    assert project.generation_metadata == metadata


def test_an_old_project_with_translated_text_only_keeps_it():
    """Before the records existed a project held just {caption: text}."""
    project = recording(translate=False)
    project.generation_metadata["translations"] = dict(LINES)
    before, stack = copy.deepcopy(project.generation_metadata), QUndoStack()
    stack.push(cut(project, *CUTS["a line cut short"]))
    assert project.generation_metadata["translations"] == {"a": LINES["a"], "c": LINES["c"]}
    stack.push(restore_full_sequence_command(project))
    assert project.generation_metadata["translations"] == LINES
    assert {row[3] for row in shown(project)} == {"manual"}
    stack.undo()
    stack.undo()
    assert project.generation_metadata == before


def test_captions_put_aside_by_an_older_version_still_come_back():
    project = recording()
    cut(project, *CUTS["one whole line kept"]).redo()
    for entry in project.studio_state[STASH_KEY]["entries"]:
        del entry["translation"]
    restore_full_sequence_command(project).redo()
    assert [row[1:3] for row in shown(project)] == [("第一句话", LINES["a"]), ("中间一句", None), ("跨越剪点", None)]


@pytest.mark.parametrize("seed", range(8))
def test_cutting_again_and_again_costs_no_translation(seed):
    rng, project = random.Random(seed), recording()
    texts = {cue.id: cue.text for cue in project.cues}
    for _ in range(3):
        starts = rng.sample([9_000, 11_000, 20_000, 29_500, 31_000, 43_000, 45_000], rng.randrange(1, 4))
        command = cut(project, *((start, start + rng.choice([800, 1_500, 1_900])) for start in starts))
        if command is not None:
            command.redo()
        for cue_id, _text, translation, _state in shown(project):
            assert translation in (LINES[cue_id.split("-part-")[0]], None)
    restore_full_sequence_command(project).redo()
    back = {row[0]: row for row in shown(project)}
    assert back.keys() >= LINES.keys()
    for cue_id, text in LINES.items():
        assert back[cue_id][2] == text
        if [row[1] for row in back.values()] == list(texts.values()):
            assert back[cue_id][3] == "manual"


def test_the_studio_page_gives_the_translations_back(tmp_path, monkeypatch):
    """The two buttons of the highlight panel, then a save, on the real page."""
    from twobyteasr.projects import save_changes_dialog
    from twobyteasr.studio import studio_video_canvas
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    monkeypatch.setattr(studio_video_canvas.MpvCanvas, "load", lambda self, *a, **k: None)
    monkeypatch.setattr(SubtitleStudioPage, "_generate_waveform", lambda *a, **k: None)
    monkeypatch.setattr(save_changes_dialog, "ask_save_changes", lambda *a, **k: "discard")
    project = recording()
    sequence = sequence_of(project)
    sequence.clip_candidates = [HighlightCandidate("h", "x", 9_000, 13_000, 0.9, status="accepted")]
    store_sequence(project, sequence)
    path = save_project(project, tmp_path / "film.2byteproj")
    page = SubtitleStudioPage()
    try:
        page.open_project(path)
        APP.processEvents()
        before = shown(page.project)
        assert [row[2] for row in before] == list(LINES.values())
        page.highlight_panel.generate_requested.emit()
        APP.processEvents()
        assert [row[0] for row in shown(page.project)] == ["a"]
        page.highlight_panel.restore_requested.emit()
        APP.processEvents()
        assert shown(page.project) == before
        assert shown(load_project(save_page(page, tmp_path / "saved.2byteproj"))) == before
    finally:
        page.close_page()
        page.deleteLater()
        APP.processEvents()
