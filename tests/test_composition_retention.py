from types import SimpleNamespace

import pytest

from twobyteasr.caption_design import vision_review as vr


def job(prompt):
    return SimpleNamespace(context=dict(subject=prompt,layers=[]))


MASK = dict(version=1,aspect=1.0,cells="e"*768)
ALT = dict(version=1,aspect=10.,cells="e"*768)


@pytest.mark.parametrize("prompt", ["幻境风格", "幻境风格，不要保留构图", "幻境风格，保留字体", "幻境风格，保持原构图但换个方向重做"])
def test_unrequested_retention_still_rejects_same_shape(tmp_path, prompt):
    assert vr._remember(tmp_path,job("幻境风格"),MASK)
    ordinary=job(prompt)
    vr.prepare_history(tmp_path,ordinary,single=True)
    assert ordinary.peers == [MASK]
    assert not vr._remember(tmp_path,ordinary,MASK)


@pytest.mark.parametrize("topic", ["幻境风格","东方水墨剑意"])
def test_only_latest_same_topic_can_be_retained(tmp_path, topic):
    assert vr._remember(tmp_path,job(topic),ALT)
    assert vr._remember(tmp_path,job(topic),MASK)
    first=job(topic+"，保留原构图，只精修光影")
    sibling=job(first.context["subject"])
    many=job(first.context["subject"])
    vr.prepare_history(tmp_path,many,single=False)
    assert len(many.peers)==2
    for current in (first,sibling):
        vr.prepare_history(tmp_path,current,single=True)
        assert current.peers==[ALT]
    assert not vr._remember(tmp_path,first,ALT)
    assert vr._remember(tmp_path,first,MASK)
    assert not vr._remember(tmp_path,sibling,MASK)
    assert not vr._remember(tmp_path,job(topic),MASK)
    assert len(vr._fingerprints(tmp_path))==2
