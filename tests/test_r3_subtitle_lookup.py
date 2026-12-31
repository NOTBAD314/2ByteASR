"""Compare two real Rust sessions byte for byte outside timing counters."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from scripts.verify_document_matched import fixture


def responses(tmp_path, enabled, count, clips):
    exe = os.environ.get('TWOBYTE_DOCUMENT_EXE')
    if not exe:
        pytest.skip('release document worker required')
    doc = fixture('movie.mp4', count, clips)
    # Nonchronological storage, ties and a caption across a cut.
    if count > 100:
        doc['cues'][7]['start_ms'] = doc['cues'][6]['start_ms']
        doc['cues'][6]['end_ms'] = doc['cues'][10]['end_ms']
        doc['cues'].reverse()
    path = tmp_path / 'source.2byteproj'
    original = json.dumps(doc).encode()
    path.write_bytes(original)
    commands = []
    def issue(op, rev, **data):
        commands.append(dict(op=op, revision=rev, ask=len(commands), **data))

    issue('studio_bind', 0, head='root')
    for rev in range(5):
        for at in (0, 59999, 60000, 66500, 69000, 89999):
            issue('playback', rev, at=at)
        for i in (0, 1, 7, 253, count-1, count, count+99):
            issue('page', rev, kind='cue', offset=i, limit=16)
        issue('page', rev, kind='cue', offset=0, limit=2048)
        issue('range', rev, kind='cue', start=60000, end=72000)
        issue('studio_snapshot', rev)
        if rev == 0:
            issue('studio_native', rev, parent='root', target='edge', command=dict(op='ripple', start=0, end=2000))
        elif rev < 4:
            parent, target = ('edge', 'root') if rev % 2 else ('root', 'edge')
            issue('studio_checkout', rev, parent=parent, target=target)
        else:
            issue('page', 1, kind='cue', offset=0, limit=1)
            issue('studio_indexes', rev)
    env = dict(os.environ, TWOBYTE_SUBTITLE_INDEX=str(int(enabled)))
    out = subprocess.run([exe, path], input=b''.join(json.dumps(c).encode()+b'\n' for c in commands),
                         capture_output=True, env=env, timeout=30, cwd=tmp_path, check=True)
    assert path.read_bytes() == original and not out.stderr
    rows = [json.loads(line) for line in out.stdout.splitlines()]
    assert len(rows) == len(commands)
    for request, reply in zip(commands, rows):
        assert reply['ask'] == request['ask']
        if not reply['ok']:
            assert request == commands[-2] and 'stale' in reply['error'], (request, reply)
            continue
        if request['op'] in ('studio_native','studio_checkout'):
            for k in ('core_us','live_bytes'):
                reply['result'].pop(k,None)
    assert not rows[-2]['ok']
    state = rows.pop()['result']
    assert state['enabled'] is enabled
    if enabled:
        assert state['reads'] and state['resident']
        assert state['shifts'] == 4
        assert state['builds'] == 1
    return rows


@pytest.mark.parametrize('count,clips', [(50,3), (500,250), (2500,1000), (10000,5000)])
def test_derived_reads_follow_document_across_checkout(tmp_path, count, clips):
    assert responses(tmp_path, True, count, clips) == responses(tmp_path, False, count, clips)
