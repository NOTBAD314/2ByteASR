"""Fail closed on a changed rank, source, branch or adoption receipt."""
from copy import deepcopy

import pytest

from scripts.diagnose_s6_conflict import IDS, alternate, chain, local_graph, trace


def pair():
    recorded = [dict(id=i, text='a'+i, original_text='a'+i, appearance_override={},
                     evidence_refs=['segment:'+i]) for i in IDS]
    current = [dict(row, text='b'+row['id'], appearance_override={
        'manual_punctuation_epoch': 0, 'text_alignment': {
            'text': 'b'+row['id'], 'status': 'needs_alignment'}}) for row in recorded]
    inst = {c['id']: dict(source_cue_id=c['id'], text=c['text'], evidence_refs=c['evidence_refs'])
            for c in recorded}
    return {'cues': [{'id':'0'}, *current], 'studio_state': {'caption_timeline': {'instances': inst}}}, [
        ['cues'], deepcopy(recorded), recorded, 1]


def test_only_exact_splice_reconstruction_preserves_source():
    document, change = pair()
    baseline = deepcopy((document, change))
    candidate, differences = alternate(document, change)
    assert len(differences) == 6
    assert candidate['cues'][1:] == change[2]
    candidate['cues'][1]['text'] = 'x'
    assert (document, change) == baseline


@pytest.mark.parametrize('damage', ['scope', 'order', 'duplicate', 'evidence', 'marker', 'original'])
def test_reject_ambiguous_identity_or_extra_changes(damage):
    document, change = pair()
    row = document['cues'][1]
    if damage == 'scope':
        row['start_ms'] = 1000
    if damage == 'order':
        document['cues'].reverse()
    if damage == 'duplicate':
        document['cues'].append(deepcopy(row))
    if damage == 'evidence':
        document['studio_state']['caption_timeline']['instances']['752']['source_cue_id'] = '753'
    if damage == 'marker':
        row['appearance_override']['text_alignment']['text'] = 'other'
    if damage == 'original':
        change[1][0]['text'] = 'other'
    with pytest.raises(ValueError):
        alternate(document, change)


def test_active_branch_not_time_or_sibling():
    nodes = {'a': dict(parent='root', delta=[]), 'b': dict(parent='a', delta=[]),
             'c': dict(parent='b', delta=[]), 'd': dict(parent='a', delta=[])}
    original = deepcopy(nodes)
    graph = local_graph(nodes, 'a', 'c', 'a')
    assert graph['head'] == 'root'
    assert set(graph['nodes']) == {'b', 'c'}
    assert graph['nodes']['b']['parent'] == 'root'
    assert nodes == original
    with pytest.raises(ValueError):
        chain(nodes, 'd', 'c')
    nodes['b']['parent'] = 'c'
    with pytest.raises(ValueError):
        chain(nodes, 'a', 'c')


def test_intervening_manual_or_direct_edit_requires_review_after_rank_shift():
    first, _ = pair()
    end = deepcopy(first)
    end['cues'].insert(0, {'id':'new'})
    cells = first['cues'][1:]
    nodes = {'insert': dict(parent='a', delta=[[['cues'], [], [{'id':'new'}], 0]]),
             'last': dict(parent='insert', delta=[[['cues'], cells, cells, 2]])}
    assert trace(nodes, 'a', 'last', first, end)['edges'] == 2
    for path in (['cues', 2, 'text'], ['studio_state', 'manual_caption_text', '753'],
                 ['studio_state', 'manual_caption_text']):
        edits = deepcopy(nodes)
        edits['insert']['delta'].append([path, ['a'], ['b']])
        with pytest.raises(ValueError):
            trace(edits, 'a', 'last', first, end)
