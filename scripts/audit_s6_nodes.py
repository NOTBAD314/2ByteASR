"""Read-only Rust / Studio journal audit. Use scripts/unified_sandbox.py and a private copy."""
import argparse
import csv
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import zlib
import subprocess
from copy import deepcopy

KEY = 'editor_branch_journal_v1'


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def unpack_baseline(source, dest):
    """Extract the immutable import bytes independently of Rust's project projection."""
    def block(row, limit):
        size = row['packed']
        check(0 < size <= limit, 'bad block length')
        data = stream.read(size)
        check(len(data) == size and sha256(data).hexdigest() == row['sha256'], 'bad block digest')
        return data

    def write(output, data):
        output.write(data)
        digest.update(data)

    digest = sha256()
    with source.open('rb') as stream, dest.open('xb') as output:
        check(stream.read(8) == b'2BYTED01', 'expected original unedited migration copy')
        length = int.from_bytes(stream.read(8), 'little')
        check(0 < length <= 4 << 20, 'bad index size')
        index = stream.read(length)
        check(sha256(index).digest() == stream.read(32), 'bad index')
        header = json.loads(index)
        for row in header['json']:
            decoder = zlib.decompressobj()
            data = decoder.decompress(block(row, 2 << 20), (1 << 20) + 1)
            check(len(data) <= 1 << 20 and decoder.eof and not decoder.unused_data, 'bad JSON chunk')
            write(output, data)
        for name, row in sorted(header['evidence'].items()):
            match = re.fullmatch(r'recognition_evidence\.([0-9a-f]{64})\.json\.gz', name)
            check(match is not None, 'bad evidence name')
            packed = block(row, 512 << 20)
            check(sha256(gzip.decompress(packed)).hexdigest() == match[1], 'bad evidence')
            with (dest.parent / name).open('xb') as file:
                file.write(packed)
        check(not stream.read(1), 'edited native snapshot is not a baseline')
    return dict(legacy_sha256=digest.hexdigest(), legacy_bytes=dest.stat().st_size,
                attachments=sorted(header['evidence']))


def old_engine(path):
    """An exact precondition failure blocks all longer paths with the same prefix."""
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.edit_journal import readable
    from twobyteasr.studio import history_drawer_ui as history
    project = prepare(load_project(path, apply_annotations=False, defer_caption_index=True))
    graph = readable(history.journal(project))
    head = graph['head']
    result = {}
    links = defaultdict(list)
    for key, node in graph['nodes'].items():
        links[node['parent']].append(key)
        links[key].append(node['parent'])
    stack = [(head, None, None)]
    while stack:
        target, previous, blocker = stack.pop()
        check(target not in result, 'invalid Studio graph')
        try:
            if blocker:
                result[target] = dict(status='blocked', by=blocker)
            else:
                fields = history._prepare(project, graph, head, target)
                result[target] = dict(status='prepared', fields=sorted(fields))
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            result[target] = dict(status='failed', field=getattr(exc, 'path', None),
                                  error=str(exc)[:256])
            if getattr(exc, 'path', None):
                blocker = target
        stack.extend((key, target, blocker) for key in links[target] if key != previous)
    check(len(result) == len(graph['nodes'])+1, 'disconnected Studio graph')
    return dict(head=head, results=result)


def rust_engine(source, executable):
    # The 512-state deep check is intentionally offline. A subprocess timeout
    # kills/reaps the worker even if one corrupted edge never returns.
    requests = [dict(op=name, revision=0) for name in ('imported_history', 'audit_legacy_nodes')]
    response = subprocess.run([str(executable), str(source)], timeout=450, check=True,
                              input=b''.join(json.dumps(r).encode()+b'\n' for r in requests),
                              capture_output=True)
    info, audit = map(json.loads, response.stdout.splitlines())
    check(info['ok'] and audit['ok'], info.get('error') or audit.get('error'))
    return dict(info=info['result'], audit=audit['result'],
                exe=sha256(executable.read_bytes()).hexdigest(), source=sha256(source.read_bytes()).hexdigest())


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(',', ':')).encode()).hexdigest()


