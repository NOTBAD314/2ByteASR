"""How each of 兔白's sounds is made, in three styles (2026-12-11).

User (2026-12-10): her belly rub's 「嘻嘻嘻」 triplet grated; it should be cuter, like a kitten's purr.
More sounds and more detail: each reaction in several versions, sounds in different styles to choose.
From the audition samples (``tmp/bunny-sound-samples-20261210``, all approved):

* **bunny** (小兔, the default): her bright pips and pops, keychain bells and her own babble yelps — the
  sounds of 2026-11-27, with two or three versions of the common reactions;
* **cat** (小猫): her yelps become kitten mews, 「nya」 and the rolling 「mrrp」 trill; a rounder purr;
* **quiet** (安静): no voice at all, only soft taps, puffs and swishes, a notch quieter.

A sound is ``(name, style, variant, pitch)``. ``variant`` (0..VARIANTS-1) picks one of a sound's versions
(``versions``) and one of four small pitch steps, so repeated sounds are never identical. Every recipe is
deterministic: the shipped bank (``bunny_sfx``) holds exactly what ``synthesize`` makes.

The purr goes breath by breath (``breath_seconds``): her own voice, low and lips nearly closed, in a few
soft round rolls that slow down and sink a little, then a small sip of air. The user picked it after five
other tries (2026-12-11), and what was wrong with those still holds for any change here: 25 pulses a second
with a rasp is an idling engine; notes that step in pitch are a song; a tone held through fast flutter is a
mosquito, high or low; low breathy noise is a film monster; separate syllables with a rising end are words.
Cat sounds stay
bright: mews end on 「a」, not the dark 「ow」 (2026-11-19, the user found dark vowels un-cute).
"""
from __future__ import annotations

RATE = 48000
GAIN = 0.75                       # all effects, against her voice (1.0)
VARIANTS = 4
STYLES = ('bunny', 'cat', 'quiet')
DEFAULT_STYLE = 'bunny'
QUIET_LOUDNESS = 0.6              # the quiet style, against the others
# Her walking and jumping, and what she does to the window's buttons and cards: 5 dB below the rest
# (user, 2026-12-11). ``bunny_errands`` plays the sounds other things share (bells, a bump) at this volume.
STEP_AND_PART_GAIN = 10 ** (-5 / 20)
STEPS_AND_PARTS = frozenset({'hop', 'plop', 'leap', 'land',
                             'knock', 'clank', 'wipe', 'tap', 'pop', 'puff', 'page'})
_PITCH = (1.0, 1.06, 0.95, 1.12)

# The 2026-11-27 sounds, then the 2026-12-11 ones.
NAMES = ('hop', 'pip', 'land', 'plop', 'leap', 'pounce', 'catch', 'grab', 'whee', 'bonk', 'clank', 'knock', 'wipe',
         'page', 'tap', 'pop', 'giggle', 'puff', 'snore', 'swing', 'cheer', 'sparkle', 'dizzy', 'spin', 'pat', 'hmph',
         'yawn',
         'purr', 'purr_deep', 'purr_sleepy', 'sniff', 'kick', 'swat', 'hug', 'welcome', 'shy', 'more')
PURRS = ('purr', 'purr_deep', 'purr_sleepy')
_LOUDNESS = {'snore': 0.5, 'page': 0.8, 'wipe': 0.7, 'pip': 0.6, 'hop': 0.8, 'puff': 0.7, 'yawn': 0.7,
             'purr': 0.5, 'purr_deep': 0.6, 'purr_sleepy': 0.42, 'sniff': 0.6, 'kick': 0.7, 'swat': 0.8,
             'hug': 0.7, 'shy': 0.7, 'more': 0.8}
# Sounds the cat and the quiet style make their own way; every other one is the bunny's (the quiet
# style plays it QUIET_LOUDNESS as loud).
CAT_OWN = frozenset({'pounce', 'grab', 'giggle', 'cheer', 'pat', 'hmph', 'yawn', 'land', 'kick', 'hug', 'welcome',
                     'shy', 'more', *PURRS})
QUIET_OWN = frozenset({'pounce', 'grab', 'giggle', 'cheer', 'pat', 'hmph', 'yawn', 'land', 'kick', 'hug', 'welcome',
                       'shy', 'more', 'snore', *PURRS})
# How many versions a sound has in a style (variant % versions picks one); 1 when not listed.
_VERSIONS = {
    'bunny': {'pat': 3, 'grab': 3, 'cheer': 2, 'giggle': 3, 'hmph': 2, 'land': 2, 'sniff': 2, 'welcome': 1},
    'cat': {'pat': 3, 'grab': 3, 'cheer': 2, 'giggle': 3, 'hmph': 2, 'land': 2},
    'quiet': {'pat': 3, 'grab': 3, 'cheer': 2, 'giggle': 3, 'hmph': 2, 'land': 2},
}


