"""Safety and evidence boundaries shared by online and cached recordings."""
import json
import pickle
from types import SimpleNamespace as NS

import pytest


def test_geometry_packet_has_no_history_and_matches_detached_rows():
    from twobyteasr.timeline.caption_revision import CaptionRevision
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, StudioRevisionStore
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.caption_style.bulk_transform_preparation import _geometry_packet, _geometry_project
    p = SubtitleProject(StudioMedia("old.mp4", duration_ms=250000),
                        cues=[StudioCue(str(i), i*1000, i*1000+900, "播放") for i in range(180)])
    p.render_settings["_cue_domain"] = "timeline"
    p.validate()
    p.studio_state[EDIT_JOURNAL_KEY] = {"head":"root", "nodes":{"node":{"delta":["DO_NOT_SHIP"*50000]}}}
    p.generation_metadata["translations"] = {"1": "play"}
    root = CaptionRevision.capture(p)
    root.install(p)
    rev = StudioRevisionStore(p).authoring_render()
    packet = _geometry_packet(rev)
    data = pickle.dumps(packet)
    assert b"DO_NOT_SHIP" not in data and len(data) < 180000
    assert _geometry_project(pickle.loads(data)).cues == _geometry_project(rev).cues
    assert _geometry_project(packet).generation_metadata["translations"] == {"1":"play"}
    from dataclasses import replace
    from twobyteasr.projects.studio_revisions import CaptionField, FrozenMap
    after = root.cut(2200, 2300, set())
    for meta in (CaptionField(after,"render_metadata"),
                 FrozenMap((("translations",CaptionField(after,"generation_metadata","translations")),))):
        changed = replace(rev, cues=after.tree, generation_metadata=meta)
        wire = pickle.dumps(_geometry_packet(changed))
        assert b"DO_NOT_SHIP" not in wire and len(wire) < 180000
        assert _geometry_project(pickle.loads(wire)).generation_metadata["translations"] == {"1":"play"}


def test_foreign_range_lyrics_stay_hidden_but_normal_speakers_are_visible():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, StudioSpeaker
    from twobyteasr.recognition.background_lyrics import SPEAKER_ID
    from twobyteasr.recognition.range_recognition import range_payload, splice_range, apply_plan
    p = SubtitleProject(StudioMedia("missing.mp4", duration_ms=30000))
    p.validate()
    incoming = SubtitleProject(StudioMedia("clip.wav", duration_ms=5000),
        speakers=[StudioSpeaker(SPEAKER_ID, hidden=True), StudioSpeaker("A", hidden=True)],
        cues=[StudioCue("x",0,1000,"旋律",speaker_id=SPEAKER_ID), StudioCue("y",1300,3000,"对话",speaker_id="A")])
    incoming.validate()
    data = range_payload(incoming, 9000, 14000, prefix="range-xyz")
    plan = splice_range(p, (9000, 14000), data, foreign_speakers=True)
    apply_plan(p, plan)
    assert [c.start_ms for c in p.cues] == [9000,10300]
    assert [c.text for c in p.cues if c.speaker_id not in p.hidden_speaker_ids()] == ["对话"]


def test_old_exclusion_survives_a_changed_vad_grid():
    from twobyteasr.recognition import speech_coverage as sc
    state = sc.make_state([dict(start=1,end=7,speech_verified=True)], [], duration=9, identity="X")
    state["decisions"]={"old":dict(status="non_speech", source_identity="X", start=2., end=4.)}
    calls=[]
    def runner(a,b):
        calls.append((a,b))
        return [dict(text="真实讲话",start=4.2,end=6.8), dict(text="背景", start=2.4,end=3.9)]
    result=sc.recover(state, [], runner, source="api")
    assert calls and all(b <= 2 or a >= 4 for a,b in calls)
    assert [r["text"] for r in result] == ["真实讲话"]
    other = sc.make_state([dict(start=5,end=7,speech_verified=True)],[],duration=9,identity="X")
    other["decisions"]=state["decisions"]
    other["gaps"][0]["evidence"]["independent_text"]={"source":"firered"}
    filled=sc.fill_from_independent(other, [], [dict(text="歌声",start=2.6,end=3.8),
        dict(text="听到讲话",start=5,end=6.5)],duration=9)
    assert [row["text"] for row in filled] == ["听到讲话"]


