"""Wave 3-A: source-level contracts with offline transports and isolated preferences."""
import json
from contextlib import nullcontext
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import pytest

from tests.test_ai_failure_escalation import checked, cue, ids_of, install
from tests.test_stage9_cache_and_budget import context


@pytest.mark.parametrize("whole_file", [False, True])
def test_cloud_upload_overlaps_aed_but_aed_waits_for_vad(whole_file):
    from twobyteasr.recognition.pipeline_runtime import run_cloud_acoustic_lanes
    uploaded, vad_ready, aed_started = Event(), Event(), Event()
    legacy = SimpleNamespace(capture_review_items=lambda: nullcontext([]), extend_review_items=lambda _: None)

    def vad():
        if whole_file:
            assert uploaded.wait(2)
        vad_ready.set()
        return ["region"]

    def primary():
        if not whole_file:
            assert vad_ready.is_set()
        uploaded.set()
        assert aed_started.wait(2)
        return "primary"

    def evidence():
        assert vad_ready.is_set() and uploaded.wait(2)
        aed_started.set()
        return "tokens"

    assert run_cloud_acoustic_lanes(legacy, primary, vad, evidence, whole_file=whole_file,
                                    cancel_poll=lambda: None) == ("primary", ["region"], "tokens")


@pytest.mark.parametrize('backend,url,early', [
    ('api', 'https://fixture.invalid', True),
    ('api', 'https://openrouter.ai/api/v1/audio/transcriptions', True),
    ('api', 'http://127.0.0.1:9999', False),
    ('api', 'https://[::1]:3443', False), ('api', 'https://192.168.1.2/api', False),
    ('api', 'https://machine.local/api', False), ('api', 'https://localhost.:8000', False),
    ('qwen_local', '', False)])
def test_process_media_admits_only_remote_primary(monkeypatch, tmp_path, backend, url, early):
    import numpy as np
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition import asr_progress, speaker_strategy
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.providers.mosi_asr import MODEL

    class Routed(BaseException):
        pass

    context = RuntimeContext(requested_language='auto')
    context.asr_endpoint_snapshot = dict(provider='mosi_moss_pro', protocol='mosi_transcriptions', model=MODEL, url=url)
    is_mai = 'openrouter.ai' in url
    if is_mai:
        from twobyteasr.providers.mai_transcribe import GATEWAY_25
        context.asr_endpoint_snapshot.update(provider='openrouter_word', protocol='openrouter_verbose_json', model=GATEWAY_25)
        (tmp_path / 'primary_api.json').touch()  # An old cache must not gate upload on VAD.
    media = tmp_path / 'source.mp4'
    media.write_bytes(b'isolated transport')
    started, ready, aed, finished = Event(), Event(), Event(), Event()
    def primary(*args):
        started.set()
        if early:
            assert aed.wait(2)
        finished.set()
        return [dict(start=0, end=1, text='今天天气真好', speaker='S01')]
    def vad(*args):
        if is_mai:
            assert started.wait(2)
            assert aed.wait(2)
        ready.set()
        return [dict(start=0, end=1)]
    def acoustic(*args, speech_regions=None):
        if is_mai:
            assert speech_regions is None and not ready.is_set()
        else:
            assert speech_regions is not None and ready.is_set()
        assert started.wait(2) and finished.is_set() != early
        aed.set()
        return []
    legacy = SimpleNamespace(RUNTIME_SETTINGS={}, PRIMARY_ASR_BACKEND=backend, FIRERED_ASR_BACKEND='local',
        PARALLEL_GPU_ASR=True, PARALLEL_CPU_VAD=True, USE_FIRERED_BOUNDARY_REFINEMENT=True, AUDIO_SAMPLE_RATE=16000,
        reset_review_items=lambda:None, output_paths_for_media=lambda _:('unused','unused'), detect_timeline_fps=lambda _:24,
        media_cache_context=lambda _:{'cache_dir':str(tmp_path),'identity':{'media':'test'}}, begin_media_report=lambda *args:None,
        run_timed_stage=lambda index,total,label,resource,run:run(), run_cached_stage=lambda name,cache,run,**kw:run(),
        load_shared_audio=lambda *args:np.zeros(16000*91,dtype=np.float32), record_run_event=lambda *args,**kw:None,
        capture_review_items=lambda:nullcontext([]), extend_review_items=lambda rows:None,
        transcribe_primary_reference=primary, transcribe_firered_reference=acoustic)
    monkeypatch.setattr(pipeline,'_script_paths',lambda _:dict(firered_vad='',firered_worker='',main_python='',firered_source=''))
    monkeypatch.setattr(pipeline,'_moss_stage_signature',lambda _: {})
    monkeypatch.setattr(pipeline,'_cloud_hint_signature',lambda *args: {})
    monkeypatch.setattr(pipeline,'_gpu_runtime_snapshot',lambda: {})
    monkeypatch.setattr(asr_progress,'api_local_admission',lambda *args,**kw:{'admitted':True})
    monkeypatch.setattr(pipeline,'detect_lightweight_vad',vad)
    monkeypatch.setattr(pipeline,'_run_audited_model_stage',lambda *args,runner,**kw:runner())
    def routed(*args,**kw):
        raise Routed()
    monkeypatch.setattr(speaker_strategy,'resolve',routed)
    with pytest.raises(Routed):
        pipeline.process_media(str(media),1,1,legacy,context)
    assert ready.is_set() and finished.is_set() and aed.is_set() == early


