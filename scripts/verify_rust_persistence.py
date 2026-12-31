"""Measure compact formal persistence and compare complete deferred history on isolated copies."""
import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from time import perf_counter


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as src:
        for block in iter(lambda: src.read(1024**2), b''):
            result.update(block)
    return result.hexdigest()


def run(folder):
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.native_journal import detach, JOURNAL
    from twobyteasr.timeline.caption_interval_tree import EditCost
    from twobyteasr.system.resident_worker import close_shared_worker
    source = folder / 's6.2byteproj'
    target = folder / 'probe.2byteproj'

    def inspect(path):
        result = detach(path.read_bytes())
        if not result:
            raise RuntimeError('Large journal scan unavailable')
        raw, nodes = result
        return json.loads(raw), {k: hashlib.sha256(v).digest() for k, v in nodes.items()}

    try:
        threading.current_thread().name = 'studio-persistence'
        t = perf_counter()
        project = sp.load_project(source, defer_caption_index=True)
        print(json.dumps(dict(load_ms=(perf_counter()-t)*1000, size=source.stat().st_size)), flush=True)
        bind_studio_reader(project)
        rev = vars(project)['_formal_owner'].pin(project)
        first = next(iter(rev.cues))
        changed = replace(first, text=first.text + '字')
        new = replace(rev, generation=rev.generation+1,
                      cues=rev.cues.map_rows({first.id: changed}, EditCost()))
        for name, snap in [('unchanged', rev), ('one_char', new), ('repeat', new), ('undo_snapshot', rev)]:
            t = perf_counter()
            _, phases = sp.save_project_revision(snap, target, compact=True)
            print(json.dumps(dict(name=name, elapsed_ms=(perf_counter()-t)*1000, **phases)), flush=True)
            if name == 'one_char':
                assert inspect(target)[0]['cues'][0]['text'] == changed.text
        left, old_nodes = inspect(source)
        right, new_nodes = inspect(target)
        assert left['studio_state'][JOURNAL] == right['studio_state'][JOURNAL] and old_nodes == new_nodes
        different = sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
        print(json.dumps(dict(history=True, arrays=len(old_nodes), different=different)), flush=True)
        assert not different
        before = digest(target)
        process = subprocess.run([sys.executable, __file__, str(folder), '--crash'], timeout=30)
        assert process.returncode == 17 and digest(target) == before
        restored = sp.load_project(target, defer_caption_index=True)
        assert restored.cues[0].text == first.text
        print(json.dumps(dict(recovered=True, cues=len(restored.cues))), flush=True)
    finally:
        close_shared_worker()


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('folder', type=Path)
    args.add_argument('--crash', action='store_true')
    options = args.parse_args()
    root = options.folder.resolve()
    if 'tmp' not in root.parts:
        raise ValueError('Use an isolated tmp folder with an S6 copy and its evidence files')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if not options.crash:
        out = root / 'persistence-check'
        out.mkdir()
        for item in [root / 's6.2byteproj', *root.glob('recognition_evidence.*.json.gz')]:
            shutil.copy2(item, out)
    else:
        out = root
    os.environ['2BYTEASR_USER_DATA_ROOT'] = str(out / 'home')
    if options.crash:
        from twobyteasr.projects import studio_project

        def interrupted():
            yield b'{"studio_state":' + b' ' * 1024**2
            os._exit(17)
        studio_project._atomic_json_blob_write(out / 'probe.2byteproj', interrupted())
    else:
        run(out)
