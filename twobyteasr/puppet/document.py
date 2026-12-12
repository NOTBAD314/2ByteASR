"""The ``.2bpuppet.json`` document, version 1: build, check, hash.

Coordinates are rest-pose canvas pixels, origin top left, y down.  Version 1
interprets ``format``, ``version``, ``id``, ``name``, ``canvas``, ``stage``,
``textures``, ``parts``, ``meshes``, ``pins`` and ``chains``; every other
top-level section (bones, parameters, physics, provenance, ...) is kept
exactly as given so later versions and the TypeScript engine can read it.
The full shape is in docs/exec-plans/active/2026-12-09-puppet-animation.md.

Sway chains are checked as the engine checks them at ``open`` (puppet/README.md,
``open``): ``kind`` ``pins`` or ``bones`` (a bones chain is not looked into);
a pins chain has 2 to ``MAX_CHAIN_NODES`` distinct pins of one mesh, the first
its root and the others ``position`` or ``bend`` pins; ``seed``, when given, a
whole number within ±(2^53 − 1); ``preset`` one of ``PRESET_IDS``; ``params``,
when given, an object of the fields in ``PARAM_RANGES`` / ``NESTED_PARAM_RANGES``
within their ranges. A pin is moved by at most one chain and a moved pin is no
chain's root. tests/test_puppet_engine_parity.py hands the same chains to the
engine, which must give the same verdict.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections.abc import Mapping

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
