"""Task-PCM speech coverage, independent of transport and language admission.

This module is stdlib-only so the isolated MOSS worker can load it by file
path without importing the GUI's native libraries.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
import unicodedata
from bisect import bisect_left,bisect_right
from difflib import SequenceMatcher

try:
    from .worded import Worded, joined
except ImportError:  # loaded by file path in the isolated worker, which words nothing
    Worded = joined = None

KEY = 'speech_coverage'
POLICY = 'speech-coverage-v4-layout-and-source-identity'
TOLERANCE = .25
MIN_GAP = 1.0
AUTO_CONFIDENCE = .85
# 2026-12-23: an online retry used to hear exactly the shrunken gap (0.25 s inside
# the neighbouring lines), so words were cut at both edges (无条件服从准|则,
# 富人把|千). It now hears this much of the neighbours; the answer is cut back
# to the hole on the provider's own word times.
API_CONTEXT_SECONDS = 1.0


def recovery_speaker(label):
    return str(label).startswith(('UNCONFIRMED_', 'RECOVERY_', 'LOCAL_'))


def fold_recovery_lanes(payload):
    """Speakers turned off: recovered rows join the primary's one lane.

    2026-11-22 (user): with Qwen Audio 3.1 speakers off, each recovered gap
    still opened its own ``RECOVERY_<sample>`` lane. The original label stays
    in ``recovered_speaker``; returns how many primary rows were moved.
    """
    rows = payload.get('segments') or []
    labels = {str(r.get('speaker') or 'S00') for r in rows if not recovery_speaker(r.get('speaker') or 'S00')}
    if len(labels) > 1:
        return 0
    lane = labels.pop() if labels else 'S00'
    moved = 0
    for field in ('segments', 'references'):
        for row in payload.get(field) or []:
            if isinstance(row, dict) and recovery_speaker(row.get('speaker') or ''):
                row['recovered_speaker'] = row['speaker']
                row['speaker'] = lane
                moved += field == 'segments'
    return moved


ENCLOSED_JOIN = .35          # one breath: the turn was not handed over
ENCLOSED_SECONDS = 4.
_SAID = re.compile(r'[。｡．.！？!?…]["”’」』）)]?\s*$')          # the sentence is over
_GOES_ON = re.compile(r'[，,、；;：:—-]\s*$')


def fold_enclosed_recovery(payload):
    """A gap filled in the middle of one person's sentence is not a new speaker.

    2026-12-23 (user, a two-hour MOSS PRO recording with 141 speaker labels): each filled gap had a
    label of its own, so a sentence with a few missing words became three lines of two people, and
    line breaking may never join across speakers. The words go to the speaker who is heard right
    before and right after them only when the sentence was still open, both joins are within a
    breath, nobody else speaks there, and the fill itself names one voice. A sentence is open when it
    ends in a comma, or in nothing where this transcript does write its full stops; a transcript
    without punctuation cannot say. A fill that ends a sentence itself may be somebody's answer.
    Anything else keeps its own label. The original label stays in ``recovered_speaker``; returns how many rows were moved.
    """
    rows = sorted((r for r in payload.get('segments') or [] if isinstance(r, dict)
                   and float(r.get('end') or 0) > float(r.get('start') or 0)),
                  key=lambda r: (float(r['start']), float(r['end'])))
    ends = [str(r.get('text') or '') for r in rows if not recovery_speaker(r.get('speaker') or '')]
    punctuated = 2 * sum(bool(_SAID.search(text) or _GOES_ON.search(text)) for text in ends) >= len(ends)
    owner, run, before = {}, [], None
    latest = 0.                                       # end of everything heard so far
    for row in rows:
        if recovery_speaker(row.get('speaker') or ''):
            run.append(row)
            continue
        if run and before is not None and (row.get('speaker') or 'S00') == (before.get('speaker') or 'S00'):
            chain = [before, *run, row]
            joined = all(-.05 <= float(b['start']) - float(a['end']) <= ENCLOSED_JOIN for a, b in zip(chain, chain[1:]))
            said = str(before.get('text') or '').strip()
            still_open = bool(said) and not _SAID.search(said) and (punctuated or bool(_GOES_ON.search(said)))
            if (joined and still_open and len({str(r['speaker']) for r in run}) == 1 and latest <= float(before['end']) + .05
                    and float(run[-1]['end']) - float(run[0]['start']) <= ENCLOSED_SECONDS
                    and not _SAID.search(str(run[-1].get('text') or ''))
                    and not any(r.get('background_music_evidence') or r.get('overlapping_speaker_conflict') for r in run)):
                for item in run:
                    owner[(float(item['start']), float(item['end']), str(item['speaker']))] = before.get('speaker') or 'S00'
        run, before = [], row
        latest = max(latest, float(row['end']))
    moved = 0
    for field in ('segments', 'references') if owner else ():
        for row in payload.get(field) or []:
            target = owner.get((float(row.get('start') or 0), float(row.get('end') or 0), str(row.get('speaker')))) if isinstance(row, dict) else None
            if target is not None:
                row['recovered_speaker'] = row['speaker']
                row['speaker'] = target
                moved += field == 'segments'
    return moved


def automatic_speech(region, *, anomalous=False):
    if region.get('processing_only') or region.get('confidence_bounds_verified') is False:
        return False
    if region.get('kind') in {'silence', 'music', 'effect', 'non_speech'}:
        return False
    if region.get('speech_verified'):
        return True
    # A single VAD posterior measures its own detector, not independent proof
    # that a missing transcript contains target speech (music can score high).
    return bool(region.get('speech_corroborated'))


def union(ranges, *, tolerance=0.0):
    ordered = []
    for value in ranges:
        start, end = (value['start'], value['end']) if isinstance(value, dict) else value
        start, end = float(start), float(end)
        if math.isfinite(start) and math.isfinite(end) and end > start:
            ordered.append((start, end))
    result = []
    for start, end in sorted(ordered):
        if result and start <= result[-1][1] + tolerance:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def subtract(ranges, covered, *, tolerance=0.0, minimum=0.0):
    """Subtract a union with a moving cursor, including nested/overlapping rows."""
    covered = union(covered)
    result, index = [], 0
    for start, end in union(ranges):
        cursor = start
        while index < len(covered) and covered[index][1] + tolerance <= start:
            index += 1
        scan = index
        while scan < len(covered) and covered[scan][0] - tolerance < end:
            low, high = covered[scan]
            if low - tolerance > cursor:
                result.append((cursor, min(end, low - tolerance)))
            cursor = max(cursor, high + tolerance)
            if cursor >= end:
                break
            scan += 1
        if cursor < end:
            result.append((cursor, end))
    return [(a, b) for a, b in result if b - a >= minimum]


def text_ranges(rows):
    ranges = []
    for row in rows:
        if isinstance(row, dict):
            text, start, end = row.get('text'), row.get('start'), row.get('end')
        else:
            text, start, end = row.text, row.start, row.end
        if str(text or '').strip():
            ranges.append((start, end))
    return union(ranges)


def pending(state):
    return [gap for gap in (state or {}).get('gaps', [])
            if gap.get('status') not in {'recovered', 'excluded', 'non_speech'}]


def _failed_attempt(gap):
    """The gap's latest word is an error. A later attempt that did return text settles earlier ones."""
    attempts = gap.get('attempts') or ()
    if attempts and not attempts[-1].get('error') and attempts[-1].get('covered_ranges'):
        return False
    return any(a.get('error') not in (None, '', 'no_usable_captions') for a in attempts)


def _recognized_text_lost(gap):
    """The recognizer wrote this line and the final captions do not hold it: that is missing speech."""
    if gap.get('reason') != 'downstream_text_loss' or not gap.get('text_absent'):
        return False
    return len(_content(''.join(str(r.get('text') or '') for r in gap.get('text_evidence') or ()))) >= MIN_INDEPENDENT_CHARS


def classify_state(state):
    """Reclassify legacy derived status without changing original receipts."""
    state = dict(state or {})
    if 'gaps' in state:
        state['gaps'] = copy.deepcopy(state['gaps'])     # the stage snapshots beside them are only read
    for gap in pending(state):
        evidence = gap.get('evidence') or {}
        failed = gap.get('error_category') or _failed_attempt(gap)
        reliable = (evidence.get('speech_verified') or evidence.get('speech_corroborated')
                    or _recognized_text_lost(gap))
        classification = gap.get('classification')
        if failed or classification == 'processing_failure':
            classification = 'processing_failure'
        elif reliable:
            classification = 'supported_speech_gap'
        else:
            classification = 'uncertain_speech'
        gap['classification'] = classification
        if classification == 'uncertain_speech':
            gap['status'] = 'needs_confirmation'
        elif classification == 'processing_failure':
            gap['status'] = 'failed'
    state['classification_policy'] = POLICY
    return state


STAGE_LABELS = dict(parsed_response='原始响应解析', response_generation='模型生成', window_merge='跨窗合并',
                    language_acceptance='语言接纳', speaker_filter_alignment='说话人筛选与对齐',
                    segmentation='断句', final_cues='最终字幕', deduplication='去重',
                    speaker_filter='说话人筛选', alignment='对齐')
REASON_LABELS = dict(speech_without_transcript='检测到疑似人声，缺少有效字幕', token_limit='输出达到预算',
    unfinished_transcript_tail='尾句未完整返回', unexpected_stop='生成异常结束',
    invalid_timestamp='返回时间戳异常', downstream_text_loss='上游文字在此阶段缺失',
    text_retained_timing_contracted='原文完整，时间范围收紧；尚未完成试听',
    parsed_text_lost_in_merge='已有识别文字在合并时缺失', content_blocked='服务内容安全审查拒绝',
    provider_no_words_with_speech_evidence='服务没有返回文字，但检测到疑似人声')
_GAP_LABELS = dict(supported_speech_gap='疑似漏识', processing_failure='处理失败', uncertain_speech='待试听')


def remaining_ranges(gap):
    """What is still missing, not the original gap (part of it may be recovered)."""
    rows = gap.get('remaining_ranges')
    return union(rows if rows else [[gap['start'], gap['end']]])


def _clock(seconds):
    millis = max(0, round(float(seconds)*1000))
    return f'{millis//3600000:02d}:{millis//60000%60:02d}:{millis%60000/1000:06.3f}'


_FAILURE_REASONS = (
    (('firered_unplaced_transcript',), 'FireRed 有重叠识别文字未能对齐，请核对原音'),
    (('timeout', 'timed out', '504', '超时'), '补录请求超时'),
    (('content_blocked', 'inspection', '安全审查', '内容安全'), '服务内容安全审查拒绝'),
    (('quota', 'arrears', '欠费', '额度', '余额'), '服务额度已用完'),
    (('rate_limit', '429', 'throttl', '限流'), '服务请求过于频繁'),
    (('auth', '401', '403', 'invalid_api_key'), '服务拒绝了密钥或权限'),
    (('connect', 'network', 'socket', 'ssl', '网络'), '连接服务失败'),
    (('token_limit',), '输出达到预算'), (('repetition_loop',), '模型重复输出，已中止'),
    (('unfinished_transcript_tail',), '尾句未完整返回'), (('unexpected_stop',), '生成异常结束'),
)


def _failure_reason(gap):
    said = [str(gap.get('error_category') or '')]
    for row in (*gap.get('processing_errors', ()), *reversed(gap.get('attempts', ()))):
        said += [str(row.get('error_category') or ''), str(row.get('error') or ''), *map(str, row.get('truncation_reasons', ()))]
    said.append(str(gap.get('reason') or ''))
    for text in filter(None, said):
        low = text.casefold()
        for marks, label in _FAILURE_REASONS:
            if any(mark in low for mark in marks):
                return label
    return '补录没有成功'


def gap_reason(gap):
    """One plain sentence: why this range is listed."""
    evidence = gap.get('evidence') or {}
    left = gap.get('remaining_evidence') or {}
    text = str(left.get('text') or '')
    if not text and not gap.get('recovered_ranges'):
        text = str((evidence.get('independent_text') or {}).get('text') or '')
    kind = gap.get('classification')

    def say(source, **values):
        return Worded(source, values)
    if kind == 'processing_failure':
        return say(_failure_reason(gap))
    if gap.get('reason') == 'downstream_text_loss':
        lost = ''.join(str(r.get('raw_text') or r.get('text') or '') for r in gap.get('text_evidence') or ())
        return say('识别时有「{text}」，最终字幕里没有', text=lost[:24]) if lost else say(REASON_LABELS['downstream_text_loss'])
    if kind == 'supported_speech_gap' and text:
        if left.get('basis') == 'independent_words_not_in_recovered_text':
            return say('FireRed 在这里听到「{text}」，补回的文字里没有', text=text[:24])
        if gap.get('retry_skipped') and not gap.get('attempts'):
            return say('FireRed 在这里听到「{text}」，主力转写没有这段文字；自动补录次数已用完，这一处还没有重试', text=text[:24])
        return say('FireRed 在这里听到「{text}」，主力转写没有这段文字', text=text[:24])
    hint = evidence.get('independent_hint') or evidence.get('independent_sound')
    if hint:
        return say('FireRed 在这里听到「{text}」，字数太少，不能确定是不是漏识', text=str(hint)[:24])
    if evidence.get('corroboration_spent'):
        return say('这一段的其他文字已补回，剩下的部分只检测到人声，两个模型都没有识别出文字')
    if gap.get('tail_without_text'):
        return say('从这里到片尾都没有字幕，但检测到疑似人声')
    return say(next((REASON_LABELS[part] for part in str(gap.get('reason') or '').split(',') if part in REASON_LABELS),
                    '原因见任务报告'))


def gap_facts(state, kinds=('processing_failure', 'supported_speech_gap')):
    """Number, seconds and place of what is still missing, for every page and report."""
    rows = [g for g in pending(classify_state(state)) if g['classification'] in kinds]
    rows.sort(key=lambda g: g['start'])
    return dict(count=len(rows), seconds=round(sum(b-a for g in rows for a, b in remaining_ranges(g)), 3),
                rows=[dict(id=g['id'], label=Worded(_GAP_LABELS[g['classification']]),
                           track=str(g.get('audio_lane_label') or ''), reason=gap_reason(g),
                           ranges=[list(r) for r in remaining_ranges(g)],
                           seconds=round(sum(b-a for a, b in remaining_ranges(g)), 3)) for g in rows])


