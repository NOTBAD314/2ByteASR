"""Distant conditional events, recantations, state changes and misleading echoes."""
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio.highlight_links import event_trace, source_ranges
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights


def _recording(tmp_path, opening, action, consequence, reaction, *, repair="", suffix=""):
    utterances=[(1000,"A",opening)]
    for i in range(55):
        utterances.append((20500+6400*i,"B","跟我往里面走走看。"))
    if repair:
        utterances.append((393000,"A",repair))
    utterances.extend([(442000,"B",action),(444600,"C",consequence),(447200,"A",reaction)])
    if suffix:
        utterances.append((449800,"B",suffix))
    p=SubtitleProject(media=StudioMedia(str(tmp_path/"unavailable.mp4"),duration_ms=470000),
        speakers=[StudioSpeaker(c,c) for c in "ABC"],
        cues=[StudioCue(str(i),a,a+2000,t,s) for i,(a,s,t) in enumerate(utterances)])
    p.validate()
    rows=analyze_highlights(p,mode="local",runtime_settings={})["candidates"]
    return [c for c in rows if c.clip_range]


@pytest.mark.parametrize("lines",[
    ("如果打字机开始冒烟就按下红色开关。","打字机起火了。",
     "为什么大家都拿着棉花糖过来？","它现在是烧烤炉了。"),
    ("谁忘记带雨伞谁就去门口排队。","你的雨伞掉了。",
     "整条街的人都在我前面。","那就等到天晴吧。"),
    ("我們約好不許打開這個寶箱。","還記得那個寶箱嗎？",
     "結果寶箱把我關在裡面了。","我該怎麼拿鑰匙啊？"),
    ("如果碰响警报器就得负责叫醒门卫。","刚才谁碰了警报器？",
     "现在整座城都被吵醒了！","只有他还在打呼噜。"),
    ("我答应下次不会再把鱼缸打碎。","鱼缸裂开了。",
     "怎么连鱼都比你会游泳？","先把我捞起来啊。"),
    ("誰先弄丟麥克筆誰就得用手畫。","你把麥克筆弄丟了。",
     "為什麼你的鼻子也沾滿了顏料？","這個顏色真難洗。"),
])
def test_distance_preserves_cause_realized_action_and_reply(tmp_path,lines):
    rows=_recording(tmp_path,*lines)
    linked=[q for q in rows if len(source_ranges(q))==2]
    assert len(linked)==1
    card=linked[0]
    assert source_ranges(card)==((1000,3000),(442000,449200))
    assert [q["text"] for q in card.evidence if q.get("role")]==list(lines)
    assert card.key_moment_ms==444600
    assert event_trace(card)["relation"] and "回收" in card.clip_reason
    assert event_trace(card)["speaker_turns"]>=2


@pytest.mark.parametrize("lines",[
    ("如果热水瓶碎了你就得交押金。","热水瓶已经送到。",
     "我去办公室存放。","小心脚下。"),
    ("谁把胶卷拿走谁就负责拍照。","胶卷放到门口了。","我现在要去签字。","顺便把地址写上。"),
    ("如果电吉他坏了，我们就改成合唱。","电吉他到了吗？",
     "明天会不会有人教我？","等下次见面再说。"),
    ("谁先丢掉蓝色手套就要穿袜子。","蓝色水桶倒了。",
     "怎么连拖把都变了颜色？","快点找人来打扫。"),
    ("如果地毯脏了，所有人都要负责洗。","书包落在地铁上了。",
     "怎么找不回来了？","你去问问司机吧。"),
    ("我保证这颗树苗明天就会长大。","树苗在哪儿？","树苗还在。","明天再来看看吧。"),
])
def test_remark_forecast_or_attribute_does_not_activate_a_rule(tmp_path,lines):
    rows=_recording(tmp_path,*lines)
    assert not any(len(source_ranges(q))>1 for q in rows)


def test_cancelled_rule_is_not_a_setup_or_orphaned_highlight(tmp_path):
    lines=("我从来没承诺找到相册就送给你。","还记得那本相册吗？","结果相册找到了。","先交给管理员吧。")
    assert not _recording(tmp_path,*lines)
    active=("只要找到相册我就得送给你。",*lines[1:])
    assert any(len(source_ranges(q))==2 for q in _recording(tmp_path,*active))
    assert not _recording(tmp_path,*active,repair="我撤回关于相册的承诺。")


def test_a_new_decision_after_an_explicit_retraction_can_still_pay_off(tmp_path):
    rows=_recording(tmp_path,"我从没说过谁捡到鼠标谁请客。","还记得门口的鼠标吗？",
                    "结果鼠标在你手里！","我们先去订餐吧。",repair="现在约好谁找到鼠标谁负责订餐。")
    card,=[q for q in rows if len(source_ranges(q))==2]
    assert source_ranges(card)[0]==(393000,395000)


def test_distinct_roles_do_not_substitute_for_a_completed_state_change(tmp_path):
    rows=_recording(tmp_path,"说好红旗落地我就接班。","这面红旗有点脏。","为什么它还在这里？","没轮到你吧。")
    assert not any(len(source_ranges(c))==2 for c in rows)


def test_an_isolated_count_correction_is_not_a_payoff(tmp_path):
    rows=_recording(tmp_path,"我保证行程不变。","我以为应该买两份。",
                    "结果是三份。","我们每人领一份。")
    assert not rows
