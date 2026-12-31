"""Dependency-light text distance helpers shared across pipeline stages."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import re


def levenshtein(left, right):
    previous = list(range(len(right) + 1))
    for left_index, left_value in enumerate(left, 1):
        current = [left_index]
        for right_index, right_value in enumerate(right, 1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[right_index] + 1,
                    previous[right_index - 1] + (left_value != right_value),
                )
            )
        previous = current
    return previous[-1]


# 拼音转换是纯函数且全句音串在仲裁/共识/相似度多处反复重算（2026-09-03
# run eca757 实测：242 段的本地共识曾因此单核跑 8 分钟）。LRU 上限取足够
# 覆盖一次全音频的所有去重文本，避免无界增长。
@lru_cache(maxsize=131072)
def _phonetic_text_cached(text: str) -> str:
    # Lazy import keeps this low-level module out of subtitle_core's import cycle.
    from pypinyin import Style, lazy_pinyin
    # Keep the distance layer dependency-light: importing text_rules here
    # before subtitle_core boots creates a partially initialized correction
    # module. This is the same content alphabet as content_only.
    from twobyteasr.subtitle_rules.language_rules import CONTENT_CHAR_CLASS
    normalized = ''.join(re.findall(f'[{CONTENT_CHAR_CLASS}]+', str(text))).lower()
    return "".join(
        lazy_pinyin(
            normalized,
            style=Style.NORMAL,
            errors=lambda value: list(value),
        )
    ).lower()


def _readings(value):
    """What pypinyin takes from its phrase list: a list of its own that it writes to."""
    return [part.split('\x1f') for part in value.split('\x1e')] if type(value) is str else deepcopy(value)


def compact_phrase_readings():
    """Keep pypinyin's phrase list as strings: its 47,000 phrases are 190,000 lists that every full
    garbage collection walks, 70 ms on the UI thread each time, though they never change."""
    from pypinyin import converter, phrases_dict
    if converter.deepcopy not in (deepcopy, _readings):
        return                                  # another version of the library: leave it as it is
    converter.deepcopy = _readings              # its only use is the copy of an entry of this list
    phrases_dict.phrases_dict = converter.PHRASES_DICT      # the first copy of the same entries
    for phrase, readings in converter.PHRASES_DICT.items():
        if type(readings) is list:
            converter.PHRASES_DICT[phrase] = '\x1e'.join('\x1f'.join(part) for part in readings)


def phonetic_text(text):
    return _phonetic_text_cached(text if isinstance(text, str) else str(text))


__all__ = ["levenshtein", "phonetic_text"]
