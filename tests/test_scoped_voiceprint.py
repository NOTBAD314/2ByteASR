import copy

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, load_project
from twobyteasr.recognition.scoped_voiceprint import (apply_reviewed, cue_signature, proposals, sample_windows)
from twobyteasr.recognition.speaker_recovery import candidate_snapshot
from twobyteasr.timeline.studio_commands import RecoverSpeakersCommand


def project_fixture():
    labels = ['R001_S00','R002_S00','R003_S00']
    cues = [StudioCue(f'{label}-{i}', base+i*4000, base+i*4000+3000,
                      f'原文 {label} {i}', label)
            for label,base in zip(labels,(0,20000,40000)) for i in range(2)]
    raw = [dict(speaker=c.speaker_id,start=c.start_ms/1000,end=c.end_ms/1000,text=c.text) for c in cues]
    project = SubtitleProject(media=StudioMedia('',duration_ms=60000), cues=cues,
                              speakers=[StudioSpeaker(label) for label in labels])
    project.validate()
    project.generation_metadata['speaker_recovery'] = candidate_snapshot(raw,labels,source='native')
    project.generation_metadata['translations'] = {c.id:'翻译'+c.id for c in cues}
    return project


def voices(labels, vector=lambda label:[1.,0.,0.] if label != 'R003_S00' else [0.,1.,0.]):
    """Worker output: each label's two halves and whole voiceprint."""
    return {'0|'+label+key:vector(label) for label in labels for key in ('#0','#1','#w')}


def observations(project):
    samples = sample_windows(project.cues)
    return samples,voices({s['label'] for s in samples})


def test_same_voice_across_requests_is_a_review_candidate_only():
    project = project_fixture()
    before = copy.deepcopy(project.to_dict())
    samples,vectors = observations(project)
    report = proposals(project.cues,samples,vectors)
    assert report['groups'] == [['R001_S00','R002_S00']]
    # About 5.7 s of speech each: enough to suggest, not to merge unasked.
    assert report['automatic_groups'] == []
    assert project.to_dict() == before
    assert report['cue_signature'] == cue_signature(project.cues)


def test_same_request_labels_are_compared_but_overlap_conflicts():
    # 2026-10-28: a provider (MOSS Pro) may split one voice inside a request.
    project = project_fixture()
    project.cues[2].speaker_id = project.cues[3].speaker_id = 'R001_S01'
    samples = sample_windows(project.cues)
    report = proposals(project.cues,samples,voices({s['label'] for s in samples},lambda label:[1.,0.]))
    assert ['R001_S00','R001_S01','R003_S00'] in report['groups']
    assert all(item['same_request'] for item in report['pair_scores'] if item['labels'] == ['R001_S00','R001_S01'])
    assert not any(item['reason']=='same_request' for item in report['conflicts'])
    project = project_fixture()
    project.cues[2].start_ms,project.cues[2].end_ms = 1000,4000
    samples = sample_windows(project.cues)
    # The overlapping captions are not sampled; give both labels a second
    # clean half so the overlap itself, not missing evidence, bars the merge.
    samples += [dict(id='extra1',label='R001_S00',part=1,start=10,end=12.6),
                dict(id='extra2',label='R002_S00',part=1,start=30,end=32.6)]
    report = proposals(project.cues,samples,voices({s['label'] for s in samples},lambda label:[1.,0.]))
    assert any(item['reason']=='overlap' for item in report['conflicts'])
    assert not any('R001_S00' in g and 'R002_S00' in g for g in report['groups'])


def test_insufficient_and_inconsistent_samples_do_not_form_groups():
    project = project_fixture()
    samples,vectors = observations(project)
    vectors.pop('0|R002_S00#0')
    report = proposals(project.cues,samples,vectors)
    assert report['excluded']['R002_S00'] == 'insufficient_samples'
    assert not report['groups']
    samples,vectors = observations(project)
    vectors['0|R002_S00#1'] = [0.,0.,1.]
    report = proposals(project.cues,samples,vectors)
    assert report['excluded']['R002_S00'] == 'inconsistent_samples'
    assert not report['groups']


