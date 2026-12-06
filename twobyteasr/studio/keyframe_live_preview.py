"""Show a dragged keyframe value on the frame already on screen (2026-12-04).

A curve handle, an influence slider or a 回弹 / 弹跳 slider used to write the project
every 90 ms while it was dragged, and each write took about 16 ms of undo, history and
revision work. Now a drag only changes what the preview draws: the clip's effects are
overridden for the compositor (``page._video_effects_preview_overrides``, the same
override the effect sliders use), the pictures decoded for the standing playhead are
drawn again with the new values (``VideoCompositionScene.retransform``), and the project
gets one write when the control is let go.

At most one picture per ``FRAME_MS``: the first change is drawn at once, later ones wait
for the next frame and only the newest is drawn.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer

from ..timeline.studio_clip_edit import video_track_locked

FRAME_MS = 16


class LivePreview(QObject):
    """What the 关键帧 section shows but has not written yet."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.values = {}            # effects name -> value on screen, not in the project
        self.clip_id = None
        self.queued = None          # callable giving the next {effects name: value}
        self.reused = 0             # pictures drawn again from frames already decoded
        self.composed = 0           # times the whole composition had to be set instead
        self.timer = QTimer(self, singleShot=True, interval=FRAME_MS)
        self.timer.timeout.connect(self._next_frame)

    def effects(self, effects):
        """``effects`` as the preview shows them."""
        return dict(effects, **self.values) if self.values else effects

    def queue(self, build):
        """Show ``build()`` (``{effects name: value}``) within one frame."""
        if self.timer.isActive():
            self.queued = build
            return
        self.show(build())
        self.timer.start()

    def _next_frame(self):
        build, self.queued = self.queued, None
        if build is not None:
            self.show(build())
            self.timer.start()

    def show(self, values):
        page = self.panel.page
        track, clip = page._selected_video_clip()
        if not values or clip is None or clip.id != self.panel.clip_id or video_track_locked(page.project, track):
            return False
        if self.clip_id not in (None, clip.id):
            self.stop()
        self.clip_id = clip.id
        self.values.update(values)
        overrides = page._video_effects_preview_overrides
        overrides[clip.id] = dict(overrides.get(clip.id) or {}, **values)
        stamp = int(page.timeline.playhead_ms)
        layers = page._multitrack_preview_layers(stamp)
        scene = getattr(page, 'video_compositor', None)
        cut = getattr(page, '_cut_preview', None)
        retransform = getattr(scene, 'retransform', None)
        if callable(retransform) and (cut is None or cut.current() is None) and retransform(layers):
            self.reused += 1
        else:
            # Not the frame on screen (first change away from the default picture, another clip):
            # set the composition once; the changes after it reuse its frames.
            page._sync_video_compositor(stamp, layers=layers)
            self.composed += 1
        return True

    def stop(self):
        """Forget what is shown. The caller writes it, or calls ``resync`` when nothing is written."""
        self.timer.stop()
        self.queued = None
        if self.clip_id is None:
            return False
        overrides = self.panel.page._video_effects_preview_overrides
        kept = {name: value for name, value in (overrides.get(self.clip_id) or {}).items() if name not in self.values}
        if kept:
            overrides[self.clip_id] = kept
        else:
            overrides.pop(self.clip_id, None)
        self.values, self.clip_id = {}, None
        return True

    def resync(self):
        page = self.panel.page
        if getattr(page, 'project', None) is not None and hasattr(page, 'timeline'):
            page._sync_video_compositor(int(page.timeline.playhead_ms))