def gap_line(row):
    """疑似漏识 00:06:07.410–00:06:08.440（1.03 秒）：…"""
    places = '、'.join(f'{_clock(a)}–{_clock(b)}' for a, b in row['ranges'])
    line = Worded('{label} {places}（{seconds} 秒）：{reason}', dict(
        label=row['label'], places=places, seconds=f"{row['seconds']:.2f}", reason=row['reason']))
    return joined((row['track'], line), ' · ') if row.get('track') else line


_REPORT_FIELDS = ('id', 'start', 'end', 'status', 'classification', 'reason', 'first_missing_stage', 'error_category',
                  'remaining_ranges', 'recovered_ranges', 'comparison', 'remaining_evidence', 'retry_skipped',
                  'tail_without_text', 'text_absent', 'audio_lane', 'audio_lane_label', 'nominated_by')


def report_state(state):
    """What is still missing, small enough for the saved report.

    The full state lives in the event file beside the report; a history page,
    a notification or another program reads only the report and must reach the
    same status, place and reason as the completion page.
    """
    gaps = []
    for gap in pending(classify_state(state)):
        evidence = gap.get('evidence') or {}
        row = {key: copy.deepcopy(gap[key]) for key in _REPORT_FIELDS if gap.get(key) not in (None, '', [])}
        row['evidence'] = {key: copy.deepcopy(evidence[key]) for key in (
            'speech_verified', 'speech_corroborated', 'corroboration_spent', 'independent_text', 'independent_hint',
            'independent_sound')
            if evidence.get(key)}
        if gap.get('text_evidence'):
            row['text_evidence'] = [dict(text=str(r.get('raw_text') or r.get('text') or '')[:120])
                                    for r in gap['text_evidence']]
        attempts = gap.get('attempts') or ()
        if attempts:
            row['attempts'] = [{key: a[key] for key in ('source', 'error', 'error_category', 'covered_ranges')
                                if a.get(key)} for a in attempts[-3:]]
        gaps.append(row)
    return dict(gaps=gaps, duration=(state or {}).get('duration'))


def counts(state):
    rows = pending(classify_state(state))
    return dict(speech_gap_count=sum(g['classification'] == 'supported_speech_gap' for g in rows),
                speech_failure_count=sum(g['classification'] == 'processing_failure' for g in rows),
                speech_confirmation_count=sum(g['classification'] == 'uncertain_speech' for g in rows))


_RECOVERABLE_PROCESSING_REASONS = {
    'token_limit', 'repetition_loop', 'unfinished_transcript_tail',
}
_PERMANENT_PROCESSING_CATEGORIES = {
    'content_blocked', 'quota_exhausted', 'cancelled', 'canceled',
}


def _recoverable_processing_failure(gap):
    """Allow bounded retries only for transient response-generation failures."""
    if gap.get('classification') != 'processing_failure' or gap.get('status') != 'failed':
        return False
    if gap.get('first_missing_stage') not in {'parsed_response', 'response_generation'}:
        return False
    if not any(end-start >= MIN_GAP for start, end in gap.get('remaining_ranges', ())):
        return False
    reasons = {part.strip().casefold() for part in str(gap.get('reason') or '').split(',')}
    for item in (gap, *gap.get('processing_errors', ()), *gap.get('attempts', ())):
        category = str(item.get('error_category') or '').casefold()
        if category and category not in _RECOVERABLE_PROCESSING_REASONS:
            return False
        if item.get('error') and not category and str(item['error']).casefold() not in _RECOVERABLE_PROCESSING_REASONS:
            return False
        reasons.add(category)
        reasons.update(str(part).casefold() for part in item.get('truncation_reasons', ()))
    if reasons & _PERMANENT_PROCESSING_CATEGORIES or not reasons & _RECOVERABLE_PROCESSING_REASONS:
        return False
    evidence = gap.get('evidence') or {}
    return bool(evidence.get('speech_verified') or evidence.get('speech_corroborated'))


def _overlaps(a, b):
    return min(a[1], b[1]) > max(a[0], b[0])


def make_state(speech, rows, *, duration, windows=(), excluded=(), source='vad', identity=''):
    """Unknown/energy-only VAD stays review-only. Explicit non-speech is omitted."""
    execution = getattr(speech, 'execution', {})
    detections = list(execution.get('detected_regions', ()))
    for shard in execution.get('shards', ()):
        detections.extend(shard.get('detected_regions', ()))
    regions = [dict(r) for r in [*speech, *detections] if not r.get('processing_only')
               and r.get('kind', 'speech') not in {'silence', 'music', 'effect', 'non_speech'}]
    spans = [(max(0.0, float(r['start'])), min(duration, float(r['end']))) for r in regions]
    failures = [w for w in windows if w.get('error') or w.get('error_category')
                or (not w.get('complete', True) and w.get('truncation_reasons'))]
    targets = spans + [(float(w['start']), float(w['end'])) for w in failures]
    missing = subtract(subtract(targets, excluded), text_ranges(rows), tolerance=TOLERANCE, minimum=MIN_GAP)
    gaps = []
    for start, end in missing:
        evidence = [r for r in regions if _overlaps((start, end), (float(r['start']), float(r['end'])))]
        affected = [w for w in windows if _overlaps((start, end), (float(w['start']), float(w['end'])))]
        anomalies = [w for w in affected if not w.get('complete', True)]
        confidence = max((float(r.get('confidence') or 0) for r in evidence), default=0)
        trained = any(r.get('detector') == 'firered_vad' for r in evidence)
        recoverable = bool(evidence) and all(automatic_speech(r, anomalous=bool(anomalies)) for r in evidence)
        reason = ','.join(sorted({reason for w in anomalies for reason in w.get('truncation_reasons', [])}))
        failed = [w for w in failures if w in affected]
        classification = ('processing_failure' if failed else
                          'supported_speech_gap' if recoverable else 'uncertain_speech')
        gap_id = hashlib.sha256(json.dumps([identity, round(start*16000), round(end*16000)]).encode()).hexdigest()[:24]
        gaps.append(dict(id=gap_id, start=start, end=end, reason=reason or 'speech_without_transcript',
            first_missing_stage='parsed_response', classification=classification,
            status='failed' if failed else 'pending' if recoverable else 'needs_confirmation',
            evidence=dict(source=source, confidence=confidence or None, trained_vad=trained,
                          anomalous_window=bool(anomalies), regions=copy.deepcopy(evidence),
                          speech_verified=any(r.get('speech_verified') for r in evidence),
                          speech_corroborated=any(r.get('speech_corroborated') for r in evidence)),
            processing_errors=[{k: w[k] for k in ('index', 'error', 'error_category', 'truncation_reasons') if k in w}
                               for w in failed],
            window_ids=[w.get('index', w.get('request_id')) for w in affected],
            attempts=[], recovery_source=None, recovered_ranges=[], remaining_ranges=[[start, end]]))
    return dict(policy=POLICY, clock='task_pcm_zero', duration=duration, identity=identity,
                speech_ranges=[list(r) for r in union(spans)], excluded_ranges=[list(r) for r in union(excluded)],
                speech_detectors=sorted({str(r.get('detector') or '') for r in regions}), gaps=gaps, stages=[])


def _content(text):
    return ''.join(c.casefold() for c in unicodedata.normalize('NFC',str(text or ''))
                   if unicodedata.category(c)[0] in 'LN')


def _text_snapshot(rows):
    result=[]
    for row in rows:
        get=row.get if isinstance(row,dict) else lambda k,d=None:getattr(row,k,d)
        text=_content(get('text',''))
        if not text:continue
        start=get('start',None);end=get('end',None)
        start=float(start if start is not None else get('start_ms',0)/1000)
        end=float(end if end is not None else get('end_ms',0)/1000)
        namespace='segment' if get('segment_id',None) is not None else 'cue' if get('cue_id',get('id',None)) is not None else 'derived'
        identity=get('segment_id',get('cue_id',get('id','')))
        if identity in ('',None):
            identity='asr-'+hashlib.sha256(json.dumps([get('speaker','S00'),start,end,text],ensure_ascii=False).encode()).hexdigest()[:20]
        result.append(dict(id=identity,namespace=namespace,raw_text=str(get('text','')),
            start=start,end=end,text=text,
            speaker=str(get('speaker',get('speaker_id','S00')) or 'S00'),
            source_spans=copy.deepcopy(get('source_spans',[]))))
    return result


def _part_chars(part):
    start=part.get('char_start');raw=part.get('raw_text')
    if type(start) is not int or not isinstance(raw,str):return None
    return {start+i:(_content(c) or c) for i,c in enumerate(raw) if unicodedata.category(c)[0] in 'LNM'}


def _retention_index(current):
    speakers={};direct={};mapped={};characters={};has_parts=set();segment_speakers=set();trusted_speakers=set()
    ordered_parts = {}
    conflicting_parts = set()
    for item in current:
        speaker=item['speaker'];speakers.setdefault(speaker,[]).append(item)
        direct.setdefault((speaker,item.get('namespace'),str(item['id'])),[]).append(item)
        if item.get('namespace')=='segment':segment_speakers.add(speaker)
        parts=item.get('source_spans') or []
        if not isinstance(parts,list):parts=[]
        if parts:has_parts.add(speaker)
        keys=set()
        for part in parts:
            if isinstance(part,dict):keys.add(str(part.get('source_id')))
        for key in keys:mapped.setdefault((speaker,key),[]).append(item)
        valid=bool(parts) and all(isinstance(p,dict) and _part_chars(p) is not None for p in parts)
        if valid and _content(''.join(p['raw_text'] for p in parts)) != item['text']:
            conflicting_parts.update((speaker, key) for key in keys)
        elif valid:
            trusted_speakers.add(speaker)
            for part in parts:
                key = (speaker, str(part.get('source_id')))
                ordered_parts.setdefault(key, []).append(part)
                characters.setdefault(key, {}).update(_part_chars(part))
    intervals={}
    for speaker,items in speakers.items():
        items.sort(key=lambda r:(r['start'],r['end'],str(r['id'])))
        maximum=float('-inf');prefix=[]
        for item in items:maximum=max(maximum,item['end']);prefix.append(maximum)
        intervals[speaker]=(items,[r['start'] for r in items],prefix)
    return dict(ordered_parts=ordered_parts,conflicting_parts=conflicting_parts,intervals=intervals,direct=direct,mapped=mapped,characters=characters,
                has_parts=has_parts,segment_speakers=segment_speakers,trusted_speakers=trusted_speakers)


def text_retained(row, current, *, index=None):
    """Prefer exact source characters, with one shared local interval index."""
    index=index or _retention_index(current);speaker=row['speaker']
    items,starts,prefix=index['intervals'].get(speaker,([],[],[]))
    low,high=row['start']-.5,row['end']+.5
    local=[r for r in items[bisect_right(prefix,low):bisect_left(starts,high)] if r['end']>low]
    unlinked=[r for r in local if not r.get('source_spans') and (r['text'] in row['text'] or row['text'] in r['text'])]
    if speaker not in index['has_parts'] and unlinked and ''.join(r['text'] for r in local).count(row['text'])==1:return True
    expected=row.get('source_spans') or ([dict(source_id=row['id'],char_start=0,raw_text=row.get('raw_text',''))]
                                       if row.get('namespace')=='segment' else [])
    complete=all(isinstance(p,dict) and isinstance(p.get('raw_text'),str) for p in expected) and _content(''.join(p['raw_text'] for p in expected))==row['text']
    if any((speaker, str(p.get('source_id'))) in index['conflicting_parts'] for p in expected if isinstance(p, dict)):
        return False
    if row.get('namespace') == 'segment' and not row.get('source_spans') and isinstance(row.get('raw_text'), str):
        parts = index['ordered_parts'].get((speaker, str(row['id'])))
        if parts:
            # Compare a complete source in cue order. Raw offsets belong to the
            # marked source, so a space may shift every subsequent raw index.
            cursor = 0
            for part in parts:
                raw = part['raw_text']
                if part['char_start'] != cursor:
                    return False
                cursor += len(raw)
                if part.get('char_end', cursor) != cursor:
                    return False
            return ''.join(''.join(p['raw_text'] for p in parts).split()) == ''.join(row['raw_text'].split())
    if expected and complete and speaker in index['trusted_speakers'] and all(_part_chars(p) is not None for p in expected):
        for part in expected:
            wanted=_part_chars(part);offered=index['characters'].get((speaker,str(part.get('source_id'))),{})
            if any(offered.get(pos)!=char for pos,char in wanted.items()):return False
        return True
    if row.get('namespace')=='segment':
        mapped=index['mapped'].get((speaker,str(row['id'])),[])
        if not mapped and speaker in index['has_parts']:return False
        if not mapped and speaker in index['segment_speakers']:
            mapped=index['direct'].get((speaker,'segment',str(row['id'])),[])
            if not mapped:return False
        if mapped:
            return ''.join(r['text'] for r in sorted(mapped,key=lambda r:(r['start'],r['end'],str(r['id'])))).count(row['text'])==1
    return bool(row['text'] and ''.join(r['text'] for r in local).count(row['text'])==1)


def _absent_nearby(lost, current, start, end):
    """Most of the lost text stands nowhere near its time, whatever ids the lines carry."""
    wanted = _content(''.join(str(r.get('text') or '') for r in lost))
    near = _content(''.join(str(r.get('text') or '') for r in current
                            if _overlaps((start-1., end+1.), (r['start'], r['end']))))
    matched = sum(b.size for b in SequenceMatcher(None, wanted, near, autojunk=False).get_matching_blocks())
    return bool(wanted) and matched < .5*len(wanted)


