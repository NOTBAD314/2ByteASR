"""Fault injection at owned queue, dependency, media and publication boundaries."""
from __future__ import annotations

from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from twobyteasr.exports import export_checkpoints as checkpoints
from twobyteasr.exports.delta_export import SegmentIndex
from twobyteasr.exports.export_delivery_status import DeliveryMeter, SpaceWatch, estimate
from twobyteasr.exports.export_running_note import noted_run
from twobyteasr.exports.export_validation import capture_source_versions
from twobyteasr.exports.parallel_video_export import SourceChanged
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import StudioRenderQueue, RenderQueueStore, _queue_entry
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


def request(folder, token='new'):
    src = folder / 'in.mp4'
    if not src.exists():
        src.write_bytes(b'frames-a')
    graph = dict(media_pool=[dict(canonical_source=str(src))])
    result = RenderJob(str(src), '', str(folder/'out.mp4'),
                       RenderSettings(encoder='libx264', incremental=True, fps=30, gop=30),
                       direct_video_graph=graph, duration_seconds=4,
                       export_context=dict(job_id=token, delivery_mode='full', project_path=str(folder/'one'),
                                           source_versions=capture_source_versions([src], lambda: None)))
    return result


def make_index(job):
    # The caller owns the post-encoder checks. Journal tests exercise only
    # storage and dependency binding. Real encoded media is tested separately.
    return SegmentIndex(job.media_path, job, None)


def commit(index, name, path, content):
    path.write_bytes(content)
    index.commit(name, path)


def test_out_of_order_holes_receipt_damage_and_false_progress(tmp_path):
    job = request(tmp_path)
    index = make_index(job)
    for i in (3, 0, 2, 'audio'):
        commit(index, i, tmp_path/'source', str(i).encode())
    assert checkpoints.pending_summary(job)['completed_segments'] == 3
    (index.journal.folder/'0.bin').write_bytes(b'X')
    (index.journal.folder/'2.json').write_text('[')
    (index.journal.folder/'1.bin').write_bytes(b'left by a crash')
    row = _queue_entry(job, status='Rendering')
    row.progress.update(overall_percent='100', completed_segments='99')
    store = RenderQueueStore(tmp_path/'q.json')
    store.save([row])
    queue = StudioRenderQueue('ffmpeg', store=store)
    try:
        got, = queue.summaries()
        assert got['resumable'] and got['completed_segments'] == 1 and got['audio_ready']
        assert got['percent'] == got['checkpoint_percent'] == 25
        assert queue.clear_finished() == 0
        current = make_index(job)
        for key in (0, 1, 2):
            assert not current.restore(key, tmp_path/str(key))
            assert not (tmp_path/str(key)).exists()
        assert current.restore(3, tmp_path/'3')
        assert current.restore('audio', tmp_path/'audio')
        assert (tmp_path/'3').read_bytes() == b'3'
        assert queue.remove(row.id)
        assert not index.journal.folder.exists()
    finally:
        queue.stop()


def test_source_revision_queue_and_asset_guards(tmp_path):
    import os
    job = request(tmp_path)
    idx = make_index(job)
    commit(idx, 0, tmp_path/'first', b'first')
    store = RenderQueueStore(tmp_path/'q.json')
    row = _queue_entry(job, status='Rendering')
    store.save([row])
    source = Path(job.media_path)
    before = source.stat()
    replacement = tmp_path/'replacement'
    replacement.write_bytes(b'frames-b')
    replacement.replace(source)
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert source.stat().st_size == before.st_size
    assert source.stat().st_mtime_ns == before.st_mtime_ns
    with pytest.raises(SourceChanged):
        commit(idx, 1, tmp_path/'other', b'wrong')
    assert not (idx.journal.folder/'1.json').exists()
    q = StudioRenderQueue('ffmpeg', store=store)
    try:
        r, = q.summaries()
        assert r['status'] == 'Failed' and '素材' in r['restart_error'] and not r['resumable']
        assert not q.resume(r['id']) and not q.running
        assert not Path(job.output_path).exists()
        current = make_index(request(tmp_path, 'explicit-new-request'))
        assert not current.restore(0, tmp_path/'not-used')
    finally:
        q.stop()


