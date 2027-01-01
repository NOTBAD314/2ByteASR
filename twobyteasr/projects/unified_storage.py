"""Single-file Studio checkpoints in the isolated editor.

Each frame has a sealed length header, a JSON directory and new zlib blocks.
The last SHA-256 binds header, payload and the previous frame. Every directory
is a complete index, so reopening never executes a command from a project.
Disk values are JSON only. A damaged tail is never silently treated as saved.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import marshal
import os
from pathlib import Path
import time
import zlib

from ..storage.temporary_file import sweep
from ..storage.studio_checkpoint import (FAMILY, MAGIC, NewerProject, _DIRECTORY, _HEADER, _JOURNAL, _LIMIT, _TOTAL,
                                         _check, _scan, _scan_tail, decode, extension_groups, unpack)


_LOG = logging.getLogger(__name__)
_CAPTIONS = 'caption_timeline'
_CUES = 128


@dataclass(frozen=True, slots=True)
class _Packed:
    data: bytes
    count: int
    digest: str
    documents: bool

    def thaw(self):
        import orjson
        return orjson.loads(unpack(self.data, self.count, self.digest))


class CueBlocks:
    """The frozen captions of one Rust ticket, still packed in their stored blocks."""
    __slots__ = ('blocks', 'sizes')

    def __init__(self, blocks, sizes):
        self.blocks, self.sizes = tuple(blocks), tuple(sizes)

    def __len__(self):
        return sum(self.sizes)

    def __iter__(self):
        for block in self.blocks:
            yield from block.thaw()


def read_ticket(raw, *, known=None):
    import orjson
    from .studio_revisions import DeferredJSON
    sparse = raw.startswith(b'2BYTET03')
    _check(raw.startswith(b'2BYTET02') or sparse and known is not None)
    end = 16 + int.from_bytes(raw[8:16], 'little')
    status, root, index, cues = orjson.loads(raw[end:])
    _check(len(index) == 3 and 'cues' not in root)
    pos = 16
    for name, size, count, digest, documents in index:
        _check(name in ('video_tracks', 'audio_tracks', 'edit_sequence') and name not in root)
        _check(type(size) is int and type(count) is int and type(documents) is bool
               and 0 < size <= _LIMIT and 0 < count <= _LIMIT and pos + size <= end)
        root[name] = DeferredJSON(_Packed(raw[pos:pos + size], count, digest, documents))
        pos += size
    blocks, sizes = [], []
    for size, count, digest, rows in cues:
        _check(type(size) is int and type(count) is int and type(rows) is int
               and 0 <= size <= _LIMIT and 0 < count <= _LIMIT and pos + size <= end
               and (rows == _CUES if len(blocks) < len(cues) - 1 else 0 < rows <= _CUES))
        if size:
            block = DeferredJSON(_Packed(raw[pos:pos + size], count, digest, False))
        else:
            _check(sparse and isinstance(digest, str) and digest in known)
            block, length = known[digest]
            _check(length == rows and block.source.count == count and block.source.digest == digest)
        blocks.append(block)
        sizes.append(rows)
        pos += size
    root['cues'] = CueBlocks(blocks, sizes)
    _check(pos == end)
    return status, root


def recover_copy(source, destination):
    """Explicitly recover the last complete checkpoint. Never modify the source."""
    from .studio_project import require_private_output, SubtitleProject
    source = require_private_output(Path(source))
    target = require_private_output(Path(destination))
    raw = source.read_bytes()
    _, _, _, end = _scan(raw, recover=True)
    prefix = raw[:end]
    SubtitleProject.from_dict(decode(prefix))
    _new_copy(target, prefix)
    return target


def _new_copy(target, content, *, publishing=False):
    """No replace, even when the destination appears during the write."""
    from .studio_project import _check_formal_outputs
    from ..storage.temporary_file import beside
    _check_formal_outputs(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = beside(target)
    try:
        with os.fdopen(fd, 'wb') as file:
            if file.write(content) != len(content):
                raise OSError('工程副本写入不完整')
            file.flush()
            started = time.perf_counter()
            os.fsync(file.fileno())
            sync = (time.perf_counter() - started) * 1000
        _check(Path(name).read_bytes() == content)
        if publishing:
            from .project_disk import before_replace
            before_replace(Path(name), target)
        if os.name == 'nt':
            os.rename(name, target)
        else:
            os.link(name, target)
        return sync
    finally:
        Path(name).unlink(missing_ok=True)


def save_compatible_copy(source, destination):
    """Export the committed checkpoint as schema-1 JSON with inline ASR data."""
    from .studio_project import (_check_formal_outputs, _clip_documents, _journal_in,
                                 SubtitleProject, require_private_output)
    source = require_private_output(Path(source))
    target = require_private_output(Path(destination))
    _check(target.suffix.lower() == '.2byteproj')
    _check_formal_outputs(target)
    if target.exists():
        raise FileExistsError(target)
    raw = source.read_bytes()
    groups = {}
    if raw.startswith(MAGIC):
        payload = decode(raw, extensions=groups)
    else:
        from .recognition_evidence_store import restore
        from .project_compatibility import check_evidence
        payload = json.loads(raw)
        check_evidence(payload)
        payload = restore(payload, source)
    # The legacy writer reconstructs only fields on SubtitleProject. A JSON
    # copy with extra root keys would look correct up to its first old save.
    if groups or not isinstance(payload, dict) or payload.keys() - SubtitleProject.__dataclass_fields__.keys():
        raise ValueError('工程包含旧版不能保留的扩展，未生成兼容副本。请保留完整的 2.0 工程。')
    from .project_compatibility import check_disk_fields
    check_disk_fields(payload)
    SubtitleProject.from_dict(payload)
    _clip_documents('export_for_save', payload, target, lambda: _journal_in(payload))
    raw = json.dumps(payload, allow_nan=False, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    _new_copy(target, raw + b'\n')
    return target


class _Encoder:
    def __init__(self, known):
        self.known = known
        self.blocks = {}
        self.data = bytearray()
        self.reused = 0
        self.total = 0

    def put(self, value):
        import orjson
        from .studio_revisions import DeferredJSON
        packed = None
        if isinstance(value, DeferredJSON) and isinstance(value.source, _Packed):
            key, count, packed = value.source.digest, value.source.count, value.source.data
        else:
            try:
                raw = orjson.dumps(value, option=orjson.OPT_SORT_KEYS)
            except TypeError as error:
                # One odd value a job noted (a date, half an emoji) is no reason to save nothing. What an edit made is
                # compared with the writer all the same.
                from ..storage.atomic_files import plain_value
                changed = set()
                raw = orjson.dumps(plain_value(value, changed), option=orjson.OPT_SORT_KEYS)
                _LOG.warning('工程里有一项写不进 JSON，按能写的样子保存：%s（%s）', '、'.join(sorted(changed)) or 'text', error)
            key, count = sha256(raw).hexdigest(), len(raw)
        self.total += count
        _check(count <= _LIMIT and self.total <= _TOTAL)
        if key in self.known or key in self.blocks:
            self.reused += 1
        else:
            if packed is None:
                packed = zlib.compress(raw, 1)
            _check(len(packed) <= _LIMIT)
            # The chain protects the stored bytes. Verify that the same
            # reader can recover the original JSON before acknowledging.
            unpack(packed, count, key)
            self.blocks[key] = (len(packed), count)
            self.data.extend(packed)
        return key

    def frame(self, index, previous):
        # Block offsets are prefix sums in insertion order.
        directory = json.dumps(dict(index, blocks=self.blocks), ensure_ascii=False,
                               allow_nan=False, separators=(',', ':')).encode('utf8')
        size = len(directory) + len(self.data)
        _check(len(directory) <= _DIRECTORY and size <= _TOTAL)
        header = _HEADER.pack(MAGIC, size, len(directory))
        digest = sha256(previous + header + directory)
        digest.update(self.data)
        return b''.join((header, directory, self.data, digest.digest()))


def _cue_blocks(cues):
    if isinstance(cues, CueBlocks):
        return cues.blocks
    return [cues[i:i + _CUES] for i in range(0, len(cues), _CUES)]


def _index(encoder, root, revision, stamp, recovery):
    from .document_read import field_map, thawed_fields
    from .studio_revisions import FrozenMap, thaw_json
    from . import project_fields
    from .unified_projection import _digest, _entries, said_of_captions
    put = encoder.put
    proof = root['persistence_sha256']
    fields = {name: put(value) for name, value in root.items()
              if name not in ('cues', 'persistence_sha256', 'media_pool')}
    fields['media_pool'] = put(project_fields.with_observed_media(root['media_pool'], thaw_json(revision.media_pool)))
    fields['updated_at'] = put(revision.updated_at)
    if recovery is not None:
        fields['autosave'] = put(recovery)
    for name in ('asr_evidence', 'edit_history', 'original_outputs'):
        key = proof[name]
        if key in encoder.known:
            encoder.total += encoder.known[key][2]
            encoder.reused += 1
        else:
            _check(put(thaw_json(getattr(revision, name))) == key)
        fields[name] = key
    data = dict(head=stamp.head, revision=stamp.revision, project_id=revision.project_id, fields=fields,
                count=len(root['cues']), cues=[put(block) for block in _cue_blocks(root['cues'])])
    summary = {name: root[name] for name in ('media', 'project_id', 'schema_version', 'created_at')}
    summary.update(cues=data['count'], updated_at=revision.updated_at)
    for name in ('studio_state', 'generation_metadata'):
        source = field_map(getattr(revision, name))
        entries = _entries(source)
        if name == 'studio_state':
            graph = entries.pop(_JOURNAL, None)
            entries.pop('review_risks', None)
            if graph is not None:
                parts = _entries(graph)
                nodes = _entries(parts.pop('nodes'))
                _history_blocks(encoder, stamp.session, data, parts, nodes)
        summary_keys = (('project_name', 'project_name_automatic', 'project_name_origin')
                        if name == 'studio_state' else ('timeline_recognition',))
        summary[name] = {key: thaw_json(entries[key]) for key in summary_keys if key in entries}
        if name == 'studio_state' and 'portable_archive_v1' in entries:
            archive = thaw_json(entries['portable_archive_v1'])
            if isinstance(archive, dict):
                summary[name]['portable_archive_v1'] = {k: archive[k] for k in ('version', 'location') if k in archive}
        if name == 'generation_metadata':
            timeline = summary[name].get('timeline_recognition')
            if isinstance(timeline, dict):
                summary[name]['timeline_recognition'] = {k: timeline[k] for k in
                    ('source_project_id', 'source_project_path') if k in timeline}
        formal = {k for k in entries if project_fields.formal(name, k)}
        # The writer counts the caption receipts without the notes of a move, so their block has a name of its own.
        blocks = {**proof[name], **getattr(stamp.session, '_saved_caption_receipts', {}).get(proof[name].get(_CAPTIONS), {})}
        known = {k: blocks[k] for k in formal if blocks[k] in encoder.known}
        encoder.total += sum(encoder.known[key][2] for key in known.values())
        encoder.reused += len(known)
        known.update(_owned_blocks(encoder, stamp.session, name, {k: entries[k] for k in entries.keys() - formal}))
        todo = entries.keys() - known.keys()
        checked = {}
        if name == 'studio_state' and _CAPTIONS in todo and _CAPTIONS in formal:
            value = stamp.session._verifier.take_captions(proof[name][_CAPTIONS])
            if value is not None:               # read and compared with the writer a moment ago
                checked[_CAPTIONS] = value
        values = (thawed_fields(source, only=todo - checked.keys()) if isinstance(source, FrozenMap)
                  else {k: entries[k] for k in todo - checked.keys()})
        values.update(checked)
        for key, value in values.items():
            block = put(value)
            if key == _CAPTIONS and key in formal:
                counted = proof[name][key]
                _check(key in checked or _digest(said_of_captions(value)) == counted)
                stamp.session._saved_caption_receipts = {counted: {key: block}}
            elif key in formal:
                _check(block == proof[name][key])
            known[key] = block
        data[name] = known
    _check(encoder.total <= _TOTAL)
    data['summary'] = summary
    return data


def _owned_blocks(encoder, session, group, entries):
    """What the editor owns has no digest from Rust. Recognition evidence can be large: write it
    out again only when the frozen entry is another one than at the last save."""
    from .recognition_evidence_store import EvidenceRef
    from .studio_revisions import FrozenBlob, FrozenMap, thaw_json
    memo = getattr(session, '_saved_owned_blocks', {})
    previous, updated, blocks = memo.get(group, {}), {}, {}
    for key, value in entries.items():
        old = previous.get(key)
        if old and old[0] is value and old[1] in encoder.known:
            blocks[key] = old[1]
            encoder.reused += 1
            encoder.total += encoder.known[old[1]][2]
        elif isinstance(value, (FrozenBlob, FrozenMap, EvidenceRef)):
            try:
                blocks[key] = encoder.put(thaw_json(value))
            except TypeError as error:
                # numpy's numbers are bytes by now. One of them in a note of the program is no reason to save nothing.
                from ..storage.atomic_files import plain_value
                raw = marshal.loads(value.data) if isinstance(value, FrozenBlob) else dict(value.items)
                blocks[key] = encoder.put(plain_value(raw, bare=True))
                _LOG.warning('程序自己记的一项有写不进工程的值，这个值留空：%s（%s）', key, error)
        else:
            continue
        updated[key] = value, blocks[key]
    session._saved_owned_blocks = {**memo, group: updated}
    return blocks


def _history_blocks(encoder, session, index, parts, nodes):
    """Reuse only immutable, verified node content. Stars and labels are editable."""
    from .studio_revisions import DeferredJSON, FrozenBlob, thaw_json
    from .unified_projection import _digest
    previous = getattr(session, '_saved_journal_blocks', {})
    updated = {}
    def block(group, key, value):
        signature = None
        if isinstance(value, FrozenBlob):
            signature = sha256(value.data).digest()
        elif isinstance(value, DeferredJSON) and not value.source.holder.deferred:
            header = {k: v for k, v in value.source.head().items() if k != 'delta'}
            signature = (_digest(header), value.source.holder.import_proof())
        old = previous.get((group, key))
        if signature is not None and old and old[0] == signature and old[1] in encoder.known:
            digest = old[1]
            encoder.reused += 1
            encoder.total += encoder.known[digest][2]
        else:
            digest = encoder.put(thaw_json(value))
        updated[group, key] = signature, digest
        return digest
    for group, entries in (('journal', parts), ('nodes', nodes)):
        index[group] = {key: block(group, key, value) for key, value in entries.items()}
    session._saved_journal_blocks = updated


def _keep_foreign(encoder, index, old, raw, blocks):
    """What a later version of the program put into the file stays in it, though this one cannot show it."""
    from .studio_revisions import DeferredJSON
    groups = extension_groups(old)
    fields = {name: key for name, key in old['fields'].items() if name not in index['fields'] and name != 'autosave'}
    if not groups and not fields:
        return

    def stay(key):
        start, size, count = blocks[key]
        return encoder.put(DeferredJSON(_Packed(raw[start:start + size], count, key, False)))
    index['fields'].update({name: stay(key) for name, key in fields.items()})
    index.update({name: {key: stay(value) for key, value in rows.items()} for name, rows in groups.items()})
    if groups:
        index['foreign'] = sorted(groups)


def _copy_extensions(encoder, index, packed):
    """Write only the opened version's extensions. Never borrow from the conflicting file."""
    from .studio_revisions import DeferredJSON
    groups = json.loads(packed)

    def put(value):
        # Opaque JSON may contain integers outside orjson's range.
        raw = json.dumps(value, allow_nan=False, separators=(',', ':')).encode()
        return encoder.put(DeferredJSON(_Packed(zlib.compress(raw, 1), len(raw), sha256(raw).hexdigest(), False)))

    for name, value in groups.pop('fields', {}).items():
        if name not in index['fields'] and name != 'autosave':
            index['fields'][name] = put(value)
    if groups:
        encoded = {name: {key: put(value) for key, value in rows.items()} for name, rows in groups.items()}
        _check(extension_groups(encoded) == encoded)
        index.update(encoded)
        index['foreign'] = sorted(groups)


