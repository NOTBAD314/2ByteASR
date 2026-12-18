"""Conservative, local review of implausibly short MAI caption intervals."""
from collections import defaultdict
import re

PAUSE_VERSION = 'mai-measured-pauses-v2'
DISPLAY_VERSION = 'mai-final-frame-handoff-v2'
_CJK = re.compile(r"[㐀-䶿一-鿿ぁ-ヿ가-힣]")


def compressed_jobs(cues, duration, language):
    from bisect import bisect_left
    from ..subtitle_rules.display_continuity import display_boundary_reason
    ordered=sorted(cues,key=lambda c:c.start)
    starts=[c.start for c in ordered]
    jobs = []
    for cue in ordered:
        count = len(_CJK.findall(cue.text))
        if count<4 or cue.timing_locked or any(display_boundary_reason(cue,edge,getattr(cue,'display_timing_receipt',{}))
                                                for edge in ('start','end')): continue
        per_char=(cue.end-cue.start)*1000/count
        pos=bisect_left(starts,cue.end-.015)
        adjacent=any(c is not cue and c.speaker!=cue.speaker for c in ordered[pos:bisect_left(starts,cue.end+.040)])
        parts=(getattr(cue,'acoustic_word_spans',{}) or {}).get('pieces') or ()
        truncated=any(float(p.get('end_ms') or 0)>cue.end*1000+40 for p in parts)
        if per_char>=65 and not (per_char<100 and adjacent and truncated): continue
        jobs.append(dict(id=str(cue.cue_id), text=cue.text, language=language,
            parent_ids=list(dict.fromkeys(str(s['source_id']) for s in getattr(cue,'source_spans',()) if 'source_id' in s)),
            window_start_ms=max(0,round(cue.start*1000)-100),
            window_end_ms=min(round(duration*1000),round(cue.start*1000)+min(4000,count*240)+180)))
    return jobs


def repair_compressed(cues, audio, duration, legacy, context, *, segments=()):
    if getattr(context, 'task_language', 'zh') == 'zh':
        repair_pauses(cues, segments, audio, legacy)
    from .asr import resolve_qwen_aligner_local_source, run_qwen_aligner_worker, aligner_tokens
    from .service import CancelledError
    jobs = compressed_jobs(cues,duration,getattr(context,'task_language',None) or 'zh')
    if not jobs: return
    tokens = defaultdict(list)
    reason = 'aligner_unavailable'
    if audio is not None and resolve_qwen_aligner_local_source():
        try:
            payload = run_qwen_aligner_worker(audio,jobs,engine='qwen3')
            for token in aligner_tokens(payload):
                tokens[token['alignment_job']].append(token)
            reason = 'insufficient_acoustic_evidence'
        except CancelledError:
            raise
        except (RuntimeError, ValueError, OSError) as exc:
            reason = 'aligner_failed_'+type(exc).__name__
    lookup = {str(c.cue_id):c for c in cues}
    for job in jobs:
        cue = lookup[job['id']]
        parts = tokens[job['id']]
        old = [cue.start,cue.end]
        status = reason
        if (parts and ''.join(ch for p in parts for ch in p['text'] if ch.isalnum()) == ''.join(ch for ch in cue.text if ch.isalnum())
                and all(p.get('confidence',0) >= .70 for p in parts)):
            a,b = parts[0]['start'],parts[-1]['end']
            if any(c is not cue and c.start < b and c.end > a for c in cues):
                status = 'overlap_unresolved'
            elif (abs(a-cue.start)<=.12 and b>cue.end and (b-a)*1000 >= 65*len(_CJK.findall(cue.text))
                    and job['window_start_ms']<=a*1000 < b*1000<=job['window_end_ms']):
                cue.start,cue.end = a,b
                cue.start_timing_basis = cue.end_timing_basis = 'aligner_words'
                status = 'locally_aligned'
        if status != 'locally_aligned':
            legacy.add_review_item(cue.start,'MAI 边界过短',f'字幕 {cue.cue_id} 的字时长异常，需试听确认。有重叠或证据不足时保留原边界。',
                                   priority=3,severity='warning',cue_id=cue.cue_id,reason=status)
        record=dict(cue_id=cue.cue_id,before=old,after=[cue.start,cue.end],result=status,
                    window_ms=[job['window_start_ms'],job['window_end_ms']],aligned_pieces=len(parts),
                    minimum_confidence=min((p.get('confidence',0) for p in parts),default=None))
        context.speaker_recovery.setdefault('mai_boundary_review',[]).append(record)
        legacy.record_run_event('mai_boundary_review',**record)



