"""M1.1 (2026-12-10): a clip bound to a puppet shows the puppet's picture in the paused preview and
on the playback thread.

The painter is asked at the clip's source time, never at the decoded picture's stamp (0 for a still
picture). The three caches in front of it (chroma key, mask scene, mask worker) follow the puppet's
frames; the mask editor's own frames and a painter that hangs leave the source picture on screen.

M1.2 task 0 (2026-12-10): none of those caches keeps a picture the painter did not draw (it was still
warming up, failed, or answered "use the still"), so the puppet shows once the painter draws; a paused
preview showing a puppet is drawn again by itself once the painter is ready.
"""
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from tests.layer_parity import SIZE, clip, decoded, graph_of, paused, playing, preview_layers, rgb_of, write_movie, write_picture
from tests.puppet_fakes import (Counting, Flaky, Hanging, Mirror, Stepper, Warming, baked, binding,  # noqa: F401
                                hooks_may_warn, installed, quiet_hooks)

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

CHROMA = {'chromaKey': dict(enabled=True, color='#00ff00', similarity=.32, smoothness=.1, spillSuppression=True)}


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('puppet-preview')
    return write_movie(folder/'pattern.mkv'), write_picture(folder/'picture.png')


def lone(movie, picture, effects):
    """A graph with one clip: the picture."""
    return graph_of(movie, [clip('p', asset_id='p', effects=effects)], pictures={'p': picture})


def with_mask(effects=None):
    """``effects`` plus a still rectangle that cuts out the left half of the picture."""
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    mask = replace(ObjectMask.new(0, Shape.box('rect', (0., 0., .5, 1.)), 5000), use='cutout')
    return dict(effects or {}, object_masks=[mask.to_dict()])


@contextmanager
def paused_scene(graph, *, masked=False, editor=None, took=None):
    """``paint(ms, other=None)``: one paused scene's picture of a one-picture graph (``other`` instead of
    ``graph``, if given) at ``ms``, always with the same decoded QImage stamped 0 (as the preview decoder
    hands a still picture over), so its caches are consulted. ``paint.scene`` is the scene."""
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    from twobyteasr.studio.object_mask_ui import MaskCompositionScene
    QApplication.instance() or QApplication([])
    scene = MaskCompositionScene(None) if masked else VideoCompositionScene()
    scene.resize(*SIZE)
    scene._composes_base = True
    scene.mask_editor = editor
    image = None

    def paint(ms, other=None):
        nonlocal image
        layer, = preview_layers(other or graph, ms)
        if image is None:
            image = decoded(graph, layer)
        scene._layers = [layer]
        scene._players = {layer['clip_id']: SimpleNamespace(image=image, pts_ms=0, generation=1, frame_age_ms=0)}
        began = time.perf_counter()
        scene._render_composition()
        if took is not None:
            took.append(time.perf_counter() - began)
        return rgb_of(scene._rendered_frames[0])
    paint.scene = scene
    try:
        yield paint
    finally:
        scene.mask_editor = None
        scene._players = {}
        scene.close()


def paused_at(graph, times, *, masked=False, editor=None, took=None):
    """``paused_scene``'s pictures at each time."""
    with paused_scene(graph, masked=masked, editor=editor, took=took) as paint:
        return [paint(ms) for ms in times]


def playing_at(graph, times, *, masked=False, base=True, wait=2.):
    """One playback worker, configured at each time; each layer's decoded frame is sent once, after the
    first configuration, and stays the same PipeFrame. None where nothing was published within ``wait``."""
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    from twobyteasr.studio.object_mask_ui import MaskFrameWorker
    delivered, ready = [], threading.Event()

    def publish(image, rect, context):
        delivered.append(image.copy())
        ready.set()
    worker = (MaskFrameWorker if masked else VideoCompositionWorker)(publish)
    results = []
    try:
        for index, ms in enumerate(times):
            layers = preview_layers(graph, ms)
            ready.clear()
            worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=base, project_ms=ms, layers=layers))
            if index == 0:
                for layer in layers:
                    image = decoded(graph, layer).convertToFormat(QImage.Format_ARGB32)
                    worker.receive(layer['clip_id'], PipeFrame(1, 1, layer['path'], layer['source_ms'], 0, image.width(),
                                                               image.height(), memoryview(bytes(image.constBits()))))
            results.append(rgb_of(delivered[-1]) if ready.wait(5 if index == 0 else wait) else None)
    finally:
        worker.close()
        worker.thread.join(2)
    return results, len(delivered)