def own(name: str, style: str) -> bool:
    """True when ``style`` makes ``name`` its own way (else it is the bunny's sound)."""
    return style == 'bunny' or name in (CAT_OWN if style == 'cat' else QUIET_OWN)


def versions(name: str, style: str) -> int:
    if style != 'bunny' and not own(name, style):
        style = 'bunny'
    return _VERSIONS.get(style, {}).get(name, 1)


# ---------------------------------------------------------------- primitives
def _np():
    import numpy as np
    return np


def _t(seconds: float):
    np = _np()
    return np.arange(int(RATE * seconds)) / RATE


def _n(seconds: float) -> int:
    return int(RATE * seconds)


def _norm(x):
    np = _np()
    return x / (np.max(np.abs(x)) + 1e-9)


def _env(n: int, attack: float, decay: float, *, hold: float = 0.0):
    """Quick attack, a hold, then an exponential-ish fall to silence at the end."""
    np = _np()
    t = np.arange(n) / RATE
    rise = np.clip(t / max(attack, 1e-4), 0, 1)
    tail = np.clip((t - hold) / max(decay, 1e-4), 0, None)
    fall = np.exp(-4.0 * tail)
    end = np.clip((n / RATE - t) / 0.006, 0, 1)          # no click at the very end
    return rise * fall * end


def _env_ar(n: int, attack: float, release: float):
    np = _np()
    t = np.arange(n) / RATE
    return np.clip(t / max(attack, 1e-4), 0, 1) * np.clip((n / RATE - t) / max(release, 1e-4), 0, 1) ** 1.4


def _glide(f0: float, f1: float, seconds: float, *, shape: float = 1.0, vibrato=(0.0, 0.0)):
    """A soft tone (fundamental + a little 2nd and 3rd harmonic) gliding from f0 to f1 Hz."""
    np = _np()
    t = _t(seconds)
    k = (t / seconds) ** shape if seconds > 0 else t
    freq = f0 + (f1 - f0) * k
    depth, rate = vibrato
    if depth:
        freq = freq * (1 + depth * np.sin(2 * np.pi * rate * t))
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    return np.sin(phase) + 0.22 * np.sin(2 * phase) + 0.06 * np.sin(3 * phase)


def _noise(seconds: float, centre: float, width: float, seed: int):
    """Band-limited noise around ``centre`` Hz (a Gaussian band of ``width`` Hz)."""
    np = _np()
    n = int(RATE * seconds)
    rng = np.random.default_rng(seed)
    spectrum = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    band = np.fft.irfft(spectrum * np.exp(-((freqs - centre) / max(width, 1.0)) ** 2), n)
    return band / (np.max(np.abs(band)) + 1e-9)


def _band(x, bands):
    """Gaussian band-pass(es) of a signal: bands = [(centre Hz, width Hz, gain)]."""
    np = _np()
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / RATE)
    response = sum(g * np.exp(-((f - c) / w) ** 2) for c, w, g in bands)
    return np.fft.irfft(np.fft.rfft(x) * response, n)


def _wander(rng, n: int, hz: float):
    """A smooth random wobble in [-1, 1]."""
    np = _np()
    f = np.fft.rfftfreq(n, 1 / RATE)
    return _norm(np.fft.irfft(np.fft.rfft(rng.standard_normal(n)) * np.exp(-(f / hz) ** 2), n))


