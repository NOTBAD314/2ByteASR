"""Local, reversible foreground evidence for Chinese API recordings.

A provider word time is a search window, not proof of a sound. Neither a
quiet voice nor a FireRed match alone identifies background singing.
"""
from __future__ import annotations

from bisect import bisect_left
from difflib import SequenceMatcher
import re

from .speech_coverage import _content, _usable_tokens, FILL_ROW_SOURCE

RATE = 16000
FRAME = 800  # 50 ms


def _frames(pcm, start, end):
    low, high = max(0, round(start * RATE)), min(len(pcm), round(end * RATE))
    return pcm[low:low + max(0, (high - low) // FRAME) * FRAME].reshape(-1, FRAME)


def _levels(frames):
    import numpy as np
    return 10 * np.log10(1e-12 + np.mean(frames * frames, axis=1))


def _evidence(pcm, start, end, *, tail=False):
    """Only run spectral analysis on bounded, low-contrast candidate windows."""
    import numpy as np
    if not (.14 if tail else .9) <= end - start <= 12:
        return None
    frames = _frames(pcm, start, end)
    if len(frames) < (2 if tail else 17):
        return None
    levels = _levels(frames)
    peak = float(levels.max())
    if not np.isfinite(peak) or peak < -88:
        return None
    before = _levels(_frames(pcm, start - (1.4 if tail else 7), start))
    after = _levels(_frames(pcm, end, end + (.4 if tail else 7)))
    if len(before) < 5 or len(after) < 5:
        return None
    reference = before if tail else np.concatenate((before, after))
    contrast = float(np.percentile(reference, 96) - peak)
    if not 15 <= contrast <= 60:
        return None
    median = float(np.median(levels))
    result = dict(peak_db=round(peak, 2), contrast_db=round(contrast, 2))
    if tail:
        if (np.max(after) <= peak + 6 and abs(np.median(after) - median) <= 6
                and np.max(before[-3:]) <= peak + 6):
            return result
        return None
    spread = float(np.percentile(levels, 95) - np.percentile(levels, 5))
    # Reject transient effects, dynamic speech envelopes and isolated soft
    # voices. The same background must continue across a candidate edge.
    if (spread > 10 or peak - median > 6 or
            min(abs(np.median(before[-6:]) - median), abs(np.median(after[:6]) - median)) > 4):
        return None
    power = np.abs(np.fft.rfft(frames * np.hanning(FRAME)))[:, 4:180] ** 2
    middle = power[:, 1:-1]
    peaks = ((middle > power[:, :-2]) & (middle > power[:, 2:])
             & (middle > .05 * power.max(axis=1, keepdims=True)))
    layered = float(np.mean(peaks.sum(axis=1) >= 3))
    strongest = power.argmax(axis=1)
    continuity = float(np.mean(np.abs(np.diff(strongest)) <= 1))
    flatness = float(np.median(np.exp(np.log(power + 1e-12).mean(axis=1)) /
                               (power.mean(axis=1) + 1e-12)))
    # Require sustained yet changing tonal content, not a stationary hum.
    if layered < .7 or continuity < .35 or len(set(strongest)) < 6 or flatness > .09:
        return None
    return dict(result, spread_db=round(spread, 2), tonal_continuity=round(continuity, 3),
                flatness=round(flatness, 3), layered=round(layered, 3))


def inspect_rows(rows, independent, pcm, *, lyrics=True, cancel=lambda: None):
    if pcm is None or getattr(pcm, 'ndim', 0) != 1 or not len(pcm):
        return []
    tokens = sorted(_usable_tokens(independent), key=lambda t: t['start'] + t['end'])
    midpoints = [(t['start'] + t['end']) / 2 for t in tokens]
    # Native timestamps and PCM can nominate a recheck when the grid is
    # empty. Only independent measured words can authorize a correction.
    lyrics = lyrics and bool(tokens)
    def heard(low, high):
        return _content(''.join(t['text'] for t in tokens[
            bisect_left(midpoints, low):bisect_left(midpoints, high)]))

    findings = []
    for i, row in enumerate(rows):
        if i % 32 == 0:
            cancel()
        start, end = float(row['start']), float(row['end'])
        text = str(row.get('text') or '')
        content = _content(text)
        recovery = str(row.get('speaker', '')).startswith('RECOVERY_')
        origin = ('firered_gap' if row.get('source') == FILL_ROW_SOURCE else
                  'api_gap' if recovery else 'primary')
        if lyrics and len(content) >= 3 and len(content) <= 6 * (end - start):
            music = _evidence(pcm, start, end)
            if music:
                alternative = heard(start - .1, end + .1)
                # FireRed fill is already sourced from these tokens. Never
                # count it twice as two independent recognizers.
                if len(alternative) >= 3:
                    if origin == 'firered_gap':
                        # No second text vote: demand foreground speech on
                        # BOTH sides and a sustained, layered music bed.
                        neighbors = rows[max(i-3, 0):i+4]
                        primary = [r for r in neighbors if not str(r.get('speaker', '')).startswith('RECOVERY_')]
                        supported = (music['contrast_db'] >= 20 and music['layered'] >= .9
                                     and any(0 <= start - r['end'] <= 2 for r in primary)
                                     and any(0 <= r['start'] - end <= 2 for r in primary))
                    else:
                        agreement = SequenceMatcher(None, content, alternative).ratio()
                        supported = agreement >= .65 or (agreement >= .4 and end - start >= 3
                                                         and music['contrast_db'] >= 24)
                    hide = (recovery and supported and music['contrast_db'] >= 17
                            and not row.get('overlapping_speaker_conflict'))
                    findings.append(dict(kind='background_candidate', start=start, end=end, text=text,
                                         origin=origin, acoustic=music, firered_text=alternative[:120],
                                         action='lyrics_lane' if hide else 'review'))
        source = row.get('provider_source') or {}
        words = source.get('valid_word_times') or ()
        if len(words) < 3 or len(content) < 5 or recovery:
            continue
        last = words[-1]
        suffix = _content(last.get('text'))
        raw = source.get('raw_sentence_text') or ''
        if (len(suffix) != 1 or not content.endswith(suffix) or
                not re.search(r'[，,、。！？!?]\s*' + re.escape(suffix) + r'[。！？!?…]*$', raw)):
            continue
        low, high = float(last['start']), float(last['end'])
        if not start <= low < high <= end + .02 or end - high > .04:
            continue
        if i + 1 < len(rows) and float(rows[i+1]['start']) - high < .45:
            continue
        if suffix in heard(low - .25, high + .25):
            continue
        quiet = _evidence(pcm, low, high, tail=True)
        if quiet:
            findings.append(dict(kind='unsupported_tail', start=low, end=high, text=text,
                                 origin=origin, acoustic=quiet, raw=raw, suffix=suffix,
                                 alternative=text.rstrip()[:text.rfind(suffix)], action='review'))
    return findings


def _spelling(text):
    # Subtitle wrapping may change whitespace. Punctuation and case still
    # belong to the author and must not disappear from a matching key.
    from ..providers.asr_provider_snapshot import _boundary_space
    return "".join(char for char in str(text) if not _boundary_space(char))


def _music_runs(rows, findings, pcm):
    """An independently recovered song can straddle the native sentence grid.

    Require two gap captures, one with direct text agreement, the same
    sustained music through the entire run, and no foreground-sized peak.
    Do not infer a standalone short word from its neighbours.
    """
    anchors = [f for f in findings if f['action'] == 'lyrics_lane' and f['origin'] == 'api_gap']
    if not anchors:
        return
    by_start = {row["start"]: i for i, row in enumerate(rows)}
    music = {f["start"]: f for f in findings if f["kind"] == "background_candidate"}
    for left in list(music.values()):
        if left["origin"] != "api_gap" or left["action"] != "review" or left.get('overlap'):
            continue
        i = by_start.get(left["start"])
        if i is None or i+1 >= len(rows):
            continue
        right = music.get(rows[i+1]["start"])
        if (not right or right.get("overlap") or right["origin"] != "primary"
                or not 0 <= right["start"]-left["end"] <= .4
                or not 1 <= right["end"]-right["start"] <= 2.5):
            continue
        # The run cannot absorb an intervening syllable. Any separate
        # proposal needs its own measured word and two surviving anchors.
        anchor = next((a for a in anchors if 0 <= a["start"]-right["end"] <= 2.5), None)
        if not anchor:
            continue
        j = by_start[anchor["start"]]
        if (any(r["end"]-r["start"] > .5 for r in rows[i+2:j])
                or any(r.get("overlapping_speaker_conflict") for r in rows[i:j+1])):
            continue
        bed = _evidence(pcm, left["start"], anchor["end"])
        if not bed:
            continue
        # In song, independent characters often differ even on the same
        # syllables. Require lexical agreement or a close sound match inside
        # a sustained, corroborated bed. Never apply this to a solo primary.
        agreement = SequenceMatcher(None, _content(right["text"]), _content(right["firered_text"])).ratio()
        corroborated = agreement >= .6
        if not corroborated and bed["layered"] >= .95 and bed["flatness"] < .05:
            from ..subtitle_rules.text_similarity import phonetic_text
            a, b = phonetic_text(right["text"]), phonetic_text(right["firered_text"])
            if min(len(a),len(b)) >= 6 and SequenceMatcher(None,a,b).ratio() >= .7:
                corroborated = True
        if (not corroborated or bed["contrast_db"] < 18 or bed["layered"] < .9
                or min(r["acoustic"]["layered"] for r in (left,right)) < .75
                or abs(left["acoustic"]["peak_db"] - right["acoustic"]["peak_db"]) > 2):
            continue
        findings.append(dict(kind="background_candidate", origin="music_run", action="lyrics_lane",
            start=left["start"], end=right["end"], text=left["text"]+right["text"],
            evidence_end=anchor["end"], acoustic=bed,
            sources=[dict(start=r["start"], end=r["end"], text=r["text"], origin=r["origin"])
                     for r in (left,right)]))


def _same_sources(cue, row, index):
    parts = row.get("sources") or [row]
    spans = getattr(cue, "source_spans", None) or ()
    if len(spans) != len(parts):
        return False
    for span, expected in zip(spans, parts):
        source = index.get(span.get("source_id"))
        if source is None or getattr(source, "overlapping_speaker_conflict", False):
            return False
        if (abs(source.start-expected["start"]) > .08 or abs(source.end-expected["end"]) > .08
                or _spelling(span.get("raw_text")) != _spelling(expected["text"])
                or _spelling(source.text) != _spelling(expected["text"])):
            return False
        origin = expected["origin"]
        recovered = (getattr(source, "caption_arbitration", {}) or {}).get("recovered_speaker")
        if origin == "api_gap" and not str(recovered or source.speaker).startswith("RECOVERY_"):
            return False
        if origin == "firered_gap" and source.primary_source != FILL_ROW_SOURCE:
            return False
        if origin == "primary" and (recovered or source.primary_source != "api-primary"):
            return False
    return True


def delivery_lines(cues, coverage, *, legacy=None, segments=None):
    """Require a unique assignment both ways. Never hide conflicting speech."""
    candidates = [r for r in (coverage or {}).get('foreground_evidence', ())
                  if isinstance(r, dict) and r.get('action') == 'lyrics_lane'
                  and r.get('origin') in {'api_gap', 'firered_gap', 'music_run'} and r.get('text')
                  and isinstance(r.get('start'), (int, float)) and isinstance(r.get('end'), (int, float))]
    if not candidates:
        return []
    ordered = sorted(cues, key=lambda c: c.start)
    starts = [c.start for c in ordered]
    index = {s.segment_id: s for s in segments or ()}
    proposals = {}
    for row in candidates:
        low = bisect_left(starts, row['start'] - .25)
        high = bisect_left(starts, row['start'] + .251)
        matches = [cue for cue in ordered[low:high] if abs(cue.end - row['end']) <= .25
                   and _spelling(cue.text) == _spelling(row['text'])]
        if len(matches) == 1 and (segments is None or _same_sources(matches[0], row, index)):
            cue = matches[0]
            proposals.setdefault(id(cue), []).append((cue, row))
        elif legacy is not None:
            legacy.add_review_item(row['start'], '疑似背景歌声',
                '补录片段和最终字幕无法一一对应，未自动分轨，请试听。', row['text'],
                priority=2, severity='warning')
    lines = []
    attributed = set()
    for values in sorted(proposals.values(),key=lambda v:bool(v[0][1].get("requires"))):
        cue, row = values[0]
        if len(values) != 1 or (segments is not None and any(
                other is not cue and min(other.end, cue.end)-max(other.start, cue.start) > .04
                for other in ordered if other.start < cue.end)):
            if legacy is not None:
                legacy.add_review_item(cue.start, "疑似背景歌声", "候选有歧义或叠话，已保留。", cue.text,
                                       priority=2, severity="warning")
            continue
        if not all(anchor in attributed for anchor in row.get("requires", ())):
            continue
        attributed.add(row["start"])
        lines.append(dict(start_ms=round(cue.start*1000), end_ms=round(cue.end*1000),
                          text=cue.text, origin=row['origin']))
    return sorted(lines,key=lambda row:row["start_ms"])


def _final_words(payload, independent, pcm, context, legacy, cancel, *, conflicts, protected, preferences,
                 sound=None, multiple=False):
    """Judge the words beside every sentence edge (tail_evidence.py); returns the start times it answered for."""
    from . import tail_evidence as tails
    from .sound_evidence import frames_of
    recognize = None
    if (getattr(legacy, "FIRERED_ASR_BACKEND", "") == "local"
            and getattr(legacy, "USE_FIRERED_BOUNDARY_REFINEMENT", False)
            and not getattr(context, "shard_id", None)):
        recognize = tails._worker_recognize
    state = context.speech_coverage
    learned = [preferences]

    def memory():
        # Loaded with the first candidate; the older check may have had none to load it for.
        if learned == [None]:
            from .last_good_result import optional
            from ..glossary.listen_learning import for_recording
            learned[0] = optional(lambda: for_recording(context), None, legacy, step="recording_preferences",
                                  default=None) or False
        return learned[0]

    def guarded(item):
        """A word the user confirmed, put back or marked as speech is never questioned."""
        known = memory()
        if not known:
            return False
        protects = getattr(known, "protects_word", None)
        return bool(protects and protects(item["start"], item["end"], item["suffix"])) or known.protect(
            dict(kind="unsupported_tail", start=item["start"], end=item["end"], suffix=item["suffix"]), pcm)

    def weight(item):
        """How often the user removed this very word as invented: it is heard first, never judged by that."""
        known = memory()
        history = getattr(known, "word_history", None) if known else None
        counts = history(item["suffix"]) if history else {}
        return max(0, counts.get("removed", 0)-counts.get("restored", 0))

    # An energy detector's silence is only a low volume (vad.py): no evidence about a word.
    trained = state.get("speech_ranges") if state.get("speech_detectors") == ["firered_vad"] else ()
    import time
    began, asked = time.monotonic(), []

    def second(samples, spans):
        # SenseVoiceSmall as a second, unrelated listener; where it is not installed the older rules stand alone.
        started = time.monotonic()
        frames = listener(samples, spans)
        asked.append(dict(spans=None if spans is None else len(spans), seconds=round(time.monotonic()-started, 2)))
        return frames

    listener = None if getattr(context, "shard_id", None) else _second_listener(legacy)
    found = tails.review(payload, independent, pcm, frames=frames_of(sound, tails._sound), speech=trained or (),
                         conflicts=conflicts, protected=protected, cancel=cancel, recognize=recognize,
                         record=legacy.record_run_event, guarded=guarded, weight=weight, multiple=multiple,
                         second=second if listener else None)
    known = memory()
    hold = getattr(known, "review_only", None) if known else None
    for item in found if hold else ():
        if item["action"] in ("remove", "move") and hold(item):
            # The user said of this very word, in another recording, that it was spoken: listed, never changed.
            item["action"], item["reason"] = "review", "confirmed_elsewhere"
    changed = tails.apply(payload, found, tails._measured(independent))
    done = {id(x) for x in changed}
    for item in found:
        if item["action"] in ("remove", "move", "voice") and id(item) not in done:
            item["action"] = "review"               # the line could not take it: nothing may claim it was done
    if changed:
        # What was removed on evidence is no text loss, and nothing later may put it back.
        from .speech_coverage import checkpoint
        checkpoint(state, "final_words", payload.get("segments") or (),
                   excluded=[(x["start"], x["end"]) for x in changed if x["action"] in ("remove", "move")])
    fill = state.get("overlap_fill") or {}
    voices = [x for x in changed if x["action"] == "voice"]
    if voices and fill.get("rows"):
        # The other voice has a row of its own now; it is not listed a second time as left out.
        fill["rows"] = [r for r in fill["rows"] if r.get("inserted") is not False or not any(
            r["start"] < x["end"] and r["end"] > x["start"] for x in voices)]
    listed = []
    for item in found:
        note = tails.note(item)
        if note:
            legacy.add_review_item(item["start"], note[0], note[1], item["text"],
                                   priority=1 if item["action"] in ("remove", "move") else 2,
                                   severity="info" if item["action"] in ("remove", "move") else "warning")
        if item["action"] != "keep":
            listed.append(dict(start=item["start"], end=item["end"], text=item["text"], suffix=item["suffix"],
                               action=item["action"], **tails._receipt(item)))
    state["final_words"] = listed
    # The words that were weighed and stay are part of the record too, but not of the saved result.
    kept = [dict(start=item["start"], end=item["end"], suffix=item["suffix"], **tails._receipt(item))
            for item in found if item["action"] == "keep" and (item.get("measure") or item.get("second"))]
    legacy.record_run_event("final_word_evidence", policy=tails.VERSION, candidates=len(found), findings=listed,
                            kept=kept[:400], second_listener=asked, seconds=round(time.monotonic()-began, 2))
    return {round(x["start"], 2) for x in found}


def _second_listener(legacy):
    """tail_evidence.second_listener(), unless the run says no (USE_SECOND_SOUND_LISTENER = False)."""
    if getattr(legacy, "USE_SECOND_SOUND_LISTENER", True) is False:
        return None
    from . import tail_evidence as tails
    from .last_good_result import optional
    listener = optional(tails.second_listener, None, legacy, step="second_sound_listener", default=None)
    if listener is None:
        print(f"   [智能听校] {tails.MISSING_SECOND_LISTENER}", flush=True)
    return listener


def audit_recording(payload, independent, pcm, context, legacy, *, single_lane, cancel, sound=None):
    """Run before recovered speakers are folded into S00; do not mutate raw text.

    ``sound``: FireRed's result, for the frame scores kept in it (sound_evidence.py)."""
    from .last_good_result import optional, CHECK
    settings = getattr(context, 'asr_settings_snapshot', None) or {}
    switches = settings.get('switches') or {}
    lyrics = (switches.get('background_lyrics') is not False
              and getattr(context, 'recognition_purpose', 'final') != 'analysis')
    findings = optional(
        lambda: inspect_rows(payload.get('segments', ()), independent, pcm, lyrics=lyrics, cancel=cancel),
        None, legacy, step='recording_foreground', category=CHECK, default=[],
        detail='未能核对背景歌声和句尾，请试听补录片段。')
    conflicts = (context.speech_coverage.get("overlap_fill") or {}).get("rows") or ()
    preferences = None
    guarded = set()
    snapshot = getattr(context, "glossary_snapshot", None)
    protected = {_content(word) for lib in getattr(snapshot, "libraries", ())
                 for term in lib.terms for word in (term.canonical, *term.aliases)}
    if single_lane and getattr(context, "recognition_purpose", "final") == "final":
        from .recording_corrections import correct_tails, local_tail_check
        if findings:
            from ..glossary.listen_learning import for_recording
            preferences = optional(lambda: for_recording(context), None, legacy, step="recording_preferences")
        if preferences:
            guarded = optional(lambda: {id(f) for f in findings if preferences.protect(f, pcm)},
                               None, legacy, step="recording_speech", default=None)
            if guarded is None:
                guarded = set(map(id, findings))
        tails = [f for f in findings if f["kind"] == "unsupported_tail" and id(f) not in guarded]
        # With a main grid the words are judged one by one below, each against
        # a second decoding of its own; the single window is for a missing grid.
        extra = [] if independent else optional(lambda: local_tail_check(payload["segments"], tails, independent,
                         pcm, context, legacy, cancel, preferences=preferences, protected=protected, conflicts=conflicts),
                         None, legacy, step="tail_check", default=[])
        if preferences and not preferences.plan.valid():
            # The user may have switched off or cleared memory during AED.
            preferences, guarded, tails, extra = None, set(), findings, []
        optional(lambda: correct_tails(payload, tails, independent, conflicts, extra=extra, protected=protected),
                 None, legacy, step="tail_correction", category=CHECK, detail="句尾校验未完成，保留原文。")
        # Without FireRed words the check still runs when a second listener can scout the recording.
        judged = optional(lambda: _final_words(payload, independent, pcm, context, legacy, cancel, sound=sound,
                                               conflicts=conflicts, protected=protected, preferences=preferences),
                          None, legacy, step="tail_evidence", category=CHECK, default=set(),
                          detail="句尾校验未完成，保留原文。") if independent or _second_listener(legacy) else set()
        findings = [f for f in findings if not (f["kind"] == "unsupported_tail" and f["action"] == "review"
                                                and round(f["start"], 2) in judged)]
    elif independent and getattr(context, "recognition_purpose", "final") == "final":
        # Several speakers: only where one person speaks undisturbed (tail_evidence.candidates).
        optional(lambda: _final_words(payload, independent, pcm, context, legacy, cancel, sound=sound, multiple=True,
                                      conflicts=conflicts, protected=protected, preferences=None),
                 None, legacy, step="tail_evidence", category=CHECK, default=set(), detail="句尾校验未完成，保留原文。")
    for row in findings:
        if row["action"] == "remove_verified_tail":
            legacy.add_review_item(row["start"], "句尾已校正",
                f"独立实测字锚与音量均支持前句已经结束，原始末字「{row['suffix']}」保留在识别证据中。",
                row["text"], priority=1, severity="info")
        elif row['kind'] == 'unsupported_tail':
            legacy.add_review_item(row['start'], '句尾待试听',
                f"末字「{row['suffix']}」有主识别时间戳，但音量接近停顿背景，第二路未提供对应字或该处缺少独立证据。"
                f"原文已保留，去尾候选：{row['alternative']}", row['text'], priority=2, severity='warning')
        else:
            if any(x["start"] < row["end"] and x["end"] > row["start"] for x in conflicts):
                row["overlap"] = True
            if not single_lane or row.get("overlap") or id(row) in guarded:
                row['action'] = 'review'
            if not single_lane:
                row["multiple_speakers"] = True
    if single_lane and lyrics and independent:
        # Overlap evidence elsewhere in a long recording is unrelated.
        safe = [x for x in findings if not x.get("overlap") and id(x) not in guarded]
        prior = len(safe)
        optional(lambda: _music_runs(payload.get("segments", ()), safe, pcm), None, legacy,
                 step="background_music_continuity", default=None)
        for f in safe[prior:]:
            if any(x["start"] < f["evidence_end"] and x["end"] > f["start"] for x in conflicts):
                continue
            if preferences and optional(lambda: preferences.protect(f, pcm), None, legacy,
                                        step="recording_run_speech", default=True):
                continue
            findings.append(f)
        from .music_continuity import companions
        verified = [r for r in findings if not r.get("overlap") and id(r) not in guarded]
        additional = optional(lambda:list(companions(payload.get("segments",()),verified,independent,pcm)),
                              None,legacy,step="background_music_anchors",default=[])
        for f in additional:
            if any(x["start"]<f["end"] and x["end"]>f["start"] for x in conflicts):
                continue
            if preferences and optional(lambda: preferences.protect(f,pcm), None,legacy,
                                        step="music_anchor_speech",default=True):
                continue
            findings.append(f)
    grouped = {x["start"] for r in findings for x in r.get("sources", ())}
    for row in findings:
        if (row["kind"] == "background_candidate" and row["action"] == "review"
                and row["start"] not in grouped):
            legacy.add_review_item(row["start"], "疑似背景歌声",
                "有持续音乐特征，也可能是轻声说话。保留原文，请试听。", row["text"], priority=2,
                severity="warning")
    # Propagate only individually supported recovery seams. Keep the final
    # visibility decision separate: the cue can still be edited or merged.
    boundaries = {(row["start"], row["end"], row["text"]) for row in findings
                  if row["action"] == "lyrics_lane" and row["origin"] == "firered_gap"}
    if boundaries:
        for name in ("segments", "references"):
            if name in payload:
                payload[name] = [dict(r, background_music_evidence=True)
                                 if (r["start"], r["end"], r["text"]) in boundaries else r
                                 for r in payload[name]]
    context.speech_coverage['foreground_evidence'] = findings
    legacy.record_run_event('recording_foreground', policy='foreground-v2', findings=findings)
