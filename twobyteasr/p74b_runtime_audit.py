"""Environment-gated P7.4B production quick-start Runtime audit.

This driver executes inside the real ``quick_start.py`` process. It provides
formal headed automation evidence only and never claims user-operated acceptance.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Mapping

import psutil
from PIL import Image
from PySide6.QtCore import QPoint, QThread, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from .studio_project import load_project
from .style_resolution import resolve_cue_visual
from .visual_runtime import VisualOwner
from .window_audit import qt_top_level_widgets, win32_top_level_windows


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * fraction) - 1))
    return round(ordered[index], 3)


def _stats(values: list[float]) -> dict[str, float | int | None]:
    return {
        "count": len(values),
        "p50": _percentile(values, 0.50),
        "p95": _percentile(values, 0.95),
        "max": round(max(values), 3) if values else None,
    }


def _transform(clip) -> dict[str, object]:
    return dict(vars(clip.transform))


class P74BRuntimeAudit:
    """Exercise P7.4B production widgets, media decoders, and persistence."""

    def __init__(self, window, output_dir: str | os.PathLike[str]) -> None:
        self.window = window
        self.page = window.studio_page
        self.app = QApplication.instance()
        self.output = Path(output_dir).resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.screenshots = self.output / "screenshots"
        self.screenshots.mkdir(exist_ok=True)
        self.result_path = self.output / "runtime-result.json"
        self.result: dict[str, Any] = {
            "schema": "2byteasr.p74b-runtime-audit.v1",
            "evidence_class": "FORMAL HEADED QUICK_START RUNTIME",
            "real_user_click": False,
            "started_at": time.time(),
            "phases": {},
            "checks": {},
            "errors": [],
        }
        self._action = ""
        self._gui_thread_mpv_sends: list[dict[str, object]] = []
        self._original_send = None

    def start(self) -> None:
        QTimer.singleShot(0, self._run)

    def _pump(self, milliseconds: int) -> None:
        deadline = time.perf_counter() + max(0, int(milliseconds)) / 1000.0
        while time.perf_counter() < deadline:
            self.app.processEvents()
            remaining = max(1, round((deadline - time.perf_counter()) * 1000))
            QTest.qWait(min(10, remaining))

    def _wait(self, predicate, timeout: float, label: str) -> float:
        started = time.perf_counter()
        while time.perf_counter() - started < timeout:
            self.app.processEvents()
            if predicate():
                return round((time.perf_counter() - started) * 1000.0, 3)
            QTest.qWait(10)
        raise TimeoutError(f"{label} not ready after {timeout:.1f}s")

    def _write(self) -> None:
        self.result_path.write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    def _capture(self, widget, name: str) -> dict[str, object]:
        target = self.screenshots / f"{name}.png"
        pixmap = widget.grab()
        if pixmap.isNull() or not pixmap.save(str(target), "PNG"):
            raise RuntimeError(f"capture failed: {target}")
        return {
            "path": str(target),
            "logical_size": [widget.width(), widget.height()],
            "pixels": [pixmap.width(), pixmap.height()],
            "dpr": float(widget.devicePixelRatioF()),
        }

    def _instrument_mpv_send(self) -> None:
        controller = self.page.video.controller
        original = getattr(controller, "_send", None)
        if not callable(original):
            return
        self._original_send = original
        gui_thread = self.app.thread()

        def wrapped(command, *args, **kwargs):
            if self._action and QThread.currentThread() is gui_thread:
                self._gui_thread_mpv_sends.append({
                    "phase": self._action,
                    "command": list(command) if isinstance(command, (list, tuple)) else str(command),
                    "at": time.perf_counter(),
                })
            return original(command, *args, **kwargs)

        controller._send = wrapped

    def _restore_mpv_send(self) -> None:
        controller = getattr(self.page.video, "controller", None)
        if controller is not None and self._original_send is not None:
            controller._send = self._original_send
        self._original_send = None

    def _cue(self):
        return next(item for item in self.page.project.cues if item.id == "p74b-cue")

    def _secondary(self):
        track = next(item for item in self.page.project.video_tracks if item.id == "V2")
        return track, track.clips[0]

    @staticmethod
    def _appearance(project, cue) -> dict[str, object]:
        style = resolve_cue_visual(project, cue).style
        return {
            "font": style.font_family,
            "size": style.font_size,
            "fill": style.primary_color,
            "outline": style.outline_color,
            "outline_width": style.outline_width,
            "shadow": style.shadow,
        }

    def _timeline_select_v2(self) -> dict[str, object]:
        page = self.page
        timeline = page.timeline
        timeline.set_playhead(1_000)
        page._sync_multitrack_preview_at(1_000)
        self._wait(
            lambda: page.video_compositor.isVisible(), 8.0, "two-video compositor"
        )
        lanes = timeline._video_track_rects()
        speakers, translation, _waveform = timeline._track_layout()
        subtitle_bottom = max(
            [rect.bottom() for rect in speakers.values()]
            + ([translation.bottom()] if translation is not None else [])
        )
        point = QPoint(
            min(
                timeline._content_right() - 12,
                max(
                    timeline.TRACK_HEADER_WIDTH + 12,
                    round(timeline._time_to_x(1_000)),
                ),
            ),
            round(lanes["V2"].center().y()),
        )
        attempt = {
            "timeline_size": [timeline.width(), timeline.height()],
            "visible": timeline.isVisible(),
            "visible_start_ms": timeline.visible_start_ms,
            "visible_duration_ms": timeline.visible_duration_ms,
            "click": [point.x(), point.y()],
            "click_ms": timeline._x_to_time(point.x()),
            "v2_lane": list(lanes["V2"].getRect()),
            "v2_clip_id": self._secondary()[1].id,
            "selection_before": [
                timeline.selected_video_track_id,
                timeline.selected_video_clip_id,
            ],
        }
        self.result["timeline_attempt"] = attempt
        self._write()
        self._action = "timeline_select_v2"
        QTest.mousePress(timeline, Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseRelease(timeline, Qt.MouseButton.LeftButton, pos=point)
        self._action = ""
        attempt["selection_after"] = [
            timeline.selected_video_track_id,
            timeline.selected_video_clip_id,
        ]
        self._write()
        track, clip = self._secondary()
        self._wait(
            lambda: timeline.selected_video_clip_id == clip.id,
            3.0,
            "V2 Timeline selection",
        )
        self._wait(
            lambda: clip.id in page.video_compositor._layer_polygons,
            8.0,
            "V2 decoded frame",
        )
        return {
            "click": [point.x(), point.y()],
            "speaker_lanes": {
                key: list(rect.getRect()) for key, rect in speakers.items()
            },
            "video_lanes": {
                key: list(rect.getRect()) for key, rect in lanes.items()
            },
            "subtitle_bottom": subtitle_bottom,
            "video_top": min(rect.top() for rect in lanes.values()),
            "selected_track_id": timeline.selected_video_track_id,
            "selected_clip_id": timeline.selected_video_clip_id,
            "context_label": page.video_transform_selection_label.text(),
        }

    def _drag_video(self) -> dict[str, object]:
        page = self.page
        scene = page.video_compositor
        track, clip = self._secondary()
        before_move = _transform(clip)
        polygon = scene._layer_polygons[clip.id]
        start = polygon.boundingRect().center().toPoint()
        end = start + QPoint(-46, 38)
        self._action = "video_canvas_move"
        QTest.mousePress(scene, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(scene, end, delay=16)
        QTest.mouseRelease(scene, Qt.MouseButton.LeftButton, pos=end)
        self._action = ""
        self._wait(
            lambda: _transform(self._secondary()[1]) != before_move,
            3.0,
            "V2 move commit",
        )
        after_move = _transform(self._secondary()[1])
        self._pump(120)
        bounds = scene._layer_polygons[clip.id].boundingRect()
        resize_start = bounds.bottomRight().toPoint()
        resize_end = resize_start + QPoint(42, 28)
        self._action = "video_canvas_resize"
        QTest.mousePress(scene, Qt.MouseButton.LeftButton, pos=resize_start)
        QTest.mouseMove(scene, resize_end, delay=16)
        QTest.mouseRelease(scene, Qt.MouseButton.LeftButton, pos=resize_end)
        self._action = ""
        self._wait(
            lambda: _transform(self._secondary()[1]) != after_move,
            3.0,
            "V2 resize commit",
        )
        after_resize = _transform(self._secondary()[1])

        self._action = "video_transform_undo"
        QTest.keyClick(page, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self._action = ""
        self._wait(
            lambda: _transform(self._secondary()[1]) == after_move,
            3.0,
            "V2 transform undo",
        )
        after_undo = _transform(self._secondary()[1])
        self._action = "video_transform_redo"
        QTest.keyClick(page, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self._action = ""
        self._wait(
            lambda: _transform(self._secondary()[1]) == after_resize,
            3.0,
            "V2 transform redo",
        )
        return {
            "move_points": [[start.x(), start.y()], [end.x(), end.y()]],
            "resize_points": [
                [resize_start.x(), resize_start.y()],
                [resize_end.x(), resize_end.y()],
            ],
            "before": before_move,
            "after_move": after_move,
            "after_resize": after_resize,
            "after_undo": after_undo,
            "after_redo": _transform(self._secondary()[1]),
        }

    def _select_subtitle_and_preset(self) -> dict[str, object]:
        page = self.page
        table = page.cue_table
        index = page.cue_model.index(0, 1)
        table.scrollTo(index)
        point = table.visualRect(index).center()
        self._action = "cue_table_select"
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self._action = ""
        self._wait(lambda: page.selected_cue_id == "p74b-cue", 3.0, "cue selection")
        page.context_drawer.setCurrentIndex(2)
        self._pump(100)
        preset_index = page.style_preset.findData("polar-bear")
        if preset_index < 0:
            raise RuntimeError("polar-bear preset missing from production combo")
        page.style_preset.showPopup()
        self._pump(80)
        view = page.style_preset.view()
        popup_index = page.style_preset.model().index(preset_index, 0)
        view.setCurrentIndex(popup_index)
        self._action = "preset_popup_activate"
        QTest.keyClick(view, Qt.Key.Key_Return)
        self._action = ""
        self._wait(
            lambda: self._cue().base_preset_id == "polar-bear",
            3.0,
            "polar-bear preset application",
        )
        transform_precondition = {
            "paused_before": bool(page.video.playback_position_snapshot().paused),
            "toggle_checked_before": bool(page.position_edit_button.isChecked()),
            "overlay_visible_before": bool(page.position_overlay.isVisible()),
        }
        if not page.video.playback_position_snapshot().paused:
            self._action = "pause_for_subtitle_transform"
            QTest.mouseClick(page.play_button, Qt.MouseButton.LeftButton)
            self._action = ""
            self._wait(
                lambda: page.video.playback_position_snapshot().paused,
                3.0,
                "pause for subtitle Transform",
            )
        if not page.position_edit_button.isChecked():
            self._action = "enable_subtitle_transform"
            QTest.mouseClick(page.position_edit_button, Qt.MouseButton.LeftButton)
            self._action = ""
        page.timeline.set_playhead(1_000)
        page._sync_multitrack_preview_at(1_000)
        page.select_cue("p74b-cue")
        page.ensure_active_subtitle_renderer(reason="p74b_before_subtitle_drag")
        self._wait(
            lambda: (
                page.advanced_cue_overlay.isVisible()
                and not page.advanced_cue_overlay._display_source.isNull()
            ),
            8.0,
            "promoted subtitle pixels",
        )
        self._wait(
            lambda: page.position_overlay.isVisible(),
            3.0,
            "subtitle Transform chrome",
        )
        return {
            "table_click": [point.x(), point.y()],
            "preset_index": preset_index,
            "combo_data": str(page.style_preset.currentData() or ""),
            "base_preset_id": self._cue().base_preset_id,
            "video_selection_after_cue": page.timeline.selected_video_clip_id,
            "video_handles_after_cue": page.video_compositor._selected_clip_id,
            "transform_precondition": transform_precondition,
        }

    def _stroke_sample(self, name: str) -> dict[str, object]:
        page = self.page
        target = self.screenshots / f"stroke-{name}.png"
        pixmap = page.advanced_cue_overlay._display_source
        if pixmap.isNull() or not pixmap.save(str(target), "PNG"):
            raise RuntimeError(f"subtitle source capture failed: {name}")
        with Image.open(target) as opened:
            rgba = opened.convert("RGBA")
            bbox = rgba.getchannel("A").getbbox()
            if bbox is None:
                raise RuntimeError(f"subtitle source was transparent: {name}")
            normalized = rgba.crop(bbox)
            pixels = list(normalized.getdata())
            visible = [pixel for pixel in pixels if pixel[3] >= 32]
            dark = sum(1 for red, green, blue, alpha in visible if max(red, green, blue) <= 80 and alpha >= 128)
            bright = sum(1 for red, green, blue, alpha in visible if min(red, green, blue) >= 180 and alpha >= 128)
            digest = hashlib.sha256(normalized.tobytes()).hexdigest()
        trace = page.subtitle_visibility_trace(reason=f"p74b_stroke_{name}")
        return {
            "name": name,
            "path": str(target),
            "normalized_hash": digest,
            "normalized_size": list(normalized.size),
            "alpha_bbox": list(bbox),
            "visible_pixels": len(visible),
            "dark_stroke_pixels": dark,
            "bright_fill_pixels": bright,
            "stroke_proxy": round(dark / max(1, bright), 6),
            "owner": trace["foreground_owner"],
            "owner_count": trace["foreground_owner_count"],
            "native_track_visible": trace["native_track_visible"],
            "overlay_ids": trace["mpv_compositor_overlay_ids"],
        }

    def _drag_subtitle(self) -> dict[str, object]:
        page = self.page
        cue = self._cue()
        before_transform = dict(cue.transform)
        before_appearance = self._appearance(page.project, cue)
        overlay = page.position_overlay
        start = overlay._subtitle_rect().center().toPoint()
        midpoint = start + QPoint(15, 0)
        end = start + QPoint(30, 0)
        samples = []
        self._action = "subtitle_canvas_drag"
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=start)
        self._pump(30)
        samples.append(self._stroke_sample("begin"))
        QTest.mouseMove(overlay, midpoint, delay=16)
        self._pump(80)
        samples.append(self._stroke_sample("mid-drag"))
        QTest.mouseMove(overlay, end, delay=16)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=end)
        self._pump(60)
        samples.append(self._stroke_sample("end"))
        self._action = ""
        self._pump(650)
        page.ensure_active_subtitle_renderer(reason="p74b_drag_settled")
        samples.append(self._stroke_sample("settled"))
        cue = self._cue()
        after_transform = dict(cue.transform)
        after_appearance = self._appearance(page.project, cue)
        after_preset = cue.base_preset_id

        self._action = "subtitle_transform_undo"
        QTest.keyClick(page, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self._action = ""
        self._wait(
            lambda: dict(self._cue().transform) == before_transform,
            3.0,
            "subtitle transform undo",
        )
        after_undo = dict(self._cue().transform)
        self._action = "subtitle_transform_redo"
        QTest.keyClick(page, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self._action = ""
        self._wait(
            lambda: dict(self._cue().transform) == after_transform,
            3.0,
            "subtitle transform redo",
        )
        return {
            "points": [
                [start.x(), start.y()], [midpoint.x(), midpoint.y()], [end.x(), end.y()]
            ],
            "before_transform": before_transform,
            "after_transform": after_transform,
            "after_undo": after_undo,
            "after_redo": dict(self._cue().transform),
            "before_appearance": before_appearance,
            "after_appearance": after_appearance,
            "base_preset_id": after_preset,
            "combo_data": str(page.style_preset.currentData() or ""),
            "samples": samples,
        }

    def _performance(self) -> dict[str, object]:
        page = self.page
        scene = page.video_compositor
        scene.reset_performance_samples()
        timer_samples: list[int] = []
        timer = QTimer(self.page)
        timer.setInterval(10)
        timer.timeout.connect(lambda: timer_samples.append(time.perf_counter_ns()))
        timer.start()
        if page.video.playback_position_snapshot().paused:
            self._action = "performance_play"
            QTest.mouseClick(page.play_button, Qt.MouseButton.LeftButton)
            self._action = ""
        self._pump(4_200)
        if not page.video.playback_position_snapshot().paused:
            self._action = "performance_pause"
            QTest.mouseClick(page.play_button, Qt.MouseButton.LeftButton)
            self._action = ""
        timer.stop()
        intervals = [
            (right - left) / 1_000_000.0
            for left, right in zip(timer_samples, timer_samples[1:])
            if right > left
        ]
        return {
            "secondary_video": scene.performance_snapshot(),
            "event_loop_intervals_ms": _stats(intervals),
            "timer_samples": len(timer_samples),
        }

    def _save_final_composite(self) -> dict[str, object]:
        page = self.page
        raw = self.screenshots / "final-raw-mpv-video.png"
        raw.unlink(missing_ok=True)
        page.video.controller.screenshot_to_file(raw, mode="video")
        self._wait(raw.is_file, 5.0, "raw mpv video capture")
        scene_capture = self._capture(page.video_compositor, "final-v2-layer")
        subtitle_capture = self._capture(page.advanced_cue_overlay, "final-subtitle-layer")
        transform_capture = self._capture(page.position_overlay, "final-transform-layer-full")
        target = self.screenshots / "final-production-composite.png"
        with Image.open(raw) as opened:
            composite = opened.convert("RGBA")
        for path in (scene_capture["path"], subtitle_capture["path"]):
            with Image.open(path) as opened:
                layer = opened.convert("RGBA").resize(composite.size, Image.Resampling.LANCZOS)
            composite.alpha_composite(layer)
        with Image.open(transform_capture["path"]) as opened:
            full_transform = opened.convert("RGBA")
        transform_visible_pixels = sum(
            1 for *_, alpha in full_transform.getdata() if alpha >= 32
        )
        content = page.position_overlay._content_rect()
        scale_x = full_transform.width / max(1, page.position_overlay.width())
        scale_y = full_transform.height / max(1, page.position_overlay.height())
        box = (
            round(content.left() * scale_x),
            round(content.top() * scale_y),
            round(content.right() * scale_x),
            round(content.bottom() * scale_y),
        )
        transform = full_transform.crop(box).resize(composite.size, Image.Resampling.LANCZOS)
        composite.alpha_composite(transform)
        composite.convert("RGB").save(target, "PNG")
        pixels = list(composite.convert("RGB").getdata())
        blue = sum(1 for red, green, value in pixels if value >= 90 and value > red * 1.25 and value > green * 1.25)
        magenta = sum(1 for red, green, blue_value in pixels if red >= 100 and blue_value >= 90 and green * 1.35 < min(red, blue_value))
        white = sum(1 for red, green, blue_value in pixels if min(red, green, blue_value) >= 220)
        green = sum(1 for red, green_value, blue_value in pixels if green_value >= 120 and green_value > red * 1.25 and green_value > blue_value * 1.1)
        return {
            "raw_mpv": str(raw),
            "v2_layer": scene_capture,
            "subtitle_layer": subtitle_capture,
            "transform_layer": transform_capture,
            "composite": str(target),
            "pixels": list(composite.size),
            "color_proxies": {
                "v1_blue": blue,
                "v2_magenta": magenta,
                "subtitle_white": white,
                "transform_green": green,
                "transform_visible": transform_visible_pixels,
            },
        }

    def _inventory(self) -> dict[str, object]:
        process = psutil.Process()
        children = []
        for child in process.children(recursive=True):
            try:
                children.append({
                    "pid": child.pid,
                    "name": child.name(),
                    "cmdline": child.cmdline(),
                    "running": child.is_running(),
                })
            except (psutil.Error, OSError):
                pass
        pids = {os.getpid(), *(item["pid"] for item in children)}
        return {
            "pid": os.getpid(),
            "process_name": process.name(),
            "threads": [thread.name for thread in threading.enumerate()],
            "children": children,
            "qt_top_levels": qt_top_level_widgets(self.app),
            "win32_top_levels": win32_top_level_windows(pids=pids),
            "gui_thread_mpv_sends": list(self._gui_thread_mpv_sends),
        }

    def _run(self) -> None:
        try:
            self._wait(lambda: self.page.project is not None, 20.0, "P7.4B project")
            self._wait(
                lambda: (
                    self.page.video.controller is not None
                    and self.page.video.controller.running
                ),
                20.0,
                "real mpv",
            )
            self.result["fixture"] = {
                "project": str(self.page.project_path),
                "media": self.page.project.media.path,
                "tracks": [track.id for track in self.page.project.video_tracks],
                "speakers": [speaker.id for speaker in self.page.project.speakers],
                "cues": [cue.id for cue in self.page.project.cues],
            }
            self._instrument_mpv_send()
            timeline = self._timeline_select_v2()
            video_transform = self._drag_video()
            selection = self._select_subtitle_and_preset()
            subtitle_transform = self._drag_subtitle()
            performance = self._performance()

            self._action = "save_project"
            QTest.mouseClick(self.page.save_button, Qt.MouseButton.LeftButton)
            self._action = ""
            self._wait(lambda: not self.page.save_state.text().startswith("正在"), 5.0, "save")
            expected_video = dict(video_transform["after_resize"])
            expected_subtitle = dict(subtitle_transform["after_transform"])
            project_path = Path(self.page.project_path)
            on_disk = load_project(project_path)
            disk_v2 = next(track for track in on_disk.video_tracks if track.id == "V2").clips[0]
            disk_cue = next(cue for cue in on_disk.cues if cue.id == "p74b-cue")

            self.page.open_project(project_path)
            self._wait(lambda: self.page.project is not None, 8.0, "project reopen")
            if not self.page.video.playback_position_snapshot().paused:
                self._action = "reopen_pause"
                QTest.mouseClick(self.page.play_button, Qt.MouseButton.LeftButton)
                self._action = ""
                self._wait(
                    lambda: self.page.video.playback_position_snapshot().paused,
                    3.0,
                    "reopened pause",
                )
            self._action = "reopen_seek"
            self.page._seek(1.0)
            self._action = ""
            self._wait(
                lambda: abs(int(self.page.timeline.playhead_ms) - 1_000) <= 80,
                5.0,
                "reopened seek",
            )
            self.page._sync_multitrack_preview_at(1_000)
            self.page.select_cue("p74b-cue")
            if not self.page.position_edit_button.isChecked():
                self._action = "reopen_enable_subtitle_transform"
                QTest.mouseClick(
                    self.page.position_edit_button, Qt.MouseButton.LeftButton
                )
                self._action = ""
            self.page.ensure_active_subtitle_renderer(reason="p74b_reopen")
            self._wait(
                lambda: self.page.video_compositor.isVisible(), 8.0, "reopened compositor"
            )
            self._wait(
                lambda: self.page.position_overlay.isVisible(), 3.0, "reopened transform"
            )
            reopened_track, reopened_clip = self._secondary()
            reopened_cue = self._cue()
            persistence = {
                "disk_video_transform": _transform(disk_v2),
                "disk_subtitle_transform": dict(disk_cue.transform),
                "disk_preset_id": disk_cue.base_preset_id,
                "reopened_video_transform": _transform(reopened_clip),
                "reopened_subtitle_transform": dict(reopened_cue.transform),
                "reopened_preset_id": reopened_cue.base_preset_id,
                "expected_video_transform": expected_video,
                "expected_subtitle_transform": expected_subtitle,
                "video_track_id": reopened_track.id,
            }
            final_composite = self._save_final_composite()
            full_window = self._capture(self.window, "final-headed-window")
            visibility = self.page.subtitle_visibility_trace(reason="p74b_final")
            inventory = self._inventory()
            samples = subtitle_transform["samples"]
            stroke_hashes = {sample["normalized_hash"] for sample in samples}
            stroke_sizes = {tuple(sample["normalized_size"]) for sample in samples}
            stroke_proxies = [float(sample["stroke_proxy"]) for sample in samples]
            owners = {sample["owner"] for sample in samples}
            frame = performance["secondary_video"]
            event_loop = performance["event_loop_intervals_ms"]
            colors = final_composite["color_proxies"]

            self.result["phases"] = {
                "timeline": timeline,
                "video_transform": video_transform,
                "selection_and_preset": selection,
                "subtitle_transform": subtitle_transform,
                "performance": performance,
                "persistence": persistence,
                "final_composite": final_composite,
                "full_window": full_window,
                "visibility": visibility,
            }
            self.result["runtime_inventory"] = inventory
            self.result["checks"] = {
                "timeline_speaker_video_lanes_separate": (
                    set(timeline["speaker_lanes"]) == {"S01", "S02"}
                    and timeline["subtitle_bottom"] <= timeline["video_top"]
                ),
                "timeline_v2_selected_by_qtest": (
                    timeline["selected_track_id"] == "V2"
                    and bool(timeline["selected_clip_id"])
                ),
                "video_move_and_resize_committed": (
                    video_transform["before"] != video_transform["after_move"]
                    and video_transform["after_move"] != video_transform["after_resize"]
                ),
                "video_transform_undo_redo": (
                    video_transform["after_undo"] == video_transform["after_move"]
                    and video_transform["after_redo"] == video_transform["after_resize"]
                ),
                "selection_domains_exclusive": (
                    selection["video_selection_after_cue"] == ""
                    and selection["video_handles_after_cue"] == ""
                ),
                "polar_bear_identity_retained": (
                    subtitle_transform["base_preset_id"] == "polar-bear"
                    and subtitle_transform["combo_data"] == "polar-bear"
                ),
                "subtitle_appearance_stable": (
                    subtitle_transform["before_appearance"]
                    == subtitle_transform["after_appearance"]
                ),
                "subtitle_transform_undo_redo": (
                    subtitle_transform["after_undo"] == subtitle_transform["before_transform"]
                    and subtitle_transform["after_redo"] == subtitle_transform["after_transform"]
                ),
                "stroke_source_stable": len(stroke_hashes) == 1 and len(stroke_sizes) == 1,
                "stroke_proxy_stable": (
                    max(stroke_proxies) - min(stroke_proxies) <= 0.02
                ),
                "drag_owner_advanced_live_stable": (
                    owners == {VisualOwner.ADVANCED_LIVE.value}
                    and all(sample["owner_count"] == 1 for sample in samples)
                ),
                "native_subtitle_suppressed_during_composition": all(
                    not sample["native_track_visible"] for sample in samples
                ),
                "secondary_preview_at_least_30fps": float(frame["fps"] or 0.0) >= 30.0,
                "secondary_interval_p95_measured": (
                    frame["interval_p95_ms"] is not None
                ),
                "event_loop_p95_under_40ms": (
                    event_loop["p95"] is not None and float(event_loop["p95"]) < 40.0
                ),
                "action_phase_gui_thread_mpv_send_zero": not self._gui_thread_mpv_sends,
                "save_reopen_video_transform": (
                    persistence["disk_video_transform"] == expected_video
                    and persistence["reopened_video_transform"] == expected_video
                ),
                "save_reopen_subtitle_transform_and_preset": (
                    persistence["disk_subtitle_transform"] == expected_subtitle
                    and persistence["reopened_subtitle_transform"] == expected_subtitle
                    and persistence["disk_preset_id"] == "polar-bear"
                    and persistence["reopened_preset_id"] == "polar-bear"
                ),
                "final_z_order_contract": (
                    visibility["z_order"]
                    == "mpv V1 < Qt V2+ < subtitle foreground < transform"
                    and visibility["foreground_owner_count"] == 1
                    and visibility["transform_visible"]
                ),
                "final_composite_has_v1_v2_subtitle_transform": (
                    colors["v1_blue"] > 1_000
                    and colors["v2_magenta"] > 1_000
                    and colors["subtitle_white"] > 100
                    and colors["transform_visible"] > 1_000
                ),
            }
            self.result["accepted"] = all(self.result["checks"].values())
        except Exception as exc:
            self.result["errors"].append(f"{type(exc).__name__}: {exc}")
            self.result["accepted"] = False
        finally:
            self._action = ""
            self._restore_mpv_send()
            self.result["finished_at"] = time.time()
            self.result["duration_seconds"] = round(
                self.result["finished_at"] - self.result["started_at"], 3
            )
            self._write()
            QTimer.singleShot(250, self.window.close)
            QTimer.singleShot(12_000, self.app.quit)


__all__ = ["P74BRuntimeAudit"]