def enabled(context, legacy):
    from ..providers.mai_transcribe import uses_fast_requests
    return (getattr(legacy, 'PRIMARY_ASR_BACKEND', '') == 'api'
            and uses_fast_requests(getattr(context, 'asr_endpoint_snapshot', None) or {}))


def _base_end(cue):
    """Undo only an identifiable generated hold. Never infer one from duration."""
    end = round(cue.end * 1000)
    prior = getattr(cue, 'display_handoff', {}) or {}
    start = round(cue.start * 1000)
    def valid(pair):
        return (isinstance(pair, (list, tuple)) and len(pair) == 2
                and all(type(v) is int for v in pair) and pair[0] == start and start < pair[1] <= end)
    if (isinstance(prior, dict) and prior.get('speech_evidence_changed') is False
            and prior.get('display_interval_ms') == [start, end] and valid(prior.get('base_display_interval_ms'))):
        end = prior['base_display_interval_ms'][1]
    receipt = getattr(cue, 'display_timing_receipt', {}) or {}
    for change in reversed(receipt.get('adjustments') or ()):
        if (isinstance(change, dict) and change.get('phase') == 'speaker_reading_tail'
                and change.get('after_ms') == [start, end] and valid(change.get('before_ms'))):
            end = change['before_ms'][1]
    return end


def reading_tails(cues, segments, duration, cuts, *, frame_guard_ms=0., defer_short_gaps=False):
    """One display budget shared by the isolated hold and inter-caption handoff."""
    from bisect import bisect_left, bisect_right
    from math import floor
    from ..subtitle_rules.display_continuity import (AUTO_GAP_MS, FINAL_HANDOFF_VERSION,
                                                     display_boundary_reason)
    natural_pauses = set()
    if not duration or not cues:
        return natural_pauses
    # Freeze the original intervals. A source speaker can be hidden in the
    # displayed transcript and still block a hold by someone else.
    starts, ends = [], []
    sources = defaultdict(list)
    for row in segments:
        sources[row.speaker].append((row.start*1000, row.end*1000))
    protected = set()
    for cue in cues:
        if display_boundary_reason(cue, 'start', getattr(cue, 'display_timing_receipt', {})):
            protected.add(cue.start*1000)
        starts.append(cue.start*1000)
        ends.append(_base_end(cue))
    starts.sort()
    ends.sort()
    fences = sorted(cuts)
    by_speaker = {key: (sorted(a for a,b in pairs), sorted(b for a,b in pairs))
                  for key, pairs in sources.items()}
    for cue in cues:
        transform = getattr(cue, 'transform', {}) or {}
        if (transform.get('hidden') or transform.get('visible') is False
                or display_boundary_reason(cue, 'end', getattr(cue, 'display_timing_receipt', {}))
                or getattr(cue, 'hidden', False) or getattr(cue, 'preserve_overlap', False)):
            continue
        base = _base_end(cue)
        start = round(cue.start*1000)
        if base <= start:
            continue
        target = min(base + 500, floor(duration*1000 + 1e-6))
        following = bisect_right(starts, base)
        next_start = starts[following] if following < len(starts) else None
        if next_start is not None:
            if next_start - base > AUTO_GAP_MS + 1e-6:
                natural_pauses.add(next_start)
            if defer_short_gaps and 0 < next_start - base <= AUTO_GAP_MS + 1e-6:
                # Leave short gaps to the shared, audited handoff pass.
                target = base
            if next_start <= target and next_start in protected:
                target = base
        pos = bisect_left(fences, base)
        if pos < len(fences):
            target = min(target, fences[pos])
        for lo, hi in [(starts, ends)] + [v for k,v in by_speaker.items() if k != cue.speaker]:
            pos = bisect_right(lo, base)
            if pos > bisect_right(hi, base):
                target = base
                break
            if pos < len(lo):
                target = min(target, floor(lo[pos] + 1e-6))
        # Test the actual proposed hold, after applying clip/speaker fences.
        # Keep full audible pauses when the hold would turn them into a flash.
        if (next_start is not None and next_start - base > AUTO_GAP_MS + 1e-6
                and next_start - target <= AUTO_GAP_MS + frame_guard_ms + 1e-6):
            target = base
        if target < base or target == round(cue.end*1000):
            continue
        cue.end = target / 1000
        cue.display_handoff = dict(version=FINAL_HANDOFF_VERSION, base_display_interval_ms=[start, base],
            display_interval_ms=[start, target], reason='mai_reading_tail', speech_evidence_changed=False)
    return natural_pauses


