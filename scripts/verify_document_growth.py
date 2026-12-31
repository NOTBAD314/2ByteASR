"""Probe legacy Q list owners or 1,000 resident Rust edits and their inverse.

Use separate processes. Legacy is an offscreen allocation probe, Rust times
DocumentClient commands including IPC. Neither measures first paint or playback.
"""
from __future__ import annotations

import argparse
from array import array
from collections import Counter
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import tracemalloc

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def fixture(out, duration):
    from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject, save_project
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of

    # Extra 40 s of lead-in in the 1,000-Q run keeps all 50 cues alive.
    start = duration - 40000
    project = SubtitleProject(StudioMedia(str(out / 'movie.mp4'), duration_ms=duration, width=320, height=180),
                              cues=[StudioCue(f'cue{i}', start+i*800, start+i*800+400, f'Line {i}')
                                    for i in range(50)])
    project.validate()
    project.media_pool[0].video_metadata.update(width=320, height=180, fps=25, vfr=False)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    for ms in (4000, 8000):
        clip_edit_command(project, 'V1', 'split', clip_id=project.video_tracks[0].clips[-1].id,
                          time_ms=ms).redo()
    return save_project(project, out / 'fixture.2byteproj')


def memory(process):
    info = process.memory_info()
    return dict(rss=info.rss, private=getattr(info, 'private', None), peak_rss=getattr(info, 'peak_wset', None))


def percentiles(samples):
    s = sorted(samples)
    return dict(n=len(s), p50=s[math.ceil(.5*len(s))-1], p95=s[math.ceil(.95*len(s))-1], maximum=s[-1])


def rust(out, exe):
    from twobyteasr.studio.document_client import DocumentClient
    path = fixture(out, 140000)
    native = out / 'sequence.2byteproj'
    checkpoints = (0, 50, 100, 200, 300, 500, 1000)
    timings = array('d', [0.0])*1000
    undo = array('d', timings)
    collections = [0]*3
    longest = 0
    begin = 0
    samples = []
    deadline = time.monotonic()+120

    def on_gc(phase, info):
        nonlocal begin, longest
        if phase == 'start':
            begin = time.perf_counter_ns()
        else:
            longest = max(longest, time.perf_counter_ns()-begin)
            collections[info['generation']] += 1

    with DocumentClient(path, exe=exe) as c:
        py, worker = psutil.Process(), psutil.Process(c.proc.pid)

        def state():
            return [c.request('page', kind=k, limit=64) for k in ('video', 'audio', 'cue')]

        initial = state()
        key = 'video:'+initial[0][-1]['id']
        assert initial[0][-1]['rate'] == 1 and len(initial[2]) == 50
        c.save(native)
        gc.collect()
        gc.callbacks.append(on_gc)
        try:
            previous = 0
            for n in checkpoints:
                for i in range(previous, n):
                    if time.monotonic() > deadline:
                        raise TimeoutError('Q sequence exceeded budget')
                    start = time.perf_counter_ns()
                    change = c.edit(op='q', id=key, at=8080)
                    timings[i] = (time.perf_counter_ns()-start)/1e6
                    assert c.revision == i+1 and change['shifted'] == 50 and change['can_undo']
                assert c.request('get', id=key)['source'] == 8000+80*n
                assert c.request('get', id='cue:cue0')['start'] == 100000-80*n
                a, b = memory(py), memory(worker)
                stats = c.request('stats')
                assert stats['cursor'] == stats['nodes'] == n
                write = c.save() if n else None
                tracked = Counter(type(x).__name__ for x in gc.get_objects())
                samples.append(dict(depth=n, python=a, rust=b, rss_sum=a['rss']+b['rss'],
                                    tracked=tracked.total(), lists=tracked['list'], dicts=tracked['dict'],
                                    generations=[len(gc.get_objects(g)) for g in range(3)],
                                    gc_counts=collections.copy(), gc_max_ms=longest/1e6,
                                    history=stats, save=write,
                                    bytes_per_edit=write['growth']/(n-previous) if n else None,
                                    interval_ms=percentiles(timings[previous:n]) if n else None,
                                    last50_ms=percentiles(timings[n-50:n]) if n else None))
                previous = n
        finally:
            gc.callbacks.remove(on_gc)
        final = state()
        for i in range(1000):
            if time.monotonic() > deadline:
                raise TimeoutError('Undo sequence exceeded budget')
            start = time.perf_counter_ns()
            change = c.undo()
            undo[i] = (time.perf_counter_ns()-start)/1e6
            assert c.revision == 1001+i and change['can_undo'] == (i != 999)
            assert c.request('get', id=key)['source'] == 8000+80*(999-i)
        assert state() == initial and c.request('stats')['cursor'] == 0
    with DocumentClient(native, exe=exe) as c:
        assert state() == final and c.request('stats')['nodes'] == 1000
    return dict(exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(), samples=samples,
                q_ms=list(timings), undo_ms=list(undo), q=percentiles(timings), undo=percentiles(undo),
                undo_all=True, reopen_at_1000=True)