@contextmanager
def playing_worker(graph, *, masked=False, base=True, sink=None):
    """``draw(ms=None)``: the next picture one playback worker publishes, configured at ``ms`` (the first
    time also sending each layer's decoded frame, which stays the same PipeFrame), or drawn again as it
    is (``ms`` None); None when nothing was published within 5 s. ``sink``: the mask worker's foreground.
    ``draw.worker`` is the worker."""
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    from twobyteasr.studio.object_mask_ui import MaskFrameWorker
    delivered, ready = [], threading.Event()

    def publish(image, rect, context):
        delivered.append(image.copy())
        ready.set()
    worker = (MaskFrameWorker if masked else VideoCompositionWorker)(publish)
    if sink is not None:
        worker.set_foreground_sink(sink)
    sent = []

    def draw(ms=None):
        ready.clear()
        if ms is None:
            worker._redraw()
        else:
            layers = preview_layers(graph, ms)
            worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=base, project_ms=ms, layers=layers))
            for layer in layers if not sent else ():
                image = decoded(graph, layer).convertToFormat(QImage.Format_ARGB32)
                worker.receive(layer['clip_id'], PipeFrame(1, 1, layer['path'], layer['source_ms'], 0, image.width(),
                                                           image.height(), memoryview(bytes(image.constBits()))))
            sent.append(ms)
        return rgb_of(delivered[-1]) if ready.wait(5) else None
    draw.worker = worker
    try:
        yield draw
    finally:
        worker.close()
        worker.thread.join(2)


def far_apart(a, b):
    return a.shape != b.shape or np.abs(a - b).mean() > 2


def close_to(got, want):
    return got is not None and got.shape == want.shape and float(np.abs(got - want).mean()) <= .35


def soon(check, within=5.):
    deadline = time.monotonic() + within
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(.01)
    return True


FAILURES = ['none', 'raises', 'warming']


def failing_first(failure):
    """(a painter that does not draw at first, ``recover(hook, effects)`` after which it draws Stepper's
    picture): 'none' answers "use the still", 'raises' raises (the lane rests), 'warming' is still
    starting its engine (old code never warmed up a painter, so it drew at once there)."""
    if failure == 'warming':
        fake = Warming(Stepper())

        def recover(hook, effects):
            fake.ready.set()
            assert soon(lambda: hook.would_ask(effects)), 'the painter did not get ready'
        return fake, recover
    fake = Flaky(Stepper(), raises=failure == 'raises')

    def recover(hook, effects):
        fake.broken = False
        assert soon(lambda: hook.would_ask(effects)), 'the lane did not stop resting'
    return fake, recover


def test_paused_and_playing_use_the_source_time_not_pts(media):
    movie, picture = media
    graph = graph_of(movie, [clip('v'), clip('p', asset_id='p', effects=binding(fps=25))], pictures={'p': picture})
    fake = Counting(Stepper())
    with installed(lambda purpose: fake):
        paused(graph, 520)
        asked_paused = len(fake.requests)
        playing(graph, 520)
    assert asked_paused and len(fake.requests) > asked_paused, 'both painters ask the puppet'
    assert [request.frame for request in fake.requests] == [13] * len(fake.requests)     # 520 ms at 25 fps, not pts 0
    assert {request.purpose for request in fake.requests} == {'preview'}


def test_lone_puppet_picture_redraws_while_playing(media):
    movie, picture = media
    fake = Counting(Stepper())
    with installed(lambda purpose: fake):
        results, published = playing_at(lone(movie, picture, binding(fps=25)), (0, 200, 400), base=False)
    assert all(result is not None for result in results), 'the playhead alone redraws a puppet on a still picture'
    assert published == 3
    assert far_apart(results[0], results[1]) and far_apart(results[1], results[2]) and far_apart(results[0], results[2])
    assert [request.frame for request in fake.requests] == [0, 5, 10]


def test_lone_plain_picture_is_not_redrawn(media):
    movie, picture = media
    fake = Counting(Stepper())
    with installed(lambda purpose: fake):
        results, published = playing_at(lone(movie, picture, {}), (0, 200, 400), base=False, wait=.5)
    assert results[0] is not None and results[1:] == [None, None] and published == 1
    assert fake.requests == []


