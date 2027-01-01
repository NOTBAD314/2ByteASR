"""Replay the actual worker manifest and serialized evidence without loading a model or calling a service."""
import json
from pathlib import Path
import sys

import numpy as np
import pytest
import subtitle_core as core

from twobyteasr.recognition import asr, local_language_recovery as local
from twobyteasr.recognition.transcript_acceptance import register_candidate


def worker_fixture(tmp_path, monkeypatch, break_first=False):
    model = tmp_path / 'model'
    model.mkdir()
    (model / 'config.json').write_text('{}')
    monkeypatch.setattr(asr, 'resolve_qwen_asr_local_source', lambda: str(model))
    monkeypatch.setattr(asr, '_main_worker_python', lambda: sys.executable)
    calls = []

    def worker(command, output, **kwargs):
        jobs = json.loads(Path(command[command.index('--manifest')+1]).read_text('utf8'))['jobs']
        calls.append([job['segment_id'] for job in jobs])
        results = []
        for job in jobs:
            assert len(np.load(job['path'], allow_pickle=False)) == job['samples']
            loop = break_first and len(calls) == 1 and job['segment_id'] == 1
            results.append(dict(job, text='No more looping.' if not loop else 'go now ' * 30,
                                language='English', request_language=job['language'],
                                generation=dict(output_tokens=20, eos_observed=True, token_limit_reached=False,
                                                repetition_loop=loop, stop_reason='repetition_loop' if loop else 'eos')))
        return dict(results=results)
    monkeypatch.setattr(asr, '_run_isolated_asr_worker', worker)
    return calls


def test_loop_rejected_on_first_run_and_only_bad_pcm_window_retried(tmp_path, monkeypatch):
    calls = worker_fixture(tmp_path, monkeypatch, break_first=True)
    audio = np.ones(16000*60, dtype='f')
    with pytest.raises(RuntimeError):
        local.recognize_range(audio, 0, len(audio), language='en', cache_root=tmp_path)
    assert not list(tmp_path.glob('*/accepted.json'))
    result = local.recognize_range(audio, 0, len(audio), language='en', cache_root=tmp_path, retry=True)
    assert calls[1] == [1] and result['resumed_windows'] == len(calls[0]) - 1


@pytest.mark.parametrize('bad', ['stop_reason', 'repetition_loop', 'missing', 'pcm', 'language'])
def test_bad_completed_cache_is_rejected_and_left_intact(tmp_path, monkeypatch, bad):
    calls = worker_fixture(tmp_path, monkeypatch)
    audio = np.ones(16000*60, dtype='f')
    def run():
        return local.recognize_range(audio, 0, len(audio), language='en', cache_root=tmp_path,
                                     acoustic_samples=local.acoustic_windows(len(audio)))
    result = run()
    local.validate_candidate(result, audio, 'en')
    row = result['rows'][1]
    if bad == 'stop_reason':
        row['generation']['stop_reason'] = 'repetition_loop'
    elif bad == 'repetition_loop':
        row['generation']['repetition_loop'] = True
    elif bad == 'missing':
        result['rows'].pop(1)
    elif bad == 'pcm':
        row['pcm_sha256'] = 'not the submitted samples'
    else:
        row['request_language'] = 'Italian'
    path, = tmp_path.glob('*/accepted.json')
    path.write_text(json.dumps(result))
    before = path.read_bytes()
    with pytest.raises(RuntimeError):
        run()
    with pytest.raises(RuntimeError):
        local.validate_candidate(result, audio, 'en')
    assert path.read_bytes() == before and len(calls) == 1


@pytest.mark.parametrize('seconds', [6, 7, 8])
def test_one_short_recording_is_not_three_language_witnesses(tmp_path, monkeypatch, seconds):
    calls = worker_fixture(tmp_path, monkeypatch)
    audio = np.ones(16000 * seconds, dtype='f')
    assert local.acoustic_windows(len(audio)) == [(0, len(audio))]
    candidate = local.recognize_range(audio, 0, len(audio), language='en', cache_root=tmp_path,
                                      acoustic_samples=[(0, len(audio))]*3)
    assert calls == [[1, 2]]
    candidate['acoustic_samples'] *= 3
    state = dict(identity=dict(requested_language='en'), ranges=[dict(id='gap', status='pending',
                 attempts=[], start_sample=0, end_sample=len(audio))])
    decision = register_candidate(state, 'gap', candidate)
    assert decision['ranges'][0]['status'] == 'pending'
    assert decision['ranges'][0]['attempts'][0]['acoustic_languages'] == ['en']


