"""The review desk when things happen in the middle: a film of another shape, an input method, a button that is not let go
where it was pressed, the picture taken away. What needs a page shares one: opening it is most of a test's time."""
import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QInputMethodEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio import review_player
from twobyteasr.studio.review_parts import RING, NoteBox, NoteCard, RingCanvas

from .studio_layers import studio
from .test_ai_cut_studio import CUES
from .test_ai_edit_list import close_windows, edit, layer
from .test_review_desk import Desk, at_home, await_gui, bunny, table  # noqa: F401 - bunny is a fixture

HERE = [.3, .2, .6, .5]                     # left, top, right, bottom of the rings, as shares of the film


@pytest.fixture(scope='module')
def opened(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch, studio(tmp_path_factory.mktemp('film'), patch, cues=CUES) as page:
        def toggle():                       # there is no mpv here: only the state of one
            page.video._paused = not page.video._paused
        patch.setattr(page, '_toggle_playback', toggle)
        yield page


@pytest.fixture
def page(opened):
    opened.video._paused = True
    yield opened
    opened.show()
    close_windows(opened)
    opened.undo_stack.setIndex(0)
    opened.undo_stack.clear()


def red_box(image):
    """Where the ring's red is in a picture, as ``(left, top, right, bottom)`` in its own pixels."""
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    points = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4).astype(int)
    red = (abs(points[..., :3] - QColor(RING).getRgb()[:3]) < 30).all(axis=2) & (points[..., 3] > 200)
    assert red.any(), 'no ring'
    down, across = red.nonzero()
    return across.min(), down.min(), across.max(), down.max()


def shares(box, film):
    return [(box[0] - film.left()) / film.width(), (box[1] - film.top()) / film.height(),
            (box[2] - film.left()) / film.width(), (box[3] - film.top()) / film.height()]


def bounds(points):
    across, down = zip(*points)
    return [min(across), min(down), max(across), max(down)]


def seen_ring(canvas):
    """The ring as it stands on the film, as shares of it."""
    image = canvas.picture()
    return shares([value * canvas.width() / image.width() for value in red_box(image)], canvas.picture_rect())


def draw(canvas):
    film = canvas.picture_rect()
    points = [QPoint(round(film.left() + x * film.width()), round(film.top() + y * film.height()))
              for x, y in ((.3, .2), (.6, .2), (.6, .5), (.3, .5), (.3, .22))]
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=points[0])
    for point in points[1:]:
        QTest.mouseMove(canvas, point)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=points[-1])


@pytest.mark.parametrize('aspect', (16 / 9, 9 / 16, 4 / 3, 64 / 27))
def test_a_ring_is_shares_of_the_film_whatever_its_shape_and_the_size_of_the_window(aspect):
    """Also with 125 and 150 % (QT_SCALE_FACTOR): the shares do not know of pixels."""
    app = QApplication.instance() or QApplication([])
    player, drawn = QWidget(), []
    player.resize(900, 506)
    player.show()
    canvas = RingCanvas(player, aspect, False)
    canvas.drawn.connect(drawn.append)
    draw(canvas)
    assert bounds(drawn[0]) == pytest.approx(HERE, abs=.01)
    for size in ((900, 506), (560, 315), (640, 700)):               # the last one has its bars at the other sides
        player.resize(*size)
        app.processEvents()
        film = canvas.picture_rect()
        assert canvas.size() == player.size() and film.width() / film.height() == pytest.approx(aspect, abs=.02)
        assert seen_ring(canvas) == pytest.approx(HERE, abs=.04)
    card = NoteCard('n1')                                           # and on the small picture of the note
    card.tell({'note': dict(id='n1', at_ms=0, text='这里', state='open', answer='', ring=drawn[0]), 'picture': None, 'aspect': aspect})
    card.resize(300, card.fit(300))
    image = card.grab().toImage()
    small = card.film()
    assert small.width() / small.height() == pytest.approx(aspect, abs=.05)
    assert shares([value * card.width() / image.width() for value in red_box(image)], small) == pytest.approx(HERE, abs=.09)
    canvas.retire()
    player.close()


def test_the_film_changes_its_shape_while_its_picture_is_here(page):
    """An undo or another first film does that, also from outside this window: the picture, the ring and the box go along."""
    window, media = Desk(page), page.project.media
    desk, was = window.desk, (media.width, media.height)
    window.ring(*HERE)
    try:
        for wide, high in ((1080, 1920), (1920, 1080)):
            media.width, media.height = wide, high
            edit(page, layer(200), '换片')
            page._sync_video_compositor(0)
            window.settle()
            film = desk.canvas.picture_rect()
            assert page.video.width() / page.video.height() == pytest.approx(wide / high, abs=.02)
            assert film.width() / film.height() == pytest.approx(wide / high, abs=.02)
            assert seen_ring(desk.canvas) == pytest.approx(HERE, abs=.04) and bounds(desk.ring) == pytest.approx(HERE, abs=.01)
            stage, card = QRect(desk.stage.mapToGlobal(QPoint()), desk.stage.size()), desk.box.card().translated(desk.box.pos())
            assert stage.contains(card)
    finally:
        media.width, media.height = was


