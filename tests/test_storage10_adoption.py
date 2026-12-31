"""Reopen edits and accepted recognition results with the actual isolated Rust worker."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from tests import test_unified_background as scenarios
from tests.test_core_clip_proposal import paste, relink
from tests.test_studio_manual_save import _Page
from tests.test_unified_background import studio
from tests.test_unified_incremental import write
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.project_disk import writing
from twobyteasr.projects.save_ownership import access, bind_studio_reader
from twobyteasr.projects.studio_project import load_project, project_backup_path, save_project, StudioCue
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.projects.unified_storage import MAGIC
from twobyteasr.recognition.recognition_input import (
    adopt_timeline_result, attach_timeline_result, capture_recognition_snapshot, ResultAdoptionRefused,
)
from twobyteasr.recognition.recognition_result import media_identity_for_task, stamp_result
from twobyteasr.studio.history_drawer_ui import HistoryStack, journal


@contextmanager
def reopen(path):
    project = load_project(path)
    bind_studio_reader(project)
    page = _Page(project, path)
    page.timeline = SimpleNamespace(playhead_ms=0, clip_selection=lambda: None)
    page.session.undo_stack = HistoryStack(page)
    try:
        core = bind(project)
        verify_export(project)
        yield page, core
    finally:
        release(project)
        page.deleteLater()


@pytest.fixture
def local_source(monkeypatch, tmp_path):
    source = tmp_path / 'synthetic.mp4'
    source.write_bytes(b'isolated input identity only')
    fixture = scenarios.fixture
    monkeypatch.setattr(scenarios, 'fixture', lambda _, n, k: fixture(str(source), n, k))
    return source


@pytest.fixture
def recognition_result(local_source, studio, tmp_path):
    page, project, core = studio
    source = write(page)
    before = source.read_bytes()
    snapshot = capture_recognition_snapshot(project, str(source))
    result = load_project(source)
    result.studio_state = {}
    result.cues = [StudioCue('new', 100, 800, 'New recognition', speaker_id='S00')]
    # The run's own process hashes the sources and digests the input again (service._run_media_queue).
    measured = dict(snapshot, request_fingerprint=snapshot['fingerprint'], fingerprint='measured-by-the-worker')
    independent = attach_timeline_result(result, measured)
    destination = tmp_path / 'recognition-results' / 'run' / 'output.2byteproj'
    stamp_result(independent, destination, job_id='synthetic-job',
                 media_identity=media_identity_for_task(local_source))
    save_project(independent, destination)
    assert destination.resolve().parent.parent.parent == tmp_path.resolve()
    assert source.read_bytes() == before and before.startswith(MAGIC)
    return source, before, core.head, destination, snapshot, project._studio_disk_version


def check_result(path, old_head, *, independent):
    with reopen(path) as (page, _):
        assert (old_head in journal(page.project)['nodes']) is (not independent)
        assert [row.text for row in page.project.cues] == ['New recognition']


def test_independent_recognition_has_its_own_valid_history(recognition_result):
    source, before, head, destination, _, _ = recognition_result
    check_result(destination, head, independent=True)
    assert source.read_bytes() == before


def test_bound_recognition_is_an_undoable_durable_step(recognition_result,studio):
    source,before,head,destination,snapshot,version=recognition_result
    page,p,c=studio
    with writing(source,version):
        adopted,reference=adopt_timeline_result(destination,snapshot,studio=page)
    assert destination.exists() and project_backup_path(source).read_bytes()==before
    assert source.read_bytes().startswith(MAGIC)
    assert c.head!=head
    check_result(source,head,independent=False)
    page.undo_stack.undo()
    assert c.head==head and p.cues[0].text=='Line 0'
    verify_export(p)


def test_recognition_protects_source_history_and_readable_delivery(recognition_result):
    source, before, head, destination, snapshot, version = recognition_result
    backup = project_backup_path(source).read_bytes()
    try:
        with writing(source, version):
            adopt_timeline_result(destination, snapshot)
    except ResultAdoptionRefused:
        assert source.read_bytes() == before
        assert project_backup_path(source).read_bytes() == backup
        with reopen(source) as (page, core):
            assert core.head == head and page.project.cues[0].text == 'Line 0'
        check_result(destination, head, independent=True)
    else:
        assert source.read_bytes().startswith(MAGIC)
        assert project_backup_path(source).read_bytes() == before
        check_result(source, head, independent=False)


def test_reopen_pasted_integer_gain_checkout_and_export(studio, tmp_path):
    page, project, core = studio
    path = write(page)
    original = core.head
    with access(project):
        command = paste(project)  # existing proposal fixture sets copied.gain_db = -6
    page.undo_stack.push(command)
    final = core.head
    write(page)
    release(project)
    with reopen(path) as (opened, current):
        assert current.head == final
        assert opened.undo_stack.checkout(original)
        assert opened.project.audio_tracks[0].clips[1].gain_db == 0.
        verify_export(opened.project)
        assert opened.undo_stack.checkout(final)
        assert opened.project.audio_tracks[0].clips[1].gain_db == -6.
        verify_export(opened.project)
        write(opened)
        items = export_subtitle_artifacts(opened.project, tmp_path / 'export', 'probe', SubtitleExportOptions())
        text = items[0].path.read_text(encoding='utf-8-sig')
        assert '00:00:58,000' in text and 'Line 0' in text and 'Line 49' in text


def test_relink_preserves_checkpoint_and_previous_copy(studio):
    page, project, core = studio
    path = write(page)
    original = path.read_bytes()
    with access(project):
        command = relink(project)
    page.undo_stack.push(command)
    write(page)
    assert project_backup_path(path).read_bytes() == original
    assert path.read_bytes().startswith(MAGIC)
    with reopen(path) as (opened, current):
        assert current.head == core.head and opened.project.media.path.endswith('.new')


@pytest.fixture
def two_speakers(monkeypatch):
    fixture = scenarios.fixture

    def mixed(*args):
        data = fixture(*args)
        data['speakers'].append(dict(id='S01', name='Other'))
        data['cues'][-1]['speaker_id'] = 'S01'
        return data

    monkeypatch.setattr(scenarios, 'fixture', mixed)


def test_track_reindex_failure_cannot_split_projection_and_history(two_speakers, studio):
    from twobyteasr.timeline.subtitle_track_drag import reorder_subtitle_track

    page, project, core = studio
    path = write(page)
    before = path.read_bytes()
    original = core.head
    page.timeline.speaker_ids = lambda: ['S00', 'S01']
    page.timeline.update = lambda: None

    def fail():
        raise RuntimeError('panel error')

    page.timeline.reindex_project = fail
    try:
        assert reorder_subtitle_track(page, 'S00', 'S01')
    except RuntimeError as exc:
        assert 'panel error' in str(exc)
    verify_export(project)
    assert journal(project)['head'] == core.head
    if core.head == original:
        assert page.undo_stack.isClean() and 'speaker_track_order' not in project.studio_state
        assert path.read_bytes() == before
    else:
        assert not page.undo_stack.isClean()
        write(page)
        with reopen(path) as (opened, current):
            assert current.head == core.head
            assert opened.project.studio_state['speaker_track_order'] == ['S01', 'S00']
