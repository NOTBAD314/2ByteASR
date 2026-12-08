"""Project covers (2026-12-08): the grey placeholder showed far too often.

- a clip shorter than the frame position, or a failed seek, falls back to the first frame;
- a missing main source falls back to a video in the media pool;
- the library's backfill is a queue (two at a time, the rest wait, none dropped);
- a recognised project has its cover in the library index from the start;
- Home asks for the covers its recent cards miss.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.projects import project_cover
from twobyteasr.projects import studio_project_controller as controller


def _ffmpeg():
    try:
        path = project_cover.ffmpeg_path()
    except Exception:  # noqa: BLE001
        return None
    return path if path.is_file() else None


def _project(path, duration_ms, pool=()):
    return SimpleNamespace(media=SimpleNamespace(path=str(path), duration_ms=duration_ms), media_pool=list(pool))


def test_frame_positions_end_with_the_first_frame():
    assert project_cover.seek_candidates(600_000) == [6.0, 0.0]
    assert project_cover.seek_candidates(36_000_000) == [90.0, 0.0]
    assert project_cover.seek_candidates(800) == [0.0]  # shorter than the 1 s position
    assert project_cover.seek_candidates(0) == [1.0, 0.0]  # length unknown: try, then the first frame


def test_a_seek_past_the_end_falls_back_to_the_first_frame(tmp_path):
    ffmpeg = _ffmpeg()
    if ffmpeg is None:
        pytest.skip('ffmpeg not available')
    import subprocess
    video = tmp_path / 'short.mp4'
    subprocess.run([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'testsrc=size=320x180:rate=10:duration=0.5', '-pix_fmt', 'yuv420p', str(video)],
                   check=True, timeout=60)
    path = tmp_path / 'p.2byteproj'
    path.write_text('{}')
    # The project says ten minutes (a stale length): the 6 s position has no frame.
    result = controller.StudioProjectController._ensure_project_cover(None, path, _project(video, 600_000))
    from PySide6.QtGui import QImage
    assert result == tmp_path / 'preview' / 'project-cover.jpg'
    assert not QImage(str(result)).isNull()
    assert not list(result.parent.glob('.project-cover-*'))


def test_an_empty_frame_file_is_never_published(tmp_path, monkeypatch):
    if _ffmpeg() is None:
        pytest.skip('ffmpeg not available')
    video = tmp_path / 'v.mp4'
    video.write_bytes(b'x')
    path = tmp_path / 'p.2byteproj'
    path.write_text('{}')
    seeks = []

    def run(command, **kwargs):
        seeks.append(command[command.index('-ss') + 1])
        Path(command[-1]).write_bytes(b'')  # ffmpeg "succeeded" and wrote nothing
        return SimpleNamespace(returncode=0, stderr=b'')
    monkeypatch.setattr(controller, 'run_hidden_subprocess', run)
    assert controller.StudioProjectController._ensure_project_cover(None, path, _project(video, 600_000)) is None
    assert seeks == ['6.000', '0.000']
    assert not (tmp_path / 'preview' / 'project-cover.jpg').exists()


def test_a_missing_main_source_uses_a_video_of_the_media_pool(tmp_path, monkeypatch):
    if _ffmpeg() is None:
        pytest.skip('ffmpeg not available')
    clip = tmp_path / 'clip.mp4'
    clip.write_bytes(b'x')
    voice = tmp_path / 'voice.wav'
    voice.write_bytes(b'x')
    path = tmp_path / 'p.2byteproj'
    path.write_text('{}')
    pool = [dict(canonical_source=str(voice), duration_ms=5000, video_metadata={'has_video': False}),
            dict(canonical_source=str(tmp_path / 'gone.mp4'), duration_ms=5000, video_metadata={'has_video': True}),
            dict(canonical_source=str(clip), duration_ms=5000, video_metadata={'has_video': True})]
    used = []

    def run(command, **kwargs):
        used.append(command[command.index('-i') + 1])
        Path(command[-1]).write_bytes(b'jpeg' * 400)
        return SimpleNamespace(returncode=0, stderr=b'')
    monkeypatch.setattr(controller, 'run_hidden_subprocess', run)
    result = controller.StudioProjectController._ensure_project_cover(
        None, path, _project(tmp_path / 'moved-away.mp4', 5000, pool))
    assert used == [str(clip)] and result is not None and result.read_bytes() == b'jpeg' * 400


def test_summary_stand_in_reads_the_pool_only_when_the_main_source_is_gone(tmp_path):
    clip = tmp_path / 'clip.mp4'
    clip.write_bytes(b'x')
    path = tmp_path / 'p.2byteproj'
    path.write_text(json.dumps({'media': {'path': str(tmp_path / 'gone.mp4'), 'duration_ms': 9000},
                                'cues': [], 'media_pool': [{'asset_id': 'a', 'canonical_source': str(clip),
                                                            'duration_ms': 4000, 'video_metadata': {'has_video': True}}]}))
    stand_in = project_cover.summary_project(path, {})
    assert project_cover.cover_sources(stand_in) == [(clip, 4000)]


def test_cover_queue_runs_two_at_a_time_and_finishes_every_request():
    queue = project_cover.CoverQueue(2)
    lock = threading.Lock()
    state = dict(running=0, peak=0)
    finished = []
    all_done = threading.Event()

    def work(name):
        with lock:
            state['running'] += 1
            state['peak'] = max(state['peak'], state['running'])
        time.sleep(0.03)
        with lock:
            state['running'] -= 1
        return f'{name}.jpg'

    def done(key, cover):
        finished.append((key, cover))
        if len(finished) == 7:
            all_done.set()

    for index in range(6):
        assert queue.submit(f'p{index}', lambda index=index: work(f'p{index}'), done)
    assert not queue.submit('p5', lambda: 'never', done)  # already waiting: not run twice, still told
    assert all_done.wait(5)
    assert state['peak'] == 2
    assert sorted(finished) == sorted([(f'p{i}', f'p{i}.jpg') for i in range(6)] + [('p5', 'p5.jpg')])
    assert queue.keys() == set()


def test_library_backfill_no_longer_drops_the_third_project(tmp_path, monkeypatch):
    from twobyteasr.studio import studio_media_flow as flow
    monkeypatch.setattr(project_cover, 'COVER_QUEUE', project_cover.CoverQueue(2))
    release = threading.Event()
    emitted = []
    all_done = threading.Event()

    def ensure(path, project):
        release.wait(5)
        return str(path) + '.jpg'

    def emit(path, cover):
        emitted.append(path)
        if len(emitted) == 5:
            all_done.set()
    host = SimpleNamespace(_ensure_project_cover=ensure, cover_ready_signal=SimpleNamespace(emit=emit))
    paths = []
    for index in range(5):
        path = tmp_path / f'p{index}.2byteproj'
        path.write_text('{}')
        stamp = path.stat()
        paths.append(str(path))
        flow.StudioMediaFlowMixin._queue_project_cover_backfill(host, dict(
            path=str(path), source_media='m.mp4', duration_ms=1000, _file_version=(stamp.st_size, stamp.st_mtime_ns)))
    assert host._cover_backfill_inflight == set(paths)  # all five accepted, none dropped
    release.set()
    assert all_done.wait(5) and sorted(emitted) == sorted(paths)


def test_a_registered_project_carries_its_cover_in_the_index(tmp_path, monkeypatch):
    from twobyteasr.projects import studio_project
    settings = tmp_path / 'settings.json'
    monkeypatch.setattr(studio_project, 'studio_settings_path', lambda: settings)
    project = tmp_path / 'work' / 'p.2byteproj'
    cover = project.parent / 'preview' / 'project-cover.jpg'
    cover.parent.mkdir(parents=True)
    project.write_text('{}')
    cover.write_bytes(b'jpeg')
    studio_project.register_recent_project(project, source_media='m.mp4', cue_count=3)
    record = json.loads(settings.read_text('utf-8'))['recent_projects'][0]
    assert record['cover_path'] == str(cover.resolve())
    assert project_cover.record_project_cover(project, 'other.jpg', settings_path=settings)
    assert json.loads(settings.read_text('utf-8'))['recent_projects'][0]['cover_path'] == 'other.jpg'


def test_home_asks_once_for_each_recent_project_without_a_cover(tmp_path, monkeypatch):
    from twobyteasr.app.ui import MainWindow
    submitted = []
    monkeypatch.setattr(project_cover, 'COVER_QUEUE',
                        SimpleNamespace(submit=lambda key, work, done: submitted.append(key)))
    with_cover = tmp_path / 'a' / 'a.2byteproj'
    without = tmp_path / 'b' / 'b.2byteproj'
    for project in (with_cover, without):
        project.parent.mkdir()
        project.write_text('{}')
    (with_cover.parent / 'preview').mkdir()
    (with_cover.parent / 'preview' / 'project-cover.jpg').write_bytes(b'jpeg')
    window = SimpleNamespace(_home_cover_ready=SimpleNamespace(connect=lambda slot: None, emit=lambda *a: None),
                             _on_home_cover_ready=None)
    records = [{'path': str(with_cover)}, {'path': str(without)}, {'path': str(tmp_path / 'deleted.2byteproj')}]
    MainWindow._request_missing_home_covers(window, records, None)
    MainWindow._request_missing_home_covers(window, records, None)
    assert submitted == [str(without)]
    asked = []
    studio = SimpleNamespace(_queue_project_cover_backfill=lambda record: asked.append(record['path']))
    window._home_cover_tried.clear()
    MainWindow._request_missing_home_covers(window, records, studio)
    assert asked == [str(without)]
