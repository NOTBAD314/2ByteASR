"""A design for a named work holds only what the work has (2026-12-31: a Minecraft title got a staff and a "grass ridge").

Every page here is made up and local; no address is contacted."""
import json
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from twobyteasr.caption_design import subject_facts as sf, visual_research as v
from twobyteasr.caption_design.motion_artwork import ArtSession
from twobyteasr.caption_design.subject_references import subject_of
from twobyteasr.caption_design.design_task_budget import DesignTaskBudget

LINKS = ('方块', '苦力怕', '红石', '末影人', '工作台')
WORLD = ('<html><head><title>我的世界(游戏) - 百科</title></head><body class="skin-x mw-navigation-on"><div class="notice">欢迎您协助编辑本条目，《我的世界》的资料越多越好。</div>'
         '<table class="infobox"><tr><td>开发 <a href="/m">魔酱工作</a> 魔酱工作 魔酱工作</td></tr></table>'
         '<p>《我的世界》是一款由方块组成的沙盒游戏，玩家在三维世界里挖掘、合成和建造。</p>'
         + ''.join(f'<p><a href="/{name}">{name}</a>在游戏里很常见。玩家遇到{name}时要小心，{name}会改变周围的地形，也常被拿来建造与探索不同的群系。</p>' for name in LINKS)
         + '<p>草方块长在地表，用铁镐可以挖到铁矿石和钻石，药水要在酿造台上制作，骷髅会射箭。' + '玩家可以在这里自由建造房屋和农场，并与村民交易。'*8 + '</p>'
         '<div class="navbox"><a href="/x">炼金法杖</a>炼金法杖 炼金法杖</div></body></html>')
SEVERAL = ('<table id="disambigbox"></table><p>我的世界可以指：</p><ul><li><a href="/%E6%88%91%E7%9A%84%E4%B8%96%E7%95%8C(%E9%9F%B3%E4%B9%90)">我的世界(音乐)</a></li>'
           '<li><a href="/%E6%88%91%E7%9A%84%E4%B8%96%E7%95%8C(%E6%B8%B8%E6%88%8F)">我的世界(游戏)</a></li></ul>')
STYLE = '<p>山水画是一种以自然风景为对象的绘画方式，讲究留白与笔势，历代都有名家。</p>'


def shelf(**pages):
    asked = []

    def fetch(url, timeout):
        asked.append(unquote(url))
        page = pages.get(unquote(url).split('/')[-1])
        if page is None:
            raise ValueError('not a public page')
        if isinstance(page, Exception):
            raise page
        return page.encode()
    fetch.asked = asked
    return fetch


def facts(**changes):
    return dict(sf.look_up('我的世界', asked='我的世界像素风格', fetch=shelf(**{'我的世界': SEVERAL, '我的世界(游戏)': WORLD})), **changes)


def test_real_things_are_read_with_their_source():
    found = facts()
    names = [row['name'] for row in found['elements']]
    assert found['status'] == 'found' and found['strict'] and set(names) == set(LINKS) and names[0] in ('方块', '苦力怕', '工作台')
    assert all(row['url'].startswith('https://') and row['name'] in row['quote'] for row in found['elements'])
    assert {'药水', '镐', '矿石', '宝石', '骷髅'} <= set(found['present']) and '法杖' not in found['present']
    assert '炼金法杖' not in found['text'], 'the box of other articles is not this work'
    assert found['lead'].startswith('《我的世界》是一款')


def test_closed_doors_are_told_from_an_unknown_work():
    def closed(url, timeout):
        raise ConnectionError('refused')
    offline = sf.look_up('某某传说', asked='某某传说风格', fetch=closed, seconds=2)
    assert (offline['status'], offline['strict']) == ('unreachable', True) and '都没打开' in sf.report(offline)
    unknown = sf.look_up('某某传说', asked='某某传说游戏风格', fetch=shelf())
    assert (unknown['status'], unknown['strict']) == ('not_found', True)
    assert '没有查到「某某传说」的外部资料' in sf.report(unknown) and '参考图' in sf.report(unknown)
    brief = sf.for_brief(unknown)
    assert brief['rule'] == sf.nothing_found('某某传说') and not brief['elements'] and not brief['about']
    for said in ('没有查到', '通用知识', '参考图', '你自己的设定', '不当成事实'):
        assert said in brief['rule'], said


def test_one_blocked_site_is_not_a_failure():
    def fetch(url, timeout):
        if 'wikipedia' in url:
            raise ConnectionError('blocked')
        return shelf(**{'我的世界': WORLD})(url, timeout)
    assert sf.look_up('我的世界', fetch=fetch, seconds=3)['status'] == 'found'


def test_a_way_of_drawing_or_a_mood_is_not_a_work():
    never = shelf()
    for name in ('像素', '赛博朋克', '复古霓虹', '水墨风'):
        assert sf.look_up(name, fetch=never)['status'] == 'not_a_work'
    assert never.asked == []
    painting = sf.look_up('山水画', asked='山水画风格', fetch=shelf(山水画=STYLE))
    assert not painting['strict'] and sf.for_brief(painting) == {}


