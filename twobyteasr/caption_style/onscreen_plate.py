"""The plate under an on-screen-text (花字) caption, for everything that draws captions.

2026-12-09 (user): 「背景中位色底板遮盖」. The plate has the size of the words that were in the picture
(``transform['onscreen_text']['box']``, fractions of the frame, plus a margin), not of the caption's own
text, so a shorter translation still covers the original, and so does a caption that is scaled down.

The ASS compiler writes it (subtitle file, burn-in, the player's own subtitle track) and the painter of the
live preview (``rendering.caption_scene``) paints it, both from ``plate_of``. It stays still while the words
on it move in or out: the words it hides are in the picture all that time.
"""
from __future__ import annotations

from .bilingual_layout import COMPANION_SUFFIX, is_companion

#: Set on a copy of a caption whose words another renderer draws: only the plate is to be written.
PLATE_ONLY = 'plate_only'


def has_plate(cue):
    transform = getattr(cue, 'transform', None)
    info = transform.get('onscreen_text') if isinstance(transform, dict) else None
    return isinstance(info, dict) and bool(info.get('plate_color'))


def plate_of(cue, play_res_x, play_res_y):
    """``(left, top, width, height, colour)`` in project pixels; None without a plate."""
    if not has_plate(cue):
        return None
    info = cue.transform['onscreen_text']
    try:
        x, y, w, h = (float(value) for value in info['box'])
    except (KeyError, TypeError, ValueError):
        return None
    margin = max(4.0, h * play_res_y * .18)
    left, top = max(0.0, x * play_res_x - margin), max(0.0, y * play_res_y - margin)
    width = min(play_res_x - left, w * play_res_x + 2 * margin)
    height = min(play_res_y - top, h * play_res_y + 2 * margin)
    if width <= 0 or height <= 0:
        return None
    return left, top, width, height, str(info['plate_color'])


def under_original(cue_id, plated_ids):
    """Whether this is a translation line whose original line, drawn before it, already has the plate.

    The translation line is a copy of its caption, plate included. A second plate would lie on the words
    of the original line."""
    return is_companion(cue_id) and str(cue_id)[:-len(COMPANION_SUFFIX)] in plated_ids


def plate_only_copies(cues):
    """Copies of the plated captions in ``cues`` that write nothing but their plate."""
    from copy import copy
    copies = []
    for cue in cues:
        if not has_plate(cue):
            continue
        shown = copy(cue)
        shown.effect_id = 'none'
        shown.transform = dict(cue.transform, onscreen_text=dict(cue.transform['onscreen_text'], **{PLATE_ONLY: True}))
        copies.append(shown)
    return copies
