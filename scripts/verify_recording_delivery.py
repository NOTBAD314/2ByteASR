"""Replay an existing job without resubmitting audio or text.

The original final cue boundaries are held fixed. Reapply only source edits
that unambiguously project to the matching old cue. Exercise the real speaker
assignment, project round trip and SRT writer, not a simulated hidden-ID metric.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace as NS

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(args):
    out = args.out.resolve()
    if "tmp" not in out.parts:
        raise ValueError("use a fresh tmp folder")
    out.mkdir(parents=True, exist_ok=False)
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(out)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import subtitle_core as core
    from replay_recording_foreground import AUDIO, JOB, SPEECH, SONG, metrics
    from twobyteasr.recognition.asr_schema import normalize_firered_worker_result, flatten_segment_tokens
    from twobyteasr.recognition import recording_foreground as guard, recording_corrections as edits
    from twobyteasr.recognition.speech_coverage import fold_recovery_lanes
    from twobyteasr.recognition.background_lyrics import apply_to_project, SPEAKER_ID
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, load_project
    from twobyteasr.exports.studio_subtitle_export import export_subtitle_artifacts, SubtitleExportOptions
    from twobyteasr.subtitle_rules.correction_safety import apply_reference_consensus_corrections
    from twobyteasr.subtitle_rules.language_rules import language_scope

    def read(path):
        return json.loads(path.read_bytes())
    def cached(key):
        value = read(args.cache/(key+".json"))
        assert value["identity"]["sha256"] == AUDIO
        return value["data"]
    report, raw, manual = map(read,(args.report, args.original, args.edited))
    assert report["job_id"] == raw["generation_metadata"]["recognition_result"]["job_id"] == JOB
    assert raw["project_id"] == manual["project_id"] and len(raw["cues"]) == 1473
    assert manual["generation_metadata"]["job_id"] == JOB
    pcm = np.load(args.cache/"audio_16k.npy", mmap_mode="r", allow_pickle=False)
    assert len(pcm) == round(report["media"]["audio_seconds"]*16000)
    windows = {}
    for file in (args.cache/"firered-windows").rglob("*.json"):
        row = read(file)["row"]
        assert row["segment_id"] not in windows
        windows[row["segment_id"]] = row
    jobs = [dict(offset=i*36, duration=min(38,len(pcm)/16000-i*36),segment_id=i+1) for i in range(117)]
    result = normalize_firered_worker_result({"results":[windows.get(i,{}) for i in range(1,118)]},jobs)
    tokens = flatten_segment_tokens(result)
    native = cached("primary_api")
    by_time = {(round(r["start"],3),round(r["end"],3)):r for r in native}
    supplements = {}
    for e in report["events"]:
        if e["event"] != "speech_recovery_window":
            continue
        for r in e.get("returned_rows", []):
            offset = e["start_sample"]/16000
            supplements[round(r["start"]+offset,3),round(r["end"]+offset,3)] = r
    merged = cached("firered_primary")
    final = {row["cue_id"]:row for row in cached("final_timing")}
    assert len(merged)==1043 and len(native)==954 and len(final)==1473
    rows = []
    for s in merged:
        key = round(s["start"],3), round(s["end"],3)
        if key in by_time:
            r = copy.deepcopy(by_time[key])
        elif s["primary_source"]=="firered-gap-fill" or key in supplements:
            r = dict(text=s["text"], start=s["start"], end=s["end"],
                     speaker="RECOVERY_"+str(s["segment_id"]), source=s["primary_source"])
        else:
            raise ValueError(f"unbound supplement at {key}")
        rows.append(r)
    payload = dict(segments=rows, references=copy.deepcopy(rows))
    coverage = next(e for e in report["events"] if e["event"]=="speech_coverage")
    ctx = NS(speech_coverage={"overlap_fill":coverage.get("overlap_fill",{})},
             asr_settings_snapshot=report["settings"], recognition_purpose="final")
    legacy = NS(record_run_event=lambda *a,**kw:None, add_review_item=lambda *a,**kw:None,
                FIRERED_ASR_BACKEND="off", USE_FIRERED_BOUNDARY_REFINEMENT=False)
    with language_scope("zh"):
        edits.prepare_filetrans(payload)
        guard.audit_recording(payload,tokens,pcm,ctx,legacy,single_lane=True,cancel=lambda:None)
        findings = ctx.speech_coverage["foreground_evidence"]
        grid_edits = [i+1 for i,r in enumerate(payload["segments"]) if r.get("recording_edit")]
        if args.extra:
            receipt=read(args.extra)
            import hashlib
            def local(samples):
                if hashlib.sha256(memoryview(samples)).hexdigest()!=receipt["pcm_sha256"]:
                    raise ValueError("supplement is not from the selected interval")
                return normalize_firered_worker_result(receipt,[dict(offset=0,duration=len(samples)/16000)])
            legacy.FIRERED_ASR_BACKEND="local"
            legacy.USE_FIRERED_BOUNDARY_REFINEMENT=True
            extra=edits.local_tail_check(payload['segments'],findings,tokens,pcm,ctx,legacy,lambda:None,recognize=local)
            edits.correct_tails(payload,findings,tokens,ctx.speech_coverage["overlap_fill"].get("rows",[]),extra=extra)
        fold_recovery_lanes(payload)
        segments = core.deserialize_segments(merged)
        changes = {}
        for source, target in zip(payload["references"],segments):
            if source.get("recovered_speaker"):
                target.caption_arbitration["recovered_speaker"]=source["recovered_speaker"]
            edit = source.get("recording_edit")
            if edit:
                target.caption_arbitration["recording_edit"]=edit
                target.text, target.end=source["text"], source["end"]
                changes[target.segment_id]=edit
        apply_reference_consensus_corrections(segments)
        for s in segments:
            if s.segment_id in changes:
                assert s.caption_arbitration.get("recording_edit") == changes[s.segment_id]
        # The saved final map is a projection oracle only where the former
        # fragment still has its original spelling. Do not transplant across revisions.
        after = copy.deepcopy(final)
        for row in after.values():
            for span in row.get("source_spans", ()):
                edit = changes.get(span["source_id"])
                if not edit:
                    continue
                if edit["kind"]=="restore_range":
                    for match in re.finditer(r"\d+\s*[~～—]\s*\d+", edit["after"]):
                        old = re.sub("[~～—]","",match[0])
                        if old in span["raw_text"] and row["text"].count(old)==1:
                            row["text"]=row["text"].replace(old,match[0])
                elif span["raw_text"].endswith(edit["before"][-1]) and row["text"].endswith(edit["before"][-1]):
                    row["text"]=row["text"][:-1]
                    row["end"]=edit["start"]
        views=[NS(**x) for x in after.values()]
        lines=guard.delivery_lines(views,ctx.speech_coverage,segments=segments)
        (out/"evidence.json").write_text(json.dumps(dict(findings=findings,lines=lines), ensure_ascii=False,indent=2),"utf8")
    speakers = [StudioSpeaker(**r) for r in raw["speakers"]]
    existing = {int(c["id"]) for c in raw["cues"] if c["speaker_id"]==SPEAKER_ID}
    project=SubtitleProject(StudioMedia("fixture.mp4",duration_ms=4198482), speakers=speakers,
            cues=[StudioCue(str(i),round(c["start"]*1000),round(c["end"]*1000),c["text"],
                      speaker_id=SPEAKER_ID if i in existing else "S00") for i,c in after.items()])
    project.render_settings["_cue_domain"]="timeline"
    project.generation_metadata["background_lyrics"]=dict(lines=lines,speaker_id=SPEAKER_ID)
    apply_to_project(project)
    saved=load_project(save_project(project,out/"replay.2byteproj"))
    hidden={int(c.id) for c in saved.cues if c.speaker_id in saved.hidden_speaker_ids()}
    export_subtitle_artifacts(saved,out,"main",SubtitleExportOptions(formats=frozenset({"srt"})))
    srt=next(out.glob("main*.srt")).read_text("utf-8-sig")
    delivered = {int(c.id): c.text for c in saved.cues}
    assert all(delivered[i]==after[i]["text"] for i in delivered)
    assert len(delivered)==len(final)
    revision = {int(r["id"]):r for r in manual["cues"] if str(r["id"]).isdigit()}
    original = {int(r["id"]):r for r in raw["cues"]}
    def compare(ids):
        common = [i for i in ids if i in revision and original[i]["start_ms"]==revision[i]["start_ms"]
                  and original[i]["end_ms"]==revision[i]["end_ms"]]
        unchanged = {i for i in common if revision[i]["text"]==original[i]["text"]}
        return dict(same_clock=len(common), retained=len(unchanged),
                    changed_unchanged_text=[i for i in unchanged if delivered[i]!=original[i]["text"]],
                    hidden_unchanged=sorted((hidden-existing)&unchanged),
                    exact_before=sum(original[i]["text"]==revision[i]["text"] for i in common),
                    exact_after=sum(delivered[i]==revision[i]["text"] for i in common))
    ids = set(original)-existing-set(SPEECH)-SONG-{431,482,484,1260,1282,1297}
    hold={i for i in ids if i%5==0}
    summary = dict(grid_windows=len(windows),measured=sum(t.get("timing_basis")=="firered_ctc_measured" for t in tokens),
        grid_edits=grid_edits, edits={k:v["kind"] for k,v in changes.items()}, new_hidden=sorted(hidden-existing),
        metrics=metrics(after,hidden), holdout=compare(hold),development=compare(ids-hold),
        srt_entries=srt.count("-->"), ranges=[delivered[k] for k in (1260,1282,1297)],
        tail=delivered[439],extra=bool(args.extra),old_hidden=len(existing))
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    assert all("~" in delivered[i] and delivered[i] in srt for i in (1260,1282,1297))
    assert "珍惜彼此" not in srt and "这个怎么变成绿的了这个" in srt
    assert all(delivered[i] not in srt for i in hidden-existing)
    assert not (set(SPEECH) & hidden)
    if args.extra:
        assert delivered[439]=="这个出奇异血脉" and delivered[439] in srt and final[439]["text"] not in srt


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ("report","cache","original","edited","out"):
        parser.add_argument(field,type=Path)
    parser.add_argument("--extra",type=Path,help="Optional saved local worker evidence with pcm_sha256")
    run(parser.parse_args())
