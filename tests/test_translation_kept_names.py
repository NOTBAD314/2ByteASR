"""Which answers count as not translated (「译文不是所选语言」, issue #28, 2026-12-23).

A name, a title or a word the library keeps may stay in the source's script; a sentence that came back
untranslated may not. The reported line #1323 was not available: these are built cases.
"""
import pytest

from twobyteasr.subtitle_rules.subtitle_translation import validate_translation
from twobyteasr.subtitle_rules.translation_language import known_names

# (source, answer[, target, source language]); Japanese to Simplified Chinese when not named.
GOOD = [
    ('東京', '东京'), ('東京', '東京'), ('世界', '世界'), ('12月', '12月'), ('12月。', '12月。'), ('100%', '100%'), ('HP', 'HP'), ('ＯＫ！', 'OK!'), ('OK', 'OK'),
    ('BOSS', 'BOSS'), ('鳴潮', '鸣潮'), ('鳴潮', '鳴潮'), ('漂泊者', '漂泊者'), ('123', '123'), ('2026年12月23日', '2026年12月23日'), ('50%', '50%'), ('あっ', '啊'),
    ('あっ', 'あっ'), ('え？', '？'), ('え？', 'え？'), ('うわー！', 'うわー！'), ('んー', '嗯'), ('っ！', '！'), ('はい、OK', 'OK'), ('GGです', 'GG'), ('ピカチュウ！', '是ピカチュウ！'),
    ('ピカチュウ！', 'ピカチュウ！'), ('さくらちゃん待って', 'さくらちゃん等一下'), ('ミカさん、おはよう', 'ミカ，早上好'), ('Vtuberの兎田ぺこらです', '我是Vtuber兎田ぺこら'), ('「となりのトトロ」見た？', '你看过「となりのトトロ」吗？'),
    ('ヤバい', '糟糕'), ('100億。', '100亿。'), ('100億。', '100億。'), ('12月ですね', '是12月呢'), ('マジで？', '真的？'), ('3', '3'),
    ('３月', '3月'), ('12月', '十二月'), ('期待', '期待'), ('BOSS戦', 'BOSS战'), ('ミカちゃんの番', '轮到ミカちゃん了'), ('草', '草'), ('w', 'w'), ('www', 'www'),
    ('「ありがとう」って言った', '他说了「ありがとう」'), ('MMRが2000', 'MMR 2000'), ('A3', 'A3'), ('レアアイテムゲットした', '拿到稀有道具了'),
    ('GG WP everyone', 'GG WP各位', 'zh-Hans', 'en'),
    ('Star Rail', 'Star Rail', 'zh-Hans', 'en'), ('December 23', '12月23日', 'zh-Hans', 'en'), ('OK', 'OK', 'zh-Hans', 'en'),
    ('나는 간다', '我走了', 'zh-Hans', 'ko'), ('12월', '12月', 'zh-Hans', 'ko'), ('루피 왔다', '루피来了', 'zh-Hans', 'ko'), ('私は漂泊者が好き', 'I love 漂泊者', 'en', 'ja'),
    ('原神が好き', 'I love 原神', 'en', 'ja'), ('三比二', '3:2', 'ko', 'zh'), ('三比二', '3:2', 'ru', 'zh'), ('100%', '100%', 'ja', 'zh'),
    ('注意', '注意', 'ja', 'zh'), ('12月', '12月', 'ja', 'zh'), ('十二月', '12月', 'ja', 'zh'), ('漂泊者', '漂泊者', 'ja', 'zh'), ('世界', '世界', 'ja', 'zh'),
    ('早上好', 'おはよう', 'ja', 'zh'), ('OK，好的', 'OK', 'en', 'zh'), ('100', '100', 'de', 'ja'), ('50%', '50 %', 'fr', 'ja'), ('GG', 'GG', 'ko', 'en'),
    ('ＢＯＳＳ', 'BOSS'), ('「進撃の巨人」が好き', '喜欢「進撃の巨人」'), ('『ワンピース』最高', '『ワンピース』最棒了'), ('ルフィ！', '路飞！'), ('えっと', '那个'), ('ふふっ', '呵呵'),
    ('ははは', '哈哈哈'), ('おお', 'おお'), ('東京タワー', '东京塔'),
]
NOT_TRANSLATED = [
    ('今日はいい天気ですね', '今日はいい天気ですね'), ('今日はいい天気ですね', '今日はいい天气ですね'), ('やばい', 'やばい'), ('やばい', 'Oh no'), ('やばい', 'やばいよね'), ('ありがとうございます', 'ありがとうございます（谢谢）'),
    ('回復して！', '回復して！ください'), ('レアアイテムゲットした', 'レアアイテムゲット了'), ('東京行こう', '東京行う'), ('そうですね', 'そうですね'), ('はい', 'はい'), ('いいえ', 'いいえ'), ('待って', '待って'),
    ('ちょっと待って', 'ちょっと待って'), ('敵が来た', '敵が来た'), ('敵が来たよ', '敵が来た'), ('俺がやる', '俺がやる'), ('ドラゴンを倒した', 'ドラゴンを倒した'), ('ドラゴンを倒した', 'ドラゴンを打倒了'),
    ('We need to grab the shield first', 'We need to grab the shield first', 'zh-Hans', 'en'), ('hello', 'hello', 'zh-Hans', 'en'),
    ('Good morning everyone', 'Good morning everyone', 'zh-Hans', 'en'), ('这个技能很好', '这个技能 is good', 'en', 'zh'),
    ('今天天气很好我们走吧', '今天天气很好我们走吧', 'en', 'zh'), ('今天天气很好我们走吧', '今天天气很好我们走吧', 'ja', 'zh'), ('나는 지금 간다', '나는 지금 간다', 'zh-Hans', 'ko'),
    ('やった！勝った！', 'やった！勝った！'), ('さくらが来た', 'さくらが来た'), ('お前はもう死んでいる', 'お前はもう死んでいる'), ('12月に行きます', '12月に行きます'), ('12月に行きます', '12月去行きます'),
    ('スキル使ってダメージ出した', '使用スキル造成ダメージ'), ('しんどい、もう無理', 'しんどい，已经不行了'), ('ガチャを引いてレアキャラが出た', '抽ガチャ出了レアキャラ'),
    ('にげろ、早く', 'にげろ，快点'), ('ボスのパターンを覚えた', '记住了ボス的パターン'), ('リスナーのみんなありがとう', '谢谢リスナー大家'), ('とりあえず、行こう', 'とりあえず，走吧'),
    ('リスナーさんありがとう', '谢谢リスナー了哦'), ('たくさん食べた', 'たくさん吃了'), ('もうちゃんとして', 'もう好好做'), ('ゲームオーバー！', '是ゲームオーバー！'),
    ('Enemy Spotted North', 'Enemy Spotted North', 'zh-Hans', 'en'), ('Final Boss Fight', 'Final Boss Fight', 'zh-Hans', 'en'), ('Left Side Clear', 'Left Side Clear', 'zh-Hans', 'en'),
    ('ありがとう', 'ありがとう'), ('おはよう', 'おはよう'), ('すごいね', 'すごいね'), ('100億もらった', '100億もらった'),
]


