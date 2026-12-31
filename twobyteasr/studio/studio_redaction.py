"""打码（马赛克 / 模糊 / 色块）：画布框选、自动跟踪、逐帧修正（2026-11-30）。

The page owns one ``RedactionController`` (``page._redaction``). Boxes live in
the target clip's ``effects["redactions"]`` (see ``media/redaction.py``); every
change is one ``media_graph_command`` on the page's undo stack.

The editor is a transparent widget over the video viewport. Native mpv video
sits under Qt widgets, so its outlines are mirrored into mpv as overlay slot
``REDACTION_OVERLAY_ID``; outside draw mode its mask covers only the boxes, so
clicks elsewhere still reach the caption and transform editors below.
"""
from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QRegion
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ..i18n import bind_text
from ..media import redaction as R
from ..playback.studio_mpv import REDACTION_OVERLAY_ID

KIND_LABELS = (("马赛克", "pixelate"), ("高斯模糊", "blur"), ("纯色块", "solid"))
HANDLE = 12.0
GREEN = QColor("#50E3A4")
AMBER = QColor("#F5B841")


class RedactionCanvas(QWidget):
    """Outlines, rubber-band drawing and drag correction over the video."""

    drawn = Signal(QRectF)
    edited = Signal(str, QRectF)
    picked = Signal(str)

    def __init__(self, video: QWidget) -> None:
        super().__init__(video)
        self.setObjectName("studioRedactionCanvas")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self._aspect = 16 / 9
        self._items: list[tuple[str, QRectF, bool]] = []
        self._draw_mode = False
        self._drag: dict[str, Any] | None = None
        self._published = False
        video.installEventFilter(self)
        self.hide()

    # -------------------------------------------------------------- geometry
    def set_video_size(self, width: int, height: int) -> None:
        if width > 0 and height > 0:
            aspect = float(width) / float(height)
            if abs(aspect - self._aspect) > 1e-6:
                self._aspect = aspect
                self._sync_geometry()

    def _sync_geometry(self) -> None:
        owner = self.parentWidget()
        if owner is None:
            return
        width, height = owner.width(), owner.height()
        fitted_w = min(width, height * self._aspect)
        fitted_h = fitted_w / self._aspect
        target = QRectF((width - fitted_w) / 2, (height - fitted_h) / 2, fitted_w, fitted_h).toRect()
        if self.geometry() != target:
            self.setGeometry(target)
            self._refresh()

    def eventFilter(self, watched, event) -> bool:
        from PySide6.QtCore import QEvent
        if watched is self.parentWidget() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._sync_geometry()
        return super().eventFilter(watched, event)

    # ----------------------------------------------------------------- state
    lent = False                    # the picture is in another window to be watched (``review_player``): nothing to edit on it

    def set_items(self, items, draw_mode: bool) -> None:
        items = [(str(i), QRectF(r), bool(s)) for i, r, s in items]
        if self._drag is not None and self._drag.get("mode") != "draw":
            return  # the dragged outline follows the mouse, not the timeline
        if items == self._items and draw_mode == self._draw_mode:
            self._stay_on_top()
            return
        self._items, self._draw_mode = items, bool(draw_mode)
        self._refresh()

    def _refresh(self) -> None:
        visible = (bool(self._items) or self._draw_mode) and not self.lent
        if not visible:
            self.hide()
            self._unpublish()
            return
        self._sync_geometry()
        if self._draw_mode:
            self.clearMask()
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            region = QRegion()
            for _, rect, _ in self._items:
                region = region.united(QRegion(rect.adjusted(-HANDLE, -HANDLE, HANDLE, HANDLE).toAlignedRect()))
            self.setMask(region)
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.show()
        self._stay_on_top()
        self.update()
        self._publish()

    def _stay_on_top(self) -> None:
        """Stay above the caption position overlay, which covers the whole
        video and raises itself on every sync; presses it ignores go to the
        video widget (and would move the clip) instead of this editor."""
        owner = self.parentWidget()
        if owner is not None and self.isVisible():
            siblings = [w for w in owner.children() if isinstance(w, QWidget)]
            if siblings and siblings[-1] is not self:
                self.raise_()

    def hideEvent(self, event) -> None:
        self._unpublish()
        super().hideEvent(event)

    # --------------------------------------------------------------- drawing
    def _outlines(self) -> QImage:
        image = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        drag = self._drag or {}
        for box_id, rect, selected in self._items:
            if drag.get("id") == box_id and "rect" in drag:
                rect = drag["rect"]
            pen = QPen(GREEN if selected else AMBER, 2.0)
            if not selected:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            if selected:
                corner = rect.bottomRight()
                painter.fillRect(QRectF(corner.x() - HANDLE / 2, corner.y() - HANDLE / 2, HANDLE, HANDLE), GREEN)
        if drag.get("mode") == "draw" and "rect" in drag:
            painter.setPen(QPen(GREEN, 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(80, 227, 164, 50))
            painter.drawRect(drag["rect"])
        painter.end()
        return image

    def paintEvent(self, event) -> None:
        owner = self.parentWidget()
        # Windows: the native mpv surface shows the mirrored overlay; a Qt
        # backend without that mirror paints the outlines here.
        if callable(getattr(owner, "publish_compositor_overlay", None)):
            return
        painter = QPainter(self)
        painter.drawImage(0, 0, self._outlines())

    def _publish(self) -> None:
        owner = self.parentWidget()
        publish = getattr(owner, "publish_compositor_overlay", None)
        if not callable(publish) or not self.isVisible() or self.width() < 2:
            return
        image = self._outlines()
        self._published = bool(publish(REDACTION_OVERLAY_ID, image, self.geometry(),
                                       source_bounds=image.rect(), context={"caller": "RedactionCanvas"}))

    def _unpublish(self) -> None:
        if not self._published:
            return
        remove = getattr(self.parentWidget(), "remove_compositor_overlay", None)
        if callable(remove):
            remove(REDACTION_OVERLAY_ID, force=True)
        self._published = False

    # ----------------------------------------------------------------- mouse
    def _hit(self, point: QPointF):
        for box_id, rect, selected in reversed(self._items):
            corner = rect.bottomRight()
            if selected and QRectF(corner.x() - HANDLE, corner.y() - HANDLE, HANDLE * 2, HANDLE * 2).contains(point):
                return box_id, rect, "resize"
        for box_id, rect, selected in reversed(self._items):
            if rect.contains(point):
                return box_id, rect, "move"
        return None

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = event.position()
        if self._draw_mode:
            self._drag = {"mode": "draw", "start": QPointF(point), "rect": QRectF(point, point)}
            self.grabMouse()
            event.accept()
            return
        hit = self._hit(point)
        if hit is None:
            event.ignore()
            return
        box_id, rect, mode = hit
        selected = next((s for i, _, s in self._items if i == box_id), False)
        if not selected:
            self.picked.emit(box_id)
            event.accept()
            return
        self._drag = {"mode": mode, "id": box_id, "start": QPointF(point), "origin": QRectF(rect), "rect": QRectF(rect)}
        self.grabMouse()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        point = event.position()
        delta = point - self._drag["start"]
        if self._drag["mode"] == "draw":
            self._drag["rect"] = QRectF(self._drag["start"], point).normalized()
        elif self._drag["mode"] == "move":
            self._drag["rect"] = self._drag["origin"].translated(delta)
        else:
            origin = self._drag["origin"]
            self._drag["rect"] = QRectF(origin.topLeft(), origin.size()).adjusted(0, 0, delta.x(), delta.y()).normalized()
        self.update()
        self._publish()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag is None or event.button() != Qt.MouseButton.LeftButton:
            return
        drag, self._drag = self._drag, None
        self.releaseMouse()
        rect = drag.get("rect", QRectF())
        if drag["mode"] == "draw":
            if rect.width() >= 6 and rect.height() >= 6:
                self.drawn.emit(rect)
        elif rect != drag["origin"]:
            self.edited.emit(drag["id"], rect)
        self._publish()
        event.accept()


class RedactionController(QObject):
    """The page's 打码 card, canvas editor, tracker runs and mpv filter."""

    track_progress = Signal(int, int, int)
    track_finished = Signal(int, object)

    def __init__(self, page) -> None:
        super().__init__(page)
        self.page = page
        self.canvas = RedactionCanvas(page.video)
        self.canvas.drawn.connect(self._drawn)
        self.canvas.edited.connect(self._edited)
        self.canvas.picked.connect(self._picked)
        self.selected_id = ""
        self.draw_mode = False
        self._boxes_raw: object = None
        self._boxes_value: list[dict] = []
        self._run = 0
        self._cancel: threading.Event | None = None
        self._tracking: dict[str, Any] | None = None
        self.track_progress.connect(self._progress)
        self.track_finished.connect(self._finished)
        from .published_caption_edit import after_stack
        getattr(page.undo_stack, 'documentIndexChanged', page.undo_stack.indexChanged).connect(lambda _index: after_stack(page,'redaction',self.follow_edit))

    # ------------------------------------------------------------ the target
    def target(self):
        """(track, clip, asset) the card edits: the selected clip under the
        playhead, else the lowest visible clip under the playhead."""
        page, project = self.page, self.page.project
        if project is None:
            return None, None, None
        playhead = int(page.timeline.playhead_ms)
        track, clip = page._selected_video_clip()

        def covers(item):
            return item is not None and item.enabled and item.timeline_in_ms <= playhead < item.timeline_out_ms

        if not covers(clip):
            track, clip = None, None
            for candidate in sorted(project.video_tracks, key=lambda t: t.z_index):
                if not candidate.enabled:
                    continue
                found = next((c for c in candidate.clips if covers(c)), None)
                if found is not None:
                    track, clip = candidate, found
                    break
        if clip is None:
            return None, None, None
        asset = next((a for a in project.media_pool if a.asset_id == clip.asset_id), None)
        if asset is None or (asset.video_metadata or {}).get("has_video") is False:
            return None, None, None
        return track, clip, asset

    def source_ms(self, clip) -> int:
        playhead = int(self.page.timeline.playhead_ms)
        rate = float(getattr(clip, "playback_rate", 1.0) or 1.0)
        return int(round(clip.source_in_ms + (playhead - clip.timeline_in_ms) * rate))

    def boxes(self, clip) -> list[dict]:
        if clip is None:
            return []
        raw = (clip.effects or {}).get("redactions")
        if raw is not self._boxes_raw:
            # Playback refreshes the canvas every tick: normalize once per list.
            self._boxes_raw, self._boxes_value = raw, R.normalize_redactions(raw)
        return self._boxes_value

    def _mapping(self, clip, asset):
        from ..playback.video_compositor import layer_geometry
        metadata = asset.video_metadata or {}
        layer = {"transform": vars(clip.transform)}
        layer["transform"] = dict(layer["transform"], **self.page._video_transform_preview_overrides.get(clip.id, {}))
        local, matrix = layer_geometry(self.canvas.width(), self.canvas.height(), layer,
                                       float(metadata.get("width") or 0), float(metadata.get("height") or 0))
        return local, matrix

    def _to_widget(self, clip, asset, rect) -> QRectF:
        local, matrix = self._mapping(clip, asset)
        x, y, w, h = rect
        source = QRectF(local.x() + x * local.width(), local.y() + y * local.height(),
                        w * local.width(), h * local.height())
        return matrix.mapRect(source)

    def _to_source(self, clip, asset, rect: QRectF):
        local, matrix = self._mapping(clip, asset)
        inverse, ok = matrix.inverted()
        if not ok or local.width() <= 0 or local.height() <= 0:
            return None
        mapped = inverse.mapRect(rect)
        return ((mapped.x() - local.x()) / local.width(), (mapped.y() - local.y()) / local.height(),
                mapped.width() / local.width(), mapped.height() / local.height())

    # -------------------------------------------------------------- commands
    def _write(self, label: str, boxes) -> None:
        track, clip, _asset = self.target()
        if clip is None:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import set_video_clip_redactions
        track_id, clip_id = track.id, clip.id
        boxes = [dict(b) for b in boxes]

        def mutate(working):
            # Boxes do not change timing or structure, so they are allowed on a
            # locked track (the recording's V1 is often locked).
            target = next(t for t in working.video_tracks if t.id == track_id)
            locked, target.locked = target.locked, False
            try:
                set_video_clip_redactions(working, track_id, clip_id, boxes)
            finally:
                target.locked = locked

        self.page._video_effects_preview_overrides.pop(clip_id, None)
        self.page.undo_stack.push(media_graph_command(self.page.project, label, mutate))
        self.refresh(sync=True)

    def _replace(self, label: str, box: dict) -> None:
        _track, clip, _asset = self.target()
        self._write(label, [box if b["id"] == box["id"] else b for b in self.boxes(clip)])

    def selected_box(self):
        _track, clip, _asset = self.target()
        return next((b for b in self.boxes(clip) if b["id"] == self.selected_id), None)

    # ------------------------------------------------------------ user acts
    def toggle_draw(self, checked: bool) -> None:
        track, clip, _asset = self.target()
        self.draw_mode = bool(checked) and clip is not None
        if checked and clip is None:
            self._status("把播放头移到视频片段上，再框选要打码的区域。")
        elif self.draw_mode:
            self._status("在画面上拖出一个框：盖住要遮住的人脸、ID 或聊天框。")
        self.refresh(sync=True)

    def _drawn(self, rect: QRectF) -> None:
        track, clip, asset = self.target()
        self.draw_mode = False
        self.page.redaction_draw.setChecked(False)
        if clip is None:
            return
        normalized = self._to_source(clip, asset, rect)
        if normalized is None:
            return
        now = self.source_ms(clip)
        box = R.normalize_redaction(dict(
            id=R.new_redaction_id(), kind=str(self.page.redaction_kind.currentData() or R.DEFAULT_KIND),
            strength=int(self.page.redaction_strength.value()), color=self._color(),
            start_ms=now, end_ms=max(now + 1, int(clip.source_out_ms)),
            keyframes=[dict(t=now, x=normalized[0], y=normalized[1], w=normalized[2], h=normalized[3])]))
        if box is None:
            return
        self.selected_id = box["id"]
        self._write("添加打码框", [*self.boxes(clip), box])
        self._status("已添加。点「从这里自动跟踪」让框跟着内容走；固定不动的区域（聊天框）不用跟踪。")

    def _edited(self, box_id: str, rect: QRectF) -> None:
        track, clip, asset = self.target()
        box = next((b for b in self.boxes(clip) if b["id"] == box_id), None)
        normalized = self._to_source(clip, asset, rect) if box is not None else None
        if normalized is None:
            return
        updated = R.set_keyframe(box, self.source_ms(clip), normalized)
        self._replace("调整打码位置", updated)
        self._status("已在这一帧修正位置（其余关键帧之间自动过渡）。")

    def _picked(self, box_id: str) -> None:
        self.selected_id = box_id
        self.refresh(sync=False)

    def delete_selected(self) -> None:
        _track, clip, _asset = self.target()
        boxes = self.boxes(clip)
        if not any(b["id"] == self.selected_id for b in boxes):
            return
        self._write("删除打码框", [b for b in boxes if b["id"] != self.selected_id])
        self.selected_id = ""
        self.refresh(sync=False)

    def effect_changed(self, *_args) -> None:
        if getattr(self, "_updating", False):
            return
        box = self.selected_box()
        if box is None:
            self._sync_color_visibility()
            return
        updated = dict(box, kind=str(self.page.redaction_kind.currentData() or box["kind"]),
                       strength=int(self.page.redaction_strength.value()), color=self._color())
        if updated != box:
            self._replace("调整打码效果", updated)
        self._sync_color_visibility()

    def effect_preview(self, *_args) -> None:
        if getattr(self, "_updating", False):
            return
        _track, clip, _asset = self.target()
        box = self.selected_box()
        if clip is None or box is None:
            return
        preview = [dict(b, strength=int(self.page.redaction_strength.value())) if b["id"] == box["id"] else b
                   for b in self.boxes(clip)]
        effects = dict(clip.effects or {}, redactions=preview)
        self.page._video_effects_preview_overrides[clip.id] = effects
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def pick_color(self) -> None:
        from ..caption_style.studio_fill_editors import pick_colour
        color = pick_colour(self.page, self._color(), "色块颜色", "打码 · 用这种颜色盖住框里的画面")
        if color is not None:
            self.page.redaction_color.setProperty("hex", color.name().upper())
            self.page.redaction_color.setStyleSheet(f"background: {color.name()}; border: 0; border-radius: 9px;")
            self.effect_changed()

    def _color(self) -> str:
        return str(self.page.redaction_color.property("hex") or R.DEFAULT_COLOR)

    def _sync_color_visibility(self) -> None:
        solid = str(self.page.redaction_kind.currentData() or "") == "solid"
        self.page.redaction_color_row.setVisible(solid)
        self.page.redaction_strength_row.setVisible(not solid)

    # -------------------------------------------------------------- tracking
    def toggle_tracking(self) -> None:
        if self._tracking is not None:
            if self._cancel is not None:
                self._cancel.set()
            return
        from ..media.redaction_tracker import opencv_available, track_box
        track, clip, asset = self.target()
        box = self.selected_box()
        if box is None:
            self._status("先在画面上框出要打码的区域，或在列表里选一个框。")
            return
        if not opencv_available():
            self._status("自动跟踪需要 OpenCV（opencv-python-headless），当前运行环境里没有。")
            return
        now = self.source_ms(clip)
        rect = R.rect_at(box, now)
        if rect is None:
            # Outside the box's span: start from the nearest keyframe position.
            nearest = min(box["keyframes"], key=lambda f: abs(f["t"] - now))
            rect = (nearest["x"], nearest["y"], nearest["w"], nearest["h"])
        self._run += 1
        run = self._run
        self._cancel = threading.Event()
        cancel = self._cancel
        fps = float((asset.video_metadata or {}).get("fps") or 30.0) or 30.0
        self._tracking = dict(run=run, track_id=track.id, clip_id=clip.id, box_id=box["id"], start=now,
                              place=(box["keyframes"], box["start_ms"], box["end_ms"]),
                              frame_ms=max(1, int(round(1000.0 / fps))))
        path, end = str(asset.canonical_source), int(clip.source_out_ms)
        self.page.redaction_track.setText("停止跟踪")
        self._status("正在跟踪…")

        def work():
            try:
                result = track_box(path, now, rect, end_ms=end, cancelled=cancel.is_set,
                                   progress=lambda done, total: self.track_progress.emit(run, done, total))
            except Exception as error:  # noqa: BLE001 - shown to the user
                from ..media.redaction_tracker import TrackResult
                result = TrackResult(status="error", message=f"跟踪失败：{error}")
            self.track_finished.emit(run, result)

        threading.Thread(target=work, name="redaction-tracker", daemon=True).start()

    def _progress(self, run: int, done: int, total: int) -> None:
        if self._tracking is None or run != self._tracking["run"]:
            return
        self._status(f"正在跟踪… {done / 1000:.1f} / {max(done, total) / 1000:.1f} 秒")

    def _finished(self, run: int, result) -> None:
        state = self._tracking
        if state is None or run != state["run"]:
            return
        self._tracking, self._cancel = None, None
        self.page.redaction_track.setText("从这里自动跟踪")
        track, clip, _asset = self.target()
        box = next((b for b in self.boxes(clip) if b["id"] == state["box_id"]), None) if clip else None
        if box is None or clip.id != state["clip_id"]:
            self._status("跟踪结束，但所选片段已经变了，结果没有写入。")
            return
        if (box["keyframes"], box["start_ms"], box["end_ms"]) != state["place"]:
            # Moved by hand (or undone) while the tracking ran: that is the newer wish.
            self._status("跟踪期间这个框改过，保留你改的位置，跟踪结果没有写入。需要的话再跟踪一次。")
            return
        frames = [f for f in result.keyframes if f["t"] >= state["start"]]
        if len(frames) < 2:
            self._status(result.message or "没有跟到可用的位置。")
            return
        kept = [f for f in box["keyframes"] if f["t"] < state["start"]]
        end = int(result.end_ms) + state["frame_ms"]
        updated = R.normalize_redaction(dict(box, keyframes=kept + frames, end_ms=end,
                                             start_ms=min(box["start_ms"], state["start"])))
        if updated is None:
            return
        self._replace("自动跟踪打码", updated)
        seconds = (int(result.end_ms) - state["start"]) / 1000.0
        self._status(f"跟踪了 {seconds:.1f} 秒（{len(frames)} 个关键帧）。{result.message}"
                     " 位置不对时，暂停到那一帧把框拖到正确位置即可；Ctrl+Z 可撤销。")

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel.set()

    # ------------------------------------------------------------ refreshing
    def _status(self, text: str) -> None:
        bind_text(self.page.redaction_status, text)

    def follow_edit(self) -> None:
        """The boxes after an edit. The picture is asked for again only if it is another one: a caption edit
        or an edit whose own publication asked already used to compose everything once more."""
        page = self.page
        now = page._composition_now(page.timeline.playhead_ms) if page.project is not None else None
        self.refresh(sync=now is None or now != getattr(page, "_composition_asked", None))

    def refresh(self, *, sync: bool) -> None:
        page = self.page
        if not hasattr(page, "redaction_list"):
            return
        track, clip, asset = self.target()
        boxes = self.boxes(clip)
        if boxes and not any(b["id"] == self.selected_id for b in boxes):
            self.selected_id = boxes[-1]["id"]
        self._updating = True
        try:
            page.redaction_list.blockSignals(True)
            page.redaction_list.clear()
            names = dict((value, label) for label, value in KIND_LABELS)
            for index, box in enumerate(boxes, 1):
                span = f"{box['start_ms'] / 1000:.1f}–{box['end_ms'] / 1000:.1f}s"
                page.redaction_list.addItem(f"框 {index} · {names[box['kind']]} · {span}", box["id"])
            index = page.redaction_list.findData(self.selected_id)
            page.redaction_list.setCurrentIndex(max(0, index))
            page.redaction_list.blockSignals(False)
            box = next((b for b in boxes if b["id"] == self.selected_id), None)
            if box is not None:
                page.redaction_kind.setCurrentIndex(max(0, page.redaction_kind.findData(box["kind"])))
                page.redaction_strength.blockSignals(True)
                page.redaction_strength.setValue(float(box["strength"]))
                page.redaction_strength.blockSignals(False)
                page.redaction_strength_slider.sync()
                page.redaction_color.setProperty("hex", box["color"])
                page.redaction_color.setStyleSheet(f"background: {box['color']}; border: 0; border-radius: 9px;")
        finally:
            self._updating = False
        has_clip, has_box = clip is not None, bool(boxes)
        page.redaction_draw.setEnabled(has_clip)
        page.redaction_list.setEnabled(has_box)
        page.redaction_delete.setEnabled(has_box)
        page.redaction_track.setEnabled(has_box or self._tracking is not None)
        page.redaction_card.setVisible(bool(boxes))
        page.redaction_card.set_summary(f"{len(boxes)} 个框")
        self._sync_color_visibility()
        self._update_canvas(clip, asset, boxes)
        if sync:
            page._sync_video_compositor(int(page.timeline.playhead_ms))

    def _update_canvas(self, clip, asset, boxes) -> None:
        overlay = getattr(self.page, "position_overlay", None)
        if overlay is not None:
            self.canvas.set_video_size(int(overlay.video_width or 0), int(overlay.video_height or 0))
        items = []
        snapshot = getattr(self.page.video, "playback_position_snapshot", None)
        playing = callable(snapshot) and not bool(snapshot().paused)
        # Outlines are for editing a paused frame; while playing, only the
        # boxes themselves (drawn into the video) move.
        if clip is not None and not playing:
            now = self.source_ms(clip)
            for box in boxes:
                rect = R.rect_at(box, now)
                if rect is not None:
                    items.append((box["id"], self._to_widget(clip, asset, rect), box["id"] == self.selected_id))
        self.canvas.set_items(items, self.draw_mode and clip is not None)

    def sync_playback(self, timeline_ms: int, layers, prepared) -> None:
        """Follow the playhead: canvas outlines and the mpv source filter."""
        track, clip, asset = self.target()
        self._update_canvas(clip, asset, self.boxes(clip))
        controller = getattr(self.page.video, "controller", None)
        post = getattr(controller, "post_set_redaction_filter", None)
        if not callable(post):
            return
        post(self._mpv_filter(layers or (), prepared))

    def _mpv_filter(self, layers, prepared) -> str:
        project = self.page.project
        if project is None:
            return ""
        if prepared is not None:
            # A cut preview plays one project-time file: map the base lane's
            # boxes from source time onto the timeline.
            base = next((layer for layer in layers if layer.get("primary_media")), None)
            if base is None:
                return ""
            # Every step asks this three times of the whole lane, 5,000 clips in a long film. The layers come from
            # this plan as well: it is another one as soon as a clip or its effects change.
            from ..playback.playback_plan import playback_plan
            known = vars(playback_plan(project)).setdefault("masked_clips", {})
            clips = known.get(base.get("track_id"))
            if clips is None:
                lane = next((t for t in project.video_tracks if t.id == base.get("track_id")), None)
                clips = known[base.get("track_id")] = [c for c in (lane.clips if lane else ())
                                                       if c.effects and c.enabled and c.effects.get("redactions")]
            entries = [(R.active_redactions(c.effects), c) for c in clips]
            # A list kept over an edit runs this many ms ahead of the timeline.
            ahead = getattr(getattr(self.page, "_cut_preview", None), "shift", 0)
            boxes = R.boxes_on_timeline([(b, c.source_in_ms, c.source_out_ms, c.timeline_in_ms + ahead,
                                          float(c.playback_rate or 1.0)) for b, c in entries if b])
            return R.mpv_redaction_filter(boxes, int(base.get("source_w") or 1920), int(base.get("source_h") or 1080))
        binding = (str(getattr(self.page, "_active_video_preview_track_id", "") or ""),
                   str(getattr(self.page, "_active_video_preview_clip_id", "") or ""))
        base = next((layer for layer in layers
                     if (str(layer.get("track_id")), str(layer.get("clip_id"))) == binding), None)
        if base is None:
            base = next((layer for layer in layers if layer.get("primary_media")), None)
        if base is None:
            return ""
        boxes = R.active_redactions(base.get("effects"))
        return R.mpv_redaction_filter(boxes, int(base.get("source_w") or 1920), int(base.get("source_h") or 1080))


def build_redaction_card(page, FoldCard, SegmentedControl, SliderValueRow, field_row) -> None:
    """The 打码 card in the video clip inspector."""
    from .studio_widgets import ScrubDoubleSpinBox
    card = FoldCard("旧工程打码", expanded=False)
    page.redaction_card = card
    body = card.body_layout
    page.redaction_draw = QPushButton("框选打码区域")
    page.redaction_draw.setObjectName("studioButton")
    page.redaction_draw.setProperty("softRole", "tint")
    page.redaction_draw.setProperty("softSize", "sm")
    page.redaction_draw.setCheckable(True)
    bind_text(page.redaction_draw, "在画面上拖一个框，盖住要遮住的人脸、ID 或聊天框", property="toolTip")
    page.redaction_track = QPushButton("从这里自动跟踪")
    page.redaction_track.setObjectName("studioButton")
    page.redaction_track.setProperty("softRole", "ghost")
    page.redaction_track.setProperty("softSize", "sm")
    bind_text(page.redaction_track, "从当前帧往后跟着框里的内容移动；跟丢时停在最后可信的位置", property="toolTip")
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(page.redaction_draw, 1)
    row.addWidget(page.redaction_track, 1)
    body.addLayout(row)
    page.redaction_list = QComboBox()
    page.redaction_delete = QPushButton("删除")
    page.redaction_delete.setObjectName("studioButton")
    page.redaction_delete.setProperty("softRole", "ghost")
    page.redaction_delete.setProperty("softSize", "sm")
    body.addLayout(field_row("框", (page.redaction_list, 1), (page.redaction_delete, 0)))
    page.redaction_kind = QComboBox()
    for label, value in KIND_LABELS:
        page.redaction_kind.addItem(label, value)
    page.redaction_kind.hide()
    page.redaction_kind_segments = SegmentedControl(page.redaction_kind)
    body.addLayout(field_row("效果", (page.redaction_kind_segments, 1)))
    page.redaction_strength = ScrubDoubleSpinBox()
    page.redaction_strength.setObjectName("redaction_strength")
    page.redaction_strength.setRange(1.0, 100.0)
    page.redaction_strength.setDecimals(0)
    page.redaction_strength.setValue(float(R.DEFAULT_STRENGTH))
    page.redaction_strength_slider = SliderValueRow("强度", page.redaction_strength, lambda: page._redaction.effect_changed())
    page.redaction_strength_row = page.redaction_strength_slider
    body.addWidget(page.redaction_strength_slider)
    page.redaction_color = QPushButton()
    page.redaction_color.setFixedSize(34, 34)
    page.redaction_color.setProperty("hex", R.DEFAULT_COLOR)
    page.redaction_color.setStyleSheet("background: #000000; border: 0; border-radius: 9px;")
    page.redaction_color_row = QWidget()
    color_layout = QHBoxLayout(page.redaction_color_row)
    color_layout.setContentsMargins(0, 0, 0, 0)
    color_layout.addLayout(field_row("颜色", (page.redaction_color, 0)))
    color_layout.addStretch(1)
    page.redaction_color_row.hide()
    body.addWidget(page.redaction_color_row)
    page.redaction_status = QLabel("框选后可自动跟踪；在任一帧拖动框可修正位置，Ctrl+Z 撤销。")
    page.redaction_status.setObjectName("softMeta")
    page.redaction_status.setWordWrap(True)
    body.addWidget(page.redaction_status)
    card.hide()  # The mask host adopts it when the inspector tabs are assembled.

    controller = RedactionController(page)
    page._redaction = controller
    page.redaction_draw.toggled.connect(controller.toggle_draw)
    page.redaction_track.clicked.connect(controller.toggle_tracking)
    page.redaction_delete.clicked.connect(controller.delete_selected)
    page.redaction_list.activated.connect(
        lambda index: (setattr(controller, "selected_id", str(page.redaction_list.itemData(index) or "")),
                       controller.refresh(sync=False)))
    page.redaction_kind.activated.connect(controller.effect_changed)
    page.redaction_kind.currentIndexChanged.connect(lambda _i: controller._sync_color_visibility())
    page.redaction_strength.valueChanged.connect(controller.effect_preview)
    page.redaction_strength.editingFinished.connect(controller.effect_changed)
    page.redaction_strength.scrubFinished.connect(controller.effect_changed)
    page.redaction_color.clicked.connect(controller.pick_color)
    controller.refresh(sync=False)


__all__ = ["RedactionCanvas", "RedactionController", "build_redaction_card"]
