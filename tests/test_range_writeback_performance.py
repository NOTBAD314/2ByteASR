from time import perf_counter

from twobyteasr.projects.edit_journal import HistoryJSON, changes
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition.range_recognition import payload_from_result, splice_range
from twobyteasr.studio.history_drawer_ui import _plain


def _project():
    cues = [StudioCue(str(index), index * 1000, index * 1000 + 900, 'test',
                      evidence_refs=[f'segment:{index}']) for index in range(3600)]
    project = SubtitleProject(media=StudioMedia(path='synthetic.wav', duration_ms=3600000), cues=cues)
    project.asr_evidence = {cue.evidence_refs[0]: {'words': [{'text': 'test'}]} for cue in cues}
    return project


def test_large_range_writeback_is_detached_and_subsecond():
    result, project = _project(), _project()
    coverage = {'spans': [{'id': cue.id, 'words': [{'time': index} for index in range(25)]}
                          for cue in result.cues]}
    result.generation_metadata['speech_coverage'] = coverage
    info = {'window_ms': [0, 3600000], 'cue_ids': [cue.id for cue in result.cues]}
    start = perf_counter()
    payload = payload_from_result(result, info)
    plan = splice_range(project, info['window_ms'], payload, foreign_speakers=False)
    elapsed = perf_counter() - start
    print(f'3600 cues incl. coverage: {elapsed * 1000:.1f} ms')
    assert elapsed < 1
    assert len(plan.inserted_ids) == len(plan.removed_ids) == 3600
    plan.coverage['spans'][0]['words'][0]['time'] = 999
    plan.evidence[plan.cues[0].evidence_refs[0]]['words'][0]['text'] = 'changed'
    plan.cues[0].evidence_refs.clear()
    assert coverage['spans'][0]['words'][0]['time'] == 0
    assert result.asr_evidence['segment:0']['words'][0]['text'] == 'test'
    assert result.cues[0].id == payload.cues[0].id == '0'
    assert result.cues[0].evidence_refs == payload.cues[0].evidence_refs == ['segment:0']
    info.update(window_ms=[0, 1000], cue_ids=['0'])
    subset = payload_from_result(result, info, include_coverage=False)
    assert not subset.coverage and list(subset.evidence) == ['segment:0']
    partial = splice_range(project, info['window_ms'], subset, foreign_speakers=False)
    partial.cues[-1].text = 'changed'
    assert project.cues[-1].text == 'test'


def test_evidence_diff_unpacks_only_changed_entries(monkeypatch):
    project = _project()
    previous = _plain(project, 'asr_evidence', capture=True)
    project.asr_evidence['segment:2']['words'][0]['text'] = 'edited'
    current = _plain(project, 'asr_evidence', capture=True)
    original = HistoryJSON.unpack
    calls = []

    def unpack(snapshot):
        calls.append(snapshot)
        return original(snapshot)

    monkeypatch.setattr(HistoryJSON, 'unpack', unpack)
    diff = []
    changes(previous, current, ['asr_evidence'], diff)
    assert len(calls) == 2
    assert diff == [[['asr_evidence', 'segment:2', 'words', 0, 'text'], ['test'], ['edited']]]