def test_number_ranges_and_absent_confidence_reach_parser():
    import subtitle_core
    from twobyteasr.recognition.asr import _filetrans_task_rows, _api_transcription_rows
    for mark in ("~", "～", "—"):
        text = "组队1"+mark+"3人"
        raw = {"transcripts":[{"sentences":[{"begin_time":0,"end_time":2000,"text":text,
            "words":[dict(text=w, begin_time=i*400,end_time=(i+1)*400)
                     for i,w in enumerate(("组队","1",mark,"3","人"))]}]}]}
        source = _filetrans_task_rows(raw, 2)
        source["timestamp_source"]="qwen31_native"
        row, = _api_transcription_rows(source,dict(start=0,end=2))
        assert row["text"] == text
        assert not row["provider_source"]["confidence_available"]
        assert [t["text"] for t in row["tokens"] if t["text"].isdigit()] == ["1","3"]
        assert row["provider_source"]["valid_word_times"][2]["text"] == mark
        assert subtitle_core.clean_subtitle_text(text) == text



def test_frozen_draft_v3_resumes_verbatim_and_rejects_wrong_media(tmp_path, monkeypatch):
    import subtitle_core as core
    from twobyteasr.recognition import grouping_checkpoint as checkpoint
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.recognition.service import RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal
    from twobyteasr.subtitle_rules import number_fidelity
    journal = TaskJournal("old-draft", tmp_path).create([], RunOptions())
    ctx = RuntimeContext(job_id=journal.job_id, task_language="zh", resume=True, task_journal=journal,
                         media_identity={"fingerprint":"source-A"})
    cache = {"identity":ctx.media_identity}
    rows = [core.SpeechSegment(1,0,3,"已校对1000000000",.9,[],speaker="A")]
    with monkeypatch.context() as old:
        old.setattr(number_fidelity, "RULE_VERSION", "numeric-events-conservative-v3")
        checkpoint.save(ctx, core, rows, [], [], seconds=3, fps=30, stage=9, use_ai=True, cache_context=cache)
        saved = checkpoint.load(ctx,cache_context=cache)
    assert checkpoint.load(ctx,cache_context=cache) == saved
    from twobyteasr.recognition import delivery_checkpoint as delivery
    with monkeypatch.context() as old:
        old.setattr(number_fidelity, "RULE_VERSION", "numeric-events-conservative-v3")
        frozen = {"arguments":{"segments":[{"text":"原始已校对稿"}]}}
        journal.publish(f"delivery:{ctx.media_index}", frozen, delivery.dependency(ctx))
    assert delivery.load(ctx) == frozen
    ctx.media_identity = {"fingerprint":"source-B"}
    with pytest.raises(ValueError):
        checkpoint.load(ctx,cache_context=cache)
    ctx.media_identity = cache["identity"]
    rows[0].text = "更新后的稿件"
    checkpoint.save(ctx, core, rows, [], [], seconds=3, fps=30, stage=9, use_ai=True, cache_context=cache)
    from pathlib import Path
    registered = journal.record["task"]["artifacts"][f"pre-grouping:{ctx.media_index}"]
    Path(registered["path"]).write_text("{}", encoding="utf8")
    with pytest.raises(ValueError):
        checkpoint.load(ctx, cache_context=cache)


def test_public_history_read_does_not_lose_or_mutate_a_pin():
    from twobyteasr.projects.document_read import FieldDirectory
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, thaw_json
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
    from twobyteasr.projects.save_ownership import SaveOwner
    from tests.test_recording_interactions import recording, CaptionRevision
    project = SubtitleProject(StudioMedia("old",duration_ms=200000), cues=recording(100).cues)
    project.render_settings["_cue_domain"]="timeline"
    root=CaptionRevision.capture(project)
    bank=FieldDirectory(root,"studio_state",SaveOwner())
    bank[EDIT_JOURNAL_KEY]={"head":"new","nodes":{"new":{"parent":"root","delta":[[["name"],["a"],["b"]]]}}}
    borrowed=bank[EDIT_JOURNAL_KEY]
    before=bank.frozen_value()
    # Steps are append-only and shared: a writer assigns a new graph, it never edits a lent one.
    step=dict(borrowed["nodes"]["new"],delta=[[["name"],["a"],["later"]]])
    bank[EDIT_JOURNAL_KEY]=dict(borrowed,nodes={"new":step})
    assert thaw_json(before)[EDIT_JOURNAL_KEY]["head"]=="new"
    assert thaw_json(before)[EDIT_JOURNAL_KEY]["nodes"]["new"]["delta"][0][2]==["b"]
    assert thaw_json(bank.frozen_value())[EDIT_JOURNAL_KEY]["nodes"]["new"]["delta"][0][2]==["later"]


