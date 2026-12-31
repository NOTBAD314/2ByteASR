"""Real production storage, offline provider boundaries and privacy regression tests."""
import json
from types import SimpleNamespace as NS

import pytest
import subtitle_core

from tests.test_recognition_result_identity import (
    create_studio_outputs, load_project, media, media_identity_for_task, owned_library,
    RuntimeContext, cues, verify_result_reference,
)
from twobyteasr.glossary import adaptive_delivery as hooks
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.glossary.adaptive_policy import audio_key, for_task
from twobyteasr.recognition.run_context import local_runtime_context


@pytest.fixture
def job(tmp_path, monkeypatch):
    path=tmp_path/"memory.sqlite3"
    monkeypatch.setattr("twobyteasr.glossary.adaptive_policy.path_for_memory",lambda:path)
    ctx=RuntimeContext(job_id="new-task",requested_language="zh")
    ctx.task_language="zh"
    ctx.media_path=str(media(tmp_path))
    ctx.media_identity=media_identity_for_task(ctx.media_path,ctx)
    with Store(path) as db:
        db.configure(dict(mode="auto",game="洛克王国",streamer="小白"))
        for i in range(3):
            db.record([dict(media=f"independent-{i}",project=f"p{i}",node="change",cue="c",action="text",
                     origin="explicit",kind="name",game="洛克王国",streamer="小白",language="zh",
                     before="十亿之境",after="拾忆之境")])
        with local_runtime_context(ctx):
            yield ctx, db


def output(ctx, *, memory=None):
    raw="拿到十亿之境"
    sample=NS(segment_id="12",start=.1,end=.6,text=raw,primary_source="qwen",speaker="S01",
              firered_text="拿到拾忆之境",final_text=raw)
    memory=memory or hooks.Delivery(ctx,[sample])
    result=create_studio_outputs(ctx.media_path,cues(raw),txt_path="",segments=[sample],
        generation_metadata=dict(job_id=ctx.job_id,media_identity=ctx.media_identity),
        adaptive_delivery=memory)
    memory.finish(True)
    assert not memory.failed
    project=verify_result_reference(result["result_ref_json"])
    assert project.cues[0].original_text==raw
    assert (project.cues[0].start_ms,project.cues[0].end_ms)==(100,600)
    assert project.asr_evidence["segment:12"]["text"]==raw
    return project,memory,result


@pytest.mark.parametrize("mode,shadow,expected",[
    ("auto",False,"applied"),("observe",False,"shadow"),("auto",True,"shadow"),
    ("suggest",False,"suggested"),("off",False,None)])
def test_real_delivery_and_reopen(owned_library,job,mode,shadow,expected):
    ctx,db=job
    db.configure(dict(mode=mode,shadow=shadow))
    project,memory,result=output(ctx)
    rendered=project.cues[0]
    assert rendered.text==("拿到拾忆之境" if expected=="applied" else "拿到十亿之境")
    assert [r["outcome"] for r in db.applications(project=project.project_id)]==([expected] if expected else [])
    assert memory.remote_allowed({"id":rendered.id}) == (expected!="applied")
    if expected=="applied":
        _,retry,duplicate=output(ctx)
        assert duplicate==result
        assert retry.reused and not retry.remote_allowed({"id":rendered.id})
        assert db.summary()["recent"]==1
    db.clear()
    assert load_project(result["project"]).cues[0].text==rendered.text
    assert not db.applications()
    if expected=="applied":
        _,retry,duplicate=output(ctx)
        assert duplicate==result and not retry.remote_allowed({"id":rendered.id})


