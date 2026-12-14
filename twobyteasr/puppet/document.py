"""The ``.2bpuppet.json`` document, version 1: build, check, hash.

Coordinates are rest-pose canvas pixels, origin top left, y down.  Version 1
interprets ``format``, ``version``, ``id``, ``name``, ``canvas``, ``stage``,
``textures``, ``parts``, ``meshes``, ``pins`` and ``chains``, and the optional
rig sections ``RIG_LISTS`` (a document without them is as valid as ever); every
other top-level section (provenance, ...) and every field nobody here knows is
kept exactly as given. The shape of the rig sections and of the optional fields
``bone``, ``opacity`` and ``warp`` of a part and ``weights`` of a mesh is in
docs/exec-plans/active/2026-12-12-puppet-phase2-3.md, section 一.

Sway chains are checked as the engine checks them at ``open`` (puppet/README.md,
``open``): ``kind`` ``pins`` or ``bones`` (a bones chain is not looked into);
a pins chain has 2 to ``MAX_CHAIN_NODES`` distinct pins of one mesh, the first
its root and the others ``position`` or ``bend`` pins; ``seed``, when given, a
whole number within ±(2^53 − 1); ``preset`` one of ``PRESET_IDS``; ``params``,
when given, an object of the fields in ``PARAM_RANGES`` / ``NESTED_PARAM_RANGES``
within their ranges. A pin is moved by at most one chain and a moved pin is no
chain's root. tests/test_puppet_engine_parity.py hands the same chains to the
engine, which must give the same verdict.

A pin and a pins chain may also carry, for the app alone (the engine does not
read them): ``name``, one that is no text reads as none; ``off``, true: left
out of the drawing (``rig.drawn_document``), false as absent; ``follow``, the
pin it goes with (``pose.py``): a ``bend`` pin, or a ``position`` pin that is no
chain's node, never round in a ring; ``follow_by``, ``'user'`` or absent:
whether a person chose that (or that it follows nothing). A fixed pin follows
nothing; what a chain's nodes follow and whether they are off is the chain's to
say, so such a pin has neither.

Of the rig the engine reads the parts' ``opacity`` and ``warp``, the meshes'
``weights``, ``shapes`` and the ids of ``bones``, and refuses in them what is
refused here (tests/puppet_rig_cases.py, the same parity test); bones' places,
``ik``, ``parameters``, ``keyforms``, ``expressions`` and ``animations`` are the
app's alone. A track of an animation whose pin, bone, parameter, part or shape
the document no longer has is valid and moves nothing, like a clip's own keys.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections.abc import Mapping

from ..timeline import easing
from .physics import MAX_CHAIN_NODES, PRESET_IDS

FORMAT = '2bpuppet'
VERSION = 1
PIN_KINDS = ('position', 'fixed', 'bend')
SECTIONS = ('format', 'version', 'id', 'name', 'canvas', 'stage', 'textures', 'parts', 'meshes', 'pins', 'chains')
LISTS = ('textures', 'parts', 'meshes', 'pins', 'chains')
SHA256 = re.compile(r'[0-9a-f]{64}')
CHAIN_KINDS = ('pins', 'bones')
CHAIN_PIN_KINDS = ('position', 'bend')      # the kinds of a pins chain's nodes after its root
# What a chain's params may set: each a finite number within (low, high), both included, or equal to the
# third value when it is not None (breath.period_s 0 turns breathing off). Copied from the engine's
# TOP / WIND / BREATH tables in puppet/engine/presets.ts (the ranges its header lists last);
# tests/test_puppet_document.py reads that file and compares.
PARAM_RANGES = {
    'stiffness': (0, 5000, None), 'damping': (0.1, 100, None), 'gravity': (-50, 50, None),
    'stretch': (0, 1, None), 'falloff': (0, 0.95, None), 'settle_s': (0.1, 30, None),
}
NESTED_PARAM_RANGES = {
    'wind': {'strength': (0, 50, None), 'direction': (-math.inf, math.inf, None), 'frequency': (0.01, 20, None),
             'gust': (0, 1, None)},
    'breath': {'period_s': (0.5, 60, 0), 'amplitude': (0, 0.5, None)},
}
_SAFE_INTEGER = 2 ** 53 - 1                 # JavaScript's Number.MAX_SAFE_INTEGER
# The rig: sections a document may have. Each item has an id of its own, but for keyforms.
RIG_LISTS = ('bones', 'ik', 'parameters', 'keyforms', 'expressions', 'shapes', 'animations')
MAX_BONES = 256                             # the engine's too (puppet/engine/render.ts)
DEFAULT_WARP = 4, 4                         # the cells (cols, rows) of a part's warp that names none
MAX_WARP = 32                               # cells a side, the engine's too
AUTO_KINDS = ('breath', 'blink', 'sway')
KEYFORM_NUMBERS = ('x', 'y', 'rotation', 'scale_x', 'scale_y', 'opacity')
# The fields of each kind of channel; a kind without fields is a channel of its own ("param:<id>").
CHANNEL_FIELDS = {'pin': ('x', 'y', 'rotation', 'scale'), 'bone': ('rotation', 'x', 'y', 'scale_x', 'scale_y'),
                  'part': ('opacity',), 'param': (), 'shape': ()}


class PuppetDocumentError(ValueError):
    """``code`` is 'bad_format', 'newer_version', 'bad_reference' or 'bad_value'."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fail(code, section, item_id, text):
    where = f'木偶文档 {section} 节' + (f' {item_id}' if item_id else '')
    raise PuppetDocumentError(code, f'{where}：{text}')


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite(value):
    """A number that reads back finite everywhere: an int too large for a float is Infinity to JSON.parse."""
    if not _number(value):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _show(value):
    """A short rendering of a value for an error message, even for an int too long to print."""
    try:
        text = repr(value)
    except ValueError:  # longer than sys.get_int_max_str_digits()
        return '一个极大的整数'
    return text if len(text) <= 60 else text[:57] + '...'


