"""Puppets made with ``puppet/rig.py``, through the real engine: none is refused, the mesh changes no picture,
parts that follow a pin go and swing with it, and a part that is switched off is gone.

Skipped where the app's own Node (tools/node) is missing."""
from __future__ import annotations

import io
import math
import os
import random
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_puppet_engine_parity import pack  # noqa: E402,F401
from tests.test_puppet_follow import HAIR, HEAD, SIDE, _pin, carried, document, keyed  # noqa: E402
from twobyteasr.puppet import engine_process, engine_renderer, physics, picture, rig, store  # noqa: E402
from twobyteasr.puppet.document import PIN_KINDS, new_document  # noqa: E402
from twobyteasr.puppet.engine_renderer import EngineRenderer  # noqa: E402
from twobyteasr.puppet.pose import _poses, pose_at, unfollowed  # noqa: E402

FPS = 30.


def png(rgba: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(buffer, 'PNG', compress_level=1)
    return buffer.getvalue()


def pattern(width: int, height: int, alpha: np.ndarray) -> np.ndarray:
    """RGBA: stripes and ramps, so any move of the picture shows, under this alpha."""
    y, x = np.mgrid[0:height, 0:width]
    return np.stack([40 + x * 200 // width, 40 + y * 200 // height, (x // 20 + y // 20) % 2 * 200, alpha],
                    -1).astype(np.uint8)


@pytest.fixture(scope='module')
def engine(pack):  # noqa: F811
    """One painter with the engine built from this tree: ``draw(document, keys, frame, size)`` and
    ``simulate(document, keys, last)``, and ``texture``, an opaque disc."""
    painter = EngineRenderer('export')
    painter.warm()
    y, x = np.mgrid[0:SIDE, 0:SIDE]
    disc = np.where(np.hypot(x - SIDE / 2, y - SIDE / 2) < SIDE * .47, 255, 0)

    def bound(doc, keys):
        return dict(keys, doc=store.put_document(doc), fps=FPS)

    def draw(doc, keys, frame=0, size=(SIDE, SIDE)):
        return painter.render(SimpleNamespace(binding=bound(doc, keys), pixels=picture.size_only(*size), fps=FPS,
                                              frame=frame, time_ms=physics.frame_ms(frame, FPS), purpose='export'))
    try:
        yield SimpleNamespace(draw=draw, simulate=lambda doc, keys, last: painter.simulate(bound(doc, keys), last),
                              texture=store.put_texture(png(pattern(SIDE, SIDE, disc))))
    finally:
        painter.close()


# ---------------------------------------------------------------- following

def test_the_engine_draws_the_chain_where_the_turned_head_carries_it(engine):
    doc, turned = document(texture=engine.texture), keyed(head__rotation=30)
    tracks = engine.simulate(doc, turned, 0)
    for k in (1, 2, 3):
        assert tracks[f'h{k}'] == pytest.approx(carried(HAIR[k], HEAD, *HEAD, 30, 1), abs=1e-6), k
    drawn, left = engine.draw(doc, turned), engine.draw(document(texture=engine.texture, follow=None), turned)
    assert np.abs(drawn.astype(int) - left).sum(-1).mean() > 1              # without following the hair stays behind


def test_a_carried_chain_swings_behind_and_settles(engine, capsys):
    """30 degrees in 10 frames: the tip is well off its target while the head turns, on it once settled."""
    doc, binding = document(texture=engine.texture, preset='ahoge'), keyed(head__rotation=[[0, 0, 'linear'],
                                                                                            [333, 30, 'linear']])
    tracks, poses = engine.simulate(doc, binding, 240), _poses(doc, binding, FPS, 0, 240)
    length = sum(math.dist(a, b) for a, b in zip(HAIR, HAIR[1:]))

    def off(frame):
        at = poses[frame]['pins'].get('h3', {'x': HAIR[3][0], 'y': HAIR[3][1]})
        return math.dist(tracks['h3'][2 * frame:2 * frame + 2], (at['x'], at['y'])) / length
    with capsys.disabled():
        print(f'\ntip off its target, in chain lengths, frames 2..60: {[round(off(n), 3) for n in (2, 6, 10, 14, 20, 60)]}')
    assert off(0) == 0 and max(off(frame) for frame in range(4, 16)) > .05
    assert off(240) == 0                                                    # asleep, exactly on its target


def test_baking_a_carried_chain_changes_no_picture_and_it_still_goes_with_the_head(engine):
    doc, keys = document(texture=engine.texture), keyed(
        head__rotation=[[0, 0, 'linear'], [333, 35, 'ease-out'], [800, -10, 'linear']], root__x=[[0, 0, 'linear'], [700, 25, 'linear']],
        head__scale=[[0, 1, 'linear'], [600, 1.3, 'linear']], root__rotation=[[0, 0, 'linear'], [900, 12, 'linear']])
    tracks = engine.simulate(doc, keys, 45)
    baked = physics.bake(doc, dict(keys, fps=FPS), unfollowed(doc, keys, tracks, 0, 45, FPS), 0, 45)
    assert physics.active_chains(doc, baked) == []
    for frame in (0, 6, 11, 24, 45):
        off = np.abs(engine.draw(doc, keys, frame).astype(int) - engine.draw(doc, baked, frame))
        assert off.max() <= 1 and off.mean() < .001, frame
    turned = dict(baked, keys={**baked['keys'], 'pin:head.rotation': [[0, 60, 'linear']]})
    for k, at in enumerate(('h1', 'h2', 'h3')):
        before, after = (pose_at(doc, record, physics.frame_ms(11, FPS))['pins'] for record in (baked, turned))
        assert math.dist(*[(pose[at]['x'], pose[at]['y']) for pose in (before, after)]) > 20, k


def test_a_head_at_rest_draws_the_very_frame_of_a_document_without_follow(engine):
    keys = keyed(root__x=[[0, 0, 'linear'], [500, 30, 'linear']], h0__x=[[0, 280, 'linear'], [400, 300, 'linear']],
                 head__rotation=[[0, 0, 'linear'], [1000, 0, 'linear'], [1400, 20, 'linear']])
    followed, plain = (document(texture=engine.texture, follow=follow) for follow in ('head', None))
    for frame in (0, 9, 25):
        assert np.array_equal(engine.draw(followed, keys, frame), engine.draw(plain, keys, frame)), frame
    assert not np.array_equal(engine.draw(followed, keys, 42), engine.draw(plain, keys, 42))


def test_a_switched_off_part_is_not_drawn_simulated_or_followed(engine):
    keys, whole = keyed(head__rotation=25, head__x=215), document(texture=engine.texture)
    bare, hairless, both_off, head_off = (document(texture=engine.texture) for _k in range(4))
    bare['pins'], bare['chains'] = [], []
    hairless['pins'], hairless['chains'] = hairless['pins'][:1], []
    hair_off = rig.switched(whole, 'chain:hair', True)
    assert np.array_equal(engine.draw(hair_off, keys), engine.draw(hairless, keys))
    assert not np.array_equal(engine.draw(hair_off, keys), engine.draw(whole, keys))
    both_off['chains'][0]['off'] = True
    _pin('head', off=True)(both_off)
    assert np.array_equal(engine.draw(both_off, keys), engine.draw(bare, keys))
    assert physics.active_chains(both_off, keys) == [] and engine.simulate(both_off, keys, 3) == {}
    _pin('head', off=True)(head_off)                                        # the hair that followed it stays put
    assert pose_at(rig.drawn_document(head_off), keys, 0)['pins'] == {}
    assert engine.simulate(head_off, keys, 2)['h3'] == [*HAIR[3]] * 3


# ---------------------------------------------------------------- the mesh

def soft_alpha(width, height, rnd) -> np.ndarray:
    """Blurred blobs: wide translucent edges down to 1 of 255."""
    image = Image.new('L', (width, height))
    for _k in range(6):
        x, y, r = rnd.uniform(.2, .8) * width, rnd.uniform(.2, .8) * height, rnd.uniform(.06, .2) * min(width, height)
        ImageDraw.Draw(image).ellipse([x - r, y - r, x + r, y + r], fill=rnd.randint(90, 255))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(min(width, height) / 50)))


