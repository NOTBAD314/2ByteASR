"""Offline adaptive-memory challenge. The recordings and synthetic scores never mix.

Run in the source tree with --out <tmp-directory>. Optionally supply the original
and edited project copies for a within-recording holdout (--original, --edited).
Only numerical summaries are emitted. No network, inference or real database.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace as NS
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CASES = [
    # Display language, recognition language, learned spelling, target, unseen context.
    ("zh-Hans", "zh", "十亿之境", "拾忆之境", "这个{}怎么进去"),
    ("zh-Hant", "zh", "十億之境", "拾憶之境", "這個{}怎麼進去"),
    ("ja", "ja", "青井森", "蒼井森", "{}へ行こう"),
    ("en", "en", "Sky Fall", "Sky Hall", "Open {} again"),
    ("mixed", "zh", "零号 Boss", "零号 BOSS", "我们去找{}吧"),
]
CREATIVE = [("我我我觉得", "我觉得"), ("哈哈哈哈哈", "哈哈"), ("这个东西好厉害", "神中神"), ("卧槽", "我靠")]
PROFILE = dict(game="游戏甲", streamer="主播甲")


def evaluate(db, folder, case):
    from twobyteasr.glossary.adaptive_delivery import Delivery
    from twobyteasr.glossary.adaptive_policy import audio_key, for_task
    from twobyteasr.projects.studio_project import (
        StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
    )

    label, language, old, new, frame = case
    before, after = frame.format(old), frame.format(new)

    def context(job):
        return NS(job_id=job, task_language=language, media_identity={"sha256": f"audio-{job}"})

    def edit(job, explicit=False):
        return dict(PROFILE, language=language, project=job, cue="a", node="edit",
                    media=audio_key(context(job).media_identity),
                    action="confirm" if explicit else "text", origin="explicit" if explicit else "user_edit",
                    kind="name", before=old, after=new)

    def deliver(job):
        ctx = context(job)
        segment = NS(segment_id=1, primary_source="qwen", text=before, firered_text=after)
        writer = Delivery(ctx, [segment])
        cue = StudioCue("cue", 100, 1800, before, speaker_id="host", original_text=before,
                        evidence_refs=["segment:1"])
        doc = SubtitleProject(StudioMedia("example.wav", duration_ms=2000), speakers=[StudioSpeaker("host")],
                              cues=[cue], asr_evidence={"segment:1": dict(text=before, start_ms=100, end_ms=1800)})
        writer.prepare(doc)
        stored = load_project(save_project(doc, folder / f"{job}.2byteproj"))
        writer.finish(True)
        assert not writer.failed
        saved, = stored.cues
        assert saved.original_text == before and (saved.start_ms, saved.end_ms) == (100, 1800)
        assert stored.asr_evidence["segment:1"]["text"] == before and saved.evidence_refs == ["segment:1"]
        hits = db.applications(project=stored.project_id)
        return hits, saved.text, writer.policy

    # A and B are independent edits with explicit confirmation of the selected
    # phrase. Repeated saves, additional votes and copied source remain two.
    for job in ("A", "B"):
        row = edit(job, True)
        db.record([edit(job), row, row, dict(row, project=job+"-copy")])
    hits, untouched, plan = deliver("C")
    assert untouched == before
    suggestion = bool(hits and hits[0]["outcome"] == "suggested" and hits[0]["after_text"] == after)
    assert suggestion and all(r["positive"] == 2 for r in plan.by_source[old])
    # C confirms the right spelling. The fourth distinct recording tests L3.
    db.record([dict(edit("C", True), project=hits[0]["project"], cue=hits[0]["cue"])])
    hits, actual, plan = deliver("E")
    assert hits and hits[0]["outcome"] == "applied" and hits[0]["reason"]
    assert plan.words and not plan.cloud_pairs([before])
    normal = [
        "这款游戏流水超过十亿", "预计年流水将达到十亿之境", "預計營收超過十億之境",
        "BlueSky Fall festival", "他说话很轻", "今日は晴れです",
    ]
    false = []
    for i, text in enumerate(normal, 10):
        plan.observe_segments([NS(segment_id=i, primary_source="qwen", text=text,
                                  firered_text=text.replace(old, new))])
        false.append(bool(plan.evaluate(text, [i])))
    crosses = []
    for key in PROFILE:
        db.configure({key: "另一个"})
        other = for_task(context("D"))
        crosses.append(bool(other.words or other.evaluate(before, alternatives={"firered": after})))
        db.configure(PROFILE)
    hit = hits[0]
    db.record([dict(project=hit["project"], cue=hit["cue"], job=hit["job"], media=hit["media"],
                    node="undo", origin="user_edit", action="text", before=actual, after=before,
                    language=language, start_ms=100, end_ms=1800)])
    veto = for_task(context("after-veto"))
    reversed_ok = db.summary()["reversed"] == 1 and not veto.evaluate(before, alternatives={"firered": after})
    assert actual == after and reversed_ok and not any(false + crosses)
    return dict(label=label, suggested=int(suggestion), correct=int(actual == after), wrong=int(actual != after),
                normal=len(normal), false_actions=sum(false), out_of_scope=len(crosses),
                wrong_scope=sum(crosses), reversed=int(reversed_ok), hotword=new in plan.words)


def synthetic(root):
    from twobyteasr.glossary.adaptive_memory import Store
    results = []
    for i, case in enumerate(CASES):
        folder = root / str(i)
        with Store(folder / "test.db") as db, patch("twobyteasr.glossary.adaptive_policy.path_for_memory",
                                                  return_value=db.path):
            db.configure(dict(PROFILE, mode="auto"))
            results.append(evaluate(db, folder, case))
    with Store(root / "creative.db") as db:
        db.configure(dict(PROFILE, mode="auto"))
        for n in range(5):
            db.record([dict(PROFILE, language="zh", origin="user_edit", action="text", project=str(n),
                            media=str(n), cue=str(j), node="edit", before=a, after=b)
                       for j, (a, b) in enumerate(CREATIVE)])
        summary = db.summary()
        assert not summary["total"] and summary["observed"] == len(CREATIVE) * 5
    def total(key):
        return sum(r[key] for r in results)
    return dict(cases=results, known_errors=len(results), correct=total("correct"), wrong=total("wrong"),
                recall=total("correct")/len(results), precision=total("correct")/(total("correct")+total("wrong")),
                suggestion_coverage=total("suggested")/len(results), reverse_success=total("reversed")/len(results),
                normal_false_action_rate=total("false_actions")/total("normal"),
                out_of_scope_rate=total("wrong_scope")/total("out_of_scope"), creative=summary["intents"],
                creative_contamination_rate=summary["total"]/summary["observed"])


def recording(root, original, edited):
    from replay_recording_foreground import JOB, SONG, SPEECH
    from twobyteasr.glossary.adaptive_history import _context, inspect_files, accept_history
    from twobyteasr.glossary.adaptive_memory import Store
    from twobyteasr.glossary.adaptive_policy import Plan

    raw = json.loads(original.read_bytes())
    assert raw["generation_metadata"]["job_id"] == JOB and len(raw["cues"]) == 1473
    old = {int(c["id"]): c for c in raw["cues"] if c["speaker_id"] != "BACKGROUND_LYRICS"}
    eligible = old.keys() - SONG - set(SPEECH) - {431, 482, 484, 1260, 1282, 1297}
    reserved = {k for k in eligible if k % 5 == 0}
    result = inspect_files(original, edited, threading.Event())
    train = [r for r in result["rows"] if r["eligible"] and int(r["cue"]) in eligible-reserved]
    # Score shadow suggestions only after loading the training records.
    # The same media can never count as more than one independent vote.
    doc = json.loads(edited.read_bytes())
    later = {int(r["id"]): r for r in doc["cues"] if str(r["id"]).isdigit()}
    with Store(root/"history.db") as db:
        config = db.configure({"mode": "auto", "shadow": True})
        batch = accept_history(db, train, expected=config)
        plan = Plan(db, _context(doc), job=JOB)
        assert batch["count"] and len(plan.rules) and not db.summary()["high"]
        same = {k for k in reserved & later.keys()
                if all(old[k][field] == later[k][field] for field in ("start_ms", "end_ms"))}
        decisions = {k: plan.evaluate(old[k]["text"]) for k in same}
        labels = [k for k in same if old[k]["text"] != later[k]["text"]]
        hits = [k for k, v in decisions.items() if v]
        assert all(decisions[k]["outcome"] == "shadow" for k in hits)
        return dict(recordings=1, cross_recording_validation=0, training=batch["count"], rules=len(plan.rules),
                    reserved=len(reserved), same_clock=len(same), later_different=len(labels),
                    hypothetical_changes=len(hits), matching_later_edits=sum(
                        decisions[k]["after_text"] == later[k]["text"] for k in hits),
                    truth_known=False, precision=None, recall=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--original", type=Path)
    parser.add_argument("--edited", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if "tmp" not in out.parts or bool(args.original) != bool(args.edited):
        parser.error("Use tmp for output and supply both recording copies or neither.")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        os.environ.update(TWOBYTEASR_TEST_ROOT=temp, LOCALAPPDATA=temp, **{"2BYTEASR_USER_DATA_ROOT": temp})
        root = Path(temp)
        report = dict(synthetic=synthetic(root))
        if args.original:
            report["recording"] = recording(root, args.original, args.edited)
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
