"""Bounded GC telemetry for isolated Studio runs, with no heap walk in callbacks.

The first/last observer separate the collection from existing diagnostics.
CPU clocks on Windows are quantized. Counts[0] is net allocation pressure,
not the number of tracked objects. Exact type censuses belong in a separate
headless replay: gc.get_objects() also takes references to paint devices.
"""
from collections import Counter, deque
import gc
import sys
import threading
import time


def _state():
    return dict(enabled=gc.isenabled(), thresholds=gc.get_threshold(),
                counts=gc.get_count(), stats=gc.get_stats(),
                callbacks=[getattr(cb, "__qualname__", type(cb).__name__) for cb in gc.callbacks])


class GcTrace:
    def __init__(self, limit=1024):
        self.rows = deque(maxlen=limit)
        self.total = 0
        self.context = {}
        self.active = False
        self.current = None

    def start(self):
        if self.active:
            raise RuntimeError("GC trace already running")
        self.initial = _state()
        self.main = threading.get_ident()
        self.active = True
        gc.callbacks.insert(0, self._front)
        gc.callbacks.append(self._back)
        return self

    def action(self, name, page=None, *, background=""):
        # Capture scalars only, on the GUI thread, at action boundaries.
        # Never inspect the page from a callback on an allocating thread.
        attrs = vars(page) if page is not None else {}
        self.context = dict(action=name, background=background, at=time.perf_counter(),
                            ass_generation=attrs.get("_ass_generation"),
                            ass_running=attrs.get("_ass_worker_running"),
                            formal_save=bool(attrs.get("_manual_save_in_progress")),
                            persistence_running=bool(attrs.get("_autosave_worker_running")),
                            closing=attrs.get("_close_thread") is not None,
                            web_preview=attrs.get("_web_live_worker") is not None,
                            presentation_pending=attrs.get("_caption_presentation_request") is not None)

    def _front(self, phase, info):
        now = time.perf_counter()
        if phase == "start":
            self.current = dict(entry=now, generation=info["generation"], counts=gc.get_count(),
                                thread=threading.get_native_id(), gui=threading.get_ident() == self.main,
                                context=self.context)
        elif self.current is not None:
            row = self.current
            row.update(end=now, wall_ms=(now-row["start"])*1000,
                       thread_ms=(time.thread_time()-row.pop("_thread"))*1000,
                       process_ms=(time.process_time()-row.pop("_process"))*1000,
                       collected=info["collected"], uncollectable=info["uncollectable"])

    def _back(self, phase, info):
        row = self.current
        if row is None:
            return
        if phase == "start":
            row["_thread"] = time.thread_time()
            row["_process"] = time.process_time()
            row["start"] = time.perf_counter()
        else:
            row["exit"] = time.perf_counter()
            row["callback_ms"] = ((row["exit"]-row["entry"])*1000 - row["wall_ms"])
            self.rows.append(row)
            self.total += 1
            self.current = None

    def stop(self):
        if self.active:
            for callback in (self._front, self._back):
                if callback in gc.callbacks:
                    gc.callbacks.remove(callback)
            self.active = False
        return dict(python=sys.version, implementation=sys.implementation.name, initial=self.initial,
                    final=_state(), dropped=self.total-len(self.rows), rows=list(self.rows))


def _census(generation):
    start = time.perf_counter()
    objects = gc.get_objects(generation)
    kinds = Counter(type(obj).__name__ for obj in objects)
    largest = max((len(x) for x in objects if type(x) in (dict, list, tuple)), default=0)
    total = len(objects)
    del objects
    return dict(generation=generation, tracked=total, top=kinds.most_common(12),
                max_items=largest, census_ms=(time.perf_counter()-start)*1000)


