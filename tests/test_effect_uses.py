"""Finding an effect, transition, look or easing by name or by what it is for (2026-12-23).

Asked for the way an AI asks: 简体, 繁體, pinyin, English, one word or a whole sentence.
"""
import json
import re

import pytest

from twobyteasr.local_mcp.effect_search import KINDS, _preset, list_effects
from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.playback import effect_uses
from twobyteasr.playback.looks_catalog import LOOKS
from twobyteasr.playback.video_effects_catalog import CATALOG
from twobyteasr.studio.palette_match import fold

EVERYTHING = {(preset.kind, preset.id) for preset in CATALOG.values()} | {('look', look.id) for look in LOOKS}


def ids(query, kind=''):
    return [row['id'] for row in list_effects(kind, query)['found']]


# ---------------------------------------------------------------- the table

def test_everything_in_the_catalogues_has_a_use_and_nothing_else_has():
    listed = [effect_uses.members(use) for use in effect_uses.USES]
    assert {member for members in listed for member in members} == EVERYTHING
    assert all(len(set(members)) == len(members) for members in listed)
    assert effect_uses.uses_of('effect', 'impact_shake')[0] == '冲击'


def test_a_word_stands_for_one_use():
    seen = {}
    for use, (words, _members) in effect_uses.USES.items():
        for word in (use, *words.split('、')):
            assert seen.setdefault(fold(word), use) == use, word


def test_an_answer_of_twelve_rows_shows_every_kind_a_use_has():
    for use in effect_uses.USES:
        members = effect_uses.members(use)
        assert {kind for kind, _id in members[:12]} == {kind for kind, _id in members}, use


def test_the_advice_names_only_things_that_exist():
    import asyncio
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.timeline.easing import PRESETS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    arguments = {name for tool in tools.values() for name in tool.input_schema['properties']}
    known = {key for _kind, key in EVERYTHING} | {key for key, _name, _curve in PRESETS} | set(tools) | arguments | {
        field.key for preset in CATALOG.values() for field in preset.parameters}
    for text in (*effect_uses.ABSENT.values(), *(tip for _effect, tip in effect_uses.TIPS.values())):
        unknown = set(re.findall(r'[a-z]+(?:[_-][a-z]+)+', text)) - known
        assert not unknown, text


# ---------------------------------------------------------------- by name

@pytest.mark.parametrize('query, first', [
    ('震动', 'impact_shake'), ('震動', 'impact_shake'), ('zhendong', 'impact_shake'), ('抖動', 'impact_shake'), ('摇晃', 'impact_shake'),
    ('screen shake', 'impact_shake'), ('screen_shake', 'impact_shake'), ('screenshake', 'impact_shake'), ('Camera Shake', 'impact_shake'),
    ('螢幕震動', 'impact_shake'), ('給畫面加一點震動感', 'impact_shake'), ('impact_shake', 'impact_shake'),
    ('虚化', 'gaussian_blur'), ('虛化', 'gaussian_blur'), ('blur', 'gaussian_blur'), ('blurry', 'gaussian_blur'), ('高斯', 'gaussian_blur'),
    ('馬賽克', 'mosaic'), ('打码', 'mosaic'), ('打碼', 'mosaic'), ('pixelate', 'mosaic'), ('masaike', 'mosaic'),
    ('光暈', 'glow_pro'), ('發光', 'glow_pro'), ('老電影', 'old_film'), ('laodianying', 'old_film'), ('VHS', 'vhs'), ('vhs效果', 'vhs'),
    ('錄像帶', 'vhs'), ('录影带', 'vhs'), ('漫画', 'pencil'), ('鱼眼', 'fish_eye'), ('fisheye', 'fish_eye'), ('暗角', 'vignette'),
    ('黑白', 'mono'), ('noise', 'film_grain'), ('色散', 'rgb_split'), ('慢推', 'slow_zoom'), ('motion blur', 'directional_blur_fx'),
    ('像老电视一样的画面', 'crt'),
    ('闪白', 'impact_flash'), ('閃白', 'impact_flash'), ('快速闪白转场', 'impact_flash'), ('甩鏡頭', 'impact_whip'), ('whip pan', 'impact_whip'),
    ('whippan', 'impact_whip'), ('翻頁', 'page_peel'), ('疊化', 'impact_dissolve'), ('淡入淡出', 'impact_dissolve'),
    ('crossfade', 'impact_dissolve'), ('dissolve', 'impact_dissolve'), ('fade to black', 'dip_black'), ('闪黑', 'dip_black'),
    ('百叶窗', 'louver'), ('旋转转场', 'impact_spin'),
    ('青橙', 'teal_orange'), ('teal-orange', 'teal-orange'), ('teal_orange', 'teal_orange'), ('cross-process', 'cross-process'),
    ('cross_process', 'cross_process'), ('樱花', 'sakura'), ('櫻花粉', 'sakura'), ('film noir', 'noir'),
    ('expo-out', 'expo-out'), ('匀速', 'linear'), ('过冲', 'back-out')])
