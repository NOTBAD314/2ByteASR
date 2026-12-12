"""How large the source monitor shows its picture or waveform, and what the user chose (2026-12-10).

User, 12-10: the preview took a little too much of the panel by default; let the picture or the
waveform be made taller / shorter and wider / narrower. A picture keeps its shape, so one number
(its height) says its size; a waveform has a height and a width of its own. What the user drags is
kept in the Studio preferences of the settings file, under one new key::

    "studio_preferences": {"source_monitor_view": {"video": {"height": 210},
                                                   "audio": {"height": 180, "width": 300}}}

A kind that is missing (never dragged, or reset with a double-click) takes the default: the picture
at most ``SHARE`` of the monitor's height and never wider than the panel, the waveform
``AUDIO_HEIGHT`` high and as wide as the panel.
"""
from __future__ import annotations

import json

KEY = 'source_monitor_view'
SHARE = .42             # the default picture / waveform takes at most this share of the monitor's height
AUDIO_HEIGHT = 150
MIN_HEIGHT = 72
MIN_WIDTH = 120
LIMIT = 4000            # larger saved numbers are not sizes anybody chose; they are ignored


def _clean(entry):
    """{'height': int, 'width': int} with only the numbers that make sense."""
    found = {}
    if not isinstance(entry, dict):
        return found
    for name, low in (('height', MIN_HEIGHT), ('width', MIN_WIDTH)):
        value = entry.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and low <= value <= LIMIT:
            found[name] = value
    return found


def sizes_from(preferences) -> dict:
    """{'video': {...}, 'audio': {...}} from the Studio preferences; a kind not chosen is left out."""
    stored = preferences.get(KEY) if isinstance(preferences, dict) else None
    if not isinstance(stored, dict):
        return {}
    return {kind: entry for kind in ('video', 'audio') if (entry := _clean(stored.get(kind)))}


def saved_sizes() -> dict:
    """``sizes_from`` the settings file."""
    from ..projects.studio_project import studio_settings_path
    try:
        payload = json.loads(studio_settings_path().read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    return sizes_from(payload.get('studio_preferences') if isinstance(payload, dict) else None)


def save_size(kind: str, size: dict | None) -> None:
    """Keep ``size`` for ``kind`` ('video' / 'audio'); None forgets it (back to the default)."""
    from ..app.application_settings import _write_settings_json

    def update(payload):
        preferences = payload.get('studio_preferences')
        preferences = dict(preferences) if isinstance(preferences, dict) else {}
        stored = preferences.get(KEY)
        stored = {name: _clean(value) for name, value in stored.items() if name in ('video', 'audio')} \
            if isinstance(stored, dict) else {}
        entry = _clean(size)
        if entry:
            stored[kind] = entry
        else:
            stored.pop(kind, None)
        stored = {name: value for name, value in stored.items() if value}
        if stored:
            preferences[KEY] = stored
        else:
            preferences.pop(KEY, None)
        payload['studio_preferences'] = preferences

    _write_settings_json(update)


def default_height(kind: str, aspect: float, room_width: int, monitor_height: int) -> int:
    """The height shown when the user has not chosen one."""
    cap = max(MIN_HEIGHT, round(SHARE * max(0, monitor_height))) if monitor_height > 0 else 10**6
    if kind == 'audio':
        return min(AUDIO_HEIGHT, cap)
    return max(1, min(round(max(1, room_width) / max(.05, aspect)), cap))


def box(kind: str, aspect: float, room_width: int, room_height: int, chosen: dict | None,
        monitor_height: int) -> tuple[int, int]:
    """(width, height) of the picture or waveform inside a row of ``room_width`` x ``room_height``.

    A picture keeps ``aspect`` and is never wider than the row nor taller than the row or the chosen /
    default height; a waveform is the chosen / default height and the chosen width (else the row's)."""
    chosen = chosen or {}
    room_width, room_height = max(1, int(room_width)), max(1, int(room_height))
    height = chosen.get('height') or default_height(kind, aspect, room_width, monitor_height)
    height = max(1, min(room_height, int(height)))
    if kind == 'audio':
        width = min(room_width, int(chosen.get('width') or room_width))
        return max(1, width), height
    aspect = max(.05, float(aspect))
    width = min(room_width, round(height * aspect))
    height = min(height, round(width / aspect))
    return max(1, width), max(1, height)


def wanted_height(kind: str, aspect: float, room_width: int, chosen: dict | None, monitor_height: int) -> int:
    """The row height the monitor asks its layout for: the box with no limit from the row's height."""
    return box(kind, aspect, room_width, 10**6, chosen, monitor_height)[1]


def resized(kind: str, aspect: float, start: tuple[int, int], dx: float, dy: float, side: int,
            room_width: int) -> dict:
    """The size after a drag from ``start`` (width, height) by ``dx``, ``dy``.

    ``side``: 0 for the grip's middle (height only), -1 / +1 for its left / right end or the box's
    left / right edge (the box stays centred, so the width changes twice as much as the pointer
    moves). A picture keeps its shape: both movements change its height."""
    width, height = start
    grow = 2 * dx * side
    if kind == 'audio':
        size = {'height': max(MIN_HEIGHT, round(height + dy))}
        if side:
            size['width'] = max(MIN_WIDTH, min(int(room_width), round(width + grow)))
        return size
    aspect = max(.05, float(aspect))
    return {'height': max(MIN_HEIGHT, round(height + dy + grow / aspect))}