def test_replacement_font_and_edited_cue_reject_only_their_dependencies(tmp_path, monkeypatch):
    from hashlib import sha256
    fonts = tmp_path/'fonts'
    fonts.mkdir()
    font = fonts/'test.ttf'
    font.write_bytes(b'font-a')
    monkeypatch.setenv('WINDIR', str(tmp_path))
    ass = tmp_path/'cues.ass'
    def edit(text):
        ass.write_text('Dialogue: 0,0:00:01.00,0:00:02.00,Normal,,0,0,0,,' + text, 'utf8')
        job = request(tmp_path, text)
        job.settings.font_directory = str(fonts)
        job.ass_path = str(ass)
        job.export_context['ass_sha256'] = sha256(ass.read_bytes()).hexdigest()
        return make_index(job)
    first = edit('A')
    for i in range(4):
        commit(first, i, tmp_path/'unit', bytes([i]))
    changed = edit('B')
    assert [changed.restore(i, tmp_path/str(i)) for i in range(4)] == [True, False, True, True]
    commit(changed, 1, tmp_path/'new', b'new')
    font.write_bytes(b'font-b')
    fonts_changed = edit('B')
    assert fonts_changed.base['styles'] != changed.base['styles']
    assert not fonts_changed.restore(1, tmp_path/'invalid')
    assert fonts_changed.keys['audio'] == changed.keys['audio']


def test_no_part_without_fsynced_receipt_and_no_premature_index(tmp_path, monkeypatch):
    job = request(tmp_path)
    idx = make_index(job)
    commit(idx, 0, tmp_path/'a', b'a')
    def fail(path, body):
        raise OSError(28, 'disk full')
    with monkeypatch.context() as m:
        m.setattr(checkpoints, '_write', fail)
        with pytest.raises(OSError, match='disk full'):
            commit(idx, 1, tmp_path/'b', b'b')
    assert not idx.index.exists()
    assert checkpoints.pending_summary(job)['completed_segments'] == 1
    new = make_index(job)
    assert new.restore(0, tmp_path/'reused')
    assert not new.restore(1, tmp_path/'not-reused')
    assert not list(idx.journal.folder.glob('*.tmp'))


def test_cancel_overrides_pending_pause_and_is_durable(tmp_path):
    store = RenderQueueStore(tmp_path/'q.json')
    queue = StudioRenderQueue('ffmpeg', store=store)
    try:
        job = request(tmp_path)
        handle = queue.adopt(job, threading.Event())
        assert queue.pause(handle.id)
        assert store.load()[0].status == 'Pausing'
        assert not queue.pause(handle.id)
        assert queue.cancel(handle.id)
        assert not queue.cancel(handle.id)
        assert store.load()[0].status == 'Cancelling'
        handle.cancelled()
        assert queue.summaries()[0]['status'] == 'Cancelled'
        assert not list(tmp_path.glob('*.cancel'))
    finally:
        queue.stop()


def test_adopted_commit_beats_late_pause(tmp_path):
    queue = StudioRenderQueue('ffmpeg', store=RenderQueueStore(tmp_path/'q.json'))
    order = []
    try:
        handle = queue.adopt(request(tmp_path), threading.Event(), on_success=lambda: order.append('saved'))
        queue.add_listener(lambda: order.append(queue.summaries()[0]['status']))
        assert queue.pause(handle.id)
        handle.succeeded()
        handle.succeeded()
        assert order == ['Pausing', 'saved', 'Completed']
    finally:
        queue.stop()


def test_foreground_failure_retained_once_or_note_survives_storage_failure(tmp_path):
    store = RenderQueueStore(tmp_path/'q.json')
    q = StudioRenderQueue('ffmpeg', store=store)
    job = request(tmp_path)
    job.export_project_data = SubtitleProject(media=StudioMedia(job.media_path)).to_dict()
    commit(make_index(job), 0, tmp_path/'unit', b'abc')
    try:
        with pytest.raises(OSError, match='disk full'):
            with noted_run(job, folder=tmp_path/'running', on_failure=q.retain_failure) as note:
                raise OSError('disk full')
        assert note and not note.exists()
        assert not q.retain_failure(job, 'duplicate')
        r, = q.summaries()
        assert r['status'] == 'Failed' and r['resumable'] and '清理' in r['advice']
        assert not q.running
        def fail(*_):
            raise PermissionError('locked')
        with pytest.raises(RuntimeError, match='encoder stopped'):
            with noted_run(job, folder=tmp_path/'other', on_failure=fail) as retained:
                raise RuntimeError('encoder stopped')
        assert retained and retained.is_file()
    finally:
        q.stop()