def finish_delivery_display(cues, segments, duration, cuts, timeline_fps):
    """One MAI delivery pass: safe reading hold, frame grid, final short handoff."""
    from bisect import bisect_left
    from math import ceil
    from ..subtitle_rules.display_continuity import display_boundary_reason
    from ..subtitle_rules.timing import TIMELINE_FPS, finish_display_handoffs

    fps = float(timeline_fps or TIMELINE_FPS)
    natural_pauses = reading_tails(cues, segments, duration, cuts,
                                   frame_guard_ms=1000/fps, defer_short_gaps=True)
    # An exact authored cut, off-grid media end or source-speaker barrier is
    # stronger than the frame-grid preference. Move only free display edges.
    fences = sorted(set(cuts) | {s.start*1000 for s in segments})
    moved = 0
    for cue in cues:
        transform = getattr(cue, 'transform', {}) or {}
        if (getattr(cue, 'hidden', False) or transform.get('hidden')
                or not transform.get('visible', True) or getattr(cue, 'preserve_overlap', False)):
            continue
        start, end = cue.start, cue.end
        receipt = getattr(cue, 'display_timing_receipt', {})
        def snapped(value, edge):
            nearest = round(value*fps)/fps
            # Reports/caches may use rounded milliseconds, e.g. 64633 for
            # frame 3878 at 60 fps. Do not advance it another frame.
            target = nearest if abs(nearest-value) <= .00051 else ceil(value*fps - 1e-7)/fps
            low, high = sorted((value*1000, target*1000))
            cut = bisect_left(fences, low - 1e-6)
            if (display_boundary_reason(cue, edge, receipt)
                    or cut < len(fences) and fences[cut] < high - 1e-6
                    or duration and target > duration):
                return value
            return target
        new_start, new_end = snapped(start, 'start'), snapped(end, 'end')
        if new_end <= new_start:
            continue
        if abs(new_start-start) > 5e-7 or abs(new_end-end) > 5e-7:
            handoff = getattr(cue, 'display_handoff', {}) or {}
            if handoff.get('display_interval_ms') == [round(start*1000), round(end*1000)]:
                # Keep the original unextended end recoverable on a delivery retry.
                prior_end = handoff.get('base_display_interval_ms', [0, 0])[1]
                if prior_end > round(new_start*1000):
                    handoff['base_display_interval_ms'] = [round(new_start*1000), prior_end]
                    handoff['display_interval_ms'] = [round(new_start*1000), round(new_end*1000)]
            cue.start, cue.end = new_start, new_end
            moved += ([round(start*1000), round(end*1000)] !=
                      [round(new_start*1000), round(new_end*1000)])
    displayed_speakers = {cue.speaker for cue in cues if not getattr(cue, 'hidden', False)
                          and not (getattr(cue, 'transform', {}) or {}).get('hidden')
                          and (getattr(cue, 'transform', {}) or {}).get('visible', True)}
    hidden_voice_onsets = [s.start*1000 for s in segments if s.speaker not in displayed_speakers]
    return finish_display_handoffs(cues, stage='delivery', moved_to_frame_grid=moved,
        protected_boundaries=cuts, natural_pause_boundaries=natural_pauses,
        protected_voice_onsets=hidden_voice_onsets, preserve_overlaps=True)


def _observations(cue, sources):
    """Only use complete, same-text mappings of whole measured tokens."""
    from ..subtitle_rules.text_rules import content_exact
    from ..subtitle_rules.grouping_acoustics import _measured_source_words, cue_acoustic_word_spans
    spans = getattr(cue, 'acoustic_word_spans', {}) or {}
    words = spans.get('pieces', ()) if spans.get('text') == cue.text else ()
    body = content_exact(cue.text)
    if not words or ''.join(content_exact(w['text']) for w in words) != body:
        mapped = {}
        cursor = 0
        for part in getattr(cue, 'source_spans', ()):
            source = sources.get(str(part['source_id']))
            if source is None or source.timing_locked or source.speaker != cue.speaker:
                return []
            left = len(content_exact(source.text[:part['char_start']]))
            size = len(content_exact(part['raw_text']))
            for word in _measured_source_words(source):
                if left <= word['start'] < word['end'] <= left + size:
                    mapped[cursor + word['start'] - left] = (cursor + word['end'] - left, word)
            cursor += size
        words = cue_acoustic_word_spans(cue.text, 0, len(body), mapped)
    if not words or ''.join(content_exact(w['text']) for w in words) != body:
        return []
    previous = cue.start*1000 - 60
    for word in words:
        if (not previous <= word['start_ms'] < word['end_ms'] <= cue.end*1000 + 60
                or word['start_basis'] not in {'aligner_words','provider_words','firered_ctc_measured'}
                or word['end_basis'] != word['start_basis']
                or cue.text[word['char_start']:word['char_end']] != word['text']):
            return []
        previous = word['end_ms']
    return words