def test_permission_is_checked_at_transmission_and_clear_wins(job):
    ctx,db=job
    raw=[{"role":"user","content":"校对"}]
    rows=[NS(text="十亿之境")]
    assert hooks.polish_messages(raw,rows,None,100)==raw
    assert "拾忆之境" in hooks.local_context(ctx,"local",192)
    db.configure({"cloud":True})
    for_task(ctx,refresh=True)
    sent=hooks.polish_messages(raw,rows,None,100)
    assert len(sent)==2 and "拾忆之境" in sent[1]["content"] and "小白" not in str(sent)
    assert hooks.polish_messages(raw,[NS(text="流水超过十亿")],None,100)==raw
    db.configure({"cloud":False})
    assert hooks.polish_messages(raw,rows,None,100)==raw
    assert hooks.local_context(ctx,"local",192)=="local"
    memory=hooks.Delivery(ctx,[])
    db.clear()
    assert not memory.policy.valid()


def test_audio_label_scope_conflicts_and_hard_exclusion(job):
    from twobyteasr.recognition.speech_coverage import audit_primary
    ctx,db=job
    mark=dict(media=audio_key(ctx.media_identity),project="p",node="mark1",cue="c",
              origin="explicit",action="sound",kind="lyrics",language="zh",
              game="洛克王国",streamer="小白",before="珍惜彼此",start_ms=100,end_ms=600)
    db.record([mark])
    sample=cues("珍惜彼此")
    lines=hooks.classify_lines(sample,[],ctx)
    assert len(lines)==1 and hooks.exclusions(ctx)==[(.1,.6)]
    assert not hooks.classify_lines(cues("普通对白"),[],ctx)
    assert not hooks.classify_lines([NS(text="珍惜彼此",start=1,end=1.5)],[],ctx)
    # Full local audit: never persist a rule as a permanent coverage decision.
    state=audit_primary({"segments":[]},[],ctx,duration=1,legacy=NS(record_run_event=lambda *a,**kw:None))
    assert [.1,.6] in state["excluded_ranges"]
    assert not state.get("decisions") and "_memory_exclusions" not in state
    ctx.asr_settings_snapshot={"switches":{"background_lyrics":False}}
    assert not hooks.exclusions(ctx)
    ctx.asr_settings_snapshot={}
    db.record([dict(mark,node="mark2",kind="singalong")])
    for_task(ctx,refresh=True)
    assert not hooks.exclusions(ctx)
    assert hooks.classify_lines(sample,lines,ctx)==[]
    ctx.media_identity={"sha256":"other","fingerprint":"other"}
    assert hooks.classify_lines(sample,lines,ctx)==lines


def test_stale_applied_change_cannot_publish_or_erase_edited_caption(job):
    ctx,db=job
    sample=NS(segment_id=1,primary_source="qwen",text="十亿之境",firered_text="拾忆之境")
    memory=hooks.Delivery(ctx,[sample])
    cue=NS(id="c",speaker_id="S00",text="十亿之境",start_ms=100,end_ms=600,evidence_refs=["segment:1"])
    project=NS(project_id="p",generation_metadata={},cues=[cue])
    memory.snapshot={"project":{"studio_state":{"manual_caption_text":{"mine":"自定义"}},
        "cues":[dict(id="mine",speaker_id="S00",start_ms=120,end_ms=250)]}}
    memory.prepare(project)
    assert cue.text=="十亿之境" and not memory.failed
    memory.snapshot={}
    memory.prepare(project)
    assert cue.text=="拾忆之境" and not db.applications()
    db.clear()
    memory.finish(True)
    assert not db.applications()


def test_structural_preferences_respect_protected_edges_and_no_global_speaker(job):
    from twobyteasr.subtitle_rules.grouping_quality import BoundaryQuality
    ctx,db=job
    for i in range(3):
        db.record([dict(media=f"audio{i}",project=f"p{i}",node="cut",cue="one",origin="user_edit",
                 action="split",chars=4,speed=5,pause_ms=150,edge="边然",game="洛克王国",
                 streamer="小白",language="zh")])
    profile=for_task(ctx)
    text="先看左边然后继续向右移动"
    assert profile.boundary_cost(text,0,4,.8,.15)<profile.boundary_cost(text,0,5,.8,.15)
    q=BoundaryQuality(text,required=(4,),max_chars=6)
    edges,_=q.repair([len(text)])
    assert 4 in edges and edges[-1]==len(text)
    assert all(b-a<=6 for a,b in zip([0]+edges,edges))
    db.configure({"streamer":"另一位"})
    assert not for_task(ctx,refresh=True).profile["edges"]


