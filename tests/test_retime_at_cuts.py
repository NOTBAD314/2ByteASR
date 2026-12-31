"""The Studio curve is baked at the selected cuts. No consumer needs an interpolating decoder."""
from copy import deepcopy
from fractions import Fraction

import pytest

from tests.test_clip_speed import film
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.retime_curve import durations_at_cuts


def selected(p):
    return [('V1', c.id) for c in p.video_tracks[0].clips]


@pytest.mark.parametrize('shape', ['linear', 'smooth'])
def test_baked_step_curve_keeps_source_order_and_history(film, shape):
    from twobyteasr.projects.studio_project import save_project, load_project
    p = film.project
    original = deepcopy(p.to_dict())
    clip_ids = selected(p)
    curve = ('.5', '2', shape)
    command = clip_timing_command(p, reversed(clip_ids), speed_curve=curve, pitch_cents=-225)
    assert p.to_dict() == original
    i = film.stack.index()
    film.stack.push(command)
    assert film.stack.index() == i + 1
    assert selected(p) == clip_ids
    assert [(c.source_in_ms, c.source_out_ms) for c in film.main] == [(0, 4000), (4000, 8000), (8000, 12000)]
    assert film.main[-1].timeline_out_ms == 9600
    assert all(a.timeline_out_ms == b.timeline_in_ms and a.playback_rate < b.playback_rate
               for a, b in zip(film.main, film.main[1:]))
    assert all(c.effects['playbackPitchV1']['cents'] == -225 for c in film.main)
    for i, c in enumerate(film.main):
        u = c.timeline_out_ms/9600
        area = u*u/2 if shape == 'linear' else u**3 - u**4/2
        assert abs((.5*u + 1.5*area)*9600 - 4000*(i+1)) <= 1.01
        audio = next(a for a in p.audio_tracks[0].clips if a.linked_video_clip_id == c.id)
        assert (audio.timeline_out_ms, audio.playback_rate) == (c.timeline_out_ms, c.playback_rate)
    changed = deepcopy(p.to_dict())
    film.stack.undo()
    assert p.to_dict() == original
    film.stack.redo()
    assert p.to_dict() == changed
    reopened = load_project(save_project(p, film.folder/'steps.2byteproj'))
    assert [c.playback_rate for c in reopened.video_tracks[0].clips] == [c.playback_rate for c in film.main]
    clip_timing_command(reopened, selected(reopened), rate=1).redo()
    assert [c.timeline_out_ms for c in reopened.video_tracks[0].clips] == [4000, 8000, 12000]
    assert [(c.start_ms, c.end_ms) for c in reopened.cues] == [(i*2000, i*2000+1500) for i in range(6)]


@pytest.mark.parametrize('kw', [dict(ripple=False), dict(rate=2), dict(duration_ms=500), dict(speed_curve=(0,2,'linear')),
                                dict(speed_curve=(1, 1, 'unknown')), dict(speed_curve=(1, 9, 'smooth'))])
def test_no_partial_retime_for_invalid_curve(film, kw):
    p = film.project
    before = film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(p, selected(p), **{'speed_curve': (.5, 2, 'linear'), **kw})
    with pytest.raises(ValueError):
        clip_timing_command(p, selected(p)[::2], speed_curve=(.5, 2, 'linear'))
    assert film.everything() == before


def test_no_drift_from_rounding_each_cell():
    lengths = [4111, 4123, 4017, 4311, 4141] * 9
    got = durations_at_cuts(lengths, '0.75', '1.5', 'smooth')
    assert sum(got) == round(Fraction(sum(lengths)*8, 9))
    assert all(a > 0 for a in got)