def _judge(source, output, target='zh-Hans', language='ja', **options):
    return validate_translation(source, output, target, language, **options)


@pytest.mark.parametrize('row', GOOD, ids=lambda row: f'{row[0]} {row[1]}')
def test_a_good_answer_is_not_refused(row):
    assert _judge(*row) is None


@pytest.mark.parametrize('row', NOT_TRANSLATED, ids=lambda row: f'{row[0]} {row[1]}')
def test_an_untranslated_answer_is_refused(row):
    assert _judge(*row)


def test_a_word_the_library_keeps_may_come_back_unchanged():
    terms = [dict(source='やみのま', target='やみのま', aliases=[], target_aliases=[])]
    assert _judge('やみのま！', 'やみのま！') == 'echo_source' and _judge('やみのま！', 'やみのま！', terms=terms) is None
    assert _judge('みんな、やみのま！', '大家やみのま！', terms=terms) is None


@pytest.mark.parametrize('source, output, name', [
    ('シルバーウルフ来た', 'シルバーウルフ来了', 'シルバーウルフ'), ('さくら、待って', 'さくら，等等', 'さくら'), ('ﾋﾟｶﾁｭｳ来た', 'ピカチュウ来了', 'ピカチュウ'),
    ('今日はドラゴンクエストをやります', '今天玩ドラゴンクエスト', 'ドラゴンクエスト'), ('ワンピース最高', 'ワンピース最棒了', 'ワンピース')])
def test_a_kana_name_needs_something_that_says_it_is_one(source, output, name):
    assert _judge(source, output) == 'japanese_output'
    assert _judge(source, output, names=known_names([f'今日の{name}さんは強い'])) is None      # called so in another caption
    assert _judge(source, output, names=known_names([], [name])) is None                        # a speaker of the project
    assert _judge(source, output, terms=[dict(source=name, target=name, aliases=[], target_aliases=[])]) is None


def test_ordinary_words_of_a_project_are_no_names():
    assert known_names(['スキルさん', 'リスナーさんありがとう', 'たくさんある', 'もうちゃんとして', 'しんどいと言いながら', '俺はしんどいです', '俺はプロです', 'みなさん']) == frozenset()
    assert {'さくら', 'ミカ', 'アオイ', 'ぺこら'} <= known_names(['今日のさくらちゃん', 'ミカちゃんと行く', 'どうも、アオイです', 'ぺこらと申します'])


def test_a_title_in_capitals_needs_the_library():
    assert _judge('Honkai Star Rail', 'Honkai Star Rail', 'zh-Hans', 'en') == 'echo_source'
    terms = [dict(source='Honkai Star Rail', target='Honkai Star Rail', aliases=[], target_aliases=[])]
    assert _judge('Honkai Star Rail', 'Honkai Star Rail', 'zh-Hans', 'en', terms=terms) is None


def test_the_reason_names_the_first_thing_to_repair():
    """Copied text, then language, names, numbers: an untranslated line with a number is no number problem."""
    terms = [dict(source='漂泊者', target='漫游者', aliases=[], target_aliases=[])]
    assert _judge('漂泊者が3人来た', '漂泊者が3人来た', terms=terms) == 'echo_source'
    assert _judge('漂泊者が3人来た', '漂泊者が4人来ました', terms=terms) == 'japanese_output'
    assert _judge('漂泊者が3人来た', '来了4个旅人', terms=terms).startswith('terminology_mismatch')
    assert _judge('漂泊者が3人来た', '来了4个漫游者', terms=terms) == 'number_mismatch'
