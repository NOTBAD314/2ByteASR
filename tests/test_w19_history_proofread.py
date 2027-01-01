"""Cost and isolation contracts for the Studio correction path."""
from copy import deepcopy
import marshal
import pickle
from types import SimpleNamespace

import pytest

from scripts.verify_document_matched import fixture
from tests.test_proofread_retention import page  # noqa: F401
from twobyteasr.glossary.proofread_caption_list import TermIndex
from twobyteasr.glossary.proofread_retention import REVIEW_KEY
from twobyteasr.projects.document_read import published_root, read_cues, read_fields
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects.studio_revisions import thaw_json
from twobyteasr.studio import edit_journal_capture as capture
from twobyteasr.studio.field_projection import project_records
from twobyteasr.timeline.caption_revision import CaptionRevision
from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand


def test_tab_switch_does_not_classify_or_write_the_same_rows_again(page, monkeypatch):
    view, project = page
    original = deepcopy(project.studio_state[REVIEW_KEY])
    calls, groups = [], view._groups

    def group(row):
        calls.append(row['cue_id'])
        return groups(row)

    monkeypatch.setattr(view, '_groups', group)
    for key, expected in [('changed', []), ('pending', [0, 1]), ('all', [0, 1]), ('suggested', [0, 1])]:
        view.filter_buttons[key].click()
        assert view.list.visible == expected
    assert not calls
    assert project.studio_state[REVIEW_KEY] == original

    view._by_id['later']['issues'].clear()
    view._apply_filter(cue_ids={'later'})
    assert calls == ['later']
    view.filter_buttons['all'].click()
    view.filter_buttons['suggested'].click()
    assert calls == ['later'] and view.list.visible == [0]
    view.search.setText('另一条')
    view.filter_buttons['all'].click()
    assert view.list.visible == [1] and calls == ['later']
    view._terms = view.list.terms = TermIndex([('古龙', '角色')])
    view.filter_buttons['suggested'].click()
    assert calls == ['later', 'middle', 'later']
    assert view.list.visible == []


def project_with_review():
    data = fixture('movie.mp4', 120, 3)
    data['studio_state'][REVIEW_KEY] = dict(version=1, round_id='review', rows={
        cue['id']: {'base': cue['text'], 'issues': [{'reason': '本次的依据' * 30, 'checked': False}]}
        for cue in data['cues']})
    return SubtitleProject.from_dict(data)


def test_history_owns_only_the_named_review_records_and_keeps_translation_keys():
    p = project_with_review()
    own_loaded_project(p)
    bind_studio_reader(p)
    root = published_root(p)
    translated = 'translation:["c5","en","translation-records:en"]'
    cmd = BatchReplaceTextCommand(p, {'c5': 'New text'}, glossary_ids=[],
                                  proofread_records={'c5': {'base': 'New text'}, translated: None})
    assert root is not None and published_root(p) is root
    rows, fields = capture.capture(p, capture.scope(cmd))
    assert list(rows) == ['c5']
    held = {path: value for path, value in fields.items() if REVIEW_KEY in path}
    assert set(held) == {('studio_state', REVIEW_KEY, 'rows', key) for key in ('c5', translated)}
    held[('studio_state', REVIEW_KEY, 'rows', 'c5')][0]['issues'][0]['checked'] = True
    assert not read_fields(p, 'studio_state')[REVIEW_KEY]['rows']['c5']['issues'][0]['checked']


def test_new_round_keeps_the_header_and_unchanged_reviews_survive_render_and_transport():
    p = project_with_review()
    saved = p.studio_state[REVIEW_KEY]
    root = CaptionRevision.capture(p)
    assert REVIEW_KEY not in marshal.loads(root.light)
    for view in (root, pickle.loads(pickle.dumps(root))):
        assert view.field('studio_state')[REVIEW_KEY] == saved
        assert thaw_json(view.render_state())[REVIEW_KEY] == saved
    del p.studio_state[REVIEW_KEY]
    cmd = BatchReplaceTextCommand(p, {'c1': 'Edit'}, proofread_records={'c1': {'base': 'Edit'}})
    spec = capture.scope(cmd)
    before = capture.capture(p, spec)
    cmd.redo()
    after = capture.capture(p, spec, before)
    path = ('studio_state', REVIEW_KEY)
    assert before[1][path] == []
    assert after[1][path][0]['round_id'] and after[1][path][0]['rows'] == {'c1': {'base': 'Edit'}}


@pytest.mark.parametrize('with_caption', [True, False])
def test_replay_preserves_unedited_rows_and_a_late_failure_cannot_leak_changes(with_caption, monkeypatch):
    from twobyteasr.studio import history_drawer_ui
    p = project_with_review()
    own_loaded_project(p)
    bind_studio_reader(p)
    host = SimpleNamespace(project=p)
    previous = read_fields(p, 'studio_state')[REVIEW_KEY]
    path = ['studio_state', REVIEW_KEY, 'rows', 'c1', 'issues', 0, 'checked']
    delta = [[path, [False], [True]]]
    if with_caption:
        delta.append([['cues', 1, 'text'], ['Line 1'], ['changed']])
    replay = history_drawer_ui._replay

    def fail_after_write(data, record, reverse):
        replay(data, record, reverse)
        assert data['studio_state'][REVIEW_KEY]['rows']['c1']['issues'][0]['checked']
        raise RuntimeError('refused projection')

    with monkeypatch.context() as context, pytest.raises(RuntimeError, match='refused projection'):
        context.setattr(history_drawer_ui, '_replay', fail_after_write)
        project_records(host, [dict(delta=delta, reverse=False)])
    assert not previous['rows']['c1']['issues'][0]['checked']
    assert read_cues(p)[1].text == 'Line 1'

    project_records(host, [dict(delta=delta, reverse=False)])
    current = read_fields(p, 'studio_state')[REVIEW_KEY]
    assert current['rows']['c1']['issues'][0]['checked']
    assert not previous['rows']['c1']['issues'][0]['checked']
    assert current['rows']['c2'] is previous['rows']['c2']
    project_records(host, [dict(delta=delta, reverse=True)])
    assert read_fields(p, 'studio_state')[REVIEW_KEY] == previous
    assert read_cues(p)[1].text == 'Line 1'
