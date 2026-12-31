"""Studio commands that became rebindable keys on 2026-10-17.

User: "現在能更改的快捷鍵也太少了最好能多點". Every entry below calls a
feature the workbench already had behind a button, a menu item or nothing
at all (jump to start / end, timeline zoom, nudge, export, panels...). The
page merges :func:`extra_command_callbacks` into its ``_command_callbacks``,
so the registry ids in ``shortcut_registry.ACTIONS`` dispatch exactly like
the older ones.
"""
from __future__ import annotations

SEEK_STEP_MS = 1000
NUDGE_STEP_MS = 100


def ripple_delete(page):
    if page.project is None or page._editing_has_focus():
        return
    timeline = page.timeline
    if timeline.selected_transition_id or timeline.selected_track_header:
        return
    if timeline.selected_gap:
        page._delete_timeline_gap()
        return
    from ..timeline.studio_selection import ClipSelection, expand_linked_selection
    from ..timeline.studio_clip_edit import ripple_ranges_command
    from ..timeline.studio_caption_timeline import locked_caption_speakers
    project = page.project
    selection = timeline.clip_selection()
    if not timeline._unified_selection:
        if timeline.selected_video_clip_id:
            selection.video_ids.add(timeline.selected_video_clip_id)
        # Playback also paints a selected cue. Never cut that interval implicitly.
        if getattr(page, '_manual_selection_hold', False) and not timeline.selected_video_clip_id:
            selection = ClipSelection(cue_ids=set(page.selected_cue_ids()))
        else:
            selection.cue_ids.clear()
    selected = expand_linked_selection(project, selection)
    from ..timeline.studio_caption_timeline import DISABLED_KEY
    locks = locked_caption_speakers(project, page, timeline.locked_speakers)
    from ..projects.document_read import read_value
    locks.update(read_value(project,'studio_state',DISABLED_KEY,()))
    ranges = [(c.timeline_in_ms, c.timeline_out_ms)
              for tracks, ids in ((project.video_tracks, selected.video_ids),
                                  (project.audio_tracks, selected.audio_ids))
              for track in tracks for c in track.clips if c.id in ids]
    if selected.cue_ids:
        from ..timeline.studio_edit_sequence import projected_cues
        ranges.extend((c.start_ms, c.end_ms) for c in projected_cues(project)
                      if c.id in selected.cue_ids and c.speaker_id not in locks)
    try:
        from .native_intent import ripple
        if not locks and not selected.cue_ids and ripple(page,ranges):
            return
        command = ripple_ranges_command(project, ranges, page=page, label="波纹删除",
                                        locked_speakers=locks, include_independent_audio=True)
    except (ValueError, KeyError) as exc:
        page.save_state.setText(str(exc))
        return
    page.undo_stack.push(command)
    timeline._publish_clip_selection(ClipSelection())


def _seek_ms(page, ms: int) -> None:
    if page.project:
        page._seek(max(0, int(ms)) / 1000.0)


def _jump_edge(page, end: bool) -> None:
    if not page.project:
        return
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    # The terminal seek resolves a closed cursor to its last retained
    # picture. A fixed 40 ms offset skips two pictures at 60 fps.
    if not end:
        _seek_ms(page, 0)
        return
    duration = timeline_duration_ms(page.project)
    video = getattr(page, "video", None)
    if getattr(video, "_media_attached", False) and getattr(video, "_media_has_video", True):
        _seek_ms(page, duration)
    else:
        _seek_ms(page, max(0, duration - 40))


def _seek_by(page, delta_ms: int) -> None:
    if page.project:
        _seek_ms(page, int(page.timeline.playhead_ms) + int(delta_ms))


def _step_frames(page, frames: int) -> None:
    """Shift+← / →: five frames at the project's frame rate (25 fps when unknown)."""
    if not page.project:
        return
    from ..timeline.caption_frame_time import project_frame_rate
    fps = project_frame_rate(page.project) or 25
    here = int(page.timeline.playhead_ms)
    frame = max(0, round(here * fps / 1000) + int(frames))
    # Keep the rational frame grid until the final conversion to seconds.
    page._seek(float(frame / fps))


def _key_command(page, name: str):
    def run():
        if not page.project:
            return False
        from . import video_property_keys as keys
        if name == 'toggle':
            return keys.key_active(page)
        if name == 'all':
            return keys.key_all(page)
        return keys.jump_to_key(page, keys.ALL_KEYS, -1 if name == 'previous' else 1)
    return run


def _nudge(page, delta_ms: int) -> None:
    """Move the selected subtitles together; one selection moves alone."""
    if not page.project:
        return
    selected = list(page.selected_cue_ids())
    if len(selected) > 1:
        page._apply_timing_offset(selected, int(delta_ms))
    else:
        page._nudge(int(delta_ms))


def _step_speed(page, step: int) -> None:
    box = getattr(page, 'speed_box', None)
    if box is None:
        return
    if step == 0:
        index = box.findData(1.0)
    else:
        index = max(0, min(box.count() - 1, box.currentIndex() + step))
    if index >= 0 and index != box.currentIndex():
        box.setCurrentIndex(index)  # runs the page's own _set_speed


