"""Bounded, opt-in Studio controller -> Qt -> desktop timing on a copied project.

Use a new directory under tmp and set TWOBYTEASR_MPV to the local executable.
Controller samples retain the older command / event pump / paint / second
pump endpoint. A separate --desktop burst posts an actual Qt event per action.
Only use --profile and --isolate for diagnosis, never for delivery timings.
"""
from __future__ import annotations

import argparse
import cProfile
from contextlib import ExitStack
import faulthandler
import gc
import json
from pathlib import Path
from time import thread_time
from unittest.mock import patch

from benchmark_studio_frames import now, stats, studio
from trace_studio_phase4 import Trace


def operations(app, page, wait, args, result):
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtTest import QTest
    from twobyteasr.projects.document_read import read_cue_by_id, read_records_only
    from twobyteasr.timeline.studio_commands import delete_cues_command

    p = page.project
    rows = read_records_only(p)
    keys = [r.id for r in rows]
    runtime = page.session.runtime
    page.select_cue(keys[449])
    QTest.qWait(250)
    trace = Trace()
    trace.observe(page)
    rows_out = result['samples'] = []
    collections = result['collections'] = []

    def collect(phase, info):
        collections.append([now(), phase, info['generation'], info['collected']])

    def stamp():
        return round((now()-trace.begin/1e9)*1000, 3)

    class Watch(QObject):
        def eventFilter(self, obj, event):
            if trace.row is not None and event.type() == QEvent.Paint:
                trace.row.setdefault('panel', stamp())
            return False

    cls = type(page)
    table = type(page.cue_table)
    event, paint = cls.event, table.paintEvent

    def span(name, fn, *args):
        if trace.row is None:
            return fn(*args)
        timing = [name, stamp()]
        trace.row['spans'].append(timing)
        with trace.part(name, name):
            try:
                return fn(*args)
            finally:
                timing.append(stamp())

    def inspect(view, e):
        if view is page and e.type() in (QEvent.UpdateRequest, QEvent.LayoutRequest):
            return span(e.type().name, event, view, e)
        return event(view, e)

    def paint_rows(view, e):
        return span('table', paint, view, e)

    watch = Watch()
    profiles = {}
    stack = page.undo_stack

    def measure(action, fn, tab=None):
        revision = runtime.revision
        maps = getattr(runtime, 'playback_plan_builds', 0)
        media = getattr(page, '_video_composition_generation', 0)
        if tab is not None:
            panel = page.context_drawer.widget(tab)
            panel.installEventFilter(watch)
        if args.profile:
            profiler = profiles.setdefault(action, cProfile.Profile())
            profiler.enable()
        trace.begin_row(action)
        row = trace.row
        row.update(spans=[], at=trace.begin/1e9, tab=tab)
        with trace.part('business', action):
            fn()
        row['command'] = stamp()
        app.processEvents()
        row['pump'] = stamp()
        if tab is None:
            wait(lambda: 'table' in row['calls'], .8)
        else:
            wait(lambda: 'panel' in row and panel.isVisible(), 2)
            panel.removeEventFilter(watch)
        app.processEvents()
        rows_out.append(trace.end_row())
        if args.profile:
            profiler.disable()
        row.update(revision=runtime.revision-revision, maps=getattr(runtime, 'playback_plan_builds', 0)-maps,
                   media=getattr(page, '_video_composition_generation', 0)-media)
        assert not row['maps'] and not row['media'] and not row['signals']['modelReset'], row
        if action == 'select':
            assert not row['revision']

    def save():
        (args.output/'phases.json').write_text(json.dumps(result))

    gc.callbacks.append(collect)
    try:
        with patch.object(cls, 'event', inspect), patch.object(table, 'paintEvent', paint_rows):
            for i in range(args.samples):
                key = keys[450+i]
                original = read_cue_by_id(p, key).text
                measure('select', lambda: page.select_cue(key))
                assert page.selected_cue_id == key
                measure('edit', lambda: page.cue_controller.set_text(key, original+'改'))
                assert read_cue_by_id(p, key).text == original+'改'
                measure('delete', lambda: stack.push(delete_cues_command(p, [key], page.cue_controller.model_changed)))
                rows_out[-1].update(selected_next=page.selected_cue_id == keys[451+i],
                                    current_next=page.cue_table.currentIndex().row() == 450+i,
                                    table_offset=page.cue_table.currentIndex().row()-(450+i))
                assert len(read_records_only(p)) == len(keys)-1
                measure('restore', stack.undo)
                rows_out[-1].update(restored=page.selected_cue_id == key,
                                    table_offset=page.cue_table.currentIndex().row()-(450+i))
                assert read_cue_by_id(p, key).text == original+'改'
                QTest.qWait(25)
            save()
            for i in range(args.samples+2):
                tab = 2 if page.context_drawer.currentIndex() == 1 else 1
                measure('cold' if i < 2 else 'hot', lambda: page._toggle_drawer(tab), tab)
            if args.check_tiles:
                # Independent check after the original sample. Staying on
                # Motion must finish every card without the eager cards getter.
                from twobyteasr.caption_style.motion_inspector_ui import CHOICES
                page._toggle_drawer(page.motion_tab_index)
                inspector = page.motion_inspector
                stage = inspector.stages[inspector.tabs.currentIndex()]
                expected = {(stage, key) for key, _ in CHOICES[stage]}
                started = now()
                initial = len(expected.intersection(inspector._cards))
                wait(lambda: expected.issubset(inspector._cards), 3)
                result['motion'] = dict(stage=stage, initial=initial, total=len(expected),
                                        completion_ms=round((now()-started)*1000, 3))
                QTest.qWait(100)
                for i in range(args.samples):
                    tab = 2 if page.context_drawer.currentIndex() == 1 else 1
                    measure('loaded', lambda: page._toggle_drawer(tab), tab)
            assert not runtime.subscriber_errors
            before, cpu = now(), thread_time()
            count = gc.collect(2)
            result['forced'] = [round(1000*(now()-before), 3), round(1000*(thread_time()-cpu), 3), count]
    finally:
        gc.callbacks.remove(collect)
        save()
        for name, profiler in profiles.items():
            profiler.dump_stats(args.output/(name+'.prof'))
    print(result['forced'], flush=True)
    for action in dict.fromkeys(r['action'] for r in rows_out):
        group = [r for r in rows_out if r['action'] == action]
        print(action, *(stats([r[k] for r in group]) for k in ('command','wall_ms')), flush=True)
    if args.desktop:
        from benchmark_caption_desktop import desktop
        desktop(app, page, args.output, args.desktop.resolve())
    if args.isolate:
        isolate(app, page, result, keys)
        save()
    assert not runtime.subscriber_errors
    for row in rows_out:
        if row['action'] == 'delete':
            assert row['selected_next'] and row['current_next'], row
        if row['action'] == 'restore':
            assert row['restored'] and not row['table_offset'], row


