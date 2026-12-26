"""「不修改锁定字幕」 covers captions on a locked track, not only captions locked one by one.

Five captions as in the report: one free, one in ``locked_cue_ids``, one on a track in
``locked_speakers``, and two more on the unlocked track. Each has a generated translation.
"""
import os
from time import monotonic
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QListWidget

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.glossary.project_entity_confirmations import confirmation_receipt
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.studio_find_replace import FindReplaceDialog, GlossaryReviewDialog, _locked_ids
from twobyteasr.studio.studio_text_tools import cue_locked
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.subtitle_rules import subtitle_translation as st

SPEAKERS = {'free': 'S01', 'cue_locked': 'S01', 'track_locked': 'S02', 'second': 'S01', 'third': 'S01'}
UNLOCKED = {'free', 'second', 'third'}
SOURCE, TRANSLATION = '迪莫来了', 'Dimo is here'


@pytest.fixture(scope='module')
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path):
    """The real Studio page on a saved and reopened project."""
    evidence = {f'segment:{i}': {'final_text': SOURCE} for i in range(len(SPEAKERS))}
    evidence['segment:0']['caption_arbitration'] = {'terminology_polish': {'rejected_edits': [
        {'type': 'phonetic_correction', 'from': '迪莫', 'to': '迪摩', 'rule_id': 'local_difference_without_two_sources'}]}}
    project = SubtitleProject(
        media=StudioMedia(path=str(tmp_path / 'video.mp4'), duration_ms=60_000),
        cues=[StudioCue(name, i * 3000, i * 3000 + 1500, SOURCE, speaker_id=speaker, original_text=SOURCE,
                        evidence_refs=[f'segment:{i}']) for i, (name, speaker) in enumerate(SPEAKERS.items())],
        asr_evidence=evidence,
        studio_state={'locked_cue_ids': ['cue_locked'], 'locked_speakers': ['S02']})
    for name in SPEAKERS:
        st.set_manual(project, name, TRANSLATION)
    studio = SubtitleStudioPage()
    studio.open_project(save_project(project, tmp_path / 'studio.2byteproj'))
    app.processEvents()
    yield studio
    studio.close_page()
    studio.deleteLater()
    app.processEvents()


def wait_for(ready):
    deadline = monotonic() + 10
    while not ready() and monotonic() < deadline:
        QTest.qWait(5)
    assert ready()


def settled(dialog):
    wait_for(lambda: not dialog._search_pending and not dialog._search_timer.isActive())


def search(page, find, replace, *, layer='original', skip_locked=True):
    dialog = FindReplaceDialog(page, page)
    dialog.show()
    dialog.text_targets.mode.setCurrentIndex(dialog.text_targets.mode.findData(layer))
    dialog.lock_box.setChecked(skip_locked)
    dialog.find_edit.setText(find)
    dialog.replace_edit.setText(replace)
    settled(dialog)
    return dialog


def offered(dialog):
    return {hit.cue_id for hit in dialog._preview_hits}


def rewritten(page, layer='original'):
    """The captions whose text (or translation) is no longer the one they started with."""
    project = page.session.project
    if layer == 'translation':
        return {name for name, row in st.records_of(project).items() if row['text'] != TRANSLATION}
    return {cue.id for cue in project.cues if cue.text != SOURCE}


def set_track_lock(page, speaker, locked):
    """What a click on the lock in a caption track's header does."""
    timeline = page.timeline
    (timeline.locked_speakers.add if locked else timeline.locked_speakers.discard)(speaker)
    page.session.project.studio_state['locked_speakers'] = sorted(timeline.locked_speakers)
    timeline.subtitle_lock_changed.emit()


@pytest.mark.parametrize('layer,find,replace', [('original', '迪莫', '迪摩'), ('translation', 'Dimo', 'Dymo')])
@pytest.mark.parametrize('skip_locked', [True, False])
def test_batch_replace_and_the_lock_option(page, layer, find, replace, skip_locked):
    dialog = search(page, find, replace, layer=layer, skip_locked=skip_locked)
    try:
        expected = UNLOCKED if skip_locked else set(SPEAKERS)
        assert offered(dialog) == expected
        dialog._do_apply_preview()
        wait_for(lambda: page.session.undo_stack.count() == 1)
        assert rewritten(page, layer) == expected
        assert not rewritten(page, 'original' if layer == 'translation' else 'translation')
    finally:
        dialog.close()


