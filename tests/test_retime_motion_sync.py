"""Compare rendered mask alphas, poses, gain and acoustic word animation across actual edit commands."""
from copy import deepcopy
from fractions import Fraction
from dataclasses import asdict

import numpy as np
import pytest
from tests.test_clip_speed import film

from twobyteasr.caption_style.word_animation import build_word_animation
from twobyteasr.playback.playback_plan import PlaybackPlan
from twobyteasr.timeline.audio_keyframes import track_curve
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
from twobyteasr.timeline.studio_caption_timeline import _remember
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.video_keyframes import sampled_transform


def motion_fixture(film):
    p = film.project
    for asset in p.media_pool:
        asset.offline = False
    c = film.main[1]
    mask = ObjectMask('moving', (Key(4400, Shape.box('rect', (.05, .25, .25, .75))),
                                 Key(6800, Shape.box('rect', (.45, .25, .65, .75)))),
                      'blur', start_ms=4250, end_ms=7450)
    c.effects['object_masks'] = [mask.to_dict()]
    c.effects['video_keyframes'] = {'position_x': [[4400, .15, 'linear'], [6800, .55, 'linear']]}
    c.effects['colorGradeV1'] = {'keyframes': {'exposure': [[400, 0.], [2800, 1.]]}}
    lane = p.audio_tracks[0].id
    p.studio_state['audio_keyframes'] = {lane: {'manual': [[4400, -9., 'linear'], [6800, -3., 'linear']]}}
    return c.id, lane


def read_pose(p, at, lane):
    plan = PlaybackPlan(p, 0)
    ((track, clip),) = plan.video_at(at)
    tick = plan.video_source_ms(track, clip, at)
    mask = ObjectMask.from_dict(clip.effects['object_masks'][0])
    pos = sampled_transform(asdict(clip.transform), clip.effects, tick)['position_x']
    gain = track_curve(p, lane).at(at)
    return tick, pos, gain, mask.active_at(tick), mask.alpha(tick, (128, 72))


@pytest.mark.parametrize('rate', [.5, .75, 1.25, 1.5, 2., 4., 8.])
def test_source_keyed_pixels_and_manual_db_curve_share_the_same_moments(film, rate):
    p = film.project
    ident, lane = motion_fixture(film)
    # Positions chosen for an unambiguous integer timeline tick at every tested speed.
    expected = {t: read_pose(p, t, lane) for t in (4120, 4600, 5200, 5800, 6400, 7000, 7600)}
    assert any(np.max(a[-1]) for a in expected.values())
    before = deepcopy(film.main[1].effects)
    film.stack.push(clip_timing_command(p, [('V1', ident)], rate=rate))
    after = film.main[1]
    assert after.effects['object_masks'] == before['object_masks']
    assert after.effects['video_keyframes'] == before['video_keyframes']
    assert [x[0] for x in after.effects['colorGradeV1']['keyframes']['exposure']] == [
        round(t/Fraction(str(rate))) for t in (400, 2800)]
    for tick, old in expected.items():
        instant = 4000 + round((tick-4000)/rate)
        actual = read_pose(p, instant, lane)
        assert actual[:2] == old[:2]
        assert actual[2] == pytest.approx(old[2], abs=.005)
        assert actual[3] is old[3]
        np.testing.assert_array_equal(actual[4], old[4])
    # A real razor before the second key must keep its source-time mask and interpolation.
    cut = 4000 + round(1200/rate)
    film.stack.push(clip_edit_command(p, 'V1', 'split', clip_id=ident, time_ms=cut))
    actual = read_pose(p, 4000 + round(2400/rate), lane)
    np.testing.assert_array_equal(expected[6400][4], actual[4])
    film.stack.undo()
    film.stack.undo()
    assert film.main[1].effects == before


def test_word_motion_reads_retimed_units_without_rewriting_recognition(film):
    p = film.project
    c = p.cues[2]
    c.text = c.original_text = '声画'
    c.evidence_refs = ['spoken']
    times = [(4100, 4600), (4700, 5400)]
    words = [dict(text=c.text[j], char_start=j, char_end=j+1, start_ms=a, end_ms=b, evidence_ref='spoken')
             for j, (a, b) in enumerate(times)]
    p.asr_evidence['spoken'] = dict(text=c.text, start_ms=c.start_ms, end_ms=c.end_ms, words=deepcopy(words))
    _remember(p, c, c, words, 'exact_token_text')
    untouched = deepcopy(p.asr_evidence)
    fx = {'word_highlight': {'type': 'word_reveal'}}
    film.stack.push(clip_timing_command(p, [('V1', film.main[1].id)], rate=2))
    plan = build_word_animation(p, p.cues[2], effect=fx)
    assert plan['duration_ms'] == 750
    assert [(s['spoken'], s['start_ms'], s['end_ms']) for s in plan['spans']] == [
        ('声', 50, 300), ('画', 350, 700)]
    assert p.asr_evidence == untouched
    film.stack.undo()
    assert p.asr_evidence == untouched
