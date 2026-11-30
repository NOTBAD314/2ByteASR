"""Exact copies of a primary transcript row within one media time domain."""
from collections import defaultdict


def _field(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def _evidence(row):
    metadata = _field(row, "caption_arbitration", {}) or {}
    mapping = _field(row, "source_mapping", {}) or {}
    audio = tuple(mapping.get(key) or _field(row, key) for key in ("audio_asset_id", "audio_stream_id"))
    original_speaker = _field(row, "speaker_reassigned_from") or _field(row, "speaker_rescued_from")
    words = _field(row, "words", ()) or ()
    basis = (metadata.get("word_timing") or {}).get("basis")
    if isinstance(row, dict) or basis in {"provider_words", "aligner_words"}:
        measured = tuple((_field(word, "start"), _field(word, "end"), _field(word, "text")) for word in words)
    else:
        measured = ()
    return (*audio, original_speaker, measured)


def remove_exact_source_copies(rows, *, record, stage):
    """Keep stable IDs and only collapse identical rows with compatible evidence."""
    seen = defaultdict(list)
    kept, removed = [], []
    for row in rows:
        text = _field(row, "text", "")
        start, end = _field(row, "start"), _field(row, "end")
        if not text.strip() or start is None or end is None or end <= start:
            kept.append(row)
            continue
        key = (_field(row, "speaker") or "S00", start, end, text,
               _field(row, "primary_source") or _field(row, "source"))
        evidence = _evidence(row)
        for other, earlier in seen[key]:
            # When only one copy has measured provenance, keep both until a
            # caller can adjudicate the timing evidence.
            if evidence == earlier:
                if len(removed) < 32:
                    removed.append(dict(kept_id=_field(other, "segment_id", _field(other, "id")),
                                        removed_id=_field(row, "segment_id", _field(row, "id")),
                                        speaker=key[0], start=start, end=end))
                break
        else:
            seen[key].append((row, evidence))
            kept.append(row)
    if len(kept) != len(rows):
        record("recognition_exact_source_copies_removed", stage=stage, count=len(rows) - len(kept),
               basis="same_media_speaker_text_range_and_compatible_evidence", examples=removed)
        return kept
    return rows
