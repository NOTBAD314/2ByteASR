"""A puppet that speaks with the subtitles: the keys of its mouth, head and body (no Qt, no engine).

It goes by the words of the subtitles and by how loud the sound is. It is an estimate, not exact lip reading.

Three steps, so that the slow one can be on another thread:

    heard = snapshot(project, clip, speaker)        the project's own thread; quick
    loud = loudness(heard)                          any thread: the waveform cache, else ffmpeg
    keys = speech_keys(heard.words, loud, document, {**settings, 'rate': heard.rate})      any thread, pure
    record = with_speech(record, heard, keys, settings)

``bind`` does all of them in a row, for callers without a window. ``changed`` says whether the subtitles are no longer
the ones the keys were made from, ``without_speech`` takes the keys away again.

Times are ms of the clip's source, like every key. Distances between keys are meant in real time, so they are
stretched by the clip's speed (``rate``, source ms per ms of the timeline).

What moves. A document with the agreed parameters: ``param:mouth_open``, ``param:mouth_form``, ``param:head_y``,
``param:head_tilt``, ``param:body_x``, those of them it has. One without any of them (a single picture): the whole
puppet hops (``root.y``) and swells a little (``root.scale``), and the bend pin or bone the user chose as its head
nods (``<part>.rotation``). Those last three may carry keys of the user's own: a channel that does is left alone.

The record remembers it in ``speech``: ``{'speaker': id or '' for everybody, 'cues': digest of the subtitles,
'settings', 'span': [first, last] source ms, 'channels': [names]}``. The keys themselves are ordinary keys.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import re
import tempfile
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from ..timeline.clip_time_mapper import clip_timing_from, project_to_source

_log = logging.getLogger(__name__)

KEY = 'speech'
EVERYBODY = ''
DEFAULTS = {'strength': .6, 'mouth': True, 'head': True, 'body': True, 'head_part': ''}
MOUTH, HEAD, BODY = ('mouth_open', 'mouth_form'), ('head_y', 'head_tilt'), ('body_x',)
NORMAL = .6                 # the strength at which the numbers below are what they say

# Real ms.
APART = 84                  # between two keys of the mouth that differ: at most 12 changes a second
PAUSE = 120                 # a longer one closes the mouth
LEAD = 40                   # the mouth opens this much before the sound and closes this much after it
NODS_APART = 620
HOPS_APART = 330
LONG_PAUSE = 900            # the head and the body come back to rest
STEP = 16                   # of the loudness
SLOW = 260                  # the longest a syllable is made where nothing says how long it was
QUIET = .06                 # of the loud places: no voice
PIECE = 64

WHY = {                     # SpeechError's codes as a person reads them (Chinese, to be given to ``tr``)
    'no_words': '这段时间里没有字幕。先识别语音或写好字幕，再回来生成。',
    'nothing': '嘴、头、身体都关着，至少打开一个',
    'occupied': '整体移动已经有你自己打的关键帧，没有去动它们'}


class SpeechError(ValueError):
    """``code``: a key of ``WHY``."""

    def __init__(self, code: str):
        super().__init__(WHY[code])
        self.code = code


@dataclass(frozen=True)
class Word:
    text: str
    start_ms: float
    end_ms: float
    timed: bool = True          # False: a whole subtitle whose words have no times


@dataclass(frozen=True)
class Sound:
    """A piece of a media file that is heard under the clip."""
    path: str
    stream: int
    start_ms: float             # in the file
    end_ms: float
    at_ms: float                # where its start is in the clip's source
    per_ms: float               # source ms of the clip per ms of the file


@dataclass(frozen=True)
class Heard:
    speaker: str
    words: tuple[Word, ...]
    cues: str
    span: tuple[int, int]
    rate: float
    sounds: tuple[Sound, ...]


# ---------------------------------------------------------------- what is said under the clip

def _cues(project, speaker, start, end) -> list:
    """The subtitles of one speaker, or of everybody, that overlap this piece of the timeline; no translation lines."""
    from ..timeline.studio_edit_sequence import projected_cues

    def spoken(cue):
        look = getattr(cue, 'appearance_override', None)
        return (cue.end_ms > start and cue.start_ms < end and (not speaker or cue.speaker_id == speaker)
                and not (isinstance(look, Mapping) and look.get('_translation_display')) and str(cue.text).strip())
    return sorted(filter(spoken, projected_cues(project)), key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))


def _widened(timing, first, last):
    """The clip as if it showed source ``first``..``last``, every moment where it was."""
    return clip_timing_from(
        timing, source_in_ms=int(first), source_out_ms=int(last),
        timeline_in_ms=timing.timeline_in_ms + round((first - timing.source_in_ms) / timing.rate),
        timeline_out_ms=timing.timeline_out_ms + round((last - timing.source_out_ms) / timing.rate))


def _source(timing, ms) -> int:
    return project_to_source(timing, min(max(round(ms), timing.timeline_in_ms), timing.timeline_out_ms - 1))


def _digest(cues, timing) -> str:
    rows = [[cue.speaker_id, cue.text, _source(timing, cue.start_ms), _source(timing, cue.end_ms)] for cue in cues]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode('utf-8', 'replace')).hexdigest()[:16]


def speakers(project, clip) -> list[tuple[str, str, int]]:
    """(id, name, how many subtitles under the clip) of the project's speakers, in their order; then those only the
    subtitles name (written by hand, the project has no list of speakers)."""
    counts = {}
    for cue in _cues(project, EVERYBODY, clip.timeline_in_ms, clip.timeline_out_ms):
        counts[cue.speaker_id] = counts.get(cue.speaker_id, 0) + 1
    listed = [(speaker.id, speaker.name or speaker.id, counts.pop(speaker.id, 0)) for speaker in project.speakers]
    return listed + [(speaker, speaker, count) for speaker, count in sorted(counts.items()) if speaker]


def snapshot(project, clip, speaker: str = EVERYBODY) -> Heard:
    """What is said and heard under the clip, in its source time; holds nothing of the project. Call it where the
    project may be read (the GUI thread). ``SpeechError('no_words')`` when there are no subtitles."""
    from ..recognition.cue_word_alignment import cue_words
    timing = clip_timing_from(clip)
    cues = _cues(project, speaker, timing.timeline_in_ms, timing.timeline_out_ms)
    if not cues:
        raise SpeechError('no_words')
    words = []
    for cue in cues:
        measured, _reason = cue_words(project, cue)
        rows = [(word.text, word.start_ms, word.end_ms, True) for word in measured]
        for text, start, end, timed in rows or [(str(cue.text), cue.start_ms, cue.end_ms, False)]:
            if end > timing.timeline_in_ms and start < timing.timeline_out_ms and end > start:
                words.append(Word(text, _source(timing, start), _source(timing, end), timed))
    span = timing.source_in_ms, timing.source_out_ms
    return Heard(speaker, tuple(words), _digest(cues, timing), span, timing.rate, _sounds(project, timing))


def _sounds(project, timing) -> tuple[Sound, ...]:
    """The audible audio under the clip: of the film the subtitles come from if that is heard, else all of it."""
    from ..playback.audio_graph import capture_audio_graph
    try:
        rows = capture_audio_graph(project)['segments']
    except Exception:
        _log.exception('what is heard under a puppet cannot be told')
        return ()
    found = []
    for row in rows:
        start, end = max(row['timeline_in_ms'], timing.timeline_in_ms), min(row['timeline_out_ms'], timing.timeline_out_ms)
        if end - start < 2:
            continue
        rate = float(row.get('playback_rate') or 1.)
        first = row['source_in_ms'] + (start - row['timeline_in_ms']) * rate
        found.append(Sound(str(row['source_path']), int(row.get('stream_index') or 0), first, first + (end - start) * rate,
                           _source(timing, start), timing.rate / rate))
    film = _same(getattr(project.media, 'path', ''))
    return tuple([sound for sound in found if _same(sound.path) == film] or found)


def _same(path) -> str:
    import os
    return os.path.normcase(os.path.abspath(path)) if path else ''


def changed(project, clip, record) -> bool:
    """Whether the subtitles the clip's speech was made from are no longer there as they were. False without speech.
    Cutting the clip or making it shorter is no change; made longer it is one when somebody speaks in the new part."""
    speech = record.get(KEY) if isinstance(record, Mapping) else None
    try:
        first, last = speech['span']
        speaker, made_from, timing = speech['speaker'], speech['cues'], clip_timing_from(clip)
        whole = _widened(timing, first, last)
    except (TypeError, KeyError, ValueError):
        return False
    start, end = whole.timeline_in_ms, whole.timeline_out_ms
    if _digest(_cues(project, speaker, start, end), whole) != made_from:
        return True
    return any(cue.end_ms <= start or cue.start_ms >= end
               for cue in _cues(project, speaker, timing.timeline_in_ms, timing.timeline_out_ms))


# ---------------------------------------------------------------- how loud it is

def loudness(heard: Heard, cancelled=None) -> list[tuple[float, float]]:
    """``[(source ms, peak 0..1), ...]`` every ``STEP`` ms of real time, from the waveform the timeline drew, else
    from the file; empty when there is no sound to go by. May take seconds: not for the GUI thread."""
    import numpy as np
    step = STEP * heard.rate
    first, last = heard.span
    grid = np.full(max(1, math.ceil((last - first) / step)), -1.)
    for sound in heard.sounds:
        if cancelled is not None and cancelled():
            raise InterruptedError
        try:
            times, peaks = _cached(sound) or _decoded(sound)
        except Exception as exc:
            _log.warning('no loudness of %s: %r', Path(sound.path).name, exc)
            continue
        at = np.floor((sound.at_ms + (np.asarray(times) - sound.start_ms) * sound.per_ms - first) / step).astype(int)
        inside = (at >= 0) & (at < len(grid))
        np.maximum.at(grid, at[inside], np.asarray(peaks, float)[inside])
    return [(first + (index + .5) * step, float(grid[index])) for index in np.flatnonzero(grid >= 0)]


def _cached(sound):
    """(times, peaks) from the waveform cache, or None when the file has no finished one."""
    import numpy as np
    from ..playback.waveform_cache import WaveformCache, media_cache_key, stream_suffix
    from ..projects.studio_project import waveform_cache_root
    folder = waveform_cache_root() / (media_cache_key(sound.path) + stream_suffix(sound.stream))
    if not (folder / 'metadata.json').is_file():
        return None
    try:
        cache = WaveformCache(folder)
        if cache.metadata.incomplete:
            return None
        level, pairs = cache.read_window(math.floor(sound.start_ms), math.ceil(sound.end_ms),
                                         max(1, round((sound.end_ms - sound.start_ms) / STEP)))
    except Exception as exc:            # damaged: the file itself is read
        _log.info('a waveform cache cannot be read: %r', exc)
        return None
    wide, origin = level.milliseconds_per_frame, float(cache.metadata.sample_timeline_origin_ms or 0.)
    start = max(0, int((math.floor(sound.start_ms) - origin) / wide))
    return origin + (start + .5 + np.arange(len(pairs))) * wide, np.abs(pairs).max(axis=1, initial=0.)


def _decoded(sound):
    """(times, peaks) from the media file. Four kHz are enough for how loud a voice is, and keep an hour small."""
    import numpy as np
    from ..media.vocal_enhancement import waveform_peaks
    from ..system.platform_media import ffmpeg_tool
    from ..system.processes import run_hidden_subprocess
    long = sound.end_ms - sound.start_ms
    with tempfile.TemporaryDirectory(prefix='2byteasr-speech-') as folder:
        wav = Path(folder) / 'voice.wav'
        done = run_hidden_subprocess(
            [str(ffmpeg_tool()), '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', '-ss', f'{sound.start_ms / 1000:.3f}',
             '-t', f'{long / 1000:.3f}', '-i', sound.path, '-map', f'0:a:{sound.stream}', '-vn', '-ac', '1', '-ar', '4000',
             '-c:a', 'pcm_s16le', str(wav)],
            purpose='ffmpeg puppet speech loudness', capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=300)
        if done.returncode or not wav.is_file() or wav.stat().st_size <= 44:
            raise RuntimeError(done.stderr[-300:] or 'no audio')
        lasts = (wav.stat().st_size - 44) / 8           # ms
        peaks = waveform_peaks(wav, max(1, round(lasts / STEP)))
    return sound.start_ms + (np.arange(len(peaks)) + .5) * lasts / len(peaks), peaks


class _Level:
    """How loud it is against the loud places of the speech itself: 0..1."""

    def __init__(self, rows, words):
        self.times = [float(ms) for ms, _peak in rows]
        peaks = [max(0., float(peak)) for _ms, peak in rows]
        said = sorted(peak for word in words
                      for peak in peaks[bisect_left(self.times, word.start_ms):bisect_right(self.times, word.end_ms)])
        self.loud = said[min(len(said) - 1, int(len(said) * .95))] if said else 0.
        self.known = self.loud > .004           # else it is silent under the words: they were heard elsewhere
        self.levels = [min(1., peak / self.loud) for peak in peaks] if self.known else []

    def between(self, start, end) -> list[float]:
        return self.levels[bisect_left(self.times, start):bisect_right(self.times, end)] if self.known else []

    def over(self, start, end) -> float:
        """The loudest of the piece, as a voice feels: half the peak is far more than half as loud."""
        found = self.between(start, end)
        return max(found) ** .6 if found else .7

    def voiced(self, start, end, pause) -> tuple[float, float]:
        """The piece without long silence at its ends (a subtitle that stays on, a first word stretched backwards)."""
        low, high = bisect_left(self.times, start), bisect_right(self.times, end)
        heard = [index for index in range(low, high) if self.levels[index] >= QUIET] if self.known else []
        if not heard:
            return start, end
        first, last = self.times[heard[0]], self.times[heard[-1]]
        return first if first - start > pause else start, last if end - last > pause else end


# ---------------------------------------------------------------- the shapes of a mouth

# (how far open, -1 round .. 1 flat), the last match of a Chinese final's vowels first.
_FINALS = (
    (re.compile(r'^(i|yi|in|yin|ing|ying)$'), (.32, 1.)), (re.compile(r'^(v|u|yu|wu|vn|un|yun|wen|ui|wei|iu|you)$'), (.34, -1.)),
    (re.compile(r'(ong|o|uo|ou|wo|weng)$'), (.55, -.8)), (re.compile(r'ao$'), (.85, -.3)), (re.compile(r'(ai|an)$'), (.85, .35)),
    (re.compile(r'(ia|iang|ya|yang)$'), (.95, .3)), (re.compile(r'a(ng)?$'), (1., .1)),
    (re.compile(r'(ei|ie|ye|ve|yue)$'), (.48, .6)), (re.compile(r'(e|en|eng|er|r)$'), (.5, .25)))
_INITIAL = re.compile(r'^(zh|ch|sh|[bpmfdtnlgkhjqxrzcs])')
_VOWELS = {'a': (1., .1), 'i': (.32, 1.), 'u': (.32, -.9), 'e': (.5, .5), 'o': (.58, -.8)}
_LATIN = re.compile(r'[aeiouy]+')
_UNKNOWN = (.6, 0., False)
_KANA = {vowel: '' for vowel in 'aiueo'}
for _rows in ('あいうえお', 'かきくけこ', 'がぎぐげご', 'さしすせそ', 'ざじずぜぞ', 'たちつてと', 'だぢづでど', 'なにぬねの', 'はひふへほ', 'ばびぶべぼ',
              'ぱぴぷぺぽ', 'まみむめも', 'らりるれろ', 'ぁぃぅぇぉ'):
    for _vowel, _kana in zip('aiueo', _rows):
        _KANA[_vowel] += _kana
_KANA['a'] += 'やわゃゎ'
_KANA['u'] += 'ゆゅゔ'
_KANA['o'] += 'よをょ'
_KANA = {kana: vowel for vowel, row in _KANA.items() for kana in row}
_SMALL, _LIPS = 'ぁぃぅぇぉゃゅょゎ', 'ばびぶべぼぱぴぷぺぽまみむめも'


def mouth_shapes(text: str) -> list[tuple[float, float, bool]]:
    """``[(how far open 0..1, -1 round .. 1 flat, starts closed), ...]`` of the syllables of a word: Chinese
    characters by their pinyin (Japanese ones too, which is only near), kana and Latin letters by their vowels.
    What is none of these has none."""
    out, spot = [], 0
    while spot < len(text):
        char = text[spot]
        kana = chr(ord(char) - 0x60) if 'ァ' <= char <= 'ヴ' else char
        if '㐀' <= char <= '鿿' or '\U00020000' <= char <= '\U0003ffff' or char == '〇':
            end = spot + 1
            while end < len(text) and '㐀' <= text[end] <= '鿿':
                end += 1
            out += _han(text[spot:end])
            spot = end
            continue
        if kana in _SMALL and out:                          # きゃ is one: the small one is its vowel
            out[-1] = (*_VOWELS[_KANA[kana]], out[-1][2])
        elif kana in _KANA:
            out.append((*_VOWELS[_KANA[kana]], kana in _LIPS))
        elif char == 'ー' and out:
            out.append((*out[-1][:2], False))
        elif kana in 'んっ':
            out.append((.1, 0., kana == 'っ'))
        elif char.isascii() and char.isalpha():
            end = spot + 1
            while end < len(text) and text[end].isascii() and (text[end].isalpha() or text[end] == "'"):
                end += 1
            out += _latin(text[spot:end].lower())
            spot = end
            continue
        elif char.isdigit():
            out.append(_UNKNOWN)
        spot += 1
    return out


def _han(text) -> list:
    from pypinyin import lazy_pinyin
    out = []
    for syllable in lazy_pinyin(text):
        found = _INITIAL.match(syllable)
        initial = found[0] if found else ''
        final = syllable[len(initial):]
        if initial in ('j', 'q', 'x') and final.startswith('u'):
            final = 'v' + final[1:]
        if initial in ('zh', 'ch', 'sh', 'r', 'z', 'c', 's') and final == 'i':
            shape = (.25, .5)
        else:
            shape = next((shape for pattern, shape in _FINALS if pattern.search(final)), _UNKNOWN[:2])
        out.append((*shape, initial in ('b', 'p', 'm')))
    return out


def _latin(word) -> list:
    """The vowels of an English word, roughly: one syllable for each group, a silent e at the end left out."""
    groups = [(found.start(), found[0]) for found in _LATIN.finditer(word)]
    if len(groups) > 1 and groups[-1][1] == 'e' and word.endswith('e'):
        groups.pop()
    out = []
    for start, group in groups or [(0, '')]:
        shape = (_VOWELS['u'] if group in ('oo', 'ou', 'ew') else _VOWELS['i'] if group in ('ee', 'ea', 'y', 'ie') else
                 _VOWELS.get(group[:1], (.4, .2)))
        out.append((*shape, word[max(0, start - 1):start] in ('b', 'p', 'm')))
    return out


# ---------------------------------------------------------------- the keys

@dataclass(frozen=True)
class _Beat:
    """One opening of the mouth."""
    start: float
    end: float
    open: float
    form: float
    shut: bool                  # it begins with closed lips
    loud: float
    hit: bool                   # a word, or a swell of the voice, begins here: the head may nod


def moves(document) -> dict[str, tuple[str, ...]]:
    """The agreed parameters the document has, by what they move: ``{'mouth': ids, 'head': ids, 'body': ids}``. All
    empty: a puppet that hops and swells as a whole."""
    found = document.get('parameters') if isinstance(document, Mapping) else None
    have = {item.get('id') for item in found or () if isinstance(item, Mapping)}
    return {name: tuple(one for one in ids if one in have) for name, ids in (('mouth', MOUTH), ('head', HEAD), ('body', BODY))}


def head_parts(document) -> list[tuple[str, str]]:
    """(part id, name) of the bend pins and bones that can be taken for the head of a document without a parameter for
    it, the likeliest first: ``settings['head_part']`` is one of these ids."""
    rows = [('pin:' + pin['id'], pin.get('name') or '', ()) for pin in document.get('pins') or ()
            if pin.get('kind') == 'bend' and pin.get('off') is not True]
    rows += [('bone:' + bone['id'], bone.get('name') or bone['id'], bone.get('tags') or ()) for bone in document.get('bones') or ()]

    def unlikely(row):
        return not ('head' in row[2] or '头' in row[1] or '頭' in row[1] or 'head' in row[1].lower())
    return [(part, name) for part, name, _tags in sorted(rows, key=unlikely)]


def speech_keys(words, loud, document, settings) -> dict[str, list]:
    """``{channel: [[source ms, value, curve], ...]}`` that make the puppet say ``words`` (``Word``s, ascending).

    ``loud``: ``loudness``'s rows, or none. ``settings``: ``DEFAULTS`` and ``rate`` (source ms per real ms, 1).
    The same arguments give the same keys. A key stands only where a line bends."""
    chosen = {**DEFAULTS, **{name: value for name, value in (settings or {}).items() if value is not None}}
    rate = max(.01, float(chosen.get('rate') or 1.))
    force = min(1., max(0., float(chosen['strength']))) / NORMAL
    words = sorted((word for word in words if word.end_ms > word.start_ms), key=lambda word: (word.start_ms, word.end_ms))
    level = _Level(loud or (), words)
    has, keys = moves(document), {}
    parameters = {item['id']: item for item in document.get('parameters') or () if isinstance(item, Mapping)}
    runs = _runs(_beats(words, level, rate), rate)
    if not runs:
        return {}
    hits = [(beat.start, beat.loud) for run in runs for beat in run if beat.hit]

    def put(channel, rows, curve, *, parameter=None, digits=3, off=.02):
        if not rows:
            return
        kept = _bends(rows, off)
        if parameter is not None:
            kept = [(ms, _scaled(parameters[parameter], value)) for ms, value in kept]
        written = {}
        for ms, value in kept:
            written[round(ms)] = round(value, digits)
        if len(set(written.values())) > 1 or parameter is not None:
            keys[channel] = [[ms, value, curve] for ms, value in sorted(written.items())]

    if any(has.values()):
        if chosen['mouth'] and 'mouth_open' in has['mouth']:
            put('param:mouth_open', _opened(runs, rate, force), 'linear', parameter='mouth_open', off=.03)
        if chosen['mouth'] and 'mouth_form' in has['mouth']:
            put('param:mouth_form', _formed(runs, rate), 'linear', parameter='mouth_form', off=.1)
        nods = _picked(hits, NODS_APART * rate)
        if chosen['head'] and 'head_y' in has['head']:
            put('param:head_y', _bumps(nods, rate, (70, 110, 430), lambda loud, dice: force * (.3 + .4 * loud) * (.75 + .5 * dice.random())),
                'ease-in-out', parameter='head_y')
        if chosen['head'] and 'head_tilt' in has['head']:
            put('param:head_tilt', _drifts(nods[::3], runs, rate, 480, (.12, .4), force, 1), 'ease-in-out', parameter='head_tilt')
        if chosen['body'] and 'body_x' in has['body']:
            put('param:body_x', _drifts(nods[1::3], runs, rate, 1000, (.12, .35), force, 2), 'ease-in-out', parameter='body_x')
        return keys
    hops = _picked(hits, HOPS_APART * rate, least=.3)
    if chosen['body']:
        high = float(document['canvas']['height']) * .016
        put('root.y', _bumps(hops, rate, (50, 90, 260), lambda loud, dice: -high * force * (.4 + .6 * loud)), 'ease-in-out', digits=2,
            off=.01)
        put('root.scale', [(ms, 1. + value) for ms, value in _bumps(hops, rate, (50, 90, 260), lambda loud, dice: .022 * force * loud)],
            'ease-in-out', digits=4, off=.0005)
    part = str(chosen.get('head_part') or '')
    if chosen['head'] and part in {known for known, _name in head_parts(document)}:
        put(f'{part}.rotation', _drifts(_picked(hits, NODS_APART * rate), runs, rate, 260, (1.5, 5.), force, 3), 'ease-in-out', digits=2)
    return keys


def _scaled(parameter, value) -> float:
    """-1..1 (the mouth 0..1) as the parameter's own numbers: 0 is what it is at rest, the closed mouth its least."""
    low, high, rest = (float(parameter[name]) for name in ('min', 'max', 'default'))
    if parameter['id'] == 'mouth_open':
        rest = low
    return min(high, max(low, rest + value * (high - rest if value >= 0 else rest - low)))


