"""The puppet's picture in the colour snapshot, the Looks studio and the export; the export route and
the nested sequence cache know about puppets (M1.1 task 4, 2026-12-10).

The fake painters of ``tests/puppet_fakes.py`` stand in for the engine. What a fake draws over the
picture is first baked into a PNG (``baked``), so each output of a clip bound to a puppet is compared
with the same output of the baked picture without one. Every hanging painter is released in
``finally``; the subprocess has a timeout.

M1.2 task 0 (2026-12-10): export's cancel reaches the painter's wait; a nest drawn while the painter
did not draw is never kept under the nest's own name; the colour page draws its snapshot again once
the painter is ready.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
import threading
import time
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import (SIZE, clip, exported, exported_film, graph_of, preview_layers, snapshot,  # noqa: E402
                                write_movie, write_picture)
from tests.layer_parity import rgb_of  # noqa: E402
from tests.puppet_fakes import (Counting, Flaky, Hanging, Mirror, Raising, Warming, baked, binding,  # noqa: E402,F401
                                hooks_may_warn, installed, quiet_hooks)

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LOGGER = 'twobyteasr.puppet.picture'
MS = 400
HALF = dict(scale_x=.5, scale_y=.5)


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('puppet-export')
    return write_movie(folder/'pattern.mkv'), write_picture(folder/'picture.png')


def stacked(movie, picture, effects=None):
    """V1 the film, V2 the picture at half size with ``effects``."""
    return graph_of(movie, [clip('v'), clip('p', effects, HALF, asset_id='p')], pictures={'p': picture})


def mean_difference(first, second):
    return float(np.abs(first.astype(np.int16) - second.astype(np.int16)).mean())


def test_has_video_effects_learns_puppet(media):
    from twobyteasr.exports.effect_stream import has_video_effects, split_effects
    movie, _ = media
    bound = graph_of(movie, [clip('v', binding())])
    assert has_video_effects(bound)
    assert not has_video_effects(graph_of(movie, [clip('v', {})]))
    clean, spans, _ = split_effects(bound, 0, 25, 25, False)
    assert spans == [(0, 25)] and clean['video_tracks'] == [], 'the whole clip is painted by keyed_frames'


def test_export_paints_the_puppet_on_both_decoders(media, monkeypatch):
    from twobyteasr.playback import puppet_layer
    movie, picture = media
    reference = stacked(movie, baked(picture, Mirror(), MS))
    graph = stacked(movie, picture, binding())
    callers = []
    original = puppet_layer.frame_bytes

    def noted(*arguments, **named):
        callers.append(threading.current_thread().name)
        return original(*arguments, **named)
    monkeypatch.setattr(puppet_layer, 'frame_bytes', noted)
    fake = Counting(Mirror())
    with installed(lambda purpose: fake):
        for paint in (exported, exported_film):
            drawn = paint(graph, MS)
            assert mean_difference(drawn, paint(reference, MS)) <= .35, paint.__name__
            assert mean_difference(drawn, paint(stacked(movie, picture), MS)) > 1, 'the mirror shows'
    assert len(fake.requests) == 2
    for seen in fake.requests:
        assert seen.purpose == 'export' and seen.thread.startswith('puppet-export')
        assert (seen.frame, seen.time_ms, seen.shape) == (12, 400., (120, 160, 4))     # the source time, 30 fps
    assert callers and all(name.startswith('effect-decode') for name in callers), set(callers)


def test_snapshot_and_looks_studio_paint_the_puppet(media, monkeypatch):
    from twobyteasr.playback import puppet_layer
    from twobyteasr.studio.color_grading_ui import look_picture
    movie, picture = media
    reference = stacked(movie, baked(picture, Mirror(), MS))
    graph = stacked(movie, picture, binding())
    purposes = []
    original = puppet_layer.layer_picture

    def noted(*arguments, **named):
        purposes.append(named.get('purpose'))
        return original(*arguments, **named)
    monkeypatch.setattr(puppet_layer, 'layer_picture', noted)

    def looked(item):
        return look_picture(preview_layers(item, MS), 'p', {}, MS, SIZE[0]/SIZE[1], SIZE[0]).pixels
    fake = Counting(Mirror())
    with installed(lambda purpose: fake):
        drawn = snapshot(graph, MS)
        assert mean_difference(drawn, snapshot(reference, MS)) <= .35
        assert mean_difference(drawn, snapshot(stacked(movie, picture), MS)) > 1, 'the mirror shows'
        chosen = looked(graph)
        assert mean_difference(chosen, looked(reference)) <= .35
        assert mean_difference(chosen, looked(stacked(movie, picture))) > 1, 'the mirror shows'
    assert len(fake.requests) == 2
    assert all(seen.purpose == 'preview' and seen.thread.startswith('puppet-preview') for seen in fake.requests)
    assert purposes and set(purposes) == {'preview'}


def test_raising_renderer_exports_the_still(media, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    movie, picture = media
    plain = stacked(movie, picture)
    with installed(lambda purpose: Raising()):
        for paint in (exported, exported_film):
            assert mean_difference(paint(stacked(movie, picture, binding()), MS), paint(plain, MS)) <= .35, paint.__name__
    warnings = [record for record in caplog.records if record.name == LOGGER and record.levelno == logging.WARNING]
    assert len(warnings) == 1, [record.getMessage() for record in warnings]


def test_hanging_renderer_does_not_stop_the_export(media, monkeypatch):
    from twobyteasr.puppet import picture as puppet_picture
    monkeypatch.setitem(puppet_picture.TIMEOUT_S, 'export', .3)
    movie, picture = media
    plain = exported(stacked(movie, picture), MS)
    hanging = Counting(Hanging())
    with installed(lambda purpose: hanging):
        try:
            began = time.monotonic()
            drawn = exported(stacked(movie, picture, binding()), MS)
            took = time.monotonic() - began
        finally:
            hanging.inner.release.set()
    assert len(hanging.requests) == 1, 'the painter was asked'
    assert took < 3, took
    assert np.array_equal(drawn, plain)


def test_a_failing_hook_exports_and_snapshots_the_still(media, monkeypatch, hooks_may_warn):
    """M1.1 final review (2026-12-10): an exception inside a hook failed the export."""
    movie, picture = media
    plain = stacked(movie, picture)

    def broken(source_ms, fps):
        raise RuntimeError('frame index broke')
    with installed(lambda purpose: Mirror()) as hook:
        monkeypatch.setattr(hook, 'frame_index', broken)
        for paint in (exported, exported_film, snapshot):
            assert mean_difference(paint(stacked(movie, picture, binding()), MS), paint(plain, MS)) <= .35, paint.__name__


def old_digest(graph, **extra):
    """``nested_render._digest`` before puppets, plus ``extra`` in the identity."""
    from twobyteasr.exports.nested_render import FORMAT
    identity = {key: value for key, value in graph.items() if key != 'media_pool'}
    identity['media'] = sorted((asset['asset_id'], asset['canonical_source'], asset.get('fingerprint', ''))
                               for asset in graph['media_pool'])
    identity['format'] = FORMAT
    identity.update(extra)
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def nest(effects):
    """A nest's export graph as ``nested_render.nest_graph`` builds it; no file is read."""
    return dict(media_pool=[dict(asset_id='a', canonical_source='C:/media/film.mkv', fingerprint='film')],
                audio_mix=[], audio_tracks=[], clip_transitions=[],
                video_tracks=[dict(id='V1', z_index=0, enabled=True, clips=[clip('v', effects)])],
                width=SIZE[0], height=SIZE[1], fps=25, duration_ms=1000, transparent=True)


