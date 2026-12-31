"""One HTML file to look at results without the application: no server, no network, no player.

It shows what the contract holds (levels, goals across the video, evidence, reasons) and searches every video
in the file. It is a demonstration and a review tool, not a part of the workbench.
"""
from __future__ import annotations

import json
from pathlib import Path

from ...subtitle_rules import chinese_script
from . import exports
from .contract import CHAPTER_LINKS, CONTENT_TYPES, DETAILS, EVENT_KINDS, PHASES, RELATION_KINDS, Understanding

DETAIL_LABELS = {'coarse': '粗略', 'standard': '标准', 'fine': '细分'}
FAMILIES = {'对战和排位': ('battle', 'ranked'), '介绍和分析': ('dex', 'character_review', 'creature_intro', 'skill', 'equipment', 'tutorial'),
            '抽卡': ('gacha',), '剧情': ('story',), '聊天和问答': ('chat', 'qa', 'multi_voice'), '等待和载入': ('waiting',)}
_TEMPLATE = Path(__file__).with_name('navigator.html')


def _simplified() -> tuple[str, str]:
    """Traditional characters and their simplified form, for folding a query the way the index does."""
    pairs = [(char, simple) for char in map(chr, range(0x4e00, 0x9fa6)) if (simple := chinese_script.to_simplified(char)) != char]
    return ''.join(a for a, _ in pairs), ''.join(b for _, b in pairs)


def _stamps(result: Understanding) -> dict:
    rows = {}
    for detail in DETAILS:
        text, problems = exports.youtube(result, detail)
        rows[detail] = {'youtube': {'text': text, 'note': '；'.join(problems) or '符合 YouTube 章节的条件：从 0:00 开始，至少 3 个，每个至少 10 秒'},
                        'bilibili': {'text': exports.bilibili(result, detail), 'note': '可贴在简介或评论；没有找到哔哩哔哩的正式格式说明，贴上后请点一个时间确认能跳转'}}
    return rows


def page(results: list[Understanding], *, note: str = '') -> str:
    if not results:
        raise ValueError('没有可以显示的影片')
    payload = {'videos': [{**result.to_dict(), 'exports': _stamps(result)} for result in results], 'fold': _simplified(), 'note': note,
               'labels': {'types': CONTENT_TYPES, 'events': EVENT_KINDS, 'phases': PHASES, 'links': CHAPTER_LINKS, 'relations': RELATION_KINDS,
                          'families': FAMILIES, 'details': DETAIL_LABELS}}
    # "<" never appears raw, so no caption can close the script element.
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    return _TEMPLATE.read_text(encoding='utf-8').replace('/*DATA*/', data, 1)
