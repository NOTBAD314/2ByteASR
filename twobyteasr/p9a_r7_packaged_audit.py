"""Packaged P9A-R7 audit for real long-media startup, waveform, and seeks.

This reuses the R6 native mpv/frame evidence and adds the startup milestones
and bounded system samples required by the R7 acceptance contract.  It is an
automated evidence harness; human operation remains a separate gate.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest

from .p9a_r6_packaged_audit import P9AR6PackagedAudit


class P9AR7PackagedAudit(P9AR6PackagedAudit):
    """Run the real 2h+ FLV startup trace followed by five human-like seeks."""

    TARGETS = (30.0, 600.0, 1800.0, 3600.0, 6600.0)
    SAMPLE_INTERVAL_SECONDS = 0.5
    SAMPLE_WINDOW_SECONDS = 30.0

    def __init__(self, window, output_dir: str | os.PathLike[str]) -> None:
        super().__init__(window, output_dir)
        self.result["schema"] = "2byteasr.p9a-r7-packaged-audit.v1"
        self.result["evidence_class"] = "PACKAGED QT REAL-WIDGET AUTOMATION"
        self.result["startup"] = {}
        self.result["system_samples"] = []
        self._monitor_stop = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._sample_lock = threading.Lock()
        self._last_sample = 0.0
        self._heartbeat = 0.0
        self._heartbeat_seen = 0.0
        self._last_disk_read = None
        self._last_disk_time = None

    def start(self) -> None:
        self._heartbeat = time.perf_counter()
        self._heartbeat_seen = self._heartbeat
        self._monitor_thread = threading.Thread(
            target=self._monitor_system,
            name="p9a-r7-system-monitor",
            daemon=True,
        )
        self._monitor_thread.start()
        QTimer.singleShot(0, self._run)

    def _elapsed_from_project_open_ms(self) -> float:
        started = float(getattr(self.page, "_studio_startup_started_perf", 0.0) or 0.0)
        if started:
            return round(max(0.0, time.perf_counter() - started) * 1000.0, 3)
        return round((time.perf_counter() - float(self.result["started_at"])) * 1000.0, 3)

    def _record_sample(self, payload: dict[str, Any]) -> None:
        payload.setdefault("elapsed_ms", self._elapsed_from_project_open_ms())
        with self._sample_lock:
            self.result["system_samples"].append(payload)

    def _monitor_system(self) -> None:
        """Sample process/system pressure without touching Qt from this thread."""
        try:
            import psutil
        except Exception as exc:  # pragma: no cover - packaged dependency guard
            self._record_sample({"error": f"psutil:{type(exc).__name__}: {exc}"})
            return
        process = psutil.Process(os.getpid())
        deadline = time.perf_counter() + self.SAMPLE_WINDOW_SECONDS
        while not self._monitor_stop.is_set() and time.perf_counter() < deadline:
            started = time.perf_counter()
            payload: dict[str, Any] = {"sampled_at": time.time()}
            try:
                payload["cpu_percent"] = round(float(process.cpu_percent(None)), 2)
                memory = process.memory_info()
                payload["rss_mb"] = round(float(memory.rss) / 1024**2, 2)
                io = psutil.disk_io_counters()
                now = time.perf_counter()
                if io is not None and self._last_disk_read is not None and self._last_disk_time:
                    delta_s = max(0.001, now - self._last_disk_time)
                    payload["disk_read_mb_s"] = round(
                        max(0.0, float(io.read_bytes) - self._last_disk_read) / 1024**2 / delta_s,
                        2,
                    )
                self._last_disk_read = int(io.read_bytes) if io is not None else None
                self._last_disk_time = now
                children = []
                for candidate in psutil.process_iter(["pid", "name", "cmdline"]):
                    try:
                        name = str(candidate.info.get("name") or "").lower()
                        command = " ".join(candidate.info.get("cmdline") or []).lower()
                        if "ffmpeg" in name or "ffmpeg" in command or "python" in name or "python" in command:
                            children.append({"pid": candidate.pid, "name": name})
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
                payload["active_ffmpeg"] = sum("ffmpeg" in item["name"] for item in children)
                payload["active_python_workers"] = sum("python" in item["name"] for item in children)
            except Exception as exc:
                payload["error"] = f"{type(exc).__name__}: {exc}"
            payload["monitor_elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
            self._record_sample(payload)
            self._monitor_stop.wait(self.SAMPLE_INTERVAL_SECONDS)

    def _sample_qt_if_due(self) -> None:
        now = time.perf_counter()
        if now - self._last_sample < self.SAMPLE_INTERVAL_SECONDS:
            return
        self._last_sample = now
        gap_ms = max(0.0, (now - self._heartbeat_seen) * 1000.0)
        self._heartbeat_seen = now
        controller = getattr(self.page.video, "controller", None)
        observed: Mapping[str, Any] = {}
        if controller is not None:
            try:
                value = controller.observed_properties()
                if isinstance(value, Mapping):
                    observed = value
            except Exception:
                observed = {}
        frame = observed.get("video-frame-info") if isinstance(observed, Mapping) else {}
        self._record_sample(
            {
                "qt_main_thread_stall_ms": round(gap_ms, 3),
                "mpv_dropped_frames": observed.get("frame-drop-count", observed.get("dropped-frames")),
                "mpv_cache_state": observed.get("cache", observed.get("cache-buffering-state")),
                "mpv_time_pos": observed.get("time-pos"),
                "mpv_seeking": observed.get("seeking"),
                "video_frame_signal": bool(isinstance(frame, Mapping) and any(
                    frame.get(key) is not None for key in ("pts", "estimated-frame-number", "picture-type")
                )),
            }
        )

    def _pump(self, milliseconds: int) -> None:
        deadline = time.perf_counter() + max(0, int(milliseconds)) / 1000.0
        while time.perf_counter() < deadline:
            self.app.processEvents()
            self._heartbeat = time.perf_counter()
            self._sample_qt_if_due()
            remaining = max(1, round((deadline - time.perf_counter()) * 1000.0))
            QTest.qWait(min(16, remaining))

    def _run(self) -> None:
        try:
            self._wait(lambda: self.page.project is not None, 60.0, "project")
            self._wait(
                lambda: self.page.video.controller is not None and self.page.video.controller.running,
                45.0,
                "mpv",
            )
            # Let the real startup event loop run before seeks disturb decoder state.
            self._pump(30_000)
            # Coarse waveform visibility is the startup target; keep the
            # packaged process alive for a bounded refinement phase so the
            # trace can distinguish "still decoding" from "never completed".
            waveform_complete_deadline = time.perf_counter() + 180.0
            while time.perf_counter() < waveform_complete_deadline:
                milestones = dict(getattr(self.page, "_studio_startup_milestones", {}) or {})
                if "WAVEFORM_COMPLETE" in milestones:
                    break
                self._pump(250)
            milestones = dict(getattr(self.page, "_studio_startup_milestones", {}) or {})
            startup_started = float(getattr(self.page, "_studio_startup_started_perf", 0.0) or 0.0)
            waveform_events = {
                name: value for name, value in milestones.items()
                if name.startswith("WAVEFORM_")
            }
            self.result["startup"] = {
                "project_open_elapsed_ms": round((time.perf_counter() - startup_started) * 1000.0, 3)
                if startup_started else None,
                "milestones_ms": milestones,
                "waveform_milestones_ms": waveform_events,
                "media_path": str(getattr(self.page.project.media, "path", "") or ""),
            }
            rows = [self._seek_one(target) for target in self.TARGETS]
            metadata = self._metadata()
            self.result["phases"]["real_flv"] = {
                "media_path": str(getattr(self.page.project.media, "path", "")),
                "metadata": metadata,
                "seeks": rows,
            }
            required_milestones = (
                "MPV_FIRST_FRAME", "MPV_FIRST_AUDIO", "MEDIA_CLOCK_READY",
                "WAVEFORM_REQUESTED", "WAVEFORM_FIRST_TILE_READY", "WAVEFORM_VISIBLE",
                "WAVEFORM_COMPLETE",
            )
            checks = {
                "exact_packaged_exe": bool(getattr(sys, "frozen", False)),
                "real_asr_workers_present": bool(
                    (self.result.get("runtime_fingerprint", {}).get("features", {}) or {}).get(
                        "P9A_R7_REAL_ASR_WORKERS_PRESENT"
                    )
                ),
                "real_flv_path": bool(metadata.get("source_path") and str(metadata.get("source_path")).lower().endswith(".flv")),
                "startup_milestones_present": all(name in milestones for name in required_milestones),
                "waveform_first_visible_under_5s": bool(
                    milestones.get("WAVEFORM_VISIBLE") is not None
                    and float(milestones["WAVEFORM_VISIBLE"]) < 5000.0
                ),
                "all_seeks_settled": all(row["checks"]["settled"] for row in rows),
                "all_timeline_targets": all(row["checks"]["timeline_target_within_150ms"] for row in rows),
                "all_mpv_targets": all(row["checks"]["mpv_target_within_150ms"] for row in rows),
                "all_av_offsets_under_150ms_when_observed": all(row["checks"]["av_hard_gate_if_observed"] for row in rows),
                "all_live_decode_observed": all(row["checks"]["live_decode_observed"] for row in rows),
                "all_video_frames_observed": all(row["checks"]["video_frame_observed"] for row in rows),
                "all_audio_pts_observed": all(row["checks"]["audio_pts_observed"] for row in rows),
                "system_samples_recorded": bool(self.result["system_samples"]),
            }
            self.result["checks"] = checks
        except Exception as exc:
            self.result["errors"].append(f"{type(exc).__name__}: {exc}")
        finally:
            self._monitor_stop.set()
            self.result["accepted"] = bool(
                not self.result["errors"] and all(self.result.get("checks", {}).values())
            )
            self.result["elapsed_s"] = round(time.time() - self.result["started_at"], 3)
            self._write()
            QTimer.singleShot(500, self.window.close)
            QTimer.singleShot(900, self.app.quit)


__all__ = ["P9AR7PackagedAudit"]
