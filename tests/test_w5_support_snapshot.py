"""Exercise the same ZIP, session, engine receipts and Qt export entry used by the problem dialog."""
from hashlib import sha256
import json
from types import SimpleNamespace as NS
import zipfile

import pytest

from twobyteasr.diagnostics import support_bundle, support_snapshot
from twobyteasr.diagnostics.event_log import EventStore
from twobyteasr.exports.render_coverage import CoverageLog

# Deliberately fake values only. Split paths so the test itself contains no profile path.
PRIVATE = '未公开的字幕A9'
SECRET = 'fabricated_private_value_X7'
PERSON = 'SamplePersonZ'
LOCATION = 'C:' + '/Users/' + PERSON + '/draft.srt'


@pytest.fixture
def store(tmp_path):
    recorder = EventStore(tmp_path / 'user/logs/diagnostic-sessions')
    try:
        yield recorder
    finally:
        recorder.close_store(clean=True)


def inspect_zip(target):
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        for name in archive.namelist():
            raw = name + '\n' + archive.read(name).decode('utf8')
            for forbidden in (PRIVATE, SECRET, PERSON, LOCATION, 'device_unique_id'):
                assert forbidden not in raw and json.dumps(forbidden)[1:-1] not in raw
        manifest = json.loads(archive.read('manifest.json'))
        assert not manifest['content_included'] and 'selected-content.json' not in archive.namelist()
        assert any(row['name'] == 'diagnostics.json' for row in manifest['files'])
        return json.loads(archive.read('diagnostics.json'))


def export(store, **kwargs):
    target = store.root.parent / 'test.zip'
    result = support_bundle.export_report(target, root=store.root, scope='session', instance=store, **kwargs)
    assert result['bytes'] == target.stat().st_size
    return inspect_zip(target)


