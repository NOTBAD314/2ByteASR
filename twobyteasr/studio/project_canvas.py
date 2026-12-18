"""The picture size the whole project is seen in: one canvas, whatever lies at the bottom of it.

2026-12-15 (user): hiding or deleting the main track changed the shape of the picture. The monitor
followed the display size of the file the player happened to hold, and the player holds the lowest
visible clip: a portrait green screen made the canvas portrait, and its own unkeyed picture showed
around the keyed one. Parenting, drops, generators and the export already work in the project's
size (``project.media``); the monitor now does too, and a clip of another shape is fitted into it.

``player_size`` is where the player's report arrives. It is used only while the project itself
does not know a size (a file nothing has measured yet).
"""
from __future__ import annotations


def canvas_size(project):
    """(width, height) the project is seen in, or None while nothing says.

    The captions' design canvas takes the same shape when the project opens (projects/caption_canvas.py)."""
    from ..projects.caption_canvas import picture_size
    return picture_size(project)


def refresh(page) -> None:
    """Bring the monitor to the project's canvas; nothing to do when it already has it."""
    size = canvas_size(page.project)
    if size is not None:
        _show(page, size)


def player_size(page, width, height) -> None:
    """The player measured the file it holds (0, 0: it holds none)."""
    size = int(width or 0), int(height or 0)
    page._player_picture_size = size
    _show(page, canvas_size(page.project) or size)


def player_fills(page) -> bool:
    """Whether the file in the player has the canvas's shape.

    The player writes captions onto its own picture; over a clip of another shape they would be
    squeezed into that clip, so the caption scene draws them on the canvas instead.
    """
    size, canvas = getattr(page, '_player_picture_size', (0, 0)), canvas_size(page.project)
    return canvas is None or min(size) <= 0 or abs(size[0]*canvas[1]/(size[1]*canvas[0]) - 1) < .01


def _show(page, size) -> None:
    overlay = getattr(page, 'position_overlay', None)
    if overlay is not None and (not overlay._video_size_explicit or (overlay.video_width, overlay.video_height) != size):
        overlay.set_video_size(*size)
    fit = getattr(getattr(page, 'video_overlay_host', None), 'set_video_size', None)
    if callable(fit):
        fit(*size)          # keeps its shape for (0, 0) and does nothing when the shape stays