def read_json(path):
    from twobyteasr.projects.native_journal import detach
    from twobyteasr.projects.edit_journal import JournalRecords, JsonDelta, readable
    raw = path.read_bytes()
    payload, deltas = detach(raw) or (raw, {})
    project = json.loads(payload)
    graph = project['studio_state'].pop(KEY)
    for key, delta in deltas.items():
        graph['nodes'][key]['delta'] = JournalRecords(JsonDelta(delta))
    return project, readable(graph)


def cache_rows(data, delta):
    """Independent check using word clocks, offsets, reference names, then all word properties."""
    rows = []
    for path, before, after, *_ in delta:
        if (len(path) != 5 or path[:3] != ['studio_state', 'caption_timeline', 'instances']
                or path[4] != 'word_base_alignment' or before != ['exact_token_text']
                or after != ['legacy_uniform_display_estimate_not_acoustic']):
            continue
        receipt = data['studio_state']['caption_timeline']['instances'][path[3]]
        if receipt['word_base_alignment'] == after[0]:
            continue
        original = {r[0][-1]: r for r in delta if len(r[0]) == 5 and r[0][:4] == path[:4]}
        recovery = receipt['word_recovery']
        clock = original['evidence_clock_offset_ms'][1][0]
        recorded = original['words'][1]
        shift = receipt['words'][0]['start_ms'] - recorded[0]['start_ms']
        check(clock + shift in (recovery['clock_offset_ms'], receipt['evidence_clock_offset_ms'])
              and recovery['source'] == 'project_asr_evidence', 'not a recovered clock')
        check(receipt['words'] == receipt['word_base_words'] == [
            dict(w, start_ms=w['start_ms']+shift, end_ms=w['end_ms']+shift) for w in recorded],
            'recovered words disagree')
        check(original['word_base_words'][1] == recorded and recorded, 'base words disagree')
        rows.append(dict(cue=path[3], shift_ms=shift, word_count=len(recorded), before=before[0], after=after[0],
                         cached_sha256=digest(receipt['words']), original_sha256=digest(recorded),
                         references=receipt['evidence_refs']))
    return rows


def replay(data, delta, reverse):
    from twobyteasr.studio.history_drawer_ui import _replay
    for record in reversed(delta) if reverse else delta:
        path, before, after, *splice = record
        if path == ['audio_tracks'] and splice:
            for track in before+after:
                if track.get('stream_ordinal') == -1:
                    del track['stream_ordinal']
        if len(path) == 4 and path[0] == 'media_pool' and path[2:] == ['audio_metadata', 'stream_index']:
            audio = data['media_pool'][path[1]]['audio_metadata']
            if (len(audio['streams']) == 1 and audio['stream_index'] == audio['streams'][0]['ordinal']
                    and set(before+after) == {audio['streams'][0]['index'], audio['streams'][0]['ordinal']}):
                continue
        _replay(data, record, reverse)


def presence(data):
    state = data['studio_state']
    cues = data.get('cues', [])
    visual = [c for t in data.get('video_tracks', []) for c in t['clips']]
    audio = [c for t in data.get('audio_tracks', []) for c in t['clips']]
    receipts = state.get('caption_timeline', {}).get('instances', {})
    return dict(cues=len(cues), word_rows=sum(len(i.get('words', ())) for i in receipts.values()),
                video=len(visual), audio=len(audio), speakers=len(data.get('speakers', [])),
                styles=len(data.get('styles', [])), manual=len(state.get('manual_caption_text', {})),
                translations=len(data.get('generation_metadata', {}).get('translations', {})),
                objects_sha256=digest([[r['id'] for r in group] for group in (cues, visual, audio)]),
                sources_sha256=digest([[c.get(k) for k in ('asset_id', 'source_in_ms', 'source_out_ms')]
                                       for c in visual+audio]),
                evidence=digest(data.get('recognition_evidence_files', data.get('asr_evidence'))))