def test_a_name_in_any_spelling(query, first):
    assert ids(query)[0] == first, ids(query)


def test_a_name_that_two_kinds_have_is_read_by_the_kind_asked_for():
    assert _preset('方向模糊', 'effect').id == 'directional_blur_fx' and _preset('方向模糊', 'transition').id == 'directional_blur'
    assert {row['kind'] for row in list_effects('', '方向模糊')['found'][:2]} == {'effect', 'transition'}
    assert _preset('震動', 'effect').id == _preset('Impact Shake', 'effect').id == _preset('impact shake', 'effect').id == 'impact_shake'
    assert _preset('teal_orange', 'effect').id == 'teal_orange'


@pytest.mark.parametrize('name, kind, words', [
    ('teal-orange', 'effect', ('调色', 'apply_looks_preset')), ('黑场', 'effect', ('转场', 'add_transition', 'dip_black')),
    ('震动', 'transition', ('效果', 'add_effect', 'shake_transition')), ('screen_shake', 'effect', ('impact_shake', '震动')),
    ('回憶', 'effect', ('sepia', 'mono')), ('下雨', 'effect', ('没有下雨', 'add_overlay_clip')),
    ('whippy', 'transition', ('impact_whip', '甩镜')), ('qqqq', 'effect', ("list_effects(kind='effect')",))])
def test_a_name_of_something_else_says_what_would_work(name, kind, words):
    with pytest.raises(BridgeError) as refused:
        _preset(name, kind)
    assert all(word in str(refused.value) for word in words), str(refused.value)


# ---------------------------------------------------------------- by use

@pytest.mark.parametrize('query, use', [
    ('回忆', '回忆'), ('回憶', '回忆'), ('huiyi', '回忆'), ('flashback', '回忆'), ('想起小时候的感觉', '回忆'), ('冲击', '冲击'), ('衝擊', '冲击'),
    ('打中敌人的时候', '冲击'), ('掉血', '冲击'), ('放大招', '冲击'), ('when the player gets hit', '冲击'), ('explosion', '冲击'),
    ('惊讶', '惊讶'), ('让人觉得很惊讶的效果', '惊讶'), ('讓人覺得很驚訝的效果', '惊讶'), ('something that makes people feel surprised', '惊讶'),
    ('紧张', '紧张'), ('有点恐怖的气氛', '紧张'), ('心跳加速', '紧张'), ('suspense', '紧张'), ('搞笑', '搞笑'), ('搞笑一點', '搞笑'), ('funny moment', '搞笑'),
    ('尷尬', '尴尬'), ('冷场了', '尴尬'), ('梦幻', '梦幻'), ('dreamy', '梦幻'), ('出金', '庆祝'), ('抽中了想庆祝一下', '庆祝'), ('confetti', '庆祝'),
    ('失敗', '失落'), ('sad', '失落'), ('game over', '失落'), ('眩晕', '眩晕'), ('喝醉', '眩晕'), ('速度感', '速度'), ('赛博朋克', '科技'), ('cyberpunk', '科技'),
    ('电影感', '电影感'), ('cinematic', '电影感'), ('怀旧', '复古'), ('retro', '复古'), ('花屏', '故障'), ('画面太暗', '校正'), ('踩点', '节奏'),
    ('換場', '换场'), ('章节', '时间流逝'), ('第二天', '时间流逝'), ('水下', '水波'), ('二次元', '漫画')])
