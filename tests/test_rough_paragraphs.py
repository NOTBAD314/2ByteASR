import json

from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject
from twobyteasr.studio.ai_rough_cut import analyze_cues_with_ai, merge_analysis_result, plan_project_rough_cut, change_selection
from twobyteasr.studio.rough_cut_timeline import INTERVALS, candidates, capture
from twobyteasr.studio.rough_paragraphs import groups, parse, model_settings
from twobyteasr.studio import cut_list
from twobyteasr.studio.cut_panel import CutPanel
from twobyteasr.studio.studio_autocut import rough_cut_apply_command


def project(n=7):
    texts=["让我看看角色","在哪里来着","等一下","不是这个","继续寻找","找到了","卧槽好可爱"]
    p=SubtitleProject(StudioMedia("sample.mp4",duration_ms=2000*n),cues=[
        StudioCue(str(i),i*2000,(i+1)*2000,texts[i] if n==7 else "翻菜单") for i in range(n)])
    p.validate()
    return p


def answer(p,action="keep",ranges=None):
    return dict(p=p,action=action,ranges=ranges or [],confidence=.94,reason="压缩查找过程")


def test_dynamic_boundaries_and_strict_local_ids():
    rows=candidates(capture(project()))
    assert list(groups(rows,(8000,)))==[(0,4),(4,7)]
    good=answer("P1","middle",[[2,3]])
    for ranges in ([[0,1]],[[2,5]],[[1,2],[2,3]],[[True,3]],[[3,2]],[[1,4]]):
        received,errors=parse({"paragraphs":[dict(good,ranges=ranges),answer("P5")]},[(0,4),(4,7)])
        assert list(received)==[(4,7)] and errors=={(0,4):"parse_error"}
    assert not parse({"paragraphs":[good,good]},[(0,4)])[0]
    assert not parse({"paragraphs":[dict(good,start_ms=42)]},[(0,4)])[0]


def test_group_review_is_opt_in_one_command_and_reaction_survives():
    app=QApplication.instance() or QApplication([])
    p=project()
    def provider(msg):
        part=json.loads(msg[-1]["content"])["paragraphs"]
        return {"paragraphs":[answer(x["p"],"middle",[[2,5]]) if x["p"]=="P1"
                              else answer(x["p"]) for x in part]}
    result=analyze_cues_with_ai(p,provider=provider,paragraph_mode=True)
    assert result.ok and set(result.suggestions)=={"1","2","3","4"}
    merge_analysis_result(p,result)
    assert not plan_project_rough_cut(p).cut_ranges
    panel=CutPanel()
    panel.set_project(p)
    panel.show_rows(cut_list.rows_of(p), cut_ms=0)
    rows=panel.list.rows
    assert len(rows)==1 and len(rows[0].members)==4 and not rows[0].cut
    changes=[]
    panel.decided.connect(changes.append)
    panel._row_decided(rows[0], True)
    assert len(changes)==1 and len(changes[0])==4
    cut_list.decide(p, changes[0])
    panel.close()
    plan=plan_project_rough_cut(p)
    assert len(plan.cut_ranges)==1 and plan.cut_ranges[0][1]<=10000
    command=rough_cut_apply_command(p,plan.cut_ranges,cue_ids=plan.marked_cue_ids)
    command.redo()
    assert any("卧槽" in r.text for r in p.cues)
    command.undo()
    assert len(p.cues)==7 and plan_project_rough_cut(p)==plan


