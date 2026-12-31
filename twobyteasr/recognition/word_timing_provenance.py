"""Distinguish measured token clocks from legacy and suspicious timings."""

import re
from collections.abc import Mapping
from typing import NamedTuple

from .word_ownership import inferred_edge


class WordClock(NamedTuple):
    start: str
    end: str


WEBSITE_ONSET = "website_onset"
WEBSITE_END = "website_end"
MODEL_TIME = "asr_model"
ALIGNED_TIME = "forced_alignment"
ACOUSTIC_TIME = "acoustic_refinement"
ESTIMATED_TIME = "estimated"
UNVERIFIED_TIME = "unverified"
MANUAL_TIME = "manual_locked"


_NUMERIC_TOKEN = re.compile(r"(?:[0-9０-９零〇一二两兩三四五六七八九十百千万萬亿億][.,，．点點]?)+")


def suspicious_numeric_word(text, start, end):
    return end - start > 3.0 and bool(_NUMERIC_TOKEN.fullmatch(str(text).strip()))


def estimated_word_timing(row):
    arbitration = row.get('caption_arbitration') or {}
    if (arbitration.get('word_timing') or {}).get('basis') in {'uniform_display_estimate', 'unavailable'}:
        return True
    if (arbitration.get('timing_degradation') or {}).get('display_estimates'):
        return True
    # Legacy MOSS builds distributed every character over the sentence before
    # assigning FireRed's *sentence* endpoints as final_timing_owner. Confirm
    # the producer and exact distribution, not merely an equal pair of words.
    words = row.get('words') or []
    if not str(row.get('primary_source', '')).startswith('moss') or len(words) < 4:
        return False
    if (arbitration.get('timing_evidence') or {}).get('independent_acoustic') is not False:
        return False
    def ms(word, key):
        return float(word[key+'_ms']) if key+'_ms' in word else float(word[key])*1000
    try:
        a, b = ms(words[0], 'start'), ms(words[-1], 'end')
        step = (b-a)/len(words)
        return all(abs(ms(w,'start')-(a+i*step)) <= 2 and abs(ms(w,'end')-(a+(i+1)*step)) <= 2
                   for i,w in enumerate(words))
    except (KeyError, TypeError, ValueError):
        return False


def with_alignment_edges(row, words):
    """Attach saved edge provenance to matching units, never mutate project data."""
    arb = row.get("caption_arbitration") or {}
    edges = (arb.get("word_timing") or {}).get("aligned_edges") or ()
    if isinstance(edges, (tuple, list)) and edges and len(edges) == len(words):
        if all(isinstance(pair, (list, tuple)) and len(pair) == 2 for pair in edges):
            return [dict(w, start_basis=p[0], end_basis=p[1]) if isinstance(w, Mapping) else w
                    for w, p in zip(words, edges)]
    # Older forced-alignment receipts kept endpoint grades only in acoustic_words.
    acoustic = arb.get("acoustic_words")
    if (isinstance(acoustic, (tuple, list)) and acoustic and len(acoustic) == len(words)
            and all(isinstance(w, Mapping) and isinstance(a, Mapping)
                    and all(w.get(k) == a.get(k) for k in ("text", "start_ms", "end_ms"))
                    for w, a in zip(words, acoustic))):
        return acoustic
    return words


def observation_words(row):
    """Use the measured units chosen at delivery before an alternative transcript."""
    arb = row.get("caption_arbitration") or {}
    timing = arb.get("word_timing") or {}
    if timing.get("basis") in {"provider_words", "aligner_words"} and not estimated_word_timing(row):
        own = timing.get("measured_words") or row.get("words")
        if own:
            if timing["basis"] == "aligner_words" or timing.get("aligned_edges"):
                return with_alignment_edges(row, own)
            return own
    return arb.get("acoustic_words") or row.get("words") or ()


def estimate_without_acoustic_words(row):
    """Whether the saved word timestamps were only estimated for display."""
    return estimated_word_timing(row) and not (row.get("caption_arbitration") or {}).get("acoustic_words")