def _toggle(checkbox) -> None:
    if checkbox is not None and checkbox.isEnabled():
        checkbox.setChecked(not checkbox.isChecked())


def _range_edge(page, index: int) -> None:
    if not page.project:
        return
    from ..projects.project_range import effective_range
    _seek_ms(page, effective_range(page.project)[index])


def _when_project(page, callback):
    def run():
        if page.project:
            callback()
    return run


def _paste_link(page):
    """Ctrl+V: open the link quick card when the clipboard holds a video link.

    Returns False otherwise, so the key reaches the focused widget."""
    from ..app.link_download_controller import paste_link
    return paste_link(page)


def extra_command_callbacks(page) -> dict:
    from .quick_command_palette import editor_callbacks
    from .workspace_store import WORKSPACES

    return {
        **editor_callbacks(page),
        **{'workspace_' + key: (lambda key=key: page.panel_layout.use(key)) for key, _, _ in WORKSPACES},
        **{'workspace_focus_' + pane: (lambda pane=pane: page.panel_layout.focus_panel(pane))
           for pane in ('list', 'tools', 'preview', 'timeline')},
        'workspace_previous': lambda: page.panel_layout.restore_previous(),
        'workspace_custom': lambda: page.panel_layout.cycle_saved(),
        'workspace_maximize': lambda: page.panel_layout.maximize(),
        'workspace_max_preview': lambda: page.panel_layout.maximize('preview'),
        'workspace_max_timeline': lambda: page.panel_layout.maximize('timeline'),
        'workspace_preview_window': lambda: page.panel_layout.toggle_preview(),
        'jump_start': lambda: _jump_edge(page, False),
        'jump_end': lambda: _jump_edge(page, True),
        'frame_left_5': lambda: _step_frames(page, -5),
        'frame_right_5': lambda: _step_frames(page, 5),
        'key_toggle': _key_command(page, 'toggle'),
        'key_all': _key_command(page, 'all'),
        'key_previous': _key_command(page, 'previous'),
        'key_next': _key_command(page, 'next'),
        'seek_back': lambda: _seek_by(page, -SEEK_STEP_MS),
        'seek_forward': lambda: _seek_by(page, SEEK_STEP_MS),
        'loop_cue': page._toggle_loop_current,
        'audition_cue': lambda: page._audition_selected_cue('full'),
        'audition_head': lambda: page._audition_selected_cue('head'),
        'audition_tail': lambda: page._audition_selected_cue('tail'),
        'audition_loop': lambda: page._audition_selected_cue('loop'),
        'previous_cue_alt': lambda: page._step_cue(-1),
        'next_cue_alt': lambda: page._step_cue(1),
        'insert_cue_before': lambda: page.cue_controller.insert_relative('before'),
        'insert_cue_after': lambda: page.cue_controller.insert_relative('after'),
        'insert_cue_in_out': lambda: page.cue_controller.insert_relative('range'),
        'jump_cue_boundary': page._jump_current_subtitle_boundary,
        'speed_down': lambda: _step_speed(page, -1),
        'speed_up': lambda: _step_speed(page, 1),
        'speed_reset': lambda: _step_speed(page, 0),
        'nudge_earlier': lambda: _nudge(page, -NUDGE_STEP_MS),
        'nudge_later': lambda: _nudge(page, NUDGE_STEP_MS),
        'smart_align': _when_project(page, page._smart_align_current),
        'reasr_current': _when_project(page, page._reasr_current),
        'timeline_zoom_in': lambda: page._zoom_timeline(0.8),
        'timeline_zoom_out': lambda: page._zoom_timeline(1.25),
        'timeline_fit': page._fit_timeline,
        'toggle_waveform': lambda: _toggle(getattr(page, 'waveform_toggle', None)),
        'toggle_filmstrip': lambda: _toggle(getattr(page, 'filmstrip_toggle', None)),
        'toggle_follow': lambda: _toggle(getattr(page, 'follow_playhead_toggle', None)),
        'go_to_in': lambda: _range_edge(page, 0),
        'go_to_out': lambda: _range_edge(page, 1),
        'clear_in_out': page._clear_range,
        'open_project': page.open_project_dialog,
        'import_media': page.import_media_dialog,
        'paste_link': lambda: _paste_link(page),
        'export_subtitles': page.export_subtitles,
        'export_video': page._open_render_dialog,
        'toggle_cue_list': page._toggle_cue_list,
        'toggle_tool_panel': page._toggle_context_panel,
        'fullscreen': page._toggle_fullscreen,
        'speaker_manager': _when_project(page, page._open_speaker_manager),
        'chapter_wizard': _when_project(page, lambda: _open_chapter_wizard(page)),
    }


def _open_chapter_wizard(page):
    from .chapter_wizard import open_chapter_wizard
    open_chapter_wizard(page)