def test_one_caption_cannot_prove_a_voice_by_itself():
    project = project_fixture()
    project.cues = [cue for cue in project.cues if cue.id != 'R002_S00-1']
    only = next(cue for cue in project.cues if cue.id == 'R002_S00-0')
    only.end_ms = only.start_ms + 2000
    samples,vectors = observations(project)
    assert {s['part'] for s in samples if s['label']=='R002_S00'} == {0}
    vectors.pop('0|R002_S00#1')
    report = proposals(project.cues,samples,vectors)
    assert report['excluded']['R002_S00'] == 'insufficient_samples'
    assert not report['groups']


def test_voice_worker_cancellation_stops_owned_child(tmp_path):
    import sys
    import time
    from twobyteasr.recognition.service import CancelledError
    from twobyteasr.system.processes import run_speaker_embed_worker
    worker = tmp_path/'waiting_worker.py'
    worker.write_text('import time\ntime.sleep(60)\n',encoding='utf8')
    started = time.monotonic()
    with pytest.raises(CancelledError):
        run_speaker_embed_worker(worker_path=str(worker),main_python=sys.executable,manifest={},
                                 cancel_check=lambda:time.monotonic()-started>.4)
    assert time.monotonic()-started < 6


def test_recognition_records_candidates_and_keeps_labels_on_failure_or_cancel(monkeypatch,tmp_path):
    from types import SimpleNamespace
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition import scoped_voiceprint
    from twobyteasr.recognition.service import CancelledError, CancellationToken
    project = project_fixture()
    before = [cue.speaker_id for cue in project.cues]
    events, reviews, audited = [], [], []
    legacy = SimpleNamespace(SCRIPT_DIR=str(tmp_path),
        record_run_event=lambda name,**fields:events.append((name,fields)),
        add_review_item=lambda *args,**fields:reviews.append((args,fields)))
    token = CancellationToken()
    context = SimpleNamespace(cancellation_token=token)
    paths = {'speaker_embedding':'model','main_python':'python'}
    processing = {}
    report = {'groups':[['R001_S00','R002_S00']],'sample_counts':{'R001_S00':2,'R002_S00':2},
              'excluded':{},'conflicts':[]}
    monkeypatch.setattr(scoped_voiceprint,'analyze_audio',lambda *a,**k:report)
    pipeline.review_scoped_voiceprints(project.cues,object(),legacy,context,paths,processing,audited.append)
    assert processing['voiceprint_review'] == report and audited == ['voiceprint']
    assert [cue.speaker_id for cue in project.cues] == before
    assert any(name=='scoped_voiceprint_review' and not event['identity_confirmed'] for name,event in events)
    def fail(*args,**kwargs):
        raise RuntimeError('model missing')
    monkeypatch.setattr(scoped_voiceprint,'analyze_audio',fail)
    pipeline.review_scoped_voiceprints(project.cues,object(),legacy,context,paths,processing,audited.append)
    assert processing['voiceprint_review']['status']=='unavailable' and reviews
    assert [cue.speaker_id for cue in project.cues] == before
    token.cancel()
    with pytest.raises(CancelledError):
        pipeline.review_scoped_voiceprints(project.cues,object(),legacy,context,paths,processing,audited.append)


@pytest.mark.parametrize('legacy_version',[None,'scoped-ecapa-review-v5-long-recording'])
def test_reviewed_merge_is_atomic_undoable_and_survives_save(tmp_path,legacy_version):
    app = QApplication.instance() or QApplication([])
    project = project_fixture()
    samples,vectors = observations(project)
    report = proposals(project.cues,samples,vectors)
    if legacy_version:
        report['version'] = legacy_version
        report.pop('automatic_support',None)
    original = copy.deepcopy(project.to_dict())
    result = apply_reviewed(project,report)
    assert [c.text for c in result.cues] == [c.text for c in project.cues]
    assert result.generation_metadata['translations'] == project.generation_metadata['translations']
    assert result.generation_metadata['speaker_recovery']['voiceprint_review']['pair_scores'] == report['pair_scores']
    assert len(result.speakers) == 2
    from twobyteasr.recognition.speaker_recovery import apply_candidate_role
    split = apply_candidate_role(result,result.generation_metadata['speaker_recovery'],'R002_S00','unconfirmed')
    assert [cue.speaker_id for cue in split.cues] == [cue.speaker_id for cue in project.cues]
    stack = QUndoStack()
    stack.push(RecoverSpeakersCommand(project,result))
    assert len(project.speakers) == 2
    stack.undo()
    assert project.to_dict() == original
    stack.redo()
    restored = load_project(save_project(project,tmp_path/'review.2byteproj'))
    assert len(restored.speakers) == 2
    assert restored.generation_metadata['translations'] == original['generation_metadata']['translations']


