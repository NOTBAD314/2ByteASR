"""Values a file or a job brings along that only Python can hold, and a disk that refuses: the work is saved all the same."""
import ctypes
import datetime
import json
import os
import stat
import threading
from pathlib import Path

import pytest

from tests.test_writer_matches_editor import film, retype
from tests.writer_desk import Desk, needs_writer, same
from twobyteasr.projects.save_ownership import access
from twobyteasr.projects.studio_project import load_project, project_backup_path

HALF = '好耶\ud83d'


@pytest.fixture
def desk(tmp_path):
    needs_writer()
    made = []

    def make(path=None):
        made.append(Desk(film('movie.mp4', 'plain' if path else 'translated'), tmp_path/('plain' if path else 'film.2byteproj'), rust=True))
        if path:
            made[-1].close()
            made[-1].path = path
            made[-1]._sit(load_project(path))
        return made[-1]
    yield make
    for one in made:
        one.close()


def recovery(desk):
    from twobyteasr.projects.unified_background import capture_recovery
    from twobyteasr.projects.unified_storage import save_shutdown_recovery
    return save_shutdown_recovery(capture_recovery(desk.page, desk.project, 2), desk.path, 'mine')[0]


@pytest.mark.parametrize('value', (HALF, float('nan'), float('inf'), 2**70), ids=('half an emoji', 'nan', 'infinity', 'huge'))
@pytest.mark.parametrize('where', ('effects', 'look', 'evidence', 'machine', 'text'))
def test_a_file_with_an_odd_value_is_opened_worked_on_and_saved(desk, tmp_path, value, where):
    data = film('movie.mp4', 'translated')
    if where == 'text':
        if value != HALF:
            pytest.skip('text')
        data['cues'][0]['text'] = value
    elif where == 'effects':
        data['video_tracks'][0]['clips'][0]['effects'] = {'something': value}
    elif where == 'look':
        data['cues'][0]['appearance_override'] = {'something': value}
    elif where == 'evidence':
        data['asr_evidence']['something'] = value
    else:
        data['studio_state']['review_risks_seen'] = value
    path = tmp_path/'old.2byteproj'
    path.write_text(json.dumps(data), encoding='utf-8')
    one = desk(path)
    one.push(lambda project: retype(project, 1, 'worked on'))
    assert load_project(recovery(one)).cues[1].text == 'worked on'
    one.save()
    one.key('ripple_start', 2500)
    one.save()
    one.reopen()
    one.stack.undo()
    one.save()
    same(one.writer(), one.meaning(), 'undone')


ODD = dict(half=HALF, nan=float('nan'), huge=2**70, date=datetime.datetime(2026, 1, 1), path=Path('a'), number=lambda: _numpy().int64(3),
           numbers=lambda: _numpy().array([1, 2]))


def _numpy():
    import numpy
    return numpy


@pytest.mark.parametrize('kind', ODD)
@pytest.mark.parametrize('key', ('ai_sentence_refine', 'something nobody listed'))
def test_an_odd_value_a_job_noted_stops_no_save(desk, kind, key):
    one = desk()
    one.save()
    value = ODD[kind]
    with access(one.project):
        one.project.studio_state[key] = {'score': value() if callable(value) else value}
    one.push(lambda project: retype(project, 0, 'worked on'))
    for saved in (recovery(one), one.save() or one.path):
        project = load_project(saved)
        assert project.cues[0].text == 'worked on'
        assert 'score' in project.studio_state[key]


def test_half_an_emoji_typed_is_marked_and_taken(desk):
    from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    one = desk()
    one.push(lambda project: SetCueFieldsCommand(project, project.cues[0].id, {'text': HALF}, 'typed'))
    one.push(lambda project: ManualTranslationCommand(project, project.cues[0], HALF))
    one.save()
    assert load_project(one.path).cues[0].text == '好耶\ufffd'
    one.reopen()
    same(one.writer(), one.meaning(), 'opened again')


@pytest.mark.skipif(os.name != 'nt', reason='Windows shares files')
@pytest.mark.parametrize('how', ('held', 'read-only', 'a folder', 'held for a moment'))
def test_the_previous_save_does_not_stop_this_one(desk, how):
    one = desk()
    for text in ('one', 'two', 'three'):
        one.push(lambda project: retype(project, 0, text))
        one.save()
    backup = project_backup_path(one.path)
    kernel, release = ctypes.WinDLL('kernel32'), None
    if how.startswith('held'):
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.CreateFileW(str(backup), 0x80000000, 0, None, 3, 0, None))
        release = threading.Timer(.2 if how == 'held for a moment' else 3, kernel.CloseHandle, [handle])
        release.start()
    elif how == 'read-only':
        backup.chmod(stat.S_IREAD)
    else:
        backup.unlink()
        backup.mkdir()
    one.push(lambda project: retype(project, 0, 'four'))
    try:
        one.save()
        assert load_project(one.path).cues[0].text == 'four'
        if how == 'held for a moment':
            assert load_project(backup).cues[0].text == 'three'
    finally:
        if release is not None:
            release.join()
        if backup.is_file():
            backup.chmod(stat.S_IREAD | stat.S_IWRITE)
    one.push(lambda project: retype(project, 0, 'five'))
    one.save()
    assert load_project(one.path).cues[0].text == 'five'


@pytest.mark.skipif(os.name != 'nt', reason='Windows shares files')
def test_a_project_a_scanner_reads_for_a_moment_is_saved(desk):
    one = desk()
    one.push(lambda project: retype(project, 0, 'one'))
    one.save()
    kernel = ctypes.WinDLL('kernel32')
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.CreateFileW(str(one.path), 0x80000000, 0, None, 3, 0, None))
    one.push(lambda project: retype(project, 0, 'two'))
    release = threading.Timer(.2, kernel.CloseHandle, [handle])
    release.start()
    one.save()
    release.join()
    assert load_project(one.path).cues[0].text == 'two'


def test_a_recovery_point_has_a_second_place(desk, monkeypatch):
    from twobyteasr.projects import studio_project
    one = desk()
    one.save()
    beside = Path(one.path).parent/'autosave'
    beside.mkdir(exist_ok=True)                 # a project with such a folder keeps its recovery points there
    monkeypatch.setattr(studio_project, '_isolated_recovery', lambda: False)        # the program, not a trial of it
    assert studio_project._autosave_path_for_identity(one.project.project_id, one.path).parent == beside
    write = studio_project._atomic_json_blob_write

    def full(target, *rest, **named):
        if Path(target).parent.name == 'autosave':
            raise OSError(28, 'No space left on device')
        return write(target, *rest, **named)
    monkeypatch.setattr(studio_project, '_atomic_json_blob_write', full)
    one.push(lambda project: retype(project, 0, 'worked on'))
    saved = recovery(one)
    assert saved.parent == studio_project._local_autosaves()
    assert load_project(saved).cues[0].text == 'worked on'