def checkpoint(state, stage, rows, *, excluded=()):
    """Compare text identity separately from timing contraction at each boundary."""
    rows=list(rows)
    ranges = text_ranges(rows)
    current=_text_snapshot(rows)
    previous = state.get('stages', [])
    if previous:
        prior=previous[-1]
        index=_retention_index(current)
        decisions=[(r,text_retained(r,current,index=index)) for r in prior.get('text_rows',[])]
        retained=[r for r,kept in decisions if kept]
        missing=[r for r,kept in decisions if not kept]
        lost = subtract(prior['ranges'], ranges, tolerance=TOLERANCE, minimum=MIN_GAP)
        # Proven text retention resolves the loss claim, not the acoustic
        # accuracy of the newly tightened timing. Keep that distinction.
        contractions=subtract(lost,[(r['start'],r['end']) for r in missing]) if retained else []
        lost = subtract(lost,[(r['start'],r['end']) for r in retained])
        lost = [(max(a, c), min(b, d)) for a, b in lost
                for c, d in state.get('speech_ranges', []) if min(b, d)-max(a, c) >= MIN_GAP]
        lost = subtract(lost, excluded)
        # Losing characters with unchanged timestamps is still downstream
        # loss; an interval-only comparison previously missed it altogether.
        for row in missing if stage in {'segmentation','final_cues'} else []:
            if not any(_overlaps((row['start'],row['end']),v) for v in lost):
                lost.extend(subtract([(row['start'],row['end'])],excluded))
        for start, end in lost:
            if any(_overlaps((start, end), (g['start'], g['end'])) for g in state['gaps']):
                continue
            affected=[r for r in missing if _overlaps((start,end),(r['start'],r['end']))]
            gap_id = hashlib.sha256(f'{state.get("identity")}/{stage}/{start}/{end}'.encode()).hexdigest()[:24]
            state['gaps'].append(dict(id=gap_id, start=start, end=end, reason='downstream_text_loss',
                first_missing_stage=stage, status='needs_confirmation', attempts=[],
                text_evidence=affected, comparison='text_and_source_identity' if affected else 'legacy_interval_only',
                text_absent=bool(affected) and _absent_nearby(affected, current, start, end),
                recovery_source='retained_upstream', recovered_ranges=[], remaining_ranges=[[start, end]]))
        if contractions:
            state.setdefault('timing_diagnostics',[]).append(dict(stage=stage,reason='text_retained_timing_contracted',
                ranges=contractions,source_ids=[r['id'] for r in retained]))
    changes=[];removed=[];added=[];owner_changes=[]
    if previous and stage=='prepared_source':
        prior_by_id={(r.get('namespace'),str(r['id'])):r for r in previous[-1].get('text_rows',[])}
        current_by_id={(r.get('namespace'),str(r['id'])):r for r in current}
        removed=[r['id'] for key,r in prior_by_id.items() if key not in current_by_id]
        added=[r['id'] for key,r in current_by_id.items() if key not in prior_by_id]
        for item in current:
            old=prior_by_id.get((item.get('namespace'),str(item['id'])))
            if old and old['speaker']!=item['speaker']:owner_changes.append(dict(source_id=item['id'],before=old['speaker'],after=item['speaker'],acoustic_identity='not_confirmed_by_this_trace'))
            if old and old.get('raw_text',old['text'])!=item['raw_text']:
                changes.append(dict(source_id=item['id'],before=old.get('raw_text',old['text']),after=item['raw_text'],
                    effect='formatting_only' if old['text']==item['text'] else 'upstream_source_text_change',
                    meaning='upstream source processing; not a segmentation deletion verdict'))
    state.setdefault('stages', []).append(dict(stage=stage, ranges=[list(r) for r in ranges],text_rows=current,source_changes=changes,removed_source_ids=removed,added_source_ids=added,source_owner_changes=owner_changes))
    return state


def _open_pieces(gap, target, coverage):
    """What ``coverage`` leaves of ``target``. Only a piece cut off a longer place may be too short to count.

    A human exclusion, a word nobody wrote or a phrase in a short hole leaves a
    place under a second. Silence or an API failure is not proof that it has
    been transcribed.
    """
    if gap.get('partial_exclusion') or gap.get('short_remainder'):
        return subtract(target, coverage, tolerance=TOLERANCE)
    return union(piece for low, high in union(target) for piece in subtract(
        [(low, high)], coverage, tolerance=TOLERANCE, minimum=MIN_GAP if high-low >= MIN_GAP else 0.))


def update_gap(gap, rows, *, source, elapsed=0.0, error='', request_count=1):
    target = gap.get('remaining_ranges') or [[gap['start'], gap['end']]]
    coverage = text_ranges(rows)
    remaining = [list(r) for r in _open_pieces(gap, target, coverage)]
    # Too short to be a gap by voice activity alone. ``recall_short`` still
    # asks the independent recognizer whether it holds a word.
    short = subtract(subtract(target, coverage, tolerance=TOLERANCE), remaining, minimum=.05)
    gap['short_ranges'] = [list(r) for r in union([*subtract(gap.get('short_ranges', ()), coverage), *short])]
    if not gap['short_ranges']:
        del gap['short_ranges']
    recovered = subtract(target, remaining)
    gap.setdefault('attempts', []).append(dict(source=source, elapsed_seconds=round(elapsed, 3),
        request_count=request_count, error=error, covered_ranges=[list(r) for r in coverage], remaining_ranges=remaining))
    gap['recovered_ranges'] = [list(r) for r in union([*gap.get('recovered_ranges', []), *recovered])]
    gap['remaining_ranges'] = remaining
    gap['recovery_source'] = source
    gap['status'] = ('recovered' if not remaining else 'failed' if error else
                     'partial' if gap['recovered_ranges'] else 'needs_confirmation')
    if rows and not error:
        # What was heard in the rest was said before this text; a range that was
        # never processed stays a failure until all of it has been.
        gap.pop('remaining_evidence', None)
        gap.pop('retry_skipped', None)
        if not remaining:
            gap.pop('error_category', None)
    if error:
        gap['classification'] = 'processing_failure'
    elif not rows and remaining:
        gap['classification'] = 'uncertain_speech'
        gap['automatic_retry_stopped'] = 'empty_success'


def merge_rows(existing, candidates, ranges):
    """Keep originals and true repetitions. Suppress only concurrent matching text."""
    result = [copy.deepcopy(r) for r in existing]
    accepted = []
    for candidate in sorted(candidates, key=lambda r: (float(r['start']), float(r['end']))):
        row = copy.deepcopy(candidate)
        if row.get('cloud_gap'):
            continue
        start, end = float(row['start']), float(row['end'])
        if not str(row.get('text') or '').strip() or not math.isfinite(start + end) or end <= start:
            continue
        # A context line wholly outside the requested hole never changes a good region.
        center = (start + end) / 2
        if not any(a <= center <= b for a, b in ranges):
            continue
        duplicate = False
        for old in result:
            overlap = min(end, float(old['end'])) - max(start, float(old['start']))
            shorter = min(end-start, float(old['end'])-float(old['start']))
            if overlap > 0 and overlap / max(.01, shorter) >= .65:
                similar = SequenceMatcher(None, str(old['text']).strip(), str(row['text']).strip()).ratio()
                if similar >= .9:
                    duplicate = True
                    break
        if not duplicate:
            result.append(row)
            accepted.append(row)
    return sorted(result, key=lambda r: (float(r['start']), float(r['end']))), accepted


def _word_rows(row):
    """The provider's own words of one recovered row, on the row's clock."""
    for words in ((row.get('provider_source') or {}).get('valid_word_times'), row.get('tokens'), row.get('words')):
        if not isinstance(words, list) or not words:
            continue
        from .word_ownership import ESTIMATED_SOURCES
        if any(w.get("source") in ESTIMATED_SOURCES or w.get("timing_basis") == "firered_unverified"
               for w in words if isinstance(w, dict)):
            continue
        try:
            timed = [dict(w, start=float(w['start']), end=float(w['end'])) for w in words]
        except (KeyError, TypeError, ValueError):
            continue
        if _content(''.join(str(w.get('text') or '') for w in timed)) == _content(row.get('text')):
            return timed
    return []


def _content_slice(text, start, end):
    """``text`` from its start-th to its end-th counted character, marks between them kept."""
    positions = [i for i, char in enumerate(text) if _content(char)]
    if not start < end <= len(positions):
        return ''
    return text[positions[start]:positions[end-1]+1]


def _echo(words, neighbour, edge, *, leading, outside=''):
    """How many edge words only repeat the neighbouring line (the same sound heard twice).

    ``outside``: what the same answer heard on the neighbour's side of the edge.
    When the repeated text is there too, it was said twice (好的 | 好的我知道了).
    Without it, only words that touch the edge can be the neighbour's own sound.
    """
    other = _content(neighbour)
    for count in range(min(len(words), 8), 0, -1):
        part = words[:count] if leading else words[-count:]
        text = _content(''.join(str(w.get('text') or '') for w in part))
        if not text or not (other.endswith(text) if leading else other.startswith(text)):
            continue
        if outside.endswith(text) if leading else outside.startswith(text):
            return 0
        if (part[0]['start'] > edge+.03) if leading else (part[-1]['end'] < edge-.03):
            continue
        middle = (part[-1]['start']+part[-1]['end'])/2 if leading else (part[0]['start']+part[0]['end'])/2
        distance = middle-edge if leading else edge-middle
        if distance <= (.12 if len(text) == 1 else .4):
            return count
    return 0


def _shared_edge(text, neighbour, *, leading):
    """How much of ``text``'s edge the neighbouring line already says, heard a little differently or not."""
    other = _content(neighbour)
    for count in range(min(len(text), len(other), 40), 1, -1):
        part = text[:count] if leading else text[-count:]
        same = other[-count:] if leading else other[:count]
        if part == same or count >= 5 and SequenceMatcher(None, part, same, autojunk=False).ratio() >= .7 and (
                part[-1] == same[-1] if leading else part[0] == same[0]):
            return count
    return 0


def _clip_untimed(row, hole, previous_text, next_text):
    """Take off what the neighbouring lines already say; anything else is kept, never guessed away."""
    low, high = hole
    start, end = float(row['start']), float(row['end'])
    text = _content(row.get('text'))
    if not text or end <= start or end <= low or start >= high:
        return row
    # Only a row that reaches the neighbour's side can hold the neighbour's words.
    head = _shared_edge(text, previous_text, leading=True) if start < low-.12 else 0
    tail = _shared_edge(text[head:], next_text, leading=False) if end > high+.12 else 0
    if not head and not tail:
        return row
    kept = _content_slice(str(row['text']), head, len(text)-tail)
    if not kept:
        return None
    clipped = dict(row, text=kept, start=max(low, start) if head else start, end=min(high, end) if tail else end,
                   context_clipped=dict(before=row['text'], start=start, end=end, basis='neighbour_text'))
    for field in ('tokens', 'words'):
        clipped.pop(field, None)
    return clipped if clipped['end'] > clipped['start'] else None


def clip_to_hole(rows, hole, *, previous_text='', next_text=''):
    """Keep only what a context window heard inside ``hole`` (between the neighbouring lines).

    A row without usable word times loses only what the neighbouring lines
    already say; the rest stays and the caller's centre rule decides.
    """
    low, high = hole
    result = []
    timed = [w for row in rows if not row.get('cloud_gap') for w in _word_rows(row)]
    earlier = _content(''.join(str(w.get('text') or '') for w in timed if (w['start']+w['end'])/2 < low))
    later = _content(''.join(str(w.get('text') or '') for w in timed if (w['start']+w['end'])/2 > high))
    for row in rows:
        words = [] if row.get('cloud_gap') else _word_rows(row)
        if not words:
            row = row if row.get('cloud_gap') else _clip_untimed(row, hole, previous_text, next_text)
            if row:
                result.append(row)
            continue
        inside = [i for i, w in enumerate(words) if low <= (w['start']+w['end'])/2 <= high]
        if not inside:
            continue
        first, last = inside[0], inside[-1]+1
        first += _echo(words[first:last], previous_text, low, leading=True, outside=earlier)
        if first < last:
            last -= _echo(words[first:last], next_text, high, leading=False, outside=later)
        if first >= last:
            continue
        if first == 0 and last == len(words):
            result.append(row)
            continue
        sizes = [len(_content(w.get('text'))) for w in words]
        begin, stop = sum(sizes[:first]), sum(sizes[:last])
        text = _content_slice(str(row['text']), begin, stop)
        if not text:
            continue
        kept = words[first:last]
        clipped = dict(row, text=text, start=max(low, kept[0]['start']), end=min(high, kept[-1]['end']),
                       context_clipped=dict(before=row['text'], start=row['start'], end=row['end']))
        if clipped['end'] <= clipped['start']:
            continue
        for field in ('tokens', 'words'):
            if isinstance(row.get(field), list):
                clipped[field] = [w for w in row[field]
                                  if low <= (float(w['start'])+float(w['end']))/2 <= high
                                  and kept[0]['start']-.001 <= float(w['start']) and float(w['end']) <= kept[-1]['end']+.001]
        source = row.get('provider_source')
        if isinstance(source, dict):
            clipped['provider_source'] = dict(source, valid_word_times=kept,
                raw_sentence_text=''.join(str(w.get('text') or '') for w in kept),
                source_start=kept[0]['start'], source_end=kept[-1]['end'])
        result.append(clipped)
    return result


def _hole_around(rows, low, high, duration):
    """(hole, previous line, next line) for the stretch without text around [low, high]."""
    before, after = None, None
    for row in rows:
        if row.get('cloud_gap') or not str(row.get('text') or '').strip():
            continue
        start, end = float(row['start']), float(row['end'])
        if end <= low+.001 and (before is None or end > before[0]):
            before = (end, str(row['text']))
        elif start >= high-.001 and (after is None or start < after[0]):
            after = (start, str(row['text']))
    return ((before[0] if before else 0., after[0] if after else float(duration)),
            before[1] if before else '', after[1] if after else '')


