"""Sway chain definitions, each with the verdict ``document.validate`` gives it, for the document tests and for
the parity test that hands the same chains to the engine's ``open`` (which must agree, accept or refuse).

The pins, on a 96 x 72 canvas: ``a0``..``a10`` (position), ``f`` (fixed) and ``k`` (bend) on mesh ``m0`` of
part ``p0`` (visible), ``x0`` and ``x1`` (position) on mesh ``m1`` of part ``p1`` (hidden); 16 px or more
apart, so a generated mesh binds each to its own vertex. A case is (name, chains, verdict): verdict None
for a valid document, else (document error code, words the message must hold).
"""
from __future__ import annotations

_GRID = [(x, y) for y in (14, 30, 46, 62) for x in (14, 34, 54, 74)]
PINS = ([{'id': f'a{index}', 'mesh': 'm0', 'position': list(_GRID[index]), 'kind': 'position'} for index in range(11)]
        + [{'id': 'f', 'mesh': 'm0', 'position': list(_GRID[11]), 'kind': 'fixed'},
           {'id': 'k', 'mesh': 'm0', 'position': list(_GRID[12]), 'kind': 'bend'},
           {'id': 'x0', 'mesh': 'm1', 'position': [24, 22], 'kind': 'position'},
           {'id': 'x1', 'mesh': 'm1', 'position': [60, 44], 'kind': 'position'}])


def chain(nodes=('a0', 'a1'), name='c', **fields) -> dict:
    """A chain of kind 'pins', preset breeze, with these nodes; ``fields`` laid over it (None removes one)."""
    out = {'id': name, 'name': '头发', 'kind': 'pins', 'nodes': list(nodes) if isinstance(nodes, tuple) else nodes,
           'preset': 'breeze'}
    out.update(fields)
    return {key: value for key, value in out.items() if value is not None}


def _without(key: str) -> dict:
    out = chain()
    del out[key]
    return out


def _params(**params) -> list:
    return [chain(params=params)]


BAD = 'bad_value'
REF = 'bad_reference'
EVERY_PARAM_AT_ITS_BOUNDS = {
    'low': dict(stiffness=0, damping=0.1, gravity=-50, wind=dict(strength=0, direction=-7.5, frequency=0.01, gust=0),
                breath=dict(period_s=0, amplitude=0), stretch=0, falloff=0, settle_s=0.1),
    'high': dict(stiffness=5000, damping=100, gravity=50, wind=dict(strength=50, direction=1e6, frequency=20, gust=1),
                 breath=dict(period_s=60, amplitude=0.5), stretch=1, falloff=0.95, settle_s=30),
}