def reference(path, rust, checkout):
    """Check complete state hashes, no exclusions beyond the cold journal itself."""
    from twobyteasr.recognition.word_timing_provenance import estimated_word_timing
    project, graph = read_json(path)
    head, nodes = graph['head'], graph['nodes']
    info, audit = rust['info'], rust['audit']
    check(info['head'] == audit['head'] == head, 'head mismatch')
    check(len(info['nodes']) == len(nodes) == 512, 'expected 512 imported nodes')
    check(set(audit['results']) == set(nodes) | {'root'}, 'incomplete Rust audit')
    links = defaultdict(list)
    for item in info['nodes']:
        key = item['id']
        row = nodes[key]
        check(all(item[field] == row.get(field, '') for field in ('parent','label','time')), 'identity mismatch')
        links[row['parent']].append((key, key, False))
        links[key].append((row['parent'], key, True))
    evidence = json.loads(gzip.decompress((path.parent /
        project['recognition_evidence_files']['fields']['asr_evidence']['file']).read_bytes()))
    repaired = {}
    if audit['cache_bridges']:
        projected, copy = read_json(checkout)
        check(digest(projected) == audit['results'][copy['head']]['sha256'], 'checkout state differs')
        check(set(nodes) == set(copy['nodes']), 'lost journal nodes')
        for key in nodes:
            a, b = nodes[key], copy['nodes'][key]
            check({k:v for k,v in a.items() if k!='delta'} == {k:v for k,v in b.items() if k!='delta'},
                  'changed original node identity')
            old, new = list(a['delta']), list(b['delta'])
            check(old == new[:len(old)], 'lost original delta records')
            if len(old) != len(new):
                repaired[key] = new[len(old):]
        check(set(repaired) == set(audit['cache_bridges']), 'unexpected extra records')
        del copy, projected
    table, bridges = {}, {}
    stack = [(head, None, project, None)]
    while stack:
        target, previous, state, edge = stack.pop()
        check(target not in table, 'cycle or duplicate ID')
        status = audit['results'][target]
        if status['status'] == 'restored':
            if edge:
                key, reverse = edge
                delta = list(nodes[key]['delta'])
                if key in repaired:
                    proof = cache_rows(state, delta)
                    check(proof and len(repaired[key]) == 4*len(proof), 'missing cache proof')
                    for item in proof:
                        item['timing'] = {ref:dict(estimated=estimated_word_timing(evidence[ref]),
                            basis=evidence[ref].get('caption_arbitration', {}).get('word_timing', {}).get('basis'))
                            for ref in item['references']}
                    bridges[key] = proof
                    delta += repaired[key]
                replay(state, delta, reverse)
            actual = digest(state)
            check(actual == status['sha256'], f'whole-state difference at {target}: {actual}')
            table[target] = dict(complete_state_equal=True, **presence(state))
        else:
            table[target] = dict(complete_state_equal=None)
        next_steps = [(to,key,rev) for to,key,rev in links[target] if to != previous]
        for index, (to, key, reverse) in enumerate(next_steps):
            stack.append((to, target, state if not index else deepcopy(state), (key, reverse)))
        if len(table) % 64 == 0:
            print('reference destinations', len(table), flush=True)
    check(len(table) == len(nodes)+1, 'disconnected history')
    return dict(results=table, bridges=bridges)


DOMAINS = {
    'caption_text': 'cues/text',
    'caption_time': 'cues/start_ms,end_ms',
    'word_alignment': 'studio_state/caption_timeline (including source_archive)',
    'recognition': 'asr_evidence,recognition_evidence_files + digest-verified attachments',
    'audio_envelopes': 'audio_tracks,studio_state/audio_track_gain_db',
    'clips': 'video_tracks,edit_sequence',
    'object_ids': 'cues,video_tracks,audio_tracks,media_pool',
    'source_times': 'edit_sequence,media_pool,video_tracks,audio_tracks',
    'styles': 'styles,style_recipes,cues/appearance_override',
    'manual_edits': 'edit_history,studio_state/manual_caption_text',
    'speakers': 'speakers,cues/speaker_id,studio_state/speaker_roles',
    'translation': 'generation_metadata/translations,translation_records,cues',
    'track_locks': 'studio_state,video_tracks,audio_tracks',
    'layers_effects': 'effects,studio_state,video_tracks',
    'keyframes': 'video_tracks,studio_state,effects,cues',
}