@pytest.mark.parametrize('request_text,work', [('像素风，参考我的世界', '我的世界'), ('我的世界像素风格的字幕', '我的世界'), ('泰拉瑞亚风格', '泰拉瑞亚'),
                                               ('像素风格', '像素'), ('赛博朋克风格，字大一点', '赛博朋克')])
def test_the_work_is_found_in_the_request(request_text, work):
    assert sf.work_named(request_text, subject_of(request_text)) == work


def test_only_the_name_leaves_the_computer(monkeypatch):
    fetch = shelf(**{'我的世界': WORLD})
    monkeypatch.setattr(v, '_fetch', fetch)
    result = v.research('我的世界像素风格')
    assert result['subject'] == '我的世界' and result['facts']['status'] == 'found' and result['confidence'] == 'high'
    assert any('zh.moegirl.org.cn/我的世界' in url for url in fetch.asked)
    assert not any('像素' in url for url in fetch.asked), 'only the name leaves the computer'


OFFERED = {'query': {'pages': {'1': dict(title='芙寧娜', index=1, langlinks=[{'lang': 'en', '*': 'Furina (Genshin Impact)'}]), '2': dict(title='原神', index=2)}}}


def test_a_name_without_its_own_page_is_found_through_the_encyclopedias_search():
    page = '<p>芙宁娜是游戏《原神》中的角色，戴着蓝色礼帽，手持长剑，在歌剧院里登场。</p>'
    fetch = shelf(**{'芙宁娜': page, 'Furina_(Genshin_Impact)': '<p>Furina is a character from the game Genshin Impact who wears a blue top hat on stage.</p>'})
    answer = lambda url, timeout: json.dumps(OFFERED).encode() if 'api.php' in url else fetch(url, timeout)
    found = sf.look_up('原神芙宁娜', asked='原神芙宁娜风格', fetch=answer)
    assert found['status'] == 'found' and found['english'] == 'Furina' and '礼帽' in found['present']
    assert {row['title'] for row in found['pages']} == {'芙宁娜', 'Furina (Genshin Impact)'} and all(row['read'] for row in found['pages'])
    # The same figure name in a page that never mentions the work asked for is someone else.
    other = shelf(**{'芙宁娜': page.replace('《原神》', '《别的游戏》')})
    assert sf.look_up('原神芙宁娜', asked='原神芙宁娜风格', fetch=lambda url, t: json.dumps(OFFERED).encode() if 'api.php' in url else other(url, t))['status'] == 'not_found'


@pytest.mark.parametrize('title,name,near', [('芙寧娜', '原神芙宁娜', True), ('巫师3：狂猎', '巫师3', True), ('海洋 (地理)', '海洋', True), ('諾伊塔爾', '诺伊塔', False),
                                             ('海洋公园', '海洋', False), ('少林足球', '星海拾荒猫人', False)])
def test_the_search_always_offers_something_and_most_of_it_is_not_the_subject(title, name, near):
    assert sf.near_name(title, name) is near


@pytest.mark.parametrize('asked,chosen', [('Frostfall style', 'Frostfall (video game)'), ('Frostfall movie style', 'Frostfall (2013 film)'),
                                          ('Frostfall anime style', 'Frostfall (video game)')])
def test_of_several_things_with_one_name_a_record_comes_last(asked, chosen):
    links = [('/wiki/'+title.replace(' ', '_'), title, False) for title in ('Frostfall (album)', 'Frostfall (video game)', 'Frostfall (2013 film)', 'Frostfall')]
    assert sf._meant('Frostfall', links, asked) == chosen


def test_a_kind_of_film_is_not_part_of_its_subject():
    fetch = shelf(海洋='<p>海洋是地球上最广阔的水体，座头鲸、珊瑚礁和海浪都在其中，它调节着全球的气候。</p>')
    found = sf.look_up('海洋纪录片', asked='海洋纪录片风格', fetch=fetch)
    assert found['status'] == 'found' and found['pages'][0]['title'] == '海洋' and not found['strict']


# ---------------------------------------------------------------- the plan
class Service:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete(self, messages, **kwargs):
        self.prompts.append(messages[0]['content'])
        return json.dumps(self.answers.pop(0), ensure_ascii=False)


def idea(name, design, elements=()):
    return dict(name=name, design=design, elements=list(elements), medium='pixel')


INVENTED = [idea('草脊字阶', '草脊沿字顶一路铺开。法杖从右侧点亮每个字，字块由下往上逐格拼合，停稳后边缘闪动。', ['草脊', '法杖']),
            idea('方块字阶', '草方块逐块落位托住正文，苦力怕在角落闪一下，最后逐块拆开。', ['草方块', '苦力怕']),
            idea('红石脉冲', '红石线从左到右点亮正文，工作台压在右下角，熄灭后按原路收回。', ['红石', '工作台'])]
REAL = [idea('苦力怕字阶', '苦力怕的脸压在字角，草方块逐块落位托住正文，最后逐块拆开。', ['苦力怕', '草方块']), *INVENTED[1:]]