# ---------------------------------------------------------------- the input method

ENTER, PAD, ESCAPE, SHIFT = Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier


def test_enter_while_a_word_is_being_put_together_stores_nothing():
    """What an input method sends to Qt. A real one cannot be driven here."""
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    owner.show()
    box, told, wrong = NoteBox(owner), [], []
    box.kept.connect(lambda text: told.append(('kept', text)))
    box.dropped.connect(lambda: told.append(('dropped',)))
    box.show()

    def sends(preedit='', words=''):
        event = QInputMethodEvent(preedit, [])
        event.setCommitString(words)
        QApplication.sendEvent(box.edit, event)

    def key(which, modifier=Qt.KeyboardModifier.NoModifier, again=False):
        QApplication.sendEvent(box.edit, QKeyEvent(QEvent.Type.KeyPress, which, modifier, '\r', again))
    for name, act, text, says in (
            ('Enter in the word', lambda: (sends('zhe li'), key(ENTER)), 'zhe li', []),
            ('Enter on the number pad in the word', lambda: (sends('zhe li'), key(PAD)), 'zhe li', []),
            ('Shift+Enter in the word', lambda: (sends('zhe li'), key(ENTER, SHIFT)), 'zhe li', []),
            ('Escape in the word', lambda: (sends('zhe li'), key(ESCAPE)), '', []),
            ('the Enter that chose the word, sent after it', lambda: (sends('zhe li'), sends('', '这里'), key(ENTER)), '这里', []),
            ('the Enter after that one', lambda: (sends('zhe li'), sends('', '这里'), app.processEvents(), key(ENTER)), '这里',
             [('kept', '这里')]),
            ('the word goes with the focus', lambda: (sends('zhe li'), box.keep.setFocus()), None, []),
            ('Shift+Enter', lambda: (sends('', '一'), key(ENTER, SHIFT), sends('', '二')), '一\n二', []),
            ('Enter held down', lambda: (sends('', '一'), key(ENTER, again=True)), '一', []),
            ('Enter', lambda: (sends('', '一'), key(ENTER)), '一', [('kept', '一')]),
            ('the button in the word', lambda: (sends('zhe li'), box.keep.click()), 'zhe li', [('kept', 'zhe li')]),
            ('Escape', lambda: (sends('', '一'), key(ESCAPE)), '一', [('dropped',)])):
        sends()
        box.edit.clear()
        box.edit.setFocus()
        app.processEvents()
        told.clear()
        act()
        found = box.edit.toPlainText(), box.edit.textCursor().block().layout().preeditAreaText(), told[:]
        if found != (text, '', says) and not (text is None and told == says):
            wrong.append((name, *found))
        app.processEvents()
    owner.close()
    assert not wrong, wrong


def test_the_enter_that_stored_the_sentence_presses_nothing_else(page):
    window = Desk(page)
    desk = window.desk
    desk.circle.click()
    desk.box.edit.setPlainText('这里太暗')
    QTest.keyClick(desk.box.edit, ENTER)
    window.settle()
    for _ in range(2):                                              # it is still held down
        QApplication.sendEvent(desk, QKeyEvent(QEvent.Type.KeyPress, ENTER, Qt.KeyboardModifier.NoModifier, '\r', True))
    assert window.dialog.isVisible() and desk.isVisible() and page.video._paused
    assert [note['text'] for note in table(page)['notes']] == ['这里太暗']


# ---------------------------------------------------------------- handing over

def test_pressing_twice_hands_over_once(page, bunny, monkeypatch):
    """Also when the sentence still being written is stored by the first press: that reads the notes again."""
    window, waiting = Desk(page), []
    desk = window.desk
    monkeypatch.setattr(desk, '_ask', waiting.append)               # what comes a quarter of a second after the press
    for typed in ('', '还有这里'):
        if typed:
            desk.circle.click()
            desk.box.edit.setPlainText(typed)
        waiting.clear()
        asked, opened = len(bunny.chat.asked), bunny.opened
        desk.hand.click()
        window.settle()
        assert not desk.hand.isEnabled(), typed
        desk.hand.click()
        desk.hand_over()
        QTest.qWait(300)
        assert waiting == [bunny.chat] and bunny.opened == opened + 1 and not desk.hand.isEnabled(), typed
        type(desk)._ask(desk, waiting[0])
        window.settle()
        assert len(bunny.chat.asked) == asked + 1 and not desk.told.text(), typed
        assert {note['state'] for note in table(page)['notes']} == {'handed'}
    bunny.chat.busy = True                                          # she works on it
    steps = page.undo_stack.count()
    assert desk.hand.isEnabled() and '没回' in desk.hand.text()
    desk.hand.click()
    window.settle()
    assert len(bunny.chat.asked) == 2 and '正在忙' in desk.told.text() and page.undo_stack.count() == steps