def test_chroma_cache_follows_puppet_frames(media):
    movie, picture = media
    with installed(lambda purpose: Stepper()):
        first, later = paused_at(lone(movie, picture, dict(binding(fps=25), **CHROMA)), (0, 200))
        assert far_apart(first, later), 'the keyed picture follows the puppet'
        for ms, got in ((0, first), (200, later)):
            reference = paused(lone(movie, baked(picture, Stepper(), ms, fps=25.), CHROMA), ms)
            assert np.abs(got - reference).mean() <= .35, (ms, float(np.abs(got - reference).mean()))


def test_masked_scene_follows_puppet_frames(media):
    movie, picture = media
    with installed(lambda purpose: Stepper()):
        first, later = paused_at(lone(movie, picture, with_mask(binding(fps=25))), (0, 200), masked=True)
        assert far_apart(first, later), 'the masked picture follows the puppet'
        for ms, got in ((0, first), (200, later)):
            reference = paused(lone(movie, baked(picture, Stepper(), ms, fps=25.), with_mask()), ms, masked=True)
            assert np.abs(got - reference).mean() <= .35, (ms, float(np.abs(got - reference).mean()))


def test_mask_worker_cache_follows_puppet_frames(media):
    movie, picture = media
    with installed(lambda purpose: Stepper()):
        (first, later), _ = playing_at(lone(movie, picture, with_mask(binding(fps=25))), (0, 200), masked=True)
        assert first is not None and later is not None, 'the playhead alone redraws a puppet on a still picture'
        assert far_apart(first, later), 'the masked picture follows the puppet'
        for ms, got in ((0, first), (200, later)):
            reference = playing(lone(movie, baked(picture, Stepper(), ms, fps=25.), with_mask()), ms, masked=True)
            assert np.abs(got - reference).mean() <= .35, (ms, float(np.abs(got - reference).mean()))


@pytest.mark.parametrize('masks', [False, True], ids=['plain', 'masked'])
def test_mask_editor_frames_skip_the_puppet(media, masks):
    movie, picture = media
    with Image.open(picture) as image:
        rgb = np.ascontiguousarray(np.asarray(image.convert('RGB'))[:, ::-1])     # the editor's own frame
    editor = SimpleNamespace(opened=True, paused=True, live_frame=None, current=lambda: None,
                             frame=SimpleNamespace(ms=0, duration_ms=5000, rgb=rgb),
                             target=(None, SimpleNamespace(id='p')), target_token=(None, 0))
    effects = with_mask() if masks else {}
    fake = Counting(Mirror())
    with installed(lambda purpose: fake):
        bound, = paused_at(lone(movie, picture, dict(binding(fps=25), **effects)), (400,), masked=True, editor=editor)
        assert fake.requests == [], 'the mask editor draws on the source picture'
        plain, = paused_at(lone(movie, picture, effects), (400,), masked=True, editor=editor)
        assert np.array_equal(bound, plain)
        paused_at(lone(movie, picture, dict(binding(fps=25), **effects)), (400,), masked=True)
        assert len(fake.requests) == 1, 'without the editor the puppet is drawn'


def test_hanging_renderer_keeps_the_paused_preview_moving(media, monkeypatch):
    movie, picture = media
    fake = Counting(Hanging())
    with installed(lambda purpose: fake) as hook:
        monkeypatch.setitem(hook.TIMEOUT_S, 'preview', .2)
        try:
            plain, = paused_at(lone(movie, picture, {}), (400,))
            took = []
            first, second = paused_at(lone(movie, picture, binding(fps=25)), (400, 400), took=took)
        finally:
            fake.inner.release.set()
    assert len(fake.requests) == 1, 'the first picture waited for the painter, the second did not ask'
    assert took[0] <= 1. and took[1] <= .1, took
    assert np.array_equal(first, plain) and np.array_equal(second, plain)


def test_a_failing_hook_keeps_preview_and_playback_going(media, monkeypatch, hooks_may_warn):
    """M1.1 final review (2026-12-10): an exception inside a hook ended the playback thread's loop. Now
    the layer shows its still, paused (chroma keyed) or playing (plain and masked), and playing goes on."""
    movie, picture = media

    def broken(source_ms, fps):
        raise RuntimeError('frame index broke')
    keyed_still, = paused_at(lone(movie, picture, CHROMA), (200,))
    (plain_still,), _ = playing_at(lone(movie, picture, {}), (0,), base=False)
    (masked_still,), _ = playing_at(lone(movie, picture, with_mask()), (0,), masked=True)
    with installed(lambda purpose: Stepper()) as hook:
        monkeypatch.setattr(hook, 'frame_index', broken)
        keyed = paused_at(lone(movie, picture, dict(binding(fps=25), **CHROMA)), (0, 200))
        played, published = playing_at(lone(movie, picture, binding(fps=25)), (0, 200, 400), base=False)
        masked, _ = playing_at(lone(movie, picture, with_mask(binding(fps=25))), (0, 200), masked=True)
    assert published == 3 and all(result is not None for result in played + masked), 'the playback thread goes on'
    for results, still in ((keyed, keyed_still), (played, plain_still), (masked, masked_still)):
        for got in results:
            assert np.abs(got - still).mean() <= .35, float(np.abs(got - still).mean())


