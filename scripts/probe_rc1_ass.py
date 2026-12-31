"""Profile cut-preview ASS on an isolated copy, without logging subtitle text."""
from __future__ import annotations

import argparse
import cProfile
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from PySide6.QtWidgets import QApplication

from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project
from twobyteasr.rendering import ass_preview_wire as wire
from twobyteasr.rendering.ass_compile_actor import AssCompileActor
from twobyteasr.rendering.ass_compiler import compile_ass_revision
from twobyteasr.timeline.studio_commands import (
    SetCueFieldsCommand, delete_cues_command, split_cue_command,
)


def revisions(project):
    doc = prepare(load_project(project, defer_caption_index=True))
    bind_studio_reader(doc)
    store = doc._prepared_open[4]
    doc._studio_state_runtime.subscribe(store.consume)

    def cut():
        rev = store.render
        return replace(rev, cues=rev.timeline_cues, preview_key="cut-preview:" + rev.preview_key)

    rank = len(root_of(doc).tree) // 2
    delete_cues_command(doc, [root_of(doc).tree.at_rank(rank).id]).redo()
    yield "delete", cut()
    row = root_of(doc).tree.at_rank(rank)
    SetCueFieldsCommand(doc, row.id, {"text": row.text + " 新字"}, "Edit").redo()
    yield "edit", cut()
    row = root_of(doc).tree.at_rank(rank)
    midpoint = len(row.text) // 2
    cmd = split_cue_command(doc, row.id, (row.start_ms+row.end_ms)//2,
                            row.text[:midpoint], row.text[midpoint:])
    cmd.redo()
    yield "split", cut()
    cmd.undo()
    yield "undo", cut()


def profile(revision):
    profiler = cProfile.Profile()
    profiler.runcall(compile_ass_revision, revision)
    selected = {"_ass_time", "ass_frame_ms", "escape_ass_text", "ass_font_style",
                "resolve_caption_style", "compile_effect_text", "compile_effect_override",
                "compile_position_motion_segments", "display_cues", "materialize_captions",
                "project_layout_schedule", "_ass_lines", "compile_ass_revision", "_dialogue_line",
                "_style_line", "apply_layout_events", "thaw_json", "build_visual_cue_snapshot"}
    for stat in sorted(profiler.getstats(), key=lambda item: -item.totaltime):
        name = getattr(stat.code, "co_name", stat.code)
        if name in selected or name in ("<built-in method builtins.sorted>", "<method 'join' of 'str' objects>"):
            print(json.dumps(dict(profile=name, calls=stat.callcount, inclusive_ms=stat.totaltime*1000,
                                  self_ms=stat.inlinetime*1000)))


def main(project, profile_only):
    app = QApplication.instance() or QApplication([])
    ready, failed = [], []
    actor = None if profile_only else AssCompileActor(ready.append, lambda *args: failed.append(args))
    try:
        for generation, (name, rev) in enumerate(revisions(project), 1):
            detached = wire.snapshot(wire.inputs(rev))
            start = perf_counter()
            expected = compile_ass_revision(detached)
            elapsed = (perf_counter() - start)*1000
            print(json.dumps(dict(action=name, cues=len(rev.cues), full_ms=elapsed,
                                  sha256=hashlib.sha256(expected.encode()).hexdigest())))
            if profile_only:
                if name == "edit":
                    profile(detached)
                    return
                continue
            actor.submit(generation, rev)
            assert actor.wait_idle(8) and not failed, failed
            print(json.dumps(actor.telemetry()[-1]))
            assert ready[-1].generation == generation and ready[-1].content == expected
    finally:
        if actor:
            actor.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--profile-only", action="store_true")
    main(**vars(parser.parse_args()))
