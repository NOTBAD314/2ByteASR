from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QDrag, QDragEnterEvent, QDropEvent, QGuiApplication,
    QImage, QMouseEvent, QPixmap, QScreen, QWheelEvent,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QWidget

from twobyteasr.studio import asset_vault_ui, screen_pin_tool as pixpin


class _PixPage(QWidget):
    def __init__(self):
        super().__init__()
        self.hints, self.inserts, self.cover_images = [], [], []
        self.project = None
        self.timeline = SimpleNamespace(playhead_ms=420)
        self.media_pool_panel = SimpleNamespace(import_paths=self._import_paths)
        self.cover_controller = SimpleNamespace(show_editor=lambda: SimpleNamespace(add_images=self.cover_images.extend))

    def _import_paths(self, paths, *, insert_at, pip):
        self.inserts.append((paths, insert_at, pip))

    def _show_studio_hint(self, message):
        self.hints.append(message)


@pytest.fixture(scope='module')
def pixpin_app():
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'offscreen', 'PixPin tests must use QT_QPA_PLATFORM=offscreen'
    return app


@pytest.fixture
def pixpin_page(pixpin_app, monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail('PixPin tests must not access the desktop or clipboard')

    monkeypatch.setattr(QScreen, 'grabWindow', forbidden)
    monkeypatch.setattr(QGuiApplication, 'clipboard', staticmethod(forbidden))
    monkeypatch.setattr(QApplication, 'clipboard', staticmethod(forbidden))
    monkeypatch.setenv('TWOBYTEASR_EDITOR_TOOLS_DIR', str(tmp_path / '编辑工具'))
    page = _PixPage()
    yield page
    session = getattr(page, '_screen_pin_session', None)
    if session:
        session.end_selection()
        for pin in list(session.pins):
            pin.close()
    page.deleteLater()
    pixpin_app.sendPostedEvents(None, QEvent.DeferredDelete)


def _pix_image(width=120, height=80):
    image = QImage(width, height, QImage.Format_ARGB32)
    for ypos in range(height):
        for xpos in range(width):
            image.setPixelColor(xpos, ypos, QColor(xpos % 256, ypos % 256, (xpos * 11 + ypos * 7) % 256))
    return image


def _pix_pin(page):
    image = _pix_image()
    return pixpin._session(page).pin(image, QRect(QPoint(16, 30), image.size()))


def _pix_menu(pin, label):
    menu = pin.menu
    pos = QPoint(8, 6)
    QApplication.sendEvent(pin, QContextMenuEvent(QContextMenuEvent.Mouse, pos, pin.mapToGlobal(pos)))
    assert menu.isVisible()
    action = next(action for action in menu.actions() if action.text() == label)
    QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())


def _pix_mouse(widget, kind, local, *, origin=None, modifiers=Qt.NoModifier):
    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    global_pos = widget.mapToGlobal(local) if origin is None else origin + local
    event = QMouseEvent(kind, QPointF(local), QPointF(global_pos), button, buttons, modifiers)
    QApplication.sendEvent(widget, event)


def _pix_stroke(widget, start, end, *, origin=None, modifiers=Qt.NoModifier):
    _pix_mouse(widget, QEvent.MouseButtonPress, start, origin=origin, modifiers=modifiers)
    _pix_mouse(widget, QEvent.MouseMove, end, origin=origin, modifiers=modifiers)
    _pix_mouse(widget, QEvent.MouseButtonRelease, end, origin=origin, modifiers=modifiers)


def _pix_wheel(pin, delta, modifiers=Qt.NoModifier):
    cursor = QPoint(20, 32)
    event = QWheelEvent(QPointF(cursor), QPointF(pin.mapToGlobal(cursor)), QPoint(), QPoint(0, delta),
                        Qt.NoButton, modifiers, Qt.NoScrollPhase, False)
    QApplication.sendEvent(pin, event)
    assert event.isAccepted()


def _pix_render(widget):
    target = QImage(widget.size(), QImage.Format_ARGB32)
    target.fill(Qt.transparent)
    widget.render(target)
    return target


def _pix_wait(predicate, timeout=8):
    deadline = monotonic() + timeout
    while not predicate() and monotonic() < deadline:
        QApplication.processEvents()
        sleep(0.01)
    assert predicate(), 'timed out waiting for the queued GUI result'


