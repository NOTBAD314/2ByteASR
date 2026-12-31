"""Manual curves respect the accepted audio and picture locks, including in delayed batches."""
from copy import deepcopy
import os

import pytest

from tests.test_r2_timeline_lab import close_writers, opened, project, reopened, sp
from twobyteasr.timeline.audio_keyframes import KEY, Keyframe, edit_keyframe_command
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_media_commands import TrackStateCommand
from twobyteasr.timeline.studio_track_gain import audio_track_locked


@pytest.fixture(autouse=True)
def isolated():
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox and the release writer')


def lock(page, track):
    def toggle(working):
        tracks = working.audio_tracks if track == 'A1' else working.video_tracks
        next(row for row in tracks if row.id == track).locked = True

    page.undo_stack.push(TrackStateCommand(page.project, 'lock', toggle))
    assert audio_track_locked(page.project, 'A1')


@pytest.mark.parametrize('track', ['A1', 'V1'])
@pytest.mark.parametrize('route', ['single', 'macro'])
def test_late_key_after_lock_is_rejected_before_projection(tmp_path, track, route):
    page = opened(project(), tmp_path)
    stack = page.undo_stack
    cmd = edit_keyframe_command(page.project, 'A1', point=Keyframe(700, -5.))
    lock(page, track)
    before, head, index = page.path.read_bytes(), page.head, stack.index()
    if route == 'macro':
        stack.beginMacro('batch')
    try:
        with pytest.raises(ValueError, match='锁定'):
            stack.push(cmd)
    finally:
        if route == 'macro':
            stack.endMacro()
    assert stack.index() == index and page.head == head == page.authority.head
    assert not page.saved()['studio_state'].get(KEY)
    assert page.path.read_bytes() == before


@pytest.mark.parametrize('track', ['A1', 'V1'])
@pytest.mark.parametrize('path', ['fields', 'captions', 'full', 'unlock', 'delete'])
def test_rust_rechecks_locked_parent_for_batched_curve_edits(tmp_path, track, path):
    page = opened(project(['source']), tmp_path)
    page.undo_stack.push(edit_keyframe_command(page.project, 'A1', point=Keyframe(700, -5.)))
    lock(page, track)
    core = page.authority
    head, revision = core.head, core.client.revision
    before = page.saved()['studio_state'][KEY]
    new = deepcopy(before)
    new['A1']['manual'][0][1] = -17.
    records = [[['studio_state', KEY], [before], [new]]]
    if path == 'captions':
        records.insert(0, [['cues', 0, 'start_ms'], [0], [50]])
    if path == 'full':
        records.insert(0, [['av_track_groups', 0, 'linked'], [True], [False]])
    if path == 'unlock':
        group = 'audio_tracks' if track == 'A1' else 'video_tracks'
        records.insert(0, [[group, 0, 'locked'], [True], [False]])
    if path == 'delete':
        records = [[['studio_state', KEY], [before], []]]
    with pytest.raises(RuntimeError, match='locked audio'):
        core.client.request('studio_edit', parent=head, target='stale', delta=records)
    assert core.head == head and core.client.revision == revision
    assert page.saved()['studio_state'][KEY] == before
    assert page.saved()['cues'][0]['start_ms'] == 0


def test_macro_cannot_replace_a_newer_curve_and_accepted_keys_round_trip(tmp_path):
    page = opened(project(), tmp_path)
    stack = page.undo_stack
    stale = edit_keyframe_command(page.project, 'A1', point=Keyframe(700, -5.))
    stack.beginMacro('valid')
    stack.push(edit_keyframe_command(page.project, 'A1', point=Keyframe(500, -2.)))
    stack.endMacro()
    head = page.head
    stack.beginMacro('stale')
    try:
        with pytest.raises(ValueError, match='已改变'):
            stack.push(stale)
    finally:
        stack.endMacro()
    assert stack.index() == 1 and page.head == head == page.authority.head
    assert page.saved()['studio_state'][KEY]['A1']['manual'] == [[500, -2., 'linear']]
    stack.undo()
    assert not page.saved()['studio_state'].get(KEY)
    stack.redo()
    assert reopened(page.path, page).saved()['studio_state'][KEY]['A1']['manual'] == [[500, -2., 'linear']]


def test_ripple_carries_unlocked_keys_and_locked_music_keeps_manual_curve(tmp_path):
    p = project()
    p.audio_tracks.append(sp.AudioTrack('A2', 'music', [], locked=True))
    curve = [[3000, -6., 'linear']]
    p.studio_state[KEY] = dict(A1=dict(manual=deepcopy(curve)),
                               A2=dict(manual=deepcopy(curve), duck=deepcopy(curve)))
    page = opened(p, tmp_path)
    before = page.saved()['studio_state'][KEY]
    page.undo_stack.push(ripple_ranges_command(page.project, [(500, 1500)], locked_speakers=set()))
    after = page.saved()['studio_state'][KEY]
    assert after['A1']['manual'] == after['A2']['duck'] == [[2000, -6., 'linear']]
    assert after['A2']['manual'] == curve
    page.undo_stack.undo()
    assert page.saved()['studio_state'][KEY] == before
    page.undo_stack.redo()
    assert reopened(page.path, page).saved()['studio_state'][KEY] == after