def test_excluded_recording_interval_survives_late_overlap_fill():
    from tests.test_overlap_speech_fill import chars, PRIMARY, HEARD
    from twobyteasr.recognition.overlap_fill import add_overlap_rows
    data = {"segments": list(PRIMARY)}
    assert not add_overlap_rows({"excluded_ranges": [[8.8, 14.0]]},data,chars(0.,HEARD))
    assert data["segments"] == PRIMARY

def test_profiles_game_model_scope_and_persistent_binding(job):
    ctx,db=job
    ctx.game_name="另一个游戏"
    assert not for_task(ctx).words
    ctx.game_name="洛克王国"
    for k in ["project_only","model_only"]:
        db.configure({k:True})
        assert not for_task(ctx,refresh=True).words
        db.configure({k:False})
    db.bind("bound",dict(streamer="小红",game="洛克王国"),expected=db.settings())
    ctx.recognition_snapshot={"project_id":"bound"}
    assert not for_task(ctx,refresh=True).words
    db.clear()
    assert not db.profile("bound")


def test_fusion_requires_unique_position_and_independent_model(job):
    ctx,db=job
    p=for_task(ctx)
    rows=[
        NS(segment_id=1,text="十亿之境还有拾忆之境",firered_text="十亿之境还有拾忆之境",primary_source="qwen"),
        NS(segment_id=2,text="十亿之境",firered_text="拾忆之境",primary_source="firered-aed"),
        NS(segment_id=3,text="十亿之境",firered_text="拾忆之境",primary_source="qwen",
           overlapping_speaker_conflict=True),
        NS(segment_id=4,text="十亿之境",firered_text="拾忆之境",primary_source="qwen")]
    p.observe_segments(rows)
    for refs in ([1],[2],[3],[1,4]):
        assert p.evaluate("十亿之境",refs) is None
    assert p.evaluate("十亿之境",[4])["outcome"]=="applied"


def test_adopted_result_is_feedback_only_from_bound_source_edit(job):
    ctx,db=job
    plan=for_task(ctx)
    hit=plan.evaluate("十亿之境",alternatives={"firered":"拾忆之境"})
    db.log_applications([dict(hit,job=ctx.job_id,media=plan.context["media"],project="temporary",
                               cue="c",start_ms=100,end_ms=600)],plan.fence)
    item=dict(project="source",media=plan.context["media"],node="undo-text",cue="c",origin="user_edit",
        start_ms=110,end_ms=610,timeline_start_ms=100,timeline_end_ms=600,job=ctx.job_id,
        before="拾忆之境",after="十亿之境",action="text")
    db.record([dict(item,action="translation"),dict(item,job="other",node="other")])
    assert db.summary()["reversed"]==0
    db.record([item])
    assert db.summary()["reversed"]==1


def test_conversation_copy_cannot_become_an_automatic_prose_rewrite(job):
    ctx,db=job
    for i in range(4):
        db.record([dict(media=f"r{i}",project=f"p{i}",node="body",cue="c",action="text",
                       game="洛克王国",language="zh",origin="user_edit",
                       before="今天我们去打怪",after="今天我们去旅游")])
    assert not for_task(ctx).evaluate("今天我们去打怪")


