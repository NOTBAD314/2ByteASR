"""Read-only term discovery and guarded, span-specific edits for the source manuscript."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache

_HAN = re.compile(r'[\u3400-\u9fff]+')
_SHAPES = str.maketrans({char: family[0] for family in
                         ('未末', '己已巳', '土士', '祇祈', '日曰', '戊戌戍', '侯候', '辨辩辫', '辨辯辮') for char in family})


@lru_cache(maxsize=16384)
def _sounds(word):
    from pypinyin import lazy_pinyin
    syllables = tuple(lazy_pinyin(word))
    return syllables, tuple(re.sub(r'^(zh|ch|sh)', lambda match: match[0][0], part) for part in syllables)


@dataclass(frozen=True)
class Hit:
    key: str
    term: str
    offset: int
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Observation:
    source: str
    text: str
    quality: float | None
    identity: str
    thumbnail: str = ''


@dataclass(frozen=True)
class Group:
    forms: tuple[str, ...]
    hits: tuple[Hit, ...]
    reasons: tuple[tuple[int, str], ...]
    evidence: tuple[Observation, ...]

    @property
    def score(self):
        return sum(points for points, _ in self.reasons)


def discover(entries, evidence=None, known=()):
    """Find repeated spellings without crossing a language or a subtitle-text layer."""
    hits_by_word = defaultdict(list)
    candidates = defaultdict(set)
    known = set(known)
    for entry in entries:
        if entry.target.layer != 'original':
            continue
        lang = entry.target.language
        for run in _HAN.finditer(entry.text):
            for start in range(run.start(), run.end()-1):
                for size in range(2, min(4, run.end()-start)+1):
                    word = entry.text[start:start+size]
                    hits_by_word[lang, word].append(Hit(entry.key, word, start, entry.text, entry.start_ms, entry.end_ms))
    for lang, word in hits_by_word:
        candidates[lang, 'sound', _sounds(word)[1]].add(word)
        folded = word.translate(_SHAPES)
        candidates[lang, 'shape', folded].add(word)
    groups, seen = [], set()
    for (lang, kind, _signature), words in candidates.items():
        if len(words) < 2:
            continue
        word_set = frozenset(words)
        if (lang, word_set) in seen:
            continue
        seen.add((lang, word_set))
        hits = tuple(sorted((hit for word in words for hit in hits_by_word[lang, word]),
                            key=lambda hit: (hit.start, hit.key, hit.offset)))
        cues = {hit.key for hit in hits}
        if len(hits) < 3 or len(cues) < 2:
            continue
        counts = Counter(hit.term for hit in hits)
        matches = {word: {} for word in words}
        for key in sorted(cues):
            for observation in (evidence or {}).get(key, ()):
                for word in words:
                    if word in observation.text:
                        matches[word][observation.source, observation.identity] = observation
        forms = tuple(sorted(words, key=lambda word: (word not in known, -len(matches[word]), -counts[word],
                                                        hits_by_word[lang, word][0].start, word)))
        independent = {address: item for word in forms for address, item in matches[word].items()}
        exact = len({_sounds(word)[0] for word in words}) == 1
        reasons = [(10, '字长适配（2–4 字）'), (26 if exact else 16, '同音' if exact else ('字形相近' if kind == 'shape' else '近音（平翘舌）')),
                   (15, '独立出现 ≥ 2 句')]
        if sum(len({hit.key for hit in hits_by_word[lang, word]}) >= 2 for word in words) >= 2:
            reasons.append((12, '至少两种写法各跨两句'))
        if any(word in known for word in words):
            reasons.append((15, '已选词库含规范词'))
        for source, label, weight in [('OCR', 'OCR 识字置信度', 12), ('FireRed', 'FireRed 对齐置信度', 10)]:
            quality = max((item.quality for item in independent.values() if item.source == source and item.quality is not None), default=0)
            if quality > 0:
                reasons.append((round(weight*min(1, quality)), f'{label} {quality:.0%}'))
        groups.append(Group(forms, hits, tuple(reasons), tuple(independent.values())))
    return sorted(groups, key=lambda group: (-group.score, -len(group.hits), -len(group.forms[0]), group.forms))


def replacements(group, canonical, current):
    if canonical not in group.forms:
        raise ValueError('规范词不在候选组中')
    changes = defaultdict(list)
    for hit in group.hits:
        if current.get(hit.key) != hit.text or hit.text[hit.offset:hit.offset+len(hit.term)] != hit.term:
            raise ValueError('字幕已变更，请重新打开证据卡')
        changes[hit.key].append(hit)
    result = {}
    for key, hits in changes.items():
        text, end = current[key], len(current[key])
        for hit in sorted(hits, key=lambda item: -item.offset):
            if hit.offset + len(hit.term) > end:
                raise ValueError('同一句存在重叠词，请逐处核对')
            end = hit.offset
            text = text[:end] + canonical + text[end+len(hit.term):]
        if text != current[key]:
            result[key] = text
    return result


def project_evidence(project, entries, frames=None):
    from ..recognition.visual_context import CueSnapshot
    cues = {cue.id: cue for cue in project.cues}
    evidence = defaultdict(list)
    for entry in entries:
        cue = cues.get(entry.target.cue_id)
        if cue is None or entry.target.layer != 'original':
            continue
        for ref in cue.evidence_refs:
            row = project.asr_evidence.get(ref) or {}
            start = (row.get('firered_start') or 0)*1000
            end = (row.get('firered_end') or 0)*1000
            if row.get('firered_text') and end > start and end > cue.start_ms and start < cue.end_ms:
                evidence[entry.key].append(Observation('FireRed', row['firered_text'],
                    row.get('firered_alignment_confidence'), str(ref)))
        if frames is not None:
            for frame in frames.near(CueSnapshot(entry.key, entry.text, entry.start_ms, entry.end_ms)):
                for index, line in enumerate(frame.lines):
                    evidence[entry.key].append(Observation('OCR', line.text, line.confidence,
                        f'{frame.span.path}:{frame.time_ms}:{index}', frame.thumbnail))
    return evidence
