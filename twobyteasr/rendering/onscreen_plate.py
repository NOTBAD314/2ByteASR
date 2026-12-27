"""The plate under on-screen text (花字): where it lies, for the ASS file and for the editor's preview."""


def plate_of(transform, play_res_x, play_res_y):
    """(left, top, width, height, '#RRGGBB') in project pixels, or None without a plate.

    2026-12-09 (user): 「背景中位色底板遮盖」. The plate has the size of the words that were in the
    picture (``transform['onscreen_text']['box']``, fractions of the frame, plus a margin), not
    of the cue's own text, so a shorter translation still covers the original."""
    info = transform.get('onscreen_text') if isinstance(transform, dict) else None
    if not isinstance(info, dict) or not info.get('plate_color'):
        return None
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
    from .ass_compiler import _ass_color
    blue, green, red = (_ass_color(str(info['plate_color']), '#000000')[-6:][at:at+2] for at in (0, 2, 4))
    return left, top, width, height, f'#{red}{green}{blue}'


def plates_only(project, cues):
    """The on-screen texts among ``cues`` that another renderer draws over the ASS layer: it knows no plate,
    so the ASS has theirs, without the text."""
    from ..caption_style.bilingual_layout import COMPANION_SUFFIX, is_companion
    size = int(project.render_settings.get('play_res_x', 1920)), int(project.render_settings.get('play_res_y', 1080))
    present = {cue.id for cue in project.cues}
    return [cue for cue in cues if plate_of(cue.transform, *size)
            and not (is_companion(cue.id) and cue.id[:-len(COMPANION_SUFFIX)] in present)]


def paint_plate(painter, snapshot, width, height, *, offset=0., pose=None, drag=None):
    """Draw the plate of a caption, as the ASS file has it, before the caption's own pixels.

    It lies on the words of the picture, so moving, scaling or turning the caption leaves it there. Only what
    moves the caption while it is on screen takes it along: ``pose``, from its keyframes, opacity or parents.
    ``drag`` is what a gesture in the canvas changes. ``offset``: the collision shift of the caption."""
    from dataclasses import replace
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QPainter
    left, top, wide, high, color = snapshot.onscreen_plate
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if pose:
        from .caption_pose import apply_pose
        # Where a gesture ends is the caption's new place, except for what has keyframes: there it is a key.
        placed = {name: value for name, value in (drag or {}).items() if name not in (snapshot.caption_keys or {})}
        rest = replace(snapshot, position_x=placed.get('position_x', snapshot.position_x),
                       position_y=placed.get('position_y', snapshot.position_y),
                       scale_x=placed.get('scale_x', snapshot.scale_x*100)/100,
                       scale_y=placed.get('scale_y', snapshot.scale_y*100)/100,
                       rotation=placed.get('rotation', snapshot.rotation))
        apply_pose(painter, rest, pose, width, height, offset)
    x, y = width/max(1, snapshot.playres_x), height/max(1, snapshot.playres_y)
    painter.fillRect(QRectF(left*x, (top-offset)*y, wide*x, high*y), QColor(color))
    painter.restore()