def replay(path, *, save_copy=False):
    """One warm-cache paired replay. No UI or automatic collections in this interval."""
    import weakref
    from twobyteasr.projects.studio_project import load_project, save_project_revision
    from twobyteasr.projects.document_read import read_cues, read_fields, read_records_only
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.projects.save_ownership import access, bind_studio_reader
    from twobyteasr.projects.project_read_cache import stats
    from twobyteasr.projects.edit_journal import KEY

    project = load_project(path, defer_caption_index=True)
    prepare(project)
    bind_studio_reader(project)
    rows = read_records_only(project)
    report = dict(cues=len(rows), nodes=len(read_fields(project, "studio_state")[KEY]["nodes"]),
                  detached_bytes=stats()["last_large_read"]["detached_bytes"],
                  note="Forced gen0/1 in a headless replay. Census outside GC warms data.")
    assert len(rows) == 1350 and report["nodes"] >= 146
    for read in (read_cues, read_records_only):
        start = time.perf_counter()
        snapshot = [(c.id, c.text, c.start_ms, c.end_ms) for c in read(project)]
        report[read.__name__] = (time.perf_counter()-start)*1000
        if read == read_cues:
            expected = snapshot
        else:
            assert expected == snapshot

    if save_copy:
        import os
        from pathlib import Path
        out = Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve()
        target = out / "saved.2byteproj"
        if "tmp" not in out.parts or target.exists():
            raise ValueError("use a fresh temporary test directory")
        path, _ = save_project_revision(vars(project)["_formal_owner"].pin(project), target, compact=True)
        report["saved_bytes"] = path.stat().st_size

    trace = GcTrace().start()
    enabled = gc.isenabled()
    gc.disable()  # emulate the desktop timer; restored immediately after the replay
    try:
        for label in ("retained", "released", "lazy_retained", "lazy_readonly"):
            trace.action("reset")
            gc.collect()
            trace.action(label)
            start = time.perf_counter()
            saved = load_project(path, defer_caption_index=label.startswith("lazy_"))
            owner = vars(saved)["_formal_owner"]
            row = report[label] = dict(detached=owner.reader_journal,
                                       indexed="_caption_revision" in vars(saved),
                                       count_before_borrow=gc.get_count())
            if label == "lazy_readonly":
                with access(saved):
                    by_id = {c.id: c.text for c in read_records_only(saved)}
            else:
                by_id = {c.id: c.text for c in saved.cues}
            assert len(by_id) == len(rows) and all(by_id[c.id] == c.text for c in rows)
            ref = weakref.ref(saved)
            row.update(reload_ms=(time.perf_counter()-start)*1000, detached_after=owner.reader_journal)
            del owner
            if label == "released":
                del saved, by_id
            row.update(released_before_gc=ref() is None, before=_census(0))
            gc.collect(0)
            row.update(released_after_gc=ref() is None, promoted=_census(1))
            gc.collect(1)
            if label != "released":
                del saved, by_id
    finally:
        report["gc"] = trace.stop()
        if enabled:
            gc.enable()
    return report


def promotion_replay(path):
    """Force the observed age (7 gen0 sweeps), then drive the real timer handler.

    Separate microbenchmark, never a GUI latency sample. The legacy control
    skips only the large-batch optimization. Python's thresholds stay fixed.
    """
    from twobyteasr.playback.playback_gc_budget import GuiThreadCollector
    from twobyteasr.projects.studio_project import load_project

    collector = GuiThreadCollector(pointer_down=lambda: False)
    assert collector.start()
    result = []
    try:
        warm = load_project(path)
        assert len(warm.cues) == 1350
        del warm
        for combined in (False, True, True, False):
            gc.collect()
            for _ in range(7):
                gc.collect(0)
            collector.LARGE_YOUNG_BATCH = GuiThreadCollector.LARGE_YOUNG_BATCH if combined else sys.maxsize
            probe = GcTrace().start()
            try:
                probe.action("reload")
                saved = load_project(path)
                assert len(saved.cues) == 1350
                probe.action("idle")
                collector.tick()
                small = []
                for _ in range(4):
                    small.extend([i] for i in range(800))
                    collector.tick()
            finally:
                log = probe.stop()
            result.append(dict(combined=combined, rows=log["rows"],
                               wall_ms=sum(r["wall_ms"] for r in log["rows"])))
            del saved, small
    finally:
        collector.stop()
    return result


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description="Forced replay on a temporary copy only")
    parser.add_argument("project", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save-copy", action="store_true")
    mode.add_argument("--promotion-only", action="store_true")
    args = parser.parse_args()
    if "tmp" not in args.project.resolve().parts:
        parser.error("supply a copy under tmp")
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    result = (promotion_replay(args.project.resolve()) if args.promotion_only
              else replay(args.project.resolve(), save_copy=args.save_copy))
    print(json.dumps(result, ensure_ascii=False))
