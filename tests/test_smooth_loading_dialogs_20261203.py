"""Smooth dialogs and a still 兔白 while a project loads (2026-12-03).

User (2026-12-03): opening the AI settings showed the panel several times over on a black box;
the model cards opened unevenly; entering the project library and opening a project were choppy
because 兔白 moved while the project loaded — smooth matters more than a little more waiting.
"""
from __future__ import annotations

import time

import pytest


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _until(app, condition, seconds=6.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return condition()


# ---------------------------------------------------------------- the dialogs
def test_a_window_dialog_paints_what_it_covers_under_its_growing_panel(app):
    """Each frame starts from the main window and the dim, never from the last frame or black."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QDialog, QWidget
    from twobyteasr.design.dialog_surface_motion import DialogSurfaceMotion
    host = QWidget()
    host.setStyleSheet('background: rgb(200, 30, 30);')
    host.setAutoFillBackground(True)
    host.resize(900, 700)
    host.move(40, 40)
    host.show()
    dialog = QDialog(host)
    dialog.setStyleSheet('background: rgb(20, 200, 20);')
    dialog.resize(400, 300)
    dialog.move(host.mapToGlobal(QPoint(250, 200)))
    dialog.show()
    app.processEvents()
    surface = DialogSurfaceMotion(dialog, None, 16, lambda: None)
    dialog.setGraphicsEffect(surface)
    try:
        surface.amount = 0.0
        empty = dialog.grab().toImage()
        corner = QColor(empty.pixel(4, 4))
        assert (corner.red(), corner.green()) == (200, 30), 'nothing grown yet: the main window, not black'
        surface.amount = 0.5
        half = dialog.grab().toImage()
        edge = QColor(half.pixel(4, half.height() // 2))
        assert edge.red() > 150 and edge.green() < 80, 'outside the half-grown panel: the main window again'
        middle = QColor(half.pixel(half.width() // 2, half.height() // 2))
        assert middle.green() > edge.green(), 'the panel itself shows in the middle'
    finally:
        dialog.setGraphicsEffect(None)
        dialog.close()
        host.close()


def test_the_model_card_dim_holds_a_picture_while_the_card_grows(app):
    """Home is not drawn again under the card on every frame: the dim is opaque with a picture."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app.modal_host_widgets import _ModalBackdrop
    host = QWidget()
    host.resize(300, 200)
    backdrop = _ModalBackdrop(host)
    backdrop.setGeometry(host.rect())
    backdrop.set_alpha(0.27)
    picture = QPixmap(300, 200)
    picture.fill(QColor(10, 120, 240))
    backdrop.hold(picture)
    assert backdrop.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    image = backdrop.grab().toImage()
    color = QColor(image.pixel(150, 100))
    assert color.blue() > 120 and color.red() < 60, 'the held picture under the dim'
    backdrop.release()
    assert not backdrop.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    host.deleteLater()


# ---------------------------------------------------------------- 兔白 standing still
def test_she_stands_still_as_one_picture_and_carries_on_where_she_stopped(app):
    from twobyteasr.design.bunny_mascot import BunnyMascot
    now = [100.0]
    mascot = BunnyMascot(None, height=120, motion='swing')
    mascot.clock = lambda: now[0]
    mascot.hold_still(True, 'loading')
    assert mascot.held_still and not mascot._timer.isActive()
    now[0] = 103.0                                  # three seconds of loading
    assert mascot.clock() == 100.0, 'her clock stopped with her'
    mascot.hold_still(True, 'other')
    mascot.hold_still(False, 'loading')
    assert mascot.held_still, 'still while anyone still asks'
    mascot.hold_still(False, 'other')
    assert not mascot.held_still
    assert mascot.clock() == pytest.approx(100.0), 'she goes on from where she stopped, not with a jump'
    now[0] = 104.0
    assert mascot.clock() == pytest.approx(101.0)
    mascot.deleteLater()


@pytest.fixture
def window(app, monkeypatch):
    from PySide6.QtWidgets import QPushButton, QStackedWidget, QWidget
    from twobyteasr.app import bunny_chat, bunny_errands, bunny_puck, bunny_scenes
    monkeypatch.setattr(bunny_chat.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bunny_chat, 'ai_readiness', lambda settings: (True, 'DeepSeek · deepseek-chat'))
    monkeypatch.setattr(bunny_puck, 'REST_BEFORE_HOME_MS', 50)
    monkeypatch.setattr(bunny_puck, 'SETTLE_MS', 60)
    monkeypatch.setattr(bunny_errands, 'PACE', 0.05)
    monkeypatch.setattr(bunny_scenes, 'LOADING_SETTLE_S', 0.4)
    win = QWidget()
    win.resize(1400, 860)
    win.pages = QStackedWidget(win)
    win.pages.setGeometry(0, 0, 1400, 860)
    win.settings_scroll = QWidget()
    win.start_button = QPushButton('开始生成字幕', win.settings_scroll)
    win.start_button.setGeometry(900, 700, 200, 44)
    win.pages.addWidget(win.settings_scroll)
    win.show()
    app.processEvents()
    yield win
    chat = getattr(win, '_bunny_chat', None)
    if chat is not None:
        chat.close_chat()
    win.close()
    win.deleteLater()
    app.processEvents()


def _session(app, window, tmp_path):
    from twobyteasr.studio.studio_loading import StudioLoadingSession
    project = tmp_path / '工程' / '识别结果.2byteproj'
    project.parent.mkdir(parents=True)
    project.write_text('{}', encoding='utf-8')
    session = window._studio_loading_session = StudioLoadingSession(window)
    session.begin(str(project))
    return session


def test_the_loading_starts_at_once_and_she_stops_where_she_is_until_the_editor_settles(
        app, window, tmp_path):
    """User (2026-12-03, second word): waiting for her to sit down first is too much; loading speed
    comes first, she may simply stop where she is."""
    from twobyteasr.app import bunny_chat
    from twobyteasr.app.ui import MainWindow
    chat = bunny_chat.show_bunny(window)
    if chat is None:
        pytest.skip('no mascot pictures in this build')
    errands, mascot = chat.errands, chat.mascot
    assert _until(app, lambda: not mascot.entering() and not mascot.current_move, seconds=4)
    assert not hasattr(MainWindow, '_bunny_settling') and not hasattr(errands, 'loading_settling'), \
        'nothing holds the loading back for her'
    here = chat.puck.pos
    session = _session(app, window, tmp_path)
    session.view.setGeometry(window.rect())
    session.view.show()
    app.processEvents()
    errands._consider()
    assert session.view.perch.held_still, "the card's own bunny is one picture while it loads"
    assert mascot.held_still and errands.name == '' and chat.puck.pos == here, 'still, where she was'
    # The card goes (the editor appears): still a moment longer, then herself again.
    session.abort()
    session.view.hide()
    app.processEvents()
    errands._consider()
    assert mascot.held_still, 'still while the editor settles in'
    assert _until(app, lambda: (errands._consider() or True) and not mascot.held_still, seconds=3)


def test_mid_hop_she_lands_straight_down_and_stands_still(app, window, tmp_path):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_chat
    from twobyteasr.app.bunny_errands import Hop
    chat = bunny_chat.show_bunny(window)
    if chat is None:
        pytest.skip('no mascot pictures in this build')
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    assert _until(app, lambda: not mascot.entering() and not mascot.current_move, seconds=4)
    start = QPointF(puck.pos)
    target = puck._clamp(QPointF(start.x() + (500 if start.x() < 700 else -500), start.y()))

    def errand():
        yield Hop(errands, target, hops=2)
    errands.name, errands._gen = 'test_hop', errand()
    errands._run_frames()
    errands._advance(errands.clock())
    assert _until(app, lambda: abs(puck.pos.x() - start.x()) > 60, seconds=4), 'on her way'
    _session(app, window, tmp_path).view.setGeometry(window.rect())
    window._studio_loading_session.view.show()
    app.processEvents()
    errands._consider()
    assert errands._gen is None and errands.name == '', 'the hop stopped'
    assert abs(puck.pos.y() - start.y()) < 2, 'on the ground, not in mid-air'
    assert min(start.x(), target.x()) - 1 <= puck.pos.x() <= max(start.x(), target.x()) + 1
    assert mascot.held_still
    landed = QPointF(puck.pos)
    for _ in range(20):
        app.processEvents()
        time.sleep(.02)
    assert puck.pos == landed


def test_busy_in_the_chat_she_stands_still_too_and_nothing_waits(app, window, tmp_path, monkeypatch):
    from twobyteasr.app import bunny_chat
    chat = bunny_chat.show_bunny(window)
    if chat is None:
        pytest.skip('no mascot pictures in this build')
    errands, mascot = chat.errands, chat.mascot
    assert _until(app, lambda: not mascot.entering(), seconds=4)
    monkeypatch.setattr(errands, '_free', lambda **kw: False)
    session = _session(app, window, tmp_path)
    session.view.setGeometry(window.rect())
    session.view.show()
    app.processEvents()
    errands._consider()
    assert mascot.held_still and errands.name == ''


# ---------------------------------------------------------------- opening an old project
def test_an_old_project_without_a_media_graph_opens_past_the_effects_preview(monkeypatch):
    """Its primary salvage layer has no effects; 建立时间轴 failed with KeyError 'effects'."""
    from types import SimpleNamespace
    from twobyteasr.playback import playback_plan as plans
    from twobyteasr.playback.video_effects_engine import decorate_preview
    project = SimpleNamespace(studio_state={}, video_tracks=[])
    monkeypatch.setattr(plans, 'playback_plan', lambda project: SimpleNamespace(windows={}))
    salvage = dict(key='primary-salvage', track_id='V1', clip_id='', source_path='a.mp4', source_ms=0,
                   transform=dict(opacity=1.0))
    page = SimpleNamespace(project=project)
    assert decorate_preview(page, [salvage], 0) == [salvage]
    monkeypatch.setattr('twobyteasr.playback.video_effects_engine.known_seams', lambda seams: {'x': 1})
    plan = SimpleNamespace(windows={})
    monkeypatch.setattr(plans, 'playback_plan', lambda project: plan)
    assert decorate_preview(page, [dict(salvage, effects={})], 0)[0]['transform'] == dict(opacity=1.0)


def test_the_salvage_layer_says_it_has_no_effects():
    import inspect
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
    source = inspect.getsource(StudioVideoFlowMixin._degenerate_primary_layer)
    assert '"effects": {}' in source
