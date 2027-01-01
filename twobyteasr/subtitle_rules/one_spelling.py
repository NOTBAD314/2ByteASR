"""One spelling for one name: 冰狐宝 ×3, 冰虎宝 ×2, 冰狐堡 ×1 are the same creature, heard the same.

A recognizer writes a name it does not know with whatever characters sound right, and differently each time,
so correcting it takes one search per spelling (2027-01-01, user). Before line breaking the spellings of such
a name become the one used most, or the one in the glossary. Which spelling is *right* is not decided here.

Only what cannot be ordinary speech is touched: three or four characters, the same sound apart from the tone,
none of them common on its own, and for the name itself none of them part of a dictionary word. Words that
merely sound alike (权利／权力, 他是／她是) never get here. ``variant_unifier`` is the same search for a person,
who can judge; this one runs by itself and has to be right.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from copy import copy
from functools import lru_cache

from .chinese_script import to_simplified
from .stutter_cleanup import word_frequency
from .variant_unifier import _sounds

SIZES = (4, 3)                     # the longer name first
LEAST_HEARD = 3                    # all spellings together, in two sentences or more
COMMON_CHARACTER = 20_000          # 的 318825, 人 313209, 小 57969 … 王 19704, 宝 4496, 狐 542
_HAN = re.compile(r'[\u3400-\u9fff]+')


@lru_cache(maxsize=1 << 16)                    # the pieces of a long film ask for the same sentences again
def _names(text):
    """Every place of ``text`` that could be a name: (size, offset, no dictionary word in it).

    A dictionary word inside (冰壶宝) is enough for a rare spelling of a name, never for the name itself.
    """
    import jieba
    plain, places = to_simplified(text), []         # the dictionary is simplified; the length stays the same
    for run in _HAN.finditer(plain):
        edges, at = [], run.start()
        for word in jieba.cut(run.group(), HMM=False):
            edges.append((at, at + len(word)))
            at += len(word)
        ends = {end for _, end in edges}
        for index, (start, _) in enumerate(edges):
            for size in SIZES:
                word = plain[start:start + size]
                pieces = sum(edge[0] < start + size for edge in edges[index:index + size])
                if start + size in ends and pieces > 1 and len(set(word)) > 1 and not any(
                        word_frequency(char) >= COMMON_CHARACTER for char in word):
                    places.append((size, start, pieces == size))
    return tuple(places)


def find(texts, known=(), aliases=None):
    """``{spelling: the one to use}`` over the sentences of one recording.

    ``known`` are names spelled right (a glossary), heard here or not. ``aliases`` are misspellings the
    glossary corrects by itself, with their correction: nothing here may lead a name away from that.
    """
    texts, known, aliases, chosen = list(texts), set(known), aliases or {}, {}
    names = defaultdict(set)
    for word in known:
        if len(word) in SIZES and _HAN.fullmatch(word):
            names[_sounds(word)[0]].add(word)
    for size in SIZES:
        heard, unknown, sentences, first = Counter(), set(), defaultdict(set), {}
        for number, text in enumerate(texts):
            for length, offset, alone in _names(text):
                if length != size:
                    continue
                word = text[offset:offset + size]
                heard[word] += 1
                sentences[word].add(number)
                first.setdefault(word, (number, offset))
                if alone:
                    unknown.add(word)
        alike = defaultdict(list)
        for word in heard:
            alike[_sounds(word)[0]].append(word)
        for sound, words in alike.items():
            named = names[sound]
            if (len({*words, *named}) < 2 or sum(heard[word] for word in words) < LEAST_HEARD
                    or len(set().union(*(sentences[word] for word in words))) < 2):
                continue
            usable = named or {word for word in words if word in unknown}
            if len(named) > 1 or not usable or not unknown.intersection(words):
                continue                            # two names the user keeps apart, or no name at all
            best = min(usable, key=lambda word: (-heard[word], first.get(word, (0, 0))))
            if not named and heard[best] < 2:       # three spellings, once each: nothing to go by
                continue
            if any(aliases.get(word, best) != best for word in words):
                continue
            for word in words:
                if word != best and not any(word in longer for longer in chosen):
                    chosen[word] = best
    return chosen


def rewrite(text, spelled):
    """(the text with one spelling, [(start, end, from, to), …]); every change keeps its length."""
    if not spelled:
        return text, []
    found = [(hit.start(), hit.end(), hit.group(), spelled[hit.group()]) for hit in
             re.finditer('|'.join(sorted(map(re.escape, spelled), key=len, reverse=True)), text)]
    for start, end, _, name in found:
        text = text[:start] + name + text[end:]
    return text, found


def _glossary(snapshot):
    """(the names of the chosen libraries, {misspelling: name})"""
    terms = [term for library in getattr(snapshot, 'libraries', ()) or () for term in library.terms]
    return ({term.canonical for term in terms},
            {alias: term.canonical for term in terms if term.correction_enabled for alias in term.aliases})


def unify_segments(segments, snapshot, *, language, record=None, heard=(), settled=None):
    """The rows with one spelling per name, their words and receipts along with them. Chinese only.

    A long film arrives in pieces: ``heard`` are the sentences of the other pieces so far, and ``settled``
    (a set, kept between the pieces) holds the spellings already decided, so that the pieces agree.
    """
    from ..glossary.terminology import Resolution, TermHit, apply_resolution
    if language != 'zh':
        return segments
    known, aliases = _glossary(snapshot)
    spelled = find([*(segment.text for segment in segments), *heard], known | (settled or set()), aliases)
    if settled is not None:
        settled.update(spelled.values())
    rows, changed = [], []
    for segment in segments:
        text, found = rewrite(segment.text, spelled)
        if found:
            arbitration = dict(segment.caption_arbitration or {})
            arbitration['terminology_normalization'] = list(arbitration.get('terminology_normalization') or ())
            segment = copy(segment)
            segment.caption_arbitration = arbitration
            apply_resolution(segment, Resolution(text, tuple(
                TermHit(start, end, old, new, (), 'one_spelling') for start, end, old, new in found)), snapshot)
            changed.append(segment.segment_id)
        rows.append(segment)
    if changed and record is not None:
        record('one_spelling', spellings=spelled, changed_segments=changed)
    return rows if changed else segments
