from types import SimpleNamespace

import pytest

from twobyteasr.caption_design import vision_review as vr


def job(prompt):
    return SimpleNamespace(context=dict(subject=prompt,layers=[]))


MASK = dict(version=1,aspect=1.0,cells="e"*768)
ALT = dict(version=1,aspect=10.,cells="e"*768)


@pytest.mark.parametrize("prompt", ["幻境风格", "幻境风格，不要保留构图", "幻境风格，保留字体", "幻境风格，保持原构图但换个方向重做"])
def test_an_alike_draft_is_known_and_still_kept(tmp_path, prompt):
    assert vr._remember(tmp_path,job("幻境风格"),MASK)
    ordinary=job(prompt)
    vr.prepare_history(tmp_path,ordinary,single=True)
    assert ordinary.peers == [MASK]
    assert vr._remember(tmp_path,ordinary,MASK)
    assert len(vr._fingerprints(tmp_path))==1


@pytest.mark.parametrize("topic", ["幻境风格","东方水墨剑意"])
def test_the_latest_drawing_of_the_topic_is_set_aside_when_it_is_to_stay(tmp_path, topic):
    assert vr._remember(tmp_path,job(topic),ALT)
    assert vr._remember(tmp_path,job(topic),MASK)
    first=job(topic+"，保留原构图，只精修光影")
    many=job(first.context["subject"])
    vr.prepare_history(tmp_path,many,single=False)
    assert len(many.peers)==2
    vr.prepare_history(tmp_path,first,single=True)
    assert first.peers==[ALT]
    assert vr._remember(tmp_path,first,ALT) and vr._remember(tmp_path,first,MASK)
    assert len(vr._fingerprints(tmp_path))==2
