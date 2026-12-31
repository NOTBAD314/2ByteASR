"""Sound effects the app makes itself, for when the user's own sounds have nothing that fits (2026-12-22).

Noise sweeps and struck tones, 48 kHz stereo WAV. A kind and a seed always give the same file; another seed is
the same sound slightly different, so that a repeated effect does not sound like a machine (for the plucked
kinds it is the next note up). Levels are not decided here: whoever places a sound measures it
(``sound_levels``). NumPy only.
"""
from __future__ import annotations

import os
import uuid
import wave
from pathlib import Path

import numpy as np

RATE = 48_000
VERSION = 1                     # part of the file name: a changed recipe never reuses an old file
_PEAK = 10 ** (-3 / 20)
_SCALE = (0, 2, 4, 7, 9, 12)    # pentatonic: any two of these notes go together, and with most music
_NOTE = 523.25                  # C5

KINDS = {
    'riser': {'name': '渐强', 'length_s': .95, 'peak_s': .93,
              'suits': '揭晓、转场或大招之前的蓄力；用 land=peak 让最响的一刻落在揭晓那一下，后面接重击'},
    'hit': {'name': '重击', 'length_s': .9, 'peak_s': .01, 'suits': '揭晓、出金、砸下来的字、画面震动；整段只给最重要的一两下'},
    'whoosh': {'name': '呼啸', 'length_s': .5, 'peak_s': .25, 'suits': '甩镜转场、大图飞入；用 land=peak 落在剪接点'},
    'whoosh_short': {'name': '短呼啸', 'length_s': .32, 'peak_s': .14, 'suits': '推近、小图或字滑入'},
    'pen': {'name': '划线', 'length_s': .36, 'peak_s': .2, 'suits': '画圈、箭头、划重点'},
    'card': {'name': '翻牌', 'length_s': .22, 'peak_s': .01, 'suits': '一张张翻出来的卡、列表逐条出现；同一次放几个会一个比一个高'},
    'miss': {'name': '落空', 'length_s': .2, 'peak_s': .01, 'suits': '没抽到、答错、轻轻带过的失败'},
    'answer': {'name': '揭晓', 'length_s': 1.1, 'peak_s': .15, 'suits': '答案出现、达成目标、好消息'},
}


def _clock(seconds):
    return np.arange(round(seconds * RATE)) / RATE


def _band(noise, low, high):
    """Noise between two frequencies, with soft edges of a third of an octave."""
    pitch = np.fft.rfftfreq(len(noise), 1 / RATE)
    octaves = np.log2(np.maximum(pitch, 1.))
    gain = 1 / (1 + np.exp((np.log2(low) - octaves) * 12)) / (1 + np.exp((octaves - np.log2(high)) * 12))
    return np.fft.irfft(np.fft.rfft(noise) * gain, len(noise))


def _sweep(random, length, start, end, width):
    """Noise whose colour glides from one pitch to another."""
    half = 1024
    shape, pitch = np.hanning(2 * half), np.fft.rfftfreq(2 * half, 1 / RATE)
    noise = random.standard_normal(length + 4 * half)
    result = np.zeros(length + 4 * half)
    for at in range(0, length + 2 * half, half):
        middle = start * (end / start) ** (at / length)
        gain = np.exp(-(np.log2(np.maximum(pitch, 1.) / middle) / width) ** 2)
        result[at:at + 2 * half] += np.fft.irfft(np.fft.rfft(noise[at:at + 2 * half] * shape) * gain)
    return result[half:half + length]


def _bell(random, note, seconds, decay):
    clock = _clock(seconds)
    pitch = _NOTE * 2 ** (note / 12)
    tones = sum(level * np.sin(2 * np.pi * pitch * partial * clock) * np.exp(-clock * fade / decay)
                for partial, level, fade in ((1, 1., 1.), (2, .35, 1.7), (3, .12, 2.6)))
    return tones + .1 * _band(random.standard_normal(len(clock)), 2000, 8000) * np.exp(-clock / .008)


def _note(seed):
    return _SCALE[seed % len(_SCALE)]


def _riser(random, seed, clock):
    return _sweep(random, len(clock), 300, 5200, .7) * 10 ** ((clock / clock[-1] - 1) * 1.6)


def _hit(random, seed, clock):
    boom = np.sin(2 * np.pi * (46 * clock + 78 * .05 * (1 - np.exp(-clock / .05)))) * np.exp(-clock / .2)
    crack = _band(random.standard_normal(len(clock)), 900, 7000) * np.exp(-clock / .035)
    air = _band(random.standard_normal(len(clock)), 2500, 11000) * np.exp(-clock / .22)
    return boom + .55 * crack + .16 * air


def _whoosh(random, seed, clock):
    return _sweep(random, len(clock), 700, 2600, .9) * np.sin(np.pi * (clock / clock[-1]) ** .8) ** 2


def _whoosh_short(random, seed, clock):
    return _sweep(random, len(clock), 900, 2200, .8) * np.sin(np.pi * (clock / clock[-1]) ** .7) ** 2


def _pen(random, seed, clock):
    strokes = .55 + .45 * np.sin(2 * np.pi * 11 * clock)
    return _band(random.standard_normal(len(clock)), 1800, 6500) * strokes * np.abs(np.sin(np.pi * clock / clock[-1])) ** .5


def _card(random, seed, clock):
    return _bell(random, _note(seed), KINDS['card']['length_s'], .055)


def _miss(random, seed, clock):
    return _bell(random, _note(seed + 1) - 12, KINDS['miss']['length_s'], .05)


def _answer(random, seed, clock):
    chord = np.zeros(len(clock))
    for number, (note, decay) in enumerate(((0, .28), (7, .3), (12, .34))):
        late = round(.07 * RATE) * number
        chord[late:] += _bell(random, note + _note(seed), KINDS['answer']['length_s'], decay)[:len(clock) - late]
    return chord


_RECIPES = {'riser': _riser, 'hit': _hit, 'whoosh': _whoosh, 'whoosh_short': _whoosh_short, 'pen': _pen,
            'card': _card, 'miss': _miss, 'answer': _answer}


def _finished(sound):
    """Stereo, a little wide, without a click at either end, at one peak level."""
    late = round(.0007 * RATE)
    both = np.stack([sound, .92 * np.concatenate((np.zeros(late), sound[:-late]))], axis=1)
    rise, fall = round(.004 * RATE), round(.02 * RATE)
    both[:rise] *= np.linspace(0, 1, rise)[:, None]
    both[-fall:] *= np.linspace(1, 0, fall)[:, None]
    return both * (_PEAK / np.abs(both).max())


def make(kind, folder, *, seed=0) -> Path:
    """The WAV of a kind in ``folder``, made when it is not there yet."""
    if kind not in KINDS:
        raise ValueError(f'没有这种声音：{kind}；能合成的有 ' + '、'.join(KINDS))
    folder, seed = Path(folder), int(seed)
    path = folder / f'made-{kind}-{seed}-v{VERSION}.wav'
    if path.is_file():
        return path
    folder.mkdir(parents=True, exist_ok=True)
    random = np.random.default_rng([list(KINDS).index(kind), seed])
    sound = _finished(_RECIPES[kind](random, seed, _clock(KINDS[kind]['length_s'])))
    temporary = folder / (uuid.uuid4().hex + '.tmp')
    try:
        with wave.open(str(temporary), 'wb') as stream:
            stream.setparams((2, 2, RATE, 0, 'NONE', 'not compressed'))
            stream.writeframes((sound * 32767).astype('<i2').tobytes())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path