def test_whole_file_cache_preserves_valid_legacy_signature(monkeypatch, tmp_path):
    from tests.test_language_stage_scheduling import _whole_file_run
    from twobyteasr.recognition import cache
    validate = cache.cached_stage_is_valid
    accepted = []

    def seed_old_format(stage, context, signature):
        assert signature['vad'][0]['processing_only']
        cache.store_cached_stage_value(stage, context, ['already transcribed'], extra_signature=signature)
        assert not validate(stage, {**context, 'identity': {'media': 'different'}}, signature)
        accepted.append(validate(stage, context, signature))
        return accepted[-1]

    monkeypatch.setattr(cache, 'cached_stage_is_valid', seed_old_format)
    result = _whole_file_run(monkeypatch, tmp_path, cached=True)
    assert accepted == [True] and result.signatures['primary_api']['vad'][0]['processing_only']


def test_settings_save_only_on_accept_and_home_freezes_existing_keys(tmp_path, monkeypatch):
    import copy
    import os
    import subtitle_core
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QComboBox
    from twobyteasr.app.application_settings import completion_export_options
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    from twobyteasr.app.ui import MainWindow
    app = QApplication.instance() or QApplication([])
    settings = QSettings('2ByteASR', '2ByteASR')
    settings.setValue('subtitle/home_export_format', 'srt')
    monkeypatch.setattr(subtitle_core, 'RUNTIME_SETTINGS', copy.deepcopy(subtitle_core.RUNTIME_SETTINGS))
    home = MainWindow([], subtitle_core, object(), None)
    def open_dialog():
        dialog = ApplicationSettingsDialog(None, {}, tmp_path/'Projects', browse=lambda *args:None,
                                           clear_recent=lambda:None, reset_layout=lambda:None)
        for index in range(dialog.navigation.count()):
            if '工程' in dialog.navigation.item(index).text():
                dialog.navigation.setCurrentRow(index)
                break
        dialog.show()
        app.processEvents()
        return dialog
    try:
        # The home widget tree exists before onboarding is shown.
        assert not any(combo.findData('both') >= 0 and combo.findData('srt') >= 0
                       for combo in home.findChildren(QComboBox))
        dialog = open_dialog()
        combo = dialog.completion_format
        assert combo.currentData() == 'srt' and not dialog.completion_labels.isEnabled()
        combo.setCurrentIndex(combo.findData('txt'))
        from PySide6.QtWidgets import QMessageBox
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Discard)
        dialog.reject()
        assert completion_export_options()['home_export_format'] == 'srt'
        dialog = open_dialog()
        combo = dialog.completion_format
        combo.setCurrentIndex(combo.findData('both'))
        dialog.completion_labels.setChecked(True)
        assert combo.isVisible() and dialog.completion_labels.isEnabled()
        if os.environ.get('W3A_UI_PROOF'):
            from PySide6.QtWidgets import QScrollArea
            scroll = next(area for area in dialog.findChildren(QScrollArea) if area.isAncestorOf(combo))
            scroll.ensureWidgetVisible(dialog.completion_labels)
            app.processEvents()
            assert dialog.grab().save(os.path.join(os.environ['W3A_UI_PROOF'],'settings.png'))
        dialog.accept()
        switches = home._run_settings_snapshot()['switches']
        assert switches['home_export_format'] == 'both' and switches['label_combined_txt']
        home._studio_recognition_context = {'snapshot': {'range_ms': [0, 1000]}}
        assert 'home_export_format' not in home._run_settings_snapshot()['switches']
    finally:
        home.hide()
        home.deleteLater()
        app.processEvents()


