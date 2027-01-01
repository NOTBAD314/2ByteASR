"""2026-12-26 批量替换 leaves captions on a locked track alone, as the caption editor does."""
from __future__ import annotations

import os
from time import monotonic

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio.studio_find_replace import FindReplaceDialog, TextReplaceBinding, _locked_ids
from twobyteasr.studio.studio_text_tools import cue_locked
from twobyteasr.studio.studio_ui import SubtitleStudioPage

SPEAKERS = {"free": "S01", "locked_cue": "S01", "track_a": "S02", "track_b": "S02"}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def studio(app, tmp_path):
    pages = []

    def open_(**state):
        project = SubtitleProject(
            media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=60_000),
            speakers=[StudioSpeaker("S01", "甲"), StudioSpeaker("S02", "乙")],
            cues=[StudioCue(key, i * 3000, i * 3000 + 1500, "迪莫来了", speaker_id=who)
                  for i, (key, who) in enumerate(SPEAKERS.items())],
            studio_state={"locked_cue_ids": ["locked_cue"], **state},
            generation_metadata={"translations": {key: "Dimo is here" for key in SPEAKERS}},
        )
        page = SubtitleStudioPage()
        app.processEvents()
        page.open_project(save_project(project, tmp_path / "studio.2byteproj"))
        app.processEvents()
        dialog = FindReplaceDialog(page, page)
        dialog.show()
        pages.append((dialog, page))
        return page, dialog

    yield open_
    for dialog, page in pages:
        dialog.close()
        page.close_page()
        page.deleteLater()
    app.processEvents()


def _await(predicate):
    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        QTest.qWait(10)
    assert predicate()


def _ready(dialog):
    return not dialog._search_pending and dialog._preview_binding is not None


def _find(dialog, needle, replacement, *, layer="original"):
    dialog.text_targets.mode.setCurrentIndex(dialog.text_targets.mode.findData(layer))
    dialog.find_edit.setText(needle)
    dialog.replace_edit.setText(replacement)
    dialog._search_timer.stop()
    dialog._do_preview()
    _await(lambda: _ready(dialog))
    return {hit.cue_id for hit in dialog._preview_hits}


def _lock(page, *tracks):
    """What the lock button in a track header does."""
    page.timeline.locked_speakers.update(tracks)
    page.project.studio_state["locked_speakers"] = sorted(page.timeline.locked_speakers)
    page.timeline.subtitle_lock_changed.emit()


@pytest.mark.parametrize("regex", [False, True])
def test_captions_on_a_locked_track_are_neither_offered_nor_changed(studio, regex):
    page, dialog = studio(locked_speakers=["S02"])
    dialog.regex_box.setChecked(regex)
    assert _find(dialog, "迪莫", "迪摩") == {"free"}
    dialog._do_apply_preview()
    _await(lambda: page.session.undo_stack.count() == 1)
    assert {cue.id: cue.text for cue in page.project.cues} == {
        "free": "迪摩来了", "locked_cue": "迪莫来了", "track_a": "迪莫来了", "track_b": "迪莫来了"}


def test_turning_the_option_off_offers_every_caption(studio):
    _page, dialog = studio(locked_speakers=["S02"])
    dialog.lock_box.setChecked(False)
    assert _find(dialog, "迪莫", "迪摩") == set(SPEAKERS)


def test_locking_a_track_updates_a_list_already_on_screen(studio):
    page, dialog = studio()
    assert _find(dialog, "迪莫", "迪摩") == {"free", "track_a", "track_b"}
    _lock(page, "S02")
    _await(lambda: _ready(dialog) and {hit.cue_id for hit in dialog._checked_hits()} == {"free"})


def test_a_list_from_before_the_lock_cannot_be_applied(studio):
    page, _dialog = studio()
    binding = TextReplaceBinding.capture(page.project)
    page.project.studio_state["locked_speakers"] = ["S02"]
    assert not binding.matches(page.project)


def test_a_locked_track_keeps_its_translations_too(studio):
    _page, dialog = studio(locked_speakers=["S02"])
    assert _find(dialog, "Dimo", "Dymo", layer="translation") == {"free"}


def test_a_locked_translation_track_leaves_the_original_editable(studio):
    page, dialog = studio()
    assert _find(dialog, "Dimo", "Dymo", layer="translation") == {"free", "track_a", "track_b"}
    _lock(page, "translation")
    assert _find(dialog, "Dimo", "Dymo", layer="translation") == set()
    assert _find(dialog, "迪莫", "迪摩") == {"free", "track_a", "track_b"}


def test_term_reviews_get_the_same_locks(studio):
    page, _dialog = studio(locked_speakers=["S02"])
    locked = _locked_ids(page)
    assert {cue.id for cue in page.project.cues if cue_locked(cue, locked)} == {"locked_cue", "track_a", "track_b"}


def test_with_the_option_off_a_track_lock_leaves_the_list_and_its_ticks(studio):
    page, dialog = studio()
    dialog.lock_box.setChecked(False)
    assert _find(dialog, "迪莫", "迪摩") == set(SPEAKERS)
    dialog.preview.item(0).setCheckState(Qt.CheckState.Unchecked)
    _lock(page, "S02")
    assert not dialog._search_timer.isActive() and _ready(dialog)
    assert {hit.cue_id for hit in dialog._checked_hits()} == set(SPEAKERS) - {"free"}
    dialog._do_apply_preview()
    assert '锁定' in dialog.status_label.text()
    assert page.session.undo_stack.count() == 0
    assert {cue.id for cue in page.project.cues if cue.text == "迪莫来了"} == set(SPEAKERS)


def test_a_lock_made_while_the_option_was_off_counts_once_it_is_on_again(studio):
    page, dialog = studio()
    dialog.lock_box.setChecked(False)
    assert _find(dialog, "迪莫", "迪摩") == set(SPEAKERS)
    _lock(page, "S02")
    dialog.lock_box.setChecked(True)
    _await(lambda: _ready(dialog) and {hit.cue_id for hit in dialog._checked_hits()} == {"free"})
