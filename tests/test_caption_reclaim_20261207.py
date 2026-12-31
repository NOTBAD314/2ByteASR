"""A project whose captions were borrowed gets its fast caption path back without losing anything."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack

from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_managed_text_edits_20261207 import app, clock, owner, saved, translate  # noqa: F401
from twobyteasr.projects import caption_reclaim
from twobyteasr.projects.document_read import read_value, root_of
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCuesPresentationCommand


@pytest.fixture
def project(tmp_path):
    result = opened(save_project(recognised(3), tmp_path/'reclaim.2byteproj'), True)
    result.__dict__['_test_store'] = StudioRevisionStore(result)
    state_for(result).subscribe(result.__dict__['_test_store'].consume)
    return result


def take(project, between=lambda: None):
    ready = caption_reclaim.prepare(project, state_for(project).revision)
    assert ready is not None
    between()
    return caption_reclaim.take(project, ready, vars(project)['_test_store'], lambda runtime: None)


def edit(project, stack, key, text):
    stack.push(SetCueFieldsCommand(project, key, {'text': text}, 'Edit subtitle'))


def test_borrowed_captions_are_taken_back_unchanged(project, tmp_path):
    project.cues
    assert owner(project).legacy
    before = saved(project)
    assert take(project) == 'taken'
    assert not owner(project).legacy and root_of(project) is not None
    assert saved(project) == before
    stack = QUndoStack()
    edit(project, stack, 'c12', '改过')
    assert not owner(project).legacy                # the edit itself used the fast path
    path = save_project(project, tmp_path/'again.2byteproj')
    assert next(c for c in load_project(path).cues if c.id == 'c12').text == '改过'


def test_undo_reaches_across_a_bulk_command_and_the_reclaim(project):
    stack = QUndoStack()
    edit(project, stack, 'c12', '第一步')
    translate(project, stack, 'c13', 'Second step')
    stack.push(SetCuesPresentationCommand(project, ['c14', 'c15'], style_id='default', effect_id='none', text='Bulk'))
    assert owner(project).legacy
    after = saved(project)
    assert take(project) == 'taken'
    assert saved(project) == after
    stack.undo()
    stack.undo()
    assert read_value(project, 'generation_metadata', 'translations').get('c13') != 'Second step'
    stack.undo()
    assert next(c for c in project.cues if c.id == 'c12').text != '第一步'
    while stack.canRedo():
        stack.redo()
    assert next(c for c in project.cues if c.id == 'c12').text == '第一步'
    assert project.generation_metadata['translations']['c13'] == 'Second step'


def test_a_late_write_to_a_held_caption_reaches_the_document(project):
    held = next(c for c in project.cues if c.id == 'c15')
    assert take(project) == 'taken'
    assert [cue for cue, _ in owner(project).watched] == [held]
    held.raw_ass_override = '{\b1}'
    edit(project, QUndoStack(), 'c12', '改过')
    rows = {c.id: c for c in project.cues}
    assert rows['c15'] is held and held.raw_ass_override == '{\b1}'
    assert rows['c12'].text == '改过'


@pytest.mark.parametrize('what', ['caption', 'command'])
def test_a_change_while_it_was_prepared_is_never_overwritten(project, what):
    project.cues
    stack = QUndoStack()

    def between():
        if what == 'caption':
            project.cues[5].raw_ass_override = 'late'
        else:
            edit(project, stack, 'c12', '改过')
    assert take(project, between) == 'changed'
    assert owner(project).legacy
    if what == 'caption':
        assert project.cues[5].raw_ass_override == 'late'
    else:
        assert next(c for c in project.cues if c.id == 'c12').text == '改过'


def test_a_dictionary_still_in_use_keeps_the_ordinary_document(project):
    project.cues
    state = project.studio_state
    assert take(project) == 'in use'
    state['probe'] = 1
    assert project.studio_state['probe'] == 1


def test_undoing_a_translation_after_borrowing_leaves_no_history(project):
    before = list(project.generation_metadata['translation_records'].get('history', ())) if not owner(project).legacy else []
    assert take(project) == 'taken'
    stack = QUndoStack()
    translate(project, stack, 'c13', 'A new line')
    project.cues
    stack.undo()
    assert list(project.generation_metadata['translation_records'].get('history', ())) == before


def test_freeing_the_old_document_leaves_what_someone_still_holds():
    # 2026-12-07: the undo stack keeps the edit history, the very dictionary the old settings
    # held. Freeing the old document emptied it; the next undo saved a history without steps.
    from types import SimpleNamespace
    history = {'head': 'n1', 'nodes': {'n1': {'label': 'cut'}}}
    owned = {'instances': {'c1': {'words': [1, 2]}}}
    settings = {'editor_branch_journal_v1': history, 'caption_timeline': owned}
    memo = {'kept': {'by': 'nobody else'}}
    prepared = SimpleNamespace(cues=[object()], leftover=[{'studio_state': settings}, memo])
    del settings
    caption_reclaim.discard(prepared)
    assert history == {'head': 'n1', 'nodes': {'n1': {'label': 'cut'}}}
    assert owned == {'instances': {'c1': {'words': [1, 2]}}}       # this test still holds it
    assert not memo and not prepared.leftover                       # a top-level value with its one known holder


def test_retiring_a_released_field_bank_does_not_open_or_empty_evidence(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.projects.document_read import FieldDirectory
    from twobyteasr.projects.recognition_evidence_store import EvidenceDirectory
    plain = {"original": "kept", "later": 23}
    directory = FieldDirectory.__new__(FieldDirectory)
    directory.released = EvidenceDirectory(plain, {}, tmp_path)
    assert directory.popitem() == ("later", 23)
    directory.released.refs["unopened"] = "must not be read"
    prepared = SimpleNamespace(cues=[], leftover=[{"metadata": directory}])
    del directory
    caption_reclaim.discard(prepared)
    assert plain == {"original":"kept"}
    assert not prepared.leftover