def test_pixpin_freezes_once_and_crops_native_pixels_backwards(pixpin_page, monkeypatch, tmp_path):
    page = pixpin_page
    area = QRect(-90, 5, 90, 70)
    source = _pix_image(180, 140)
    calls = []

    def fake_grab(window_id):
        calls.append(window_id)
        result = QPixmap.fromImage(source)
        result.setDevicePixelRatio(2)
        return result

    screen = SimpleNamespace(geometry=lambda: area, grabWindow=fake_grab)
    monkeypatch.setattr(QGuiApplication, 'screens', staticmethod(lambda: [screen]))
    assert pixpin.capture_screen(page) and pixpin.capture_screen(page)
    assert calls == [0]
    session = page._screen_pin_session
    overlay, = session.overlays
    _pix_mouse(overlay, QEvent.MouseButtonPress, QPoint(65, 45), origin=area.topLeft())
    _pix_mouse(overlay, QEvent.MouseMove, QPoint(10, 6), origin=area.topLeft())
    drawn = _pix_render(overlay)
    assert drawn.pixelColor(36, 25).red() > drawn.pixelColor(36, 60).red()
    _pix_mouse(overlay, QEvent.MouseButtonRelease, QPoint(10, 6), origin=area.topLeft())
    pin, = session.pins
    assert not session.overlays and overlay.frame.isNull()
    assert pin.geometry() == QRect(-80, 11, 56, 40)
    assert pin.image.devicePixelRatio() == 1
    assert pin.image.convertToFormat(source.format()) == source.copy(20, 12, 112, 80)
    assert pin.windowFlags() & Qt.WindowStaysOnTopHint
    assert not list(tmp_path.iterdir())


def test_pixpin_cross_monitor_crop_preserves_gap_and_density(pixpin_page, monkeypatch):
    left, right = QRect(-100, 0, 100, 100), QRect(0, 8, 80, 80)
    first, second = _pix_image(200, 200), _pix_image(80, 80)
    first.fill(Qt.red)
    second.fill(Qt.blue)
    monkeypatch.setattr(pixpin, '_screen_frames', lambda: [(left, first), (right, second)])
    assert pixpin.capture_screen(pixpin_page)
    session = pixpin_page._screen_pin_session
    _pix_stroke(session.overlays[0], QPoint(93, 3), QPoint(107, 14), origin=left.topLeft())
    pin, = session.pins
    assert pin.geometry() == QRect(-7, 3, 15, 12)
    assert pin.image.size() == QSize(30, 24)
    assert pin.image.pixelColor(13, 2) == QColor(Qt.red)
    assert pin.image.pixelColor(14, 9).alpha() == 0
    assert pin.image.pixelColor(14, 10) == QColor(Qt.blue)


@pytest.mark.parametrize('cancel', ['escape', 'right', 'small', 'window-close'])
def test_pixpin_cancel_discards_frozen_frames(pixpin_page, monkeypatch, tmp_path, cancel):
    area = QRect(0, 0, 120, 80)
    image = _pix_image()
    monkeypatch.setattr(pixpin, '_screen_frames', lambda: [(area, image), (area.translated(120, 0), image)])
    assert pixpin.capture_screen(pixpin_page)
    session = pixpin_page._screen_pin_session
    overlay = session.overlays[1]
    if cancel == 'escape':
        QTest.keyClick(overlay, Qt.Key_Escape)
    elif cancel == 'right':
        QTest.mouseClick(overlay, Qt.RightButton)
    elif cancel == 'small':
        QTest.mouseClick(overlay, Qt.LeftButton, pos=QPoint(7, 9))
    else:
        overlay.close()
    assert not session.pins and not session.overlays and not list(tmp_path.iterdir())
    monkeypatch.setattr(pixpin, '_screen_frames', lambda: [])
    assert not pixpin.capture_screen(pixpin_page) and not session.overlays


@pytest.mark.parametrize('tool,label', [('pen', '画笔'), ('rect', '矩形'), ('arrow', '箭头'),
                                        ('text', '文字'), ('mosaic', '马赛克')])
def test_pixpin_annotation_pixels_save_at_original_size_and_undo(pixpin_page, tmp_path, monkeypatch, tool, label):
    pin = _pix_pin(pixpin_page)
    original = pin.image.copy()
    _pix_wheel(pin, 120)
    _pix_menu(pin, label)
    assert pin.tool == tool
    start, end = QPoint(10, 14), QPoint(73, 50)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *args: ('Pin', True))
    _pix_stroke(pin, start, end)
    changed = [(xpos, ypos) for ypos in range(original.height()) for xpos in range(original.width())
               if pin.image.pixel(xpos, ypos) != original.pixel(xpos, ypos)]
    assert len(changed) > 12 and pin.original == original
    assert all(5 <= xpos <= 68 and 8 <= ypos <= 47 for xpos, ypos in changed)
    if tool != 'text':
        if tool == 'rect':
            assert pin.image.pixelColor(30, 12).red() > 220
            assert pin.image.pixel(30, 24) == original.pixel(30, 24)
        elif tool == 'mosaic':
            assert pin.image.pixel(25, 25) == pin.image.pixel(26, 25)
        else:
            assert any(abs(xpos - 35) <= 1 and abs(ypos - 27) <= 1 for xpos, ypos in changed)
    drawn = _pix_render(pin)
    assert drawn.size() != pin.image.size()
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(tmp_path / '标注图.png'), 'PNG'))
    _pix_menu(pin, '另存为 PNG…')
    saved = QImage(str(tmp_path / '标注图.png')).convertToFormat(original.format())
    assert saved == pin.image
    QTest.keyClick(pin, Qt.Key_Z, Qt.ControlModifier)
    assert pin.image == original and not pin.undo_action.isEnabled()
    assert _pix_render(pin) != drawn


