"""Publisher text must support every fact. Do not confuse a search result with a verified page."""
from types import SimpleNamespace

import pytest

from twobyteasr.caption_design import official_sources as source
from twobyteasr.caption_design import visual_research as research
from twobyteasr.caption_design import vision_review


@pytest.mark.parametrize('name,public', [
    ('Noita 风格','Noita'), ('《我的世界》风格','Minecraft'),
    ('原神芙宁娜风格','Furina'), ('绝区零（ZZZ）风格','Zenless Zone Zero'),
    ('zzZ style','Zenless Zone Zero'),
])
def test_fixed_endpoints_fail_closed_when_offline(monkeypatch, name, public):
    visited=[]
    def get(url, timeout):
        visited.append(url)
        return b'<script>every pixel is simulated</script><p>Unavailable</p>'
    monkeypatch.setattr(research,'_fetch',get)
    row=research.research(name)
    assert row['subject']==public
    assert visited and set(visited)<=source.URLS
    assert not row['sources'] and row['confidence']=='low'
    assert '美术推导' not in row['notes']


def test_evidence_has_to_be_present_and_visible(monkeypatch):
    body=b'<title>Noita</title><p>every pixel is simulated. spells you use.</p>'
    monkeypatch.setattr(research,'_fetch',lambda *_:body+b'<script>coal mines</script>')
    row=research.research('Noita')
    assert not row['pixels_seen'] and not row['model_calls']
    assert len(row['sources'])==1
    result=row['sources'][0]
    assert result['verified'] and result['title'].startswith('Noita')
    assert '煤矿' not in row['notes'] and '炭黑' not in row['notes']
    assert '逐像素' in row['notes'] and '美术推导' in row['notes']
    for item in result['evidence']:
        assert item['quote'] in result['excerpt']
        assert item['quote'].encode() in body
    monkeypatch.setattr(vision_review,'vision_status',lambda _:dict(enabled=False))
    ledger=SimpleNamespace(value={},save=lambda:None)
    brief=vision_review.prepare_brief({},'Noita',row,ledger,None,None,lambda _:None)
    assert brief['sources'][0]['url']==result['url']
    assert brief['sources'][0]['verified'] and brief['notes']==row['notes']
    assert ledger.value['reference_search']==row


def test_evidence_is_content_driven():
    page=source.Source('https://example.org', ('Studio',))
    assert not source.extract(page,'Studio')
    assert not source.extract(page,'every pixel is simulated')
    fact=source.extract(page,'Studio. Every pixel is simulated.')[0]
    assert fact['fact']=='逐像素物理模拟'
    assert not source.lookup('a private unrelated story')[1]


def test_no_partial_query_from_private_text(monkeypatch):
    monkeypatch.setattr(research,'_fetch',lambda *_:pytest.fail('private query'))
    assert not research.research('Minecraft 密钥=secret')['sources']
