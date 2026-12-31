"""Bounded Studio Q/W history probe. Run via scripts/unified_sandbox.py.

Use --worker with a copied release worker. Hidden SubtitleStudioPage, real
models and Qt turns, no player or screen. This is not a headed latency gate.
"""
import argparse
from collections import Counter
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
import threading
from time import perf_counter
import traceback
import tracemalloc

import psutil


def distribution(values):
    values = sorted(values)
    n = len(values)
    return dict(n=n, maximum=values[-1], **{
        f'p{p}': values[math.ceil(n*p/100)-1] for p in (50, 95, 99) if n*(100-p) >= 100})


def summarize(path):
    rows = [json.loads(line) for line in path.read_text('utf8').splitlines()]
    groups, sustained, overall = {}, {}, {}
    for name in ('Q', 'W'):
        windows = []
        for offset in range(0, len(rows)-99, 100):
            group = [r for r in rows[offset:offset+100] if r['op'] == name]
            window = dict(end=offset+100)
            for field in ('dispatch_ms', 'elapsed_ms', 'gc_ms', 'core_us', 'roundtrip_ms', 'projection_ms',
                          'boundary_rows', 'shifted', 'ipc_bytes', 'wire_bytes'):
                window[field] = distribution(r[field] for r in group)
            windows.append(window)
        groups[name] = windows
        overall[name] = {field: distribution(r[field] for r in rows if r['op'] == name)
                         for field in ('dispatch_ms', 'elapsed_ms', 'gc_ms', 'core_us', 'projection_ms', 'ipc_bytes')
                         if any(r['op'] == name for r in rows)}
        if len(windows) >= 10:
            baseline = windows[0]['elapsed_ms']['p95']
            warm = windows[2]['elapsed_ms']['p95']
            for window in windows:
                window['p95_change_pct'] = round(100*(window['elapsed_ms']['p95']/baseline-1), 2)
                window['vs_201_300_pct'] = round(100*(window['elapsed_ms']['p95']/warm-1), 2)
            sustained[name] = all(windows[i]['p95_change_pct'] > 20 for i in (4, 9))
    return dict(overall=overall, windows=groups, both_500_and_1000_over_20pct=sustained)


