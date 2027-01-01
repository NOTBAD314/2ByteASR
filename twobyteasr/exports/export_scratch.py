"""The render queue's on-disk inventory of disposable work beside an output."""
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import socket
import stat
import threading
import time
import uuid


def _notes():
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'render-queue-work'


# Folders a route makes beside the film, by the start of their names.
FOLDERS = ('.cuda-effects-', '.parallel-video-', '.static-captions-', '.gpu-index-', '.native-effects-',
           '.2byteasr-audio-', '2byteasr-advanced-', '.export-audio-', '.studio-fast-', '.media-runtime-')


def _name(output, token, kind):
    if kind in FOLDERS:
        return kind + token
    if kind == 'partial':
        return f'.{output.stem}.{token}.partial{output.suffix}'
    if kind == 'composition':
        return '.video-composition-' + token
    raise ValueError('unknown export work type')


# A receipt owns the job directory, not everything placed inside it.
# Match complete names from each producer. New layouts wait for explicit support.
_MOVIE = r'(?i:mp4|mkv|mov|webm|flv)'
_MIX = r'mix-[0-9]{4,}\.(?:w64|ffgraph)'
_SCENES = r'scene-[a-f0-9]{24}\.png|captions(?:-[0-9]+)?\.ffconcat'
_TEMP = r'tmp[a-z0-9_]{8}'
_PIECES = {
    'composition': r'video\.(?:mkv|stderr)|audio\.wav',
    '.media-runtime-': r'job\.json|frames\.jsonl|receipt\.json|video\.h264',
    '.parallel-video-': (r'segment-[0-9]{3,}\.mp4|video\.ffconcat|nv-[0-9]+-[0-9]+\.txt|'
                         r'continuous-audio\.(?:mp4|mka|ffgraph)|audio-source\.mp4|'
                         rf'output\.partial\.{_MOVIE}|{_MIX}'),
    '.cuda-effects-': rf'cuda-lane-[1-9][0-9]*\.nut|cuda-captions-[0-9]+\.ffgraph|{_MIX}',
    '.static-captions-': (r'caption-[0-9]+\.png|caption-stream\.json|native\.ass|captions\.ffgraph|'
                          rf'output\.{_MOVIE}|{_SCENES}'),
    '.gpu-index-': r'video-[0-9]+\.mp4',
    '.native-effects-': (r'alpha\.pgm|foreground\.ass|cuts\.ffconcat|(?:box|tiles|layers-[0-9]+)\.ffgraph|'
                         r'caption-layers\.nut|caption-layers-[a-f0-9]{64}\.(?:nut|sha256|[0-9]+\.[0-9]+\.(?:partial|stamp))|'
                         rf'{_TEMP}\.(?:hook|cube|cl)'),
    '.2byteasr-audio-': r'audio\.(?:mp3|wav|m4a|flac|ogg|opus)',
    '2byteasr-advanced-': (r'(?:recipe|html-segments|static-recipes|static-manifest)\.json|'
                           r'(?:html-preflight-[0-9]+|still-[0-9]+(?:-crop)?)\.png|'
                           r'(?:subtitle-overlay|moving-gap|overlay-(?:seg[0-9]+|native)-[0-9]+-[0-9]+)\.mov|'
                           r'native-subtitles\.ass|composite\.ffgraph|moving-overlays\.ffconcat|'
                           rf'output\.partial\.{_MOVIE}|{_SCENES}'),
    '.export-audio-': rf'graph\.ffgraph|colour\.mkv|tempo-[0-9]+\.wav|{_MIX}',
    '.studio-fast-': r'plan\.json|movie\.mp4',
    'shader': r'program-[0-9a-f]{16}',
}


def _subfolder(kind, name):
    # Parallel jobs prepare a private native window per segment. The only
    # further nesting is the GPU program cache beside a generated shader.
    if kind == '.parallel-video-' and re.fullmatch(_TEMP, name):
        return '.native-effects-'
    if kind == '.native-effects-' and re.fullmatch(_TEMP + r'\.spv', name):
        return 'shader'
    raise ValueError('unrecognized export subfolder')


def _pieces(folder, kind):
    """Validate the whole tree before the first unlink. Directory order is bottom up."""
    for child in folder.iterdir():
        stamp = _identity(child)
        if stat.S_ISDIR(stamp[2]):
            yield from _pieces(child, _subfolder(kind, child.name))
        elif not re.fullmatch(_PIECES[kind], child.name):
            raise ValueError('unrecognized export file')
        yield child, stamp


