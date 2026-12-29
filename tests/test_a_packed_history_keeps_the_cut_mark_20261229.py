"""A history that is kept as compressed text, with short cut records, still tells every step what the ones before it left.

Going back over a cut asks the steps before it for the mark of a cut caption (``last_written``), and a caption can be
emptied and brought back. Both are done here with every step held as a long history's is."""
import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_a_history_jump_keeps_the_cut_mark import (
    OTHER, PATH, TOOK, WAYS, WROTE, app, cut, reaches_every_step, through, write)  # noqa: F401
from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects import edit_journal
from twobyteasr.projects import project_read_cache as cache
from twobyteasr.projects.document_read import read_cue_by_id, read_value
from twobyteasr.projects.edit_journal import JournalRecords, PackedText, last_written
from twobyteasr.projects.studio_project import save_project


@pytest.fixture
def small_files_too(monkeypatch):
    """Every history is held as a long one, and every cut is written in the short form."""
    monkeypatch.setattr(edit_journal, 'PACK_FROM', 1)
    monkeypatch.setattr(edit_journal, 'SPLICE_ROWS', 1)


def packed(records):
    return JournalRecords(PackedText.of(json.dumps(records, ensure_ascii=False, separators=(',', ':'))).data)


def in_the_studio(path):
    """The project as the Studio has it open: its document is shared, not copied."""
    project = opened(path)
    project.generation_metadata.get('language')         # the editor has read the document's fields by now
    project.studio_state.get('bilingual_mode')
    stack = workspace(project)[1]
    assert not vars(project)['_formal_owner'].legacy
    return project, stack


def edited(folder, steps):
    project = recognised(13, 90)                        # shorter ones are read the old way, with a history of lists
    for cue, following in zip(project.cues, project.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms-40)
        cue.transform.pop('display_handoff', None)
    project.render_settings['_cue_domain'] = 'timeline'
    project, stack = in_the_studio(save_project(project, folder/'work.2byteproj'))
    seen = {head(project): content(project)}
    for step in steps:
        stack.push(step(project))
        seen[head(project)] = content(project)
    return project, stack, seen


def saved_and_opened(project, path):
    path = save_project(project, path)
    cache.clear()
    cache._entries[cache.identity(path)] = cache.parse_document(path)[0], 1     # as files of 4 MB and more are read
    project, stack = in_the_studio(path)
    steps = [node['delta'] for node in read_value(project, 'studio_state', edit_journal.KEY)['nodes'].values()]
    assert steps and all(isinstance(delta, JournalRecords) and isinstance(delta.text, PackedText) for delta in steps)
    return project, stack


@pytest.mark.parametrize('steps, said', [
    ([OTHER], None), ([WROTE], [True]), ([OTHER, WROTE], [True]), ([TOOK, WROTE], []), ([WROTE, TOOK], [True]),
    ([[*WROTE, *TOOK]], []), ([[*TOOK, *WROTE]], [True]), ([[*WROTE, *OTHER]], [True])])
def test_the_newest_step_that_names_the_mark_counts_in_the_text_too(steps, said):
    assert last_written([packed(step) for step in steps], PATH) == last_written(steps, PATH) == said


def test_a_text_without_the_mark_is_looked_through_and_not_read(monkeypatch):
    steps = [packed(OTHER[::2]) for _ in range(3)]
    monkeypatch.setattr(edit_journal.json, 'loads', lambda _text: pytest.fail('read for nothing'))
    assert last_written(steps, PATH) is None


@pytest.mark.parametrize('name', WAYS)
def test_every_step_is_reached_from_a_packed_file(tmp_path, small_files_too, name):
    project, _stack, seen = edited(tmp_path, WAYS[name])
    project, stack = saved_and_opened(project, tmp_path/'again.2byteproj')
    reaches_every_step(project, stack, seen)
    stack.checkout(list(seen)[-1])
    project, stack = saved_and_opened(project, tmp_path/'once more.2byteproj')     # after all these jumps
    reaches_every_step(project, stack, seen)


def test_an_emptied_caption_comes_back_beside_cuts(tmp_path, small_files_too):
    steps = (through, write('c20', ''), cut('c10', 100, -100), write('c21', ''), write('c20', 'again'), cut('c3', 50, 200))
    project, stack, seen = edited(tmp_path, steps)
    assert read_cue_by_id(project, 'c21').text == ''
    reaches_every_step(project, stack, seen)
    project, stack = saved_and_opened(project, tmp_path/'again.2byteproj')
    reaches_every_step(project, stack, seen)
    before = content(project)
    stack.push(write('c22', '')(project))
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert read_cue_by_id(project, 'c22').text == ''
    stack.undo()
    project, _stack = saved_and_opened(project, tmp_path/'last.2byteproj')
    assert content(project) == before
