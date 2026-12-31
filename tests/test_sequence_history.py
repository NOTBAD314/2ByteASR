"""Ownership and branch invariants for rich Studio media commands."""
from copy import deepcopy
import json
import random

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_rust_edit import project, state
from twobyteasr.timeline.sequence_history import Ancestors
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import EditSequence, sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def test_legacy_ancestry_and_shared_tails():
    lineage = {'parent': ['older', 'origin']}
    previous = 'parent'
    for i in range(1500):
        node = Ancestors.child(lineage, previous)
        if i:
            assert node.tail is lineage[previous]
        lineage[str(i)] = node
        previous = str(i)
    assert node[-1] == 'origin' and node == tuple(node)
    assert len(node) == 1502 and deepcopy(node) is node
    assert list(node)[-3:] == ['parent', 'older', 'origin']


def test_random_mixed_history_with_keyframes_and_reopen():
    p, stack, rng = project(), QUndoStack(), random.Random(4793)
    p.video_tracks[0].clips[0].transform.position_x = .28
    p.audio_tracks[0].clips[0].gain_db = -4.0
    initial = state(p)
    for i in range(36):
        clip = p.video_tracks[0].clips[-1]
        op = i % 4
        before = state(p)
        if op == 0:
            cmd = playhead_edit_command(p, 'split', clip.timeline_in_ms + rng.randint(500, 2500))
        elif op == 1:
            cmd = playhead_edit_command(p, 'ripple_start', clip.timeline_in_ms + rng.randint(50, 100))
        elif op == 2:
            cmd = playhead_edit_command(p, 'ripple_end', clip.timeline_out_ms - rng.randint(50, 100))
            assert not cmd._after[3].shell.segment_lineage
            assert len(cmd._after[3].shell.segments) == 1
        else:
            cmd = move_selection_command(p, ClipSelection(video_ids={clip.id}), 50)
        stack.push(cmd)
        after = state(p)
        saved = json.loads(json.dumps(sequence_of(p).to_dict()))
        assert EditSequence.from_dict(saved).to_dict() == saved
        stack.undo()
        assert state(p) == before
        stack.redo()
        assert state(p) == after
    stack.undo()
    clip = p.video_tracks[0].clips[-1]
    stack.push(playhead_edit_command(p, 'split', clip.timeline_in_ms + 300))
    assert not stack.canRedo()
    stack.setIndex(0)
    assert state(p) == initial
    p.video_tracks[0].locked = True
    with pytest.raises(ValueError):
        playhead_edit_command(p, 'split', 1000)