def test_pixpin_move_wheel_and_recover_only_this_pages_live_pins(pixpin_page, tmp_path):
    page = pixpin_page
    pin, closed = _pix_pin(page), _pix_pin(page)
    other_page = _PixPage()
    other_pin = _pix_pin(other_page)
    try:
        start_geometry = pin.geometry()
        _pix_stroke(pin, QPoint(8, 30), QPoint(29, 41), origin=start_geometry.topLeft())
        assert pin.geometry() == start_geometry.translated(21, 11)
        _pix_wheel(pin, 120)
        assert pin.width() > start_geometry.width()
        _pix_wheel(pin, -120)
        assert pin.geometry().size() == start_geometry.size()
        _pix_wheel(pin, -240, Qt.ControlModifier)
        assert pin.windowOpacity() == pytest.approx(.8, abs=.01)
        assert pin.size() == start_geometry.size()
        geometry = pin.geometry()
        _pix_menu(pin, '鼠标穿透（从工作台恢复）')
        other_pin.set_click_through(True)
        closed.set_click_through(True)
        closed.close()
        assert pin.isVisible() and pin.windowFlags() & Qt.WindowTransparentForInput
        assert pin.windowHandle().flags() & Qt.WindowTransparentForInput and not pin.button.isVisible()
        assert pin.testAttribute(Qt.WA_TransparentForMouseEvents)
        assert pixpin.restore_pins(page) == 1 and pixpin.restore_pins(page) == 0
        assert not pin.testAttribute(Qt.WA_TransparentForMouseEvents)
        assert not pin.windowFlags() & Qt.WindowTransparentForInput
        assert not pin.windowHandle().flags() & Qt.WindowTransparentForInput and pin.button.isVisible()
        assert pin.geometry() == geometry and pin.isVisible() and pin.windowFlags() & Qt.WindowStaysOnTopHint
        _pix_stroke(pin, QPoint(12, 30), QPoint(28, 38), origin=geometry.topLeft())
        assert pin.pos() == geometry.topLeft() + QPoint(16, 8)
        assert other_pin.click_through and page._screen_pin_session.pins == {pin}
        assert not page.inserts and not list(tmp_path.iterdir())
    finally:
        other_pin.close()
        other_page.deleteLater()


