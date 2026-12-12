"""Listen again, in short pieces, to windows FireRed answered with ``<sil>`` only.

2026-12-11 (user report, 15-minute game recording): FireRedASR2-AED decoded all
26 windows of 38 s without one word (the three the report still shows are a lone
``<sil>``), and the task ended as "FireRed worker returned no parsed tokens". One ``<sil>`` for a whole window
is not proof of silence: loud game sound makes the decoder give the window up,
while the same samples cut into pieces of about 10 s give the words back.
Gunfire or music alone stays ``<sil>`` at either length.

Used only where FireRed's text is the answer (main transcript, script match,
one range read again in the Studio), not for the evidence pass beside another
recognizer. Runs inside the isolated worker: numpy only, no GUI imports.
"""
from __future__ import annotations

from .asr_schema import firered_text

VERSION = 'firered-silence-recheck-v1'
PIECE_SECONDS = 10.
# A cut moves to the quietest spot this close to the even split, so a word is
# not cut in two.
SLACK_SECONDS = 1.5
# Pieces the model itself is unsure of are noise more often than words.
MIN_CONFIDENCE = .6


def silence_only(row):
    """The decoder finished normally and wrote nothing but silence marks."""
    return (row.get('decode_stop') not in {'degenerate', 'length_limit'}
            and row.get('transcription_status') == 'success'
            and not firered_text(row.get('text')))


def piece_bounds(pcm, rate):
    """Sample ranges covering ``pcm`` once, cut at quiet spots ([] = too short to split)."""
    import numpy as np
    total = len(pcm)
    count = round(total / (PIECE_SECONDS * rate))
    if count < 2:
        return []
    hop = max(1, rate // 50)
    frames = np.asarray(pcm[:total // hop * hop], dtype=np.float32).reshape(-1, hop)
    energy = np.convolve(np.mean(frames * frames, axis=1), np.ones(5) / 5, 'same')
    cuts = [0]
    for index in range(1, count):
        middle = index * total / count
        low = max(0, round((middle - SLACK_SECONDS * rate) / hop))
        high = min(len(energy), round((middle + SLACK_SECONDS * rate) / hop))
        cuts.append((low + int(np.argmin(energy[low:high]))) * hop + hop // 2)
    cuts.append(total)
    return list(zip(cuts, cuts[1:]))


def _join(texts):
    joined = ''
    for text in texts:
        latin = joined[-1:].isascii() and joined[-1:].isalnum() and text[0].isascii() and text[0].isalnum()
        joined += (' ' if latin else '') + text
    return joined


def merge(row, bounds, decoded, rate):
    """``row`` with the words of its pieces on the window clock.

    ``decoded``: one worker row per piece, or None where decoding failed. Only
    measured word times are used: the main transcript is built from them.
    """
    pieces, words, spoken = [], [], []
    for (first, last), value in zip(bounds, decoded):
        start, end = first / rate, last / rate
        text = firered_text((value or {}).get('text'))
        confidence = float((value or {}).get('confidence') or 0.)
        reason = ('decode_failed' if value is None else
                  'decoder_stopped' if value.get('decode_stop') in {'degenerate', 'length_limit'} else
                  'silence' if not text else
                  'low_confidence' if confidence < MIN_CONFIDENCE else
                  'untrusted_timing' if value.get('timestamp_reliability') != 'measured' else '')
        pieces.append(dict(start=round(start, 3), end=round(end, 3), text=text, confidence=confidence,
                           accepted=not reason, **({'reason': reason} if reason else {})))
        if reason:
            continue
        spoken.append((text, confidence, value))
        words.extend(dict(item, start=round(item['start'] + start, 3), end=round(item['end'] + start, 3))
                     for item in value.get('timestamp') or () if firered_text(item.get('text')))
    result = dict(row, silence_recheck=dict(version=VERSION, recovered=bool(spoken), pieces=pieces))
    if spoken:
        characters = sum(len(text) for text, _, _ in spoken)
        result.update(
            text=_join([text for text, _, _ in spoken]),
            confidence=round(sum(len(text) * confidence for text, confidence, _ in spoken) / characters, 3),
            timestamp=words, raw_ctc=None,
            **{key: spoken[0][2][key] for key in ('evidence_version', 'alignment_status', 'timestamp_source',
                                                  'timestamp_reliability', 'timestamp_geometry')
               if key in spoken[0][2]})
    return result


def counts(rows):
    """(windows listened to again, windows that gave words) of a worker payload."""
    checked = [row['silence_recheck'] for row in rows if row.get('silence_recheck')]
    return len(checked), sum(bool(item['recovered']) for item in checked)