@pytest.mark.parametrize('failure', FAILURES)
def test_chroma_cache_keeps_no_picture_the_painter_did_not_draw(media, monkeypatch, failure):
    movie, picture = media
    effects = dict(binding(fps=25), **CHROMA)
    still, = paused_at(lone(movie, picture, CHROMA), (200,))
    reference = paused(lone(movie, baked(picture, Stepper(), 200, fps=25.), CHROMA), 200)
    assert far_apart(still, reference)
    fake, recover = failing_first(failure)
    with installed(lambda purpose: fake) as hook:
        monkeypatch.setattr(hook, 'RETRY_AFTER_S', .3)
        with paused_scene(lone(movie, picture, effects)) as paint:
            first = paint(200)
            assert failure == 'warming' or close_to(first, still), 'the painter drew at once'
            recover(hook, effects)
            for again in range(2):
                assert close_to(paint(200), reference), f'paint {again + 2} kept the picture the painter did not draw'


@pytest.mark.parametrize('failure', FAILURES)
def test_masked_scene_keeps_no_picture_the_painter_did_not_draw(media, monkeypatch, failure):
    movie, picture = media
    effects = with_mask(binding(fps=25))
    still, = paused_at(lone(movie, picture, with_mask()), (200,), masked=True)
    reference = paused(lone(movie, baked(picture, Stepper(), 200, fps=25.), with_mask()), 200, masked=True)
    assert far_apart(still, reference)
    fake, recover = failing_first(failure)
    with installed(lambda purpose: fake) as hook:
        monkeypatch.setattr(hook, 'RETRY_AFTER_S', .3)
        with paused_scene(lone(movie, picture, effects), masked=True) as paint:
            first = paint(200)
            assert failure == 'warming' or close_to(first, still), 'the painter drew at once'
            recover(hook, effects)
            for again in range(2):
                assert close_to(paint(200), reference), f'paint {again + 2} kept the picture the painter did not draw'


@pytest.mark.parametrize('failure', FAILURES)
def test_mask_worker_keeps_no_picture_the_painter_did_not_draw(media, monkeypatch, failure):
    movie, picture = media
    effects = with_mask(binding(fps=25))
    still = playing(lone(movie, picture, with_mask()), 200, masked=True)
    reference = playing(lone(movie, baked(picture, Stepper(), 200, fps=25.), with_mask()), 200, masked=True)
    assert far_apart(still, reference)
    fake, recover = failing_first(failure)
    with installed(lambda purpose: fake) as hook:
        monkeypatch.setattr(hook, 'RETRY_AFTER_S', .3)
        with playing_worker(lone(movie, picture, effects), masked=True) as draw:
            first = draw(200)
            assert failure == 'warming' or close_to(first, still), 'the painter drew at once'
            recover(hook, effects)
            for again in range(2):
                assert close_to(draw(), reference), f'pass {again + 2} kept the picture the painter did not draw'


def test_mask_worker_asks_the_painter_once_per_frame_with_a_text_shield(media):
    """A foreground (text shield) mask: the composed layer and the foreground raster share one answer."""
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    movie, picture = media
    shield = replace(ObjectMask.new(0, Shape.box('rect', (0., 0., .5, 1.)), 5000), use='foreground')
    rasters = []
    fake = Counting(Mirror())
    with installed(lambda purpose: fake):
        with playing_worker(lone(movie, picture, dict(binding(fps=25), object_masks=[shield.to_dict()])), masked=True,
                            sink=rasters.append) as draw:
            assert draw(200) is not None
            assert soon(lambda: rasters), 'no foreground raster'
    assert len(fake.requests) == 1, [request.frame for request in fake.requests]


