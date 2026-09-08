"""Transient timing view feeding Studio's existing LIVE canvas and owner.

Rasters are prepared once per gesture on workers; pointer frames only change
intervals and sample the existing canvas. No project/revision/undo writes.
"""
from __future__ import annotations

import threading
from dataclasses import replace

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QPixmap

from .advanced_live_renderer import render_live_snapshot
from .visual_snapshot import build_visual_cue_snapshot
from .visual_runtime import VisualOwner


class CueTimingPreview(QObject):
    ready = Signal(int, str, object, object)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.active = False
        self.generation = 0
        self.values = {}
        self.frames = {}
        self.bound_cue = ""
        self.ready.connect(self._ready)

    def start(self, values):
        page = self.page
        self.generation += 1
        generation = self.generation
        self.active = True
        self.values = dict(values)
        self.frames = {}
        self.bound_cue = ""
        page._advanced_live_inflight_key = ""
        page._visual_update_timer.stop()
        page._initial_preview_timer.stop()
        width, height = page._advanced_preview_size()
        # Include the cue beneath the playhead, so moving the selection off it
        # can expose the unchanged neighbour without consulting stale ASS.
        cue_ids = set(values)
        cue_ids.update(c.id for c in page.project.cues
                       if c.start_ms <= page.timeline.playhead_ms < c.end_ms)
        snapshots = [build_visual_cue_snapshot(page.project, key, width=width,
                                              height=height, fps=30.) for key in cue_ids]
        canvas = page.advanced_cue_overlay
        for snapshot in snapshots:
            if (canvas._snapshot is not None
                    and canvas._snapshot.stable_hash() == snapshot.stable_hash()
                    and not canvas._source.isNull()):
                self.frames[snapshot.cue_id] = (QPixmap(canvas._source), snapshot)

        def prepare():
            for snapshot in snapshots:
                if generation != self.generation:
                    return
                image = render_live_snapshot(snapshot, width=width, height=height,
                                             device_pixel_ratio=1.)
                self.ready.emit(generation, snapshot.cue_id, image, snapshot)
        threading.Thread(target=prepare, daemon=True, name="timeline-live-prepare").start()
        self.present()

    def _ready(self, generation, cue_id, image, snapshot):
        if not self.active or generation != self.generation:
            return
        self.frames[cue_id] = (QPixmap.fromImage(image), snapshot)
        self.present()

    def update(self, values):
        if not self.active:
            return
        self.values = dict(values)
        page = self.page
        selected = values.get(page.selected_cue_id)
        if selected is not None:
            page._updating_editor = True
            try:
                page.start_ms.setValue(selected.start_ms)
                page.duration_ms.setValue(selected.end_ms-selected.start_ms)
            finally:
                page._updating_editor = False
        self.present()

    def cue_at_playhead(self):
        page = self.page
        position = page.timeline.playhead_ms
        candidates = []
        for cue in page.project.cues:
            value = self.values.get(cue.id)
            if value:
                cue = replace(cue, start_ms=value.start_ms, end_ms=value.end_ms,
                              speaker_id=value.speaker_id)
            if (cue.start_ms <= position < cue.end_ms
                    and page._subtitle_track_visibility.get(cue.speaker_id, True)
                    and cue.speaker_id not in page.timeline.hidden_speakers):
                candidates.append(cue)
        return next((c for c in candidates if c.id == page.selected_cue_id),
                    candidates[0] if candidates else None)

    def present(self):
        page = self.page
        canvas = page.advanced_cue_overlay
        cue = self.cue_at_playhead() if self.active else None
        frame = self.frames.get(cue.id) if cue else None
        page.video.set_native_subtitle_visible(False)
        if frame:
            pixmap, snapshot = frame
            if self.bound_cue != cue.id:
                canvas.set_base_geometry(page.position_overlay._content_rect().toRect())
                canvas.set_visual(pixmap, snapshot)
                self.bound_cue = cue.id
            canvas.set_timing_preview(cue.start_ms, cue.end_ms)
            canvas.setVisible(True)
            canvas.sync_time(page.timeline.playhead_ms, paused=bool(page.video._paused))
            page._visual_ownership.commit(VisualOwner.ADVANCED_LIVE, cue_id=cue.id,
                                           snapshot_hash=snapshot.stable_hash(), request_key="timeline-preview")
        else:
            canvas.hide()
            self.bound_cue = ""
            page._visual_ownership.commit(VisualOwner.NONE, cue_id="", snapshot_hash="", request_key="")
        return page.subtitle_visibility_trace(reason="timing_preview")

    def finish(self, committed):
        if not self.active:
            return
        self.active = False
        self.generation += 1
        self.page.advanced_cue_overlay.set_timing_preview()
        self.values = {}
        self.frames = {}
        self.bound_cue = ""
        page = self.page
        page._advanced_active_cue_id = ""
        if page.project and page.selected_cue_id:
            page.cue_controller._select_cue_ui(page.selected_cue_id, refresh_advanced=False)
        page._activate_selected_advanced_if_needed(force=True)
        page.ensure_active_subtitle_renderer(reason="timing_finished")
