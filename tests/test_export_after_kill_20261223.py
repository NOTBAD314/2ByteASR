"""What a killed program leaves of its export: no FFmpeg, no folders, and one entry in the queue (2026-12-23)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil
import pytest

from twobyteasr.exports import export_scratch
from twobyteasr.exports.export_running_note import interrupted_runs, noted_run
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject

GONE = dict(host=__import__('socket').gethostname(), pid=999999, owner_started=1.)


def _job(tmp_path, name='out.mp4', job_id='abc123'):
    source = tmp_path / 'film.mp4'
    source.write_bytes(b'x')
    project = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=10_000, width=1280, height=720),
                              cues=[StudioCue('a', 0, 2_000, '你好', style_id='Default')])
    return RenderJob(str(source), '', str(tmp_path / name), RenderSettings(encoder='libx264'), start_seconds=0.,
                     duration_seconds=10., export_project_data=project.to_dict(), export_context=dict(job_id=job_id))


def _orphan(note):
    """The same note, from a program that no longer exists."""
    data = json.loads(note.read_text(encoding='utf-8'))
    data['owner'].update(GONE)
    return data


def test_a_running_export_is_on_disk_and_leaves_nothing_when_it_ends(tmp_path):
    folder = tmp_path / 'running'
    with noted_run(_job(tmp_path), folder=folder) as note:
        assert note.is_file()
        assert interrupted_runs(set(), folder=folder) == ([], [])       # its program is alive: not ours to list
    assert not note.exists()
    with pytest.raises(RuntimeError):
        with noted_run(_job(tmp_path), folder=folder) as note:
            raise RuntimeError('encoder failed')
    assert not note.exists()


def test_the_queue_lists_a_killed_export_once_and_does_not_start_it(tmp_path):
    store = RenderQueueStore(tmp_path / 'render-queue.json')
    folder = tmp_path / 'render-queue-work' / 'running'
    with noted_run(_job(tmp_path), folder=folder) as note:
        data = _orphan(note)
    note.write_text(json.dumps(data), encoding='utf-8')
    ran = []
    queue = StudioRenderQueue('ffmpeg', store=store, runner=lambda *a, **k: ran.append(a))
    try:
        rows = queue.jobs()
        assert [row.status for row in rows] == ['Interrupted'] and '异常中断' in rows[0].error
        assert rows[0].job.export_project_data['cues'][0]['text'] == '你好'
        assert not note.exists()
        queue.start(); time.sleep(.3)
        assert ran == []                    # never by itself
    finally:
        queue.stop(timeout=5)
    assert [row.status for row in store.load(recover=False)] == ['Interrupted']
    again = StudioRenderQueue('ffmpeg', store=store, runner=lambda *a, **k: ran.append(a))
    try:
        assert len(again.jobs()) == 1       # listed once
        assert again.retry(again.jobs()[0].id)
        until = time.monotonic() + 5
        while not ran and time.monotonic() < until:
            time.sleep(.02)
        assert len(ran) == 1
    finally:
        again.stop(timeout=5)


def test_a_published_or_already_queued_film_is_not_listed_again(tmp_path):
    folder = tmp_path / 'running'
    with noted_run(_job(tmp_path, job_id='published'), folder=folder) as note:
        published = _orphan(note)
    with noted_run(_job(tmp_path, 'other.mp4', job_id='queued'), folder=folder) as other:
        queued = _orphan(other)
    note.write_text(json.dumps(published), encoding='utf-8')
    other.write_text(json.dumps(queued), encoding='utf-8')
    (tmp_path / 'out.mp4').write_bytes(b'finished film')
    found, notes = interrupted_runs({'queued'}, folder=folder)
    assert found == [] and sorted(notes) == sorted([note, other])
    (folder / 'broken.json').write_text('{', encoding='utf-8')
    assert interrupted_runs({'queued'}, folder=folder)[0] == []
    assert (folder / 'broken.json').exists()        # unreadable: kept


def test_a_killed_program_s_folder_goes_at_the_next_start(tmp_path):
    notes = tmp_path / 'notes'
    beside = tmp_path / 'films'
    beside.mkdir()
    precious = tmp_path / 'precious'
    precious.mkdir(); (precious / 'keep.txt').write_text('keep')
    held = {}
    with export_scratch.temporary_artifact(beside / 'film', '.native-effects-', notes=notes) as folder:
        assert folder.is_dir() and folder.name.startswith('.native-effects-')
        note = next(notes.glob('*.json'))
        held.update(json.loads(note.read_text(encoding='utf-8')), **GONE)
        kept = note.read_bytes()
    assert not folder.exists() and not note.exists()
    folder.mkdir()
    # gpu_window_command and gpu_shader_cache create a hook and its private programs.
    shader = folder / 'tmp1a2b3c4d.hook'
    shader.write_bytes(b'shader')
    programs = shader.with_suffix('.spv')
    programs.mkdir()
    (programs / 'program-0123456789abcdef').write_bytes(b'1')
    info = folder.lstat()
    note.write_text(json.dumps(dict(held, identity=[info.st_dev, info.st_ino])), encoding='utf-8')
    export_scratch.recover(notes=notes)
    assert not folder.exists() and not note.exists()
    assert (precious / 'keep.txt').exists()
    # Another folder under the same name is not ours.
    folder.mkdir(); (folder / 'mine.txt').write_text('mine')
    note.write_text(json.dumps(dict(held, identity=[1, 2])), encoding='utf-8')
    export_scratch.recover(notes=notes)
    assert (folder / 'mine.txt').exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows job objects')
def test_an_export_s_children_end_with_a_killed_program(tmp_path):
    program = tmp_path / 'program.py'
    program.write_text('''
import sys, time
from pathlib import Path
from twobyteasr.exports import export_run_log
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.system.processes import popen_hidden_subprocess
if __name__ == '__main__':
    job = RenderJob('film.mp4', '', sys.argv[1] + '/out.mp4', RenderSettings())
    export_run_log.begin_export_log(sys.executable, job)
    child = popen_hidden_subprocess([sys.executable, '-c', 'import time; time.sleep(60)'], purpose='caption layer drawing')
    Path(sys.argv[1], 'child.txt').write_text(str(child.pid))
    time.sleep(60)
''', encoding='utf-8')
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]), TWOBYTEASR_EXPORT_LOG_ROOT=str(tmp_path / 'logs'))
    parent = subprocess.Popen([sys.executable, '-X', 'utf8', str(program), str(tmp_path)], env=env,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    child = None
    try:
        until = time.monotonic() + 40
        while not (tmp_path / 'child.txt').is_file() or not (tmp_path / 'child.txt').read_text():
            assert parent.poll() is None and time.monotonic() < until
            time.sleep(.05)
        child = psutil.Process(int((tmp_path / 'child.txt').read_text()))
        assert child.is_running()
        parent.kill()
        child.wait(10)
        assert not child.is_running()
    finally:
        parent.kill()
        if child is not None and child.is_running():
            child.kill()
