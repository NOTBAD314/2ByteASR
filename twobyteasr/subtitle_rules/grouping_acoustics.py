"""Map measured observations to Chinese grouping offsets without editing either clock."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from math import isfinite

from .repeated_speech import text_blocks
from .text_similarity import phonetic_text


def _key(char):
    return phonetic_text(char) or char.casefold()


def _mapped_firered(segment, tokens, centers):
    from .segmentation_alignment import boundary_alignment_units
    from .text_rules import content_exact

    text = content_exact(segment.text)
    spoken = boundary_alignment_units(segment.text)
    if not spoken or getattr(segment, "overlapping_speaker_conflict", False):
        return []
    # Use token centres so a word in a neighbouring speaker's turn cannot be
    # borrowed just because its padded tail touches this source segment.
    first = bisect_left(centers, segment.start)
    last = bisect_right(centers, segment.end)
    nearby = tokens[first:last]
    source = [(char, i) for i, row in enumerate(nearby)
              for char, _ in boundary_alignment_units(row["text"])]
    if not source:
        return []
    blocks = [block for block in text_blocks(
        [_key(c) for c, _ in spoken], [_key(c) for c, _ in source],
        [(nearby[i]["start"], nearby[i]["end"]) for _, i in source], segment.start, segment.end) if block.size]
    if (sum(b.size for b in blocks) * 2 < len(spoken)
            or max((b.size for b in blocks), default=0) < min(2, len(spoken))):
        return []
    pairing = {b.a + n: b.b + n for b in blocks for n in range(b.size)}
    # The inverse identifies tokens that span several output characters.
    # Whole tokens can be mapped, but their interior has no measured times.
    used = {}
    for destination, origin in pairing.items():
        used.setdefault(source[origin][1], []).append(destination)
    origin_counts = {}
    for _, token_index in source:
        origin_counts[token_index] = origin_counts.get(token_index, 0) + 1
    result = []
    i = 0
    while i < len(spoken):
        start = spoken[i-1][1] if i else 0
        j = i + 1
        while j < len(spoken) and spoken[j-1][1] == spoken[j][1]:
            j += 1
        origins = [pairing.get(x) for x in range(i, j)]
        if origins[0] is None:
            i = j
            continue
        token_index = source[origins[0]][1]
        j = max(j, max(used[token_index]) + 1)
        origins = [pairing.get(x) for x in range(i, j)]
        if (None in origins or origins != list(range(origins[0], origins[0] + len(origins)))
                or (j < len(spoken) and spoken[j-1][1] == spoken[j][1])):
            i = j
            continue
        token_ids = sorted({source[x][1] for x in origins})
        if any(len(used[k]) != origin_counts[k] or min(used[k]) < i or max(used[k]) >= j
               for k in token_ids):
            i = j
            continue
        end = spoken[j-1][1]
        original = "".join(nearby[k]["text"] for k in token_ids)
        words = [nearby[k] for k in token_ids]
        result.append(dict(start=start, end=end, text=text[start:end],
            start_ms=round(words[0]["start"] * 1000), end_ms=round(words[-1]["end"] * 1000),
            basis="firered_ctc_measured" if original == text[start:end] else "firered_source_span",
            source_text=original, source_windows=sorted({w.get("source_window_id", 0) or 0 for w in words}),
            first_token=first+token_ids[0], last_token=first+token_ids[-1]))
        if words[-1].get("end_basis") == "acoustic_refinement":
            result[-1]["end_basis"] = words[-1]["end_basis"]
        i = j
    return result


def _measured_source_words(segment):
    from ..recognition.word_ownership import inferred_edge
    from .text_rules import content_exact

    timing = segment.caption_arbitration.get("word_timing", {})
    basis = timing.get("basis")
    words = timing.get("measured_words") or ()
    provider_words = segment.caption_arbitration.get("provider_source", {}).get("valid_word_times")
    if provider_words and not (basis == "aligner_words" and words):
        edit = segment.caption_arbitration.get("recording_edit") or {}
        if edit.get("words"):
            gone = {w.get("start") for w in edit["words"]}
            provider_words = [w for w in provider_words if w.get("start") not in gone]
        elif edit.get("kind") == "remove_verified_tail" and provider_words[-1].get("start") == edit.get("start"):
            provider_words = provider_words[:-1]
        child = segment.caption_arbitration.get("grouping_request_source")
        if child:
            provider_words = [w for w in provider_words if segment.start-.001 <= w["start"] < w["end"] <= segment.end+.001]
        basis = "provider_words"
        words = [dict(text=w.get("text", ""), start_ms=w["start"] * 1000, end_ms=w["end"] * 1000)
                 for w in provider_words if isinstance(w.get("start"), (int, float))
                 and isinstance(w.get("end"), (int, float)) and content_exact(w.get("text", ""))]
    if basis not in {"aligner_words", "provider_words"}:
        return []
    text = content_exact(segment.text)
    if "".join(content_exact(w.get("text", "")) for w in words) != text:
        return []
    result = []
    pos = 0
    for word in words:
        spoken = content_exact(word.get("text", ""))
        start, end = word.get("start_ms"), word.get("end_ms")
        if (not spoken or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                or not isfinite(start + end) or end <= start
                or (result and result[-1]["end_ms"] > start + .001)):
            return []
        if not inferred_edge(word, "start") and not inferred_edge(word, "end"):
            result.append(dict(start=pos, end=pos+len(spoken), text=spoken,
                               start_ms=start, end_ms=end, basis=basis))
            if word.get("end_basis") == "acoustic_refinement":
                result[-1]["end_basis"] = word["end_basis"]
        pos += len(spoken)
    return result


def _vad_evidence(regions, start, end):
    hits = [row for row in regions if row["end"] > start and row["start"] < end]
    coverage, score, scored, cursor = 0., 0., 0., start
    for row in hits:
        left, right = max(cursor, row["start"]), min(end, row["end"])
        length = max(0., right-left)
        coverage += length
        cursor = max(cursor, right)
        if row.get("confidence_basis") == "mean_vad_model_probability":
            score += length * row["confidence"]
            scored += length
    result = dict(vad_silence=round(1.-coverage/(end-start), 2))
    if scored:
        result["vad_voiced_mean"] = round(score/scored, 2)
    return result


def grouping_acoustic_evidence(segments, firered_tokens=(), speech_regions=()):
    """Return matched source word spans and eligible adjacent-word observations."""
    from .text_rules import content_exact

    # Validate the observed CTC origin. Legacy flat tokens can still inform
    # older rules but cannot be relabelled as measured when that receipt is absent.
    tokens = sorted((t for t in firered_tokens if t.get("timing_basis") == "firered_ctc_measured"
                     and isfinite(t["start"]+t["end"])
                     and round(t["end"]*1000) > round(t["start"]*1000)),
                    key=lambda t: (t["start"]+t["end"])/2)
    centers = [(t["start"]+t["end"])/2 for t in tokens]
    regions = sorted((r for r in speech_regions if r.get("detector") == "firered_vad"),
                     key=lambda r: r["start"])
    if segments:
        lower, upper = min(s.start for s in segments), max(s.end for s in segments)
        regions = [r for r in regions if r["end"] > lower and r["start"] < upper]
    sources, edges = [], {}
    whole_text = "".join(content_exact(s.text) for s in segments)
    offset = 0
    previous = None
    for segment in segments:
        text = content_exact(segment.text)
        words = _measured_source_words(segment) or _mapped_firered(segment, tokens, centers)
        sources.append((segment, words))
        for word in words:
            start, end = offset+word["start"], offset+word["end"]
            if previous is not None and previous[0] == start:
                _, left, left_segment = previous
                gap = word["start_ms"]-left["end_ms"]
                same_speaker = left_segment.speaker == segment.speaker
                consecutive_ctc = ("last_token" not in left or "first_token" not in word
                                   or word["first_token"] == left["last_token"]+1)
                if gap >= 100 and consecutive_ctc and (same_speaker or left_segment is not segment):
                    a, b = left["end_ms"], word["start_ms"]
                    left_ms = a-left["start_ms"]
                    speaking_ms = left_ms+word["end_ms"]-b
                    edges[start] = dict(offset=start, left_end_ms=a, right_start_ms=b, gap_ms=gap,
                        before=whole_text[max(0,start-6):start], after=whole_text[start:start+6],
                        adjacent_chars_per_second=round(1000*(len(left["text"])+len(word["text"]))/speaking_ms, 1),
                        left_token_ms=left_ms, basis=[left.get("end_basis", left["basis"]),word["basis"]],
                        speaker_change=not same_speaker,
                        speaker_conflict=bool(getattr(left_segment, "overlapping_speaker_conflict", False)
                                              or getattr(segment, "overlapping_speaker_conflict", False)))
                    if regions:
                        edges[start].update(_vad_evidence(regions, a/1000, b/1000))
            previous = (end, word, segment)
        offset += len(text)
    return sources, edges


def cue_acoustic_word_spans(text, start, end, words_by_offset):
    """Project measured whole-token observations to the cue's raw text offsets."""
    from .text_rules import content_exact
    if not words_by_offset:
        return []
    chars = [i for i, char in enumerate(text) if content_exact(char)]
    if len(chars) != end-start:
        return []
    spans = []
    for offset in range(start, end):
        if offset not in words_by_offset:
            continue
        stop, word = words_by_offset[offset]
        if stop > end:
            continue
        lo, hi = chars[offset-start], chars[stop-start-1]+1
        if content_exact(text[lo:hi]) != word["text"]:
            continue
        spans.append(dict(text=text[lo:hi], char_start=lo, char_end=hi,
            start_ms=word["start_ms"], end_ms=word["end_ms"],
            start_basis=word["basis"], end_basis=word.get("end_basis", word["basis"]), granularity="word"))
    return spans