def test_unbound_timeline_is_not_the_next_streamer_and_range_undo_uses_its_own_job(job,tmp_path):
    from tests.test_studio_range_recognition import _project,_recognized
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot,attach_timeline_result
    from twobyteasr.recognition.range_recognition import payload_from_result,splice_range,history_entry
    from twobyteasr.studio.adaptive_capture import excerpt,source_job
    from twobyteasr.studio.adaptive_menu import _suggestion
    from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
    ctx,db=job
    old=_project(tmp_path)
    old.generation_metadata.update(job_id="old",language={"code":"zh"},
        media_identity=media_identity_for_task(old.media.path,ctx))
    snap=ctx.recognition_snapshot=capture_recognition_snapshot(old,range_ms=(9500,15500))
    assert not for_task(ctx).words
    assert not excerpt(old,old.cues[0],db.settings())["streamer"]
    db.bind(old.project_id,db.settings(),expected=db.settings())
    plan=for_task(ctx,refresh=True)
    assert plan.words
    result=_recognized(6000)
    result.generation_metadata["job_id"]=ctx.job_id
    result.cues[0].text=result.cues[0].original_text="十亿之境"
    result.asr_evidence["segment:1"].update(text="十亿之境",firered_text="拾忆之境")
    incoming=attach_timeline_result(result,snap)
    delivery=hooks.Delivery(ctx,[NS(segment_id=1,primary_source="qwen",text="十亿之境",firered_text="拾忆之境")])
    delivery.prepare(incoming)
    assert delivery.changed and not delivery.failed
    delivery.finish(True)
    info=incoming.generation_metadata["timeline_recognition"]["range"]
    payload=payload_from_result(incoming,info)
    splice=splice_range(old,info["window_ms"],payload,foreign_speakers=False)
    command=ReplaceRangeCuesCommand(old,splice,history_entry(splice,job_id=ctx.job_id))
    command.redo()
    cue=next(c for c in old.cues if c.text=="拾忆之境")
    assert _suggestion(db,old.project_id,cue.id,source_job("old",cue.id),True)
    row=excerpt(old,cue,db.settings(),before=cue.text,after="十亿之境")
    db.record([dict(row,node="revert")])
    assert db.summary()["reversed"]==1


def test_actual_inputs_partition_only_personalized_stages(job):
    ctx,db=job
    batch={"batch":[{"text":"十亿之境"}]}
    assert hooks.input_signature("primary_qwen_local",ctx)
    assert not hooks.input_signature("qwen",ctx)
    assert not hooks.input_signature("polished",ctx,batch)
    db.configure({"cloud":True})
    for_task(ctx,refresh=True)
    assert not hooks.input_signature("audio",ctx)
    assert not hooks.input_signature("polished",ctx,{"batch":[{"text":"十亿"}]})
    sig=hooks.input_signature("polished",ctx,batch)
    assert len(sig)==64 and "拾忆" not in sig
    assert sig==hooks.input_signature("polished",ctx,{"messages":[{"role":"user",
        "content":json.dumps({"cues":[{"primary_text":"十亿之境"}]})}]})
    db.clear()
    assert not hooks.input_signature("primary_qwen_local",ctx)
    assert not hooks.input_signature("polished",ctx,batch)
    assert not hooks.legal_preferences()


def test_qt_merged_edits_discard_intermediate_hypotheses(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QWidget
    from tests.test_studio_range_recognition import _project
    from twobyteasr.glossary import adaptive_service
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    app=QApplication.instance() or QApplication([])
    worker=adaptive_service.Engine(tmp_path/"edit.sqlite")
    monkeypatch.setattr(adaptive_service,"_instance",worker)
    owner=QWidget()
    try:
        worker.ready.result(2)
        p=owner.project=_project(tmp_path)
        p.cues[0].text="异色血买"
        p.generation_metadata.update(media_identity={"sha256":"first"})
        stack=HistoryStack(owner)
        for text in ["异色血脉","今天神中神"]:
            stack.push(SetCueFieldsCommand(p,"a",{"text":text},"改字",None))
        assert stack.index()==1
        assert worker.submit("summary").result(3)["observed"]==1
        assert not worker.submit("page").result(3)[0]
        stack.undo()
        assert worker.submit("summary").result(3)["observed"]==0
        stack.redo()
        assert worker.submit("summary").result(3)["evidence"]==0
    finally:
        worker.close()
        owner.close()
