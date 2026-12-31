"""A still-active watch can deliver and be undone even when an edit delayed it."""
import json
import os
import time

from PySide6.QtTest import QTest
import pytest

from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.recognition.background_lyrics import SPEAKER_ID
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, seal_undo_merge

from .test_studio_retired_project_resources import assign, drain, fixture, page  # noqa: F401


def _write_result(p, folder):
    cue = read_cue_by_id(p, 'same')
    line = {k: getattr(cue, k) for k in ('id', 'text', 'start_ms', 'end_ms', 'speaker_id')}
    request = 'a' * 32
    path = folder / ('background_lyrics.' + request + '.json')
    path.write_text(json.dumps(dict(status='completed', request=request, project_id=p.project_id,
                                    lines=[line])), encoding='utf8')


def test_current_watch_can_still_publish_after_edit_then_undo(page, tmp_path):  # noqa: F811
    if os.getenv('TWOBYTE_UNIFIED_STUDIO') != '1':
        pytest.skip('requires the isolated Rust document worker')
    target = fixture(tmp_path / 'live', pending=True)
    page._speaker_structure_changed = lambda: None
    assign(page, target)
    p = page.project
    core = bind(p)
    try:
        first = core.head
        original = read_cue_by_id(p, 'same').speaker_id
        stack = page.undo_stack
        stack.beginMacro('current edit')
        try:
            _write_result(p, target.parent)
            page._lyrics_watcher.directoryChanged.emit(str(target.parent))
            assert read_cue_by_id(p, 'same').speaker_id == original
        finally:
            stack.endMacro()
        limit = time.monotonic() + 3
        while stack.count() == 0 and time.monotonic() < limit:
            QTest.qWait(15)
        assert stack.count() == 1 and core.head != first
        assert read_cue_by_id(p, 'same').speaker_id == SPEAKER_ID
        assert core.client.request('studio_snapshot')['cues'][0]['speaker_id'] == SPEAKER_ID
        assert not page._lyrics_watcher.directories()
        stack.undo()
        assert core.head == first and read_cue_by_id(p, 'same').speaker_id == original
        assert core.client.request('studio_snapshot')['cues'][0]['speaker_id'] == original
    finally:
        release(p)


def test_old_delivery_cannot_cross_close_to_identical_path(page, tmp_path):  # noqa: F811
    target = fixture(tmp_path / 'again', pending=True)
    assign(page, target)
    original = page.project
    old = page._lyrics_watcher
    page._close_project_session('project_switch')
    assign(page, target)
    assert page.project is not original
    current = page._lyrics_watcher
    assert current is not old
    old.directoryChanged.emit(str(target.parent))
    drain()
    assert current.directories() and not page.undo_stack.count()
    assert read_cue_by_id(page.project, 'same').text == 'original'


@pytest.mark.parametrize('separate_visits', [True, False])
def test_completed_group_does_not_erase_a_following_group(page, tmp_path, separate_visits):  # noqa: F811
    target = fixture(tmp_path / 'edits')
    assign(page, target)
    p = page.project
    core = bind(p)
    try:
        stack = page.undo_stack
        for title, value in [('first', 'one'), ('second', 'two')]:
            if separate_visits and stack.count():
                seal_undo_merge(stack)
            stack.beginMacro(title)
            try:
                stack.push(SetCueFieldsCommand(p, 'same', {'text': value}, title))
            finally:
                stack.endMacro()
            assert not stack.recording and not stack.macro_depth
        assert read_cue_by_id(p, 'same').text == 'two'
        if core is not None:
            assert core.client.request('get', id='cue:same')['text'] == 'two'
        merged = core is not None and not separate_visits
        assert stack.count() == (1 if merged else 2)
        expected = ('original',) if merged else ('one', 'original')
        for value in expected:
            stack.undo()
            assert read_cue_by_id(p, 'same').text == value
            if core is not None:
                assert core.client.request('get', id='cue:same')['text'] == value
    finally:
        release(p)
