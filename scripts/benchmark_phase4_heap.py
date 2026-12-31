"""Isolated Studio data path. No visible window, playback, network or ASR.

Use a *copy* of the project. Run once per source/backend in a fresh process.
The only output kept is aggregate JSON. Explicit full collections delimit
object censuses and are separate from ordinary command latency.
"""
from __future__ import annotations

import argparse
from collections import Counter
import gc
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import weakref

import psutil


def elapsed(t):
    return round((time.perf_counter() - t)*1000, 3)


def distribution(rows):
    v = sorted(rows)
    return dict(n=len(v), p50=v[(len(v)-1)//2], p95=v[math.ceil(.95*len(v))-1],
                max=v[-1], over100=sum(x > 100 for x in v), raw_ms=rows)


def census():
    t = time.perf_counter()
    collected = gc.collect()
    full_ms = elapsed(t)
    mem = psutil.Process().memory_info()
    objects = gc.get_objects()
    types = Counter(type(value).__name__ for value in objects)
    kinds = ('dict', 'list', 'tuple', 'FrozenMap', 'FrozenBlob', 'JournalRecords', 'JsonDelta',
             'StudioCue', 'RenderCueDTO', 'CaptionRevision', 'OwnedProject', 'HistoryStack',
             'SetCueFieldsCommand', 'QWidget', 'QTimer', 'Future', 'Thread', 'cell', 'function',
             'TextTarget', 'FieldDirectory', 'deque', 'StudioRevisionStore')
    lexicon = getattr(sys.modules.get('pypinyin.constants'), 'PHRASES_DICT', {})
    return dict(tracked=len(objects), types={k: types[k] for k in kinds}, rss=mem.rss,
                process_peak=getattr(mem, 'peak_wset', None), full_gc_ms=full_ms,
                swept=collected, uncollectable=len(gc.garbage),
                pinyin_lists=sum(len(v)+1 for v in lexicon.values()))


def exercise(app, path, out, dest, edits):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.playback.playback_gc_budget import note_gui_interaction
    from twobyteasr.projects import project_read_cache, studio_project
    from twobyteasr.projects.document_read import read_records_only, read_cue_by_id, read_fields
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_session import StudioSession
    from twobyteasr.studio.history_drawer_ui import HistoryStack, journal
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.projects.edit_journal import KEY

    out['before'] = census()
    t = time.perf_counter()
    p = studio_project.load_project(path, defer_caption_index=True)
    project_read_cache.release_open_bytes(path)
    out['load_ms'] = elapsed(t)
    read = dict(project_read_cache.stats().get('last_large_read', {}))
    if 'journal' in read:
        read['journal'] = {k: v for k, v in read['journal'].items() if k != 'path'}
    out['read'] = read
    out['loaded'] = census()
    t = time.perf_counter()
    prepare(p)
    bind_studio_reader(p)
    out['prepare_ms'] = elapsed(t)
    page = QWidget()
    page.project = p
    page._revision_store = store = p._prepared_open[4]
    rt = p._studio_state_runtime
    owner = vars(p)['_formal_owner']
    assert owner.studio_bound and not owner.legacy
    rt.subscribe(store.consume)
    stack = HistoryStack(page)
    # Both banks are normally opened by the widgets before the first input.
    read_fields(p, 'studio_state')
    read_fields(p, 'generation_metadata')
    rows = read_records_only(p)
    out['cues'] = len(rows)
    out['original_nodes'] = len(journal(p)['nodes'])
    out['ready'] = census()
    refs = {k: weakref.ref(x) for k, x in [('project', p), ('store', store), ('owner', owner),
                                         ('runtime', rt), ('stack', stack), ('page', page)]}
    if edits:
        assert 1 <= edits <= len(rows)
        originals = [(c.id, c.text) for c in (rows[i] for i in range(edits))]
        for op in ('edit', 'undo', 'redo'):
            timings, pauses = [], []
            starts = {}

            def observe(phase, info):
                generation = info['generation']
                if phase == 'start':
                    starts[generation] = time.perf_counter()
                elif generation in starts:
                    pauses.append([generation, elapsed(starts.pop(generation))])

            gc.callbacks.append(observe)
            try:
                for identity, text in originals:
                    note_gui_interaction()
                    t = time.perf_counter()
                    if op == 'edit':
                        stack.push(SetCueFieldsCommand(p, identity, {'text': text + '※'}, 'Edit'))
                    else:
                        getattr(stack, op)()
                    app.processEvents()
                    timings.append(elapsed(t))
            finally:
                gc.callbacks.remove(observe)
            assert all(read_cue_by_id(p, k).text == v + ('' if op == 'undo' else '※') for k, v in originals)
            assert not rt.subscriber_errors and not owner.legacy
            out[op] = dict(latency=distribution(timings), gc_generation_ms=pauses,
                           nodes=len(journal(p)['nodes']), state=census())
        assert len(journal(p)['nodes']) == out['original_nodes'] + edits
        t = time.perf_counter()
        pin = owner.pin(p)
        out['pin_ms'] = elapsed(t)
        if dest:
            t = time.perf_counter()
            written, phases = studio_project.save_project_revision(pin, dest, compact=True)
            out['formal_save_ms'] = elapsed(t)
            out['save_phases'] = phases
            out['saved'] = census()
            restored = studio_project.load_project(written)
            project_read_cache.release_open_bytes(written)
            assert all(read_cue_by_id(restored, k).text == v + '※' for k, v in originals)
            old = json.loads(path.read_bytes())['studio_state'][KEY]['nodes']
            graph = restored.studio_state[KEY]
            assert len(graph['nodes']) == out['original_nodes'] + edits
            assert all(graph['nodes'][key] == node for key, node in old.items())
            assert journal(p)['head'] == graph['head']
            out['checked_reopened_nodes'] = len(graph['nodes'])
    rt.unsubscribe(store.consume)
    assert not rt.has_subscribers
    StudioSession(project=p, project_path=dest or path, runtime=rt, undo_stack=stack).close('switch')
    page.deleteLater()
    return refs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('copy', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--edits', type=int, default=100)
    parser.add_argument('--skip-save', action='store_true')
    parser.add_argument('--skip-reopen', action='store_true')
    args = parser.parse_args()
    if not os.environ.get('TWOBYTEASR_TEST_ROOT') or args.output.exists():
        parser.error('requires TWOBYTEASR_TEST_ROOT and a fresh output path')
    sys.path.insert(0, str(args.source.resolve()))
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.projects import studio_project
    assert Path(studio_project.__file__).resolve().is_relative_to(args.source.resolve())
    app = QApplication([])
    collector = install_gui_thread_collector(app)
    assert collector.active
    result = dict(tree=args.source.resolve().name, scope='isolated data + Qt history only',
                  input_bytes=args.copy.stat().st_size, sessions=[])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
            for edits in ([args.edits] if args.skip_reopen else [args.edits, 0]):
                session = {}
                result['sessions'].append(session)
                dest = None if args.skip_save else Path(temp) / 'roundtrip.2byteproj'
                refs = exercise(app, args.copy, session, dest, edits)
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
                session['closed'] = census()
                session['retained'] = [k for k, ref in refs.items() if ref() is not None]
    finally:
        collector.stop()
        args.output.write_text(json.dumps(result, indent=2), encoding='utf-8')
    for s in result['sessions']:
        print(result['tree'], s['load_ms'], s['prepare_ms'], s.get('formal_save_ms'),
              s['ready']['tracked'], s['ready']['full_gc_ms'], s['retained'])


if __name__ == '__main__':
    main()