def test_space_estimates_and_speed_follow_real_ticks(tmp_path, monkeypatch):
    job = request(tmp_path)
    job.duration_seconds = 6 * 3600
    job.settings.quality_mode = 'vbr'
    output, cache = estimate(job)
    assert output > 2*cache > 0
    values = iter((output+cache-1, 720*1024**2, 16*1024**2))
    monkeypatch.setattr(checkpoints.shutil, 'disk_usage', lambda _: SimpleNamespace(free=next(values)))
    monitor = SpaceWatch(job)
    assert '可能不足' in monitor.check()
    monitor.last -= 3
    assert '仅余' in monitor.check()
    monitor.last -= 3
    with pytest.raises(OSError, match='空间不足'):
        monitor.check()
    meter = DeliveryMeter(0)
    ticks = [{'stage':'encode', 'out_time_us':str(x*1000000)} for x in (1, 4)]
    meter.update(job, ticks[0], 1)
    meter.update(job, ticks[1], 2)
    assert float(ticks[1]['instant_speed']) == 3 and float(ticks[1]['average_speed']) == 2
    assert int(ticks[1]['eta_seconds']) == 10798


def test_long_projects_bound_the_work_without_altering_encoder_gop(tmp_path):
    job = request(tmp_path)
    job.duration_seconds = 6 * 3600.
    job.settings.gop = 15
    index = make_index(job)
    assert job.settings.gop == 15
    assert 1 < len(index.parts) <= 20000
    assert index.parts[0][0] == 0 and index.parts[-1][1] == 648000
    assert all(a[1] == b[0] and b[0] % 15 == 0 for a, b in zip(index.parts, index.parts[1:]))
    assert not index.journal.ready


@pytest.mark.parametrize('codec,mode,expected', [('hevc', 'full', 'H.264'), ('h264', 'smart', '高速')])
def test_no_unsafe_resume_just_because_a_partial_file_exists(tmp_path, codec, mode, expected):
    job = request(tmp_path)
    job.settings.codec = codec
    job.settings.encoder = 'auto'
    job.export_context['delivery_mode'] = mode
    orphan = tmp_path/'out.partial.mp4'
    orphan.write_bytes(b'not a checkpoint')
    store = RenderQueueStore(tmp_path/'q.json')
    store.save([_queue_entry(job,status='Rendering')])
    q = StudioRenderQueue('ffmpeg', store=store)
    try:
        r, = q.summaries()
        assert not r['resumable'] and not r['completed_segments'] and expected in r['recovery_reason']
        assert orphan.read_bytes() == b'not a checkpoint'
    finally:
        q.stop()


@pytest.mark.parametrize('status', ['Rendering', 'Queued'])
def test_missing_preview_subtitles_bind_only_an_identical_private_copy(tmp_path, monkeypatch, status):
    from hashlib import sha256
    job = request(tmp_path)
    ass = tmp_path / 'snapshot.ass'
    data = b'Dialogue: 0,0:00:00.00,0:00:01.00,Normal,,0,0,0,,example'
    ass.write_bytes(data)
    job.ass_path = str(ass)
    job.export_context.update(ass_sha256=sha256(data).hexdigest())
    checkpoints.preserve_ass(job, data)
    entry = _queue_entry(job, status=status)
    store = RenderQueueStore(tmp_path / 'q.json')
    store.save([entry])
    ass.unlink()
    q = StudioRenderQueue('ffmpeg', store=store)
    try:
        assert not q.summaries()[0]['restart_error']
        monkeypatch.setattr(q, '_ensure_worker_locked', lambda: None)
        assert (q.resume_waiting() if status == 'Queued' else q.resume(entry.id))
        assert not ass.exists()
        captured = Path(q.jobs()[0].job.ass_path)
        assert captured.name == 'captions.ass' and captured.read_bytes() == data
        assert q.pause(entry.id)
    finally:
        q.stop()
    captured.write_bytes(b'changed')
    assert '快照已改变' in store.load()[0].restart_error


def test_journal_header_recovery_and_protected_route(tmp_path):
    job = request(tmp_path)
    index = make_index(job)
    commit(index, 1, tmp_path/'block', b'good')
    (index.journal.folder/'plan.json').write_bytes(b'{')
    assert checkpoints.pending_summary(job)['completed_segments'] == 1
    store = RenderQueueStore(tmp_path / 'q.json')
    item = _queue_entry(job, status='Rendering')
    item.job.export_context['delivery_mode'] = 'auto'
    store.save([item])
    blocked, = store.load()
    assert blocked.status == 'Failed' and '快照' in blocked.restart_error
    assert not Path(job.output_path).exists()


