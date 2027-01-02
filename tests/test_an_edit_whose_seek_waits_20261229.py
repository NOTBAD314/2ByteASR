"""With many captions an edit is painted first and sought a moment later. What the page asks for in between is not its plan.

Until 2026-12-29 the old plan, asked for once more in that moment, let the cut-away film be heard again, the new plan
was taken in at a place that had not moved yet, and the picture went on before its seek: a jump, and a gap in the BGM.
"""
from __future__ import annotations

import threading

import pytest

from tests.test_speed_edit_continuity_20261229 import (  # noqa: F401 (page is a fixture)
    BGM, FILM_A, RATE, at_speed, buffered, facade, film, gaps, lanes, page, passes, pull, ring)      # first: it makes the QApplication
from tests.test_edit_continuity_20261228 import Plan  # isort: skip
from tests.test_playback_delivery_20261228 import endpoint  # noqa: F401 (a fixture)  # isort: skip
from twobyteasr.studio.edit_continuity import FORGOTTEN_MS, continuity_of

np = pytest.importorskip('numpy')
SPEEDS = [.5, 1., 1.25, 1.5, 2.]


def test_a_request_says_whether_the_edit_has_moved_the_time_yet():
    engine, _ = facade()

    def asked():
        engine.synchronize(dict(source_path='bgm.wav', source_ms=100, project_ms=100, track_id='A2'), audible=True, paused=True,
                           transport_rate=1., volume=1.)
        said = engine._last_payload['timeline']
        return said['edit'], said['continuous'], said['offset_ms']
    assert asked() == (False, False, 0)
    engine.hold_timeline()
    assert asked() == (True, True, 0)
    engine.move_timeline(-2000)
    assert asked() == (False, True, -2000)
    engine.hold_timeline()                      # the next edit
    assert asked() == (True, True, -2000)
    engine.move_timeline(0)                     # one that moves nothing has said so too
    assert asked() == (False, True, -2000)
    engine.hold_timeline()
    engine.release_timeline()                   # an edit that came to nothing
    assert asked()[:2] == (False, False)
    engine.hold_timeline(3)                     # only the sound changes: its plan is there at once
    assert engine._timeline_edit is False


@pytest.mark.parametrize('speed', SPEEDS)
@pytest.mark.parametrize('move', [0, -700], ids=['W', 'Q'])
def test_what_is_asked_for_while_the_edit_waits_changes_nothing(endpoint, tmp_path, speed, move):   # noqa: F811
    a, b, bgm = film(tmp_path / 'a.wav', FILM_A, 0), film(tmp_path / 'b.wav', -.2, 0), film(tmp_path / 'bgm.wav', 0, BGM)

    def ask(clip, at, *, offset=0, on=True, edit=False, paused=True, generation=1):
        layers = [dict(track_id=t, audio_track_id=t, source_path=p, source_ms=at, project_ms=at, gain_db=0., playback_rate=1.)
                  for t, p in (('A1', clip), ('A2', bgm))]
        endpoint.synchronize(dict(layers[0], mix_layers=layers, audible=True, paused=paused, transport_rate=speed, clip_rate=1.,
                                  volume=1., session_generation=1, transport_generation=(generation, 0),
                                  timeline=dict(epoch=1, offset_ms=offset, continuous=on, edit=edit)))

    def settled():
        buffered(endpoint, 4800)
        if endpoint._continuation is not None:
            endpoint._continuation_ready(endpoint._continuation)
    ask(a, 1000, on=False)
    buffered(endpoint, 4800)
    ask(a, 1000, on=False, paused=False)
    device = endpoint.device
    before = pull(device, 4800)
    endpoint.gate(dict(session_generation=1, timeline_epoch=1, tracks=['A1'], from_ms=None, offset_ms=0, more=True))
    generation, gates = device._generation, list(device._gates)
    ask(a, 1100, edit=True)                             # the page's own round, still the plan before the edit
    waiting = [pull(device, 960)]
    ask(b, 1100, edit=True)                             # and once the edit is made, but before it is sought
    for _ in range(7):                                  # 160 ms in all: at half speed the filter needs over 80 to end
        buffered(endpoint, 960)
        waiting.append(pull(device, 960))
    assert endpoint._continuation is None and device._generation == generation and device._gates == gates
    waiting = np.concatenate(waiting)
    # To the sample what the same stream gives when nothing is asked for meanwhile: the film ends, the BGM goes on.
    alone, number = ring(speed)
    alone.append(lanes(np.full(RATE * 2, FILM_A), np.full(RATE * 2, BGM)).tobytes(), number, threading.Event())
    assert np.abs(before - pull(alone, 4800)).max() < 1e-3
    alone.gate_lanes(('A1',), more=True)
    assert np.abs(waiting - np.concatenate([pull(alone, 960) for _ in range(8)])).max() < 1e-3
    assert abs(waiting[-1, 0]) < 1e-3 and gaps(waiting[:, 1], BGM) == 0
    place = device.timeline_position()
    ask(b, 1100 + move, offset=move, generation=2)
    settled()
    assert device._generation == generation + 1 and not device._gates
    assert device.timeline_position() == place + move * 48 and endpoint._timeline_applied_ms == move
    after = [pull(device, 960)]
    for _ in range(12):
        buffered(endpoint, 960)
        after.append(pull(device, 960))
    after = np.concatenate(after)
    assert (after[:, 0] < 1e-3).all() and (after[-2400:, 0] < -.18).all()        # never the old film again (.2), then the next (-.2)
    assert gaps(np.concatenate([before[960:], waiting, after])[:, 1], BGM) == 0


