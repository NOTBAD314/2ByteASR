"""Sway chains on the Python side (no engine, no Qt): which chains a clip simulates, when its frames are, and
baking a chain's simulated motion into the clip's keyframes.

A document's ``chains`` (checked by ``document.validate`` the way the engine checks them at ``open``) are
simulated by the engine (``puppet/README.md``, "sim"). A clip's puppet record (``clip_binding``) may list
some of them in ``baked``: their motion has been written into the record's keyframes, the engine is told
to draw them at their poses (``off``), and they are no longer simulated for that clip. ``baked`` is
performance data, so ``clip_binding.performance_digest`` (the key of the engine's stored simulation)
changes with it.

``active_chains(document, binding)``: the ids of the chains the engine simulates for the clip, in document
order: kind ``pins``, not switched off (``off``: the engine is not given it, ``rig.drawn_document``), on a
part that is visible (the engine keeps a chain on a hidden part but does not simulate it), not named in
``baked``. Junk of any shape gives no chain; it never raises.

``bake(document, binding, positions, first_frame, last_frame, *, chains=None)``: a new binding in which
every simulated pin (each node but the first) of the chains baked (``chains``, default every active chain)
has ``pin:<id>.x`` and ``pin:<id>.y`` keyed at every frame ``n`` of ``first_frame..last_frame``:
``[frame_ms(n, fps), value, 'linear']``, replacing those two channels' keys; ``baked`` becomes the sorted
union of the old list and these chains (when no chain is baked, the record is a copy of the binding as it
was: no ``baked`` is added). ``positions`` is ``{pin id: [x0, y0, x1, y1, ...]}`` for frames
from 0 up to at least ``last_frame``, ``fps`` the binding's (``clip_binding.frame_rate``). They are what the
keys are to say, and a key of a pin that follows another says where it is before following. So for a chain
that follows nothing they are the positions drawn (``EngineRenderer.simulate``); for one that follows a pin,
``pose.unfollowed`` takes the following out of those first. On a layer that a bone or a parameter moves they are
places in the layer itself, before it is moved, which is what a ``pin:`` key means there too. The pose then carries the baked chain along with
that pin like any part that follows, also when the pin is given other keys afterwards.
A key falls exactly on each frame's time, and a linear segment sampled at its left key is that key's value, so
at a baked frame the keys say exactly what was given: the pose names a pin that follows nothing at exactly the
position the engine drew it at, and one that follows there to rounding. Every value written is a finite number
of ``positions`` (checked), at strictly ascending times. A bake from a ``first_frame`` after 0 leaves the
frames before it with each pin's keys at their ``first_frame`` value (as sampling before a channel's first key
gives it): the chain is baked for the whole clip, so those frames do not sway, and keys those two channels had
before ``first_frame`` are gone with the rest; after ``last_frame`` the keys hold their last value. Nothing
given is changed; what is wrong raises ValueError. The record returned is a new one
(a deep copy) to put in the clip in place of the old: writers replace a clip's puppet record, never change it
or the lists inside it in place, because ``clip_binding.performance_digest`` (the engine's simulation key and
every cache key of the clip's pictures) sees an in-place change only once the record is replaced.

Imports nothing but the standard library at module level.
"""
from __future__ import annotations

import copy
import math
from collections.abc import Mapping

PRESET_IDS = ('breeze', 'gale', 'long_hair', 'ahoge', 'skirt', 'breath', 'inertia')   # puppet/engine/presets.ts
MAX_CHAIN_NODES = 10        # the most nodes a chain may have, its root included (puppet/engine/presets.ts)
BAKED = 'baked'             # the key of a clip's puppet record listing its baked chains


DRIVE_MAX = {'wind': 1., 'depth': .5}


def drive_field(chain):
    """A chain has exactly one active excitation slider, in the card's stored units."""
    return 'depth' if chain.get('preset') == 'breath' else 'wind'


def frame_ms(frame: int, fps: float) -> float:
    """The source time in ms of a puppet frame: ``frame * 1000.0 / fps``, the one place it is worked out."""
    return frame * 1000.0 / fps


def baked(binding) -> list[str]:
    """The ids ``binding['baked']`` lists, as a new list: a list (or tuple) of strings; anything else is none."""
    value = binding.get(BAKED) if isinstance(binding, Mapping) else None
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        return []
    return list(value)


def _items(document, section: str) -> list:
    value = document.get(section) if isinstance(document, Mapping) else None
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, (list, tuple)) else []


def _named(document, section: str) -> dict:
    """``{id: item}`` of a section's items that have a non-empty string id (the first of a repeated id)."""
    out = {}
    for item in _items(document, section):
        name = item.get('id')
        if isinstance(name, str) and name and name not in out:
            out[name] = item
    return out