def test_ass_import_preview_save_reopen_and_file_export(tmp_path):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project, load_project
    from twobyteasr.projects.subtitle_import import prepare_import
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    from twobyteasr.studio.subtitle_import_ass import parse_ass_placements
    app = QApplication.instance() or QApplication([])
    path = tmp_path/'anchors.ass'
    header = '[Script Info]\nPlayResX: 640\nPlayResY: 360\n[V4+ Styles]\nFormat: Name, Alignment, MarginL, MarginR, MarginV\nStyle: MyStyle,9,11,13,17\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    tags = ['{' + rf'\an{align}\pos(-2.50, 44.25)' + '}' for align in range(1, 10)]
    tags += [r'{\t(0,20,\an7)\move(10,20,30,40,100,500)}', '']
    path.write_text(header + ''.join(f'Dialogue: 0,0:00:{index:02d}.00,0:00:{index+1:02d}.00,MyStyle,,0,0,0,,{tag}字幕{index}\n'
                                     for index, tag in enumerate(tags)), 'utf-8-sig')
    project = SubtitleProject(StudioMedia(''), render_settings={'_cue_domain':'timeline'}, edit_sequence={'empty_timeline':True})
    plan = prepare_import(project, [path])
    assert not plan.failures
    stack = QUndoStack()
    stack.push(ImportSubtitlesCommand(project, plan))
    stack.undo()
    assert not project.cues
    stack.redo()
    project_file = tmp_path/'anchors.2byteproj'
    save_project(project, project_file)
    path.unlink()
    project = load_project(project_file)
    for index, cue in enumerate(sorted(project.cues, key=lambda row: row.start_ms)):
        snapshot = build_visual_cue_snapshot(project, cue.id)
        assert (snapshot.position_x, snapshot.position_y, snapshot.alignment) == (
            (-7.5,132.75,index+1) if index<9 else (30,60,9) if index==9 else (1881,51,9))
        assert snapshot.position_locked
    options = SubtitleExportOptions(formats=frozenset({'ass'}))
    output = export_subtitle_artifacts(project, tmp_path/'export', 'anchors', options)[0].path.read_text('utf-8-sig')
    assert 'PlayResX: 640' in output and 'PlayResY: 360' in output
    records = list(parse_ass_placements(output).values())
    assert len(records) == 11 and [row['alignment'] for row in records[:9]] == list(range(1,10))
    assert all(row['tag'] == r'\pos(-2.50, 44.25)' for row in records[:9])
    assert records[9]['tag'] == r'\move(10,20,30,40,100,500)'
    project.cues[0].transform['anchor_x'] = 0.0
    edited_anchor = export_subtitle_artifacts(project, tmp_path/'anchor-edit', 'anchor', options)[0].path.read_text('utf-8-sig')
    assert 'PlayResX: 1920' in edited_anchor
    del project.cues[0].transform['anchor_x']
    project.cues[0].transform['position_x'] = 222
    output = export_subtitle_artifacts(project, tmp_path/'edited', 'mixed', options)[0].path.read_text('utf-8-sig')
    records = list(parse_ass_placements(output).values())
    assert 'PlayResX: 1920' in output and records[0]['values'][0] != -7.5
    assert records[9]['values'] == [30,60,90,120,100,500]


