"""Read a finished recording-file result without throwing a paid recording away over one bad entry.

The sentences are the transcript: every character of them is kept. The words only say where some of those characters
were heard, so a word that says nothing or has no usable clock is left out and counted. 2026-12-31: a 10 h 46 min job
was recognized, paid for and saved, and then refused because of one word without text.

What cannot be read as this recording's transcript is still an error: sentences that are no objects, text that is no
text, times outside the recording. The saved file itself is never changed; this works on a copy in memory.
"""
from __future__ import annotations

import math

from .mai_transcribe import is_point_mark
from .qwen31_asr import ASRProtocolError, seconds

# A word of no length joins one it touches. A sentence of no length gets this much room, marked as not measured.
TOUCHING_MS = 100
POINT_SENTENCE_MS = 400
SENTENCE_REACH_MS = 500
SENTENCE_ENDS = '。？！.?!…'


def _said(word):
    """Text and punctuation of a word, with null as nothing; None when either is not text at all."""
    text = word.get('text') if word.get('text') is not None else word.get('word')
    parts = ['' if part is None else part for part in (text, word.get('punctuation'))]
    return parts if all(isinstance(part, str) for part in parts) else None


def _joined(first, second):
    """Two touching words as one, over the time that was measured for either."""
    return dict(first, begin_time=min(first['begin_time'], second['begin_time']),
                end_time=max(first['end_time'], second['end_time']),
                text=first['text'] + first['punctuation'] + second['text'], punctuation=second['punctuation'])


def _usable_words(sentence, count):
    words = sentence.get('words') or []
    if not isinstance(words, list) or not all(isinstance(word, dict) for word in words):
        raise ASRProtocolError('Filetrans词列表格式非法', 'parse_failed')
    kept, point = [], None

    def touches(a, b):
        return b['begin_time'] - a['end_time'] <= TOUCHING_MS and a.get('speaker_id') == b.get('speaker_id')

    for word in words:
        said = _said(word)
        clock = word.get('begin_time'), word.get('end_time')
        if said is None or any(type(t) not in (int, float) or not math.isfinite(t) for t in clock):
            count('discarded')
            continue
        lo, hi = max(sentence['begin_time'], clock[0]), min(sentence['end_time'], clock[1])
        if hi < lo:
            count('discarded')
            continue
        if not ''.join(said).strip():
            count('blank_words')
            continue
        if (lo, hi) != clock:
            count('clipped')
        word = {key: value for key, value in word.items()
                if key != 'word' and not (key == 'speaker_id' and value in (None, ''))}
        word.update(begin_time=lo, end_time=hi, text=said[0], punctuation=said[1])
        if lo < hi:
            if point is not None:
                if touches(point, word):
                    word = _joined(point, word)
                    count('joined_words')
                else:
                    count('discarded')
                point = None
            kept.append(word)
        elif is_point_mark(''.join(said)):
            count('point_marks')  # The sentence has it too.
        elif kept and point is None and touches(kept[-1], word):
            kept[-1] = _joined(kept[-1], word)
            count('joined_words')
        else:
            point = word if point is None else _joined(point, word)
    if point is not None:
        count('discarded')
    return kept


def _usable_sentences(transcript, duration, count):
    sentences = transcript.get('sentences')
    if sentences is None and not str(transcript.get('text') or '').strip():
        return []
    if not isinstance(sentences, list):
        raise ASRProtocolError('Filetrans句列表格式非法', 'parse_failed')
    kept = []
    for sentence in sentences:
        if not isinstance(sentence, dict):
            raise ASRProtocolError('Filetrans句格式非法', 'parse_failed')
        start, end = seconds(sentence.get('begin_time')), seconds(sentence.get('end_time'))
        if not 0 <= start <= end <= duration + .1:
            raise ASRProtocolError('Filetrans原生句时间非法或越出提交音频', 'invalid_timing')
        sentence = {key: value for key, value in sentence.items()
                    if not (key in {'speaker_id', 'sentence_id', 'channel_id'} and value in (None, ''))}
        sentence['words'] = _usable_words(sentence, count)
        text = sentence.get('text')
        if text is not None and not isinstance(text, str):
            raise ASRProtocolError('Filetrans句文字格式非法', 'parse_failed')
        if not (text or '').strip():
            text = ''.join(word['text'] + word['punctuation'] for word in sentence['words'])
            if not text.strip():
                count('empty_sentences')
                continue
            sentence['text'] = text
            count('sentences_from_words')
        if start == end:
            before = kept[-1] if kept else None
            if is_point_mark(text):
                if (before is not None and sentence['begin_time'] - before['end_time'] <= SENTENCE_REACH_MS
                        and sentence.get('speaker_id') in (None, before.get('speaker_id'))
                        and before['text'].rstrip()[-1:] not in SENTENCE_ENDS):
                    before['text'] += text.strip()
                count('point_marks')
                continue
            sentence.update(words=[], unmeasured=True)
            count('unmeasured_sentences')
        kept.append(sentence)
    for index, sentence in enumerate(kept):
        if sentence.get('unmeasured'):
            limit = min([duration * 1000] + [row['begin_time'] for row in kept[index + 1:index + 2]
                                             if row['begin_time'] > sentence['begin_time']])
            begin = max(0, min(sentence['begin_time'], limit - 1))
            sentence['end_time'] = min(begin + POINT_SENTENCE_MS, limit)
            sentence['begin_time'] = begin
    return kept


def validate_filetrans_result(payload, duration):
    """Check ``payload`` against the recording and leave only usable entries in it. Returns what was changed."""
    if not isinstance(payload, dict) or not isinstance(payload.get('transcripts'), list):
        raise ASRProtocolError('Filetrans结果缺少transcripts', 'parse_failed')
    repairs = dict(clipped=0, discarded=0)

    def count(name):
        repairs[name] = repairs.get(name, 0) + 1

    received = 0
    for transcript in payload['transcripts']:
        if not isinstance(transcript, dict):
            raise ASRProtocolError('Filetrans句列表格式非法', 'parse_failed')
        if transcript.get('channel_id') in (None, ''):
            transcript.pop('channel_id', None)
        received += len(transcript.get('sentences') or [])
        transcript['sentences'] = _usable_sentences(transcript, duration, count)
    if received and not any(transcript['sentences'] for transcript in payload['transcripts']):
        raise ASRProtocolError('Filetrans结果里没有一句带文字的内容', 'parse_failed')
    return repairs
