"""Short A/B diagnostic. Inject identical controller actions; include both event drains."""
import argparse
from pathlib import Path
import gc
import json
import time
from benchmark_studio_frames import studio, now


def main(args):
    import psutil
    data = dict(actions=[], gc=[], threshold=gc.get_threshold())
    out = args.output.resolve()
    usage = psutil.Process()
    psutil.cpu_percent()
    start = now()
    with studio(args.project, out) as (app, page, wait):
        from twobyteasr.projects.document_read import read_records_only
        from twobyteasr.timeline.studio_commands import delete_cues_command, merge_cues_command
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QObject, QEvent
        doc = page.project
        rows = read_records_only(doc)
        stack = page.undo_stack
        changed = page.cue_controller.model_changed
        data.update(launch_ms=1000*(now()-start), count=len(rows), gc_enabled=gc.isenabled(),
                    dpr=page.devicePixelRatioF())
        page.select_cue(rows[450].id)
        QTest.qWait(250)
        current = None

        class Seen(QObject):
            def eventFilter(self, obj, event):
                if current is not None and event.type() == QEvent.Paint:
                    current.setdefault('first_paint_start', 1000*(now()-s))
                return False

        probe = Seen(page)
        page.timeline.installEventFilter(probe)
        page.cue_table.viewport().installEventFilter(probe)

        def collect(phase, info):
            data['gc'].append([phase, info['generation'], now()-start, len(data['actions'])])

        def step(name, action):
            nonlocal s, current
            current = {'action':name}
            g, p, s = time.thread_time(), time.process_time(), now()
            action()
            current['command_ms'] = 1000*(now()-s)
            app.processEvents()
            current['pump1_ms'] = 1000*(now()-s)
            app.processEvents()
            current.update(ms=1000*(now()-s), gui=1000*(time.thread_time()-g),
                           proc=1000*(time.process_time()-p), ass_generation=page._ass_generation)
            data['actions'].append(current)
            current = None

        s = now()
        gc.callbacks.append(collect)
        try:
            for i in range(args.samples):
                row = rows[451+i]
                step("select", lambda: page.select_cue(row.id))
                step("edit", lambda: page.cue_controller.set_text(row.id, row.text+"改"))
                step("undo", stack.undo)
                step("redo", stack.redo)
                step("zoom", lambda: page._zoom_timeline(1.25 if i%2 else .8))
                step("scroll", lambda: page.timeline.set_visible_window(page.timeline.visible_start_ms+250,
                                                                         page.timeline.visible_duration_ms))
                step("panel", lambda: page._toggle_drawer(1+i%2))
                for name, create in (
                    ("delete", lambda: delete_cues_command(doc,[row.id],changed)),
                    ("merge", lambda: merge_cues_command(doc,[row.id,rows[452+i].id],changed))):
                    step(name, lambda: stack.push(create()))
                    assert len(read_records_only(doc)) == len(rows)-1
                    step("restore", stack.undo)
                    assert read_records_only(doc)[451+i].text == row.text+"改"
                QTest.qWait(25)
            data.update(cpu_pct=psutil.cpu_percent(),rss=usage.memory_info().rss,
                        pending_qc=bool(getattr(page, "_qc_full_scan_pending",False)))
            assert not page.session.runtime.subscriber_errors
        finally:
            gc.callbacks.remove(collect)
            (out/'ab.json').write_text(json.dumps(data))
        closing = now()
    data.update(closed=True,close_ms=1000*(now()-closing))
    (out/'ab.json').write_text(json.dumps(data))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('project',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--samples',type=int,default=6)
    main(parser.parse_args())
