"""Paths that need two or more of the six patches at once (time + perf + safe + asr). Each patch's own tests use one."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests import test_a_history_jump_keeps_the_cut_mark as joined
from tests.test_a_history_jump_keeps_the_cut_mark import app  # noqa: F401
from tests import test_a_packed_history_keeps_the_cut_mark_20261229 as packed
from tests.test_a_packed_history_keeps_the_cut_mark_20261229 import small_files_too  # noqa: F401
from tests.test_a_speed_change_goes_with_the_other_edits import HISTORY, back, quick, slow_all
from tests import test_history_returns_to_every_step as steps_of
from tests.test_history_returns_to_every_step import head, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects import edit_journal
from twobyteasr.projects import project_read_cache as cache
from twobyteasr.projects.document_read import read_value
from twobyteasr.projects.edit_journal import JournalRecords, PackedText
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command


def reopened(project, path):
    """Saved and opened as a file of 4 MB and more is: its history stays packed."""
    path = save_project(project, path)
    cache.clear()
    cache._entries[cache.identity(path)] = cache.parse_document(path)[0], 1
    project = opened(path)
    stack = workspace(project)[1]
    steps = [node['delta'] for node in read_value(project, 'studio_state', edit_journal.KEY)['nodes'].values()]
    assert steps and all(isinstance(step, JournalRecords) and isinstance(step.text, PackedText) for step in steps)
    return project, stack


FOUND = ('words', 'word_base_words', 'word_alignment', 'word_base_alignment', 'word_recovery', 'evidence_clock_offset_ms')


def content(project):
    """All a user sees, but not whether an opening has found the words of a caption that had none (plain main does that too)."""
    payload = steps_of.content(project)
    for receipt in payload['studio_state'].get('caption_timeline', {}).get('instances', {}).values():
        for name in FOUND:
            receipt.pop(name, None)
    return payload


def edited(folder, steps, own_words=False):
    if own_words:                                       # captions that have their word times: everything is compared
        project, stack, _seen = joined.edited(folder, True, ())
    else:
        project, stack, _seen = packed.edited(folder, ())
    seen = {head(project): content(project)}
    for step in steps:
        stack.push(step(project))
        seen[head(project)] = content(project)
    return project, stack, seen


def reaches_every_step(project, stack, seen):
    for node in (*reversed(seen), *seen, *list(seen)[1::2], *list(seen)[::-2]):
        assert head(project) == node or stack.checkout(node)
        assert content(project) == seen[node]


def speeds(project):
    return [clip.playback_rate for clip in project.video_tracks[0].clips]


def split_at(ms):
    return lambda project: playhead_edit_command(project, 'split', ms)


def cut_out(start, end):
    return lambda project: ripple_ranges_command(project, [(start, end)])


WAYS = {**HISTORY,
        'twenty times as fast between cuts': (split_at(9000), split_at(21_000), cut_out(1000, 1900), quick('20', 1), cut_out(3000, 3400),
                                              slow_all, back),
        'a hundredth': (split_at(4000), quick('1/100'), cut_out(2000, 90_000), back)}


@pytest.mark.parametrize('locked', [False, True], ids=['as delivered', 'with the save lock'])
@pytest.mark.parametrize('own_words', [True, False], ids=['words', 'no words'])
@pytest.mark.parametrize('name', WAYS)
def test_every_speed_and_cut_is_reached_from_a_packed_file(tmp_path, small_files_too, monkeypatch, name, own_words, locked):  # noqa: F811
    if name == 'a hundredth' and not own_words:
        pytest.skip('plain main 447ced57 refuses this jump too: cuts, captions without words, opened again')
    if locked:
        monkeypatch.setenv('TWOBYTEASR_EXPERIMENT_SAVE_LOCK', '1')
    project, stack, seen = edited(tmp_path, WAYS[name], own_words)
    fast = speeds(project)
    reaches_every_step(project, stack, seen)
    stack.checkout(list(seen)[-1])
    project, stack = reopened(project, tmp_path / 'again.2byteproj')
    assert speeds(project) == fast
    reaches_every_step(project, stack, seen)
    stack.checkout(list(seen)[-1])
    project, stack = reopened(project, tmp_path / 'once more.2byteproj')
    while stack.canUndo():
        stack.undo()
        assert content(project) == seen[head(project)]
    while stack.canRedo():
        stack.redo()
        assert content(project) == seen[head(project)]
    assert speeds(project) == fast


def test_a_speed_over_eight_is_still_there_with_its_steps_when_read_the_plain_way(tmp_path, small_files_too):  # noqa: F811
    project, _stack, _seen = edited(tmp_path, (split_at(9000), quick('20')))
    assert 20. in speeds(project)
    again = load_project(save_project(project, tmp_path / 'plain.2byteproj'))
    assert speeds(again) == speeds(project)
    assert len(read_value(again, 'studio_state', edit_journal.KEY)['nodes']) >= 2
