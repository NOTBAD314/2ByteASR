"""Offline comparison on an isolated project copy. Never print caption text or edit disk."""
from __future__ import annotations

import argparse
import hashlib
import json
import marshal
import time
from collections import Counter
from dataclasses import replace
from multiprocessing.reduction import ForkingPickler
from pathlib import Path

from PySide6.QtWidgets import QApplication

from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, FrozenMap
from twobyteasr.rendering.ass_compile_actor import AssCompileActor
from twobyteasr.rendering.ass_compiler import compile_ass_revision
from twobyteasr.timeline.caption_revision_wire import qc_transport
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, delete_cues_command


def measure(fn):
    start = time.perf_counter_ns()
    cpu = time.thread_time_ns()
    value = fn()
    return value, dict(wall_ms=(time.perf_counter_ns() - start) / 1e6,
                       cpu_ms=(time.thread_time_ns() - cpu) / 1e6)


def baseline(revision):
    state = revision.studio_state
    if isinstance(state, FrozenMap):
        state = FrozenMap(tuple((k, v) for k, v in state.items
                                if k not in ("caption_timeline", EDIT_JOURNAL_KEY)))
    wire = replace(revision, studio_state=state, timeline_cues=None)
    with qc_transport():
        return ForkingPickler.dumps((12, wire))


def describe(base):
    state = marshal.loads(base.base_state)
    metadata = marshal.loads(base.base_metadata)
    cues = marshal.loads(base.wire_cues)
    evidence = list(base.evidence.data.values())
    def inspect(values):
        keys = set()
        binary = 0
        stack = list(values)
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                keys.update(value)
                stack.extend(value.values())
            elif isinstance(value, (list, tuple)):
                stack.extend(value)
            elif isinstance(value, bytes):
                binary += len(value)
        tokens = ("raw", "reply", "response", "model", "prompt", "thumbnail",
                  "waveform", "base64", "binary", "reasoning", "completion")
        return dict(binary_bytes=binary, matching_fields=sorted(
            key for key in keys if isinstance(key, str) and key.isascii() and key.isidentifier()
            and len(key) < 64 and any(t in key.lower() for t in tokens)))

    def sizes(values):
        return {k: len(marshal.dumps(v, 2)) for k, v in values.items()}
    def names(rows):
        return dict(Counter(k for r in rows if type(r) is dict for k in r))
    return dict(
        cue_bytes=len(base.wire_cues), state_bytes=len(base.base_state),
        metadata_bytes=len(base.base_metadata), evidence_bytes=sum(map(len, evidence)),
        evidence_fields=names(map(marshal.loads, evidence)), attachment_fields=list(base.attachments),
        state=sizes(state), metadata=sizes(metadata),
        nested=inspect([metadata, state, cues, *map(marshal.loads, evidence)]),
        timeline=sizes(state.get('caption_timeline', {})),
        transforms=names(c['transform'] for c in cues),
        styles=sorted(Counter(c['style_id'] for c in cues).values(), reverse=True)[:4],
        unique_appearances=len({marshal.dumps(c['appearance_override'], 2) for c in cues}),
    )


def main(project, before_only, expected, check_restart):
    app = QApplication.instance() or QApplication([])
    doc = prepare(load_project(project, defer_caption_index=True))
    bind_studio_reader(doc)
    store = doc._prepared_open[4]
    doc._studio_state_runtime.subscribe(store.consume)
    base = root_of(doc)
    assert base is not None
    print(json.dumps(describe(base), ensure_ascii=False))
    delete_cues_command(doc, [base.tree.at_rank(len(base.tree) // 2).id]).redo()
    revision = replace(store.render, cues=store.render.timeline_cues)
    raw, encode = measure(lambda: baseline(revision))
    print(json.dumps(dict(mode="legacy", cues=len(revision.cues), sent_bytes=len(raw), encode=encode,
                          state_types={k: type(v).__name__ for k, v in revision.studio_state.items},
                          metadata_types={k: type(v).__name__ for k,v in revision.generation_metadata.items},
                          style_count=len(revision.styles), recipe_bytes=len(ForkingPickler.dumps(revision.style_recipes)))))
    if before_only:
        return
    ready, failed = [], []
    actor = AssCompileActor(ready.append, lambda *error: failed.append(error))
    try:
        for generation in (1, 2):
            if generation == 2:
                row = root_of(doc).tree.at_rank(len(base.tree) // 2)
                command = SetCueFieldsCommand(doc, row.id, {"text": row.text + " 新字"}, "Edit")
                command.redo()
                revision = replace(store.render, cues=store.render.timeline_cues)
                raw, encode = measure(lambda: baseline(revision))
            if expected:
                digest = expected[generation - 1]
                print(json.dumps(dict(mode="legacy", generation=generation, sent_bytes=len(raw),
                                      encode=encode, expected_sha256=digest)))
            else:
                (_, restored), decode = measure(lambda: ForkingPickler.loads(raw))
                ass, compile_time = measure(lambda: compile_ass_revision(restored))
                digest = hashlib.sha256(ass.encode()).hexdigest()
                print(json.dumps(dict(mode="legacy", generation=generation, sent_bytes=len(raw), encode=encode,
                                      decode=decode, compile=compile_time,
                                      sha256=digest, output_bytes=len(ass.encode()))))
            actor.submit(generation, replace(revision, preview_key="cut-preview:"))
            assert actor.wait_idle(10) and not failed, failed
            print(json.dumps(actor.telemetry()[-1]))
            assert ready[-1].generation == generation
            assert hashlib.sha256(ready[-1].content.encode()).hexdigest() == digest
        assert "新字" in ready[-1].content
        print("Both previews match legacy ASS SHA-256.")
        if check_restart:
            process = actor._process
            process.terminate()
            process.join(2)
            assert not process.is_alive()
            actor.submit(3, store.render)
            assert actor.wait_idle(4) and not failed, failed
            assert actor.restart_count == 1 and actor.telemetry()[-1]["mode"] == "snapshot"
            assert ready[-1].generation == 3 and ready[-1].content == compile_ass_revision(store.render)
            print("Recovered after terminating the isolated compiler process.")
    finally:
        actor.close()
    assert not actor._thread.is_alive() and actor.process_id == 0
    print("Actor exited.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--before-only", action="store_true")
    parser.add_argument("--expected", nargs=2, help="reuse two SHA-256 results from a previous legacy replay")
    parser.add_argument("--check-restart", action="store_true", help="terminate only this probe's worker")
    main(**vars(parser.parse_args()))
