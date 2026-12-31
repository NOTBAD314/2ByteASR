"""Differentiate consequences from forecasts, repeated props and unanswered questions."""
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights
from twobyteasr.studio.highlight_links import event_trace, source_ranges


def analyze(tmp_path,lines):
    p = SubtitleProject(media=StudioMedia(path=str(tmp_path/"text.mp4"),duration_ms=lines[-1][0]+3500),
                        speakers=[StudioSpeaker(x,x) for x in "ABC"],
                        cues=[StudioCue(str(i),at,at+2100,text,actor) for i,(at,actor,text) in enumerate(lines)])
    p.validate()
    raw=[(c.id,c.start_ms,c.end_ms,c.text) for c in p.cues]
    resp=analyze_highlights(p,mode="local",runtime_settings={})
    assert raw==[(c.id,c.start_ms,c.end_ms,c.text) for c in p.cues]
    return [c for c in resp["candidates"] if c.clip_range]


def distant(pre,trigger,payoff,reaction):
    return [(1100,"A",pre),*[(8800+i*6800,"B","这个房间还有另一扇窗户。") for i in range(97)],
            (853100,"B",trigger),(855800,"C",payoff),(858400,"A",reaction)]


@pytest.mark.parametrize("lines",[
    ("只要碰到墨水，就得给钢笔换个笔尖。","我的衣服被墨水染黑了！",
     "钢笔把笔尖送给了我的袖子。","难怪我能签字了。"),
    ("我们说好丢了手表的人要负责敲钟。","手表呢？",
     "现在整座城都在等你敲钟！","我拿勺子敲行吗？"),
    ("我保证这台冰箱能收下整桌火锅。","冰箱怎么关不上啦？",
     "火锅已经把门给撑掉了。","那就让它进来取暖吧。"),
])
def test_an_implicit_consequence_can_refer_to_a_second_prop(tmp_path,lines):
    picked=analyze(tmp_path,distant(*lines))
    row,=[x for x in picked if len(source_ranges(x))==2]
    assert source_ranges(row)==((1100,3200),(853100,860500))
    assert row.key_moment_ms==855800
    assert event_trace(row)["speaker_turns"]>=2
    assert "回收" in row.clip_reason


@pytest.mark.parametrize("lines",[
    ("只要碰到墨水，就得给钢笔换个笔尖。","墨水在抽屉里。","钢笔在桌上。","请按顺序登记。"),
    ("我保证今天准时归还帐篷。","你说过要买帐篷？","外面的帐篷还在售卖。","我先去付款。"),
    ("如果错过班车，必须找到值班经理。","车库门开了！","你觉得午饭要去哪吃？","我想吃面。"),
])
def test_shared_props_without_a_consequence_do_not_recall_an_old_rule(tmp_path,lines):
    assert not any(len(source_ranges(c))==2 for c in analyze(tmp_path,distant(*lines)))


def test_forecast_is_not_the_turn_when_a_later_line_resolves_it(tmp_path):
    c,=analyze(tmp_path,[(1200,"A","比一比谁能走得更远。"),(3600,"B","这次我肯定能赢。"),
                        (6000,"C","结果你的背包比你先到山顶。"),(8400,"B","我还在等缆车。")])
    assert c.key_moment_ms==6000 and c.clip_range==(1200,10500)


def test_challenge_in_declarative_form_outlives_the_reply(tmp_path):
    c,=analyze(tmp_path,[(1200,"C","我们来比谁先跑到山顶。"),(3900,"A","我坐车就好了。"),
                        (6500,"B","结果司机跑得比你还快。"),(9200,"C","他是来参赛的。")])
    assert c.key_moment_ms==6500 and c.clip_range==(1200,11300)


def test_dual_turn_story_preserves_both_beats_and_exposes_first_as_key(tmp_path):
    picked=analyze(tmp_path,[(1500,"A","我以为只剩一层台阶。"),(3900,"B","结果后面还有九层。"),
                            (6300,"C","我以为再走几步就能休息。"),(8500,"A","结果终点有一架电梯。"),
                            (10800,"B","它只负责下楼。")])
    c,=picked
    assert c.key_moment_ms==3900 and c.clip_range==(1500,12900)
    assert [r["role"] for r in c.evidence if r["kind"]=="subtitle"]==["前因","反转","铺垫","反转","反应"]


def test_empty_provider_does_not_authorize_edges_but_keep_a_known_complete_turn(tmp_path,monkeypatch):
    from twobyteasr.studio import studio_highlight_analyzer as api
    class Empty:
        def complete(self,*a,**kwargs):
            return "  "
    monkeypatch.setattr(api,"provider_for_stage",lambda *a,**kw:Empty())
    base=[StudioCue("one",22000,24000,"我们以为比赛要结束了。"),
          StudioCue("two",24700,26900,"结果计时器坏了。"),
          StudioCue("three",27400,29200,"那今天就不用下班了。")]
    def score(rows):
        project=SubtitleProject(media=StudioMedia(str(tmp_path/"q.mp4"),duration_ms=70000),cues=rows)
        return api.analyze_highlights(project,mode="subtitles",post=lambda:None,runtime_settings={})
    unsafe=score(base)
    assert unsafe["llm_status"]=="local_fallback" and unsafe["candidates"]
    assert all(not c.clip_range and not c.key_moment_ref and not c.boundary_refs for c in unsafe["candidates"])
    grounded=score([StudioCue("earlier",2000,4000,"走到门口。"), *base,
                    StudioCue("later",50000,52000,"我们继续吧。")])
    assert grounded["llm_status"]=="local_fallback"
    assert any(c.clip_range==(22000,29200) for c in grounded["candidates"])


def test_real_tool_choice_then_empty_suggestions_and_settings_toggle(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    app=QApplication.instance() or QApplication([])
    panel=HighlightAssistantPanel(deferred=True)
    panel.resize(420,900)
    p=SubtitleProject(media=StudioMedia(str(tmp_path/"view.mkv"),duration_ms=30000),
                      cues=[StudioCue("start",0,2100,"我们一起出发吧。")])
    p.validate()
    try:
        panel.set_project_status(p)
        panel.show()
        app.processEvents()
        assert panel.rough_tab_button.isChecked()
        panel.clips_tab_button.click()
        app.processEvents()
        assert panel.candidates_body.isVisible() and panel.candidates_empty.isVisible()
        assert panel.config_body.isVisible()
        seq=sequence_of(p)
        seq.clip_candidates=analyze_highlights(SubtitleProject(media=p.media,cues=[
            StudioCue("a",3000,5100,"我以为大家在这里看演出。"),
            StudioCue("b",5400,7500,"结果我是表演嘉宾。"),
            StudioCue("c",7900,9500,"我什么都没准备啊！")]),mode="local",runtime_settings={})["candidates"]
        assert len(seq.clip_candidates)==1
        panel.set_project_status(p)
        app.processEvents()
        assert panel.results.count()==1 and panel.results.isVisible() and not panel.candidates_empty.isVisible()
        assert not panel.config_body.isVisible() and panel.active_stage()=="candidates"
        panel.set_project_status(p)
        assert not panel.config_body.isVisible()
        for visible in (True,False):
            panel.config_toggle.click()
            app.processEvents()
            assert panel.config_body.isVisible()==visible and panel.results.isVisible()
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
