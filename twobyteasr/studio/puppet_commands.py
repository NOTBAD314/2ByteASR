"""Undoable puppet binding of a video clip (``clip.effects['puppet']``, see puppet/clip_binding.py)."""
from __future__ import annotations

import copy

from PySide6.QtGui import QUndoCommand

from ..puppet.clip_binding import KEY, binding
from .video_keyframe_editor import property_command


def set_puppet_command(project, track_id: str, clip_id: str, value: dict | None, label: str) -> QUndoCommand:
    """One undo step named ``label``: ``clip.effects['puppet'] = value``, or the key taken away when None."""
    if value is not None and binding({KEY: value}) is None:
        raise ValueError(f'木偶绑定必须有 id 和 64 位十六进制的 doc（现在是 {value!r}）')
    clip = next((clip for track in project.video_tracks if track.id == track_id
                 for clip in track.clips if clip.id == clip_id), None)
    before = (clip.effects or {}).get(KEY) if clip is not None else None
    return property_command(project, track_id, clip_id, KEY, before, copy.deepcopy(value), label)