def photo(width, height) -> np.ndarray:
    """RGBA, opaque: noise over a ramp, the finest detail a photo can have."""
    noise = np.random.default_rng(3).integers(0, 120, (height, width, 4))
    out = pattern(width, height, np.full((height, width), 255)).astype(int) // 2 + noise
    out[..., 3] = 255
    return out.astype(np.uint8)


def painted(texture, width, height) -> dict:
    return new_document(puppet_id='p', name='p', width=width, height=height, texture_sha=texture)


@pytest.mark.parametrize('width, height, most', [(16, 16, 100), (1000, 1000, 1500), (4096, 4096, 1500),
                                                 (4096, 64, 2000)])
def test_an_opaque_picture_of_any_shape_has_a_mesh_of_about_the_size_meant(pack, capsys, width, height, most):  # noqa: F811
    texture = store.put_texture(png(pattern(width, height, np.full((height, width), 255))))
    doc, _part = rig.add_pin(painted(texture, width, height), 'bend', (width / 2, height / 2), name='')
    client = engine_process.start(timeout=30)
    try:
        started = time.perf_counter()
        found = client.call('open', timeout=60, doc='mesh', document=doc, textures=[
            {'id': 't0', 'path': str(store.texture_path(texture)), 'sha256': texture}])
        took = time.perf_counter() - started
    finally:
        client.close()
    with capsys.disabled():
        print(f'\n{width} x {height}: {found["vertices"]} vertices, {found["triangles"]} triangles, opened in {took:.2f} s')
    assert (20 if width == 16 else 800) < found['vertices'] < most