def test_failed_and_never_sent_rows_can_retry_without_resending_good_sections():
    p=project(470)
    sent=[]
    def provider(msg):
        rows=json.loads(msg[-1]["content"])["paragraphs"]
        sent.append([x["p"] for x in rows])
        if len(sent)>1:
            raise OSError()
        return {"paragraphs":[answer(x["p"]) for x in rows]}
    res=analyze_cues_with_ai(p,provider=provider,paragraph_mode=True)
    assert len(sent)==3 and res.ok
    records=res.intervals["records"]
    assert {x["status"] for x in records}=={"keep","request_failed","unsent"}
    assert res.intervals["failed"]==sum(x["status"]!="keep" for x in records)
    def repair(msg):
        rows=json.loads(msg[-1]["content"])["paragraphs"]
        assert not set(sent[0]).intersection(x["p"] for x in rows)
        return {"paragraphs":[answer(x["p"]) for x in rows]}
    fixed=analyze_cues_with_ai(p,provider=repair,retry_intervals=res.intervals)
    assert fixed.ok and not fixed.intervals["failed"]
    p.cues[0].text="已编辑"
    assert not analyze_cues_with_ai(p,provider=repair,retry_intervals=res.intervals).ok


def test_host_audio_override_and_nonpersistent_model():
    p=project()
    analysis=dict(mode="host",duration_ms=14000,voices=[],candidates=[],
                  host_evidence=[(2000,4000,"已确认主播发言"),(4000,6000,"疑似主播反应")])
    def provider(msg):
        return {"paragraphs":[answer("P1","middle",[[2,4]])]}
    result=analyze_cues_with_ai(p,provider=provider,paragraph_mode=True,background_ids=["1"],
                               background_enabled=True,pause_analysis=analysis)
    assert not {"1","2"}.intersection(result.suggestions)
    settings={"models":{"ai_service":"deepseek","polish_provider":"deepseek",
                        "provider_profiles":{"deepseek":{"model":"deepseek-flash"}}}}
    new=model_settings(settings,"deepseek-v4-pro")
    assert new["models"]["provider_profiles"]["deepseek"]["model"]=="deepseek-v4-pro"
    assert settings["models"]["provider_profiles"]["deepseek"]["model"]=="deepseek-flash"


def test_reanalysis_clears_old_selected_sentences_and_gap_retry_is_atomic():
    p=project()
    p.cues[2].end_ms-=180
    def provider(msg):
        parts=json.loads(msg[-1]["content"])["paragraphs"]
        return {"paragraphs":[answer(x["p"],"middle",[[2,5]]) if x["p"]=="P1" else answer(x["p"])
                              for x in parts]}
    result=analyze_cues_with_ai(p,provider=provider,paragraph_mode=True)
    merge_analysis_result(p,result)
    prior=p.studio_state[INTERVALS]
    proposed={row["id"]:True for row in prior["records"] if row["decision"]=="remove"}
    change_selection(p,proposed)
    before=plan_project_rough_cut(p)
    assert before.cut_ranges and len(before.cut_ranges)==1
    cached=analyze_cues_with_ai(p,provider=lambda _:1/0,retry_intervals=prior)
    assert cached.ok and not cached.batches_run
    merge_analysis_result(p,cached)
    assert plan_project_rough_cut(p)==before
    def keep(msg):
        return {"paragraphs":[answer(x["p"]) for x in json.loads(msg[-1]["content"])["paragraphs"]]}
    again=analyze_cues_with_ai(p,provider=keep,paragraph_mode=True)
    merge_analysis_result(p,again)
    assert not plan_project_rough_cut(p).cut_ranges
    assert any(g['end_ms']-g['start_ms']==180 for g in p.studio_state[INTERVALS]['gaps'])


def test_cached_ranges_revalidated_and_disjoint_retries_do_not_fake_continuity():
    from twobyteasr.studio.rough_paragraphs import batches
    assert list(batches([(0,4),(8,12)],[])) == [[(0,4)],[(8,12)]]
    p=project()
    calls=[]
    def provider(msg):
        calls.append(msg)
        return {"paragraphs":[answer(x["p"]) for x in json.loads(msg[-1]["content"])["paragraphs"]]}
    res=analyze_cues_with_ai(p,provider=provider,paragraph_mode=True)
    res.intervals["paragraphs"]["P1"]=answer("P1","middle",[[1,10**12]])
    repaired=analyze_cues_with_ai(p,provider=provider,retry_intervals=res.intervals)
    assert repaired.ok and len(calls)==2 and repaired.intervals["paragraphs"]["P1"]["action"]=="keep"
