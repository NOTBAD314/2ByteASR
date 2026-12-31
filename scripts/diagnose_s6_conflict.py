"""Offline, evidence-bound S6 recovery. Invoke through unified_sandbox.py.

A projection reached by undo can contain edits outside the journal. Never
interpret such a projection as proof of when a person adopted a change.
"""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

from scripts.audit_s6_nodes import KEY, check, digest, read_json, unpack_baseline

ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / 'tmp/rust7'
ART = ROOT / 'artifacts/rust-studio-unified'
WORKER = ART / 'twobyte-document.exe'
HISTORY = ART / 'evidence/history'
SOURCE_SHA = '275a1165af1b74686673b1d6aa0161d6f493fef5b3fad132f5c96bb338acec54'
EDGE = 'ebd7f8c5bd20462089ad947fe4a125d1'
EARLY = '3e254656f92c43c794d4f0bcd4e93c1e'
LATE = '5456169b614e4f2d8470746f7e463b8a'
CUT = '10b8e5b2c44142bb90aa1cc7344c0de2'
IDS = ('752', '753')
POS = 390


def chain(nodes, ancestor, child):
    """Exclusive of ancestor. Do not infer adjacency from wall time."""
    route, seen = [], set()
    while child != ancestor:
        check(child in nodes and child not in seen, 'missing, cyclic or unrelated history')
        route.append(child)
        seen.add(child)
        child = nodes[child]['parent']
    return route[::-1]


def rows(cues):
    indexed = {c['id']: c for c in cues}
    check(len(indexed) == len(cues), 'ambiguous cue identity')
    return indexed


def alternate(project, record, ids=IDS):
    """Build a candidate from an exact historical slice, never by text substitution."""
    from twobyteasr.projects.edit_journal import changes
    path, before, after, start = record
    check(path == ['cues'] and type(start) is int and start >= 0, 'not a cue splice')
    active = project['cues']
    current, previous, expected = map(rows, (active, before, after))
    actual = active[start:start+len(after)]
    check(list(rows(actual)) == list(expected), 'cue order changed')
    differences = []
    for i, (left, right) in enumerate(zip(after, actual), start):
        if left != right:
            changes(left, right, ['cues', i], differences)
    allowed = set()
    for key in ids:
        a, b = expected[key], current[key]
        instance = project['studio_state']['caption_timeline']['instances'][key]
        check(a['text'] == a['original_text'] == previous[key]['text'] == instance['text']
              and a['text'] != b['text'] and instance['source_cue_id'] == key
              and instance['evidence_refs'] == a['evidence_refs'] == previous[key]['evidence_refs'],
              'unproven text or source identity')
        override = b['appearance_override']
        check(override['text_alignment'] == {'text': b['text'], 'status': 'needs_alignment'}
              and type(override['manual_punctuation_epoch']) is int
              and override['manual_punctuation_epoch'] == 0
              and not {'manual_punctuation_epoch', 'text_alignment'} & a['appearance_override'].keys(),
              'unexpected text metadata')
        rank = start + list(expected).index(key)
        allowed.update({('cues', rank, 'text'),
                        ('cues', rank, 'appearance_override', 'text_alignment'),
                        ('cues', rank, 'appearance_override', 'manual_punctuation_epoch')})
    check({tuple(r[0]) for r in differences} == allowed, 'additional changes at splice')
    candidate = deepcopy(project)
    candidate['cues'][start:start+len(after)] = deepcopy(after)
    return candidate, differences


def trace(nodes, start, stop, first, second):
    """Track the two IDs through splices, including neighbouring splits and merges."""
    route = chain(nodes, start, stop)
    ranks = [c['id'] for c in first['cues']]
    observations = []
    for key in route:
        for i, (path, old, new, *tail) in enumerate(nodes[key]['delta']):
            if path == ['cues'] and tail != ['speaker_fields_v1']:
                pos, = tail
                check(type(pos) is int and 0 <= pos <= len(ranks)
                      and ranks[pos:pos+len(old)] == list(rows(old)), 'broken rank mapping')
                if set(IDS).intersection(rows(old)) or set(IDS).intersection(rows(new)):
                    observations.append((key, i, old, new))
                ranks[pos:pos+len(old)] = list(rows(new))
                check(len(set(ranks)) == len(ranks), 'duplicate live ID')
            elif path[0] == 'cues' and len(path) >= 2:
                check(type(path[1]) is int and 0 <= path[1] < len(ranks), 'missing cue')
                check(path[2:] != ['id'] and ranks[path[1]] not in IDS, 'direct cue change')
            elif path[:2] == ['studio_state', 'manual_caption_text']:
                check(len(path) >= 3 and path[2] not in IDS, 'manual text receipt')
    check(ranks == list(rows(second['cues'])), 'wrong destination identities')
    check(len(observations) == 1 and observations[0][0] == stop, 'unaccounted cue splice')
    _, pos, old, new = observations[0]
    for cue in IDS:
        check(rows(old)[cue] == rows(first['cues'])[cue]
              and rows(new)[cue] == rows(second['cues'])[cue], 'later evidence differs')
    return {'edges': len(route), 'first_later_splice': pos, 'direct_cue_edits': 0,
            'manual_text_receipts': 0, 'route': route}


