"""Baking a sway chain with the real engine (``studio/puppet_bake.py``): the paused preview and the export show the
same picture before and after, a followed chain still goes with the pin it follows, and restoring gives back what was.

Skipped where the app's own Node (tools/node) is missing."""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import weakref
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.layer_parity import clip, exported, graph_of, paused, pattern as film_picture, write_movie  # noqa: E402
from tests.layer_parity import write_picture  # noqa: E402
from tests.puppet_fakes import quiet_hooks  # noqa: E402,F401
from tests.studio_layers import select  # noqa: E402
from tests.test_puppet_engine_parity import _wait_for, pack  # noqa: E402,F401
from tests.test_puppet_follow import HAIR, HEAD, SIDE, carried, document, keyed  # noqa: E402
from tests.test_puppet_project import page  # noqa: E402,F401
from tests.test_puppet_rig_parity import pattern, png  # noqa: E402
from tests.test_puppet_session import settle  # noqa: E402
from twobyteasr.puppet import physics, picture, rig, store  # noqa: E402
from twobyteasr.puppet.clip_binding import KEY, binding  # noqa: E402
from twobyteasr.puppet.pose import pose_at  # noqa: E402
from twobyteasr.studio import puppet_bake, puppet_session  # noqa: E402

FPS = 25
MOMENTS = 80, 400, 920, 1720, 2960          # ms of the clip, which lasts 3 s
LASTS_MS = 3000
SWAY = 'chain:hair'
TURNS = keyed(root__x=[[0, 0, 'linear'], [300, 30, 'ease-in-out'], [900, -20, 'linear'], [1600, 0, 'linear']],
              head__rotation=[[0, 0, 'linear'], [400, 35, 'ease-out'], [1000, -20, 'linear'], [2000, 10, 'linear']],
              head__scale=[[0, 1, 'linear'], [1200, 1.3, 'linear']])['keys']
CLIPS = {'wind': dict(follow=None, preset='gale'), 'no wind': dict(follow=None, preset='long_hair'),
         'followed': dict(follow='head', preset='inertia')}


@pytest.fixture(scope='module')
def stage(pack, tmp_path_factory):  # noqa: F811
    """``effects(name)`` of a clip that shows one of CLIPS, ``graph(effects)``: it on V2 over a film."""
    folder = tmp_path_factory.mktemp('bake-parity')
    y, x = np.mgrid[0:SIDE, 0:SIDE]
    texture = store.put_texture(png(pattern(SIDE, SIDE, np.where(np.hypot(x - SIDE / 2, y - SIDE / 2) < SIDE * .47, 255, 0))))
    movie = write_movie(folder / 'film.mkv', frames=LASTS_MS * FPS // 1000, picture=lambda index: film_picture(0))
    still = write_picture(folder / 'picture.png')

    def effects(name):
        sha = store.put_document(document(texture=texture, **CLIPS[name]))
        return {KEY: {'id': 'p', 'doc': sha, 'fps': float(FPS), 'keys': copy.deepcopy(TURNS)}}

    def graph(shown):
        times = dict(source_out_ms=LASTS_MS, timeline_out_ms=LASTS_MS)
        return graph_of(movie, [clip('v', **times), clip('p', shown, None, asset_id='p', **times)],
                        pictures={'p': still}, duration_ms=LASTS_MS)
    return SimpleNamespace(effects=effects, graph=graph)


@pytest.fixture(autouse=True)
def one_data_folder(pack, monkeypatch):  # noqa: F811
    """``pack``'s, also for a page, which asks with an argument."""
    from twobyteasr.projects import studio_project
    folder = studio_project.studio_data_root()
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda base=None: folder)


def baked(effects, last, first=0):
    """What the baking thread makes of it, on such a thread."""
    document_, record, outcome = store.get_document(effects[KEY]['doc']), binding(effects), {}
    worker = threading.Thread(target=puppet_bake._bake, daemon=True, args=(
        document_, record, rig.part_of(document_, record, SWAY), first, last, threading.Event(), outcome))
    worker.start()
    worker.join(60)
    assert outcome.keys() == {'record'}, outcome
    return {KEY: outcome['record']}


def drawn(effects, ms, size=(240, 240)):
    """The preview lane's frame at that source time."""
    source, got = np.zeros((*size, 4), np.uint8), []

    def drew():
        got[:] = [picture.puppet_picture(source, effects, ms)]
        return got[0] is not source
    assert _wait_for(drew, 60), ms
    return got[0]


def apart(first, second) -> int:
    return int(np.abs(np.asarray(first).astype(int) - np.asarray(second).astype(int)).max())


def note(capsys, title, payload):
    with capsys.disabled():
        print(f'\n[EVIDENCE] {title}: {json.dumps(payload, ensure_ascii=False, default=str)}')