def _check_finite(value, section, item_id):
    """Every number anywhere under an interpreted section must be finite."""
    if _number(value) and not _finite(value):
        _fail('bad_value', section, item_id, f'有不是有限数的数字（{_show(value)}）')
    if isinstance(value, Mapping):
        for child in value.values():
            _check_finite(child, section, item_id)
    elif isinstance(value, list):
        for child in value:
            _check_finite(child, section, item_id)


def _numbers(value, count, section, item_id, field):
    if not isinstance(value, list) or len(value) != count or not all(_finite(v) for v in value):
        _fail('bad_value', section, item_id, f'{field} 必须是 {count} 个有限数字')
    return value


def _size(value, section, item_id, field):
    if not _finite(value) or value <= 0:
        _fail('bad_value', section, item_id, f'{field} 必须是正的有限数字（现在是 {_show(value)}）')


def _text(item, key, section, item_id):
    value = item.get(key)
    if not isinstance(value, str):
        _fail('bad_value', section, item_id, f'缺少文字字段 {key}')
    return value


def _ids(doc, section):
    seen = {}
    for index, item in enumerate(doc[section]):
        if not isinstance(item, Mapping):
            _fail('bad_format', section, f'第 {index + 1} 项', '每一项都必须是对象')
        item_id = item.get('id')
        if not isinstance(item_id, str) or not item_id:
            _fail('bad_value', section, f'第 {index + 1} 项', 'id 必须是非空文字')
        if item_id in seen:
            _fail('bad_reference', section, item_id, f'id 重复（第 {seen[item_id] + 1} 项和第 {index + 1} 项）')
        seen[item_id] = index
    return set(seen)


def _reference(item, key, known, section, item_id, target):
    value = _text(item, key, section, item_id)
    if value not in known:
        _fail('bad_reference', section, item_id, f'{key} 指向不存在的{target} {value}')