def test_exported_libass_uses_imported_script_anchors(tmp_path):
    _verify_libass_anchors(tmp_path, preview=False)


def test_native_libass_preview_uses_imported_script_anchors(tmp_path):
    _verify_libass_anchors(tmp_path, preview=True)


def _verify_libass_anchors(tmp_path, *, preview):
    import os
    import shutil
    import subprocess
    from pathlib import Path
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.projects.subtitle_import import prepare_import
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    from twobyteasr.studio.studio_ass_flow import StudioAssFlowMixin
    from twobyteasr.rendering.ass_compiler import compile_ass_revision

    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('FFmpeg with libass required for pixel verification')
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(StudioMedia(''), render_settings={
        '_cue_domain': 'timeline', 'play_res_x': 640, 'play_res_y': 360}, edit_sequence={'empty_timeline': True})
    source = tmp_path / 'input.ass'
    source.write_text('[Script Info]\nPlayResX: 320\nPlayResY: 180\n[Events]\n'
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
        + '\n'.join(f'Dialogue: 0,0:00:0{index}.00,0:00:0{index+1}.00,Default,,0,0,0,,'
                    + '{' + rf'\an{anchor}\pos(160,90)' + '}HELLO' for index, anchor in enumerate([7, 3])), 'utf-8')
    plan = prepare_import(project, [source])
    assert len(plan.cues) == 2 and not plan.failures
    ImportSubtitlesCommand(project, plan).redo()
    if not preview:
        from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
        from twobyteasr.rendering.advanced_live_renderer import render_live_snapshot
        for cue, alignment in zip(sorted(project.cues, key=lambda item: item.start_ms), (7, 3)):
            snapshot = build_visual_cue_snapshot(project, cue.id)
            assert (snapshot.position_x, snapshot.position_y, snapshot.alignment) == (320, 180, alignment)
            image = render_live_snapshot(snapshot, width=640, height=360)
            scanlines = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())
            pixels = scanlines[:, :image.width() * 4].reshape(image.height(), image.width(), 4)
            ys, xs = np.where(pixels.min(axis=2) > 170)
            assert xs.size > 30
            bounds = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
            if alignment == 7:
                assert 317 <= bounds[0] <= 328 and 177 <= bounds[1] <= 192, bounds
            else:
                assert 308 <= bounds[2] <= 323 and 166 <= bounds[3] <= 183, bounds
    window = SimpleNamespace(project=project, _revision_store=None, _advanced_ass_hidden=set(),
                             _live_edit_text_overrides={}, _live_transform_overrides={}, _playback_mode='cut_preview')
    if preview:
        revision = StudioAssFlowMixin._ass_preview_revision(window)
        content = compile_ass_revision(revision)
    else:
        from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
        options = SubtitleExportOptions(formats=frozenset({'ass'}))
        content = export_subtitle_artifacts(project, tmp_path/'export-pixels', 'script', options)[0].path.read_text('utf-8-sig')
    from twobyteasr.studio.subtitle_import_ass import anchor_fields, parse_ass_placements
    placements = [anchor_fields(record, 640, 360) for record in parse_ass_placements(content).values()]
    assert [(rec['position_x'], rec['position_y'], rec['alignment']) for rec in placements] == [(320,180,7), (320,180,3)]
    (tmp_path/'canvas.ass').write_text(content, 'utf-8-sig')
    rendered = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=black:s=640x360:r=1:d=2', '-vf', 'ass=canvas.ass', '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1'],
        cwd=tmp_path, capture_output=True, check=True, timeout=15)
    frames = np.frombuffer(rendered.stdout, dtype=np.uint8).reshape(2, 360, 640)
    boxes = []
    for frame in frames:
        ys, xs = np.where(frame > 155)
        assert len(xs) > 30
        boxes.append((int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())))
    top_left, bottom_right = boxes
    assert 320 <= top_left[0] <= 340 and 180 <= top_left[1] <= 231, boxes
    assert 295 <= bottom_right[2] <= 320 and 127 <= bottom_right[3] <= 180, boxes
    if os.environ.get('W3A_UI_PROOF'):
        from PIL import Image
        name = 'ass-preview.png' if preview else 'ass-export.png'
        Image.fromarray(np.concatenate(frames, axis=1)).save(Path(os.environ['W3A_UI_PROOF'])/name)

