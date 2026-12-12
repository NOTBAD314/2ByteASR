"""Paint layers as the engine draws them: ``twobyte_gpu.render_paint`` and the live stroke (crate ``tb-paint``).

Needs the built extension module (``scripts/build_native_engine.py``); skipped with the reason when it is
not built, failed when it is one from before paint layers. No graphics adapter needed. How the pixels come
about (perfect-freehand's outlines, libmypaint's reference pictures, the tile cache) is tested in Rust.
"""
from __future__ import annotations

import gc
import json
import math
import random
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.playback import gpu_engine

BRUSHES = Path(__file__).resolve().parents[1] / 'assets' / 'brushes'
REBUILD = 'rebuild it: python -X utf8 scripts/build_native_engine.py'
W, H = 640, 360


def usable(loaded):
    """The bundled brushes this module can paint with: one built before 2026-12-11 (M4) has none that smudge."""
    entries = json.loads((BRUSHES / 'index.json').read_text(encoding='utf-8'))['brushes']
    return sorted(entry['id'] for entry in entries if entry['tool'] == 'brush' and
                  (not entry.get('smudge') or 'smudge' in getattr(loaded, 'PAINT_FEATURES', ())))


@pytest.fixture(scope='module')
def native():
    gpu_engine.shutdown()
    loaded = gpu_engine.module()
    status = gpu_engine.status()
    gpu_engine.shutdown()
    if loaded is None:
        pytest.skip(f"the engine module is not built: {status['error']}")
    missing = [name for name in ('render_paint', 'begin_stroke', 'PAINT_VERSION') if not hasattr(loaded, name)]
    if missing:
        pytest.fail(f"{getattr(loaded, '__file__', 'twobyte_gpu')} has no {', '.join(missing)}: "
                    f'it was built before paint layers; {REBUILD}')
    for name in usable(loaded):
        loaded.register_brush(name, (BRUSHES / f'{name}.myb').read_text(encoding='utf-8'))
    return loaded


def style(tool='ink', **over):
    value = {'v': 1, 'tool': 'ink', 'color': '#b03060', 'size': 16, 'seed': 3}
    if tool != 'ink':
        value.update(tool='brush', brush=tool)
    return {**value, **over}


def samples(count=80, seed=1, dt=8):
    rng = random.Random(seed)
    phase, high = rng.uniform(0, 6), rng.uniform(60, 130)
    return [[int((40 + 540 * index / count) * 64), int((180 + high * math.sin(phase + index / 11)) * 64),
             int(1024 * (.15 + .8 * abs(math.sin(index / 25)))), 10, -10, 0, dt if index else 0] for index in range(count)]


def register(native, name, tool='ink', **over):
    rows = over.pop('samples', None) or samples()
    return json.loads(native.register_stroke(name, json.dumps({**style(tool, **over), 'samples': rows})))


def frame(strokes, size=(W, H)):
    return json.dumps({'v': 1, 'size': list(size), 'strokes': strokes})


def pixels(native, strokes, width=W, height=H, layout='rgba_premul'):
    picture = native.render_paint(frame(strokes), width, height, layout)
    return np.frombuffer(picture, np.uint8).reshape(height, width, 4)


@pytest.fixture(scope='module')
def everything(native):
    """One stroke of every bundled brush and of the pen, each of its own shape."""
    names = []
    for index, tool in enumerate(['ink', *usable(native)]):
        name = f'all-{tool}'
        register(native, name, tool, samples=samples(seed=index), seed=index, size=12 + index, opacity=.5 + index / 40,
                 buildup=index % 4 == 3, blend='erase' if tool == 'eraser' else 'normal')
        names.append(name)
    return names


def test_the_same_json_gives_the_same_bytes_with_and_without_what_was_kept(native, everything):
    """M3-2."""
    first = bytes(native.render_paint(frame(everything), W, H))
    assert any(first) and bytes(native.render_paint(frame(everything), W, H)) == first
    native.set_paint_budget(0)
    try:
        assert bytes(native.render_paint(frame(everything), W, H)) == first
        assert native.paint_stats()['tiles'] == 0
    finally:
        native.set_paint_budget(192 << 20)
    assert bytes(native.render_paint(frame(everything), W, H)) == first
    assert native.paint_stats()['tiles'] > 0


