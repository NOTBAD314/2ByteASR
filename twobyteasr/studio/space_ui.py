"""What the workbench does for 3D layers and cameras: the page-level actions behind menus and buttons.

The edits themselves are ``timeline.space_commands``; here they meet the page (its undo stack,
selection, preview and status line). A refused edit is said on the status line, never raised.
"""
from __future__ import annotations

from ..i18n import tr
from ..timeline import camera3d, layer3d, space_commands


def sequence_end_ms(project) -> int:
    """Where the film ends: the last clip's end, or the recording's length when that is longer."""
    last = max((clip.timeline_out_ms for track in project.video_tracks for clip in track.clips), default=0)
    return int(max(last, project.media.duration_ms or 0, 1000))


def selected_clip(page):
    """(track, clip) of the selected video clip, or None."""
    clip_id = getattr(page.timeline, 'selected_video_clip_id', '')
    if not page.project or not clip_id:
        return None
    try:
        return space_commands.place(page.project, clip_id)
    except KeyError:
        return None


def _refresh(page):
    page._sync_multitrack_preview_at(page.timeline.playhead_ms)
    page.timeline.update()
    if hasattr(page, '_refresh_video_transform_panel'):
        page._refresh_video_transform_panel()


def push(page, build) -> bool:
    """Run ``build()`` (it answers a command or None) and push it; False when it was refused or changed nothing."""
    try:
        command = build()
    except (ValueError, KeyError) as error:
        page.save_state.setText(tr(str(error)))
        return False
    if command is None:
        return False
    page.undo_stack.push(command)
    _refresh(page)
    return True


def new_camera(page, *, focal_length=camera3d.FOCAL_LENGTH, mode=camera3d.MODES[0]):
    """A camera over the whole film, selected; answers its clip id, or '' when it could not be made."""
    project = page.project
    if project is None:
        return ''
    try:
        track_id, clip_id = space_commands.new_camera(page.undo_stack, project, 0, sequence_end_ms(project),
                                                      focal_length=focal_length, mode=mode, text=tr('新建摄像机'))
    except (ValueError, KeyError, OSError) as error:
        page.save_state.setText(tr(str(error)))
        return ''
    if hasattr(page, '_ensure_timeline_lane_space'):
        page._ensure_timeline_lane_space()
    timeline = page.timeline
    timeline.selected_segment_ids = {clip_id}
    timeline.video_clip_selected.emit(track_id, clip_id)
    _refresh(page)
    return clip_id


def set_layer_3d(page, on, clip_id='') -> bool:
    """The 3D switch of a clip (the selected one by default)."""
    found = selected_clip(page) if not clip_id else None
    clip_id = clip_id or (found[1].id if found else '')
    return bool(clip_id) and push(page, lambda: space_commands.set_layer_3d(page.project, clip_id, on))


def source_ms(page, clip) -> float:
    """The clip's own time under the playhead (3D keys are stored in source time)."""
    now = min(max(float(page.timeline.playhead_ms), clip.timeline_in_ms), clip.timeline_out_ms)
    return clip.source_in_ms+(now-clip.timeline_in_ms)*float(getattr(clip, 'playback_rate', 1.) or 1.)


def redraw(page) -> None:
    """Draw the frame under the playhead again with the values being dragged, without asking a decoder."""
    stamp = int(page.timeline.playhead_ms)
    layers = page._multitrack_preview_layers(stamp)
    if not page.video_compositor.retransform(layers):
        page._sync_video_compositor(stamp, layers=layers)


def preview_space(page, _track_id, clip_id, changes) -> None:
    """A 3D handle is being dragged on the monitor: show ``changes`` (layer3d values) without writing them."""
    try:
        _track, clip = space_commands.place(page.project, clip_id)
        edited = space_commands.layer_edited(page.project, clip_id, dict(changes), at=source_ms(page, clip))
    except (ValueError, KeyError):
        return
    page._video_effects_preview_overrides[clip.id] = dict(clip.effects or {}, **{layer3d.KEY: edited})
    redraw(page)


def commit_space(page, _track_id, clip_id, changes) -> None:
    """The 3D handle was let go: ``changes`` become one undo step (a key at the playhead for a keyed value)."""
    page._video_effects_preview_overrides.pop(str(clip_id), None)
    try:
        moment = source_ms(page, space_commands.place(page.project, clip_id)[1])
    except KeyError:
        return
    if not push(page, lambda: space_commands.edit_layer(page.project, clip_id, dict(changes), at=moment)):
        _refresh(page)                  # refused: the picture goes back to what is stored


def add_menu(page, menu, track, clip) -> None:
    """The 3D switch in a clip's right-click menu. A camera is always in space: it has no switch."""
    if is_camera(clip):
        return
    from ..timeline.studio_clip_edit import video_track_locked
    action = menu.addAction(tr('3D 图层'))
    action.setCheckable(True)
    action.setChecked(is_3d(clip))
    action.setEnabled(not video_track_locked(page.project, track))
    action.setToolTip(tr('打开：图层有深度，可以绕 X、Y 转，透过摄像机看。关闭：回到平面，深度和倾斜丢掉。'))
    action.triggered.connect(lambda checked=False: set_layer_3d(page, bool(checked), clip.id))


def is_camera(clip) -> bool:
    return camera3d.enabled(clip.effects)


def is_3d(clip) -> bool:
    return layer3d.enabled(clip.effects)
