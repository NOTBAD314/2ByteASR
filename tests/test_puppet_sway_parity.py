"""M1.3 acceptance S4: a clip whose puppet has a sway chain, through the four picture outputs, with the real
engine built from this tree (``tests/test_puppet_engine_parity.py``'s ``pack`` fixture: no fake painter
anywhere here).

The puppet is M1.2's parity puppet (``test_puppet_engine_parity``: the 96 x 72 texture, its generated mesh,
the fixed pin 'base' on the blue block, the position pin 'tip' on the red block) with three more position
pins below 'tip' and one chain 'hair' over tip, h1, h2, h3 ('tip' its root): one document with the preset
long_hair, one with gale, and a third with the same pins and no chain. The clip's keys move only the root
handle (``root.x``, ``root.rotation``), from 0 to 1.2 s and again from 11 to 13.6 s; between the two nothing
moves, so long_hair comes to rest (measured: asleep from frame 115, 4.6 s) while gale keeps blowing.

The clip is a held still picture (160 x 120, so every output asks for a frame of that size), untransformed
on V2 over a film on V1; both are 14 s long, at 25 fps like the puppet, so puppet frame n is source
time n * 40 ms. Every frame of the film is the same picture, so a clip moved on the timeline (trimmed) can
be compared with the untrimmed one byte for byte at another timeline time.

The four outputs are ``tests/layer_parity.py``'s painters (paused preview, playback thread, colour-page
snapshot, export by the still painter and by the film decoder). The reference is a third engine process
asked directly: ``render`` with ``sim`` from frame 0 (its own key, the poses ``pose_at`` gives for frames
0..n), or with the frame's pose for the document without a chain; its frame is saved as a PNG and composed
in the same project without a puppet, as M1.2 did. Comparisons are of the whole 480 x 270 picture (129,600
pixels, 3 channels) unless a test says otherwise; each test prints an ``[EVIDENCE]`` line of what it
compared.

The preview lane gives the source picture when a frame takes longer than 0.5 s (picture.py); so that a
loaded machine cannot fail a comparison that is about pictures, a frame is first asked of the preview lane
until it draws (``prime``), and every hook call of every output is then checked to have drawn. How long the
preview takes to show a far frame is measured by the real-window script, not here.
"""
from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from itertools import combinations
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QImage  # noqa: E402

from tests.layer_parity import (FILM_PAINTERS, SIZE, all_painters, assert_same, clip, exported, graph_of,  # noqa: E402
                                paused, pattern, playing, write_movie, write_picture)
from tests.puppet_fakes import quiet_hooks  # noqa: E402,F401
from tests.test_puppet_engine_parity import (PICTURE, _keyed, _wait_for, bgra_of, pack,  # noqa: E402,F401
                                             puppet_document, texture_png)
from tests.test_puppet_engine_parity import baked as as_png  # noqa: E402
from twobyteasr.playback import puppet_layer  # noqa: E402
from twobyteasr.puppet import engine_process as ep  # noqa: E402
from twobyteasr.puppet import physics, picture, store  # noqa: E402
from twobyteasr.puppet.engine_renderer import EngineRenderer, pose_at  # noqa: E402

FPS = 25                                    # the binding's, the film's and the project's
LONG_MS = 14000                             # the film and the clip: puppet frames 0..349
LAST = LONG_MS * FPS // 1000 - 1
PRESETS = ('long_hair', 'gale')
CHAIN = (('tip', 72, 28), ('h1', 72, 40), ('h2', 72, 52), ('h3', 72, 62))      # the root first
KEYS = {'root.x': [[0, 0, 'linear'], [400, 10, 'ease-in-out'], [800, -6, 'ease-in-out'], [1200, 0, 'linear'],
                   [11000, 0, 'linear'], [11800, 8, 'ease-in-out'], [12600, -5, 'ease-in-out'], [13600, 0, 'linear']],
        'root.rotation': [[0, 0, 'linear'], [600, 12, 'ease-in-out'], [1200, 0, 'linear'],
                          [11400, 0, 'linear'], [12400, -10, 'ease-in-out'], [13400, 0, 'linear']]}