def test_threads_get_the_same_bytes_at_the_same_time(native, everything):
    counts = (3, 9, len(everything))
    expected = [bytes(native.render_paint(frame(everything[:count]), W, H)) for count in counts]
    native.set_paint_budget(8 << 20)                    # small, so the threads throw out each other's tiles
    found, wrong = [], []

    def work(index):
        for turn in range(6):
            which = (index + turn) % 3
            same = bytes(native.render_paint(frame(everything[:counts[which]]), W, H)) == expected[which]
            (found if same else wrong).append(which)
    threads = [threading.Thread(target=work, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    native.set_paint_budget(192 << 20)
    assert len(found) == 24 and not wrong


@pytest.mark.parametrize('tool', ['ink', 'liner', 'chalk', 'pencil', 'watercolor', 'spray', 'airbrush'])
def test_the_start_of_a_stroke_is_drawn_as_it_was_at_that_time(native, tool):
    """M3-2: up to a moment, the whole stroke is what had been drawn then."""
    rows = samples(90, seed=5)
    register(native, f'whole-{tool}', tool, samples=rows, seed=11)
    for count in (10, 31, 60, 89):
        register(native, f'first-{tool}-{count}', tool, samples=rows[:count], seed=11)
        cut = pixels(native, [{'key': f'whole-{tool}', 'until': (count - 1) * 8}])
        assert cut.any() and np.array_equal(cut, pixels(native, [f'first-{tool}-{count}'])), count
    assert np.array_equal(pixels(native, [{'key': f'whole-{tool}', 'until': 1e6}]), pixels(native, [f'whole-{tool}']))
    assert not pixels(native, [{'key': f'whole-{tool}', 'until': -1}]).any()


def test_writing_runs_at_the_recorded_speed(native):
    """M3-5: a pen that stood still for a while stands still in the writing too."""
    rows = [[(60 + min(index, 20) * 10 + max(0, index - 50) * 10) * 64, 11520, 512, 0, 0, 0, 10 if index else 0] for index in range(71)]
    register(native, 'pause', samples=rows, ink={'streamline': 0, 'thinning': 0})

    def reach(ms):
        return int(np.flatnonzero(pixels(native, [{'key': 'pause', 'until': ms}])[180, :, 3])[-1])
    for ms, x in ((50, 110), (100, 160), (200, 260), (350, 260), (500, 260), (600, 360), (700, 460)):
        assert abs(reach(ms) - (x + 8)) <= 1, ms                     # the pen's radius is 8
    assert 4 <= reach(155) - reach(150) <= 6                         # between two samples too


def test_ink_width_follows_pressure_and_the_ends_come_to_a_point(native):
    """M3-3."""
    def widths(name, pressure, **ink):
        rows = [[(40 + index * 8) * 64, 11520, round(pressure(index / 69) * 1024), 0, 0, 0, 8 if index else 0] for index in range(70)]
        register(native, name, samples=rows, size=24, color='#000000', ink={'streamline': 0, 'thinning': 1, **ink})
        return pixels(native, [name])[:, 40:593, 3].sum(0) / 255
    ramp = widths('ramp', lambda t: .2 + .7 * t)
    expected = 2 * 24 * (.2 + .7 * np.arange(553) / 552)             # with thinning 1 the width is 2 * size * pressure
    assert np.abs(ramp - expected)[30:-30].max() < 1.
    tapered = widths('tapered', lambda t: .5, taper_in=120, taper_out=200)
    assert tapered[0] < 1.5 and tapered[-1] < 1.5
    assert (np.diff(tapered[2:110]) > -.35).all() and (np.diff(tapered[360:]) < .35).all()
    assert abs(tapered[220] - 24) < .5


def test_random_strokes_drawn_live_have_the_bytes_of_the_stored_ones(native, everything):
    rng = random.Random(7)
    for turn in range(60):
        tool = rng.choice(['ink', 'ink', 'ink', 'chalk', 'calligraphy', 'pencil', 'dry-brush', 'glow'])
        look = style(tool, size=rng.choice([1, 3, 9, 30, 120]), opacity=rng.choice([1, .4]), seed=turn, buildup=rng.random() < .3,
                     blend=rng.choice(['normal', 'normal', 'erase', 'lock_alpha']))
        if tool == 'ink':
            look['ink'] = {'taper_in': rng.choice([0, 40]), 'taper_out': rng.choice([0, 70]), 'streamline': rng.random(),
                           'thinning': rng.uniform(-1, 1)}
        record = rng.choice([{}, {'filter': 'one_euro'}, {'filter': 'string', 'length': 15}, {'pressure': 'simulate', 'catch_up': False}])
        below = everything[:rng.randrange(4)]
        live = native.begin_stroke(json.dumps(look), json.dumps(record), frame(below), 'bgra_straight')
        x, y, clock = rng.uniform(-50, W + 50), rng.uniform(-50, H + 50), rng.uniform(0, 1e6)
        for _ in range(rng.choice([1, 2, 25])):
            events = []
            for _ in range(rng.randrange(1, 6)):
                x, y, clock = x + rng.gauss(0, 25), y + rng.gauss(0, 25), clock + rng.choice([.3, 4, 8, 60])
                events.append((x, y, rng.random(), rng.uniform(-60, 60), 0, 0, clock))
            live.add(events)
        _box, drawn = live.finish()
        native.register_stroke(f'live-{turn}', json.dumps({**look, 'samples': json.loads(drawn)}))
        stored = native.render_paint(frame([*below, f'live-{turn}']), W, H)
        assert bytes(stored) == bytes(live), (turn, look, record)


def test_the_live_picture_is_read_in_place(native):
    live = native.begin_stroke(json.dumps(style()), '{}', frame([]))
    view = np.frombuffer(live, np.uint8).reshape(H, W, 4)
    assert (live.width, live.height, live.stride, live.layout, len(live)) == (W, H, W * 4, 'bgra_premul', W * H * 4)
    assert not view.any() and not view.flags.writeable
    x, y, width, height = live.add([(100 + index * 5, 100, .5, 0, 0, 0, index * 8) for index in range(10)])
    assert 0 <= x <= 100 and x + width >= 145 and view[y:y + height, x:x + width].any()
    outside = view.copy()
    outside[y:y + height, x:x + width] = 0
    assert not outside.any()
    assert live.add([]) is None
    live.finish()
    with pytest.raises(ValueError, match='finished'):
        live.add([(0, 0, 0, 0, 0, 0, 0)])
    del live
    gc.collect()
    assert view.any()


def test_recording_smooths_the_line_and_ends_where_the_pen_was(native):
    rng = random.Random(3)
    events = [(50 + index * 5 + rng.gauss(0, 3), 100 + rng.gauss(0, 3), .5, 0, 0, 0, index * 8) for index in range(100)]

    def recorded(record):
        live = native.begin_stroke(json.dumps(style()), json.dumps(record), frame([]))
        live.add(events)
        rows = np.array(json.loads(live.finish()[1]))
        assert rows[0, 6] == 0 and (rows[1:, 6] >= 1).all()
        return rows

    def rough(rows):
        return np.abs(np.diff(rows[5:-5, 1] / 64, 2)).mean()
    plain = recorded({})
    assert np.allclose(plain[:, 0] / 64, [event[0] for event in events], atol=1 / 64)
    for record in ({'filter': 'one_euro', 'min_cutoff': 1, 'beta': .002}, {'filter': 'string', 'length': 20}):
        rows = recorded(record)
        assert rough(rows) < rough(plain) / 3, record
        assert abs(rows[-1, 0] / 64 - events[-1][0]) < .02 and abs(rows[-1, 1] / 64 - events[-1][1]) < .02
        assert abs(recorded({**record, 'catch_up': False})[-1, 0] / 64 - events[-1][0]) > 1
    # A mouse has no pressure: it is made up from the speed, less when fast.
    fast = native.begin_stroke(json.dumps(style()), '{"pressure": "simulate"}', frame([]))
    fast.add([(index * 4 if index < 50 else 200 + (index - 50) * 16, 100, 1, 0, 0, 0, index * 8) for index in range(80)])
    pressure = [row[2] for row in json.loads(fast.finish()[1])]
    assert max(pressure[60:]) < min(pressure[20:50])


def test_a_smaller_preview_looks_like_the_export(native, everything):
    """The layer is painted at its own size and then scaled, so the preview is the export seen smaller."""
    full = pixels(native, everything).astype(float)
    half = pixels(native, everything, W // 2, H // 2).astype(float)
    mean = (full[::2, ::2] + full[1::2, ::2] + full[::2, 1::2] + full[1::2, 1::2]) / 4
    assert np.abs(half - mean).max() <= 1.01
    assert pixels(native, everything, 1000, 700).shape == (700, 1000, 4)


def test_layouts_agree(native, everything):
    premul, bgra = pixels(native, everything), pixels(native, everything, layout='bgra_premul')
    assert np.array_equal(premul[..., [2, 1, 0, 3]], bgra)
    straight = pixels(native, everything, layout='bgra_straight').astype(int)
    alpha = straight[..., 3:]
    assert np.array_equal(alpha[..., 0], premul[..., 3]) and alpha.any()
    again = (straight[..., :3] * alpha + 127) // 255
    assert np.abs(again - bgra[..., :3]).max() <= 1


def test_bad_input_is_a_value_error_with_the_field(native):
    register(native, 'fine')
    for text, reason in ((frame(['gone']), 'strokes'), ('{', 'JSON'), (frame([{'key': 'fine', 'untill': 1}]), 'untill'),
                         (json.dumps({'v': 9, 'size': [1, 1], 'strokes': []}), 'version')):
        with pytest.raises(ValueError, match=reason):
            native.render_paint(text, 10, 10)
    for width, height in ((0, 10), (-5, 10), (99999, 10)):
        with pytest.raises(ValueError):
            native.render_paint(frame([]), width, height)
    with pytest.raises(ValueError, match='layout'):
        native.render_paint(frame([]), 10, 10, 'png')
    with pytest.raises(ValueError, match='finite'):
        native.begin_stroke(json.dumps(style()), '{}', frame([])).add([(math.nan, 0, 0, 0, 0, 0, 0)])
    with pytest.raises((ValueError, TypeError)):
        native.begin_stroke(json.dumps(style()), '{}', frame([])).add([(1, 2, 3)])
    with pytest.raises(ValueError):
        native.register_brush('broken', '{')
    if 'smudge' not in getattr(native, 'PAINT_FEATURES', ()):
        with pytest.raises(ValueError, match='smudge'):
            native.register_brush('smudge', json.dumps({'version': 3, 'settings': {'smudge': {'base_value': .5, 'inputs': {}}}}))


def test_forgotten_strokes_are_refused_until_they_are_back(native):
    register(native, 'short-lived')
    before = bytes(native.render_paint(frame(['short-lived']), W, H))
    assert native.forget_strokes(['short-lived', 'never there']) == 1 and not native.stroke_registered('short-lived')
    with pytest.raises(ValueError, match='not registered'):
        native.render_paint(frame(['short-lived']), W, H)
    register(native, 'short-lived')
    assert bytes(native.render_paint(frame(['short-lived']), W, H)) == before


def test_drawing_stays_quick_while_an_export_paints(native, everything):
    """Pen moves do not wait for another thread's frame: locks are held for lookups only."""
    stop = threading.Event()
    native.set_paint_budget(0)                         # the export paints everything anew each time

    def export():
        while not stop.is_set():
            native.render_paint(frame(everything, (1920, 1080)), 1920, 1080)
    thread = threading.Thread(target=export)
    thread.start()
    try:
        live = native.begin_stroke(json.dumps(style('liner')), '{"filter": "one_euro"}', frame([], (1920, 1080)))
        spent = []
        for index in range(0, 390, 3):
            events = [(100 + part * 4, 500 + 200 * math.sin(part / 30), .6, 0, 0, 0, part * 5.) for part in range(index, index + 3)]
            started = time.perf_counter()
            live.add(events)
            spent.append(time.perf_counter() - started)
            time.sleep(.001)
    finally:
        stop.set()
        thread.join(60)
        native.set_paint_budget(192 << 20)
    assert sorted(spent)[len(spent) // 2] < .005, sorted(spent)[-5:]