def _recovery_clock(row, left, *, word=False):
    """Rebase only known playback fields. Raw decoder slot arrays remain window-local."""
    offset = left / 16000
    shifted = dict(row)
    if "start" in row and "end" in row:
        shifted.update(start=float(row["start"]) + offset, end=float(row["end"]) + offset)
    projection = row.get("cif_projection") or {}
    if "base_start_s" in projection:
        shifted["cif_projection"] = dict(projection, base_start_s=projection["base_start_s"] + offset)
    if word:
        # Some providers attach opaque token IDs to each timed word.
        # Those arrays remain decoder evidence, not another time coordinate.
        return shifted
    if row.get("decoder_window"):
        shifted["decoder_window"] = [v + offset for v in row["decoder_window"]]
    for key in ("sample_range", "active_samples"):
        if row.get(key):
            shifted[key] = [v + left for v in row[key]]
    for key in ("paraformer_pause", "firered_pause", "estimated_window"):
        if row.get(key):
            shifted[key] = _recovery_clock(row[key], left)
    for key in ("tokens", "words", "original_cif", "local_cif", "unmatched_windows",
                "original_ctc", "unverified_words", "conflicting_words"):
        if row.get(key):
            shifted[key] = [_recovery_clock(value, left, word=key != "unmatched_windows") for value in row[key]]
    return shifted


def _recovery_model(backend, settings, owner):
    """Only effective speech inference inputs. Never serialize credentials or UI settings."""
    models = settings.get('models', {})
    if backend == 'api':
        from ..providers.asr_api_process import cache_hint_signature
        from ..providers.asr_provider_snapshot import endpoint_identity
        endpoint = owner.asr_endpoint_snapshot or {}
        service = {k: endpoint[k] for k in (
            'provider', 'protocol', 'model', 'model_version', 'revision', 'version', 'style',
            'speaker_source', 'acoustic_scene', 'recording_context', 'recording_app_id', 'app_id',
            'numbers_format', 'secondary_language_codes', 'deployment', 'temperature', 'prompt',
        ) if k in endpoint}
        service['url'] = endpoint_identity(endpoint.get('url') or endpoint.get('base_url', ''))
        service['speaker_source'] = getattr(owner, 'speaker_source', None) or endpoint.get('speaker_source', 'single')
        service.update(cache_hint_signature(endpoint, settings, owner.requested_language,
                                            expected_speakers=getattr(owner, 'expected_speakers', None)))
        return service

    from ..local_models.model_registry import _load_lock
    from ..runtime_paths import get_runtime_paths
    key = {'firered': 'firered_aed', 'qwen_local': 'qwen_asr', 'mlx_qwen3_asr': 'mlx_qwen3_asr_0_6b',
           'haas_ja': 'haas_ja_' + str(models.get('haas_quantization', 'q8_0'))}.get(backend, backend)
    spec = _load_lock(get_runtime_paths().install_root)['models'].get(key, {})
    model = dict(model=spec.get('repository') or key, revision=spec.get('revision') or spec.get('version'),
                 language=getattr(owner, 'task_language', '') or owner.requested_language)
    if backend == 'haas_ja':
        from .haas_backend import RUNTIME_REVISION, configuration
        config = configuration(settings)
        model.update(device=config.device, variant=config.model_key, runtime=RUNTIME_REVISION,
                     diarization=models.get('haas_diarization'))
    if backend == 'qwen_local':
        model.update(configured=models.get('qwen_asr_model'))
    return model


class RecoveryWindowRows(list):
    outcome = 'needs_confirmation'
    cache_hit = False


def transcribe_recovery_window(backend, media_path, pcm, start, end, cache_context, owner, legacy, *, retry_empty=False):
    """Recognize local-clock PCM. Translate validated rows back exactly once."""
    import hashlib
    import json
    import time
    from pathlib import Path
    from .alignment_audio import pcm_digest
    from .cache import atomic_write_json

    left = max(0, round(start * 16000))
    right = min(len(pcm), round(end * 16000))
    if right <= left:
        return []
    audio = pcm[left:right]
    duration = len(audio) / 16000
    digest = pcm_digest(audio)
    identity = dict(version=1, backend=backend, pcm_sha256=digest, samples=len(audio),
                    start_sample=left, end_sample=right, language=owner.requested_language,
                    media=owner.media_identity.get('fingerprint'))
    from .word_ownership import local_clock_signature
    # In particular, old AED empty-success windows may have discarded the
    # only reading at a seam. Do not change the identity of any API request.
    identity.update(local_clock_signature(backend))
    settings = owner.asr_settings_snapshot or getattr(legacy, 'RUNTIME_SETTINGS', {})
    language_repair = bool(getattr(owner, 'language_guard_repair', False))
    if language_repair:
        from .language_guard import VERSION
        identity['context_policy'] = VERSION
    build = getattr(legacy, 'build_qwen_asr_context', None)
    context = build(media_path) if build and backend in ('api', 'qwen_local') and not language_repair else ''
    request = dict(identity, version=2, inference=_recovery_model(backend, settings, owner))
    request.pop('media')  # the exact PCM, range and effective prompt already identify this input
    policy = (getattr(owner, 'recognition_snapshot', {}) or {}).get('language_recovery_policy') or {}
    retry_empty = (retry_empty or getattr(owner, 'retry_incomplete', False)
                   or getattr(owner, 'force_refresh_api_cache', False) or policy.get('explicit_retry'))

    def key_of(fields):
        return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()

    from .film_cache import earlier_wordings
    prompts = (context, *earlier_wordings(context, cache_context))
    keys = [key_of([request, prompt]) for prompt in prompts]
    # The old digest is opaque. Look up the exact old request, including former film names,
    # then copy a validated hit forward so future UI changes no longer lose it.
    keys.extend(key_of([identity, settings, owner.asr_endpoint_snapshot, prompt])
                for prompt in (prompts if backend == 'api' else ('',)))
    key = keys[0]
    path = Path(cache_context['cache_dir'])/'speech-recovery'/f'{key}.json'
    rows, local_reviews = None, []
    capture = getattr(legacy, "capture_review_items", None)
    extend = getattr(legacy, "extend_review_items", None)
    own_reviews = backend != "api" and callable(capture) and callable(extend)
    outcome = 'needs_confirmation'
    for asked in keys:
        try:
            saved = json.loads(path.with_name(f'{asked}.json').read_bytes())
            if (saved['key'] == asked and isinstance(saved['rows'], list)
                    and (saved['rows'] or saved.get('outcome') in {
                        'empty_success', 'model_empty', 'confirmed_silence', 'needs_confirmation'})):
                outcome = 'transcribed' if saved['rows'] else saved.get('empty_status') or saved['outcome']
                if outcome == 'empty_success':
                    outcome = 'needs_confirmation'
                if not saved['rows'] and retry_empty and outcome != 'confirmed_silence':
                    continue
                rows = saved['rows']
                if own_reviews:
                    local_reviews = saved.get("local_reviews") or []
                break
        except (OSError, ValueError, KeyError, TypeError):
            pass
    reused = rows is not None
    started = time.monotonic()
    work_id = f'speech-recovery:{left}-{right}'
    if not reused:
        legacy.record_run_event('pipeline_work_progress', work_id=work_id, label='补识别：局部音频',
            phase='speech_recovery', state='running', done=0, total=1)
        try:
            from ..providers.mai_transcribe import is_mai_endpoint
            endpoint = dict(owner.asr_endpoint_snapshot or {})
            if backend == 'api' and is_mai_endpoint(endpoint) and not language_repair:
                # This is already an owned recognition job. Independent short
                # uploads use the normal provider and the task cancellation token.
                from ..providers.asr_api_process import cloud_request_hints
                from ..providers.asr_language_control import hints
                from .asr import call_qwen_asr_api, _api_transcription_rows
                from .speaker_evidence import scope_request_speakers
                endpoint.update(cloud_request_hints(endpoint, settings, owner.requested_language))
                endpoint.update(hints(endpoint, owner.requested_language))
                endpoint['speaker_source'] = owner.speaker_source
                result = call_qwen_asr_api(audio,context,endpoint=endpoint)
                rows = scope_request_speakers(_api_transcription_rows(result,dict(start=0.,end=duration)),0,1)
                from .prompt_echo import without_prompt
                rows, echoed = without_prompt(rows, context)
                if echoed:
                    legacy.record_run_event('qwen_prompt_echo', backend='api', provider=endpoint.get('provider'),
                                            model=endpoint.get('model'), rows_left_out=echoed, stage='speech_recovery')
            else:
                from contextlib import nullcontext
                with (capture() if own_reviews else nullcontext([])) as local_reviews:
                    rows = legacy.transcribe_primary_reference(backend, media_path,
                        [dict(start=0., end=duration)], audio, duration)
        except Exception as exc:
            from .service import CancelledError
            from ..providers.provider_diagnostics import redact_diagnostics
            problem = getattr(exc, 'problem', None)
            problem = problem if isinstance(problem, dict) else {}
            cancelled = isinstance(exc, CancelledError)
            empty_failure = 'ASR_RESPONSE_HAVE_NO_WORDS' in str(exc)
            category = problem.get('category') or getattr(exc, 'category', None) or (
                'provider_empty_response_failure' if empty_failure else type(exc).__name__)
            error = problem.get('message') or str(exc).partition('\n')[0] or category
            legacy.record_run_event('speech_recovery_window', **identity, cache_key=key,
                exact_window_cache_hit=False, outcome='cancelled' if cancelled else 'failed',
                error_category=category, provider_code=problem.get('code'),
                provider_request_id=problem.get('request_id'),
                error=redact_diagnostics(error)[:300], elapsed_seconds=round(time.monotonic()-started, 3))
            legacy.record_run_event('pipeline_work_progress', work_id=work_id, label='补识别：局部音频',
                phase='speech_recovery', state='cancelled' if cancelled else 'failed', done=1, total=1)
            if empty_failure and not cancelled:
                # Preserve the failure with this window so the other gaps and
                # the independent-recognizer pass can still run.
                result = RecoveryWindowRows()
                result.outcome = 'failed'
                result.failure = dict(category=category, error=redact_diagnostics(error)[:300])
                return result
            raise
    if any(not 0 <= float(r['start']) < float(r['end']) <= duration + .002 for r in rows):
        raise ValueError('缺口识别返回时间超出实际音频窗口')
    if not reused:
        # A model saying nothing over nonzero samples is not evidence of silence.
        outcome = 'transcribed' if rows else 'model_empty' if any(audio) else 'confirmed_silence'
    if any(r.get('cloud_gap') for r in rows):
        outcome = 'failed'
    if (not reused or asked != key) and outcome != 'failed':
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, dict(key=key, rows=rows, outcome=outcome,
                                     **({"local_reviews": local_reviews} if local_reviews else {})))
    if own_reviews and local_reviews:
        extend([dict(r, timestamp=left/16000 + float(r["timestamp"])) if "timestamp" in r else dict(r)
                for r in local_reviews if isinstance(r, dict)])
    if not reused:
        legacy.record_run_event('pipeline_work_progress', work_id=work_id, label='补识别：局部音频',
            phase='speech_recovery', state='completed', done=1, total=1)
    legacy.record_run_event('speech_recovery_window', **identity, cache_key=key,
        recognition_outcome=outcome, exact_window_cache_hit=reused, source_offset=left/16000, elapsed_seconds=round(time.monotonic()-started, 3),
        outcome='blocked' if any(row.get('cloud_gap') for row in rows) else 'transcribed' if rows else 'empty_success',
        returned_rows=[dict(start=r['start'], end=r['end'], text=r.get('text','')) for r in rows])
    result = RecoveryWindowRows()
    result.cache_hit = reused
    result.outcome = outcome
    for r in rows:
        offset = left / 16000
        shifted = _recovery_clock(r, left)
        shifted['speaker'] = f"RECOVERY_{left}_{r.get('speaker') or 'UNKNOWN'}"
        if r.get('provider_source'):
            evidence = shifted['provider_source'] = dict(r['provider_source'])
            for field in ('source_start', 'source_end', 'request_offset'):
                if field in evidence:
                    evidence[field] += offset
            if evidence.get('valid_word_times'):
                evidence['valid_word_times'] = [_recovery_clock(w, left, word=True) for w in evidence['valid_word_times']]
        result.append(shifted)
    return result


def _confirmed_exclusions(state):
    """Apply the same human decision before API reservation and FireRed hole expansion."""
    decisions = state.get('decisions') or {}
    blocked = list(state.get('_memory_exclusions', ()))
    indexed = {gap['id']: gap for gap in state.get('gaps', ())}
    for key, decision in decisions.items():
        if (not isinstance(decision, dict) or decision.get('status') != 'non_speech'
                or not state.get('identity') or decision.get('source_identity') != state['identity']):
            continue
        original = indexed.get(key, {})
        try:
            a, b = (float(decision.get(field, original.get(field))) for field in ('start','end'))
        except (TypeError, ValueError):
            continue
        if math.isfinite(a) and math.isfinite(b) and 0 <= a < b:
            blocked.append((a, b))
    if not blocked:
        return []
    blocked = union(blocked)
    state['excluded_ranges'] = [list(span) for span in union([*state.get('excluded_ranges', ()), *blocked])]
    for gap in pending(state):
        target = gap.get('remaining_ranges') or ()
        if not target:
            continue
        remaining = subtract(target, blocked)
        if remaining and union(target) != remaining:
            gap['partial_exclusion'] = True
        gap['remaining_ranges'] = [list(span) for span in remaining]
        if not remaining:
            gap.update(status='non_speech', automatic_retry_stopped=True)
    return blocked


def _without_exclusions(rows, blocked):
    return [r for r in rows if r.get('cloud_gap') or not any(float(r['start']) < end and float(r['end']) > start
                                       for start, end in blocked)] if blocked else rows


def _short_reply(gap):
    """One or two characters were heard here: worth a request only when no supported gap needs it."""
    return (gap.get('classification') == 'uncertain_speech' and gap.get('first_missing_stage') == 'parsed_response'
            and bool((gap.get('evidence') or {}).get('independent_hint')) and not gap.get('attempts'))


