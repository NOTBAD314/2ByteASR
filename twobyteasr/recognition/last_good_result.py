"""A failed check costs the lines it is about, never the finished recognition.

Until 2026-12-12 any check after the transcript existed could end the task with
no subtitles at all: at least twelve times between October and December, for ten
different reasons. Here the step before the failed one is delivered instead, the
lines concerned are listed for a person, and the reason stays in the task log.

Nothing on this page invents text or times. What is delivered is either the
result of the previous step or the recognized sentence with its own times.
"""
from __future__ import annotations

import copy
import math

CHECK = '字幕待确认'
GROUPING = '断句待重试'
PENDING_ROWS = 40
KEPT_ORIGIN = 'source_retained_after_local_rejection'


def cancelled(error):
    """The user's stop and a file without speech are answers, not failed checks."""
    return type(error).__name__ in {'CancelledError', 'NoSpeechDetected'}


def has_words(text):
    return any(char.isalnum() for char in str(text or ''))


def _reason(error):
    from .cache import redact_runtime_secrets
    return str(redact_runtime_secrets(f'{type(error).__name__}: {error}'))[:300]


def recognized_lines(segments):
    """One caption per recognized sentence: its own words, its own times."""
    from .transcript_data import SubtitleCue
    cues = []
    for row in sorted(segments, key=lambda r: (r.start, r.end, r.segment_id)):
        if not has_words(row.text):
            continue
        cue = SubtitleCue(len(cues) + 1, float(row.start), float(row.end), row.text,
                          bool(getattr(row, 'timing_locked', False)), row.speaker or 'S00')
        cue.source_spans = [dict(source_id=row.segment_id, char_start=0, char_end=len(row.text), raw_text=row.text,
                                 index_unit='python_unicode_codepoint', source_time=[row.start, row.end])]
        cue.timing_basis = 'original_source_sentence'
        cue.grouping_origin = KEPT_ORIGIN
        cues.append(cue)
    return cues


def readable_lines(segments, tokens=()):
    """The recognized sentences, the over-long ones cut by the local rules (no AI).

    Each sentence is cut and checked alone: one that cannot be cut stays whole and the others
    are still readable. Chinese and Japanese only; the other languages keep their sentences.
    """
    from ..subtitle_rules.grouping import _locally_split_retained
    from ..subtitle_rules.grouping_contract import attach_grouping_spans
    from .cache import record_run_event
    rows, lines, cut = {row.segment_id: row for row in segments}, [], 0
    for cue in recognized_lines(segments):
        # The cutting helpers write notes on the row they are given: theirs is a copy.
        row = copy.deepcopy(rows[cue.source_spans[0]['source_id']])
        pieces = None
        try:
            pieces = _locally_split_retained([row], [cue], tokens=tokens)
            if pieces and len(pieces) > 1:
                pieces = attach_grouping_spans([row], pieces)
        except Exception as error:  # noqa: BLE001 - the whole sentence is valid without the cut
            if cancelled(error):
                raise
            pieces = None
        if not pieces or len(pieces) < 2:
            lines.append(cue)
            continue
        cut += 1
        for piece in pieces:
            piece.grouping_origin = KEPT_ORIGIN
        lines.extend(pieces)
    for number, cue in enumerate(lines, 1):
        cue.cue_id = number
    record_run_event('recognized_sentences_cut_locally', sentences=len(rows), cut=cut, cues=len(lines))
    return lines


def legal_times(cue, audio_seconds=None):
    return (math.isfinite(cue.start) and math.isfinite(cue.end) and 0 <= cue.start < cue.end
            and not (audio_seconds and cue.start >= audio_seconds))


def repair_times(cues, audio_seconds=None, fps=30):
    """Give a caption with impossible times its sentence's own times. Returns the changed ones."""
    frame, changed = 1 / max(1.0, float(fps or 30)), []
    for cue in cues:
        if legal_times(cue, audio_seconds):
            if audio_seconds and cue.end > audio_seconds:
                if cue.end > audio_seconds + .1:
                    changed.append(cue)
                cue.end = float(audio_seconds)
            continue
        times = [t for span in getattr(cue, 'source_spans', None) or () for t in span.get('source_time') or ()
                 if isinstance(t, (int, float)) and math.isfinite(t)]
        start = min(times) if times else cue.start if math.isfinite(cue.start) else 0.0
        end = max(times) if times else cue.end if math.isfinite(cue.end) else start
        last = max(0.0, float(audio_seconds) - frame) if audio_seconds else None
        cue.start = max(0.0, start if last is None else min(start, last))
        cue.end = max(cue.start + frame, end if not audio_seconds else min(end, float(audio_seconds)))
        changed.append(cue)
    return changed


def flag(cue, reason):
    cue.kept_unchecked = reason