@pytest.mark.parametrize('kind', ['opaque', 'soft', 'photo', 'specks'])
def test_the_mesh_changes_no_picture(engine, capsys, kind):
    """The puppet at rest and one whose pin moves by a thousandth of a pixel (so the mesh is really used), against
    the document without a mesh."""
    width, height = 900, 600
    if kind == 'photo':
        rgba = photo(width, height)
    else:
        alpha = np.full((height, width), 255) if kind == 'opaque' else soft_alpha(width, height, random.Random(4))
        if kind == 'specks':                                    # too faint to see, and too many to mesh: left out
            alpha = speckled(alpha, .01, (1, 5), np.random.default_rng(2))
        rgba = pattern(width, height, alpha)
    plain = painted(store.put_texture(png(rgba)), width, height)
    visible = rgba[..., 3]
    meshed, _part = rig.add_pin(plain, 'bend', (450, 300), name='', alpha=visible)
    meshed, _part = rig.add_chain(meshed, [(620, 250), (700, 420)], name='', preset='inertia', alpha=visible)
    still = keyed(nothing__x=1)

    def seen(keys, doc):
        out = engine.draw(doc, keys, size=(width, height)).astype(float)
        if kind == 'specks':                                    # a colour counts as far as it is visible
            out[..., :3] *= out[..., 3:] / 255
        return out

    reference = seen(still, plain)
    assert reference[..., 3].max() > 200
    found = {}
    for name, keys in (('rest', still), ('mesh', keyed(q0__x=meshed['pins'][0]['position'][0] + .001))):
        off = np.abs(seen(keys, meshed) - reference)
        found[name] = round(float(off.mean()), 4), int(off.max())
        assert off.mean() <= .35, (name, found)
    with capsys.disabled():
        print(f'\n{kind}: (mean, most) of 255 off the picture without a mesh: {found}')


# ---------------------------------------------------------------- no rig is refused

