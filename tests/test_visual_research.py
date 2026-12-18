"""Bounded public-discovery route; all test responses are local."""
import json
from urllib.parse import unquote_plus

import pytest
from twobyteasr.caption_design import visual_research as v
from twobyteasr.caption_design.subject_references import subject_of
from twobyteasr.caption_design.caption_reference_search import queries_for


def test_subject_and_queries_do_not_turn_names_into_ice():
    assert '冰之魔神' in subject_of('请设计《原神》冰之魔神风格，工程在个人目录')
    for term in ('原神冰之魔神','《原神》冰之女皇','Genshin Impact Tsaritsa','原神冰之魔神風格'):
        words=' '.join(queries_for(term))
        assert 'Tsaritsa' in words and 'Snezhnaya' in words and 'ice frost text' not in words
    assert 'ウォズ' in ' '.join(queries_for('假面骑士 WOZ 风格'))
    assert 'ウォズ' in ' '.join(queries_for('假面騎士沃茲'))


@pytest.mark.parametrize('bad',['C:/private/me.mp4','file://abc','http://localhost/a','token=1234','abc@example.com',
    '这是我的第一句话，接下来是工程内容','192.168.0.1','123456789010','hello\nprivate','sk-1234567890'])
def test_no_arbitrary_text_or_locations_leave(bad,monkeypatch):
    monkeypatch.setattr(v,'_fetch',lambda *a:pytest.fail('unexpected transfer'))
    assert not v.research(bad)['sources']


def test_woz_official_and_no_invention(monkeypatch):
    monkeypatch.setattr(v,'_fetch',lambda *a:'<p>仮面ライダーウォズはスマートウォッチをモチーフにしている。</p>'.encode())
    result=v.research('假面骑士WOZ风格')
    assert any(s['verified'] and 'スマートウォッチ' in s['excerpt'] for s in result['sources'])
    assert '智能手表' in result['notes'] and not result['pixels_seen']
    json.dumps(result,allow_nan=False)


def test_dynamic_shell_falls_back_to_verified_country(monkeypatch):
    def fetch(url,timeout):
        if 'playstation.com' in url:
            return b'<p>The Fatui are in Nod-Krai at the southernmost part of Snezhnaya.</p>'
        return b'<html><title>Genshin Impact</title><script>Tsaritsa</script></html>'
    monkeypatch.setattr(v,'_fetch',fetch)
    result=v.research('原神冰之魔神')
    assert result['confidence']!='high' and result['missing']
    assert any('Snezhnaya' in s['excerpt'] and s['verified'] for s in result['sources'])
    assert all('hoyoverse.com' not in s['url'] or not s['verified'] for s in result['sources'])


def test_offline_cancel_and_generic_no_url_follow(monkeypatch):
    calls=[]
    def fetch(url,timeout):
        calls.append(unquote_plus(url))
        return b'<rss><channel><item><title>Terraria design</title><link>https://127.0.0.1/private</link></item></channel></rss>'
    monkeypatch.setattr(v,'_fetch',fetch)
    result=v.research('Terraria')
    assert calls and all('127.0.0.1' not in c for c in calls)
    assert not result['sources']
    with pytest.raises(InterruptedError):v.research('Terraria',cancel_check=lambda:True)


def test_missing_detail_uses_work_english_alias_and_nonofficial_scope(monkeypatch):
    asked=[]
    def fetch(url,timeout):
        asked.append(unquote_plus(url))
        if 'api.php' in url and '群山' in unquote_plus(url):
            return json.dumps({'query':{'pages':{'2':dict(title='群山',langlinks=[{'lang':'en','*':'The Mountains'}])}}}).encode()
        if '/wiki/' in url:
            return b'<p>The Mountains is a film whose visual style uses large red lettering and a blue outline against dark backgrounds.</p>'
        return b'<rss><channel></channel></rss>'
    monkeypatch.setattr(v,'_fetch',fetch)
    data=v.research('《群山》里的无名守卫')
    assert any('The Mountains' in x for x in asked)
    assert data['confidence']!='high'
    assert any(row['kind']=='encyclopedia' for row in data['sources'])


def test_arbitrary_image_never_fetched(monkeypatch):
    monkeypatch.setattr(v,'_fetch',lambda *a:pytest.fail('unexpected transfer'))
    assert v.verified_images({'sources':[{'url':'https://evil.invalid','verified':True,
        'image_url':'https://127.0.0.1/admin'}]})==[]
