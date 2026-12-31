"""Instrument a disposable window. Event counts are not durations."""
import argparse
from pathlib import Path
from collections import Counter
import time
import gc
import json
from benchmark_studio_frames import studio, now


def main(args):
    out = args.output.resolve()
    report = dict(rows=[], gc=[])
    with studio(args.project, out) as (app, p, wait):
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from twobyteasr.design import app_events
        from twobyteasr.projects.document_read import read_records_only
        from twobyteasr.timeline.studio_commands import delete_cues_command

        rows = read_records_only(p.project)
        key = rows[450].id
        p.select_cue(key)
        QTest.qWait(250)
        active = None
        probe = QObject(p)
        warm = set()
        def notice(obj, event):
            if active is not None:
                kind = event.type().name
                active["counts"][kind] += 1
                if event.type() == QEvent.Paint:
                    active["paint"].setdefault(type(obj).__name__, round((now()-start)*1000,3))
            return False

        def gc_mark(phase, info):
            report["gc"].append([now(), len(report["rows"]), phase, info["generation"]])

        def status():
            worker = getattr(p,"_qc_worker",None)
            return dict(ass=p._ass_generation, compiling=p._ass_worker_running,
                        qc=[getattr(worker,n,0) for n in ("submitted","completed","discarded")],
                        saving=p._autosave_worker_running, widgets=len(app.allWidgets()))

        def measure(label, call):
            nonlocal start, active
            row = dict(label=label, warm=label in warm, before=status(), counts=Counter(), paint={})
            warm.add(label)
            active = row
            row["start"] = start = now()
            cpu = time.thread_time()
            call()
            row["command"] = (now()-start)*1000
            app.processEvents()
            row["first"] = (now()-start)*1000
            app.processEvents()
            row.update(ms=(now()-start)*1000, gui_cpu_ms=(time.thread_time()-cpu)*1000)
            active = None
            row["after"] = status()
            report["rows"].append(row)

        start = now()
        drawer = p.context_drawer
        types = (QEvent.Paint,QEvent.UpdateRequest,QEvent.LayoutRequest,QEvent.Show,QEvent.Hide,
                 QEvent.StyleChange,QEvent.FontChange,QEvent.Resize,QEvent.Timer,QEvent.MetaCall,
                 QEvent.ChildAdded,QEvent.ChildRemoved,QEvent.Polish)
        app_events.listen(probe, types, notice)
        gc.callbacks.append(gc_mark)
        try:
            for i in range(5):
                for label, idx in (("style",1),("motion",2),("video",p.video_transform_tab_index),
                                   ("assets",p.media_pool_tab_index)):
                    measure(label,lambda: p._toggle_drawer(idx))
                    assert drawer.currentIndex() == idx
                measure("mask",lambda: p.object_mask_button.setChecked(True))
                assert p.video.object_masks.opened
                measure("mask-close",lambda: p.object_mask_button.setChecked(False))
                measure("transform",lambda: p._toggle_drawer(p.video_transform_tab_index))
                measure("scope-style",lambda: p._toggle_drawer(1))
                for control, values in ((p.style_layer,("translation","original")),
                                        (p.style_scope,("current","all"))):
                    for v in values:
                        idx = control.findData(v)
                        assert idx >= 0, v
                        measure(v,lambda:control.setCurrentIndex(idx))
                measure("delete",lambda:p.undo_stack.push(delete_cues_command(
                    p.project, [rows[451+i].id], p.cue_controller.model_changed)))
                measure("undo",p.undo_stack.undo)
                QTest.qWait(25)
                (out/"panels.json").write_text(json.dumps(report))
            assert not p.session.runtime.subscriber_errors
            p.screen().grabWindow(int(p.winId())).save(str(out/"style.png"))
            report["verified"] = True
        finally:
            gc.callbacks.remove(gc_mark)
            app_events.unlisten(probe)
            (out/"panels.json").write_text(json.dumps(report))
    report["closed"] = True
    (out/"panels.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    main(parser.parse_args())
