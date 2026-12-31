"""Explicit kept choices and reversible memory must not cost the setup or answer."""
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.glossary.creator_memory import Choice, CreatorMemory, Outdated
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
from twobyteasr.studio import creator_review, highlight_taste
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def fixture():
    p=SubtitleProject(project_id="fixture",media=StudioMedia(path="demo-local.mp4",duration_ms=70000),cues=[
        StudioCue(str(i),5000+i*2600,7100+i*2600,line) for i,line in enumerate(
            ("我以为山顶会有宝藏。","结果山顶只有欠条。","还得自己付利息。"))])
    p.validate()
    c,=analyze_highlights(p,mode="local",runtime_settings={})["candidates"]
    return p,c


def pref(verb, project="source", n=0):
    return Choice("highlight","dialogue",verb, project, f"explicit-{n}","series","group")


def test_guard_story_and_allow_repeated_consistent_silence():
    _,c=fixture()
    fixed=c.to_dict()
    assert c.clip_range==(5000,12300)
    for setting in ("trim:1:1","trim:4500:2500","short","long","tail"):
        rows,notes=highlight_taste.project_choices([c],[pref(setting)])
        assert rows[0].clip_range==c.clip_range
        assert "保留完整" in notes[c.id]
    rows,_=highlight_taste.project_choices([c],[pref("trim:5000:1","one"),pref("trim:4200:1","two")])
    assert rows[0].clip_range==(4250,12300)
    assert c.to_dict()==fixed
    for kind in ("accepted","ignored"):
        protected=replace(c,status=kind)
        assert highlight_taste.project_choices([protected],[pref("short")])==([protected],{})


def test_keep_is_an_explicit_action_not_exposure(tmp_path):
    project,c=fixture()
    db=CreatorMemory(tmp_path)
    assert not highlight_taste.offer(project,c,"keep","")
    item=highlight_taste.offer(project,replace(c,status="accepted"),"keep","")
    assert item.source=="dialogue" and item.target=="accept"
    assert not db.record(item,origin="manual_highlight",decision="remember")
    db.set_enabled(True)
    assert not db.record(item,origin="preview",decision="remember")
    assert not db.record(item,origin="manual_highlight",decision="once")
    assert not db.highlight_choices(project)
    key=db.record(item,origin="manual_highlight",decision="remember")
    assert db.highlight_choices(project)==(item,)
    db.set_enabled(False)
    assert not db.highlight_choices(project)
    assert db.forget(key) and not db.inventory()


def test_near_ties_only_and_no_click_amplification():
    _,c=fixture()
    high=replace(c,id="high",category="story",score=.91)
    med=replace(c,id="med",category="clutch",score=.765)
    near=replace(c,id="near",category="reaction",score=.756)
    low=replace(c,id="low",score=.55)
    original=[high,med,near,low]
    many=[pref("accept",n=i) for i in range(120)]
    assert highlight_taste.project_choices(original,many)[0]==original
    choose=replace(pref("accept"),source="reaction")
    rows,_=highlight_taste.project_choices(original,[choose])
    assert rows==[high,near,med,low]
    reverse=replace(choose,project="opposed",target="dislike")
    rows,_=highlight_taste.project_choices(original,[choose,reverse])
    assert rows==original
    assert highlight_taste.project_choices(original,[replace(choose,kind="cut",target="keep")])[0][1]==near


def test_clear_only_seen_highlights_atomic_and_disabled(tmp_path):
    db=CreatorMemory(tmp_path)
    db.set_enabled(True)
    project,c=fixture()
    style=Choice("style","字幕样式","简洁",project.project_id,"style-choice")
    style_key=db.record(style,origin="manual_style",decision="remember")
    assert style_key
    first=db.record(highlight_taste.offer(project,c,"accept",""),origin="manual_highlight",decision="remember")
    second=db.record(highlight_taste.offer(project,c,"dislike",""),origin="manual_highlight",decision="remember")
    assert not db.clear_highlights((first,second))
    with pytest.raises(Outdated):
        db.clear_highlights((first,),confirmed=True)
    assert len(db.inventory())==3
    db.set_enabled(False)
    assert db.clear_highlights((first,second),confirmed=True)==2
    assert list(db.inventory())==[(style_key,style)]
    assert not db.enabled