def _smooth(x, seconds: float):
    np = _np()
    w = max(1, int(RATE * seconds))
    padded = np.pad(x, (w // 2, w - w // 2 - 1), mode='edge')
    return np.convolve(padded, np.ones(w) / w, mode='valid')


def _bells(strikes, partials=(1.0, 1.5, 2.0, 2.76), base: float = 2637.0, decay: float = 0.16,
           seconds: float = 0.45, seed: int = 3):
    """Keychain bells: ``strikes`` = [(time s, pitch factor, loudness)], inharmonic partials."""
    np = _np()
    rng = np.random.default_rng(seed)
    out = np.zeros(int(RATE * seconds))
    for at, pitch, loud in strikes:
        start = int(RATE * at)
        n = len(out) - start
        if n <= 0:
            continue
        t = np.arange(n) / RATE
        ring = np.zeros(n)
        for index, partial in enumerate(partials):
            f = base * pitch * partial * (1 + 0.004 * rng.standard_normal())
            ring += np.exp(-t / (decay / (1 + index * 0.6))) * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) / (1 + index)
        ring *= np.clip(t / 0.0015, 0, 1)
        out[start:] += loud * ring
    return out


def _syllable(consonant: str, vowel: str, spread: int, glide: int, mood: str):
    """One of her own babble syllables as float mono (her voice, so the yelps sound like her)."""
    np = _np()
    from .tour_mascot import syllable_pcm
    pcm = syllable_pcm(consonant, vowel, spread, glide, mood)
    if not pcm:
        return np.zeros(1)
    stereo = np.frombuffer(pcm, '<i2').astype(np.float64) / 32767
    return stereo[::2]


def _mix(*parts):
    """Sum (offset s, signal, gain) parts into one signal."""
    np = _np()
    length = max(int(RATE * offset) + len(signal) for offset, signal, _gain in parts)
    out = np.zeros(length)
    for offset, signal, gain in parts:
        start = int(RATE * offset)
        out[start:start + len(signal)] += gain * signal
    return out


def _level(signal, loud: float):
    """Loudness by RMS (as her voice), capped so no peak passes -3 dB."""
    np = _np()
    peak = float(np.max(np.abs(signal))) if len(signal) else 0.0
    if peak <= 0:
        return signal
    rms = float(np.sqrt(np.mean(signal ** 2)))
    return signal * min(0.06 * loud * GAIN / max(rms, 1e-9), 0.7 / peak)


# ---------------------------------------------------------------- the bunny (2026-11-27)
def _bunny(name: str, p: float):
    """The float mono signal of the bunny's sound ``name`` at pitch factor ``p`` (unnormalised)."""
    np = _np()
    if name == 'hop':             # a light "pyon" as she takes off
        s = _glide(560 * p, 920 * p, 0.06, shape=0.7)
        return s * _env(len(s), 0.003, 0.035)
    if name == 'pip':             # ears up: the tiniest blip
        s = _glide(1300 * p, 1600 * p, 0.04)
        return 0.6 * s * _env(len(s), 0.002, 0.02)
    if name == 'land':            # a soft "pomf"
        s = _glide(240 * p, 120 * p, 0.12, shape=0.6)
        thud = _noise(0.05, 300, 260, 11)
        return _mix((0, s * _env(len(s), 0.002, 0.05), 1.0), (0, thud * _env(len(thud), 0.001, 0.02), 0.5))
    if name == 'plop':            # set down / sits: "plop"
        s = _glide(760 * p, 300 * p, 0.08, shape=0.5)
        return s * _env(len(s), 0.002, 0.04)
    if name == 'leap':            # a springy "boing" upwards
        s = _glide(380 * p, 1180 * p, 0.17, shape=0.8, vibrato=(0.025, 14))
        return s * _env(len(s), 0.004, 0.08, hold=0.05)
    if name == 'pounce':          # "nya!" and a spring
        yelp = _syllable('n', 'a', 4, 4, 'excited')
        spring = _bunny('leap', p * 1.1)
        return _mix((0, yelp, 1.0), (0.03, spring, 0.45))
    if name in ('catch', 'swing'):  # the keychain rings
        strikes = ([(0, 1.0, 1.0), (0.05, 1.19, 0.7), (0.11, 0.94, 0.55)] if name == 'catch'
                   else [(0, 1.0, 0.6), (0.14, 1.06, 0.4)])
        return _bells(strikes, base=2637 * p, seconds=0.5 if name == 'catch' else 0.42)
    if name == 'grab':            # "eek!" as she is picked up
        yelp = _syllable('', 'i', 5, 4, 'surprised')
        return _mix((0, yelp, 1.0), (0.01, _squeak(p), 0.25))
    if name == 'whee':            # thrown: "wheee"
        s = _glide(720 * p, 1380 * p, 0.34, shape=0.6, vibrato=(0.03, 8))
        return 0.8 * s * _env(len(s), 0.02, 0.12, hold=0.18)
    if name == 'bonk':            # bumps the window's edge: "boink"
        s = _glide(560 * p, 300 * p, 0.12, shape=0.5)
        click = _noise(0.012, 2500, 1500, 5)
        return _mix((0, s * _env(len(s), 0.001, 0.05), 1.0), (0, click * _env(len(click), 0.0005, 0.004), 0.35))
    if name == 'clank':           # wrench on the gear: a small bright "kling"
        ring = _bells([(0, 1.0, 1.0)], partials=(1.0, 2.49, 3.71, 5.12), base=1180 * p, decay=0.12, seconds=0.28,
                      seed=7)
        click = _noise(0.006, 4000, 2500, 9)
        return _mix((0, ring, 1.0), (0, click, 0.4))
    if name == 'knock':           # knocks on a button: a little wooden "tok"
        s = _glide(980 * p, 760 * p, 0.045)
        wood = _noise(0.03, 1300, 500, 13)
        return _mix((0, s * _env(len(s), 0.001, 0.015), 0.8), (0, wood * _env(len(wood), 0.0005, 0.01), 0.6))
    if name == 'wipe':            # polishing: a rubbery squeak
        s = _glide(1850 * p, 2250 * p, 0.08, vibrato=(0.04, 32))
        return 0.5 * s * _env(len(s), 0.01, 0.03, hold=0.03)
    if name == 'page':            # a page turns
        swish = _noise(0.16, 4200, 2200, 17)
        t = _t(0.16)
        return 0.7 * swish * np.sin(np.pi * t / 0.16) ** 2
    if name == 'tap':             # pushes / stomps: a soft "puff" of a thud
        s = _glide(200 * p, 150 * p, 0.07)
        air = _noise(0.06, 700, 500, 19)
        return _mix((0, s * _env(len(s), 0.002, 0.03), 0.9), (0, air * _env(len(air), 0.002, 0.02), 0.4))
    if name == 'pop':             # a borrowed icon flies: "pop"
        s = _glide(480 * p, 1450 * p, 0.035, shape=0.5)
        return s * _env(len(s), 0.001, 0.02)
    if name == 'giggle':          # tickling: "hi-hi-hi"
        parts = [(index * 0.095, _syllable('', 'i', 2 + index, 3, 'happy'), 1.0 - index * 0.12) for index in range(3)]
        return _mix(*parts)
    if name == 'puff':            # blows / wipes her brow: "fuu"
        air = _noise(0.28, 900, 700, 23)
        t = _t(0.28)
        return 0.6 * air * np.sin(np.pi * t / 0.28) ** 1.5
    if name == 'cheer':           # "yay!" and a twinkle
        yelp = _syllable('y', 'a', 4, 4, 'excited')
        return _mix((0, yelp, 1.0), (0.05, _bunny('sparkle', p), 0.4))
    if name == 'sparkle':         # shiny: three rising bells
        return _bells([(0, 1.0, 0.8), (0.06, 1.26, 0.7), (0.12, 1.5, 0.6)], base=2093 * p, decay=0.12, seconds=0.42,
                      seed=31)
    if name == 'dizzy':           # dizzy: a wobbly "woo-woo"
        s = _glide(760 * p, 620 * p, 0.55, vibrato=(0.08, 5))
        return 0.55 * s * _env(len(s), 0.03, 0.2, hold=0.3)
    if name == 'spin':            # a twirl: a whoosh and a jingle
        whoosh = _noise(0.3, 1600, 900, 37)
        t = _t(0.3)
        return _mix((0, 0.5 * whoosh * np.sin(np.pi * t / 0.3) ** 2, 1.0),
                    (0.12, _bells([(0, 1.0, 0.5)], base=2637 * p, seconds=0.3), 0.6))
    if name == 'pat':             # pleased: a little "mi~"
        return _syllable('m', 'i', 3, 4, 'happy')
    if name == 'hmph':            # pouting: "hm!"
        return _syllable('n', 'e', 1, 0, 'teasing')
    if name == 'yawn':            # a soft "aa~" yawn
        return 0.6 * _syllable('', 'a', 0, 1, 'whisper')
    raise KeyError(name)


def _squeak(p: float = 1.0):
    s = _glide(1500 * p, 2000 * p, 0.07, vibrato=(0.03, 30))
    return s * _env(len(s), 0.003, 0.03)


def _giggle(count: int, seed: int):
    """Tickled (2026-12-11): 1–3 「嘻」, each a different pitch and spacing, softer as they go."""
    np = _np()
    rng = np.random.default_rng(seed)
    base = 3 + seed % 2
    spreads = (base, max(0, base - 2), max(0, base - 1))
    parts, t = [], 0.0
    for index in range(count):
        parts.append((t, _syllable('', 'i', spreads[index], 3 if index == 0 else 2, 'happy'), 1.0 - 0.18 * index))
        t += rng.uniform(0.085, 0.135)
    return _mix(*parts)


def _thumps(p: float = 1.0):
    return _mix((0, _bunny('tap', p), 1.0), (0.13, _bunny('tap', p * 1.12), 0.9))


def _sniff(count: int, p: float, seed: int):
    """Sniffing at the pointer: short nasal in-breaths, each a little higher."""
    np = _np()
    rng = np.random.default_rng(seed)
    parts = []
    for index in range(count):
        n = _n(0.055)
        burst = _norm(_band(rng.standard_normal(n), [((2400 + 300 * index) * p, 1300, 1.0)]))
        shape = np.clip(np.arange(n) / (0.7 * n), 0, 1) ** 1.5 * np.clip((n - np.arange(n)) / (0.3 * n), 0, 1)
        parts.append((max(0.0, index * 0.105 + rng.uniform(-0.01, 0.01)), burst * shape, 1.0 - 0.1 * index))
    return _mix(*parts)


def _nose_pop(p: float = 1.0):
    s = _glide(900 * p, 1300 * p, 0.03, shape=0.5)
    return s * _env(len(s), 0.002, 0.02)


def _swat(p: float, seed: int):
    """A paw batting at the pointer: a soft 「pap」."""
    np = _np()
    rng = np.random.default_rng(seed)
    n = _n(0.03)
    slap = _norm(_band(rng.standard_normal(n), [(1500 * p, 900, 1.0)])) * np.exp(-np.arange(n) / (RATE * 0.006))
    tone = _glide(700 * p, 480 * p, 0.04)
    return _mix((0, slap, 0.8), (0, tone * _env_ar(len(tone), 0.001, 0.02), 0.5))


def _bunny_new(name: str, version: int, p: float, variant: int):
    """The bunny's 2026-12-11 versions and sounds."""
    if name == 'pat':
        return (_bunny('pat', p), _syllable('n', 'i', 2, 3, 'shy'), _syllable('y', 'a', 2, 4, 'happy'))[version]
    if name == 'grab':
        if version == 0:
            return _bunny('grab', p)
        yelp = _syllable('', 'a', 5, 4, 'surprised') if version == 1 else _syllable('b', 'i', 5, 4, 'surprised')
        return _mix((0, yelp, 1.0), (0.01, _squeak(p), 0.25))
    if name == 'cheer':
        if version == 0:
            return _bunny('cheer', p)
        return _mix((0, _syllable('y', 'a', 4, 4, 'excited'), 1.0), (0.085, _syllable('', 'i', 5, 4, 'excited'), 0.9),
                    (0.12, _bunny('sparkle', p * 1.06), 0.35))
    if name == 'giggle':
        return _giggle(version + 1, variant)
    if name == 'hmph':
        return _bunny('hmph', p) if version == 0 else _syllable('m', 'e', 0, 0, 'teasing')
    if name == 'land':
        return _bunny('land', p * (1.0, 1.12)[version])
    if name == 'sniff':
        if version == 0:
            return _sniff(3, p, variant)
        return _mix((0, _sniff(2, p * 1.1, variant), 1.0), (0.26, _nose_pop(p), 0.5))
    if name == 'kick':            # lying on her back, poked in the tummy: two little kicks and a 「mi!」
        return _mix((0, _thumps(p), 1.0), (0.3, _syllable('m', 'i', 4, 3, 'excited'), 0.8))
    if name == 'swat':
        return _swat(p, variant)
    if name == 'hug':             # held still under the pointer: a closed-mouth 「嗯～」
        return _hum(p, variant)
    if name == 'welcome':         # the pointer back after a long while: a hop and 「a-ya!」
        return _mix((0, _bunny('hop', p), 0.8), (0.05, _syllable('', 'a', 4, 4, 'excited'), 1.0),
                    (0.12, _syllable('y', 'a', 5, 4, 'excited'), 0.9))
    if name == 'shy':             # the pointer creeping up to her face: a small 「i～mi」
        return _mix((0, _syllable('', 'i', 1, 0, 'shy'), 1.0), (0.09, _syllable('m', 'i', 0, 0, 'whisper'), 0.8))
    if name == 'more':            # petting stopped: 「mi?」 — more?
        return _syllable('m', 'i', 3, 4, 'teasing')
    return None


# ---------------------------------------------------------------- the cat
def _cat_voice(seconds, f0_pts, f_pts, rng, *, vibrato=(0.012, 6.0), breath=0.05, attack=0.02, release=0.07,
               am=None, scale=1.0):
    """A kitten's voice: harmonics of a gliding pitch shaped by three moving formants."""
    np = _np()
    from .tour_mascot import _resonance
    n = _n(seconds)
    t = np.arange(n) / RATE
    k = t / seconds
    f0 = _smooth(np.interp(k, [a for a, _ in f0_pts], [b * scale for _, b in f0_pts]), 0.02)
    depth, rate = vibrato
    f0 = f0 * (1 + depth * np.sin(2 * np.pi * rate * t)) * (1 + 0.004 * _wander(rng, n, 20))
    formants = [_smooth(np.interp(k, [a for a, _ in f_pts], [b[i] for _, b in f_pts]), 0.015) for i in range(3)]
    phase = 2 * np.pi * np.cumsum(f0) / RATE
    out = np.zeros(n)
    for h in range(1, int(7500 / np.min(f0)) + 1):
        f = h * f0
        g = _resonance(f, formants[0], 110) * _resonance(f, formants[1], 160) * _resonance(f, formants[2], 220)
        out += g / (1 + (f / 3400) ** 2) / h ** 1.1 * np.sin(h * phase + rng.uniform(0, .3))
    out = _norm(out)
    if am:
        rate, depth, until = am
        dk = depth * np.clip((until - k) / 0.12, 0, 1)
        out *= (1 - dk) + dk * (0.5 + 0.5 * np.sin(2 * np.pi * rate * t)) ** 2
    out += breath * _norm(_band(rng.standard_normal(n), [(2600, 1600, 1.0)]))
    return out * _env_ar(n, attack, release)


_I = (360, 2300, 3100)
_A = (850, 1750, 2900)
_M = (300, 1300, 2700)


def _mew(rng, p=1.0):
    return _cat_voice(0.30, [(0, 720), (0.35, 980), (1, 780)], [(0, _M), (0.12, _I), (0.5, _A), (1, (800, 1600, 2800))],
                      rng, scale=p)


def _nya(rng, p=1.0, seconds=0.25):
    return _cat_voice(seconds, [(0, 760), (0.4, 930), (1, 840)],
                      [(0, (280, 1700, 2700)), (0.22, (780, 1650, 2800)), (1, (820, 1500, 2700))], rng, scale=p)


def _mya(rng, p=1.0):
    return _cat_voice(0.17, [(0, 950), (0.3, 1200), (1, 1050)], [(0, _M), (0.25, _A), (1, _A)], rng, attack=0.008, scale=p)


def _mrrp(rng, p=1.0):
    return _cat_voice(0.26, [(0, 430), (0.7, 560), (1, 740)],
                      [(0, (450, 1300, 2600)), (0.7, (560, 1500, 2700)), (1, (680, 1750, 2800))],
                      rng, am=(28, 0.75, 0.78), vibrato=(0, 1), scale=p)


def _chirp(rng, p=1.0):
    return _cat_voice(0.16, [(0, 620), (0.6, 820), (1, 1080)], [(0, (450, 1500, 2700)), (1, (700, 1900, 2900))],
                      rng, am=(32, 0.7, 0.7), vibrato=(0, 1), attack=0.01, scale=p)


def _hnn(rng, p=1.0):
    np = _np()
    n = _n(0.06)
    puff = _norm(_band(rng.standard_normal(n), [(1800, 1400, 1.0)])) * np.hanning(n)
    voice = _cat_voice(0.15, [(0, 640), (1, 560)], [(0, (260, 1100, 2500)), (1, (300, 1200, 2600))], rng, scale=p,
                       release=0.05)
    return _mix((0, puff, 0.35), (0.035, voice, 1.0))


def _hum(p: float, seed: int, seconds: float = 0.36):
    """A closed-mouth 「嗯～」."""
    np = _np()
    return _cat_voice(seconds, [(0, 560), (0.6, 610), (1, 600)], [(0, (250, 1000, 2500)), (1, (260, 1050, 2550))],
                      np.random.default_rng(seed), scale=p, vibrato=(0.01, 5.0), attack=0.04, release=0.12, breath=0.03)


def _cat(name: str, version: int, p: float, variant: int):
    np = _np()
    rng = np.random.default_rng(1000 + variant * 7 + version)
    if name == 'pounce':
        return _mix((0, _nya(rng, 1.25 * p, 0.2), 1.0), (0.03, _bunny('leap', p * 1.1), 0.45))
    if name == 'grab':
        return (_mya(rng, p), _mrrp(rng, 1.25 * p), _nya(rng, 1.25 * p, 0.2))[version]
    if name == 'giggle':
        return (_chirp(rng, 1.1 * p),
                _mix((0, _nya(rng, 1.2 * p, 0.18), 1.0), (0.15, _nya(rng, 1.05 * p, 0.18), 0.8)),
                _mix((0, _mrrp(rng, 1.2 * p), 1.0), (0.22, _mya(rng, p), 0.8), (0.36, _mya(rng, 0.92 * p), 0.6)))[version]
    if name == 'cheer':
        if version == 0:
            return _mix((0, _nya(rng, 1.15 * p, 0.36), 1.0), (0.1, _bunny('sparkle', p), 0.35))
        return _mix((0, _chirp(rng, p), 1.0), (0.17, _mew(rng, 1.1 * p), 0.9))
    if name == 'pat':
        if version == 0:
            return _mew(rng, 0.92 * p)
        if version == 1:
            return _mrrp(rng, p)
        return _rolls('cat', 0.6, (7.6, 6.0), rng, scale=p)      # one short breath of her purr
    if name == 'hmph':
        return _hnn(rng, (1.0, 1.12)[version] * p)
    if name == 'yawn':            # a sleepy little 「mya～a」
        return 0.6 * _cat_voice(0.42, [(0, 620), (0.3, 700), (1, 560)], [(0, _M), (0.3, _A), (1, (780, 1500, 2700))],
                                rng, scale=p, attack=0.05, release=0.15)
    if name == 'land':
        if version == 0:
            return _mix((0, _bunny('land', 0.9 * p), 1.0), (0.06, _chirp(rng, 0.9 * p), 0.35))
        return _bunny('land', 0.85 * p)
    if name == 'kick':
        return _mix((0, _thumps(p), 1.0), (0.3, _chirp(rng, 1.1 * p), 0.8))
    if name == 'hug':
        return 0.85 * _mew(rng, 0.85 * p)
    if name == 'welcome':
        return _mix((0, _chirp(rng, 1.05 * p), 1.0), (0.17, _mew(rng, 1.05 * p), 0.9))
    if name == 'shy':
        return 0.7 * _mew(rng, 0.9 * p)
    if name == 'more':
        return _mrrp(rng, 1.1 * p)
    raise KeyError(name)


# ---------------------------------------------------------------- the quiet style (no voice)
def _q_pat(rng, p=1.0):
    np = _np()
    thump = _glide(200 * p, 150 * p, 0.08)
    thump = thump * _env_ar(len(thump), 0.003, 0.05)
    n = _n(0.12)
    air = _norm(_band(rng.standard_normal(n), [(800 * p, 500, 1.0)])) * np.hanning(n)
    return _mix((0, thump, 1.0), (0.005, air, 0.35))


def _q_swish(rng, seconds=0.14, centre=2600.0):
    np = _np()
    n = _n(seconds)
    return _norm(_band(rng.standard_normal(n), [(centre, 1500, 1.0)])) * np.sin(np.pi * np.arange(n) / n) ** 2


def _q_grab(rng, p=1.0):
    return _mix((0, _q_swish(rng, 0.13, 2600 * p), 0.6), (0.06, _q_pat(rng, 1.1 * p), 0.8))


def _q_cheer(rng, p=1.0, seed=0):
    return _mix((0, _bells([(0, 1.0, 0.6)], base=2093 * p, decay=0.18, seconds=0.45, seed=seed), 1.0),
                (0, _q_swish(rng, 0.2, 3200), 0.25))


def _q_hmph(rng, p=1.0):
    np = _np()
    n = _n(0.18)
    air = _norm(_band(rng.standard_normal(n), [(500 * p, 300, 1.0)])) * np.hanning(n)
    s = _glide(300 * p, 200 * p, 0.12)
    return _mix((0, air, 0.7), (0.01, s * _env_ar(len(s), 0.005, 0.06), 0.5))


def _q_taps(rng, count: int, p=1.0):
    return _mix(*[(index * rng.uniform(0.07, 0.11), 0.6 * _bunny('knock', p * (1.0 + 0.08 * index)), 1.0 - 0.15 * index)
                  for index in range(count)])


def _quiet(name: str, version: int, p: float, variant: int):
    np = _np()
    rng = np.random.default_rng(2000 + variant * 7 + version)
    if name == 'pounce':
        return 0.6 * _bunny('leap', p)
    if name == 'grab':
        return _q_grab(rng, (1.0, 1.1, 0.9)[version] * p)
    if name == 'giggle':
        return 0.65 * _q_taps(rng, version + 1, p)
    if name == 'cheer':
        return _q_cheer(rng, (1.0, 1.19)[version] * p, seed=variant)
    if name == 'pat':
        return _q_pat(rng, (1.0, 1.12, 0.9)[version] * p)
    if name == 'hmph':
        return _q_hmph(rng, (1.0, 1.15)[version] * p)
    if name == 'yawn':
        return _bunny('puff', 0.9 * p)
    if name == 'land':
        return _bunny('land', (0.85, 0.95)[version] * p)
    if name == 'kick':
        return _thumps(p)
    if name == 'hug':
        return _q_pat(rng, 0.9 * p)
    if name == 'welcome':
        return _q_cheer(rng, p, seed=variant)
    if name == 'shy':
        return _q_swish(rng, 0.18, 1800 * p)
    if name == 'more':
        return 0.6 * _bunny('knock', 1.1 * p)
    raise KeyError(name)


# ---------------------------------------------------------------- the purr
# (the rolling out-breath s, a rest s, the sip of air s, a rest s) per purr, and its rolls a second (first, last)
BREATHS = {'purr': (0.92, 0.10, 0.36, 0.07), 'purr_deep': (1.03, 0.11, 0.40, 0.07),
           'purr_sleepy': (1.24, 0.14, 0.49, 0.07)}
_ROLL_RATES = {'purr': (7.6, 5.4), 'purr_deep': (7.1, 5.0), 'purr_sleepy': (6.2, 4.4)}
_PURR_STYLES = {
    # pitch: of the purr and of the snore (Hz); closed, opened: the mouth between two rolls and in the middle
    # of one (formants, Hz). No pitch: air alone, for the style without a voice.
    'bunny': dict(pitch=(365.0, 340.0), closed=(600, 1170, 3450), opened=(705, 1500, 3600)),
    'cat': dict(pitch=(345.0, 325.0), closed=(620, 1320, 3500), opened=(800, 1750, 3700)),
    'quiet': dict(pitch=None),
}


def breath_seconds(name: str, style: str, variant: int) -> float:
    """How long one breath of purr ``name`` lasts (exactly the length ``synthesize`` makes)."""
    return sum(_n(part) for part in BREATHS[name]) / RATE


def _rolls(style, seconds, rate, rng, *, snore=False, scale=1.0):
    """One out-breath of 「噜噜噜」: round bumps, ``rate`` = (first, last) a second, each opening quicker than it
    closes and nearly shut before the next, no two alike, all of it sinking and fading like a sigh."""
    np = _np()
    from .tour_mascot import _resonance
    p = _PURR_STYLES[style]
    n = _n(seconds)
    k = np.arange(n) / n
    level, where, floor, at = np.zeros(n), np.zeros(n), 0.10 if snore else 0.06, 0
    while at < n:
        now = rate[0] + (rate[1] - rate[0]) * at / n
        size = int(RATE / now * np.clip(1 + 0.2 * rng.standard_normal(), 0.72, 1.5))
        if n - at < 1.45 * size:                     # the last one takes what is left
            size = n - at
        one = np.arange(size) / size
        level[at:at + size] = floor + (1 - floor) * np.sin(np.pi * one ** 0.72) ** 1.5 * rng.uniform(0.72, 1.0)
        where[at:at + size] = one
        at += size
    level = _smooth(level, 0.006)
    fall = 0.85 if snore else 0.7
    sigh = (np.sin(np.pi / 2 * np.clip(k / 0.12, 0, 1)) ** 2 * np.sin(np.pi / 2 * np.clip((1 - k) / fall, 0, 1)) ** 1.1)
    air = _norm(_band(rng.standard_normal(n), [(1700, 900, 1.0)]))
    if p['pitch'] is None:
        return 0.5 * air * level * sigh
    f0 = p['pitch'][snore] * scale * rng.uniform(0.985, 1.015) * (1 - (0.10 if snore else 0.07) * k)
    f0 = _smooth(f0 * (1 + 0.035 * (0.5 - where)) * (1 + 0.010 * _wander(rng, n, 5)), 0.018)
    phase = 2 * np.pi * np.cumsum(f0) / RATE
    f1, f2, f3 = (a + (b - a) * level for a, b in zip(p['closed'], p['opened']))
    voice = np.zeros(n)
    for h in range(1, int(4500 / np.min(f0)) + 1):
        f = h * f0
        gain = _resonance(f, f1, 260) * _resonance(f, f2, 280) * _resonance(f, f3, 400)
        voice += gain / (1 + (f / (1200 if snore else 1500)) ** 2) / h * np.sin(h * phase)
    return (_norm(voice) + (0.16 if snore else 0.10) * air) * level * sigh


def _sip(seconds, rng):
    """Her in-breath: a little air through the nose, no tone in it."""
    np = _np()
    n = _n(seconds)
    air = _norm(_band(rng.standard_normal(n), [(1900, 800, 1.0), (3000, 900, 0.3)]))
    return air * np.sin(np.pi * (np.arange(n) / n) ** 1.3) ** 1.5


def _purr(style: str, name: str, variant: int):
    np = _np()
    rng = np.random.default_rng(3000 + 31 * variant + STYLES.index(style) * 7 + PURRS.index(name))
    out, rest, sip, end = BREATHS[name]
    return np.concatenate([_rolls(style, out, _ROLL_RATES[name], rng), np.zeros(_n(rest)),
                           0.05 * _sip(sip, rng), np.zeros(_n(end))])


def _snore(style: str, variant: int):
    """Dozing: a sip of air, then the purr's rolls, slower and lower."""
    np = _np()
    rng = np.random.default_rng(3500 + 31 * variant + STYLES.index(style) * 7)
    return np.concatenate([0.08 * _sip(0.62, rng), np.zeros(_n(0.06)),
                           _rolls(style, 1.15, (5.4, 3.8), rng, snore=True)])


# ---------------------------------------------------------------- one sound
def shape(name: str, style: str = DEFAULT_STYLE, variant: int = 0, pitch: float = 1.0):
    """The float mono signal of ``name`` in ``style`` (unnormalised; the quiet style's borrowed bunny
    sounds come back at the bunny's level — ``loudness`` makes them quieter)."""
    if name not in NAMES:
        raise KeyError(name)
    if style not in STYLES:
        style = DEFAULT_STYLE
    variant %= VARIANTS
    p = _PITCH[variant] * float(pitch)
    if not own(name, style):
        style = 'bunny'
    if name in PURRS:
        return _purr(style, name, variant)
    if name == 'snore':
        return _snore(style, variant)
    version = variant % versions(name, style)
    if style == 'cat':
        return _cat(name, version, p, variant)
    if style == 'quiet':
        return _quiet(name, version, p, variant)
    made = _bunny_new(name, version, p, variant)
    return made if made is not None else _bunny(name, p)


def loudness(name: str, style: str) -> float:
    loud = _LOUDNESS.get(name, 1.0)
    if style != 'quiet':
        return loud
    # bare air sounds louder than a low voice that measures the same
    return loud * QUIET_LOUDNESS * (0.65 if name in PURRS or name == 'snore' else 1.0)


def synthesize_mono(name: str, style: str = DEFAULT_STYLE, variant: int = 0, pitch: float = 1.0):
    """Sound ``name`` as normalised float mono samples (None without numpy)."""
    try:
        _np()
    except Exception:  # noqa: BLE001 - no numpy: silent
        return None
    if style not in STYLES:
        style = DEFAULT_STYLE
    mono = _level(shape(name, style, variant, pitch), loudness(name, style))
    return mono * STEP_AND_PART_GAIN if name in STEPS_AND_PARTS else mono


def to_pcm(mono, *, stereo: bool = True) -> bytes:
    np = _np()
    samples = (np.clip(mono, -0.95, 0.95) * 32767).astype('<i2')
    return (np.repeat(samples, 2) if stereo else samples).tobytes()


__all__ = ['BREATHS', 'DEFAULT_STYLE', 'NAMES', 'PURRS', 'RATE', 'STEPS_AND_PARTS', 'STEP_AND_PART_GAIN', 'STYLES',
           'VARIANTS', 'breath_seconds', 'loudness',
           'own', 'shape', 'synthesize_mono', 'to_pcm', 'versions']