def test_nested_digest_is_unchanged_without_puppet(monkeypatch):
    from twobyteasr.exports import nested_render
    plain = nest({'crop': {'left': .1}})
    code = '''
import json, sys
sys.path.insert(0, sys.argv[1])
from twobyteasr.test_isolation import install
install()
from twobyteasr.exports import nested_render
digest = nested_render._digest(json.loads(sys.argv[2]))
print(json.dumps({'digest': digest, 'puppet': sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))}))
'''
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ROOT), json.dumps(plain)], cwd=ROOT,
                          env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=60, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-4000:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == {'digest': old_digest(plain), 'puppet': []}
    assert nested_render._digest(plain) == old_digest(plain)

    bound = nest(binding())
    with installed(lambda purpose: Mirror()) as picture:
        mirrored = nested_render._digest(bound)
        assert picture.lane_state('export') == 'idle', 'the digest asked a lane'
    with installed(None) as picture:                 # the default factory: no core pack here
        still = nested_render._digest(bound)
        identity = picture.renderer_identity()
        monkeypatch.setattr(picture, 'renderer_identity', lambda: '0.2.0:0123456789abcdef')
        installed_pack = nested_render._digest(bound)
    assert identity == 'none'
    assert mirrored == still == old_digest(bound, puppet='none')       # the painter's own identity plays no part
    assert installed_pack == old_digest(bound, puppet='0.2.0:0123456789abcdef')


