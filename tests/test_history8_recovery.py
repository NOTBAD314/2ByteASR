"""Release worker only. Preserve sibling branches across interrupted appends.

Use unified_sandbox.py with TWOBYTE_DOCUMENT_EXE. Set TWOBYTE_HISTORY8_S6=1 to
also replay against a disposable copy of the sealed legacy S6 migration.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from twobyteasr.studio.document_client import DocumentClient, executable


@pytest.mark.parametrize('s6', [False, True], ids=['new-document', 'archived-S6'])
def test_recover_after_branch_append(tmp_path, s6):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires an isolated worker')
    assert tmp_path.resolve().is_relative_to(Path(os.environ['TWOBYTE_UNIFIED_HOME']).resolve())
    native = tmp_path / 'new.2byteproj'
    if s6:
        if os.getenv('TWOBYTE_HISTORY8_S6') != '1':
            pytest.skip('explicit S6 check only')
        from scripts.diagnose_s6_conflict import SOURCE_SHA, ROOT
        source = ROOT / 'artifacts/rust-studio-2-dev/recovery/original-512.2byteproj'
        assert sha256(source.read_bytes()).hexdigest() == SOURCE_SHA
        shutil.copyfile(source, native)
    else:
        seed = tmp_path / 'seed.2byteproj'
        seed.write_text(json.dumps(dict(schema_version=1, media={}, cues=[
            dict(id=str(i), text=f'第{i}句', start_ms=i*1000, end_ms=i*1000+800)
            for i in range(4)])), encoding='utf8')
        with DocumentClient(seed) as client:
            client.save(native)
    base = native.read_bytes()

    def snapshot(doc, name):
        # Render projection excludes cold data. Check the entire sealed prefix
        # separately so this comparison cannot hide a lost journal or attachment.
        path = tmp_path / (name + '.json')
        doc.request('render', path=path)
        return sha256(path.read_bytes()).digest()

    with DocumentClient(native) as doc:
        original = snapshot(doc, 'original')
        if s6:
            graph = doc.request('imported_history')
            assert len(graph['nodes']) == 512
        row = doc.request('page', kind='cue', limit=1)[0]
        key = 'cue:' + row['id']
        doc.edit(op='text', id=key, text='分支甲')
        left = snapshot(doc, 'left')
        doc.undo()
        doc.edit(op='text', id=key, text='分支乙')
        right = snapshot(doc, 'right')
        assert len({original, left, right}) == 3
        assert doc.save()['records'] == 3
        committed = native.read_bytes()
        assert committed.startswith(base) and 0 < len(committed) - len(base) < 65536
        doc.undo()
        doc.redo(1)
        assert doc.save()['records'] == 2
        doc.proc.kill()
        doc.proc.wait(timeout=5)
    complete = native.read_bytes()
    assert complete.startswith(committed) and len(complete) > len(committed)
    with DocumentClient(native) as doc:
        assert snapshot(doc, 'complete') == left

    torn = tmp_path / 'torn.2byteproj'
    torn.write_bytes(complete[:-1])
    recovered = tmp_path / 'recovered.2byteproj'
    subprocess.run([executable(), 'recover', torn, recovered],
                   capture_output=True, timeout=60, check=True)
    assert torn.read_bytes() == complete[:-1]
    assert recovered.read_bytes() == committed
    with DocumentClient(recovered) as doc:
        if s6:
            assert graph == doc.request('imported_history')
        assert snapshot(doc, 'recovered-right') == right
        doc.undo()
        assert doc.info['branches'] == [1, 2]
        assert snapshot(doc, 'recovered-root') == original
        for branch, expected in ((1, left), (2, right)):
            doc.redo(branch)
            assert snapshot(doc, f'recovered-{branch}') == expected
            doc.undo()
    if s6:
        assert sha256(source.read_bytes()).hexdigest() == SOURCE_SHA