def _remove_owned(path, kind, identity, observed=None):
    """Never sweep an unknown file, a link, a changed child or a late arrival."""
    try:
        root = _identity(path, sync_root=kind in FOLDERS)
    except FileNotFoundError:
        return True
    except ValueError:
        return False
    if tuple(identity) != root[:2] or path.resolve() != path.absolute():
        return False
    try:
        if kind == 'partial':
            if observed is not None and observed.setdefault(path, root) != root:
                return False
            if not stat.S_ISREG(root[2]) or _identity(path) != root:
                return False
            path.unlink()
            return True
        if kind not in (*FOLDERS, 'composition') or not stat.S_ISDIR(root[2]):
            return False
        pieces = dict(_pieces(path, kind))
        if _identity(path, sync_root=kind in FOLDERS) != root:
            return False
        # A sharing violation can trigger a retry after some unlinks. Never
        # adopt new arrivals or replacements on the later pass.
        if observed is not None:
            if path in observed:
                for child, stamp in pieces.items():
                    prior = observed.get(child)
                    if not prior or (prior[:3] != stamp[:3] if stat.S_ISDIR(stamp[2]) else prior != stamp):
                        return False
            else:
                observed[path] = root
                observed.update(pieces)
        for child, stamp in pieces.items():
            parent = child.parent
            while parent != path:
                if _identity(parent)[:3] != pieces[parent][:3]:
                    return False
                parent = parent.parent
            if _identity(path, sync_root=kind in FOLDERS)[:3] != root[:3]:
                return False
            if stat.S_ISDIR(stamp[2]):
                if _identity(child)[:3] != stamp[:3]:
                    return False
                child.rmdir()
            else:
                if _identity(child) != stamp:
                    return False
                child.unlink()
        if _identity(path, sync_root=kind in FOLDERS)[:3] != root[:3]:
            return False
        path.rmdir()
        return True
    except ValueError:
        return False


@contextmanager
def temporary_artifact(output, kind, *, notes=None):
    from ..storage.atomic_files import write_text_atomic
    output = Path(output).resolve()
    token = uuid.uuid4().hex
    path = output.with_name(_name(output, token, kind))
    inventory = notes or _notes()
    inventory.mkdir(parents=True, exist_ok=True)
    record = inventory / (token + '.json')
    if kind == 'composition' or kind in FOLDERS:
        path.mkdir()
    else:
        path.touch(exist_ok=False)
    info = path.lstat()
    identity = [info.st_dev, info.st_ino]
    note = None
    try:
        from .export_run_log import current_export_log
        logger = current_export_log()
        context = logger.job.export_context if logger else {}
        import psutil
        try:
            created = psutil.Process().create_time()
        except (OSError, psutil.Error):
            created = None
        write_text_atomic(record, json.dumps(dict(job_id=context.get('job_id'), queue_job_id=context.get('queue_job_id'),
                                                  output=str(output), path=str(path), kind=kind, identity=identity,
                                                  host=socket.gethostname(), pid=os.getpid(), owner_started=created)))
        note = _identity(record)
        yield path
    finally:
        observed = {}
        for wait in (0, .05, .2, .5):       # a virus scanner or a decoder that is closing can hold a file for a moment
            time.sleep(wait)
            try:
                if note is not None and _identity(record) != note:
                    break
                if not _remove_owned(path, kind, identity, observed):
                    logging.getLogger(__name__).warning('导出临时文件已不是原来的，没有删除 %s', path)
                elif note is not None and _identity(record) == note:
                    record.unlink()
                break
            except ValueError:
                break
            except OSError:
                continue
        else:
            logging.getLogger(__name__).warning('导出临时文件仍被占用，保留清理记录 %s', record)


def scratch_folder(prefix, beside):
    """A folder for one run beside the film. It is on record, so a killed program's folder goes at the next start."""
    return temporary_artifact(Path(beside) / 'film', prefix)


def owner_alive(data):
    """Legacy notes have no start time. Ambiguous ownership always defers cleanup."""
    import psutil
    try:
        owner = psutil.Process(int(data["pid"]))
        started = data.get("owner_started")
        return started is None or abs(owner.create_time()-float(started)) < .01
    except psutil.NoSuchProcess:
        return False
    except (psutil.Error, OSError):
        return True


def encoder_uses(path):
    """An FFmpeg child may still be finishing after the Studio parent died."""
    import psutil
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").lower() not in ("ffmpeg", "ffmpeg.exe"):
            continue
        try:
            if any(Path(arg) == path or path in Path(arg).parents for arg in proc.cmdline()):
                return True
        except psutil.NoSuchProcess:
            continue
        except (psutil.Error, OSError):
            return True
    return False


def tracked_artifacts(notes):
    """Validate the export receipt and path, and identify the live and abandoned owners."""
    for record, path, data, idle, _ in _tracked(notes):
        yield record, path, data, idle


