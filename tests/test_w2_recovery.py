"""Repeated IDs and overlapping windows must keep their producer order and trust rules."""
from types import SimpleNamespace

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition.processing_recovery import capture_unit, failure_summary, input_matches


class Counted(list):
    passes = 0

    def __iter__(self):
        self.passes += 1
        return super().__iter__()


def test_recovery_indexes_many_failures_once_and_keeps_ambiguities_blocked():
    n = 150
    project = SubtitleProject(StudioMedia('mock', duration_ms=n * 1000), cues=[
        StudioCue(f'q{i}', i * 1000, i * 1000 + 800, f'edited {i}', evidence_refs=[f'segment:{i}'])
        for i in reversed(range(n))],
        asr_evidence={f'segment:{i}': dict(text='same', start_ms=i*1000, end_ms=i*1000+900)
                      for i in range(n)}, generation_metadata={'language': {'code': 'en'}})
    project.cues = Counted(project.cues)
    report = {'polishing_summary': {'fallback_ids': list(range(n+1))},
              'review_items': [dict(category='校对回退', cue_id=i, text='same',
                                    timestamp=i if i != n else None) for i in range(n+1)],
              'events': [dict(event='grouping_api_fallback', batch_index=i, segment_start=i, segment_end=i+1)
                         for i in range(n)]}
    units = failure_summary(project, report)['units']
    assert project.cues.passes <= 4
    assert len(units) == 2*n + 1 and units[n]['status'] == 'blocked'
    assert all(u['cue_ids'] == [f'q{i}'] for i, u in enumerate(units[:n]))
    assert all(u['cue_ids'] == [f'q{i}'] for i, u in enumerate(units[n+1:]))
    for item in (units[0], units[-1]):
        assert item['input'] == capture_unit(project, item)
        assert input_matches(project, item['input'])
    project.cues[0].text = 'someone edited this'
    assert not input_matches(project, units[-1]['input'])


def test_duplicate_evidence_references_keep_one_caption_and_original_offsets():
    refs = ['segment:1', 'segment:2']
    p = SubtitleProject(StudioMedia('mock', duration_ms=5000), cues=[
        StudioCue('b', 1000, 1700, 'two', evidence_refs=refs),
        StudioCue('a', 0, 900, 'one', evidence_refs=refs),
        StudioCue('c', 1700, 2500, 'other', evidence_refs=refs)],
        generation_metadata={'language': {'code': 'en'}})
    result = capture_unit(p, dict(evidence_refs=refs, source_range_ms=(0, 1700)))
    assert result['text'] == 'one two'
    assert [(r['cue_id'], r['offset']) for r in result['parts']] == [('a', 0), ('b', 4)]


def test_non_monotone_qwen_context_keeps_closed_edges_and_order():
    import moss_firered_pipeline as pipeline
    n = 80
    windows = Counted([dict(start=i*4+2.3, end=i*4+3, text='right') for i in range(n)] +
                      [dict(start=i*4, end=i*4+.7, text='left') for i in range(n)])
    segments = Counted([SimpleNamespace(start=i*4+3, end=i*4+4) for i in range(n)])
    payload = dict(host_speakers=['a'], segments=[
        dict(start=i*4+1, end=i*4+2, text='line', speaker='b') for i in reversed(range(n))])
    calls, chosen = [], []

    def match(text, context):
        calls.append(context)
        return text, .9

    legacy = SimpleNamespace(USE_QWEN_ASR_REFERENCE=True, clean_subtitle_text=str.strip,
                             best_alternate_window=match, content_only=str.strip,
                             add_review_item=lambda start, *a, **kw: chosen.append(start),
                             record_run_event=lambda *a, **kw: None)
    assert pipeline.add_qwen_skeleton_gap_review_items(segments, windows, payload, legacy) == 12
    assert chosen == [4*i+1 for i in range(12)]
    assert calls == ['right left'] * n
    assert segments.passes <= 2 and windows.passes <= 2
