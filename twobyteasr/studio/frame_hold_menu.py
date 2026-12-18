"""「静止帧」 in a clip's right-click menu and as commands (2026-12-16, user: as in Premiere).

The moment is the playhead when it is on the clip, else the place that was clicked: the playhead goes there
first, so the picture that will stand is on the screen before anything changes.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from ..i18n import tr
from ..timeline.frame_hold import HOLD_MS, hold_from, insert_hold, why_not
from ..timeline.freeze_frame import freeze_at


def _moment(page, clip, clicked_ms):
    head = int(page.timeline.playhead_ms)
    if clip.timeline_in_ms <= head < clip.timeline_out_ms:
        return head
    if clicked_ms is not None and clip.timeline_in_ms <= clicked_ms < clip.timeline_out_ms:
        page._seek(clicked_ms / 1000)
        return int(clicked_ms)
    return None


def _clip(page, track_id, clip_id):
    track = next((track for track in page.project.video_tracks if track.id == track_id), None)
    return next((clip for clip in track.clips if clip.id == clip_id), None) if track else None


def run(page, kind, track_id='', clip_id='', clicked_ms=None):
    """``kind``: 'hold' (to the end of the clip), 'insert' (a stretch of its own), 'above' (a track above)."""
    if page.project is None:
        return False
    if not clip_id:
        track, clip = page._selected_video_clip()
        if clip is None:
            from ..timeline.freeze_frame import source_clip_at
            row = source_clip_at(page.project, int(page.timeline.playhead_ms))
            if row is None:
                page._show_studio_hint(str(tr('先选中一个视频片段，把播放头放在要定住的画面上')))
                return False
            track, clip = row[0], row[1]
        track_id, clip_id = track.id, clip.id
    clip = _clip(page, track_id, clip_id)
    if clip is None:
        return False
    at = _moment(page, clip, clicked_ms)
    if at is None:
        page._show_studio_hint(str(tr('播放头不在这个片段上，先把它移到要定住的画面')))
        return False
    page.video.set_paused(True)
    page._video_clip_selected(track_id, clip_id)
    if kind == 'above':
        return page._freeze_frame_at_playhead()
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        if kind == 'insert':
            command = insert_hold(page.project, track_id, clip_id, at, page=page)
            text = tr('已插入 {seconds} 秒定格，后面的片段和字幕往后移了 {seconds} 秒。拖边缘可以改长短。', seconds=HOLD_MS // 1000)
        else:
            from ..media.audio_streams import asset_streams
            from ..timeline.studio_media_pool import asset_by_id
            if len(asset_streams(asset_by_id(page.project, clip.asset_id))) > 1:
                # its sounds cannot leave the picture: the held picture covers the rest of the clip instead
                command = freeze_at(page.project, at, clip_id, duration_ms=clip.timeline_out_ms - at)
                text = tr('这个素材有多条音轨，定住的画面放在上方轨道，盖到片段结束；声音照常播放。')
            else:
                command = hold_from(page.project, track_id, clip_id, at, page=page)
                text = tr('从这里开始定住，直到片段结束；声音照常播放。')
        page.undo_stack.push(command)
    except (ValueError, KeyError, StopIteration, RuntimeError, OSError) as error:
        page._show_studio_hint(str(tr(str(error))))
        return False
    finally:
        QApplication.restoreOverrideCursor()
    page._video_clip_selected(command.track_id, command.clip_id)
    page._show_studio_hint(str(text))
    return True


def add_menu(page, menu, track_id, clip, global_pos):
    """The submenu; a clip that has nothing to hold says why instead."""
    from .clip_attributes_ui import key_of
    timeline = page.timeline
    clicked = timeline._x_to_time(timeline.mapFromGlobal(global_pos).x())
    sub = menu.addMenu(tr('静止帧'))
    reason = why_not(page.project, track_id, clip.id)
    here = clip.timeline_in_ms <= int(timeline.playhead_ms) < clip.timeline_out_ms
    place = '播放头' if here else '点的位置'
    for kind, text, key in (('hold', '从{place}开始定住，直到片段结束', 'frame_hold'),
                            ('insert', '在{place}插入 {seconds} 秒定格，后面往后移', 'insert_frame_hold'),
                            ('above', '把{place}的画面放到上方轨道', 'freeze_frame')):
        label = str(tr(text, place=tr(place), seconds=HOLD_MS // 1000))
        if shortcut := key_of(page, key):
            label += '    ' + shortcut
        action = sub.addAction(label)
        action.setEnabled(not reason)
        action.triggered.connect(lambda _=False, kind=kind: run(page, kind, track_id, clip.id, clicked))
    if reason:
        sub.addSeparator()
        sub.addAction(tr(reason)).setEnabled(False)
