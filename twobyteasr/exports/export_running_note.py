"""A film being exported on its own page, on disk while it runs.

2026-12-23: only the queue survived a forced close; an export started with 开始导出 was simply gone.
Its job is written here by its own thread and removed when it ends, however it ends. What is left
belongs to a program that was killed: the queue lists it as interrupted, to be started again from
a verified checkpoint or the beginning. It never starts by itself.
"""
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import re
import socket

_NAME = re.compile(r'[0-9A-Za-z_-]{1,100}\.json')


def _folder():
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'render-queue-work' / 'running'


def _owner():
    import psutil
    try:
        started = psutil.Process().create_time()
    except (OSError, psutil.Error):
        started = None
    return dict(host=socket.gethostname(), pid=os.getpid(), owner_started=started)


@contextmanager
def noted_run(job, *, folder=None, on_failure=None, interrupted=None):
    """Require a durable request before starting a checkpointed foreground export."""
    path = None
    try:
        identity = str((job.export_context or {}).get('job_id') or '')
        if _NAME.fullmatch(identity + '.json') and job.export_project_data is not None:
            from ..storage.atomic_files import write_bytes_atomic
            from .studio_render_queue import _queue_entry
            import io
            entry = io.BytesIO()
            _queue_entry(job, status='Rendering').write_json(entry)
            target = (folder or _folder()) / (identity + '.json')
            target.parent.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(target, b'{"owner":' + json.dumps(_owner()).encode() + b',"entry":' + entry.getvalue() + b'}')
            path = target
    except Exception as exc:
        if job.settings.incremental:
            raise OSError('断点任务无法保存，请检查缓存盘空间和写入权限。') from exc
        logging.getLogger(__name__).warning('没有记下正在导出的任务：%s', exc)
    try:
        yield path
    except Exception as error:
        # Hand a failed foreground request to the same queue. If the disk
        # filled before its save, leave the durable running note for restart.
        if interrupted and interrupted() and job.settings.incremental:
            # Application shutdown can finish draining this worker while the
            # queue has already released its lease. Let next launch import it.
            path = None
        elif on_failure and job.settings.incremental and not isinstance(error, InterruptedError):
            try:
                on_failure(job, str(error))
            except Exception as exc:
                logging.getLogger(__name__).warning('未能写入队列，已保留原导出记录：%s', exc)
                path = None
        raise
    finally:
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                logging.getLogger(__name__).warning('导出记录没有删掉：%s', exc)


def interrupted_runs(known, *, folder=None):
    """The jobs of killed programs as queue entries, with the notes to delete once they are listed.

    ``known``: the job ids the queue already has (an export handed to the queue is in both).
    """
    from .export_scratch import owner_alive
    from .studio_render_queue import QueuedRenderJob
    folder = folder or _folder()
    found, notes = [], []
    if not folder.is_dir():
        return found, notes
    for note in sorted(folder.glob('*.json')):
        if not _NAME.fullmatch(note.name):
            continue
        try:
            data = json.loads(note.read_text(encoding='utf-8'))
            if data['owner']['host'] != socket.gethostname() or owner_alive(data['owner']):
                continue
            item = QueuedRenderJob.from_dict(data['entry'])
        except (OSError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).warning('读不出这份导出记录，已留着：%s', note)
            continue
        notes.append(note)
        # A film that was already published only lost its page; one the queue has is listed there.
        if note.stem not in known and not Path(item.job.output_path).exists():
            found.append(item)
    return found, notes