def _short_voicing(audio, word):
    """A single syllable followed by a sustained, unambiguous quiet tail."""
    if audio is None or len(word['text']) != 1 or not _CJK.fullmatch(word['text']):
        return None
    a, b = round(word['start_ms']), round(word['end_ms'])
    if not 3000 <= b-a <= 30000 or b*16 > len(audio):
        return None
    import numpy as np
    from .cue_boundary_refine import speech_band_db, HOP_MS
    origin, db = speech_band_db(audio, 16000, a, b)
    head, rest = db[2:100], db[120:-6]
    if not rest.size or not np.isfinite(db).all():
        return None
    floor, peak = np.percentile(rest, 95), np.percentile(head, 90)
    if peak - floor < 18 or rest.max() > peak - 12:
        return None
    voiced = np.flatnonzero(db[2:120] > floor + .35*(peak-floor)) + 2
    if len(voiced) < 8 or voiced[0] > 35 or np.max(np.diff(voiced)) > 20:
        return None
    return origin + (int(voiced[-1])+1)*HOP_MS


def _pause_pieces(cue, words, audio):
    from .transcript_data import SubtitleCue
    from ..subtitle_rules.timing import _inherit_repaired_source_spans
    from ..subtitle_rules.text_rules import content_exact
    from ..subtitle_rules.grouping_quality import mai_seam_damage
    cuts = []
    for index, (left, right) in enumerate(zip(words, words[1:]), 1):
        gap = right['start_ms'] - left['end_ms']
        stop = _short_voicing(audio, left)
        edge = right['char_start']
        before, after = cue.text[:edge], cue.text[edge:]
        if mai_seam_damage(content_exact(before), content_exact(after), before):
            continue
        # A shorter gap needs both measured words and a strong sentence end.
        # A space from the pause-mark request can never authorize this split.
        sentence_pause = gap >= 500 and before.rstrip().endswith(tuple('。！？.!?；;'))
        if stop is None and gap < 700 and not sentence_pause:
            continue
        cuts.append((index, edge, stop))
    if words:
        final_stop = _short_voicing(audio, words[-1])
    if not words or (not cuts and final_stop is None):
        return []
    parts = []
    first = offset = 0
    for last, boundary, stop in cuts + [(len(words), len(cue.text), final_stop)]:
        raw = cue.text[offset:boundary]
        text = raw.strip()
        start = words[first]['start_ms']/1000 if first else cue.start
        end = stop/1000 if stop else (words[last-1]['end_ms']/1000 if last < len(words) else cue.end)
        if not text or end <= start:
            return []
        piece = SubtitleCue(0, start, end, text, speaker=cue.speaker)
        piece.start_timing_basis = words[first]['start_basis'] if first else getattr(cue,'start_timing_basis','unknown')
        piece.end_timing_basis = ('speech_band_offset' if stop else words[last-1]['end_basis']
                                  if last < len(words) else getattr(cue,'end_timing_basis','unknown'))
        delta = offset + len(raw) - len(raw.lstrip())
        # Keep the raw anomalous measurement on the source only. A guessed
        # replacement token must never appear in a karaoke/word-time export.
        projected = [dict(w, char_start=w['char_start']-delta, char_end=w['char_end']-delta)
                     for w in words[first:last] if w['end_ms'] <= end*1000+.001]
        if projected:
            piece.acoustic_word_spans = dict(text=text, pieces=projected)
        parts.append(piece)
        first, offset = last, boundary
    if getattr(cue,'source_spans',None) and not _inherit_repaired_source_spans(cue, parts):
        return []
    for piece in parts:
        piece.grouping_origin = 'local_phrase_alignment'
    return parts


def repair_pauses(cues, segments, audio, legacy):
    """Repair the grouped result, including reused batches, before final timing."""
    from ..subtitle_rules.display_continuity import display_boundary_reason
    sources = {str(s.segment_id):s for s in segments}
    out, review = [], []
    changed = 0
    for cue in cues:
        if (cue.end-cue.start <= 5.05 or not _CJK.search(cue.text)
                or any(display_boundary_reason(cue, side, getattr(cue, 'display_timing_receipt', {}))
                       for side in ('start', 'end'))):
            out.append(cue)
            continue
        pieces = _pause_pieces(cue, _observations(cue, sources), audio)
        if pieces:
            changed += 1
            out.extend(pieces)
        else:
            out.append(cue)
            review.append(cue)
    if changed:
        for i,cue in enumerate(out,1):
            cue.cue_id = i
        cues[:] = out
        legacy.record_run_event('mai_measured_pause_repair', repaired=changed, resulting_cues=len(out))
    for cue in review:
        legacy.add_review_item(cue.start, 'MAI 长句待确认', '缺少可靠的词间停顿或语音终点，保留原句，请试听。',
                               priority=2, severity='review', cue_id=cue.cue_id)
