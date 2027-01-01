"""Team exchange on top of the portable bundle inventory.

A new assignment seals one base. Returning a received project keeps the same
base, even after saving, closing and reopening Studio. The local outgoing
receipt is the authority for a merge. A ZIP checksum alone cannot establish
authorship or common ancestry.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
import zipfile
import zlib

from . import portable_bundle as bundle, portable_project as portable
from .semantic_merge import MergePlan, editable, payload
from ..storage.portable_transfer import CHANGED, checksum, file_stamp

HEADER = 'handoff.json'
ANCESTOR = 'ancestor.json'
BRIEF = 'assignment.json'
_EXTRA = {HEADER, ANCESTOR, BRIEF}
_HASH = re.compile('[0-9a-f]{64}')


def _bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf8')


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _label(value, *, optional=False):
    if not isinstance(value, str) or (not optional and not value.strip()) or len(value) > 16384:
        raise ValueError('成员、任务或备注格式不正确')
    return value


@dataclass(frozen=True)
class Assignment:
    owner: str
    start_ms: int | None = None
    end_ms: int | None = None
    checklist: tuple[str, ...] = ()
    notes: str = ''

    def __post_init__(self):
        _label(self.owner)
        _label(self.notes, optional=True)
        if self.start_ms is not None or self.end_ms is not None:
            if (type(self.start_ms) is not int or type(self.end_ms) is not int
                    or not 0 <= self.start_ms < self.end_ms):
                raise ValueError('请检查分工区间的起止时间')
        if not isinstance(self.checklist, (tuple, list)):
            raise ValueError('待校对清单格式不正确')
        object.__setattr__(self, 'checklist', tuple(_label(item) for item in self.checklist))


@dataclass(frozen=True)
class Handoff:
    base_revision: str
    ancestor: dict
    member: str
    assignments: tuple[Assignment, ...]
    mode: str
    manifest: dict
    project_path: Path | None = None
    local_id: str = ''

    @property
    def origin_id(self):
        return self.ancestor['project_id']

    @property
    def origin_member(self):
        return self.ancestor['member']


def _base(data, owner, member):
    # All file fields here already use W14's checked, host-independent names.
    return dict(project_id=owner, exchange_id=uuid4().hex, member=member,
                updated_at=data['updated_at'], fields=editable(data),
                assets={a['asset_id']: a['canonical_source'] for a in data['media_pool']},
                media=data['media']['path'])


def _check_base(ancestor, revision):
    if not isinstance(revision, str) or not _HASH.fullmatch(revision) or _digest(_bytes(ancestor)) != revision:
        raise ValueError('共同祖先摘要不一致')
    if not isinstance(ancestor, dict) or set(ancestor) != {
            'project_id', 'member', 'exchange_id', 'updated_at', 'fields', 'assets', 'media'}:
        raise ValueError('共同祖先记录不完整')
    for key in ('member', 'project_id', 'updated_at', 'exchange_id'):
        _label(ancestor[key])
    fields = ancestor['fields']
    if editable(fields) != fields:
        raise ValueError('共同祖先含有未知字段')
    for name in [*ancestor['assets'].values(), ancestor['media']]:
        if name and (not portable.NAME.fullmatch(name) or Path(name).suffix not in portable.MEDIA):
            raise ValueError('共同祖先引用了未知素材')
    for obj, key, kind in portable.path_fields(dict(fields, media={}, media_pool=[])):
        if not bundle._allowed(obj[key]) or Path(obj[key]).suffix not in portable.PATH_KINDS[kind]:
            raise ValueError('共同祖先文件引用无效')


def _read(open_member, sizes, name, limit):
    if not 0 < sizes.get(name, 0) <= limit:
        raise ValueError(f'交接包成员缺少或超过限制 {name}')
    with open_member(name) as handle:
        raw = handle.read(limit + 1)
    if len(raw) != sizes[name]:
        raise ValueError('交接包长度错误')
    return raw


def _decode(raw):
    return json.loads(raw, object_pairs_hook=bundle._unique)


def _receive(source, stage=None):
    if source.is_dir():
        raise ValueError('请选择交接包文件')
    try:
        with bundle._members(source, extra=_EXTRA, deflated={bundle.PROJECT, ANCESTOR}) as (sizes, read):
            header = _decode(_read(read, sizes, HEADER, 4096))
            if (header.get('format') != '2bytehandoff' or type(header.get('version')) is not int
                    or header['version'] != 1 or set(header['sha256']) != {ANCESTOR, BRIEF, bundle.MANIFEST}):
                raise ValueError('无法识别交接包版本')
            metadata = {}
            for name, limit in ((ANCESTOR, bundle._MAX_DOCUMENT), (BRIEF, bundle._MAX_MANIFEST),
                                (bundle.MANIFEST, bundle._MAX_MANIFEST)):
                raw = _read(read, sizes, name, limit)
                if _digest(raw) != header['sha256'][name]:
                    raise ValueError(f'交接包校验失败 {name}')
                if name != bundle.MANIFEST:
                    metadata[name] = _decode(raw)
            ancestor, brief = metadata[ANCESTOR], metadata[BRIEF]
            revision = header['sha256'][ANCESTOR]
            _check_base(ancestor, revision)
            member = _label(brief['member'])
            assignments = tuple(Assignment(**row) for row in brief['assignments'])
            internal = {k: v for k, v in sizes.items() if k not in _EXTRA}
            manifest, data = bundle._receive_members(internal, read, stage, copy_external=False)
            mode = brief['mode']
            if mode not in ('light', 'full') or mode == 'full' and manifest['external']:
                raise ValueError('交接包的素材模式与清单不一致')
            return Handoff(revision, ancestor, member, assignments, mode, manifest), data
    except (TypeError, KeyError, AttributeError, RecursionError, zlib.error) as exc:
        raise ValueError('交接包格式或内容损坏') from exc


def verify_handoff(path) -> Handoff:
    """Check all bytes, including the evidence attachments, without publishing files."""
    return _receive(bundle._local(path))[0]


def _sidecar(path):
    return path.with_name(path.name + '.handoff.json')


def _anchor(path, revision):
    if not _HASH.fullmatch(revision):
        raise ValueError('共同祖先摘要不正确')
    return bundle._local(path.parent / (path.name + '.handoffs') / (revision + '.json'))


def _local_record(path, limit):
    with bundle._open_file(path) as reader:
        value = reader.read(limit + 1)
    if len(value) > limit:
        raise ValueError('交接记录超过限制')
    return _decode(value)


def read_handoff(project_path) -> Handoff:
    """Read the receiving copy's base after a normal Studio save and reopen."""
    path = bundle._local(project_path)
    record = _local_record(_sidecar(path), bundle._MAX_DOCUMENT)
    _check_base(record['ancestor'], record['base_revision'])
    return Handoff(record['base_revision'], record['ancestor'], _label(record['member']),
                   tuple(Assignment(**row) for row in record['assignments']), record['mode'],
                   record['manifest'], path, _label(record['local_id']))


