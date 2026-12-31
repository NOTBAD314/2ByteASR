"""Product-level counterexamples with source clocks, unrelated turns and no network."""
import json

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import studio_highlight_analyzer as analyzer


def recording(rows, path="missing-local.mkv"):
    cues = [StudioCue(str(n), ms, ms + 1830, text, actor) for n, (ms, actor, text) in enumerate(rows)]
    p = SubtitleProject(
        media=StudioMedia(path=str(path), duration_ms=cues[-1].end_ms + 2500),
        speakers=[StudioSpeaker(k, k) for k in ("A", "B", "C")],
        cues=cues,
    )
    p.validate()
    return p


def local(p, **kwargs):
    return analyzer.analyze_highlights(p, mode="local", runtime_settings={}, **kwargs)


def test_trace_distant_bet_and_response_without_the_intervening_walk(monkeypatch):
    from twobyteasr.studio import highlight_acoustics
    monkeypatch.setattr(analyzer, "provider_for_stage", lambda *a, **kw: pytest.fail("must stay local"))
    p = recording([
        (1200, "A", "咱们打赌，谁摔碎花瓶谁就要穿裙子。"),
        *[(6000 + 4400*i, "B", "往西边绕一点。") for i in range(100)],
        (650000, "C", "还记得那个花瓶吗？"),
        (652200, "B", "结果我把花瓶摔碎了！"),
        (654600, "A", "来，你的裙子我早就准备好了。"),
    ])
    original = [(c.start_ms, c.text) for c in p.cues]
    before = local(p)
    cuts = [c for c in before["candidates"] if c.clip_range]
    assert cuts and cuts[0].clip_range == (650000, 656430)
    c = cuts[0]
    assert c.key_moment_ms == 652200
    assert "花瓶" in c.clip_reason and "回收" in c.clip_reason
    assert [(v.start_ms, v.text) for v in p.cues] == original
    from twobyteasr.studio.highlight_links import source_ranges, event_trace
    assert source_ranges(c) == ((1200,3030), (650000,656430))
    assert event_trace(c)["speaker_turns"] >= 2
    assert not c.user_adjusted and not c.user_confirmed
    assert not any(r["text"] == "往西边绕一点。" for r in c.evidence)
    assert c.to_dict() == type(c).from_dict(json.loads(json.dumps(c.to_dict()))).to_dict()
    assert "降级" in before["signal_summary"]
    assert not before["signals"]["modalities"]["emotion"]["used"]
    assert not before["signals"]["modalities"]["video"]["used"]
    assert not before["signals"]["modalities"]["audio"]["used"]
    monkeypatch.setattr(highlight_acoustics, "review", lambda *a: (_ for _ in ()).throw(OSError("fake")))
    assert local(p)["candidates"][0].clip_range == c.clip_range


def test_short_isolated_setup_later_payoff_and_speaker_reply():
    p = recording([(300, "A", "谁碰响风铃就请全队吃甜点。"),
                   (18190, "C", "别紧张，小心点走。"),
                   (39730, "B", "结果风铃被我撞响了。"),
                   (41900, "A", "那就每个人两份。")])
    row, = [c for c in local(p)["candidates"] if c.clip_range]
    assert row.clip_range == (300, 43730)
    assert row.key_moment_ms == 39730 and len(row.boundary_refs) == 2
    assert "回收" in row.clip_reason
    assert all(r["source_path"] == p.media.path for r in row.evidence)
    assert not [c for c in local(p,max_seconds=3)["candidates"] if c.clip_range]


def test_preserve_first_question_and_last_reply():
    p = recording([(3000,"C","这次的挑战是谁敢第一个上台？"),(5240,"A","我肯定第一个上去。"),
                   (7670,"B","结果你的影子抢先上台了。"),(9820,"C","那把奖状发给影子。")])
    c, = [c for c in local(p)["candidates"] if c.clip_range]
    assert c.clip_range == (3000,11650) and c.key_moment_ms == 7670


@pytest.mark.parametrize("turns", [
    ("我以为报告放在邮箱里。","结果报告放在共享盘。","把地址记一下。"),
    ("这本书在书柜上面。","收到。","我去拿。"),
    ("只要再等一下就知道了。","最后一个悬念。","我们先休息。"),
    ("我以为车站在东边。","结果车站在西边。"),
    ("雨伞是防水的。","雨靴不是防水的。","今天先看看价格。"),
])
def test_abstain_from_routine_or_unresolved_turns(turns):
    p = recording([(3200+i*2200, "ABC"[i],t) for i,t in enumerate(turns)])
    assert not [c for c in local(p)["candidates"] if c.clip_range]


