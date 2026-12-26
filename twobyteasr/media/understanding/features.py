"""What one caption says on its own: words, names, subject evidence and possible events.

A caption's features depend on its text, the rules and the terms, and on nothing around it, so they are
cached by content: after an edit only the changed captions are read again. Everything that needs context
(is this 「没了」 a lost round or an empty bottle?) is decided later, from these.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .contract import key_of
from .lexicon import TermIndex, fold, words
from .rules_zh import ACTIVITY, EVENTS, GENRES, MENTION_ACTIVITY, RULES_VERSION, SHIFTS, UNFINISHED, asserted


@dataclass(frozen=True)
class CueFeatures:
    folded: str
    words: dict                     # content word or term -> weight
    mentions: tuple                 # (start, end, canonical, category)
    activity: dict                  # content type -> evidence
    activity_rules: tuple           # (content type, rule name, weight)
    events: tuple                   # (rule index, start, end)
    shift: float                    # how clearly the caption moves on to something else
    shift_rule: str
    unfinished: bool
    genres: tuple                   # genres whose vocabulary it uses


def read_cue(text: str, terms: TermIndex) -> CueFeatures:
    folded = fold(text)
    mentions = tuple(terms.find(folded))
    # Names are cut out first, so the word splitter cannot break them.
    rest, at = [], 0
    for start, end, *_ in mentions:
        rest.append(folded[at:start])
        at = end
    rest.append(folded[at:])
    bag = Counter(word for piece in rest for word in words(piece))
    weights = {word: 1.0 + .5 * (count - 1) for word, count in bag.items()}
    for *_, canonical, _category in mentions:
        weights[canonical] = 2.5
    activity: Counter = Counter()
    rules = []
    for kind, patterns in ACTIVITY.items():
        for name, weight, pattern in patterns:
            if pattern.search(folded):
                activity[kind] += weight
                rules.append((kind, name, weight))
    for *_, canonical, category in mentions:
        for kind, weight in MENTION_ACTIVITY.get(category, {}).items():
            activity[kind] += weight
    found = []
    for index, rule in enumerate(EVENTS):
        for match in rule.pattern.finditer(folded):
            if not rule.asserted or asserted(folded, match.start(), match.end()):
                found.append((index, match.start(), match.end()))
                break
    shift, shift_rule = 0.0, ''
    for name, weight, pattern in SHIFTS:
        if weight > shift and pattern.search(folded):
            shift, shift_rule = weight, name
    return CueFeatures(folded, weights, mentions, dict(activity), tuple(rules), tuple(found), shift, shift_rule,
                       bool(UNFINISHED.search(folded)),
                       tuple(name for name, genre in GENRES.items() if genre.evidence.search(folded)))


def read_all(cues, terms: TermIndex, terms_key: str, cache) -> list[CueFeatures]:
    return [cache.take('caption', key_of(RULES_VERSION, terms_key, cue.text, size=12), lambda: read_cue(cue.text, terms), keep=False)
            for cue in cues]
