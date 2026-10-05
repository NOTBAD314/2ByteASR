from copy import deepcopy
from types import SimpleNamespace

from twobyteasr.asr_source_evidence import cue_source_hypotheses, coverage_summary
from twobyteasr.design.components import format_model_evidence_coverage
from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio_qc import review_candidates
from twobyteasr.studio_review import ReviewEvidenceAggregator, review_evidence_coverage


def project(row, cue=None):
    return SubtitleProject(media=StudioMedia('fixture.mp4', duration_ms=2000),
        cues=[cue or StudioCue('cue', 0, 1000, '一起走', evidence_refs=['r'])],
        asr_evidence={'r': row})


def evidence(text='一起走'):
    return dict(start_ms=0, end_ms=1000, text=text, moss_text=text, firered_text=text,
        qwen_asr_text=text, qwen_text=text, alternate_text=text, firered_llm_text=text,
        primary_source='moss-host')


def test_one_unique_candidate_keeps_three_independent_sources_and_roundtrip(tmp_path):
    p = project(evidence())
    candidates = review_candidates(p, p.cues[0])
    assert len(candidates) == 1
    assert set(candidates[0].sources) == {'Current', 'MOSS', 'FireRed', 'Qwen'}
    assert coverage_summary(cue_source_hypotheses(p, p.cues[0]))['known_count'] == 3
    reopened = load_project(save_project(p, tmp_path/'saved.2byteproj'))
    assert cue_source_hypotheses(reopened, reopened.cues[0]) == cue_source_hypotheses(p, p.cues[0])
    assert reopened.asr_evidence == p.asr_evidence


def test_conflict_is_not_hidden_by_three_model_count():
    row = evidence(); row['qwen_asr_text'] = '分开走'; row['qwen_text'] = '一起走'
    p = project(row)
    aggregate = ReviewEvidenceAggregator().aggregate(p, p.cues[0])
    assert aggregate.requires_review and not aggregate.models_agree_text
    coverage = format_model_evidence_coverage(aggregate.hypotheses)
    assert coverage['known_count'] == 3 and coverage['conflict']
    assert '分歧' in coverage['headline']


def test_small_real_conflict_still_requires_review_and_keeps_separate_card():
    row = evidence('这一整条很长的字幕里有一个词需要注意')
    row['qwen_asr_text'] = '这一整条很长的字幕里有一个字需要注意'
    p = project(row,StudioCue('cue',0,1000,row['moss_text'],evidence_refs=['r']))
    assert len(review_candidates(p,p.cues[0])) == 2
    assert ReviewEvidenceAggregator().aggregate(p,p.cues[0]).requires_review


def test_real_single_source_and_missing_information_are_distinct():
    p = project(dict(start_ms=0, end_ms=1000, moss_text='一起走'))
    one = coverage_summary(cue_source_hypotheses(p, p.cues[0]))
    assert one['single_source'] and not one['missing']
    p.asr_evidence = {}
    missing = format_model_evidence_coverage(cue_source_hypotheses(p, p.cues[0]))
    assert missing['missing'] and not missing['single_source']
    assert missing['headline'] == '来源信息缺失／待恢复'


def test_partial_qwen_coverage_does_not_claim_three_sources_everywhere():
    row = evidence('前半后半')
    row['words'] = [dict(text=c, start_ms=i*250, end_ms=(i+1)*250) for i, c in enumerate('前半后半')]
    row['caption_arbitration'] = dict(source_coverage={'qwen3-asr': [dict(start_ms=0, end_ms=500)]})
    p = project(row, StudioCue('cue', 0, 1000, '前半后半', evidence_refs=['r']))
    observations = cue_source_hypotheses(p, p.cues[0])
    qwen = [r for r in observations if r['model'] == 'qwen3-asr']
    assert [r['text'] for r in qwen] == ['前半']
    coverage = coverage_summary(observations)
    assert coverage['partial'] and (coverage['minimum_count'], coverage['maximum_count']) == (2, 3)
    assert coverage['spans'][-1]['models'] == ['firered', 'moss']
    aggregate = ReviewEvidenceAggregator().aggregate(p, p.cues[0])
    assert aggregate.models_agree_text and aggregate.requires_review


def test_merge_retains_per_reference_coverage_instead_of_source_union():
    cue = StudioCue('merged', 0, 2000, '前半后半', evidence_refs=['a', 'b'])
    p = project({}, cue)
    p.asr_evidence = {'a': dict(start_ms=0, end_ms=1000, moss_text='前半', firered_text='前半'),
        'b': dict(start_ms=1000, end_ms=2000, moss_text='后半', qwen_asr_text='后半')}
    rows = cue_source_hypotheses(p, cue)
    coverage = coverage_summary(rows)
    assert coverage['known_count'] == 3
    assert coverage['minimum_count'] == coverage['maximum_count'] == 2
    assert all(span['source_count'] == 2 for span in coverage['spans'])
    assert {row['reference'] for row in rows} == {'a', 'b'}
    totals = review_evidence_coverage(p)
    assert totals['3_SOURCE_OVERLAP'] == 0 and totals['2_SOURCE_OVERLAP'] == 1
    assert totals['PARTIAL_SOURCE_COVERAGE'] == 1


def test_model_alias_retry_receipts_do_not_duplicate_source_text():
    cue = SimpleNamespace(id='same',text='一起走',speaker_id='',start_ms=0,end_ms=1000)
    rows = [dict(model=model,text='一起走',start_ms=0,end_ms=1000)
            for model in ['MOSS','FireRed','FIRERED','firered','QWEN3-ASR','qwen3-asr']]
    aggregate = ReviewEvidenceAggregator().aggregate(cue,rows)
    assert aggregate.models_agree_text and not aggregate.requires_review
    assert aggregate.source_coverage['known_count'] == 3
    assert not aggregate.source_coverage['conflict']