def write_job(store, job, receipt):
    folder = store.root.parent.parent / 'SubtitleStudioPreview/logs/exports' / job / PRIVATE
    folder.mkdir(parents=True)
    manifest = dict(job_id=job, render_coverage=receipt, input_path=LOCATION, text=PRIVATE,
                    runtime={'argv0': LOCATION}, last_encoding={'raw': SECRET}, burn_in={'visibility': {PRIVATE: True}})
    (folder / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
    store.record('video.export.completed', dict(result='completed', task_id=job))


def page():
    # Legacy project layout with arbitrary extension names and private data.
    clip = NS(effects={'blur': {'name': PRIVATE}, 'chromaKey': {'enabled': False},
                       'blendMode': 'normal', PRIVATE: {'path': LOCATION}})
    project = NS(project_id=PRIVATE, video_tracks=[NS(clips=[clip])],
                 audio_tracks=[NS(clips=[NS(effects={})]), NS(clips=[])],
                 speakers=[NS(name=PRIVATE)], cues=[NS(effect_id='none', text=PRIVATE),
                                                     NS(effect_id=PRIVATE, text=PRIVATE)], generation_metadata={})
    player = NS(graphics_level=1, graphics_failure=((PRIVATE, LOCATION), 0, False), _decode_guard=NS(count=1),
                observed_properties=lambda: {'current-vo': 'gpu-next', 'hwdec-current': 'd3d11va-copy',
                                             'driver': SECRET, 'video-codec': PRIVATE, 'path': LOCATION})
    project.generation_metadata['translations'] = {'c1': 'api-key=' + SECRET}
    selected = NS(id='c1', text=PRIVATE, start_ms=0, end_ms=1600)
    return NS(project=project, video=NS(controller=player), timeline=None, _cue_lookup={'c1': selected},
              selected_cue_ids=lambda: ['c1'], selected_cue_id='c1')


def test_one_click_snapshot_joins_live_counts_and_published_receipts(store, tmp_path, monkeypatch):
    from twobyteasr.exports import export_acceleration
    from twobyteasr.projects import unified_document
    from twobyteasr.diagnostics.native_ownership import record_write
    monkeypatch.setattr(export_acceleration, 'device_observation', lambda: dict(
        driver='591.00', total_vram_bytes=8 * 1024**3, free_vram_bytes=1024**3, device='device_unique_id'))
    session = NS(broken=False, client=NS(lost=False))
    record_write(session, 'delta')
    monkeypatch.setattr(unified_document, 'attached', lambda project: session)
    worker = tmp_path / 'test-worker.exe'
    worker.write_bytes(b'unexecuted test binary')
    monkeypatch.setenv('TWOBYTE_RENDER_WORKER', str(worker))
    store.session['build'] = {'source_sha256': 'e' * 64, 'version': '1.2.3'}
    store._write_session()
    log = CoverageLog()
    reason = '快速引擎未启用或未安装'
    log.observe('studio_route', {'status': 'unsupported', 'reason': reason})
    log.observe('packet_fallback', {'reason': f'{PRIVATE} {LOCATION} {SECRET}'})
    transition = 'ordinary CUDA plus bounded opaque transition is not applicable'
    log.observe('transition_cuda_fallback', {'reason': transition})
    log.observe('phase_finished', {'name': 'validation_finished', 'seconds': 0.14})
    log.observe('phase_finished', {'name': PRIVATE, 'seconds': 0.4})
    receipt = log.finish(dict(render_coverage={'engine': 'static_cuda', 'encoder': 'h264_nvenc',
                                                'output_frames': 42}, output_path=LOCATION), None)
    write_job(store, 'a' * 32, receipt)
    write_job(store, 'b' * 32, dict(engine='rust', published=False, fallback_reasons=[]))
    for _ in range(10):
        store.record('ai.validation', dict(task_id='not-an-export'))
    data = export(store, studio=support_snapshot.capture_studio(page()))
    assert data['build']['source_sha256'] == 'e' * 64
    hashes = data['build']['files_sha256_at_collection']
    assert hashes['rust_render'] == sha256(worker.read_bytes()).hexdigest()
    assert len(hashes['python_host']) == 64
    assert data['hardware']['memory']['available_bytes'] > 0
    assert data['hardware']['nvidia_device_0']['driver'] == '591.00'
    assert data['hardware']['nvidia_device_0']['free_vram_bytes'] == 1024**3
    assert data['project'] == dict(cue_count=2, speaker_count=1, caption_track_count=1, video_track_count=1,
                                   audio_track_count=2, video_clip_count=1, audio_clip_count=1,
                                   effect_types=dict(blur=1, other=1, caption=1), source='open_project')
    engines = data['engines']
    assert engines['core']['accepted']['delta'] == 1
    assert engines['observed_write_routes'] == ['delta']
    assert engines['core']['modules']['rust-document']['bound'] is True
    assert engines['core']['modules']['rust-render']['selected'] is None
    assert engines['published_engines'] == ['static_cuda']
    playback = engines['playback']
    assert playback['engine'] == 'mpv' and playback['current-vo'] == 'gpu-next'
    assert playback['hwdec-current'] == 'd3d11va-copy' and playback['graphics_level'] == 1
    assert playback['fallback_reasons'] == [
        dict(reason='mpv_access_violation', previous_graphics_level=0, repeated=False),
        dict(reason='d3d11_decode_failure', accepted_software_retries=1)]
    failed, published = engines['exports']
    assert failed['engine'] is None and failed['published'] is False
    assert published['encoder'] == 'h264_nvenc' and published['output_frames'] == 42
    assert published['fallback'] is True
    assert published['fallback_reasons'] == [{'stage': 'studio_route', 'reason': reason},
                                              {'stage': 'packet_fallback', 'reason': 'detail_withheld'},
                                              {'stage': 'transition_cuda_fallback', 'reason': transition}]
    assert published['stage_seconds'] == {'validation_finished': .14}


def test_selected_window_has_last_50_key_events_and_distributions(store):
    store.set_detailed(30)
    for index in range(55):
        store.record('operation.end', dict(duration_ms=index, result='completed', action='cue.edit'))
    store.record('STUDIO_STATE', dict(player={'current-vo': 'gpu', 'hwdec-current': 'no'}))
    store.record('PROJECT_SCALE', dict(cues=321, speakers=2, audio_tracks=3, video_tracks=2))
    store.record('GC_PAUSE', dict(duration_ms=10, generation=2))
    store.record('GUI_STALL', dict(duration_ms=700, samples=5, stacks=[dict(frames=[PRIVATE])]))
    store.record('operation.end', dict(duration_ms=880, action='project.save', slow=True))
    for index in range(120):
        store.record('telemetry.sample', dict(index=index))
    data = export(store)
    assert data['engines']['playback']['hwdec-current'] == 'no'
    assert data['project']['cue_count'] == 321 and data['project']['effect_types'] is None
    rows = data['recent_operations']
    assert len(rows) == 50 and rows[0]['duration_ms'] == 8
    assert rows[-1]['action'] == 'project.save'
    stats = data['duration_distribution']
    assert stats['gc']['max_ms'] == 10 and stats['stall']['max_ms'] == 700
    assert stats['slow']['count'] == 2 and stats['all']['p95_ms'] == 54 and stats['all']['max_ms'] == 880


def test_no_free_text_or_private_paths_in_any_default_member(store):
    store.record('THREAD_EXCEPTION', dict(exception={'chain': [{'type': 'ValueError', 'detail': PRIVATE,
        'frames': [{'module': LOCATION, 'function': SECRET, 'line': 12}]}]},
        traceback=PRIVATE, note=SECRET, error_message=PRIVATE, selected_ids=[PRIVATE], fallback_reason=SECRET,
        translation=PRIVATE, body=SECRET, details={'custom': SECRET}, custom={PRIVATE: True}, stats={SECRET: 72}),
        message=PRIVATE)
    store.playback_capture = dict(private=SECRET, nested={'description': PRIVATE}, cwd=LOCATION)
    (store.directory / 'worker-fault.txt').write_text(
        f'Current thread 0x00000001 {SECRET}\n  File "{LOCATION}", line 32 in {PRIVATE}\n'
        f'  File "{PRIVATE}.py", line 88 in {SECRET}\n', encoding='utf8')
    data = export(store, settings={'models': {'polish_model': SECRET}, 'language': PRIVATE},
                  report={'report_id': SECRET})
    fault = data['thread_faults'][0]
    assert fault['event_name'] == 'thread.exception'
    assert fault['exception']['chain'][0]['type'] == 'ValueError'
    assert data['crash_records'][0]['kind'] == 'worker'
    assert any('line 88' in line for line in data['crash_records'][0]['lines'])


def test_no_receipts_or_missing_gpu_does_not_invent_evidence(store, monkeypatch):
    from twobyteasr.exports import export_acceleration
    def broken():
        raise OSError(SECRET)
    monkeypatch.setattr(export_acceleration, 'device_observation', broken)
    data = export(store)
    assert data['engines']['exports'] == []
    assert data['engines']['playback'] is None and data['project'] is None
    assert data['hardware']['nvidia_device_0']['free_vram_bytes'] is None
    assert data['duration_distribution']['all']['p95_ms'] is None


def test_legacy_fields_are_not_a_free_text_channel(store):
    disguised = SECRET.lower()
    marker = 'fictionalPrivateWord2238'
    store.losses[disguised] += 1
    store.record(SECRET, dict(phase=disguised, stage=disguised, reason_code=disguised,
                              error_code=disguised, stats={disguised: 1, PRIVATE: 2},
                              exception={'chain': [{'type': 'ValueError', 'frames': [
                                  {'module': disguised + '.py', 'function': disguised, 'line': 33}]}]}))
    store.record(marker, dict(status=marker, error_code=marker, unknown=marker))
    store.record('data.commit', dict(reason_code=902010007, api_key=902010007))
    store._write_session()
    forged = {'project': {'text': PRIVATE, 'effect_types': {SECRET: 1}},
              'player': {'path': LOCATION},
              'core': {'writer': False, 'proxy': False, 'timeline': False,
                       'media_index': False, 'accepted': {SECRET: 1}}}
    data = export(store, studio=forged,
                  settings={'_missing': [dict(reason=disguised, detail=disguised, field=disguised)]})
    assert data['project'] is None and data['engines']['playback'] is None
    assert not data['engines']['observed_write_routes']
    with zipfile.ZipFile(store.root.parent / 'test.zip') as archive:
        for name in archive.namelist():
            raw = archive.read(name).decode('utf8').lower()
            assert disguised not in raw and marker.lower() not in raw and '902010007' not in raw
    with pytest.raises(ValueError):
        support_bundle.export_report(store.root.parent / 'invalid.zip', root=store.root, scope=SECRET)


def test_edited_observation_and_header_metadata_are_rechecked(store, monkeypatch):
    monkeypatch.setattr(support_bundle, '_report_build', lambda data: {
        'app_version': PRIVATE, 'build_channel': SECRET, 'git_sha': LOCATION, 'source_sha256': PRIVATE})
    live = support_snapshot.capture_studio(page())
    live.project.update(text=PRIVATE, cue_count=SECRET)
    live.project['effect_types'][PRIVATE] = 1
    live.player.update(path=LOCATION, **{'hwdec-current': SECRET})
    live.player['fallback_reasons'][0]['reason'] = PRIVATE
    live.core.update(writer=SECRET, accepted={SECRET: 1, 'native': PRIVATE})
    result = export(store, studio=live)
    assert 'cue_count' not in result['project']
    assert result['engines']['core']['accepted']['native'] == 0
    assert result['engines']['core']['modules']['rust-document']['bound'] is None


def test_explicit_attachment_is_separate_and_path_and_key_scrubbed(store):
    target = store.root.parent / 'attachment.zip'
    store.record('problem.marked', {})
    rows = [{'subtitle_id': 'c1', 'text': PRIVATE, 'translation': 'apiKey=' + SECRET},
            {'subtitle_id': LOCATION, 'text': 'Bearer ' + SECRET, 'translation': LOCATION},
            {'subtitle_id': 'c3', 'text': 'file:%2F%2F%2FUsers%2F' + PERSON, 'translation': {'nested': SECRET}}]
    support_bundle.export_report(target, root=store.root, instance=store, content=rows,
                                 description='token=' + SECRET)
    with zipfile.ZipFile(target) as archive:
        assert json.loads(archive.read('manifest.json'))['content_included']
        for name in archive.namelist():
            body = archive.read(name).decode('utf8')
            assert (PRIVATE in body) == (name == 'selected-content.json')
            assert SECRET not in body and PERSON not in body and LOCATION not in body


def test_problem_dialog_click_records_live_page_on_owner_thread(store, monkeypatch):
    import threading
    import time
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog, QWidget
    from twobyteasr.diagnostics import editor_diagnostics, support_dialog
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    monkeypatch.setattr(editor_diagnostics, '_INSTANCE', store)
    monkeypatch.setattr(editor_diagnostics, 'install_early', lambda: store)
    target = store.root.parent / 'dialog.zip'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **kw: (str(target), ''))
    ident = threading.get_ident()
    threads = []
    original = support_snapshot._hardware
    def observe(rows):
        threads.append(threading.get_ident())
        return original(rows)
    monkeypatch.setattr(support_snapshot, '_hardware', observe)
    studio = page()
    props = studio.video.controller.observed_properties()
    def player():
        threads.append(threading.get_ident())
        return props
    studio.video.controller.observed_properties = player
    def wait(predicate):
        limit = time.monotonic() + 10
        while not predicate() and time.monotonic() < limit:
            app.processEvents()
            time.sleep(.01)
        assert predicate()
    view = support_dialog.open_support_dialog(owner, studio)
    try:
        wait(lambda: view.isVisible() and view.export.isEnabled() and hasattr(view, '_data'))
        assert view.content.isEnabled() and not view.content.isChecked() and view.content_preview.isHidden()
        view.content.setChecked(True)
        preview = view.content_preview.toPlainText()
        assert PRIVATE in preview and SECRET not in preview
        view.content.setChecked(False)
        QTest.mouseClick(view.export, Qt.MouseButton.LeftButton)
        wait(lambda: view._result is not None and not view._exporting)
        assert 'error' not in view._result
        assert threads[0] == ident and threads[1] != ident
        assert inspect_zip(target)['project']['cue_count'] == 2
        assert view.folder.isEnabled() and view.note.text()
        if app.platformName() == 'windows':
            assert view.windowHandle().isExposed()
            QTest.qWait(250)
            frame = view.grab().toImage()
            assert not frame.isNull()
            colors = {frame.pixel(x, y) for x in range(0, frame.width(), 19)
                      for y in range(0, frame.height(), 19)}
            assert len(colors) > 10
    finally:
        view.close()
        wait(lambda: not view._jobs)
        owner.close()
        app.processEvents()


