"""Replay one JSON project in two archived Python trees and two Rust workers.

python -X utf8 scripts/verify_document_parity.py NEW_OUTPUT \
    --tree CLAUDE --tree STAGE3 --timeline-dll STAGE3_DLL \
    --worker STAGE4_EXE --worker STAGE5_EXE

The order of repeated options matters. No window, decoder or formal project is
needed. Keep the archives at the indicated commits. The report hashes binaries
and the loaded command files. Stage 4 has no playback clock, so its 48 kHz
boundaries are derived from persisted source intervals.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
from itertools import combinations
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback


SCRIPT = Path(__file__).resolve()
MEDIA = "parity.mp4"
TEXT = "重寫🐇"
KEYS = [[0, 1.0, "linear"], [12000, 1.5, "linear"]]
BOUNDS = ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms")
CAPTIONS = {"c0": [150, 900, "開場"], "c1": [4200, 5000, "去頭"],
            "c2": [5300, 6450, "保留"], "c3": [10850, 11800, "去尾"]}


def fixture():
    bounds = dict(zip(BOUNDS, (0, 12000, 0, 12000)))
    video = dict(id="v", asset_id="src", **bounds, transform={"scale_x": 1.0},
                 effects={"video_keyframes": {"scale_x": KEYS}, "blendMode": "multiply"})
    audio = dict(id="a", asset_id="src", linked_video_clip_id="v", link_group_id="g", **bounds)
    cues = [dict(id=k, start_ms=a, end_ms=b, text=t, speaker_id="S1")
            for k, (a, b, t) in CAPTIONS.items()]
    return dict(schema_version=1, project_id="four-way",
                studio_state=dict(caption_timeline=dict(version=1, source_archive=cues, instances={})),
                render_settings={"_cue_domain": "timeline"},
                media=dict(path=MEDIA, duration_ms=12000, width=1920, height=1080),
                media_pool=[dict(asset_id="src", canonical_source=MEDIA, duration_ms=12000,
                                 audio_metadata=dict(sample_rate=48000), video_metadata=dict(fps=25))],
                edit_sequence=dict(version=1, video_track_locked=False, source_path=MEDIA,
                                   source_duration_ms=12000, segments=[dict(id="v", source_path=MEDIA, **bounds)]),
                video_tracks=[dict(id="V1", name="V1", clips=[video])],
                audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1", clips=[audio])],
                av_track_groups=[dict(id="g", video_track_id="V1", audio_track_id="A1", linked=True)],
                speakers=[dict(id="S1", name="講者")], cues=cues)


# Each state number refers to an independent, hand-calculated checkpoint.
# After cancelling the visibility change the split creates a new history branch.
STEPS = [
    ("open", 0), ("lock", 1), ("blocked_split", 1), ("blocked_gain", 1), ("blocked_q", 1),
    ("undo", 0), ("redo", 1), ("unlock", 0), ("hide", 2), ("undo", 0),
    ("split", 3), ("undo", 0), ("redo", 3), ("q", 4), ("undo", 3),
    ("redo", 4), ("w", 5), ("undo", 4), ("redo", 5), ("gain", 6),
    ("text", 7), ("timing", 8),
    *(("undo", i) for i in range(7, 2, -1)),
    *(("redo", i) for i in range(4, 9)),
    ("undo", 7), ("retime", 9), ("save", 9), ("reopen", 9), ("render", 9),
]


def expected(n):
    # Q removes [4103,5105), then W removes [9251,10998). The retained
    # right interval ends at source 10253 ms and begins at 5105 ms.
    parts = [[0, 12000, 0, 12000]] if n < 3 else [
        [0, 4103, 0, 4103],
        [4103, 12000, 4103, 12000] if n == 3 else
        [4103, 10998, 5105, 12000] if n == 4 else [4103, 9251, 5105, 10253]]
    cues = {k: [*v, "S1"] for k, v in CAPTIONS.items()}
    if n >= 4:
        del cues["c1"]
        cues["c2"][:2] = [4298, 5448]
        cues["c3"][:2] = [9848, 10798]
    if n >= 5:
        del cues["c3"]
    if n >= 7:
        cues["c2"][2] = TEXT
    if n >= 8:
        cues["c0"][:2] = [201, 801] if n == 8 else [231, 861]
    return dict(cues=cues, video=parts, audio=parts, sequence=parts,
                tracks={"V1": [False, n != 2], "A1": [n == 1, True]},
                links=list(range(len(parts))), gains=[0] if n < 3 else [0, -7.5 if n >= 6 else 0],
                samples=[[48*a, 48*b] for _, _, a, b in parts],
                effects=[["multiply", KEYS] for _ in parts])


def read(path):
    return json.loads(path.read_bytes())


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(key, expected_value, actual):
    if actual != expected_value:
        raise AssertionError(dict(field=key, expected=expected_value, actual=actual))


def project_view(p, sample):
    """Map random child IDs to timeline slots only after validating references."""
    (picture,), (sound,) = p["video_tracks"], p["audio_tracks"]
    (group,) = p["av_track_groups"]
    check("group", ["V1", "A1", True, "V1"], [group["video_track_id"], group["audio_track_id"],
          group["linked"], sound["linked_video_track_id"]])
    lanes = (picture, sound)
    videos, audios = [sorted(t["clips"], key=lambda c: c["timeline_in_ms"]) for t in lanes]
    segments = p["edit_sequence"]["segments"]
    ids = {}
    for kind, clips in (("video", videos), ("audio", audios), ("cue", p["cues"])):
        names = [c["id"] for c in clips]
        check(kind + ".identity", True, all(names) and len(set(names)) == len(names))
        ids[kind] = names
    check("retained IDs", ["v", "a"], [ids["video"][0], ids["audio"][0]])
    check("sequence references", ids["video"], [seg["id"] for seg in segments])
    for clip in videos + audios:
        check("source", ["src", 1, True], [clip["asset_id"], clip.get("playback_rate", 1),
                                           clip.get("enabled", True)])
    for a in audios:
        check("audio group", group["id"], a["link_group_id"])
    def intervals(rows):
        return [[r[k] for k in BOUNDS] for r in rows]
    return ids, dict(
        video=intervals(videos), audio=intervals(audios), sequence=intervals(segments),
        tracks={t["id"]: [t.get("locked", False), t.get("enabled", True)] for t in lanes},
        cues={c["id"]: [c["start_ms"], c["end_ms"], c["text"], c["speaker_id"]] for c in p["cues"]},
        links=[ids["video"].index(c["linked_video_clip_id"]) for c in audios],
        gains=[c.get("gain_db", 0) for c in audios],
        samples=[[sample(a), sample(b)] for _, _, a, b in intervals(audios)],
        effects=[[v["effects"]["blendMode"], v["effects"]["video_keyframes"]["scale_x"]] for v in videos])


def python_run(root, tree, report):
    sys.path.insert(0, str(tree))
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.project_snapshot import export_snapshot
    from twobyteasr.projects.studio_project import load_project, save_project, detached_snapshot_payload
    from twobyteasr.timeline import studio_clip_edit as edit
    from twobyteasr.timeline.clip_gain import clip_gains_command
    from twobyteasr.timeline.media_time import MediaTimeMapping
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_commands import TrackStateCommand
    from twobyteasr.timeline.video_keyframes import sampled_transform

    command_file = Path(edit.__file__).resolve()
    check("import tree", tree, command_file.parents[2])
    report["command_file"] = str(command_file)
    report["command_sha256"] = digest(command_file)
    app = QApplication.instance() or QApplication([])
    stack = QUndoStack()
    project = load_project(root.parent / "initial.2byteproj", apply_annotations=False)
    target = root / "saved.2byteproj"
    clock = MediaTimeMapping(sample_rate=48000)

    def command(op):
        if op in ("lock", "unlock", "hide"):
            def mutate(p):
                if op == "hide":
                    p.video_tracks[0].enabled = False
                else:
                    p.audio_tracks[0].locked = op == "lock"
            return TrackStateCommand(project, op, mutate)
        if op == "blocked_q":
            return edit.playhead_edit_command(project, "ripple_start", 5105, target_track_id="V1")
        if op in ("split", "blocked_split", "q", "w"):
            action, at = {"q": ("ripple_start", 5105), "w": ("ripple_end", 9251)}.get(op, ("split", 4103))
            return edit.playhead_edit_command(project, action, at, target_track_id="V1")
        if op in ("gain", "blocked_gain"):
            clip = max(project.audio_tracks[0].clips, key=lambda c: c.timeline_in_ms)
            return clip_gains_command(project, {("A1", clip.id): -7.5})
        if op == "text":
            return SetCueFieldsCommand(project, "c2", {"text": TEXT}, op)
        if op in ("timing", "retime"):
            a, b = (201, 801) if op == "timing" else (231, 861)
            return SetCueFieldsCommand(project, "c0", dict(start_ms=a, end_ms=b), op)
        raise ValueError(op)

    for op, n in STEPS:
        row = dict(op=op, state=n)
        report["steps"].append(row)
        if op in ("undo", "redo"):
            check("can " + op, True, stack.canUndo() if op == "undo" else stack.canRedo())
            getattr(stack, op)()
        elif op == "save":
            save_project(project, target)
        elif op == "reopen":
            project = load_project(target, apply_annotations=False)
        elif op.startswith("blocked"):
            try:
                command(op)
            except ValueError as exc:
                row["refusal"] = str(exc)
                check("lock reason", True, "锁" in str(exc) or "鎖" in str(exc))
            else:
                raise AssertionError("locked command unexpectedly passed preflight")
        elif op not in ("open", "render"):
            change = command(op)
            stack.push(change)
            if op in ("split", "q", "w"):
                row["native_geometry"] = getattr(change, "_rust_edit", None) is not None
        if op == "render":
            payload = detached_snapshot_payload(export_snapshot(project))
            write(root / "render.json", payload)
        else:
            payload = {k: [asdict(r) for r in getattr(project, k)]
                       for k in ("video_tracks", "audio_tracks", "av_track_groups", "cues")}
            payload["edit_sequence"] = dict(segments=[asdict(s) for s in sequence_of(project).segments])
        row["ids"], row["view"] = project_view(payload, clock.source_to_sample_index)
        if op == "reopen":
            row["clock"] = []
            for at, source in ((4102, 4102), (4103, 5105), (9250, 10252), (9251, None)):
                active = [clip for clip in project.video_tracks[0].clips
                          if clip.timeline_in_ms <= at < clip.timeline_out_ms]
                if source is None:
                    check("half-open end", [], active)
                else:
                    (clip,) = active
                    ms = clock.project_to_source_ms(at, timeline_in_ms=clip.timeline_in_ms,
                                                    source_in_ms=clip.source_in_ms,
                                                    playback_rate=clip.playback_rate)
                    value = sampled_transform(asdict(clip.transform), clip.effects, ms)["scale_x"]
                    row["clock"].append(dict(at=at, source_ms=ms, sample_48k=clock.source_to_sample_index(ms),
                                             scale_x=value))
                    check("source ms", source, ms)
                    check("48 kHz sample", source * 48, clock.source_to_sample_index(ms))
                    check("scale_x", round(1 + source / 24000, 9), round(value, 9))
    stack.clear()
    del app


def native_run(root, exe, report, playback):
    sys.path.insert(0, str(SCRIPT.parents[1]))
    from twobyteasr.studio.document_client import DocumentClient

    commands = {
        "lock": dict(op="lock", id="audio:A1", locked=True),
        "unlock": dict(op="lock", id="audio:A1", locked=False),
        "hide": dict(op="visibility", id="video:V1", enabled=False),
        "split": dict(op="split", id="video:v", new_id="right", at=4103),
        "q": dict(op="q", id="video:right", at=5105),
        "blocked_q": dict(op="q", id="video:v", at=5105),
        "w": dict(op="w", id="video:right", at=9251),
        "blocked_gain": dict(op="gain", id="audio:a", gain=-7.5),
        "gain": dict(op="gain", id="audio:right-a", gain=-7.5),
        "text": dict(op="text", id="cue:c2", text=TEXT),
        "timing": dict(op="timing", id="cue:c0", start=201, end=801),
        "retime": dict(op="timing", id="cue:c0", start=231, end=861),
    }
    commands["blocked_split"] = commands["split"]
    target = root / "native.2byteproj"
    report["worker_sha256"] = digest(exe)
    c = DocumentClient(root.parent / "initial.2byteproj", exe)
    try:
        for index, (op, n) in enumerate(STEPS):
            row = dict(op=op, state=n)
            report["steps"].append(row)
            revision = c.revision
            if op == "open":
                c.save(target)
            elif op == "save":
                c.save()
            elif op == "reopen":
                c.close()
                c = DocumentClient(target, exe)
                check("reopen revision", revision, c.revision)
            elif op in ("undo", "redo"):
                c.request(op)
            elif op != "render":
                row["command"] = commands[op]
                try:
                    c.request("edit", command=commands[op])
                except RuntimeError as exc:
                    if not op.startswith("blocked") or "lock" not in str(exc).lower():
                        raise
                    row["refusal"] = str(exc)
                else:
                    check("accepted", False, op.startswith("blocked"))
            path = root / ("render.json" if op == "render" else f"{index:02d}-{op}.2byteproj")
            c.request("render" if op == "render" else "legacy", path=path)
            payload = read(path)
            if op == "render":
                check("render marker", True, payload.get("_render_snapshot_only"))
            row["ids"], row["view"] = project_view(payload, lambda ms: ms * 48)
            row["revision"] = c.revision
            changed = op not in ("open", "save", "reopen", "render") and not op.startswith("blocked")
            check("transaction count", revision + int(changed), c.revision)
            for kind in ("audio", "video", "cue"):
                rows = c.request("range", kind=kind, start=0, end=12001)
                check(kind + " visible IDs", sorted(row["ids"][kind]), sorted(r["id"] for r in rows))
                for r in rows:
                    if kind == "cue":
                        check("cue window", row["view"]["cues"][r["id"]],
                              [r["start"], r["end"], r["text"], r["track"]])
                    else:
                        slot = row["ids"][kind].index(r["id"])
                        check(kind + " window", row["view"][kind][slot][:3],
                              [r["start"], r["end"], r["source"]])
                        if kind == "audio":
                            check("gain window", row["view"]["gains"][slot], r["gain"])
                            check("linked video", row["ids"]["video"][slot], r["link"])
            if playback and op == "reopen":
                row["clock"] = []
                for at, source in ((4102, 4102), (4103, 5105), (9250, 10252), (9251, None)):
                    plan = c.request("playback", at=at)
                    row["clock"].append(plan)
                    if source is None:
                        check("half-open end", [], plan["audio"] + plan["video"])
                    else:
                        (audio,), (video,) = plan["audio"], plan["video"]
                        check("48 kHz sample", source * 48, audio["sample_48k"])
                        check("source clock", source * 1000, video["source_us"])
                        check("scale_x", round(1 + source / 24000, 9), round(video["transform"]["scale_x"], 9))
        c.request("undo")
        c.request("legacy", path=root / "undo-after-open.2byteproj")
        c.request("redo")
        c.request("legacy", path=root / "redo-after-open.2byteproj")
        for op, n in (("undo", 7), ("redo", 9)):
            p = read(root / f"{op}-after-open.2byteproj")
            ids, view = project_view(p, lambda ms: ms * 48)
            check(op + " reopened", expected(n), view)
            check(op + " IDs", next(r["ids"] for r in report["steps"] if r["state"] == n), ids)
        report["reopened_history"] = True
    finally:
        c.close()


def run_child(root, name, engine):
    report = dict(name=name, engine=str(engine), steps=[])
    try:
        if name in ("claude", "stage3"):
            python_run(root, engine, report)
        else:
            native_run(root, engine, report, name == "stage5")
    except Exception:
        report["error"] = traceback.format_exc()
    write(root / "trace.json", report)


def compare(report):
    seen = {}
    for i, (op, n) in enumerate(STEPS):
        if i >= len(report["steps"]) or "view" not in report["steps"][i]:
            yield dict(index=i, op=op, field="execution", actual=report.get("error", "missing step"))
            return
        row = report["steps"][i]
        if report["name"] == "stage3" and op in ("split", "q", "w") and not row.get("native_geometry"):
            yield dict(index=i, op=op, field="native_geometry", expected=True, actual=False)
        for field, want in expected(n).items():
            got = row["view"].get(field)
            if got != want:
                yield dict(index=i, op=op, field=field, expected=want, actual=got)
        # Q can replace the right fragment in Python while preserving its ID in Rust.
        # Within one engine undo, redo and persistence must restore the exact same IDs.
        ids = seen.setdefault(n, row["ids"])
        if ids != row["ids"]:
            yield dict(index=i, op=op, field="stable_ids", expected=ids, actual=row["ids"])
    if "error" in report:
        yield dict(field="execution", actual=report["error"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--tree", type=Path, action="append")
    parser.add_argument("--worker", type=Path, action="append")
    parser.add_argument("--timeline-dll", type=Path, default=os.getenv("TWOBYTE_TIMELINE_DLL"))
    parser.add_argument("--child", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.output.resolve()
    if args.child:
        return run_child(root, args.child[0], Path(args.child[1]))
    if len(args.tree or []) != 2 or len(args.worker or []) != 2 or not args.timeline_dll:
        parser.error("provide two --tree, two --worker and --timeline-dll")
    dll = args.timeline_dll.resolve(strict=True)
    paths = [p.resolve(strict=True) for p in args.tree + args.worker]
    if len(set(paths)) != 4:
        parser.error("use distinct archives and executables")
    root.mkdir(parents=True, exist_ok=False)
    fixture_path = root / "initial.2byteproj"
    write(fixture_path, fixture())
    write(root / "expected.json", [dict(op=op, state=n, view=expected(n)) for op, n in STEPS])
    summary = dict(initial_sha256=digest(fixture_path), timeline_dll_sha256=digest(dll), runs={})
    views = {}
    for name, path in zip(("claude", "stage3", "stage4", "stage5"), paths):
        work = root / name
        work.mkdir()
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        env["2BYTEASR_USER_DATA_ROOT"] = str(work / "settings")
        env.pop("TWOBYTE_TIMELINE_DLL", None)
        env.pop("TWOBYTE_TIMELINE_SHADOW", None)
        if name == "stage3":
            env.update(TWOBYTE_TIMELINE_DLL=str(dll), TWOBYTE_TIMELINE_EDITS="1")
        try:
            with (work / "process.log").open("wb") as log:
                subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT), str(work),
                                "--child", name, str(path)], cwd=work, env=env, timeout=90, check=True,
                               stdout=log, stderr=subprocess.STDOUT)
            report = read(work / "trace.json")
        except (OSError, subprocess.SubprocessError, ValueError):
            report = dict(name=name, steps=[], error=traceback.format_exc())
        errors = list(compare(report))
        views[name] = [r.get("view") for r in report["steps"]]
        check("immutable initial", summary["initial_sha256"], digest(fixture_path))
        summary["runs"][name] = dict(steps=len(report["steps"]), passed=not errors, differences=errors)
        write(root / "summary.json", summary)
        print(name, len(report["steps"]), errors[:1] or "PASS", flush=True)
    summary["pairs"] = {}
    for a, b in combinations(views, 2):
        different = []
        for i, (op, n) in enumerate(STEPS):
            left, right = (views[k][i] if i < len(views[k]) else None for k in (a, b))
            if left is None or right is None:
                different.append(dict(index=i, op=op, missing=True))
            elif left != right:
                different.append(dict(index=i, op=op, fields=[f for f in expected(n) if left[f] != right[f]]))
        summary["pairs"][a + "-" + b] = different
    write(root / "summary.json", summary)
    return int(any(not r["passed"] for r in summary["runs"].values()) or any(summary["pairs"].values()))


if __name__ == "__main__":
    sys.exit(main())
