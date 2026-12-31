"""The public look-up, the same for every subject; every answer here is made up and local."""
import ast
import json
from pathlib import Path
import re
from types import SimpleNamespace
from urllib.parse import unquote_plus

import pytest
from twobyteasr.caption_design import subject_facts, vision_review
from twobyteasr.caption_design import visual_research as v
from twobyteasr.caption_design.subject_references import character_of, prompt_notes, subject_of

EMPTY = b'<rss><channel></channel></rss>'


def library(offers=(), **articles):
    """``offers``: what the encyclopedia's search answers, whatever it is asked; ``articles``: its pages by title."""
    asked = []

    def fetch(url, timeout):
        url = unquote_plus(url)
        asked.append(url)
        if 'api.php' in url:
            return json.dumps({'query': {'pages': {str(n): dict(row, index=n) for n, row in enumerate(offers, 1)}}}).encode()
        if 'bing.com' in url:
            return EMPTY
        page = articles.get(url.rsplit('/', 1)[-1])
        if page is None:
            raise ValueError('not a public page')
        return page.encode()
    fetch.asked = asked
    return fetch


STARDEW = ('<p>《星露谷物语》是一款像素画风的农场经营游戏，画面以暖色木质界面和像素字体为特点。</p>'
           + '<p><a href="/矿井">矿井</a>里有矿石，<a href="/钓鱼">钓鱼</a>和矿井都常见，矿井与钓鱼都要体力。</p>'*3)
OCEAN = '<p>海洋是地球上最广阔的水体，座头鲸、珊瑚礁和海浪都在其中，海面的颜色由深蓝到青绿。</p>'


@pytest.mark.parametrize('request_text,subject,articles,found', [
    ('星露谷物语像素风格', '星露谷物语', {'星露谷物语': STARDEW}, True), ('海洋纪录片风格', '海洋纪录片', {'海洋': OCEAN}, True),
    ('日系vlog风格', '日系vlog', {}, False), ('星海拾荒猫人风格', '星海拾荒猫人', {}, False)])
def test_unrelated_subjects_take_the_same_steps(monkeypatch, request_text, subject, articles, found):
    fetch = library(**articles)
    monkeypatch.setattr(v, '_fetch', fetch)
    result = v.research(request_text)
    assert result['subject'] == subject and not result['pixels_seen'] and not result['model_calls']
    verified = [row for row in result['sources'] if row['verified']]
    if found:
        assert result['confidence'] == 'high' and result['scope'] == 'subject' and verified
        assert all(row['fact'] in result['notes'] and row['fact'] in next(iter(articles.values())) for row in verified)
        assert '没有查到' not in result['notes'] and '有公开资料可参考' in v.summary(result)
    else:
        assert not result['sources'] and result['confidence'] == 'low'
        assert result['notes'].startswith(subject_facts.nothing_found(subject)) and v.summary(result).startswith(f'没有查到「{subject}」的外部资料')
        assert prompt_notes(result) == subject_facts.nothing_found(subject)
    json.dumps(result, allow_nan=False)


NAMES = '星海拾荒猫人', '泰拉瑞亚', '我的世界', '塞尔达', '小丑牌', '诺伊塔', '绝区零', '冰之魔神', '假面骑士沃兹'


def test_works_that_once_had_pages_of_their_own_are_asked_like_a_name_nobody_knows(monkeypatch):
    seen = {}
    for name in NAMES:
        fetch = library()
        monkeypatch.setattr(v, '_fetch', fetch)
        result = v.research(name+'风格')
        assert result['subject'] == name and result['notes'].replace(name, 'X') == '\n'.join(
            [subject_facts.nothing_found('X'), '没有查到「X」本身的资料', '没有看过它的影像，资料里没写到的造型和颜色是设计时自己的设定'])
        seen[name] = {url.replace(name, 'X') for url in fetch.asked}
    assert all(seen[name] == seen[NAMES[0]] for name in NAMES)
    assert {re.sub(r'^https://([^/]+).*', r'\1', url) for url in seen[NAMES[0]]} == {'zh.moegirl.org.cn', 'zh.wikipedia.org', 'www.bing.com'}


def test_no_work_has_words_pages_or_pictures_of_its_own_in_the_look_up():
    folder = Path(v.__file__).parent
    works = re.compile(r'noita|minecraft|我的世界|genshin|原神|芙宁娜|furina|绝区零|zenless|woz|沃兹|ウォズ|tsaritsa|女皇|魔神|zelda|塞尔达|balatro|小丑牌|playstation\.com|nintendo\.', re.I)
    for name in ('visual_research', 'subject_facts', 'subject_references', 'caption_reference_search', 'public_art', 'web_reach'):
        tree = ast.parse((folder/f'{name}.py').read_text('utf8'))
        notes = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef))
                 and node.body and isinstance(node.body[0], ast.Expr)}
        said = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in notes]
        assert not [text[:80] for text in said if works.search(text)], name
    assert not (folder/'official_sources.py').exists()


@pytest.mark.parametrize('text,named', [('《原神》芙宁娜风格的字幕', ('原神', '芙宁娜')), ('参考《山海旅人》里的船长', ('山海旅人', '船长')), ('《山海旅人》像素风格', ('', '')),
                                        ('《山海旅人》风格', ('', '')), ('《海洋》纪录片风格', ('', '')), ('海洋风格', ('', ''))])