def _confirmed_reply(gap, rows):
    """The retry's rows when they hold a syllable the other recognizer heard here too."""
    heard = set(_spoken_units(gap['evidence']['independent_hint']))
    return [row for row in rows if not row.get('cloud_gap') and heard & set(_spoken_units(row.get('text')))]


def recover(state, rows, runner, *, source, cancel=lambda: None, max_requests=24, max_audio_seconds=1800,
            max_elapsed_seconds=900, window_seconds=90, context_seconds=2):
    """A callback receives absolute task-PCM bounds and returns global rows.

    Only independently supported gaps auto-run, the longer places the voice
    detector found before the phrases in short holes; a short reply uses what
    is left of the same budget. Refusal exceptions stop this gap and retain
    their category. Confirmed UI range retries use the normal recognition
    transaction instead of editing a project here.
    """
    started, requests, audio_used = time.monotonic(), 0, 0.0
    cache_hits = 0
    cancel()
    blocked = _confirmed_exclusions(state)
    result = list(rows)
    if not callable(runner):
        return result
    queue = sorted(state['gaps'], key=lambda g: 2 if _short_reply(g) else 1 if g.get('nominated_by') else 0)
    if source == 'api' and getattr(runner,'parallel_gaps',False) and len(state['gaps'])>1:
        # Reserve a wave of wholly independent one-window gaps before issuing
        # any HTTP. Multi-window gaps keep their stop-on-failure semantics.
        from .run_context import ContextExecutor, bounded_results
        done = set()
        pending = []
        reserved, waiting = 0., False
        for gap in queue:
            ranges = gap.get('remaining_ranges') or ()
            wanted = gap.get('status') == 'pending' or _recoverable_processing_failure(gap)
            if len(ranges)!=1 or ranges[0][1]-ranges[0][0]>window_seconds:
                waiting = waiting or wanted
                continue
            if waiting and _short_reply(gap):
                continue        # after the supported gaps that are asked below
            seconds = min(state['duration'],ranges[0][1]+context_seconds)-max(0,ranges[0][0]-context_seconds)
            if (len(pending)>=max_requests or reserved+seconds>max_audio_seconds
                    or time.monotonic()-started >= max_elapsed_seconds):
                break
            if (wanted or _short_reply(gap)) and not gap.get('automatic_retry_stopped'):
                pending.append(gap)
                reserved += seconds
        def run(gap):
            cancel()
            single = dict(state,gaps=[gap])
            # Each worker owns only its gap's audit. Merge text in source
            # order on the owner, where canonical deduplication still runs.
            # The neighbouring lines too: the answer is cut back to the hole between them.
            reach = context_seconds+TOLERANCE+.01
            local_rows = [r for r in rows if r["end"] > gap["start"]-reach and r["start"] < gap["end"]+reach]
            added = recover(single,local_rows,runner,source=source,cancel=cancel,max_requests=1,
                max_audio_seconds=max_audio_seconds,max_elapsed_seconds=max(0,max_elapsed_seconds-(time.monotonic()-started)),
                window_seconds=window_seconds,context_seconds=context_seconds)
            return gap,[r for r in added if r not in local_rows],single
        if pending:
            workers = max(1, min(len(pending), int(getattr(runner, 'parallel_gap_workers', 6))))
            with ContextExecutor(max_workers=workers,thread_name_prefix='asr-gap') as pool:
                outputs = list(bounded_results(pool,run,pending,limit=workers,before_submit=cancel))
            for gap, added, single in sorted(outputs,key=lambda row:row[0]['start']):
                done.add(gap['id'])
                cost = single['recovery_cost']
                requests += cost['request_count']
                audio_used += cost['audio_seconds']
                cache_hits += cost['cached_windows']
                result.extend(added)
                if single.get('budget_exhausted'):
                    state['budget_exhausted'] = True
            result.sort(key=lambda r:(r['start'],r['end']))
    else:
        done = set()
    for gap in queue:
        if gap['id'] in done:
            continue
        eligible_failure = _recoverable_processing_failure(gap)
        optional = _short_reply(gap)
        if ((gap['status'] != 'pending' and not eligible_failure and not optional)
                or gap.get('automatic_retry_stopped')
                or gap.get('first_missing_stage') not in {'parsed_response', 'response_generation'}):
            continue
        target = list(gap['remaining_ranges'])
        for low, high in target:
            cursor = low
            while cursor < high:
                cancel()
                end = min(high, cursor + window_seconds)
                a, b = max(0, cursor-context_seconds), min(state['duration'], end+context_seconds)
                for left, right in blocked:
                    if right <= cursor:
                        a = max(a, right)
                    elif left >= end:
                        b = min(b, left)
                if requests >= max_requests or audio_used + b-a > max_audio_seconds or time.monotonic()-started >= max_elapsed_seconds:
                    if optional:
                        gap['retry_skipped'] = 'budget'
                    else:
                        state['budget_exhausted'] = True
                    break
                before = time.monotonic()
                error, candidates = '', []
                requests += 1
                audio_used += b-a
                try:
                    candidates = runner(a, b)
                    failure = getattr(candidates, 'failure', None)
                    if failure:
                        error = failure['error']
                    refused = next((row['cloud_gap'] for row in candidates if row.get('cloud_gap')), None)
                    if refused:
                        error = str(refused.get('detail') or refused.get('reason') or 'content_blocked')[:300]
                        gap['error_category'] = refused.get('reason', 'content_blocked')
                except Exception as exc:
                    if type(exc).__name__ == 'CancelledError':
                        raise
                    error = str(exc)[:300]
                    gap['error_category'] = getattr(exc, 'category', type(exc).__name__)
                recognition_outcome = getattr(candidates, 'outcome', '')
                reused, failed_window = bool(getattr(candidates, 'cache_hit', False)), getattr(candidates, 'failure', None)
                if context_seconds and source == 'api':
                    hole, previous_text, next_text = _hole_around(result, cursor, end, state['duration'])
                    # A long gap is heard in pieces: a piece owns only its own words.
                    inner = (hole[0] if cursor == low else cursor, hole[1] if end == high else end)
                    candidates = clip_to_hole(candidates, inner, previous_text=previous_text if cursor == low else '',
                                              next_text=next_text if end == high else '')
                    # A last word in a row of its own can lie just past the measured gap (则).
                    owned = (max(inner[0], cursor-TOLERANCE-.05), min(inner[1], end+TOLERANCE+.05))
                else:
                    owned = (cursor, end)
                unconfirmed = ''
                if optional and not error:
                    heard = _confirmed_reply(gap, candidates)
                    unconfirmed = ''.join(str(r.get('text') or '') for r in candidates if r not in heard)
                    candidates = heard
                result, accepted = merge_rows(result, _without_exclusions(candidates, blocked), [owned])
                if reused:
                    requests -= 1
                    audio_used -= b-a
                    cache_hits += 1
                update_gap(gap, accepted, source=source, elapsed=time.monotonic()-before,
                           error='' if optional else error, request_count=int(not reused))
                gap['attempts'][-1].update(window=[a, b], exact_window_cache_hit=reused)
                if recognition_outcome:
                    gap['attempts'][-1]['recognition_outcome'] = recognition_outcome
                if unconfirmed:
                    gap['attempts'][-1]['unconfirmed_text'] = unconfirmed[:120]
                if optional and error:
                    # An extra question that failed says nothing about the recording.
                    gap['attempts'][-1]['optional_error'] = error
                    gap.pop('error_category', None)
                    gap.pop('automatic_retry_stopped', None)
                elif failed_window:
                    gap['attempts'][-1]['error_category'] = failed_window['category']
                if error or not accepted:
                    break
                cursor = end
            if state.get('budget_exhausted') or gap.get('error_category'):
                break
    if state.get('budget_exhausted'):
        for gap in state['gaps']:
            if gap.get('status') == 'pending' and not any(a.get('source') == source for a in gap.get('attempts', ())):
                gap['retry_skipped'] = 'budget'
    state['recovery_cost'] = dict(request_count=requests, cached_windows=cache_hits, audio_seconds=round(audio_used, 3),
                                 elapsed_seconds=round(time.monotonic()-started, 3))
    return result


# 2026-11-19: an independent recognizer (FireRedASR2-AED, run alongside an
# online primary) that wrote real words inside a VAD-only gap is the second,
# independent source the VAD posterior lacks. In the reported job MOSS Pro's
# one response stopped at 642.65 s of 667.44 s while FireRed heard 88
# characters there; the four tail gaps had 3–66 FireRed characters, every
# other gap 0–1 (an edge character of the neighbouring line).
MIN_INDEPENDENT_CHARS = 3
FILL_SOURCE = 'firered_evidence'
FILL_ROW_SOURCE = 'firered-gap-fill'
TAIL_SECONDS = 2.0


def _token_mid(token):
    return (float(token['start'])+float(token['end']))/2


def _usable_tokens(tokens):
    from .asr_schema import firered_text
    result = []
    for token in tokens or ():
        try:
            start, end = float(token['start']), float(token['end'])
        except (KeyError, TypeError, ValueError):
            continue
        text = firered_text(token.get('text'))
        if len(text) > 64 or end-start > max(4., len(text)*1.5):
            continue  # A window or oversized token cannot anchor new speech.
        if math.isfinite(start) and math.isfinite(end) and end > start and _content(text):
            result.append(dict(text=text, start=start, end=end,
                               confidence=token.get('confidence')))
    kept = []
    for token in sorted(result, key=lambda t: (t['start'], t['end'])):
        # Overlapping recognition windows hear the seam twice (五五十十六六).
        if kept and _content(kept[-1]['text']) == _content(token['text']):
            previous = kept[-1]
            overlap = min(previous['end'], token['end'])-max(previous['start'], token['start'])
            if overlap > .5*max(.01, min(token['end']-token['start'], previous['end']-previous['start'])):
                continue
        kept.append(token)
    return kept


_UNIT = re.compile(r'[0-9]+|[a-z]+|\w')
# Sounds a breath, a laugh or a game effect is written as. Nothing is removed
# because of this list: it only keeps such a sound from opening a gap, spending
# a request or changing the task's state. What was heard is still recorded.
_BREATH = re.compile('[啊哎诶欸唉哦噢喔呀嗯呃唔哇哈呵嘿嘻哼嗨]+')
SAME_SOUND_SECONDS = 2.0     # provider and CTC clocks disagree at a line's edge
MISHEARD_SECONDS = .5
EDGE_SECONDS = 1.0
RUN_PAUSE = .6


def _spoken_units(text):
    """One sound per character, Latin word or digit read aloud (150: yi bai wu shi)."""
    from ..subtitle_rules.text_similarity import phonetic_text
    from ..subtitle_rules.quantity_display import _arabic_integer_to_chinese
    units = []
    for part in _UNIT.findall(_content(text)):
        if part.isascii() and part.isdigit():
            part = _arabic_integer_to_chinese(part) if len(part) < 5 else ''.join('零一二三四五六七八九'[int(c)] for c in part)
        units.extend([part] if part.isascii() else [phonetic_text(c) or c for c in part])
    return units


def _written_units(rows):
    """[(time, sound, row number)] of every line, on the provider's word times where it has them."""
    result = []
    for number, row in enumerate(rows):
        if row.get('cloud_gap') or not str(row.get('text') or '').strip():
            continue
        for word in _word_rows(row) or [row]:
            units = _spoken_units(word.get('text'))
            low, high = float(word['start']), float(word['end'])
            result.extend((low+(i+.5)*(high-low)/len(units), unit, number) for i, unit in enumerate(units))
    return sorted(result, key=lambda u: u[0])


def _alike(left, right):
    """Two syllables one recognizer can write for the other (fen/fan, le/la), not hai/ma."""
    return SequenceMatcher(None, left, right, autojunk=False).ratio() >= .5


def _paired(heard, written):
    """{heard index: written index} of an ordered alignment by sound and time.

    The same sound close by, or a similar one at the same moment (a misheard
    copy). What stays over was heard and is written nowhere.
    """
    times = [u[0] for u in written]
    previous, first, last, back = [0.]*(len(written)+1), 0, len(written), []
    for time_, sound in heard:
        low, high = bisect_left(times, time_-SAME_SOUND_SECONDS), bisect_right(times, time_+SAME_SOUND_SECONDS)
        def before(j):
            return previous[j-first] if j <= last else previous[-1]+.4*(j-last)
        costs, moves = [], []
        for j in range(low, high+1):
            best, move = before(j)+1., 0
            if j > low:
                away, other = abs(times[j-1]-time_), written[j-1][1]
                pair = .1*away if other == sound else .9 if away <= MISHEARD_SECONDS and _alike(other, sound) else None
                if pair is not None and before(j-1)+pair < best:
                    best, move = before(j-1)+pair, 1
                if costs[-1]+.4 < best:
                    best, move = costs[-1]+.4, 2
            costs.append(best)
            moves.append(move)
        previous, first, last = costs, low, high
        back.append((low, high, moves))
    found, i = {}, len(heard)-1
    j = first+min(range(len(previous)), key=previous.__getitem__) if heard else 0
    while i >= 0:
        low, high, moves = back[i]
        j = min(j, high)
        move = moves[j-low]
        if move == 2:
            j -= 1
            continue
        if move == 1:
            found[i] = j-1
            j -= 1
        i -= 1
    return found


