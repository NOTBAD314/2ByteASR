"""Files dragged in from Explorer: onto the timeline, or onto the picture (2026-12-10).

User, 12-10: drag videos and pictures from the file manager straight into the tracks and get a
track made, without putting them into the media pool first -- or drop them on the picture and get a
new track with the picture where it was let go.

Timeline: while the files are over the lanes, the timeline shows where they go with the same
pictures as a moved clip (``timeline_lane_target``): an existing lane tinted, or a placeholder lane
above the top one, between two, or under the bottom one. Each file is probed in the background as
soon as the drag comes in, so the ghosts have their real lengths. Let go: the files go into the media
pool and one after another from the drop time onto that lane, one undo step
(``PlacedMediaDropCommand``). A spot already taken on the lane makes a new lane on the side of the
lane the pointer is on, as for a moved clip.

Picture: a new top track, from the playhead; each picture is centred where it was let go, at its own
pixel size (at most half the frame). The picture is mpv's native window, which Qt cannot paint over,
so the hint is a see-through window of its own above it that lets the drag through.

Not taken here (left to the page as before): a project with no main media yet, project / subtitle /
danmaku files, and drags made inside the app (media pool, library, effects).
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from ..design.studio_theme import STUDIO_MEDIA_SUFFIXES
from ..i18n import tr
from . import timeline_lane_target as lanes
from .studio_helpers import short_timeline_timecode

OWN_FORMAT = 'application/x-2byteasr-'          # drags made inside the app carry one of these
LEFT_TO_PAGE = {'.2byteproj', '.srt', '.ass', '.xml'}
SOUND_SUFFIXES = {'.wav', '.mp3', '.m4a', '.flac', '.aac'}
PROBE_WAIT_S = 60.

_pool = None
_probes = {}
_lock = threading.Lock()


def _shared(kind, path, work, *args, **kwargs):
    """A future of ``work(path, ...)``, shared while the file is unchanged."""
    global _pool
    try:
        stat = os.stat(path)
        key = (kind, os.path.normcase(os.path.abspath(path)), stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = (kind, os.path.normcase(os.path.abspath(path)), 0, 0)
    with _lock:
        future = _probes.get(key)
        if future is None:
            if _pool is None:
                _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='file-drop-probe')
            future = _pool.submit(work, str(path), *args, **kwargs)
            _probes[key] = future
            if len(_probes) > 64:
                for old in [k for k, f in _probes.items() if f.done()][:16]:
                    _probes.pop(old, None)
    return future


def probe(path, token):
    """A future of ``ingest_media`` for a file from outside (its length, picture and sound)."""
    from ..media.media_ingest import ingest_media
    return _shared('ingest', path, ingest_media, generation=0, project_token=str(token))


def identity_probe(path):
    """A future of the media pool's own probe for a 素材库 file (what ``VaultInsert`` is given)."""
    from .studio_helpers import probe_media_identity
    return _shared('identity', path, probe_media_identity)


def probed_result(future):
    """What a finished probe found, or None (still probing, or the probe failed)."""
    if future is None or not future.done():
        return None
    try:
        return future.result()
    except Exception:  # noqa: BLE001 -- shown as "cannot read" at the drop
        return None


