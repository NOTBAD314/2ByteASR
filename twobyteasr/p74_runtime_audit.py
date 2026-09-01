"""Environment-gated P7.4 production quick-start Runtime audit.

The driver runs inside the real ``quick_start.py`` process. It is automated
headed evidence and never a claim of user-operated acceptance.
"""

from __future__ import annotations

import copy
import json
import math
import os
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Callable

import psutil
from PIL import Image
from PySide6.QtCore import QPoint, QThread, Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from .advanced_live_renderer import render_live_snapshot
from .main_ui_dialogs import DialogSurface
from .studio_commands import cue_by_id
from .studio_media_commands import media_graph_command
from .studio_media_pool import (
    add_media_asset,
    add_video_clip,
    create_video_track,
    reorder_video_track,
)
from .studio_project import autosave_path, load_project, save_project
from .style_resolution import resolve_cue_visual
from .visual_design_graph import comic_burst_graph, glitch_graph, style_recipe_from_graph
from .window_audit import qt_top_level_widgets, win32_top_level_windows


ROOT = Path(__file__).resolve().parents[1]
SECONDARY_MEDIA = ROOT / "tmp" / "p72" / "media" / "p72-6h.mp4"


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(item) for item in values)
    index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * fraction) - 1))
    return round(ordered[index], 3)


def _stats(values: list[float]) -> dict[str, float | int | None]:
    return {
        "count": len(values),
        "p50": _percentile(values, 0.50),
        "p95": _percentile(values, 0.95),
        "max": round(max(values), 3) if values else None,
    }


