"""兔白's little sound effects: hops, landings, being grabbed, the pointer chase, her tools (2026-11-27).

User (2026-11-27): give 兔白's actions cute sound effects — walking, being grabbed, catching the
pointer, mending, and so on; every action should have one.

The sounds are authored with numpy (``bunny_sound_recipes``): short, soft and bright, never piercing,
a little quieter than her babble voice. Her vocal bits ("nya!", "eek", giggles) are her own babble
syllables (``tour_mascot.syllable_pcm``), so they sound like her. She is a keychain
(「一动就叮当响」), so catching the pointer, swinging and spinning ring like little keychain bells.

2026-12-11 (user: the belly rub's 「嘻嘻嘻」 grated; she should purr like a kitten, have more sounds in
more versions, and sound styles to choose): every sound comes in the style picked in the settings
(``bunny_permissions.current_sound_style``: 小兔 / 小猫 / 安静), the common reactions in two or three
versions; the purr (``Purr``) goes breath by breath while she is petted and fades out once she is not.

Sounds go out through her chat's ``MascotVoice`` (one audio output for voice and effects) and
use their own gain and mute setting under the chat's master speaker switch. Without an audio device,
under the offscreen platform (tests, audits) or without numpy, nothing plays and nothing fails.

The shipped bank (``assets/mascot/bunny/sounds.pcm.zip``, built by ``scripts/build_bunny_sound_bank.py``)
holds each style's own sounds as mono PCM made from the recipes; other pitches, and installations
missing the bank, use the recipes directly.
"""
from __future__ import annotations

import random
import time
from functools import lru_cache

from .bunny_sound_recipes import (DEFAULT_STYLE, GAIN, NAMES, PURRS, QUIET_LOUDNESS, RATE, STEP_AND_PART_GAIN,
                                  STEPS_AND_PARTS, STYLES, VARIANTS, breath_seconds, own, synthesize_mono, to_pcm)

DEFAULT_GAP_S = 0.06
WARM_AFTER_S = 6.0                # after the start's busy seconds (startup holds the GIL)
WARM_OUTPUT_AFTER_S = 3.0         # her audio process, started while she is quiet (not on her first sound)
GAPS = {'hop': 0.085, 'bonk': 0.16, 'snore': 2.5, 'catch': 0.4, 'grab': 0.25, 'whee': 0.5,
        'giggle': 0.6, 'page': 0.25, 'swing': 0.35, 'sparkle': 0.3, 'spin': 0.4, 'dizzy': 1.5,
        'sniff': 0.6, 'kick': 0.3, 'swat': 0.12, 'hug': 1.0, 'welcome': 2.0, 'shy': 1.0, 'more': 1.2}
# A move of hers (bunny_moves.MOVES) and the sound it starts with (BunnyMascot.play).
MOVE_SOUNDS = {
    'cheer': 'cheer', 'dance': 'cheer', 'spin': 'spin', 'dizzy': 'dizzy', 'tumble': 'bonk',
    'tickle': 'giggle', 'blow': 'puff', 'lean_nap': 'snore', 'curl_nap': 'snore', 'doze': 'snore',
    'flick': 'pop', 'heart_hands': 'sparkle', 'beam': 'sparkle', 'wake': 'pop', 'pout': 'hmph',
    'turn_away': 'hmph', 'shy': 'shy', 'push': 'tap', 'heave': 'tap', 'sit': 'plop', 'read': 'page',
    'wave': 'pat', 'ears_up': 'pip', 'yawn': 'yawn', 'wipe_brow': 'puff', 'glint': 'sparkle',
    # 2026-12-08: nuzzling the pointer, rolling onto her back and up again. 2026-12-11: rolling on her
    # back is quiet (her purr and her kicks speak for her; it used to start with a giggle each time).
    'nuzzle': 'pat', 'roll_over': 'plop', 'roll_up': 'hop',
    # 2026-12-11: the new pointer games
    'belly_kick': 'kick', 'belly_peek': 'more', 'sniff': 'sniff', 'hug': 'hug', 'twirl': 'spin',
}
PURR_CHANNEL = 'purr'