def _explained(heard, written, low, high):
    """(indices of ``heard`` that a line holds, sounds of the lines nobody heard).

    A line counts when at least half of it was heard: two syllables of another
    voice that happen to sound like the line above it do not say it was heard.
    """
    pairs = _paired(heard, written)
    size, same = {}, {}
    for time_, _sound, row in written:
        if low <= time_ <= high:
            size[row] = size.get(row, 0)+1
    for i, j in pairs.items():
        if heard[i][1] == written[j][1]:
            same[written[j][2]] = same.get(written[j][2], 0)+1
    known = {row for row, count in same.items() if count >= .5*size.get(row, 1)}
    held = {i: j for i, j in pairs.items() if written[j][2] in known}
    # A misheard copy stands next to a syllable both models wrote; alone it is
    # chance, and so is one shared syllable inside another phrase (yi in 这件衣服跟).
    sure = {i for i, j in held.items() if heard[i][1] == written[j][1]}
    held = {i: j for i, j in held.items() if i in sure or {i-1, i+1} & sure}
    held = {i: j for i, j in held.items() if {i-1, i+1} & {-1, len(heard), *held} or size.get(written[j][2], 1) == 1
            or max(heard[i][0]-heard[i-1][0], heard[i+1][0]-heard[i][0]) >= RUN_PAUSE}
    taken = set(held.values())
    return set(held), [(t, sound) for j, (t, sound, _row) in enumerate(written) if j not in taken]


def _covered(span, ranges):
    """Share of ``span`` inside ``ranges`` (0..1)."""
    low, high = span
    return sum(max(0., min(high, b)-max(low, a)) for a, b in ranges)/max(.001, high-low)


def under_primary(span, covered):
    """A run is another voice under the primary's line only when lines cover half of it; else it was missed."""
    return _covered(span, covered) >= .5


def voiced(span, covered, speech):
    """The voice detector heard at least half of what no line covers."""
    left = subtract([span], covered)
    return sum(_covered(piece, speech)*(piece[1]-piece[0]) for piece in left) >= .5*sum(b-a for a, b in left) > 0


def unwritten_runs(rows, tokens):
    """Independent words that stand in no line, at least one of them where there is no line at all.

    [dict(words, start, end, units, text, breath)]. A line's own last or first
    word heard a moment beside it, a misheard copy of it, a line on another
    clock and a doubled syllable (吗|吗) are the neighbour's, not a run.
    """
    covered = text_ranges(rows)
    starts = [a for a, _ in covered]
    def free(token):
        index = bisect_right(starts, _token_mid(token))-1
        return index < 0 or covered[index][1] < _token_mid(token)
    tokens = sorted(tokens, key=_token_mid)
    middles = [_token_mid(t) for t in tokens]
    outside = [t for t in tokens if free(t)]
    if not outside:
        return []
    written = _written_units(rows)
    times = [u[0] for u in written]
    runs = []
    for low, high in union((t['start']-3., t['end']+3.) for t in outside):
        near = tokens[bisect_left(middles, low):bisect_right(middles, high)]
        heard, owner = [], []
        for index, token in enumerate(near):
            units = _spoken_units(token['text'])
            heard.extend((token['start']+(i+.5)*(token['end']-token['start'])/len(units), unit)
                         for i, unit in enumerate(units))
            owner.extend([index]*len(units))
        order = sorted(range(len(heard)), key=lambda i: heard[i][0])
        nearby = written[bisect_left(times, low-SAME_SOUND_SECONDS):bisect_right(times, high+SAME_SOUND_SECONDS)]
        held, unheard = _explained([heard[i] for i in order], nearby, low, high)
        paired = {owner[order[i]] for i in held}
        current = []
        for index, token in enumerate([*near, None]):
            if token is not None and index not in paired and _content(token['text']) and (
                    not current or token['start']-near[current[-1]]['end'] < RUN_PAUSE):
                current.append(index)
                continue
            if current:
                runs.append(([near[i] for i in current], near[current[0]-1] if current[0] else None, near[current[-1]+1]
                             if current[-1]+1 < len(near) else None, unheard))
            current = [index] if token is not None and index not in paired and _content(token['text']) else []
    result = []
    for words, before, after, unheard in runs:
        def sounds():
            return [unit for w in words for unit in _spoken_units(w['text'])]
        def beside(count):
            """The last and first ``count`` sounds of the lines right before and after the words."""
            low, high = words[0]['start'], words[-1]['end']
            left, right = bisect_right(times, _token_mid(words[0])), bisect_left(times, _token_mid(words[-1]))
            return ([u[1] for u in written[max(0, left-count):left] if u[0] > low-EDGE_SECONDS],
                    [u[1] for u in written[right:right+count] if u[0] < high+EDGE_SECONDS])
        left, right = beside(1)
        if before and words[0]['start']-before['end'] < RUN_PAUSE:
            left.append(_spoken_units(before['text'])[-1])
        if after and after['start']-words[-1]['end'] < RUN_PAUSE:
            right.append(_spoken_units(after['text'])[0])
        said = sounds()
        if set(said) <= {*left, *right}:
            continue
        if said[0] in left and said[1:2] != said[:1]:       # 吗|吗救命 is a doubled syllable, 看|看看这个 a word
            words = words[1:]
        if len(words) > 1 and said[-1] in right and said[-2:-1] != said[-1:]:
            words = words[:-1]
        said = sounds()
        if not any(free(w) for w in words):
            continue
        if len(said) == 2 and said in beside(2):
            continue
        elsewhere = [unit for _t, unit in unheard[bisect_left(unheard, (words[0]['start']-5.,)):
                                                  bisect_right(unheard, (words[-1]['end']+5.,))]]
        if len(said) > 2 and SequenceMatcher(None, said, elsewhere, autojunk=False).find_longest_match(
                0, len(said), 0, len(elsewhere)).size >= .6*len(said):
            continue
        text = ''.join(w['text'] for w in words)
        result.append(dict(words=words, start=words[0]['start'], end=max(w['end'] for w in words), units=len(said),
                           text=text, breath=bool(_BREATH.fullmatch(_content(text)))))
    return sorted(result, key=lambda r: r['start'])


def missed_runs(rows, tokens):
    """The runs a gap answers for. A phrase under a line is another voice and has its own note (overlap_fill)."""
    covered = text_ranges(rows)
    return [r for r in unwritten_runs(rows, tokens)
            if r['units'] <= MIN_INDEPENDENT_CHARS or not under_primary((r['start'], r['end']), covered)]


def nominate(state, rows, tokens):
    """A phrase the independent recognizer wrote where no line stands is a gap, however short the hole is.

    2026-12-23 (job 4bd6880c): 还请两位指教 in a hole of 1.36 s was no gap (the
    voice detector's rule needs a second after both edges) and no second voice
    either, so it left no trace. The place must hold two characters, detected
    voice, and no gap yet; a longer gap keeps its own words.
    """
    tokens = _without_exclusions(_usable_tokens(tokens), _confirmed_exclusions(state))
    added, covered = [], text_ranges(rows)
    for run in missed_runs(rows, tokens):
        span = run['start'], run['end']
        if run['units'] < 2 or run['breath'] or under_primary(span, covered) or not voiced(span, covered, state['speech_ranges']):
            continue
        pieces = [list(p) for p in subtract([span], covered, minimum=.05)]
        if not pieces or any(_overlaps(p, (g['start']-TOLERANCE, g['end']+TOLERANCE)) for p in pieces for g in state['gaps']):
            continue
        low, high = pieces[0][0], pieces[-1][1]
        _hole, before, after = _hole_around(rows, low, high, state['duration'])
        added.append(_word_gap(state, low, high, pieces, previous_text=before[:240], next_text=after[:240],
            evidence=dict(source='firered', confidence=None, trained_vad='firered_vad' in state.get('speech_detectors', ()),
                          anomalous_window=False, speech_verified=False, speech_corroborated=False,
                          regions=[dict(start=a, end=b) for a, b in state['speech_ranges'] if _overlaps((a, b), (low, high))])))
    state['gaps'].extend(added)
    return added


def _word_gap(state, low, high, pieces, **values):
    key = json.dumps([state.get('identity'), 'words', round(low*16000), round(high*16000)])
    return dict(dict(id=hashlib.sha256(key.encode()).hexdigest()[:24], start=low, end=high,
        reason='speech_without_transcript', first_missing_stage='parsed_response', classification='uncertain_speech',
        status='needs_confirmation', nominated_by='independent_words', processing_errors=[], window_ids=[], attempts=[],
        recovery_source=None, recovered_ranges=[], remaining_ranges=pieces), **values)


def corroborate(state, tokens, *, source='firered', rows=None):
    """Promote VAD-only gaps an independent recognizer actually transcribed.

    With ``rows`` a gap also owns the rest of a phrase that reaches past its
    edge (the measured gap ends 0.25 s before the next line), each word once.
    """
    tokens = _usable_tokens(tokens)
    tokens = _without_exclusions(tokens, _confirmed_exclusions(state))
    runs = missed_runs(rows, tokens) if rows is not None else []
    open_gaps = [g for g in pending(state)
                 if g.get('classification') == 'uncertain_speech' and g.get('first_missing_stage') == 'parsed_response']
    owners = {}
    for run in runs:
        for word in run['words']:
            home = next((g for g in open_gaps if g['start'] <= _token_mid(word) <= g['end']), None)
            if home is not None:
                owners[id(word)] = home['id']
    for run in runs:
        homes = [owners[id(w)] for w in run['words'] if id(w) in owners]
        if not homes:
            homes = [g['id'] for g in open_gaps if _overlaps((run['start'], run['end']), (g['start']-TOLERANCE, g['end']+TOLERANCE))]
        for index, word in enumerate(run['words']):
            if homes and id(word) not in owners:
                owners[id(word)] = homes[0] if index < len(run['words'])/2 else homes[-1]
    promoted = []
    for gap in open_gaps:
        inside = [t for t in tokens if gap['start'] <= _token_mid(t) <= gap['end']]
        text = ''.join(t['text'] for t in inside)
        evidence = gap.setdefault('evidence', {})
        heard = _content(text)
        own = [w for run in runs for w in run['words'] if owners.get(id(w)) == gap['id']]
        whole = ''.join(w['text'] for w in own)
        if len(heard) < MIN_INDEPENDENT_CHARS and (len(_spoken_units(whole)) < MIN_INDEPENDENT_CHARS
                                                   or _BREATH.fullmatch(_content(whole))):
            # 救命 or 好 is too little to prove a missing line and too much to pass
            # over in silence, unless it is only the neighbouring line's edge.
            if rows is not None:
                text = whole
            elif (_content(gap.get('previous_text')).endswith(heard) or _content(gap.get('next_text')).startswith(heard)):
                text = ''
            if _content(text):
                units = _spoken_units(text)
                weak = _BREATH.fullmatch(_content(text)) or len(units) == 1 and units[0] in (
                    *_spoken_units(gap.get('previous_text'))[-1:], *_spoken_units(gap.get('next_text'))[:1])
                evidence['independent_sound' if weak else 'independent_hint'] = text[:120]
            continue
        if own:
            gap['_words'] = sorted({id(t): t for t in [*inside, *own]}.values(), key=lambda t: t['start'])
            text = ''.join(t['text'] for t in gap['_words'])
        evidence['speech_corroborated'] = True
        evidence['independent_text'] = dict(source=source, characters=len(_content(text)), text=text[:120],
                                            basis='independent_asr_words_inside_gap')
        gap.update(classification='supported_speech_gap', status='pending')
        promoted.append(gap['id'])
    return promoted


def _fill_rows(tokens, low, high, label, own=(), covered=()):
    """Rows of the words between ``low`` and ``high``, with the ``own`` words of a phrase that reaches past them.

    They stand beside the lines of ``covered``, not over them: one lane holds
    one line at a time.
    """
    rows, current = [], []
    for token in tokens:
        if not low <= _token_mid(token) <= high and id(token) not in own:
            continue
        # A short pause, a long line or a long stretch starts a new row; the
        # grouping stage re-segments these like any primary sentence.
        if current and (token['start']-current[-1]['end'] >= .35 or len(current) >= 16
                        or token['end']-current[0]['start'] > 6.):
            rows.append(current)
            current = []
        current.append(token)
    if current:
        rows.append(current)
    result, pieces = [], []
    for part in rows:
        start, end = part[0]['start'], max(t['end'] for t in part)
        if end <= start:
            end = start+.01
        free = subtract([(start, end)], covered, minimum=min(.05, end-start))
        def nearest():
            return [min(range(len(free)), key=lambda i: max(free[i][0]-_token_mid(t), _token_mid(t)-free[i][1])) for t in part]
        if len(free) > 1:       # one character on the far side of a short line stays with its phrase
            places = nearest()
            free = [f for i, f in enumerate(free) if places.count(i) >= MIN_INDEPENDENT_CHARS] or [free[max(places, key=places.count)]]
        places = nearest() if free else []
        pieces.extend((*free[i], [t for t, at in zip(part, places) if at == i]) for i in sorted(set(places)))
    for start, end, part in pieces:
        scores = [float(t['confidence']) for t in part if isinstance(t.get('confidence'), (int, float))]
        result.append(dict(text=''.join(t['text'] for t in part), start=round(start, 3), end=round(end, 3),
                           speaker=label, confidence=round(sum(scores)/len(scores), 3) if scores else .6,
                           source=FILL_ROW_SOURCE, timestamp_source='firered_aed_characters'))
    return result