def soon(check, within=5.):
    deadline = time.monotonic() + within
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(.01)
    return True


def nest_of(movie, picture, effects):
    """A two-frame nest (25 fps): the film under the picture with ``effects``, as ``nest_graph`` builds it."""
    from twobyteasr.exports.video_export import export_tracks
    graph = graph_of(movie, [clip('v'), clip('p', effects, asset_id='p')], pictures={'p': picture})
    return dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']),
                duration_ms=80, transparent=True)


def nest_frames(result):
    import av
    with av.open(result['path']) as container:
        return [frame.to_ndarray(format='bgra')[..., :3] for frame in container.decode(video=0)]


def same_frames(got, want):
    return len(got) == len(want) == 2 and all(mean_difference(a, b) <= 1 for a, b in zip(got, want))


@pytest.mark.parametrize('failure', ['none', 'raises'])
def test_a_nest_drawn_without_the_puppet_is_not_kept_under_its_name(media, tmp_path, monkeypatch, failure):
    """The first drawing falls back (the painter answers "use the still", or raises and the lane rests);
    once the painter draws, the nest is drawn again, and that drawing is the one kept and found again."""
    from twobyteasr.exports import nested_render
    monkeypatch.setattr(nested_render, 'renders_root', lambda: tmp_path / 'nests')
    movie, picture = media
    plain = nest_frames(nested_render.render_graph(nest_of(movie, picture, {})))
    reference = nest_frames(nested_render.render_graph(nest_of(movie, baked(picture, Mirror(), 0), {})))
    assert not same_frames(plain, reference)
    graph = nest_of(movie, picture, binding())
    fake = Flaky(Mirror(), raises=failure == 'raises')
    with installed(lambda purpose: fake) as hook:
        monkeypatch.setattr(hook, 'RETRY_AFTER_S', .3)
        first = nested_render.render_graph(graph)
        assert same_frames(nest_frames(first), plain), 'the painter drew at once'
        assert Path(first['path']) != nested_render.picture_path(graph), 'kept under the nest\'s own name'
        assert Path(first['path']).is_file() and first['digest'] == Path(first['path']).stem
        fake.broken = False
        assert soon(lambda: hook.would_ask(binding(), 'export')), 'the lane did not stop resting'
        for again in range(2):
            result = nested_render.render_graph(graph)
            assert same_frames(nest_frames(result), reference), f'drawing {again + 2} shows the source'
            assert Path(result['path']) == nested_render.picture_path(graph)


def film_frames(graph, ms, cancelled):
    """``layer_parity.exported_film``'s frames, with ``cancelled`` handed to keyed_frames as the export does."""
    from twobyteasr.exports.effect_frames import keyed_frames
    from twobyteasr.exports.video_export import export_tracks
    graph = dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']))
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    clips = [dict(item, track_id=track['id'])
             for track in sorted(graph['video_tracks'], key=lambda track: (track.get('z_index', 0), track['id']))
             for item in track['clips']]
    plan = dict(width=SIZE[0], height=SIZE[1], fps=Fraction(str(graph.get('fps') or 30)), start=Fraction(ms)/1000,
                clips=clips, assets=assets, indexes={})
    return keyed_frames(plan, graph, False, cancelled, range(1))


def test_cancelling_an_export_does_not_wait_for_the_painter(media, caplog):
    """keyed_frames hands the export's cancel check to frame_bytes: a painter that hangs holds a cancelled
    export at most 0.5 s more, and the lane is not failed for it."""
    from contextlib import closing
    caplog.set_level(logging.INFO, logger=LOGGER)
    movie, picture = media
    fake = Counting(Hanging())
    stop, outcome = threading.Event(), []

    def export():
        try:
            with closing(film_frames(stacked(movie, picture, binding()), MS, stop.is_set)) as frames:
                next(frames)
                outcome.append('drawn')
        except InterruptedError:
            outcome.append('cancelled')
        outcome.append(time.perf_counter())
    with installed(lambda purpose: fake) as hook:
        worker = threading.Thread(target=export)
        try:
            worker.start()
            assert soon(lambda: fake.requests), 'the painter was not asked'
            stopped = time.perf_counter()
            stop.set()
            worker.join(5)
            assert not worker.is_alive() and outcome[0] == 'cancelled', outcome
            assert outcome[1] - stopped <= .5 + .5, outcome[1] - stopped        # 0.5 s, with room for the export
            # Not failed, and busy with the dropped frame: a next export would wait behind it.
            assert hook.lane_state('export') == 'ready' and hook._lane('export')._late == 1
        finally:
            fake.inner.release.set()
        assert soon(lambda: not hook._lane('export')._late), 'the dropped frame was never finished'
        assert hook.lane_state('export') == 'ready'
    assert [record.getMessage() for record in caplog.records if record.name == LOGGER] == []


