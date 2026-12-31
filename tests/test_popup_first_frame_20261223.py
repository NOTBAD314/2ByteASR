"""One popup container and one motion system (2026-12-23).

User (2026-12-23): the model picker opens with four square corners for about a second and only then becomes
round; the page behind it dims late and in steps; the history and the workshop show a black edge and fill in
after their animation; the AI proofreading page just flashes in; popups over popups must not get darker.

The compositor itself is not available offscreen, so ``FakeStage`` stands in for ``compositor.Stage``: it keeps
what was put on the screen and what was started, which is what these tests are about.
"""
from __future__ import annotations

import time

import pytest


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class FakeLayer:
    def __init__(self, image=None, color=None):
        self.image, self.color, self.layers, self.values, self.plays = image, color, [], {}, []

    def put(self, **values):
        if 'scale' in values:
            values['sx'] = values['sy'] = values.pop('scale')
        self.values.update(values)
        return self

    def play(self, tween, delay_ms=0.0, **spans):
        self.plays.append((tween, delay_ms, dict(spans)))
        for name, span in spans.items():
            for part in (('sx', 'sy') if name == 'scale' else (name,)):
                self.values[part] = span[1] if isinstance(span, tuple) else span
        return self

    def now(self, name):
        return self.values.get(name, 1.0 if name in ('sx', 'sy', 'opacity') else 0.0)

    def picture(self, image):
        self.layers.append(FakeLayer(image=image))
        return self.layers[-1]

    def fill(self, color, width, height):
        self.layers.append(FakeLayer(color=color))
        return self.layers[-1]

    def group(self, width=0, height=0):
        self.layers.append(FakeLayer())
        return self.layers[-1]

    def drop(self, layer):
        if layer in self.layers:
            self.layers.remove(layer)


class FakeStage(FakeLayer):
    made: list = []

    def __init__(self, owner, rect, above):
        super().__init__()
        self.owner, self.rect, self.above, self.hwnd = owner, tuple(rect), above, 9000 + len(self.made)
        self.shown = self.gone = False
        self.first = None
        self.device = self

    @classmethod
    def acquire(cls, owner, rect, *, above=None):
        cls.made.append(cls(owner, rect, above))
        return cls.made[-1]

    def show(self):
        self.shown, self.first = True, list(self.layers)

    def commit(self):
        pass

    wait = commit

    def place(self, rect, **_kinds):
        self.rect = tuple(rect)

    def release(self):
        self.gone = True


