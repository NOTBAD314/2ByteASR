"""Close both before and after the re-docked native surface has had time to paint."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow
from shiboken6 import isValid

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.studio_video_canvas import MpvCanvas
from twobyteasr.studio.workspace_store import WorkspaceStore


@pytest.mark.parametrize('return_first,tools,nested', [
    (True, False, False), (True, True, False), (False, True, False),
    (False, True, True), (True, False, True),
])
def test_immediate_close_after_native_preview_transfer(tmp_path, monkeypatch, return_first, tools, nested):
    app = QApplication.instance() or QApplication([])
    private = tmp_path / 'workspace.json'
    original = WorkspaceStore.__init__
    monkeypatch.setattr(WorkspaceStore, '__init__', lambda self: original(self, private))
    movie = tmp_path / 'fixture.mp4'
    movie.write_bytes(b'test')
    doc = SubtitleProject(media=StudioMedia(str(movie), width=1920, height=1080, duration_ms=30000),
                          cues=[StudioCue('one', 0, 500, '关闭窗口')])
    doc.validate()
    path = save_project(doc, tmp_path / 'check.2byteproj')
    loads = []
    monkeypatch.setattr(MpvCanvas, 'load', lambda self, file, *args, **kw: loads.append(file))
    p = SubtitleStudioPage()
    monkeypatch.setattr(p, '_generate_waveform', lambda *_a, **_kw: None)
    host = QMainWindow() if nested else p
    if nested:
        host.setCentralWidget(p)
    host.resize(1600, 950)
    host.show()
    p.open_project(path)
    QTest.qWait(180)
    assert p.project is not None
    owner = p.panel_layout
    before = list(loads), int(p.video.winId()), p.undo_stack.index()
    assert owner.set_preview('window')
    preview = owner.view.preview.window
    if tools:
        assert owner.float_panel('tools', True)
    QTest.qWait(230)
    assert p.video.window() is preview and preview.isVisible()
    assert (loads, int(p.video.winId()), p.undo_stack.index()) == before
    if return_first:
        assert owner.use('default')
    else:
        owner.save_as('下次继续')
    p.close_page()
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(p)
    if nested:
        # Studio can be retired before the surrounding window. No live
        # panel, project, or native player should remain in the empty shell.
        assert isValid(preview) and not preview.isVisible()
        assert preview.owner is None and preview.layout().count() == 0
        host.close()
        host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not isValid(host)
    assert not isValid(preview)
    if not return_first:
        saved = WorkspaceStore()
        assert saved.active == 'user:下次继续' and saved.current.preview == 'window'
        assert ('tools' in saved.current.floating) == tools


@pytest.mark.parametrize('nested', [False, True])
def test_deferred_teardown_after_picture_painted_in_both_windows(tmp_path, monkeypatch, nested):
    from tests.test_panel_layout_20261216 import settle
    from twobyteasr.projects.studio_project import load_project, recoverable_autosave
    from twobyteasr.projects.unified_document import attached

    app = QApplication.instance() or QApplication([])
    original = WorkspaceStore.__init__
    monkeypatch.setattr(WorkspaceStore, '__init__', lambda self: original(self, tmp_path / 'layout.json'))
    media = tmp_path / 'non-playing.mp4'
    media.write_bytes(b'fixture')
    doc = SubtitleProject(StudioMedia(str(media), width=1920, height=1080, duration_ms=30_000),
                          cues=[StudioCue('a', 0, 800, '原稿')])
    doc.validate()
    path = save_project(doc, tmp_path / 'saved.2byteproj')
    original_bytes = path.read_bytes()
    monkeypatch.setattr(MpvCanvas, 'load', lambda self, *a, **kw: None)
    p = SubtitleStudioPage()
    host = QMainWindow() if nested else p
    if nested:
        host.setCentralWidget(p)
    monkeypatch.setattr(p, '_generate_waveform', lambda *_a, **_kw: None)
    host.resize(1600, 950)
    host.show()
    p.open_project(path)
    settle(220)
    assert p.project is not None
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1':
        assert attached(p.project) is not None
    handle = int(p.video.winId())
    owner = p.panel_layout
    assert owner.use('audio') and owner.set_preview('window')
    win = owner.view.preview.window
    settle(90)
    assert p.video.window() is win and win.isVisible()
    assert owner.set_preview('docked')
    settle(110)
    assert p.video.window() is host and int(p.video.winId()) == handle
    p.cue_controller.set_text('a', '保留修改')
    assert not p.undo_stack.isClean()
    p.close_page()
    status = p.last_close_profile['autosave_status']
    p.deleteLater()
    # Other pages may receive layout work before queued deletes.
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if nested:
        host.close()
        host.deleteLater()
    settle(90)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(win) and not isValid(p) and not isValid(host)
    assert status == 'saved' and path.read_bytes() == original_bytes
    saved = recoverable_autosave(path)
    assert saved is not None and load_project(saved).cues[0].text == '保留修改'
