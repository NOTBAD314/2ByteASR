"""Real paused preroll and late callbacks cannot silently advance a playhead."""
from unittest.mock import Mock

import pytest
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication,QWidget

from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController


@pytest.mark.parametrize('paused', [True,False])
def test_preroll_obeys_requested_transport(paused):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    controller = QtEmbeddedVideoController(parent)
    controller.start()
    original = controller.player
    player = Mock()
    controller.player = player
    controller._desired_paused = paused
    controller._seek_target = .423
    controller._properties['path'] = 'movie.mp4'
    controller._load_serial = 5
    try:
        controller._status(QMediaPlayer.LoadedMedia)
        player.setPosition.assert_called_once_with(423)
        assert player.play.call_count == int(not paused)
        assert player.pause.call_count == int(paused)
        controller._finish_preroll(4)
        assert player.play.call_count == int(not paused)
        controller._first_frame = True
        controller._finish_preroll(5)
        assert player.play.call_count == int(not paused)
        controller._first_frame = False
        controller._finish_preroll(5)
        assert player.play.call_count == 1
    finally:
        controller.player = original
        controller.close()
        parent.close()
