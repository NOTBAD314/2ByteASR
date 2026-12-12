"""Brushes that smudge (motion workbench M4-5): the same bytes whatever was kept, in every thread and process."""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.playback import gpu_engine, paint_store as store
from twobyteasr.timeline import content_paint as cp

ROOT = Path(__file__).resolve().parents[1]
W, H = 480, 270


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'library_root', lambda: tmp_path / 'library')
    store.forget()
    yield tmp_path / 'library'
    store.forget()


@pytest.fixture
def kernel():
    if not store.can('smudge'):
        pytest.skip('the engine module is not built, or is one from before smudge brushes: python -X utf8 scripts/build_native_engine.py')
    loaded = gpu_engine.module()
    loaded.forget_strokes()
    yield loaded
    loaded.set_paint_budget(192 << 20)


def line(number, x):
    samples = [[x * 64, (8 + row * 13) * 64, 800, 0, 0, 0, 8] for row in range(20)]
    return cp.clean_stroke(dict(id=f'g{number}', color=('#c03040', '#3060c0', '#e0c030')[number % 3], size=22., samples=samples))


def wave(number, entry, count=70, **over):
    samples = [[int((20 + 440 * index / count) * 64), int((135 + (40 + number * 7) * math.sin(index / 9 + number)) * 64),
                int(300 + 700 * math.sin(math.pi * index / count)), 0, 0, 0, 8 if index else 0] for index in range(count)]
    start = dict(tool='brush', preset=entry['preset'], color='#208060', size=entry['size'], seed=number)
    return cp.clean_stroke(dict(start, id=f's{number}', samples=samples, **over))


def brushes():
    return [entry for entry in store.bundled_brushes() if entry['smudge']]


def layer_of(*strokes, ground=True):
    lines = [line(number, 40 + number * 50) for number in range(9)] if ground else []
    return store.set_strokes(cp.new_layer(W, H), 'd1', [*lines, *strokes])


def picture(kernel, layer, ms=1e6):
    return bytes(kernel.render_paint(store.describe(layer, ms), W, H, 'bgra_straight'))


def pile():
    """Every smudging brush, twice, in and between ordinary strokes; one faint, one building up."""
    every = brushes()
    strokes = [wave(number, entry, opacity=.6 if number == 2 else 1., buildup=number == 3) for number, entry in enumerate(every)]
    return layer_of(*strokes, line(90, 222), *(wave(10 + number, entry) for number, entry in enumerate(every)))


def test_there_are_a_few_with_names_and_they_are_known_to_smudge(kernel):
    every = brushes()
    assert 3 <= len(every) <= 4 and all(entry['tool'] == 'brush' and store.smudges(entry['preset']) for entry in every)
    assert not any(store.smudges(entry['preset']) for entry in store.bundled_brushes() if entry['preset'] and not entry['smudge'])


def test_an_old_kernel_is_not_offered_them(monkeypatch):
    class Old:
        render_paint = brush_registered = stroke_registered = staticmethod(lambda *_: False)
    every = [entry for entry in store._every_bundled_brush() if entry['smudge']]
    monkeypatch.setattr(gpu_engine, 'module', lambda: Old)
    assert every and not brushes() and len(store.bundled_brushes()) == 16
    with pytest.raises(RuntimeError, match='会涂抹的笔刷'):
        store.stroke_key(wave(1, every[0]))


def test_it_takes_up_what_its_own_layer_has_and_nothing_else(kernel):
    finger = next(entry for entry in brushes() if entry['id'] == 'finger')
    assert not any(picture(kernel, layer_of(wave(1, finger), ground=False)))       # an empty layer: nothing to take up
    before, after = (np.frombuffer(picture(kernel, value), np.uint8).reshape(H, W, 4).astype(int)
                     for value in (layer_of(), layer_of(wave(1, finger))))
    assert ((before[..., 3] == 0) & (after[..., 3] > 40)).sum() > 500               # colour between the lines
    assert (np.abs(before - after).sum(-1) > 60).sum() > 3000


