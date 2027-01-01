"""Portable Studio hand-off, as a directory or a ZIP64 .2bytebundle.

Only pack projects you trust. Packing can read the local files the project names.
The recipient never needs the sender's drive letters, cache database or account.
A manifest checks integrity, not the identity of the sender.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import struct
import sys
from tempfile import TemporaryDirectory
import unicodedata
from uuid import uuid4
import zipfile

from . import portable_project as portable
from . import recognition_evidence_store as evidence
from .portable_inventory import Inventory
from .project_compatibility import check_disk_fields, verify_audio_survived
from .studio_project import SubtitleProject, require_private_output
from ..storage.portable_transfer import BLOCK, CHANGED, checksum, file_stamp, local_path, stamp

MANIFEST = 'manifest.json'
PROJECT = portable.PROJECT
OUTPUTS = PROJECT + portable.OUTPUTS
FONT_REPORT = 'font-map.json'
_EVIDENCE = re.compile(r'recognition_evidence\.[a-f0-9]{64}\.json\.gz')
_MAX_MANIFEST = 16 << 20
_MAX_DOCUMENT = 512 << 20
_MAX_ENTRIES = 100_000


def _local(path):
    return local_path(path, base=Path.cwd())


def _fold(value):
    return unicodedata.normalize('NFC', str(value)).casefold()


def _portable_path(value):
    text = str(value).replace('\\', '/')
    if not text or text.startswith('//') or '://' in text or '\0' in text:
        raise ValueError('只能重连本地文件')
    path = PureWindowsPath(text) if PureWindowsPath(text).drive else PurePosixPath(text)
    if (path.drive and not path.is_absolute()) or ':' in text[len(path.drive):]:
        raise ValueError('盘符路径不完整或包含数据流')
    return path


def _parts(path):
    return tuple(_fold(part) for part in path.parts)


def _case_match(base, tail):
    """On a case-sensitive disk allow a *unique* spelling, never guess a basename."""
    for part in tail:
        candidate = local_path(base / part)
        if not candidate.exists() and base.is_dir():
            matches = [p for p in base.iterdir() if _fold(p.name) == _fold(part)]
            if len(matches) > 1:
                raise ValueError(f'大小写或 Unicode 归一化后有重名，无法重连 {part}')
            if matches:
                candidate = local_path(matches[0])
        base = candidate
    return base


class _Locations:
    """Map only declared roots. 'D:/A' does not authorize 'D:/Another'."""

    def __init__(self, original, mapping):
        self.base = original.parent
        self.roots = {}
        for old, new in (mapping or {}).items():
            key = _portable_path(old)
            root = _local(new)
            if not key.is_absolute() or '..' in key.parts or not root.is_dir() or _parts(key) in self.roots:
                raise ValueError('路径映射必须是唯一的绝对目录和已挂载的本地目录')
            self.roots[_parts(key)] = root

    def resolve(self, value):
        path = _portable_path(value)
        parts = _parts(path)
        for prefix in sorted(self.roots, key=len, reverse=True):
            if parts[:len(prefix)] == prefix:
                tail = path.parts[len(prefix):]
                if '..' in tail:
                    raise ValueError('重连路径越过指定目录')
                return _case_match(self.roots[prefix], tail)
        if not path.is_absolute():
            return _case_match(self.base, path.parts)
        native = Path(str(path))
        if not native.is_absolute():
            raise ValueError(f'请用 path_map 指定 {path.anchor} 对应的本地目录')
        checked = local_path(native)
        if checked.exists():
            return checked
        return _case_match(Path(checked.anchor), checked.parts[1:])


def _snapshot(source):
    """Read committed data only. load_project may finish backups or repair blobs in place."""
    from .project_read_cache import read_payload
    from ..studio.document_client import DocumentClient, executable, native_file

    groups = {}
    native = native_file(source)
    with TemporaryDirectory(prefix='2byte-read-') if native else nullcontext() as folder:
        path = source
        if native:
            worker = executable()
            if not os.environ.get('TWOBYTE_DOCUMENT_EXE') and os.name != 'nt':
                worker = worker.with_suffix('')
            if not worker.is_file():
                raise FileNotFoundError(f'读取 2BYTED01 需要匹配的 Rust 工程核心 {worker}')
            path = Path(folder).resolve() / PROJECT
            with DocumentClient(source, exe=worker) as document:
                result = document.request('legacy', path=path)
                if not path.stat().st_size or path.stat().st_size != result['bytes']:
                    raise ValueError('Rust 工程快照不完整')
        data = read_payload(path, extensions=groups)
        check_disk_fields(data)
        if groups or data.keys() - SubtitleProject.__dataclass_fields__.keys() - {evidence.KEY}:
            raise ValueError('请先将恢复点或含扩展的工程另存为受支持的正式工程')
        for field, ref in data.pop(evidence.KEY, {}).get('fields', {}).items():
            item = evidence.field_path(path.parent, ref)
            if not item.exists():
                item = evidence.field_path(evidence.evidence_folder(source, ref), ref)
            before = file_stamp(item)
            owner = data if field == 'asr_evidence' else data.setdefault('generation_metadata', {})
            owner[field] = evidence._read_field(item, ref)
            if file_stamp(item) != before:
                raise ValueError(CHANGED)
    portable.bind_paths(data, source)
    return data


def read_bundle_source(project_path, *, path_map=None) -> SubtitleProject:
    """Load a detached .2byteproj without adopting attachments or modifying the original."""
    source = _local(project_path)
    before = file_stamp(source)
    digest = checksum(source, expected=before)
    data = _snapshot(source)
    if path_map:
        locations = _Locations(source, path_map)
        captured = _capture_receipts(data)
        for obj, key, _ in list(portable.path_fields(data)):
            obj[key] = str(locations.resolve(obj[key]))
        _restore_receipts(data, captured)
    if checksum(source, expected=before) != digest:
        raise ValueError(CHANGED)
    project = SubtitleProject.from_dict(data)
    verify_audio_survived(data, project)
    return project


def _stash(data):
    return ((data.get('studio_state') or {}).get('generated_edit_caption_stash') or {}).get('entries') or ()


def _receipts(data):
    """Only the timeline and set-aside receipts that follow a relocated source."""
    active = (data.get('studio_state') or {}).get('caption_timeline') or {}
    for kind, rows in (('live', (active.get('instances') or {}).items()),
                       ('stash', ((i, entry.get('receipt')) for i, entry in enumerate(_stash(data))))):
        for uid, receipt in rows:
            if not receipt:
                continue
            yield (kind, uid), receipt
            for i, span in enumerate(receipt.get('source_spans') or ()):
                for j, item in enumerate(span.get('instances') or ()):
                    yield (kind, uid, i, j), item


def _media_paths(data):
    paths = {a['asset_id']: a['canonical_source'] for a in data.get('media_pool', ())}
    paths[None] = data['media'].get('path', '')
    return paths


def _capture_receipts(data):
    # Inventory can change the first source spelling before it sees the
    # alignment aliases. Capture provenance before mapping or redaction.
    return _media_paths(data), {key: row.get('source_path') for key, row in _receipts(data)}


def _restore_receipts(data, captured):
    before, refs = captured
    exact, folded = {}, {}
    for uid, new in _media_paths(data).items():
        if before.get(uid) and new:
            old = before[uid].replace('\\', '/')
            exact[old] = new
            folded.setdefault(_fold(old), set()).add(new)
    for key, row in _receipts(data):
        old = refs.get(key)
        if isinstance(old, str) and old:
            old = old.replace('\\', '/')
            candidates = folded.get(_fold(old), ())
            # Never revive a retired external location by filename alone.
            row['source_path'] = exact.get(old) or (next(iter(candidates)) if len(candidates) == 1 else '')


def _keep_translation_locales(original, cleaned):
    """Inventory clears output destinations named target. A translation target is a locale."""
    from ..subtitle_rules.subtitle_translation import record_target

    def visit(before, after):
        if isinstance(before, dict) and isinstance(after, dict):
            for key, value in after.items():
                source = before.get(key)
                if key == 'target' and value == '' and isinstance(source, str) and source.strip():
                    if record_target(source):
                        after[key] = source
                elif isinstance(value, (dict, list)):
                    visit(source, value)
        elif isinstance(before, list) and isinstance(after, list):
            for source, item in zip(before, after):
                visit(source, item)

    visit(original['generation_metadata'].get('translation_records'),
          cleaned['generation_metadata'].get('translation_records'))
    for old, new in zip(_stash(original), _stash(cleaned)):
        visit(old.get('translation'), new.get('translation'))


class _BundleInventory(Inventory):
    """Apply host path mappings *after* checking source-side output collection identity."""

    def __init__(self, data, source, mapping, fonts):
        self.locations = _Locations(source, mapping)
        # Code film attachments are collected before regular media slots.
        code = data['studio_state'].get('codeClips') or {}
        for asset in data['media_pool']:
            if asset['asset_id'] in code and asset.get('canonical_source'):
                asset['canonical_source'] = str(self.locations.resolve(asset['canonical_source']))
        if isinstance(fonts, (str, os.PathLike)):
            fonts = (fonts,)
        approved = ({_local(p): h for p, h in fonts.items()} if isinstance(fonts, dict)
                    else {_local(p) for p in fonts})
        super().__init__(data, source, 'full', fonts=approved)
        _keep_translation_locales(data, self.data)
        for path in self.fonts - self.notices.keys():
            super().add_font({'font_file': str(path)}, 'font_file')
        if self.issues:
            raise ValueError('无法安全收集工程，请核对 ' + '、'.join(self.issues[:5]))

    def add(self, obj, key, kind, category, owner='', selected=True, detail=''):
        if obj.get(key) and kind != '字体文件':
            try:
                obj[key] = str(self.locations.resolve(obj[key]))
            except (ValueError, OSError):
                if category != 'cache':
                    raise
                obj[key] = ''
        return super().add(obj, key, kind, category, owner, selected, detail)

    def add_font(self, obj, key):
        if not self.fonts:
            obj[key] = ''
            return super().add_font(obj, key)
        try:
            obj[key] = str(self.locations.resolve(obj[key]))
        except (ValueError, OSError):
            obj[key] = ''
        super().add_font(obj, key)


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf8')


def _pin_fonts(plan):
    """Bind an approved file to a family-only style when the face is unambiguous."""
    from ..caption_style.font_metadata import read_faces

    faces = []
    for item in plan.items:
        if item.kind != '字体文件' or not item.stored:
            continue
        try:
            faces.extend((item.stored, face) for face in read_faces(str(item.path)))
        except (OSError, KeyError, struct.error, ValueError):
            continue
    for location, style in portable.records(plan.data):
        if (location not in (('styles',), ('cues', 'appearance_override'),
                             ('cues', 'appearance_override', 'translation', 'style'))
                or not style.get('font_family') or style.get('font_file')):
            continue
        family = _fold(style['font_family'])
        weight = style.get('font_weight') or (700 if style.get('bold') else 400)
        label = _fold(style.get('font_style_name', ''))
        matches = {(name, face.index) for name, face in faces
                   if family in map(_fold, (face.family, face.display_family, *face.aliases))
                   and weight == face.weight and (not label or label == _fold(face.style))}
        if len(matches) == 1:
            style['font_file'], style['font_face_index'] = matches.pop()


def _stream_bindings(plan, files, original):
    """The regular player verifies a path-dependent stream fingerprint after a move."""
    from ..media.media_availability import probe_sources
    from ..media.relocation_identity import FINGERPRINT_FIELDS, fingerprint_at_source

    for row in plan.items:
        if not row.selected or not row.path or not row.slot or row.slot[1] != 'canonical_source':
            continue
        asset = row.slot[0]
        expected = asset.get('fingerprint', '')
        if not re.fullmatch('[0-9a-f]{20}', expected):
            continue
        entry = files[row.stored]
        if 'stream' not in entry:
            result = probe_sources([row.path], timeout=8, decode=True)[str(row.path)]
            info = result.get('identity') or {}
            if result.get('status') != 'available' or not fingerprint_at_source(info, row.path):
                raise ValueError(f'无法核对素材流 {row.source}')
            entry['stream'] = {k: info[k] for k in FINGERPRINT_FIELDS if k not in ('size', 'mtime_ns')}
        version = plan.sources[row.path]
        meta = dict(entry['stream'], size=version[3], mtime_ns=version[4])
        if not any(fingerprint_at_source(meta, p) == expected
                   for p in (original[row.owner], row.path, row.path.resolve())):
            raise ValueError(f'素材与工程指纹不符，请先重新链接 {row.source}')


def _prepare(source, work, include_media, include_proxies, fonts, path_map, proxies, *, snapshot=None):
    from ..studio.portable_delivery import _copies

    if snapshot is None:
        version = file_stamp(source)
        sha = checksum(source, expected=version)
        data = read_bundle_source(source).to_dict()
    else:
        # A handoff can pin the current (including unsaved) Studio revision.
        # Never save over the user's project just to collect its attachments.
        from copy import deepcopy
        data = deepcopy(snapshot)
        sha = hashlib.sha256(_json(data)).hexdigest()
    captured = _capture_receipts(data)
    original = captured[0]
    if proxies and (not include_proxies or None in proxies or proxies.keys() - original.keys()):
        raise ValueError('请为当前工程中的素材指定代理')
    for asset in data['media_pool']:
        if asset['asset_id'] in proxies:
            proxy = _local(proxies[asset['asset_id']])
            if not file_stamp(proxy)[3] or proxy.suffix.lower() not in portable.VIDEO:
                raise ValueError('指定的代理文件无效')
            asset['video_metadata']['proxy_path'] = str(proxy)
    for obj, key, kind in list(portable.path_fields(data)):
        if kind == '缓存' or (kind == '代理' and not include_proxies):
            obj[key] = ''
    plan = _BundleInventory(data, source, path_map, fonts)
    hashes = {p: checksum(p, expected=v) for p, v in plan.sources.items()}
    if any(hashes[p] != h for p, h in plan.expected.items()):
        raise ValueError(CHANGED)
    blobs = _copies(plan, hashes)
    if plan.fonts:
        _pin_fonts(plan)
    files = {name: dict(sha256=hashes[p], bytes=plan.sources[p][3]) for name, p in blobs.items()}
    _stream_bindings(plan, files, original)
    data = plan.data
    _restore_receipts(data, captured)
    data['project_id'] = uuid4().hex
    marker = dict(version=1, files=dict(files), outputs=plan.outputs is not None)
    data['studio_state'][portable.KEY] = marker
    roles = {}
    for row in plan.items:
        if row.stored:
            roles.setdefault(row.stored, set()).add(row.kind)
    if any(obj[key] not in files for obj, key, _ in portable.path_fields(data)):
        raise ValueError('工程内仍有未收集的路径，无法交付')
    external = {}
    if not include_media:
        for name in list(blobs):
            if (portable.NAME.fullmatch(name) and Path(name).suffix in portable.MEDIA
                    and not roles[name].intersection({'代理', '嵌套画面', '蒙版'})):
                external[name] = files.pop(name)
                del blobs[name]
    if plan.outputs is not None:
        project = SubtitleProject.from_dict(data)
        book = dict(plan.outputs, source=portable.collection_identity(project))
        (work / OUTPUTS).write_bytes(_json(book))
        roles[OUTPUTS] = {'多成片设置'}
    data = evidence.externalize(data, work / PROJECT)
    for ref in data.get(evidence.KEY, {}).get('fields', {}).values():
        roles[ref['file']] = {'识别证据'}
    (work / PROJECT).write_bytes(_json(data))
    roles[PROJECT] = {'工程'}
    for p in work.iterdir():
        blobs[p.name] = p
        files[p.name] = dict(sha256=checksum(p), bytes=p.stat().st_size)
    manifest = dict(format='2bytebundle', version=1, project=PROJECT, source_sha256=sha,
                    files=files, external=external, roles={k: sorted(v) for k, v in roles.items()},
                    omitted=sorted({r.kind for r in plan.items if r.status in ('license', 'missing')}))
    if snapshot is None:
        plan.sources[source], hashes[source] = version, sha
    return manifest, blobs, plan.sources, hashes


def _copy(reader, writer, name, row):
    total = 0
    digest = hashlib.sha256()
    while chunk := reader.read(BLOCK):
        total += len(chunk)
        if total > row['bytes']:
            raise ValueError(f'文件大小超出清单 {name}')
        digest.update(chunk)
        if writer is not None:
            writer.write(chunk)
    if total != row['bytes'] or digest.hexdigest() != row['sha256']:
        raise ValueError(f'文件校验失败 {name}')


@contextmanager
def _open_file(path):
    before = file_stamp(path)
    with path.open('rb') as reader:
        if stamp(os.fstat(reader.fileno())) != before:
            raise ValueError(CHANGED)
        yield reader
        if stamp(os.fstat(reader.fileno())) != before or file_stamp(path) != before:
            raise ValueError(CHANGED)


def _write_new(root, name):
    path = local_path(root / name)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.open('xb')


def _destination(value):
    target = require_private_output(_local(value))
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _publish(stage, target):
    if _local(target).exists():
        raise FileExistsError(target)
    if os.name == 'nt':
        stage.rename(target)
    else:
        # Ordinary POSIX rename may replace a new file or empty directory.
        # Use exclusive renames for both so removable drives need no hard links.
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        old, new = os.fsencode(stage), os.fsencode(target)
        if sys.platform == 'darwin':
            rc = libc.renamex_np(old, new, 4)  # RENAME_EXCL
        elif hasattr(libc, 'renameat2'):
            rc = libc.renameat2(-100, old, -100, new, 1)  # AT_FDCWD, RENAME_NOREPLACE
        else:
            raise OSError('文件系统缺少不覆盖目标的发布操作')
        if rc:
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number), target)


def pack_bundle(project_path, bundle_path, *, archive=True, include_media=True, include_proxies=True,
                fonts=(), path_map=None, proxies=None) -> Path:
    """Write a new ZIP64 file or directory. Only explicitly approved font files travel.

    path_map maps sender roots to locally mounted directories. proxies maps asset IDs
    to optional local copies. Omitting media keeps its digests for exact relinking.
    """
    source = _local(project_path)
    target = _destination(bundle_path)
    with TemporaryDirectory(prefix='.bundle-', dir=target.parent) as folder:
        work = Path(folder) / 'work'
        work.mkdir()
        manifest, blobs, versions, hashes = _prepare(
            source, work, include_media, include_proxies, fonts, path_map, proxies or {})
        stage = work.parent / 'result'
        if not archive:
            stage.mkdir()
        with zipfile.ZipFile(stage, 'x') if archive else nullcontext() as out:
            for name, path in blobs.items():
                dest = out.open(name, 'w', force_zip64=True) if out else _write_new(stage, name)
                with dest, _open_file(path) as reader:
                    _copy(reader, dest, name, manifest['files'][name])
            if out:
                out.writestr(MANIFEST, _json(manifest))
            else:
                (stage / MANIFEST).write_bytes(_json(manifest))
        verify_bundle(stage)
        for path, version in versions.items():
            if checksum(path, expected=version) != hashes[path]:
                raise ValueError(CHANGED)
        _publish(stage, target)
    return target


def _allowed(name):
    blob = portable.NAME.fullmatch(name)
    return (name in (PROJECT, MANIFEST, OUTPUTS) or _EVIDENCE.fullmatch(name) or portable.SIDE.fullmatch(name)
            or blob and blob[2] in portable.ALLOWED)


def _entries(root, folder=None):
    for member in (folder or root).iterdir():
        path = local_path(member)
        name = path.relative_to(root).as_posix()
        if path.is_dir():
            if name not in {'paints', 'codeclips', 'puppets', 'puppets/textures', 'subtitles', 'licenses'}:
                raise ValueError('工程包含未知目录')
            yield from _entries(root, path)
        else:
            yield name, file_stamp(path)[3]


@contextmanager
def _members(path, *, extra=(), deflated=()):
    """Validate every member before writing even one. Never use extractall()."""
    names = {}

    def add(name, size):
        if (name not in extra and not _allowed(name)) or name in names or len(names) >= _MAX_ENTRIES:
            raise ValueError('非法、重复或数量超限的工程包成员')
        names[name] = size

    if path.is_dir():
        for name, size in _entries(path):
            add(name, size)
        yield names, lambda name: _open_file(path / name)
        return
    try:
        with _open_file(path) as stream, zipfile.ZipFile(stream) as archive:
            for row in archive.infolist():
                mode = row.external_attr >> 16
                compressed = (row.filename in deflated and row.compress_type == zipfile.ZIP_DEFLATED
                              and row.file_size <= _MAX_DOCUMENT)
                if (row.orig_filename != row.filename or stat.S_IFMT(mode) not in (0, stat.S_IFREG)
                        or row.flag_bits & 1 or row.external_attr & 0x400
                        or not compressed and (row.compress_type != zipfile.ZIP_STORED
                                               or row.file_size != row.compress_size)):
                    raise ValueError('仅支持普通、未加密、原样存储的工程包文件')
                add(row.filename, row.file_size)
            yield names, archive.open
    except (zipfile.BadZipFile, EOFError, NotImplementedError) as exc:
        raise ValueError('工程包 ZIP 结构或内容损坏') from exc


def _unique(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError('工程包内有重复字段')
    return out


def _manifest(sizes, open_member):
    if not 0 < sizes.get(MANIFEST, 0) <= _MAX_MANIFEST:
        raise ValueError('缺少清单或清单过大')
    with open_member(MANIFEST) as reader:
        manifest = json.loads(reader.read(_MAX_MANIFEST + 1), object_pairs_hook=_unique)
    if (not isinstance(manifest, dict) or manifest.get('format') != '2bytebundle'
            or type(manifest.get('version')) is not int or manifest['version'] != 1
            or not re.fullmatch('[0-9a-f]{64}', str(manifest.get('source_sha256')))
            or manifest.get('project') != PROJECT):
        raise ValueError('无法识别工程包版本')
    files, external = manifest.get('files'), manifest.get('external')
    if (not isinstance(files, dict) or not isinstance(external, dict)
            or files.keys() | {MANIFEST} != sizes.keys() or MANIFEST in files
            or not 0 < sizes.get(PROJECT, 0) <= _MAX_DOCUMENT or sizes.get(OUTPUTS, 0) > 128 << 20
            or files.keys() & external.keys() or len(files) + len(external) > _MAX_ENTRIES):
        raise ValueError('工程包与清单文件列表不一致')
    for name, row in {**files, **external}.items():
        if (not isinstance(row, dict) or type(row.get('bytes')) is not int or row['bytes'] <= 0
                or not re.fullmatch('[0-9a-f]{64}', str(row.get('sha256')))
                or name in files and row['bytes'] != sizes[name]):
            raise ValueError(f'清单校验信息不完整 {name}')
        if name in external and not (portable.NAME.fullmatch(name) and Path(name).suffix in portable.MEDIA):
            raise ValueError('仅允许按内容校验重连媒体')
    return manifest


def _references(data, manifest):
    check_disk_fields(data)
    state = data['studio_state']
    marker = state[portable.KEY]
    portable._shape(marker)
    if (marker.get('location') or marker.get('rebuild') or state.get('link_imports')
            or data.get('report_path') or data.get('original_outputs')
            or data.keys() - SubtitleProject.__dataclass_fields__.keys() - {evidence.KEY}):
        raise ValueError('工程包不可指定外部位置或未验证扩展')
    declared = dict(marker['files'])
    referenced = set()
    for obj, key, kind in portable.path_fields(data):
        referenced.add(obj[key])
        if obj[key] not in declared or Path(obj[key]).suffix not in portable.PATH_KINDS[kind]:
            raise ValueError(f'工程引用未通过清单验证 {key}')
    known = set(_media_paths(data).values()) & declared.keys()
    for _, row in _receipts(data):
        if row.get('source_path') and row['source_path'] not in known:
            raise ValueError('字幕来源不属于当前媒体')
    if manifest['external'].keys() - referenced:
        raise ValueError('工程包要求查找未引用的媒体')
    files = manifest['files']
    if marker.get('outputs'):
        declared[OUTPUTS] = files[OUTPUTS]
    for ref in data.get(evidence.KEY, {}).get('fields', {}).values():
        name = ref['file']
        if (not _EVIDENCE.fullmatch(name) or name != f"recognition_evidence.{ref['sha256']}.json.gz"
                or type(ref['bytes']) is not int or not 0 < ref['bytes'] <= _MAX_DOCUMENT):
            raise ValueError('识别证据引用无效')
        declared[name] = files[name]
    declared[PROJECT] = files[PROJECT]
    if declared != {**files, **manifest['external']}:
        raise ValueError('工程记录和文件清单不符')


def _check_evidence(data, open_member):
    # Inner digests cover the uncompressed evidence. The manifest seals the
    # outer gzip bytes. Verify both, including on a standalone integrity check.
    for ref in data.get(evidence.KEY, {}).get('fields', {}).values():
        try:
            with open_member(ref['file']) as stream, gzip.GzipFile(fileobj=stream) as raw:
                _copy(raw, None, ref['file'], ref)
        except evidence.DAMAGED as exc:
            raise ValueError('识别证据附件损坏') from exc


def _receive_members(sizes, open_member, stage=None, *, copy_external=True):
    from io import BytesIO

    manifest = _manifest(sizes, open_member)
    if stage:
        needed = sum(sizes.values())
        if copy_external:
            needed += sum(r['bytes'] for r in manifest['external'].values())
        if shutil.disk_usage(stage).free < needed:
            raise OSError('目标磁盘空间不足')
    document = BytesIO()
    for name, row in manifest['files'].items():
        dest = _write_new(stage, name) if stage else nullcontext(document if name == PROJECT else None)
        with dest as writer, open_member(name) as reader:
            _copy(reader, writer, name, row)
    raw = (stage / PROJECT).read_bytes() if stage else document.getvalue()
    data = json.loads(raw, object_pairs_hook=_unique)
    _references(data, manifest)
    if stage is None:
        _check_evidence(data, open_member)
    return manifest, data


def _receive(bundle, stage=None):
    try:
        with _members(bundle) as (sizes, open_member):
            return _receive_members(sizes, open_member, stage)
    except (KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ValueError('工程包结构缺失或类型有误') from exc


def verify_bundle(bundle_path) -> dict:
    """Check the entire stored file set, declared references, sizes and SHA-256."""
    return _receive(_local(bundle_path))[0]


def _media_candidates(roots):
    if isinstance(roots, (str, os.PathLike)):
        roots = (roots,)
    for root in roots:
        source = _local(root)
        if source.is_file():
            yield source
            continue
        if not source.is_dir():
            raise FileNotFoundError(source)
        for folder, dirs, files in os.walk(source, followlinks=False):
            base = Path(folder)
            for name in list(dirs):
                try:
                    local_path(base / name)
                except (ValueError, OSError):
                    dirs.remove(name)
            for name in files:
                if Path(name).suffix.lower() in portable.MEDIA:
                    yield base / name


def match_media(external, roots):
    """Resolve declared content only, without copying or modifying local originals."""
    if not external:
        return {}
    matched = {}
    missing = {row['sha256']: name for name, row in external.items()}
    sizes = {r['bytes'] for r in external.values()}
    for path in _media_candidates(roots):
        try:
            before = file_stamp(path)
            if before[3] not in sizes or path.suffix.lower() not in portable.MEDIA:
                continue
            digest = checksum(path, expected=before)
        except (ValueError, OSError):
            continue
        name = missing.get(digest)
        if name:
            if before[3] != external[name]['bytes']:
                raise ValueError('素材长度与校验记录不符')
            matched[missing.pop(digest)] = path
            if not missing:
                return matched
    raise ValueError(f'未找到内容校验相符的媒体 {len(missing)} 项，请指定 media_roots')


def _relink(external, stage, roots):
    for name, path in match_media(external, roots).items():
        with _open_file(path) as reader, _write_new(stage, name) as writer:
            _copy(reader, writer, name, external[name])


_YAHEI = ('Microsoft YaHei UI', 'Microsoft YaHei', '微软雅黑', '微軟雅黑')
_HAN = ('Source Han Sans SC', 'Source Han Sans CN', '思源黑体', '思源黑體',
        'Source Han Sans SC Heavy', 'Source Han Sans CN Heavy', '思源黑体 Heavy')
_PINGFANG = ('PingFang SC', '苹方-简', '蘋方-簡')
_NOTO = ('Noto Sans CJK SC', 'Noto Sans SC', 'Noto Sans CJK')


def font_candidates(family, platform=None):
    """Equivalent CJK sans families, ordered for the receiving host."""
    platform = (platform or sys.platform).lower()
    group = next((names for names in (_YAHEI, _HAN, _PINGFANG, _NOTO)
                  if _fold(family) in map(_fold, names)), None)
    if not group:
        return (family,)
    if platform in ('mac', 'macos', 'darwin'):
        order = (_PINGFANG, _NOTO, _HAN, _YAHEI)
    elif platform.startswith('win'):
        order = (_YAHEI, _HAN, _NOTO, _PINGFANG)
    else:
        order = (_NOTO, _HAN, _PINGFANG, _YAHEI)
    return tuple(dict.fromkeys((family, *group, *(s for choices in order for s in choices))))


def _matching_face(stage, obj, file_key, family):
    from ..caption_style.font_metadata import _matches_family, read_faces

    try:
        pin = portable.NAME.fullmatch(obj[file_key])
        index = int(obj.get('font_face_index') or 0)
        if not pin or pin[2] not in portable.FONT or index < 0:
            return False
        face = read_faces(str(stage / obj[file_key]))[index]
        weight = int(obj.get('font_weight') or 0)
        label = obj.get('font_style_name') or ''
        return (_matches_family(face, family) and (not weight or face.weight == weight)
                and (not label or _fold(label) == _fold(face.style)))
    except (OSError, KeyError, TypeError, IndexError, ValueError, struct.error):
        return False


def _font_map(data, platform, available, stage):
    if available is None:
        from ..caption_style.font_metadata import local_faces
        available = (alias for face in local_faces()
                     for alias in (face.family, face.display_family, *face.aliases) if alias)
    installed = {_fold(value): value for value in available}
    substitutions = {}
    unresolved = {}
    invalid = set()
    for location, obj in portable.records(data):
        for key in portable.FONT_FAMILIES | {'name_font'}:
            family = obj.get(key)
            if not family or not isinstance(family, str):
                continue
            if key in ('font_family', 'fontFamily'):
                pin = next((k for k in ('font_file', 'fontFile', 'fontPath', 'font_path') if obj.get(k)), None)
                if pin:
                    if _matching_face(stage, obj, pin, family):
                        if location[:2] == ('cues', 'appearance_override') and pin == 'font_file':
                            # A family-only override would otherwise inherit the
                            # previous preset's weight and reject its own file.
                            obj.setdefault('font_weight', 0)
                            obj.setdefault('font_style_name', '')
                        continue
                    invalid.add(family)
                    obj[pin] = ''
                    if pin == 'font_file' or 'font_face_index' in obj:
                        obj['font_face_index'] = 0
            if _fold(family) in installed:
                continue
            candidates = font_candidates(family, platform)
            match = next((installed[_fold(c)] for c in candidates if _fold(c) in installed), None)
            if match:
                substitutions[family] = obj[key] = match
            else:
                unresolved[family] = candidates
    return dict(platform=platform, substitutions=substitutions, unresolved=unresolved, invalid_bindings=sorted(invalid),
                note='仅替换接收副本缺少的字体。请复核字宽、换行和位置。')


def _finish(stage, target, data, platform, available, *, linked=None, preserve_fonts=False):
    path = stage / PROJECT
    book = None
    if data['studio_state'][portable.KEY]['outputs']:
        from ..exports.output_collection import Collection
        raw = (stage / OUTPUTS).read_bytes()
        # Collection includes cue-level face paths in its identity. The sender
        # sealed these in portable spelling, before the reader rebound them.
        Collection.readonly(SubtitleProject.from_dict(data), raw)
        book = json.loads(raw)
    if preserve_fonts:
        # Font availability on a collaborator's machine is not a style edit.
        from copy import deepcopy
        report = _font_map(deepcopy(data), platform, available, stage)
        report['note'] = '仅列出本机的字体替代建议，未改变原稿字体。'
    else:
        report = _font_map(data, platform, available, stage)
    if linked:
        # Only match_media supplies these absolute paths. They are not members
        # of the receiving directory, even when it is later moved or copied.
        from ..media.relocation_identity import fingerprint_at_source
        captured = _capture_receipts(data)
        marker = data['studio_state'][portable.KEY]
        marker['location'] = str(target)
        for obj, key, _ in list(portable.path_fields(data)):
            name = obj[key]
            if name not in linked:
                continue
            source, row = linked[name], marker['files'][name]
            obj[key] = str(source)
            if row.get('stream') and key in ('canonical_source', 'path'):
                info = source.stat()
                obj['fingerprint'] = fingerprint_at_source(
                    dict(row['stream'], size=info.st_size, mtime_ns=info.st_mtime_ns), source)
                if not obj['fingerprint']:
                    raise ValueError('交接素材流信息不完整')
        for name in linked:
            del marker['files'][name]
        _restore_receipts(data, captured)
    # Independent extractions must not share a live evidence-keeper identity.
    data['project_id'] = uuid4().hex
    for key, row in _receipts(data):
        # Studio binds active top-level receipts itself; the other receipts
        # are not amongst its runtime path slots. They were verified above.
        if row.get('source_path') and (key[0] == 'stash' or len(key) > 2) and not Path(row['source_path']).is_absolute():
            row['source_path'] = str(target / row['source_path'])
    path.write_bytes(_json(data))
    updated = read_bundle_source(path)
    if any(asset.offline for asset in updated.media_pool):
        raise ValueError('工程内有离线素材')
    material = updated.to_dict()
    originals = set((linked or {}).values())
    for obj, key, _ in list(portable.path_fields(material)):
        value = Path(obj[key])
        if value in originals and value.is_file():
            continue
        if not value.is_relative_to(stage) or not value.is_file():
            raise ValueError(f'有未重连的工程引用 {key}')
        obj[key] = str(target / value.relative_to(stage))
    if book is not None:
        # Bind the final name, never the temporary staging location.
        material['studio_state'][portable.KEY]['location'] = str(target)
        receiver = SubtitleProject.from_dict(material)
        book['source'] = portable.collection_identity(receiver)
        raw = _json(book)
        Collection.readonly(receiver, raw)
        (stage / OUTPUTS).write_bytes(raw)
    (stage / FONT_REPORT).write_bytes(_json(report))


def unpack_bundle(bundle_path, new_folder, *, media_roots=(), available_fonts=None, platform=None) -> Path:
    """Verify and publish a new editable folder. Never overwrite a project or install fonts.

    When receiver fonts are known, equivalent missing families are substituted only
    in this copy. font-map.json records both substitutions and unresolved requests.
    """
    source = _local(bundle_path)
    if source.is_dir() and _local(new_folder).is_relative_to(source):
        raise ValueError('请在工程包之外解包')
    target = _destination(new_folder)
    with TemporaryDirectory(prefix='.unpack-', dir=target.parent) as folder:
        stage = Path(folder) / 'project'
        stage.mkdir()
        manifest, data = _receive(source, stage)
        _relink(manifest['external'], stage, media_roots)
        _finish(stage, target, data, platform or sys.platform, available_fonts)
        _publish(stage, target)
    return target / PROJECT


def main():
    import argparse

    parser = argparse.ArgumentParser(description='跨平台携带工程。只收集可信工程及可随附的字体，新建目标，不覆盖已有文件。')
    actions = parser.add_subparsers(dest='action', required=True)
    pack = actions.add_parser('pack', help='新建 .2bytebundle')
    pack.add_argument('project', type=Path)
    pack.add_argument('bundle', type=Path)
    pack.add_argument('--directory', action='store_true', help='按目录交付')
    pack.add_argument('--no-media', action='store_true', help='原片只记摘要，接收端要提供媒体目录')
    pack.add_argument('--no-proxies', action='store_true')
    pack.add_argument('--font', action='append', type=Path, default=[], help='确认获准携带的字体文件，可重复')
    pack.add_argument('--proxy', nargs=2, action='append', metavar=('ASSET_ID', 'FILE'))
    pack.add_argument('--map-root', nargs=2, action='append', metavar=('SENDER', 'LOCAL'))
    check = actions.add_parser('verify', help='核对清单和包内文件')
    check.add_argument('bundle', type=Path)
    unpack = actions.add_parser('unpack', help='解包至新目录并重连')
    unpack.add_argument('bundle', type=Path)
    unpack.add_argument('folder', type=Path)
    unpack.add_argument('--media-root', action='append', type=Path, default=[])
    args = parser.parse_args()
    try:
        if args.action == 'pack':
            print(pack_bundle(args.project, args.bundle, archive=not args.directory, fonts=args.font,
                              include_media=not args.no_media, include_proxies=not args.no_proxies,
                              path_map=_unique(args.map_root or []), proxies=_unique(args.proxy or [])))
        elif args.action == 'verify':
            manifest = verify_bundle(args.bundle)
            print(f"已核对 {len(manifest['files'])} 个随包文件，另有 {len(manifest['external'])} 份媒体需要重连")
        else:
            path = unpack_bundle(args.bundle, args.folder, media_roots=args.media_root)
            report = json.loads((path.parent / FONT_REPORT).read_bytes())
            print(path)
            if any(report[key] for key in ('substitutions', 'unresolved', 'invalid_bindings')):
                print(f'请复核代用字体和换行，详见 {path.parent / FONT_REPORT}')
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f'工程包操作失败，{exc}\n')


if __name__ == '__main__':
    main()