def test_pixpin_drag_and_click_routes_use_immutable_local_pngs(pixpin_page, monkeypatch, tmp_path):
    page = pixpin_page
    page.project = object()
    pin = _pix_pin(page)
    target = QWidget(page)
    target.setAcceptDrops(True)
    drop_filter = asset_vault_ui.VaultDrop(page, target)
    drags = []

    def deliver(drag, actions):
        mime = drag.mimeData()
        path = str(Path(mime.urls()[0].toLocalFile()))
        assert actions == Qt.CopyAction and bytes(mime.data(asset_vault_ui.PIN_MIME)) == path.encode('utf-8')
        assert not mime.hasFormat(asset_vault_ui.VAULT_MIME) and not mime.hasImage()
        assert Path(path).is_relative_to(tmp_path) and Path(path).is_file()
        for kind in (QDragEnterEvent, QDropEvent):
            event = kind(QPoint(4, 4), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(target, event)
            assert event.isAccepted() and event.dropAction() == Qt.CopyAction
        drags.append(path)
        return Qt.CopyAction

    monkeypatch.setattr(QDrag, 'exec', deliver)
    origin = pin.geometry().topLeft()
    _pix_stroke(pin, QPoint(8, 5), QPoint(9, 5), origin=origin, modifiers=Qt.ShiftModifier)
    assert not drags and not list(tmp_path.iterdir())
    _pix_stroke(pin, QPoint(10, 30), QPoint(47, 34), origin=origin, modifiers=Qt.ShiftModifier)
    first, = drags
    assert drop_filter.parent() is target and page.inserts == [([first], 420, True)]
    assert pin.pos() == origin and not page.cover_images
    _pix_menu(pin, '发送到封面编辑器')
    assert page.cover_images == [first]
    _pix_menu(pin, '矩形')
    _pix_stroke(pin, QPoint(8, 8), QPoint(80, 52))
    page.timeline.playhead_ms = 801
    _pix_menu(pin, '发送到时间线（画中画）')
    second = page.inserts[-1][0][0]
    assert page.inserts == [([first], 420, True), ([second], 801, True)] and second != first
    assert QImage(first).pixel(24, 8) == pin.original.pixel(24, 8)
    assert QImage(second).pixel(24, 8) == pin.image.pixel(24, 8) != pin.original.pixel(24, 8)
    _pix_menu(pin, '发送到封面编辑器')
    assert page.cover_images == [first, second]
    pin.close()
    assert all(Path(path).is_file() for path in (first, second))


def test_pixpin_declined_destinations_and_cancelled_save_write_nothing(pixpin_page, tmp_path, monkeypatch):
    page = pixpin_page
    pin = _pix_pin(page)
    page.cover_controller = SimpleNamespace(show_editor=lambda: None)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: ('', ''))
    for label in ('发送到封面编辑器', '发送到时间线（画中画）', '另存为 PNG…'):
        _pix_menu(pin, label)
    assert not list(tmp_path.iterdir()) and not page.inserts and not page.cover_images
    assert not pixpin.capture_video(page) and '有视频的工程' in page.hints[-1]
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(tmp_path / 'missing' / 'file.png'), ''))
    _pix_menu(pin, '另存为 PNG…')
    assert '保存失败' in page.hints[-1] and not list(tmp_path.iterdir())


def test_pixpin_save_does_not_overwrite_a_different_filename(pixpin_page, tmp_path, monkeypatch):
    pin = _pix_pin(pixpin_page)
    for chosen, existing in [('不覆盖', '不覆盖.png'), ('不改格式.jpg', '不改格式.jpg')]:
        path = tmp_path / existing
        path.write_bytes(b'previous file')
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(tmp_path / chosen), ''))
        pin.save_as()
        assert path.read_bytes() == b'previous file'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(tmp_path / '新文件'), ''))
    pin.save_as()
    assert not QImage(str(tmp_path / '新文件.png')).isNull()


def _pix_project(path):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject

    project = SubtitleProject(media=StudioMedia(str(path), duration_ms=1500, width=96, height=64))
    project.validate()
    return project


def test_pixpin_video_decodes_clicked_pts_and_refuses_gap(pixpin_page, tmp_path):
    import av
    import numpy as np

    media = tmp_path / '合成三色.mkv'
    with av.open(str(media), 'w') as container:
        stream = container.add_stream('ffv1', rate=2)
        stream.width, stream.height, stream.pix_fmt = 96, 64, 'bgr0'
        for color in ((245, 8, 24), (12, 232, 46), (22, 18, 248)):
            pixels = np.empty((64, 96, 3), dtype=np.uint8)
            pixels[:] = color
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format='rgb24')):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)

    page = pixpin_page
    page.project = _pix_project(media)
    page.timeline.playhead_ms = 777
    assert pixpin.capture_video(page)
    assert not pixpin.capture_video(page)
    page.timeline.playhead_ms = 1222
    session = page._screen_pin_session
    _pix_wait(lambda: session.pending_project is None)
    assert len(session.pins) == 1, page.hints
    pin, = session.pins
    color = pin.image.pixelColor(48, 32)
    assert pin.image.size() == QSize(96, 64) and color.green() > 220 and max(color.red(), color.blue()) < 55
    assert not session.overlays
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY
    clip = page.project.video_tracks[0].clips[0]
    clip.effects[EFFECT_KEY] = [{'source_ms': 0, 'opacity': 0.}, {'source_ms': 1554, 'opacity': 1.}]
    page.timeline.playhead_ms = 777
    assert pixpin.capture_video(page)
    _pix_wait(lambda: session.pending_project is None)
    tween, = session.pins - {pin}
    assert abs(tween.image.pixelColor(48, 32).green() - color.green() / 2) <= 2
    assert clip.transform.opacity == 1.
    page.project.video_tracks[0].enabled = False
    assert pixpin.capture_video(page)
    _pix_wait(lambda: session.pending_project is None)
    assert session.pins == {pin, tween} and '未生成视频贴图' in page.hints[-1]
    assert not (tmp_path / '编辑工具').exists()


