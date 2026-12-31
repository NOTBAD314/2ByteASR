"""Imported history must prove a restoration, with no edits to the input file."""
import json
import os

import pytest

from twobyteasr.projects.compact_history import Library, pack
from twobyteasr.studio.document_client import DocumentClient, executable, native_file


KEY = 'editor_branch_journal_v1'


@pytest.fixture(autouse=True)
def worker():
    if not os.environ.get('TWOBYTE_UNIFIED_HOME') or not executable().is_file():
        pytest.skip('run through unified_sandbox with the stage 6 Rust worker')


def save(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf8')
    return path


def graph(head, **nodes):
    return {KEY: dict(head=head, nodes=nodes)}


def cue(key, start):
    return dict(id=key, start_ms=start, end_ms=start+100, text=key)


def moved(rows, amount):
    return [dict(r, start_ms=r['start_ms']+amount, end_ms=r['end_ms']+amount) for r in rows]


def make_short():
    rows = [cue(str(i), i*110) for i in range(7)]
    library = Library()

    def short(delta):
        part = pack(delta, library)
        assert part is not None
        library.add(part.own)
        return [part.record()]

    def shift(start):
        return [[['cues', rank, field], [row[field]+start], [row[field]+start+20]]
                for rank, row in enumerate(rows) for field in ('start_ms', 'end_ms')]

    first = short(shift(0))
    second = short(shift(20))
    assert second[0][1][2] and not second[0][1][1]  # references a sibling's dictionary
    splice = short([[['cues'], moved(rows, 40), rows, 0], [['cues', 0, 'text'], ['0'], ['零']]])
    # Deliberately place the shared dictionary after its consumer.
    state = graph('b', b=dict(parent='z', delta=second), c=dict(parent='b', delta=splice),
                  z=dict(parent='root', delta=first))
    return dict(schema_version=1, media={}, studio_state=state, cues=moved(rows, 40))


@pytest.mark.parametrize('compact', [True, False])
def test_import_save_edit_visit_reopen(tmp_path, compact):
    doc = make_short()
    if not compact:
        from twobyteasr.projects.edit_journal import readable
        for key, node in readable(doc['studio_state'][KEY])['nodes'].items():
            doc['studio_state'][KEY]['nodes'][key]['delta'] = list(node['delta'])
    source = save(tmp_path/'source.2byteproj', doc)
    original = source.read_bytes()
    native = tmp_path/'native.2byteproj'
    checkout = tmp_path/'branch.2byteproj'
    with DocumentClient(source) as client:
        assert client.request('audit_legacy')['states'] == 4
        client.edit(op='text', id='cue:0', text='private')
        client.undo()
        assert client.request('get', id='cue:0')['text'] == '0'
        client.redo()
        client.save(native)
    assert native_file(native)
    with DocumentClient(native) as client:
        assert client.request('get', id='cue:0')['text'] == 'private'
        client.undo()
        client.redo()
        client.request('checkout_copy', id='c', path=checkout)
        assert client.request('get', id='cue:0')['text'] == 'private'
    with DocumentClient(checkout) as client:
        assert client.request('get', id='cue:0')['text'] == '零'
        assert client.request('audit_legacy')['replayed_edges'] == 6
    assert source.read_bytes() == original


@pytest.mark.parametrize('damage', ['reference', 'count', 'compressed'])
def test_damaged_short_history_fails_closed(tmp_path, damage):
    doc = make_short()
    record = doc['studio_state'][KEY]['nodes']['b']['delta'][0]
    if damage == 'reference':
        record[1][2] = ['missing']
    elif damage == 'count':
        record[2][0] += 1
    else:
        record[1][0] = 'invalid'
    source = save(tmp_path/'source.2byteproj', doc)
    with DocumentClient(source) as client:
        with pytest.raises(RuntimeError):
            client.request('checkout_copy', id='root', path=tmp_path/'bad.2byteproj')
        assert not (tmp_path/'bad.2byteproj').exists()
        assert client.request('get', id='cue:0')['start'] == 40


def recovered():
    exact = 'exact_token_text'
    estimate = 'legacy_uniform_display_estimate_not_acoustic'
    base = ['studio_state', 'caption_timeline', 'instances', 'abc']
    words = [dict(text=c, start_ms=200+i*25, end_ms=225+i*25, evidence_ref='ref') for i,c in enumerate('abc')]
    records = [[base+['evidence_clock_offset_ms'], [100], [30]]]
    for field in ('word_alignment', 'word_base_alignment'):
        records.append([base+[field], [exact], [estimate]])
    for field in ('words', 'word_base_words'):
        records.append([base+[field], words, [], 0])
    state = graph('a', a=dict(parent='root', delta=records),
                  sibling=dict(parent='a', delta=[[['cues', 0, 'text'], ['abc'], ['ok']]]))
    instance = dict(source_cue_id='abc', evidence_clock_offset_ms=30,
                    word_alignment=exact, word_base_alignment=exact, word_clock_offset_ms=0,
                    word_recovery=dict(source='project_asr_evidence', previous_alignment=exact, clock_offset_ms=20),
                    words=moved(words, -80), word_base_words=moved(words, -80), evidence_refs=['ref'])
    state['caption_timeline'] = dict(instances={'abc':instance})
    return dict(schema_version=1, media={}, studio_state=state, cues=[cue('abc', 120)])


def test_proven_cache_round_trip_reopens_original_bytes(tmp_path):
    doc = recovered()
    source = save(tmp_path/'source.2byteproj', doc)
    original = source.read_bytes()
    with DocumentClient(source) as c:
        assert c.request('audit_legacy_nodes')['cache_bridges'] == ['a']
        c.request('checkout_copy', id='root', path=tmp_path/'root.2byteproj')
    with DocumentClient(tmp_path/'root.2byteproj') as c:
        assert c.request('audit_legacy')['states'] == 3
        c.request('checkout_copy', id='a', path=tmp_path/'back.2byteproj')
    back = json.loads((tmp_path/'back.2byteproj').read_bytes())
    delta = back['studio_state'][KEY]['nodes']['a']['delta']
    assert len(delta) == 9
    del delta[5:]
    assert back == doc
    assert source.read_bytes() == original


@pytest.mark.parametrize('damage', ['text', 'clock', 'source', 'observation', 'timing'])
def test_unproven_cache_rejected_other_branch_independent(tmp_path, damage):
    doc = recovered()
    receipt = doc['studio_state']['caption_timeline']['instances']['abc']
    if damage == 'source':
        receipt['word_recovery']['source'] = 'manual'
    elif damage == 'clock':
        receipt['word_recovery']['clock_offset_ms'] += 1
    elif damage == 'observation':
        receipt['acoustic_word_observation'] = True
    else:
        for field in ('words', 'word_base_words'):
            if damage == 'text':
                receipt[field][0]['text'] = 'other'
            else:
                receipt[field][-1]['end_ms'] += 1
    with DocumentClient(save(tmp_path/'source.2byteproj', doc)) as c:
        audit = c.request('audit_legacy_nodes')
        assert audit['results']['root']['status'] == 'failed'
        assert audit['results']['sibling']['status'] == 'restored'
        with pytest.raises(RuntimeError, match='conflict'):
            c.request('audit_legacy')
        assert c.request('get', id='cue:abc')['text'] == 'abc'
