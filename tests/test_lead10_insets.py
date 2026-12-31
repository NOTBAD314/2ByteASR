"""An exact millisecond may be an inset even when it displays at a rounded cue edge."""
import pytest

from tests.test_speed_k_axis import timeline, manual, evidence
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import karaoke_timing as kt
from twobyteasr.timeline.clip_speed import clip_speed_command, clip_timing_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command


@pytest.mark.parametrize('timeline', [2407, 2401, 2400], indirect=True)
@pytest.mark.parametrize('edge', [False, True])
@pytest.mark.parametrize('split', [False, True])
def test_inset_aligned_to_integer_tick_survives_rounded_cue(timeline, tmp_path, edge, split):
    p, stack, key = timeline
    original = manual(p, [0, 293, 1000] if edge else [1, 293, 999])
    asr = evidence(p)
    start = p.cues[0].start_ms
    stack.push(clip_timing_command(p, [('V1', key)], rate=8))
    cue = p.cues[0]
    assert kt.status(cue) == 'ok'
    expected = [round((start + v - 2000) / 8) - round((start - 2000) / 8) for v in original['marks']]
    assert kt.timing_of(cue)['marks'] == expected
    if split:
        stack.push(clip_edit_command(p, 'V1', 'split', clip_id=key, time_ms=2125))
    restored = load_project(save_project(p, tmp_path/'axis.2byteproj'))
    ids = [('V1', c.id) for c in restored.video_tracks[0].clips[1:-1]]
    assert len(ids) == 1 + split
    stack.push(clip_timing_command(restored, ids, rate=1))
    assert evidence(restored) == asr
    assert kt.timing_of(restored.cues[0]) == original
    stack.undo()
    assert kt.timing_of(restored.cues[0])['marks'] == expected
    stack.redo()
    assert kt.timing_of(restored.cues[0]) == original


@pytest.mark.parametrize('timeline', [2407, 2401], indirect=True)
def test_inset_after_drag_and_two_more_changes(timeline, tmp_path):
    p, stack, key = timeline
    original = manual(p, [1, 293, 999])
    stack.push(clip_speed_command(p, 'V1', key, 8))
    p = load_project(save_project(p, tmp_path/'new.2byteproj'))
    p.cues[0].transform['karaoke']['marks'][1] = 48
    dragged = p.cues[0].start_ms + 48
    for rate in (4, 2, 1):
        stack.push(clip_speed_command(p, 'V1', key, rate))
    original['marks'][1] = 2000 + (dragged-2000)*8 - p.cues[0].start_ms
    assert kt.timing_of(p.cues[0]) == original