CASES = [
    # valid
    ('no-chains', [], None),
    ('two-nodes', [chain()], None),
    ('ten-nodes', [chain([f'a{index}' for index in range(10)])], None),
    ('fixed-root', [chain(('f', 'a1'))], None),
    ('bend-node', [chain(('a0', 'k', 'a2'))], None),
    ('hidden-part', [chain(('x0', 'x1'))], None),
    ('bones-not-looked-into', [{'id': 'b', 'kind': 'bones', 'nodes': 5}, {'id': 'b2', 'kind': 'bones'}], None),
    ('shared-root', [chain(('a0', 'a1')), chain(('a0', 'a2'), name='c2')], None),
    ('two-chains', [chain(('a0', 'a1', 'a2'), preset='skirt'), chain(('a3', 'a4'), name='c2', preset='ahoge')], None),
    *[(f'preset-{preset}', [chain(preset=preset)], None)
      for preset in ('breeze', 'gale', 'long_hair', 'ahoge', 'skirt', 'breath', 'inertia')],
    ('seed-whole', [chain(seed=3)], None),
    ('seed-negative', [chain(seed=-3)], None),
    ('seed-zero', [chain(seed=0)], None),
    ('seed-whole-float', [chain(seed=3.0)], None),
    ('seed-largest', [chain(seed=2 ** 53 - 1)], None),
    ('seed-smallest', [chain(seed=-(2 ** 53 - 1))], None),
    ('params-empty', _params(), None),
    ('params-low', _params(**EVERY_PARAM_AT_ITS_BOUNDS['low']), None),
    ('params-high', _params(**EVERY_PARAM_AT_ITS_BOUNDS['high']), None),
    ('breath-off-negative-zero', _params(breath=dict(period_s=-0.0)), None),
    ('breath-shortest', _params(breath=dict(period_s=0.5)), None),
    ('wind-alone', _params(wind=dict(direction=3.14)), None),
    # the chain's kind and nodes
    ('kind-unknown', [chain(kind='bone')], (BAD, ('chains', 'c', 'kind'))),
    ('kind-missing', [_without('kind')], (BAD, ('chains', 'c', 'kind'))),
    ('kind-number', [chain(kind=5)], (BAD, ('chains', 'c', 'kind'))),
    ('nodes-missing', [_without('nodes')], (BAD, ('chains', 'c', 'nodes'))),
    ('nodes-text', [chain(nodes='a0')], (BAD, ('chains', 'c', 'nodes'))),
    ('nodes-empty', [chain(())], (BAD, ('chains', 'c', 'nodes'))),
    ('nodes-one', [chain(('a0',))], (BAD, ('chains', 'c', 'nodes'))),
    ('nodes-eleven', [chain([f'a{index}' for index in range(11)])], (BAD, ('chains', 'c', '10'))),
    ('node-unknown', [chain(('a0', 'nope'))], (REF, ('chains', 'c', 'nope'))),
    ('node-number', [chain(('a0', 5))], (REF, ('chains', 'c', '5'))),
    ('node-twice', [chain(('a0', 'a1', 'a0'))], (BAD, ('chains', 'c', 'a0'))),
    ('two-meshes', [chain(('a0', 'x1'))], (BAD, ('chains', 'c', 'm0', 'm1'))),
    ('fixed-node', [chain(('a0', 'f'))], (BAD, ('chains', 'c', 'f', 'fixed'))),
    # seed and preset
    ('seed-fraction', [chain(seed=1.5)], (BAD, ('chains', 'c', 'seed'))),
    ('seed-text', [chain(seed='1')], (BAD, ('chains', 'c', 'seed'))),
    ('seed-bool', [chain(seed=True)], (BAD, ('chains', 'c', 'seed'))),
    ('seed-null', [{**chain(), 'seed': None}], (BAD, ('chains', 'c', 'seed'))),
    ('seed-too-large', [chain(seed=2 ** 53)], (BAD, ('chains', 'c', 'seed'))),
    ('seed-too-small', [chain(seed=-(2 ** 53))], (BAD, ('chains', 'c', 'seed'))),
    ('seed-huge-float', [chain(seed=1e300)], (BAD, ('chains', 'c', 'seed'))),
    ('preset-missing', [_without('preset')], (BAD, ('chains', 'c', 'preset'))),
    ('preset-unknown', [chain(preset='windy')], (BAD, ('chains', 'c', 'windy'))),
    ('preset-capital', [chain(preset='Breeze')], (BAD, ('chains', 'c', 'Breeze'))),
    ('preset-number', [chain(preset=5)], (BAD, ('chains', 'c', 'preset'))),
    ('preset-null', [{**chain(), 'preset': None}], (BAD, ('chains', 'c', 'preset'))),
    # params: shape
    ('params-list', [chain(params=[])], (BAD, ('chains', 'c', 'params'))),
    ('params-text', [chain(params='soft')], (BAD, ('chains', 'c', 'params'))),
    ('params-null', [{**chain(), 'params': None}], (BAD, ('chains', 'c', 'params'))),
    ('params-unknown', _params(amplitude=0.3), (BAD, ('chains', 'c', 'amplitude'))),
    ('wind-number', _params(wind=5), (BAD, ('chains', 'c', 'wind'))),
    ('wind-list', _params(wind=[1]), (BAD, ('chains', 'c', 'wind'))),
    ('wind-unknown', _params(wind=dict(speed=1)), (BAD, ('chains', 'c', 'speed'))),
    ('breath-unknown', _params(breath=dict(depth=1)), (BAD, ('chains', 'c', 'depth'))),
    ('breath-null', _params(breath=None), (BAD, ('chains', 'c', 'breath'))),
    ('wind-inside-breath', _params(breath=dict(strength=1)), (BAD, ('chains', 'c', 'strength'))),
    # params: values
    ('stiffness-bool', _params(stiffness=True), (BAD, ('chains', 'c', 'stiffness'))),
    ('stiffness-text', _params(stiffness='1'), (BAD, ('chains', 'c', 'stiffness'))),
    ('stiffness-null', _params(stiffness=None), (BAD, ('chains', 'c', 'stiffness'))),
    ('direction-text', _params(wind=dict(direction='north')), (BAD, ('chains', 'c', 'direction'))),
    *[(f'{path}-{side}', _params(**({path.split('.')[0]: {path.split('.')[1]: value}} if '.' in path else {path: value})),
       (BAD, ('chains', 'c', path.split('.')[-1])))
      for path, side, value in [
          ('stiffness', 'below', -1), ('stiffness', 'above', 5000.5), ('damping', 'below', 0.09),
          ('damping', 'above', 100.01), ('gravity', 'below', -50.5), ('gravity', 'above', 51),
          ('wind.strength', 'below', -0.1), ('wind.strength', 'above', 50.1), ('wind.frequency', 'below', 0.009),
          ('wind.frequency', 'above', 20.5), ('wind.gust', 'below', -0.1), ('wind.gust', 'above', 1.01),
          ('breath.period_s', 'below', 0.4), ('breath.period_s', 'negative', -1), ('breath.period_s', 'above', 60.5),
          ('breath.amplitude', 'below', -0.01), ('breath.amplitude', 'above', 0.51), ('stretch', 'below', -0.1),
          ('stretch', 'above', 1.1), ('falloff', 'below', -0.01), ('falloff', 'above', 0.951),
          ('settle_s', 'below', 0.09), ('settle_s', 'above', 30.5)]],
    # across chains
    ('pin-moved-twice', [chain(('a0', 'a1')), chain(('a2', 'a1'), name='c2')], (BAD, ('chains', 'c2', 'a1', 'c'))),
    ('moved-pin-as-root', [chain(('a0', 'a1')), chain(('a1', 'a2'), name='c2')], (BAD, ('chains', 'c2', 'a1', 'c'))),
    ('moved-pin-as-root-earlier', [chain(('a1', 'a2'), name='c2'), chain(('a0', 'a1'))], (BAD, ('chains', 'c2', 'a1'))),
]