def test_the_same_bytes_with_and_without_what_was_kept(kernel):
    layer = pile()
    first = picture(kernel, layer)
    assert picture(kernel, layer) == first
    kernel.set_paint_budget(0)
    assert picture(kernel, layer) == first and kernel.paint_stats()['tiles'] == 0
    kernel.set_paint_budget(4 << 20)
    assert picture(kernel, layer) == first


def test_four_threads_get_the_same_bytes(kernel):
    layers = [pile(), layer_of(wave(1, brushes()[0], duration='write_on', t0=0.))]
    moments = [(0, 1e6), (1, 150.), (1, 400.)]
    expected = {row: picture(kernel, layers[row[0]], row[1]) for row in moments}
    kernel.set_paint_budget(8 << 20)
    wrong, done = [], []

    def work(index):
        for turn in range(5):
            row = moments[(index + turn) % 3]
            (done if picture(kernel, layers[row[0]], row[1]) == expected[row] else wrong).append(row)
    threads = [threading.Thread(target=work, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(done) == 20 and not wrong


def test_another_process_gets_the_same_bytes(kernel, library, tmp_path):
    layer = pile()
    (tmp_path / 'layer.json').write_text(json.dumps(layer), encoding='utf-8')
    code = ('import hashlib, json, sys\n'
            'from pathlib import Path\n'
            'from twobyteasr.playback import gpu_engine, paint_store as store\n'
            'store.library_root = lambda: Path(sys.argv[1]) / "library"\n'
            'layer = json.loads((Path(sys.argv[1]) / "layer.json").read_text(encoding="utf-8"))\n'
            f'data = gpu_engine.module().render_paint(store.describe(layer, 1e6), {W}, {H}, "bgra_straight")\n'
            'print(hashlib.sha256(bytes(data)).hexdigest())\n')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(tmp_path)], cwd=ROOT, capture_output=True, text=True,
                          env=dict(os.environ), encoding='utf-8', timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split()[-1] == hashlib.sha256(picture(kernel, layer)).hexdigest()


def test_written_on_it_is_the_stroke_as_it_was_then(kernel):
    for number, entry in enumerate(brushes()):
        whole = wave(number, entry, duration='write_on', t0=0.)
        moving = layer_of(whole, line(91, 240))
        for count in (2, 9, 33, 34, 60, 70, 12):
            short = cp.clean_stroke(dict(whole, duration='constant', samples=whole['samples'][:count]))
            shown = picture(kernel, moving, (count - 1) * 8.)
            assert shown == picture(kernel, layer_of(short, line(91, 240))), (entry['id'], count)


@pytest.mark.parametrize('opacity, buildup', [(1., False), (.5, False), (.5, True)])
def test_under_the_pen_it_is_the_stored_stroke(kernel, opacity, buildup):
    for entry in brushes():
        base = layer_of(wave(3, brushes()[0]))
        start = dict(tool='brush', preset=entry['preset'], size=entry['size'], color='#8040c0', seed=8, opacity=opacity, buildup=buildup)
        live = store.begin_stroke(base, 0, start, layout='bgra_straight')
        points = [(30 + index * 6., 130 + 60 * math.sin(index / 8), .3 + index / 120, 0., 0., 0., index * 7.) for index in range(70)]
        for at in range(0, 70, 3):
            live.add(points[at:at + 3])
        _box, stroke = live.finish()
        stored = store.add_stroke(base, 'd1', stroke)
        kernel.forget_strokes()
        assert picture(kernel, stored) == bytes(live.picture), entry['id']


def test_a_myb_file_that_smudges_can_be_imported(kernel, library):
    text = json.dumps({'version': 3, 'settings': {
        'smudge': {'base_value': .8, 'inputs': {'pressure': [[0, 0], [1, -.5]]}}, 'smudge_length': {'base_value': .4, 'inputs': {}},
        'smudge_radius_log': {'base_value': .5, 'inputs': {}}, 'radius_logarithmic': {'base_value': 2.5, 'inputs': {}}}})
    sha = store.import_brush(text)
    assert store.smudges(sha) and (library / f'{sha}.myb').is_file()
    stroke = wave(1, dict(preset=sha, size=40.))
    assert picture(kernel, layer_of(stroke)) != picture(kernel, layer_of())