def test_a_figure_is_told_from_its_work_and_from_a_way_of_drawing(text, named):
    assert character_of(text) == named


@pytest.mark.parametrize('bad',['C:/private/me.mp4','file://abc','http://localhost/a','token=1234','abc@example.com',
    '这是我的第一句话，接下来是工程内容','192.168.0.1','123456789010','hello\nprivate','sk-1234567890','Minecraft 密钥=secret'])
def test_no_arbitrary_text_or_locations_leave(bad,monkeypatch):
    monkeypatch.setattr(v,'_fetch',lambda *a:pytest.fail('unexpected transfer'))
    row=v.research(bad)
    assert not row['sources'] and row['notes']==subject_facts.nothing_found() and row['subject']==''


def test_only_what_a_visible_article_says_is_a_fact(monkeypatch):
    monkeypatch.setattr(v,'_fetch',library(星露谷物语=STARDEW+'<script>巨龙和法杖</script>'))
    row=v.research('星露谷物语像素风格')
    assert '法杖' not in json.dumps(row,ensure_ascii=False) and '矿井' in [e['name'] for e in row['facts']['elements']]
    monkeypatch.setattr(vision_review,'vision_status',lambda _:dict(enabled=False))
    ledger=SimpleNamespace(value={},root=Path(v.__file__).parent,save=lambda:None)
    monkeypatch.setattr(subject_facts,'keep',lambda *_:None)
    brief=vision_review.prepare_brief({},'星露谷物语像素风格',row,ledger,None,None,lambda _:None)
    assert brief['sources'] and all(s['verified'] and s['url'].startswith('https://') for s in brief['sources'])
    assert brief['notes']==row['notes'][:1600] and '矿井' in brief['facts']['elements'] and ledger.value['reference_search']==row


def test_offline_cancel_and_generic_no_url_follow(monkeypatch):
    calls=[]
    def fetch(url,timeout):
        calls.append(unquote_plus(url))
        return b'<rss><channel><item><title>Terraria design</title><link>https://127.0.0.1/private</link></item></channel></rss>'
    monkeypatch.setattr(v,'_fetch',fetch)
    result=v.research('Terraria')
    assert calls and all('127.0.0.1' not in c for c in calls)
    assert not result['sources'] and '没有查到「Terraria」' in result['notes']
    with pytest.raises(InterruptedError):v.research('Terraria',cancel_check=lambda:True)


def test_a_search_excerpt_is_never_a_verified_fact(monkeypatch):
    def fetch(url,timeout):
        if 'bing.com' in url:
            return ('<rss><channel><item><title>星海拾荒猫人 攻略</title><link>https://games.example.org/a</link><description>星海拾荒猫人里有巨龙</description>'
                    '</item><item><title>别的</title><link>https://games.example.org/b</link></item></channel></rss>').encode()
        raise ConnectionError('closed')
    monkeypatch.setattr(v,'_fetch',fetch)
    result=v.research('星海拾荒猫人风格')
    assert [(r['kind'],r['scope'],r['verified']) for r in result['sources']]==[('search_excerpt','unconfirmed',False)]
    assert result['scope']=='search_only' and result['confidence']=='low'
    assert result['notes'].startswith(subject_facts.nothing_found('星海拾荒猫人')) and '不能当成这个主题的设定' in result['notes']


def test_missing_detail_uses_work_english_alias_and_nonofficial_scope(monkeypatch):
    offered=[dict(title='群山',langlinks=[{'lang':'en','*':'The Mountains'}])]
    page='<p>The Mountains is a film whose visual style uses large red lettering and a blue outline against dark backgrounds.</p>'
    fetch=library(offered,The_Mountains=page)
    monkeypatch.setattr(v,'_fetch',fetch)
    data=v.research('《群山》里的无名守卫')
    assert any('The Mountains' in x for x in fetch.asked)
    assert data['confidence']=='medium' and data['scope']=='related' and '没有查到「群山 无名守卫」本身的资料' in data['notes']
    assert [(row['title'],row['scope'],row['verified']) for row in data['sources'] if row['kind']=='encyclopedia']==[('The Mountains','work',True)]


def test_an_unrelated_first_hit_is_left_out(monkeypatch):
    offered=[dict(title='少林足球',langlinks=[{'lang':'en','*':'Shaolin Soccer'}])]
    fetch=library(offered,少林足球='<p>《少林足球》是一部功夫电影，画面以金色和红色为主要配色，字体粗犷。</p>',Shaolin_Soccer='<p>Shaolin Soccer is a film.</p>')
    monkeypatch.setattr(v,'_fetch',fetch)
    data=v.research('星海拾荒猫人风格')
    assert not data['sources'] and not any('Shaolin' in url or '少林' in url for url in fetch.asked)


def test_the_look_up_asks_only_the_encyclopedias_and_the_public_search(monkeypatch):
    monkeypatch.setattr(v.web_reach,'get',lambda *a,**k:pytest.fail('unexpected transfer'))
    for url in ('https://evil.example.org/','https://www.bing.com.evil.net/search?q=a','https://zh.wikipedia.org/w/index.php?title=a','http://zh.wikipedia.org/wiki/a'):
        with pytest.raises(ValueError):v._fetch(url,2)