@pytest.mark.parametrize('name', CLIPS)
def test_baking_changes_no_picture(stage, name, capsys):
    """Byte for byte where nothing is followed; a followed chain's keys are turned back and forth, to rounding."""
    swaying = stage.effects(name)
    after = baked(swaying, LASTS_MS * FPS // 1000)
    assert physics.active_chains(store.get_document(after[KEY]['doc']), after[KEY]) == []
    still = {KEY: dict(swaying[KEY], doc=store.put_document(
        rig.switched(store.get_document(swaying[KEY]['doc']), SWAY, True)))}
    limit, worst, moved = int(name == 'followed'), {}, 0
    for ms in MOMENTS:
        pictures = []
        for effects in (swaying, after, still):
            drawn(effects, ms)                              # so that the paused preview has it in time
            graph = stage.graph(effects)
            pictures.append((paused(graph, ms), exported(graph, ms)))
        worst[ms] = [apart(before, now) for before, now in zip(*pictures[:2])]
        moved += min(int((np.abs(one - other).sum(-1) > 60).sum()) for one, other in zip(pictures[0], pictures[2]))
    note(capsys, f'{name}: largest difference of a pixel before and after baking (paused, exported)', worst)
    assert moved > 1000, 'the chain shows'
    assert max(map(max, worst.values())) <= limit, worst


def test_a_baked_chain_goes_whole_with_the_head_it_follows(stage):
    """After baking the head is turned by other keys: root and nodes are where the turn takes their places, as a
    picture of the same pins put there by hand shows."""
    after, ms = baked(stage.effects('followed'), 50), 400
    keys = {name: rows for name, rows in after[KEY]['keys'].items() if not name.startswith('pin:head')}
    turned = {KEY: dict(after[KEY], keys={**keys, 'pin:head.rotation': [[0, -50, 'linear']]})}
    plain = document(texture=store.get_document(after[KEY]['doc'])['textures'][0]['sha256'], **dict(CLIPS['followed'], follow=None))
    by_hand = {'pin:head.rotation': [[0, -50, 'linear']], 'root.x': TURNS['root.x']}
    frame = ms * FPS // 1000
    for k, rest in enumerate(HAIR):
        own = rest if k == 0 else [after[KEY]['keys'][f'pin:h{k}.{axis}'][frame][1] for axis in 'xy']
        for axis, value in zip('xy', carried(own, HEAD, *HEAD, -50, 1)):
            by_hand[f'pin:h{k}.{axis}'] = [[0, value, 'linear']]
        by_hand[f'pin:h{k}.rotation'] = [[0, -50, 'linear']]
    expected = {KEY: {'id': 'p', 'doc': store.put_document(plain), 'fps': float(FPS), 'keys': by_hand, 'baked': ['hair']}}
    assert apart(drawn(turned, ms), drawn(expected, ms)) <= 1
    assert apart(drawn(turned, ms), drawn(after, ms)) > 60


def test_the_page_bakes_and_restores(page, stage, monkeypatch):  # noqa: F811
    """As the card does it, with the engine drawing the page's own preview meanwhile."""
    from twobyteasr.studio.puppet_commands import set_puppet_command
    effects = stage.effects('followed')
    track = page.project.video_tracks[1]
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id, effects[KEY], '做成木偶'))
    page.undo_stack.clear()
    track = page.project.video_tracks[1]
    select(page, track, track.clips[0])
    session, said = puppet_session.of(page), []
    monkeypatch.setattr(page, '_show_studio_hint', said.append)
    before, moments = copy.deepcopy(track.clips[0].effects), (80, 400, 920)
    pictures = [drawn(before, ms) for ms in moments]

    def now():
        settle()
        return page.project.video_tracks[1].clips[0].effects
    puppet_bake.bake(session, SWAY)
    assert _wait_for(lambda: settle() or not page._puppet_baking, 60)
    after = now()
    assert after[KEY]['baked'] == ['hair'] and page.undo_stack.undoText() == '烘焙「头发」'
    assert max(apart(drawn(after, ms), was) for ms, was in zip(moments, pictures)) <= 1
    puppet_bake.restore(session, SWAY)
    assert now() == before and page.undo_stack.count() == 2 and said == []
    assert all(np.array_equal(drawn(now(), ms), was) for ms, was in zip(moments, pictures))