def test_replacing_one_by_one_passes_over_the_locked_track(page):
    dialog = search(page, '迪莫', '迪摩')
    try:
        page.select_cue('track_locked')
        for count in range(1, len(UNLOCKED) + 1):
            dialog._do_replace_next()
            wait_for(lambda: page.session.undo_stack.count() == count)
            settled(dialog)
        assert not offered(dialog)
        assert rewritten(page) == UNLOCKED
    finally:
        dialog.close()


def test_a_track_locked_beside_the_open_panel_leaves_the_list(page):
    set_track_lock(page, 'S02', False)
    dialog = search(page, '迪莫', '迪摩')
    try:
        assert offered(dialog) == UNLOCKED | {'track_locked'}
        set_track_lock(page, 'S02', True)
        settled(dialog)
        assert offered(dialog) == UNLOCKED
        set_track_lock(page, 'S02', False)
        settled(dialog)
        assert offered(dialog) == UNLOCKED | {'track_locked'}
        # Replacing straight after the lock, before the list was searched again.
        set_track_lock(page, 'S02', True)
        dialog._do_apply_preview()
        wait_for(lambda: page.session.undo_stack.count() == 1)
        assert rewritten(page) == UNLOCKED
    finally:
        dialog.close()


def test_with_the_option_off_a_lock_change_does_not_touch_the_list(page):
    set_track_lock(page, 'S02', False)
    dialog = search(page, '迪莫', '迪摩', skip_locked=False)
    try:
        dialog.preview.item(0).setCheckState(Qt.CheckState.Unchecked)
        set_track_lock(page, 'S02', True)
        assert not dialog._search_timer.isActive() and not dialog._search_pending
        dialog._do_apply_preview()
        wait_for(lambda: page.session.undo_stack.count() == 1)
        assert rewritten(page) == set(SPEAKERS) - {'free'}
    finally:
        dialog.close()


def test_terminology_candidates_leave_locked_captions_out(page, monkeypatch):
    listed = []

    def accept_every_variant(dialog):
        groups, variants = dialog.findChildren(QListWidget)
        listed.extend(groups.item(i).text() for i in range(groups.count()))
        for index in range(variants.count()):
            variants.item(index).setCheckState(Qt.CheckState.Checked)
        assert dialog.findChild(QLineEdit).text() == '迪摩'
        return QDialog.DialogCode.Accepted

    review = GlossaryReviewDialog(page, page)
    try:
        monkeypatch.setattr(QDialog, 'exec', accept_every_variant)
        review._choose_recognition_entities()
        assert listed == ['迪摩 · 迪莫 (3)']
        assert offered(review) == UNLOCKED
        review._do_apply_preview()
        assert rewritten(page) == UNLOCKED
    finally:
        review.close()


def test_confirmed_entities_leave_locked_captions_out(page):
    project = page.session.project
    project.generation_metadata['glossary_review_jobs'] = [confirmation_receipt(project, '迪莫', '迪摩', ['free'])]
    review = GlossaryReviewDialog(page, page)
    try:
        review._do_project_entities_preview()
        assert offered(review) == UNLOCKED
    finally:
        review.close()


def test_reading_the_locks_does_not_borrow_the_whole_document(tmp_path):
    source = recognised(17)
    source.studio_state.update(locked_cue_ids=['c0'], locked_speakers=['S01'])
    project = opened(save_project(source, tmp_path / 'locks.2byteproj'))
    locked = _locked_ids(SimpleNamespace(session=SimpleNamespace(project=project)))
    assert set(locked) == {'c0'} | {cue.id for cue in source.cues if cue.speaker_id == 'S01'}
    assert not vars(project)['_formal_owner'].legacy


def test_a_long_locked_track_is_not_read_again_for_every_caption(page):
    class Ids(frozenset):
        def __iter__(self):
            raise AssertionError('the locked ids were rebuilt for one caption')

    locked = _locked_ids(page)
    assert isinstance(locked, frozenset)
    assert {cue.id for cue in page.session.project.cues if cue_locked(cue, Ids(locked))} == {'cue_locked', 'track_locked'}
