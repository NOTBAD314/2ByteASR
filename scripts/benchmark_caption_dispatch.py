"""Isolate deletion publication and GC overlap on a disposable Studio window."""
from __future__ import annotations
import argparse
import gc
import json
from dataclasses import replace
from pathlib import Path
from time import thread_time, process_time
from unittest.mock import patch

from benchmark_studio_frames import studio, now


def main(args):
    output = args.output.resolve()
    report = {"samples": [], "gc": [], "reloads": []}
    with studio(args.project, output) as (app, page, wait):
        from PySide6.QtTest import QTest
        from twobyteasr.projects.document_read import read_records_only
        from twobyteasr.projects.save_ownership import SaveOwner
        from twobyteasr.projects.studio_project import load_project
        from twobyteasr.timeline.studio_commands import delete_cues_command
        from twobyteasr.studio import published_caption_edit
        project = page.project
        rows = read_records_only(project)
        keys = [r.id for r in rows]
        page.select_cue(keys[450])
        QTest.qWait(350)
        stack = page.undo_stack
        runtime = page.session.runtime
        original = SaveOwner.committed_clip
        publish = published_caption_edit.publish
        origin = now()
        def ts():
            return round((now()-origin)*1000, 4)

        def collection(phase, info):
            report["gc"].append((ts(), phase, info["generation"], info["collected"]))

        sample = None

        def captured(owner, doc, delta):
            if sample is None or doc is not project:
                return original(owner, doc, delta)
            preserve = delta.preserves_media
            sample.update(preserve=preserve, local=delta.local_caption_state,
                          media_ids=len(delta.affected_sequence_ids))
            if sample["case"] == "reuse" and preserve:
                delta = replace(delta, local_caption_state=True)
            start = ts()
            original(owner, doc, delta)
            sample["pin"] = round(ts()-start, 4)

        def published(view, delta):
            if view is not page or sample is None:
                return publish(view, delta)
            if sample["case"] == "rebind":
                delta = replace(delta, preserves_media=False)
            start = ts()
            publish(view, delta)
            sample["publish"] = round(ts()-start, 4)

        def measure(case, i, serial, action):
            nonlocal sample
            sample = dict(case=case, index=i, serial=serial, start=ts())
            g, p = thread_time(), process_time()
            before = getattr(page, "_video_composition_generation", 0)
            action()
            sample["command"] = ts()
            app.processEvents()
            sample["drain"] = ts()
            app.processEvents()
            sample.update(end=ts(), gui=round((thread_time()-g)*1000, 3),
                          process=round((process_time()-p)*1000, 3),
                          media=getattr(page, "_video_composition_generation", 0)-before)
            report["samples"].append(sample)
            sample = None

        def save():
            (output/"dispatch.json").write_text(json.dumps(report))

        gc.callbacks.append(collection)
        try:
            with patch.object(SaveOwner, "committed_clip", captured), patch.object(
                    published_caption_edit, "publish", published):
                cases = ("ordinary", "reuse", "rebind")
                for i in range(10):
                    for j in range(3):
                        case = cases[(i+j)%3]
                        key = keys[450+(i%5)]
                        measure(case, i, "delete", lambda: stack.push(delete_cues_command(
                            project, [key], page.cue_controller.model_changed)))
                        assert len(read_records_only(project)) == len(keys)-1
                        measure(case, i, "undo", stack.undo)
                        assert read_records_only(project)[450+(i%5)].id == key
                    save()
                # Reproduce the previous benchmark's separate verification document
                # remaining alive on the UI thread immediately before editing.
                before = ts()
                reread = load_project(output/"case.2byteproj")
                report["reloads"].append([before, ts(), len(reread.cues)])
                for i in range(20):
                    key = keys[450+(i%5)]
                    measure("after_read", i, "delete", lambda: stack.push(delete_cues_command(
                        project, [key], page.cue_controller.model_changed)))
                    measure("after_read", i, "undo", stack.undo)
                assert [r.id for r in read_records_only(project)] == keys
                assert not runtime.subscriber_errors
                report["verified"] = True
        finally:
            gc.callbacks.remove(collection)
            save()
    report["closed"] = True
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    main(parser.parse_args())
