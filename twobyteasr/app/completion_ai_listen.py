"""Hear many short stretches of a film again in one go (兔白处理, no Qt).

2026-12-24 (user: 「交给兔白」 could fix almost nothing). Each stretch used to be a
recognition of its own: the model was loaded for every one of them, a stretch
where it heard nothing counted as an error (most local models answer silence
with 「no text」 or leave the row out), and neighbouring stretches came back as one
row that fitted none of them. Here the stretches go onto one sound file, far
enough apart to stay separate, and every answer returns to its own stretch.
"""
from __future__ import annotations

import os
import tempfile
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RATE = 16000
LOCAL_SPACING = 26.0     # local recognizers read stretches that start within 25 s together
CLOUD_GAP = 1.5          # a cloud model is billed for the silence between them
LOCAL_BATCH, CLOUD_SECONDS = 40, 240.0
SILENT_PEAK = 100        # of 32768 (-50 dB): recognizers make words up for a stretch without sound


def _batches(spans, cloud):
    batch, seconds = [], 0.0
    for span in spans:
        length = (span[2] - span[1]) / 1000
        if batch and (len(batch) >= LOCAL_BATCH if not cloud else seconds + length > CLOUD_SECONDS):
            yield batch
            batch, seconds = [], 0.0
        batch.append(span)
        seconds += length + CLOUD_GAP
    if batch:
        yield batch


def _frames(path):
    with wave.open(str(path), 'rb') as sound:
        if (sound.getframerate(), sound.getnchannels(), sound.getsampwidth()) != (RATE, 1, 2):
            raise ValueError('取出的音频格式不对')
        return sound.readframes(sound.getnframes())


def _peak(sound):
    samples = array('h', sound)
    return max(max(samples), -min(samples)) if samples else 0


def _pieces(batch, cut, folder, check):
    """The sound of every stretch, or the reason it could not be taken."""
    def one(item):
        index, (_key, start, end) = item
        path = Path(folder) / f'{index}.wav'
        try:
            check()
            cut(start, end, path)
            return _frames(path)
        finally:
            try:
                path.unlink()
            except OSError:
                pass
    with ThreadPoolExecutor(max_workers=4) as pool:
        waiting = [pool.submit(one, item) for item in enumerate(batch)]
        results = []
        for future in waiting:
            try:
                results.append(future.result())
            except (OSError, ValueError, RuntimeError, EOFError, wave.Error) as exc:
                results.append(exc)
    return results


def _tape(pieces, cloud, path):
    """One sound file of all pieces; where each of them lies on it."""
    regions, at = [], 0
    with wave.open(str(path), 'wb') as tape:
        tape.setparams((1, 2, RATE, 0, 'NONE', ''))
        for sound in pieces:
            samples = len(sound) // 2
            regions.append(dict(start=at / RATE, end=(at + samples) / RATE))
            gap = round(CLOUD_GAP * RATE) if cloud else max(RATE, round(LOCAL_SPACING * RATE) - samples)
            tape.writeframes(sound + bytes(2 * gap))
            at += samples + gap
    return regions


def _answers(regions, rows):
    """The text of each region: '' was heard as silence, None got no usable answer."""
    texts = [[] for _ in regions]
    if not rows or any(not isinstance(row, dict) for row in rows):
        return [None] * len(regions)
    timed = all('start' in row and 'end' in row for row in rows)
    if not timed and len(rows) != len(regions):
        return [None] * len(regions)
    lost = set()
    for order, row in enumerate(rows):
        index = order
        if timed:
            shared = [min(float(row['end']), region['end']) - max(float(row['start']), region['start'])
                      for region in regions]
            index = max(range(len(regions)), key=shared.__getitem__)
            if shared[index] <= 0:
                continue
            touched = [at for at, seconds in enumerate(shared) if seconds > .3]
            if len(touched) > 1:                # one answer for several stretches belongs to none of them
                lost.update(touched)
                continue
        if row.get('cloud_gap') or not isinstance(row.get('text'), str):
            lost.add(index)
        else:
            texts[index].append(row['text'].strip())
    return [None if index in lost else _in_a_row(parts) for index, parts in enumerate(texts)]


def _in_a_row(parts):
    """The pieces of one stretch as one line, with a space where the script writes one."""
    line = ''
    for part in filter(None, parts):
        near = line[-1:] + part[:1]
        line += (' ' if len(near) == 2 and not any('\u2e80' <= c < '\uac00' or '\uff00' <= c < '\uffa0' for c in near)
                 else '') + part
    return line


def listen(spans, *, cut, transcribe, backend, folder, check=lambda: None, progress=None):
    """({key: text or None}, {key: why not}) for ``spans`` of (key, start_ms, end_ms).

    '' means the model listened and heard no words. ``cut(start_ms, end_ms, path)``
    writes 16 kHz mono sound; ``transcribe(path, regions, backend)`` is the
    recognizer; what it raises is passed on."""
    from ..recognition.asr import NoRecognizedTextError
    cloud = backend == 'api'
    texts, failed, done = {}, {}, 0
    for batch in _batches(list(spans), cloud):
        check()
        with tempfile.TemporaryDirectory(prefix='repair-', dir=folder) as work:
            sounds = _pieces(batch, cut, work, check)
            texts.update((span[0], '') for span, sound in zip(batch, sounds)
                         if isinstance(sound, bytes) and _peak(sound) < SILENT_PEAK)
            ready = [(span, sound) for span, sound in zip(batch, sounds) if isinstance(sound, bytes) and span[0] not in texts]
            failed.update((span[0], str(sound)) for span, sound in zip(batch, sounds) if not isinstance(sound, bytes))
            if ready:
                path = os.path.join(work, 'tape.wav')
                regions = _tape([sound for _span, sound in ready], cloud, path)
                check()
                try:
                    answers = _answers(regions, transcribe(path, regions, backend))
                except NoRecognizedTextError:
                    answers = [''] * len(regions)
                texts.update((span[0], answer) for (span, _sound), answer in zip(ready, answers))
        done += len(batch)
        if progress is not None:
            progress(done)
    return texts, failed
