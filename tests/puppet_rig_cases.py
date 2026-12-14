"""Documents with a rig, each with the verdict ``document.validate`` gives it, for the document tests and for the parity
test that hands them to the engine's ``open``.

``document()`` is a puppet with every rig section: part ``p0`` with the stored mesh ``m0`` (four vertices, weights and a
shape), part ``p1`` (hidden) with the generated mesh ``m1``, part ``p2`` without a mesh and with a 2 x 1 warp; bones
``root`` > ``arm`` > ``hand`` and ``goal``. A case is (name, change, verdict, shared): ``change(doc)`` spoils (or not) a
fresh copy, verdict is None or (error code, words the message must hold), shared says that the engine reads it too and must
give the same verdict; what only the app reads (shared False) the engine accepts.
"""
from __future__ import annotations

from twobyteasr.puppet.document import new_document

BAD, REF, FORM = 'bad_value', 'bad_reference', 'bad_format'
WIDTH, HEIGHT = 96, 72


def document(texture_sha: str = 'a' * 64) -> dict:
    out = new_document(puppet_id='p-rig', name='骨架', width=WIDTH, height=HEIGHT, texture_sha=texture_sha)
    first = out['parts'][0]
    first.update(bone='arm', opacity=.75, origin=[48, 36], tags=['body'])
    out['parts'] += [dict(first, id='p1', visible=False), dict(first, id='p2', order=1, warp={'cols': 2, 'rows': 1})]
    del out['parts'][1]['bone'], out['parts'][1]['opacity']
    corners = [0, 0, WIDTH, 0, WIDTH, HEIGHT, 0, HEIGHT]
    out['meshes'] = [
        {'id': 'm0', 'part': 'p0', 'vertices': corners, 'uvs': list(corners), 'triangles': [0, 1, 2, 0, 2, 3],
         'weights': {'bones': ['arm', 'hand'], 'data': [1, 0, 1, 2, 0, .5, 1, .5, 0, 1, 1, 1]}},
        {'id': 'm1', 'part': 'p1', 'vertices': [], 'uvs': [], 'triangles': [],
         'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 24, 'simplify': 1}}]
    out['bones'] = [{'id': 'root', 'name': '根', 'parent': None, 'head': [10, 60], 'tail': [10, 40], 'tags': ['root']},
                    {'id': 'arm', 'name': '上臂', 'parent': 'root', 'head': [10, 40], 'tail': [40, 40], 'tags': []},
                    {'id': 'hand', 'name': '手', 'parent': 'arm', 'head': [40, 40], 'tail': [70, 40]},
                    {'id': 'goal', 'name': '目标', 'parent': None, 'head': [60, 20], 'tail': [60, 20]}]
    out['ik'] = [{'id': 'k0', 'name': '够', 'bones': ['arm', 'hand'], 'target': 'goal', 'bend': -1, 'mix': .5}]
    out['parameters'] = [
        {'id': 'breath', 'name': '呼吸', 'min': 0, 'max': 1, 'default': 0, 'group': '身体',
         'auto': {'kind': 'breath', 'period_s': 3.2, 'amount': 1, 'seed': 5}},
        {'id': 'head_x', 'name': '转头', 'min': -1, 'max': 1, 'default': 0, 'auto': None}]
    out['keyforms'] = [
        {'param': 'head_x', 'target': 'part:p2', 'at': [{'value': -1, 'x': -4, 'warp': [1.5] * 12}, {'value': 0},
                                                        {'value': 1, 'x': 4, 'opacity': .5, 'warp': [0] * 12}]},
        {'param': 'head_x', 'target': 'part:p0', 'at': [{'value': 0}, {'value': 1, 'warp': [0] * 50}]},
        {'param': 'breath', 'target': 'bone:arm', 'at': [{'value': 0}, {'value': 1, 'rotation': 3, 'scale_x': 1.02}]}]
    out['expressions'] = [{'id': 'e0', 'name': '看左', 'params': {'head_x': -1}}]
    out['shapes'] = [{'id': 's0', 'mesh': 'm0', 'offsets': [0, 0, 1, 0, 0, 1, -1, 0]}]
    out['animations'] = [{'id': 'a0', 'name': '挥手', 'duration_ms': 1000, 'tracks': {
        'bone:arm.rotation': [[0, 0, 'ease-in-out'], [500, 30, 'bezier:0.25,0.1,0.25,1'], [1000, 0, 'hold']],
        'param:head_x': [[0, 1, 'linear']], 'part:p0.opacity': [], 'shape:s0': [[0, 0, 'linear'], [10, 1, 'linear']],
        'root.x': [[-5, 0, 'linear']], 'pin:gone.x': [[0, 1, 'linear']]}}]
    return out


def put(*path_and_value):
    """A change that sets the value at the path."""
    *path, value = path_and_value

    def change(doc):
        at = doc
        for key in path[:-1]:
            at = at[key]
        at[path[-1]] = value
    return change


def drop(*path):
    def change(doc):
        at = doc
        for key in path[:-1]:
            at = at[key]
        del at[path[-1]]
    return change


def bones(count: int):
    """A chain of so many bones more."""
    def change(doc):
        doc['bones'] += [{'id': f'x{n}', 'name': str(n), 'parent': f'x{n - 1}' if n else 'root', 'head': [n, 0], 'tail': [n, 1]}
                         for n in range(count)]
    return change


def _no_rig(doc):
    for section in ('bones', 'ik', 'parameters', 'keyforms', 'expressions', 'shapes', 'animations'):
        del doc[section]
    for part in doc['parts']:
        part.pop('bone', None)
    del doc['meshes'][0]['weights']


WEIGHTS = 'meshes', 0, 'weights'
DATA = (*WEIGHTS, 'data')

CASES = [
    ('whole', lambda doc: None, None, True),
    ('no-rig', _no_rig, None, True),
    ('unknown-fields', put('bones', 0, 'inherit', {'scale': False}), None, True),
    ('opacity-0', put('parts', 0, 'opacity', 0), None, True),
    ('opacity-above', put('parts', 0, 'opacity', 1.01), (BAD, ('p0', 'opacity')), True),
    ('opacity-negative', put('parts', 0, 'opacity', -.1), (BAD, ('p0', 'opacity')), True),
    ('opacity-null', put('parts', 0, 'opacity', None), (BAD, ('p0', 'opacity')), True),
    ('warp-largest', put('parts', 1, 'warp', {'cols': 32, 'rows': 1.0}), None, True),
    ('warp-none', put('parts', 1, 'warp', {'cols': 0, 'rows': 1}), (BAD, ('p1', 'warp')), True),
    ('warp-too-fine', put('parts', 1, 'warp', {'cols': 4, 'rows': 33}), (BAD, ('p1', 'warp')), True),
    ('warp-half', put('parts', 1, 'warp', {'cols': 4, 'rows': 1.5}), (BAD, ('p1', 'warp')), True),
    ('warp-list', put('parts', 1, 'warp', [4, 4]), (BAD, ('p1', 'warp')), True),
    ('bone-null', put('parts', 0, 'bone', None), None, True),
    ('bone-unknown', put('parts', 0, 'bone', 'x'), (REF, ('p0', 'x')), False),

    ('bones-no-list', put('bones', {}), (FORM, ('bones',)), True),
    ('bones-twice', put('bones', 3, 'id', 'root'), (REF, ('bones', 'root')), True),
    ('bones-no-id', put('bones', 3, 'id', ''), (BAD, ('bones',)), True),
    ('bones-256', bones(252), None, True),
    ('bones-257', bones(253), (BAD, ('bones', '256')), True),
    ('bones-parent-unknown', put('bones', 1, 'parent', 'x'), (REF, ('arm', 'x')), False),
    ('bones-ring', put('bones', 0, 'parent', 'hand'), (BAD, ('bones', '圈')), False),
    ('bones-own-parent', put('bones', 0, 'parent', 'root'), (BAD, ('root', '圈')), False),
    ('bones-head-short', put('bones', 0, 'head', [1]), (BAD, ('root', 'head')), False),
    ('bones-nameless', drop('bones', 0, 'name'), (BAD, ('root', 'name')), False),

    ('ik-unknown-bone', put('ik', 0, 'bones', ['arm', 'x']), (REF, ('k0', 'x')), False),
    ('ik-one-bone', put('ik', 0, 'bones', ['hand']), None, False),
    ('ik-not-joined', put('ik', 0, 'bones', ['root', 'hand']), None, False),        # it holds nothing (skeleton.py)
    ('ik-three-bones', put('ik', 0, 'bones', ['root', 'arm', 'hand']), (BAD, ('k0', 'bones')), False),
    ('ik-bone-twice', put('ik', 0, 'bones', ['arm', 'arm']), (BAD, ('k0', 'bones')), False),
    ('ik-target-own', put('ik', 0, 'target', 'hand'), (BAD, ('k0', 'target')), False),
    ('ik-bend', put('ik', 0, 'bend', 0), (BAD, ('k0', 'bend')), False),
    ('ik-mix', put('ik', 0, 'mix', 1.5), (BAD, ('k0', 'mix')), False),

    ('weights-null', put(*WEIGHTS, None), None, True),
    ('weights-unheld', put(*DATA, [0, 0, 0, 0]), None, True),
    ('weights-whole-floats', put(*DATA, [1., 0., 1., 0., 0., 1., 1., 2.]), None, True),
    ('weights-text', put(*WEIGHTS, 'x'), (BAD, ('m0', 'weights')), True),
    ('weights-generated', lambda doc: doc['meshes'][1].update(weights=doc['meshes'][0]['weights']), (BAD, ('m1', 'weights')), True),
    ('weights-unknown-bone', put(*WEIGHTS, 'bones', ['arm', 'x']), (REF, ('m0', 'x')), True),
    ('weights-bone-twice', put(*WEIGHTS, 'bones', ['arm', 'arm']), (BAD, ('m0', 'bones')), True),
    ('weights-short', put(*DATA, [1, 0, 1, 1, 0, 1, 1, 0, 1]), (BAD, ('m0', 'data')), True),
    ('weights-cut', put(*DATA, [1, 0, 1, 1, 0, 1, 1, 0, 1, 1, 0]), (BAD, ('m0', 'data')), True),
    ('weights-long', put(*DATA, [1, 0, 1, 0, 0, 0, 5]), (BAD, ('m0', 'data')), True),
    ('weights-index', put(*DATA, [1, 2, 1, 0, 0, 0]), (BAD, ('m0', '2')), True),
    ('weights-half-index', put(*DATA, [1, .5, 1, 0, 0, 0]), (BAD, ('m0', '0.5')), True),
    ('weights-too-many', put(*DATA, [3, 0, 1, 1, 1, 0, 1, 0, 0, 0]), (BAD, ('m0', '3')), True),
    ('weights-negative', put(*DATA, [1, 0, -1, 0, 0, 0]), (BAD, ('m0', '-1')), True),

    ('shapes-unknown-mesh', put('shapes', 0, 'mesh', 'x'), (REF, ('s0', 'x')), True),
    ('shapes-generated', put('shapes', 0, 'mesh', 'm1'), (BAD, ('s0', 'm1')), True),
    ('shapes-short', put('shapes', 0, 'offsets', [0] * 6), (BAD, ('s0', 'offsets')), True),
    ('shapes-text', put('shapes', 0, 'offsets', ['0'] * 8), (BAD, ('s0', 'offsets')), True),

    ('parameters-default-outside', put('parameters', 1, 'default', 2), (BAD, ('head_x', 'default')), False),
    ('parameters-no-max', drop('parameters', 1, 'max'), (BAD, ('head_x', 'max')), False),
    ('parameters-auto-kind', put('parameters', 0, 'auto', 'kind', 'jump'), (BAD, ('breath', 'kind')), False),
    ('parameters-auto-period', put('parameters', 0, 'auto', 'period_s', 0), (BAD, ('breath', 'period_s')), False),
    ('keyforms-unknown-param', put('keyforms', 0, 'param', 'x'), (REF, ('keyforms', 'x')), False),
    ('keyforms-unknown-part', put('keyforms', 0, 'target', 'part:x'), (REF, ('keyforms', 'x')), False),
    ('keyforms-unknown-kind', put('keyforms', 0, 'target', 'pin:x'), (BAD, ('keyforms', 'target')), False),
    ('keyforms-not-ascending', put('keyforms', 0, 'at', 1, 'value', -1), (BAD, ('keyforms', 'value')), False),
    ('keyforms-empty', put('keyforms', 0, 'at', []), (BAD, ('keyforms', 'at')), False),
    ('keyforms-warp-length', put('keyforms', 0, 'at', 0, 'warp', [0] * 50), (BAD, ('keyforms', 'warp', '12')), False),
    ('keyforms-bone-warp', put('keyforms', 2, 'at', 0, 'warp', [0] * 50), (BAD, ('keyforms', 'warp')), False),
    ('expressions-unknown-param', put('expressions', 0, 'params', {'x': 1}), (REF, ('e0', 'x')), False),
    ('animations-unknown-channel', put('animations', 0, 'tracks', 'bone:arm.size', []), (BAD, ('a0', 'bone:arm.size')), False),
    ('animations-time-twice', put('animations', 0, 'tracks', 'root.x', [[0, 1, 'linear'], [0, 2, 'linear']]), (BAD, ('a0', 'root.x')), False),
    ('animations-unknown-curve', put('animations', 0, 'tracks', 'root.x', [[0, 1, 'stepped']]), (BAD, ('a0', 'root.x')), False),
    ('animations-duration', put('animations', 0, 'duration_ms', -1), (BAD, ('a0', 'duration_ms')), False),
]