def validate(data: Mapping) -> dict:
    """Check the version-1 sections and return a deep copy; unknown sections are kept as they are."""
    if not isinstance(data, Mapping):
        raise PuppetDocumentError('bad_format', '木偶文档必须是 JSON 对象')
    doc = copy.deepcopy(dict(data))
    if doc.get('format') != FORMAT:
        _fail('bad_format', 'format', '', f'必须是 {FORMAT!r}（现在是 {_show(doc.get("format"))}）')
    version = doc.get('version')
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        _fail('bad_format', 'version', '', f'必须是不小于 1 的整数（现在是 {_show(version)}）')
    if version > VERSION:
        raise PuppetDocumentError(
            'newer_version', f'木偶文档 version 节：这份文档是第 {_show(version)} 版，本程序只认识到第 {VERSION} 版，'
                             '请更新程序和木偶核心包')
    missing = [name for name in SECTIONS if name not in doc]
    if missing:
        _fail('bad_format', missing[0], '', '缺少这一节')
    for section in ('canvas', 'stage'):
        if not isinstance(doc[section], Mapping):
            _fail('bad_format', section, '', '必须是对象')
    for section in LISTS:
        if not isinstance(doc[section], list):
            _fail('bad_format', section, '', '必须是列表')
    for section in ('id', 'name'):
        if not isinstance(doc[section], str) or (section == 'id' and not doc[section]):
            _fail('bad_value', section, '', '必须是文字' + ('（不能为空）' if section == 'id' else ''))

    canvas, stage = doc['canvas'], doc['stage']
    _check_finite(canvas, 'canvas', '')
    _check_finite(stage, 'stage', '')
    for key in ('width', 'height'):
        _size(canvas.get(key), 'canvas', '', key)
        _size(stage.get(key), 'stage', '', key)
    for key in ('x', 'y'):
        if not _finite(stage.get(key)):
            _fail('bad_value', 'stage', '', f'{key} 必须是有限数字')

    known = {section: _ids(doc, section) for section in LISTS}
    for section in LISTS:
        for item in doc[section]:
            _check_finite(item, section, item['id'])

    for texture in doc['textures']:
        tid = texture['id']
        _text(texture, 'file', 'textures', tid)
        sha = texture.get('sha256')
        if not isinstance(sha, str) or not SHA256.fullmatch(sha):
            _fail('bad_value', 'textures', tid, f'sha256 必须是 64 位小写十六进制（现在是 {_show(sha)}）')
        _size(texture.get('width'), 'textures', tid, 'width')
        _size(texture.get('height'), 'textures', tid, 'height')

    for part in doc['parts']:
        pid = part['id']
        _text(part, 'name', 'parts', pid)
        _reference(part, 'texture', known['textures'], 'parts', pid, '贴图')
        rect = _numbers(part.get('rect'), 4, 'parts', pid, 'rect')
        _size(rect[2], 'parts', pid, 'rect 的宽')
        _size(rect[3], 'parts', pid, 'rect 的高')
        _numbers(part.get('origin'), 2, 'parts', pid, 'origin')
        if not _finite(part.get('order')):
            _fail('bad_value', 'parts', pid, 'order 必须是有限数字')
        if not isinstance(part.get('visible'), bool):
            _fail('bad_value', 'parts', pid, 'visible 必须是 true 或 false')
        tags = part.get('tags')
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            _fail('bad_value', 'parts', pid, 'tags 必须是文字列表')

    for mesh in doc['meshes']:
        mid = mesh['id']
        _reference(mesh, 'part', known['parts'], 'meshes', mid, '零件')
        vertices, uvs, triangles = mesh.get('vertices'), mesh.get('uvs'), mesh.get('triangles')
        for field, value in (('vertices', vertices), ('uvs', uvs)):
            if not isinstance(value, list) or not all(_finite(v) for v in value):
                _fail('bad_value', 'meshes', mid, f'{field} 必须是有限数字列表')
        if len(vertices) != len(uvs) or len(vertices) % 2:
            _fail('bad_value', 'meshes', mid,
                  f'vertices 与 uvs 的长度必须相等且为偶数（现在是 {len(vertices)} 和 {len(uvs)}）')
        if not isinstance(triangles, list) or len(triangles) % 3:
            _fail('bad_value', 'meshes', mid, 'triangles 的长度必须是 3 的倍数')
        count = len(vertices) // 2
        for index in triangles:
            if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
                _fail('bad_value', 'meshes', mid, f'triangles 里的下标 {_show(index)} 无效（网格只有 {count} 个顶点）')

    for pin in doc['pins']:
        qid = pin['id']
        _reference(pin, 'mesh', known['meshes'], 'pins', qid, '网格')
        _numbers(pin.get('position'), 2, 'pins', qid, 'position')
        if pin.get('kind') not in PIN_KINDS:
            _fail('bad_value', 'pins', qid, f'kind 必须是 {"、".join(PIN_KINDS)} 之一（现在是 {_show(pin.get("kind"))}）')
        if 'stiffness' in pin and not _finite(pin['stiffness']):
            _fail('bad_value', 'pins', qid, 'stiffness 必须是有限数字')

    _check_chains(doc, known['pins'])
    _check_app_fields(doc)
    _check_rig(doc, known)
    return doc