@pytest.mark.parametrize('speed', SPEEDS)
@pytest.mark.parametrize('waits', [20, 90, 300])
def test_the_picture_does_not_go_on_before_the_edits_own_seek(page, speed, waits):   # noqa: F811
    at_speed(page, speed)
    owner = continuity_of(page)
    at = page.timeline.playhead_ms = 5000
    assert owner.begin((), at)
    page.project.plan = Plan(cut=2000, removed=3000)
    owner.edited(2000, at)                               # a Q: the film goes on, 3 s earlier in the project
    page._published_seek = object()
    owner.finish_edit()                                  # the captions are still to be painted
    assert page.sought == []
    passes(page, waits)
    assert owner.ready(lambda: True) is False and owner.active
    page._published_seek = None
    page._seek(2.)
    assert owner.active and page.audio_engine.offset == -3000 and page.audio_engine.held
    assert [asked for asked, _ in page.sought] == [2000] and page.sought[0][1] > 2000
    page.landed()
    passes(page, 1000)
    owner.ready(lambda: True)
    assert owner.active or not page.audio_engine.held


def test_an_edit_whose_seek_never_comes_gives_the_picture_back(page):   # noqa: F811
    owner = continuity_of(page)
    assert owner.begin((), 5000)
    owner.edited(5000)
    page._published_seek = object()                      # its painting was overtaken and will not end
    owner.finish_edit()
    assert not owner.ready(lambda: True) and owner.forgotten.isActive() and owner.forgotten.interval() == FORGOTTEN_MS
    owner._forgotten()
    assert [asked for asked, _ in page.sought] == [5000]
    page.landed()
    passes(page, page.sought[0][1] - 5000)
    assert owner.ready(lambda: True)


@pytest.mark.parametrize('tracks, apart', [(9, True), (12, True), (13, False)])
def test_the_film_ends_at_the_cut_with_many_audio_tracks_too(tmp_path, tracks, apart):
    """Films on two video tracks, each with two sounds, a BGM and some effects: that is soon more than six tracks."""
    pytest.importorskip('av')
    import json

    from tests.test_playback_delivery_20261228 import spec_of
    from twobyteasr.playback.av_audio_decoder import AvSourceCache
    from twobyteasr.playback.project_pcm import ProjectPcm
    names = [f'A{number + 1}' for number in range(tracks)]
    sources = [film(tmp_path / f'{name}.wav', .02 * (number + 1), 0, seconds=1) for number, name in enumerate(names)]
    rows = [[0, 1000, 0, name, path, 0, 0., 0., []] for name, path in zip(names, sources)]
    (tmp_path / 'plan.pcm.json').write_text(json.dumps(rows), encoding='utf8')
    pcm = ProjectPcm(tmp_path / 'plan.edl', AvSourceCache(), spec_of(), 200, 900, by_track=True)
    try:
        assert pcm.tracks == (tuple(names) if apart else ('',))
        block = pcm.read(960).reshape(960, -1, 2)
    finally:
        pcm.close()
    assert block[:, :, 0].sum(axis=1) == pytest.approx(sum(.02 * (number + 1) for number in range(tracks)), abs=1e-3)
    if apart:
        np.testing.assert_allclose(block[500, :, 0], [.02 * (number + 1) for number in range(tracks)], atol=1e-3)
