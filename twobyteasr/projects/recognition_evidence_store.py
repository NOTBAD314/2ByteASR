"""Immutable recognition evidence shared by a project and its adjacent backups."""
import gzip
from dataclasses import dataclass
import hashlib
import json
import logging
import marshal
import os
import re
import time
import uuid
import zlib
from pathlib import Path

from ..storage import atomic_files
from ..storage.temporary_file import beside


KEY = 'recognition_evidence_files'
FIELDS = frozenset(('speaker_recovery', 'speech_coverage', 'independent_asr_runs',
                    'transcript_acceptance', 'segmentation_source_spans'))
MIN_BYTES = 65536
# What a cut-off or overwritten attachment raises while it is read.
DAMAGED = (EOFError, zlib.error, gzip.BadGzipFile, ValueError)


from functools import lru_cache


@lru_cache(maxsize=128)
def _verify_existing(path,digest,length,identity):
    h = hashlib.sha256()
    count = 0
    with gzip.open(path,'rb') as stream:
        while chunk := stream.read(512*1024):
            count += len(chunk)
            if count>length:
                raise ValueError('已有识别证据大小不符，工程未覆盖')
            h.update(chunk)
    if count!=length or h.hexdigest()!=digest:
        raise ValueError('已有识别证据损坏，工程未覆盖')


def encoded(value):
    try:
        import orjson
        return orjson.dumps(value)
    except (ImportError, TypeError):
        return json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8','whole-characters')


def _keep_damaged(path):
    """Move an unreadable attachment aside; its exact content is about to be written again."""
    aside = path.with_name(f'{path.name}.damaged-{time.strftime("%Y%m%d-%H%M%S")}')
    atomic_files.replace_atomic(path, aside)         # the copy for this computer may still be reading it
    _record('project.evidence_rewritten', path, aside=aside.name)


def _record(event, path, **fields):
    try:
        from ..diagnostics.event_log import emit
        emit(event, attachment=Path(path).name, **fields)
    except Exception:  # noqa: BLE001 - logging never blocks a save or an open
        pass


def write_blob(folder, value):
    from ..diagnostics.save_trace import phase
    with phase('evidence.encode'):
        raw = encoded(value)
    return _write_encoded(folder, raw)


