"""Selection boxes on the picture show while paused only (2026-12-09).

User: while a keyframed caption or clip moved during playback, the box drawn
around it stayed where it was when playback started. The boxes are drawn
from the paused picture, so playing now takes them away and pausing brings
them back where the caption or clip is now.

The video clip's transform box is handled by ``VideoCompositionScene`` (it
knows when it is playing); this module does the caption position box
(``SubtitlePositionOverlay``), which the page shows on its own.
"""
from __future__ import annotations

HIDDEN_FLAG = "_caption_box_hidden_for_playback"


def playback_state_changed(page, paused: bool) -> None:
    overlay = getattr(page, "position_overlay", None)
    if overlay is None:
        return
    if not paused:
        if overlay.isVisible() and not getattr(overlay, "_dragging", False):
            overlay.hide()
            setattr(page, HIDDEN_FLAG, True)
        return
    if not getattr(page, HIDDEN_FLAG, False):
        return
    setattr(page, HIDDEN_FLAG, False)
    button = getattr(page, "position_edit_button", None)
    if (button is None or not button.isChecked() or not page.isVisible()
            or not getattr(page, "selected_cue_id", "")
            or getattr(page, "export_workspace", None) is not None
            or getattr(page, "_canvas_editor", None) is not None):
        return
    video = getattr(page, "video", None)
    if video is not None:
        overlay.sync_to_video(video)
    overlay.show()
    overlay.raise_()
    sync = getattr(page, "_sync_transform_visual_overlay", None)
    if callable(sync):
        sync()
