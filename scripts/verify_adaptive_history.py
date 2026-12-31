"""Offline audit for the 1,473-cue recording. No API, model or live memory.

One recognition job means one prediction round. Freeze every shadow prediction
before loading the edited snapshots. The autosave is a deduplication test only,
never another round of validation. Emit anonymous counts, no transcript.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from replay_recording_foreground import JOB, SONG, SPEECH, metrics
from twobyteasr.glossary.adaptive_history import _context, accept_history, inspect_files
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.glossary.adaptive_policy import Plan


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024**2), b""):
            h.update(block)
    return h.digest()


def audit(db, args):
    raw = json.loads(args.original.read_bytes())
    assert raw["generation_metadata"]["job_id"] == JOB and len(raw["cues"]) == 1473
    old = {int(c["id"]):c for c in raw["cues"]}
    hidden = {key for key,c in old.items() if c["speaker_id"] == "BACKGROUND_LYRICS"}
    assert len(hidden) == 103
    # Same exclusion as verify_recording_delivery.py. Reserve the entire
    # original partition before checking which later clocks still coincide.
    known = set(SPEECH) | SONG | {431, 482, 484, 1260, 1282, 1297}
    eligible = old.keys() - hidden - known
    reserved = {key for key in eligible if key % 5 == 0}
    development = eligible - reserved
    cfg = db.configure(dict(mode="auto", shadow=True))
    assert db.summary()["total"] == 0
    plan = Plan(db, _context(raw), job=JOB)
    predictions = {}
    for key in sorted(old, key=lambda k:old[k]["start_ms"]):
        c = old[key]
        decision = plan.evaluate(c["text"], c.get("evidence_refs", ()))
        assert not decision or decision["outcome"] == "shadow"
        predictions[key] = {"text":decision["after_text"] if decision else c["text"]}
    assert plan.valid()

    # Only now access later edits. Exact agreement with the later text is
    # descriptive, not CER or evidence of a user's intent.
    snapshots = {p:fingerprint(p) for p in (args.original, args.edited, args.report, args.autosave)}
    edited = json.loads(args.edited.read_bytes())
    new = {int(c["id"]):c for c in edited["cues"] if str(c["id"]).isdigit()}
    same = {i for i in eligible & new.keys() if all(old[i][k] == new[i][k] for k in ("start_ms", "end_ms"))}

    def compare(keys):
        subset = same & keys
        return dict(reserved=len(keys), same_clock=len(subset),
                    before_exact=sum(old[i]["text"] == new[i]["text"] for i in subset),
                    shadow_exact=sum(predictions[i]["text"] == new[i]["text"] for i in subset),
                    shadow_changes=sum(predictions[i]["text"] != old[i]["text"] for i in subset))

    holdout = compare(reserved)
    assert holdout["same_clock"] == 128 and holdout["before_exact"] == 120
    assert not holdout["shadow_changes"]
    del edited
    result = inspect_files(args.original, args.edited, threading.Event())
    stats = result["summary"]
    assert (stats["原稿"], stats["后稿"], stats["历史节点"], stats["同标识文字变化"]) == (1473, 1350, 146, 81)
    assert stats["背景歌词"] == 103

    def selections(preview):
        return sorted((r for r in preview["rows"] if r["eligible"] and int(r["cue"]) in development),
                      key=lambda r:r["order"])

    selected = selections(result)
    assert selected and all(r["order"] > 0 for r in selected)
    assert len({r["media"] for r in selected}) == 1
    # Simulated review in an isolated disposable DB only. These are candidates,
    # not audio-verified labels or user approvals.
    batch = accept_history(db, selected, expected=cfg)
    assert batch["count"] == len(selected)
    copy = inspect_files(args.report, args.autosave, threading.Event())
    duplicates = selections(copy)
    assert [(r["cue"], r["after"]) for r in selected] == [(r["cue"], r["after"]) for r in duplicates]
    duplicate = accept_history(db, duplicates, expected=cfg)
    assert not duplicate["count"] and len(db.imports()) == 1
    learned = db.summary()
    assert learned["observed"] == batch["count"] and not learned["high"]
    assert not learned["trusted"]
    assert all(row["positive"] == 1 for row in db.page()[0])
    assert all(int(r[0]) in development for r in db.db.execute("SELECT cue FROM events"))
    db.undo_import(batch["batch"])
    assert not db.imports() and not db.summary()["observed"] and not db.summary()["total"]
    assert all(fingerprint(p) == value for p,value in snapshots.items())

    return dict(summary=stats, holdout=holdout, development=compare(development),
                prediction_rounds=1, independent_recordings=1, independent_validation_recordings=0,
                known_window_baseline=metrics(old, hidden), known_window_shadow=metrics(predictions, hidden),
                simulated_acceptances=batch["count"], autosave_extra_votes=duplicate["count"],
                high_confidence_rules=learned["high"], after_undo=db.summary()["total"],
                inputs_unchanged=True, overall_cer=None,
                note="同源同任务。留出只统计原时钟一致的文字，已知窗口单列。未验证跨录播准确率。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "edited", "autosave", "report", "out"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if "tmp" not in out.parts:
        raise ValueError("请选择 tmp 下的独立测试目录。")
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as scratch:
        with Store(Path(scratch)/"isolated.sqlite3") as db:
            result = audit(db, args)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