def test_variant_discovery_shapes_support_and_stale_rejection():
    from twobyteasr.studio.subtitle_text_targets import TextEntry, TextTarget
    from twobyteasr.subtitle_rules.variant_unifier import Observation, discover, replacements
    texts = ['早安', '招安', '早安，早安！', '招安', '始主', '使主', '始主', '未来', '末来', '未来']
    entries = [TextEntry(TextTarget(str(i),'original','zh','host'), text, i*1000, (i+1)*1000, 'host')
               for i, text in enumerate(texts)]
    entries.append(TextEntry(TextTarget('translation','translation','zh','translation'), '招安', 0, 1000, 'host'))
    evidence = {'0': [Observation('OCR','早安',.93,'frame:0'), Observation('FireRed','早安',.8,'segment:0')]}
    groups = discover(entries, evidence, ('早安',))
    by_terms = {frozenset(g.forms):g for g in groups}
    group = by_terms[frozenset(('早安','招安'))]
    assert len(group.hits) == 5 and group.forms[0] == '早安' and group.score == sum(score for score, _ in group.reasons)
    assert len(group.evidence) == 2 and 0 < group.score <= 100
    assert frozenset(('始主','使主')) in by_terms and frozenset(('未来','末来')) in by_terms
    assert not by_terms[frozenset(('始主','使主'))].evidence
    current = {entry.key:entry.text for entry in entries}
    assert replacements(group, '招安', current) == {'0':'招安', '2':'招安，招安！'}
    with pytest.raises(ValueError, match='已变更'):
        replacements(group, '早安', dict(current, **{'1':'招安了'}))