def request(source, op, **fields):
    payload = json.dumps(dict(op=op, revision=0, **fields)).encode() + b'\n'
    result = subprocess.run([str(WORKER), str(source)], timeout=90, input=payload,
                            capture_output=True, check=True)
    response = json.loads(result.stdout)
    check(response['ok'] and response['revision'] == 0, response.get('error', op))
    return response['result']


def checkout(source, dest, target):
    request(source, 'checkout_copy', path=str(dest), id=target)
    # Rust checkout writes the cold graph last. Read just the hot state and
    # verify it by the independently archived whole-state hash at this target.
    marker = b'"editor_branch_journal_v1":{"head":"'
    with dest.open('rb') as stream:
        prefix = stream.read(32 << 20)
    data, sep, tail = prefix.partition(marker)
    check(sep and tail.startswith(target.encode() + b'",') and data.endswith(b','),
          'unknown checkout layout')
    return json.loads(data[:-1]+b'}}')


def local_graph(nodes, root, tip, at):
    """New isolated graph. Map its root explicitly and retain the original archive."""
    route = chain(nodes, root, tip)
    check(at in (root, tip) and route, 'invalid branch endpoints')
    isolated = {key: dict(nodes[key], delta=list(nodes[key]['delta'])) for key in route}
    isolated[route[0]]['parent'] = 'root'
    return {'head': 'root' if at == root else tip, 'nodes': isolated}