def isolate(app, page, result, keys):
    """Diagnostic controls only. Never mix these rows into complete window timings."""
    from PySide6.QtTest import QTest
    from twobyteasr.diagnostics import editor_diagnostics
    cases = dict(full=None, timeline=page.timeline, properties=page.context_panel,
                 player=page.video, captions=page.cue_table, thumbnails=None, diagnostics=None)
    rows = result['controls'] = []
    for index, (case, widget) in enumerate(cases.items()):
        with ExitStack() as controls:
            if widget is not None:
                widget.setUpdatesEnabled(False)
                controls.callback(widget.setUpdatesEnabled, True)
            if case == 'diagnostics':
                controls.enter_context(patch.object(editor_diagnostics, 'record', lambda *a, **k: None))
            if case == 'thumbnails':
                cache = page.timeline._thumbnails
                old = cache.blockSignals(True)
                controls.callback(cache.blockSignals, old)
            QTest.qWait(40)
            samples = []
            for i in range(6):
                start = now()
                page.select_cue(keys[450 + ((index*6+i) % 2)])
                app.processEvents()
                app.processEvents()
                samples.append(round(1000*(now()-start), 3))
            rows.append(dict(case=case, samples=samples, timings=stats(samples)))
        QTest.qWait(45)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--samples', type=int, default=20)
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--check-tiles', action='store_true')
    parser.add_argument('--desktop', type=Path, help='capture_desktop_cadence.exe')
    parser.add_argument('--isolate', action='store_true')
    args = parser.parse_args()
    result = {'profile': args.profile}
    with studio(args.project.resolve(), args.output.resolve(), timings=result) as (app, page, wait):
        if args.samples:
            operations(app, page, wait, args, result)
        elif args.desktop:
            from benchmark_caption_desktop import desktop
            from twobyteasr.projects.document_read import read_records_only
            desktop(app, page, args.output, args.desktop.resolve())
            if args.isolate:
                isolate(app, page, result, [r.id for r in read_records_only(page.project)])
    from twobyteasr.glossary.adaptive_service import shutdown
    from twobyteasr.system.resident_worker import close_shared_worker
    faulthandler.dump_traceback_later(4)
    shutdown()
    close_shared_worker()
    result['closed'] = True
    (args.output/'phases.json').write_text(json.dumps(result))
