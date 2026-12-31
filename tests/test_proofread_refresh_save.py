"""A delayed review refresh must not create a second edit after Ctrl+S."""
from types import SimpleNamespace

import pytest

from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage


@pytest.mark.parametrize('target', ['studio', 'result', 'standalone'])
def test_stack_refresh_owns_no_second_studio_save(target):
    project = SimpleNamespace(studio_state={})
    calls = []
    stack = SimpleNamespace(captionsIndexChanged=object())
    studio = None if target == 'standalone' else SimpleNamespace(undo_stack=stack)
    page = SimpleNamespace(
        _live_stack=lambda: stack, _writing=False, _save_to_result=target == 'result',
        _live_project=lambda: (project, studio), _project_path='synthetic.2byteproj',
        _sync_from_project=lambda **kwargs: calls.append('sync'),
        _persist_soon=lambda *_: calls.append('save'),
        applied=SimpleNamespace(emit=lambda _: calls.append('notify')),
        _update_undo_buttons=lambda: calls.append('buttons'))
    GlossaryProofreadPage._stack_changed(page, 2)
    assert calls == ['sync', 'notify' if target == 'studio' else 'save', 'buttons']


@pytest.mark.parametrize('change', ['same', 'reason', 'ai', 'context', 'applied', 'default', 'removed'])
def test_local_recheck_preserves_only_the_same_evidence(change):
    row = dict(cue_id='c1', base='今天天气很好', issues=[])
    page = SimpleNamespace(_rows=[row], _keep_applied=GlossaryProofreadPage._keep_applied)
    hits = [((3, 4), '气', '启', True, 'local')]
    found = {'c1': (row['base'], hits)}
    GlossaryProofreadPage._set_evidence(page, found)
    old, = row['issues']
    old.update(proposal_id='original', ai_generated=False)
    if change == 'reason':
        old['reason'] = '其他依据'
    elif change == 'ai':
        old['ai_generated'] = True
    elif change == 'context':
        old['context'] = ('旧', '文')
    elif change == 'default':
        old['default'] = False
    elif change == 'applied':
        old['checked'] = True
    elif change == 'removed':
        found.clear()
    GlossaryProofreadPage._set_evidence(page, found)
    if change == 'removed':
        assert row['issues'] == []
        return
    current, = row['issues']
    assert (current['proposal_id'] == 'original') == (change in ('same', 'applied'))
    assert current['checked'] == (change == 'applied')
    if change == 'same':
        assert current == old
