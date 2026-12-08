"""2026-12-06 user diagnostics (295 s session, cue_count 0, no overlays):

* COMPOSITOR_OVERLAY_LIFECYCLE fired 2,317 times, 2,140 of them ('REMOVE', 0):
  the compositor's forced clears sent an mpv IPC remove plus a log line for
  an empty slot several times a second.
* MEDIA_CLOCK_POSITION and MEDIA_CLOCK_OWNER were written 1,461 times each:
  every mpv time-pos notification during plain playback produced two records.
"""

from __future__ import annotations

import os
import threading
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from twobyteasr.playback.studio_mpv import MpvController
from twobyteasr.studio.studio_video_canvas import MpvCanvas

APP = QApplication.instance() or QApplication([])


class _Page:
    def __init__(self):
        self.events = []

    def _studio_trace(self, event, **fields):
        self.events.append((event, fields))

    def count(self, name):
        return sum(1 for event, _fields in self.events if event == name)


class _Controller:
    running = True

    def __init__(self):
        self.removed = []
        self.applied = {}

    def overlay_may_show(self, overlay_id):
        return bool(self.applied.get(int(overlay_id), {}).get("visible"))

    def post_remove_overlay(self, overlay_id, **_kwargs):
        self.removed.append(int(overlay_id))
        self.applied[int(overlay_id)] = {"visible": False}
        return True


def _canvas():
    canvas = MpvCanvas()
    page = _Page()
    canvas._studio_page = lambda: page
    canvas.controller = _Controller()
    return canvas, page


def test_forced_clear_of_an_empty_slot_sends_nothing(tmp_path):
    canvas, page = _canvas()
    try:
        epoch = canvas._video_overlay_epoch
        for _ in range(100):  # the compositor clearing slot 0 every frame
            assert canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
        assert canvas.controller.removed == []
        assert page.count("COMPOSITOR_OVERLAY_LIFECYCLE") == 0
        # In-flight frames for the slot are still revoked every time.
        assert canvas._video_overlay_epoch == epoch + 100
    finally:
        canvas.deleteLater()


def test_forced_clear_still_removes_pixels_mpv_acknowledged(tmp_path):
    canvas, page = _canvas()
    try:
        # A publisher thread wrote the slot directly; the GUI registry never saw it.
        canvas.controller.applied[0] = {"visible": True}
        assert canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
        assert canvas.controller.removed == [0]
        assert page.count("COMPOSITOR_OVERLAY_LIFECYCLE") == 1
        # Once mpv confirmed the removal, repeating it is free.
        canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
        assert canvas.controller.removed == [0]
        # A slot the GUI itself registered is always removed.
        canvas._active_compositor_overlays.add(canvas.ADVANCED_OVERLAY_ID)
        canvas.remove_compositor_overlay(canvas.ADVANCED_OVERLAY_ID, force=True)
        assert canvas.controller.removed == [0, canvas.ADVANCED_OVERLAY_ID]
    finally:
        canvas.deleteLater()


def test_unknown_player_keeps_the_unconditional_remove(tmp_path):
    canvas, _page = _canvas()

    class Legacy:
        running = True
        removed = []

        def post_remove_overlay(self, overlay_id, **_kwargs):
            self.removed.append(int(overlay_id))
            return True

    canvas.controller = Legacy()
    try:
        canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
        assert canvas.controller.removed == [0]
    finally:
        canvas.deleteLater()


class _Process:
    def poll(self):
        return None


class _Actor:
    """Runs queued commands only when told to, in order."""

    def __init__(self):
        self.queue = []

    def post(self, callback, **_kwargs):
        self.queue.append(callback)
        return True

    def run(self):
        while self.queue:
            self.queue.pop(0)()


def _real_controller(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    controller = MpvController(executable)
    controller._process, controller._actor = _Process(), _Actor()
    controller.sent = []
    controller._send = lambda command, timeout=2.0: controller.sent.append(command[0]) or {"error": "success"}
    return controller


GEOMETRY = dict(x=0, y=0, width=2, height=2, stride=8)


def test_clear_is_not_skipped_while_a_worker_frame_awaits_its_acknowledgement(tmp_path):
    """Mask / compositor / boundary workers post to the player directly. Their
    validity check has passed and mpv is drawing the frame, but has not
    answered yet: skipping the clear now would leave a ghost on screen."""
    canvas, _page = _canvas()
    controller = canvas.controller = _real_controller(tmp_path)
    on_wire, answer = threading.Event(), threading.Event()

    def slow_send(command, timeout=2.0):
        controller.sent.append(command[0])
        if command[0] == "overlay-add":
            on_wire.set()
            assert answer.wait(5)
        return {"error": "success"}

    controller._send = slow_send
    try:
        epoch = canvas._video_overlay_epoch
        controller.post_raw_overlay(0, tmp_path / "f.bgra", **GEOMETRY,
                                    valid_when=lambda: epoch == canvas._video_overlay_epoch)
        worker = threading.Thread(target=controller._actor.queue.pop(0))
        worker.start()
        assert on_wire.wait(5)
        assert 0 not in controller.applied_visual_state()["overlays"]  # not acknowledged
        canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
        answer.set()
        worker.join(5)
        controller._actor.run()
        assert controller.sent == ["overlay-add", "overlay-remove"]
        assert not controller.overlay_may_show(0)
        # The slot is provably empty again, so further clears cost nothing.
        canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
        assert controller._actor.queue == []
    finally:
        answer.set()
        canvas.deleteLater()


def test_a_remove_never_accounts_for_a_picture_queued_after_it(tmp_path):
    controller = _real_controller(tmp_path)
    assert not controller.overlay_may_show(0)
    controller.post_raw_overlay(0, tmp_path / "a.bgra", **GEOMETRY)
    controller.post_remove_overlay(0)
    controller.post_raw_overlay(0, tmp_path / "b.bgra", **GEOMETRY)
    controller._actor.queue.pop(0)()
    controller._actor.queue.pop(0)()  # the remove ran; picture b is still queued
    assert controller.overlay_may_show(0)
    assert not controller.overlay_may_show(1)
    controller._actor.run()
    controller.remove_overlay(0)
    assert not controller.overlay_may_show(0)


def _adopt(canvas, position_ms, *, source, paused=False, seeking=False):
    canvas._adopt_playback_snapshot(SimpleNamespace(
        presentation_media_ms=position_ms, paused=paused, seeking=seeking,
        playback_rate=1.0, source=source,
    ))


def test_mpv_position_notifications_log_once_a_second_and_owner_on_change(tmp_path):
    canvas, page = _canvas()
    canvas.controller = None
    try:
        _adopt(canvas, 1_000.0, source="user_seek")
        for index in range(1, 61):  # one second of mpv time-pos notifications
            _adopt(canvas, 1_000.0 + index * 16.7, source="property_change")
        assert page.count("MEDIA_CLOCK_POSITION") <= 2
        assert page.count("MEDIA_CLOCK_OWNER") == 1
        assert page.count("POSITION_MUTATION") <= 2
        # A seek still logs its position at once; the owner did not change.
        _adopt(canvas, 30_000.0, source="property_change", seeking=True)
        assert page.count("MEDIA_CLOCK_POSITION") <= 3
        assert page.count("MEDIA_CLOCK_OWNER") == 1
        # A new source is an owner change and is logged.
        canvas._media_path = r"X:\other.mp4"
        _adopt(canvas, 30_016.7, source="property_change")
        assert page.count("MEDIA_CLOCK_OWNER") == 2
    finally:
        canvas.deleteLater()
