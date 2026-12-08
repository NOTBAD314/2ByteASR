"""Command-layer micro benchmark for a 10,000-cue bilingual project.

Measures only the undo-command layer (command construction + redo, undo,
redo) on a synthetic project without any widget: no timeline repaint, no
ASS rebuild, no mpv. End-to-end numbers (``PROJECT_STATE``'s ~554 ms ripple
P95) include the UI and are not comparable one to one.

Usage::

    python -X utf8 -m twobyteasr.acceptance.edit_command_microbench [--cues 10000] [--rounds 15]

Prints one JSON object: per operation P50/P95 milliseconds for ``build``
(construct + first redo), ``undo`` and ``redo``, plus retained undo memory
(tracemalloc bytes kept alive by the command objects).
"""

from __future__ import annotations

import argparse
import gc
import json
import random
import statistics
import time
import tracemalloc


def make_project(count: int = 10000, *, seed: int = 7):
    from ..projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

    rng = random.Random(seed)
    cues = []
    translations = {}
    t = 0
    for index in range(count):
        start = t
        end = start + 1800 + rng.randrange(0, 900)
        cue_id = f"c{index:05d}"
        text = "这是第%d条测试字幕内容" % index
        cues.append(StudioCue(
            cue_id, start, end, text, speaker_id="S1" if index % 3 else "S2",
            original_text=text, evidence_refs=[f"ev{index}"],
            appearance_override={"marks": [{"start": 0, "end": 2, "color": "#ffcc00"}]} if index % 7 == 0 else {},
            transform={"x": 0.5, "y": 0.9} if index % 11 == 0 else {},
        ))
        translations[cue_id] = "This is test subtitle number %d" % index
        t = end + 200 + rng.randrange(0, 600)
    duration = t + 5000
    project = SubtitleProject(
        StudioMedia("synthetic-10k.mp4", duration_ms=duration),
        speakers=[StudioSpeaker("S1", "One"), StudioSpeaker("S2", "Two")],
        cues=cues,
    )
    project.generation_metadata["translations"] = translations
    project.studio_state["bilingual"] = {"mode": "bilingual", "layout": "ink_v1"}
    project.validate()
    # Real projects carry the translation record bank after their first
    # translation edit; the legacy {id: text} view alone takes a one-time
    # whole-bank migration path on every structural edit.
    from ..subtitle_rules import subtitle_translation

    subtitle_translation.migrate(project)
    from ..projects.studio_runtime_state import state_for

    state_for(project)
    return project


def _pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round(q * (len(ordered) - 1)))))
    return round(ordered[k], 3)


def _timed(fn):
    start = time.perf_counter()
    result = fn()
    return (time.perf_counter() - start) * 1000.0, result


def _operations(project, rng):
    """name -> factory(project) returning a fresh command (not yet applied)."""
    from ..timeline import studio_commands as sc
    from ..timeline import studio_edit_commands as se

    cues = project.cues

    def pick(k):
        return [c.id for c in rng.sample(project.cues, k)]

    def replace_one_text():
        target = rng.randrange(len(project.cues))
        replacement = list(project.cues)
        import copy

        row = copy.copy(replacement[target])
        row.text = row.text + "改"
        replacement[target] = row
        return sc.ReplaceCuesCommand(project, replacement, "Replace one")

    def merge_sparse():
        index = rng.randrange(10, len(project.cues) - 10)
        ids = [project.cues[index].id, project.cues[index + 2].id]
        return sc.merge_cues_command(project, ids)

    def delete_sparse():
        return sc.delete_cues_command(project, pick(5))

    def split_one():
        cue = project.cues[rng.randrange(len(project.cues))]
        mid = (cue.start_ms + cue.end_ms) // 2
        return sc.split_cue_command(project, cue.id, mid, cue.text[:3], cue.text[3:])

    def batch_time_100():
        return sc.set_cues_timing_offset_command(project, pick(100), 40)

    def batch_time_all():
        return sc.set_cues_timing_offset_command(project, [c.id for c in project.cues], 40)

    def fields_100():
        return sc.SetCuesFieldsCommand(project, pick(100), {"speaker_id": "S2"}, "speaker")

    def razor():
        seq = se.sequence_of(project)
        at = rng.randrange(1000, seq.timeline_duration_ms - 1000)
        return se.razor_video_command(project, at)

    def ripple():
        seq = se.sequence_of(project)
        at = rng.randrange(seq.timeline_duration_ms // 4, seq.timeline_duration_ms // 2)
        return se.ripple_trim_command(project, "end", at)

    def restore_with_cues():
        # EditSequenceCommand carrying a changed cue list (the
        # timeline_recognition "return to full recording" shape).
        import copy

        replacement = list(project.cues)
        target = rng.randrange(len(replacement))
        row = copy.copy(replacement[target])
        row.end_ms = row.end_ms - 10
        replacement[target] = row
        return se.EditSequenceCommand(project, se.sequence_of(project), replacement, "Edit with cues")

    return {
        "replace_cues_one_text": replace_one_text,
        "merge_sparse_replace": merge_sparse,
        "delete_sparse_splice": delete_sparse,
        "split_cue_splice": split_one,
        "batch_timing_100": batch_time_100,
        "batch_timing_all": batch_time_all,
        "set_fields_100": fields_100,
        "razor_video": razor,
        "ripple_trim_video": ripple,
        "edit_sequence_with_cues": restore_with_cues,
    }


def run(count: int = 10000, rounds: int = 15, seed: int = 11, only=None):
    project = make_project(count)
    rng = random.Random(seed)
    ops = _operations(project, rng)
    if only:
        ops = {k: v for k, v in ops.items() if k in only}
    results = {}
    gc_was = gc.isenabled()
    for name, factory in ops.items():
        build, undo, redo = [], [], []
        error = None
        for _ in range(rounds):
            try:
                gc.disable()
                ms, command = _timed(lambda: (lambda c: (c.redo(), c)[1])(factory()))
                build.append(ms)
                ms, _ = _timed(command.undo)
                undo.append(ms)
                ms, _ = _timed(command.redo)
                redo.append(ms)
                # leave the project as it was for the next round
                command.undo()
            except Exception as exc:  # report, keep benchmarking the rest
                error = f"{type(exc).__name__}: {exc}"
                break
            finally:
                if gc_was:
                    gc.enable()
        # retained memory: one command kept alive after redo
        retained = None
        if error is None:
            gc.collect()
            tracemalloc.start()
            base = tracemalloc.get_traced_memory()[0]
            command = factory()
            command.redo()
            gc.collect()
            retained = tracemalloc.get_traced_memory()[0] - base
            tracemalloc.stop()
            command.undo()
            del command
        results[name] = {
            "build_p50": _pct(build, 0.5), "build_p95": _pct(build, 0.95),
            "undo_p50": _pct(undo, 0.5), "undo_p95": _pct(undo, 0.95),
            "redo_p50": _pct(redo, 0.5), "redo_p95": _pct(redo, 0.95),
            "retained_kb": None if retained is None else round(retained / 1024, 1),
            "rounds": len(build),
            **({"error": error} if error else {}),
        }
    return {"cues": len(project.cues), "rounds": rounds, "results": results}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--cues", type=int, default=10000)
    parser.add_argument("--rounds", type=int, default=15)
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args(argv)
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    print(json.dumps(run(args.cues, args.rounds, only=args.only), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