# ---------------------------------------------------------------- held before

def test_however_holding_ends_the_film_is_the_real_one_again(page, monkeypatch):
    """Two seconds is what the picture from before can take: every way out comes while it is still being drawn, and once more
    when it is there."""
    from twobyteasr.exports import timeline_stills
    go_on = threading.Event()

    def stills(_project, times, *, width, captions, cancelled):
        go_on.wait(10)
        image = QImage(max(2, width // 8), 90, QImage.Format.Format_RGB32)
        image.fill(QColor('#123456'))
        return [timeline_stills.Still(times[0], image, False, {})]
    monkeypatch.setattr(timeline_stills, 'stills', stills)
    edit(page, layer(200), '放一张图')
    window = Desk(page)
    desk, hold = window.desk, window.desk.hold
    inside, outside = hold.rect().center(), QPoint(-300, -300)

    def film():
        return json.dumps(page.project.to_dict(), sort_keys=True, default=str), page.undo_stack.count()

    def off():
        QTest.mouseMove(hold, outside)
        QTest.mouseRelease(hold, Qt.MouseButton.LeftButton, pos=outside)
    ways = {'let go beside it': off,
            'another window': lambda: QApplication.sendEvent(window.dialog, QEvent(QEvent.Type.WindowDeactivate)),
            'the other half of the window': window.dialog.shots_tab.click,
            'the workbench takes it': lambda: review_player.bring_home(page),
            'another page of the program': lambda: (page.hide(), desk._tick()),
            'the window is put down': window.dialog.hide,
            'the window is closed': window.dialog.close}
    for name, leave in ways.items():
        for there in (False, True) if name in ('let go beside it', 'the window is closed') else (False,):
            case = f'{name}, drawn {there}'
            page.show()
            window.dialog.show()
            window.dialog.edits_tab.click()
            page.video._paused = True
            desk.borrow()
            desk._borrow.stop()                                     # it is here already: not once more on its own
            window.go(300)
            desk.before.stop()
            go_on.set() if there else go_on.clear()
            was = film()
            page._toggle_playback()                                 # it was playing
            QTest.mousePress(hold, Qt.MouseButton.LeftButton, pos=inside)
            assert desk.held and page.video._paused, case
            if there:
                await_gui(lambda: desk.canvas.before is not None, lambda: (case, desk.canvas.tag))
            leave()
            go_on.set()
            window.settle()
            QTest.mouseRelease(hold, Qt.MouseButton.LeftButton, pos=outside)
            await_gui(lambda: desk.before._leaving is None, lambda: case)
            window.settle()
            assert not desk.held, case
            if name in ('let go beside it', 'another window'):
                assert desk.canvas.before is None and not desk.canvas.tag and desk.loan.lent and not page.video._paused, case
            else:
                assert at_home(page) and desk.canvas is None and page.video._paused, case
            assert film() == was, case

    page.show()                                                     # with the keyboard it is on until the next press
    window.dialog.show()
    window.dialog.edits_tab.click()
    page.video._paused = True
    desk.borrow()
    window.go(300)
    page._toggle_playback()
    desk.hold_before()
    assert desk.held and page.video._paused
    QTest.mousePress(hold, Qt.MouseButton.LeftButton, pos=inside)
    QTest.mouseRelease(hold, Qt.MouseButton.LeftButton, pos=inside)
    assert not desk.held and not page.video._paused                 # and the film that was playing goes on


def test_a_drawing_that_ends_while_it_is_let_go_does_not_block_the_next():
    """Its end was asked for after a look at whether it runs. One that ended in between was waited for until the desk closed."""
    asked = []

    class Job:
        finished = SimpleNamespace(connect=lambda told, _kind: asked.append(told))

        def retire(self):
            pass

        def isRunning(self):                                        # noqa: N802 - Qt name; it ends right after this answer
            for told in asked:
                told()
            return True
    before = review_player.Before(SimpleNamespace(), None)
    before._job = Job()
    before.stop()
    assert asked and before._leaving is None
