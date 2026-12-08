"""2026-12-08 round 3: the player window never gets tiny while a divider is dragged.

User: dragging the list/video divider while paused showed a flat colour or a wrong-size picture
for the whole drag, and only the resting redraw fixed it. Real-desktop evidence (mpv log): with
the column pushed to nothing the player window was 1x1, mpv (gpu-next, correct-downscaling)
built a 3840-tap downscaling pass for it and stopped for 0.3-2 s, so it missed every size the
column grew through and Windows stretched the 1x1 picture over the window. The window now keeps
at least 64 px on its short side; above that it is exactly the fitted picture as before.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, QSize
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio.video_viewport import (MIN_NATIVE_VIDEO_SIDE, VideoViewportHost, fitted_video_rect,
                                               native_video_rect)

APP = QApplication.instance() or QApplication([])


@pytest.mark.parametrize('size', [QSize(990, 557), QSize(1162, 557), QSize(300, 900), QSize(114, 64)])
def test_a_picture_big_enough_is_exactly_the_fitted_one(size):
    assert native_video_rect(size, 16 / 9) == fitted_video_rect(size, 16 / 9)


@pytest.mark.parametrize('size', [QSize(0, 0), QSize(1, 1), QSize(1, 557), QSize(40, 557), QSize(990, 20),
                                  QSize(113, 63)])
def test_the_player_window_is_never_shorter_than_64_px(size):
    rect = native_video_rect(size, 16 / 9)
    assert min(rect.width(), rect.height()) == MIN_NATIVE_VIDEO_SIDE
    assert abs(rect.width() / rect.height() - 16 / 9) < 0.02          # the picture keeps its shape
    assert abs(rect.x() + rect.width() / 2 - size.width() / 2) <= 1   # centred in the column
    assert abs(rect.y() + rect.height() / 2 - size.height() / 2) <= 1


def test_portrait_media_keeps_64_px_across():
    rect = native_video_rect(QSize(20, 20), 9 / 16)
    assert (rect.width(), rect.height()) == (64, 114)


def test_the_host_never_gives_its_canvas_a_tiny_size():
    host = VideoViewportHost()
    canvas = QWidget()
    host.set_canvas(canvas)
    host.set_video_size(1920, 1080)
    host.show()
    host.resize(990, 557)
    assert canvas.geometry() == QRect(0, 0, 990, 557)
    for width in (300, 120, 40, 1, 0):                                 # the column pushed to nothing
        host.resize(width, 557)
        assert min(canvas.width(), canvas.height()) >= MIN_NATIVE_VIDEO_SIDE
    host.resize(500, 557)                                              # and back
    assert canvas.geometry() == fitted_video_rect(QSize(500, 557), 16 / 9)
    host.close()