def test_real_slot_identity_survives_arbitration_and_serialization(monkeypatch):
    from twobyteasr.subtitle_rules.polishing import _voting_references
    from twobyteasr.subtitle_rules.correction_safety import build_strong_reference_consensus_hint
    from twobyteasr.recognition.review_decision import ReviewGate
    import moss_firered_pipeline as pipeline
    monkeypatch.setattr(core, 'FIRERED_ASR_BACKEND', 'local', raising=False)
    monkeypatch.setattr(core, 'QWEN_ASR_BACKEND', 'local', raising=False)
    heard = '那我们看他怎么操作了'
    segment = core.SpeechSegment(1, 0., 3., '那我们看他怎么操坐了', .6, [], primary_source='moss-dialogue',
                                 firered_text=heard, qwen_asr_text=heard, alternate_text=heard)
    segment.caption_arbitration['source_models'] = dict(primary='moss', timeline='whisper-turbo', review='whisper_turbo')
    with core.capture_review_items():
        pipeline.reconcile_firered_moss_qwen([segment], core)
    restored, = core.deserialize_segments(json.loads(json.dumps(core.serialize_segments([segment]))))
    assert restored.text == '那我们看他怎么操坐了'
    texts, notes = ReviewGate([restored], terms=()).witnesses(restored, dict(firered=heard, qwen=heard))
    assert not texts['qwen'] and notes['qwen'] == 'same_model_as_the_other_witness'
    assert _voting_references(restored) == [heard]
    restored.firered_start, restored.firered_end = 0., 3.
    restored.qwen_text = heard
    assert not pipeline._real_three_source_cue_evidence([restored])
    assert build_strong_reference_consensus_hint(restored) is None


def test_full_voice_evidence_pages_reach_last_row(monkeypatch, tmp_path):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QApplication, QComboBox, QWidget, QPushButton
    from twobyteasr.recognition.voice_evidence import record_lines, KEPT_UNCONFIRMED
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.app.completion_review import open_current_review, PAGE_SIZE
    from twobyteasr.i18n import tr
    rows = [core.SpeechSegment(i, i*2, i*2+1, f'第{i}句', .9, [], primary_source='moss-dialogue')
            for i in range(1, 206)]
    events = []
    monkeypatch.setattr(core, 'record_run_event', lambda event, **fields: events.append((event, fields)))
    with core.capture_review_items() as items:
        record_lines(core, [(r.start, r.end, r.text*50, 'nothing_to_hear') for r in rows], rows,
                     source='moss', stage='moss_host_assembly')
    assert all(len(data['lines']) == 205 and data['source'] == 'moss' for _, data in events)
    assert events[0][1]['lines'][-1]['text'] == rows[-1].text*50
    assert len(items) == 205 and items[-1]['reason'] == KEPT_UNCONFIRMED
    project = SubtitleProject(StudioMedia('fixture.mp4', duration_ms=420000),
        cues=[StudioCue(str(r.segment_id), r.start*1000, r.end*1000, r.text, evidence_refs=[f'segment:{r.segment_id}']) for r in rows])
    project.asr_evidence = {f"segment:{r['segment_id']}":r for r in core.serialize_segments(rows)}
    project = SubtitleProject.from_dict(json.loads(json.dumps(project.to_dict())))
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    window.result_task_selector = QComboBox(window)
    window.result_task_selector.addItem('fixture')
    window._completion_tasks = [('record', project)]
    window._completion_task_key = str
    window._completion_task_evidence = {'record': {'display_payload': {'review_items':items}}}
    seen = []
    def inspect():
        dialog = window._current_review_dialog
        try:
            tree = dialog._review_tabs.currentWidget()
            forward = next(b for b in dialog.findChildren(QPushButton) if b.text() == tr('下一页'))
            for n in range(3):
                seen.append(tree.topLevelItemCount())
                if n < 2:
                    forward.click()
            seen.append(tree.topLevelItem(4).data(0, Qt.ItemDataRole.UserRole)['segment_id'])
            if app.platformName() == 'windows':
                dialog.repaint()
                image = dialog.screen().grabWindow(int(dialog.winId()))
                seen.append(not image.isNull() and image.save(str(tmp_path/'last.png')))
        finally:
            dialog.reject()
    QTimer.singleShot(240, inspect)
    open_current_review(window)
    assert seen == [PAGE_SIZE, PAGE_SIZE, 5, 205] + ([True] if app.platformName() == 'windows' else [])
    window.close()


def test_strict_fusion_rollback_keeps_final_ids_and_model_sources():
    from moss_firered_pipeline import _fusion_sources
    from twobyteasr.recognition.language_guard import protect_fusion
    host = core.SpeechSegment(1, 2., 3., '这是原来的一句话', .9, [], primary_source='moss-dialogue')
    added = core.SpeechSegment(1, 0., 1., 'これは日本語です', .8, [], primary_source='moss-dialogue-qwen-restored')
    originals = [host]
    host.segment_id = 2
    rows = [added, host]
    before = _fusion_sources(rows, originals, primary_model='moss', axis_model='', review_model='whisper')
    host.text = 'これは日本語です'
    other, reverted = protect_fusion(before, rows, dict(strict=True, language='zh'), lambda *a, **k: None)
    assert other is added and other.caption_arbitration['language_guard']['pending']
    assert reverted.segment_id == 2 and reverted.text == '这是原来的一句话'
    assert reverted.caption_arbitration['source_models'] == dict(primary='moss', timeline='', review='whisper')