@pytest.fixture
def stages(app, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.design import compositor, transitions
    FakeStage.made = []
    monkeypatch.setattr(compositor, 'available', lambda: True)
    monkeypatch.setattr(compositor, 'Stage', FakeStage)
    monkeypatch.setattr(compositor, 'cloak', lambda hwnd, hidden: True)

    def rect(hwnd, **_kinds):
        widget = next((w for w in app.topLevelWidgets() if w.internalWinId() == hwnd), None)
        area = widget.geometry()
        ratio = widget.devicePixelRatioF()
        return area.x(), area.y(), round(area.width() * ratio), round(area.height() * ratio)

    monkeypatch.setattr(compositor, 'window_rect', rect)
    monkeypatch.setattr(transitions, 'enabled', lambda: True)
    app.setProperty('reduceMotion', False)
    motion = transitions.install(app)
    motion.last_clicked = None
    yield FakeStage.made
    transitions.end_all()
    app.setProperty('reduceMotion', None)
    import shiboken6
    while WINDOWS:                                 # whole, now: not piece by piece by the collector later
        window = WINDOWS.pop()
        window.close()
        shiboken6.delete(window)


def _until(app, condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.004)
    return condition()


WINDOWS: list = []


def _window(app, size=(900, 640)):
    from PySide6.QtWidgets import QWidget
    window = QWidget()
    WINDOWS.append(window)
    window.setStyleSheet('background: #c04060;')
    window.resize(*size)
    window.show()
    app.processEvents()
    return window


def _host(app):
    from PySide6.QtWidgets import QLabel
    from twobyteasr.app.modal_host_widgets import ModalHost
    window = _window(app)
    window._modal_host = host = ModalHost(window)
    host.resize_to_parent()
    return window, host, QLabel('选主力转写模型')


def _open(host, content, **more):
    host.show_content(content, title='选择', size=(560, 420), min_size=(400, 300), bare=True, animate_card=True,
                      retain_content=True, **more)


def _live(stages):
    return [stage for stage in stages if stage.shown and not stage.gone]


def _corner_alpha(image):
    right, bottom = image.width() - 1, image.height() - 1
    return [image.pixelColor(x, y).alpha() for x, y in ((0, 0), (right, 0), (0, bottom), (right, bottom))]


def _dims(stages):
    return [layer for stage in _live(stages) for layer in stage.layers
            if layer.color is not None and layer.now('opacity') > 0]


def test_the_first_frame_of_a_card_is_round_complete_and_dims_with_it(app, stages):
    from twobyteasr.design import motion_tokens as tokens
    window, host, content = _host(app)
    _open(host, content)
    scene = _live(stages)[0]
    under, dim, panel = scene.first
    assert under.image is not None and under.plays == [], 'the page is held as it was, not faded late'
    tween, delay, spans = dim.plays[0]
    assert (tween, delay) == (tokens.SCRIM_IN, 0) and spans['opacity'][1] == pytest.approx(tokens.SCRIM_ALPHA / 255)
    pictures = [layer.image for layer in panel.layers if layer.image is not None]
    assert len(pictures) >= 2, 'the content is on the panel in its very first frame'
    for picture in pictures:                       # 2026-12-23: a cream square stuck out around the round card
        assert _corner_alpha(picture) == [0, 0, 0, 0]
        assert picture.pixelColor(picture.width() // 2, 3).alpha() == 255
        assert (picture.width(), picture.height()) == (host.card.width(), host.card.height())
    assert abs(tokens.SCRIM_IN.ms - tokens.DIALOG_OPEN.ms) == 0 and 140 <= tokens.DIALOG_OPEN.ms <= 220
    assert 100 <= tokens.DIALOG_OUT.ms <= 160
    assert _until(app, lambda: not _live(stages)), 'nothing of the motion is left at rest'
    assert host.card.mask().isEmpty() and host.backdrop.alpha == pytest.approx(tokens.SCRIM_ALPHA / 255)
    window.close()


def test_a_card_whose_content_is_not_built_yet_answers_with_its_frame_and_dim_first(app, stages):
    """The first opening of the model picker showed nothing until its panel, cards and picture were made."""
    from PySide6.QtWidgets import QLabel
    from twobyteasr.design import motion_tokens as tokens
    window, host, _content = _host(app)
    assert host.open_ahead((560, 420), (400, 300), bare=True)
    scene = _live(stages)[0]
    _under, dim, panel = scene.first                        # on the screen before any content exists
    assert dim.plays[0][0] == tokens.SCRIM_IN and len(panel.layers) == 1
    assert _corner_alpha(panel.layers[0].image) == [0, 0, 0, 0]
    settled = []

    class Content(QLabel):
        def settle_first_view(self):
            settled.append(len(panel.layers))
    _open(host, Content('选主力转写模型'))
    assert settled == [1], 'the first view is made before its picture is taken'
    assert _live(stages) == [scene], 'the same motion goes on: one container, one dim'
    assert len(_dims(stages)) <= 1 and len(panel.layers) == 2
    assert (panel.layers[1].image.width(), panel.layers[1].image.height()) == (host.card.width(), host.card.height())
    assert _corner_alpha(panel.layers[1].image) == [0, 0, 0, 0]
    assert _until(app, lambda: not _live(stages)) and host.card.mask().isEmpty()
    host._request_close()
    assert _until(app, lambda: not _live(stages)) and host.isHidden()
    window.close()


def test_a_frame_whose_content_never_comes_goes_by_itself(app, stages):
    window, host, content = _host(app)
    assert host.open_ahead((560, 420), (400, 300), bare=True)
    assert _until(app, lambda: not _live(stages)), 'building the content failed: nothing stays on the screen'
    assert host.isHidden() and host.card.mask().isEmpty()
    _open(host, content)                                    # and the next opening is a whole one
    assert len(_live(stages)[0].first) == 3
    assert _until(app, lambda: not _live(stages)) and host.isVisible()
    window.close()


def test_a_window_that_has_not_painted_yet_is_drawn_not_read(app):
    """Opening the advanced settings right after the start ended the program: Qt has no image to hand out
    before the first paint and reads through a null pointer (native-fault.txt, twice out of twice)."""
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QWidget
    from twobyteasr.design.panel_flight import pixels

    class Store:
        def size(self):
            return QSize()

        def paintDevice(self):
            raise AssertionError('asked for the image of a store without one')

    class Window(QWidget):
        def backingStore(self):
            return Store()
    window = Window()
    WINDOWS.append(window)
    window.resize(120, 80)
    image, ratio = pixels(window), window.devicePixelRatioF()
    assert (image.width(), image.height()) == (round(120 * ratio), round(80 * ratio))


def test_a_card_toggled_quickly_leaves_no_dim_and_an_old_motion_cannot_touch_the_new_one(app, stages):
    window, host, content = _host(app)
    for _round in range(4):
        _open(host, content)
        app.processEvents()
        host._request_close()
        app.processEvents()
    assert host.isHidden()
    _open(host, content)                           # while the last one is still leaving
    assert len(_dims(stages)) == 1, 'one dim, whatever is still on its way out'
    flight = host._card_flight
    _until(app, lambda: False, 0.05)
    assert host._card_flight is flight and not host.card.mask().isEmpty(), \
        'the late end of the closing motion must not show the card under the opening one'
    assert _until(app, lambda: not _live(stages))
    assert host.isVisible() and host.card.mask().isEmpty()
    host._request_close()
    assert _until(app, lambda: not _live(stages)) and host.isHidden() and host.backdrop.isHidden()
    window.close()


def test_a_card_whose_first_paint_fails_is_shown_without_its_motion(app, stages, monkeypatch):
    """It was hidden for the motion and stayed hidden: only an OSError brought it back (2026-12-23)."""
    from twobyteasr.design import panel_flight
    window, host, content = _host(app)

    def broken(self, *_args, **_kinds):
        raise RuntimeError('a widget failed while it was painted')
    monkeypatch.setattr(panel_flight.CardPanel, 'picture', broken)
    _open(host, content)
    assert _until(app, lambda: not _live(stages)), 'nothing of the motion stays on the screen'
    assert host.isVisible() and host.card.mask().isEmpty()
    window.close()


def test_a_dialogs_dim_starts_with_its_panel_and_goes_with_it(app, stages):
    from twobyteasr.design.main_ui_dialogs import SpringDialog
    window = _window(app)
    dialog = SpringDialog(window)
    dialog.resize(420, 300)
    for close in (dialog.reject, dialog.accept, dialog.close, lambda: _click(dialog._modal_backdrop)):
        stages.clear()
        dialog.show()
        scrim = dialog._modal_backdrop.shade
        assert scrim.layer.plays == [], 'the dim waits for the panel'
        assert _until(app, lambda: len(_live(stages)) == 2)
        assert scrim.layer.plays, 'and starts in the same frame'
        panel = next(stage for stage in _live(stages) if stage is not scrim.stage)
        assert any(layer.image is not None for group in panel.first for layer in group.layers)
        assert _until(app, lambda: panel.gone)
        close()
        assert _until(app, lambda: not _live(stages)), 'no dim is left however it was closed'
    window.close()


def _click(backdrop):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(backdrop, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))


def test_every_surface_is_dimmed_once_however_many_popups_are_open(app, stages):
    from twobyteasr.design.main_ui_dialogs import SpringDialog
    window, host, content = _host(app)
    _open(host, content)
    assert _until(app, lambda: not _live(stages))
    over_card = SpringDialog(window)
    over_card.resize(300, 200)
    over_card.show()
    layer = over_card._modal_backdrop.shade.layer
    assert (layer.image.width(), layer.image.height()) == (host.card.width(), host.card.height())
    assert _corner_alpha(layer.image) == [0, 0, 0, 0], 'only the card, in its own outline'
    second = SpringDialog(window)
    second.resize(200, 120)
    second.show()
    assert second._modal_backdrop.shade.host is over_card, 'the page is not dimmed again'
    second.reject()
    over_card.reject()
    host.hide_content()
    assert _until(app, lambda: not _live(stages))
    window.close()


def test_a_page_switch_is_covered_before_it_happens_and_pushed_by_the_compositor(app, stages):
    """The history, the workshop and AI proofreading all come through ``PageHold`` and ``page_flight``."""
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QStackedWidget, QWidget
    from twobyteasr.design import motion_tokens as tokens, page_flight, transitions
    window = _window(app)
    stack = window.pages = QStackedWidget(window)
    stack.setGeometry(0, 60, 900, 520)
    pages = []
    for color in ('#102030', '#d0e0f0'):
        page = QWidget()
        page.setStyleSheet(f'background: {color};')
        stack.addWidget(page)
        pages.append(page)
    stack.show()
    app.processEvents()
    old = transitions.capture_page(stack)
    curtain = page_flight.lower(stack)
    assert len(_live(stages)) == 1 and stack.currentIndex() == 0, 'the old picture is up before anything changes'
    stack.setCurrentIndex(1)
    stack.setGeometry(0, 60, 900, 580)             # Home's start bar went: the stack is taller than its picture
    ended = []
    hold = transitions.start_page_hold(
        stack, old, immediate=True, curtain=curtain,
        motion=lambda: transitions.PageMotion(1, background=QColor('#334455')))
    hold.finished.connect(lambda: ended.append(time.perf_counter()))
    assert hold.push is not None and curtain.stage is None
    push = _live(stages)
    assert len(push) == 1 and push[0].rect[3] == round(580 * window.devicePixelRatioF())
    below, dim, top = push[0].first
    assert below.image.pixelColor(20, below.image.height() - 3) != QColor(0, 0, 0), 'no black strip where the bar was'
    assert top.plays[0][0] is tokens.PAGE_PUSH and top.plays[0][2]['x'] == (push[0].rect[2], 0)
    assert _until(app, lambda: ended and not _live(stages))
    assert stack.currentWidget() is pages[1] and not transitions._ACTIVE_FADES
    window.close()


@pytest.mark.parametrize('moving', [True, False])
def test_a_switch_redirected_midway_leaves_no_old_picture_for_later(app, stages, moving):
    """A second click while the first page is still being waited for, or is still moving in."""
    from PySide6.QtWidgets import QStackedWidget, QWidget
    from twobyteasr.design import page_flight, transitions
    window = _window(app)
    stack = window.pages = QStackedWidget(window)
    stack.setGeometry(0, 60, 900, 520)
    for color in ('#102030', '#d0e0f0', '#506070'):
        page = QWidget()
        page.setStyleSheet(f'background: {color};')
        stack.addWidget(page)
    stack.show()
    app.processEvents()
    old, curtain = transitions.capture_page(stack), page_flight.lower(stack)
    stack.setCurrentIndex(1)
    transitions.start_page_hold(stack, old, immediate=moving, curtain=curtain, settled=None if moving else lambda: False,
                                motion=lambda: transitions.PageMotion(1))
    before = _live(stages)
    assert len(before) == 1
    picture = transitions.capture_page(stack)
    assert picture is not None and _live(stages) == before, 'still covered until the next curtain hangs'
    following = page_flight.lower(stack)
    assert _live(stages) == [following.stage] and page_flight.turning is None
    following.release()
    # Into the workbench no curtain follows: the picture goes on its own, and is not kept for another day.
    old, curtain = transitions.capture_page(stack), page_flight.lower(stack)
    stack.setCurrentIndex(2)
    transitions.start_page_hold(stack, old, immediate=moving, curtain=curtain, settled=None if moving else lambda: False,
                                motion=lambda: transitions.PageMotion(1))
    transitions.capture_page(stack)
    assert _until(app, lambda: not _live(stages), 0.2) and page_flight.turning is None


class _Page:
    def __init__(self, settled):
        self.settled, self.looked = settled, False

    def page_settled(self):
        return self.settled

    def read_ahead(self):
        self.looked = True


@pytest.mark.parametrize('name, settled, waits, limit', [
    ('history', False, True, 'PAGE_READ_LIMIT_MS'), ('history', True, False, 'PAGE_READ_LIMIT_MS'),
    # Round two: the workshop's frame goes at once, its cards are built while the compositor plays the push.
    ('workshop', False, True, 'PAGE_FRAME_LIMIT_MS'), ('proofread', True, False, 'PAGE_SETTLE_LIMIT_MS')])
def test_history_workshop_and_proofreading_share_one_motion(app, monkeypatch, name, settled, waits, limit):
    from types import SimpleNamespace
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.design import motion_tokens, transitions
    page, held = _Page(settled), {}
    monkeypatch.setattr(transitions, 'start_page_hold', lambda stack, picture, **more: held.update(more, picture=picture))
    window = SimpleNamespace(pages=object(), built_page=lambda key: page if key == name else None,
                             glossary_proofread_page=page if name == 'proofread' else None,
                             _page_settled=lambda shown: shown.page_settled(),
                             _page_motion=lambda previous, shown, leaving: ('push', shown))
    MainWindow._hold_old_page(window, 'old', None, page, False, None, 'curtain')
    assert held['picture'] == 'old' and held['curtain'] == 'curtain' and held['motion'] == ('push', page)
    assert held['immediate'] is not waits and callable(held['settled']) is waits
    assert held['limit_ms'] == getattr(motion_tokens, limit) <= 450


def test_the_history_reads_its_reports_before_it_is_shown(app):
    from types import SimpleNamespace
    from twobyteasr.app.ui import MainWindow
    page, looked = _Page(True), []
    window = SimpleNamespace(history_page=page, _switch_page=lambda shown: looked.append(shown.looked))
    MainWindow._open_recognition_history(window)
    assert looked == [True]


def test_an_empty_history_stops_saying_it_is_reading_once_the_first_scan_is_done(app, tmp_path):
    """Without one report it said 「正在读取识别记录…」 for ever: the empty list had not changed (2026-12-23)."""
    from twobyteasr.recognition.recognition_history import RecognitionHistoryPage
    reports = tmp_path / 'reports'
    reports.mkdir()
    page = RecognitionHistoryPage(reports, index_path=tmp_path / 'index.json', async_scan=True)
    page.resize(900, 600)
    page.show()
    try:
        assert _until(app, lambda: '还没有' in page.empty_title.text(), 5.0), page.empty_title.text()
    finally:
        page.close()
        page.deleteLater()
