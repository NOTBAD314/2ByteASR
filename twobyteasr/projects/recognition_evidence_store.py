"""Immutable recognition evidence shared by a project and its adjacent backups."""
import gzip
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

KEY = 'recognition_evidence_files'
FIELDS = frozenset(('speaker_recovery', 'speech_coverage', 'independent_asr_runs',
                    'transcript_acceptance', 'segmentation_source_spans'))
MIN_BYTES = 65536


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


def write_blob(folder, value):
    try:
        import orjson
        raw = orjson.dumps(value)
    except (ImportError, TypeError):
        raw = json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()
    if len(raw) < MIN_BYTES:
        return None
    digest = hashlib.sha256(raw).hexdigest()
    name = 'recognition_evidence.' + digest + '.json.gz'
    path = folder / name
    if path.is_symlink():
        raise ValueError('识别证据路径不能指向另一文件')
    if path.is_file():
        st=path.stat()
        _verify_existing(path,digest,len(raw),(st.st_ino,st.st_mtime_ns,st.st_size))
    else:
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


def externalize(payload, path):
    meta = dict(payload.get('generation_metadata') or {})
    refs = {}
    for field in ('asr_evidence', *sorted(FIELDS)):
        value = payload.get(field) if field=='asr_evidence' else meta.get(field)
        if not value:
            continue
        ref = write_blob(path.parent,value)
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
    with gzip.open(path,'rb') as stream:
        raw = stream.read(int(ref['bytes'])+1)
    if len(raw) != ref['bytes'] or hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError('识别证据摘要不符')
    return json.loads(raw)


def restore(payload,path):
    manifest = payload.pop(KEY,None)
    if manifest is None:
        return payload
    if manifest.get('version') != 1:
        raise ValueError('不支持的识别证据版本')
    for field,ref in manifest['fields'].items():
        if field not in FIELDS and field!='asr_evidence':
            raise ValueError('未知识别证据字段')
        owner = payload if field=='asr_evidence' else payload['generation_metadata']
        folder = path.parent
        if folder.name == 'backup' and path.name.endswith('.previous.2byteproj'):
            folder = folder.parent
        owner[field] = read_field(folder,ref)
    return payload

from collections.abc import MutableMapping


class EvidenceDirectory(MutableMapping):
    """Keep each metadata section private to its project until a caller reads it."""
    def __init__(self, plain, refs, folder):
        self.plain, self.refs, self.folder = plain,dict(refs),folder

    def __getitem__(self,key):
        if key in self.refs:
            self.plain[key] = read_field(self.folder,self.refs[key])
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
    folder = path.parent
    if folder.name=='backup' and path.name.endswith('.previous.2byteproj'):
        folder=folder.parent
    refs = dict(manifest['fields'])
    if manifest.get('version')!=1 or not refs.keys() <= FIELDS|{'asr_evidence'}:
        raise ValueError('未知识别证据版本或字段')
    for ref in refs.values():
        if not field_path(folder,ref).is_file():
            raise ValueError('工程缺少识别证据附件')
    if 'asr_evidence' in refs:
        project._external_asr = folder,refs.pop('asr_evidence')
    project.generation_metadata = EvidenceDirectory(project.generation_metadata,refs,folder)
