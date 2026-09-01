"""Environment-gated P7.3B production Qt/mpv acceptance driver."""

from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

import psutil
from PySide6.QtCore import QEvent, QThread, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from .advanced_preview import AdvancedPreviewCache
from .renderer_service import GLOBAL_RENDERER_SERVICE


class P73BRuntimeAudit:
    """Drive real widgets on the quick_start.py process and close on completion."""

    def __init__(self, window, output_dir: str | os.PathLike[str]) -> None:
        self.window = window
        self.page = window.studio_page
        self.app = QApplication.instance()
        self.output = Path(output_dir).resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.result_path = self.output / "runtime-result.json"
        self.result: dict[str, Any] = {
            "evidence_tier": "FORMAL HEADED QUICK_START RUNTIME",
            "user_verified": False,
            "started_at": time.time(),
            "errors": [],
        }
        self._action_phase = ""
        self._sync_ipc: list[dict[str, Any]] = []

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

    def _instrument_sync_ipc(self) -> None:
        controller = self.page.video.controller
        if controller is None:
            return
        gui_thread = self.app.thread()
        for name in (
            "get_property", "set_paused", "seek", "set_speed", "set_volume",
            "set_subtitle_file", "set_subtitle_visible", "set_raw_overlay", "remove_overlay",
        ):
            original = getattr(controller, name, None)
            if not callable(original):
                continue

            def wrapped(*args, __name=name, __original=original, **kwargs):
                if self._action_phase and QThread.currentThread() is gui_thread:
                    self._sync_ipc.append({
                        "phase": self._action_phase,
                        "method": __name,
                        "timestamp": time.perf_counter(),
                    })
                return __original(*args, **kwargs)

            setattr(controller, name, wrapped)

    def _position_sample(self, started: float) -> dict[str, Any]:
        snapshot = self.page.video.playback_position_snapshot()
        active = self.page._renderer_cue_at_playhead()
        return {
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
            "playback_generation": snapshot.playback_generation,
            "source_generation": snapshot.source_generation,
            "actor_sequence": snapshot.actor_sequence,
            "observed_media_ms": round(snapshot.observed_media_ms, 3),
            "presentation_media_ms": round(snapshot.presentation_media_ms, 3),
            "observed_monotonic_ts": round(snapshot.observed_monotonic_ts, 6),
            "source": snapshot.source,
            "seeking": snapshot.seeking,
            "paused": snapshot.paused,
            "time_label": self.page.position_label.text(),
            "timeline_ms": int(self.page.timeline.playhead_ms),
            "timeline_x": round(float(self.page.timeline._time_to_x(self.page.timeline.playhead_ms)), 3),
            "slider": int(self.page.position_slider.value()),
            "active_cue": active.id if active is not None else "",
            "selected_cue": str(self.page.selected_cue_id or ""),
        }

    @staticmethod
    def _backward(samples: list[dict[str, Any]], key: str, *, tolerance: float = 40.0) -> list[dict[str, Any]]:
        jumps = []
        for previous, current in zip(samples, samples[1:]):
            delta = float(current[key]) - float(previous[key])
            if delta < -float(tolerance):
                jumps.append({
                    "from": previous[key], "to": current[key], "delta": round(delta, 3),
                    "actor_sequence": current["actor_sequence"],
                    "source": current["source"],
                })
        return jumps

    def _continuous_playback(self) -> dict[str, Any]:
        page = self.page
        page.timeline.set_visible_window(0, 60_000)
        page.follow_playhead_toggle.setChecked(True)
        self._action_phase = "continuous_seek_start"
        page._seek(18.0)
        self._pump(500)
        if not page.video.playback_position_snapshot().paused:
            page.video.set_paused(True)
            self._pump(100)
        self._action_phase = "continuous_play_start"
        QTest.mouseClick(page.play_button, Qt.MouseButton.LeftButton)
        self._action_phase = ""
        started = time.perf_counter()
        samples: list[dict[str, Any]] = []
        while time.perf_counter() - started < 30.0:
            samples.append(self._position_sample(started))
            QTest.qWait(10)
        samples.append(self._position_sample(started))
        if not page.video.playback_position_snapshot().paused:
            QTest.mouseClick(page.play_button, Qt.MouseButton.LeftButton)
            self._pump(100)
        presentation_jumps = self._backward(samples, "presentation_media_ms")
        timeline_jumps = self._backward(samples, "timeline_ms")
        observed_deltas = [
            float(current["observed_media_ms"]) - float(previous["observed_media_ms"])
            for previous, current in zip(samples, samples[1:])
            if current["actor_sequence"] != previous["actor_sequence"]
        ]
        active_changes = []
        for item in samples:
            cue = item["active_cue"]
            if cue and (not active_changes or active_changes[-1] != cue):
                active_changes.append(cue)
        oscillations = [
            active_changes[index - 2:index + 1]
            for index in range(2, len(active_changes))
            if active_changes[index] == active_changes[index - 2]
            and active_changes[index] != active_changes[index - 1]
        ]
        trace = page.video.playback_position_trace()
        return {
            "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
            "sample_count": len(samples),
            "start_ms": samples[0]["presentation_media_ms"],
            "end_ms": samples[-1]["presentation_media_ms"],
            "visible_backward_jumps_over_40ms": presentation_jumps,
            "timeline_backward_jumps_over_40ms": timeline_jumps,
            "observed_negative_delta_ms": [round(item, 3) for item in observed_deltas if item < 0],
            "active_cue_aba_oscillations": oscillations,
            "active_cue_changes": active_changes,
            "source_counts": dict(Counter(str(item.get("source")) for item in trace)),
            "reason_counts": dict(Counter(str(item.get("reason")) for item in trace)),
            "samples": samples,
            "clock_trace": trace,
        }

    def _toggle_pause(self) -> None:
        QTest.mouseClick(self.page.play_button, Qt.MouseButton.LeftButton)
        self._pump(50)

    def _playback_matrix(self) -> dict[str, Any]:
        page = self.page
        result: dict[str, Any] = {}
        if not page.video.playback_position_snapshot().paused:
            self._toggle_pause()
        pause_rows = []
        self._action_phase = "pause_resume_x20"
        for index in range(20):
            before = page.video.playback_position_snapshot().paused
            self._toggle_pause()
            after = page.video.playback_position_snapshot().paused
            pause_rows.append({"index": index, "before": before, "after": after, "changed": before != after})
        if not page.video.playback_position_snapshot().paused:
            self._toggle_pause()
        result["pause_resume"] = pause_rows

        paused_seek = []
        self._action_phase = "seek_paused_x30"
        for index in range(30):
            target = 31_500 + (index % 5) * 137 if index % 2 == 0 else 21_250 + (index % 7) * 91
            page._seek(target / 1000.0)
            immediate = page.video.playback_position_snapshot().presentation_media_ms
            self._pump(60)
            settled = page.video.playback_position_snapshot().presentation_media_ms
            paused_seek.append({
                "target": target, "immediate": round(immediate, 3), "settled": round(settled, 3),
                "immediate_error": round(immediate - target, 3), "settled_error": round(settled - target, 3),
            })
        result["seek_paused"] = paused_seek

        self._toggle_pause()
        playing_seek = []
        self._action_phase = "seek_playing_x30"
        for index in range(30):
            target = 24_000 + (index % 10) * 311
            page._seek(target / 1000.0)
            values = [page.video.playback_position_snapshot().presentation_media_ms]
            for _ in range(6):
                self._pump(10)
                values.append(page.video.playback_position_snapshot().presentation_media_ms)
            playing_seek.append({
                "target": target,
                "minimum_after_seek": round(min(values), 3),
                "old_observation_pullback": min(values) < target - 40.0,
            })
        result["seek_playing"] = playing_seek

        rapid = []
        self._action_phase = "rapid_ab_seek_x30"
        for index in range(30):
            target = 19_000 if index % 2 == 0 else 34_000
            page._seek(target / 1000.0)
            immediate = page.video.playback_position_snapshot().presentation_media_ms
            self._pump(15)
            later = page.video.playback_position_snapshot().presentation_media_ms
            rapid.append({
                "target": target, "immediate": round(immediate, 3), "later": round(later, 3),
                "old_observation_pullback": later < target - 40.0,
            })
        result["rapid_ab_seek"] = rapid

        speed_rows = []
        self._action_phase = "playback_speeds"
        for speed in (0.5, 1.0, 1.5, 2.0):
            page._set_speed(speed)
            started = time.perf_counter()
            samples = []
            while time.perf_counter() - started < 1.0:
                samples.append(self._position_sample(started))
                QTest.qWait(10)
            speed_rows.append({
                "speed": speed,
                "samples": len(samples),
                "backward_jumps": self._backward(samples, "presentation_media_ms"),
            })
        page._set_speed(1.0)
        if not page.video.playback_position_snapshot().paused:
            self._toggle_pause()
        self._action_phase = ""
        result["speeds"] = speed_rows
        return result

    @staticmethod
    def _load_recipe() -> dict[str, Any]:
        return {
            "name": "P7.3B load", "engine": "remotion",
            "typography": {"fontFamily": "Arial", "fontSize": 68},
            "layout": {}, "colors": {"fill": "#FFFFFF"},
            "outline": {"width": 3}, "background": {}, "motion": {},
            "wordHighlight": {}, "effects": {},
        }

    def _selection_once(self, label: str, *, with_renderer_load: bool) -> dict[str, Any]:
        page = self.page
        render_state: dict[str, Any] = {"requested": with_renderer_load, "error": ""}
        thread = None
        if with_renderer_load:
            cache = AdvancedPreviewCache(self.output / "selection-render-load")

            def render_load():
                try:
                    for index in range(5):
                        cache.render(self._load_recipe(), f"SELECTION LOAD {index}", width=640, height=240)
                except Exception as exc:
                    render_state["error"] = str(exc)

            thread = threading.Thread(target=render_load, daemon=True, name="p73b-selection-render-load")
            thread.start()
            self._pump(80)
            render_state["service_pid"] = GLOBAL_RENDERER_SERVICE.process_id
        page.cue_table.clearSelection()
        page.cue_table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._pump(20)
        self._action_phase = f"ctrl_a_{label}"
        started = time.perf_counter()
        QTest.keyClick(page.cue_table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        key_return_ms = round((time.perf_counter() - started) * 1000.0, 3)
        self._wait(
            lambda: "T6_event_loop_settled" in page.selection_latency_snapshot()["markers_ms"],
            1.0,
            f"{label} Ctrl+A settle",
        )
        self._action_phase = ""
        latency = page.selection_latency_snapshot()
        selected_rows_started = time.perf_counter()
        selected_rows = len(page.cue_table.selectionModel().selectedRows())
        selected_rows_materialize_ms = round((time.perf_counter() - selected_rows_started) * 1000.0, 3)
        if thread is not None:
            self._wait(lambda: not thread.is_alive(), 30.0, "renderer selection load")
        return {
            "label": label,
            "cue_count": len(page.project.cues),
            "keydown_return_ms": key_return_ms,
            "latency": latency,
            "selected_rows": selected_rows,
            "selected_rows_materialize_ms_outside_gate": selected_rows_materialize_ms,
            "scope_mode": page.timeline.selection_scope.mode.value,
            "scope_count": page.timeline.selection_scope.count(),
            "timeline_selected_ids_materialized": len(page.timeline.selected_ids),
            "selection_behavior": page.cue_table.selectionBehavior().name,
            "selection_mode": page.cue_table.selectionMode().name,
            "renderer_load": render_state,
        }

    def _selection_matrix(self) -> dict[str, Any]:
        page = self.page
        dense = self._selection_once("dense_10k", with_renderer_load=True)
        before_undo_count = page.undo_stack.count()
        before_commit = page.session.runtime.commit_count
        started = time.perf_counter()
        page._delete_current()
        delete_ms = round((time.perf_counter() - started) * 1000.0, 3)
        command = page.undo_stack.command(page.undo_stack.count() - 1)
        delete = {
            "delete_ms": delete_ms,
            "cues_after": len(page.project.cues),
            "undo_entries_added": page.undo_stack.count() - before_undo_count,
            "commits_added": page.session.runtime.commit_count - before_commit,
            "command_type": type(command).__name__,
        }
        started = time.perf_counter()
        page.undo_stack.undo()
        delete["undo_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        delete["cues_after_undo"] = len(page.project.cues)
        started = time.perf_counter()
        page.undo_stack.redo()
        delete["redo_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        delete["cues_after_redo"] = len(page.project.cues)
        page.undo_stack.undo()

        normal_path = Path(os.environ["TWOBYTEASR_P73B_NORMAL_PROJECT"])
        page.open_project(normal_path)
        self._wait(lambda: page.project is not None and len(page.project.cues) == 200, 10.0, "normal project")
        normal = self._selection_once("normal_200", with_renderer_load=False)
        page.cue_text.setPlainText("focus contract")
        page.cue_text.setFocus(Qt.FocusReason.OtherFocusReason)
        self._pump(20)
        QTest.keyClick(page.cue_text, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        text_editor = {
            "selected_text": page.cue_text.textCursor().selectedText(),
            "table_rows_after_editor_ctrl_a": len(page.cue_table.selectionModel().selectedRows()),
        }
        screenshot = self.output / "ctrl-a-selected-rows.png"
        self.window.grab().save(str(screenshot))
        return {"dense": dense, "normal": normal, "bulk_delete": delete, "text_editor": text_editor, "screenshot": str(screenshot)}

    def _startup(self) -> dict[str, Any]:
        path = Path(os.environ.get("TWOBYTEASR_STARTUP_TRACE", ""))
        rows = []
        if path.is_file():
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        stages = {str(item.get("stage")): float(item.get("elapsed_ms") or 0.0) for item in rows}
        return {"stages": stages, "interactive_ms": stages.get("INTERACTIVE"), "rows": rows}

    def _resources(self) -> dict[str, Any]:
        process = psutil.Process()
        children = []
        for child in process.children(recursive=True):
            try:
                children.append({
                    "pid": child.pid, "name": child.name(),
                    "rss_mb": round(child.memory_info().rss / (1024 * 1024), 3),
                    "threads": child.num_threads(),
                })
            except (psutil.Error, OSError):
                continue
        return {
            "process_rss_mb": round(process.memory_info().rss / (1024 * 1024), 3),
            "process_threads": process.num_threads(),
            "children": children,
            "resource_governor": self.page._resource_governor.snapshot().__dict__,
        }

    def _write(self) -> None:
        self.result_path.write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    def _run(self) -> None:
        try:
            self._wait(
                lambda: self.page.project is not None and len(self.page.project.cues) == 10_000,
                20.0,
                "dense project",
            )
            self._wait(
                lambda: self.page.video.controller is not None and self.page.video.controller.running,
                20.0,
                "mpv controller",
            )
            self._instrument_sync_ipc()
            self.result["fixture"] = {
                "project": str(self.page.project_path),
                "media": self.page.project.media.path,
                "media_bytes": Path(self.page.project.media.path).stat().st_size,
                "cues": len(self.page.project.cues),
            }
            self.result["playback_continuous"] = self._continuous_playback()
            self.result["playback_matrix"] = self._playback_matrix()
            self.result["selection"] = self._selection_matrix()
            self.result["sync_mpv_ipc"] = list(self._sync_ipc)
            self.result["startup"] = self._startup()
            self.result["resources"] = self._resources()
            playback = self.result["playback_continuous"]
            dense_markers = self.result["selection"]["dense"]["latency"]["markers_ms"]
            normal_markers = self.result["selection"]["normal"]["latency"]["markers_ms"]
            self.result["gates"] = {
                "continuous_30s": playback["duration_ms"] >= 30_000,
                "presentation_backward_over_40ms_zero": not playback["visible_backward_jumps_over_40ms"],
                "timeline_backward_over_40ms_zero": not playback["timeline_backward_jumps_over_40ms"],
                "active_cue_aba_zero": not playback["active_cue_aba_oscillations"],
                "pause_resume_20": all(item["changed"] for item in self.result["playback_matrix"]["pause_resume"]),
                "paused_seek_no_pullback": all(abs(item["immediate_error"]) <= 1.0 and item["settled_error"] >= -40.0 for item in self.result["playback_matrix"]["seek_paused"]),
                "playing_seek_no_pullback": not any(item["old_observation_pullback"] for item in self.result["playback_matrix"]["seek_playing"]),
                "rapid_seek_no_pullback": not any(item["old_observation_pullback"] for item in self.result["playback_matrix"]["rapid_ab_seek"]),
                "speed_backward_zero": not any(item["backward_jumps"] for item in self.result["playback_matrix"]["speeds"]),
                "dense_selection_model_under_50ms": float(dense_markers.get("T3_selection_model_correct", 1e9)) < 50.0,
                "dense_first_visual_under_100ms": float(dense_markers.get("T4_first_visible_selected_row_paint", 1e9)) < 100.0,
                "dense_settled_under_250ms": float(dense_markers.get("T6_event_loop_settled", 1e9)) < 250.0,
                "normal_first_visual_under_50ms": float(normal_markers.get("T4_first_visible_selected_row_paint", 1e9)) < 50.0,
                "bulk_delete_one_transaction": self.result["selection"]["bulk_delete"]["undo_entries_added"] == 1 and self.result["selection"]["bulk_delete"]["commits_added"] == 1,
                "text_editor_ctrl_a": self.result["selection"]["text_editor"]["selected_text"] == "focus contract",
                "action_phase_sync_mpv_ipc_zero": not self._sync_ipc,
            }
            self.result["accepted"] = all(self.result["gates"].values())
        except Exception as exc:
            self.result["errors"].append(f"{type(exc).__name__}: {exc}")
            self.result["accepted"] = False
        finally:
            self.result["finished_at"] = time.time()
            self.result["duration_seconds"] = round(self.result["finished_at"] - self.result["started_at"], 3)
            self._write()
            try:
                GLOBAL_RENDERER_SERVICE.shutdown()
            except Exception:
                pass
            QTimer.singleShot(250, self.window.close)


__all__ = ["P73BRuntimeAudit"]