def test_partial_decode_must_explain_which_window_supported_ranking(monkeypatch):
    from twobyteasr.studio import highlight_acoustics as audio
    p = recording([(0,"A","猎人在寻找狐狸。"),(2200,"B","狐狸在寻找猎人。"),(4510,"C","他俩都跟丢了。"),
                   (37000,"A","粉丝在拍摄演员。"),(39200,"B","演员在拍摄粉丝。"),(41700,"C","镜头全对反了。")])
    def probe(*a):
        return {4:dict(start=39200, end=41030, event="笑声", emotion="开心", pattern="")}, dict(
            selected=6,checked=1,model="已分析 1 窗",note="部分声音窗口无法读取")
    monkeypatch.setattr(audio,"review",probe)
    res = local(p)
    cuts = [c for c in res["candidates"] if c.clip_range]
    assert len(cuts)==2 and cuts[0].key_moment_ms==39200
    assert "笑声" in cuts[0].clip_reason and "笑声" not in cuts[1].clip_reason
    assert res["signals"]["modalities"]["audio"]["state"] == "partial"
    assert res["signals"]["modalities"]["emotion"]["used"] == 1
    monkeypatch.setattr(audio,"review",lambda *a: ({},dict(checked=0,selected=6,model="未运行",note="声音不可用")))
    broken = local(p)
    cuts2 = [c for c in broken["candidates"] if c.clip_range]
    assert len(cuts2)==2 and cuts2[0].key_moment_ms==2200
    assert not broken["signals"]["modalities"]["laughter"]["used"]
    assert cuts[0].score > cuts2[1].score


def test_wrong_topic_not_linked_across_distant_same_word():
    p = recording([(0,"A","如果银色列车迟到，我们就退票。"),
                   (25000,"C","慢慢往左边走。"), (813000,"B","银色的水壶怎么不见了？"),
                   (815100,"A","原来水壶被藏在帽子里。"),(817550,"C","怪不得脑袋热乎乎的。")])
    from twobyteasr.studio.highlight_links import source_ranges
    assert all(source_ranges(c)[0][0] >= 813000 for c in local(p)["candidates"] if c.clip_range)


def test_question_pays_off_the_rule_in_the_response_not_in_a_turn_keyword():
    p=recording([(1300,"B","每讲一个笑话，气球就要变大一点。"),
                 (17500,"C","先看看还有多少地方。"),
                 (33400,"A","为什么我现在走不动了？"),
                 (35700,"C","你刚才又讲了一个。")])
    c,=[c for c in local(p)["candidates"] if c.clip_range]
    assert c.clip_range==(1300,37530) and c.key_moment_ms==33400


def test_intervening_warning_does_not_replace_the_commitment_and_ambient_remark_is_not_the_key():
    p=recording([(0,"A","打赌谁踢中球门就请客。"),
                 (10300,"B","先别动，等一等。"),
                 (26900,"C","结果球门自己倒了。"),
                 (29100,"A","这次算谁请客？")])
    c,=[c for c in local(p)["candidates"] if c.clip_range]
    assert c.clip_range==(0,30930)
    other=recording([(1000,"C","这张邀请函只能用一次，别弄坏了。"),
                     (30700,"B","外面风好大。"),
                     (32900,"A","邀请函已经飞到邻居家里了。"),
                     (35100,"B","那就让他来参加吧。")])
    c,=[c for c in local(other)["candidates"] if c.clip_range]
    assert c.key_moment_ms==32900 and c.clip_range==(1000,36930)


def test_separate_subjects_do_not_create_a_link_just_because_a_promise_precedes_a_turn():
    p=recording([(0,"A","我保证以后一定按时还书。"),
                 (12200,"B","看前面那栋楼。"),
                 (25800,"C","我以为公园要下雨了。"),
                 (28100,"B","结果公园出了大太阳。"),
                 (30200,"A","怪不得有人在晒被子。")])
    from twobyteasr.studio.highlight_links import source_ranges
    cuts=[c for c in local(p)["candidates"] if c.clip_range]
    assert cuts and all(source_ranges(c)[0][0]>=25800 for c in cuts)
