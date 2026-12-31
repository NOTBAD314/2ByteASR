"""Real Studio commands, including replay of the exact same Qt stack."""
import copy
import os
import random
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import set_cues_timing_offset_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
from twobyteasr.timeline.studio_ripple_target import resolve
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, move_selection_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def native(monkeypatch):
    if not os.environ.get('TWOBYTE_TIMELINE_DLL'):
        pytest.skip('set TWOBYTE_TIMELINE_DLL to run the native command integration')
    monkeypatch.delenv('TWOBYTE_TIMELINE_EDITS', raising=False)


def project():
    p = SubtitleProject(media=StudioMedia('synthetic.mp4', duration_ms=300000),
                        cues=[StudioCue('one', 12000, 16000, '手改', speaker_id='S1'),
                              StudioCue('two', 19000, 21000, '原文', speaker_id='S1')])
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.render_settings['_cue_domain'] = 'timeline'
    p.video_tracks[0].clips[0].effects['custom'] = {'keys': [[0, 1], [100, 2]]}
    p.generation_metadata['translations'] = {'one': 'edited', 'two': 'other'}
    return p


def state(p):
    return copy.deepcopy((p.video_tracks, p.audio_tracks, p.av_track_groups,
                          sequence_of(p).to_dict(), p.cues, p.studio_state, p.generation_metadata))


def test_primary_under_playhead_beats_stale_selection():
    p = project()
    v2 = create_video_track(p, 'V2')
    v2.locked = False
    clip = add_video_clip(p, v2.id, p.media_pool[0].asset_id, timeline_in_ms=5000,
                          source_in_ms=0, source_out_ms=10000)
    view = SimpleNamespace(selected_video_track_id='V2', selected_video_clip_id='offscreen')
    assert resolve(p, 6500, True, timeline=view).start == 0
    view.selected_video_clip_id = clip.id
    assert resolve(p, 6500, True, timeline=view).start == 5000
    v2.locked = True
    assert resolve(p, 6500, True, timeline=view).start == 0
    with pytest.raises(ValueError):
        resolve(p, 0, False, timeline=view)


def test_native_cut_and_batch_preserve_rich_payload_and_branch(native):
    p = project()
    stack = QUndoStack()
    original = state(p)
    for operation in (
        lambda: playhead_edit_command(p, 'split', 9500),
        lambda: playhead_edit_command(p, 'ripple_start', 10400),
        lambda: playhead_edit_command(p, 'ripple_end', 280000),
        lambda: ripple_ranges_command(p, [(5000, 6000)]),
        lambda: move_selection_command(p, ClipSelection(video_ids={c.id for c in p.video_tracks[0].clips}), 100),
        lambda: set_cues_timing_offset_command(p, ['one', 'two'], 100),
        lambda: delete_selection_command(p, ClipSelection(video_ids={c.id for c in p.video_tracks[0].clips[:2]})),
    ):
        before = state(p)
        command = operation()
        assert state(p) == before
        stack.push(command)
        after = state(p)
        assert before != after and command._rust_edit.stats()[:2] == (1, 0)
        stack.undo()
        assert state(p) == before and command._rust_edit.stats()[:2] == (0, 1)
        stack.redo()
        assert state(p) == after and command._rust_edit.stats()[:2] == (1, 0)
    stack.undo()
    stack.push(playhead_edit_command(p, 'split', 14000))
    assert not stack.canRedo()
    stack.setIndex(0)
    assert state(p) == original


def test_q_reuses_survivor_without_expanding_ancestry(native):
    p = project()
    clip = p.video_tracks[0].clips[0]
    clip.effects.pop('custom')
    audio = p.audio_tracks[0].clips[0]
    audio.gain_db = -8
    original = state(p)
    stack = QUndoStack()
    for n in range(1, 51):
        stack.push(playhead_edit_command(p, 'ripple_start', 80))
        v, a = p.video_tracks[0].clips[0], p.audio_tracks[0].clips[0]
        assert (v.id, a.id, a.linked_video_clip_id) == (clip.id, audio.id, clip.id)
        assert a.source_in_ms == v.source_in_ms == n*80
        assert a.timeline_in_ms == v.timeline_in_ms == 0
        assert a.gain_db == -8
        assert not sequence_of(p).segment_lineage
    final = state(p)
    stack.setIndex(0)
    assert state(p) == original
    stack.setIndex(50)
    assert state(p) == final


def test_lost_native_handle_does_not_break_replay(native):
    p = project()
    command = playhead_edit_command(p, 'ripple_start', 1500)
    before = state(p)
    command.redo()
    after = state(p)
    command._rust_edit.close()
    command.undo()
    assert command._rust_edit is None and state(p) == before
    command.redo()
    assert state(p) == after


def test_moved_keyframes_owned_once_and_never_lent_to_live_rows(native):
    p = project()
    item = p.video_tracks[0].clips[0]
    command = move_selection_command(p, ClipSelection(video_ids={item.id}), 200)
    key = p.video_tracks[0].id, item.id
    old = command._before[0].rows[key]
    new = command._after[0].rows[key]
    assert old.effects is new.effects and old.effects is not item.effects
    command.redo()
    p.video_tracks[0].clips[0].effects['custom']['keys'][0][1] = 99
    command.undo()
    assert p.video_tracks[0].clips[0].effects['custom']['keys'][0][1] == 1
    command.redo()
    assert p.video_tracks[0].clips[0].effects['custom']['keys'][0][1] == 1


def test_python_only_and_retimed_lane_keep_legacy_mapping(monkeypatch):
    p = project()
    monkeypatch.setenv('TWOBYTE_TIMELINE_EDITS', '0')
    assert playhead_edit_command(p, 'split', 5000)._rust_edit is None
    monkeypatch.delenv('TWOBYTE_TIMELINE_EDITS')
    clip = p.video_tracks[0].clips[0]
    clip.playback_rate = 2
    clip.timeline_out_ms = sequence_of(p).segments[0].timeline_out_ms = 150000
    cmd = playhead_edit_command(p, 'ripple_end', 75000)
    assert cmd._rust_edit is None
    cmd.redo()
    assert p.video_tracks[0].clips[0].source_out_ms == 150000


def test_randomized_full_undo_redo(native):
    p = project()
    stack, rng = QUndoStack(), random.Random(4201)
    initial = state(p)
    for _ in range(220):
        clips = p.video_tracks[0].clips
        c = max(clips, key=lambda item: item.timeline_out_ms - item.timeline_in_ms)
        op = rng.randrange(5)
        if op == 0 or len(clips) < 2:
            cmd = playhead_edit_command(p, 'split', (c.timeline_in_ms + c.timeline_out_ms) // 2)
        elif op == 1:
            cmd = playhead_edit_command(p, 'ripple_start', c.timeline_in_ms + rng.randint(1, 8))
        elif op == 2:
            cmd = playhead_edit_command(p, 'ripple_end', c.timeline_out_ms - rng.randint(1, 8))
        elif op == 3 or len(clips) < 5:
            cmd = move_selection_command(p, ClipSelection(video_ids={v.id for v in clips}), rng.randint(1, 9))
        else:
            smallest = min(clips, key=lambda item: item.timeline_out_ms - item.timeline_in_ms)
            cmd = delete_selection_command(p, ClipSelection(video_ids={smallest.id}))
        stack.push(cmd)
        assert cmd._rust_edit is not None
    final = state(p)
    stack.setIndex(0)
    assert state(p) == initial
    stack.setIndex(220)
    assert state(p) == final