def test_a_use_in_any_words_gives_its_first_choices(query, use):
    first = [name for _kind, name in effect_uses.members(use)][:4]
    assert len(set(ids(query)[:6]) & set(first)) >= 3, (ids(query), first)


def test_the_first_choice_for_the_moments_of_a_game_recording():
    chosen = {use: ids(use, 'effect')[0] for use in ('冲击', '惊讶', '搞笑', '紧张', '回忆', '庆祝', '失落', '遮挡')}
    assert chosen == {'冲击': 'impact_shake', '惊讶': 'impact_pop', '搞笑': 'elastic_bounce', '紧张': 'vignette', '回忆': 'sepia',
                      '庆祝': 'furikake', '失落': 'mono', '遮挡': 'mosaic'}
    assert {row['kind'] for row in list_effects('', '回忆')['found']} == {'effect', 'transition', 'look'}


def test_a_word_for_transition_or_filter_in_the_query_is_the_kind():
    for query in ('回忆转场', '回憶 轉場', 'flashback transition'):
        assert {row['kind'] for row in list_effects('', query)['found']} == {'transition'} and ids(query)[0] == 'blur_dissolve'
    assert {row['kind'] for row in list_effects('', '复古滤镜')['found']} == {'look'} and 'faded-vintage' in ids('复古滤镜')[:3]
    assert ids('滤镜')[0] == 'clean-pop' and ids('转场') == ids('换场', 'transition')


# ---------------------------------------------------------------- what is not here

@pytest.mark.parametrize('query, words', [
    ('下雨', ('没有下雨', 'add_overlay_clip')), ('make it rain', ('没有下雨',)), ('下雪', ('没有下雪',)), ('火焰', ('没有火焰', 'film_burn')),
    ('給畫面加火焰', ('没有火焰',)), ('fire', ('没有火焰',)), ('速度线', ('没有速度线', 'zoom_blur_fx')), ('speed lines', ('没有速度线',)),
    ('闪电', ('没有闪电',)), ('煙花', ('没有烟花', 'furikake')), ('推近', ('camera_move',)), ('zoom in', ('camera_move',)), ('拉遠', ('camera_move', 'pull_motion')),
    ('放大他的脸', ('camera_move',)), ('慢动作', ('set_clip_speed',)), ('慢動作', ('set_clip_speed',)), ('slow motion', ('set_clip_speed',)),
    ('slowmo', ('set_clip_speed',)), ('加速', ('set_clip_speed',)), ('快轉', ('set_clip_speed',)), ('变速曲线', ('没有', 'set_clip_speed')),
    ('定格', ('静止帧', '没有工具')), ('freeze frame', ('静止帧',)), ('倒放', ('没有倒放',)), ('画中画', ('set_clip_transform',)),
    ('split screen', ('set_clip_transform',)), ('splitscreen', ('set_clip_transform',)), ('滤色', ('set_blend_mode',)), ('淡入', ('set_fade',)),
    ('fade in', ('set_fade',)), ('红圈', ('没有箭头', 'camera_move')), ('音效', ('add_sounds',)), ('花字', ('plan_huazi',))])
def test_what_is_not_an_effect_says_so_first(query, words):
    answer = list_effects('', query)
    assert list(answer)[0] == 'not_here' and answer['found'] == [], answer
    assert all(word in answer['not_here'] for word in words), answer['not_here']


def test_the_rest_of_the_question_is_still_answered():
    answer = list_effects('', '下雨的紧张感')
    assert '没有下雨' in answer['not_here'] and answer['found'][0]['id'] == 'vignette'
    assert ids('推近转场')[:2] and 'not_here' not in list_effects('', '推近转场')          # there is one: it is about the cut
    assert ids('冲镜')[0] == ids('zoom', 'transition')[0] == 'impact_zoom'
    assert '没有下雨' in list_effects('transition', '下雨')['not_here']


@pytest.mark.parametrize('query, first, words', [
    ('打码', 'mosaic', ('region',)), ('给他的脸打码', 'mosaic', ('region',)), ('只虚化外圈', 'gaussian_blur', ('region', 'outside=true')),
    ('聚光灯', 'solid_color', ('solid_color', 'region', 'outside=true')), ('spotlight', 'solid_color', ('outside=true',)),
    ('闪红', 'solid_color', ('#ff0000', 'mix')), ('整体压暗一点', 'solid_color', ('grade_clip', 'exposure'))])