def word_clock(row, *, site_start=False, site_end=False, forced=False, manual=False, word=None):
    """Classify the source of both edges independently of a usable cue boundary."""
    if manual:
        return WordClock(MANUAL_TIME, MANUAL_TIME)
    if site_start or row.get("link_source"):
        return WordClock(WEBSITE_ONSET, WEBSITE_END if site_end else ESTIMATED_TIME)
    arbitration = row.get("caption_arbitration") or {}
    if row.get("acoustic_word_observation") or arbitration.get("acoustic_boundary_refinement"):
        return WordClock(ACOUSTIC_TIME, ACOUSTIC_TIME)
    timing = arbitration.get("word_timing") or {}
    if forced or row.get("cue_alignment") or timing.get("basis") == "aligner_words":
        units = [word] if word is not None else with_alignment_edges(row, timing.get("measured_words") or row.get("words") or ())
        first, last = (units[0], units[-1]) if units else ({}, {})
        return WordClock(ESTIMATED_TIME if inferred_edge(first, "start") else ALIGNED_TIME,
                         ESTIMATED_TIME if inferred_edge(last, "end") else ALIGNED_TIME)
    if timing.get("basis") == "unavailable":
        return WordClock(UNVERIFIED_TIME, UNVERIFIED_TIME)
    if estimated_word_timing(row):
        return WordClock(ESTIMATED_TIME, ESTIMATED_TIME)
    if row.get("primary_source") and (row.get("words") or arbitration.get("acoustic_words")):
        if (arbitration.get("firered_pause") or {}).get("original_ctc"):
            units = observation_words(row) if word is None else [word]
            last = units[-1] if units else {}
            if last.get("end_basis") == ACOUSTIC_TIME:
                return WordClock(MODEL_TIME, ACOUSTIC_TIME)
        return WordClock(MODEL_TIME, MODEL_TIME)
    return WordClock(UNVERIFIED_TIME, UNVERIFIED_TIME)


def caption_word_clocks(project, cue):
    from .cue_word_alignment import DOWNLOADED_WORD_ONSETS, cue_words
    from ..timeline.studio_caption_timeline import KEY
    words, reason = cue_words(project, cue, allow_realign=False)
    from ..projects.document_read import read_fields
    receipt = ((read_fields(project, 'studio_state').get(KEY) or {}).get("instances") or {}).get(cue.id) or {}
    explicit_ends = {(anchor["start_ms"], anchor.get("end_ms"))
                     for anchor in receipt.get("segment_anchors", ())
                     if anchor.get("precision") == "segment_interval"}
    # A cue can have multiple words and only one repaired edge. Match each
    # saved pair against the source clock, once per reference, not per paint.
    from .timing_review import interval_ms
    offsets = [receipt.get('evidence_clock_offset_ms'), receipt.get('word_clock_offset_ms'), 0]
    indexes = {}
    result = []
    for word in words:
        ref = word.evidence_ref
        row = project.asr_evidence.get(ref, {})
        if ref not in indexes:
            arb = row.get("caption_arbitration") or {}
            timing = arb.get("word_timing") or {}
            table = {}
            aligned = row.get("cue_alignment") or timing.get("basis") == "aligner_words"
            if aligned or (arb.get("firered_pause") or {}).get("original_ctc"):
                pieces = with_alignment_edges(row, timing.get("measured_words") or row.get("words") or ())
                for piece in pieces:
                    bounds = interval_ms(piece)
                    if bounds:
                        table[bounds] = piece if bounds not in table else None
            indexes[ref] = table
        table = indexes[ref]
        matching = next((table[(word.start_ms-d, word.end_ms-d)] for d in offsets
                         if type(d) is int and (word.start_ms-d, word.end_ms-d) in table), None)
        clock = (WordClock(UNVERIFIED_TIME, UNVERIFIED_TIME) if table and matching is None else
                 word_clock(row, site_start=reason == DOWNLOADED_WORD_ONSETS,
                            site_end=(word.start_ms, word.end_ms) in explicit_ends,
                            forced=ref.startswith("realign:"), word=matching))
        result.append((word, clock))
    return result
