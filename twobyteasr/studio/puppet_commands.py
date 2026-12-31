"""Undoable puppet binding of a video clip (``clip.effects['puppet']``, see puppet/clip_binding.py)."""
from __future__ import annotations

import copy

from PySide6.QtGui import QUndoCommand

from ..puppet.clip_binding import KEY, binding
from ..timeline.studio_media_pool import primary_video_track_id
from .video_keyframe_editor import property_command

# Said when what an AI had made for later would cover or change what the user locked (``timeline/ai_review``).
LOCKED = '那里有你锁住的地方，没有写进去。先在「AI 剪辑」窗口的「改了什么」里解锁，再做一次'


def set_puppet_command(project, track_id: str, clip_id: str, value: dict | None, label: str) -> QUndoCommand:
    """One undo step named ``label``: ``clip.effects['puppet'] = value``, or the key taken away when None.

    A clip of the main picture takes none: the player shows that film itself, past the engine's pictures.
    The lowest track of an opened nest is no such film (``nested_sequences.subproject``)."""
    if value is not None and binding({KEY: value}) is None:
        raise ValueError(f'木偶绑定必须有 id 和 64 位十六进制的 doc（现在是 {value!r}）')
    if (value is not None and track_id == primary_video_track_id(project)
            and 'nestedEditor' not in (project.studio_state or {})):
        raise ValueError('主画面轨道上的片段不能绑定木偶')
    clip = next((clip for track in project.video_tracks if track.id == track_id
                 for clip in track.clips if clip.id == clip_id), None)
    before = (clip.effects or {}).get(KEY) if clip is not None else None
    return property_command(project, track_id, clip_id, KEY, before, copy.deepcopy(value), label)
