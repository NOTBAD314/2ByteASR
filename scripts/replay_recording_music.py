"""Local, offline replay. Take a report, its cache and the original project copy.

Use the actual source mapping and PCM. Emit only aggregate counts and cue IDs.
No model loading, API, project migration or writing to the supplied directories.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import tempfile


def run(report, cache, project, out):
    import numpy as np
    import subtitle_core as core
    from replay_recording_foreground import AUDIO, JOB, SONG, SPEECH, metrics
    from twobyteasr.recognition.asr_schema import normalize_firered_worker_result,flatten_segment_tokens
    from twobyteasr.recognition.background_lyrics import SPEAKER_ID,apply_to_project
    from twobyteasr.recognition import recording_foreground as g, recording_corrections as edits
    from twobyteasr.recognition import speech_coverage as coverage
    from twobyteasr.subtitle_rules.language_rules import language_scope
    def read(path):
        return json.loads(path.read_bytes())
    raw=read(project)
    job=read(report)
    assert job["job_id"]==JOB==raw["generation_metadata"]["recognition_result"]["job_id"]
    def data(name):
        artifact=read(cache/(name+".json"))
        assert artifact["identity"]["sha256"]==AUDIO
        return artifact["data"]
    pcm=np.load(cache/"audio_16k.npy",mmap_mode="r",allow_pickle=False)
    windows={}
    for path in (cache/"firered-windows").rglob("*.json"):
        row=read(path)["row"]
        assert row["segment_id"] not in windows
        windows[row["segment_id"]]=row
    jobs=[dict(offset=i*36,duration=min(38,len(pcm)/16000-i*36),segment_id=i+1) for i in range(117)]
    tokens=flatten_segment_tokens(normalize_firered_worker_result(
        {"results":[windows.get(i,{}) for i in range(1,118)]},jobs))
    native,merged,final=data("primary_api"),data("firered_primary"),data("final_timing")
    assert (len(native),len(merged),len(final))==(954,1043,1473)
    def key(row):
        return round(row["start"],3),round(row["end"],3)
    primary={key(r):r for r in native}
    recovered={(round(r["start"]+e["start_sample"]/16000,3),round(r["end"]+e["start_sample"]/16000,3))
               for e in job["events"] if e["event"]=="speech_recovery_window" for r in e.get("returned_rows",[])}
    rows=[]
    for r in merged:
        if key(r) in primary:
            rows.append(copy.deepcopy(primary[key(r)]))
        else:
            assert key(r) in recovered or r["primary_source"]=="firered-gap-fill"
            rows.append(dict(text=r["text"],start=r["start"],end=r["end"],
                             speaker="RECOVERY_"+str(r["segment_id"]),source=r["primary_source"]))
    body=dict(segments=rows,references=copy.deepcopy(rows))
    overlap=next(e for e in job["events"] if e["event"]=="speech_coverage").get("overlap_fill",{})
    context=NS(speech_coverage={"overlap_fill":overlap},asr_settings_snapshot=job["settings"],
               recognition_purpose="final")
    legacy=NS(record_run_event=lambda *a,**kw:None,add_review_item=lambda *a,**kw:None,
              FIRERED_ASR_BACKEND="off",USE_FIRERED_BOUNDARY_REFINEMENT=False)
    with language_scope("zh"):
        edits.prepare_filetrans(body)
        g.audit_recording(body,tokens,pcm,context,legacy,single_lane=True,cancel=lambda:None)
        coverage.fold_recovery_lanes(body)
        segments=core.deserialize_segments(merged)
        for src,dst in zip(body["references"],segments):
            if src.get("recovered_speaker"):
                dst.caption_arbitration["recovered_speaker"]=src["recovered_speaker"]
        lines=g.delivery_lines([NS(**r) for r in final],context.speech_coverage,segments=segments)
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, load_project
    from twobyteasr.exports.studio_subtitle_export import export_subtitle_artifacts, SubtitleExportOptions
    app=QApplication.instance() or QApplication([])
    existing={int(c["id"]) for c in raw["cues"] if c["speaker_id"]==SPEAKER_ID}
    assert len(existing)==103
    by_id={r["cue_id"]:r for r in final}
    for c in raw["cues"]:
        r=by_id[int(c["id"])]
        if int(c["id"]) in SONG|set(SPEECH):
            assert abs(c["start_ms"]-round(r["start"]*1000))<=1 and c["text"]==r["text"]
    cues=[StudioCue(str(r["cue_id"]),round(r["start"]*1000),round(r["end"]*1000),r["text"],
                    speaker_id=SPEAKER_ID if r["cue_id"] in existing else "S00") for r in final]
    doc=SubtitleProject(StudioMedia("fixture.mp4",duration_ms=4198482),
        speakers=[StudioSpeaker("S00"),StudioSpeaker(SPEAKER_ID,hidden=True)],cues=cues)
    doc.render_settings["_cue_domain"]="timeline"
    doc.generation_metadata["background_lyrics"]=dict(lines=lines,speaker_id=SPEAKER_ID)
    apply_to_project(doc)
    for cue in doc.cues:
        cue.text=cue.original_text="item"+cue.id.zfill(4)
    for line in lines:
        line["text"]=next(c.text for c in cues if c.start_ms==line["start_ms"] and c.end_ms==line["end_ms"])
    saved=load_project(save_project(doc,out/"anon.2byteproj"))
    hidden={int(c.id) for c in saved.cues if c.speaker_id in saved.hidden_speaker_ids()}
    export_subtitle_artifacts(saved,out,"main",SubtitleExportOptions(formats=frozenset({"srt"})))
    srt=next(out.glob("main*.srt")).read_text("utf-8-sig")
    assert all((c.text in srt)==(int(c.id) not in hidden) for c in saved.cues)
    assert hidden-existing=={664,667,668,669,802,823}
    assert not SONG-hidden and not set(SPEECH)&hidden
    return dict(windows=len(windows),tokens=len(tokens),new=sorted(hidden-existing),reopened=len(saved.cues),
                srt=srt.count("-->"),before=metrics(by_id,existing),after=metrics(by_id,hidden))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("report","cache","project"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    root=Path(os.environ.get("TWOBYTEASR_TEST_ROOT",Path(tempfile.gettempdir())/"tmp"/"asr-replay"))
    root.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=root) as directory:
        os.environ.update(LOCALAPPDATA=directory,TWOBYTEASR_TEST_ROOT=directory,
                          **{"2BYTEASR_USER_DATA_ROOT":directory})
        print(json.dumps(run(args.report,args.cache,args.project,Path(directory)),ensure_ascii=False))
