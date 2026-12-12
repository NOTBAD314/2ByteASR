"""Move a clip's anchor without moving its picture (3×3 grid and the ⊕ on the transform pad).

2026-12-04 (keyframe motion tools). The compositor places the anchor point of the
fitted, scaled picture at ``position`` and rotates about it (``layer_geometry``).
Changing the anchor alone would make the picture jump, so the position moves to
where the new anchor point already is on the canvas.

When the position has keyframes, every position key is shifted by the offset at its
own time (with the scale / rotation of that moment), so the picture holds still at
every key. If scale or rotation animate on keys of their own, frames between keys
can drift slightly; ``compensate`` reports that so the UI can say so.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF

from ..playback import layer_crop
from ..playback.video_compositor import layer_geometry
from .video_keyframe_editor import FIELDS, MOTION, sampled_transform

_POSITION = {field.key: field for field in FIELDS if field.key in ('position_x', 'position_y')}


def anchored_position(transform, anchor, canvas, source, effects=None):
    """(position_x, position_y) that keeps the picture still with ``anchor`` as its new anchor."""
    width, height = canvas
    local, matrix = layer_geometry(width, height, {'transform': transform, 'effects': effects}, *source)
    crop = layer_crop.of(effects)
    if crop is not None and crop.zoom:
        local = layer_crop.visible(local, effects)      # the anchor is placed on what fills the canvas
    spot = QPointF(local.left() + float(anchor[0]) * local.width(), local.top() + float(anchor[1]) * local.height())
    held = matrix.map(spot)
    return held.x() / max(1., float(width)), held.y() / max(1., float(height))


def compensate(transform, effects, anchor, canvas, source, playhead_ms=None):
    """New (transform values, position curves or None, drifts) for an anchor change.

    ``transform`` is the stored (base) transform as a dict, ``effects`` the clip effects.
    ``drifts`` is True when animated scale / rotation keys can still move the picture
    between position keys (or, without position keys, away from the playhead).
    """
    anchor = (min(1., max(0., float(anchor[0]))), min(1., max(0., float(anchor[1]))))
    curves = (effects or {}).get(MOTION) or {}
    keyed_position = any(curves.get(key) for key in _POSITION)
    other_keys = {point[0] for key in ('scale_x', 'scale_y', 'rotation') for point in curves.get(key) or ()}
    base = dict(transform)
    # The base pose: at the playhead when only scale / rotation animate (that frame stays exact).
    pose = base
    if not keyed_position and other_keys and playhead_ms is not None:
        pose = sampled_transform(base, effects, playhead_ms, modifiers=False)
    x, y = anchored_position(pose, anchor, canvas, source, effects)
    values = dict(base, anchor_x=anchor[0], anchor_y=anchor[1],
                  position_x=_POSITION['position_x'].clean(x), position_y=_POSITION['position_y'].clean(y))
    if not keyed_position:
        return values, None, bool(other_keys)
    updated = dict(curves)
    stamps = set()
    for key, field in _POSITION.items():
        points = curves.get(key) or ()
        moved = []
        for ms, value, curve in points:
            at = sampled_transform(base, effects, ms, modifiers=False)
            new = anchored_position(at, anchor, canvas, source, effects)[key == 'position_y']
            moved.append([int(ms), field.clean(new), curve])
            stamps.add(int(ms))
        if moved:
            updated[key] = moved
    drifts = bool(other_keys - stamps)
    return values, updated, drifts


def source_size(page, clip):
    """The clip's picture size as the canvas fits it (rotation metadata applied)."""
    asset = next((item for item in page.project.media_pool if item.asset_id == clip.asset_id), None)
    meta = (asset.video_metadata or {}) if asset is not None else {}
    width, height = int(meta.get('width') or 0), int(meta.get('height') or 0)
    if int(meta.get('rotation') or 0) % 180:
        width, height = height, width
    if not width or not height:
        media = page.project.media
        width, height = int(getattr(media, 'width', 0) or 1920), int(getattr(media, 'height', 0) or 1080)
    return width, height


def canvas_and_source(page, clip):
    media = getattr(page.project, 'media', None)
    canvas = (int(getattr(media, 'width', 0) or 1920), int(getattr(media, 'height', 0) or 1080))
    return canvas, source_size(page, clip)


def apply_anchor(page, anchor_x, anchor_y):
    """Grid / ⊕ entry point: one undo step that moves the anchor and keeps the picture still."""
    project = getattr(page, 'project', None)
    if project is None:
        return False
    track, clip = page._selected_video_clip()
    if track is None or clip is None:
        return False
    from ..timeline.studio_clip_edit import video_track_locked
    from ..timeline.studio_media_commands import media_graph_command
    from ..timeline.studio_media_pool import update_video_clip_transform
    if video_track_locked(project, track):
        return False
    current = (float(clip.transform.anchor_x), float(clip.transform.anchor_y))
    if abs(current[0] - anchor_x) < 1e-6 and abs(current[1] - anchor_y) < 1e-6:
        return False
    from .video_property_keys import playhead_source_ms
    canvas, source = canvas_and_source(page, clip)
    values, curves, drifts = compensate(vars(clip.transform), clip.effects, (anchor_x, anchor_y), canvas, source,
                                        playhead_source_ms(page, clip))
    track_id, clip_id = track.id, clip.id

    def mutate(working):
        update_video_clip_transform(working, track_id, clip_id, values)
        if curves is not None:
            target = next(item for lane in working.video_tracks if lane.id == track_id
                          for item in lane.clips if item.id == clip_id)
            target.effects = dict(target.effects or {}, **{MOTION: curves})

    page._video_transform_preview_overrides.pop(str(clip_id), None)
    page.undo_stack.push(media_graph_command(project, '移动锚点（画面不动）', mutate))
    page._refresh_video_transform_panel()
    from .video_property_keys import shown_transform
    _track, live = page._selected_video_clip()
    if live is not None:
        page._video_keyed_shown = None
        page._set_video_transform_controls(shown_transform(page, live))   # boxes and grid show the new anchor now
    page._sync_video_compositor(int(page.timeline.playhead_ms))
    if drifts:
        hint = getattr(page, '_show_studio_hint', None)
        if callable(hint):
            hint('缩放或旋转另有关键帧：关键帧所在的帧画面不动，帧与帧之间可能有轻微位移。')
    return True
