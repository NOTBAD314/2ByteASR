"""Timeline clipboard: publish a local opaque token and preserve the source-fragment MIME."""
from __future__ import annotations

from uuid import uuid4

from PySide6.QtWidgets import QApplication

from ..timeline.studio_selection import ClipSelection
from ..timeline.source_selection import SourceSelection
from ..timeline.media_clipboard import capture, paste_command

MIME = 'application/x-2byteasr-timeline-token'


def copy_media(page, *, cut=False):
    if page.project is None:
        return False
    timeline = page.timeline
    selection = timeline.clip_selection()
    if (timeline.active_subtitle_layer == 'translation' or not (selection.video_ids or selection.audio_ids)
            or not timeline._unified_selection and selection.cue_ids and getattr(page, '_manual_selection_hold', False)):
        return False
    if not timeline._unified_selection:
        selection.cue_ids.clear()
    from ..timeline.studio_selection import delete_selection_command
    from ..timeline.clip_attributes import capture as attributes
    from .studio_source_monitor import source_mime
    try:
        data = capture(page.project, selection, timeline.locked_speakers)
        command = None
        if cut:
            command = delete_selection_command(page.project, data.selection, page=page, locked_speakers=timeline.locked_speakers)
            command.setText('剪切选中片段')
            command.clipboard_selection = ClipSelection()
        items = [c for _, track in (data.videos or data.audios) for c in track.clips]
        clip = next((c for c in items if c.id == timeline.selected_video_clip_id), items[0])
        mode = 'video' if data.videos else 'audio'
        source = SourceSelection(clip.asset_id, clip.source_in_ms, clip.source_out_ms, mode, getattr(clip, 'stream_index', 0) or 0)
        mime = source_mime(page.project, source)
        token = uuid4().hex.encode('ascii')
        mime.setData(MIME, token)
        clipboard = QApplication.clipboard()
        clipboard.setMimeData(mime)
        if not _owns(clipboard.mimeData(), token):
            raise ValueError('系统剪贴板忙，未剪切或复制片段')
        page._media_clipboard = token, data
        if data.videos:
            page._copied_attributes = 'clip', attributes(page.project, clip.id)
        if command is not None:
            page.undo_stack.push(command)
        page.save_state.setText(('已剪切' if cut else '已复制') + '选中片段，在播放头处按 Ctrl+V 粘贴')
    except (KeyError, ValueError) as exc:
        page.save_state.setText(str(exc))
    return True


def _owns(mime, token):
    return mime is not None and mime.hasFormat(MIME) and bytes(mime.data(MIME)) == token


def paste_media(page):
    saved = getattr(page, '_media_clipboard', None)
    if not saved or not page.project or not _owns(QApplication.clipboard().mimeData(), saved[0]):
        return False
    timeline = page.timeline
    target = timeline.selected_track_header
    if timeline.selected_gap:
        lane = timeline.selected_gap[0]
        target = ('audio' if any(t.id == lane for t in page.project.audio_tracks) else 'video', lane)
    if not target:
        # Clicking the last item in a multi-lane selection must not move
        # the entire arrangement down to that lane on a normal paste.
        rows = saved[1].videos or saved[1].audios
        kind, active = (('video', timeline.selected_video_track_id) if saved[1].videos else
                        ('audio', timeline.selected_audio_track_id))
        if active and not any(row.id == active for _, row in rows):
            target = kind, active
    try:
        command = paste_command(page.project, saved[1], timeline.playhead_ms, target=target, page=page,
                                locked=timeline.locked_speakers)
        page.undo_stack.push(command)
    except (KeyError, ValueError) as exc:
        page.save_state.setText(str(exc))
    return True