def test_completion_default_excludes_only_hidden_lyrics_and_srt_can_restore(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue, SubtitleProject, StudioMedia, StudioSpeaker, save_project, load_project
    from twobyteasr.exports.completion_export import CompletionExportDialog, selected_result
    from twobyteasr.exports.studio_subtitle_export import export_subtitle_artifacts
    app=QApplication.instance() or QApplication([])
    ids=["A","lane-BACKGROUND_LYRICS","range-1-BACKGROUND_LYRICS~2"]
    p=SubtitleProject(StudioMedia("missing.mp4",duration_ms=6000),
        speakers=[StudioSpeaker(k,hidden=k!="A") for k in ids],
        cues=[StudioCue(str(i),i*1200,i*1200+900,text,speaker_id=k) for i,(k,text) in
              enumerate(zip(ids,["支持1~3人","合唱","副歌"]))])
    doc=load_project(save_project(p,tmp_path/"case.2byteproj"))
    dialog=CompletionExportDialog(doc,"case")
    try:
        for label, expected in [("main",{"A"}),("restore",set(ids))]:
            if label=="restore":
                dialog.all_speakers.setChecked(True)
            assert set(dialog._selected_speakers())==expected
            scoped=selected_result(dialog.project,expected)
            export_subtitle_artifacts(scoped,tmp_path,label,dialog._options())
            text=next(tmp_path.glob(label+"*.srt")).read_text("utf-8-sig")
            assert "支持1~3人" in text
            assert ("合唱" in text)==("副歌" in text)==(label=="restore")
    finally:
        dialog.close()



def _tail_case(suffix="落"):
    text="活动到此结束"+suffix
    row=dict(start=0.,end=2.4,text=text,source="api-primary",native_timing_owner=True,
             timestamp_source="qwen31_native_word")
    words=[dict(start=0,end=.55,text="活动"),dict(start=.55,end=2.,text="到此结束，"),
           dict(start=2.,end=2.4,text=suffix+"。")]
    row.update(provider_source=dict(raw_sentence_text=text[:-1]+"，"+suffix+"。",
               valid_word_times=words,source_end=2.4),tokens=words)
    following=dict(text="明天继续",start=4.,end=5.)
    tokens=[dict(start=start,end=start+.25,text=ch,timing_basis="firered_ctc_measured",source_window_id=2)
            for start,ch in zip([1.,1.25,1.5,1.75,4.,4.25,4.5,4.75],"到此结束明天继续")]
    audit=dict(kind="unsupported_tail",start=2.,end=2.4,suffix=suffix,text=text,alternative=text[:-1],
               action="review",acoustic={"contrast_db":28.})
    return dict(segments=[row,following],references=[row,following]),audit,tokens


@pytest.mark.parametrize("problem",["valid","missing","estimated","other_window","present","overlap",
                                     "short_pause","protected","weak","number","particle","different_next"])
def test_tail_needs_positive_evidence_on_both_sides(problem):
    from twobyteasr.recognition.recording_corrections import correct_tails
    from twobyteasr.recognition.independent_review import reading_run
    from twobyteasr.subtitle_rules.grouping_acoustics import _measured_source_words
    import subtitle_core
    payload,audit,tokens=_tail_case({"number":"三","particle":"啊"}.get(problem,"落"))
    raw=payload["segments"][0]
    if problem=="missing": tokens=tokens[:4]
    if problem=="estimated": tokens[3].pop("timing_basis")
    if problem=="other_window": tokens[5]["source_window_id"]=3
    if problem=="present": tokens.append(dict(start=2.1,end=2.35,text="落"))
    if problem=="short_pause": payload["segments"][1]["start"]=2.8
    if problem=="different_next":payload["segments"][1]["text"]="重新开始"
    if problem=="weak":audit["acoustic"]["contrast_db"]=15.
    correct_tails(payload,[audit],tokens,[dict(start=1.,end=3.)] if problem=="overlap" else [],
                  protected=["结束落"] if problem=="protected" else [])
    row=payload["segments"][0]
    assert payload["references"][0]==row
    if problem!="valid":
        assert audit["action"]=="review" and row==raw and row["text"].endswith(audit["suffix"])
        return
    assert row["text"]=="活动到此结束" and row["end"]==2 and len(row["tokens"])==2
    assert raw["text"]=="活动到此结束落" and len(raw["tokens"])==3
    run=reading_run("qwen","api","primary_transcription",[row],job_id="test",language="zh")
    assert run["windows"][0]["text"]=="活动到此结束，落。"
    assert run["windows"][0]["end_ms"]==2400 and len(run["windows"][0]["words"])==3
    words=_measured_source_words(NS(text=row["text"],caption_arbitration=row))
    assert words[-1]["end_ms"]==2000


def test_late_classifier_respects_removed_or_locked_track():
    from twobyteasr.recognition.background_lyrics import adopt, SPEAKER_ID
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, StudioSpeaker
    for removed in (True,False):
        p=SubtitleProject(StudioMedia("old",duration_ms=2000),cues=[StudioCue("b",0,1000,"对白",speaker_id="A")],
                          speakers=[StudioSpeaker("A")])
        if not removed:
            p.speakers.append(StudioSpeaker(SPEAKER_ID,hidden=True))
            p.studio_state["locked_speakers"]=[SPEAKER_ID]
        p.generation_metadata["background_lyrics"]=dict(local_policy="foreground-v2",moved_cues=1)
        assert adopt(p,dict(lines=[dict(id="b",start_ms=0,end_ms=1000,text="对白",speaker_id="A")]))==0
        assert p.cues[0].speaker_id=="A" and len(p.speakers)==(1 if removed else 2)


def test_partial_user_exclusion_cannot_promote_empty_to_recovered():
    from twobyteasr.recognition import speech_coverage as sc
    state=sc.make_state([dict(start=0,end=3,speech_verified=True)],[],duration=4,identity="X")
    state["decisions"]={"old":dict(status="non_speech",source_identity="X",start=.6,end=3.)}
    sc.recover(state,[],lambda a,b:[],source="api")
    assert sc.pending(state)[0]["remaining_ranges"]==[[0,.6]]
    assert not state["gaps"][0]["recovered_ranges"]


def test_broken_render_queue_and_stopped_handoff(tmp_path):
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, RenderSnapshot, StudioRenderQueue
    from twobyteasr.exports.studio_render import RenderJob
    import threading
    store=RenderQueueStore(tmp_path/"q.json")
    for malformed in ("[]", "null", '{"schema_version":1,"jobs":{}}'):
        store.path.write_text(malformed, "utf8")
        before = set(tmp_path.glob("*.bak"))
        damaged, = store.load()
        assert damaged.status == "Failed" and damaged.restart_error
        backup, = set(tmp_path.glob("*.bak")) - before
        assert backup.read_text("utf8") == malformed
    queue=StudioRenderQueue("ffmpeg",store=RenderQueueStore(tmp_path/"ok.json"))
    event=threading.Event()
    job=RenderJob("","","test.mp4",duration_seconds=10,export_project_data={"cues":[]})
    job._render_snapshot=RenderSnapshot(job.export_project_data)
    handle=queue.adopt(job,event)
    with pytest.raises(AttributeError):
        job._render_snapshot.encoded=b"{}"
    queue.stop(cancel_current=True,timeout=.5)
    assert event.is_set()
    handle.cancelled()
    assert queue.store.load()[0].status=="Cancelled"


def test_persistence_encoder_reused_and_explicitly_reaped(monkeypatch):
    import threading
    import psutil
    from twobyteasr.system import resident_worker as workers
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_WORKER","1")
    values=[]
    def encode():
        worker=workers.persistence_worker(wait=True)
        assert worker is not workers.shared_worker()
        for index in (1,2):
            result=worker.call("twobyteasr.projects.frozen_json_text:dump",{"edit":index})
            values.append((worker._process.pid,json.loads(result)))
    thread=threading.Thread(target=encode,name="studio-persistence",daemon=True)
    try:
        thread.start()
        thread.join(18)
        assert not thread.is_alive() and len(values)==2
        assert values[0][0]==values[1][0] and [v[1] for v in values]==[{"edit":1},{"edit":2}]
    finally:
        workers.close_shared_worker()
    assert not psutil.pid_exists(values[0][0])
