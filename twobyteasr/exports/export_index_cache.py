"""Reusable full-decode timestamps. A corrupt or outdated entry is a cache miss."""
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import zlib


def location(key):
    from ..projects.studio_project import studio_data_root
    import av
    # Decoder policy and binary identity are part of the cache format.
    ffmpeg,path = key[:2]
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name=='nt' else 'ffprobe')
    try:
        st = probe.stat()
        binary = (st.st_size,st.st_mtime_ns)
    except OSError:
        binary = ()
    digest=sha256(json.dumps([2,*key,binary,av.__version__,av.library_versions],sort_keys=True).encode()).hexdigest()
    return studio_data_root()/'export-index'/digest[:2]/(digest+'.pts')


def restore(key):
    from .export_media import MediaIndex
    from ..storage.storage_service import touch_cache
    try:
        path=location(key)
        raw=path.read_bytes()
        if len(raw)<32 or sha256(raw[32:]).digest()!=raw[:32]:
            return None
        obj=json.loads(zlib.decompress(raw[32:]))
        if obj.pop('identity')!=list(key):
            return None
        for field in ('origin','time_base','fps'):
            obj[field]=Fraction(obj[field])
        obj['pts']=tuple(obj['pts'])
        obj['rejected_packets']=tuple(obj['rejected_packets'])
        if not obj['pts'] or obj['time_base']<=0 or obj['fps']<=0:
            return None
        value=MediaIndex(**obj)
        touch_cache(path)
        return value
    except (OSError,ValueError,KeyError,TypeError,ZeroDivisionError,zlib.error,RecursionError,AttributeError):
        return None


def save(key,value):
    from ..storage.storage_service import register_cache
    if len(value.pts)<600:  # a small scan costs less than an extra storage entry
        return
    temp=None
    try:
        path=location(key)
        path.parent.mkdir(parents=True,exist_ok=True)
        obj=dict(vars(value),identity=list(key))
        for field in ('origin','time_base','fps'):
            obj[field]=str(obj[field])
        payload=zlib.compress(json.dumps(obj,separators=(',',':')).encode(),1)
        with NamedTemporaryFile(dir=path.parent,suffix='.partial',delete=False) as out:
            temp=Path(out.name)
            out.write(sha256(payload).digest());out.write(payload)
        os.replace(temp,path)
        register_cache(path,'preview',source=value.path,producer='export_pts')
    except OSError:
        pass
    finally:
        if temp:temp.unlink(missing_ok=True)