def run(home, report, args):
    import PySide6.QtCore as core
    from PySide6.QtWidgets import QApplication
    from scripts.verify_document_matched import fixture

    class Settings(core.QSettings):
        def __init__(self, *a, **kw):
            super().__init__(str(home/'preferences.ini'), Settings.Format.IniFormat)

    core.QSettings = Settings
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.timing_journal import journal_path
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_edit_sequence import sequence_of

    app = QApplication([])
    assert app.platformName() == 'offscreen'
    install_gui_thread_collector(app)
    page = SubtitleStudioPage()
    page._seek = lambda *a, **kw: None  # Never load or seek synthetic media.
    source = home/'fixture.2byteproj'
    source.write_text(json.dumps(fixture('movie.mp4', 2500, 1000)), encoding='utf8')
    project = load_project(source, apply_annotations=False)
    page.project = project
    if not args.unsaved:
        page.project_path = source
    log = journal_path(source)
    assert log.resolve().is_relative_to(home) and not log.exists()
    bind_studio_reader(project)
    page.cue_model.set_project(project)
    page.timeline.set_project(project)
    session = bind(project)
    stack = page.undo_stack
    report.update(qt=core.qVersion(), qt_limit=stack.undoLimit(), checkpoints=[])
    note = session.note
    projection_ms = None

    def observe_patch(event, **payload):
        nonlocal projection_ms
        if event == 'project_patch':
            projection_ms = payload['projection_ms']
        return note(event, **payload)

    session.note = observe_patch
    rng = random.Random(args.seed)
    pattern = []
    for _ in range(10):
        turns = list('QW'*5)
        rng.shuffle(turns)
        pattern.extend(turns)
    python, rust = psutil.Process(), psutil.Process(session.client.proc.pid)
    gc_start = gc_ms = 0.0
    if args.allocation_probe:
        from twobyteasr.projects.studio_revisions import FrozenBlob
        descriptor = vars(FrozenBlob)['capture']
        original_capture = FrozenBlob.capture
        report['anchor_captures'] = 0

        def counted(cls, value, data=None):
            if value is session.anchor:
                report['anchor_captures'] += 1
            return original_capture(value, data)

        FrozenBlob.capture = classmethod(counted)

    def observe(phase, info):
        nonlocal gc_start, gc_ms
        if phase == 'start':
            gc_start = perf_counter()
        else:
            gc_ms += (perf_counter()-gc_start)*1000

    def verify(shift, head):
        assert session.head == stack.graph['head'] == head and not session.broken
        assert stack.route[stack.index()] == head
        last = read_cues(project)[-1]
        assert last.id == 'c2499' and last.start_ms == 2499*1600-shift
        for lane in (project.video_tracks[0].clips, project.audio_tracks[0].clips,
                     sequence_of(project).segments):
            assert len(lane) == 1000 and lane[-1].timeline_out_ms == 4000000-shift

    def verify_trim(index, step):
        source_in = (index*4000) % 100000
        start = index*3600
        length = 4000-40*(step+1)
        left = 40*pattern[index%10*10:index%10*10+step+1].count('Q')
        video = project.video_tracks[0].clips[index]
        audio = project.audio_tracks[0].clips[index]
        assert video.id == audio.linked_video_clip_id == f'v{index}' and audio.id == f'a{index}'
        for item in (video, audio, sequence_of(project).segments[index]):
            assert (item.timeline_in_ms, item.timeline_out_ms) == (start, start+length)
            assert (item.source_in_ms, item.source_out_ms) == (source_in+left, source_in+left+length)

    def checkpoint(n, receipt):
        status = session.client.request('studio_status')
        assert status['edges'] == n and status['head'] == session.head
        assert n == 0 or len(stack.graph['nodes']) == n
        # Inspect outside timed edits. Keep counts, never references to the
        # objects under test. Include Qt wrappers and Studio view revisions.
        objects = gc.get_objects()
        counts = Counter(type(obj).__name__ for obj in objects)
        del objects
        if not n:
            initial_counts.update(counts)
        relevant = ('Caption', 'Step', 'Journal', 'Selection', 'StateDelta', 'Scene', 'Playback',
                    'Clip', 'Segment', 'Cursor', 'Timer', 'QObject', 'QWidget', 'Revision', 'Tree')
        pending = tuple(page._timing_journal._pending)
        point = dict(edits=n, rust=status, python_rss=python.memory_info().rss,
                     pending_journal_batches=len(pending),
                     pending_journal_bytes=sum(len(data) for _, data in pending),
                     journal_bytes=log.stat().st_size if log.exists() else 0,
                     worker_rss=rust.memory_info().rss, qt_cursors=stack.count(),
                     python_blocks=sys.getallocatedblocks(), gc_tracked=sum(counts.values()),
                     counts={k: v for k, v in counts.items() if any(x in k for x in relevant)},
                     growth=dict((counts-initial_counts).most_common(25)),
                     gc_stats=gc.get_stats(), gc_ms=round(gc_ms, 3),
                     live_bytes=receipt.get('live_bytes'))
        report['checkpoints'].append(point)
        print(n, 'edits', status['history_bytes'], 'history bytes', flush=True)

    initial_counts = Counter()
    gc.callbacks.append(observe)
    try:
        app.processEvents()
        checkpoint(0, {})
        with (home/'edits.jsonl').open('x', encoding='utf8') as stream:
            for i in range(200 if args.allocation_probe else 1000):
                if args.allocation_probe and i == 150:
                    gc.collect()
                    report['probe_start_rss'] = python.memory_info().rss
                    tracemalloc.start(1)
                # Only the first 100 clips change length. Exactly ten one-frame
                # trims (five from each end) per clip. All later clips shift.
                op = pattern[i % 100]
                k, step = divmod(i, 10)
                at = 3600*k + (40 if op == 'Q' else 4000-40*(step+1))
                page.timeline.set_playhead(at)
                previous, before = session.head, gc_ms
                projection_ms = None
                start = perf_counter()
                ok = stack.native_playhead('ripple_start' if op == 'Q' else 'ripple_end', at, 'V1')
                dispatch = perf_counter()
                receipt = session.last_receipt
                app.processEvents()
                app.processEvents()
                # Local processEvents loops do not service deferred deletion
                # like app.exec(). Include that work in latency and RSS.
                app.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)
                elapsed = perf_counter()-start
                assert ok and session.head != previous and receipt['intent'] == 'ripple'
                assert session.client.revision == i+1 and not report['qt_errors'] and projection_ms is not None
                verify(40*(i+1), session.head)
                verify_trim(k, step)
                row = dict(receipt, op=op, at=at, edit=i+1, projection_ms=projection_ms,
                           dispatch_ms=round((dispatch-start)*1000, 3),
                           elapsed_ms=round(elapsed*1000, 3), gc_ms=round(gc_ms-before, 3),
                           ipc_bytes=receipt['request_bytes']+receipt['response_bytes'])
                stream.write(json.dumps(row)+'\n')
                if args.allocation_probe and i == 199:
                    gc.collect()
                    report.update(traced=tracemalloc.get_traced_memory(),
                                  tracer_bytes=tracemalloc.get_tracemalloc_memory(),
                                  probe_end_rss=python.memory_info().rss)
                    retained = tracemalloc.take_snapshot()
                    tracemalloc.stop()
                    report['top_retained'] = [str(stat) for stat in retained.statistics('lineno')[:25]]
                    del retained
                if (i+1) % 100 == 0:
                    stream.flush()
                    checkpoint(i+1, receipt)

        # Outside timings, distinguish pending Python cycles from live RSS.
        report['collected_after_run'] = gc.collect()
        app.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)
        report['after_gc'] = dict(python_rss=python.memory_info().rss,
                                  gc_tracked=len(gc.get_objects()), python_blocks=sys.getallocatedblocks())
        if not args.unsaved:
            page._timing_journal.flush(timeout=4)
            records = seeds = 0
            with log.open(encoding='utf8') as stream:
                for line in stream:
                    event = json.loads(line)
                    records += 1
                    assert event['timing_range_v1'][1] == -40
                    assert event['revision'] == records
                    seeds += int('seed' in event)
            report.update(journal_ranges=records, journal_seeds=seeds, journal_bytes=log.stat().st_size)
            assert records == (200 if args.allocation_probe else 1000) and seeds >= 1
        if args.allocation_probe:
            import marshal
            anchor = stack.graph['rust_anchor_v1']
            wire = marshal.dumps(anchor, 2)
            blobs = [obj.data for obj in gc.get_objects() if isinstance(obj, FrozenBlob)]
            report.update(anchor_bytes=len(wire), anchor_refcount=sys.getrefcount(anchor)-2,
                          anchor_blob_copies=sum(data == wire for data in blobs),
                          embedded_anchor_copies=sum(anchor['data'].encode() in data for data in blobs
                                                     if len(data) >= len(wire)),
                          retained_blob_bytes=sum(map(len, blobs)), blob_count=len(blobs))
            return

        original = session.head
        parent = stack.graph['nodes'][original]['parent']
        stack.undo()
        verify(39960, parent)
        stack.redo()
        verify(40000, original)
        stack.undo()
        verify(39960, parent)
        assert stack.native_playhead('ripple_start', 80, 'V1')
        branch = session.head
        assert branch != original and stack.graph['nodes'][branch]['parent'] == parent
        verify(40040, branch)
        for target, shift in ((original, 40000), (branch, 40040)):
            assert stack.checkout(target)
            verify(shift, target)
            session.pin(vars(project)['_formal_owner'].pin(project))
        status = session.client.request('studio_status')
        assert status['edges'] == 1001 and len(stack.graph['nodes']) == 1001
        report.update(branch=status, returned_to_both_heads=True)
    finally:
        del session.note
        if args.allocation_probe:
            FrozenBlob.capture = descriptor
            tracemalloc.stop()
        gc.callbacks.remove(observe)
        page.close_page()
        release(project)
        report['final_journal_bytes'] = log.stat().st_size if log.exists() else 0
    if not args.unsaved:
        assert report['final_journal_bytes'] > 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=20261224)
    parser.add_argument('--allocation-probe', action='store_true',
                        help='diagnostic only, trace retained Python allocations for edits 151-200')
    parser.add_argument('--unsaved', action='store_true',
                        help='exercise timing-journal retention with no project path')
    args = parser.parse_args()
    home = Path(os.environ['TWOBYTE_UNIFIED_HOME']).resolve()
    args.worker = args.worker.resolve(strict=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen', TWOBYTE_UNIFIED_STUDIO='1',
                      TWOBYTE_DOCUMENT_EXE=str(args.worker))
    report = dict(seed=args.seed, worker_sha256=hashlib.sha256(args.worker.read_bytes()).hexdigest(),
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  scope='D fixture, hidden SubtitleStudioPage, native_playhead + 2 turns, no player, no paint',
                  allocation_probe=args.allocation_probe, unsaved=args.unsaved, qt_errors=[], complete=False)
    start = perf_counter()

    def timeout():
        for child in reversed(psutil.Process().children(recursive=True)):
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        os._exit(124)

    def qt_error(*exc):
        report['qt_errors'].append(''.join(traceback.format_exception(*exc)))
        sys.__excepthook__(*exc)

    timer = threading.Timer(88, timeout)
    timer.daemon = True
    timer.start()
    sys.excepthook = qt_error
    try:
        run(home, report, args)
        assert not report['qt_errors']
        report['complete'] = True
    finally:
        report['seconds'] = round(perf_counter()-start, 3)
        if (home/'edits.jsonl').exists():
            report.update(summarize(home/'edits.jsonl'))
        (home/'endurance.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        timer.cancel()


if __name__ == '__main__':
    main()
