"""Time the real revision writer on a copy, without creating a Studio window."""
import gc
from dataclasses import replace
import json
import os
from pathlib import Path
import threading
import time


def run(source, out, *, first_only=False, repeat_formal=False):
    from twobyteasr.diagnostics.save_trace import SaveTrace
    from twobyteasr.projects.studio_project import load_project, save_project_revision, save_autosave_revision
    from twobyteasr.projects.studio_project import release_autosave_session, autosave_fingerprint_sidecar
    from twobyteasr.projects.close_recovery import finish_recovery
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.edit_journal import KEY
    from twobyteasr.system.resident_worker import close_shared_worker

    if "tmp" not in out.parts or (out / "formal.2byteproj").exists():
        raise ValueError("Only use a fresh test directory")
    enabled = gc.isenabled()
    gc.disable()  # emulate the desktop automatic GC policy, no idle ticks
    try:
        project = load_project(source, defer_caption_index=True)
        bind_studio_reader(project)
        revision = vars(project)["_formal_owner"].pin(project)
        nodes = dict(dict(revision.studio_state.items)[KEY].items)["nodes"].items
        print(json.dumps(dict(cues=len(revision.cues), nodes=len(nodes),
            held_bytes=sum(len(getattr(getattr(getattr(n,'source',None),'delta',None),'data',b'')) for _,n in nodes))))
        dest = out / "formal.2byteproj"
        writes = [("formal", lambda: save_project_revision(revision, dest, compact=True))]
        if repeat_formal:
            from twobyteasr.timeline.caption_interval_tree import EditCost
            first = next(iter(revision.cues))
            tree = revision.cues.map_rows({first.id: replace(first, text='第二次正式保存')}, EditCost())
            updated = replace(revision, generation=revision.generation + 1, cues=tree)
            writes.append(("formal_repeated", lambda: save_project_revision(updated, dest, compact=True)))
        else:
            writes.append(("recovery", lambda: save_autosave_revision(revision, dest, out, session_id="probe")))
        for name, write in writes:
            trace = SaveTrace()
            # Scheduler delay includes OS contention. It is not a direct GIL measurement.
            delays = []
            stop = threading.Event()

            def observe():
                then = time.perf_counter_ns()
                while not stop.wait(.005):
                    now = time.perf_counter_ns()
                    delays.append(((now-then)/1e6, then))
                    then = now

            observer = threading.Thread(target=observe, daemon=True)
            observer.start()
            try:
                with trace.activate(), trace.span("whole"):
                    before = time.thread_time()
                    target, phases = write()
                    cpu_ms = (time.thread_time()-before)*1000
            finally:
                stop.set()
                observer.join(1)
            print(json.dumps(dict(name=name, size=target.stat().st_size, phases=phases,
                cpu_ms=cpu_ms, longest_samples=sorted(delays,reverse=True)[:5], trace=trace.payload())))

        if repeat_formal:
            from twobyteasr.projects.project_read_cache import read_payload
            payload = read_payload(dest, defer_journal=True)
            assert len(payload['cues']) == len(revision.cues)
            assert next(row for row in payload['cues'] if row['id'] == first.id)['text'] == '第二次正式保存'
            return
        if first_only:
            return
        # Compare the same final text edit twice. The old close path retired
        # the session cache before writing. Use the current writer in both.
        cues = tuple(revision.cues)
        edited = replace(revision, generation=revision.generation + 1,
                         cues=(replace(cues[0], text='退出前改字'), *cues[1:]))
        for strategy in ('reuse_on_close', 'evict_before_close'):
            if strategy == 'evict_before_close':
                release_autosave_session('probe')
            metrics = {}
            def flush():
                return save_autosave_revision(edited, dest, out, session_id='probe')[1]
            start = time.perf_counter()
            finish_recovery(None, threading.Lock(), flush, 'probe', metrics)
            elapsed = (time.perf_counter()-start)*1000
            assert metrics['autosave_status'] == 'saved'
            digest = autosave_fingerprint_sidecar(target)['content_fingerprint']
            if strategy == 'reuse_on_close':
                expected = digest
            else:
                assert digest == expected
            restored = load_project(target, defer_caption_index=True)
            bind_studio_reader(restored)
            actual = vars(restored)['_formal_owner'].pin(restored)
            fields = ('id', 'text', 'start_ms', 'end_ms', 'style_id')
            def visible(items):
                return [tuple(getattr(cue, k) for k in fields) for cue in items]
            assert visible(actual.cues) == visible(edited.cues)
            assert actual.styles == revision.styles and actual.media.path == revision.media.path
            after = dict(dict(actual.studio_state.items)[KEY].items)['nodes'].items
            assert [k for k,_ in nodes] == [k for k,_ in after]
            print(json.dumps(dict(name=strategy, phases=metrics, elapsed_ms=elapsed,
                                  digest=digest, nodes=len(after), verified_cues=len(edited.cues))))
    finally:
        close_shared_worker()
        if enabled:
            gc.enable()


if __name__ == "__main__":
    import sys
    threading.current_thread().name = "studio-persistence"
    run(Path(sys.argv[1]).resolve(), Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve(),
        first_only='--first-only' in sys.argv, repeat_formal='--repeat-formal' in sys.argv)