def save_shutdown_recovery(background, path, session_id):
    """The final writer runs under the same save lock as regular recovery."""
    from types import SimpleNamespace
    from .studio_project import save_autosave_revision
    resolved = background.for_recovery()
    if path and resolved is not None:
        request = SimpleNamespace(kind='recovery', revision=resolved, path=path, session_id=session_id)
        return save(background, request, None)
    return save_autosave_revision(background.as_shown() if resolved is None else resolved, path, session_id=session_id)


@contextmanager
def _writer(path):
    """Never append through a link or a shared writable handle."""
    if os.name == 'nt':
        import ctypes
        import msvcrt
        from ctypes import wintypes
        create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
        create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        create.restype = wintypes.HANDLE
        # OPEN_EXISTING, reader sharing only. Hold through rollback or sync.
        # A virus scanner or a sync tool lets go soon: as patient as ``replace_atomic``.
        for attempt in range(7):
            handle = create(str(path), 0xc0000000, 1, None, 3, 0x00200000, None)
            if handle != ctypes.c_void_p(-1).value:
                break
            error = ctypes.get_last_error()
            if error not in (5, 32) or attempt == 6:
                raise ctypes.WinError(error)
            time.sleep(.01 * 2 ** attempt)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_RDWR)
        except BaseException:
            import _winapi
            _winapi.CloseHandle(handle)
            raise
    else:
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    with os.fdopen(fd, 'r+b', buffering=0) as file:
        if os.name != 'nt':
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stat = os.fstat(fd)
        _check(stat.st_nlink == 1 and os.path.samestat(stat, path.stat()))
        yield file