def part_volume(name: str) -> float:
    """The volume ``name`` plays at while she walks or handles a button or card: the sounds that only do
    that are already made quieter (``STEPS_AND_PARTS``), the shared ones (bells, a bump) are turned down here."""
    return 1.0 if name in STEPS_AND_PARTS else STEP_AND_PART_GAIN


# ---------------------------------------------------------------- making and loading
def _synthesize(name: str, variant: int = 0, pitch: float = 1.0, style: str = DEFAULT_STYLE) -> bytes:
    """Sound ``name`` as 48 kHz stereo int16 PCM (b'' without numpy). ``variant`` picks one of a sound's
    versions and pitches; ``pitch`` scales it further (a domino row rises step by step). A sound a style
    borrows is the bunny's (the quiet style's QUIET_LOUDNESS as loud)."""
    if style not in STYLES:
        style = DEFAULT_STYLE
    if not own(name, style):
        pcm = _synthesize(name, variant, pitch, DEFAULT_STYLE)
        return _scaled(pcm, QUIET_LOUDNESS) if style == 'quiet' and pcm else pcm
    mono = synthesize_mono(name, style, variant % VARIANTS, pitch)
    return to_pcm(mono) if mono is not None and len(mono) else b''


@lru_cache(maxsize=1)
def _bank_path():
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets' / 'mascot' / 'bunny' / 'sounds.pcm.zip'


def bank_key(name: str, style: str, variant: int, pitch_key: int = 1000) -> str:
    return f'{style}/{name}/{variant % VARIANTS}-{pitch_key}'


def _stereo(mono: bytes) -> bytes:
    import numpy as np
    return np.repeat(np.frombuffer(mono, '<i2'), 2).tobytes()


@lru_cache(maxsize=512)
def sound_pcm(name: str, variant: int = 0, pitch: float = 1.0, style: str = DEFAULT_STYLE) -> bytes:
    """One authored sound as stereo PCM: from the bank when it holds it, else made now."""
    from zipfile import BadZipFile, ZipFile
    if style not in STYLES:
        style = DEFAULT_STYLE
    variant %= VARIANTS
    if not own(name, style):
        pcm = sound_pcm(name, variant, pitch, DEFAULT_STYLE)
        return _scaled(pcm, QUIET_LOUDNESS) if style == 'quiet' and pcm else pcm
    pitch_key = round(float(pitch) * 1000)
    if pitch_key / 1000 == pitch:
        try:
            with ZipFile(_bank_path()) as bank:
                return _stereo(bank.read(bank_key(name, style, variant, pitch_key)))
        except (FileNotFoundError, KeyError, BadZipFile):
            pass
    return _synthesize(name, variant, pitch, style)


# ---------------------------------------------------------------- playing
def _audible(voice):
    return getattr(voice, 'enabled', False) and getattr(voice, 'effects_audible', True)