def test_variant_card_real_page_buttons_evidence_and_single_undo(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QLabel, QPushButton
    from tests.test_glossary_proofread import APP, _page, _close, _save, _wait, _library, _wait_saved
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.recognition import visual_context as vc
    from twobyteasr.recognition.visual_ocr import OcrLine
    from twobyteasr.subtitle_rules import variant_unifier as rules
    page = _page()
    try:
        lib = _library('w3a-变体', ('样本名','样本名'))
        filename = _save(tmp_path, 'variants', [('aa',0,1000,'早安'),('bb',1100,1850,'招安'),
            ('cc',2400,3200,'早安！'),('dd',3500,4200,'招安。')], (lib,))
        project = load_project(filename)
        project.asr_evidence['segment:one'] = dict(firered_text='早安',firered_start=.1,firered_end=.8,firered_alignment_confidence=.9)
        project.cues[0].evidence_refs = ['segment:one']
        thumb = str(tmp_path/'fixture.png'); pixels = QImage(90,60,QImage.Format.Format_RGB32); pixels.fill(Qt.GlobalColor.darkCyan); assert pixels.save(thumb)
        frames = vc.FrameIndex([vc.EvidenceFrame(SimpleNamespace(path='fixture',start=0,end=1000),350,500,thumb,(OcrLine('早安',.95),))])
        original = rules.project_evidence
        monkeypatch.setattr(rules,'project_evidence',lambda p, entries, index:original(p,entries,frames))
        page.open_task(str(filename),project); assert _wait(page)
        page.target_combo.setCurrentIndex(page.target_combo.findData(lib)); page.show()
        played = []; monkeypatch.setattr(page,'_play',played.append)
        dialog = page._open_variant_review(); APP.processEvents()
        assert '4 次' in dialog.metrics.text() and '1 帧' in dialog.metrics.text() and dialog.canonical.currentData() == '早安'
        dialog.expand.click(); assert 'FireRed' in dialog.reasons.text() and dialog.findChildren(QLabel,'variantThumbnail')
        dialog.findChildren(QPushButton,'variantTime')[0].click(); assert played == ['aa']
        if os.environ.get('W3A_UI_PROOF'):
            APP.processEvents(); assert dialog.grab().save(str(Path(os.environ['W3A_UI_PROOF'])/'variants.png'))
        dialog.save_term.click(); assert '1 条别名' in dialog.status.text() and project.cues[1].text == '招安'
        dialog.unify.click(); assert [c.text for c in project.cues] == ['早安','早安','早安！','早安。']
        stack = page._standalone.session.undo_stack; assert stack.count() == 1
        stack.undo(); assert [c.text for c in project.cues] == ['早安','招安','早安！','招安。']
        dialog.close(); assert _wait_saved(page)
    finally:
        _close(page)


def test_remote_subtitle_limits_batch_ids_and_guardrails():
    from twobyteasr.providers.adaptive_chunks import budgeted_subtitle_batches
    from twobyteasr.providers.subtitle_request_policy import remote_subtitle_batch_limits
    snapshot = SimpleNamespace(kind='http', endpoint_identity='https://api.example.org/v1',
                               max_output_tokens=10000, enable_thinking=False)
    def caps(operation='polish', language='zh', **known):
        return remote_subtitle_batch_limits(snapshot, operation, language=language, known_limits=known)
    assert caps()[0] == 40 and caps('group')[0] == 40
    assert 1 <= caps(output_tokens=1024)[0] < 16
    assert 1 <= caps(context_tokens=12000)[0] < 32
    snapshot.enable_thinking = True
    assert caps()[0] < 100
    snapshot.enable_thinking = False
    rows = [SimpleNamespace(text='这次任务', segment_id=index) for index in range(1391)]
    chunks = budgeted_subtitle_batches(rows, caps())
    assert [len(batch) for batch in chunks] == [40]*34 + [31]
    assert [row for batch in chunks for row in batch] == rows
    chunks = budgeted_subtitle_batches(rows, caps(), isolate=lambda row: row.segment_id == 70)
    assert chunks[2] == [rows[70]] and [row for batch in chunks for row in batch] == rows
    assert caps(language='ja-JP') is None
    for endpoint in ('https://localhost/v1', 'https://192.168.0.1', 'https://[::1]/v1', 'http://api.example.org'):
        snapshot.endpoint_identity = endpoint
        assert caps() is None
    snapshot.endpoint_identity = 'https://[2606:4700:4700::1111]/v1'
    assert caps()[0] == 40
    snapshot.kind = 'cli'
    assert caps() is None


def test_large_json_isolation_spares_healthy_siblings_and_caps_fanout():
    from twobyteasr.providers.adaptive_chunks import SubtitleFormatIsolation
    guard = SubtitleFormatIsolation(144)
    healthy, pending = [], []
    def visit(ids):
        if 37 not in ids:
            healthy.extend(ids)
        elif guard.admit('parse_failure', len(ids)):
            middle = len(ids)//2
            visit(ids[:middle]); visit(ids[middle:])
        else:
            pending.extend(ids)
    visit(list(range(144)))
    assert pending == [37] and sorted(healthy + pending) == list(range(144))
    assert not guard.admit('authentication', 40) and not guard.admit('empty_response', 2, expired=True)
    assert not guard.admit('coverage_mismatch', 2, aborted=True)
    all_bad = SubtitleFormatIsolation(144)
    assert sum(all_bad.admit('structured_schema_error', 2) for _ in range(200)) == 16


def _cloud_batch_rows(runtime, count):
    runtime.task_language = runtime.requested_language = 'zh'
    snapshot = replace(runtime.provider_snapshot, enable_thinking=False, max_output_tokens=10000)
    runtime.provider_snapshot = snapshot
    runtime.polish_provider_snapshot = replace(snapshot, role='polish')
    rows = [cue(index, '解说台词') for index in range(1, count + 1)]
    for index, row in enumerate(rows):
        row.start, row.end = index * 2.5, index * 2.5 + 2
    return rows


def _group_boundaries(segments):
    return json.dumps({'boundaries': [segment['content_end'] for segment in segments]})


def test_production_cloud_batch_plan_and_prompt_prefix(context, monkeypatch):
    from twobyteasr.subtitle_rules import grouping, polishing
    _, runtime, _ = context
    rows = _cloud_batch_rows(runtime, 1391)
    batches = polishing.correction_batches(rows, runtime.polish_provider_snapshot)
    assert [len(batch) for batch in batches] == [40] * 34 + [31]
    assert [row.segment_id for batch in batches for row in batch] == list(range(1, 1392))
    prefixes = [polishing.call_correction_api(batch[:2], [], '', '', '同一工程', '', [], [], [],
                                               _messages_only=True)[0] for batch in batches]
    assert all(prefix == prefixes[0] for prefix in prefixes)
    plans = []
    monkeypatch.setattr(grouping, 'record_run_event', lambda name, **fields: plans.append((name, fields)))
    monkeypatch.setattr(grouping, 'post_chat_completion', lambda messages, **kwargs:
                        _group_boundaries(json.loads(messages[-1]['content'])['segments']))
    grouped = grouping.group_subtitles(rows[:145], provider_snapshot=runtime.provider_snapshot, max_workers=1)
    plan = next(fields for name, fields in plans if name == 'grouping_batch_plan')
    assert plan['max_rows'] == 40 and plan['batch_policy'] == 'remote_output_budget_v1'
    assert ''.join(row.text for row in grouped) == ''.join(row.text for row in rows[:145])


def test_production_polish_records_large_batches(context, monkeypatch):
    from twobyteasr.subtitle_rules import polishing
    _, runtime, _ = context
    rows = _cloud_batch_rows(runtime, 145)
    monkeypatch.setattr(polishing, 'PARALLEL_CLOUD_BATCHES', False)
    calls = install(monkeypatch, lambda messages, _: checked(messages))
    result = polishing.polish_subtitles(rows, '云端大批量回归')
    summary = runtime.polishing_summary
    assert summary['success_batches'] == 4 and summary['fallback_ids'] == []
    assert summary['success_ids'] == list(range(1, 146))
    assert sorted(index for ids, _, _ in calls for index in ids) == summary['success_ids']
    assert [row.text for row in result] == [row.text for row in rows]


def test_production_polish_isolates_one_malformed_row(context, monkeypatch):
    from twobyteasr.subtitle_rules import polishing
    _, runtime, _ = context
    rows = _cloud_batch_rows(runtime, 48)
    calls = install(monkeypatch, lambda messages, _: 'not json' if 13 in ids_of(messages) else checked(messages))
    result = polishing.call_correction_api(rows, [], '', '', '', '', [], [], [])
    assert set(result.failures) == {13} and result.succeeded == set(range(1, 49)) - {13}
    assert [13] in [ids for ids, _, _ in calls] and result[13] == rows[12].text


def test_production_grouping_isolates_one_malformed_row(context, monkeypatch):
    from twobyteasr.acceptance.line_answers import answer, full_request
    from twobyteasr.subtitle_rules import grouping
    _, runtime, _ = context
    rows = _cloud_batch_rows(runtime, 48)
    calls, fallbacks, events = [], [], []

    def complete(messages, **kwargs):
        body = json.loads(messages[-1]['content'])
        segments = full_request(body, events)['segments']
        ids = [segment['id'] for segment in segments]
        calls.append(ids)
        return 'not json' if 13 in ids else answer(body, [segment['content_end'] for segment in segments])

    def observe(name, **fields):
        events.append(dict(fields, event=name))
        if name == 'grouping_api_fallback':
            fallbacks.append(fields['source_processing_ids'])

    monkeypatch.setattr(grouping, 'post_chat_completion', complete)
    monkeypatch.setattr('twobyteasr.providers.provider_input_budget.retry_delay', lambda *args: 0)
    monkeypatch.setattr(grouping, 'record_run_event', observe)
    result = grouping.call_grouping_api(rows, provider_snapshot=runtime.provider_snapshot)
    assert fallbacks == [[13]] and [13] in calls
    assert ''.join(row.text for row in result) == ''.join(row.text for row in rows)
