"""A candidate is not a decision. Only an explicit reviewed draft can change a timeline."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import (
    SubtitleProject, StudioMedia, StudioCue, StudioSpeaker, save_project, load_project,
)
from twobyteasr.studio import highlight_workflow, highlight_story
from twobyteasr.studio.highlight_links import source_ranges, event_trace
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_edit_commands import generate_edit_command


def project(path):
    lines = [(900,"A","打赌谁抢走我的奖杯谁就要洗碗。"),
             (25400,"C","晚上我负责关灯。"),(60800,"B","过来看看木箱。"),
             (120000,"A","这艘船可以免费参观。"),(122300,"B","这艘船开始收费参观。"),
             (124900,"A","没钱的话就游着过去。"),
             (412000,"B","还记得刚刚的奖杯吗？"),(414600,"C","结果奖杯被我抢到了。"),
             (417000,"A","厨房里那堆碗都是你的。"),
             (510000,"C","我以为这是终点。"),(512100,"A","原来这是第二圈起跑线。"),
             (514400,"B","我还得再跑一圈。")]
    p = SubtitleProject(media=StudioMedia(path=str(path),duration_ms=540000),
            speakers=[StudioSpeaker(k,k) for k in "ABC"],
            cues=[StudioCue(str(i),a,a+1850,text,s) for i,(a,s,text) in enumerate(lines)])
    p.validate()
    result=analyze_highlights(p,mode="local",runtime_settings={})
    seq=sequence_of(p)
    seq.clip_candidates=result["candidates"]
    store_sequence(p,seq)
    p.studio_state["highlight_analysis"]={k:result[k] for k in ("signals","signal_summary","source_path")}
    assert len(seq.clip_candidates)>=3
    return p


def linked(p):
    row,=[c for c in sequence_of(p).clip_candidates if len(source_ranges(c))==2]
    return row


def test_explicit_assembly_continuity_across_reload_and_undo(tmp_path):
    p=project(tmp_path/"demo.mkv")
    row=linked(p)
    assert source_ranges(row)==((900,2750),(412000,418850))
    assert len(sequence_of(p).segments)==1
    with pytest.raises(ValueError):
        highlight_story.arrange(p)
    from twobyteasr.studio.highlight_drafts import confirm, frame_windows, split_proposals
    raw=deepcopy(sequence_of(p).to_dict())
    suggestions=list(sequence_of(p).clip_candidates)
    plan=highlight_story.arrange(p,suggestions=suggestions)
    assert not plan.problems
    variants=split_proposals(plan)
    assert len(variants)>=2
    keys=[uid for _,ids in variants for uid in ids]
    assert len(keys)==len(set(keys))==len(plan.beats)
    event=[b for b in plan.beats if b.candidate.id==row.id][0]
    assert event.requires and any(row.id in ids and event.requires[0] in ids for _,ids in variants)
    assert sequence_of(p).to_dict()==raw
    other=highlight_story.arrange(p,suggestions=suggestions,excluded=event.requires)
    assert other.problems
    assert all(b.candidate.status=="suggested" for b in plan.beats)
    cut=confirm(plan)
    assert all(b.candidate.status=="accepted" for b in cut.beats)
    assert frame_windows(cut)[-1]["finish"]==plan.duration_ms
    assert sequence_of(p).to_dict()==raw
    stack=QUndoStack()
    stack.push(generate_edit_command(p,candidates=cut.candidates()))
    assert [(s.source_in_ms,s.source_out_ms) for s in sequence_of(p).segments]==[
        c.clip_range for c in cut.candidates()]
    assert stack.count()==1
    stack.undo()
    assert sequence_of(p).to_dict()==raw
    reopened=load_project(save_project(p,tmp_path/"trial.2byteproj"))
    assert source_ranges(linked(reopened))==source_ranges(row)
    assert event_trace(linked(reopened))==event_trace(row)


def test_refuse_edited_cue_or_tampered_context(tmp_path):
    p=project(tmp_path/"unavailable.mkv")
    row=linked(p)
    row.status="accepted"
    assert not highlight_story.arrange(p).problems
    p.cues[0].text+="另一件事"
    with pytest.raises(ValueError,match="字幕"):
        highlight_story.arrange(p)
    p=project(tmp_path/"different.mkv")
    row=linked(p)
    row.status="accepted"
    event_trace(row)["prior_ref"]="unknown"
    with pytest.raises(ValueError,match="前因"):
        highlight_story.arrange(p)


def test_ignore_setup_cannot_be_restored_by_draft(tmp_path):
    p=project(tmp_path/"demo.mkv")
    row=linked(p)
    row.status="accepted"
    seq=sequence_of(p)
    seq.clip_candidates.append(replace(row,id="ignore",status="ignored",source_in_ms=100,source_out_ms=3000))
    with pytest.raises(ValueError,match="忽略"):
        highlight_story.arrange(p)


def test_one_click_playback_stops_and_never_reuses_a_stale_followup(tmp_path):
    app=QApplication.instance() or QApplication([])
    p=project(tmp_path/"demo.mkv")
    row=linked(p)
    owner=QWidget()
    panel=HighlightAssistantPanel(owner)
    panel.set_project_status(p)
    assert not panel.storyline_button.isHidden()
    assert "降级" in panel.signal_toggle.text()
    panel.signal_toggle.click()
    assert all(k in panel.signal_detail.text() for k in ("情绪","笑声","说话人","画面","语义"))
    moves=[]
    video=SimpleNamespace(_paused=True)
    def pause(value): video._paused=value
    video.set_paused=pause
    page=SimpleNamespace(project=p,highlight_panel=panel,timeline=SimpleNamespace(update=lambda:None),
                         video=video,_sync_play_button=lambda flag:None,_seek=lambda seconds:moves.append(round(seconds*1000)))
    panel.preview_requested.connect(lambda flag:highlight_workflow.preview(page,panel.current_id(),play=bool(flag)))
    card=next(panel.results.itemWidget(panel.results.item(i)) for i in range(panel.results.count())
              if panel.results.itemWidget(panel.results.item(i)).candidate_id==row.id)
    card.preview_button.click()
    assert moves==[900] and not video._paused
    highlight_workflow.tick(page,2749)
    assert moves==[900]
    highlight_workflow.tick(page,2750)
    assert moves==[900,412000] and not video._paused
    highlight_workflow.tick(page,418850)
    assert video._paused and moves==[900,412000,418850]
    card.preview_button.click()
    p.cues[0].speaker_id="B"
    highlight_workflow.tick(page,2750)
    assert video._paused and moves[-1]==900
    assert page._highlight_preview is None
    owner.close()
    owner.deleteLater()
    app.processEvents()


def test_equal_size_replacement_with_preserved_mtime_is_not_an_old_event(tmp_path):
    import os
    path=tmp_path/"source.mkv"
    path.write_bytes(b"anonymous-1")
    p=project(path)
    row=linked(p)
    row.status="accepted"
    original=highlight_story.fingerprint(p)
    assert not highlight_story.arrange(p).problems
    st=path.stat()
    path.write_bytes(b"anonymous-2")
    os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
    assert path.stat().st_size==st.st_size and path.stat().st_mtime_ns==st.st_mtime_ns
    assert highlight_story.fingerprint(p)!=original
    with pytest.raises(ValueError,match="更换"):
        highlight_story.arrange(p)


def test_cover_witness_detects_a_replacement_before_decode(tmp_path,monkeypatch):
    import os
    from twobyteasr.cover import cover_frame_picker as picker
    path=tmp_path/"frame.mkv"
    path.write_bytes(b"a"*320000)
    st=path.stat()
    proposed=SimpleNamespace(stamp=picker.media_stamp(path),pts=0)
    with path.open("r+b") as f:
        f.seek(160000)
        f.write(b"b")
    os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
    assert path.stat().st_size==st.st_size and path.stat().st_mtime_ns==st.st_mtime_ns
    monkeypatch.setattr(picker,"full_frame",lambda *a:pytest.fail("decoded replaced media"))
    with pytest.raises(ValueError,match="更换"):
        picker.event_document(path,proposed,project_id="episode",film_id="segment")