def test_kept_sample_review_clear_and_no_project_write(tmp_path,monkeypatch):
    app=QApplication.instance() or QApplication([])
    db=CreatorMemory(tmp_path)
    db.set_enabled(True)
    monkeypatch.setattr(creator_review,"storage",lambda:db)
    p,c=fixture()
    c.status="accepted"
    sequence_of(p).clip_candidates=[c]
    snapshot=c.to_dict()
    parent=QWidget()
    panel=HighlightAssistantPanel(parent)
    panel.set_project_status(p)
    card=panel.results.itemWidget(panel.results.item(0))
    card.keep_action.trigger()
    review=panel.creator_review
    assert not db.inventory() and review.remember.isEnabled()
    review.remember.click()
    assert db.highlight_choices(p)[0].target=="accept"
    review.manage.click()
    review.clear_preference.click()
    assert db.inventory()
    review.clear_preference.click()
    assert not db.inventory()
    assert sequence_of(p).clip_candidates[0].to_dict()==snapshot
    review.close()
    parent.close()
    parent.deleteLater()
    app.processEvents()


def test_real_event_types_series_fallback_and_specific_countervote(tmp_path):
    p,c=fixture()
    series="group"
    db=CreatorMemory(tmp_path)
    db.set_enabled(True)
    db.bind_series(p,series)
    event=replace(c,id="other",evidence=[dict(r) for r in c.evidence])
    core=next(r for r in event.evidence if r["id"]==event.key_moment_ref)
    core["event_link"] = dict(core["event_link"],setup_ref=event.boundary_refs[0])
    assert highlight_taste.topic(event)=="story"
    assert highlight_taste.topic(c)=="dialogue"
    for k,preferred in enumerate((c,event)):
        db.bind_series(p,series)
        key=db.record(highlight_taste.offer(p,preferred,"accept",series),
                      origin="manual_highlight",decision="remember")
        opposite = c if k else event
        second=db.record(highlight_taste.offer(p,opposite,"dislike",series),
                         origin="manual_highlight",decision="remember")
        ranking,_=highlight_taste.project_choices([c,event],db.highlight_choices(p))
        assert ranking[0].id==preferred.id
        assert db.forget(key) and db.forget(second)
        assert highlight_taste.project_choices([c,event],db.highlight_choices(p))==([c,event],{})
    _,why=highlight_taste.project_choices([event],[pref("accept")])
    assert "优先" in why[event.id]


def test_legacy_cards_protect_referenced_reply_and_do_not_jump_many_slots():
    _,c=fixture()
    legacy=replace(c,evidence=[{k:v for k,v in e.items() if k not in ("event_link","role")}
                               for e in c.evidence])
    projected,_=highlight_taste.project_choices([legacy],[pref("trim:1:0")])
    assert projected[0].clip_range==legacy.clip_range
    long=[replace(legacy,id=str(i),category="story",score=.99-i*.01) for i in range(12)]
    long.append(replace(legacy,id="low",score=.48))
    assert highlight_taste.project_choices(long,[pref("accept")])[0]==long
    close=[replace(item,score=.81) for item in long]
    out,_=highlight_taste.project_choices(close,[pref("accept")])
    assert out[-3].id=="low"


def test_shorter_examples_favor_concise_complete_event_without_cutting_setup():
    from copy import deepcopy
    from twobyteasr.studio.highlight_links import event_trace
    _,brief=fixture()
    longer=deepcopy(brief)
    longer.id="extended-opening"
    longer.source_in_ms-=3000
    event_trace(longer)["required"]=list(longer.clip_range)
    longer.evidence.insert(0,dict(kind="subtitle",id="question",start_ms=2100,end_ms=4100,text="奖金是什么？"))
    original=[longer,brief]
    for_times=[pref("trim:2200:2400","one"),pref("trim:2300:2200","two")]
    projected,notes=highlight_taste.project_choices(original,for_times)
    assert projected==[brief,longer] and "节奏" in notes[brief.id]
    assert all(q.clip_range==base.clip_range for q,base in zip(projected,[brief,longer]))
    against=[for_times[0],pref("trim:12600:12000","three")]
    result,notes=highlight_taste.project_choices(original,against)
    assert result==original and "分歧" in notes[brief.id]
