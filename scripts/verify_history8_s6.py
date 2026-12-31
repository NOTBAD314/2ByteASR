"""Check the sealed S6 archive. Never splice the two text variants together.

Run via scripts/unified_sandbox.py with TWOBYTE_DOCUMENT_EXE pointing to a
private Release worker. The two outputs are independent disposable copies.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import uuid

from scripts import diagnose_s6_conflict as s6
from scripts.audit_s6_nodes import KEY, check, digest, read_json, rust_engine, unpack_baseline

BASE = s6.ROOT / 'tmp/rust8'
SEALED = s6.ROOT / 'artifacts/rust-studio-2-dev/recovery'


def checksum(path):
    return sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open('x', encoding='utf8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)


def branch(path, project, nodes, region, anchor, head):
    """Retain an entire connected component, including forks and bookmarks."""
    check(anchor in region and head in region, 'missing boundary')
    graph = {}
    for key in sorted(region - {anchor}):
        row = nodes[key]
        check(row['parent'] in region, 'orphan')
        graph[key] = dict(row, parent='root' if row['parent'] == anchor else row['parent'])
    state = dict(project['studio_state'])
    state[KEY] = dict(head='root' if head == anchor else head, nodes=graph)
    # Drop each expanded delta immediately. Some operations span 600 cues.
    with path.open('x', encoding='utf8') as stream:
        json.dump(dict(project, studio_state=state), stream, ensure_ascii=False,
                  allow_nan=False, separators=(',', ':'), default=list)


def replay(path, out, name):
    # The compact comparison branches fit in the ordinary 90 s checkout
    # budget. Earlier partitions may now exceed that as more steps replay.
    if name.startswith('A-hypothesis'):
        report = rust_engine(path, s6.WORKER)['audit']
    else:
        report = s6.request(path, 'audit_legacy_nodes')
    write(out / (name + '.json'), report)
    print(name, report['states'], report['failures'],
          [v['error'] for v in report['results'].values() if v['status'] == 'failed'], flush=True)
    return report


def isolated(work, out, name, project, nodes, region, anchor, head, hashes=None):
    source = work / (name + '.2byteproj')
    if hashes is not None:
        # Compare every branch state with the stage-six independent reference
        # before assigning a fresh ID. This internal file is never published.
        reference = work / 'reference.2byteproj'
        branch(reference, project, nodes, region, anchor, head)
        proof = replay(reference, out, name + '-reference')
        check(proof['states'] == len(region) and not proof['failures'], 'reference failure')
        for key, status in proof['results'].items():
            check(status['sha256'] == hashes[anchor if key == 'root' else key], 'wrong state')
    new_id = uuid.uuid4().hex
    candidate = dict(project, project_id=new_id)
    branch(source, candidate, nodes, region, anchor, head)
    if hashes is None:
        probe = replay(source, out, name + '-probe')
        if probe['failures']:
            kept = {k for k, v in probe['results'].items() if v['status'] == 'restored'}
            anchor = head
            while anchor != 'root' and nodes[anchor]['parent'] in kept:
                anchor = nodes[anchor]['parent']
            region = kept
            source = work / 'continuous.2byteproj'
            branch(source, candidate, nodes, region, anchor, head)
    dest = out / (name + '.2byteproj')
    s6.request(source, 'save', checkpoint=True, path=str(dest))
    verified = replay(dest, out, name)
    check(verified['states'] == len(region) and verified['replayed_edges'] == 2*(len(region)-1)
          and not verified['failures'] and set(verified['results']) == region - {anchor} | {'root'}
          and verified['results'][verified['head']]['sha256'] == digest(candidate),
          'bad branch after reopen')
    return dict(file=dest.name, sha256=checksum(dest), project_id=new_id, root_maps_to=anchor,
                head_maps_to=head, states=len(region), replayed_edges=verified['replayed_edges'],
                independent_reference=hashes is not None)


def verify(work, out):
    from twobyteasr.studio.history_drawer_ui import _replay
    source = SEALED / 'original-512.2byteproj'
    prior = json.loads((s6.HISTORY / 'summary.json').read_bytes())
    conflict = json.loads((SEALED / 'conflict.json').read_bytes())
    check(checksum(source) == s6.SOURCE_SHA == prior['native_sha256'] == conflict['source_sha256'],
          'archive mismatch')
    baseline = work / 'original.2byteproj'
    check(unpack_baseline(source, baseline) == prior['baseline'], 'original data or attachments changed')
    saved, graph = read_json(baseline)
    head, nodes = graph['head'], graph['nodes']
    check(len(nodes) == 512 and head == prior['head'] == conflict['source_head'], 'bad identity')
    print('baseline verified', flush=True)
    rust = rust_engine(source, s6.WORKER)
    write(out / 'audit.json', rust)
    old = json.loads((s6.HISTORY / 'rust.json').read_bytes())
    proof = json.loads((s6.HISTORY / 'reference.json').read_bytes())['results']
    audit = rust['audit']
    results = audit['results']
    check(rust['info'] == old['info'] and set(results) == set(nodes) | {'root'}
          and audit['replayed_edges'] == 614, 'imported history changed')
    failed = nodes[s6.EDGE]['parent']
    classes, hashes = {}, {}
    for key, item in results.items():
        check(item == old['audit']['results'][key], 'replay changed at ' + key)
        if item['status'] == 'restored':
            check(proof[key]['complete_state_equal'] is True, 'missing independent check')
            hashes[key] = item['sha256']
        elif key == failed:
            check(item['status'] == 'failed' and 'record 390' in item['error'], 'wrong failure')
            classes[key] = 'A'
        elif key != 'root':
            check(item == dict(status='blocked', by=failed), 'unknown blocker')
            classes[key] = 'D'
    check(len(hashes) == 308 and Counter(classes.values()) == {'A': 1, 'D': 203}
          and digest(saved) == hashes[head], 'wrong totals or changed saved state')
    print('original graph verified', flush=True)

    # Independent of Rust's parser: two incompatible complete cue splices in the
    # raw legacy journal. Verify the path between them and the old reader's veto.
    variants = []
    for entry, target in zip(conflict['branches'], (s6.EDGE, 'root'), strict=True):
        path = SEALED / Path(entry['file']).name
        check(checksum(path) == entry['sha256'], 'archived branch changed')
        variant = s6.checkout(path, work / path.name, target)
        check(variant['project_id'] == entry['project_id'], 'wrong candidate')
        variant['project_id'] = saved['project_id']
        check(digest(variant) == entry['original_identity_sha256'], 'wrong checkpoint')
        variants.append(variant)
    early, later = variants
    check(digest(later) == hashes[s6.LATE], 'later branch is not independent')
    delta = list(nodes[s6.EDGE]['delta'])[s6.POS]
    edge = s6.checkout(source, work / 'edge.2byteproj', s6.EDGE)
    check(digest(edge) == hashes[s6.EDGE], 'unrelated fields changed')
    route = s6.trace(nodes, s6.EDGE, s6.LATE, edge, later)
    check(route == conflict['gap'], 'different cue path')
    rebuilt, differences = s6.alternate(edge, delta)
    check(rebuilt == early and differences == conflict['differences'], 'unproven reconstruction')
    try:
        _replay({'cues': deepcopy(edge['cues'])}, delta, True)
    except ValueError as exc:
        check(getattr(exc, 'path', None) == ['cues', delta[3]], 'wrong old-reader failure')
        refusal = str(exc)
    else:
        raise ValueError('legacy reader accepted contradictory text')

    write(out / 'classes.json', dict(nodes=classes, original=prior['baseline'], head=head,
          source=s6.SOURCE_SHA, restored=len(hashes), old_reader=refusal, differences=differences,
          counts=dict(A=1, B=0, C=0, D=203), classification_scope='First failure from saved head only',
          historical_conditional_C=dict(edge=s6.EARLY, target=nodes[s6.EARLY]['parent'],
                                        fields=['speakers[0].name_font', 'audio_tracks[0].stream_ordinal'])))
    # The later branch starts at an independently checked point and includes
    # every descendant, including the final saved state and sibling branches.
    verified = {key for key in hashes if s6.LATE in s6.chain(nodes, 'root', key)}
    check(head in verified, 'missing saved state')
    b = isolated(work, out, 'B-independent', later, nodes, verified, s6.LATE, s6.LATE, hashes)
    # The hypothetical older interval can never increment the original count.
    a = isolated(work, out, 'A-hypothesis', early, nodes, set(classes) | {s6.EDGE, 'root'},
                 'root', s6.EDGE)
    check(checksum(source) == s6.SOURCE_SHA, 'archive changed')
    write(out / 'branches.json', dict(A=a, B=b, original_restored=len(hashes),
          automatic_merge=False, adoption_unknown=True, worker=rust['exe']))
    print(a, b, flush=True)


if __name__ == '__main__':
    home = Path(os.environ['TWOBYTE_UNIFIED_HOME']).resolve()
    check(home.is_relative_to(s6.PRIVATE / 'runs') and
          all(Path(os.environ[k]).resolve().is_relative_to(home)
              for k in ('TEMP', 'LOCALAPPDATA', '2BYTEASR_USER_DATA_ROOT')), 'use unified_sandbox.py')
    s6.WORKER = Path(os.environ['TWOBYTE_DOCUMENT_EXE']).resolve(strict=True)
    check(s6.WORKER.is_relative_to(BASE), 'private worker required')
    folder = (BASE / 'c' / uuid.uuid4().hex).resolve()
    check(folder.is_relative_to(BASE), 'invalid location')
    folder.mkdir()
    print(folder, flush=True)
    os.environ['TUBAI_JOURNAL_MODE'] = 'python'
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        verify(Path(tmp), folder)