def legacy(out):
    import PySide6.QtCore as core
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    class IsolatedSettings(QSettings):
        def __init__(self, *args, **kwargs):
            if len(args) > 1 and isinstance(args[1], str):
                super().__init__(str(out/'prefs.ini'), QSettings.Format.IniFormat)
            else:
                super().__init__(*args, **kwargs)

    core.QSettings = IsolatedSettings
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.history_drawer_ui import journal

    app = QApplication([])
    page = SubtitleStudioPage()
    page.open_project(fixture(out, 100000))
    stack = page.undo_stack

    def q():
        page.timeline.set_playhead(8080)
        QTest.keyClick(page.timeline, Qt.Key_Q)
        app.processEvents()

    q()
    gc.collect()
    # Pin the initial lists only through the edits, so a freed address
    # cannot be recycled for an uncounted history list.
    pinned = [x for x in gc.get_objects() if type(x) is list]
    old = {id(x) for x in pinned}
    tracemalloc.start(6)
    for _ in range(5):
        q()
    assert stack.index() == 6
    del pinned
    gc.collect()
    live = [x for x in gc.get_objects() if type(x) is list and id(x) not in old]
    origins = Counter()
    for x in live:
        trace = tracemalloc.get_object_traceback(x)
        origins[' '.join(f'{Path(f.filename).name}:{f.lineno}' for f in trace) if trace else 'unknown'] += 1
    tracemalloc.stop()
    ids = {id(x) for x in live}
    del live
    graph = stack.graph
    shared = graph is journal(page.project)
    classes = Counter()
    seen = set()

    def visit(value, role):
        if id(value) in seen:
            return
        seen.add(id(value))
        if type(value) is list and id(value) in ids:
            classes[role] += 1
        if isinstance(value, (list, tuple, dict)):
            for child in value.values() if isinstance(value, dict) else value:
                visit(child, role)

    for node in graph['nodes'].values():
        delta = node['delta']
        if type(delta) is not list:
            continue
        if id(delta) in ids:
            classes['delta'] += 1
        for record in delta:
            if id(record) in ids:
                classes['record'] += 1
            for name, item in zip(('path', 'old', 'new'), record):
                visit(item, f'{record[0][0]}.{name}')
    count = classes.total()
    delta_ids = {id(n['delta']) for n in graph['nodes'].values() if id(n['delta']) in ids}
    del node, delta, record, item
    for i in range(1, 6):
        command = stack.command(i)
        for side in (command._before, command._after):
            for lane in side[:2]:
                visit(lane.tracks, 'track_order')
                for shell, _ in lane.tracks:
                    visit(shell.clips, 'shell.clips')
                for row in lane.rows.values():
                    visit(vars(row), 'clip')
            visit(side[2], 'groups')
            visit(vars(side[3].shell), 'sequence')
    visit(page.project.studio_state.get('caption_timeline'), 'current_receipts')
    for cue in page.project.cues:
        visit(vars(cue), 'current_cue')
    keys = set(graph['nodes'])
    del graph
    stack.undo()
    survive = keys.issubset(stack.graph['nodes'])
    # Only this disposable fixture. Drop the Qt command objects and then
    # swap the history for an equivalent packed copy. Verify list lifetimes.
    from twobyteasr.projects.edit_journal import JournalRecords, KEY
    stack.clear()
    retained = sum(id(n['delta']) in delta_ids for n in journal(page.project)['nodes'].values())
    packed = {**stack.graph, 'nodes': {
        k: {**v, 'delta': JournalRecords.of(v['delta'])} if type(v['delta']) is list else v
        for k, v in stack.graph['nodes'].items()}}
    page.project.studio_state[KEY] = packed
    stack.graph = packed
    gc.collect()
    still_live = sum(id(x) in delta_ids for x in gc.get_objects() if type(x) is list)
    return dict(probe_q=5, new_live_lists=len(ids), allocation_stacks=origins, graph_lists=count,
                project_stack_share_graph=shared, owners=classes, unclassified=len(ids)-classes.total(),
                nodes_survive_undo=survive, deltas_after_clear=retained, deltas_after_repack=still_live)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--exe', type=Path)
    mode.add_argument('--legacy-dll', type=Path)
    args = parser.parse_args()
    out = args.output.resolve()/str(time.time_ns())
    out.mkdir(parents=True)
    os.environ.update(LOCALAPPDATA=str(out/'local'), APPDATA=str(out/'roaming'), TEMP=str(out), TMP=str(out),
                      **{'2BYTEASR_USER_DATA_ROOT': str(out/'data')})
    if args.legacy_dll:
        os.environ.update(QT_QPA_PLATFORM='offscreen', TWOBYTE_TIMELINE_DLL=str(args.legacy_dll.resolve(strict=True)))
        data = legacy(out)
    else:
        data = rust(out, args.exe.resolve(strict=True))
    result = out/'growth.json'
    result.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(result)


if __name__ == '__main__':
    main()