class P74RuntimeAudit:
    """Drive P7.4 correctness and workflow checks in the production process."""

    def __init__(self, window, output_dir: str | os.PathLike[str], *, mode: str = "full") -> None:
        self.window = window
        self.page = window.studio_page
        self.app = QApplication.instance()
        self.mode = "ui" if str(mode).strip().lower() == "ui" else "full"
        self.output = Path(output_dir).resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.screenshots = self.output / "screenshots"
        self.screenshots.mkdir(exist_ok=True)
        self.result_path = self.output / "runtime-result.json"
        self.result: dict[str, Any] = {
            "schema": "2byteasr.p74-runtime-audit.v1",
            "evidence_class": "FORMAL HEADED QUICK_START RUNTIME",
            "real_user_click": False,
            "mode": self.mode,
            "matrix_target": {
                "resolution": os.environ.get("TWOBYTEASR_P74_TARGET_RESOLUTION", ""),
                "dpi_percent": os.environ.get("TWOBYTEASR_P74_TARGET_DPI", ""),
                "startup_size": os.environ.get("TWOBYTEASR_STARTUP_SIZE", ""),
            },
            "started_at": time.time(),
            "phases": {},
            "checks": {},
            "errors": [],
        }
        self._action = ""
        self._sync_ipc: list[dict[str, Any]] = []
        self._original_preferences: Callable[[], dict[str, object]] | None = None
        self._original_save_state_set_text: Callable[[str], None] | None = None

    def start(self) -> None:
        QTimer.singleShot(0, self._run)

    def _pump(self, milliseconds: int) -> None:
        deadline = time.perf_counter() + max(0, milliseconds) / 1000.0
        while time.perf_counter() < deadline:
            self.app.processEvents()
            QTest.qWait(min(10, max(1, round((deadline - time.perf_counter()) * 1000))))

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

    def _capture(self, widget, name: str) -> dict[str, Any]:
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

    @staticmethod
    def _channel_luminance(value: int) -> float:
        channel = max(0.0, min(1.0, float(value) / 255.0))
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    @classmethod
    def _contrast_ratio(cls, left: tuple[int, int, int], right: tuple[int, int, int]) -> float:
        def luminance(color: tuple[int, int, int]) -> float:
            return (
                0.2126 * cls._channel_luminance(color[0])
                + 0.7152 * cls._channel_luminance(color[1])
                + 0.0722 * cls._channel_luminance(color[2])
            )

        lighter = max(luminance(left), luminance(right))
        darker = min(luminance(left), luminance(right))
        return (lighter + 0.05) / (darker + 0.05)

    def _font_pixel_metrics(self, capture: dict[str, Any], palette: QPalette) -> dict[str, Any]:
        base_color = palette.color(QPalette.ColorRole.Base)
        text_color = palette.color(QPalette.ColorRole.Text)
        base = (base_color.red(), base_color.green(), base_color.blue())
        text = (text_color.red(), text_color.green(), text_color.blue())
        with Image.open(capture["path"]) as image:
            rgb = image.convert("RGB")
            pixels = list(rgb.getdata())
        histogram: dict[tuple[int, int, int], int] = {}
        for pixel in pixels:
            histogram[pixel] = histogram.get(pixel, 0) + 1
        dominant, dominant_count = max(histogram.items(), key=lambda item: item[1])
        high_contrast_pixels = sum(self._contrast_ratio(pixel, base) >= 4.5 for pixel in pixels)
        return {
            "pixel_count": len(pixels),
            "palette_base_rgb": list(base),
            "palette_text_rgb": list(text),
            "palette_contrast": round(self._contrast_ratio(text, base), 3),
            "base_pixel_count": histogram.get(base, 0),
            "base_pixel_ratio": round(histogram.get(base, 0) / max(1, len(pixels)), 6),
            "high_contrast_pixel_count": high_contrast_pixels,
            "dominant_rgb": list(dominant),
            "dominant_count": dominant_count,
        }

    def _mpv_capture(self, name: str) -> dict[str, Any]:
        target = self.screenshots / f"{name}.png"
        target.unlink(missing_ok=True)
        self._action = ""
        self.page.video.controller.screenshot_to_file(target, mode="window")
        self._wait(target.is_file, 5.0, f"mpv capture {name}")
        with Image.open(target) as image:
            rgb = image.convert("RGB")
            colors = rgb.getcolors(maxcolors=rgb.width * rgb.height) or []
            white = sum(count for count, color in colors if min(color) >= 220)
            black = sum(count for count, color in colors if max(color) <= 35)
            extrema = [list(item) for item in rgb.getextrema()]
            return {
                "path": str(target),
                "pixels": list(rgb.size),
                "white_pixels": white,
                "black_pixels": black,
                "extrema": extrema,
                "nonblank": any(high > low for low, high in rgb.getextrema()),
            }

    def _instrument_sync_ipc(self) -> None:
        controller = self.page.video.controller
        gui_thread = self.app.thread()
        for name in (
            "get_property", "set_paused", "seek", "set_speed", "set_volume",
            "set_subtitle_file", "set_subtitle_visible", "set_raw_overlay",
            "remove_overlay", "load", "clear_media",
        ):
            original = getattr(controller, name, None)
            if not callable(original):
                continue

            def wrapped(*args, __name=name, __original=original, **kwargs):
                if self._action and QThread.currentThread() is gui_thread:
                    self._sync_ipc.append({
                        "phase": self._action,
                        "method": __name,
                        "at": time.perf_counter(),
                    })
                return __original(*args, **kwargs)

            setattr(controller, name, wrapped)

    def _set_paused(self, paused: bool) -> None:
        video = self.page.video
        controller = video.controller
        video.set_paused(bool(paused))
        self._wait(
            lambda: (
                video.playback_position_snapshot().paused == bool(paused)
                and controller.observed_property("pause", None) == bool(paused)
            ),
            3.0,
            f"local and mpv pause={paused}",
        )

    def _sample_sync(self, seconds: float, interval_ms: int = 40) -> list[dict[str, Any]]:
        controller = self.page.video.controller
        started = time.perf_counter()
        rows = []
        while time.perf_counter() - started < seconds:
            observed = controller.observed_properties()
            clock = self.page.video.playback_position_snapshot()
            rows.append({
                "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
                "speed": observed.get("speed"),
                "audio_pts": observed.get("audio-pts"),
                "avsync": observed.get("avsync"),
                "audio_delay": observed.get("audio-delay"),
                "video_sync": observed.get("video-sync"),
                "time_pos": observed.get("time-pos"),
                "playback_time": observed.get("playback-time"),
                "presentation_ms": round(clock.presentation_media_ms, 3),
                "timeline_ms": int(self.page.timeline.playhead_ms),
                "paused": bool(clock.paused),
            })
            self._pump(interval_ms)
        return rows

    @staticmethod
    def _numeric(rows: list[dict[str, Any]], key: str) -> list[float]:
        result = []
        for row in rows:
            value = row.get(key)
            if isinstance(value, (int, float)) and math.isfinite(float(value)):
                result.append(float(value))
        return result

    def _speed_case(self, label: str, rate: float) -> dict[str, Any]:
        page = self.page
        controller = page.video.controller
        self._action = f"speed_{label}"
        page._seek(1.0)
        self._wait(
            lambda: 0.75 <= float(controller.observed_property("time-pos", -1) or -1) <= 1.75,
            3.0,
            f"{label} start seek",
        )
        callback_started = time.perf_counter()
        page._set_speed(rate)
        callback_ms = (time.perf_counter() - callback_started) * 1000.0
        actor_ms = self._wait(
            lambda: abs(float(controller.observed_property("speed", 0.0) or 0.0) - rate) < 0.01,
            3.0,
            f"speed {rate}",
        )
        fast_rows = self._sample_sync(0.9)
        page._set_speed(1.0)
        reset_at = time.perf_counter()
        reset_actor_ms = self._wait(
            lambda: abs(float(controller.observed_property("speed", 0.0) or 0.0) - 1.0) < 0.01,
            3.0,
            "speed reset",
        )
        reset_rows = self._sample_sync(1.2)
        self._action = ""
        avsync = [abs(item) for item in self._numeric(reset_rows, "avsync")]
        audio_pts = self._numeric(reset_rows, "audio_pts")
        time_pos = self._numeric(reset_rows, "time_pos")
        presentation = self._numeric(reset_rows, "presentation_ms")
        return {
            "label": label,
            "rate": rate,
            "request_callback_ms": round(callback_ms, 3),
            "actor_ack_ms": actor_ms,
            "reset_actor_ack_ms": reset_actor_ms,
            "reset_requested_at": reset_at,
            "fast_samples": fast_rows,
            "reset_samples": reset_rows,
            "reset_avsync_abs": _stats(avsync),
            "audio_pts_progress": round(audio_pts[-1] - audio_pts[0], 6) if len(audio_pts) > 1 else None,
            "time_pos_progress": round(time_pos[-1] - time_pos[0], 6) if len(time_pos) > 1 else None,
            "presentation_progress_ms": round(presentation[-1] - presentation[0], 3) if len(presentation) > 1 else None,
            "video_sync_values": sorted({str(row.get("video_sync")) for row in reset_rows}),
        }

    def _playback_phase(self) -> None:
        page = self.page
        self._set_paused(True)
        page._seek(1.0)
        self._pump(350)
        self._set_paused(False)
        cases = [
            self._speed_case("2_to_1", 2.0),
            self._speed_case("1_5_to_1", 1.5),
            self._speed_case("0_5_to_1", 0.5),
        ]
        page._seek(1.0)
        self._wait(
            lambda: 0.75 <= float(page.video.controller.observed_property("time-pos", -1) or -1) <= 1.75,
            3.0,
            "pause-reset start seek",
        )
        page._set_speed(2.0)
        self._wait(lambda: float(page.video.controller.observed_property("speed", 0) or 0) == 2.0, 3.0, "2x")
        self._set_paused(True)
        page._set_speed(1.0)
        self._wait(lambda: float(page.video.controller.observed_property("speed", 0) or 0) == 1.0, 3.0, "paused 1x")
        self._set_paused(False)
        pause_reset = self._sample_sync(1.0)
        page._seek(1.0)
        self._wait(
            lambda: 0.75 <= float(page.video.controller.observed_property("time-pos", -1) or -1) <= 1.75,
            3.0,
            "rapid-reset start seek",
        )
        self._action = "speed_rapid"
        rapid = []
        for rate in (2.0, 1.5, 0.5, 2.0, 0.5, 1.0):
            started = time.perf_counter()
            page._set_speed(rate)
            rapid.append({"rate": rate, "callback_ms": round((time.perf_counter() - started) * 1000.0, 3)})
            self._pump(35)
        self._wait(lambda: float(page.video.controller.observed_property("speed", 0) or 0) == 1.0, 3.0, "rapid final 1x")
        rapid_rows = self._sample_sync(1.0)
        self._action = ""
        self._set_paused(True)
        mpv_process = getattr(page.video.controller, "_process", None)
        try:
            mpv_arguments = psutil.Process(mpv_process.pid).cmdline() if mpv_process else []
        except (psutil.Error, OSError):
            mpv_arguments = []
        self.result["phases"]["playback"] = {
            "mpv_arguments": mpv_arguments,
            "cases": cases,
            "pause_reset": pause_reset,
            "rapid_requests": rapid,
            "rapid_reset_samples": rapid_rows,
        }
        all_reset = [row for case in cases for row in case["reset_samples"]]
        avsync = [abs(item) for item in self._numeric(all_reset, "avsync")]
        self.result["checks"].update({
            "speed_all_cases_actor_reset_to_1x": all(
                any(abs(float(row.get("speed") or 0) - 1.0) < 0.01 for row in case["reset_samples"])
                for case in cases
            ),
            "speed_audio_pts_available_and_progressing": all(
                (case["audio_pts_progress"] or 0) > 0.35 for case in cases
            ),
            "speed_visible_progress_after_reset": all(
                (case["presentation_progress_ms"] or 0) > 650 for case in cases
            ),
            "speed_avsync_available": bool(avsync),
            "speed_avsync_abs_p95_under_100ms": bool(avsync) and float(_percentile(avsync, 0.95) or 9) < 0.100,
            "speed_video_sync_audio": all(
                "audio" in {str(row.get("video_sync")) for row in case["reset_samples"]}
                for case in cases
            ),
            "speed_pause_reset_final_1x": any(float(row.get("speed") or 0) == 1.0 for row in pause_reset),
            "speed_rapid_final_1x": any(float(row.get("speed") or 0) == 1.0 for row in rapid_rows),
        })

    def _autosave_phase(self) -> None:
        page = self.page
        project = page.project
        target = autosave_path(project, page.project_path)
        target.unlink(missing_ok=True)
        self._original_preferences = page._studio_preferences
        preferences = {
            "autosave_enabled": True,
            "autosave_interval_seconds": 5,
            "autosave_idle_seconds": 5,
            "recovery_policy": "auto",
        }
        page._studio_preferences = lambda: dict(preferences)
        statuses = []
        edits = []
        edited_cue_id = str(page.selected_cue_id)
        started = time.perf_counter()
        self._original_save_state_set_text = page.save_state.setText

        def record_status(text: str) -> None:
            statuses.append({
                "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
                "text": str(text),
                "source": "signal",
            })
            self._original_save_state_set_text(str(text))

        page.save_state.setText = record_status
        first_file_ms = None
        index = 0
        while time.perf_counter() - started < 5.8:
            index += 1
            text = f"AUTOSAVE CONTINUOUS {index:02d}"
            page.cue_text.setPlainText(text)
            edits.append({"text": text, "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3)})
            interval_end = time.perf_counter() + 0.55
            while time.perf_counter() < interval_end:
                self._pump(25)
                status = page.save_state.text()
                statuses.append({
                    "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
                    "text": status,
                    "source": "sample",
                })
                if first_file_ms is None and target.is_file():
                    first_file_ms = statuses[-1]["elapsed_ms"]
        latest_text = edits[-1]["text"]
        self._wait(
            lambda: target.is_file() and page.save_state.text().startswith("\u5df2\u81ea\u52a8\u4fdd\u5b58"),
            8.0,
            "latest autosave",
        )
        payload = json.loads(target.read_text(encoding="utf-8"))
        saving_rows = [row for row in statuses if row["text"].startswith("\u6b63\u5728\u81ea\u52a8\u4fdd\u5b58")]
        first_saving_ms = saving_rows[0]["elapsed_ms"] if saving_rows else None
        saved_text = str(
            next(item for item in payload["cues"] if str(item["id"]) == edited_cue_id)["text"]
        )
        official_text = cue_by_id(load_project(page.project_path), edited_cue_id).text
        page.open_project(page.project_path)
        self._wait(lambda: page.project is not None and page._recovered_autosave_pending, 8.0, "autosave recovery")
        recovered_text = cue_by_id(page.project, edited_cue_id).text
        self.result["phases"]["autosave_recovery"] = {
            "configured_interval_seconds": 5,
            "configured_idle_seconds": 5,
            "continuous_edit_duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
            "first_saving_status_ms": first_saving_ms,
            "first_file_ms": first_file_ms,
            "autosave_path": str(target),
            "autosave_bytes": target.stat().st_size,
            "status_events": [row for row in statuses if row.get("source") == "signal"],
            "status_tail": statuses[-40:],
            "profile": copy.deepcopy(page._autosave_profile),
            "edited_cue_id": edited_cue_id,
            "official_text": official_text,
            "autosave_text": saved_text,
            "recovered_text": recovered_text,
            "recovered_pending": bool(page._recovered_autosave_pending),
        }
        self.result["checks"].update({
            "autosave_started_before_hard_interval_tail": first_saving_ms is not None and first_saving_ms < 5_500,
            "autosave_atomic_file_valid": target.is_file() and target.stat().st_size > 100,
            "autosave_latest_generation_persisted": saved_text == latest_text,
            "autosave_visible_statuses": first_saving_ms is not None and page._last_autosave_at != "",
            "autosave_recovery_reopened_latest": recovered_text == latest_text and page._recovered_autosave_pending,
        })

    @staticmethod
    def _appearance(style) -> dict[str, Any]:
        return {
            "font": style.font_family,
            "size": style.font_size,
            "fill": style.primary_color,
            "outline": style.outline_color,
            "outline_width": style.outline_width,
            "shadow": style.shadow,
        }

    def _style_phase(self) -> None:
        page = self.page
        cue = page.project.cues[0]
        page.select_cue(cue.id)
        page._commit_canvas_style(position=(900, 850))
        transform_before = dict(cue.transform)
        scope_index = page.style_scope.findData("all")
        preset_index = page.style_preset.findData("default")
        page.style_scope.setCurrentIndex(scope_index)
        before_count = page.undo_stack.count()
        page.style_preset.setCurrentIndex(preset_index)
        page._preset_activated(preset_index)
        apply_entries = page.undo_stack.count() - before_count
        after_apply = [self._appearance(resolve_cue_visual(page.project, item).style) for item in page.project.cues]
        style_id = cue.style_id
        appearance_before_move = self._appearance(resolve_cue_visual(page.project, cue).style)
        page._commit_canvas_style(position=(930, 820))
        appearance_after_move = self._appearance(resolve_cue_visual(page.project, cue).style)
        transform_after_move = dict(cue.transform)
        page.undo_stack.undo()
        transform_after_undo = dict(cue.transform)
        page.undo_stack.redo()
        transform_after_redo = dict(cue.transform)
        page.select_cue(cue.id)
        page.timeline.set_playhead(800)
        page._seek(0.8)
        self._pump(500)
        page.ensure_active_subtitle_renderer(reason="p74_default_visual")
        self._pump(250)
        default_capture = self._mpv_capture("default-subtitle-mpv")
        default_style = resolve_cue_visual(page.project, cue).style
        self.result["phases"]["style_resolution"] = {
            "apply_all_undo_entries": apply_entries,
            "all_appearance": after_apply,
            "all_appearance_equal": len({json.dumps(item, sort_keys=True) for item in after_apply}) == 1,
            "style_id_after_apply": style_id,
            "appearance_before_move": appearance_before_move,
            "appearance_after_move": appearance_after_move,
            "transform_before": transform_before,
            "transform_after_move": transform_after_move,
            "transform_after_undo": transform_after_undo,
            "transform_after_redo": transform_after_redo,
            "default_style": self._appearance(default_style),
            "default_capture": default_capture,
        }
        self.result["checks"].update({
            "style_apply_all_one_undo": apply_entries == 1,
            "style_apply_all_all_cues": len({json.dumps(item, sort_keys=True) for item in after_apply}) == 1,
            "style_transform_preserved_on_preset": transform_before == {"position_x": 900, "position_y": 850},
            "style_move_does_not_restore_appearance": appearance_after_move == appearance_before_move,
            "style_transform_undo_redo": transform_after_undo == transform_before and transform_after_redo == transform_after_move,
            "default_white_black_shadow": (
                default_style.primary_color.upper() == "#FFFFFF"
                and default_style.outline_color.upper() == "#000000"
                and default_style.outline_width > 0
                and default_style.shadow > 0
                and default_capture["white_pixels"] > 0
                and default_capture["black_pixels"] > 0
            ),
        })

    def _multitrack_phase(self) -> None:
        if not SECONDARY_MEDIA.is_file():
            raise FileNotFoundError(SECONDARY_MEDIA)
        page = self.page
        before = page.undo_stack.count()

        def mutate(project) -> None:
            asset = add_media_asset(
                project,
                SECONDARY_MEDIA,
                fingerprint="p74-secondary-6h",
                duration_ms=21_600_000,
            )
            track = create_video_track(project, "P7.4 B-roll")
            add_video_clip(
                project,
                track.id,
                asset.asset_id,
                timeline_in_ms=2_000,
                source_in_ms=1_000,
                source_out_ms=4_000,
            )
            reorder_video_track(project, track.id, 0)

        page.undo_stack.push(media_graph_command(page.project, "P7.4 multitrack", mutate))
        page.timeline.set_project(page.project)
        page.media_pool_panel.refresh(page.project)
        page._refresh_edit_playback_state()
        target_top = page._multitrack_preview_target(2_500)
        self._action = "multitrack_switch_top"
        page._sync_multitrack_preview_at(2_500)
        self._wait(
            lambda: Path(page._active_video_preview_source_path).resolve() == SECONDARY_MEDIA.resolve(),
            5.0,
            "topmost source switch",
        )
        self._action = "multitrack_switch_primary"
        target_primary = page._multitrack_preview_target(6_500)
        page._sync_multitrack_preview_at(6_500)
        self._wait(
            lambda: str(page._active_video_preview_key) == "primary",
            5.0,
            "primary source restore",
        )
        self._action = ""
        page.save()
        reopened = load_project(page.project_path)
        self.result["phases"]["multitrack"] = {
            "undo_entries": page.undo_stack.count() - before,
            "target_top": target_top,
            "target_primary": target_primary,
            "media_pool_count": len(page.project.media_pool),
            "track_count": len(page.project.video_tracks),
            "track_names": [track.name for track in page.project.video_tracks],
            "roundtrip_media_pool_count": len(reopened.media_pool),
            "roundtrip_track_count": len(reopened.video_tracks),
            "preview_contract": page.media_pool_panel.preview_contract.text(),
        }
        self.result["checks"].update({
            "multitrack_one_transaction": page.undo_stack.count() - before == 1,
            "multitrack_topmost_source_switch": target_top is not None and target_top["mode"] == "multitrack",
            "multitrack_primary_restore": target_primary is not None and target_primary["mode"] == "primary",
            "multitrack_roundtrip": len(reopened.media_pool) >= 2 and len(reopened.video_tracks) >= 2,
            "multitrack_limitation_visible": "\u4e0d\u5408\u6210\u91cd\u53e0\u89c6\u9891" in page.media_pool_panel.preview_contract.text(),
        })

    def _visual_case(self, name: str, graph) -> dict[str, Any]:
        page = self.page
        # p74-1 is outside the V2 overlap introduced by the multitrack phase,
        # so delayed source-position events cannot change the visual owner.
        cue = page.project.cues[0]
        target_ms = min(
            max(int(cue.start_ms) + 120, int(cue.start_ms)),
            max(int(cue.start_ms), int(cue.end_ms) - 120),
        )
        self._set_paused(True)
        page._seek(target_ms / 1000.0)
        self._wait(
            lambda: (
                abs(int(page.timeline.playhead_ms) - target_ms) <= 80
                and page._renderer_cue_at_playhead() is not None
                and page._renderer_cue_at_playhead().id == cue.id
            ),
            3.0,
            f"{name} target cue seek",
        )
        page.select_cue(cue.id)
        recipe = style_recipe_from_graph(graph)
        recipe.name = f"P74 {name} {time.time_ns()}"
        expected_hash = graph.stable_hash()
        started = time.perf_counter()
        if not page._apply_style_recipe(cue.id, recipe):
            raise RuntimeError(f"{name} recipe did not apply")
        apply_callback_ms = round((time.perf_counter() - started) * 1000.0, 3)
        first_frame_ready = lambda: (
                page.advanced_cue_overlay.isVisible()
                and not page.advanced_cue_overlay._source.isNull()
                and page.advanced_cue_overlay._snapshot is not None
                and page.advanced_cue_overlay._snapshot.cue_id == cue.id
                and page.advanced_cue_overlay._compiled_scene is not None
                and page.advanced_cue_overlay._compiled_scene.graph.stable_hash() == expected_hash
        )
        if not first_frame_ready():
            self._wait(first_frame_ready, 8.0, f"{name} LIVE first frame")
        first_frame_ms = round((time.perf_counter() - started) * 1000.0, 3)
        page._pending_motion_replay_cue_id = ""
        self._wait(
            lambda: bool(page.advanced_cue_overlay._layer_images),
            5.0,
            f"{name} LIVE layers",
        )
        self._set_paused(True)
        page._seek(target_ms / 1000.0)
        self._wait(
            lambda: (
                page._renderer_cue_at_playhead() is not None
                and page._renderer_cue_at_playhead().id == cue.id
            ),
            3.0,
            f"{name} stable frame sampling cue",
        )
        settle_started = time.perf_counter()
        settle_turns = 0
        last_settle_signature = None
        settle_process_ms = []
        while settle_turns < 6 and time.perf_counter() - settle_started < 1.0:
            process_started = time.perf_counter()
            self.app.processEvents()
            settle_process_ms.append((time.perf_counter() - process_started) * 1000.0)
            ownership = page._visual_ownership.current
            compiled = page.advanced_cue_overlay._compiled_scene
            snapshot = page.advanced_cue_overlay._snapshot
            signature = (
                page.advanced_cue_overlay._layer_generation,
                getattr(snapshot, "cue_id", ""),
                compiled.graph.stable_hash() if compiled is not None else "",
                ownership.owner.value,
                ownership.cue_id,
                ownership.foreground_owner_count,
                page._advanced_canvas_source_kind,
            )
            stable = (
                signature == last_settle_signature
                and signature[1] == cue.id
                and signature[2] == expected_hash
                and signature[4] == cue.id
                and signature[5] == 1
                and signature[6] == "live"
            )
            settle_turns = settle_turns + 1 if stable else 0
            last_settle_signature = signature
            QTest.qWait(8)
        settle_elapsed_ms = (time.perf_counter() - settle_started) * 1000.0

        service = page._advanced_preview_cache.renderer_service
        renderer_pid_before = service.process_id
        durations = []
        frame_profiles = []
        frame_paths = []
        frame_owners = []
        duration_ms = max(1, int(cue.end_ms) - int(cue.start_ms))
        frame_step_ms = min(33.0, max(1.0, (duration_ms - 1) / 59.0))
        warmup_profiles = []
        warmup_owners = []
        self._action = f"visual_{name}_warmup"
        for index in range(10):
            frame_started = time.perf_counter()
            sample_ms = int(cue.start_ms + round((index + 1) * frame_step_ms))
            page.advanced_cue_overlay.sync_time(sample_ms, paused=False)
            self.app.processEvents()
            elapsed_ms = (time.perf_counter() - frame_started) * 1000.0
            warmup_profiles.append({
                "index": index,
                "sample_ms": sample_ms,
                "elapsed_ms": round(elapsed_ms, 3),
                **dict(page.advanced_cue_overlay._last_sync_profile),
            })
            ownership = page._visual_ownership.current
            compiled = page.advanced_cue_overlay._compiled_scene
            warmup_owners.append({
                "index": index,
                "owner": ownership.owner.value,
                "cue_id": ownership.cue_id,
                "foreground_owner_count": ownership.foreground_owner_count,
                "graph_hash": (
                    compiled.graph.stable_hash() if compiled is not None else ""
                ),
            })
        self._action = f"visual_{name}_frames"
        for index in range(60):
            frame_started = time.perf_counter()
            sample_ms = int(cue.start_ms + round(index * frame_step_ms))
            page.advanced_cue_overlay.sync_time(sample_ms, paused=False)
            self.app.processEvents()
            durations.append((time.perf_counter() - frame_started) * 1000.0)
            frame_profiles.append({
                "index": index,
                "sample_ms": sample_ms,
                "elapsed_ms": round(durations[-1], 3),
                **dict(page.advanced_cue_overlay._last_sync_profile),
            })
            ownership = page._visual_ownership.current
            compiled = page.advanced_cue_overlay._compiled_scene
            frame_owners.append({
                "index": index,
                "owner": ownership.owner.value,
                "cue_id": ownership.cue_id,
                "foreground_owner_count": ownership.foreground_owner_count,
                "graph_hash": (
                    compiled.graph.stable_hash() if compiled is not None else ""
                ),
            })
            if index in {0, 15, 30, 45, 59}:
                target = self.screenshots / f"{name}-frame-{index:02d}.png"
                page.advanced_cue_overlay._display_source.save(str(target), "PNG")
                frame_paths.append(str(target))
        self._action = ""
        renderer_pid_after = service.process_id
        capture = self._mpv_capture(f"{name}-mpv-composite")
        visibility = page.subtitle_visibility_trace(reason=f"p74_{name}")
        return {
            "first_frame_ms": first_frame_ms,
            "apply_callback_ms": apply_callback_ms,
            "settle": {
                "elapsed_ms": round(settle_elapsed_ms, 3),
                "stable_turns": settle_turns,
                "process_events_ms": _stats(settle_process_ms),
                "final_signature": list(last_settle_signature or ()),
            },
            "warmup_profiles": warmup_profiles,
            "warmup_owner_stable": all(
                row["cue_id"] == cue.id
                and row["foreground_owner_count"] == 1
                and row["graph_hash"] == expected_hash
                for row in warmup_owners
            ),
            "frame_timings_ms": _stats(durations),
            "frame_profiles": frame_profiles,
            "frame_paths": frame_paths,
            "mpv_capture": capture,
            "renderer_pid_before_frames": renderer_pid_before,
            "renderer_pid_after_frames": renderer_pid_after,
            "target_cue_id": cue.id,
            "target_ms": target_ms,
            "frame_owners": frame_owners,
            "owner_stable": all(
                row["cue_id"] == cue.id
                and row["foreground_owner_count"] == 1
                and row["graph_hash"] == expected_hash
                for row in frame_owners
            ),
            "visibility": visibility,
            "overlay_ids": page.video.active_compositor_overlay_ids(),
            "graph_hash": expected_hash,
        }

    def _visual_phase(self) -> None:
        page = self.page
        original_replay = page._replay_motion
        original_fidelity_policy = page._fidelity_can_replace_live
        page._replay_motion = lambda *_args, **_kwargs: None
        page._fidelity_can_replace_live = lambda _snapshot: False
        try:
            comic = self._visual_case("comic-burst", comic_burst_graph())
            glitch = self._visual_case("glitch", glitch_graph())
        finally:
            page._replay_motion = original_replay
            page._fidelity_can_replace_live = original_fidelity_policy
        self.result["phases"]["live_motion"] = {"comic": comic, "glitch": glitch}
        self.result["checks"].update({
            "visual_comic_first_frame_under_150ms": comic["first_frame_ms"] < 150.0,
            "visual_glitch_first_frame_under_150ms": glitch["first_frame_ms"] < 150.0,
            "visual_30fps_p95": max(
                float(comic["frame_timings_ms"]["p95"] or 999),
                float(glitch["frame_timings_ms"]["p95"] or 999),
            ) < 40.0,
            "visual_single_foreground_owner": all(
                item["warmup_owner_stable"]
                and item["owner_stable"]
                and item["visibility"].get("foreground_owner_count") == 1
                and item["visibility"].get("cue_id") == item["target_cue_id"]
                for item in (comic, glitch)
            ),
            "visual_overlay_id_contract": all(
                set(item["overlay_ids"]).issubset({0, 1}) and 0 in item["overlay_ids"]
                for item in (comic, glitch)
            ),
            "visual_frames_nonblank": comic["mpv_capture"]["nonblank"] and glitch["mpv_capture"]["nonblank"],
        })

    def _ui_phase(self) -> None:
        page = self.page
        page._open_style_preset_manager()
        self._pump(200)
        preset = self._capture(self.window._modal_host.card, "preset-manager")
        preset_info = {
            "capture": preset,
            "flat_rows": page._style_preset_manager_tree.topLevelItemCount(),
            "root_decorated": page._style_preset_manager_tree.rootIsDecorated(),
            "filters": sorted(page._style_preset_manager_filters),
        }
        self.window._modal_host.hide_content()
        page.style_font.showPopup()
        self._pump(200)
        view = page.style_font.view()
        model = page.style_font.model()
        disabled_item = model.item(2) if hasattr(model, "item") and page.style_font.count() > 2 else None
        if disabled_item is not None:
            disabled_item.setEnabled(False)
        if page.style_font.count() > 1:
            QTest.mouseMove(view.viewport(), view.visualRect(model.index(1, 0)).center())
            self._pump(80)
        font = self._capture(view, "font-popup")
        palette = view.palette()
        pixel_metrics = self._font_pixel_metrics(font, palette)
        font_info = {
            "capture": font,
            "rows": page.style_font.count(),
            "base": palette.color(QPalette.ColorRole.Base).name(),
            "text": palette.color(QPalette.ColorRole.Text).name(),
            "disabled": palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name(),
            "selected_row": int(view.currentIndex().row()),
            "hover_row": 1 if page.style_font.count() > 1 else None,
            "disabled_row": 2 if disabled_item is not None else None,
            "recent_rows": sum(
                page.style_font.itemText(index) in page.style_font.recent_families()
                for index in range(page.style_font.count())
            ),
            "scrollbar_visible": view.verticalScrollBar().isVisible(),
            "scrollbar_maximum": view.verticalScrollBar().maximum(),
            "pixels": pixel_metrics,
        }
        if disabled_item is not None:
            disabled_item.setEnabled(True)
        page.style_font.hidePopup()

        page._open_render_dialog()
        self._pump(350)
        export_workspace = page.export_workspace
        if export_workspace is None:
            raise RuntimeError("Export workspace did not open")
        export = self._capture(export_workspace, "export-workspace")
        summary_group = export_workspace.summary.parentWidget()
        summary_origin = summary_group.mapTo(export_workspace, QPoint(0, 0))
        summary_rect = (
            summary_origin.x(), summary_origin.y(),
            summary_group.width(), summary_group.height(),
        )

        def mapped_rect(widget) -> tuple[int, int, int, int]:
            origin = widget.mapTo(export_workspace, QPoint(0, 0))
            return origin.x(), origin.y(), widget.width(), widget.height()

        def intersects(left, right) -> bool:
            lx, ly, lw, lh = left
            rx, ry, rw, rh = right
            return lx < rx + rw and rx < lx + lw and ly < ry + rh and ry < ly + lh

        queue_rect = mapped_rect(export_workspace.queue_button)
        start_rect = mapped_rect(export_workspace.export_button)
        export_info = {
            "capture": export,
            "logical_size": [export_workspace.width(), export_workspace.height()],
            "minimum_size_hint": [
                export_workspace.minimumSizeHint().width(),
                export_workspace.minimumSizeHint().height(),
            ],
            "splitter_sizes": export_workspace.splitter.sizes(),
            "settings_width": export_workspace.settings_scroll.width(),
            "preview_size": [
                export_workspace.preview_host.width(),
                export_workspace.preview_host.height(),
            ],
            "formats": sorted(export_workspace.subtitle_format_checks),
            "speaker_modes": sorted(export_workspace.subtitle_speaker_modes),
            "srt_only_possible": (
                export_workspace.subtitle_format_checks["srt"].isChecked()
                and not any(
                    control.isChecked()
                    for name, control in export_workspace.subtitle_format_checks.items()
                    if name != "srt"
                )
            ),
            "preview_reused": page.video.parentWidget() is export_workspace.preview_host,
            "compact_layout": bool(export_workspace._compact_layout),
            "preview_vertical_scroll_max": export_workspace.preview_scroll.verticalScrollBar().maximum(),
            "settings_vertical_scroll_max": export_workspace.settings_scroll.verticalScrollBar().maximum(),
            "summary_rect": list(summary_rect),
            "queue_rect": list(queue_rect),
            "start_rect": list(start_rect),
            "cta_overlap_summary": (
                intersects(summary_rect, queue_rect) or intersects(summary_rect, start_rect)
            ),
            "fits_window": (
                export_workspace.width() <= self.window.contentsRect().width()
                and export_workspace.height() <= self.window.contentsRect().height()
            ),
        }
        page._close_export_workspace()
        self._pump(120)
        self.window._return_to_settings()
        self.window.ai_panel.set_expanded(True, animate=False)
        self.window._ensure_ai_panel_visible()
        self._pump(250)
        provider = self._capture(self.window.polish_editor, "provider-setup")
        editor = self.window.polish_editor
        provider_info = {
            "capture": provider,
            "sections": ["Provider", "Account / Auth", "Connection", "Model", "Capabilities"],
            "model_editable": editor.model.isEditable(),
            "secret_hidden": editor.key.echoMode().name == "Password",
            "reveal_accessible_name": editor.reveal_key.accessibleName(),
            "layout_width": editor.width(),
            "layout_height": editor.height(),
        }
        from .ui import CompletionDialog

        dialog = CompletionDialog(
            "P7.4 Runtime",
            "Autosave, playback, styling, and multi-track checks finished.",
            QMessageBox.Icon.Information,
            "FORMAL HEADED; USER VERIFIED: NOT VERIFIED",
            self.window,
        )
        dialog.show()
        self._pump(200)
        completion = self._capture(dialog, "completion-dialog")
        completion_info = {
            "capture": completion,
            "opaque": not dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground),
            "surface_count": len(dialog.findChildren(DialogSurface)),
            "width": dialog.width(),
            "maximum_width": dialog.maximumWidth(),
        }
        dialog.close()
        self.result["phases"]["ui"] = {
            "preset": preset_info,
            "font": font_info,
            "export": export_info,
            "provider": provider_info,
            "completion": completion_info,
            "window": {
                "logical_size": [self.window.width(), self.window.height()],
                "pixels": [
                    round(self.window.width() * self.window.devicePixelRatioF()),
                    round(self.window.height() * self.window.devicePixelRatioF()),
                ],
                "dpr": float(self.window.devicePixelRatioF()),
                "screen_logical_size": [self.window.screen().size().width(), self.window.screen().size().height()],
            },
        }
        self.result["checks"].update({
            "ui_preset_flat_library": not preset_info["root_decorated"] and preset_info["flat_rows"] > 0,
            "ui_font_popup_nonempty": font_info["rows"] > 0,
            "ui_font_popup_pixels_match_palette": (
                pixel_metrics["palette_contrast"] >= 4.5
                and pixel_metrics["base_pixel_ratio"] >= 0.25
                and pixel_metrics["high_contrast_pixel_count"] >= 100
            ),
            "ui_font_popup_required_states": (
                font_info["selected_row"] >= 0
                and font_info["hover_row"] is not None
                and font_info["disabled_row"] is not None
                and font_info["recent_rows"] > 0
                and font_info["scrollbar_maximum"] > 0
            ),
            "ui_export_workspace_complete": (
                export_info["formats"] == ["ass", "json", "srt", "txt"]
                and export_info["speaker_modes"] == ["both", "combined", "per_speaker"]
                and export_info["srt_only_possible"]
                and export_info["preview_reused"]
                and export_info["fits_window"]
                and not export_info["cta_overlap_summary"]
            ),
            "ui_provider_sections_and_secret": provider_info["model_editable"] and provider_info["secret_hidden"],
            "ui_completion_opaque_compact": completion_info["opaque"] and completion_info["width"] <= 580,
        })
        target_resolution = str(self.result["matrix_target"].get("resolution") or "")
        try:
            target_width, target_height = (int(part) for part in target_resolution.lower().split("x", 1))
        except (TypeError, ValueError):
            target_width = target_height = 0
        window_pixels = self.result["phases"]["ui"]["window"]["pixels"]
        self.result["checks"]["ui_window_within_target_pixels"] = (
            not target_width
            or (window_pixels[0] <= target_width and window_pixels[1] <= target_height)
        )

    def _runtime_inventory(self) -> None:
        process = psutil.Process()
        page = self.page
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
        overlay_trace = page.subtitle_visibility_trace(reason="p74_inventory")
        advanced = page.advanced_cue_overlay
        transform = page.position_overlay
        self.result["runtime_inventory"] = {
            "pid": os.getpid(),
            "rss_mb": round(process.memory_info().rss / 1024 / 1024, 3),
            "threads": [thread.name for thread in threading.enumerate()],
            "children": children,
            "qt_top_levels": qt_top_level_widgets(self.app),
            "win32_top_levels": win32_top_level_windows(
                pids={os.getpid(), *(item["pid"] for item in children)}
            ),
            "sync_mpv_ipc": list(self._sync_ipc),
            "overlay_contract": {
                "advanced_overlay_id": int(page.video.ADVANCED_OVERLAY_ID),
                "transform_overlay_id": int(page.video.TRANSFORM_OVERLAY_ID),
                "active_overlay_ids": page.video.active_compositor_overlay_ids(),
                "advanced_is_window": bool(advanced.isWindow()),
                "transform_is_window": bool(transform.isWindow()),
                "advanced_native": bool(
                    advanced.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)
                ),
                "transform_native": bool(
                    transform.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)
                ),
                "advanced_parent_is_video": advanced.parentWidget() is page.video,
                "transform_parent_is_video": transform.parentWidget() is page.video,
                "foreground_owner": overlay_trace["foreground_owner"],
                "foreground_owner_count": overlay_trace["foreground_owner_count"],
                "z_order": overlay_trace["z_order"],
            },
        }
        self.result["checks"]["action_phase_sync_mpv_ipc_zero"] = not self._sync_ipc

    def _run(self) -> None:
        try:
            self._wait(lambda: self.page.project is not None, 20.0, "P7.4 project")
            self._wait(
                lambda: self.page.video.controller is not None and self.page.video.controller.running,
                20.0,
                "real mpv",
            )
            controller = self.page.video.controller
            actor_ready_ms = self._wait(
                lambda: (
                    bool(controller.actor_status().get("pipe_open"))
                    and controller.observed_property("speed") is not None
                    and controller.observed_property("pause") is not None
                    and controller.observed_property("time-pos") is not None
                ),
                20.0,
                "mpv actor observations",
            )
            self.result["fixture"] = {
                "project": str(self.page.project_path),
                "media": self.page.project.media.path,
                "media_bytes": Path(self.page.project.media.path).stat().st_size,
                "cues": len(self.page.project.cues),
                "actor_ready_ms": actor_ready_ms,
                "actor_status": controller.actor_status(),
            }
            self._instrument_sync_ipc()
            if self.mode == "full":
                self._playback_phase()
                self._autosave_phase()
                self._style_phase()
                self._multitrack_phase()
                self._visual_phase()
            self._ui_phase()
            self._runtime_inventory()
            self.result["accepted"] = all(bool(value) for value in self.result["checks"].values())
        except Exception as exc:
            self.result["errors"].append(f"{type(exc).__name__}: {exc}")
            self.result["accepted"] = False
            try:
                controller = self.page.video.controller
                snapshot = self.page.video.playback_position_snapshot()
                self.result["failure_state"] = {
                    "actor_status": controller.actor_status() if controller is not None else None,
                    "observed_properties": controller.observed_properties() if controller is not None else {},
                    "playback_snapshot": {
                        "paused": bool(snapshot.paused),
                        "playback_rate": float(snapshot.playback_rate),
                        "presentation_media_ms": float(snapshot.presentation_media_ms),
                        "source": str(snapshot.source),
                    },
                }
            except Exception as snapshot_exc:
                self.result["errors"].append(
                    f"failure snapshot: {type(snapshot_exc).__name__}: {snapshot_exc}"
                )
        finally:
            if self._original_preferences is not None:
                try:
                    self.page._studio_preferences = self._original_preferences
                except RuntimeError:
                    pass
            if self._original_save_state_set_text is not None:
                try:
                    self.page.save_state.setText = self._original_save_state_set_text
                except RuntimeError:
                    pass
            self.result["finished_at"] = time.time()
            self.result["duration_seconds"] = round(
                self.result["finished_at"] - self.result["started_at"], 3
            )
            self._write()
            try:
                if self.page.project is not None:
                    save_project(self.page.project, self.page.project_path)
                    self.page.undo_stack.setClean()
            except Exception as exc:
                self.result["errors"].append(f"final save: {type(exc).__name__}: {exc}")
                self._write()
            QTimer.singleShot(250, self.window.close)
            # A failed audit must not leave an invisible quick-start process if
            # Qt's last-window semantics do not terminate after async cleanup.
            QTimer.singleShot(12_000, self.app.quit)


__all__ = ["P74RuntimeAudit"]