def test_how_to_get_it_out_of_what_is_there(query, first, words):
    answer = list_effects('', query)
    assert list(answer)[0] == 'tip' and first in [row['id'] for row in answer['found']][:3], answer
    assert all(word in answer['tip'] for word in words), answer['tip']


@pytest.mark.parametrize('query, wrong', [
    ('crossfade', 'rgb_split'), ('dissolve', 'rgb_split'), ('cyberpunk', 'flare'), ('slowmo', 'soft_wipe'), ('splitscreen', 'dip_color'),
    ('flashback', 'impact_flash'), ('psychedelic', 'flicker'), ('nostalgia', 'light_leak_fx'), ('screenshake', 'dip_color'), ('rain', 'film_grain'),
    ('hit', 'mono'), ('hot', 'instant'), ('zoom in on his face', 'interlace')])
def test_letters_inside_other_words_find_nothing(query, wrong):
    assert wrong not in ids(query)[:4]


def test_what_is_left_of_a_missing_thing_is_no_query():
    assert ids('下大雨') == ids('下暴雨的感觉') == []
    assert ids('镜头推近再震动')[0] == 'impact_shake' and 'mosaic' not in ids('镜头推近再震动')


def test_short_latin_words_count_only_alone():
    assert ids('x') == []
    assert ids('tv')[0] in ('tv_power', 'crt') and ids('3d')[0] in ('spin_3d', 'physics_3d')
    assert ids('shake it on tv') == ids('shake')


# ---------------------------------------------------------------- the answer

def test_a_row_says_what_it_does_what_for_and_which_tool_takes_it():
    row = list_effects('', '震動')['found'][0]
    assert (row['id'], row['kind'], row['name'], row['tool']) == ('impact_shake', 'effect', '震动', 'add_effect(effect=id)')
    assert '震动' in row['says'] and '冲击' in row['uses']
    assert {'key': 'speed', 'name': '节奏', 'type': 'number', 'low': .1, 'high': 4., 'default': 1.} in row['params']
    tools = {row['kind']: row['tool'] for row in list_effects('', '回忆')['found']}
    assert tools == {'effect': 'add_effect(effect=id)', 'transition': 'add_transition(look=id)', 'look': 'apply_looks_preset(preset_id=id)'}
    look = list_effects('look', 'teal-orange')['found'][0]
    assert '电影大片' in look['says'] and look['params'][0]['key'] == 'strength'
    assert list_effects('', 'expo-out')['found'][0]['tool'] == 'camera_move(ease=id)'


def test_an_answer_stays_short():
    answer = list_effects('', '换场')
    assert len(answer['found']) == 12 and not any('params' in row for row in answer['found']) and '还有' in answer['more']
    for query in ('换场', '溶解', '故障', 'film', 'impact', '电影感'):
        assert len(json.dumps(list_effects('', query), ensure_ascii=False)) < 3500, query
    assert len(json.dumps(list_effects(), ensure_ascii=False)) < 9000
    assert all('params' in row for row in list_effects('', '暗角')['found'][:1])


def test_without_a_query_the_names_and_the_uses():
    listed = list_effects()
    assert set(listed) == {'uses', 'effects', 'transitions', 'looks', 'easings', 'more'}
    assert listed['uses'] == list(effect_uses.USES) and listed['looks']['电影大片']['teal-orange'] == '青橙电影'
    assert set(list_effects('look')) == {'uses', 'looks', 'more'} and set(list_effects('easing')) == {'easings', 'more'}
    assert '遮挡' not in list_effects('look')['uses'] and '黑白' not in list_effects('transition')['uses']
    assert KINDS == ('effect', 'transition', 'look', 'easing')


def test_nothing_found_gives_the_near_names_and_the_uses():
    answer = list_effects('', 'gausian blor')
    assert answer['found'] == [] and 'gaussian_blur' in answer['nearest'] and '冲击' in answer['uses']
    answer = list_effects('', '完全不相干的东西')
    assert answer['found'] == [] and '没有' in answer['more'] and '冲击' in answer['uses']