def test_stale_or_human_confirmed_results_never_overwrite():
    project = project_fixture()
    samples,vectors = observations(project)
    report = proposals(project.cues,samples,vectors)
    project.cues[0].text = '人工修改'
    with pytest.raises(ValueError,match='变化'):
        apply_reviewed(project,report)
    project = project_fixture()
    samples,vectors = observations(project)
    report = proposals(project.cues,samples,vectors)
    project.generation_metadata['speaker_recovery']['roles']['R002_S00'] = 'main'
    with pytest.raises(ValueError,match='人工确认'):
        apply_reviewed(project,report)
    # A choice made for another speaker does not block undecided labels.
    project = project_fixture()
    samples,vectors = observations(project)
    report = proposals(project.cues,samples,vectors)
    project.generation_metadata['speaker_recovery'].update(confirmed_by='user')
    project.generation_metadata['speaker_recovery']['roles']['R003_S00'] = 'main'
    assert len(apply_reviewed(project,report).speakers) == 2


def test_manual_name_is_not_overwritten_by_a_suggestion():
    project = project_fixture()
    samples,vectors = observations(project)
    report = proposals(project.cues,samples,vectors)
    project.speakers[1].name = '已命名的嘉宾'
    with pytest.raises(ValueError,match='人工设置'):
        apply_reviewed(project,report)



def _unit_test_voice(identity, voice_count, *, close, noisy=None, strength=1.):
    import math
    import numpy as np

    signal = np.zeros(voice_count + 4)
    signal[0] = math.sqrt(close)
    signal[1+identity] = math.sqrt(1-close)
    if noisy is not None:
        signal *= strength
        signal[voice_count+1+noisy] = math.sqrt(1-strength**2)
    return signal.tolist()


def _synthetic_recording(shards, voice_count):
    expected, raw, vectors = [[] for _ in range(voice_count)], [], {}
    for shard in range(shards):
        for voice in range(voice_count):
            label = f'R{shard+1:03d}_S{voice:02d}'
            expected[voice].append(label)
            noisy = {2:0, 8:1}.get(shard) if voice == 0 else None
            vector = _unit_test_voice(voice, voice_count, close=.70, noisy=noisy,
                                     strength=.56 if noisy==0 else .61)
            vectors.update(('0|'+label+tag,vector) for tag in ('#w','#0','#1'))
            for turn in range(4):
                # The first turn overlaps the neighboring voice by 0.3 s.
                start=shard*100+turn*25+voice*(3.7 if turn==0 else 5)
                raw.append(dict(id=f'{label}-{turn}',speaker=label,start=start,end=start+4,text='实况'))
    return raw, vectors, expected


@pytest.mark.parametrize('shards,voice_count', [(12,2), (24,4)])
def test_cross_request_majority_recovers_noisy_voice_without_crossing_identities(shards,voice_count):
    from twobyteasr.recognition.scoped_voiceprint import constrain_to_final_cues

    raw, vectors, expected = _synthetic_recording(shards,voice_count)
    report = proposals(raw,sample_windows(raw),vectors)
    assert report['automatic_groups'] == expected
    assert len(report['automatic_support']) == voice_count*(shards-1)
    assert any(step['score']['centroid'] == .56 for step in report['automatic_support'])
    assert any(conflict['reason']=='overlap' for conflict in report['conflicts'])
    assert constrain_to_final_cues(report,raw,source_rows=raw)['automatic_groups'] == expected


