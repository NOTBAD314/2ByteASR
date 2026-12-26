"""R2 (Mac): opening a project must not wait for a picture for ever.

0.8.8 repaired it (1d0aaf9f); the 0.9.0 snapshot was written over the repair. The player imitation below is the one of
the 0.8.8 test; the assertion looks only at what the person sees, because later versions solved it another way.
"""
import importlib
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget


def module(*names):
    for name in names:
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    pytest.skip("HRM: 此版沒有 Mac 的 Qt 預覽")


@pytest.fixture
def controller():
    app = QApplication.instance() or QApplication([])
    canvas = QWidget()
    made = module("twobyteasr.studio.studio_qt_preview", "twobyteasr.studio_qt_preview").QtEmbeddedVideoController(canvas)
    made.start()
    yield made
    made.close()
    canvas.close()
    app.processEvents()


class QueuedFrame:
    """A decoded QVideoFrame as the sink delivers it to the GUI thread."""
    def __init__(self, seconds, colour='#204060', fps=30):
        self.start = round(seconds*1_000_000)
        self.end = self.start+round(1_000_000/fps)
        self.image = QImage(4, 4, QImage.Format_RGB32)
        self.image.fill(QColor(colour))
    def isValid(self): return True
    def toImage(self): return self.image
    def startTime(self): return self.start
    def endTime(self): return self.end


class PrerollPlayer:
    """Qt 6.9 FFmpeg player semantics the controller depends on.

    position() changes only through setPosition() (or the 50 ms timer, which
    a busy GUI thread never runs); pause() stops that timer without
    refreshing it.
    """
    def __init__(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtMultimedia import QMediaPlayer
        self.calls, self.milliseconds, self.url = [], 0, QUrl()
        self.state = QMediaPlayer.StoppedState
    def stop(self):
        from PySide6.QtMultimedia import QMediaPlayer
        self.calls.append('stop'); self.state = QMediaPlayer.StoppedState
    def source(self): return self.url
    def setSource(self, url): self.url = url
    def setPosition(self, milliseconds):
        self.calls.append(('seek', milliseconds)); self.milliseconds = milliseconds
    def position(self): return self.milliseconds
    def play(self):
        from PySide6.QtMultimedia import QMediaPlayer
        self.calls.append('play'); self.state = QMediaPlayer.PlayingState
    def pause(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.state != QMediaPlayer.PausedState: self.calls.append('pause')
        self.state = QMediaPlayer.PausedState
    def playbackState(self): return self.state
    def duration(self): return 12_000
    def audioOutput(self): return None
    def setAudioOutput(self, _output): pass


def readiness_page(controller, media, generation):
    clock = SimpleNamespace(exact_seek_pending=False, generation=generation)
    video = SimpleNamespace(_startup_state='READY', _playback_clock=clock,
                            _media_path=str(media.resolve()), _media_has_video=True,
                            controller=controller)
    return SimpleNamespace(video=video)


def preroll(controller, tmp_path, seconds=0.0, generation=2):
    from PySide6.QtMultimedia import QMediaPlayer
    media = tmp_path/'中文 字幕・日本語.mp4'
    media.write_bytes(b'not decoded in this test')
    player = controller.player = PrerollPlayer()
    controller._load(str(media), seconds, generation)
    controller._status(QMediaPlayer.LoadedMedia)
    assert player.calls[-2:] == [('seek', round(seconds*1000)), 'play']
    return media, player


def test_the_player_is_ready_after_frames_queued_behind_a_busy_window(controller, tmp_path):
    ready = module("twobyteasr.studio.studio_readiness", "twobyteasr.studio_readiness").player_surface_ready
    media, player = preroll(controller, tmp_path)
    page = readiness_page(controller, media, 2)
    for index in range(21):                         # queued while the window was busy for 670 ms
        controller._frame(QueuedFrame(index / 30))
    if player.calls.count(("seek", 0)) > 1:         # a version that asks again gets one more frame
        controller._frame(QueuedFrame(0.0))
    assert ready(page), controller.observed_properties().get("video-frame-info")