@dataclass(frozen=True)
class _Prefix:
    token: tuple
    raw: bytes
    digest: object
    directory: tuple | None


# Keep only a few recently used byte streams, never a live project or a
# writable view. A platform without a file ID and change clock rereads.
_CHUNK = 1 << 20
_CACHE_BYTES = 96 << 20
_prefixes = OrderedDict()
_cache_lock = Lock()


def _version(path, stream=None):
    from .project_recovery_inspection import _changed_at
    path = Path(path)
    st = path.stat()
    change = _changed_at(path, st)
    if stream is not None:
        from .project_disk import SaveConflictError
        opened = os.fstat(stream.fileno())
        if (not os.path.samestat(st, opened)
                or (st.st_size, st.st_mtime_ns) != (opened.st_size, opened.st_mtime_ns)
                or os.name != 'nt' and st.st_ctime_ns != opened.st_ctime_ns):
            raise SaveConflictError('打开的工程与磁盘路径不一致，未采用本次内容')
    if not st.st_ino or not change or st.st_nlink != 1 or path.is_symlink():
        return None
    return os.path.normcase(str(path.resolve())), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, change


def _cached(token):
    if token is None:
        return None
    with _cache_lock:
        item = _prefixes.get(token[0])
        return item if item and item.token == token else None