def _safe_integer(value):
    """A whole number JavaScript holds exactly (``Number.isSafeInteger`` once it is JSON)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return abs(value) <= _SAFE_INTEGER
    return isinstance(value, float) and math.isfinite(value) and value.is_integer() and abs(value) <= _SAFE_INTEGER


def _check_param(value, path, limits, cid):
    low, high, off = limits
    if not _finite(value):
        _fail('bad_value', 'chains', cid, f'params.{path} 必须是有限数字（现在是 {_show(value)}）')
    if off is not None and value == off:
        return
    if not low <= value <= high:
        allowed = f'{low}..{high}' if off is None else f'{off} 或 {low}..{high}'
        _fail('bad_value', 'chains', cid, f'params.{path} 是 {_show(value)}，超出 {allowed}')


def _check_params(params, cid):
    if not isinstance(params, Mapping):
        _fail('bad_value', 'chains', cid, f'params 必须是对象（现在是 {_show(params)}）')
    for key, value in params.items():
        if key in NESTED_PARAM_RANGES:
            if not isinstance(value, Mapping):
                _fail('bad_value', 'chains', cid, f'params.{key} 必须是对象（现在是 {_show(value)}）')
            for field, item in value.items():
                if field not in NESTED_PARAM_RANGES[key]:
                    _fail('bad_value', 'chains', cid, f'params.{key}.{_show(field)} 不是认识的参数')
                _check_param(item, f'{key}.{field}', NESTED_PARAM_RANGES[key][field], cid)
        elif key in PARAM_RANGES:
            _check_param(value, key, PARAM_RANGES[key], cid)
        else:
            _fail('bad_value', 'chains', cid, f'params.{_show(key)} 不是认识的参数')


def _check_chains(doc, pin_ids):
    """The chains section, as the engine reads it at open (see the module's text)."""
    pins = {pin['id']: pin for pin in doc['pins']}
    moving = []                                 # (chain id, nodes) of every pins chain
    for chain in doc['chains']:
        cid = chain['id']
        kind = _text(chain, 'kind', 'chains', cid)
        if kind == 'bones':
            continue
        if kind not in CHAIN_KINDS:
            _fail('bad_value', 'chains', cid, f'kind 必须是 {"、".join(CHAIN_KINDS)} 之一（现在是 {_show(kind)}）')
        nodes = chain.get('nodes')
        if not isinstance(nodes, list) or not 2 <= len(nodes) <= MAX_CHAIN_NODES:
            _fail('bad_value', 'chains', cid, f'nodes 必须是 2 到 {MAX_CHAIN_NODES} 个图钉 id 的列表，第一个是根')
        seen = set()
        for index, node in enumerate(nodes):
            if not isinstance(node, str) or node not in pin_ids:
                _fail('bad_reference', 'chains', cid, f'nodes 指向不存在的图钉 {_show(node)}')
            if node in seen:
                _fail('bad_value', 'chains', cid, f'nodes 里图钉 {node} 出现了两次')
            seen.add(node)
            mesh, root_mesh = pins[node]['mesh'], pins[nodes[0]]['mesh']
            if mesh != root_mesh:
                _fail('bad_value', 'chains', cid,
                      f'图钉必须在同一张网格上（{nodes[0]} 在 {root_mesh}，{node} 在 {mesh}）')
            if index and pins[node]['kind'] not in CHAIN_PIN_KINDS:
                _fail('bad_value', 'chains', cid, f'图钉 {node} 是 {pins[node]["kind"]}；链只带动 '
                                                  f'{"、".join(CHAIN_PIN_KINDS)} 图钉（第一个以外）')
        if 'seed' in chain and not _safe_integer(chain['seed']):
            _fail('bad_value', 'chains', cid, f'seed 必须是 ±(2^53 − 1) 以内的整数（现在是 {_show(chain["seed"])}）')
        if not isinstance(chain.get('preset'), str) or chain['preset'] not in PRESET_IDS:
            _fail('bad_value', 'chains', cid,
                  f'preset 必须是 {"、".join(PRESET_IDS)} 之一（现在是 {_show(chain.get("preset"))}）')
        if 'params' in chain:
            _check_params(chain['params'], cid)
        moving.append((cid, nodes))
    moved_by = {}
    for cid, nodes in moving:
        for node in nodes[1:]:
            if node in moved_by:
                _fail('bad_value', 'chains', cid, f'图钉 {node} 同时被链 {moved_by[node]} 和 {cid} 带动；一个图钉最多被一条链带动')
            moved_by[node] = cid
    for cid, nodes in moving:
        if nodes[0] in moved_by:
            _fail('bad_value', 'chains', cid, f'链的根 {nodes[0]} 被链 {moved_by[nodes[0]]} 带动；被带动的图钉不能当根')


def _check_app_fields(doc):
    """``off``, ``follow`` and ``follow_by`` of the pins and the pins chains (see the module's text)."""
    chains = [chain for chain in doc['chains'] if chain['kind'] == 'pins']
    pins = {pin['id']: pin for pin in doc['pins']}
    chain_of = {node: chain['id'] for chain in chains for node in chain['nodes']}
    links = {}
    for section, item in [('pins', pin) for pin in doc['pins']] + [('chains', chain) for chain in chains]:
        iid = item['id']
        if not isinstance(item.get('off', False), bool):
            _fail('bad_value', section, iid, f'off 只能是 true、false 或不写（现在是 {_show(item["off"])}）')
        if 'follow_by' in item and item['follow_by'] != 'user':
            _fail('bad_value', section, iid, f'follow_by 只能是 "user" 或不写（现在是 {_show(item["follow_by"])}）')
        if section == 'pins' and iid in chain_of and (item.get('off') or 'follow' in item):
            _fail('bad_value', section, iid, f'链 {chain_of[iid]} 上的图钉没有自己的 off 和 follow，要写在链上')
        if 'follow' not in item:
            continue
        followed = item['follow']
        if not isinstance(followed, str) or followed not in pins:
            _fail('bad_reference', section, iid, f'follow 指向不存在的图钉 {_show(followed)}')
        kind = pins[followed]['kind']
        if kind != 'bend' and (kind != 'position' or followed in chain_of):
            _fail('bad_value', section, iid, f'follow 指向 {followed}；能被跟的只有 bend 图钉和不在链上的 position 图钉')
        if section == 'pins' and item['kind'] == 'fixed':
            _fail('bad_value', section, iid, 'fixed 图钉没有 follow，它不动')
        for node in item['nodes'] if section == 'chains' else (iid,):
            links.setdefault(node, followed)
    clear = set()                               # pins whose following is known to end
    for start in links:
        seen, at = set(), start
        while at in links and at not in clear:
            if at in seen:
                _fail('bad_value', 'pins', at, 'follow 绕成了一圈')
            seen.add(at)
            at = links[at]
        clear |= seen


# ---------------------------------------------------------------- the rig: bones, weights, parameters, shapes, animations

def warp_grid(part: Mapping) -> tuple[int, int]:
    """(cols, rows) of the part's warp: its offsets are those of (cols + 1) x (rows + 1) points, rows first."""
    warp = part.get('warp')
    return DEFAULT_WARP if warp is None else (int(warp['cols']), int(warp['rows']))


def channel_parts(channel) -> tuple[str, str, str] | None:
    """('pin' | 'bone' | 'part' | 'param' | 'shape' | 'root', the id, the field) of a channel name, '' for what it
    has not; None for a name that is no channel. Whether the document has that id is not looked at."""
    if not isinstance(channel, str):
        return None
    if channel.startswith('root.'):
        field = channel[len('root.'):]
        return ('root', '', field) if field in CHANNEL_FIELDS['pin'] else None
    kind, colon, rest = channel.partition(':')
    if not colon or kind not in CHANNEL_FIELDS:
        return None
    if not CHANNEL_FIELDS[kind]:
        return (kind, rest, '') if rest else None
    name, _dot, field = rest.rpartition('.')
    return (kind, name, field) if name and field in CHANNEL_FIELDS[kind] else None


def _whole(value, low, high):
    """A whole number within low..high; 2.0 is one, as it is for the engine."""
    return _finite(value) and value == int(value) and low <= value <= high


def _between(value, low, high, section, item_id, field):
    if not _finite(value) or not low <= value <= high:
        _fail('bad_value', section, item_id, f'{field} 必须是 {low} 到 {high} 的数字（现在是 {_show(value)}）')


def _texts(value, section, item_id, field):
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        _fail('bad_value', section, item_id, f'{field} 必须是文字列表')


def _check_rig(doc, known):
    for section in RIG_LISTS:
        if section in doc and not isinstance(doc[section], list):
            _fail('bad_format', section, '', '必须是列表')
    known = dict(known)
    for section in RIG_LISTS:
        if section == 'keyforms' or section not in doc:
            known[section] = set()
            continue
        known[section] = _ids(doc, section)
        for item in doc[section]:
            _check_finite(item, section, item['id'])
    _check_bones(doc, known['bones'])
    _check_part_fields(doc, known['bones'])
    counts = {}                                 # stored mesh id -> its vertices
    for mesh in doc['meshes']:
        count = len(mesh['vertices']) // 2
        if count:
            counts[mesh['id']] = count
        _check_weights(mesh, count, known['bones'])
    for shape in doc.get('shapes', ()):
        sid = shape['id']
        _reference(shape, 'mesh', known['meshes'], 'shapes', sid, '网格')
        if shape['mesh'] not in counts:
            _fail('bad_value', 'shapes', sid, f'网格 {shape["mesh"]} 没有存着的顶点，形状只能配存着顶点的网格')
        _numbers(shape.get('offsets'), 2 * counts[shape['mesh']], 'shapes', sid, 'offsets')
    _check_parameters(doc, known)
    _check_animations(doc)


def _check_bones(doc, bone_ids):
    bones = {bone['id']: bone for bone in doc.get('bones', ())}
    if len(bones) > MAX_BONES:
        _fail('bad_value', 'bones', '', f'有 {len(bones)} 根骨骼，最多 {MAX_BONES} 根')
    for bid, bone in bones.items():
        _text(bone, 'name', 'bones', bid)
        for field in ('head', 'tail'):
            _numbers(bone.get(field), 2, 'bones', bid, field)
        if 'tags' in bone:
            _texts(bone['tags'], 'bones', bid, 'tags')
        if bone.get('parent') is not None:
            _reference(bone, 'parent', bone_ids, 'bones', bid, '骨骼')
    clear = set()                               # bones whose parents are known to end
    for start in bones:
        seen, at = set(), start
        while at is not None and at not in clear:
            if at in seen:
                _fail('bad_value', 'bones', at, 'parent 绕成了一圈')
            seen.add(at)
            at = bones[at].get('parent')
        clear |= seen
    for item in doc.get('ik', ()):
        iid = item['id']
        _text(item, 'name', 'ik', iid)
        pair = item.get('bones')
        _texts(pair, 'ik', iid, 'bones')
        if len(pair) not in (1, 2) or len(set(pair)) < len(pair):
            _fail('bad_value', 'ik', iid, f'bones 必须是一根骨骼，或者上、下两根（现在是 {_show(pair)}）')
        for bone in pair:
            if bone not in bones:
                _fail('bad_reference', 'ik', iid, f'bones 指向不存在的骨骼 {bone}')
        _reference(item, 'target', bone_ids, 'ik', iid, '骨骼')
        if item['target'] in pair:
            _fail('bad_value', 'ik', iid, f'target 不能是它自己带动的骨骼 {item["target"]}')
        if not _finite(item.get('bend')) or item['bend'] not in (1, -1):
            _fail('bad_value', 'ik', iid, f'bend 必须是 1 或 -1（现在是 {_show(item.get("bend"))}）')
        _between(item.get('mix'), 0, 1, 'ik', iid, 'mix')


def _check_part_fields(doc, bone_ids):
    for part in doc['parts']:
        pid = part['id']
        if part.get('bone') is not None:
            _reference(part, 'bone', bone_ids, 'parts', pid, '骨骼')
        if 'opacity' in part:
            _between(part['opacity'], 0, 1, 'parts', pid, 'opacity')
        if 'warp' in part:
            warp = part['warp']
            if not isinstance(warp, Mapping) or not all(_whole(warp.get(key), 1, MAX_WARP) for key in ('cols', 'rows')):
                _fail('bad_value', 'parts', pid, f'warp 必须是 {{"cols", "rows"}}，各是 1 到 {MAX_WARP} 的整数'
                                                 f'（现在是 {_show(warp)}）')


def _check_weights(mesh, count, bone_ids):
    """``weights`` as the engine reads it: per vertex how many bones hold it, then (index into bones, weight) each."""
    mid, weights = mesh['id'], mesh.get('weights')
    if weights is None:
        return
    if not isinstance(weights, Mapping):
        _fail('bad_value', 'meshes', mid, 'weights 必须是 {"bones", "data"}')
    if not count:
        _fail('bad_value', 'meshes', mid, '没有存着的顶点，不能有 weights')
    names, data = weights.get('bones'), weights.get('data')
    _texts(names, 'meshes', mid, 'weights 的 bones')
    for name in names:
        if name not in bone_ids:
            _fail('bad_reference', 'meshes', mid, f'weights 指向不存在的骨骼 {name}')
    if len(set(names)) != len(names):
        _fail('bad_value', 'meshes', mid, 'weights 的 bones 里有重复的骨骼')
    if not isinstance(data, list) or not all(_finite(value) for value in data):
        _fail('bad_value', 'meshes', mid, 'weights 的 data 必须是有限数字列表')
    at = 0
    for vertex in range(count):
        held = data[at] if at < len(data) else None
        if not _whole(held, 0, len(names)) or at + 1 + 2 * int(held) > len(data):
            _fail('bad_value', 'meshes', mid, f'weights 的 data 在第 {vertex + 1} 个顶点处不对：个数是 {_show(held)}，'
                                              f'后面要有这么多对（骨骼序号, 权重）')
        for pair in range(at + 1, at + 1 + 2 * int(held), 2):
            if not _whole(data[pair], 0, len(names) - 1):
                _fail('bad_value', 'meshes', mid, f'weights 里的骨骼序号 {_show(data[pair])} 无效（只有 {len(names)} 根骨骼）')
            if data[pair + 1] < 0:
                _fail('bad_value', 'meshes', mid, f'weights 里的权重 {_show(data[pair + 1])} 是负的')
        at += 1 + 2 * int(held)
    if at != len(data):
        _fail('bad_value', 'meshes', mid, f'weights 的 data 多出 {len(data) - at} 个数字（网格只有 {count} 个顶点）')


def _check_parameters(doc, known):
    for item in doc.get('parameters', ()):
        pid = item['id']
        _text(item, 'name', 'parameters', pid)
        if 'group' in item:
            _text(item, 'group', 'parameters', pid)
        low, high, default = (item.get(key) for key in ('min', 'max', 'default'))
        if not all(_finite(value) for value in (low, high, default)) or not low <= default <= high:
            _fail('bad_value', 'parameters', pid, f'必须 min ≤ default ≤ max（现在是 {_show(low)}、{_show(default)}、{_show(high)}）')
        auto = item.get('auto')
        if auto is None:
            continue
        if not isinstance(auto, Mapping) or auto.get('kind') not in AUTO_KINDS:
            _fail('bad_value', 'parameters', pid, f'auto 必须是 null 或 kind 为 {"、".join(AUTO_KINDS)} 之一的对象（现在是 {_show(auto)}）')
        _size(auto.get('period_s'), 'parameters', pid, 'auto 的 period_s')
        if not _finite(auto.get('amount')):
            _fail('bad_value', 'parameters', pid, f'auto 的 amount 必须是有限数字（现在是 {_show(auto.get("amount"))}）')
        if not _safe_integer(auto.get('seed')):
            _fail('bad_value', 'parameters', pid, f'auto 的 seed 必须是整数（现在是 {_show(auto.get("seed"))}）')

    parts = {part['id']: part for part in doc['parts']}
    for index, keyform in enumerate(doc.get('keyforms', ())):
        label = f'第 {index + 1} 项'
        if not isinstance(keyform, Mapping):
            _fail('bad_format', 'keyforms', label, '每一项都必须是对象')
        _check_finite(keyform, 'keyforms', label)
        _reference(keyform, 'param', known['parameters'], 'keyforms', label, '参数')
        target = _text(keyform, 'target', 'keyforms', label)
        kind, _colon, name = target.partition(':')
        if kind not in ('part', 'bone'):
            _fail('bad_value', 'keyforms', label, f'target 必须是 "part:零件" 或 "bone:骨骼"（现在是 {_show(target)}）')
        if name not in known[kind + 's']:
            _fail('bad_reference', 'keyforms', label, f'target 指向不存在的{"零件" if kind == "part" else "骨骼"} {name}')
        cols, rows = warp_grid(parts[name]) if kind == 'part' else (0, 0)
        steps = keyform.get('at')
        if not isinstance(steps, list) or not steps or not all(isinstance(step, Mapping) for step in steps):
            _fail('bad_value', 'keyforms', label, 'at 必须是至少一项的列表，每一项是一档')
        values = [step.get('value') for step in steps]
        if not all(_finite(value) for value in values) or any(a >= b for a, b in zip(values, values[1:])):
            _fail('bad_value', 'keyforms', label, f'at 各档的 value 必须从小到大（现在是 {_show(values)}）')
        for step in steps:
            for field in KEYFORM_NUMBERS:
                if field in step and not _finite(step[field]):
                    _fail('bad_value', 'keyforms', label, f'{field} 必须是有限数字（现在是 {_show(step[field])}）')
            if kind == 'bone' and ('warp' in step or 'opacity' in step):
                _fail('bad_value', 'keyforms', label, '骨骼没有 warp 和 opacity')
            if step.get('opacity', 1) < 0:
                _fail('bad_value', 'keyforms', label, f'opacity 不能是负的（现在是 {_show(step["opacity"])}）')
            if 'warp' in step:
                _numbers(step['warp'], 2 * (cols + 1) * (rows + 1), 'keyforms', label, f'warp（{cols} × {rows} 格）')

    for item in doc.get('expressions', ()):
        eid = item['id']
        _text(item, 'name', 'expressions', eid)
        params = item.get('params')
        if not isinstance(params, Mapping):
            _fail('bad_value', 'expressions', eid, 'params 必须是 {参数: 值}')
        for name, value in params.items():
            if name not in known['parameters']:
                _fail('bad_reference', 'expressions', eid, f'params 指向不存在的参数 {_show(name)}')
            if not _finite(value):
                _fail('bad_value', 'expressions', eid, f'参数 {name} 的值必须是有限数字（现在是 {_show(value)}）')


def _check_animations(doc):
    for item in doc.get('animations', ()):
        aid = item['id']
        _text(item, 'name', 'animations', aid)
        if not _finite(item.get('duration_ms')) or item['duration_ms'] < 0:
            _fail('bad_value', 'animations', aid, f'duration_ms 必须是不小于 0 的有限数字（现在是 {_show(item.get("duration_ms"))}）')
        tracks = item.get('tracks')
        if not isinstance(tracks, Mapping):
            _fail('bad_value', 'animations', aid, 'tracks 必须是 {通道: 关键帧列表}')
        for channel, keys in tracks.items():
            if channel_parts(channel) is None:
                _fail('bad_value', 'animations', aid, f'不认识的通道 {_show(channel)}')
            if not isinstance(keys, list) or not all(
                    isinstance(key, list) and len(key) == 3 and _finite(key[0]) and _finite(key[1])
                    and isinstance(key[2], str) and easing.is_valid(key[2]) for key in keys):
                _fail('bad_value', 'animations', aid, f'通道 {channel} 的每个关键帧必须是 [毫秒, 值, 曲线]，曲线要用程序已有的名字')
            if any(a[0] >= b[0] for a, b in zip(keys, keys[1:])):
                _fail('bad_value', 'animations', aid, f'通道 {channel} 的关键帧时间必须从早到晚，不能重复')


def canonical_bytes(data: Mapping) -> bytes:
    """Sorted keys, no spaces, UTF-8; the bytes that are hashed and stored."""
    try:
        text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise PuppetDocumentError('bad_value', f'木偶文档不能写成 JSON：{exc}') from exc
    return text.encode('utf-8')


def digest(data: Mapping) -> str:
    return hashlib.sha256(canonical_bytes(data)).hexdigest()


def revision(doc_sha: str) -> str:
    return doc_sha[:16]


def new_document(*, puppet_id: str, name: str, width: int, height: int,
                 texture_sha: str, margin: float = 0.25) -> dict:
    """One picture as one part, with ``margin`` of the canvas as free room on every side of the stage."""
    pad_x, pad_y = round(width * margin), round(height * margin)
    return validate({
        'format': FORMAT, 'version': VERSION, 'id': puppet_id, 'name': name,
        'canvas': {'width': width, 'height': height},
        'stage': {'x': -pad_x, 'y': -pad_y, 'width': width + 2 * pad_x, 'height': height + 2 * pad_y},
        'textures': [{'id': 't0', 'file': f'textures/{texture_sha}.png', 'sha256': texture_sha,
                      'width': width, 'height': height}],
        'parts': [{'id': 'p0', 'name': name, 'texture': 't0', 'rect': [0, 0, width, height], 'origin': [0, 0],
                   'order': 0, 'visible': True, 'tags': []}],
        'meshes': [], 'pins': [], 'chains': [],
        'provenance': {'source': 'png'},
    })