def fill_from_independent(state, rows, tokens, *, duration):
    """Fill corroborated gaps the primary could not recover with the independent words.

    The words of the whole hole between the neighbouring primary lines are
    used, so short speech between two gap pieces is not dropped. Each filled
    gap keeps a review item: the text came from the evidence model.
    """
    tokens = _usable_tokens(tokens)
    result = list(rows)
    filled = []
    blocked = _confirmed_exclusions(state)
    tokens = _without_exclusions(tokens, blocked)
    for gap in pending(state):
        independent = (gap.get('evidence') or {}).get('independent_text')
        # A short reply is listed; one or two characters are never written from this model alone.
        if not independent or not gap.get('remaining_ranges') or gap['evidence'].get('independent_hint'):
            continue
        target = [list(r) for r in gap['remaining_ranges']]
        # Rows an earlier gap's hole already filled (a tail hole reaches the end).
        used = [r for r in filled if any(_overlaps((float(r['start']), float(r['end'])), tuple(t)) for t in target)]
        covered = union([*text_ranges(result), *blocked])
        candidates, holes = [], []
        # The rest of a phrase that begins or ends in the quarter second beside a line.
        near = target[0][0]-10., target[-1][1]+10.
        runs = [r for r in unwritten_runs([r for r in result if float(r['end']) > near[0] and float(r['start']) < near[1]],
                                          [t for t in tokens if near[0]+4. < _token_mid(t) < near[1]-4.])
                if not under_primary((r['start'], r['end']), covered)]
        for low, high in _open_pieces(gap, target, text_ranges(used)):
            before = max((b for a, b in covered if b <= low+TOLERANCE), default=0.0)
            after = min((a for a, b in covered if a >= high-TOLERANCE), default=duration)
            hole = (min(low, before+TOLERANCE) if before else 0.0, max(high, after-TOLERANCE) if after < duration else duration)
            holes.append(hole)
            label = f'RECOVERY_{round(low*16000)}_FIRERED'
            own = {id(w) for r in runs if any(low <= _token_mid(w) <= high for w in r['words']) for w in r['words']}
            candidates.extend(_fill_rows(tokens, hole[0], hole[1], label, own, covered))
        accepted = []
        if candidates:
            result, accepted = merge_rows(result, candidates, holes)
            filled.extend(accepted)
        if not used and not accepted:
            continue
        update_gap(gap, [*used, *accepted], source=FILL_SOURCE, request_count=0)
        gap['independent_fill'] = dict(source=independent.get('source'), target_ranges=target,
                                       holes=[list(h) for h in holes], rows=len(accepted),
                                       shared_rows=len(used),
                                       characters=sum(len(_content(r['text'])) for r in accepted),
                                       review='listen_and_confirm')
        # VAD edges outside the words (breath, trailing room tone): the model
        # that heard this hole wrote nothing there. The fill's own review
        # item covers the hole; do not report the same stretch twice.
        rest = gap.get('remaining_ranges') or []
        if rest and not any(a <= _token_mid(t) <= b for a, b in rest for t in tokens):
            gap['independent_fill']['unworded_ranges'] = [list(r) for r in rest]
            gap.update(remaining_ranges=[], status='recovered')
    return result


def _missing_words(heard, written):
    """[(start, end)] of the independent characters the written text lacks, runs of three or more."""
    heard, written = _content(heard), _content(written)
    runs = []
    for tag, a, b, c, d in SequenceMatcher(None, heard, written, autojunk=False).get_opcodes():
        if tag in ('delete', 'replace') and (b-a)-(d-c) >= MIN_INDEPENDENT_CHARS:
            runs.append((a, b))
    return runs


def _reopen(state, gap, spans, text, *, basis, supported):
    """Put words nobody wrote back on the list, on their own evidence.

    What else is still open in ``gap`` keeps its own state: the words of one
    place say nothing about the rest of it, so they become a gap beside it.
    """
    evidence = dict(source='firered', characters=len(_content(text)), text=text[:120], basis=basis)
    if subtract(gap.get('remaining_ranges') or (), spans, minimum=.05):
        source, low, high = gap, spans[0][0], spans[-1][1]
        gap = _word_gap(state, low, high, [], evidence=copy.deepcopy(source.get('evidence') or {}),
                        split_from=source['id'], attempts=copy.deepcopy(source.get('attempts') or []),
                        previous_text=source.get('previous_text', ''), next_text=source.get('next_text', ''))
        state['gaps'].append(gap)
    gap['short_remainder'] = True
    gap['remaining_ranges'] = [list(r) for r in spans]
    gap['recovered_ranges'] = [list(r) for r in subtract(gap.get('recovered_ranges', ()), spans)]
    gap['remaining_evidence'] = evidence
    held = gap.setdefault('evidence', {})
    for name in ('independent_hint', 'independent_sound', 'corroboration_spent'):
        held.pop(name, None)
    if supported:
        gap.update(status='partial', classification='supported_speech_gap')
        held['speech_corroborated'] = True
    else:
        held.update(speech_corroborated=False, independent_hint=text[:120])
        gap.update(status='needs_confirmation', classification='uncertain_speech')
    return gap


def recall_short(state, rows, tokens):
    """Reopen a recovered gap where a word was heard that the answer does not hold.

    Voice activity alone does not make a piece under a second a gap, but a word
    the independent recognizer heard there does, however short the piece is.
    The whole phrase is offered: 鞋 alone stood in the piece 只高跟鞋 left over.
    One character, or a phrase of which only one stands outside every line, is
    listed for listening and never written.
    """
    words = _without_exclusions(_usable_tokens(tokens), _confirmed_exclusions(state))
    covered = text_ranges(rows)
    opened, taken = [], set()
    runs = missed_runs(rows, words)
    for gap in list(state.get('gaps', [])):
        if (not gap.get('recovered_ranges') or gap.get('status') in {'excluded', 'non_speech'}
                or not (gap.get('evidence') or {}).get('speech_corroborated')):
            continue
        reach = gap['start']-TOLERANCE-.05, gap['end']+TOLERANCE+.05
        for index, run in enumerate(runs):
            loose = [w for w in run['words'] if reach[0] <= _token_mid(w) <= reach[1]
                     and not any(a <= _token_mid(w) <= b for a, b in covered)]
            whole = not under_primary((run['start'], run['end']), covered)
            if index in taken or not loose or run['breath']:
                continue
            taken.add(index)
            spans = union(p for p in subtract([(run['start'], run['end'])], covered, minimum=.05))
            if spans:
                opened.append(_reopen(state, gap, spans, run['text'], basis='independent_asr_words_inside_remaining_ranges',
                    supported=run['units'] > 1 and (len(loose) > 1 or run['units'] >= MIN_INDEPENDENT_CHARS and whole))['id'])
    return opened


def reassess_remaining(state, rows, tokens):
    """Judge what is left of a partly recovered gap by the evidence inside it.

    2026-12-23 (job 4bd6880c): a 2.52 s gap was supported by six FireRed words
    (无条件服从准). The retry returned exactly those words, and the 1.03 s before
    them stayed 部分完成 on the evidence of words already recovered. The rest
    keeps ``supported_speech_gap`` only when an independent word lies in it that
    no line covers; otherwise only voice activity is left, and it stays listed
    for a person to listen to. Nothing is removed and no threshold changes.
    """
    words = _without_exclusions(_usable_tokens(tokens), _confirmed_exclusions(state))
    covered = text_ranges(rows)
    changed = []
    for gap in list(state.get('gaps', [])):
        # The retry's text must hold the words that made this a gap: 嗯 over
        # 无条件服从准 recovered nothing, whatever time it carries.
        evidence = gap.get('evidence') or {}
        heard = gap.get('_words') or [w for w in words if gap['start'] <= _token_mid(w) <= gap['end']]
        if (not evidence.get('independent_text') or not gap.get('recovered_ranges') or not heard
                or gap.get('split_from') or evidence.get('independent_hint')
                or gap.get('status') in {'excluded', 'non_speech'} or gap.get('independent_fill')):
            continue
        reach = min(gap['start'], heard[0]['start'])-TOLERANCE, max(gap['end'], heard[-1]['end'])+TOLERANCE
        written = ''.join(str(r.get('text') or '') for r in rows if _overlaps(reach, (float(r['start']), float(r['end']))))
        places = [i for i, w in enumerate(heard) for _ in _content(w['text'])]
        lost = [heard[places[a]:places[b-1]+1] for a, b in _missing_words(''.join(w['text'] for w in heard), written)]
        # Words another place already lists are that place's evidence. A phrase that lies
        # mostly under the neighbouring line is another voice's and keeps its own note.
        others = [r for r in rows if not _overlaps((float(r['start']), float(r['end'])), (gap['start'], gap['end']))]
        above = text_ranges(others)
        around = unwritten_runs([r for r in rows if _overlaps(reach, (float(r['start'])-12., float(r['end'])+12.))],
                                [t for t in words if reach[0]-10. <= _token_mid(t) <= reach[1]+10.])
        voices = {(w['start'], w['text']) for run in around if run['units'] > MIN_INDEPENDENT_CHARS
                  and under_primary((run['start'], run['end']), above) for w in run['words']}
        listed = [span for g in pending(state) if g is not gap for span in g.get('remaining_ranges') or ()]
        lost = [part for part in lost if not all((w['start'], w['text']) in voices for w in part)
                and not any(_overlaps((part[0]['start'], part[-1]['end']), span) for span in listed)]
        if not lost:
            continue
        _reopen(state, gap, union((part[0]['start'], part[-1]['end']) for part in lost),
                ''.join(w['text'] for part in lost for w in part),
                basis='independent_words_not_in_recovered_text', supported=True)
    for gap in pending(state):
        evidence = gap.get('evidence') or {}
        if ((gap.get('remaining_evidence') or {}).get('basis') == 'independent_words_not_in_recovered_text'
                or gap.get('split_from')):
            continue
        reply = evidence.get('independent_hint') and not gap.get('remaining_evidence')
        if (not reply and gap.get('classification') != 'supported_speech_gap' or not gap.get('recovered_ranges')
                or not gap.get('remaining_ranges') or evidence.get('speech_verified')
                or not reply and not evidence.get('independent_text') or gap.get('error_category')
                or any(a.get('error') for a in gap.get('attempts', ()))
                or not any(a.get('source') != 'moss_worker' for a in gap.get('attempts', ()))):
            continue
        # The recorded range was shrunk by the tolerance; look up to the lines themselves.
        inside = [w for w in words if any(a-TOLERANCE <= _token_mid(w) <= b+TOLERANCE for a, b in gap['remaining_ranges'])
                  and not any(a <= _token_mid(w) <= b for a, b in covered)]
        text = ''.join(w['text'] for w in inside)
        gap['remaining_evidence'] = dict(source='firered', characters=len(_content(text)), text=text[:120],
                                         basis='independent_asr_words_inside_remaining_ranges')
        if _content(text):
            if reply:
                evidence['independent_hint'] = text[:120]
            continue
        evidence.pop('independent_hint', None)
        evidence['speech_corroborated'] = False
        evidence['corroboration_spent'] = 'words_already_recovered'
        gap.update(classification='uncertain_speech', status='needs_confirmation')
        if gap.get('nominated_by'):
            # Only its words made this a gap, and they are written now.
            gap.update(remaining_ranges=[], status='recovered')
        changed.append(gap['id'])
    return changed


def discard_independent_fill(state, payload):
    """Undo the fill when the task language rules out the evidence model."""
    def keep(row):
        return row.get('source') != FILL_ROW_SOURCE
    for key in ('segments', 'references'):
        if isinstance(payload.get(key), list):
            payload[key] = [row for row in payload[key] if keep(row)]
    if (state or {}).get('overlap_fill'):
        state['overlap_fill'] = dict(state['overlap_fill'], rows=[], discarded='task_language')
    if (state or {}).get('gaps'):
        # A place only this model's words pointed at goes with them, unless the primary's retry wrote it.
        state['gaps'] = [g for g in state['gaps'] if not g.get('nominated_by')
                         or g.get('status') == 'recovered' and not g.get('independent_fill')]
    for gap in (state or {}).get('gaps', []):
        fill = gap.pop('independent_fill', None)
        for name in ('independent_hint', 'independent_sound'):
            (gap.get('evidence') or {}).pop(name, None)
        if (gap.get('evidence') or {}).pop('independent_text', None):
            gap['evidence']['speech_corroborated'] = False
            if gap.get('status') == 'pending':
                gap.update(status='needs_confirmation', classification='uncertain_speech')
        if fill:
            gap['remaining_ranges'] = fill['target_ranges']
            gap['recovered_ranges'] = [list(r) for r in subtract(gap.get('recovered_ranges', []), fill['target_ranges'])]
            gap['recovery_source'] = None
            gap.update(status='needs_confirmation', classification='uncertain_speech',
                       independent_fill_discarded='task_language')


def tail_gaps(gaps, duration):
    """Primary-response gaps after the last primary line, when speech reaches the end."""
    tail = [g for g in gaps if g.get('first_missing_stage') == 'parsed_response'
            and 'next_text' in g and not g.get('next_text')]
    if not tail or float(duration or 0)-max(g['end'] for g in tail) > TAIL_SECONDS:
        return []
    return tail


FOREIGN_RUN_LETTERS = 8
_CJK = re.compile(r'[㐀-鿿]')
_LATIN = re.compile(r'[A-Za-z]')


def without_foreign_runs(tokens):
    """Drop runs of 8+ Latin letters with no Chinese character among them.

    2026-11-22 (user, 1 h Chinese stream): FireRed heard background English
    lyrics (feel it in my body feel it in my feet) where the primary wrote
    nothing; they corroborated a speech gap and were filled into the
    subtitles for the user to delete. Short English (OK, try again) stays.
    Only called for a Chinese task.
    """
    tokens = list(tokens or ())
    keep = [True]*len(tokens)
    run = []

    def close():
        if sum(len(_LATIN.findall(str(tokens[i].get('text') or ''))) for i in run) >= FOREIGN_RUN_LETTERS:
            for i in run:
                keep[i] = False
        run.clear()

    for index, token in enumerate(tokens):
        text = str(token.get('text') or '')
        if _LATIN.search(text) and not _CJK.search(text):
            if run and float(token.get('start', 0)) - float(tokens[run[-1]].get('end', 0)) > 1.:
                close()
            run.append(index)
        elif _CJK.search(text):
            close()
    close()
    return [token for token, kept in zip(tokens, keep) if kept]