def test_unknown_volume_clock_does_not_trigger_full_scan_per_gop(tmp_path):
    job = request(tmp_path)
    job.export_context['source_versions']['files'][job.media_path] = 'bytes:' + 'a'*64
    assert '文件版本' in checkpoints.unavailable_reason(job)


def test_clear_history_keeps_both_failed_and_cancelled_parts(tmp_path):
    queue_store = RenderQueueStore(tmp_path/'q.json')
    jobs = []
    for i, state in enumerate(('Completed', 'Failed', 'Cancelled')):
        task = request(tmp_path, str(i))
        task.output_path = str(tmp_path / f'{i}.mp4')
        if state != 'Completed':
            commit(make_index(task), i, tmp_path/'unit', bytes([i]))
        jobs.append(_queue_entry(task, status=state))
    queue_store.save(jobs)
    q = StudioRenderQueue('ffmpeg', store=queue_store)
    try:
        assert q.clear_finished() == 1
        assert [r['status'] for r in q.summaries()] == ['Failed', 'Cancelled']
        assert all(r['resumable'] for r in q.summaries())
    finally:
        q.stop()


def test_foreground_shutdown_retains_note_but_explicit_cancel_does_not(tmp_path, monkeypatch):
    from twobyteasr.exports import export_scratch
    job = request(tmp_path)
    job.export_project_data = SubtitleProject(media=StudioMedia(job.media_path)).to_dict()
    folder = tmp_path / 'render-queue-work/running'
    with pytest.raises(InterruptedError):
        with noted_run(job, folder=folder, interrupted=lambda: False) as note:
            raise InterruptedError('user cancelled')
    assert not note.exists()
    with pytest.raises(InterruptedError):
        with noted_run(job, folder=folder, interrupted=lambda: True) as note:
            raise InterruptedError('app closing')
    assert note.is_file()
    monkeypatch.setattr(export_scratch, 'owner_alive', lambda _: False)
    q = StudioRenderQueue('ffmpeg', store=RenderQueueStore(tmp_path/'q.json'))
    try:
        row, = q.summaries()
        assert row['status'] == 'Interrupted' and not q.running and not note.exists()
    finally:
        q.stop()


def test_no_silent_checkpoint_mode_without_persistent_request(tmp_path, monkeypatch):
    from twobyteasr.storage import atomic_files
    job = request(tmp_path)
    job.export_project_data = SubtitleProject(media=StudioMedia(job.media_path)).to_dict()
    def fail(*_):
        raise OSError(28, 'disk full')
    monkeypatch.setattr(atomic_files, 'write_bytes_atomic', fail)
    with pytest.raises(OSError, match='断点任务无法保存'):
        with noted_run(job, folder=tmp_path/'running'):
            pytest.fail('encoder must not start without its queue record')
    job.settings.incremental = False
    with noted_run(job, folder=tmp_path/'running') as note:
        assert note is None


def test_private_mux_input_replacement_is_not_the_validated_checkpoint(tmp_path):
    job = request(tmp_path)
    index = make_index(job)
    path = tmp_path/'part.mp4'
    commit(index, 0, path, b'GOOD')
    index.journal.verify_working()
    path.write_bytes(b'OOPS')
    with pytest.raises(SourceChanged):
        index.journal.verify_working()
    next_run = make_index(job)
    assert next_run.restore(0, tmp_path/'copy')
    assert (tmp_path/'copy').read_bytes() == b'GOOD'


def test_continuous_fallback_cleans_only_its_own_caption_cache(tmp_path):
    from hashlib import sha256
    from twobyteasr.exports.smart_render import render_studio_job
    task = request(tmp_path)
    task.settings.codec = 'hevc'
    task.settings.encoder = 'libx265'
    ass = tmp_path/'snapshot.ass'
    raw = b'[Script Info]'
    ass.write_bytes(raw)
    task.ass_path = str(ass)
    task.export_context['ass_sha256'] = sha256(raw).hexdigest()
    def publish(tool, job, **kwargs):
        assert list(checkpoints.segment_root(job).glob('pending/*/captions.ass'))
        job.completion_metadata['published_monotonic'] = 2.
        return job.output_path
    assert render_studio_job.__wrapped__('ffmpeg', task, publish) == task.output_path
    assert not list(checkpoints.segment_root(task).glob('pending/*/captions.ass'))
    assert ass.read_bytes() == raw


