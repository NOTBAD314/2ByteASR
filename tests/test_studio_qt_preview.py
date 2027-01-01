"""Mac adapter boundaries; real decode/paint is the separate headed probe."""
import threading
from types import SimpleNamespace
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication, QWidget
from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def controller(app):
    canvas = QWidget()
    instance = QtEmbeddedVideoController(canvas)
    instance.start()
    yield instance
    instance.close()
    canvas.close()
    app.processEvents()


def test_factory_keeps_windows_process_owner_and_mac_owned_child(app, monkeypatch):
    import twobyteasr.playback.studio_mpv as mpv
    marker = object()
    monkeypatch.setattr(mpv, 'MpvController', lambda: marker)
    assert mpv.create_preview_controller(platform='win32') is marker
    canvas = QWidget()
    controller = mpv.create_preview_controller(canvas, platform='darwin')
    controller.start()
    assert controller.surface.parentWidget() is canvas
    assert not controller.surface.isWindow()
    assert controller.player.audioOutput() is None
    controller.close()
    canvas.close()


def test_canvas_qt_start_never_promotes_native_window(app, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from twobyteasr.studio import studio_video_canvas
    canvas = studio_video_canvas.MpvCanvas()
    canvas.setAttribute(Qt.WA_NativeWindow, False)
    monkeypatch.setattr(studio_video_canvas, 'studio_data_root', lambda: tmp_path)
    monkeypatch.setattr(studio_video_canvas, 'create_preview_controller', QtEmbeddedVideoController)
    def forbidden_handle():
        raise AssertionError('Qt child video must not call winId()')
    monkeypatch.setattr(canvas, 'winId', forbidden_handle)
    try:
        canvas._ensure_controller_started()
        assert canvas.controller.running
        assert not canvas.testAttribute(Qt.WA_NativeWindow)
        assert not canvas.controller.surface.testAttribute(Qt.WA_NativeWindow)
    finally:
        if canvas.controller:
            canvas.controller.close(); canvas.controller = None
        canvas.close(); app.processEvents()


def test_canvas_mpv_start_keeps_owned_native_handle(app, monkeypatch, tmp_path):
    from twobyteasr.studio import studio_video_canvas
    seen = []
    controller = SimpleNamespace(running=False, start=lambda handle, **kw: seen.append(handle))
    canvas = studio_video_canvas.MpvCanvas()
    monkeypatch.setattr(studio_video_canvas, 'studio_data_root', lambda: tmp_path)
    monkeypatch.setattr(studio_video_canvas, 'create_preview_controller', lambda owner: controller)
    monkeypatch.setattr(canvas, 'winId', lambda: 1234)
    try:
        canvas._ensure_controller_started()
        assert seen == [1234]
    finally:
        canvas.controller = None
        canvas.close(); app.processEvents()


def test_qobject_creation_rejects_worker_thread(app):
    errors = []
    def worker():
        try: QtEmbeddedVideoController(None)
        except RuntimeError as exc: errors.append(str(exc))
    thread = threading.Thread(target=worker)
    thread.start(); thread.join(2)
    assert not thread.is_alive() and len(errors) == 1
    assert 'GUI thread' in errors[0]


def write_overlay(folder):
    image = QImage(3, 2, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor('#ff112233'))
    path = folder/'owned.bgra'
    path.write_bytes(bytes(image.constBits()))
    return path, dict(x=2,y=3,width=3,height=2,stride=image.bytesPerLine())


def test_worker_post_coalesces_then_gui_copies_pixels_before_ack(app, controller, tmp_path):
    path, geometry = write_overlay(tmp_path)
    outcomes = []
    applied_thread = []
    def worker():
        controller.post_raw_overlay(1,path,**geometry,on_applied=lambda ok: outcomes.append(('old',ok)))
        controller.post_raw_overlay(1,path,**geometry,on_applied=lambda ok:
            (outcomes.append(('current',ok)),applied_thread.append(threading.get_ident())))
    thread = threading.Thread(target=worker)
    thread.start(); thread.join(2)
    assert outcomes == [('old',False)]
    app.processEvents()
    assert outcomes == [('old',False),('current',True)]
    assert applied_thread == [threading.get_ident()]
    path.write_bytes(b'\0'*24)
    assert controller.surface.overlays[1][0].pixelColor(0,0).name() == '#112233'
    controller.clear_media()
    assert not controller.surface.overlays
    assert not controller.applied_visual_state()['overlays'][1]['visible']


def test_source_clear_rejects_queued_old_overlay_and_close_is_idempotent(app,controller,tmp_path):
    path, geometry = write_overlay(tmp_path)
    outcomes = []
    controller.post_raw_overlay(1,path,**geometry,on_applied=outcomes.append)
    controller.clear_media()
    app.processEvents()
    assert outcomes == [False] and not controller.surface.overlays
    controller.close(); controller.close()
    assert not controller.running


def test_reloading_the_same_media_clears_the_source_first(controller, tmp_path):
    """QMediaPlayer ignores setSource(current URL): a reopen of the same file
    must clear first or it never reaches LoadedMedia (2026-10-14)."""
    from PySide6.QtCore import QUrl
    media = tmp_path / 'same.mp4'
    media.write_bytes(b'not decoded in this test')
    calls = []
    original = controller.player.setSource
    controller.player.setSource = lambda url: (calls.append(url.toLocalFile() or '<empty>'), original(url))[1]
    controller.load(str(media))
    controller.load(str(media))
    path = media.resolve().as_posix()
    assert calls == [path, '<empty>', path]


def test_sync_player_operations_reject_worker_thread(controller):
    errors = []
    def worker():
        try: controller.set_paused(False)
        except RuntimeError as exc: errors.append(str(exc))
    thread = threading.Thread(target=worker)
    thread.start(); thread.join(2)
    assert len(errors) == 1 and 'GUI thread' in errors[0]


def test_stalled_playing_source_is_not_reported_alive(controller,monkeypatch):
    import twobyteasr.studio.studio_qt_preview as preview
    controller._desired_paused = False
    controller._last_activity = 1.0
    monkeypatch.setattr(preview.time,'monotonic',lambda:10.0)
    assert not controller.source_alive(max_silence_s=5)
    controller._desired_paused = True
    assert controller.source_alive(max_silence_s=5)


@pytest.mark.parametrize('paused,pending,frame_pts,expected', [
    (True, False, 0.0, 0.0),
    (True, True, 0.0, .12),
    (False, False, 0.0, .12),
    (True, False, None, .12),
])
def test_paused_frame_position_ignores_late_preroll_clock(controller, paused, pending, frame_pts, expected):
    controller._desired_paused = paused
    controller._first_frame = True
    controller._seek_pending = pending
    controller._properties['video-frame-info'] = {'pts': frame_pts}
    controller._position(120)
    assert controller.observed_property('time-pos') == expected
    assert controller.observed_property('playback-time') == expected
    assert controller.observed_position()['position'] == expected


def test_windows_shortcut_defaults_are_unchanged(app,monkeypatch):
    import sys
    from twobyteasr.studio.studio_shortcuts import STUDIO_COMMANDS,studio_default_shortcuts
    monkeypatch.setattr(sys,'platform','win32')
    assert studio_default_shortcuts() == {key:row[1] for key,row in STUDIO_COMMANDS.items()}


@pytest.mark.parametrize('native_supported,expected',[ (False,True),(True,False)])
def test_single_cue_uses_scene_only_for_raster_only_backend(app,native_supported,expected):
    from twobyteasr.rendering.caption_scene import CaptionScene
    page = QWidget()
    page.project = SimpleNamespace(render_settings={},effects={})
    calls = []
    page.video = SimpleNamespace(controller=SimpleNamespace(supports_native_subtitles=native_supported),
                                clear_caption_boundaries=lambda:calls.append('clear'))
    page._stop_web_live_preview = lambda why:calls.append('web')
    page._revoke_advanced_preview = lambda **kw:calls.append('advanced')
    page._revision_store = SimpleNamespace(render=None)
    page.position_overlay = SimpleNamespace(_content_rect=lambda:QRectF())
    scene = CaptionScene(page)
    from twobyteasr.projects.studio_project import StudioCue
    cue = StudioCue('ordinary', 0, 1000, 'plain', effect_id='none')
    assert scene.present([cue], 500) is expected
    assert scene.active is expected
    assert bool(calls) is expected
    scene.close()
    page.close()


def test_queued_preroll_frames_cannot_replace_accepted_paused_target_but_seek_and_play_can(controller):
    """Native R2: accepted0s was overwritten by0.92s queued during a busy GUI."""
    class Frame:
        def __init__(self, pts, color):
            self.pts = round(pts*1_000_000)
            self.image = QImage(8, 8, QImage.Format_ARGB32_Premultiplied)
            self.image.fill(QColor(color))
        def isValid(self): return True
        def startTime(self): return self.pts
        def endTime(self): return self.pts+33333
        def toImage(self): return self.image
    controller._loaded = True
    controller._seek_target = 0.0
    controller._seek_pending = True
    controller._frame(Frame(0, 'red'))
    accepted = controller.observed_properties()
    sequence = controller._frame_sequence
    for pts in (.033333, .1, .866667, .92):
        controller._frame(Frame(pts, 'green'))
    assert controller._frame_sequence == sequence
    assert controller.observed_properties() == accepted
    assert controller.surface.frame.pixelColor(0,0).name() == '#ff0000'
    # A new paused seek still replaces the frozen image with its target.
    controller.seek(1.2)
    controller._frame(Frame(1.2, 'blue'))
    assert controller.observed_property('video-frame-info')['pts'] == 1.2
    assert controller.surface.frame.pixelColor(0,0).name() == '#0000ff'
    # Normal playback must continue presenting every delivered frame.
    controller.set_paused(False)
    controller._frame(Frame(1.3, 'green'))
    controller._frame(Frame(1.4, 'red'))
    assert controller.observed_property('video-frame-info')['pts'] == 1.4
    assert controller._frame_sequence == sequence+3
    controller.set_paused(True)
    controller._frame(Frame(1.7, 'blue'))
    assert controller.observed_property('video-frame-info')['pts'] == 1.4