def _beats(words, level, rate) -> list[_Beat]:
    out, until = [], -math.inf
    for word in words:
        start, end = level.voiced(max(word.start_ms, until), word.end_ms, PAUSE * rate)
        if end - start < 20 * rate:
            continue
        until = end
        shapes = mouth_shapes(word.text)
        if not word.timed and level.known:
            out += _heard_beats(start, end, level, shapes, rate)
            continue
        if not word.timed:                                  # nothing tells when: evenly, not slower than one speaks
            end = min(end, start + SLOW * rate * max(1, len(shapes)))
        count = max(1, min(len(shapes) or max(1, round((end - start) / (180 * rate))), int((end - start) / (APART * rate))))
        if shapes:                                          # more than fit: some of them, spread over all
            shapes = [shapes[index * len(shapes) // count] for index in range(count)]
        each = (end - start) / count
        for index, (opened, form, shut) in enumerate(shapes or [_UNKNOWN] * count):
            first = start + index * each
            loud = level.over(first, first + each)
            out.append(_Beat(first, first + each, opened * (.4 + .6 * loud), form, shut, loud, not index))
    return out


def _heard_beats(start, end, level, shapes, rate) -> list[_Beat]:
    """A subtitle whose words have no times: the voice itself, opened at each swell; its syllables give the shapes in
    their order, which is right at the ends and near in between."""
    wide = APART * rate
    count = max(1, int((end - start) / wide))
    wide = (end - start) / count
    heard = [max(level.between(start + index * wide, start + (index + 1) * wide), default=0.) for index in range(count)]
    out = []
    for index, peak in enumerate(heard):
        if peak < QUIET:
            continue
        before, after = heard[index - 1] if index else 0., heard[index + 1] if index + 1 < count else 0.
        swell = peak >= before and peak > after             # between two swells it closes as far as the voice falls
        _open, form, _shut = shapes[index * len(shapes) // count] if shapes else _UNKNOWN
        loud = peak ** .6
        out.append(_Beat(start + index * wide, start + (index + 1) * wide, (.85 if swell else .55) * loud * (.5 + .5 * _open),
                         form, False, loud, swell))
    return out


def _runs(beats, rate) -> list[list[_Beat]]:
    """The beats between two pauses."""
    out = []
    for beat in beats:
        if out and beat.start - out[-1][-1].end <= PAUSE * rate:
            out[-1].append(beat)
        else:
            out.append([beat])
    return out


def _peaks(run, rate, earliest) -> list[tuple[float, _Beat]]:
    """When each beat is widest, never two too near each other."""
    out, last = [], earliest
    for beat in run:
        at = max(beat.start + .4 * (beat.end - beat.start), last + APART * rate)
        if at > beat.end + .5 * APART * rate:               # no room: the one before stands for it
            continue
        out.append((at, beat))
        last = at
    return out


def _opened(runs, rate, force) -> list[tuple[float, float]]:
    rows, apart = [], APART * rate
    for run in runs:
        begins = run[0].start - LEAD * rate
        if rows and begins <= rows[-1][0]:
            begins = rows.pop()[0]
        rows.append((begins, 0.))
        before = None
        for at, beat in _peaks(run, rate, begins):
            wide = min(1., beat.open * force)
            if before is not None and at - before[0] >= 2 * apart:
                middle = min(max(beat.start, before[0] + apart), at - apart)
                rows.append((middle, 0. if beat.shut else .45 * min(before[1], wide)))
            rows.append((at, wide))
            before = at, wide
        rows.append((max(run[-1].end + LEAD * rate, rows[-1][0] + apart), 0.))
    return rows


def _formed(runs, rate) -> list[tuple[float, float]]:
    rows = []
    for run in runs:
        begins = run[0].start - LEAD * rate
        if rows and begins <= rows[-1][0]:
            begins = rows.pop()[0]
        rows.append((begins, 0.))
        rows += [(at, beat.form) for at, beat in _peaks(run, rate, begins)]
        rows.append((max(run[-1].end + LEAD * rate, rows[-1][0] + APART * rate), 0.))
    return rows


def _picked(hits, apart, *, least=.45) -> list[tuple[float, float]]:
    """The loud starts, at least ``apart`` from each other: of those that come near one another the loudest."""
    loud = sorted(value for _ms, value in hits)
    line = max(least, loud[int(len(loud) * .4)] - .05 if loud else 0.)       # an even voice: none is left out by a hair
    out = []
    for ms, value in hits:
        if value + 1e-9 < line:
            continue
        if out and ms - out[-1][0] < apart:
            if value > out[-1][1] + .1 and (len(out) < 2 or ms - out[-2][0] >= apart):
                out[-1] = ms, value
            continue
        out.append((ms, value))
    return out


def _bumps(hits, rate, shape, size) -> list[tuple[float, float]]:
    """0, the size, 0 again around each hit: ``shape`` is how long before it, until the top and until the end."""
    before, top, after = (ms * rate for ms in shape)
    rows = []
    for index, (ms, loud) in enumerate(hits):
        rows += [(ms - before, 0.), (ms + top, size(loud, random.Random(f'{index}:{round(ms)}'))), (ms + after, 0.)]
    return rows


def _drifts(hits, runs, rate, takes, sizes, force, salt) -> list[tuple[float, float]]:
    """A slow change to another place at each hit, to the other side each time, and back to rest in long pauses."""
    takes *= rate
    rests = [run[-1].end for run, following in zip(runs, [*runs[1:], None])
             if following is None or following[0].start - run[-1].end > LONG_PAUSE * rate]
    targets, side = [], 1 if random.Random(f'{salt}:{round(hits[0][0]) if hits else 0}').random() < .5 else -1
    for ms, loud in hits:
        low, high = sizes
        targets.append((ms, side * force * (low + (high - low) * loud * (.5 + .5 * random.Random(f'{salt}:{round(ms)}').random()))))
        side = -side
    targets = sorted([*targets, *((ms, 0.) for ms in rests)])
    rows, value = [], 0.
    for ms, target in targets:
        start = max(ms - .25 * takes, rows[-1][0] if rows else -math.inf)
        if rows and start > ms + takes or target == value:
            continue
        rows += [(start, value), (start + takes, target)]
        value = target
    return rows


def _bends(rows, off) -> list[tuple[float, float]]:
    """Only the keys a line through the others would miss by more than ``off`` (Ramer, Douglas and Peucker), worked out
    for ``PIECE`` keys at a time: a long talk as a whole would take the square of its length."""
    rows = [row for index, row in enumerate(rows) if not index or row[0] > rows[index - 1][0]]
    if len(rows) < 3:
        return rows
    cuts = [*range(0, len(rows) - 1, PIECE), len(rows) - 1]
    kept, left = set(cuts), list(zip(cuts, cuts[1:]))
    while left:
        first, last = left.pop()
        (from_ms, from_value), (to_ms, to_value) = rows[first], rows[last]
        slope = (to_value - from_value) / (to_ms - from_ms)
        worst, at = off, None
        for index in range(first + 1, last):
            miss = abs(rows[index][1] - from_value - slope * (rows[index][0] - from_ms))
            if miss > worst:
                worst, at = miss, index
        if at is not None:
            kept.add(at)
            left += [(first, at), (at, last)]
    return [rows[index] for index in sorted(kept)]


# ---------------------------------------------------------------- the clip's record

def with_speech(record, heard: Heard, keys, settings) -> dict:
    """The record with these keys on their channels between the clip's ends, in place of what stood there, and the note
    ``speech``. Other channels, and keys beyond the clip's ends, stay. Channels of the whole puppet, a pin or a bone
    that have keys of the user's own are left out; ``SpeechError('occupied')`` when none is left."""
    had, first, last = _channels_of(record), *heard.span
    old = record.get('keys') if isinstance(record.get('keys'), Mapping) else {}
    written = {channel: rows for channel, rows in keys.items()
               if channel.startswith('param:') or channel in had or not old.get(channel)}
    if not keys:
        raise SpeechError('nothing')
    if not written:
        raise SpeechError('occupied')
    out = _without(old, had, first, last)
    for channel, rows in written.items():
        beyond = [row for row in old.get(channel) or () if not first <= row[0] <= last]
        out[channel] = sorted([*beyond, *_inside(rows, first, last)], key=lambda row: row[0])
    stored = {name: settings.get(name, value) for name, value in DEFAULTS.items()}
    return {**record, 'keys': out, KEY: {'speaker': heard.speaker, 'cues': heard.cues, 'settings': stored,
                                         'span': [int(first), int(last)], 'channels': sorted(written)}}


def without_speech(record, clip) -> dict:
    """The record without what ``with_speech`` wrote between the clip's ends, and without its note."""
    old = record.get('keys') if isinstance(record.get('keys'), Mapping) else {}
    keys = _without(old, _channels_of(record), clip.source_in_ms, clip.source_out_ms)
    out = {name: value for name, value in record.items() if name not in ('keys', KEY)}
    return {**out, 'keys': keys} if keys else out


def _channels_of(record) -> set[str]:
    speech = record.get(KEY)
    found = speech.get('channels') if isinstance(speech, Mapping) else None
    return {name for name in found if isinstance(name, str)} if isinstance(found, (list, tuple)) else set()


def _without(keys, channels, first, last) -> dict:
    out = {}
    for channel, rows in keys.items():
        if channel in channels:
            rows = [row for row in rows if not first <= row[0] <= last]
        if rows:
            out[channel] = rows
    return out


def _inside(rows, first, last) -> list:
    """The rows between two moments, cut where the line passes them."""
    from ..timeline.video_keyframes import sample
    out = [list(row) for row in rows if first <= row[0] <= last]
    if rows[0][0] < first < rows[-1][0] and (not out or out[0][0] > first):
        out.insert(0, [int(first), round(sample(rows, first, None), 4), rows[0][2]])
    if rows[0][0] < last < rows[-1][0] and out[-1][0] < last:
        out.append([int(last), round(sample(rows, last, None), 4), rows[0][2]])
    return out or [[int(first), rows[0][1] if rows[0][0] > last else rows[-1][1], rows[0][2]]]


def bind(project, clip, document, record, speaker: str = EVERYBODY, settings=None, *, cancelled=None) -> dict:
    """The clip's puppet record with the keys that make it speak with ``speaker``'s subtitles ('' everybody's): the
    whole of it on this thread, which must be one that may read the project. The loudness may take seconds the first
    time: whoever has a window calls ``snapshot`` there and the rest on another thread. ``SpeechError`` says why not.
    A clip that speaks already speaks anew."""
    chosen = {**DEFAULTS, **(settings or {})}
    if not (chosen['mouth'] or chosen['head'] or chosen['body']):
        raise SpeechError('nothing')
    heard = snapshot(project, clip, speaker)
    keys = speech_keys(heard.words, loudness(heard, cancelled), document, {**chosen, 'rate': heard.rate})
    return with_speech(record, heard, keys, chosen)