def planned(folder, service, found, subject='我的世界像素风格'):
    folder.mkdir(parents=True, exist_ok=True)
    sf.keep(folder, found)
    session = ArtSession(service, subject, '挖到钻石了', folder, DesignTaskBudget(300, 2), lambda: False, lambda *_: None)
    session.context['visual_brief'] = dict(facts=sf.for_brief(found), sources=[], notes='')
    return session.plan(1)


def test_the_brief_goes_back_once_with_the_invented_things(tmp_path):
    service = Service(dict(ideas=INVENTED), dict(ideas=REAL))
    ideas = planned(tmp_path, service, facts())
    assert [i['name'] for i in ideas] == ['苦力怕字阶', '方块字阶', '红石脉冲']
    assert len(service.prompts) == 2 and '苦力怕' in service.prompts[0] and '法杖' not in service.prompts[0]
    told = service.prompts[1].split('校验反馈')[1]
    assert '草脊' in told and '法杖' in told and '方块' in told


def test_what_is_still_invented_is_taken_out(tmp_path):
    service = Service(dict(ideas=INVENTED), dict(ideas=INVENTED))
    ideas = planned(tmp_path, service, facts())
    assert len(service.prompts) == 2
    said = json.dumps(ideas, ensure_ascii=False)
    assert '法杖' not in said and '草脊' not in said
    assert ideas[0]['name'] != '草脊字阶' and '字块由下往上逐格拼合' in ideas[0]['design']
    assert [(i['name'], i['design'], i['elements']) for i in ideas[1:]] == [(i['name'], i['design'], i['elements']) for i in INVENTED[1:]]
    assert json.loads((tmp_path/'subject-check.json').read_text('utf8'))['removed']


def test_without_an_article_the_idea_stays_and_says_whose_idea_it_is(tmp_path):
    found = sf.look_up('某某传说', asked='某某传说游戏风格', fetch=shelf())
    service = Service(dict(ideas=INVENTED))
    ideas = planned(tmp_path, service, found, '某某传说游戏风格')
    assert len(service.prompts) == 1 and sf.nothing_found('某某传说') in service.prompts[0]
    for mine, given in zip(ideas, INVENTED):
        assert mine['design'].startswith(given['design']) and mine['name'] == given['name']
        assert mine['design'].endswith('（没有查到「某某传说」的外部资料，画面里的具体细节是设计时自己的设定。）')


@pytest.mark.parametrize('status', ['found', 'not_found'])
def test_facts_saved_by_an_older_version_are_still_read(tmp_path, status):
    old = dict(subject='我的世界', status=status, strict=True, lead='《我的世界》是一款沙盒游戏。', present=['镐'], sources=[dict(site='萌娘百科', url='https://a')],
               elements=[dict(name='苦力怕', source='萌娘百科', url='https://a', quote='苦力怕')], tried=['萌娘百科'], text='苦力怕'*200)
    (tmp_path/sf.FILE).write_text(json.dumps(old, ensure_ascii=False), 'utf8')
    facts = sf.kept(tmp_path)
    assert facts == old and sf.for_brief(facts)['subject'] == '我的世界' and '我的世界' in sf.report(facts)
    assert bool(sf.problems(INVENTED, facts, '')) is (status == 'found')
    assert sf.corrected(INVENTED[1], facts, '')['name'] == '方块字阶'


def test_the_persons_own_words_and_a_works_real_staff_stay(tmp_path):
    asked = [idea('法杖字阶', '法杖从右侧点亮每个字，字块由下往上逐格拼合，停稳后边缘闪动。', ['法杖'])]*3
    assert planned(tmp_path/'a', Service(dict(ideas=asked)), facts(), '我的世界像素风格，要有法杖')[0]['name'] == '法杖字阶'
    staffs = WORLD.replace('骷髅会射箭', '法师用法杖施法')
    found = sf.look_up('我的世界', asked='我的世界', fetch=shelf(**{'我的世界': staffs}))
    assert planned(tmp_path/'b', Service(dict(ideas=asked)), found)[0]['name'] == '法杖字阶'


def test_no_work_no_check(tmp_path):
    session = ArtSession(Service(dict(ideas=INVENTED)), '像素风格', '测试', tmp_path, DesignTaskBudget(300, 2), lambda: False, lambda *_: None)
    session.context['visual_brief'] = dict(notes='', sources=[])
    assert [i['name'] for i in session.plan(1)] == [i['name'] for i in INVENTED]


def test_other_works_and_people_are_not_things_in_the_work():
    things = ['苦力怕', '末影人', '红石', '工作台', '草方块', '下界', '僵尸', '蜘蛛']
    text = '。'.join(things*2)+'。Notch 与 Notch。仿作《迷你世界》，又见《迷你世界》。'
    names = {row['name'] for row in sf._elements(text, [('/x', word, False) for word in [*things, 'Notch', '迷你世界']], [], '百科', '')}
    assert names == set(things)
