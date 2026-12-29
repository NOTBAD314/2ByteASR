"""An automatic save of a long film: the captions are written out in the helper process, and say the same."""
import json
import os
import random

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_caption_answers_between_revisions_20261229 import edits
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects import frozen_json_text, studio_project
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.frozen_json_text import FrozenTextCache, _dto_list_part, dump, pretty
from twobyteasr.projects.studio_project import load_project, save_autosave_revision, save_project, save_project_revision
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.system import resident_worker
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


class Here:
    """The helper process's work, done in this one."""

    def __init__(self, broken=False):
        self.asked, self.broken = [], broken

    def call(self, job, payload, **_):
        import importlib
        import pickle
        name = job.split(':')[1]
        self.asked.append(name)
        if self.broken:
            return None
        function = getattr(importlib.import_module(job.split(':')[0]), name)
        return pickle.loads(pickle.dumps(function(pickle.loads(pickle.dumps(payload)))))


@pytest.fixture
def helper(monkeypatch):
    here = Here()
    monkeypatch.setattr(resident_worker, 'shared_worker', lambda: here)
    monkeypatch.setattr(frozen_json_text, 'ROWS_FROM', 20)
    monkeypatch.setattr(frozen_json_text, 'ROWS_PER_PIECE', 7)
    return here


def one_by_one(tree):
    return '[' + ','.join(dump(row.to_dict()) for row in tree) + ']'


@pytest.mark.parametrize('seed', range(8))
def test_the_same_text_after_any_edits(tmp_path, helper, seed):
    rng = random.Random(seed)
    path = save_project(recognised(seed, count=70), tmp_path / 'text.2byteproj')
    project, stack, cache, seen = opened(path), QUndoStack(), FrozenTextCache(), 0
    for _ in range(20):
        try:
            edits(project, stack, rng)
        except (ValueError, KeyError):              # this caption cannot be cut, joined or split there
            pass
        root = root_of(project)
        if root is None or len(root.tree) < 20:     # an edit without a short path: start again from the file
            project, stack = opened(path), QUndoStack()
            continue
        known = cache.known(root.tree)
        assert cache.prefetch_rows(root.tree) is (not known)
        text = _dto_list_part(root.tree, cache)
        assert ''.join(text) == one_by_one(root.tree) and len(text) < len(root.tree)
        cache.finish()
        seen += 1
    assert seen > 5


def cut(project, stack, at):
    stack.push(ripple_ranges_command(project, [(at, at + 700)]))


def captured(project):
    return StudioRevisionStore(project).persistence


@pytest.mark.parametrize('broken', (False, True))
def test_an_automatic_save_holds_the_same_captions(tmp_path, helper, monkeypatch, broken):
    helper.broken = broken
    asked = []
    project, stack = opened(save_project(recognised(3, count=70), tmp_path / 'auto.2byteproj')), QUndoStack()
    cut(project, stack, 9_000)
    monkeypatch.setattr(FrozenTextCache, 'dto', lambda self, value, _real=FrozenTextCache.dto: asked.append(value) or _real(self, value))
    tree = root_of(project).tree
    target, _ = save_autosave_revision(captured(project), base=tmp_path / 'auto', session_id='s')
    assert 'encode_rows' in helper.asked
    ids = {row.id for row in tree}
    assert sum(getattr(value, 'id', None) in ids for value in asked) == (len(tree) if broken else 0)
    assert json.loads(target.read_text(encoding='utf-8'))['cues'] == [row.to_dict() for row in tree]
    assert [cue.start_ms for cue in load_project(target).cues] == [row.start_ms for row in tree]


def test_a_formal_save_reuses_what_the_automatic_one_wrote(tmp_path, helper):
    """Both hold the same captions, so the second does not ask for them again."""
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    project, stack = opened(save_project(recognised(5, count=70), tmp_path / 'both.2byteproj')), QUndoStack()
    cut(project, stack, 9_000)
    revision = captured(project)
    if revision.content_token is None:
        from dataclasses import replace
        revision = replace(revision, content_token=object())
    assert isinstance(revision.cues, CaptionTree)
    save_autosave_revision(revision, base=tmp_path / 'auto', session_id='s')
    assert helper.asked.count('encode_rows') == 1
    save_project_revision(revision, tmp_path / 'both.2byteproj', compact=True)
    assert helper.asked.count('encode_rows') == 1
    written = json.loads((tmp_path / 'both.2byteproj').read_text(encoding='utf-8'))['cues']
    assert [(row['id'], row['start_ms'], row['text']) for row in written] == [
        (row.id, row.start_ms, row.text) for row in root_of(project).tree]


def test_a_short_film_or_a_tree_nobody_owns_is_written_here(tmp_path, helper, monkeypatch):
    project = opened(save_project(recognised(6, count=70), tmp_path / 'short.2byteproj'))
    tree = root_of(project).tree
    assert not FrozenTextCache(pretty).prefetch_rows(tree)
    assert not FrozenTextCache().prefetch_rows(type(tree).capture(tuple(tree)))
    assert not FrozenTextCache().prefetch_rows(tuple(tree))
    monkeypatch.setattr(frozen_json_text, 'ROWS_FROM', 71)
    assert not FrozenTextCache().prefetch_rows(tree)
    assert not helper.asked


@pytest.mark.parametrize('limit', (1, 2, 3, 5, 8))
def test_long_text_goes_out_in_parts_and_reads_the_same(limit):
    """A pair of halves is written as one character: it may not end up in two parts."""
    pieces = ['ab', '\ud83d\ude00' * 3 + 'x\ud83d' + 'yy\ude00', '兔白' * 9, '', '\U0001f600z', '\ud83d', '\ude00']
    parts = list(studio_project._text_chunks(pieces, limit))
    whole = ''.join(pieces)
    assert ''.join(parts) == whole and max(map(len, parts)) <= max(limit + 1, 2 * limit)
    for piece in pieces:
        cuts = list(studio_project._text_chunks([piece], limit))
        assert b''.join(part.encode('utf-8', studio_project.AS_JSON) for part in cuts) == piece.encode(
            'utf-8', studio_project.AS_JSON)
