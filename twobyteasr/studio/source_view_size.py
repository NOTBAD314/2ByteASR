"""How large the source monitor shows its picture or waveform, and what the user chose (2026-12-10).

User, 12-10: let the picture or the waveform be made taller / shorter and wider / narrower. A picture
keeps its shape, so one number (its height) says its size; a waveform has a height and a width of its
own. What the user drags is kept in the Studio preferences of the settings file, under one key::

    "studio_preferences": {"source_monitor_view": {"video": {"height": 210, "fill": 1},
                                                   "audio": {"height": 180, "width": 300, "fill": 1}}}

2026-12-17 (user: far too much of the panel stays empty; it should fill by default): a kind that is
missing (never dragged, or reset with a double-click) takes all the room the panel has for it. Sizes
written before that day carry no ``fill`` mark; they were dragged against the old small default, so
they are not read any more (an older version still reads the ones written now).
"""
from __future__ import annotations

import json

KEY = 'source_monitor_view'
MARK = 'fill'           # on sizes chosen since the preview fills the panel by default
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
    return {kind: entry for kind in ('video', 'audio')
            if isinstance(stored.get(kind), dict) and stored[kind].get(MARK) and (entry := _clean(stored[kind]))}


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
        stored = {name: {**entry, MARK: 1} for name, entry in sizes_from(preferences).items()}
        entry = _clean(size)
        if entry:
            stored[kind] = {**entry, MARK: 1}
        else:
            stored.pop(kind, None)
        stored = {name: value for name, value in stored.items() if value}
        if stored:
            preferences[KEY] = stored
        else:
            preferences.pop(KEY, None)
        payload['studio_preferences'] = preferences

    _write_settings_json(update)


def box(kind: str, aspect: float, room_width: int, room_height: int, chosen: dict | None) -> tuple[int, int]:
    """(width, height) of the picture or waveform inside a room of ``room_width`` x ``room_height``.

    By default as large as the room: a picture keeps ``aspect`` (it touches both sides or both ends),
    a waveform takes all of it. A chosen height / width makes it smaller, never larger than the room."""
    chosen = chosen or {}
    room_width, room_height = max(1, int(room_width)), max(1, int(room_height))
    height = max(1, min(room_height, int(chosen.get('height') or room_height)))
    if kind == 'audio':
        width = min(room_width, int(chosen.get('width') or room_width))
        return max(1, width), height
    aspect = max(.05, float(aspect))
    width = min(room_width, round(height * aspect))
    height = min(height, round(width / aspect))
    return max(1, width), max(1, height)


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
