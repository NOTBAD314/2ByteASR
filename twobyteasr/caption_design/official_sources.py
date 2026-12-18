"""Allowlisted publications and a shared evidence-to-design vocabulary.

The directory identifies subjects and sources, never a layout or colour.
A design suggestion requires visible words in the retrieved document.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import re


@dataclass(frozen=True)
class Source:
    url: str
    markers: tuple[str, ...]


# Entries are direct publisher pages or named developer posts. No dynamic fetch targets.
CATALOG = (
    (('Noita', '诺伊塔', '諾伊塔'), (
        Source('https://www.noitagame.com/', ('Noita', 'pixel', 'spells')),
        Source('https://noitagame.com/', ('Noita', 'pixel', 'spells')),
    )),
    (('Minecraft', '我的世界', '我的世界Minecraft', 'Minecraft我的世界', '當個創世神'), (
        Source('https://www.minecraft.net/en-us/article/what-minecraft', ('Minecraft', 'sandbox', 'blocks')),
        Source('https://www.minecraft.net/en-us/article/block-week-grass', ('Minecraft', 'grass block', 'dirt')),
    )),
    (('Furina', '芙宁娜', '芙寧娜', '原神芙宁娜', '原神芙寧娜', 'Genshin Impact Furina', 'フリーナ'), (
        Source('https://blog.ja.playstation.com/2023/11/03/20231103-genshin/',
               ('原神', 'HoYoverse', 'フリーナ', '水元素')),
        Source('https://blog.ko.playstation.com/2023/11/06/20231027_genshinimpact/',
               ('원신', '미호요', '푸리나', '물 원소')),
    )),
    (('Zenless Zone Zero', '绝区零', '絕區零', 'ZZZ', '绝区零ZZZ', '絕區零ZZZ'), (
        Source('https://blog.playstation.com/?p=393593', ('Zenless Zone Zero','HoYoverse','New Eridu')),
        Source('https://blog.playstation.com/2025/05/23/zenless-zone-zero-version-2-0-launches-on-june-6/',
               ('Zenless Zone Zero','HoYoverse','New Eridu')),
    )),
)
URLS = frozenset(s.url for _, group in CATALOG for s in group)


def normalized(term):
    return re.sub(r'[\s·《》「」（）()]', '', term.casefold()).removesuffix('风格').removesuffix('風格').removesuffix('style')


def lookup(term):
    name = normalized(term)
    for aliases, group in CATALOG:
        if any(normalized(a) == name for a in aliases):
            return aliases[0], group
    return '', ()


# Shared across all publications. The evidence column is a translation of
# matched wording. The last column is an explicit creative inference.
TRAITS = (
    (r'every pixel is (?:physically )?simulated', '逐像素物理模拟',
     '用清晰像素阶梯和颗粒传递运动，避免矢量圆润边或大面积模糊'),
    (r'spells? (?:you|as)', '法术', '聚焦一次施法轨迹，金紫能量逐点汇聚再释放'),
    (r'melt, burn, freeze|burn, explode or melt', '燃烧与熔融', '炽橙沿边缘点燃，熔滴受重力下落'),
    (r'coal mines?', '煤矿', '炭黑底色衬矿石亮点'),
    (r'blocky sandbox|made up of blocks', '方块沙盒', '以立方体、直角格和阶梯阴影组织字形，避开曲面与机械环'),
    (r'blocks can be broken, crafted, placed', '破坏、合成、放置方块', '方块逐格落位再分块崩解'),
    (r'side texture.{0,28}dirt below', '侧面有泥土纹理', '土褐侧面与草绿顶面分色，保持棱线清晰'),
    (r'grass will grow across', '草地蔓延', '让草绿从格边连续铺开'),
    (r'水元素|물 원소', '水元素', '深蓝与水蓝分层，银白水滴折光，避免误用尖刺冰片'),
    (r'舞台を仕切る|무대에서 공연', '舞台演出', '帷幕和聚光交替开合，以舞台主角的节拍揭字'),
    (r'二種類のアルケー|두 가지 아르케', '两种始基力', '深浅两相通过同一轮廓做明暗反转'),
    (r'客人を三体|손님 3명', '三位客人', '三处轻盈水珠依次登场，不叠加大徽章'),
    (r'水の歌い手|물들의 가수', '水的歌者', '用音波涟漪呼应收尾'),
    (r'urban fantasy', '都市幻想', '炭黑、荧光黄绿与白字形成街头标识反差，避免古典雕花'),
    (r'abnormal spherical dimension', '球形异常空间', '以局部轮廓扭曲与切口暗示空间吞噬'),
    (r'video store', '录像店', '以磁带、快进折角或扫描噪点传递模拟影像感'),
    (r'chain attacks', '连携攻击', '连续斜切急停，错位后锁定正文'),
    (r'Bangboos?', '邦布', '用成对短耳的负形暗示伙伴，避免把主体变成机械面罩'),
    (r'Hollows\b', '空洞', '通过切开负形营造层次'),
)


def extract(source, text):
    # Omit comment sections on developer blogs when available.
    text = text.split('Comments are closed')[0]
    if not all(word.casefold() in text.casefold() for word in source.markers):
        return []
    evidence = []
    suggestions = []
    for pattern, meaning, inference in TRAITS:
        match = re.search(pattern, text, re.I)
        if match:
            evidence.append(dict(quote=match[0], meaning=meaning))
            suggestions.append(inference)
    if not evidence:
        return []
    title = re.split(r'\s(?:Skip to|記事にスキップ|기사로 건너뛰기|-->)',text.lstrip('\ufeff '))[0][:110]
    return [dict(url=source.url, title=title, kind='official_page', scope='subject', verified=True,
                 excerpt=' · '.join(item['quote'] for item in evidence)[:330],
                 fact='、'.join(item['meaning'] for item in evidence),
                 evidence=evidence, suggestions=suggestions,
                 text_sha256=sha256(text.encode('utf8')).hexdigest())]


def notes(rows):
    facts = dict.fromkeys(item['meaning'] for row in rows for item in row.get('evidence', []))
    ideas = dict.fromkeys(item for row in rows for item in row.get('suggestions', []))
    if not facts:
        return []
    return ['已核实的发布方文字要点：'+'、'.join(facts),
            '美术推导（非官方色板或造型，可取舍，保持一个焦点）：'+'；'.join(ideas)]