def _tracked(notes):
    from ..storage.storage_service import safe_path
    if not safe_path(notes, (notes.parent,)):
        return
    for record in notes.glob('*.json'):
        if not re.fullmatch(r'[a-f0-9]{32}', record.stem):
            continue
        try:
            if not safe_path(record, (notes,)) or record.stat().st_nlink != 1:
                continue
            note = _identity(record)
            data = json.loads(record.read_text(encoding='utf8'))
            if data['host'] != socket.gethostname():
                continue
            output = Path(data['output'])
            if not output.is_absolute() or output.parent.resolve() != output.parent:
                continue
            path = output.with_name(_name(output, record.stem, data['kind']))
            if path != Path(data['path']) or not data['identity'][1] or not safe_path(path, (output.parent,)):
                continue
            if path.exists():
                info = path.lstat()
                if ([info.st_dev, info.st_ino] != data['identity']
                        or (data['kind'] == 'partial' and info.st_nlink != 1)):
                    continue
            idle = not owner_alive(data) and not encoder_uses(path)
            if _identity(record) == note:
                yield record, path, data, idle, note
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            logging.getLogger(__name__).warning('无法处理导出临时文件记录 %s', record)


def _identity(path, *, sync_root=False):
    info = path.lstat()
    marked = getattr(info, 'st_file_attributes', 0) & 0x400
    if marked and sync_root and stat.S_ISDIR(info.st_mode):
        # Cloud placeholders can carry a reparse mark without redirecting
        # the path. Never make this exception for a child or a name surrogate.
        tag = getattr(info, 'st_reparse_tag', 0)
        if tag & 0x20000000:
            raise ValueError('redirected export folder')
        info = os.lstat(path)
        marked = getattr(info, 'st_file_attributes', 0) & 0x400
        if getattr(info, 'st_reparse_tag', 0) & 0xFFFF0FFF == 0x9000001A:
            marked = False
    if (stat.S_ISLNK(info.st_mode) or marked
            or not info.st_ino or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError('unexpected export scratch entry')
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def reviewed_artifact(record, path, data):
    """Only artifacts with a complete list of owned files are eligible for manual cleanup."""
    try:
        base = _identity(path)
        if tuple(data['identity']) != base[:2]:
            return None
        if data['kind'] == 'partial':
            if not stat.S_ISREG(base[2]):
                return None
            files = {}
        else:
            if not stat.S_ISDIR(base[2]):
                return None
            # The composition producer has a fixed file contract. Other work
            # directories are charged, but only empty ones can be removed by hand.
            allowed = {'video.mkv', 'audio.wav', 'video.stderr'} if data['kind'] == 'composition' else set()
            files = {}
            for child in path.iterdir():
                identity = _identity(child)
                if child.name not in allowed or not stat.S_ISREG(identity[2]):
                    return None
                files[child.name] = identity
        return data, _identity(record), base, files
    except (OSError, ValueError):
        return None


def _remove_reviewed(record, path, data, expected):
    if expected is None or reviewed_artifact(record, path, data) != expected:
        return
    _, note, root, files = expected
    if data['kind'] == 'partial':
        if _identity(path) == root:
            path.unlink()
    else:
        for name, identity in files.items():
            child = path / name
            if _identity(path)[:2] != root[:2] or _identity(child) != identity:
                return
            child.unlink()
        if _identity(path)[:2] == root[:2]:
            path.rmdir()  # an unexpected arrival always survives
    if not path.exists() and _identity(record) == note:
        record.unlink()


def recover(*, notes=None, expected=None):
    for record, path, data, idle, note in _tracked(notes or _notes()):
        if not idle:
            continue
        try:
            if expected is not None:
                _remove_reviewed(record, path, data, expected.get(record))
            elif _remove_owned(path, data['kind'], data['identity']) and _identity(record) == note:
                record.unlink()
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            logging.getLogger(__name__).warning('无法处理导出临时文件记录 %s', record)


def recover_background():
    threading.Thread(target=recover, name='render-queue-cleanup', daemon=True).start()


def diagnostic_path(job, suffix):
    from .export_run_log import current_export_log
    from ..projects.studio_project import studio_data_root
    log = current_export_log()
    if log is not None:
        root = log.path
    else:
        logs = Path(os.environ.get('TWOBYTEASR_EXPORT_LOG_ROOT') or studio_data_root()/'logs'/'exports').resolve()
        saved = (getattr(job, 'export_context', None) or {}).get('diagnostics_path')
        root = Path(saved).resolve() if saved else None
        if root is None or not root.is_relative_to(logs):
            # Direct, standalone preflight also has a deterministic lookup location.
            key = hashlib.sha256(str(Path(job.output_path).resolve()).encode()).hexdigest()
            root = logs / 'preflight' / key
        root.mkdir(parents=True, exist_ok=True)
    return root / ('composition' + suffix)