def test_frozen_film_receipt_precedes_first_observer_and_persists(tmp_path):
    from hashlib import sha256
    from twobyteasr.exports.export_validation import publish_output
    from twobyteasr.exports.output_collection import Collection, _output_proof
    from tests.test_output_collection import source
    from tests.test_n14_export_queue import wait_until
    job = request(tmp_path)
    film = Path(job.output_path)
    book = Collection(source(Path(job.media_path)), tmp_path/'trial.outputs.json')
    key = book.add('one')
    job.export_context.update(output_collection_id=key)
    original, other = b'first bytes', b'other bytes'
    store = RenderQueueStore(tmp_path/'queue.json')

    def render(tool, task, *, progress, cancelled):
        progress({'film_sha256':sha256(other).hexdigest()})
        part = tmp_path/'stage.mp4'
        part.write_bytes(original)
        publish_output(part, film, task, {'format':{'duration': '4'}}, cancelled=cancelled)

    q = StudioRenderQueue('ffmpeg', store=store, runner=render)
    try:
        queued = q.enqueue_id(job, on_success=lambda: film.write_bytes(other))
        wait_until(lambda: not q.unfinished_count())
        row, = q.summaries()
        assert row['status'] == 'Completed'
        assert row['film_sha256'] == sha256(original).hexdigest()
    finally:
        q.stop()
    assert store.load()[0].progress['film_sha256'] == sha256(original).hexdigest()
    book._record(key, 'running', [], job_id=queued, target=str(film), submitted_proof='submitted')
    with pytest.raises(ValueError, match='交付內容不符'):
        book._check_artifact(key, film, publish=True, producer=row['film_sha256'])
    assert not book._data['films'][key].get('rendered_proof')
    film.write_bytes(original)
    book._check_artifact(key, film, producer=row['film_sha256'])
    cover = film.with_suffix('.cover.png')
    cover.write_bytes(b'cover')
    book._check_artifact(key, film, cover=True, publish=True)
    assert book._check_artifact(key, film, cover=True, final_inputs='new-token') == _output_proof(
        film, 'new-token', True)
    film.write_bytes(other)
    with pytest.raises(ValueError, match='替換'):
        book._check_artifact(key, film, cover=True, publish=True)
    assert film.read_bytes() == other and cover.read_bytes() == b'cover'


def test_ordinary_export_does_not_hash_a_movie_for_the_batch(tmp_path, monkeypatch):
    from twobyteasr.exports import delta_export
    from twobyteasr.exports.export_validation import publish_output
    job = request(tmp_path)
    job.settings.incremental = False
    job.export_context.update(queue_job_id='ordinary')
    staged = tmp_path/'stage.mp4'
    staged.write_bytes(b'film')
    monkeypatch.setattr(delta_export, 'transfer', lambda *a: pytest.fail('unexpected full scan'))
    publish_output(staged, Path(job.output_path), job, {'format':{'duration':'4'}})
    assert Path(job.output_path).read_bytes() == b'film'
    assert 'film_sha256' not in job.completion_metadata


@pytest.mark.parametrize("action", ["change-source", "cancel"])
def test_digest_can_be_cancelled_and_final_publication_rechecks_the_source(tmp_path, action):
    """Do not trust an input version observed before hashing a large output."""
    from twobyteasr.exports.export_validation import publish_output
    job = request(tmp_path)
    job.export_context.update(output_collection_id='collection', queue_job_id='index')
    job.overwrite_existing = True
    target = Path(job.output_path)
    target.write_bytes(b'previous successful delivery')
    staged = tmp_path/'private.mp4'
    staged.write_bytes(b'a'*(4*1024**2))
    checks = []
    def cancelled():
        checks.append(1)
        if len(checks) == 3:
            if action == "cancel":
                return True
            Path(job.media_path).write_bytes(b'new recording')
        return False
    with pytest.raises(InterruptedError if action == "cancel" else SourceChanged):
        publish_output(staged, target, job, {'format': {'duration':'4'}}, cancelled=cancelled)
    assert len(checks) >= 3 and not job.completion_metadata.get('published_monotonic')
    assert target.read_bytes() == b'previous successful delivery'
    assert staged.stat().st_size == 4*1024**2
