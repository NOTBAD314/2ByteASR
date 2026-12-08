"""A caption split writes its own two captions to the history, and that still replays to the same document."""
import copy
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import IndexedDictionary, read_cue_by_id
from twobyteasr.projects.studio_project import save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.managed_caption_split import CaptionSplitCommand, prepare_split


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def page_for(tmp_path, bank):
    source = recognised(13)
    source.render_settings['_cue_domain'] = 'timeline'
    if bank != 'records':
        source.generation_metadata.pop('translation_records')
    if bank == 'none':
        source.generation_metadata.pop('translations')
    project = opened(save_project(source, tmp_path/'split.2byteproj'))
    project.generation_metadata.get('language')     # the editor has read the document's fields by now
    project.studio_state.get('bilingual_mode')
    page = QWidget()
    page.project = project
    store = page._revision_store = StudioRevisionStore(project)
    state_for(project).subscribe(store.consume)
    return page, history.HistoryStack(page), vars(project)['_formal_owner']


def document(project):
    payload = vars(project)['_formal_owner'].pin(project).to_payload()
    payload['studio_state'].pop(EDIT_JOURNAL_KEY, None)
    for name in ('updated_at', 'created_at'):
        payload.pop(name)
    payload['generation_metadata'].pop('display_overlap_audit', None)    # worked out again from the captions
    return payload


def replayed(payload, records, reverse=False):
    payload = copy.deepcopy(payload)
    for record in reversed(records) if reverse else records:
        history._replay(payload, record, reverse)
    return payload


def content(payload):
    """Without the records' own log: a split's line there was never part of the undo record."""
    payload = copy.deepcopy(payload)
    (payload['generation_metadata'].get('translation_records') or {}).pop('history', None)
    return payload


def split(project, key):
    cue = read_cue_by_id(project, key)
    command = prepare_split(project, key, (cue.start_ms+cue.end_ms)//2, cue.text[:6], cue.text[6:], None)
    assert type(command) is CaptionSplitCommand
    return command


@pytest.mark.parametrize('bank', ['records', 'none'])
def test_history_records_turn_the_document_into_the_split_one_and_back(app, tmp_path, bank):
    page, stack, owner = page_for(tmp_path, bank)
    project = page.project
    for key in ('c20', 'c41', 'c20'):
        before = document(project)
        stack.push(split(project, key))
        after = document(project)
        graph = history.journal(project)
        records = list(graph['nodes'][graph['head']]['delta'])
        assert before != after and not owner.legacy
        assert content(replayed(before, records)) == content(after)
        assert content(replayed(after, records, True)) == content(before)
    stack.undo(), stack.undo(), stack.redo()
    assert not owner.legacy


def test_a_split_does_not_unpack_the_other_translations(app, tmp_path, monkeypatch):
    page, stack, owner = page_for(tmp_path, 'records')
    stack.push(split(page.project, 'c5'))                   # the stack's first push
    command = split(page.project, 'c20')
    with monkeypatch.context() as patch:
        patch.setattr(IndexedDictionary, 'full', lambda self: pytest.fail('every translation was unpacked'))
        stack.push(command)
        stack.undo(), stack.redo()
    assert not owner.legacy


def test_the_first_records_of_a_text_only_project_are_recorded_whole(app, tmp_path):
    from twobyteasr.studio.edit_journal_capture import scope
    whole = ('generation_metadata', 'translation_records')
    page, stack, owner = page_for(tmp_path, 'text only')
    before = document(page.project)
    command = split(page.project, 'c20')
    assert whole in scope(command)[1]
    stack.push(command)
    assert whole not in scope(split(page.project, 'c41'))[1]        # the records exist now
    stack.undo()
    assert document(page.project) == before and not owner.legacy

