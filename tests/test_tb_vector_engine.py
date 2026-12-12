"""Shape layers as the engine draws them: ``twobyte_gpu.render_shapes`` (crate ``tb-vector``).

The drawing tests need the built extension module (``scripts/build_native_engine.py``) and are
skipped with the reason when it is not built. A module that loads but has no ``render_shapes`` is
a build from before shape layers: that fails, it has to be rebuilt. No graphics adapter needed.
"""

from __future__ import annotations

import gc
import json
import re
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.playback import gpu_engine

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / 'native' / 'twobyte_engine'
REBUILD = 'rebuild it: python -X utf8 scripts/build_native_engine.py'


@pytest.fixture(scope='module')
def native():
    gpu_engine.shutdown()
    loaded = gpu_engine.module()
    status = gpu_engine.status()
    gpu_engine.shutdown()
    if loaded is None:
        pytest.skip(f"the engine module is not built: {status['error']}")
    missing = [name for name in ('render_shapes', 'ShapeFrame', 'SHAPES_VERSION') if not hasattr(loaded, name)]
    if missing:
        pytest.fail(f"{getattr(loaded, '__file__', 'twobyte_gpu')} has no {', '.join(missing)}: "
                    f'it was built before shape layers; {REBUILD}')
    return loaded


def frame(items, size=(100, 100)):
    return json.dumps({'v': 1, 'size': list(size), 'items': items})


def red_rect(opacity):
    return {'paths': [{'type': 'rect', 'cx': 50, 'cy': 50, 'w': 60, 'h': 40}], 'fill': {'color': [1, 0, 0, opacity]}}


