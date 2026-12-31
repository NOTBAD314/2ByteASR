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
           '.2byteasr-audio-', '2byteasr-advanced-', '.export-audio-', '.studio-fast-')


def _name(output, token, kind):
    if kind in FOLDERS:
        return kind + token
    if kind == 'partial':
        return f'.{output.stem}.{token}.partial{output.suffix}'
    if kind == 'composition':
        return '.video-composition-' + token
    raise ValueError('unknown export work type')


def _remove_owned(path, kind, identity):
    """Leave any replaced object alone, and unexpected contents, except in a folder of ours alone."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return True
    # A folder kept by a sync program such as OneDrive has the same mark as a link; rmtree itself refuses real links.
    marked = getattr(info, 'st_file_attributes', 0) & 0x400 and kind not in FOLDERS
    if [info.st_dev, info.st_ino] != identity or marked:
        return False
    if kind == 'partial':
        if not stat.S_ISREG(info.st_mode):
            return False
        path.unlink()
    elif kind in FOLDERS:
        # Made for one run under a name nobody else has; links inside are removed, never followed.
        if not stat.S_ISDIR(info.st_mode):
            return False
        import shutil
        shutil.rmtree(path)
    else:
        if not stat.S_ISDIR(info.st_mode):
            return False
        children = list(path.iterdir())
        for item in children:
            s = item.lstat()
            if (item.name not in {'video.mkv', 'audio.wav', 'video.stderr'}
                    or not stat.S_ISREG(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400):
                return False
        for item in children:
            item.unlink()
        path.rmdir()
    return True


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
        yield path
    finally:
        for wait in (0, .05, .2, .5):       # a virus scanner or a decoder that is closing can hold a file for a moment
            time.sleep(wait)
            try:
                if _remove_owned(path, kind, identity):
                    record.unlink(missing_ok=True)
                else:
                    logging.getLogger(__name__).warning('导出临时文件已不是原来的，没有删除 %s', path)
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
            if any(Path(arg) == path or Path(arg).parent == path for arg in proc.cmdline()):
                return True
        except psutil.NoSuchProcess:
            continue
        except (psutil.Error, OSError):
            return True
    return False


def recover(*, notes=None):
    for record in (notes or _notes()).glob('*.json'):
        if not re.fullmatch(r'[a-f0-9]{32}', record.stem):
            continue
        try:
            data = json.loads(record.read_text(encoding='utf8'))
            if data['host'] != socket.gethostname() or owner_alive(data):
                continue
            output = Path(data['output'])
            if not output.is_absolute() or output.parent.resolve() != output.parent:
                continue
            path = output.with_name(_name(output, record.stem, data['kind']))
            if path != Path(data['path']) or not data['identity'][1]:
                continue
            if not encoder_uses(path) and _remove_owned(path, data['kind'], data['identity']):
                record.unlink(missing_ok=True)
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
