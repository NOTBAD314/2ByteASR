import io
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.rolling_output import SampleQueue
from twobyteasr.playback.rolling_transport import control_messages
from twobyteasr.playback.rolling_prefetch import Graph, Schedule
from twobyteasr.playback.cut_preview import CutRun, PrimaryCutPreview
from twobyteasr.studio.studio_rolling_preview import StudioRollingPreview


def test_buffered_commands_share_the_first_request_reader():
    messages = control_messages(io.StringIO('{"serial":1}\n{"command":"edit","serial":2}\n{"command":"stop"}\n'))
    assert next(messages) == {"serial":1}
    assert list(messages) == [{"command":"edit", "serial":2}, {"command":"stop"}]


def test_missed_boundary_holds_valid_picture_and_unsubmitted_pcm():
    app = QApplication.instance() or QApplication([])
    page = QObject()
    page.video = SimpleNamespace(playback_intended=True, set_paused=Mock())
    page._studio_trace = Mock()
    rolling = StudioRollingPreview(page)
    graph = Graph("p", 1, PrimaryCutPreview("V", (CutRun("src", 0, 1000, 0, 0.),), 1000), ("asset",))
    queue = SampleQueue(Schedule(graph), 101)
    queue.playing = True
    assert queue.pull(200) == (101, b"") and queue.misses == 1
    audio = SimpleNamespace(queue=queue, pause=lambda value:setattr(queue, "playing", not value))
    session = {"audio":audio, "graph":graph, "pending":None}
    rolling._deadline_hold(session, 101)
    rolling._deadline_hold(session, 101)
    page.video.set_paused.assert_called_once_with(True)
    assert queue.cursor == 101 and not queue.playing
    assert queue.offer(1, 101, b"e"*80)
    rolling._deadline_release(session)
    assert queue.pull(10) == (101, b"e"*80)
    assert page.video.set_paused.call_args.args == (False,)


def test_clip_commit_seek_is_one_shot_and_other_seeks_remain_explicit():
    app = QApplication.instance() or QApplication([])
    class Page(QObject):
        def _seek(self, at):
            self.called.append(at)
    page = Page()
    page.called = []
    page.video = SimpleNamespace()
    page._defer_clip_edit_seek = True
    page._sync_multitrack_preview_at = Mock()
    rolling = StudioRollingPreview(page)
    session = {"edit_point":1200}
    rolling.session = session
    rolling._own_edit_seek(session)
    page._seek(1.2)
    page._sync_multitrack_preview_at.assert_called_once_with(1200)
    assert "_seek" not in vars(page) and not page.called
    page._seek(2.0)
    assert page.called == [2.0]
    rolling._own_edit_seek(session)
    app.processEvents()
    assert "_seek" not in vars(page)
    rolling.session = None