def test_chroma_cache_never_swaps_the_puppet_and_the_mask_editor_frame(media):
    """The mask editor's frame (the source) stands in for a puppet clip under the same chroma key
    signature as the puppet's frame; neither may come back for the other."""
    movie, picture = media
    with Image.open(picture) as image:
        rgb = np.ascontiguousarray(np.asarray(image.convert('RGB')))
    editor = SimpleNamespace(opened=True, paused=True, live_frame=None, current=lambda: None,
                             frame=SimpleNamespace(ms=0, duration_ms=5000, rgb=rgb),
                             target=(None, SimpleNamespace(id='p')), target_token=(None, 0))
    graph = lone(movie, picture, dict(binding(fps=25), **CHROMA))
    with installed(lambda purpose: Mirror()):
        edited, = paused_at(lone(movie, picture, CHROMA), (400,), masked=True, editor=editor)
        drawn, = paused_at(graph, (400,), masked=True)
        assert far_apart(edited, drawn)
        for order in ((None, editor), (editor, None)):
            with paused_scene(graph, masked=True) as paint:
                for which in order:
                    paint.scene.mask_editor = which
                    got = paint(400)
                    assert close_to(got, edited if which is editor else drawn), ('editor' if which else 'puppet', order)


@pytest.fixture
def shapes():
    """A stand-in for the shape kernel (``content_layer.renderer``): an opaque red block over the left two
    fifths of the picture, clear elsewhere. Yields the number of pictures drawn so far, as a list."""
    from twobyteasr.playback import content_layer
    drawn = []

    def draw(text, width, height, layout):
        drawn.append((width, height))
        out = np.zeros((height, width, 4), np.uint8)
        out[:, :width * 2 // 5] = (16, 32, 255, 255)
        return out.tobytes()
    content_layer.forget()
    content_layer.renderer = draw
    try:
        yield drawn
    finally:
        content_layer.renderer = None
        content_layer.forget()


def shaped(effects):
    """``effects`` plus a shape layer (one rectangle; ``shapes`` draws it)."""
    from twobyteasr.timeline import content_shapes
    box = dict(id='box', paths=[dict(type='rect', cx=40, cy=60, w=60, h=100)], fill=dict(color='#ff2010'))
    layer = content_shapes.clean(dict(kind='shape', doc=dict(version=1, size=[160, 120], items=[box])))
    return dict(effects, **{content_shapes.KEY: layer})


@pytest.mark.parametrize('masked', [False, True], ids=['chroma', 'masked-scene'])
@pytest.mark.parametrize('failure', FAILURES)
def test_a_shape_clip_keeps_no_picture_its_puppet_did_not_draw(media, monkeypatch, shapes, failure, masked):
    """Review r1 finding 3: a clip with a shape layer and a puppet. The shape is drawn whether or not the
    puppet is, so whether the puppet drew is judged against the shape picture handed to the puppet hook,
    not the decoded frame: the chroma cache and the masked scene keep nothing until the puppet draws."""
    movie, picture = media
    effects = shaped(dict(binding(fps=25), **CHROMA))
    if masked:
        effects = with_mask(effects)
    fake, recover = failing_first(failure)
    with installed(lambda purpose: fake) as hook:
        monkeypatch.setattr(hook, 'RETRY_AFTER_S', .3)
        with paused_scene(lone(movie, picture, effects), masked=masked) as paint:
            first = paint(200)
            assert shapes, 'the shape layer was not drawn'
            recover(hook, effects)
            second = paint(200)
            assert far_apart(second, first), 'paint 2 kept the picture the puppet did not draw'
            assert close_to(paint(200), second)


@pytest.mark.parametrize('base', [False, True], ids=['direct', 'composed'])
def test_mask_worker_keeps_no_answer_past_its_pass(media, base):
    """Review r1 finding 4: the painter's answer that a pass's composed layer and its foreground raster
    share is let go when the pass is over, on the direct path (one layer handed to the player as it is,
    which never reaches ``foreground``) as on the composed one, so an undrawn answer cannot come back."""
    movie, picture = media
    fake = Flaky(Stepper())
    with installed(lambda purpose: fake):
        with playing_worker(lone(movie, picture, binding(fps=25)), masked=True, base=base) as draw:
            assert draw(200) is not None
            assert fake.asked, 'the painter was not asked'
            assert draw.worker.asked == {}, 'an answer outlived its pass'


def test_frame_replay_never_keeps_a_puppet_layer():
    """The workbench's RAM replay (frame_replay) has no key for a layer with a puppet: already right in M1.1."""
    from twobyteasr.playback.frame_replay import FrameReplay
    frame = SimpleNamespace(pixels=bytes(16), pts_ms=0, width=2, height=2)
    layer = dict(clip_id='p', effects=binding(fps=25), transform={})
    state = dict(layers=[layer], base=True, size=SIZE, display_rect=(0, 0, *SIZE))
    replay = FrameReplay()
    assert replay.key(state, [(layer, frame)], 0) is not None
    assert replay.key(state, [(dict(layer, puppet_ms=0), frame)], 0) is None


@pytest.mark.parametrize('masked', [False, True], ids=['scene', 'masked-scene'])
def test_a_paused_puppet_is_drawn_again_once_the_painter_is_ready(media, masked):
    """No timer: the lane's notice reaches the GUI thread and the paused scene composes once more."""
    movie, picture = media
    effects = with_mask(binding(fps=25)) if masked else binding(fps=25)
    still, = paused_at(lone(movie, picture, with_mask() if masked else {}), (200,), masked=masked)
    reference = paused(lone(movie, baked(picture, Stepper(), 200, fps=25.), with_mask() if masked else {}), 200, masked=masked)
    app = QApplication.instance() or QApplication([])
    fake = Warming(Stepper())
    with installed(lambda purpose: fake):
        with paused_scene(lone(movie, picture, effects), masked=masked) as paint:
            redraws = []
            paint.scene._redraw_now = lambda: redraws.append(paint.scene._paused)
            assert close_to(paint(200), still), 'the painter drew while warming up'
            fake.ready.set()
            assert soon(lambda: (app.processEvents(), redraws)[1]), 'the paused scene was not drawn again'
            deadline = time.monotonic() + .3
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.02)
            assert redraws == [True]
            assert close_to(paint(200), reference)