def test_the_curve_is_the_engines(stage, monkeypatch):
    """The offsets ``sway`` tells, against the engine's positions and the pose, worked out here by hand for hair
    that hangs almost straight down."""
    effects, told = stage.effects('wind'), []
    # Asked from no page: else it would count as coming from the closed one of the test before.
    monkeypatch.setattr('twobyteasr.diagnostics.editor_diagnostics._PAGES', weakref.WeakSet())
    puppet_bake.sway(effects, SWAY, 0, 50, told.append)
    assert told == [] and _wait_for(lambda: settle() or told, 60)
    asked = {}
    worker = threading.Thread(target=lambda: asked.update(picture.simulate(effects, 50)))
    worker.start()
    worker.join(60)
    down = np.subtract(HAIR[3], HAIR[0]) / np.hypot(*np.subtract(HAIR[3], HAIR[0]))
    across = np.array([down[1], -down[0]])
    for n in range(51):
        assert 'h3' not in pose_at(store.get_document(effects[KEY]['doc']), effects[KEY], n * 40.)['pins']      # at rest
        assert told[0][n] == pytest.approx(float((np.array(asked['h3'][2 * n:2 * n + 2]) - HAIR[3]) @ across), abs=1e-9)
    assert max(map(abs, told[0])) > 5


@pytest.mark.parametrize('minutes', [1, 10])
def test_a_long_clip_at_30_frames_while_the_preview_goes_on(stage, minutes, capsys):
    """The frames the preview asks for meanwhile are drawn between two pieces of the simulation."""
    effects, frames = stage.effects('followed'), minutes * 1800
    effects[KEY]['fps'] = 30.
    drawn(effects, 0)
    waits, shown, outcome = [], 0, []
    began = time.perf_counter()
    worker = threading.Thread(target=lambda: outcome.append(baked(effects, frames)))
    worker.start()
    while worker.is_alive():
        source, asked = np.zeros((240, 240, 4), np.uint8), time.perf_counter()
        shown += picture.puppet_picture(source, effects, 5000 + len(waits) * 100 / 3) is not source
        waits.append(time.perf_counter() - asked)
    whole = time.perf_counter() - began
    note(capsys, f'{minutes} min at 30 fps baked', dict(
        seconds=round(whole, 2), keys=sum(map(len, outcome[0][KEY]['keys'].values())), preview_frames=len(waits),
        shown=shown, longest_wait=round(max(waits), 3), median_wait=round(sorted(waits)[len(waits) // 2], 3)))
    assert len(outcome[0][KEY]['keys']['pin:h3.x']) == frames + 1 and whole < 30
    assert shown >= minutes and picture.lane_state('preview') == 'ready'


def many_chains(effects, count, nodes=4):
    """That clip, its head turning as before, with ``count`` chains of ``nodes`` nodes side by side that follow the
    head and sway in the wind, at 30 fps."""
    doc = copy.deepcopy(store.get_document(effects[KEY]['doc']))
    strands = [[(300. - 200. * across / max(1, count - 1), 140. + 170. * down / (nodes - 1)) for down in range(nodes)]
               for across in range(count)]
    doc['pins'] = doc['pins'][:1] + [{'id': f's{n}_{k}', 'mesh': 'm0', 'position': list(at), 'kind': 'position'}
                                     for n, strand in enumerate(strands) for k, at in enumerate(strand)]
    doc['chains'] = [{'id': f's{n}', 'name': '', 'kind': 'pins', 'nodes': [f's{n}_{k}' for k in range(nodes)],
                      'preset': 'gale', 'seed': n, 'follow': 'head'} for n in range(count)]
    return {KEY: dict(effects[KEY], doc=store.put_document(doc), fps=30.)}


def test_the_preview_plays_on_while_five_minutes_of_six_chains_are_simulated(stage, capsys):
    """No frame falls back to the source picture: each piece is over long before a frame's half second is."""
    effects, outcome = many_chains(stage.effects('wind'), 6), {}
    drawn(effects, 0)
    worker = threading.Thread(target=lambda: outcome.update(picture.simulate(effects, 5 * 1800)))
    waits, fallen, began = [], [], time.perf_counter()
    worker.start()
    while worker.is_alive():                                # as a player: the frame due now, then the next one due
        source, asked = np.zeros((240, 240, 4), np.uint8), time.perf_counter()
        frame = int((asked - began) * 30)
        if picture.puppet_picture(source, effects, frame * 100 / 3) is source:
            fallen.append(frame)
        waits.append(time.perf_counter() - asked)
        time.sleep(1 / 30 - (time.perf_counter() - began) % (1 / 30))
    note(capsys, '5 min of 6 chains simulated while the preview plays at 30 fps', dict(
        seconds=round(time.perf_counter() - began, 2), preview_frames=len(waits), fallen=fallen,
        longest_wait=round(max(waits), 3), median_wait=round(sorted(waits)[len(waits) // 2], 3)))
    assert len(outcome) == 18 and len(outcome['s5_3']) == 2 * 9001
    assert fallen == [] and len(waits) > 10