def test_frame_bytes_hands_the_cancel_check_on(media):
    from twobyteasr.playback import puppet_layer
    fake = Counting(Hanging())
    result = ((16, 12, bytes(16 * 12 * 4)), {'source_opaque': True})
    with installed(lambda purpose: fake):
        try:
            began = time.perf_counter()
            assert puppet_layer.frame_bytes(result, binding(), 400., cancelled=lambda: True) is result
            assert time.perf_counter() - began < .5
            calls = []

            def later():
                calls.append(1)
                return len(calls) > 3
            began = time.perf_counter()
            assert puppet_layer.frame_bytes(result, binding(), 400., cancelled=later) is result
            assert time.perf_counter() - began < 1 and len(calls) == 4
        finally:
            fake.inner.release.set()


def test_the_colour_page_draws_its_snapshot_again_once_the_painter_is_ready(media, monkeypatch):
    """While the painter warms up the snapshot shows the source; once it is ready the page takes one more
    snapshot by itself (the panel's own timer never would: nothing it watches changed)."""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.studio import color_grading_ui as grading
    movie, picture = media
    app = QApplication.instance() or QApplication([])
    graph = stacked(movie, picture, binding())
    plain = snapshot(stacked(movie, picture), MS)
    reference = snapshot(stacked(movie, baked(picture, Mirror(), MS)), MS)
    made = []
    original = grading.preview_snapshot

    def noted(*arguments, **named):
        result = original(*arguments, **named)
        made.append(rgb_of(result[0]))
        return result
    monkeypatch.setattr(grading, 'preview_snapshot', noted)
    project = SimpleNamespace(video_tracks=[], media=SimpleNamespace(width=SIZE[0], height=SIZE[1]))
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(),
                           timeline=SimpleNamespace(playhead_ms=MS, selected_segment_ids=set(), selected_video_clip_id=None),
                           _multitrack_preview_layers=lambda stamp: preview_layers(graph, stamp))
    fake = Warming(Mirror())
    with installed(lambda purpose: fake):
        panel = grading.GradingPanel(page)
        panel.resize(440, 640)
        try:
            panel.show()
            assert soon(lambda: (app.processEvents(), panel.snapshot is not None)[1]), 'no snapshot'
            assert len(made) == 1 and mean_difference(made[0], plain) <= .35, 'the painter drew while warming up'
            fake.ready.set()
            assert soon(lambda: (app.processEvents(), len(made) >= 2)[1]), 'the snapshot was not taken again'
            deadline = time.monotonic() + .5
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.02)
            assert len(made) == 2
            assert mean_difference(made[1], reference) <= .35
        finally:
            panel.hide()
            panel.deleteLater()
            app.processEvents()


def test_render_chunks_never_take_a_puppet_clip(tmp_path):
    """The workbench's disk pre-render (render_chunks) leaves puppet clips alone: already right in M1.1."""
    import av
    from twobyteasr.exports.render_chunks import chunks
    path = tmp_path / 'source.mkv'
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('ffv1', rate=30)
        stream.width, stream.height, stream.pix_fmt = 32, 24, 'bgra'
        for packet in [*stream.encode(av.VideoFrame.from_ndarray(np.zeros((24, 32, 4), np.uint8), format='bgra')),
                       *stream.encode()]:
            out.mux(packet)

    def graph(effects):
        item = dict(id='c', asset_id='a', timeline_in_ms=0, timeline_out_ms=200, source_in_ms=0, source_out_ms=200,
                    playback_rate=1, transform={}, effects=effects)
        return dict(width=32, height=24, fps='30', media_pool=[dict(asset_id='a', canonical_source=str(path),
                    video_metadata=dict(width=32, height=24, fps=30))], video_tracks=[dict(id='v', clips=[item])])
    assert [chunk.key != '' for chunk in chunks(graph({}), 0, 200, 'test')] == [True]
    assert [chunk.key for chunk in chunks(graph(binding()), 0, 200, 'test')] == ['']