def test_hex_like_private_job_is_joined_but_only_an_alias_leaves_the_machine(store):
    job = 'dae80b51' * 4
    write_job(store, job, dict(engine='rust', published=True, fallback_reasons=[]))
    data = export(store)
    row, = data['engines']['exports']
    assert row['engine'] == 'rust' and row['job_id'] != job
    with zipfile.ZipFile(store.root.parent / 'test.zip') as archive:
        for name in archive.namelist():
            assert job not in name and job.encode() not in archive.read(name)
        assert row['job_id'].encode() in archive.read('events.jsonl')
        assert any(row['job_id'] in name for name in archive.namelist())


def test_real_camera_and_card_layout_counts_catalog_effects_without_arbitrary_names(store):
    live = page()
    live.project.studio_state = {'codeClips': {'asset': {'name': SECRET}}}
    live.project.style_recipes = {'r': {'webTheme': {'name': PRIVATE}}}
    live.project.cues[0].style_id = 'r'
    clip = live.project.video_tracks[0].clips[0]
    clip.asset_id = 'asset'
    clip.effects = {'video_keyframes': {'scale': [1, 1.25]}, 'fxStack': [
        {'id': 'rgb_split', 'params': {'label': PRIVATE}},
        {'id': 'datamosh', 'enabled': False}, {'id': SECRET}]}
    store.record('operation.end', {'duration_ms': 40})
    captured = support_snapshot.capture_studio(live)
    assert captured.project
    captured.project['effect_types']['fx:' + SECRET] = 1
    counts = export(store, studio=captured)['project']['effect_types']
    assert counts == dict(caption=1, web_caption=1, video_keyframes=1, code_clip=1, other=1, **{'fx:rgb_split': 1})
