"""Which lines recognition proofreading sends to the AI: the whole film, or only the doubtful ones.

The setting is ``switches.ai_polish_doubtful_only`` (default off: the whole film).
A doubtful line has at least one of these, all found on this computer:

* another recognizer heard something else;
* a glossary name that is close but not written exactly;
* low recognition confidence;
* Chinese that is not made of words (差行, 秦权), or one sound written two ways in the film (博登, 伯登);
* Latin letters inside a Chinese line.

A fluent sentence with a wrong word of the same sound looks fine to all of these when
there is no second recognizer. That is what this misses, and why the whole film stays the default.
Where nothing can be judged (no word list for the language, no second recognizer) the line is sent.
Measurements and the contract with the rest of the program: docs/architecture/proofread-scope.md.
"""
from __future__ import annotations

from collections import defaultdict
import re

RULE_VERSION = 'doubtful-lines-v1'
LOW_CONFIDENCE = 0.55        # the same limit as the disputed-line review
UNCOMMON_CHARACTER = 5000    # word-list frequency; 秦 2837, 差 7254, 的 318825
PLAIN_CHARACTER = 30000
RARE_WORD = 3
_HANZI = re.compile(r'[\u4e00-\u9fff]+')
_LATIN = re.compile(r'[A-Za-z]{2,}')
_PARTICLES = re.compile(r'[啊呀呢吧嗯呃哦噢喔哎诶欸唉嘛啦哈嘿哇]')

NEIGHBOUR_RULE = ('部分cue带before/after：它前一句、后一句的原文，只读，只用来理解语境；'
                  '不得修改，也不得把其中的字当作from。没有列出的句子不需要校对。')


def doubtful_only():
    from ..recognition.run_context import get_runtime_context
    settings = get_runtime_context().asr_settings_snapshot
    if not settings:
        import subtitle_core
        settings = subtitle_core.RUNTIME_SETTINGS
    return bool((settings.get('switches') or {}).get('ai_polish_doubtful_only'))


def _heard(text):
    """What two recognizers must agree on: no punctuation, particles, or way of writing a number."""
    from .number_fidelity import format_numbers
    from .text_rules import content_only
    return _PARTICLES.sub('', content_only(format_numbers(str(text))[0]))


def _runs(text):
    """The words of every Chinese stretch, from the word list only (no guessed new words)."""
    from .stutter_cleanup import _tokens
    return [[word for word, _start, _end in _tokens(run)] for run in _HANZI.findall(str(text))]


def _not_words(runs, frequency):
    for run in runs:
        for index, word in enumerate(run):
            if len(word) > 1:
                if frequency(word) <= RARE_WORD:
                    return True
            elif frequency(word) < UNCOMMON_CHARACTER and any(
                    len(other) == 1 and frequency(other) < PLAIN_CHARACTER
                    for other in run[max(0, index-1):index] + run[index+1:index+2]):
                return True
    return False


def _spelled_two_ways(lines, frequency):
    """Lines with a loose pair of characters whose sound is written differently elsewhere in the film."""
    from .text_similarity import phonetic_text
    spellings, places = defaultdict(set), defaultdict(set)
    for line_id, runs in lines:
        for run in runs:
            for word in run:
                if 1 < len(word) <= 4:
                    spellings[phonetic_text(word)].add(word)
            for left, right in zip(run, run[1:]):
                single = left if len(left) == 1 else right
                if min(len(left), len(right)) == 1 and len(left+right) <= 4 and frequency(single) < 4*UNCOMMON_CHARACTER:
                    spellings[phonetic_text(left+right)].add(left+right)
                    places[left+right].add(line_id)
    return {line_id for group in spellings.values() if len(group) > 1 for word in group for line_id in places[word]}


def glossary_doubts(segments, snapshot, scene, *, chunk=40):
    """Lines with a glossary name that is close but not exact: the places the request marks as suspects."""
    if not getattr(snapshot, 'libraries', ()):
        return set()
    from ..glossary.terminology_retrieval import retrieve_candidates
    from ..glossary.terminology_support import recall_gaps, suspicious_spans
    found = set()
    for start in range(0, len(segments), chunk):
        rows = segments[start:start+chunk]
        candidates = retrieve_candidates(snapshot, rows, scene=scene)
        found.update(row['cue_id'] for row in suspicious_spans(rows, candidates, recall_gaps(rows, candidates, snapshot=snapshot)))
    return found


def lines_to_send(segments, snapshot, scene):
    """(segments to send, {line id: reasons}), with the sentences around each sent line attached for reading."""
    from .language_rules import is_english, is_european, is_japanese, is_korean
    reasons = doubtful_lines(segments, glossary_lines=glossary_doubts(segments, snapshot, scene),
                             chinese=not (is_english() or is_european() or is_japanese() or is_korean()))
    sent = [row for row in segments if row.segment_id in reasons]
    for index, row in enumerate(segments):
        if row.segment_id not in reasons:
            continue
        around = {}
        for key, other in (('before', index-1), ('after', index+1)):
            if 0 <= other < len(segments) and segments[other].segment_id not in reasons:
                around[key] = segments[other].text
        if around:
            row.caption_arbitration['proofread_neighbours'] = around
    return sent, reasons


def neighbours(segment):
    """Read-only sentences around a sent line; a long line cut into windows brings its own."""
    if 'polish_request_span' in segment.caption_arbitration:
        return {}
    return segment.caption_arbitration.get('proofread_neighbours') or {}


def forget_neighbours(segments):
    for row in segments:
        row.caption_arbitration.pop('proofread_neighbours', None)


def not_sent_receipt(segment):
    """What the later steps read about a line the AI never saw."""
    segment.caption_arbitration.setdefault('terminology_polish', {}).update(
        input_text=segment.text, returned_edits=[], accepted_edits=[], rejected_edits=[], recall_gaps=[],
        suspects=[], suspect_results=[], response_state='not_sent')


def doubtful_lines(segments, *, glossary_lines=(), chinese=True):
    """{line id: reasons} for every line worth asking about; lines without a doubt are absent."""
    from .stutter_cleanup import word_frequency
    glossary_lines = set(glossary_lines)
    words = [(row.segment_id, _runs(row.text)) for row in segments] if chinese else []
    twice = _spelled_two_ways(words, word_frequency)
    runs = dict(words)
    result = {}
    for row in segments:
        reasons = []
        own = _heard(row.text)
        others = [text for text in (row.firered_text, row.qwen_asr_text, row.moss_text) if str(text or '').strip()]
        if any(_heard(text) != own for text in others):
            reasons.append('other_recognizer')
        if row.segment_id in glossary_lines:
            reasons.append('glossary')
        if row.confidence < LOW_CONFIDENCE:
            reasons.append('low_confidence')
        if chinese:
            if _not_words(runs[row.segment_id], word_frequency):
                reasons.append('not_words')
            if row.segment_id in twice:
                reasons.append('spelled_two_ways')
            if _LATIN.search(str(row.text)):
                reasons.append('latin')
        elif all(str(text) == str(row.text) for text in others):  # nothing, or only copies of this text
            reasons.append('cannot_judge')
        if reasons:
            result[row.segment_id] = tuple(reasons)
    return result
