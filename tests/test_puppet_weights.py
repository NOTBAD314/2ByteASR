"""Meshes that bend with bones and their weights (twobyteasr/puppet/weights.py, no Qt, no engine). That the engine
takes a document they made, pins and chain included, is in tests/test_puppet_engine_parity.py."""
import copy

import numpy as np
import pytest

from twobyteasr.puppet import weights
from twobyteasr.puppet.document import new_document, validate
from twobyteasr.puppet.skeleton import RigError

WIDTH, HEIGHT = 400, 200


def _alpha():
    """A bar 320 x 60 across the middle, and a dot of 6 x 6 in a corner."""
    alpha = np.zeros((HEIGHT, WIDTH), np.uint8)
    alpha[70:130, 40:360] = 255
    alpha[10:16, 10:16] = 9
    return alpha


def _document(pins=()):
    doc = new_document(puppet_id='p', name='臂', width=WIDTH, height=HEIGHT, texture_sha='a' * 64)
    doc['bones'] = [{'id': 'upper', 'name': '上臂', 'parent': None, 'head': [60, 100], 'tail': [200, 100]},
                    {'id': 'lower', 'name': '前臂', 'parent': 'upper', 'head': [200, 100], 'tail': [340, 100]},
                    {'id': 'far', 'name': '远', 'parent': None, 'head': [200, 5000], 'tail': [200, 6000]}]
    if pins:
        doc['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                          'generator': {'kind': 'alpha_contour', 'threshold': 1, 'spacing': 9, 'simplify': 1}}]
        doc['pins'] = [{'id': f'q{n}', 'mesh': 'm0', 'position': list(at), 'kind': kind} for n, (kind, at) in enumerate(pins)]
    return doc


def _points(mesh):
    return np.reshape(mesh['vertices'], (-1, 2))


def _share(document, bone, at):
    """The bone's weight at the vertex nearest to ``at``."""
    mesh = document['meshes'][0]
    vertex = int(np.argmin(np.hypot(*(_points(mesh) - at).T)))
    return float(weights.weights_of(mesh)[vertex, mesh['weights']['bones'].index(bone)])


def test_a_grid_covers_every_visible_pixel_and_leaves_the_rest():
    grid = weights.grid_mesh(_alpha(), [100, 50, 800, 400], cells=20)          # shown at twice its size
    vertices, uvs = _points(grid), np.reshape(grid['uvs'], (-1, 2))
    assert np.allclose((vertices - [100, 50]) / 2, uvs, atol=1e-3)
    covered = np.zeros((HEIGHT, WIDTH), bool)
    corners = np.reshape(grid['triangles'], (-1, 3))
    for cell in corners.reshape(-1, 2, 3):                                      # two triangles a cell
        left, top = uvs[cell.ravel()].min(0)
        right, bottom = uvs[cell.ravel()].max(0)
        assert (right - left, bottom - top) == (20, 20)
        covered[int(top):int(bottom), int(left):int(right)] = True
    assert covered[_alpha() > 0].all() and covered.mean() < .6
    one, two = vertices[corners[:, 1]] - vertices[corners[:, 0]], vertices[corners[:, 2]] - vertices[corners[:, 0]]
    assert (one[:, 0] * two[:, 1] > one[:, 1] * two[:, 0]).all() and len(vertices) == len({tuple(v) for v in vertices.tolist()}) and corners.max() == len(vertices) - 1


def test_cells_never_meet_in_a_corner_only_and_an_empty_picture_keeps_its_grid():
    alpha = np.zeros((100, 100), np.uint8)
    alpha[25, 25] = alpha[35, 35] = alpha[45, 45] = 255                       # three cells, each touching the next in a corner
    kept = weights.grid_mesh(alpha, [0, 0, 100, 100], cells=10)
    assert len(kept['triangles']) // 6 == 5                                    # 2 of them joined by a cell each
    assert len(weights.grid_mesh(np.zeros((50, 100)), [0, 0, 100, 50], cells=4)['triangles']) // 6 == 8


def test_auto_weights_hold_each_vertex_by_the_bones_near_it():
    before = _document()
    given = copy.deepcopy(before)
    made = weights.auto_weights(before, 'p0', ['upper', 'lower', 'far'], _alpha())
    assert before == given and validate(made) == made
    mesh = made['meshes'][0]
    table = weights.weights_of(mesh)
    assert mesh['weights']['bones'] == ['upper', 'lower', 'far'] and np.allclose(table.sum(1), 1, atol=2e-4)
    assert _share(made, 'upper', (80, 100)) > .95 and _share(made, 'lower', (320, 100)) > .95
    assert abs(_share(made, 'upper', (200, 100)) - .5) < .1 and table[:, 2].max() == 0     # far off: left out
    again = weights.auto_weights(made, 'p0', ['lower'], _alpha())                 # the mesh it has is kept
    assert again['meshes'][0]['vertices'] == mesh['vertices'] and weights.weights_of(again['meshes'][0]).min() == 1
    assert 'weights' not in weights.auto_weights(made, 'p0', [], _alpha())['meshes'][0]
    with pytest.raises(RigError):
        weights.auto_weights(before, 'p0', ['nobody'], _alpha())


def test_pins_keep_a_vertex_each_and_a_bend_pin_its_ring():
    pins = [('bend', (80, 100)), ('position', (104, 100)), ('position', (110, 100)), ('bend', (140, 100)), ('fixed', (350, 90))]
    made = weights.auto_weights(_document(pins), 'p0', ['upper', 'lower'], _alpha())
    mesh = made['meshes'][0]
    assert validate(made) == made and mesh['id'] == 'm0' and 'generator' not in mesh
    assert made['pins'] == _document(pins)['pins']
    assert weights._hold(mesh, made['pins']) and not weights._hold(weights.grid_mesh(_alpha(), [0, 0, WIDTH, HEIGHT]), made['pins'])
    with pytest.raises(RigError) as caught:
        weights.auto_weights(_document([('position', (80, 100)), ('position', (81, 100))]), 'p0', ['upper'], _alpha())
    assert caught.value.code == 'too_close'


def test_pins_added_to_the_stored_grid_never_share_a_vertex():
    """``rig.add_pin`` on the mesh ``auto_weights`` made: pins as near as it lets them still hold a vertex each, or the
    engine would refuse the whole picture."""
    from twobyteasr.puppet import rig
    made = weights.auto_weights(_document(), 'p0', ['upper', 'lower'], np.full((HEIGHT, WIDTH), 255, np.uint8))
    chance = np.random.default_rng(1)
    for kind, other in (('position', 'position'), ('position', 'bend'), ('bend', 'bend')):
        gap = rig.min_gap(made, kind, other)
        for _ in range(60):
            at, turn = chance.uniform([120, 80], [280, 120]), chance.uniform(0, 2 * np.pi)
            beside = at + gap * 1.001 * np.array([np.cos(turn), np.sin(turn)])
            if not (0 < beside[0] < WIDTH and 0 < beside[1] < HEIGHT):
                continue
            first, _one = rig.add_pin(made, other, tuple(at), name='一')
            both, _two = rig.add_pin(first, kind, tuple(beside), name='二')
            assert weights._hold(both['meshes'][0], both['pins']), (kind, other, at, beside)


def test_uvs_are_the_textures_pixels_when_the_alpha_has_another_size():
    made = weights.auto_weights(_document(), 'p0', ['upper'], _alpha()[::2, ::2])
    mesh = made['meshes'][0]
    assert np.allclose(mesh['uvs'], mesh['vertices'], atol=1e-3)               # the part covers the canvas 1:1
    whole = weights.auto_weights(_document(), 'p0', ['upper'])['meshes'][0]      # no alpha: opaque
    assert _points(whole).max(0).tolist() == [WIDTH, HEIGHT] == np.reshape(whole['uvs'], (-1, 2)).max(0).tolist()


def test_the_brush_adds_to_one_bone_and_takes_away():
    made = weights.auto_weights(_document(), 'p0', ['upper', 'lower'], _alpha())
    given = copy.deepcopy(made)
    at, away = (100, 100), (300, 100)
    added = weights.painted(made, 'p0', 'lower', at, 40, .5)
    assert made == given and validate(added) == added
    assert _share(added, 'lower', at) == pytest.approx(min(1, _share(made, 'lower', at) + .5), abs=.02)
    assert _share(added, 'upper', away) == _share(made, 'upper', away)
    for _ in range(4):
        added = weights.painted(added, 'p0', 'lower', at, 40, .5)
    assert _share(added, 'lower', at) == 1
    taken = weights.painted(added, 'p0', 'lower', at, 40, -.6)                   # nobody else held it: the other bone gets it
    assert _share(taken, 'lower', at) == pytest.approx(.4, abs=.02) and _share(taken, 'upper', at) == pytest.approx(.6, abs=.02)
    new = weights.painted(made, 'p0', 'far', at, 40, .3)                         # a bone the mesh did not have
    assert new['meshes'][0]['weights']['bones'] == ['upper', 'lower', 'far'] and _share(new, 'far', at) == pytest.approx(.3, abs=.02)
    assert validate(new) == new
    assert weights.painted(made, 'p0', 'far', at, 40, -.3) is made              # it held nothing
    assert weights.painted(made, 'p0', 'lower', (2000, 2000), 40, .5) is made
    small = weights.painted(made, 'p0', 'lower', (104, 103), .01, .5)            # a brush finer than the mesh
    assert small != made
    marked = dict(made, meshes=[dict(made['meshes'][0], weights=dict(made['meshes'][0]['weights'], by_hand=True))])
    assert weights.painted(marked, 'p0', 'lower', at, 40, .5)['meshes'][0]['weights']['by_hand'] is True
    with pytest.raises(RigError):
        weights.painted(_document(), 'p0', 'lower', at, 40, .5)


def test_weights_need_no_qt():
    import subprocess
    import sys
    code = ('import sys; import twobyteasr.puppet.weights; '
            'raise SystemExit(any(m.split(".")[0] in ("PySide6", "cv2") for m in sys.modules))')
    assert subprocess.run([sys.executable, '-c', code], timeout=120).returncode == 0