def report_flagged(cues, legacy):
    """List the kept lines once their final numbers and times are known."""
    count = 0
    for cue in cues:
        reason = getattr(cue, 'kept_unchecked', '')
        if reason:
            legacy.add_review_item(cue.start, CHECK, reason, cue.text, priority=3,
                                   cue_id=cue.cue_id, severity='warning', kept_result=True)
            del cue.kept_unchecked
            count += 1
    return count


def grouped(run, segments, legacy, context, use_ai, tokens=()):
    """Line breaking, or the recognized sentences cut by the local rules when it fails as a whole."""
    from ..providers.asr_provider_snapshot import GroupedBatchResult
    pending_before = len(context.grouping_pending)
    try:
        value = run()
        if value or not any(has_words(row.text) for row in segments):
            return value
        raise ValueError('断句没有给出任何字幕')
    except Exception as error:
        if cancelled(error):
            raise
        cues = readable_lines(segments, tokens)
        if not cues:
            raise
        reason = _reason(error)
        del context.grouping_pending[pending_before:]
        result = GroupedBatchResult(cues, origin='fallback', data_validated=True, result_status='unresolved')
        if use_ai:
            rows = sorted(segments, key=lambda r: (r.start, r.end, r.segment_id))
            # Small ranges: one that fails again does not take the others with it.
            result.pending_ranges = [
                dict(batch_id=f'whole-{n // PENDING_ROWS + 1}', source_segment_ids=[r.segment_id for r in part],
                     start=min(r.start for r in part), end=max(r.end for r in part), reason='grouping_stage_failed')
                for n in range(0, len(rows), PENDING_ROWS) if (part := rows[n:n + PENDING_ROWS])]
            context.grouping_pending.extend(result.pending_ranges)
        legacy.add_review_item(0.0, GROUPING,
                               '断句这一步没有完成，字幕先按识别出的原句分条，太长的由本机规则切开，文字一个不少；可以重新断句。',
                               priority=3, severity='warning', kept_result=True)
        legacy.record_run_event('last_good_result_kept', step='grouping', error=reason, cues=len(cues), use_ai=bool(use_ai))
        print(f'   [保住结果] 断句没有完成（{reason}），先按识别原句分条，太长的由本机规则切开。', flush=True)
        return result


def finalized(run, before, segments, legacy, *, audio_seconds=None, fps=30):
    """Final display timing, or the lines line breaking produced when it fails as a whole."""
    before = copy.deepcopy(list(before))
    try:
        return run()
    except Exception as error:
        if cancelled(error):
            raise
        try:
            lost = bool(legacy.final_text_conservation_differences(before, segments)) if segments else False
        except Exception:  # noqa: BLE001 - an unusable comparison means the sentences themselves are safer
            lost = True
        cues = recognized_lines(segments) if lost or not before else before
        if not cues:
            raise
        reason = _reason(error)
        repaired = repair_times(cues, audio_seconds, fps)
        cues.sort(key=lambda c: (c.start, c.end, str(c.speaker)))
        for index, cue in enumerate(cues, 1):
            cue.cue_id = index
        for cue in repaired:
            flag(cue, '这一条的时间不合理，已改用识别时的语音时间，请听一下。')
        report_flagged(cues, legacy)
        legacy.add_review_item(0.0, CHECK,
                               '最后整理字幕时间这一步没有完成，已保留' + ('识别出的原句' if lost else '断句后的字幕')
                               + '；文字没有丢，个别字幕可能消失得早一点。',
                               priority=3, severity='warning', kept_result=True)
        legacy.record_run_event('last_good_result_kept', step='final_timing', error=reason, cues=len(cues),
                                basis='recognized_lines' if lost else 'grouped', repaired_times=len(repaired))
        print(f'   [保住结果] 锁定时间轴没有完成（{reason}），已保留上一步的 {len(cues)} 条字幕。', flush=True)
        return cues


def optional(run, cues, legacy, *, step, category='', detail='', default=None):
    """An improvement that may fail: the captions go back to what they were before it."""
    cues = cues if isinstance(cues, list) else None
    before = [(cue, copy.copy(vars(cue))) for cue in cues or ()]
    try:
        return run()
    except Exception as error:
        if cancelled(error):
            raise
        for cue, fields in before:
            vars(cue).clear()
            vars(cue).update(fields)
        if cues is not None:
            cues[:] = [cue for cue, _fields in before]
        reason = _reason(error)
        if category:
            legacy.add_review_item(0.0, category, detail, priority=2, severity='warning', kept_result=True)
        legacy.record_run_event('last_good_result_kept', step=step, error=reason, cues=len(before))
        print(f'   [保住结果] {step} 没有完成（{reason}），字幕维持这一步之前的样子。', flush=True)
        return default
