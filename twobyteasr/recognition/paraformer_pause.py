"""Recheck Paraformer clocks that put speech inside sustained PCM silence."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .quiet_cut import internal_pause_cuts


def speech_windows(audio, rate, tokens, check, *, conflicts=None):
    """Only pay for a second decode if a sustained pause contradicts CIF."""
    import numpy as np
    from .vad import bounded_rms

    seams = internal_pause_cuts(audio, rate, 0., len(audio)/rate, check=check)
    if not seams:
        return []
    # A single phrase can have only leading/trailing silence. Those seams
    # indicate a contradiction too, even though they are not internal cuts.
    cuts = [pos for t, _, _ in seams if 0 < (pos := round(t * rate)) < len(audio)]
    leading = seams[0][2] if seams[0][0] == 0 else None
    trailing = seams[-1][1] if seams[-1][0] == len(audio)/rate else None
    quiet = iter((a + (.12 if a else 0.), b - (.12 if b < len(audio)/rate else 0.))
                 for _, a, b in seams)
    gap = next(quiet, None)
    found = False
    for i, token in enumerate(tokens):
        if not i % 1024:
            check()
        middle = (token['start'] + token['end']) / 2
        while gap and middle > gap[1]:
            gap = next(quiet, None)
        # A wide token can cover the speech and seconds of silent padding,
        # while its centre still falls squarely inside the active region.
        if ((leading is not None and token['start'] < leading - .9)
                or (trailing is not None and token['end'] > trailing + .9)
                or (gap and gap[0] <= middle <= gap[1])):
            found = True
            if conflicts is None:
                break
            conflicts.add(token['start'])
    if not found:
        return []

    frame = max(1, round(.01 * rate))
    pad = round(.12 * rate)
    bounds = [0, *cuts, len(audio)]
    result = []
    for a, b in zip(bounds, bounds[1:]):
        check()
        data = np.asarray(audio[a:b], dtype=np.float32)
        if len(data) < frame:
            return []
        rms = bounded_rms(data, frame, frame, check=check)
        activity = np.flatnonzero(rms > max(.001, .015 * float(rms.max())))
        if not activity.size:
            return []
        start = a + frame * int(activity[0])
        stop = a + frame * (int(activity[-1]) + 1)
        result.append((max(a, start-pad), min(b, stop+pad), start, stop))
    return result


def recheck(audio, windows, rate):
    from . import asr
    if getattr(asr.sys, 'frozen', False):
        jobs = [dict(start=a/rate, end=b/rate, audio=(audio[a:b], rate)) for a,b,_,_ in windows]
        return asr._transcribe_funasr_worker('paraformer', jobs, native=True)
    model, _ = asr._load_funasr_model('paraformer')
    rows = []
    with tempfile.TemporaryDirectory(prefix='paraformer-pause-') as folder:
        path = str(Path(folder)/'speech.wav')
        for a, b, _, _ in windows:
            asr._raise_if_queue_cancelled()
            asr.write_pcm16_wav(path, audio[a:b])
            rows.append(asr.funasr_single_row(asr._funasr_generate(model, path, 'paraformer')))
    return rows


def _one_extra_window(original, readings):
    """Find a unique *whole* omitted interval, never a partial or repeated match."""
    if len(readings) < 3 or not all(readings):
        return
    combined = ''.join(readings)
    excess = len(combined) - len(original)
    if excess <= 0:
        return
    # A cut is possible only if its prefix and suffix both match. Linear even
    # for a long recording full of the same short replies.
    prefix = next((i for i, (a, b) in enumerate(zip(original, combined)) if a != b), len(original))
    suffix = next((i for i, (a, b) in enumerate(zip(reversed(original), reversed(combined)))
                   if a != b), len(original))
    offset = 0
    candidates = []
    for index, text in enumerate(readings):
        if len(text) == excess and len(original) - suffix <= offset <= prefix:
            candidates.append(index)
        offset += len(text)
    if len(candidates) == 1 and 0 < candidates[0] < len(readings) - 1:
        i = candidates[0]
        if min(len(readings[i-1]), len(readings[i+1])) >= 3:
            return i


def _assign(tokens, rows, *, conflicts=()):
    """Require a unique monotone partition. Local text is never adopted."""
    from ..subtitle_rules.text_rules import content_exact
    from .asr import _clean_funasr_text
    original = [content_exact(t['text']) for t in tokens]
    if not all(original):
        return
    ends = {}
    offset = 0
    for i, unit in enumerate(original, 1):
        offset += len(unit)
        ends[offset] = i
    readings = [content_exact(_clean_funasr_text(row['text'])) for row in rows]
    extra = _one_extra_window(''.join(original), readings)
    pos = first = 0
    matches, weak = [], []
    exact_phrases = set()
    strong = 0
    for index, local in enumerate(readings):
        if index == extra:
            matches.append(([], False))
            continue
        pos += len(local)
        stop = ends.get(pos)
        if not local or not stop or stop <= first:
            return
        words = tokens[first:stop]
        base = ''.join(original[first:stop])
        equal = local == base
        if equal:
            strong += 1
            exact_phrases.add(base)
        elif extra is not None:
            return
        else:
            # A single active interval with one conflicting spelling is
            # usable as a *sentence* anchor, not a source of corrections.
            same = sum(a == b for a, b in zip(local, base))
            anchored = (len(base) >= 6 and local[:2] == base[:2] and local[-2:] == base[-2:]
                        and len(base) - same <= len(base) // 5)
            if not anchored and not (len(rows) == 1 and len(base) >= 6 and same * 3 >= len(base) * 2
                                     and (local[:3] == base[:3] or local[-3:] == base[-3:])):
                weak.append((index, base, local, same))
        matches.append((words, equal))
        first = stop
    if first != len(tokens):
        return
    # An unrelated line is never justified by a large number of good
    # neighbours. A repeated phrase can be located by ordinal position only
    # if its own time is contradicted by silence and both readings recur as
    # exact anchors elsewhere. It stays a review-only sentence estimate.
    if weak:
        if len(rows) < 4 or strong * 2 < len(rows):
            return
        uncertain = 0
        for index, base, local, same in weak:
            words = matches[index][0]
            if len(base) < 4 or not any(w['start'] in conflicts for w in words):
                return
            if any(matches[i][1] for i in (index-1, index+1) if 0 <= i < len(matches)) and same*5 >= len(base)*4:
                continue
            uncertain += 1
            if (uncertain > 1 or base not in exact_phrases or local not in exact_phrases
                    or not any(abs(i-index) <= 2 and ok for i, (_, ok) in enumerate(matches))):
                return
    return matches


def offset_token(token, offset):
    """Apply a disjoint live window offset once, keeping CIF slots decoder-local."""
    item = dict(token, start=token['start'] + offset, end=token['end'] + offset)
    if token.get('cif_projection'):
        projection = token['cif_projection']
        item['cif_projection'] = dict(projection, base_start_s=projection['base_start_s'] + offset)
    return item


def recover(audio, tokens, rate, *, sample_offset=0, unresolved=None):
    """Return verified rows, retaining conflicting activity for callers that publish a fallback."""
    from . import asr
    if not tokens or len(audio) < rate:
        return
    conflicts = set()
    windows = speech_windows(audio, rate, tokens, asr._raise_if_queue_cancelled, conflicts=conflicts)
    if not conflicts:
        return
    offset = sample_offset / rate
    asr._raise_if_queue_cancelled()
    mapping = None
    if windows:
        try:
            rows = recheck(audio, windows, rate)
            if len(rows) == len(windows):
                mapping = _assign(tokens, rows, conflicts=conflicts)
        except asr.CancelledError:
            raise
        except (RuntimeError, ValueError, OSError, TypeError, KeyError):
            mapping = None
        asr._raise_if_queue_cancelled()
    if not mapping:
        if unresolved is not None:
            unresolved.update(t + offset for t in conflicts)
        asr.add_review_item(offset + min(conflicts), 'Paraformer 字时待复核',
                            '原字时落入长静音，分窗结果无法逐段对应。保留原稿，请对照原音核对时间。', priority=2)
        return
    result = []
    for (a, b, start, stop), (original, same), row in zip(windows, mapping, rows):
        asr._raise_if_queue_cancelled()
        if not original:
            # Do not insert a second-pass reading into the first transcript.
            pending = dict(active_samples=[start+sample_offset, stop+sample_offset],
                           sample_range=[a+sample_offset, b+sample_offset], local_text=row['text'],
                           local_cif=asr.funasr_timestamp_tokens(row, base_start=(a+sample_offset)/rate,
                                                                 duration=(b-a)/rate))
            result[-1]['paraformer_pause'].setdefault('unmatched_windows', []).append(pending)
            asr.add_review_item((start+sample_offset)/rate, 'Paraformer 疑似漏句',
                                '这段有声音，分窗文字在主稿里找不到。保留原稿，请听原音确认。', priority=2)
            continue
        text = asr._join_word_texts(t['text'] for t in original)
        raw = asr.funasr_timestamp_tokens(row, base_start=a/rate, duration=(b-a)/rate)
        # Acoustic phrase bounds and CIF word samples are separate evidence.
        # Reject unreliable grids, including per-character estimates.
        usable = same and raw and all(
            w['source'] == 'paraformer' and w['end'] > start/rate and w['start'] < stop/rate
            for w in raw)
        if usable:
            usable = (abs(raw[0]['start']-start/rate) <= .16 and abs(raw[-1]['end']-stop/rate) <= .16)
        if sample_offset:
            original = [offset_token(t, offset) for t in original]
            raw = [offset_token(t, offset) for t in raw]
            a, b = a + sample_offset, b + sample_offset
            start, stop = start + sample_offset, stop + sample_offset
        evidence = dict(original_cif=original, sample_range=[a,b], active_samples=[start,stop],
                        local_text=row['text'], local_cif=raw, same_text=same, words_usable=bool(usable))
        if not usable:
            asr.add_review_item(start/rate, 'Paraformer 字时待复核',
                                '按原声确定句子范围。分窗文字或字时不一致，保留整段辨识原文，句内时间仅为估算。',
                                text, priority=2)
        result.append(dict(text=text, start=start/rate, end=stop/rate,
                           tokens=raw if usable else [], source='paraformer-primary',
                           timestamp_source='paraformer_cif' if usable else 'vad_window',
                           paraformer_pause=evidence))
    return result


def primary_rows(audio, tokens, rate, regions, *, sample_offset=None):
    """Use the same evidence rules in the single-pass and live producers."""
    from .asr import tokens_to_reference_chunks

    unresolved = set()
    repaired = recover(audio, tokens, rate, sample_offset=sample_offset or 0, unresolved=unresolved)
    if repaired:
        return repaired
    if sample_offset is not None:
        offset = sample_offset/rate
        end = (sample_offset+len(audio))/rate
        tokens = [offset_token(t, offset) for t in tokens
                  if 0 <= t['start'] < t['end'] and t['start'] < len(audio)/rate]
        for token in tokens:
            token['end'] = min(end, token['end'])
    rows = tokens_to_reference_chunks(tokens, regions, source='paraformer-primary')
    if not unresolved:
        return rows

    # A failed text match proves neither a replacement nor the original
    # clock. Keep the waveform and original CIF separate; mark only the rows
    # whose observations conflict with a pause, never neighbouring successes.
    for row in rows:
        if any(t['start'] in unresolved for t in row['tokens']):
            row['paraformer_pause'] = dict(original_cif=row['tokens'], words_usable=False,
                                          reason='unresolved_silence_conflict')
            row['tokens'] = [dict(t, source='paraformer-distributed') if t['start'] in unresolved else t
                             for t in row['tokens']]
    return rows
