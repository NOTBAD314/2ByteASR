"""Repeated common subjects must not absorb a quiet return inside uninterrupted dialogue."""
from twobyteasr.projects.studio_project import StudioCue,StudioSpeaker,StudioMedia,SubtitleProject
from twobyteasr.studio.highlight_links import event_trace,source_ranges
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights


def stream(tmp_path, prelude, result, *, owner="A", context="", withdrawal="", answer=""):
    lines=[(a,"ABC"[n%3],"穿过另一道门。") for n,a in enumerate(range(0,900000,1800))]
    lines[31]=(lines[31][0],"A",prelude)
    if withdrawal:
        lines[240]=(lines[240][0],"A",withdrawal)
    if context:
        lines[399]=(lines[399][0],"B",context)
    for i,(voice,text) in enumerate(zip(("C","B",owner),result),400):
        lines[i]=(lines[i][0],voice,text)
    if answer:
        lines[403]=(lines[403][0],"B",answer)
    project=SubtitleProject(speakers=[StudioSpeaker(x,x) for x in "ABC"],
                media=StudioMedia(str(tmp_path/"none.mkv"),duration_ms=900000),
                cues=[StudioCue(str(i),t,t+1520,s,who) for i,(t,who,s) in enumerate(lines)])
    project.validate()
    recs=analyze_highlights(project,mode="local",runtime_settings={})["candidates"]
    return [c for c in recs if len(source_ranges(c))>1]


def test_dense_exchange_retrieves_the_prop_and_preserves_just_the_response(tmp_path):
    echo=("手电筒熄灭了。","怎么连影子都躲到墙角去了？","我让它去找电池啊。")
    rows=stream(tmp_path,"我保证这支手电筒能一直亮到天明。",echo)
    card,=rows
    assert source_ranges(card)==((55800,57320),(720000,725120))
    assert card.key_moment_ms==721800
    assert [r["text"] for r in card.evidence if r.get("role")][1:]==list(echo)
    assert "手电筒" in event_trace(card)["relation"]


def test_dense_state_change_with_a_recanted_cause_or_different_subject_is_not_a_link(tmp_path):
    echo=("手电筒熄灭了。","怎么连影子都躲到墙角去了？","我让它去找电池啊。")
    assert not stream(tmp_path,"我保证这支手电筒能一直亮到天明。",echo,withdrawal="手电筒的约定作废。")
    assert not stream(tmp_path,"我保证这支手枪能一直用到天明。",echo)


def test_a_nearby_topic_switch_is_not_part_of_a_return(tmp_path):
    echo=("自行车爆胎了。","为什么整条路都在放气？","这气球太大了。")
    row,=stream(tmp_path,"如果自行车坏了，修理费算我的。",echo,
                context="楼上的门已经锁好。",answer="我们去楼上。")
    assert source_ranges(row)==((55800,57320),(720000,725120))
    assert [r["text"] for r in row.evidence if r.get("role")][1:]==list(echo)


def test_dense_ordinary_checkin_after_an_earlier_plan_stays_out(tmp_path):
    echo=("手电筒准备好了。","要给你带上吗？","我先看一下背包。")
    assert not stream(tmp_path,"要是这条路上没灯，就用手电筒。",echo)
