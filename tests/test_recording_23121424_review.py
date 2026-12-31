"""Local replay of the Dec 2 report's cue deltas, FireRed timestamps and polish receipts."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
import subtitle_core as legacy
import moss_firered_pipeline as pipeline
from twobyteasr.glossary.source_review_policy import preserve_source_for_delivery
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition.independent_review import KEY, reading_run
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.correction_safety import apply_correction_edits
from twobyteasr.subtitle_rules.studio_qc import review_candidates
from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand

SAMPLE = json.loads((Path(__file__).parent/'fixtures/recording_23121424_review.json').read_text('utf8'))
TITLE = '绝区零新版本！抽挽昼！'


def project_for(row, *, words=True):
    cue = StudioCue('selected', row['start_ms'], row['end_ms'], row['primary'], speaker_id='S02')
    project = SubtitleProject(StudioMedia('recording.mp4', duration_ms=238083), cues=[cue])
    cue.evidence_refs = ['moss']
    project.asr_evidence['moss'] = dict(start_ms=cue.start_ms, end_ms=cue.end_ms, speaker_id=cue.speaker_id,
                                        moss_text=cue.text, primary_source='moss-host')
    tokens = row['words']
    window = (dict(start=tokens[0]['start'], end=tokens[-1]['end'], words=tokens,
                   text=''.join(t['text'] for t in tokens)) if words else
              dict(start=cue.start_ms/1000, end=cue.end_ms/1000, text=row['reading']))
    run = reading_run('firered', 'local', 'independent_text_and_timing', [window],
                      job_id='recording', language='zh', coverage=(0, 238083))
    project.generation_metadata.update(language={'code': 'zh'}, **{KEY: [run]})
    return project, cue


@pytest.mark.parametrize('row', SAMPLE['candidates'], ids=lambda r: str(r['start_ms']))
def test_reported_reading_selects_and_undoes(row):
    project, cue = project_for(row)
    expected = {177600: '稳重', 28167: '知更鸟用凯撒专武还是不错', 100717: 'OKOK',
                225133: '心有点虚弱', 236967: 'OK'}[cue.start_ms]
    if cue.start_ms in (28167, 100717, 236967):
        assert expected == row['human']
    candidates = review_candidates(project, cue)
    assert candidates[1].text == expected and 'FireRed' in candidates[1].sources
    assert not candidates[1].context_only
    command = AdoptReviewCandidateCommand(project, cue.id, expected, 'now')
    command.redo()
    assert cue.text == expected
    command.undo()
    assert cue.text == row['primary']


def test_r_review_card_adopts_measured_reading(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    row = next(r for r in SAMPLE['candidates'] if r['primary'] == '我心在滴血')
    project, cue = project_for(row)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, 'load', lambda *_a, **_k: None)
    monkeypatch.setattr(page, '_generate_waveform', lambda *_a, **_k: None)
    try:
        page.resize(1280, 800)
        page.open_project(save_project(project, tmp_path/'sample.2byteproj'))
        page.show()
        from PySide6.QtTest import QTest
        for _ in range(120):
            if page.project and cue.id in page._cue_lookup:
                break
            QTest.qWait(25)
        assert page.project and cue.id in page._cue_lookup
        page._refresh_review_risks()
        page.select_cue(cue.id)
        page.timeline.setFocus()
        assert page._dispatch_shortcut_sequence('R')
        layout = page.review_dock_candidate_layout
        for _ in range(120):
            cards = (layout.itemAt(i).widget() for i in range(layout.count()))
            card = next((c for c in cards if getattr(getattr(c, '_candidate', None), 'text', '')
                         == '心有点虚弱'), None)
            if card is not None and page._review_mode and not card.visibleRegion().isEmpty():
                break
            QTest.qWait(25)
        assert card is not None, (page.save_state.text(), page.selected_cue_id, page._review_mode,
                                  getattr(page, '_review_candidates', ()))
        assert card.isEnabled() and not card.visibleRegion().isEmpty()
        from PySide6.QtCore import Qt
        QTest.mouseClick(card, Qt.MouseButton.LeftButton)
        assert page.project.cues[0].text == '心有点虚弱'
        page.undo_stack.undo()
        assert page.project.cues[0].text == row['primary']
    finally:
        page.close_page()
        page.deleteLater()


def test_segment_only_distinguishes_title_spelling_and_speaker():
    # Deliberate counterfactual: the actual AED read 稳重. An AED that did
    # return the human spelling 挽昼 must also survive the same review path.
    row = dict(SAMPLE['candidates'][0], reading='挽昼')
    project, cue = project_for(row, words=False)
    assert review_candidates(project, cue)[1].text == '挽昼'
    project.cues.append(StudioCue('other', cue.start_ms, cue.end_ms, '其他', speaker_id='S01'))
    assert len(review_candidates(project, cue)) == 1


def test_source_windows_require_one_complete_same_media_clip(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.timeline import studio_edit_sequence as timeline
    row = next(r for r in SAMPLE['candidates'] if r['start_ms'] == 100717)
    project, cue = project_for(row)
    project.render_settings['_cue_domain'] = 'timeline'
    clip = SimpleNamespace(source_in_ms=cue.start_ms, timeline_in_ms=0,
                           timeline_out_ms=cue.end_ms-cue.start_ms, source_path=project.media.path)
    cue.start_ms, cue.end_ms = 0, clip.timeline_out_ms
    clips = [clip]
    monkeypatch.setattr(timeline, 'runtime_of', lambda _: SimpleNamespace(visible_segments=lambda *_: clips))
    from twobyteasr.recognition.independent_review import supplemental_readings
    assert supplemental_readings(project, cue) == (('firered', 'okok'),)
    clip.source_path = 'other.wav'
    assert supplemental_readings(project, cue) == ()
    clip.source_path = project.media.path
    clips.append(clip)
    assert supplemental_readings(project, cue) == ()


def test_unmeasured_aed_window_can_only_supply_a_whole_sentence():
    from twobyteasr.recognition.independent_review import firered_source_run, supplemental_readings
    row = next(r for r in SAMPLE['candidates'] if r['start_ms'] == 236967)
    project, cue = project_for(row)
    project.generation_metadata[KEY] = [firered_source_run({'segments': [
        dict(start=cue.start_ms/1000, end=cue.end_ms/1000, text='ok', timestamp_reliability='estimated',
             tokens=[dict(start=237, end=237.1, text='broken')])]},
        job_id='test', language='zh', coverage=(0,238083), input_identity={})]
    assert supplemental_readings(project, cue) == (('firered', 'ok'),)
    cue.end_ms -= 500
    assert supplemental_readings(project, cue) == ()


def test_text_disagreement_does_not_lock_firered_times():
    row = next(r for r in SAMPLE['candidates'] if r['start_ms'] == 100717)
    primary = dict(text=row['primary'], speaker='S02', start=row['start_ms']/1000,
                   end=row['end_ms']/1000, timestamp_source='api_native')
    seg, = pipeline.build_alternate_primary_segments([primary], row['words'], legacy, 'api')
    assert seg.firered_text.lower() == 'okok' and seg.text == '好的'
    assert seg.firered_end == seg.firered_start == 0 and not seg.timing_locked
    assert seg.final_timing_owner == 'API native sentence timestamps'
    segments = pipeline.build_alternate_primary_segments(
        [primary, dict(primary, speaker='S01', text='嗯')], row['words'], legacy, 'api')
    assert all(s.overlapping_speaker_conflict and not s.firered_text for s in segments)


def test_exact_firered_vote_does_not_authorize_distant_sound():
    edits = [{'from': '晚昼', 'to': '晚秋'}]
    with activate_runtime_context(task()):
        final, applied = apply_correction_edits('就是晚昼', ['就是晚秋'], edits,
                                                independent_sources=[('firered', '就是晚秋')])
    assert final == '就是晚昼' and not applied


def test_a_quantity_the_ai_changed_is_never_delivered():
    source = SpeechSegment(1, 0, 1, '四十抽', .8, [])
    result = deepcopy(source)
    result.text = '400抽'
    result.caption_arbitration['terminology_polish'] = dict(input_text='四十抽', final_text=result.text,
        number_events=[dict(start=0, end=2, source='四十', value='40', output_start=0, output_end=2)])
    with activate_runtime_context(task()):
        preserve_source_for_delivery([source], [result], record=lambda *a, **k: None)
    # Its own number is written as digits (2026-12-23: a local rule, no AI receipt); the AI's 400 waits for review.
    assert source.text == '40抽' and '400' not in source.text


def task(qwen='off', polish=True, digits=True):
    return RuntimeContext(task_language='zh', requested_language='zh', asr_settings_snapshot={
        'models': {'primary_asr_backend': 'api', 'firered_asr_backend': 'local', 'qwen_asr_backend': qwen},
        'switches': {'enable_ai_polish': polish, 'prefer_arabic_numbers': digits}})


@pytest.mark.parametrize('original,old,new,reading,title,rule', [
    ('知更鸟用凯撒专五还是不错', '专五', '专武', '知更鸟用凯撒专武还是不错', '', 'two_source_firered_spelling'),
    ('就是知更鸟配晚昼配凯撒', '晚昼', '挽昼', '稳重', TITLE, 'two_source_title_homophone'),
])
def test_two_source_verified_edits_reach_manual_proposals(original, old, new, reading, title, rule):
    params = dict(independent_sources=[('firered', reading)], media_title=title)
    edit = {'from': old, 'to': new, 'start': original.index(old), 'end': original.index(old)+len(old)}
    with activate_runtime_context(task()):
        final, applied = apply_correction_edits(original, [reading], [edit], **params)
        assert final == original.replace(old, new) and applied[0]['rule_id'] == rule
        source = SpeechSegment(1, 0, 1, original, .8, [])
        analysis = deepcopy(source)
        analysis.text = final
        analysis.caption_arbitration['terminology_polish'] = dict(input_text=original, accepted_edits=applied)
        preserve_source_for_delivery([source], [analysis], record=lambda *a, **k: None)
        proposal, = source.caption_arbitration['terminology_polish']['proposed_edits']
        assert source.text == original and proposal['from'] == old and proposal['to'] == new
    with activate_runtime_context(task('local')):
        assert apply_correction_edits(original, [reading], [edit], **params)[0] == original
    with activate_runtime_context(task()):
        assert apply_correction_edits(original, [], [edit], independent_sources=[])[0] == original
        assert apply_correction_edits(original, [reading], [edit], protect_primary_speaker=True, **params)[0] == original


@pytest.mark.parametrize('polish,digits', [(True, True), (False, True), (True, False)])
def test_delivery_writes_numbers_on_own_words_with_or_without_ai(polish, digits):
    baseline, analyzed = [], []
    for i, detail in enumerate(SAMPLE['numbers']):
        text = detail['input_text']
        source = SpeechSegment(i+1, 0, len(text), text, .8, [WordUnit(k, k+1, c, .8) for k,c in enumerate(text)])
        result = deepcopy(source)
        result.text = detail['final_text']
        result.caption_arbitration['terminology_polish'] = deepcopy(detail)
        baseline.append(source)
        analyzed.append(result)
    summary = {'term_context': {}}
    with activate_runtime_context(task(polish=polish, digits=digits)):
        preserve_source_for_delivery(baseline, analyzed, record=lambda *a, **k: None, summary=summary)
    for source, detail in zip(baseline, SAMPLE['numbers']):
        e, = detail['number_events']
        original = detail['input_text']
        delivered = digits
        expected = original.replace(e['source'], e['value']) if delivered else original
        assert source.text == expected
        assert ''.join(w.text for w in source.words).replace(' ', '') == expected.replace(' ', '')
        if delivered:
            event, = source.caption_arbitration['numeric_formatting'][-1]['events']
            assert (event['audio_start'], event['audio_end']) == (e['start'], e['end'])
    assert summary['body_edits_applied'] == (len(baseline) if digits else 0)