def test_no_repaint_without_a_puppet_on_screen(media):
    movie, picture = media
    app = QApplication.instance() or QApplication([])
    fake = Warming(Stepper())
    noticed = threading.Event()
    plain = lone(movie, picture, {})
    with installed(lambda purpose: fake) as hook:
        unsubscribe = hook.on_recovered(lambda purpose: noticed.set())
        try:
            with paused_scene(lone(movie, picture, binding(fps=25))) as left, paused_scene(plain) as never:
                redraws = []
                left.scene._redraw_now = lambda: redraws.append('left')
                never.scene._redraw_now = lambda: redraws.append('never')
                left(200)                       # a puppet (still warming up) ...
                left(200, plain)                # ... then none
                never(200)
                fake.ready.set()
                assert noticed.wait(5)
                deadline = time.monotonic() + .3
                while time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.02)
                assert redraws == []
        finally:
            unsubscribe()


def test_a_notice_handed_over_twice_repaints_once():
    """PySide sometimes delivers a queued signal emitted on a plain Python thread twice (seen about one run
    in seven): one notice is one repaint however often it arrives."""
    from twobyteasr.playback import puppet_layer
    app = QApplication.instance() or QApplication([])
    repaints = []

    def repaint():
        repaints.append(threading.current_thread().name)
    with installed(lambda purpose: Mirror()):
        puppet_layer.watch(repaint)
        relay = puppet_layer._relay
        relay.notice('export')                  # the export lane has no picture on screen
        relay.notice('preview')
        relay.deliver()
        relay.deliver()
        deadline = time.monotonic() + .3
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.02)
        assert repaints == ['MainThread']


def test_painting_without_a_puppet_loads_and_connects_nothing(media):
    """Paused, playing and the colour snapshot of a project without puppets: nothing of twobyteasr.puppet
    is imported and no notice is connected (``puppet_layer._relay``)."""
    movie, picture = media
    code = '''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from twobyteasr.test_isolation import install
install()
from PySide6.QtWidgets import QApplication
app = QApplication([])
from tests.layer_parity import clip, graph_of, paused, playing, snapshot
from twobyteasr.playback import puppet_layer
movie, picture = Path(sys.argv[2]), Path(sys.argv[3])
graph = graph_of(movie, [clip('v'), clip('p', {'crop': {'left': 0.1}}, asset_id='p')], pictures={'p': picture})
paused(graph, 200); playing(graph, 200); snapshot(graph, 200)
print(json.dumps({'puppet': sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet')),
                  'relay': puppet_layer._relay is None}))
'''
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ROOT), str(movie), str(picture)], cwd=ROOT,
                          env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=180, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-4000:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == {'puppet': [], 'relay': True}
