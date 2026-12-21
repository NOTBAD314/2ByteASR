"""The demonstrations of 新手教学 by the question a newcomer asks (2026-11-27, draft B 「我想…」; on the page of
新手教学 since 2026-12-21): one card each, found by everyday words, nothing that reads like homework."""
from __future__ import annotations

import json
from pathlib import Path

from twobyteasr.app import tutorial_chapters
from twobyteasr.app.tutorial_centre import ICONS, KEYWORDS, QUESTIONS, matches, question


def found(typed: str) -> list[str]:
    return [chapter.id for chapter in tutorial_chapters.CATALOG if matches(chapter.id, typed)]


def test_every_chapter_is_one_question_with_its_own_icon():
    ids = [chapter.id for chapter in tutorial_chapters.CATALOG]
    assert set(QUESTIONS) == set(KEYWORDS) == set(ICONS) == set(ids)
    assert len({question(key) for key in ids}) == len(ids) == len(set(ICONS.values()))


def test_nothing_reads_like_homework():
    assert not any(text.strip()[:1].isdigit() or '章' in text or '未学' in text for text in QUESTIONS.values())


def test_search_finds_by_everyday_words_simplified_or_traditional():
    for typed in ('红线', '紅線', '折叠'):
        assert found(typed) == ['timeline'], typed
    assert 'cut' in found('剪掉') and 'cut' in found('剪輯') and 'speakers' in found('说话人')
    assert found('xyzzy') == [] and len(found('')) == len(tutorial_chapters.CATALOG)


def test_every_question_has_en_ja_and_traditional_chinese():
    catalogs = {lang: json.loads((Path('twobyteasr/locales') / f'{lang}.json').read_text('utf-8'))
                for lang in ('en', 'ja', 'zh-Hant')}
    assert not [(lang, text) for text in QUESTIONS.values() for lang, table in catalogs.items() if text not in table]
