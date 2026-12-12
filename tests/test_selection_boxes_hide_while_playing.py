"""2026-12-09 (user): while a keyframed clip or caption moved during playback, the
box around it stayed where it was. Boxes now show while paused only.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QWidget  # noqa: E402

from twobyteasr.playback.studio_mpv import VIDEO_TRANSFORM_OVERLAY_ID  # noqa: E402
from twobyteasr.playback.video_compositor import VideoCompositionScene  # noqa: E402
from twobyteasr.studio.playback_selection_boxes import HIDDEN_FLAG, playback_state_changed  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Canvas(QWidget):
    def __init__(self):
        super().__init__()
        self.published, self.removed, self.active = [], [], set()

    def publish_compositor_overlay(self, slot, image, rect, **_options):
        self.published.append(int(slot))
        self.active.add(int(slot))
        return True

    def remove_compositor_overlay(self, slot, **_options):
        self.removed.append(int(slot))
        self.active.discard(int(slot))
        return True

    def active_compositor_overlay_ids(self):
        return sorted(self.active)


def _layer(path, **transform):
    return {
        "track_id": "V1", "track_name": "V1", "track_locked": False, "clip_id": "clip-v1",
        "source_path": str(path), "source_ms": 1_000, "fps": 30.0, "source_w": 1920.0, "source_h": 1080.0,
        "primary_media": True, "effects": {}, "audio_enabled": True, "track_muted": False,
        "transform": {"position_x": 0.5, "position_y": 0.5, "scale_x": 1.0, "scale_y": 1.0, **transform},
    }


def _compose(scene, layer, media, paused):
    scene.set_composition([layer], paused=paused, rate=1.0, audio_master_track_id="V1", base_track_id="V1",
                          volume=0.0, project_ms=1_000, mpv_path=str(media))


def _settle(scene):
    scene.grab()
    scene._publish_native_frames()
    APP.processEvents()


def test_transform_box_leaves_when_playing_and_returns_when_paused(tmp_path):
    media = tmp_path / "main.flv"
    media.write_bytes(b"x")
    canvas = Canvas()
    canvas.resize(800, 450)
    scene = VideoCompositionScene(canvas)
    scene.setGeometry(0, 0, 800, 450)
    canvas.show()
    try:
        scene.set_selected_clip("clip-v1")
        layer = _layer(media)
        _compose(scene, layer, media, paused=True)
        _settle(scene)
        assert scene.isVisible()
        assert VIDEO_TRANSFORM_OVERLAY_ID in canvas.active, "paused: the box is on the picture"
        center = scene._layer_polygons["clip-v1"].boundingRect().center()
        assert scene._selected_frame()[0] is not None

        _compose(scene, layer, media, paused=False)
        APP.processEvents()
        assert VIDEO_TRANSFORM_OVERLAY_ID not in canvas.active, "playing: no box left standing"
        assert scene._selected_frame() == (None, None), "playing: nothing to grab"
        scene._hover(QPointF(center))
        assert not getattr(scene, "_gizmo_cursor", False)

        _compose(scene, layer, media, paused=True)
        _settle(scene)
        assert VIDEO_TRANSFORM_OVERLAY_ID in canvas.active, "paused again: the box is back"
        assert scene._selected_frame()[0] is not None
    finally:
        canvas.close(); canvas.deleteLater(); APP.processEvents()


def test_playing_render_draws_no_handles(tmp_path):
    media = tmp_path / "main.flv"
    media.write_bytes(b"x")
    scene = VideoCompositionScene()
    scene.resize(800, 450)
    try:
        scene.set_selected_clip("clip-v1")
        layer = _layer(media)
        _compose(scene, layer, media, paused=True)
        scene._render_composition()
        assert not scene._native_frames[1].isNull()
        scene._paused = False          # a render that happens while playing
        scene._render_composition()
        assert scene._native_frames[1].isNull()
    finally:
        scene.close(); scene.deleteLater()


class _Page(QWidget):
    def __init__(self):
        super().__init__()
        self.video = QWidget(self)
        self.position_overlay = _Overlay(self.video)
        self.position_edit_button = QCheckBox(self)
        self.position_edit_button.setChecked(True)
        self.selected_cue_id = "cue-1"
        self.export_workspace = None
        self.synced = 0

    def _sync_transform_visual_overlay(self):
        self.synced += 1


class _Overlay(QWidget):
    _dragging = False

    def sync_to_video(self, video):
        self.setGeometry(video.rect())


def test_caption_box_hides_on_play_and_comes_back_on_pause():
    page = _Page()
    page.resize(400, 300)
    page.show()
    page.position_overlay.show()
    try:
        playback_state_changed(page, False)
        assert not page.position_overlay.isVisible()
        assert getattr(page, HIDDEN_FLAG)
        playback_state_changed(page, True)
        assert page.position_overlay.isVisible()
        assert not getattr(page, HIDDEN_FLAG)
        assert page.synced == 1
    finally:
        page.close(); page.deleteLater(); APP.processEvents()


def test_caption_box_stays_away_when_its_tool_was_turned_off_meanwhile():
    page = _Page()
    page.show()
    page.position_overlay.show()
    try:
        playback_state_changed(page, False)
        page.position_edit_button.setChecked(False)
        playback_state_changed(page, True)
        assert not page.position_overlay.isVisible()
        # A box that was not up before playing is not brought up by pausing.
        playback_state_changed(page, False)
        playback_state_changed(page, True)
        assert not page.position_overlay.isVisible()
    finally:
        page.close(); page.deleteLater(); APP.processEvents()