def test_pixpin_selects_decoded_pixels_within_letterboxed_canvas(pixpin_page, tmp_path, monkeypatch):
    page = pixpin_page
    page.resize(260, 220)
    page.video = QWidget(page); page.video.setGeometry(20, 12, 140, 140)
    page.show(); QApplication.processEvents()
    source = _pix_image(280, 140)
    page.project = _pix_project(tmp_path / '独立取帧.mkv')
    monkeypatch.setattr(pixpin, '_project_image', lambda frozen, millis: source)
    assert pixpin.capture_video(page, region=True)
    session = page._screen_pin_session
    _pix_wait(lambda: bool(session.overlays))
    overlay, = session.overlays
    assert not session.pins and overlay.area.size() == QSize(140, 70)
    assert overlay.area.center() == QRect(page.video.mapToGlobal(QPoint()), page.video.size()).center()
    for event_type, point in ((QEvent.MouseButtonPress, QPoint(10, 5)), (QEvent.MouseButtonRelease, QPoint(29, 14))):
        _pix_mouse(overlay, event_type, point, origin=overlay.area.topLeft())
    pin, = session.pins
    assert not session.overlays
    assert pin.image.convertToFormat(source.format()) == source.copy(20, 10, 40, 20)


def test_pixpin_video_does_not_deliver_to_replaced_project(pixpin_page, tmp_path, monkeypatch):
    page = pixpin_page
    page.project = _pix_project(tmp_path / '未读取.mkv')
    gate, finished = Event(), Event()
    source = _pix_image()

    def delayed(frozen, milliseconds):
        assert gate.wait(3)
        finished.set()
        return source

    monkeypatch.setattr(pixpin, '_project_image', delayed)
    assert pixpin.capture_video(page)
    page.project = None
    gate.set()
    session = page._screen_pin_session
    _pix_wait(lambda: session.pending_project is None)
    assert finished.is_set() and not session.pins and not session.overlays


@pytest.fixture
def pip_page(pixpin_page, tmp_path):
    from types import MethodType
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import VideoClip, VideoTrack
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin

    path = tmp_path / '合成底图.png'
    black = QImage(96, 64, QImage.Format_ARGB32)
    black.fill(Qt.black)
    assert black.save(str(path))
    page = pixpin_page
    project = page.project = _pix_project(path)
    original = project.video_tracks[0].clips[0]
    clip = VideoClip('pin', original.asset_id, source_in_ms=200, source_out_ms=1400,
                     timeline_in_ms=100, playback_rate=2., audio_enabled=False)
    project.video_tracks.append(VideoTrack('pip-track', '叠加', clips=[clip], z_index=1))
    project.validate()
    page.undo_stack = QUndoStack(page)
    page.timeline = SimpleNamespace(selected_video_track_id='pip-track', selected_video_clip_id='pin',
                                    playhead_ms=250)
    page._video_transform_preview_overrides = {}
    page._video_effects_preview_overrides = {}
    page._preview_media_path = str
    page._overlay_playback_path = lambda path, **options: path
    for name in ('_selected_video_clip', '_multitrack_preview_layers', '_past_verified_source_end'):
        setattr(page, name, MethodType(getattr(StudioVideoFlowMixin, name), page))
    yield page
    editor = getattr(page, '_pip_key_editor', None)
    if editor is not None:
        editor.reject()


def _pip_key(stamp, **fields):
    return dict(dict(source_ms=stamp, position_x=.5, position_y=.5, scale_x=1., scale_y=1.,
                     rotation=0., opacity=1., curve='linear'), **fields)


@pytest.mark.parametrize(('mode', 'quarter', 'mid'), (
    ('linear', .25, .5), ('ease-in-out', .15625, .5), ('spring', 1., 1.125),
))
def test_pip_easing_source_endpoints_and_all_six_channels(mode, quarter, mid):
    from twobyteasr.timeline.pip_keyframes import PoseCurve

    curve = PoseCurve([_pip_key(1200, position_x=1., position_y=2., scale_x=2., scale_y=3.,
                                rotation=10., opacity=1.),
                       _pip_key(200, position_x=0., position_y=0., rotation=350., opacity=0., curve=mode)])
    assert curve.pose_at(-1) == curve.pose_at(200)
    assert curve.pose_at(9900) == curve.pose_at(1200)
    assert curve.pose_at(450)['position_x'] == pytest.approx(quarter)
    assert curve.pose_at(700) == pytest.approx(dict(position_x=mid, position_y=2.*mid, scale_x=1.+mid,
                                                   scale_y=1.+2.*mid, rotation=(350.+20.*mid) % 360.,
                                                   opacity=min(1., mid)))


