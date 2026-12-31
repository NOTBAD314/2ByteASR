"""Playing with effects and transitions: which device draws, at which size, for which moment, and who decodes."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import video_effects_engine as engine
from twobyteasr.playback.live_effects import BUDGET_MS, LiveEffects, staged
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.playback.video_composition_worker import faded
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


class NoGpu:
    """A session whose device never starts."""
    def ready(self): return False
    def snapshot(self): return {}


class LostGpu(NoGpu):
    """A session that looks ready and then does not answer (driver reset, process gone)."""
    def ready(self): return True
    def render(self, *_): return None


def picture(width=160, height=90):
    values = np.random.default_rng(4).integers(0, 255, (height, width, 4), np.uint8)
    values[..., 3] = 255
    image = QImage(values.tobytes(), width, height, width*4, QImage.Format.Format_ARGB32)
    return image.copy()


def stage(*names, **more):
    return dict(stack=[dict(id=name, enabled=True, params={}) for name in names], phase=.4, seconds=1., look=None, **more)


def test_a_paused_picture_is_full_size_however_slow():
    live = LiveEffects(playing=False, session=NoGpu())
    live.costs[('cpu', ('wave_warp',))] = 900.
    result = live.draw(picture(), stage('wave_warp'), (160, 90))
    assert (result.width(), result.height(), live.scale, live.route) == (160, 90, 1., 'cpu')


def test_playing_takes_the_largest_size_that_fits_the_frame_time():
    live, key = LiveEffects(playing=True, session=NoGpu()), ('wave_warp',)
    assert live._choose('cpu', key) == .5 and live._choose('gpu', key) == 1.     # nothing measured yet
    for cost, scale in ((BUDGET_MS, 1.), (BUDGET_MS*3.9, .5), (BUDGET_MS*9, .25), (BUDGET_MS*900, .25)):
        live.costs[('cpu', key)] = cost
        assert live._choose('cpu', key) == scale, cost
    assert live._choose('gpu', key) == 1.        # each device has its own measurement


def test_a_reduced_picture_is_measured_as_if_full_size():
    live = LiveEffects(playing=True, session=NoGpu())
    live._measured('cpu', 'x', .5, 5.)
    assert live.costs[('cpu', 'x')] == 20.


def test_a_device_that_stops_answering_leaves_the_cpu_picture():
    live = LiveEffects(playing=False, session=LostGpu())
    expected = LiveEffects(playing=False, session=NoGpu()).draw(picture(), stage('wave_warp'), (160, 90))
    result = live.draw(picture(), stage('wave_warp'), (160, 90))
    assert live.route == 'cpu' and live.drawn == {'gpu': 0, 'cpu': 1}
    assert bytes(result.constBits()) == bytes(expected.constBits())


def test_no_effects_hands_the_same_picture_back():
    image = picture()
    assert LiveEffects(playing=True, session=LostGpu()).draw(image, stage(), (160, 90)) is image


def test_the_stage_is_changed_also_under_a_colour_pass():
    change = lambda value: dict(value, live=1)
    plain = staged(dict(transition_fx=dict(catalog=dict(a=1))), change)
    graded = staged(dict(transition_fx=dict(color={}, prior=dict(catalog=dict(a=1)))), change)
    assert plain['transition_fx']['catalog'] == dict(a=1, live=1)
    assert graded['transition_fx'] == dict(color={}, prior=dict(catalog=dict(a=1, live=1)))
    bare = dict(transition_fx=None)
    assert staged(bare, change) is bare


def test_every_picture_takes_the_effect_position_of_its_own_time():
    base = dict(at=1500, bounds=(1000, 3000), window=(1400, 1800), phase=.25, progress=.25, seconds=.5)
    moved = engine.later(base, 100)
    assert (moved['at'], moved['phase'], moved['seconds']) == (1600, .3, .6)
    assert moved['progress'] == pytest.approx(.5)
    assert engine.later(base, 9000)['progress'] == engine.later(base, 9000)['phase'] == 1.
    assert base['progress'] == .25, 'the shared stage is not changed'


def test_fades_go_on_between_two_visits_of_the_gui_thread():
    envelope = dict(start_ms=1000, end_ms=2000, role='in', curve='linear', transition_id='t')
    from twobyteasr.timeline.studio_transitions import transition_effect
    layer = dict(fades=([envelope], .8, 1200), transform=dict(opacity=1.), transition_fx={})
    for ahead in (0, 300, 700):
        expected = .8*transition_effect([envelope], 1200+ahead)['opacity']
        assert faded(layer, ahead)['transform']['opacity'] == pytest.approx(expected)
    assert layer['transform']['opacity'] == 1.


def test_pixel_sort_without_the_row_loop_gives_the_same_pixels():
    def by_row(image, amount):      # the loop it replaced
        array, light = np.array(image), np.asarray(image.convert('L'))
        for row, values in enumerate(light):
            mask = (values > 12 + 50*(1-amount)) & (values < 250)
            bounds = np.flatnonzero(np.diff(np.r_[False, mask, False]))
            for start, end in bounds.reshape(-1, 2):
                if end-start > 2:
                    array[row, start:end] = array[row, start:end][np.argsort(values[start:end], kind='stable')]
        return array
    rng = np.random.default_rng(9)
    noise = Image.fromarray(rng.integers(0, 256, (48, 97, 3), np.uint8))
    ramps = Image.fromarray((np.indices((48, 97)).sum(0)[..., None]*np.array([2, 3, 1]) % 256).astype(np.uint8))
    for image in (noise, ramps):
        for amount in (.3, 1.):
            drawn = engine._signal('pixel_sort', image, dict(amount=amount, seed=3), .3, None)
            assert np.array_equal(np.asarray(drawn), by_row(image, amount)), amount


def film(tmp_path, effects):
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path/'one.mp4'), duration_ms=6000, width=160, height=90))
    project.validate()
    first = project.video_tracks[0].clips[0]
    import copy
    second = copy.deepcopy(first)
    second.id, second.source_in_ms, second.timeline_in_ms = 'second', 3000, 3000
    first.source_out_ms = first.timeline_out_ms = 3000
    second.effects = dict(second.effects or {}, **effects)
    project.video_tracks[0].clips.append(second)
    for asset in project.media_pool:
        asset.offline = False
    return project, first, second


@pytest.mark.parametrize('effects, warmed', [
    ({}, False), ({'fxStack': [dict(id='vhs', enabled=True, params={})]}, True), ({'blendMode': 'screen'}, True)])
def test_a_primary_clip_mpv_cannot_show_alone_is_decoded_ahead(tmp_path, effects, warmed):
    project, _, second = film(tmp_path, effects)
    rows = playback_plan(project).prewarm_at(2500)
    assert [row[2].id for row in rows] == ([second.id] if warmed else [])


def test_both_sides_of_a_transition_are_decoded_from_its_first_frame(tmp_path):
    from twobyteasr.timeline.studio_transitions import set_transition
    project, first, second = film(tmp_path, {})
    track = project.video_tracks[0]
    track.locked = False
    set_transition(project, 'video', track.id, first.id, second.id, duration_ms=600)
    rows = {row[2].id: row for row in playback_plan(project).prewarm_at(2400)}
    assert set(rows) == {first.id, second.id}
    start = rows[first.id][0]
    assert 2400 < start < 3000
    assert rows[first.id][2].source_in_ms == start, 'the outgoing clip starts where the transition does'
    assert first.source_in_ms == 0, 'the project itself is not changed'


@pytest.mark.parametrize('effects, warmed', [
    ({}, False), ({'fxLayer': 'adjustment'}, True), ({'fxStack': [dict(id='vhs', enabled=True, params={})]}, True),
    ({'blendMode': 'screen'}, True)])
def test_the_picture_under_an_effect_layer_is_decoded_ahead(tmp_path, effects, warmed):
    """A short effect was over before the picture it is drawn on had been decoded, and playing showed none of it."""
    import copy
    project, first, _ = film(tmp_path, {})
    track = copy.deepcopy(project.video_tracks[0])
    track.id, track.z_index, track.clips = 'above', 5, track.clips[:1]
    layer, = track.clips
    layer.id, layer.source_out_ms, layer.timeline_in_ms, layer.timeline_out_ms = 'layer', 450, 1200, 1650
    layer.effects = dict(layer.effects or {}, **effects)
    project.video_tracks.append(track)
    rows = playback_plan(project).prewarm_at(500)
    assert [row[2].id for row in rows] == ([first.id] if warmed else []) + ['layer']
    if warmed:
        assert rows[0][2].source_in_ms == rows[0][0] == 1200 and first.source_in_ms == 0
    assert [row[2].id for row in playback_plan(project).prewarm_at(1300)] == []


@pytest.fixture
def scene(monkeypatch):
    from twobyteasr.playback import video_compositor
    made = []

    class Source:
        def __init__(self, parent):
            self.path, self.calls = '', []
            self.frame_updated = SimpleNamespace(connect=lambda *_: None, disconnect=lambda *_: None)
            made.append(self)
        def suspend(self): self.calls.append('suspend')
        def release(self, wait=True): self.calls.append(('release', wait))
        def deleteLater(self): self.calls.append('delete')
        def set_preview_size(self, *_): pass
        def prepare(self, path): self.path = path
        def request_frame(self, *_, **__): pass
    monkeypatch.setattr(video_compositor, 'SecondaryVideoSource', Source)
    scene = video_compositor.VideoCompositionScene()
    yield scene, made
    scene._players = {}
    scene.close()


def test_a_new_clip_takes_over_an_idle_decoder_of_the_same_film(scene):
    from pathlib import Path
    scene, made = scene
    a = scene._player_for('a', 'film.mp4', {'a'})
    a.path = str(Path('film.mp4'))
    b = scene._player_for('b', 'film.mp4', {'a', 'b'})
    assert b is not a and len(made) == 2, 'a decoder in use is not taken'
    c = scene._player_for('c', 'film.mp4', {'b', 'c'})
    assert c is a and c.calls == ['suspend'] and 'a' not in scene._players
    assert scene._player_for('c', 'film.mp4', {'b', 'c'}) is a and len(made) == 2


def test_another_film_waits_until_two_decoders_are_idle(scene):
    scene, made = scene
    scene._player_for('a', 'film.mp4', {'a'}).path = 'film.mp4'
    other = scene._player_for('b', 'other.mp4', {'b'})
    other.path = 'other.mp4'
    assert len(made) == 2, 'one idle decoder is kept for seeking back'
    third = scene._player_for('c', 'third.mp4', {'c'})
    assert len(made) == 2 and third in made


def coming(*rows):
    return [dict(clip_id=name, source_path=path, source_ms=0, track_id=name, timeline_in_ms=start) for name, path, start in rows]


def test_the_next_clip_does_not_take_the_decoder_of_one_that_starts_now(scene):
    """The clock reaches a layer: what comes after it is prepared first, and only then is the layer itself shown."""
    scene, made = scene
    scene.prewarm(coming(('film', 'film.mp4', 1000), ('effect', 'effect.mkv', 1000), ('old', 'old.mkv', 1000)))
    ready = dict(scene._players)
    scene.prewarm(coming(('next', 'film.mp4', 2400)))
    assert {name: scene._players.get(name) for name in ready} == ready and len(made) == 4
    scene.prewarm(coming(('next', 'film.mp4', 2400)))
    assert set(scene._players) == {'effect', 'old', 'next'}, 'one tick later what was not shown is let go'


def test_layers_that_start_together_are_all_prepared(scene):
    scene, _ = scene
    scene.prewarm(coming(*((f'layer{n}', f'{n}.mkv', 1000) for n in range(4)),
                         ('title', 'title.mkv', 1500), ('later', 'later.mkv', 1600)))
    assert set(scene._players) == {'layer0', 'layer1', 'layer2', 'layer3', 'title'}, 'and one more'
    scene.prewarm([])
    scene.prewarm([])
    scene.prewarm(coming(*((f'apart{n}', f'{n}.mkv', 3000 + n) for n in range(5))))
    assert {name for name in scene._players if name.startswith('apart')} == {'apart0', 'apart1', 'apart2'}


def test_ending_a_decoder_does_not_wait_on_the_gui_thread(scene):
    scene, _ = scene
    runtime = scene._player_for('a', 'film.mp4', {'a'})
    scene._retire('a')
    assert runtime.calls == [('release', False), 'delete'] and not scene._players