def busy_items(count, size=(640, 360)):
    """Every kind of source, fills, dashed strokes and trims, spread over the layer."""
    items = []
    columns = 8
    for index in range(count):
        x = size[0] * ((index % columns) + 0.5) / columns
        y = size[1] * ((index // columns) % 5 + 0.5) / 5
        kind = index % 4
        if kind == 0:
            source = {'type': 'rect', 'cx': x, 'cy': y, 'w': 50, 'h': 34, 'r': 6}
        elif kind == 1:
            source = {'type': 'ellipse', 'cx': x, 'cy': y, 'rx': 26, 'ry': 17}
        elif kind == 2:
            source = {'type': 'star', 'cx': x, 'cy': y, 'points': 7, 'outer': 28, 'inner': 12,
                      'outer_round': 0.2, 'inner_round': 0.4, 'rotation': index * 7}
        else:
            source = {'type': 'path', 'closed': True, 'pts': [
                [x - 20, y - 10, x - 26, y, x - 14, y - 20], [x + 20, y - 12, x + 10, y - 22, x + 26, y],
                [x + 4, y + 18, x + 16, y + 20, x - 8, y + 16]]}
        items.append({
            'paths': [source],
            'fill': {'color': [(index % 7) / 7, 0.4, 0.8, 0.75], 'rule': 'evenodd' if index % 2 else 'nonzero'},
            'stroke': {'color': [1, 1, (index % 3) / 3, 0.9], 'width': 3 + index % 4, 'cap': 'round',
                       'join': ('miter', 'round', 'bevel')[index % 3], 'miter': 4, 'dash': [9, 4, 2],
                       'dash_offset': index},
            'trim': {'start': 0.05, 'end': 0.9, 'offset': index / 10, 'mode': 'simultaneous'} if index % 3 == 0 else None,
        })
    return items


# ---- what the module offers ------------------------------------------------------------------

def test_the_module_says_which_shape_frames_it_reads(native):
    assert native.SHAPES_VERSION == 1
    with pytest.raises(TypeError):
        native.ShapeFrame()


def test_a_frame_is_a_read_only_buffer_of_its_pixels_without_a_copy(native):
    shapes = native.render_shapes(frame([red_rect(0.5)]), 64, 48)
    assert (shapes.width, shapes.height, shapes.stride, shapes.layout) == (64, 48, 256, 'bgra_straight')
    assert len(shapes) == 64 * 48 * 4
    view = memoryview(shapes)
    assert view.readonly and view.format == 'B' and view.ndim == 1
    assert view.shape == (len(shapes),) and view.nbytes == len(shapes)
    with pytest.raises(TypeError):
        view[0] = 1
    assert np.frombuffer(shapes, np.uint8).ctypes.data == shapes.address()
    assert np.frombuffer(view, np.uint8).ctypes.data == shapes.address()
    assert bytes(shapes) == view.tobytes()
    view.release()
    assert 'ShapeFrame 64x48 bgra_straight' in repr(shapes)


def test_a_qimage_wraps_the_frame_in_place_and_keeps_it_alive(native):
    from PySide6.QtGui import QImage

    shapes = native.render_shapes(frame([red_rect(0.5)]), 100, 100)
    address = shapes.address()
    image = QImage(shapes, shapes.width, shapes.height, shapes.stride, QImage.Format.Format_ARGB32)
    assert np.frombuffer(image.constBits(), np.uint8).ctypes.data == address
    centre = image.pixelColor(50, 50)
    assert (centre.red(), centre.green(), centre.blue(), centre.alpha()) == (255, 0, 0, 128)
    assert image.pixelColor(5, 5).alpha() == 0
    del shapes
    gc.collect()
    assert np.frombuffer(image.constBits(), np.uint8).ctypes.data == address
    assert image.pixelColor(50, 50).alpha() == 128


def test_half_transparent_red_in_both_layouts(native):
    text = frame([red_rect(0.5)])
    straight = np.frombuffer(native.render_shapes(text, 100, 100), np.uint8).reshape(100, 100, 4)
    premultiplied = np.frombuffer(native.render_shapes(text, 100, 100, 'rgba_premul'), np.uint8).reshape(100, 100, 4)
    assert straight[50, 50].tolist() == [0, 0, 255, 128]          # B, G, R, A, straight
    assert premultiplied[50, 50].tolist() == [128, 0, 0, 128]     # R, G, B, A, premultiplied
    assert straight[5, 5].tolist() == premultiplied[5, 5].tolist() == [0, 0, 0, 0]
    assert native.render_shapes(text, 100, 100, layout='rgba_premul').layout == 'rgba_premul'


def test_the_same_frame_gives_the_same_bytes_in_turn_and_from_several_threads(native):
    text = frame(busy_items(40), size=(640, 360))
    expected = bytes(native.render_shapes(text, 960, 540))
    assert np.count_nonzero(np.frombuffer(expected, np.uint8)[3::4]) > 50_000
    assert bytes(native.render_shapes(text, 960, 540)) == expected
    results = [None] * 4

    def draw(slot):
        results[slot] = bytes(native.render_shapes(text, 960, 540))

    workers = [threading.Thread(target=draw, args=(slot,)) for slot in range(len(results))]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=60)
    assert all(result == expected for result in results)


def test_the_interpreter_lock_is_released_while_drawing(native):
    # About 0.15 s on the development machine (12-10); long enough to see the other thread run.
    text = frame(busy_items(640, size=(1920, 1080)), size=(1920, 1080))
    ticks = []
    stop = threading.Event()

    def ticker():
        last = 0.0
        while not stop.is_set():
            now = time.perf_counter()
            if now - last >= 0.001:
                ticks.append(now)
                last = now

    thread = threading.Thread(target=ticker, daemon=True)
    thread.start()
    try:
        time.sleep(0.02)
        started = time.perf_counter()
        native.render_shapes(text, 3840, 2160)
        finished = time.perf_counter()
    finally:
        stop.set()
        thread.join(timeout=5)
    elapsed = finished - started
    assert elapsed > 0.04, f'the frame drew in {elapsed * 1000:.1f} ms, too fast to tell; make it heavier'
    # Python ran in the other thread while the frame was drawing (margins for handing the lock over).
    inside = [tick for tick in ticks if started + 0.01 < tick < finished - 0.01]
    assert len(inside) >= max(5, int((elapsed - 0.02) * 1000 * 0.3)), (len(inside), elapsed)


# ---- refusals --------------------------------------------------------------------------------

@pytest.mark.parametrize('text, where', [
    ('not json', 'JSON'),
    (json.dumps({'v': 2, 'size': [10, 10], 'items': []}), 'version 2'),
    (frame([{'paths': [{'type': 'rect', 'cx': 1, 'cy': 1, 'w': 4}]}]), 'items[0].paths[0]: missing field "h"'),
    (frame([red_rect(1), {'paths': [], 'stroke': {'color': [1, 1, 1, 1], 'width': 2, 'cap': 'flat'}}]), 'items[1].stroke.cap'),
    (frame([{'paths': [{'type': 'path', 'closed': True, 'pts': [[0, 0, 0, 0, 0, 0], [1, 2]]}]}]), 'items[0].paths[0].pts[1]'),
    (frame([{'paths': [], 'fill': {'color': [1, 0, 0, 1], 'colour': 1}}]), 'unknown field "colour"'),
])
def test_a_frame_that_cannot_be_drawn_is_a_value_error_that_says_where(native, text, where):
    with pytest.raises(ValueError) as caught:
        native.render_shapes(text, 32, 32)
    assert where in str(caught.value)


@pytest.mark.parametrize('width, height', [(0, 10), (10, 0), (-1, 10), (16385, 1), (1, 16385), (16384, 4097)])
def test_a_size_outside_the_limits_is_a_value_error(native, width, height):
    with pytest.raises(ValueError, match='output size'):
        native.render_shapes(frame([]), width, height)


def test_an_unknown_layout_is_a_value_error(native):
    with pytest.raises(ValueError, match='layout'):
        native.render_shapes(frame([]), 8, 8, 'bgra')


# ---- how the crate is laid out ---------------------------------------------------------------

def crate_dependencies(name):
    text = (WORKSPACE / 'crates' / name / 'Cargo.toml').read_text(encoding='utf-8')
    section = re.search(r'^\[dependencies\]\n(.*?)(?=^\[|\Z)', text, re.S | re.M)
    return {line.split('.')[0].split('=')[0].strip() for line in (section.group(1) if section else '').splitlines() if line.strip()}


def test_the_shape_crate_knows_nothing_of_python_or_the_graphics_card_and_its_rasteriser_is_pinned():
    assert crate_dependencies('tb-vector') == {'kurbo', 'tiny-skia', 'serde_json', 'i_overlay'}
    assert 'tb-vector' in crate_dependencies('tb-py')
    workspace = (WORKSPACE / 'Cargo.toml').read_text(encoding='utf-8')
    assert re.search(r'^kurbo = "=0\.13\.1"$', workspace, re.M)
    assert re.search(r'^i_overlay = "=9\.3\.0"$', workspace, re.M)
    assert re.search(r'^tiny-skia = \{ version = "=0\.11\.4", default-features = false, features = \["std", "simd"\] \}$', workspace, re.M)