def audit_primary(payload, speech, context, *, duration, legacy, runner=None, source='',
                  independent=(), fill_independent=False):
    """Shared local/cloud entry after raw responses and before admission/alignment.

    ``independent``: global word rows of an evidence recognizer that already
    finished (FireRed beside an online primary). Their words corroborate VAD
    gaps (which then get the normal primary retry) and, with
    ``fill_independent``, fill what the retry did not recover.
    """
    language = str(getattr(context, 'task_language', '') or getattr(context, 'requested_language', '') or '')
    if independent and language.split('-')[0] == 'zh':
        independent = without_foreign_runs(independent)
    execution = payload.get('execution') or {}
    refused = [(g['start'], g['end']) for g in payload.get('cloud_gaps', [])]
    windows = execution.get('windows', [])
    if source == "firered":
        from .firered_pause import failed_windows
        windows = [*windows, *failed_windows(payload.get("segments", []))]
    state = make_state(speech, payload.get('segments', []), duration=duration, excluded=refused,
        windows=windows, identity=context.media_identity.get('fingerprint', context.job_id), source=source)
    state['provider_empty_windows'] = copy.deepcopy(payload.get('provider_empty_windows') or [])
    # Service refusals have already had their permitted local fallback. Keep
    # their category and outcome, never send them back through remote retries.
    for gap in copy.deepcopy(payload.get('speech_gap_results', [])):
        # cloud_gap_fill names its reason here ('speech_unconfirmed'); every reader expects a record.
        if not isinstance(gap.get('evidence') or {}, dict):
            gap['evidence'] = dict(basis=gap['evidence'])
        state['gaps'].append(gap)
    state['excluded_ranges'] = []
    worker_history = []
    for chunk in (payload.get('chunks', []) if source == 'moss' else []):
        recovery = chunk.get('recovery') or {}
        if not recovery:
            continue
        offset = float(chunk['offset'])
        attempts = []
        for index, original in enumerate(recovery.get('attempts', []), 1):
            attempt = {key: copy.deepcopy(original[key]) for key in ('complete', 'generation_attempts',
                'generated_tokens', 'end_reason', 'elapsed_seconds', 'accepted_segments', 'error', 'error_category')
                if key in original}
            attempt.update(source='moss_worker', request_id=f"W{chunk['chunk_id']}:R{index}",
                           start=offset+float(original['start']), end=offset+float(original['end']),
                           clock='task_pcm_zero', measurement_origin='retained_window_output')
            attempts.append(attempt)
        targets = [[offset+a, offset+b] for a,b in recovery.get('target_ranges', recovery.get('remaining_ranges', []))]
        remaining = [[offset+a, offset+b] for a,b in recovery.get('remaining_ranges', [])]
        history = dict(window_id=chunk['chunk_id'], targets=targets, remaining_ranges=remaining,
            reason=list(recovery.get('reason', [])), first_missing_stage='parsed_response',
            recovery_source='moss_worker', attempts=attempts,
            result='partial' if remaining else 'recovered', range_kind='audio_target_with_independent_speech_audit')
        worker_history.append(history)
        for gap in state['gaps']:
            related = [attempt for attempt in attempts
                       if _overlaps((gap['start'], gap['end']), (attempt['start'], attempt['end']))]
            if related:
                gap['attempts'].extend(copy.deepcopy(related))
                gap['recovery_source'] = 'moss_worker'
    state['worker_recovery'] = worker_history
    state['provider'] = source
    endpoint = getattr(context, 'asr_endpoint_snapshot', {}) or {}
    state['execution_identity'] = dict(backend=source, model=payload.get('model') or endpoint.get('model'),
                                     provider=endpoint.get('provider'), protocol=endpoint.get('protocol'))
    snapshot = getattr(context, 'recognition_snapshot', {}) or {}
    previous = ((snapshot.get('project') or {}).get('generation_metadata') or {}).get(KEY) or {}
    if previous.get('identity') == state.get('identity'):
        state['decisions'] = copy.deepcopy(previous.get('decisions') or {})
    state['input_sequence'] = copy.deepcopy(snapshot.get('sequence'))
    state['input_offset_ms'] = (snapshot.get('range_ms') or [0])[0]
    raw_rows = [dict(row, start=float(chunk['offset'])+float(row['start']),
                          end=float(chunk['offset'])+float(row['end']))
                for chunk in payload.get('chunks', []) for row in chunk.get('segments', [])]
    for gap in state['gaps']:
        if gap.get('service_gaps'):
            continue
        empty = [row for row in state['provider_empty_windows'] if _overlaps((gap['start'], gap['end']), (row['start'], row['end']))]
        if empty:
            gap.update(provider_empty_windows=empty, reason='provider_no_words_with_speech_evidence')
        if any(_overlaps((gap['start'], gap['end']), span) for span in text_ranges(raw_rows)):
            gap.update(first_missing_stage='window_merge', reason='parsed_text_lost_in_merge',
                       recovery_source='retained_upstream', status='needs_confirmation')
        elif 'token_limit' in gap['reason'] or 'unexpected_stop' in gap['reason']:
            gap['first_missing_stage'] = 'response_generation'
        before = [row for row in payload.get('segments', []) if float(row['end']) <= gap['start']]
        after = [row for row in payload.get('segments', []) if float(row['start']) >= gap['end']]
        gap['previous_text'] = str(max(before, key=lambda r: float(r['end']))['text'])[:240] if before else ''
        gap['next_text'] = str(min(after, key=lambda r: float(r['start']))['text'])[:240] if after else ''
        gap['request_receipts'] = [copy.deepcopy(row['asr_language_receipt']) for row in payload.get('segments', [])
            if row.get('asr_language_receipt') and _overlaps((gap['start'], gap['end']),
                (float(row['asr_language_receipt']['start']), float(row['asr_language_receipt']['end'])))]
    from ..glossary.adaptive_delivery import exclusions
    state['_memory_exclusions'] = exclusions(context)
    _confirmed_exclusions(state)
    checkpoint(state, 'parsed_response', payload.get('segments', []))
    if independent:
        nominate(state, payload.get('segments', []), independent)
        promoted = corroborate(state, independent, rows=payload.get('segments', []))
        if promoted:
            state['independent_evidence'] = dict(source='firered', corroborated_gap_ids=promoted)
    if runner is not None:
        old = payload.get('segments', [])
        cancel = getattr(context.cancellation_token, 'raise_if_cancelled', lambda: None)
        spent = execution.get('recovery_cost') or {}
        payload['segments'] = recover(state, old, runner, source=source, cancel=cancel,
            context_seconds=API_CONTEXT_SECONDS if source == 'api' else 2,
            max_requests=max(0, 24-int(spent.get('request_count') or 0)),
            max_audio_seconds=max(0, 1800-float(spent.get('audio_seconds') or 0)),
            max_elapsed_seconds=max(0, 900-float(spent.get('elapsed_seconds') or 0)))
        state['worker_recovery_cost'] = copy.deepcopy(spent)
        added = [row for row in payload['segments'] if row not in old]
        payload.setdefault('references', []).extend(copy.deepcopy(added))
    if independent:
        reopened = recall_short(state, payload.get('segments', []), independent)
        if reopened:
            state.setdefault('independent_evidence', dict(source='firered'))['short_remainder_gap_ids'] = reopened
    if independent and fill_independent:
        old = payload.get('segments', [])
        payload['segments'] = fill_from_independent(state, old, independent, duration=duration)
        added = [row for row in payload['segments'] if row not in old]
        if added:
            payload.setdefault('references', []).extend(copy.deepcopy(added))
            state.setdefault('independent_evidence', dict(source='firered'))['filled_rows'] = len(added)
    if independent:
        settled = reassess_remaining(state, payload.get('segments', []), independent)
        if settled:
            state.setdefault('independent_evidence', dict(source='firered'))['reassessed_gap_ids'] = settled
    state.pop('_memory_exclusions', None)
    for gap in state['gaps']:
        gap.pop('_words', None)
    context.speech_coverage = state
    legacy.record_run_event('speech_coverage', **state, pending_gap_count=len(pending(state)))
    return state


def finalize(context, cues, legacy):
    state = getattr(context, KEY, {})
    if not state:
        return
    checkpoint(state, 'final_cues', cues, excluded=state.get('excluded_ranges', []))
    rows = pending(classify_state(state))
    speech = subtract(state.get('speech_ranges', []), state.get('excluded_ranges', []))
    uncovered = subtract(speech, text_ranges(cues))
    speech_seconds = sum(end-start for start, end in speech)
    uncovered_seconds = sum(end-start for start, end in uncovered)
    failed_rows = [row for row in rows if row['classification'] == 'processing_failure']
    failed_seconds = sum(end-start for start, end in union(
        span for row in failed_rows for span in row.get('remaining_ranges', [[row['start'], row['end']]])))
    state['coverage_metrics'] = dict(
        evidence_type='voice_activity_intersected_with_subtitle_times',
        speech_seconds=round(speech_seconds, 3),
        covered_speech_seconds=round(speech_seconds - uncovered_seconds, 3),
        timing_coverage_rate=round(1. - uncovered_seconds / speech_seconds, 6) if speech_seconds else None,
        longest_uncovered_seconds=round(max((end-start for start, end in uncovered), default=0.), 3),
        uncovered_ranges=[list(span) for span in uncovered],
        supported_pending=sum(row['classification'] == 'supported_speech_gap' for row in rows),
        failed_pending=sum(row['classification'] == 'processing_failure' for row in rows),
        speech_failure_count=len(failed_rows),
        speech_failure_seconds=round(failed_seconds, 3),
        uncertain_pending=sum(row['classification'] == 'uncertain_speech' for row in rows),
        recovered_gaps=sum(gap.get('status') == 'recovered' for gap in state.get('gaps', [])),
        annotated_word_omission_rate=None, annotated_utterance_omission_rate=None,
    )
    tail = tail_gaps(rows, state.get('duration'))
    named_tail = {g['id'] for g in tail}
    for gap in state.get('gaps', []):
        if gap['id'] in named_tail:
            gap['tail_without_text'] = True
    if tail:
        # 2026-11-19: speech running to the end of the media with no line
        # after it is one obvious problem, not one more warning among dozens
        # of short VAD blips (39 in the reported job). One item names it.
        start, end = min(g['start'] for g in tail), max(g['end'] for g in tail)
        legacy.add_review_item(start, '片尾语音没有字幕',
            f"{start:.3f}–{end:.3f}s · 主力转写在 {start:.1f}s 后没有文字，片尾检测到疑似人声；请试听，或框选这段重新识别",
            priority=1, severity='warning')
    tail_ids = {g['id'] for g in tail}
    for gap in rows:
        if gap['id'] in tail_ids and gap['classification'] != 'processing_failure':
            continue
        # Where text is still missing, and why, in words a person can act on.
        spans = remaining_ranges(gap)
        duration = sum(end-start for start, end in spans)
        places = '、'.join(f'{_clock(start)}–{_clock(end)}' for start, end in spans)
        detail = (f"{places} · 缺失 {duration:.3f}s · {gap_reason(gap)} · "
                  f"阶段：{STAGE_LABELS.get(gap['first_missing_stage'], gap['first_missing_stage'])} · "
                  "可在工作台「语音缺口与时间核对」跳转试听、只重试这一段，或确认无语音")
        label = ('语音处理失败' if gap['classification'] == 'processing_failure' else
                 '语音缺口待恢复' if gap['classification'] == 'supported_speech_gap' else '疑似语音待试听确认')
        # 2026-11-22: voice activity alone, with no words from either
        # recognizer, is a note (180 of 303 "problems" in a 1 h stream).
        legacy.add_review_item(spans[0][0], label, detail, priority=3, gap_id=gap['id'],
                               severity='info' if gap['classification'] == 'uncertain_speech' else 'warning')
    for gap in state.get('gaps', []):
        fill = gap.get('independent_fill')
        if fill and fill.get('rows'):
            low = min(h[0] for h in fill['holes']) if fill.get('holes') else gap['start']
            high = max(h[1] for h in fill['holes']) if fill.get('holes') else gap['end']
            legacy.add_review_item(low, 'FireRed 补字待试听',
                f"{low:.3f}–{high:.3f}s · 主力转写没有这段文字，已用 FireRedASR2 识别结果补上 {fill.get('characters', 0)} 字；请试听确认",
                priority=2, severity='warning')
    # 2026-11-20: a second voice under one primary speaker's line.
    for row in (state.get('overlap_fill') or {}).get('rows', []):
        if row.get('inserted') is False:
            # Speakers turned off: one lane, so the second voice stays out.
            legacy.add_review_item(row['start'], '叠话待试听',
                f"{row['start']:.3f}–{row['end']:.3f}s · 说话人区分已关闭，未另开轨道；"
                f"FireRedASR2 在这段还听到：{row.get('text', '')}。需要时请试听后手动加入",
                row.get('text', ''), priority=2, severity='info')
            continue
        legacy.add_review_item(row['start'], '叠话补字待试听',
            f"{row['start']:.3f}–{row['end']:.3f}s · 主力转写这段只有 {row.get('primary_speaker') or '一位说话人'}，"
            f"FireRedASR2 还听到另一段话，已补上 {row.get('characters', 0)} 字；请试听确认说话人和文字",
            priority=2, severity='warning')
    legacy.record_run_event('speech_coverage_final', **dict(state, pending_gap_count=len(rows),
        severity='warning' if failed_rows else 'info', speech_failure_count=len(failed_rows),
        speech_failure_seconds=round(failed_seconds, 3)))


def reconcile_legacy_text_loss(project):
    """Recheck derived interval-only claims; retain receipts, never label silence."""
    state=project.generation_metadata.get(KEY)
    if not isinstance(state,dict) or not state.get('gaps'):
        return []
    raw=(project.generation_metadata.get('speaker_recovery') or {}).get('raw_segments',[])
    if not raw:
        return []
    before=_text_snapshot(raw)
    after=_text_snapshot(project.cues)
    index=_retention_index(after)
    resolved=[]
    for gap in pending(state):
        if gap.get('reason')!='downstream_text_loss' or gap.get('comparison')=='text_and_source_identity':
            continue
        parents=[r for r in before if _overlaps((r['start'],r['end']),(gap['start'],gap['end']))]
        if parents and all(text_retained(row,after,index=index) for row in parents):
            gap['text_reconciliation']=dict(rule=POLICY,previous_status=gap.get('status'),
                reason='text_retained_timing_contracted',source_ids=[r['id'] for r in parents],
                acoustic_verification='not_performed',request_count=0)
            gap['status']='excluded'
            resolved.append(gap['id'])
    return resolved
