"""The ordinary direct route and the proxy must ask for the same picture."""
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.timeline.clip_time_mapper import preview_source_seconds


def primary(**updates):
    return dict(dict(source_ms=2450, source_in_ms=2400, source_out_ms=3900,
                     timeline_in_ms=2000, timeline_out_ms=4000,
                     playback_rate=.75, mode='primary'), **updates)


@pytest.mark.parametrize('project,rounded,exact_us', [
    (2066, 2450, 2449500), (2133, 2500, 2499750), (2266, 2600, 2599500),
    (2400, 2700, 2700000), (3999, 3899, 3899250)])
def test_real_60fps_source_keeps_the_subframe(project, rounded, exact_us):
    row = primary(source_ms=rounded)
    actual = preview_source_seconds(row, project)
    assert round(actual * 1_000_000) == exact_us
    assert int(Fraction(str(actual)) * 60) == exact_us * 60 // 1_000_000
    assert row['source_ms'] == rounded


@pytest.mark.parametrize('fps', [Fraction(24000, 1001), Fraction(30000, 1001), Fraction(60)])
@pytest.mark.parametrize('speed', [.5, .75, 1., 1.25, 1.5, 2., 4.])
def test_rate_and_container_grid(fps, speed):
    rate = Fraction(str(speed))
    for offset in (1, 2, 19, 33, 53, 66, 133, 165, 239, 809, 1755, 1999):
        exact_ms = 25 + offset * rate
        layer = primary(playback_rate=speed, source_in_ms=25, source_out_ms=25 + round(2000*rate),
                        source_ms=25 + round(offset*rate))
        actual = preview_source_seconds(layer, 2000+offset)
        assert int(Fraction(str(actual))*fps) == int(exact_ms * fps/1000)
        assert abs(actual - float(exact_ms/1000)) < 1e-12


@pytest.mark.parametrize('extra', [
    {'source_ms': 3366}, {'transition_active': True}, {'mode': 'multitrack'},
    {'mode': 'cut_preview'}, {'one_frame': True}, {'av_sync_map': {'origin': 4}},
    {'source_out_ms': 2449}, {'timeline_out_ms': 2066}, {'timeline_in_ms': None},
])
def test_custom_or_uncertain_source_clock_is_preserved(extra):
    row = primary(**extra)
    assert preview_source_seconds(row, 2066) == row['source_ms']/1000


def test_visible_qt_controller_needs_the_painted_picture():
    from twobyteasr.studio.studio_readiness import player_surface_ready
    state = {'path': 'test.mov', 'time-pos': 2.4495,
             'video-frame-info': dict(pts=146/60, end=147/60, generation=7, load_serial=9)}
    surface = SimpleNamespace(frame=SimpleNamespace(isNull=lambda:False, cacheKey=lambda:222),
                              painted_frame_key=111, isVisible=lambda:True)
    controller = SimpleNamespace(backend='diagnostic-video-memory', source_epoch=7, surface=surface,
        applied_seek_state=lambda:dict(generation=7, load_serial=9), observed_properties=lambda:state)
    video = SimpleNamespace(_media_path='test.mov', _startup_state='READY', controller=controller,
                            _playback_clock=SimpleNamespace(exact_seek_pending=False, generation=7))
    page = SimpleNamespace(video=video)
    assert not player_surface_ready(page)
    surface.painted_frame_key = 222
    assert player_surface_ready(page)
    state['video-frame-info']['load_serial'] = 8
    assert not player_surface_ready(page)


@pytest.mark.parametrize('rate,clock', [
    (1, Fraction(92, 60)), (.75, Fraction(128, 60)), (2, Fraction(206, 60)),
    (1.5, Fraction(17017, 6000)), (.5, Fraction(193, 120))])
def test_explicit_frame_stamp_keeps_requested_fraction(rate, clock):
    rounded = round(clock * 1000)
    layer = primary(timeline_in_ms=0, timeline_out_ms=8000, source_in_ms=0,
                    source_out_ms=round(8000*rate), source_ms=round(rounded*rate), playback_rate=rate)
    assert preview_source_seconds(layer, rounded, requested_seconds=float(clock)) == float(clock*Fraction(str(rate)))
    assert preview_source_seconds(layer, rounded) == float(Fraction(rounded, 1000)*Fraction(str(rate)))


def test_project_frame_request_cannot_steal_a_neighbouring_clip():
    assert preview_source_seconds(primary(source_ms=2400), 2000, requested_seconds=1.9997) == 2.4
    assert preview_source_seconds(primary(), 2066, requested_seconds=2.5) == 2.4495
