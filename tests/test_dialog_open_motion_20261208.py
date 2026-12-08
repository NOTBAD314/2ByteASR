"""Dialog opening and closing motion (2026-12-08).

User (2026-12-08): opening and closing 说话人管理 turned the video into a flat grey block; opening the
AI settings, only the bands above and below darkened first and the dialog's rectangle differently,
then everything; the first opening of each window was not smooth.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _until(app, condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    return condition()


def _host_and_dialog(app, *, translucent=False):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QDialog, QWidget
    host = QWidget()
    host.setStyleSheet('background: rgb(200, 30, 30);')
    host.setAutoFillBackground(True)
    host.resize(700, 500)
    host.move(40, 40)
    host.show()
    dialog = QDialog(host)
    if translucent:
        dialog.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    dialog.resize(400, 300)
    dialog.move(host.mapToGlobal(QPoint(150, 100)))
    dialog.show()
    app.processEvents()
    return host, dialog


def test_an_opaque_window_redraws_whole_under_its_opaque_children_each_frame(app):
    """Qt repaints a window minus its opaque children; under the motion those children do not paint,
    so a frame must ask for the whole window (the AI settings kept its first frame below its title)."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QWidget
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    host, dialog = _host_and_dialog(app)
    body = QWidget(dialog)
    body.setGeometry(0, 60, 400, 240)
    body.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    body.show()
    clips = []

    class Probe(DialogSurfaceMotion):
        def draw(self, painter):
            engine = painter.paintEngine()
            clips.append(engine.systemClip().boundingRect() if engine is not None else QRect())
            super().draw(painter)

    surface = Probe(dialog, None, 16, lambda: None)
    dialog.setGraphicsEffect(surface)
    try:
        assert _until(app, lambda: bool(clips)), 'the window paints with the effect'
        surface.amount = 0.5
        clips.clear()
        surface.refresh()
        assert _until(app, lambda: bool(clips))
        assert clips[-1].contains(QRect(0, 0, 400, 300)), clips[-1]
    finally:
        dialog.setGraphicsEffect(None)
        dialog.close()
        host.close()


def test_a_translucent_window_never_takes_a_picture_of_what_it_covers(app):
    """A render of the main window has no video (mpv's own window): the speaker manager is
    translucent, so the screen shows the live video where its frame leaves it clear."""
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    host, dialog = _host_and_dialog(app, translucent=True)
    surface = DialogSurfaceMotion(dialog, None, 16, lambda: None)
    dialog.setGraphicsEffect(surface)

    def no_picture():
        raise AssertionError('a translucent window took a picture of the main window')

    surface._capture_under = no_picture
    try:
        assert not surface.paints_under()
        surface.hold_video()
        assert getattr(dialog, '_video_under', None) is None
        surface.amount = 0.5
        dialog.grab()
    finally:
        dialog.setGraphicsEffect(None)
        dialog.close()
        host.close()


def test_an_opaque_window_lays_the_held_video_into_what_it_covers(app):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QPixmap
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    host, dialog = _host_and_dialog(app)
    surface = DialogSurfaceMotion(dialog, None, 16, lambda: None)
    dialog.setGraphicsEffect(surface)
    try:
        assert surface.paints_under()
        video = QPixmap(100, 80)
        video.fill(QColor(20, 40, 220))
        dialog._video_under = [(QRect(200, 150, 100, 80), video)]   # in the main window
        picture, at = surface._capture_under()
        image = picture.toImage()
        ratio = picture.devicePixelRatio() or 1.0
        top = host.mapFromGlobal(dialog.mapToGlobal(dialog.rect().topLeft()))
        inside = QColor(image.pixel(round((200 - top.x() + 50) * ratio), round((150 - top.y() + 40) * ratio)))
        outside = QColor(image.pixel(round(4 * ratio), round(4 * ratio)))
        assert (inside.red(), inside.blue()) == (20, 220), 'the video, not the widget behind it'
        assert outside.red() == 200, 'the rest is the main window'
    finally:
        dialog.setGraphicsEffect(None)
        dialog.close()
        host.close()


