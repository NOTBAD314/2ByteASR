"""Exact text/phonetic window scoring for one recognition pass."""
from difflib import SequenceMatcher
from functools import lru_cache
import re


_PLAIN_HAN = re.compile(r"[一-鿿]+").fullmatch


def cached_text(function, capacity=4096):
    cached = lru_cache(maxsize=capacity)(function)

    def apply(value):
        if type(value) is str and len(value) <= 4096:
            return cached(value)
        return function(value)

    return apply


def alignment_cleaner(legacy):
    clean = cached_text(legacy.clean_subtitle_text)
    if getattr(legacy.clean_subtitle_text, "__module__", "") != "twobyteasr.subtitle_rules.text_rules":
        return clean

    def apply(value):
        # All supported cleanup policies preserve an uninterrupted run of
        # basic Han ideographs. Punctuation, whitespace and other scripts
        # still take the language- and glossary-aware path.
        return value if type(value) is str and _PLAIN_HAN(value) else clean(value)
    return apply


def pronunciation_for_pass(phonetic_text):
    if getattr(phonetic_text, "__module__", "") != "twobyteasr.subtitle_rules.text_similarity":
        return cached_text(phonetic_text)

    @lru_cache(maxsize=1)
    def engine():
        # This is the converter used by pypinyin.lazy_pinyin with its default
        # options. Keep its actual word segmentation for polyphonic phrases.
        from pypinyin.core import Pinyin, UltimateConverter
        return Pinyin(UltimateConverter())

    @lru_cache(maxsize=4096)
    def phrase(word):
        from pypinyin import Style
        return "".join(engine().lazy_pinyin([word], style=Style.NORMAL, errors=list)).lower()

    @lru_cache(maxsize=4096)
    def sound(text):
        if _PLAIN_HAN(text):
            return "".join(phrase(word) for word in engine().seg(text))
        return phonetic_text(text)

    return sound


def alternate_matcher(legacy):
    original = getattr(legacy, "best_alternate_window", None)
    if getattr(original, "__module__", None) != "subtitle_core":
        return original
    content = cached_text(legacy.content_only)
    phonetics = pronunciation_for_pass(legacy.phonetic_text)

    @lru_cache(maxsize=8192)
    def short_matches(left, right):
        """Same recursive longest blocks as SequenceMatcher without junk.

        Longest block first, then earliest left position, then earliest right.
        The C substring search avoids building a right-hand position dictionary
        for every short candidate, preserving difflib's asymmetric tie breaking.
        """
        if left in right:
            return len(left)
        if right in left:
            return len(right)
        for size in range(min(len(left), len(right)), 0, -1):
            for i in range(len(left)-size+1):
                j = right.find(left[i:i+size])
                if j >= 0:
                    return size + short_matches(left[:i],right[:j]) + short_matches(left[i+size:],right[j+size:])
        return 0

    @lru_cache(maxsize=16384)
    def ratio(left, right):
        if left == right:
            return 1.0
        if max(len(left),len(right)) <= 48:
            return 2.0 * short_matches(left,right) / (len(left)+len(right))
        return SequenceMatcher(None, left, right, autojunk=False).ratio()

    @lru_cache(maxsize=8192)
    def similarities(primary, sound, window):
        a, b = ratio(primary, window), ratio(sound, phonetics(window))
        return max(a,b) * .75 + min(a,b) * .25

    def search(primary, alternate):
        if not primary or not alternate:
            return "", 0.0
        if primary in alternate:
            return primary, 1.0
        length = len(primary)
        sound = phonetics(primary)
        best, score = "", 0.0
        best_size = length + 3
        sizes = range(max(1,length-2), min(len(alternate),length+2)+1)
        # A strong near-length match prunes many shorter/longer windows.
        # Resolve equal scores by the original (size, offset) order.
        for size in sorted(sizes, key=lambda n: (abs(n-length),n)):
            penalty = abs(size-length) * .060
            bound = .75 + .25 * (2 * min(length,size)/(length+size)) - penalty
            if bound < score or (bound == score and size >= best_size):
                continue
            seen = set()
            for pos in range(len(alternate)-size+1):
                window = alternate[pos:pos+size]
                if window in seen:
                    continue
                seen.add(window)
                text_ratio = ratio(primary,window)
                upper = .75 + .25 * text_ratio - penalty
                if upper < score or (upper == score and size >= best_size):
                    continue
                value = similarities(primary,sound,window) - penalty
                if value > score or (value == score and value > 0 and size < best_size):
                    best, score, best_size = window, value, size
        return best, score

    recent = lru_cache(maxsize=2048)(search)

    def match(primary, alternate):
        left, right = content(primary), content(alternate)
        return (recent if max(len(left),len(right)) <= 4096 else search)(left,right)

    return match
