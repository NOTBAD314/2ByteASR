"""Combinatorial holdout; the seed and actual evaluated queries are logged."""
from dataclasses import replace
import random
import os

from tests.test_recording_intent import sample
from twobyteasr.studio.recording_find import Event, Index
from twobyteasr.studio.recording_find_library import LibrarySources


def test_holdout(tmp_path):
    seed = int(os.getenv("FIND22_SAMPLE_SEED", "99457412"))
    rng = random.Random(seed)
    print("seed", seed)
    path = sample(tmp_path/"sample", "這是一段測試")
    record, = LibrarySources([path])(lambda: False)
    actions = [
        ("窗簾", "關", "拉上", "拉開"), ("鐵閘", "關閉", "合上", "推開"),
        ("木匣", "打開", "掀開", "蓋上"), ("抽屜", "開", "拉開", "合上"),
        ("背包", "拿起", "撿起", "放下"), ("信封", "拿走", "拾起", "丟掉"),
        ("水晶球", "放下", "放回", "拿走"), ("玻璃瓶", "打破", "砸碎", "撿起"),
    ]
    reactions = [("哭泣","掉眼淚"), ("逃跑","轉身就跑"), ("生氣","氣炸"),
                 ("大笑","笑出聲"), ("受驚","嚇壞了"), ("尖叫","驚叫")]
    rng.shuffle(actions)
    index = Index()
    for noun, action, right, wrong in actions:
        effect, reaction = rng.choice(reactions)
        query = action + noun + effect
        good = f"他把{noun}{right}，她立刻{reaction}"
        negatives = [good.replace(right, wrong),good.replace(noun,"雨衣"),
                     good.replace(right,"沒"+right),good.replace(reaction,"沒有"+reaction)]
        texts = negatives + [good]
        rng.shuffle(texts)
        events = tuple(Event("caption", i*1800, i*1800+950, t) for i,t in enumerate(texts))
        index.refresh([replace(record, events=events)])
        found = [h.evidence[0].text for h in index.search(query).hits]
        print(query,good,found)
        assert found == [good]
    for query in ("门关上吓一跳", "把門關上受驚", "門被關上被嚇到", "關門受到驚嚇"):
        events = (Event("caption",100,910,"這扇門怎麼被闔上了，真是嚇壞我了"),)
        index.refresh([replace(record,events=events)])
        print(query, len(index.search(query).hits))
        assert len(index.search(query).hits)==1
    assert index.search("這是一句未知的動作").hits == ()
    for query in ("把門關上嚇到我了", "關了門嚇一跳"):
        assert len(index.search(query).hits) == 1