def test_the_paint_that_takes_the_pictures_is_not_a_frame_of_the_motion(app):
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    host, dialog = _host_and_dialog(app)
    surface = DialogSurfaceMotion(dialog, None, 16, lambda: None)
    surface.timer.timeout.disconnect()
    dialog.setGraphicsEffect(surface)
    try:
        surface.prepare()
        assert surface.amount == 0.0, 'nothing of the panel before its picture is taken'
        dialog.grab()                                    # takes the pictures
        assert not surface.capture_pending
        assert surface.clock.started is None, 'the long first paint does not start the clock'
        dialog.grab()
        assert surface.clock.started is not None
    finally:
        dialog.setGraphicsEffect(None)
        dialog.close()
        host.close()


def test_a_dialog_dims_the_whole_window_in_the_cover_on_one_clock(app, monkeypatch):
    """The page stack is a native child window: a dim inside the main window lies under it."""
    from PySide6.QtWidgets import QWidget
    from twobyteasr.design import main_ui_dialogs, transitions
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    host = QWidget()
    host.resize(700, 500)
    host.show()
    cover = QWidget(host)
    cover.setGeometry(host.rect())
    cover.stack_over_owner = lambda: None
    monkeypatch.setattr(transitions, 'stage_cover', lambda widget: cover)
    fades = []
    monkeypatch.setattr(main_ui_dialogs._FadingBackdrop, 'fade_to', lambda self, *a, **k: fades.append(a))
    dialog = main_ui_dialogs.SpringDialog(host)
    dialog.resize(300, 200)
    dialog.setGraphicsEffect(DialogSurfaceMotion(dialog, None, 16, lambda: None))
    try:
        dialog.show()
        app.processEvents()
        backdrop = dialog._modal_backdrop
        assert backdrop is not None
        shade = getattr(backdrop, 'shade', None)
        assert shade is not None and shade.parent() is cover
        assert shade.geometry() == cover.rect(), 'one scrim over the whole window from the first frame'
        assert fades == [], 'the dim follows the dialog motion only, not a second fade'
    finally:
        dialog.setGraphicsEffect(None)
        dialog.hide()
        dialog.deleteLater()
        host.close()


def test_the_speaker_board_is_built_after_the_opening_motion(app):
    """Building the board (0.2-0.3 s) in the middle of the opening froze it on every open."""
    from PySide6.QtWidgets import QDialog
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
    project = object()
    dialog = QDialog()
    dialog.resize(300, 200)
    dialog.page = SimpleNamespace(project=project)
    dialog._role_project = project
    built = []
    dialog._load_board_after_paint = lambda: SpeakerManagerDialog._load_board_after_paint(dialog)
    dialog.setStyleSheet = lambda sheet: built.append('style')
    dialog._board_stylesheet = ''
    dialog._loading_board = SimpleNamespace(hide=lambda: None, deleteLater=lambda: None)
    dialog._build_ui = lambda: built.append('board')
    dialog.chrome = SimpleNamespace(title_areas=[])
    dialog.header = SimpleNamespace(installEventFilter=lambda chrome: None)
    dialog._initialize_board = lambda: built.append('initialized')
    surface = DialogSurfaceMotion(dialog, None, 16, lambda: None)
    surface.timer.timeout.disconnect()
    dialog.setGraphicsEffect(surface)
    dialog.show()
    try:
        app.processEvents()
        dialog._load_board_after_paint()
        for _ in range(5):
            app.processEvents()
            time.sleep(0.02)
        assert built == [], 'nothing is built while the dialog opens'
        surface.opening = False                         # the motion has ended
        assert _until(app, lambda: 'board' in built), 'the board follows right after'
    finally:
        dialog.setGraphicsEffect(None)
        dialog.hide()
        dialog.deleteLater()