class BunnySfx:
    """Plays the effects through ``voice`` (a ``tour_mascot.MascotVoice``), rate-limited per name."""

    def __init__(self, voice, *, warm: bool = True):
        self.voice = voice
        self.fixed_style = None            # a style to use instead of the setting (tests, auditions)
        self._last: dict[str, float] = {}
        self._rng = random.Random()
        self.purr = Purr(self)
        if warm and _audible(voice) and not hasattr(voice, 'play_effect') and not _bank_path().is_file():
            import threading
            timer = threading.Timer(WARM_AFTER_S, warm_up)
            timer.daemon = True
            timer.start()
        if warm and hasattr(voice, 'warm_up'):
            self._warm_output_later(WARM_OUTPUT_AFTER_S)

    @property
    def style(self) -> str:
        if self.fixed_style in STYLES:
            return self.fixed_style
        from . import bunny_permissions
        return bunny_permissions.current_sound_style()

    def _warm_output_later(self, seconds: float, tries: int = 6) -> None:
        """2026-12-08 (measured: the first sound of a session — often the "bonk" as a throw hits an
        edge — started her audio process in that frame, 12–30 ms): start it once she is quiet a few
        seconds after she appears, never in the middle of a motion (frame_clock.motion_active)."""
        from PySide6.QtCore import QTimer

        def warm():
            voice = self.voice
            try:
                if voice is None or not _audible(voice):
                    return
                from ..design.frame_clock import motion_active
                if motion_active() and tries > 1:
                    self._warm_output_later(2.0, tries - 1)
                    return
                voice.warm_up()
            except RuntimeError:                   # her chat (and its voice) closed meanwhile
                pass
        QTimer.singleShot(round(seconds * 1000), warm)

    def play(self, name: str, *, volume: float = 1.0, pitch: float = 1.0, variant: int | None = None,
             channel: str = '', paced: bool = True) -> bool:
        """Sound ``name`` (False when muted, unknown, or the same sound played too recently — ``paced``
        False skips that check for a caller that paces itself, such as ``Purr``)."""
        voice = self.voice
        if voice is None or not _audible(voice) or name not in NAMES:
            return False
        now = time.perf_counter()
        if paced and now - self._last.get(name, -9.0) < GAPS.get(name, DEFAULT_GAP_S):
            return False
        self._last[name] = now
        try:
            chosen = self._rng.randrange(VARIANTS) if variant is None else int(variant) % VARIANTS
            tuned, style = round(float(pitch), 3), self.style
            if hasattr(voice, 'play_effect'):
                return bool(voice.play_effect(name, chosen, tuned, volume, style, channel))
            pcm = sound_pcm(name, chosen, tuned, style)
            if not pcm:
                return False
            if volume != 1.0:
                pcm = _scaled(pcm, volume)
            return bool(voice.play_pcm(pcm))
        except Exception:  # noqa: BLE001 - a missing sound never breaks her
            return False

    def move(self, move_name: str) -> bool:
        """The sound a move of hers starts with (``MOVE_SOUNDS``), if it has one."""
        name = MOVE_SOUNDS.get(move_name)
        if not name:
            return False
        # she only tumbles off a button or card she was pushing or pulling
        return self.play(name, volume=part_volume(name) if move_name == 'tumble' else 1.0)

    def fade(self, channel: str = PURR_CHANNEL, seconds: float = 0.5) -> bool:
        """What is still to come on ``channel`` fades out over ``seconds`` (other sounds go on)."""
        fade = getattr(self.voice, 'fade_channel', None)
        if fade is None:
            return False
        try:
            return bool(fade(channel, seconds))
        except Exception:  # noqa: BLE001
            return False