EARLY, MIDDLE, LATE = 5, 20, 200            # the root moving, moving, and stopped for 6.8 s (long_hair asleep)
TRIM_FIRST, TRIM_SHOWN = 300, 330           # the trimmed clip's first frame; a frame while the root moves again
TRIM_AT = 2000                              # where the trimmed clip starts on the timeline
CUT = 15                                    # the split: the root moving
PLAYED, BACK, FORWARD = 60, 12, 47          # played through 0..60, then paused at 12 and at 47
SWAY_PIXELS = 100                           # the least pixels the chain must move (sum of |RGB| > 60)
MAIN = threading.main_thread().name


def ms_of(frame: int) -> int:
    return frame * 1000 // FPS


def sway_document(texture_sha: str, preset: str | None) -> dict:
    pins = [{'id': 'base', 'position': [18, 56], 'kind': 'fixed'}]
    pins += [{'id': pin, 'position': [x, y], 'kind': 'position'} for pin, x, y in CHAIN]
    document = puppet_document(f'p-sway-{preset}', texture_sha, pins)
    if preset is not None:
        document['chains'] = [{'id': 'hair', 'name': '头发', 'kind': 'pins', 'nodes': [pin for pin, *_ in CHAIN],
                               'preset': preset, 'seed': 7}]
    return document


def bound(sha: str, keys=KEYS) -> dict:
    return {'puppet': {'id': 'p-sway', 'doc': sha, 'fps': float(FPS), 'keys': deepcopy(keys)}}


def sway_clip(identity: str, effects, *, source_in=0, source_out=LONG_MS, timeline_in=None) -> dict:
    timeline_in = source_in if timeline_in is None else timeline_in
    return clip(identity, effects, None, asset_id='p', source_in_ms=source_in, source_out_ms=source_out,
                timeline_in_ms=timeline_in, timeline_out_ms=timeline_in + source_out - source_in)


def project(media, clips: list, source=None) -> dict:
    """V1 the film for 14 s; V2 ``clips``, all on that one track; the V2 picture is ``source`` (a PNG) or
    the clip's source picture."""
    graph = graph_of(media.movie, [clip('v', source_out_ms=LONG_MS, timeline_out_ms=LONG_MS), clips[0]],
                     pictures={'p': source or media.picture}, duration_ms=LONG_MS)
    graph['video_tracks'][1]['clips'].extend(clips[1:])
    return graph


def whole(media, effects) -> dict:
    return project(media, [sway_clip('p', effects)])


def shown_source_ms(graph: dict, ms: int) -> int:
    """The source time of the puppet clip shown at timeline ``ms``, as the preview's layers have it."""
    shown = [item for track in graph['video_tracks'] for item in track['clips']
             if puppet_layer.has_puppet(item['effects']) and item['timeline_in_ms'] <= ms < item['timeline_out_ms']]
    assert len(shown) == 1, (ms, [item['id'] for item in shown])
    item = shown[0]
    return int(item['source_in_ms'] + (ms - item['timeline_in_ms']) * item['playback_rate'])


def prime(effects: dict, source_ms: float) -> None:
    """Ask the preview lane for the frame at ``source_ms`` until it draws it (it may be starting its engine,
    or resting after a frame that took longer than its wait)."""
    source = np.zeros((PICTURE[1], PICTURE[0], 4), np.uint8)
    states = []

    def drew():
        states.append(picture.lane_state('preview'))
        return picture.puppet_picture(source, effects, source_ms) is not source
    assert _wait_for(drew, 60), ('the preview lane did not draw', source_ms, sorted(set(states)))


def note(capsys, title: str, payload) -> None:
    with capsys.disabled():
        print(f'\n[EVIDENCE] {title}: {json.dumps(payload, ensure_ascii=False, default=str)}')


