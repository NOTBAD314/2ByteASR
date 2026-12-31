"""Suggestions, review rows and counts look at the captions of an open project; they do not borrow them.

A project whose captions are borrowed compares and copies all of them at every later edit: on a film of an
hour, one opened caption editor made each following edit take one to five seconds."""
import copy
from types import SimpleNamespace

import pytest

from tests.test_managed_projection import document, managed, opened
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.subtitle_rules import current_issues, segmentation_review as review


def film():
    data = document(translated=True, records=True, statuses=True)
    data['generation_metadata'].update(
        language={'code': 'zh'}, media_identity={'fingerprint': 'f'},
        segmentation_source_spans={'cues': {cue['id']: {'parts': [{'source_id': 1}]} for cue in data['cues']}})
    texts = ('他说', '的', '12', '这个电影很好看', '吗')
    for index, cue in enumerate(data['cues']):
        cue['text'] = texts[index % len(texts)]
    first = data['cues'][3]
    data['studio_state']['ai_sentence_refine'] = dict(
        failed_cue_ids=[first['id']],
        historical_windows=[dict(project_id=data.get('project_id'), media_fingerprint='f', range_id='w', source_ids=[1],
                                 start_ms=first['start_ms'], end_ms=first['end_ms'], input_text=first['text'])])
    return data


LOOKS = dict(
    view=lambda p: current_issues.current_issue_view(p).records,
    history=lambda p: [(w['range_id'], [c.id for c in cues], said) for w, cues, said in review.history_rows(p)],
    boundaries=lambda p: [(why, [c.id for c in pair]) for why, _, pair in review.current_boundaries(p)],
    disagreements=lambda p: review.transcription_disagreements(p),
    retries=lambda p: review.retryable_refine_ids(p),
    pending=lambda p: current_issues.pending_review_changes(p)[1:],
)


@pytest.mark.parametrize('name', LOOKS)
def test_a_look_leaves_the_captions_with_the_project(name):
    data = film()
    project, plain = opened(data), SubtitleProject.from_dict(copy.deepcopy(data))
    project.project_id = plain.project_id
    for each in (project, plain):
        each._qc_result = SimpleNamespace(issues_by_cue={})
    assert managed(project)
    assert LOOKS[name](project) == LOOKS[name](plain)
    assert managed(project)