def test_pip_invalid_rows_duplicate_clamp_and_empty_curve():
    from twobyteasr.timeline.pip_keyframes import PoseCurve, sample_transform

    curve = PoseCurve([None, {}, {'source_ms': float('inf')}, _pip_key(0),
                       _pip_key(-7, curve='unknown', position_x=-99., position_y=99., scale_x=0.,
                                scale_y=55., rotation=-10., opacity=float('nan'))])
    assert curve.times == (0,) and curve.frames[0]['curve'] == 'linear'
    assert curve.pose_at(3) == dict(position_x=-4., position_y=5., scale_x=.01, scale_y=20.,
                                    rotation=350., opacity=1.)
    base = {'anchor_x': .8, 'fit_mode': 'cover', 'opacity': .2}
    assert sample_transform({}, 123, base) == base
    assert sample_transform({'pip_keyframes': [None]}, 123, base) == base
    extreme = PoseCurve([_pip_key(0, scale_y=20., curve='spring'),
                         _pip_key(100, position_x=5., scale_x=20., scale_y=.01, opacity=0.)]).pose_at(50)
    assert (extreme['position_x'], extreme['scale_x'], extreme['scale_y'], extreme['opacity']) == (5., 20., .01, 0.)


def test_pip_validate_save_reopen_and_frozen_graph_keep_unknown_effects(pip_page, tmp_path):
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, apply_pop

    project = pip_page.project
    track, clip = pip_page._selected_video_clip()
    clip.effects['future_demo'] = {'values': [1, 2]}
    assert apply_pop(pip_page)
    clip.validate()
    expected = dict(clip.effects)
    assert len(expected[EFFECT_KEY]) == 2
    payload = project.to_dict()
    track_clips = next(item['clips'] for item in payload['video_tracks'] if item['id'] == track.id)
    assert track_clips[0]['effects'] == expected
    reopened = load_project(save_project(project, tmp_path / '曲线.2byteasr'))
    for copy in (SubtitleProject.from_dict(payload), reopened):
        loaded = next(item.clips[0] for item in copy.video_tracks if item.id == track.id)
        assert loaded.effects == expected
    graph = capture_video_graph(project)
    frozen = next(item['clips'][0] for item in graph['video_tracks'] if item['id'] == track.id)
    pip_page.undo_stack.undo()
    assert frozen['effects'] == expected and EFFECT_KEY not in clip.effects


def test_pip_pop_scoped_undo_redo_preserves_other_poses_and_graph_changes(pip_page):
    from copy import deepcopy
    from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, apply_pop

    page, project = pip_page, pip_page.project
    track, clip = page._selected_video_clip()
    original = [_pip_key(50, opacity=.25), _pip_key(400, position_x=.25),
                _pip_key(1100, position_x=.75, scale_x=2., curve='ease-in-out')]
    clip.effects[EFFECT_KEY] = deepcopy(original)
    runtime = state_for(project)
    revision = runtime.playback_revision
    assert apply_pop(page)
    assert runtime.playback_revision > revision
    assert runtime.last_delta.touches(DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.AUTOSAVE)
    applied = deepcopy(clip.effects[EFFECT_KEY])
    assert [row['source_ms'] for row in applied] == [50, 200, 800, 1100]
    assert applied[0] == original[0] and applied[-1] == original[-1]
    assert applied[1]['opacity'] == 0. and applied[1]['curve'] == 'spring'
    assert applied[1]['scale_x'] == pytest.approx(.65 * applied[2]['scale_x'])
    assert not apply_pop(page) and page.undo_stack.count() == 1
    replaced = track.clips[0] = deepcopy(clip)
    replaced.effects['future_demo'] = 'foreign edit'
    replaced.transform.anchor_x = .3
    page.undo_stack.undo()
    assert replaced.effects[EFFECT_KEY] == original and clip.effects[EFFECT_KEY] == applied
    page.undo_stack.redo()
    assert replaced.effects[EFFECT_KEY] == applied
    assert replaced.effects['future_demo'] == 'foreign edit' and replaced.transform.anchor_x == .3


def test_pip_short_clip_locked_and_no_selection_do_not_push(pip_page):
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, apply_pop, edit_keyframes

    page = pip_page
    track, clip = page._selected_video_clip()
    track.locked = True
    assert not apply_pop(page) and edit_keyframes(page) is None
    track.locked = False
    page.timeline.selected_video_clip_id = 'not-here'
    assert not apply_pop(page)
    page.timeline.selected_video_clip_id = clip.id
    clip.source_out_ms, clip.playback_rate, clip.timeline_out_ms = 201, 1., 101
    assert not apply_pop(page) and page.undo_stack.count() == 0
    clip.source_out_ms, clip.timeline_out_ms = 240, 140
    assert apply_pop(page)
    assert [row['source_ms'] for row in clip.effects[EFFECT_KEY]] == [200, 239]