def _remember(token, raw, digest, directory=None):
    if token is None or len(raw) > _CACHE_BYTES // 2 or token[3] != len(raw):
        return
    with _cache_lock:
        _prefixes[token[0]] = _Prefix(token, raw, digest, directory)
        _prefixes.move_to_end(token[0])
        while len(_prefixes) > 4 or sum(len(p.raw) for p in _prefixes.values()) > _CACHE_BYTES:
            _prefixes.popitem(last=False)


def _verify_prefix(stream, path, prefix):
    from .project_disk import SaveConflictError
    cached = _cached(_version(path, stream))
    if cached is not None and cached.raw is prefix:
        # The exclusively opened file has the same identity and change
        # clock as the validated bytes, and this exact object is immutable.
        stream.seek(len(prefix))
        return cached.digest.copy()
    digest = sha256()
    for offset in range(0, len(prefix), _CHUNK):
        expected = memoryview(prefix)[offset:offset+_CHUNK]
        chunk = stream.read(len(expected))
        if chunk != expected:
            raise SaveConflictError('工程已更改，无法追加保存')
        digest.update(chunk)
    return digest


def _append(path, prefix, suffix, publication=None, *, directory=None):
    from .project_disk import SaveConflictError
    from .project_read_cache import identity
    with _writer(path) as stream:
        if publication is not None:
            publication.check()
        before = os.fstat(stream.fileno())
        if before.st_size != len(prefix):
            raise SaveConflictError('工程已更改，无法追加保存')
        digest = _verify_prefix(stream, path, prefix)
        digest.update(suffix)
        try:
            if stream.write(suffix) != len(suffix):
                raise OSError('工程写入不完整')
            started = time.perf_counter()
            os.fsync(stream.fileno())
            elapsed = (time.perf_counter() - started) * 1000
            stream.seek(len(prefix))
            _check(stream.read() == suffix)
            # Capture under our writer lock. Never associate these bytes
            # with a replacement that arrived after the handle was closed.
            written = _version(path, stream)
        except BaseException:
            stream.truncate(len(prefix))
            os.fsync(stream.fileno())
            if os.name == 'nt':
                import ctypes
                import msvcrt
                kernel = ctypes.WinDLL('kernel32', use_last_error=True)
                handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
                stamp = ctypes.c_ulonglong(before.st_mtime_ns // 100 + 116444736000000000)
                if not kernel.SetFileTime(handle, None, None, ctypes.byref(stamp)):
                    raise ctypes.WinError(ctypes.get_last_error())
            else:
                os.utime(stream.fileno(), ns=(before.st_atime_ns, before.st_mtime_ns))
            raise
    if publication is not None:
        incoming = identity(path)
        _check(incoming[1:4] == (before.st_dev, before.st_ino, len(prefix) + len(suffix)))
        if incoming[-1] != digest.hexdigest():
            raise SaveConflictError('工程已被其他程序更改，未接收保存回执')
        publication.incoming = incoming
    if written and len(prefix) + len(suffix) <= _CACHE_BYTES // 2:
        _remember(written, prefix + suffix, digest, directory)
    return elapsed


def ahead(project, backup):
    """Whether ``backup`` is this very file some saves later. A sync tool that puts an old copy back leaves it so."""
    return project.startswith(MAGIC) and len(backup) > len(project) and backup.startswith(project)


def newer_backup(path):
    """The previous save beside ``path`` when it is newer than ``path`` itself, or None."""
    from .studio_project import project_backup_path
    try:
        backup = project_backup_path(path)
        if backup.stat().st_size > Path(path).stat().st_size and ahead(Path(path).read_bytes(), backup.read_bytes()):
            return backup
    except OSError:
        pass
    return None


def missing_seal_tail(target, written, files, seal):
    """A torn checksum can be proved ours. Never replace an edited payload or a newer format."""
    if not seal:
        return False
    raw = _saved(target)  # propagates NewerProject even for a changed magic
    if not raw:
        return False
    try:
        _scan(raw)
    except NewerProject:
        raise
    except (ValueError, RecursionError):
        missing = written[0][3] - len(raw)
        if (files[1:] != written[1:] or files[0][:3] != written[0][:3]
                or not 0 < missing <= len(seal)):
            return False
        try:
            _, _, digest, _ = _scan(raw + seal[-missing:])
        except NewerProject:
            raise
        except (ValueError, RecursionError):
            return False
        return digest == seal
    return False


def _saved(path):
    """The bytes of a save of ours, b'' of any other file. Read as patiently as it is written: a scanner that lets
    nobody read lets go soon."""
    for attempt in range(7):
        try:
            token = _version(path)
            cached = _cached(token)
            if cached is not None:
                return cached.raw
            with Path(path).open('rb') as file:
                opened = _version(path, file)
                magic = file.read(len(MAGIC))
                if magic != MAGIC and magic.startswith(FAMILY) and magic[len(FAMILY):].isdigit():
                    raise NewerProject
                if magic != MAGIC:
                    return b''
                digest = sha256(magic)
                parts = [magic]
                while chunk := file.read(_CHUNK):
                    digest.update(chunk)
                    parts.append(chunk)
                raw = b''.join(parts)
                if _version(path, file) != opened:
                    from .project_disk import SaveConflictError
                    raise SaveConflictError('读取时工程已改变，未采用本次内容')
                if opened is not None:
                    _remember(opened, raw, digest)
                return raw
        except PermissionError:
            if attempt == 6:
                raise
            time.sleep(.01 * 2 ** attempt)


def _preserve_divergent(backup, data):
    if not data:
        return
    from .studio_project import require_private_output
    # An archive backup shares the parent project's evidence and clip folders.
    # Keep its established suffix so recovery still resolves those attachments.
    archived = backup.parent.name == 'backup' and backup.name.endswith('.previous.2byteproj')
    suffix = '.previous.2byteproj' if archived else '.2byteproj'
    dest = require_private_output(backup.with_name('preserved-' + sha256(data).hexdigest() + suffix))
    if not dest.exists():
        _new_copy(dest, data)
    if dest.is_symlink() or dest.read_bytes() != data or backup.read_bytes() != data:
        raise OSError('独立备份发生变化，未轮替')


def _backup(target, prefix):
    from .studio_project import project_backup_path, _atomic_json_blob_write
    backup = project_backup_path(target)
    # A previous independent copy usually lacks just the last frame.
    if backup.is_file() and backup.stat().st_nlink == 1:
        old = _saved(backup)
        if old and prefix.startswith(old):
            if len(prefix) != len(old):
                _append(backup, old, prefix[len(old):])
            return
        if not ahead(prefix, old):
            # Divergent branch, including a legacy JSON save. Never rotate its
            # only bytes out of existence before the new frame is durable.
            _preserve_divergent(backup, old or backup.read_bytes())
        else:
            from uuid import uuid4
            os.rename(backup, backup.with_name(f'{backup.name}.newer-{uuid4().hex}'))
    _atomic_json_blob_write(backup, [prefix])


def save(background, request, publication):
    from .studio_project import _autosave_path_for_identity, _autosaves_on_this_computer, _local_autosaves
    try:
        return _save(background, request, publication)
    except OSError as error:
        # Beside the project a recovery point shares that disk's fate: full, read-only or gone.
        if request.kind != 'recovery' or _autosave_path_for_identity('', request.path, None).parent == _local_autosaves():
            raise
        _LOG.warning('工程旁边写不进恢复点，改写在本机：%s', error)
        with _autosaves_on_this_computer():
            return _save(background, request, publication)


def _save(background, request, publication):
    from .studio_project import (_atomic_json_blob_write, _autosave_target, _check_formal_outputs,
                                 _clip_documents, _discard_autosave_overlay, _remember_generation,
                                 _saving_formal, _utc_now)
    from .document_read import field_map, thawed_fields
    from .studio_revisions import DeferredJSON, FrozenMap
    from .media_graph_integrity import graph_integrity, sealed_integrity
    started = time.perf_counter()
    target = Path(request.path)
    if request.kind == 'formal':
        from .project_disk import path_key, SaveConflictError
        if publication.key != path_key(target):
            raise SaveConflictError('工程与保存凭据的路径不一致')
        publication.check()
    root = background.ticket._data  # Already verified by BackgroundRevision.resolve().
    revision = request.revision
    recovery = None
    if request.kind == 'recovery':
        from .project_recovery_inspection import signature
        from .studio_project import _verify_autosave
        target, newer, files = _autosave_target(revision.project_id, request.path, None,
                                                 request.session_id, revision.generation)

        def verify_target():
            _verify_autosave(target, files)

        verify_target()
        if newer:
            return target, dict(materialize_ms=0, serialize_ms=0, persist_ms=0, fsync_ms=0)
        recovery = dict(saved_at=_utc_now(), project_path=str(Path(request.path).resolve()),
                        session_id=request.session_id, generation=revision.generation,
                        media_graph_integrity=(sealed_integrity(root) if 'graph' in root['persistence_sha256']
                                               else graph_integrity(root)))
    _check_formal_outputs(target)
    state = field_map(revision.studio_state)
    journal = (dict(state.items).get(_JOURNAL) if isinstance(state, FrozenMap)
               else lambda: thawed_fields(state, only={_JOURNAL}).get(_JOURNAL))
    video = root['video_tracks']
    if isinstance(video, DeferredJSON):
        video = video.thaw() if video.source.documents else []
    _clip_documents('export_for_save', dict(video_tracks=video,
                    studio_state=thawed_fields(state, only={'nestedSequences', 'codeClips'})), target, journal)
    materialized = time.perf_counter()
    prefix = b''
    sweep(target.parent)
    exclusive = recovery is None and getattr(publication, 'exclusive', False)
    if not exclusive and target.is_file():
        prefix = _saved(target)
    old, known, previous = None, {}, bytes(32)
    if prefix:
        try:
            cached = _cached(_version(target))
            scanned = cached.directory if cached is not None and cached.raw is prefix else None
            old, known, previous, _ = scanned or _scan(prefix)
            old_blocks = known
        except NewerProject:
            raise
        except (ValueError, RecursionError) as error:
            if recovery is None:
                from .project_disk import SaveConflictError
                raise SaveConflictError(f'磁盘上的工程文件读不出来，没有写进去：{error}') from error
            prefix = b''                    # our own recovery point went bad: write all of it again
    if prefix:
        _check(old.get('project_id') == revision.project_id)
        whole = prefix
        # Bound stale frames. Old files with other hard links always get
        # a new inode rather than altering a linked backup or source copy.
        if (len(prefix) > max(8 << 20, old['live_bytes'] * 2) or target.stat().st_nlink != 1):
            prefix, known, previous = b'', {}, bytes(32)
    encoder = _Encoder(known)
    index = _index(encoder, root, revision, background.stamp, recovery)
    if old is not None:
        _keep_foreign(encoder, index, old, whole, old_blocks)
    elif background.extensions:
        _copy_extensions(encoder, index, background.extensions)
    active = set(index['cues'])
    for group in ('fields', 'studio_state', 'generation_metadata', 'journal', 'nodes', *index.get('foreign', ())):
        active.update(index.get(group, {}).values())
    index['live_bytes'] = sum(known[key][1] if key in known else encoder.blocks[key][0] for key in active)
    frame = encoder.frame(index, previous)
    directory = _scan_tail(frame, previous, known, len(prefix)) if prefix else None
    encoded = time.perf_counter()
    if recovery is not None:
        verify_target()
    if prefix:
        if recovery is None:
            publication.check()
            try:
                _backup(target, prefix)
            except OSError as error:            # held or read-only: the save itself does not wait for it
                _LOG.warning('上一次的备份写不进去，工程照常保存：%s', error)
        backup_done = time.perf_counter()
        sync = _append(target, prefix, frame, publication if recovery is None else None, directory=directory)
        phases = dict(persist_ms=(time.perf_counter()-encoded)*1000, fsync_ms=sync,
                      bytes_written=len(frame), backup_ms=(backup_done-encoded)*1000)
    elif exclusive:
        sync = _new_copy(target, frame, publishing=True)
        phases = dict(persist_ms=(time.perf_counter()-encoded)*1000, fsync_ms=sync, bytes_written=len(frame))
    elif recovery is None:
        with _saving_formal(target):
            if thawed_fields(state, only={'portable_archive_v1'}).get('portable_archive_v1'):
                phases = _atomic_json_blob_write(target, [frame], independent_previous=True)
            else:
                phases = _atomic_json_blob_write(target, [frame])
    elif files[0][1] is None:
        # A sync can populate a previously empty slot during staging.
        sync = _new_copy(target, frame)
        phases = dict(persist_ms=(time.perf_counter()-encoded)*1000, fsync_ms=sync, bytes_written=len(frame))
    else:
        phases = _atomic_json_blob_write(target, [frame], verify_target=verify_target)
    if recovery is not None:
        if signature(target)[1:] != files[1:]:
            raise OSError('恢复附件在保存时发生变化，已保留')
        _discard_autosave_overlay(target)
        from .studio_project import remember_checkpoint_sources
        remember_checkpoint_sources(target)
        if request.session_id:
            _remember_generation(target, revision.generation, seal=bytes(frame[-32:]))
    from .version_service import after_save
    after_save(request.path, prefix, frame, recovery is not None)
    phases.update(materialize_ms=(materialized-started)*1000, serialize_ms=(encoded-materialized)*1000,
                  pieces_encoded=len(encoder.blocks), pieces_reused=encoder.reused,
                  checkpoint=not prefix, saved_revision=background.stamp.revision)
    return target, phases
