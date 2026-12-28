"""Immutable recognition evidence shared by a project and its adjacent backups."""
import gzip
import hashlib
import json
import os
import re
import tempfile
import time
import zlib
from pathlib import Path

from ..storage.half_characters import AS_JSON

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
        return json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8',AS_JSON)


def _keep_damaged(path):
    """Move an unreadable attachment aside; its exact content is about to be written again."""
    aside = path.with_name(f'{path.name}.damaged-{time.strftime("%Y%m%d-%H%M%S")}')
    os.replace(path, aside)
    _record('project.evidence_rewritten', path, aside=aside.name)


def _record(event, path, **fields):
    try:
        from ..diagnostics.event_log import emit
        emit(event, attachment=Path(path).name, **fields)
    except Exception:  # noqa: BLE001 - logging never blocks a save or an open
        pass


def write_blob(folder, value):
    raw = encoded(value)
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
            _verify_existing(path,digest,len(raw),(st.st_ino,st.st_mtime_ns,st.st_size))
            return dict(file=name,bytes=len(raw),sha256=digest)
        except PermissionError:
            raise
        except DAMAGED:
            _keep_damaged(path)
    fd, temp = tempfile.mkstemp(dir=folder,prefix='.evidence-',suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as stream:
            with gzip.GzipFile(filename='', fileobj=stream,mode='wb',compresslevel=1,mtime=0) as compressed:
                compressed.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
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
        os.replace(blob, final)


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
            payload = json.loads(copy.read_text(encoding='utf-8'))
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


def ensure_available(path, project_id, refs):
    missing = {key: ref for key, ref in refs.items()
               if not field_path(evidence_folder(path, ref), ref).is_file()}
    if missing and recover_missing(path, project_id, missing):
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
    meta = dict(payload.get('generation_metadata') or {})
    refs = {}
    for field in ('asr_evidence', *sorted(FIELDS)):
        value = payload.get(field) if field=='asr_evidence' else meta.get(field)
        if not value:
            continue
        ref = write_blob(evidence_folder(path),value)
        if ref:
            refs[field] = ref
            if field=='speaker_recovery':
                ref['needs_confirmation'] = bool(value.get('needs_confirmation'))
            if field == 'speech_coverage':
                ref['legacy_gaps'] = any(g.get('reason')=='downstream_text_loss'
                    and g.get('comparison')!='text_and_source_identity' for g in value.get('gaps',()) if isinstance(g,dict))
            if field == 'segmentation_source_spans':
                from .source_span_repair import content
                spans = value.get('cues')
                ref['legacy_spans'] = isinstance(spans,dict) and any(
                    content(cue['text']) != content(''.join(str(p.get('raw_text','')) for p in
                        (spans.get(cue['id']) or {}).get('parts',()) if isinstance(p,dict))) for cue in payload['cues'])

            if field == 'asr_evidence':
                payload = dict(payload,asr_evidence={})
            else:
                meta.pop(field)
    if refs:
        return dict(payload,generation_metadata=meta,recognition_evidence_files=dict(version=1,fields=refs))
    return payload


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
    path = field_path(folder,ref)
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


class EvidenceDirectory(MutableMapping):
    """Keep each metadata section private to its project until a caller reads it."""
    def __init__(self, plain, refs, path, project_id=''):
        self.plain, self.refs, self.path, self.project_id = plain,dict(refs),path,project_id

    def __getitem__(self,key):
        if key in self.refs:
            self.plain[key] = read_or_recover(self.path, self.project_id, key, self.refs[key])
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

    def __deepcopy__(self,memo):
        from copy import deepcopy
        return deepcopy(dict(self),memo)


def bind(project, manifest, path):
    refs = dict(manifest['fields'])
    if manifest.get('version')!=1 or not refs.keys() <= FIELDS|{'asr_evidence'}:
        raise ValueError('未知识别证据版本或字段')
    ensure_available(path, project.project_id, refs)
    if 'asr_evidence' in refs:
        project._external_asr = path,project.project_id,'asr_evidence',refs.pop('asr_evidence')
    project.generation_metadata = EvidenceDirectory(project.generation_metadata,refs,path,project.project_id)
