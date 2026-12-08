"""How many translations a project holds is known from the edits alone, and equals the whole bank's count."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import IndexedDictionary, read_cue_by_id, read_fields, root_of
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.timeline.managed_caption_split import prepare_split
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def translate(project, stack, key, text):
    set_manual_translation(SimpleNamespace(project=project, session=SimpleNamespace(project=project, undo_stack=stack)), key, text)


def check(project, *, fast):
    """The counts the edit log writes, against the unpacked bank."""
    assert not vars(project)['_formal_owner'].legacy
    meta = read_fields(project, 'generation_metadata')
    view = meta.get('translations') or {}
    records = (meta.get('translation_records') or {}).get('records', {})
    whole = root_of(project).field('generation_metadata')
    counted = len(view), len(records)
    if fast:
        assert all(isinstance(value, IndexedDictionary) and value._all is None for value in (view, records))
    assert counted == (len(whole.get('translations') or {}),
                       len((whole.get('translation_records') or {}).get('records', {})))
    return counted


@pytest.mark.parametrize('bank', ['records', 'text only', 'none'])
def test_counts_follow_every_edit_without_unpacking_the_bank(tmp_path, bank):
    source = recognised(11)
    if bank != 'records':
        source.generation_metadata.pop('translation_records')
    if bank == 'none':
        source.generation_metadata.pop('translations')
    project, stack = opened(save_project(source, tmp_path/'counts.2byteproj')), QUndoStack()
    assert root_of(project) is not None
    fast = bank == 'records'
    seen = [check(project, fast=False)]

    def step(run):
        run()
        seen.append(check(project, fast=fast))

    step(lambda: stack.push(SetCueFieldsCommand(project, 'c12', {'text': '改过的字幕'}, 'Edit subtitle')))
    step(lambda: translate(project, stack, 'c13', ''))
    step(lambda: translate(project, stack, 'c13', 'back again'))
    step(lambda: translate(project, stack, 'c14', ''))
    cue = read_cue_by_id(project, 'c20')
    step(lambda: stack.push(prepare_split(project, 'c20', (cue.start_ms+cue.end_ms)//2, cue.text[:6], cue.text[6:], None)))
    step(lambda: stack.push(ripple_ranges_command(project, [(60_000, 67_500)])))
    step(lambda: translate(project, stack, 'c40', 'after the cut'))
    if bank == 'records':
        # A cleared translation leaves the view and keeps its record; a split adds one of each.
        assert [seen[i] for i in (0, 2, 3, 4, 5)] == [(90, 90), (89, 90), (90, 90), (89, 90), (90, 91)]
        assert seen[6][0] < 90 and seen[6][1] < 91
    done = len(seen)
    while stack.canUndo():
        step(stack.undo)
    assert seen[-1][0] == seen[0][0]
    if bank == 'records':
        assert seen[done:] == seen[done-2::-1]
    while stack.canRedo():
        step(stack.redo)
    assert seen[-1] == seen[done-1]