def test_source_comparison_uses_same_spoken_number_normalization_as_review():
    rows = [dict(model='moss',text='还有12个人'),dict(model='firered',text='还有十二个人')]
    assert coverage_summary(rows)['agreement'] and not coverage_summary(rows)['conflict']


def test_split_projects_original_evidence_and_does_not_count_derived_copies():
    row = evidence('前半后半')
    row['words'] = [dict(text=c, start_ms=i*250, end_ms=(i+1)*250) for i, c in enumerate('前半后半')]
    row['caption_arbitration'] = dict(independent_input_evidence=dict(primary='前半后半', firered='前半后半', qwen='前半错字'))
    cue = StudioCue('split', 0, 500, '前半', evidence_refs=['r'])
    p = project(row, cue); before = deepcopy(p.asr_evidence)
    rows = cue_source_hypotheses(p, cue)
    assert len(rows) == 3 and {r['text'] for r in rows} == {'前半'}
    assert p.asr_evidence == before


def test_unknown_confidence_is_not_failed_or_zero_confidence():
    row = evidence(); row['qwen_confidence'] = 0
    p = project(row)
    qwen = next(r for r in cue_source_hypotheses(p, p.cues[0]) if r['model'] == 'qwen3-asr')
    assert qwen['confidence'] is None


def test_recorded_review_backend_keeps_cloud_asr_and_local_qwen_distinct():
    row = evidence()
    p = project(row)
    p.generation_metadata['models'] = dict(primary_asr_backend='moss',
        qwen_asr_backend='api', qwen_asr_api_model='qwen-audio-3.1-asr-flash-filetrans')
    models = {r['model'] for r in cue_source_hypotheses(p, p.cues[0])}
    assert models == {'moss', 'firered', 'asr-api:qwen-audio-3.1-asr-flash-filetrans'}
    assert 'qwen3-asr' not in models


def test_missing_review_model_identity_is_not_assumed_local_qwen():
    p = project(evidence())
    p.generation_metadata['models'] = dict(qwen_asr_backend='api', qwen_asr_api_model='')
    assert 'qwen3-asr' not in {r['model'] for r in cue_source_hypotheses(p, p.cues[0])}


def test_ripple_edited_caption_uses_immutable_source_refs_not_current_video_clock():
    row = evidence('stu点掉了一个'); row.update(start_ms=47350, end_ms=48790)
    row['firered_text'] = 'stw点掉了一个'
    row['words'] = [dict(text=c, start_ms=47350+i*180, end_ms=47350+(i+1)*180)
                    for i,c in enumerate('stu点掉了一个')]
    cue = StudioCue('35',36491,37891,'stu点掉了一个',evidence_refs=['r','neighbor'])
    p = project(row,cue); p.render_settings['_cue_domain'] = 'timeline'
    p.asr_evidence['neighbor'] = dict(start_ms=48790,end_ms=49770,moss_text='panda也收掉了stu')
    words = [dict(text=c,char_start=i,char_end=i+1,evidence_ref='r',
        start_ms=36424+i*180,end_ms=36424+(i+1)*180) for i,c in enumerate(cue.text)]
    p.studio_state['caption_timeline'] = dict(instances={'35':dict(
        source_start_ms=47417,source_end_ms=48817,word_base_words=words)})
    observations = cue_source_hypotheses(p,cue)
    assert {o['reference'] for o in observations} == {'r'}
    assert {o['model'] for o in observations} == {'moss','firered','qwen3-asr'}
    assert all(o['source_start_ms'] >= 47350 for o in observations)
    assert all(o['start_ms'] == 36491 and o['end_ms'] == 37891 for o in observations)
    from twobyteasr.cue_evidence_slice import cue_evidence
    assert cue_evidence(p,cue,'firered_text') == 'stw点掉了一个'
    assert coverage_summary(observations)['conflict']


def test_real_ge_edg_saved_cues_keep_three_sources_after_cut_and_roundtrip(tmp_path):
    import json
    from pathlib import Path
    from twobyteasr.cue_evidence_slice import cue_evidence
    fixture = json.loads((Path(__file__).parent/'fixtures/ge_edg_20261005_cue_evidence.json').read_text(encoding='utf-8'))
    p = SubtitleProject(media=StudioMedia('fixture.mp4',duration_ms=60000),
        cues=[StudioCue(**row) for row in fixture['cues']], asr_evidence=fixture['asr_evidence'],
        studio_state=fixture['studio_state'], render_settings=fixture['render_settings'],
        generation_metadata=fixture['generation_metadata'])
    first, second = p.cues
    assert (first.start_ms, first.end_ms) == (36491, 37891)
    assert first.text == 'stu点掉了一个'
    assert cue_evidence(p,first,'firered_text') == 'stw点掉了一个'
    assert cue_evidence(p,second,'qwen_asr_text') == 'pandaman也收掉了'
    for cue, expected_ref in [(first,'segment:37'),(second,'segment:38')]:
        hypotheses = cue_source_hypotheses(p,cue)
        assert {row['reference'] for row in hypotheses} == {expected_ref}
        assert {row['model'] for row in hypotheses} == {'moss','firered','qwen3-asr'}
        assert coverage_summary(hypotheses)['minimum_count'] == 3
        assert all(row['source_start_ms'] > row['start_ms']+10000 for row in hypotheses)
        assert ReviewEvidenceAggregator().aggregate(p,cue).requires_review
    reopened = load_project(save_project(p,tmp_path/'ge-roundtrip.2byteproj'))
    assert reopened.asr_evidence == p.asr_evidence
    assert [cue_source_hypotheses(reopened,c) for c in reopened.cues] == [cue_source_hypotheses(p,c) for c in p.cues]
