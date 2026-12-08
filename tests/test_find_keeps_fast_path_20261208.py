"""Find reads the captions and translations it searches; it does not borrow the whole document."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.studio.subtitle_text_targets import discover_text_targets, iter_text_entries, scope_entries
from twobyteasr.studio.text_search_snapshot import text_key
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def translate(project, stack, key, text):
    set_manual_translation(SimpleNamespace(project=project, session=SimpleNamespace(project=project, undo_stack=stack)), key, text)


@pytest.mark.parametrize('bank', ['records', 'text only', 'none'])
def test_search_inputs_equal_the_ordinary_ones_and_keep_the_fast_path(tmp_path, bank):
    source = recognised(17)
    source.studio_state['locked_cue_ids'] = ['c20']
    if bank != 'records':
        source.generation_metadata.pop('translation_records')
    if bank == 'none':
        source.generation_metadata.pop('translations')
    path = save_project(source, tmp_path/'find.2byteproj')
    fast, plain = opened(path), opened(path, managed=False)
    owner = vars(fast)['_formal_owner']
    for mode in ('both', 'original', 'translation'):
        assert tuple(iter_text_entries(fast, mode=mode)) == tuple(iter_text_entries(plain, mode=mode))
    assert tuple(iter_text_entries(fast, cue_ids=['c3', 'c40'])) == tuple(iter_text_entries(plain, cue_ids=['c3', 'c40']))
    assert discover_text_targets(fast) == discover_text_targets(plain)
    page = SimpleNamespace(session=SimpleNamespace(project=fast, selected_cue_id='c3'),
                           timeline=SimpleNamespace(active_subtitle_layer='translation', translation_selected_ids=['c3', 'c5']))
    entries = tuple(iter_text_entries(fast))
    assert {e.target.cue_id for e in scope_entries(page, 'selected', entries=entries)} == {'c3', 'c5'}
    text_key(fast), text_key(fast, mode='original')
    assert not owner.legacy


def test_the_key_follows_every_edit_and_comes_back_with_undo(tmp_path):
    project, stack = opened(save_project(recognised(19), tmp_path/'key.2byteproj')), QUndoStack()
    owner = vars(project)['_formal_owner']
    # The first edit of this recognised project settles a neighbour's end on the timeline's
    # (the ordinary path does the same) and undo keeps that, so the comparison starts after it.
    stack.push(SetCueFieldsCommand(project, 'c12', {'text': '先改一次'}, 'Edit subtitle'))
    stack.undo()
    both, original = text_key(project), text_key(project, mode='original')
    seen = {both}

    def changed(*, original_too):
        key = text_key(project)
        assert key not in seen
        seen.add(key)
        assert (text_key(project, mode='original') != original) is original_too

    stack.push(SetCueFieldsCommand(project, 'c12', {'text': '改过的字幕'}, 'Edit subtitle'))
    changed(original_too=True)
    stack.undo()
    assert (text_key(project), text_key(project, mode='original')) == (both, original)
    translate(project, stack, 'c13', 'A new line')
    changed(original_too=False)
    translate(project, stack, 'c14', '')
    changed(original_too=False)
    stack.push(ripple_ranges_command(project, [(60_000, 67_500)]))
    changed(original_too=True)
    while stack.canUndo():
        stack.undo()
    assert (text_key(project), text_key(project, mode='original')) == (both, original)
    assert not owner.legacy
    # Once something borrows the captions, the key is worked out from the borrowed rows.
    project.cues[12].text = '直接改的字'
    assert owner.legacy and text_key(project) not in seen