def save_branch(work, out, name, project, nodes, root, tip, at, hashes):
    from twobyteasr.projects.studio_project import load_project
    graph = local_graph(nodes, root, tip, at)
    project = deepcopy(project)
    original_id = project['project_id']
    project['project_id'] = uuid.uuid4().hex
    project['studio_state'][KEY] = graph
    raw = work / (name + '.2byteproj')
    with raw.open('x', encoding='utf8') as dest:
        json.dump(project, dest, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    project['studio_state'].pop(KEY)
    other = tip if at == root else root
    end = work / (name + '-end.2byteproj')
    endpoint = checkout(raw, end, tip if at == root else 'root')
    check(endpoint['project_id'] == project['project_id'], 'changed branch identity')
    normalized = digest(dict(endpoint, project_id=original_id))
    if other in hashes:
        check(normalized == hashes[other], 'wrong endpoint')
    back = work / (name + '-back.2byteproj')
    check(digest(checkout(end, back, graph['head'])) == digest(project), 'inverse differed')
    # Use the returned graph: any certified cache bridge is preserved in the copy.
    reloaded = load_project(back, apply_annotations=False, defer_caption_index=True)
    before = {c['id']: c['text'] for c in project['cues']}
    check(before == {c.id: c.text for c in reloaded.cues}, 'Studio reloaded different text')
    destination = out / raw.name
    request(back, 'save', checkpoint=True, path=str(destination))
    reopened = work / (name + '-reopened.2byteproj')
    check(digest(checkout(destination, reopened, graph['head'])) == digest(project),
          'native checkpoint lost data')
    check(digest(checkout(destination, work / (name + '-again.2byteproj'),
                          tip if at == root else 'root')) == digest(endpoint), 'reopen replay changed')
    return dict(file=destination.name, sha256=sha256(destination.read_bytes()).hexdigest(),
                project_id=project['project_id'], root_maps_to=root, head_maps_to=at, tip=tip,
                original_ids=list(graph['nodes']), inverse_verified=True, legacy_text_reloaded=True,
                endpoint_original_identity_sha256=normalized, endpoint_matches_prior=other in hashes,
                original_identity_sha256=digest(dict(project, project_id=original_id)),
                active_text={i: before[i] for i in IDS}, native_reopened=True)


def verify_branches(out, result):
    """Bound replay to the small isolated intervals, never the full archive."""
    reports = {}
    for item, size in zip(result['branches'], (4, 15), strict=True):
        path = out / item['file']
        check(path.resolve().parent == out.resolve() and sha256(path.read_bytes()).hexdigest()
              == item['sha256'], 'changed candidate')
        info = request(path, 'imported_history')
        check(len(info['nodes']) == size and {n['id'] for n in info['nodes']}
              == set(item['original_ids']), 'unexpected branch boundary')
        report = request(path, 'audit_legacy_nodes')
        check(report['failures'] == 0 and report['states'] == size + 1
              and report['replayed_edges'] == 2 * size, 'branch failed replay')
        reports[path.name] = report
    return reports


def analyze(source, work, out):
    from twobyteasr.studio.history_drawer_ui import _replay
    summary = json.loads((HISTORY/'summary.json').read_bytes())
    audit = json.loads((HISTORY/'rust.json').read_bytes())
    old = json.loads((HISTORY/'old.json').read_bytes())
    check(summary['native_sha256'] == audit['source'] == SOURCE_SHA
          == sha256(source.read_bytes()).hexdigest(), 'wrong S6 snapshot')
    baseline = work/'original.2byteproj'
    check(unpack_baseline(source, baseline) == summary['baseline'], 'wrong input evidence')
    saved, graph = read_json(baseline)
    head, nodes = graph['head'], graph['nodes']
    check(head == summary['head'] == audit['info']['head'] == old['head']
          and len(nodes) == summary['nodes'] == 512, 'wrong S6 graph')
    for item in audit['info']['nodes']:
        check(all(item[f] == nodes[item['id']][f] for f in ('label','time','parent')),
              'stage 6 node mismatch')
    hashes = {k: v['sha256'] for k, v in audit['audit']['results'].items() if v['status']=='restored'}
    check(digest(saved) == hashes[head] and len(hashes) == 308, 'wrong S6 saved state')
    chain(nodes, CUT, head)
    edge = checkout(source, work/'edge.2byteproj', EDGE)
    later = checkout(source, work/'later.2byteproj', LATE)
    check(digest(edge) == hashes[EDGE] and digest(later) == hashes[LATE], 'wrong checkpoint')
    record = list(nodes[EDGE]['delta'])[POS]
    check([i for i, r in enumerate(nodes[EDGE]['delta']) if r[0][0] == 'cues'] == [POS],
          'another cue edit shares this edge')
    first, changes = alternate(edge, record)
    try:
        _replay({'cues': deepcopy(edge['cues'])}, record, True)
    except ValueError as exc:
        check(getattr(exc, 'path', None) == ['cues', record[3]], 'unrelated old-engine error')
        refusal = str(exc)
    else:
        raise ValueError('Studio unexpectedly accepted conflicting text')
    _replay({'cues': deepcopy(first['cues'])}, record, True)
    path = trace(nodes, EDGE, LATE, edge, later)
    manifest = saved['recognition_evidence_files']['fields']
    evidence = json.loads(gzip.decompress((work/manifest['asr_evidence']['file']).read_bytes()))
    originals = json.loads(gzip.decompress((work/manifest['speaker_recovery']['file']).read_bytes()))
    spans = json.loads(gzip.decompress((work/manifest['segmentation_source_spans']['file']).read_bytes()))
    raw = originals['raw_segments']
    confirmations, receipts = {}, {}
    for cue in IDS:
        a, b = rows(first['cues'])[cue], rows(later['cues'])[cue]
        texts = []
        # The acoustic association for 753 also includes the next segment.
        # Only the archived character slices establish text ownership.
        refs = []
        for part in spans['cues'][cue]['parts']:
            ref = 'segment:' + str(part['source_id'])
            check(ref in a['evidence_refs'], 'unlinked source span')
            refs.append(ref)
            segment = evidence[ref]
            polish = segment['caption_arbitration']['terminology_polish']
            text = raw[part['source_order']]['text']
            check(text[part['char_start']:part['char_end']] == part['raw_text']
                  and text == segment['final_text'] == polish['input_text'] == polish['final_text'],
                  'recognition sources disagree')
            texts.append(part['raw_text'])
            receipts[ref] = dict(raw=text, final=segment['final_text'], firered=segment['firered_text'],
                                 sent_candidates=polish['sent_candidates'],
                                 returned_edits=polish['returned_edits'])
        check(''.join(texts) == a['text'], 'wrong source segments')
        transition = [(i, r) for i, r in enumerate(nodes[LATE]['delta'])
                      if r[0] == ['studio_state', 'caption_timeline', 'instances', cue, 'text']]
        check(len(transition) == 1 and transition[0][1][1:] == [[a['text']], [b['text']]],
              'receipt is not a matching before/after transition')
        check(all(cue not in p['studio_state'].get('manual_caption_text', {})
                  for p in (first, later, saved)), 'manual text requires separate review')
        confirmations[cue] = dict(refs=a['evidence_refs'], text_refs=refs, earlier=a['text'], later=b['text'],
            timeline_record=transition[0][0], saved_text=rows(saved['cues']).get(cue, {}).get('text'),
            saved_receipt=saved['studio_state']['caption_timeline']['instances'][cue]['text'])
    check(confirmations['752']['saved_text'] == confirmations['752']['later']
          and confirmations['753']['saved_text'] is None
          and any(r[0] == ['cues'] and '753' in rows(r[1]) and '753' not in rows(r[2])
                  for r in nodes[CUT]['delta']), 'saved state or deletion disagrees')
    early = save_branch(work, out, 'A-journal-candidate', first, nodes, EARLY, EDGE, EDGE, hashes)
    late = save_branch(work, out, 'B-later-checkpoint', later, nodes, LATE, CUT, LATE, hashes)
    check(early['project_id'] != late['project_id'] and late['original_identity_sha256'] == hashes[LATE],
          'fork identity or checkpoint changed')
    check(sha256(source.read_bytes()).hexdigest() == SOURCE_SHA, 'source changed')
    ids = [EARLY, nodes[EDGE]['parent'], EDGE, path['route'][0], nodes[LATE]['parent'], LATE, CUT, head]
    return dict(source_sha256=SOURCE_SHA, source_head=head, source_project_id=saved['project_id'],
                worker_sha256=sha256(WORKER.read_bytes()).hexdigest(),
                prior_worker_sha256=summary['worker_sha256'], original_nodes=len(nodes),
                original_rust_status=summary['rust'], original_studio_status=summary['studio'],
                original_attachments=summary['baseline']['attachments'], old_engine_refusal=refusal,
                direct_target=nodes[EDGE]['parent'], conflict_edge=EDGE, record=POS,
                before_count=len(record[1]), after_count=len(record[2]), differences=changes,
                landmarks={k:{field:nodes[k][field] for field in ('label','time','parent')} for k in ids},
                sources=receipts, cues=confirmations, gap=path, branches=[early, late],
                classification='damaged_history', automatic_crossing_allowed=False,
                adoption_origin=None, adoption_revision=None, original_verdict_changed=False,
                restrictions=['A is a reconstruction, not an independently saved revision.',
                    'B matches the previously verified later state before the subsequent cut.',
                    'Independent interval roots only. All original nodes remain in the source archive.',
                    'No evidence of who adopted the text or when. Never auto-merge the two versions.'])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path, help='new private copy of S6 before native edits')
    cli.add_argument('output', type=Path, help='new directory inside tmp/rust7')
    args = cli.parse_args()
    home = Path(os.environ['TWOBYTE_UNIFIED_HOME']).resolve()
    source, folder = args.source.resolve(strict=True), args.output.resolve()
    check(home.is_relative_to(PRIVATE) and all(Path(os.environ[k]).resolve().is_relative_to(home)
          for k in ('TEMP', 'LOCALAPPDATA', '2BYTEASR_USER_DATA_ROOT')), 'use unified_sandbox.py')
    check(source.is_relative_to(PRIVATE) and folder.is_relative_to(PRIVATE)
          and not folder.exists() and folder.parent.is_dir(), 'private copy and new destination required')
    os.environ['TUBAI_JOURNAL_MODE'] = 'python'
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        work = Path(temp)
        out = work/'result'
        out.mkdir()
        archive = out/'original-512.2byteproj'
        shutil.copyfile(source, archive)
        result = analyze(archive, work, out)
        check(sha256(source.read_bytes()).hexdigest() == SOURCE_SHA, 'input changed')
        (out/'branches.json').write_text(json.dumps(verify_branches(out, result), indent=2), encoding='utf8')
        (out/'conflict.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
        out.rename(folder)
    print(folder/'conflict.json')


if __name__ == '__main__':
    main()