def speckled(alpha, share, strength, rnd, size=1) -> np.ndarray:
    """``alpha`` with dots of that size on ``share`` of the places, each as strong as ``strength`` (from, to) allows."""
    height, width = alpha.shape
    dots = (rnd.random((height // size + 1, width // size + 1)) < share) * rnd.integers(
        strength[0], strength[1] + 1, (height // size + 1, width // size + 1))
    return np.maximum(alpha, dots.repeat(size, 0).repeat(size, 1)[:height, :width]).astype(np.uint8)


@pytest.mark.parametrize('share, strength', [(.0005, (1, 5)), (.001, (1, 5)), (.005, (1, 5)), (.01, (1, 5)), (.05, (1, 5)),
                                             (.01, (20, 20)), (.0015, (255, 255))])
def test_the_engine_takes_the_mesh_of_a_picture_full_of_specks(engine, capsys, share, strength):
    side = 1000
    y, x = np.mgrid[0:side, 0:side]
    alpha = speckled(np.where(np.hypot(x - 500, y - 500) < 350, 255, 0), share, strength, np.random.default_rng(1))
    plain = painted(store.put_texture(png(pattern(side, side, alpha))), side, side)
    doc, _part = rig.add_pin(plain, 'bend', (500, 500), name='', alpha=alpha)
    drawn = engine.draw(doc, keyed(q0__rotation=30), size=(250, 250))
    with capsys.disabled():
        print(f'\n{share:.2%} of {strength}: threshold {doc["meshes"][0]["generator"]["threshold"]}')
    assert drawn is not None and drawn[..., 3].max() > 200


def random_alpha(rnd) -> np.ndarray:
    """Round, ring-shaped, thin, or blots; hard or soft edges; every third one larger and strewn with dots, faint to solid."""
    width, height = rnd.choice(((rnd.randint(60, 700), rnd.randint(60, 700)), (rnd.randint(500, 1400), rnd.randint(20, 90))))
    strewn = rnd.random() < 1 / 3
    if strewn:
        width, height = rnd.randint(500, 1600), rnd.randint(500, 1600)
    image = Image.new('L', (width, height))
    draw, kind, across = ImageDraw.Draw(image), rnd.choice(('round', 'ring', 'thin', 'blots')), min(width, height)
    if kind in ('round', 'ring'):
        box = [width * .04, height * .04, width * .96, height * .96]
        draw.ellipse(box, fill=255)
        if kind == 'ring':
            band = rnd.uniform(.04, .3) * across
            draw.ellipse([box[0] + band, box[1] + band, box[2] - band, box[3] - band], fill=0)
    elif kind == 'thin':
        for _k in range(rnd.randint(1, 4)):
            points = [(rnd.uniform(.05, .95) * width, rnd.uniform(.05, .95) * height) for _n in range(rnd.randint(2, 5))]
            draw.line(points, fill=255, width=rnd.randint(1, max(2, across // 12)), joint='curve')
    else:
        for _k in range(rnd.randint(2, 12)):
            x, y, r = rnd.uniform(0, width), rnd.uniform(0, height), rnd.uniform(.03, .25) * across
            draw.ellipse([x - r, y - r, x + r, y + r], fill=rnd.randint(1, 255))
    if rnd.random() < .5:
        image = image.filter(ImageFilter.GaussianBlur(rnd.uniform(.5, across / 40 + .5)))
    if strewn:
        size, dots = rnd.choice((1, 1, 2, 5)), 10 ** rnd.uniform(2, 4.3)
        return speckled(np.asarray(image), min(.3, dots * size * size / (width * height)),
                        rnd.choice(((1, 5), (1, 40), (20, 20), (200, 255))),
                        np.random.default_rng(rnd.randrange(2 ** 32)), size=size)
    return np.asarray(image)


def random_rig(rnd):
    """(document, alpha, pin kinds placed): only ever ``add_pin`` and ``add_chain``, half the time as near to a pin
    as they allow; None when the picture is too scattered for any part."""
    alpha = random_alpha(rnd)
    height, width = alpha.shape
    doc, placed = painted(store.put_texture(png(pattern(width, height, alpha))), width, height), []
    visible = np.argwhere(alpha)
    for _try in range(40):
        kind = rnd.choice((*PIN_KINDS, 'bend', 'chain'))
        row, column = visible[rnd.randrange(len(visible))]
        at = column + rnd.random(), row + rnd.random()
        if doc['pins'] and rnd.random() < .6:
            near = rnd.choice(doc['pins'])
            gap, turn = rig.min_gap(doc, kind, near['kind']) * 1.001, rnd.uniform(0, 2 * math.pi)
            at = near['position'][0] + gap * math.cos(turn), near['position'][1] + gap * math.sin(turn)
        try:
            if kind == 'chain':
                row, column = visible[rnd.randrange(len(visible))]
                doc, _part = rig.add_chain(doc, [at, (column + .5, row + .5)], name='', alpha=alpha,
                                           preset=rnd.choice(physics.PRESET_IDS))
            else:
                doc, _part = rig.add_pin(doc, kind, at, name='', alpha=alpha)
        except rig.RigError as error:
            if error.code == 'scattered':
                return None
            continue
        placed.append(kind)
        if len(placed) == 8:
            break
    return doc, alpha, placed


def test_two_hundred_random_rigs_are_drawn(engine, capsys):
    """Every one opened and drawn at rest and in two poses far from it; none refused."""
    rnd, refused, kinds, counts, thresholds, scattered = random.Random(2026), [], [], [], [], 0
    logged, started = set(engine_renderer._logged), time.perf_counter()
    for number in range(200):
        while (made := random_rig(rnd)) is None:
            scattered += 1
        doc, alpha, placed = made
        assert placed, number
        thresholds.append(doc['meshes'][0]['generator']['threshold'])
        kinds += placed
        counts.append(len(placed))
        height, width = alpha.shape
        size = max(8, width // 4), max(8, height // 4)
        record = {'id': 'p'}
        for ms in (0, 200):
            for part in rig.parts(doc, record):
                to = [rnd.uniform(-.2, 1.2) * side for side in (width, height)]
                turn = dict(rotation=rnd.uniform(-180, 180), scale=rnd.uniform(.3, 3)) if part.kind == 'bend' else {}
                record = rig.dragged(doc, record, part.id, ms, to=to if rnd.random() < .7 else None, **turn)
        for keys, frame in (({'id': 'p'}, 0), (record, 0), (record, 6)):
            frame_drawn = engine.draw(doc, keys, frame, size)
            if frame_drawn is None:
                refused.append((number, frame, placed, engine_renderer._logged - logged))
                break
    with capsys.disabled():
        print(f'\n200 rigs, {sum(counts)} parts ({ {kind: kinds.count(kind) for kind in sorted(set(kinds))} }), '
              f'{len(refused)} refused, {time.perf_counter() - started:.0f} s; thresholds '
              f'{ {step: thresholds.count(step) for step in rig.THRESHOLDS} }, {scattered} more too scattered')
    assert not refused, refused[:5]
    assert sum(step > 1 for step in thresholds) >= 10 and scattered
    assert min(kinds.count(kind) for kind in (*PIN_KINDS, 'chain')) > 50 and max(counts) == 8
