"""Replay frozen candidate ranges, never mark a live project or ask a provider."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main(args):
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.projects.project_snapshot import pin_edit
    from twobyteasr.projects.document_read import read_records_only, read_value
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.studio.studio_autocut import rough_cut_apply_command, check_rough_cut
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms, sequence_of
    from twobyteasr.projects.studio_runtime_state import state_for
    app = QApplication.instance() or QApplication([])
    out = args.output.resolve()
    assert "tmp" in out.parts
    out.mkdir(parents=True)
    with args.manifest.open(encoding="utf-8-sig", newline="") as stream:
        ranges = [(int(r[1]), int(r[2])) for r in csv.reader(stream) if r[0] == "paraPro60"]
    assert len(ranges)==65 and sum(b-a for a,b in ranges)==188194
    path = out/"source.2byteproj"
    shutil.copyfile(args.project, path)
    assert hashlib.sha256(path.read_bytes()).hexdigest()=="fd1e336765ac1bc183817340cf19c562ec961afca993a1b3c7d35c51303e8a8b"
    project = prepare(load_project(path, defer_caption_index=True))
    bind_studio_reader(project)
    data = dict(cuts=len(ranges), duration_removed=sum(b-a for a,b in ranges))
    def update():
        (out/"batch.json").write_text(json.dumps(data,indent=1))
        print(list(data)[-1], str(list(data.values())[-1])[:120],flush=True)
    try:
        check_rough_cut(project, ranges)
    except ValueError as e:
        assert "锁定" in str(e)
        data["blocked_by_locks"] = True
    else:
        raise AssertionError("source is expected to be locked")
    for track in [*project.video_tracks, *project.audio_tracks]:
        track.locked = False
    sequence_of(project).video_track_locked = False

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                              separators=(",",":")).encode()).hexdigest()

    def facts(doc):
        def geometry(lanes):
            return [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms)
                    for track in lanes for c in track.clips]
        video = geometry(doc.video_tracks)
        audio = geometry(doc.audio_tracks)
        assert video == audio, (len(video), len(audio))
        rows = [(c.id, c.start_ms, c.end_ms, c.text) for c in read_records_only(doc)]
        instances = read_value(doc,"studio_state","caption_timeline",{}).get("instances",{})
        words = [(cid, instances.get(cid,{}).get("words",[])) for cid,*_ in rows]
        return dict(duration=timeline_duration_ms(doc), rows=len(rows), clips=len(video),
                    av=digest(video), captions=digest(rows), words=digest(words))

    data["before"] = facts(project)
    update()
    begin = time.perf_counter()
    from twobyteasr.studio.studio_cut_flow import _pin_captions
    pinned_root = _pin_captions(project) if not args.compatibility else None
    data["pinned"] = pinned_root is not None
    frozen = pin_edit(project)
    pinned = time.perf_counter()
    draft = frozen()
    materialized = time.perf_counter()
    cmd = rough_cut_apply_command(draft, ranges, detached_check=lambda:None, pinned_captions=pinned_root)
    built = time.perf_counter()
    cmd.project = project
    rt = state_for(project)
    old = rt.revision
    stack = QUndoStack()
    stack.push(cmd)
    end = time.perf_counter()
    data.update(pin_ms=1000*(pinned-begin), materialize_ms=1000*(materialized-pinned),
                build_ms=1000*(built-materialized), commit_ms=1000*(end-built),
                total_ms=1000*(end-begin), revision_delta=rt.revision-old, history=stack.count())
    data["managed_after"] = not vars(project)["_formal_owner"].legacy
    data["after"] = facts(project)
    update()
    assert data["revision_delta"] == stack.count() == 1
    assert data["after"]["duration"]==data["before"]["duration"]-188194
    assert data["after"]["clips"]==67 and data["after"]["rows"]==1258
    stack.undo()
    assert facts(project)==data["before"]
    stack.redo()
    assert facts(project)==data["after"]
    data["undo_redo"]=True
    update()
    saved=save_project(project,out/"result.2byteproj")
    assert facts(load_project(saved))==data["after"]
    data["reopened"]=True
    update()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for field in ("project","manifest","output"):
        parser.add_argument(field,type=Path)
    parser.add_argument("--compatibility", action="store_true")
    main(parser.parse_args())