def test_pip_editor_add_retime_edit_delete_cancel_and_pop(pip_page):
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, edit_keyframes

    page = pip_page
    _, clip = page._selected_video_clip()
    editor = edit_keyframes(page)
    assert editor.isVisible() and not editor.isModal() and int(editor.stamp.value()) == 500
    editor.fields['position_y'].setValue(.375)
    editor.easing.setCurrentIndex(editor.easing.findData('ease-in-out'))
    QTest.mouseClick(editor.save, Qt.LeftButton)
    assert clip.effects[EFFECT_KEY] == [_pip_key(500, position_y=.375, curve='ease-in-out')]
    editor = edit_keyframes(page)
    assert editor.keys.currentData() == 500 and editor.delete.isEnabled()
    editor.fields['scale_y'].setValue(1.75)
    editor.stamp.setValue(620)
    QTest.mouseClick(editor.save, Qt.LeftButton)
    assert clip.effects[EFFECT_KEY] == [_pip_key(620, position_y=.375, scale_y=1.75, curve='ease-in-out')]
    editor = edit_keyframes(page)
    editor.fields['opacity'].setValue(.2)
    QTest.keyClick(editor, Qt.Key_Escape)
    assert page.undo_stack.count() == 2 and clip.effects[EFFECT_KEY][0]['opacity'] == 1.
    editor = edit_keyframes(page)
    editor.keys.setCurrentIndex(editor.keys.findData(620))
    QTest.mouseClick(editor.delete, Qt.LeftButton)
    assert EFFECT_KEY not in clip.effects
    page.undo_stack.undo()
    assert clip.effects[EFFECT_KEY][0]['source_ms'] == 620
    editor = edit_keyframes(page)
    QTest.mouseClick(editor.pop, Qt.LeftButton)
    assert clip.effects[EFFECT_KEY][0]['curve'] == 'spring'


def test_pip_open_editor_cannot_write_after_selection_or_curve_changes(pip_page):
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, edit_keyframes

    page = pip_page
    _, clip = page._selected_video_clip()
    editor = edit_keyframes(page)
    clip.effects[EFFECT_KEY] = [_pip_key(400, opacity=.125)]
    QTest.mouseClick(editor.save, Qt.LeftButton)
    assert clip.effects[EFFECT_KEY] == [_pip_key(400, opacity=.125)]
    editor = edit_keyframes(page)
    page.timeline.selected_video_clip_id = ''
    QTest.mouseClick(editor.pop, Qt.LeftButton)
    assert page.undo_stack.count() == 0 and page._pip_key_editor is None


def test_pip_playing_native_rasters_use_source_time_and_exactly_one_fade(pip_page):
    from queue import Queue
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, integrate_preview
    from twobyteasr.timeline.studio_transitions import set_transition

    page = pip_page
    track, clip = page._selected_video_clip()
    source = QImage(96, 64, QImage.Format_ARGB32)
    source.fill(Qt.white)
    assert source.save(str(page.project.media.path))
    clip.transform.opacity = 0.
    clip.effects[EFFECT_KEY] = [_pip_key(stamp, position_x=xpos, scale_x=.25, scale_y=.25, opacity=.8)
                                for stamp, xpos in ((200, .25), (1000, .75))]
    clip.effects['unrelated'] = 'keep'
    set_transition(page.project, 'video', track.id, right_clip_id=clip.id, edge='in', duration_ms=400)
    native = page._multitrack_preview_layers(300)
    assert native[1]['transition_fx'] is None and native[1]['transform']['opacity'] == 0.
    assert integrate_preview(page)
    installed = page._multitrack_preview_layers
    assert integrate_preview(page) and page._multitrack_preview_layers is installed
    assert installed(300)[0] == native[0]

    owner = QWidget(page)
    owner.resize(96, 64)
    published = Queue()
    owner.queue_video_raster = lambda image, rect, context: published.put((context, image.copy()))
    owner._ensure_video_overlay_publisher = lambda: None
    owner._video_overlay_epoch = 1
    scene = VideoCompositionScene(owner)
    scene.set_video_size(96, 64)
    try:
        for cursor, source_ms, center, red in ((200, 400, 36, 51), (300, 600, 48, 102), (400, 800, 60, 153)):
            layer = installed(cursor)[1]
            assert layer['source_ms'] == source_ms and layer['transform']['position_x'] == center / 96
            assert layer['transform']['opacity'] == pytest.approx(red / 255)
            assert layer['transform']['anchor_x'] == .5 and layer['transform']['fit_mode'] == 'contain'
            assert layer['effects']['unrelated'] == 'keep' and EFFECT_KEY not in layer['effects']
            scene.set_composition([layer], paused=False, rate=1., volume=0., base_track_id=track.id,
                                  audio_master_track_id='', project_ms=cursor)
            assert scene._players[clip.id].playback_state == 'PlayingState' and scene._async_video_active
            deadline = monotonic() + 8
            while True:
                remaining = deadline - monotonic()
                assert remaining > 0, 'no raster published for this playback tick'
                context, raster = published.get(timeout=remaining)
                if context['project_ms'] == cursor:
                    break
            assert context['layers'][0]['clip_id'] == clip.id and raster.size() == QSize(96, 64)
            assert abs(raster.pixelColor(center, 32).red() - red) <= 2
            assert abs(raster.pixelColor(center - 10, 32).red() - red) <= 2
            assert raster.pixelColor(center - 16, 32) == QColor(Qt.black)
            assert raster.pixelColor(center, 21) == QColor(Qt.black)
        page._video_transform_preview_overrides[clip.id] = dict(opacity=.2, position_y=.75)
        override = installed(300)[1]['transform']
        assert override['opacity'] == pytest.approx(.1) and override['position_y'] == .75
        assert clip.transform.opacity == 0. and clip.effects[EFFECT_KEY][0]['opacity'] == .8
    finally:
        worker = scene._async_compositor
        scene.clear()
        if worker is not None:
            worker.thread.join(2)
            assert not worker.thread.is_alive()