def bind_received_copy(incoming, path, local_id):
    """Follow Studio's explicit import-to-library copy without touching the project file."""
    path = bundle._local(path)
    if path == incoming.project_path and incoming.local_id == local_id:
        return
    record = _local_record(_sidecar(incoming.project_path), bundle._MAX_DOCUMENT)
    _check_base(record['ancestor'], incoming.base_revision)
    record['local_id'] = _label(local_id)
    destination = bundle._destination(_sidecar(path))
    with TemporaryDirectory(prefix='.handoff-', dir=destination.parent) as folder:
        stage = Path(folder) / 'record'
        stage.write_bytes(_bytes(record))
        bundle._publish(stage, destination)


def _source(project, project_path):
    if isinstance(project, (str, os.PathLike)):
        path = bundle._local(project)
        return path, bundle.read_bundle_source(path).to_dict()
    return (bundle._local(project_path) if project_path else None), payload(project)


def pack_handoff(project, destination, *, member: str, assignments=None, mode='light', previous=None,
                 project_path=None, fonts=(), proxies=None, include_proxies=False, path_map=None) -> Path:
    """Issue or return an assignment. For a received copy the base is found automatically.

    A detached, unsaved project may pass its eventual project_path for receipt storage.
    Otherwise retain verify_handoff(outgoing).base_revision and supply it when merging.
    """
    _label(member)
    if mode not in ('light', 'full'):
        raise ValueError('请选择轻包或完整包')
    path, data = _source(project, project_path)
    if previous is None and path and _sidecar(path).exists():
        previous = read_handoff(path)
    if previous is not None:
        _check_base(previous.ancestor, previous.base_revision)
        if previous.local_id != data['project_id']:
            raise ValueError('接收副本与交接记录不属于同一工程')
    if assignments is None:
        assignments = previous.assignments if previous else ()
    brief = _bytes(dict(member=member, assignments=[asdict(a) for a in assignments], mode=mode))
    target = bundle._destination(destination)
    with TemporaryDirectory(prefix='.handoff-', dir=target.parent) as folder:
        root = Path(folder)
        work = root / 'inventory'
        work.mkdir()
        manifest, blobs, versions, hashes = bundle._prepare(
            path or root / bundle.PROJECT, work, mode == 'full', include_proxies or bool(proxies),
            fonts, path_map, proxies or {}, snapshot=data)
        stored = _decode((work / bundle.PROJECT).read_bytes())
        ancestor = previous.ancestor if previous else _base(stored, data['project_id'], member)
        items = {ANCESTOR: _bytes(ancestor), BRIEF: brief, bundle.MANIFEST: _bytes(manifest)}
        header = dict(format='2bytehandoff', version=1, sha256={k: _digest(v) for k, v in items.items()})
        stage = root / 'exchange'
        with zipfile.ZipFile(stage, 'x', allowZip64=True) as archive:
            for name, original in blobs.items():
                row = manifest['files'][name]
                if name == bundle.PROJECT:
                    archive.writestr(name, original.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
                else:
                    with archive.open(name, 'w', force_zip64=True) as dest, bundle._open_file(original) as src:
                        bundle._copy(src, dest, name, row)
            for name, value in items.items():
                archive.writestr(name, value, compress_type=zipfile.ZIP_DEFLATED if name == ANCESTOR else zipfile.ZIP_STORED)
            archive.writestr(HEADER, _bytes(header))
        checked = verify_handoff(stage)
        for item, version in versions.items():
            if checksum(item, expected=version) != hashes[item]:
                raise ValueError(CHANGED)
        if path and not previous:
            anchor = bundle._destination(_anchor(path, checked.base_revision))
            record = _bytes(dict(project_id=data['project_id'], revision=checked.base_revision))
            with anchor.open('xb') as output:
                output.write(record)
        bundle._publish(stage, target)
    return target


def unpack_handoff(path, new_folder, *, media_roots=(), current=None, available_fonts=None) -> Handoff:
    """Receive into a new folder. Search only supplied roots and current project sources."""
    source, target = bundle._local(path), bundle._destination(new_folder)
    roots = [media_roots] if isinstance(media_roots, (str, os.PathLike)) else list(media_roots)
    if current is not None:
        local = payload(current)
        candidates = (obj[key] for obj, key, kind in portable.path_fields(local)
                      if kind in ('素材', 'BGM', '视频', '音频', '图片', '音效'))
        roots = list(dict.fromkeys(p for p in candidates if p and Path(p).is_file())) + roots
    with TemporaryDirectory(prefix='.receive-', dir=target.parent) as folder:
        stage = Path(folder) / 'received'
        stage.mkdir()
        info, data = _receive(source, stage)
        matches = bundle.match_media(info.manifest['external'], roots)
        bundle._finish(stage, target, data, sys.platform, available_fonts, linked=matches, preserve_fonts=True)
        record = dict(base_revision=info.base_revision, ancestor=info.ancestor, member=info.member,
                      assignments=[asdict(a) for a in info.assignments], mode=info.mode,
                      manifest=info.manifest, local_id=data['project_id'])
        _sidecar(stage / bundle.PROJECT).write_bytes(_bytes(record))
        bundle._publish(stage, target)
    return read_handoff(target / bundle.PROJECT)


def _rebind(data, names):
    captured = bundle._capture_receipts(data)
    for obj, key, _ in list(portable.path_fields(data)):
        if obj[key] in names:
            obj[key] = names[obj[key]]
    bundle._restore_receipts(data, captured)


def _preserve_pins(before, after):
    """Omitting an unlicensed font from the return does not unpin the original."""
    if isinstance(before, dict) and isinstance(after, dict):
        if before.get('font_family') == after.get('font_family') and before.get('font_file') and not after.get('font_file'):
            for key in ('font_file', 'font_face_index'):
                if key in before:
                    after[key] = before[key]
        for key in before.keys() & after.keys():
            if isinstance(before[key], (list, dict)):
                _preserve_pins(before[key], after[key])
    elif isinstance(before, list) and isinstance(after, list):
        by_id = {row['id']: row for row in before if isinstance(row, dict) and 'id' in row}
        for row in after:
            if isinstance(row, dict) and row.get('id') in by_id:
                _preserve_pins(by_id[row['id']], row)


def _same_attachments(local, base, remote, names, remote_paths):
    # Aliases, including paths to files in a received folder, are machine-local.
    # Content names in the guarded ancestor never authorize a read on this host.
    by_hash = {}
    for obj, key, kind in portable.path_fields(local):
        if kind in ('素材', '代理', '缓存'):
            continue
        try:
            path = bundle._local(obj[key])
            by_hash[checksum(path, expected=file_stamp(path))] = obj[key]
        except (ValueError, OSError):
            continue
    for obj, key, _ in portable.path_fields(base):
        match = portable.NAME.fullmatch(obj[key])
        if match and match[1] in by_hash:
            names[obj[key]] = by_hash[match[1]]
    for obj, key, _ in portable.path_fields(remote):
        match = portable.NAME.fullmatch(Path(obj[key]).name)
        if match and match[1] in by_hash:
            remote_paths[obj[key]] = by_hash[match[1]]


def merge_handoff(ours, incoming: Handoff, *, project_path=None, expected_revision=None) -> MergePlan:
    """Compare a verified, received package against a *local* issuance record."""
    path, local = _source(ours, project_path)
    _check_base(incoming.ancestor, incoming.base_revision)
    if local['project_id'] != incoming.origin_id:
        raise ValueError('交接包来自另一份母工程')
    if expected_revision is None and path:
        record = _local_record(_anchor(path, incoming.base_revision), 4096)
        if record.get('project_id') == local['project_id']:
            expected_revision = record.get('revision')
    if not expected_revision or expected_revision != incoming.base_revision:
        raise ValueError('找不到本机核对过的共同祖先，请选择原发件包')
    if not incoming.project_path:
        raise ValueError('请先校验并解包到独立目录')
    remote = bundle.read_bundle_source(incoming.project_path).to_dict()
    if remote['project_id'] != incoming.local_id:
        raise ValueError('接收工程身份已改变')
    base = deepcopy(incoming.ancestor['fields'])
    base.update(updated_at=incoming.ancestor['updated_at'], media=dict(path=incoming.ancestor['media']),
                media_pool=[dict(asset_id=key, canonical_source=name)
                            for key, name in incoming.ancestor['assets'].items()])
    # A change of machine, drive or file name is not an editorial change.
    # Reject same-ID source replacement rather than assigning edits to unrelated frames.
    original = incoming.ancestor['assets']
    local_assets = {a['asset_id']: a['canonical_source'] for a in local['media_pool']}
    names, remote_paths = {}, {}
    checked = {}
    for asset in remote['media_pool']:
        key, name = asset['asset_id'], asset['canonical_source']
        if key not in local_assets:
            continue
        local_name = local_assets[key]
        if not name and not local_name:
            continue
        for location in (name, local_name):
            if location not in checked:
                source = bundle._local(location)
                checked[location] = checksum(source, expected=file_stamp(source))
        marker = portable.NAME.fullmatch(original.get(key, ''))
        if checked[name] != checked[local_name] or marker and marker[1] != checked[name]:
            raise ValueError('同一素材编号的内容已变化，请核对原片')
        if key in original:
            names[original[key]] = local_name
        remote_paths[name] = local_name
    _same_attachments(local, base, remote, names, remote_paths)
    _rebind(base, names)
    _rebind(remote, remote_paths)
    for key in ('styles', 'cues', 'style_recipes'):
        _preserve_pins(base[key], remote[key])
    return MergePlan(base, local, remote)