def report(out, baseline, rust, old, proof, returned):
    info, audit = rust['info'], rust['audit']
    check(info['head'] == old['head'], 'reader head changed')
    nodes = {row['id']: row for row in info['nodes']}
    children = Counter(row['parent'] for row in nodes.values())
    rows = []
    for key, node in nodes.items():
        status = audit['results'][key]
        previous = old['results'][key]
        reference_result = proof['results'][key]
        rows.append(dict(**node, children=children[key], siblings=children[node['parent']]-1,
                         studio=previous['status'], studio_reason=previous.get('error', previous.get('by')),
                         studio_field=previous.get('field'), rust=status['status'],
                         rust_reason=status.get('error', status.get('by')), sha256=status.get('sha256'),
                         **reference_result))
    counts = lambda k: dict(Counter(row[k] for row in rows))
    summary = dict(baseline=baseline, native_sha256=rust['source'], worker_sha256=rust['exe'],
                   head=info['head'], nodes=len(rows), branches=sum(n>1 for n in children.values()),
                   studio=counts('studio'), rust=counts('rust'), inverse_edges=audit['replayed_edges']//2,
                   root=dict(studio=old['results']['root'], rust=audit['results']['root']),
                   checked_states=sum(row['complete_state_equal'] is True for row in rows),
                   regression=[r['id'] for r in rows if r['studio']=='prepared' and r['rust']!='restored'],
                   recovery=proof['bridges'], returned_sha256=returned,
                   domain_scope=DOMAINS,
                   method=('Each restored digest covers every JSON field except the cold journal. '
                           'Identity, parent and branch structure are checked separately. '
                           'Prepared = Studio _prepare from the unchanged head. Blocked = path includes '
                           'a proven failed prerequisite. A missing field is checked as missing. '
                           'Equality does not assert acoustic quality or render output.'))
    with (out/'summary.json').open('x', encoding='utf8') as dest:
        json.dump(summary, dest, indent=2, ensure_ascii=False)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with (out/'nodes.csv').open('x', encoding='utf-8-sig', newline='') as dest:
        verdict_columns = ['check_'+domain for domain in DOMAINS]
        writer = csv.DictWriter(dest, fieldnames=fields+verdict_columns)
        writer.writeheader()
        for row in rows:
            values = {k:("'"+v if isinstance(v, str) and v.startswith(('=', '+', '-', '@')) else v)
                      for k,v in row.items()}
            verdict = 'equal' if row['complete_state_equal'] else 'unverified'
            writer.writerow({**values, **dict.fromkeys(verdict_columns, verdict)})
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    check(not summary['regression'], 'Rust unable to recover a Studio-prepared state')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='private copy, before any native edits')
    parser.add_argument('output', type=Path, help='new directory below tmp/rust6')
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[3]/'tmp/rust6'
    home = Path(os.environ['TWOBYTE_UNIFIED_HOME']).resolve()
    check(home.is_relative_to(base) and all(Path(os.environ[k]).resolve().is_relative_to(home)
          for k in ('2BYTEASR_USER_DATA_ROOT','TEMP','LOCALAPPDATA')), 'use unified_sandbox.py')
    source, out = args.source.resolve(strict=True), args.output.resolve()
    check(source.is_relative_to(base) and out.is_relative_to(base), 'private copies only')
    out.mkdir(exist_ok=False)
    os.environ.setdefault('TUBAI_JOURNAL_MODE', 'python')
    from twobyteasr.studio.document_client import DocumentClient, executable
    legacy = out/'legacy.2byteproj'
    baseline = unpack_baseline(source, legacy)
    old = old_engine(legacy)
    rust = rust_engine(source, executable())
    checkout, back = out/'checkout.2byteproj', out/'back.2byteproj'
    returned = None
    if repairs := rust['audit']['cache_bridges']:
        check(len(repairs)==1, 'this S6 audit expects one cache boundary')
        target = next(row['parent'] for row in rust['info']['nodes'] if row['id'] == repairs[0])
        with DocumentClient(source) as client:
            client.request('checkout_copy', id=target, path=checkout)
        with DocumentClient(checkout) as client:
            check(client.request('imported_history')['head']==target, 'wrong checkout destination')
            client.request('checkout_copy', id=rust['info']['head'], path=back)
        returned = digest(read_json(back)[0])
        check(returned == rust['audit']['results'][rust['info']['head']]['sha256'], 'round trip differs')
    proof = reference(legacy, rust, checkout)
    check(rust['source'] == sha256(source.read_bytes()).hexdigest(), 'snapshot changed')
    report(out, baseline, rust, old, proof, returned)


if __name__ == '__main__':
    main()