def worst_pair(pictures: dict) -> float:
    """The largest mean |difference| (of 255) between any two of ``pictures``."""
    return max(float(np.abs(a - b).mean()) for a, b in combinations(pictures.values(), 2))


def assert_agree(pictures: dict) -> float:
    """``assert_same`` (each picture within 0.35/255 of 'exported') and every pair within 0.35/255 too:
    the worst pair's mean difference."""
    assert_same(pictures)
    worst = worst_pair(pictures)
    assert worst <= .35, ('two outputs differ by more than 0.35/255 on average', round(worst, 4))
    return worst


def moved(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    return np.abs(first - second).sum(-1) > 60


def unequal(first, second) -> list:
    """The keys (or indexes) at which two dicts (or lists) of pictures are not byte for byte the same."""
    if isinstance(first, dict):
        return [name for name in first if not np.array_equal(first[name], second[name])]
    return [index for index, (a, b) in enumerate(zip(first, second)) if not np.array_equal(a, b)]


# ---------------------------------------------------------------- fixtures

@pytest.fixture(scope='module')
def media(pack, tmp_path_factory):
    folder = tmp_path_factory.mktemp('sway-parity')
    texture = store.put_texture(texture_png())
    shas = {preset: store.put_document(sway_document(texture, preset)) for preset in (*PRESETS, None)}
    film = write_movie(folder / 'film.mkv', frames=LONG_MS * FPS // 1000, picture=lambda index: pattern(0))
    return SimpleNamespace(folder=folder, movie=film, picture=write_picture(folder / 'picture.png'), shas=shas)


@pytest.fixture(scope='module')
def direct(pack, media):
    """``png(sha, frame)``: the frame a third engine process draws when asked directly (see the module's
    text), as a PNG; ``frame(sha, n)`` the BGRA array."""
    engine = ep.start(timeout=30)
    opened, drawn = set(), {}

    def frame(sha: str, n: int) -> np.ndarray:
        if (sha, n) in drawn:
            return drawn[sha, n]
        document = store.get_document(sha)
        if sha not in opened:
            engine.call('open', timeout=30, doc=sha, document=document, textures=[
                {'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
                for row in document['textures']])
            opened.add(sha)
        poses = [pose_at(document, {'keys': KEYS}, k * 1000 / FPS) for k in range(n + 1)]
        what = (dict(sim={'key': 'reference', 'fps': float(FPS), 'frame': n, 'from': 0, 'poses': poses})
                if document.get('chains') else dict(pose=poses[-1]))
        result, data = engine.call_frame('render', timeout=30, doc=sha, width=PICTURE[0], height=PICTURE[1],
                                         deform='arap', **what)
        assert (result['width'], result['height'], result['format']) == (*PICTURE, 'bgra8')
        drawn[sha, n] = np.frombuffer(data, np.uint8).reshape(PICTURE[1], PICTURE[0], 4).copy()
        return drawn[sha, n]

    def png(sha: str, n: int):
        return as_png(frame(sha, n), media.folder / f'reference-{sha[:8]}-{n}.png')
    try:
        yield SimpleNamespace(frame=frame, png=png)
    finally:
        engine.close()


@pytest.fixture
def seen(monkeypatch):
    """Every hook call for a puppet layer: ``layers`` (layer_picture: thread, source ms, drew, BGRA handed
    back) and ``frames`` (frame_bytes: the same); and ``sims``, every engine request carrying ``sim`` (pid,
    op, frame, from, how many poses, 'ok' or the engine's code)."""
    record = SimpleNamespace(layers=[], frames=[], sims=[])
    layer_picture, frame_bytes = puppet_layer.layer_picture, puppet_layer.frame_bytes
    call, call_frame = ep.Engine.call, ep.Engine.call_frame

    def noting_layer(image, effects, source_ms, **options):
        answer = layer_picture(image, effects, source_ms, **options)
        if puppet_layer.has_puppet(effects):
            record.layers.append(SimpleNamespace(thread=threading.current_thread().name, ms=float(source_ms),
                                                 drawn=answer is not image,
                                                 bgra=bgra_of(answer.convertToFormat(QImage.Format.Format_ARGB32))))
        return answer

    def noting_bytes(result, effects, source_ms, **options):
        answer = frame_bytes(result, effects, source_ms, **options)
        if puppet_layer.has_puppet(effects):
            (width, height, data), _receipt = answer
            record.frames.append(SimpleNamespace(thread=threading.current_thread().name, ms=float(source_ms),
                                                 drawn=answer is not result,
                                                 bgra=np.frombuffer(data, np.uint8).reshape(height, width, 4).copy()))
        return answer

    def noting(original):
        def wrapper(self, op, **params):
            sim = params.get('sim')
            row = None
            if isinstance(sim, dict):
                row = SimpleNamespace(pid=self.pid, op=op, frame=sim.get('frame'), start=sim.get('from'),
                                      poses=len(sim.get('poses') or ()), outcome='sent')
                record.sims.append(row)
            try:
                answer = original(self, op, **params)
            except ep.EngineUnavailable as exc:
                if row is not None:
                    row.outcome = exc.remote_code if exc.code == 'remote' else exc.code
                    row.detail = getattr(exc, 'remote_detail', None)
                raise
            if row is not None:
                row.outcome = 'ok'
            return answer
        return wrapper
    monkeypatch.setattr(puppet_layer, 'layer_picture', noting_layer)
    monkeypatch.setattr(puppet_layer, 'frame_bytes', noting_bytes)
    monkeypatch.setattr(ep.Engine, 'call', noting(call))
    monkeypatch.setattr(ep.Engine, 'call_frame', noting(call_frame))
    return record


def every_hook_drew(seen) -> tuple[int, int]:
    """(layer_picture calls, frame_bytes calls) since the lists were last cleared; each must have drawn."""
    missed = [(row.thread, row.ms) for row in seen.layers + seen.frames if not row.drawn]
    assert not missed, ('a hook handed back the source picture', missed)
    return len(seen.layers), len(seen.frames)


def exported_shown(graph, ms):
    """``layer_parity.exported`` of the graph cut to the clips shown at ``ms``, as the app cuts it
    (``timeline_media.resolve_frame_graph``) before ``effect_still``, which reads only such a graph: a track
    holding the two halves of a split clip has one not shown at ``ms``."""
    tracks = [dict(track, clips=[item for item in track['clips'] if item['timeline_in_ms'] <= ms < item['timeline_out_ms']])
              for track in graph['video_tracks']]
    return exported(dict(graph, video_tracks=tracks), ms)


PAINTERS = dict(FILM_PAINTERS, exported=exported_shown)


def outputs(graph, effects, ms, seen) -> dict:
    """The four outputs (five painters) at timeline ``ms``, the frame first drawn by the preview lane; every
    hook drew, and every hook was asked for the clip's source time there."""
    source_ms = shown_source_ms(graph, ms)
    prime(effects, source_ms)
    seen.layers.clear(), seen.frames.clear()
    pictures = all_painters(graph, ms, PAINTERS)
    layers, frames = every_hook_drew(seen)
    assert layers >= 3 and frames >= 2, (layers, frames)        # paused, playing, snapshot; two exports
    asked = sorted({row.ms for row in seen.layers + seen.frames})
    assert asked == [source_ms], (ms, source_ms, asked)
    return pictures


def drawn_by_hook(seen, thread_is_main: bool):
    rows = [row for row in seen.layers if (row.thread == MAIN) == thread_is_main]
    assert rows, 'no hook call on that thread'
    return rows[-1]


# ---------------------------------------------------------------- the four outputs agree, and the chain sways

@pytest.mark.parametrize('preset', PRESETS)
def test_the_four_outputs_draw_the_swaying_engines_frames(media, direct, seen, preset, capsys):
    """At frames 5 and 20 (the root moving) and 200 (stopped 6.8 s before): the five painters agree with
    each other and with the reference engine's frame within 0.35/255; while the root moves they differ from
    the same clip without the chain where the chain moved; at frame 200 long_hair is asleep and every output
    equals the clip without the chain byte for byte, while gale is still blown about."""
    sha, plain = media.shas[preset], media.shas[None]
    rows = []
    for frame in (EARLY, MIDDLE, LATE):
        ms = ms_of(frame)
        effects, without_effects = bound(sha), bound(plain)
        pictures = outputs(whole(media, effects), effects, ms, seen)
        without = outputs(whole(media, without_effects), without_effects, ms, seen)
        want = exported(project(media, [sway_clip('p', None)], direct.png(sha, frame)), ms)
        want_without = exported(project(media, [sway_clip('p', None)], direct.png(plain, frame)), ms)
        worst = assert_agree(dict(pictures, reference=want))
        assert_agree(dict(without, reference=want_without))
        chain = moved(want, want_without)
        row = dict(frame=frame, pixels=int(np.prod(SIZE)), worst_pair_mean=round(worst, 4),
                   worst_pixel=int(max(np.abs(got - want).max() for got in pictures.values())),
                   chain_moved_pixels=int(chain.sum()))
        if frame == LATE and preset == 'long_hair':
            assert np.array_equal(direct.frame(sha, frame), direct.frame(plain, frame)), 'the engine: not asleep'
            assert unequal(pictures, without) == [], ('asleep, yet an output differs from the clip without the chain',
                                                      unequal(pictures, without))
            row['equal_to_without_chain'] = sorted(pictures)
        else:
            assert chain.sum() >= SWAY_PIXELS, (frame, int(chain.sum()), 'the chain hardly moved')
            for name, got in pictures.items():
                swayed = moved(got, without[name])
                assert swayed.sum() >= SWAY_PIXELS, (name, frame, int(swayed.sum()))
                assert float(np.abs(got - want)[chain].mean()) < 3, (name, frame, 'not the swaying frame there')
                assert float(np.abs(got - without[name])[chain].mean()) > 30, (name, frame, 'the chain did not move')
            row['moved_pixels_per_output'] = {name: int(moved(got, without[name]).sum()) for name, got in pictures.items()}
        rows.append(row)
    note(capsys, f'four outputs, {preset}', rows)


def test_skipped_frames_draw_the_same_bytes_without_a_need_poses_round_trip(media, direct, seen, capsys):
    """Final review Minor 4, with the real engine: frames 0, 3, 7, 8 and 20 asked in that order of one painter
    (the export's, called directly) are byte for byte what a painter asked for every frame 0..20 drew, and
    what the reference engine draws from frame 0; the skipped frames' poses went in the first request
    (from the frame after the last one drawn) and no request was answered need_poses."""
    sha = media.shas['long_hair']
    binding = bound(sha)['puppet']
    pixels = np.zeros((PICTURE[1], PICTURE[0], 4), np.uint8)
    pixels.flags.writeable = False

    def draw(painter, frame):
        got = painter.render(picture.PuppetFrame(binding, frame, float(FPS), frame * 1000 / FPS, pixels, 'export'))
        assert got is not None, frame
        return got.copy()
    every, skipping = EngineRenderer('export'), EngineRenderer('export')
    try:
        want = {frame: draw(every, frame) for frame in range(21)}
        seen.sims.clear()
        got = {frame: draw(skipping, frame) for frame in (0, 3, 7, 8, 20)}
    finally:
        every.close()
        skipping.close()
    asked = [(row.op, row.frame, row.start, row.poses, row.outcome) for row in seen.sims]
    assert asked == [('render', 0, 0, 1, 'ok'), ('render', 3, 1, 3, 'ok'), ('render', 7, 4, 4, 'ok'),
                     ('render', 8, 8, 1, 'ok'), ('render', 20, 9, 12, 'ok')], asked
    assert unequal(got, {frame: want[frame] for frame in got}) == []
    assert unequal(got, {frame: direct.frame(sha, frame) for frame in got}) == []
    assert not np.array_equal(got[20], got[0])
    note(capsys, 'skipped frames', dict(frames=sorted(got), requests=asked, bytes_equal=len(got)))


# ---------------------------------------------------------------- seeking, trimming, splitting

def paused_drawn(graph, ms, seen, effects, tries=3):
    """``layer_parity.paused`` at timeline ``ms`` until its puppet hook drew (a frame slower than the
    preview's wait shows the source first and is drawn meanwhile, as the app's repaint has it): (picture,
    hook row, tries)."""
    for attempt in range(1, tries + 1):
        seen.layers.clear()
        got = paused(graph, ms)
        row = drawn_by_hook(seen, True)
        assert row.ms == shown_source_ms(graph, ms), (ms, row.ms)
        if row.drawn:
            return got, row, attempt
        prime(effects, row.ms)
    raise AssertionError(('the paused preview never drew', ms))


@pytest.mark.parametrize('preset', PRESETS)
def test_a_seek_back_and_forth_in_the_paused_preview_shows_what_playing_showed(media, direct, seen, preset,
                                                                                capsys):
    """Fresh engines; frames 0..60 played in order by the playback thread; then the paused preview at frame
    12 (back) and 47 (forth): the puppet's picture the hook hands over is byte for byte the one playing
    handed over for that frame, and the composed picture is within 0.35/255 of playing's, and playing's
    within 0.35/255 of the reference engine's frame from frame 0 (so playback's frame-by-frame state is
    tied to the independent reference, not only to the same engine's catch-up). The engine caught up from
    a frame before each (its 'from'), so the state was rebuilt, not reused."""
    effects = bound(media.shas[preset])
    graph = whole(media, effects)
    picture.reset()
    prime(effects, 0)
    played = {}
    for frame in range(PLAYED + 1):
        seen.layers.clear()
        composed = playing(graph, ms_of(frame))
        row = drawn_by_hook(seen, False)
        assert row.drawn and row.ms == ms_of(frame), (frame, row.drawn, row.ms)
        played[frame] = composed, row.bgra
    assert not np.array_equal(played[BACK][1], played[FORWARD][1])
    rows = []
    for frame in (BACK, FORWARD):
        seen.sims.clear()
        got, row, tries = paused_drawn(graph, ms_of(frame), seen, effects)
        assert np.array_equal(row.bgra, played[frame][1]), (frame, 'the seek drew another picture than playing')
        mean = float(np.abs(got - played[frame][0]).mean())
        assert mean <= .35, (frame, mean)
        want = exported(project(media, [sway_clip('p', None)], direct.png(media.shas[preset], frame)), ms_of(frame))
        assert float(np.abs(played[frame][0] - want).mean()) <= .35, frame
        renders = [(r.op, r.frame, r.start, r.poses, r.outcome) for r in seen.sims if r.frame == frame]
        assert any(op == 'render' and start < frame and outcome == 'ok' for op, _f, start, _p, outcome in renders), renders
        rows.append(dict(frame=frame, tries=tries, composed_mean_to_playing=round(mean, 4),
                         layer_bytes_equal=int(row.bgra.size), engine_requests=renders))
    note(capsys, f'seek back and forth, {preset}', rows)


@pytest.mark.parametrize('preset', PRESETS)
def test_a_trimmed_clip_runs_its_physics_from_source_time_zero(media, direct, seen, preset, capsys):
    """The clip trimmed to start at source frame 300 and placed at 2 s on the timeline, drawn first with
    fresh engines (its first frame, then source frame 330 through every output, and 36 film frames from its
    start): each engine caught up from frame 0; every output shows for source frame 330 what the untrimmed
    clip shows for it (drawn after fresh engines again), byte for byte, and the reference within 0.35/255;
    the chain is swaying there."""
    sha = media.shas[preset]
    effects = bound(sha)
    trimmed = project(media, [sway_clip('p', effects, source_in=ms_of(TRIM_FIRST), timeline_in=TRIM_AT)])
    untrimmed = whole(media, effects)
    shown_at = TRIM_AT + ms_of(TRIM_SHOWN - TRIM_FIRST)
    picture.reset()
    seen.sims.clear()
    first, first_row, tries = paused_drawn(trimmed, TRIM_AT, seen, effects)
    assert first_row.ms == ms_of(TRIM_FIRST)
    film_trimmed = _keyed(trimmed, TRIM_AT, 36)
    caught = sorted({(r.pid, r.op, r.frame, r.start, r.poses, r.outcome) for r in seen.sims if r.frame == TRIM_FIRST})
    starts = {r.pid: r.start for r in seen.sims if r.frame == TRIM_FIRST and r.outcome == 'ok'}
    assert len(starts) == 2 and set(starts.values()) == {0}, ('each lane caught up from frame 0', caught)
    trimmed_pictures = outputs(trimmed, effects, shown_at, seen)
    picture.reset()
    untrimmed_pictures = outputs(untrimmed, effects, ms_of(TRIM_SHOWN), seen)
    film_untrimmed = _keyed(untrimmed, ms_of(TRIM_FIRST), 36)
    want = exported(project(media, [sway_clip('p', None)], direct.png(sha, TRIM_SHOWN)), ms_of(TRIM_SHOWN))
    without = exported(project(media, [sway_clip('p', None)], direct.png(media.shas[None], TRIM_SHOWN)),
                       ms_of(TRIM_SHOWN))
    worst = assert_agree(dict(trimmed_pictures, reference=want))
    assert unequal(trimmed_pictures, untrimmed_pictures) == [], unequal(trimmed_pictures, untrimmed_pictures)
    assert len(film_trimmed) == len(film_untrimmed) == 36 and unequal(film_trimmed, film_untrimmed) == [], \
        unequal(film_trimmed, film_untrimmed)
    assert moved(want, without).sum() >= SWAY_PIXELS, int(moved(want, without).sum())
    note(capsys, f'trimmed clip, {preset}', dict(
        timeline_ms_shown=shown_at, first_frame_tries=tries, catch_up_requests_for_frame_300=caught,
        outputs_equal_byte_for_byte=sorted(trimmed_pictures), film_frames_equal=len(film_trimmed),
        worst_pair_mean=round(worst, 4), chain_moved_pixels=int(moved(want, without).sum())))


@pytest.mark.parametrize('preset', PRESETS)
def test_a_split_clip_shows_across_the_cut_what_the_whole_clip_shows(media, direct, seen, preset, capsys):
    """The clip split at frame 15 as Studio splits one (the right half a copy with the same puppet record,
    ``timeline/studio_clip_edit._split``): at frames 14, 15 and 16 every output, and the film decoder over
    frames 10..19, show what the unsplit clip shows, byte for byte (each drawn with fresh engines). At
    frames 15 and 16 (the right half) every output is within 0.35/255 of the reference engine's swaying
    frame and differs from the chain-free reference where the chain moved; the right half was drawn by
    simulated renders."""
    sha, plain = media.shas[preset], media.shas[None]
    effects = bound(sha)
    left = sway_clip('p', effects, source_out=ms_of(CUT))
    right = dict(deepcopy(left), id='p-right', source_in_ms=ms_of(CUT), source_out_ms=LONG_MS,
                 timeline_in_ms=ms_of(CUT), timeline_out_ms=LONG_MS)
    graphs = {'split': project(media, [left, right]), 'whole': whole(media, effects)}
    frames = (CUT - 1, CUT, CUT + 1)
    got, simulated = {}, {}
    for name, graph in graphs.items():
        picture.reset()
        seen.sims.clear()
        got[name] = {frame: outputs(graph, effects, ms_of(frame), seen) for frame in frames}
        got[name]['film'] = _keyed(graph, ms_of(CUT - 5), 10)
        simulated[name] = sorted({(r.op, r.frame, r.start, r.poses, r.outcome) for r in seen.sims})
    after_cut = [row for row in simulated['split'] if row[0] == 'render' and row[4] == 'ok' and row[1] >= CUT]
    assert after_cut, ('no simulated render of a frame of the right half', simulated['split'])
    rows = []
    for frame in frames:
        worst = assert_agree(got['split'][frame])
        differ = unequal(got['split'][frame], got['whole'][frame])
        assert differ == [], (frame, differ)
        if frame < CUT:
            continue
        want = exported(project(media, [sway_clip('p', None)], direct.png(sha, frame)), ms_of(frame))
        without = exported(project(media, [sway_clip('p', None)], direct.png(plain, frame)), ms_of(frame))
        worst = assert_agree(dict(got['split'][frame], reference=want))
        chain = moved(want, without)
        assert chain.sum() >= SWAY_PIXELS, (frame, int(chain.sum()), 'the chain hardly moved')
        swayed = {name: int(moved(picture_, without).sum()) for name, picture_ in got['split'][frame].items()}
        assert min(swayed.values()) >= SWAY_PIXELS, (frame, 'an output shows the pose without the chain', swayed)
        rows.append(dict(frame=frame, worst_pair_mean_with_reference=round(worst, 4), chain_moved_pixels=int(chain.sum()),
                         moved_from_chain_free_per_output=swayed))
    assert len(got['split']['film']) == 10 and unequal(got['split']['film'], got['whole']['film']) == [], \
        unequal(got['split']['film'], got['whole']['film'])
    note(capsys, f'split clip, {preset}', dict(frames=frames, film_frames=list(range(CUT - 5, CUT + 5)),
                                              outputs_equal_byte_for_byte=sorted(got['split'][CUT]),
                                              right_half=rows, simulated_renders_after_the_cut=len(after_cut),
                                              first_after_the_cut=after_cut[0]))


# ---------------------------------------------------------------- baked

@pytest.mark.parametrize('preset', PRESETS)
def test_a_baked_clip_draws_the_unbaked_pictures_in_the_four_outputs(media, seen, preset, capsys):
    """``EngineRenderer.simulate`` over the clip's range (frames 0..349) baked by ``physics.bake``: at frames
    5, 20 and 330 the four outputs of the baked clip agree within 0.35/255 and equal the unbaked clip's
    within 1/255 per channel (reported: how many differ at all). The request watcher saw simulated renders
    for the unbaked clip, and none for the baked one."""
    sha = media.shas[preset]
    document, binding = store.get_document(sha), bound(sha)['puppet']
    painter = EngineRenderer('export')
    try:
        positions = painter.simulate(binding, LAST)
    finally:
        painter.close()
    baked_binding = physics.bake(document, binding, positions, 0, LAST)
    assert baked_binding['baked'] == ['hair'] and physics.active_chains(document, baked_binding) == []
    baked_effects = {'puppet': baked_binding}
    rows = []
    for frame in (EARLY, MIDDLE, TRIM_SHOWN):
        ms = ms_of(frame)
        seen.sims.clear()
        unbaked = outputs(whole(media, bound(sha)), bound(sha), ms, seen)
        watched = [r for r in seen.sims if r.op == 'render' and r.outcome == 'ok']
        assert watched, ('the request watcher saw no simulated render of the unbaked clip', frame)
        seen.sims.clear()
        pictures = outputs(whole(media, baked_effects), baked_effects, ms, seen)
        assert not seen.sims, 'the baked clip was simulated'
        assert_agree(pictures)
        worst = {name: int(np.abs(pictures[name] - unbaked[name]).max()) for name in pictures}
        assert max(worst.values()) <= 1, (frame, worst)
        rows.append(dict(frame=frame, worst_pixel=worst, unequal_outputs=unequal(pictures, unbaked),
                         unbaked_simulated_renders=len(watched), baked_simulated_requests=0))
    note(capsys, f'baked clip, {preset}', dict(keys=sum(len(points) for points in baked_binding['keys'].values()),
                                              rows=rows))