def split(mime):
    """(media files, other files) of a drag; ([], []) when it is not plain files."""
    if mime is None or not mime.hasUrls() or any(name.startswith(OWN_FORMAT) for name in mime.formats()):
        return [], []
    paths = [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
    media = [p for p in paths if p.suffix.lower() in STUDIO_MEDIA_SUFFIXES and p.is_file()]
    return media, [p for p in paths if p not in media]


def taken_here(page, mime) -> tuple[list, list] | None:
    """(media, other) when this drag is ours, else None (the page handles it as before)."""
    project = getattr(page, 'project', None)
    if project is None or not project.video_tracks or not project.media.path:
        return None
    blank = getattr(page, '_timeline_is_blank_for_first_media', None)
    if blank is not None and blank():
        return None
    media, other = split(mime)
    if not media and not other:
        return None
    if any(p.suffix.lower() in LEFT_TO_PAGE for p in (*media, *other)):
        return None
    return media, other


def unsupported_text(other) -> str:
    names = '、'.join(p.name for p in other[:3]) + ('…' if len(other) > 3 else '')
    return tr('不支持这种文件：{names}；可以拖入视频、音频、GIF 或图片', names=names)


def sound_only(path, future) -> bool:
    result = probed_result(future)
    if result is not None and not result.error:
        from .studio_media_drop import is_sound_only
        return is_sound_only(result)
    return Path(path).suffix.lower() in SOUND_SUFFIXES


def length_of(path, future) -> int:
    """The length it will get (ms): the probed one, a picture's (``still_length``), or a stand-in while probing."""
    from ..media.animated_gif import is_still_image
    from ..timeline.still_length import default_still_ms
    result = probed_result(future)
    if result is not None and not result.error and result.duration_ms > 0:
        from .studio_media_drop import placed_length
        return placed_length(result)
    if is_still_image(path):
        return default_still_ms()
    return 5000


def _say(page, text):
    state = getattr(page, 'save_state', None)
    if state is not None and text:
        state.setText(text)


def timeline_plan(page, point, media, other, modifiers=Qt.KeyboardModifier.NoModifier, *, futures=None):
    """Where the files go if let go at ``point`` (timeline coordinates), as the timeline paints it.

    Pictures and videos one after another from the drop time on one lane; sound files from the same
    time on A lanes of their own (``PlacedMediaDropCommand``)."""
    from ..timeline.source_selection import _lane_free
    from ..timeline.studio_media_pool import free_sound_lane, linked_sound_locked
    from .source_timeline_drop import drop_start
    timeline, project = page.timeline, page.project
    if not media:
        lane = lanes.resolve(timeline, point)
        return dict(lane=lane, message=unsupported_text(other), fallback_track=lanes.nearest_track(timeline, point))
    if futures is None:
        futures = [probe(p, project.project_id) for p in media]
    pictures = [(p, f) for p, f in zip(media, futures) if not sound_only(p, f)]
    total = sum(length_of(p, f) for p, f in zip(media, futures))
    visual = sum(length_of(p, f) for p, f in pictures)
    start = drop_start(timeline, project, point, visual or total, modifiers)
    plan = dict(media=list(media), other=list(other), start=start, ghosts=[], label='', message='',
                track_id='', new_index=None, pending=not all(f.done() for f in futures))
    if not pictures:
        lane = free_sound_lane(project, start, start + total)
        if lane is None:            # a new A lane is added under the others, shown by the words at the bottom
            plan.update(lane=lanes.LaneTarget('note'), label=tr('松手新建音轨'))
        else:
            plan.update(lane=lanes.LaneTarget('track', track_id=lane.id), label=tr('放到 {name}', name=lane.id))
        return plan
    heard = any(getattr(probed_result(f), 'has_audio', False) for _p, f in pictures)
    lane = lanes.drop_target(timeline, point, lambda track: _lane_free(track, start, start + visual)
                             and not (heard and linked_sound_locked(project, track.id)))
    if lane.kind == 'track':
        plan['track_id'] = lane.track_id                # taken by the drop after all: beside it
        plan['new_index'] = lane.index
    elif lane.kind == 'new':
        plan['new_index'] = lane.index
    else:
        plan.update(lanes.refused(timeline, point, lane))
        return plan
    ghosts = lanes.in_a_row(start, [(path.name, length_of(path, future)) for path, future in pictures])
    count = len(media)
    label = lanes.label_for(project, lane)
    if count > 1:
        label = tr('{label}（{count} 个文件，依次排开）', label=label, count=count)
    if other:
        label = tr('{label}；跳过 {count} 个不支持的文件', label=label, count=len(other))
    plan.update(lane=lane, ghosts=ghosts, label=label)
    return plan


def when_probed(page, futures, finish, say=_say):
    """``finish()`` once every probe in ``futures`` is done: now when they are, else after saying
    「正在读取媒体信息…」 (``say(page, text)``), looking again every 40 ms and giving up waiting after
    ``PROBE_WAIT_S`` (``finish`` says which file could not be read)."""
    began = time.monotonic()

    def wait():
        if all(f.done() for f in futures) or time.monotonic() - began > PROBE_WAIT_S:
            finish()
        else:
            QTimer.singleShot(40, wait)

    if all(f.done() for f in futures):
        finish()
    else:
        say(page, tr('正在读取媒体信息…'))
        QTimer.singleShot(40, wait)


def commit(page, media, start, *, track_id='', new_index=None, transform=None, skipped=()):
    """Probe (already started), then put the files in as one undo step."""
    project = page.project
    futures = [probe(p, project.project_id) for p in media]
    waiting = page.__dict__.setdefault('_drops_being_read', [])
    ticket = (project, object())
    waiting.append(ticket)

    def finish():
        wanted = any(one is ticket for one in waiting)
        waiting[:] = [one for one in waiting if one is not ticket]
        if not wanted or page.project is not project:
            return
        results = []
        for path, future in zip(media, futures):
            result = probed_result(future)
            if result is None or result.error or result.duration_ms <= 0:
                _say(page, tr('读不出这个媒体文件：{name}', name=path.name) if result is None or not result.error
                     else result.error)
                return
            results.append(result)
        if any(r.subtitle_bundle for r in results) and transform is None:
            # A video with its own subtitles next to it: the page's import brings them in as before.
            page._begin_media_drop(list(media), start, track_id)
            return
        from .studio_media_drop import PlacedMediaDropCommand
        try:
            command = PlacedMediaDropCommand(project, results, start, track_id=track_id,
                                             new_track_index=new_index, transform=transform)
        except (ValueError, KeyError) as exc:
            _say(page, tr(str(exc)))
            return
        page.undo_stack.push(command)
        _refresh_after(page, command, results)
        where = command.track_id or tr('音轨')
        text = (tr('已新建 {track} 并加入 {count} 个文件；Ctrl+Z 撤销', track=where, count=len(results))
                if command.made_track else tr('已加入 {count} 个文件到 {track}；Ctrl+Z 撤销', track=where, count=len(results)))
        if skipped:
            text += tr('；跳过不支持的文件：{names}', names='、'.join(p.name for p in skipped[:3]))
        from ..media.media_ingest import alpha_notices
        _say(page, alpha_notices(results) or text)          # a lost transparency matters more than the count

    when_probed(page, futures, finish)


def withdraw(page) -> bool:
    """Undo pressed while dropped files are still being read: the last drop is not wanted any more."""
    beside = getattr(page, '_withdraw_media_drop', None)          # let go outside the timeline and the picture
    if beside is not None and beside():
        return True
    waiting = page.__dict__.get('_drops_being_read') or []
    if not waiting or waiting[-1][0] is not page.project:
        return False
    waiting.pop()
    return True


def _refresh_after(page, command, results):
    """What the page does after its own media drop (``_finish_media_drop``)."""
    if command.made_track:
        page._ensure_timeline_lane_space()
    page._sync_video_empty_state()
    # The media transaction already published timeline, playback, preview and waveforms.
    from .studio_link_import import offer_companion_choices
    offer_companion_choices(page, results)


class _FileDragFilter(QObject):
    """Files from Explorer over ``widget``: shown while they move, put in when let go.

    A subclass gives ``plan(point, media, other, modifiers)`` -- a dict with ``message`` ('' when they
    can go there, else why not) and ``pending`` (a probe still running: planned again every 80 ms) --
    and ``show(plan)``, ``hide()`` and ``drop(plan, media, other)``."""

    def __init__(self, page, widget):
        super().__init__(page)
        self.page = page
        self._drag_probes = None
        self.held = None                      # (point, media, other, modifiers) of the drag in progress
        self.timer = QTimer(self, interval=80, timeout=self._refresh_pending)
        widget.setAcceptDrops(True)
        widget.installEventFilter(self)

    def clear(self):
        self.held = None
        self._drag_probes = None
        self.timer.stop()
        self.hide()

    def _futures(self, media):
        pending = self._drag_probes
        if pending is not None and pending[0] is self.page.project and pending[1] is media:
            return pending[2]
        futures = [probe(p, self.page.project.project_id) for p in media]
        self._drag_probes = self.page.project, media, futures
        return futures

    def _show(self, point, media, other, modifiers):
        plan = self.plan(point, media, other, modifiers)
        self.show(plan)
        self.held = (point, media, other, modifiers)
        if plan.get('pending'):
            self.timer.start()
        else:
            self.timer.stop()
        return plan

    def _refresh_pending(self):
        if self.held is None or self.page.project is None:
            self.timer.stop()
            return
        self._show(*self.held)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.DragLeave:
            if self.held is not None:
                self.clear()
            return False
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return False
        # A native drag has a fixed payload. Recheck the files at drop, not
        # on each mouse movement or timer tick over a sleeping drive.
        if (kind == QEvent.Type.DragMove and self.held is not None and self._drag_probes is not None
                and self._drag_probes[0] is self.page.project):
            taken = self.held[1:3]
        else:
            taken = taken_here(self.page, event.mimeData())
        if taken is None:
            if self.held is not None:
                self.clear()
            return False
        media, other = taken
        plan = self._show(event.position().toPoint(), media, other, event.modifiers())
        refused = bool(plan.get('message'))
        if kind == QEvent.Type.Drop:
            self.clear()
            if refused:
                _say(self.page, plan['message'])
                event.setDropAction(Qt.DropAction.IgnoreAction)
                event.ignore()
                return True
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.drop(plan, media, other)
            return True
        if refused:
            _say(self.page, plan['message'])
        # Accepted either way, so the words stay up; a refused spot shows the no-drop cursor.
        event.setDropAction(Qt.DropAction.IgnoreAction if refused else Qt.DropAction.CopyAction)
        event.accept()
        return True


class TimelineFileDrop(_FileDragFilter):
    """Files over the timeline: the lane they go to, then one undoable drop."""

    def __init__(self, page):
        super().__init__(page, page.timeline)
        self.timeline = page.timeline

    def plan(self, point, media, other, modifiers):
        return timeline_plan(self.page, point, media, other, modifiers, futures=self._futures(media))

    def show(self, plan):
        self.timeline.set_file_drop_preview(plan)

    def hide(self):
        self.timeline.set_file_drop_preview(None)

    def drop(self, plan, media, other):
        commit(self.page, media, plan['start'], track_id=plan.get('track_id', ''),
               new_index=plan.get('new_index'), skipped=other)


def canvas_rect(page) -> QRect:
    """The picture's rect in ``page.video`` coordinates (the compositor's, or the frame fitted in)."""
    video = page.video
    scene = getattr(page, 'video_compositor', None)
    if scene is not None and scene.width() > 4 and scene.height() > 4:
        return QRect(scene.mapTo(video, QPoint(0, 0)) if scene.parentWidget() is not None
                     and video.isAncestorOf(scene) else video.mapFromGlobal(scene.mapToGlobal(QPoint(0, 0))),
                     scene.size())
    media = page.project.media if page.project is not None else None
    aspect = (media.width / media.height) if media is not None and media.width and media.height else 16 / 9
    width, height = video.width(), video.height()
    if width / max(1, height) > aspect:
        fitted = QRect(0, 0, round(height * aspect), height)
    else:
        fitted = QRect(0, 0, width, round(width / aspect))
    fitted.moveCenter(video.rect().center())
    return fitted


def canvas_size(project):
    media = project.media
    return int(media.width or 0) or 1920, int(media.height or 0) or 1080


def picture_size(path, future):
    """(width, height) of a file's picture: probed, or read from the file header for a picture."""
    result = probed_result(future)
    if result is not None and result.width and result.height:
        return int(result.width), int(result.height)
    from ..media.animated_gif import is_frame_image
    if is_frame_image(path):
        from PySide6.QtGui import QImageReader
        size = QImageReader(str(path)).size()
        if size.isValid():
            return size.width(), size.height()
    return 0, 0


def own_size_transform(project, fraction):
    """Per result: centred at ``fraction`` of the canvas, at the picture's own size (half the frame at most)."""
    from ..timeline.layer_placement import own_size_scale
    width, height = canvas_size(project)

    def transform(result):
        scale = own_size_scale(width, height, result.width, result.height)
        return dict(position_x=fraction[0], position_y=fraction[1], scale_x=scale, scale_y=scale,
                    anchor_x=.5, anchor_y=.5)
    return transform


class CanvasDropHint(QWidget):
    """The drop hint over the picture: frame, cross at the point, the picture's box and words."""

    def __init__(self, page):
        floating = QApplication.platformName() == 'windows'
        if floating:
            super().__init__(page.window(), Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                             | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput
                             | Qt.WindowType.NoDropShadowWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        else:
            super().__init__(page.video)
        self.setObjectName('canvasFileDropHint')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.floating, self.page = floating, page
        self.point = None
        self.box = QRectF()
        self.text = ''
        self.refused = False
        self.hide()

    def show_at(self, rect, point, box, text, refused):
        """``rect``: the picture in ``page.video`` coordinates; ``point`` / ``box`` inside it."""
        video = self.page.video
        visible = rect.intersected(video.rect())
        if self.floating:
            self.setGeometry(QRect(video.mapToGlobal(visible.topLeft()), visible.size()))
        else:
            self.setGeometry(visible)
        shift = QPointF(rect.topLeft() - visible.topLeft())
        self.point = QPointF(point) + shift
        self.box = QRectF(box).translated(shift)
        self.text, self.refused = text, refused
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()

    def paintEvent(self, event):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(lanes.RED if self.refused else lanes.GREEN)
        wash = QColor(0, 0, 0, 56)
        painter.fillRect(self.rect(), wash)
        painter.setPen(QPen(color, 3, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5))
        if self.point is not None and not self.refused:
            if not self.box.isEmpty():
                fill = QColor(color)
                fill.setAlpha(60)
                painter.setPen(QPen(color, 2))
                painter.setBrush(fill)
                painter.drawRect(self.box)
            painter.setPen(QPen(color, 1.5))
            painter.drawLine(QPointF(self.point.x() - 14, self.point.y()), QPointF(self.point.x() + 14, self.point.y()))
            painter.drawLine(QPointF(self.point.x(), self.point.y() - 14), QPointF(self.point.x(), self.point.y() + 14))
        if self.text:
            font = QFont(painter.font())
            font.setPointSizeF(max(9., font.pointSizeF() + 1))
            painter.setFont(font)
            metrics = painter.fontMetrics()
            width = min(self.width() - 16, metrics.horizontalAdvance(self.text) + 28)
            text = metrics.elidedText(self.text, Qt.TextElideMode.ElideRight, width - 24)
            badge = QRectF((self.width() - width) / 2, 12, width, metrics.height() + 12)
            painter.setPen(QPen(color, 1.4))
            painter.setBrush(QColor(theme.surface))
            painter.drawRoundedRect(badge, badge.height() / 2, badge.height() / 2)
            painter.setPen(QColor(theme.text))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()


class CanvasFileDrop(_FileDragFilter):
    """Files over the picture: the hint, then a new top track with each picture centred there."""

    def __init__(self, page):
        super().__init__(page, page.video)
        self.video = page.video
        self.hint = CanvasDropHint(page)

    def plan(self, point, media, other, modifiers=None):
        """The hint's words and boxes (``text``, ``refused``: the same words as ``message``)."""
        page, project = self.page, self.page.project
        rect = canvas_rect(page)
        local = QPointF(point - rect.topLeft())
        fraction = (max(0., min(1., local.x() / max(1, rect.width()))), max(0., min(1., local.y() / max(1, rect.height()))))
        name = lanes.new_track_name(project)
        start = int(page.timeline.playhead_ms)
        if not media:
            text = unsupported_text(other)
            return dict(rect=rect, point=local, box=QRectF(), text=text, message=text, refused=True, pending=False)
        futures = self._futures(media)
        pictures = [(p, f) for p, f in zip(media, futures) if not sound_only(p, f)]
        if not pictures:
            text = tr('画面上只能放视频、GIF 或图片；音频请拖到时间线')
            return dict(rect=rect, point=local, box=QRectF(), text=text, message=text, refused=True, pending=False)
        from ..timeline.layer_placement import own_size_scale, picture_box
        width, height = canvas_size(project)
        source_w, source_h = picture_size(*pictures[0])
        scale = own_size_scale(width, height, source_w, source_h)
        box = QRectF()
        if source_w and source_h:
            left, top, wide, high = picture_box(rect.width() / max(1, rect.height()), 1.,
                                                dict(fit_mode='contain', scale_x=scale, scale_y=scale),
                                                None, source_w, source_h)
            unit = rect.height()
            box = QRectF(local.x() + left * unit, local.y() + top * unit, wide * unit, high * unit)
        text = tr('松手新建 {name}：从 {time} 开始，放在画面这里', name=name, time=short_timeline_timecode(start))
        if len(media) > 1:
            text = tr('{label}（{count} 个文件，依次排开）', label=text, count=len(media))
        ghosts = lanes.in_a_row(start, [(path.name, length_of(path, future)) for path, future in pictures])
        timeline = page.timeline
        lane = lanes.LaneTarget('new', index=len(project.video_tracks), where='above')
        timeline.set_file_drop_preview(dict(lane=lane, ghosts=ghosts, label=lanes.label_for(project, lane)))
        return dict(rect=rect, point=local, box=box, text=text, message='', refused=False, fraction=fraction,
                    start=start, pending=not all(f.done() for f in futures))

    def show(self, plan):
        self.hint.show_at(plan['rect'], plan['point'], plan['box'], plan['text'], plan['refused'])

    def hide(self):
        self.hint.hide()
        self.page.timeline.set_file_drop_preview(None)

    def drop(self, plan, media, other):
        commit(self.page, media, plan['start'], new_index=len(self.page.project.video_tracks),
               transform=own_size_transform(self.page.project, plan['fraction']), skipped=other)


def install(page):
    """Both drops on a studio page (called once, from ``SourceTimelineDrop``)."""
    if getattr(page, 'timeline_file_drop', None) is None:
        page.timeline_file_drop = TimelineFileDrop(page)
    if getattr(page, 'canvas_file_drop', None) is None and getattr(page, 'video', None) is not None:
        page.canvas_file_drop = CanvasFileDrop(page)
    from . import lottie_actions           # .json / .lottie animations, asked before the two above
    lottie_actions.install(page)
