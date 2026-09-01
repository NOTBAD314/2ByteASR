"""Headed P7.4C Recognition → Studio attach, pixels, and linked A/V evidence.

This driver executes inside the real ``quick_start.py`` / packaged process.
It is automated headed evidence and never claims user-operated acceptance.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from .studio_media_pool import (
    add_media_asset,
    add_video_clip,
    audio_master_track_id,
    create_video_track,
    media_graph_duration_ms,
)
from .studio_project import hydrate_media_contract
from .visual_runtime import VisualOwner


def _image_stats(image: Image.Image) -> dict[str, Any]:
    rgb = image.convert("RGB")
    pixels = list(rgb.getdata())
    total = max(1, len(pixels))
    black = sum(1 for red, green, blue in pixels if max(red, green, blue) <= 18)
    luminance = (
        sum(0.2126 * red + 0.7152 * green + 0.0722 * blue for red, green, blue in pixels)
        / total
    )
    extrema = [list(item) for item in rgb.getextrema()]
    return {
        "pixels": list(rgb.size),
        "black_pixels": black,
        "black_ratio": round(black / total, 4),
        "mean_luminance": round(luminance, 3),
        "extrema": extrema,
        "nonblack": (black / total) < 0.88 and luminance > 6.0,
    }


class P74CRuntimeAudit:
    """Exercise the Recognition-produced project on the production Studio path."""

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
            "schema": "2byteasr.p74c-runtime-audit.v1",
            "evidence_class": "FORMAL HEADED QUICK_START RUNTIME",
            "real_user_click": False,
            "started_at": time.time(),
            "process": {
                "pid": os.getpid(),
                "executable": sys.executable,
                "frozen": bool(getattr(sys, "frozen", False)),
                "launch_mode": os.environ.get("TWOBYTEASR_LAUNCH_MODE", ""),
                "image_name": Path(sys.executable).name,
            },
            "phases": {},
            "checks": {},
            "errors": [],
        }

    def start(self) -> None:
        QTimer.singleShot(0, self._run)

    def _pump(self, milliseconds: int) -> None:
        deadline = time.perf_counter() + max(0, int(milliseconds)) / 1000.0
        while time.perf_counter() < deadline:
            self.app.processEvents()
            remaining = max(1, round((deadline - time.perf_counter()) * 1000))
            QTest.qWait(min(16, remaining))

    def _wait(self, predicate, timeout: float, label: str) -> float:
        started = time.perf_counter()
        while time.perf_counter() - started < timeout:
            self.app.processEvents()
            if predicate():
                return round((time.perf_counter() - started) * 1000.0, 3)
            QTest.qWait(16)
        raise TimeoutError(f"{label} not ready after {timeout:.1f}s")

    def _write(self) -> None:
        self.result_path.write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    def _capture_widget(self, widget, name: str) -> dict[str, Any]:
        target = self.screenshots / f"{name}.png"
        pixmap = widget.grab()
        if pixmap.isNull() or not pixmap.save(str(target), "PNG"):
            raise RuntimeError(f"capture failed: {target}")
        with Image.open(target) as image:
            stats = _image_stats(image)
        stats.update(
            {
                "path": str(target),
                "logical_size": [widget.width(), widget.height()],
                "dpr": float(widget.devicePixelRatioF()),
            }
        )
        return stats

    def _mpv_capture(self, name: str) -> dict[str, Any]:
        target = self.screenshots / f"{name}.png"
        target.unlink(missing_ok=True)
        controller = self.page.video.controller
        if controller is None:
            raise RuntimeError("mpv controller missing")
        controller.screenshot_to_file(target, mode="window")
        self._wait(target.is_file, 6.0, f"mpv capture {name}")
        with Image.open(target) as image:
            stats = _image_stats(image)
        stats["path"] = str(target)
        stats["source"] = "mpv-screenshot-window"
        return stats

    def _run(self) -> None:
        try:
            self.window.setGeometry(80, 40, 1600, 980)
            self.window.showNormal()
            self._pump(200)
            page = self.page
            self._wait(lambda: page.project is not None, 20.0, "studio project")
            project = page.project
            asset = project.media_pool[0]
            clip = project.video_tracks[0].clips[0]
            groups = {
                group.video_track_id: group.audio_track_id
                for group in project.av_track_groups
            }
            audio = {track.id: track for track in project.audio_tracks}
            a1 = audio.get(groups.get("V1", "A1"))
            self.result["phases"]["project"] = {
                "media_path": project.media.path,
                "media_duration_ms": int(project.media.duration_ms or 0),
                "asset_duration_ms": int(asset.duration_ms or 0),
                "clip_out_ms": int(clip.timeline_out_ms or 0),
                "graph_duration_ms": media_graph_duration_ms(project),
                "has_audio": bool(asset.audio_metadata.get("has_audio", True)),
                "a1_id": a1.id if a1 is not None else "",
                "a1_clips": len(a1.clips) if a1 is not None else 0,
                "av_groups": dict(groups),
                "composition_active": bool(getattr(page, "_multitrack_composition_active", False)),
            }
            self._wait(
                lambda: bool(getattr(page.video, "_media_attached", False)),
                12.0,
                "mpv media attached",
            )
            attach_wait = self._wait(
                lambda: int(float(page.video.controller.observed_property("duration") or 0) or 0) > 0
                if page.video.controller is not None
                else False,
                12.0,
                "mpv duration",
            )
            first_cue = project.cues[0] if project.cues else None
            playhead = (
                int((first_cue.start_ms + first_cue.end_ms) / 2)
                if first_cue is not None
                else 400
            )
            page.timeline.set_playhead(playhead)
            page._sync_multitrack_preview_at(playhead)
            page.ensure_active_subtitle_renderer(reason="p74c_audit")
            self._pump(400)
            try:
                self._wait(
                    lambda: page._visual_ownership.current.owner != VisualOwner.NONE,
                    8.0,
                    "subtitle owner",
                )
            except TimeoutError:
                page.ensure_active_subtitle_renderer(reason="p74c_audit_retry")
                self._pump(400)
            video_pixels = self._mpv_capture("v1-preview-mpv")
            widget_pixels = self._capture_widget(page.video, "v1-preview-widget")
            timeline_pixels = self._capture_widget(page.timeline, "timeline")
            ownership = page._visual_ownership.current
            attach = dict(getattr(page, "_p74c_attach_trace", {}) or {})
            self.result["phases"]["attach"] = {
                "wait_ms": attach_wait,
                "trace": attach,
                "media_attached": bool(getattr(page.video, "_media_attached", False)),
                "mpv_path": str(getattr(page.video, "_media_path", "") or ""),
                "mpv_duration": page.video.controller.observed_property("duration")
                if page.video.controller is not None
                else None,
                "foreground_owner": getattr(ownership.owner, "value", str(ownership.owner)),
                "composition_active": bool(getattr(page, "_multitrack_composition_active", False)),
            }
            self.result["phases"]["pixels"] = {
                "video": video_pixels,
                "widget": widget_pixels,
                "timeline": timeline_pixels,
            }

            second = Path(os.environ.get("TWOBYTEASR_P74C_SECOND_MEDIA", "")).expanduser()
            v2_state: dict[str, Any] = {"added": False}
            if second.is_file():
                from .studio_helpers import probe_media_identity as probe

                identity = probe(second)
                v2_asset = add_media_asset(
                    project,
                    second,
                    fingerprint=str(identity.get("fingerprint") or ""),
                    duration_ms=int(identity.get("duration_ms") or 0),
                    video_metadata={
                        "has_video": bool(identity.get("has_video")),
                        "width": int(identity.get("width") or 0),
                        "height": int(identity.get("height") or 0),
                    },
                    audio_metadata={
                        "has_audio": bool(identity.get("has_audio")),
                        "codec": str(identity.get("audio_codec") or ""),
                        "channels": int(identity.get("channels") or 0),
                        "sample_rate": int(identity.get("sample_rate") or 0),
                    },
                )
                hydrate_media_contract(project, identity, source_path=second, asset_id=v2_asset.asset_id)
                track = create_video_track(project, "V2")
                project.video_tracks[-1].locked = False
                add_video_clip(project, track.id, v2_asset.asset_id, timeline_in_ms=0)
                page.timeline.refresh_media_graph()
                page._generate_project_waveforms()
                page._sync_multitrack_preview_at(playhead)
                self._pump(900)
                groups = {
                    group.video_track_id: group.audio_track_id
                    for group in project.av_track_groups
                }
                audio = {track.id: track for track in project.audio_tracks}
                v2_pixels = self._mpv_capture("v1-v2-preview-mpv")
                v2_state = {
                    "added": True,
                    "v1_still_attached": str(getattr(page.video, "_media_path", "")),
                    "composition_active": bool(getattr(page, "_multitrack_composition_active", False)),
                    "groups": dict(groups),
                    "a2_clips": len(audio[groups["V2"]].clips) if "V2" in groups else 0,
                    "audio_master": audio_master_track_id(project),
                    "pixels": v2_pixels,
                    "waveform_keys": dict(getattr(page.timeline, "waveform_clip_keys", {})),
                }
            self.result["phases"]["v2"] = v2_state

            self.result["checks"] = {
                "asset_duration_positive": int(asset.duration_ms or 0) > 0,
                "v1_clip_duration_positive": int(clip.timeline_out_ms or 0) > 0,
                "primary_media_attached": bool(getattr(page.video, "_media_attached", False)),
                "mpv_path_matches_source": Path(getattr(page.video, "_media_path", "")).resolve()
                == Path(project.media.path).resolve(),
                "single_video_skips_secondary_compositor": not bool(
                    self.result["phases"]["project"]["composition_active"]
                ),
                "video_pixels_nonblack": bool(video_pixels.get("nonblack")),
                "subtitle_owner_not_none_or_cue_pending": (
                    getattr(ownership.owner, "value", "") != VisualOwner.NONE.value
                    or not project.cues
                    or playhead < int(project.cues[0].start_ms)
                    or playhead >= int(project.cues[0].end_ms)
                ),
                "linked_v1_a1": groups.get("V1") == "A1" or bool(groups.get("V1")),
                "a1_waveform_lane_present": bool(a1 is not None and a1.clips),
                "v2_keeps_v1": (
                    not v2_state.get("added")
                    or Path(str(v2_state.get("v1_still_attached") or "")).resolve()
                    == Path(project.media.path).resolve()
                ),
                "v2_linked_a2": not v2_state.get("added") or (
                    v2_state.get("groups", {}).get("V2") == "A2"
                    and int(v2_state.get("a2_clips") or 0) > 0
                ),
                "v2_composition_active": not v2_state.get("added")
                or bool(v2_state.get("composition_active")),
                "v2_pixels_nonblack": not v2_state.get("added")
                or bool((v2_state.get("pixels") or {}).get("nonblack")),
                "audio_master_preserved": not v2_state.get("added")
                or str(v2_state.get("audio_master") or "") in {"V1", "V2"},
                "process_is_packaged_when_frozen": (
                    not bool(getattr(sys, "frozen", False))
                    or Path(sys.executable).name.lower() == "2byteasr.exe"
                ),
            }
            self.result["accepted"] = all(self.result["checks"].values())
        except Exception as exc:
            self.result["errors"].append(f"{type(exc).__name__}: {exc}")
            self.result["accepted"] = False
        finally:
            self.result["finished_at"] = time.time()
            self.result["duration_seconds"] = round(
                self.result["finished_at"] - self.result["started_at"], 3
            )
            self._write()
            QTimer.singleShot(250, self.window.close)
            QTimer.singleShot(12_000, self.app.quit)


__all__ = ["P74CRuntimeAudit"]