def _simulated(document) -> dict[str, list[str]]:
    """``{chain id: its node pin ids}`` of the chains the engine simulates: kind 'pins', not switched off, nodes a
    list of at least two strings, the first a pin on a mesh of a part whose ``visible`` is true; document order."""
    pins, meshes, parts = _named(document, 'pins'), _named(document, 'meshes'), _named(document, 'parts')
    out = {}
    for name, chain in _named(document, 'chains').items():
        nodes = chain.get('nodes')
        if (chain.get('kind') != 'pins' or chain.get('off') is True or not isinstance(nodes, (list, tuple))
                or len(nodes) < 2 or not all(isinstance(node, str) for node in nodes)):
            continue
        root = pins.get(nodes[0], {})
        mesh = meshes.get(root.get('mesh')) if isinstance(root.get('mesh'), str) else None
        part = parts.get(mesh.get('part')) if mesh is not None and isinstance(mesh.get('part'), str) else None
        if part is not None and part.get('visible') is True:
            out[name] = list(nodes)
    return out


def active_chains(document, binding) -> list[str]:
    """The chains the engine simulates for this clip (see the module's text); never raises."""
    try:
        off = set(baked(binding))
        return [name for name in _simulated(document) if name not in off]
    except Exception:           # a document of a shape nothing here foresaw: nothing to simulate
        return []


def _frame_number(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f'烘焙的{what}必须是不小于 0 的整数（现在是 {value!r}）')
    return value


def _track(positions, pin: str, last_frame: int) -> list:
    values = positions.get(pin)
    if values is None:
        raise ValueError(f'模拟结果里没有图钉 {pin!r} 的位置')
    if not isinstance(values, (list, tuple)):
        raise ValueError(f'模拟结果里图钉 {pin!r} 的位置不是数字列表（现在是 {type(values).__name__}）')
    if len(values) < 2 * (last_frame + 1):
        raise ValueError(f'模拟结果里图钉 {pin!r} 只有 {len(values) // 2} 帧，烘焙要到第 {last_frame} 帧')
    for value in values[:2 * (last_frame + 1)]:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f'模拟结果里图钉 {pin!r} 的位置有不是有限数的值（{value!r}）')
    return values


def bake(document, binding, positions, first_frame, last_frame, *, chains=None) -> dict:
    """The clip's puppet record with these chains' motion baked into its keys (see the module's text: frames
    before ``first_frame`` hold each baked pin's keys at their ``first_frame`` value, without sway;
    ``positions`` of a chain that follows a pin come from ``pose.unfollowed``). A new record:
    put it in the clip in place of ``binding``, never copy its keys into ``binding`` in place."""
    from .clip_binding import frame_rate
    first, last = _frame_number(first_frame, '第一帧'), _frame_number(last_frame, '最后一帧')
    if first > last:
        raise ValueError(f'烘焙的第一帧（{first}）在最后一帧（{last}）之后')
    if not isinstance(positions, Mapping):
        raise ValueError(f'模拟结果 positions 必须是 {{图钉 id: 位置列表}}（现在是 {type(positions).__name__}）')
    simulated = _simulated(document)
    if chains is None:
        names = active_chains(document, binding)
    elif isinstance(chains, (list, tuple)) and all(isinstance(name, str) for name in chains):
        names = list(dict.fromkeys(chains))
    else:
        raise ValueError(f'要烘焙的链 chains 必须是链 id 的列表（现在是 {chains!r}）')
    known = _named(document, 'chains')
    for name in names:
        if name not in known:
            raise ValueError(f'木偶文档里没有摆动链 {name!r}')
        if name not in simulated:
            raise ValueError(f'摆动链 {name!r} 不被模拟（不是图钉链，关着，或在隐藏的部件上），没有可以烘焙的位置')
    pins = [pin for name in names for pin in simulated[name][1:]]
    tracks = {pin: _track(positions, pin, last) for pin in pins}
    fps = frame_rate(binding)
    out = copy.deepcopy(dict(binding)) if isinstance(binding, Mapping) else {}
    keys = out.get('keys') if isinstance(out.get('keys'), Mapping) else {}
    keys = dict(keys) if names else keys
    for pin, values in tracks.items():
        for field, offset in (('x', 0), ('y', 1)):
            keys[f'pin:{pin}.{field}'] = [[frame_ms(n, fps), float(values[2 * n + offset]), 'linear']
                                          for n in range(first, last + 1)]
    if names:
        out['keys'] = keys
        out[BAKED] = sorted(set(baked(binding)) | set(names))
    return out