def test_ambiguous_competing_assignment_stays_available_for_listening():
    import math
    raw = []
    vectors = {}
    labels = ['R001_S00','R001_S01','R002_S00','R002_S01']
    for i,label in enumerate(labels):
        for turn in range(3):
            # True overlap distinguishes the two voices from nonoverlapping
            # duplicates from the same request.
            start = (i//2)*100+turn*12+(i%2)*(3.7 if turn==0 else 6)
            raw.append(dict(speaker=label,start=start,end=start+4))
        angle = (-.12, .12, -.01, .01)[i]
        vectors.update(('0|'+label+tag,[math.cos(angle),math.sin(angle)]) for tag in ('#w','#0','#1'))
    report = proposals(raw,sample_windows(raw),vectors)
    assert report['automatic_groups'] == []
    assert sum(item['reason']=='overlap' for item in report['conflicts']) == 2
    assert any(item['tier']=='review' for item in report['pair_scores'])


def test_short_pieces_attach_to_frozen_core_and_extreme_short_piece_stays_review_only():
    import math

    core = ('R001_S00','R002_S00','R003_S00')
    probes = ('R004_S00','R005_S00','R006_S00')
    tiny = 'R007_S00'
    rows, vectors = [], {}
    for i,label in enumerate((*core,*probes,tiny)):
        start = i*20
        lengths = (4.,4.) if i<3 else [(5.,), (2.,), (4.,), (.9,)][i-3]
        for j,length in enumerate(lengths):
            a = start+j*6
            rows.append(dict(speaker=label,start=a,end=a+length,words=[{'start':a,'end':a+2.7}] if i==3 else []))
        vector = [1.,0.,0.,0.,0.]
        if i >= 3:
            strength = .78 if label==tiny else .69
            vector = [strength,0.,0.,0.,0.]
            vector[1+i-3] = math.sqrt(1-strength**2)
        vectors.update(('0|'+label+tag,vector) for tag in ('#w','#0','#1'))
    samples = sample_windows(rows)
    long_piece = [sample for sample in samples if sample['label']==probes[0]]
    assert [(round(s['start'],1),round(s['end'],1)) for s in long_piece] == [(60.,62.7),(62.7,65.)]
    report = proposals(rows,samples,vectors)
    assert report['automatic_groups'] == [list(core+probes)]
    assert all(tuple(s['left'])==core for s in report['automatic_support'] if s['kind']=='probe')
    assert any(tiny in row['labels'] and row['tier']=='review' for row in report['pair_scores'])


def test_per_piece_robust_rms_prevents_an_impulse_from_suppressing_other_speech():
    import numpy as np
    from speaker_embed_worker import _normalize_piece

    time = np.arange(16000,dtype=np.float32) / 16000
    quiet = .04*np.sin(2*np.pi*100*time)
    loud = 6*quiet.copy()
    loud[123] = 20
    first = _normalize_piece(quiet)
    second = _normalize_piece(loud)
    assert np.isfinite(second).all() and np.abs(second).max() <= .981
    np.testing.assert_allclose(first[200:],second[200:],atol=.004)
    assert np.sqrt(np.mean(first**2)) > .05
    assert not _normalize_piece(np.zeros_like(quiet)).any()


def test_final_acoustic_clock_accepts_display_tail_and_rejects_real_overlap():
    from twobyteasr.recognition.scoped_voiceprint import constrain_to_final_cues

    left,right = 'R001_S00','R002_S00'
    raw = [dict(speaker=label,start=start,end=start+4) for label,start in
           [(left,0),(left,6),(right,10.05),(right,19)]]
    report = proposals(raw,sample_windows(raw),voices((left,right),lambda label:[1.,0.]))
    final = [dict(row, display_timing_receipt={'acoustic_ms':[round(row['start']*1000),round(row['end']*1000)]})
             for row in raw]
    final[1]['end'] += .5
    checked = constrain_to_final_cues(report,final,source_rows=raw)
    assert checked['automatic_groups'] == [[left,right]]
    final[2]['display_timing_receipt'] = {'acoustic_ms':[9749,14050]}
    checked = constrain_to_final_cues(report,final,source_rows=raw)
    assert checked['automatic_groups'] == []
    assert dict(labels=[left,right],reason='final_overlap') in checked['conflicts']


def test_adjacent_pieces_of_real_speech_count_as_one_overlap():
    from twobyteasr.recognition.scoped_voiceprint import constrain_to_final_cues

    left,right = 'R001_S00','R002_S00'
    raw = [dict(speaker=label,start=start,end=start+4) for label,start in
           [(left,0),(left,6),(right,10.05),(right,19)]]
    report = proposals(raw,sample_windows(raw),voices((left,right),lambda label:[1.,0.]))
    final = raw + [dict(speaker=right,start=a,end=b,
                display_timing_receipt={'acoustic_ms':[round(a*1000),round(b*1000)]})
                   for a,b in [(9.75,9.875),(9.875,10.05)]]
    assert not constrain_to_final_cues(report,final,source_rows=raw)['automatic_groups']


def test_automatic_group_with_weak_pair_reopens_splits_and_undoes(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import project_from_runtime_cues
    from twobyteasr.recognition.speaker_recovery import apply_candidate_role
    from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand

    raw, vectors, expected = _synthetic_recording(12,2)
    report = proposals(raw,sample_windows(raw),vectors)
    raw.sort(key=lambda row:row['start'])
    recovery = candidate_snapshot(raw,{row['speaker'] for row in raw},source='native')
    recovery['processing'] = {'mode':'native','primary_backend':'api','voiceprint_review':report}
    project = project_from_runtime_cues(str(tmp_path/'clip.wav'), [
        SimpleNamespace(cue_id=row['id'],**row) for row in raw
    ],generation_metadata={'speaker_recovery':recovery},initialize_layout=False)
    assert [(item.id,item.name) for item in project.speakers] == [(expected[0][0],'S00'),(expected[1][0],'S01')]
    reopened = load_project(save_project(project,tmp_path/'test.2byteproj'))
    state = reopened.generation_metadata['speaker_recovery']
    assert state['voiceprint_automatic']['groups'] == expected
    assert all(item['speaker_id']==expected[0][2] for item in state['cue_cache'][expected[0][2]])
    restored = apply_candidate_role(reopened,state,expected[0][2],'main')
    app = QApplication.instance() or QApplication([])
    stack = QUndoStack()
    stack.push(SetCandidateRoleCommand(reopened,restored))
    assert any(cue.speaker_id==expected[0][2] for cue in reopened.cues)
    stack.undo()
    assert [speaker.id for speaker in reopened.speakers] == [expected[0][0],expected[1][0]]
    assert all(cue.speaker_id!=expected[0][2] for cue in reopened.cues)
    stack.redo()
    assert any(cue.speaker_id==expected[0][2] for cue in reopened.cues)


def test_v6_saved_weak_cluster_receipt_still_applies_when_reviewed(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import project_from_runtime_cues

    raw,vectors,expected = _synthetic_recording(12,2)
    report = proposals(raw,sample_windows(raw),vectors)
    report['version'] = 'scoped-ecapa-review-v6-acoustic-centroids'
    pair = sorted((expected[0][2],expected[0][8]))
    assert pair not in [entry['labels'] for entry in report['pair_scores']]
    recovery = candidate_snapshot(raw,{row['speaker'] for row in raw},source='native')
    recovery['processing'] = {'mode':'native','primary_backend':'api','voiceprint_review':report}
    project = project_from_runtime_cues(str(tmp_path/'clip.wav'),[
        SimpleNamespace(cue_id=row['id'],**row) for row in sorted(raw,key=lambda row:row['start'])
    ],generation_metadata={'speaker_recovery':recovery},initialize_layout=False)
    assert len(project.speakers) == 24
    report['cue_signature'] = cue_signature(project.cues)
    reviewed = apply_reviewed(project,report)
    assert [speaker.id for speaker in reviewed.speakers] == [group[0] for group in expected]