class Purr:
    """2026-12-11 (user: petting her should sound like a kitten's purr, not a triplet): a purr that goes
    on while it is kept, one breath after another (each one her soft rolls, then a sip of air; they overlap
    a hair). Kept for DEEP_AFTER_S it deepens, after SLEEPY_AFTER_S it gets slow and sleepy. Not kept for KEEP_S it
    fades out over FADE_S. ``strength`` (how fast the hand moves) sets each breath's loudness. Kept again
    within RESUME_S of fading (a pause between strokes), it picks up where it was (deep stays deep).

    Callers only ``keep()`` it while the pointer strokes her (every frame or pointer move) and may
    ``stop()`` it; its own timer notices when nobody keeps it."""

    KEEP_S = 0.35
    FADE_S = 0.5
    OVERLAP_S = 0.04
    DEEP_AFTER_S = 4.0
    SLEEPY_AFTER_S = 8.0
    RESUME_S = 2.0
    TICK_MS = 50

    def __init__(self, sfx, clock=time.perf_counter):
        self.sfx = sfx
        self.clock = clock
        self.since = None                  # when this purr began
        self.kept_at = -1e9
        self.next_at = 0.0
        self.strength = 1.0
        self.sleepy = True
        self.last = ''                     # the last breath sent: (name, variant) as 'name/variant'
        self.stopped = None                # (when it faded, how long it had purred) for a resume
        self._timer = None
        self._rng = random.Random()

    @property
    def active(self) -> bool:
        return self.since is not None

    def keep(self, strength: float = 1.0, *, sleepy: bool = True) -> bool:
        """Purr on (start if quiet). True when a breath is sounding or was just sent."""
        voice = getattr(self.sfx, 'voice', None)
        if voice is None or not _audible(voice):
            self.since = None
            return False
        now = self.clock()
        if self.since is None:
            stopped, self.stopped = self.stopped, None
            if stopped is not None and now - stopped[0] <= self.RESUME_S:
                self.since, self.next_at = now - stopped[1], now      # a pause between strokes: go on
            else:
                self.since, self.next_at = now, now
        self.kept_at = now
        self.strength = max(0.3, min(1.0, float(strength)))
        self.sleepy = sleepy
        self._run_timer()
        self._pump(now)
        return True

    def kind(self, now: float | None = None) -> str:
        age = (self.clock() if now is None else now) - (self.since if self.since is not None else 0.0)
        if self.sleepy and age >= self.SLEEPY_AFTER_S:
            return 'purr_sleepy'
        return 'purr_deep' if age >= self.DEEP_AFTER_S else 'purr'

    def _variant(self, name: str) -> int:
        """Any breath but the one just heard."""
        return self._rng.choice([v for v in range(VARIANTS) if f'{name}/{v}' != self.last])

    def _pump(self, now: float) -> None:
        if now < self.next_at - self.OVERLAP_S:
            return
        name = self.kind(now)
        variant = self._variant(name)
        self.sfx.play(name, volume=self.strength, variant=variant, channel=PURR_CHANNEL, paced=False)
        seconds = breath_seconds(name, self.sfx.style, variant)
        self.next_at = now + seconds - self.OVERLAP_S + self._rng.uniform(0.0, 0.04)
        self.last = f'{name}/{variant}'

    def tick(self) -> None:
        if self.since is None or not _audible(self.sfx.voice):
            self.since = None
            self._stop_timer()
            return
        now = self.clock()
        if now - self.kept_at > self.KEEP_S:
            self.stop()
            return
        self._pump(now)

    def stop(self, fade: float | None = None) -> None:
        if self.since is None:
            return
        now = self.clock()
        self.stopped = (now, now - self.since)
        self.since = None
        self._stop_timer()
        self.sfx.fade(PURR_CHANNEL, self.FADE_S if fade is None else fade)

    def _run_timer(self) -> None:
        from PySide6.QtCore import QCoreApplication, QTimer
        if QCoreApplication.instance() is None:
            return                         # (tests without Qt drive tick() themselves)
        if self._timer is None:
            self._timer = QTimer()
            self._timer.setInterval(self.TICK_MS)
            self._timer.timeout.connect(self.tick)
        if not self._timer.isActive():
            self._timer.start()

    def _stop_timer(self) -> None:
        if self._timer is not None:
            try:
                self._timer.stop()
            except RuntimeError:
                self._timer = None


def warm_up() -> None:
    """Make the bunny's sounds now (a background thread; numpy's FFTs let the GUI run)."""
    try:
        for variant in range(VARIANTS):
            for name in NAMES:
                if name not in PURRS:
                    sound_pcm(name, variant, 1.0)
                time.sleep(0.002)               # leave the GIL to the window between sounds
    except Exception:  # noqa: BLE001 - made on first use instead
        pass


def _scaled(pcm: bytes, volume: float) -> bytes:
    import numpy as np
    data = np.frombuffer(pcm, '<i2').astype(np.float64) * max(0.0, min(1.5, float(volume)))
    return np.clip(data, -32767, 32767).astype('<i2').tobytes()


def play(owner, name: str, **options) -> bool:
    """``owner.sfx.play(name)`` when ``owner`` (her chat, mascot, puck or errands) has one; never raises."""
    sfx = getattr(owner, 'sfx', None)
    if sfx is None:
        return False
    try:
        return sfx.play(name, **options)
    except Exception:  # noqa: BLE001
        return False


def purr(owner, strength: float = 1.0, **options) -> bool:
    """Keep ``owner``'s purr going (``Purr.keep``); never raises."""
    sfx = getattr(owner, 'sfx', None)
    try:
        return bool(sfx.purr.keep(strength, **options)) if sfx is not None else False
    except Exception:  # noqa: BLE001
        return False


def stop_purr(owner, fade: float | None = None) -> None:
    sfx = getattr(owner, 'sfx', None)
    try:
        if sfx is not None:
            sfx.purr.stop(fade)
    except Exception:  # noqa: BLE001
        pass


__all__ = ['BunnySfx', 'GAIN', 'GAPS', 'MOVE_SOUNDS', 'NAMES', 'PURR_CHANNEL', 'Purr', 'RATE', 'STYLES', 'VARIANTS',
           'bank_key', 'part_volume', 'play', 'purr', 'sound_pcm', 'stop_purr', 'warm_up']