def _write_encoded(folder, raw):
    from ..diagnostics.save_trace import phase
    if len(raw) < MIN_BYTES:
        return None
    digest = hashlib.sha256(raw).hexdigest()
    name = 'recognition_evidence.' + digest + '.json.gz'
    path = folder / name
    if path.is_symlink():
        raise ValueError('识别证据路径不能指向另一文件')
    if path.is_file():
        st=path.stat()
        try:
            with phase('evidence.verify'):
                _verify_existing(path,digest,len(raw),(st.st_ino,st.st_mtime_ns,st.st_size))
            return dict(file=name,bytes=len(raw),sha256=digest)
        except PermissionError:
            raise
        except DAMAGED:
            _keep_damaged(path)
    fd, temp = beside(path, '.evidence-')
    try:
        with os.fdopen(fd,'wb') as stream:
            with phase('evidence.gzip'):
                with gzip.GzipFile(filename='', fileobj=stream,mode='wb',compresslevel=1,mtime=0) as compressed:
                    compressed.write(raw)
            with phase('evidence.fsync'):
                stream.flush()
                os.fsync(stream.fileno())
        with phase('evidence.publish'):
            os.replace(temp,path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return dict(file=name,bytes=len(raw),sha256=digest)


def publish_staged(staging, path):
    """Put attachments written beside a staged copy where the final project looks for them.

    Call this before the project file itself is moved: a file that refers to an
    attachment nobody has cannot be opened (兔白处理, 1.2.3 and 1.3.0).
    """
    folder = evidence_folder(path)
    for blob in Path(staging).glob('recognition_evidence.*.json.gz'):
        final = folder / blob.name
        if final.is_file():
            if _holds_its_name(final):
                continue
            _keep_damaged(final)
        atomic_files.replace_atomic(blob, final)


def _holds_its_name(path):
    """Whether an attachment still has the content it is named after."""
    h = hashlib.sha256()
    try:
        with gzip.open(path, 'rb') as stream:
            while chunk := stream.read(512*1024):
                h.update(chunk)
    except DAMAGED:
        return False
    return path.name == f'recognition_evidence.{h.hexdigest()}.json.gz'


def _saved_copies(path, project_id):
    """Other complete saves of this project that may still hold its evidence, newest first."""
    from .studio_project import PROJECT_SUFFIX, studio_data_root
    path = Path(path)
    found = [path.with_name(path.name + '.bak'),
             path.parent / 'backup' / f'{path.stem}.previous{path.suffix}']
    name = str(project_id or '')
    if name and Path(name).name == name and name not in ('.', '..'):
        found += sorted((studio_data_root() / 'ai-repair' / name).glob('*/before' + PROJECT_SUFFIX), reverse=True)
    for copy in found:
        try:
            if copy.is_file() and copy != path:
                yield copy
        except OSError:
            continue


def recover_missing(path, project_id, refs):
    """Write lost attachments again from another save, only when the content is exactly the same."""
    path, missing = Path(path), dict(refs)
    for copy in _saved_copies(path, project_id):
        if not missing:
            break
        try:
            raw = copy.read_bytes()
            if raw.startswith(b'2BYTES'):
                from ..storage.studio_checkpoint import decode
                payload = decode(raw)
            else:
                payload = json.loads(raw)
            owner = payload.get('generation_metadata') or {}
            for field, ref in tuple(missing.items()):
                value = payload.get(field) if field == 'asr_evidence' else owner.get(field)
                if not value or hashlib.sha256(encoded(value)).hexdigest() != ref.get('sha256'):
                    continue
                write_blob(evidence_folder(path), value)
                del missing[field]
                _record('project.evidence_restored', ref['file'], field=field, source=copy.name)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return missing


_log = logging.getLogger(__name__)
KEPT_PROJECTS = 8
_OPEN_HERE: set[str] = set()


def _kept_root():
    from .studio_project import studio_data_root
    return studio_data_root() / 'evidence-kept'


def _intact(path, ref):
    try:
        st = path.stat()
        _verify_existing(path, ref['sha256'], ref['bytes'], (st.st_ino, st.st_mtime_ns, st.st_size))
        return True
    except (OSError, *DAMAGED):
        return False


def _kept_copy(ref):
    return next((path for path in _kept_root().glob('*/' + ref['file']) if _intact(path, ref)), None)


def _kept_name(project_id, pid=None):
    """One folder per program: the same project may be open in two, and closing one took the other's copy."""
    name = re.sub(r'[^0-9A-Za-z_-]', '_', str(project_id or ''))[:80]
    return name and f'{name}.{pid or os.getpid()}'


def _left_behind(folder):
    from ..storage.durable import _alive
    pid = folder.name.rpartition('.')[2]
    return folder.name not in _OPEN_HERE and not (pid.isdigit() and int(pid) != os.getpid() and _alive(int(pid)))


def keep_while_open(project):
    """For the editor only. The library, a check and an export read projects too; what they read is not kept."""
    # Also what the window has read by now: a closed project needs all of its files to open again.
    locations, refs = vars(project).pop('_attachments_at_open', None) or ({}, {})
    external = getattr(project, '_external_asr', None)
    if external:
        locations['asr_evidence'], refs['asr_evidence'] = external
    details = getattr(project, 'generation_metadata', None)
    if isinstance(details, EvidenceDirectory):
        for key, ref in details.refs.items():
            refs[key], locations[key] = ref, details.locations.get(key, details.folder)
    if refs:
        keep_here(project.project_id, locations, refs)


def let_go(project_id, project_path):
    """The project is closed: no copy of its words stays on this computer, unless a recovery point still needs it."""
    import shutil
    from .studio_project import recovery_points
    name = _kept_name(project_id)
    _OPEN_HERE.discard(name)
    if not name or recovery_points(project_id, project_path):
        return
    mine = _kept_root() / name
    if project_path and not _all_beside(mine, Path(project_path)):
        return
    for folder in (mine, *_kept_root().glob(_kept_name(project_id, '*'))):
        if folder == mine or _left_behind(folder):
            shutil.rmtree(folder, ignore_errors=True)


def _all_beside(folder, path):
    """Whether the project has its attachments beside it. One a clean-up tool took while the project was open is put
    back: the copy here may be the last one, and a project without it does not open again."""
    import shutil
    projects = None
    for kept in folder.glob('recognition_evidence.*.json.gz'):
        final = evidence_folder(path) / kept.name
        try:
            if final.is_file():
                continue
            if projects is None:
                projects = [path.read_bytes()] + [p.read_bytes() for p in (path.with_name(path.name + '.bak'),) if p.is_file()]
            if not any(kept.name.encode() in raw for raw in projects):
                continue                            # an earlier save's
            part = final.with_name(f'.evidence-{uuid.uuid4().hex}.tmp')
            shutil.copyfile(kept, part)
            os.replace(part, final)
        except OSError:
            return False                            # the drive is away: keep them
    return True


def keep_here(project_id, locations, refs):
    """The attachments of an open project on this computer too.

    Saving reads them again. A memory stick or a network drive that went away while a project was open took
    the autosave with it, although that is written to this computer. Never a hard link: what damages one name
    of a file damages the other."""
    import shutil
    import threading
    name = _kept_name(project_id)
    if not name:
        return
    _OPEN_HERE.add(name)
    folder, copies = _kept_root() / name, []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.utime(folder)
        for key, ref in refs.items():
            source, kept = field_path(locations[key], ref), folder / ref['file']
            if source.is_file() and not (kept.is_file() and kept.stat().st_size == source.stat().st_size):
                copies.append((source, kept, ref))
        # Left behind by a program that was killed.
        known = sorted((p for p in _kept_root().iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for old in known[KEPT_PROJECTS:]:
            if _left_behind(old):
                shutil.rmtree(old, ignore_errors=True)
    except OSError:
        _log.info('没有在本机另留识别证据', exc_info=True)

    def copy():
        for source, kept, ref in copies:
            part = kept.with_name(f'.{uuid.uuid4().hex}.tmp')
            try:
                shutil.copyfile(source, part)
                if _intact(part, ref):
                    os.replace(part, kept)
            except OSError:
                pass
            finally:
                part.unlink(missing_ok=True)
        if name not in _OPEN_HERE:              # closed again before the copy was ready
            shutil.rmtree(folder, ignore_errors=True)
    if copies:
        threading.Thread(target=copy, name='evidence-kept', daemon=True).start()


def _put_back(path, refs):
    """Missing attachments that were kept here, back beside the project."""
    import shutil
    for key, ref in tuple(refs.items()):
        kept = _kept_copy(ref)
        if kept is None:
            continue
        final = field_path(evidence_folder(path), ref)
        part = final.with_name(f'.evidence-{uuid.uuid4().hex}.tmp')
        try:
            shutil.copyfile(kept, part)
            os.replace(part, final)
            del refs[key]
        except (OSError, ValueError):
            part.unlink(missing_ok=True)
    return refs


def ensure_available(path, project_id, refs):
    missing = {key: ref for key, ref in refs.items()
               if not field_path(evidence_folder(path, ref), ref).is_file()}
    if missing and _put_back(path, missing) and recover_missing(path, project_id, missing):
        raise ValueError('工程缺少识别证据附件')


def evidence_folder(path, ref=None):
    """A rotated project shares its parent's blobs. Accept old local blobs per field."""
    path = Path(path)
    folder = path.parent
    if folder.name == 'backup' and path.name.endswith('.previous.2byteproj'):
        if ref is not None and not field_path(folder.parent, ref).is_file():
            return folder
        return folder.parent
    return folder


def externalize(payload, path):
    return _externalize(payload, lambda field, value: write_blob(evidence_folder(path), value))


def _legacy_spans(value, cues):
    from .source_span_repair import content
    spans = value.get('cues')
    return isinstance(spans, dict) and any(
        content(cue['text']) != content(''.join(str(p.get('raw_text', '')) for p in
            (spans.get(cue['id']) or {}).get('parts', ()) if isinstance(p, dict))) for cue in cues)


def _externalize(payload, publish):
    meta = dict(payload.get('generation_metadata') or {})
    refs = {}
    for field in ('asr_evidence', *sorted(FIELDS)):
        value = payload.get(field) if field=='asr_evidence' else meta.get(field)
        if not value:
            continue
        ref = publish(field, value)
        if ref is not None:
            refs[field] = ref
            if field=='speaker_recovery':
                ref['needs_confirmation'] = bool(value.get('needs_confirmation'))
            if field == 'speech_coverage':
                ref['legacy_gaps'] = any(g.get('reason')=='downstream_text_loss'
                    and g.get('comparison')!='text_and_source_identity' for g in value.get('gaps',()) if isinstance(g,dict))
            if field == 'segmentation_source_spans':
                ref['legacy_spans'] = _legacy_spans(value, payload['cues'])

            if field == 'asr_evidence':
                payload = dict(payload,asr_evidence={})
            else:
                meta.pop(field)
    if refs:
        return dict(payload,generation_metadata=meta,recognition_evidence_files=dict(version=1,fields=refs))
    return payload


def prepare_evidence(request):
    """Resident encoder job. No destination, file access or publication."""
    from ..diagnostics.save_trace import phase
    from .studio_revisions import thaw_json
    frozen, cues = request
    pending = {}

    def stage(key, value):
        raw = encoded(value)
        if len(raw) < MIN_BYTES:
            return None
        pending[key] = raw
        return {}  # migration flags now, digest/length/path only on publication

    with phase('project.evidence_thaw'):
        payload = {key: thaw_json(value) for key, value in frozen.items()}
    payload['cues'] = cues
    with phase('evidence.encode'):
        result = _externalize(payload, stage)
    result.pop('cues')
    return result, pending


def _reuse_evidence(cache, fields, cues, target):
    """Reuse only the exact immutable sources, with verified attachments."""
    from .studio_revisions import FrozenMap

    def unchanged(a, b):
        # The metadata directory is rebuilt when external references are
        # removed. Only the exact blob leaves are eligible for reuse.
        return a is b or (isinstance(a, FrozenMap) and isinstance(b, FrozenMap)
                          and len(a.items) == len(b.items)
                          and all(k == old and value is previous
                                  for (k, value), (old, previous) in zip(a.items, b.items)))

    memo = cache.published_evidence
    if not memo or not all(unchanged(memo[0][k], v) for k, v in fields.items()):
        return None
    reduced = marshal.loads(memo[1])
    folder = evidence_folder(target)
    try:
        for key, ref in reduced[KEY]['fields'].items():
            EvidenceRef(folder, encoded(ref)).publish(target)
            if key == 'segmentation_source_spans':
                # The legacy repair hint depends on current text and IDs,
                # even when the original recognition spans did not change.
                ref['legacy_spans'] = _legacy_spans(read_field(folder, ref), cues)
    except (OSError, *DAMAGED):
        # Missing or invalid: the standard publication path repairs the
        # attachment from the immutable source, or fails the entire save.
        return None
    return reduced


def externalize_in_encoder(frozen, cues, target, cache, *, allow_worker=True):
    """Do not send a caption root, mutable document or history on this wire."""
    from .studio_revisions import FrozenBlob, FrozenMap, thaw_json
    from ..diagnostics.save_trace import phase
    fields = {key: frozen.get(key) for key in ('generation_metadata', 'asr_evidence')}
    metadata = fields['generation_metadata']
    inline = ()
    if isinstance(metadata, FrozenMap):
        # Only these keys can ever become evidence files. Unrelated settings
        # may be scalars or maps, and must reflect the current save every time.
        fields['generation_metadata'] = FrozenMap(tuple((k, v) for k, v in metadata.items if k in FIELDS))
        inline = tuple((k, v) for k, v in metadata.items if k not in FIELDS)

    def with_inline(reduced):
        if inline:
            reduced['generation_metadata'].update({k: thaw_json(v) for k, v in inline})
        return reduced

    total = 0
    for value in fields.values():
        if isinstance(value, FrozenBlob):
            total += len(value.data)
        elif isinstance(value, FrozenMap) and all(isinstance(v, FrozenBlob) for _, v in value.items):
            total += sum(len(v.data) for _, v in value.items)
        else:
            return None
    if total < MIN_BYTES:
        return None
    with phase('project.evidence_reuse'):
        reused = _reuse_evidence(cache, fields, cues, target)
    if reused is not None:
        return with_inline(reused)
    worker = None
    if allow_worker and total >= 1024 * 1024:
        from ..system.resident_worker import persistence_worker
        worker = persistence_worker(wait=True)
    if worker is not None:
        with phase('project.evidence_prepare_worker'):
            answer = worker.call('twobyteasr.projects.recognition_evidence_store:prepare_evidence',
                                 (fields, cues), wait=True)
        if answer is None:
            return None
        reduced, blobs = answer
    elif total <= 64 * 1024**2:
        # Stay local below the IPC threshold, but retain exactly the same
        # verified manifest for the next compact save.
        reduced, blobs = prepare_evidence((fields, cues))
    else:
        return None  # Let the ordinary writer publish one large field at a time.
    # Disk errors must reach the save controller. Only a failed IPC/job
    # above can fall back to local encoding, before any files were written.
    with phase('project.evidence_externalize'):
        for field, data in blobs.items():
            ref = _write_encoded(evidence_folder(target), data)
            reduced[KEY]['fields'][field].update(ref)
    # One verified manifest per bounded formal text cache. Keep only
    # already-frozen byte buffers, never a caption root or a mutable tree.
    cache.published_evidence = None
    if blobs and total <= 64 * 1024**2:
        packed = marshal.dumps(reduced, 4)
        if len(packed) <= 1024**2:
            cache.published_evidence = (fields, packed)
    return with_inline(reduced)


def field_path(folder, ref):
    if not isinstance(ref,dict) or type(ref.get('bytes')) is not int or ref['bytes']<=0:
        raise ValueError('识别证据长度无效')
    digest = ref.get('sha256','')
    if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest) or ref.get('file') != 'recognition_evidence.'+digest+'.json.gz':
        raise ValueError('识别证据引用无效')
    path = folder / ref['file']
    if path.resolve().parent != folder.resolve():
        raise ValueError('识别证据不在工程目录')
    return path


def read_field(folder, ref):
    try:
        return _read_field(field_path(folder, ref), ref)
    except (OSError, ValueError):
        kept = _kept_copy(ref)
        if kept is None or kept.parent == Path(folder):
            raise
        return _read_field(kept, ref)


def _read_field(path, ref):
    digest = ref['sha256']
    try:
        with gzip.open(path,'rb') as stream:
            raw = stream.read(int(ref['bytes'])+1)
    except DAMAGED as exc:
        raise ValueError('识别证据附件损坏') from exc
    if len(raw) != ref['bytes'] or hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError('识别证据摘要不符')
    return json.loads(raw)


def read_or_recover(path, project_id, field, ref):
    """One attachment of the project at ``path``. A damaged one is written again from another save.

    Only reading shows the damage, and most readers of a project never need its attachments, so
    this is not part of ``ensure_available``.
    """
    try:
        return read_field(evidence_folder(path, ref), ref)
    except ValueError as damaged:
        if recover_missing(path, project_id, {field: ref}):
            from .studio_project import ProjectValidationError      # the window then looks for another save
            raise ProjectValidationError(str(damaged)) from damaged
    return read_field(evidence_folder(path, ref), ref)


def unreadable(path, project_id, refs):
    """The fields whose attachment is lost for good. OSError while another program holds one."""
    lost = []
    for field, ref in refs.items():
        try:
            ensure_available(path, project_id, {field: ref})
            read_or_recover(path, project_id, field, ref)
        except ValueError:
            lost.append(field)
    return lost


def _without_rows(value, key=''):
    """``value`` with nothing pointing at a recognition row. A caption's own word times stay, and count as its own."""
    if key == 'evidence_refs':
        return []
    if key == 'evidence_ref' and isinstance(value, str) and not value.startswith(('term:', 'realign:')):
        return ''
    if isinstance(value, dict):
        return {name: _without_rows(item, name) for name, item in value.items()}
    return [_without_rows(item) for item in value] if isinstance(value, list) else value


def _steps_without(delta, lost):
    """One step of the edit history, for a project without these attachments: it must still fit what it changes."""
    for path, *change in delta:
        if path[0] in lost or path[0] == 'generation_metadata' and path[1:2] and path[1] in lost or 'evidence_refs' in path:
            continue
        if 'asr_evidence' in lost and path[0] in ('cues', 'studio_state'):
            change = [[_without_rows(item, path[-1]) for item in part] if isinstance(part, list) else part for part in change]
        yield [path, *change]


def leave_out(payload, lost):
    """The saved project without these attachments: captions, times and word times stay, only the records are gone.

    A caption, its receipt or the caption a step of the edit history puts back may not name a row
    that is gone: the project would count as damaged, or the caption would lose its word times.
    """
    from .edit_journal import well_formed
    from .studio_revisions import EDIT_JOURNAL_KEY
    manifest = payload[KEY]
    payload = dict(payload, **{KEY: dict(manifest, fields={k: v for k, v in manifest['fields'].items() if k not in lost})})
    if not payload[KEY]['fields']:
        del payload[KEY]
    state = dict(payload.get('studio_state') or {})
    journal = state.pop(EDIT_JOURNAL_KEY, None)
    if 'asr_evidence' in lost:
        payload['cues'], state = _without_rows(payload['cues']), _without_rows(state)
    if well_formed(journal):
        # Resolve the compact records with their shared dictionary first.
        # A missing evidence block also affects old values inside undo steps.
        from .edit_journal import readable
        from .compact_history import is_packed
        journal = readable(journal)
        if any(is_packed(node['delta']) for node in journal['nodes'].values()):
            raise ValueError("无法核实压缩的历史记录，原工程未改动")
        journal = dict(journal, nodes={key: dict(node, delta=list(_steps_without(node['delta'], lost)))
                                       for key, node in journal['nodes'].items()})
    if journal is not None:
        state[EDIT_JOURNAL_KEY] = journal
    payload['studio_state'] = state
    return payload


def restore(payload,path):
    manifest = payload.pop(KEY,None)
    if manifest is None:
        return payload
    if manifest.get('version') != 1:
        raise ValueError('不支持的识别证据版本')
    ensure_available(path, payload.get('project_id'), manifest['fields'])
    for field,ref in manifest['fields'].items():
        if field not in FIELDS and field!='asr_evidence':
            raise ValueError('未知识别证据字段')
        owner = payload if field=='asr_evidence' else payload['generation_metadata']
        owner[field] = read_or_recover(path, payload.get('project_id'), field, ref)
    return payload

from collections.abc import MutableMapping


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """A content-addressed attachment, independent of a mutable directory."""
    folder: Path
    manifest: bytes
    origin: tuple | None = None

    def thaw(self):
        ref = json.loads(self.manifest)
        if self.origin and evidence_folder(self.origin[0], ref) == self.folder:
            return read_or_recover(*self.origin, ref)
        return read_field(self.folder, ref)

    def publish(self, target):
        """Verify the digest on disk, copying compressed bytes only for Save As."""
        import shutil
        ref = json.loads(self.manifest)
        source = field_path(self.folder, ref)
        folder = evidence_folder(target)
        final = field_path(folder, ref)
        if final.is_symlink():
            raise ValueError('识别证据路径不能指向另一文件')

        def verify(path):
            st = path.stat()
            _verify_existing(path, ref['sha256'], ref['bytes'], (st.st_ino, st.st_mtime_ns, st.st_size))

        damaged = False
        if final.exists():
            try:
                verify(final)
                return ref
            except PermissionError:
                raise
            except DAMAGED as error:
                damaged = True
                problem = error
        if damaged or not source.is_file() or not _intact(source, ref):
            kept = _kept_copy(ref)
            if damaged and kept is None:
                raise ValueError('识别证据附件损坏') from problem
            source = kept or source
            if damaged:
                _keep_damaged(final)
        fd, temp = beside(final, '.evidence-')
        try:
            with os.fdopen(fd, 'wb') as stream, source.open('rb') as original:
                shutil.copyfileobj(original, stream)
                stream.flush()
                os.fsync(stream.fileno())
            verify(Path(temp))
            os.replace(temp, final)
        finally:
            Path(temp).unlink(missing_ok=True)
        return ref


def verify_for_edit(project):
    """Validate external blocks without adopting or decoding unaffected metadata into the editor."""
    opened = vars(project).get('_attachments_at_open')
    if not opened:
        return
    locations, refs = opened
    meta = vars(project).get('generation_metadata')
    for field, ref in refs.items():
        location = locations[field]
        if _intact(field_path(location, ref), ref):
            continue
        if field == 'asr_evidence':
            source = vars(project).get('_attachment_source')
        else:
            origin = getattr(meta, 'origins', {}).get(field)
            source = origin[0] if origin else None
        if source is not None and location == evidence_folder(source, ref):
            read_or_recover(source, project.project_id, field, ref)
        else:
            read_field(location, ref)


def with_attachments(plain, attachments):
    if not attachments:
        return plain
    refs = {key: json.loads(item.manifest) for key, item in attachments.items()}
    locations = {key: item.folder for key, item in attachments.items()}
    origins = {key: item.origin for key, item in attachments.items() if item.origin}
    return EvidenceDirectory(plain, refs, next(iter(locations.values())), locations=locations, origins=origins)


class EvidenceDirectory(MutableMapping):
    """Keep each metadata section private to its project until a caller reads it."""
    def __init__(self, plain, refs, folder, *, locations=None, origins=None):
        self.plain, self.refs, self.folder = plain, dict(refs), folder
        self.locations = dict(locations or {})
        self.origins = dict(origins or {})

    def __getitem__(self,key):
        if key in self.refs:
            ref = self.refs[key]
            folder = self.locations.get(key, self.folder)
            origin = self.origins.get(key)
            if origin is not None and folder == evidence_folder(origin[0], ref):
                self.plain[key] = read_or_recover(*origin, ref)
            else:
                self.plain[key] = read_field(folder, ref)
            self.locations.pop(key, None)
            del self.refs[key]
        return self.plain[key]

    def __setitem__(self,key,value):
        self.refs.pop(key,None)
        self.plain[key] = value

    def __delitem__(self,key):
        if key in self.refs:
            del self.refs[key]
        else:
            del self.plain[key]

    def __contains__(self,key):
        return key in self.plain or key in self.refs

    def __len__(self):
        return len(self.plain)+len(self.refs)

    def __iter__(self):
        return iter(tuple(self.plain)+tuple(self.refs))

    def copy(self):
        return dict(self)

    def snapshot(self, clone):
        """Detach loaded data and lazy lookup state without opening attachments."""
        return EvidenceDirectory(clone(self.plain), self.refs, self.folder, locations=self.locations,
                                 origins=self.origins)

    def attachments(self):
        return {key: EvidenceRef(self.locations.get(key, self.folder), encoded(ref), self.origins.get(key))
                for key, ref in self.refs.items()}

    def restore_ref(self, key, ref, location):
        self.plain.pop(key, None)
        self.refs[key] = ref
        if location is None:
            self.locations.pop(key, None)
        else:
            self.locations[key] = location

    def __deepcopy__(self,memo):
        from copy import deepcopy
        return deepcopy(dict(self),memo)


def bind(project, manifest, path):
    refs = dict(manifest['fields'])
    if manifest.get('version')!=1 or not refs.keys() <= FIELDS|{'asr_evidence'}:
        raise ValueError('未知识别证据版本或字段')
    ensure_available(path, project.project_id, refs)
    locations = {key: evidence_folder(path, ref) for key, ref in refs.items()}
    project._attachments_at_open = dict(locations), dict(refs)
    if 'asr_evidence' in refs:
        project._external_asr = locations.pop('asr_evidence'), refs.pop('asr_evidence')
        project._attachment_source = path
    project.generation_metadata = EvidenceDirectory(project.generation_metadata, refs, evidence_folder(path),
                                                    locations=locations, origins={key: (path, project.project_id, key) for key in refs})
