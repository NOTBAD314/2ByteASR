"""Is a recognised line speech?  The voice detector is one witness, never the judge.

On public recordings with human transcripts (2026-12-26) the detector found
nothing under 1.0 % of the spoken lines with music behind them, 1.6 % of a copy
35 dB quieter and 14 % of one 45 dB quieter. Those lines used to disappear
without a trace. A line now goes only when it is no speech at all, when there is
nothing to hear, or when its own recogniser doubts it and nobody else heard it.
"""
from __future__ import annotations

# How alike another recogniser's words have to be to count as hearing the line.
HEARD_SIMILARITY = .55
LOW_CONFIDENCE = .25

KEPT_UNCONFIRMED = 'voice_detector_silent'
REVIEW_DETAIL = '语音检测没有在这里听到人声，也没有另一个模型听到同样的话；文字先保留，请听一下'


def native_confidence(item):
    """The recogniser's own score, or None. 0.0 is what workers write for "not given"."""
    value = item.get('confidence') if hasattr(item, 'get') else item
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if 0.0 < value <= 1.0 else None


def nothing_to_hear(audio, start, end, sample_rate=16000):
    """True only when the recording itself is empty there (same limits as the FireRed windows)."""
    if audio is None:
        return False
    from .firered_api_review import silent_window
    left, right = max(0, round(start * sample_rate)), min(len(audio), round(end * sample_rate))
    return right <= left or silent_window(audio[left:right], False, True)


def judge_line(item, *, voice_seconds, duration, support=0.0, silent=False):
    """(keep, reason) for a line that has words in it.

    ``support`` is how alike another recogniser's words are (0 when none listened),
    ``silent`` whether the recording is empty under the line.
    """
    confidence = native_confidence(item)
    doubted = confidence is not None and confidence < LOW_CONFIDENCE
    voiced = voice_seconds >= min(.12, max(.01, duration) * .25)
    if support >= HEARD_SIMILARITY:
        return True, 'voice' if voiced else 'heard_by_another_recogniser'
    if doubted:
        return False, 'low_confidence_and_unsupported'
    if voiced:
        return True, 'voice'
    if silent:
        return False, 'nothing_to_hear'
    return True, KEPT_UNCONFIRMED


def record_lines(legacy, dropped, unconfirmed, *, stage, source=''):
    """Keep the full decision history. Only the review widget limits rows per page."""
    if dropped:
        legacy.record_run_event('dialogue_lines_dropped', stage=stage, source=source, count=len(dropped), lines=[
            dict(start=float(start), end=float(end), text=str(text), reason=reason)
            for start, end, text, reason in dropped])
    if not unconfirmed:
        return
    legacy.record_run_event('dialogue_lines_unconfirmed', stage=stage, source=source, count=len(unconfirmed), lines=[
        dict(start=float(row.start), end=float(row.end), text=str(row.text), segment_id=row.segment_id,
             reason=KEPT_UNCONFIRMED, source=getattr(row, "primary_source", "") or source)
        for row in unconfirmed])
    for row in unconfirmed:
        legacy.add_review_item(row.start, '多模型争议', REVIEW_DETAIL, row.text,
                               priority=2, segment_id=row.segment_id, reason=KEPT_UNCONFIRMED,
                               source=getattr(row, "primary_source", "") or source, stage=stage)