def test_pip_native_push_seam_samples_widened_source_and_keeps_transition_geometry(pip_page):
    from twobyteasr.projects.studio_project import VideoClip
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, integrate_preview
    from twobyteasr.timeline.studio_transitions import set_transition

    page = pip_page
    track, left = page._selected_video_clip()
    right = VideoClip('next', left.asset_id, source_in_ms=400, source_out_ms=1200,
                      timeline_in_ms=700, playback_rate=2., audio_enabled=False)
    track.clips.append(right)
    page.project.validate()
    right.effects[EFFECT_KEY] = [_pip_key(0, position_x=0., opacity=.6), _pip_key(1000, position_x=1., opacity=.6)]
    set_transition(page.project, 'video', track.id, left.id, right.id, duration_ms=80,
                   look={'id': 'push', 'direction': 'left'})
    native = {layer['clip_id']: layer for layer in page._multitrack_preview_layers(690)}
    original = native[right.id]
    assert original['source_ms'] == 380 < right.source_in_ms and original['transition_fx']
    assert integrate_preview(page)
    resolved = {layer['clip_id']: layer for layer in page._multitrack_preview_layers(690)}
    assert resolved[left.id] == native[left.id]
    assert resolved[right.id]['transition_fx'] == original['transition_fx']
    assert resolved[right.id]['transform']['position_x'] == pytest.approx(.38)
    assert resolved[right.id]['transform']['opacity'] == pytest.approx(.6 * original['transition_fx']['opacity'])


def test_pip_trim_move_split_and_speed_change_do_not_retime_keys(pip_page):
    from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, integrate_preview
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command

    page = pip_page
    project = page.project
    track, clip = page._selected_video_clip()
    track_id, clip_id = track.id, clip.id
    keys = [_pip_key(200, rotation=30.), _pip_key(1000, rotation=90.)]
    clip.effects[EFFECT_KEY] = keys
    integrate_preview(page)

    def sample(cursor):
        layer, = (layer for layer in page._multitrack_preview_layers(cursor) if layer['track_id'] == track_id)
        assert layer['source_ms'] == 600 and layer['transform']['rotation'] == pytest.approx(60.)
        return layer['clip_id']

    assert sample(300) == clip_id
    page.undo_stack.push(clip_edit_command(project, track_id, 'trim', clip_id=clip_id, start=200, end=650))
    assert sample(300) == clip_id
    page.undo_stack.push(clip_edit_command(project, track_id, 'move', clip_id=clip_id, start=400))
    assert sample(500) == clip_id
    page.undo_stack.push(clip_edit_command(project, track_id, 'split', clip_id=clip_id, time_ms=500))
    assert sample(500) != clip_id
    assert all(part.effects[EFFECT_KEY] == keys for part in page._selected_video_clip()[0].clips)
    page.undo_stack.undo()
    _, moved = page._selected_video_clip()
    with state_for(project).transaction(project, action_id='speed', dirty=DirtyDomain.VIDEO_COMPOSITION,
                                        snapshot_cues=False):
        moved.playback_rate = .5
        moved.timeline_out_ms = moved.timeline_in_ms + 2 * (moved.source_out_ms - moved.source_in_ms)
        moved.validate()
    assert sample(800) == clip_id and moved.effects[EFFECT_KEY] == keys
