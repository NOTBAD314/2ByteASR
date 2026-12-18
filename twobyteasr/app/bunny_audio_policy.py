"""Rabbit-only mixer. Keep the old speaker button as a reversible master switch."""
from __future__ import annotations

from weakref import WeakSet

from . import onboarding

_voices = WeakSet()
_DEFAULTS = dict(mute_effects=False, mute_voice=False, effects_volume=100, voice_volume=100)


def _normalized(values, previous):
    result = previous.copy()
    if not isinstance(values, dict):
        return result
    for name, value in values.items():
        if name in ('mute_voice', 'mute_effects') and isinstance(value, bool):
            result[name] = value
        elif name in ('voice_volume', 'effects_volume'):
            try:
                result[name] = min(100, max(0, int(value)))
            except (ValueError, TypeError, OverflowError):
                pass
    return result


def _read(state):
    values = _normalized(state.get('bunny_audio'), _DEFAULTS)
    if not state.get('mascot_voice', True):
        values.update(mute_voice=True, mute_effects=True)
    return values


def load() -> dict:
    return _read(onboarding.load_state())


def subscribe(voice):
    _voices.add(voice)


def _publish(state):
    from shiboken6 import isValid
    onboarding.save_state(state)
    values = _read(state)
    for voice in tuple(_voices):
        if isValid(voice):
            voice.apply_levels(values)
    return values


def save(values: dict) -> dict:
    state = onboarding.load_state()
    current = _normalized(values, _read(state))
    state.update(bunny_audio=current, mascot_voice=not (current['mute_voice'] and current['mute_effects']))
    return _publish(state)


def master(on: bool):
    state = onboarding.load_state()
    stored = _normalized(state.get('bunny_audio'), _DEFAULTS)
    if on and stored['mute_effects'] and stored['mute_voice']:
        stored.update(mute_effects=False, mute_voice=False)
    state.update(mascot_voice=bool(on), bunny_audio=stored)
    return _publish(state)
