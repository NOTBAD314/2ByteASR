"""Ctrl+C on captions, then Ctrl+V: nothing happened when another program had the clipboard (2026-12-30).

``Board`` does what Windows and Qt did in real windows: it belongs to one program at a time, a copy made meanwhile
fails, and a failed copy leaves the formats of the copy before it named, with nothing behind them.
"""
import ctypes
import os
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QEvent, QMimeData, Qt
from PySide6.QtGui import QKeyEvent, QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QWidget

from tests.test_subtitle_edit_integrity import project
from twobyteasr.studio import caption_clipboard, clip_attributes_ui, media_clipboard
from twobyteasr.studio.caption_clipboard import MIME, copy_captions, handle_key, paste_captions
from twobyteasr.studio.studio_shortcuts import _StudioNativeKeyFilter, _WindowsMessage


class Board:
    def __init__(self):
        self.busy, self.changes, self.data, self.ours, self.tries = False, 7, {}, False, 0

    # what Qt offers
    def setMimeData(self, mime):
        self.tries += 1
        if self.busy:
            if self.ours:
                self.data = {name: b'' for name in self.data}
            return
        self.put({name: bytes(mime.data(name)) for name in mime.formats()}, ours=True)

    def mimeData(self):
        mime = QMimeData()
        for name, value in self.data.items():
            mime.setData(name, value)
        return mime

    def text(self):
        return self.mimeData().text()

    # what Windows offers
    def GetClipboardSequenceNumber(self):
        return self.changes

    def OpenClipboard(self, _window):
        return not self.busy

    def CloseClipboard(self):
        return True

    # what other programs do
    def put(self, data, ours=False):
        self.data, self.ours, self.changes = data, ours, self.changes + 1

    def keep_text_only(self):
        self.put({'text/plain': self.data['text/plain'].replace(b'\n', b'\r\n')})


class Page(QWidget):
    def __init__(self):
        super().__init__()
        self.project, self.undo_stack, self.save_state = project(), QUndoStack(), QLabel()
        self.chosen = ['a']
        self.timeline = NS(active_subtitle_layer='original', translation_selected_ids=set(), playhead_ms=11000,
                           set_subtitle_layer=lambda layer: None, _publish_clip_selection=lambda selection: None)

    def selected_cue_ids(self):
        return self.chosen

    def _editing_has_focus(self):
        return False

    def pasted(self):
        return [cue.text for cue in self.project.cues if cue.start_ms >= 11000]


@pytest.fixture
def board(monkeypatch):
    board = Board()
    monkeypatch.setattr(caption_clipboard, 'QApplication', NS(clipboard=lambda: board))
    monkeypatch.setattr(caption_clipboard, '_user32', lambda: board, raising=False)
    monkeypatch.setattr(media_clipboard, 'copy_media', lambda page, cut=False: False)
    monkeypatch.setattr(media_clipboard, 'paste_media', lambda page: False)
    monkeypatch.setattr(clip_attributes_ui, 'copy_selected', lambda page: False)
    monkeypatch.setattr(clip_attributes_ui, 'remember_caption', lambda page: True)
    return board


@pytest.fixture
def page(board):
    page = Page()
    yield page
    page.deleteLater()


def key(value, repeat=False):
    return QKeyEvent(QEvent.Type.KeyPress, value, Qt.KeyboardModifier.ControlModifier, '', repeat)


def test_a_copy_says_so_and_is_pasted(board, page):
    page.chosen = ['a', 'b']
    assert copy_captions(page) and '2' in page.save_state.text() and 'Ctrl+V' in page.save_state.text()
    assert board.text() == '第一句\n\n第二句'
    assert paste_captions(page) and page.pasted() == ['第一句', '第二句']


def test_captions_copied_while_the_clipboard_is_in_use_are_pasted_and_delivered_later(board, page):
    board.put({'text/plain': b'from before'})
    board.busy = True
    assert copy_captions(page) and paste_captions(page) and page.pasted() == ['第一句']
    tries = board.tries
    QTest.qWait(350)
    assert board.tries == tries, 'a copy that cannot work stops the page for 0.2 s'
    board.busy = False
    QTest.qWait(250)
    assert board.data[MIME] and board.text() == '第一句', 'other programs get it as soon as the clipboard is free'


def test_the_copy_that_failed_is_pasted_not_the_one_before_it(board, page):
    assert copy_captions(page)
    page.chosen, board.busy = ['c'], True
    assert copy_captions(page) and board.data[MIME] == b''
    assert paste_captions(page) and page.pasted() == ['第三句']
    board.changes += 1      # somebody read what was left
    page.undo_stack.undo()
    assert paste_captions(page) and page.pasted() == ['第三句']


def test_nothing_behind_the_name_is_not_an_error_message(board, page):
    board.put({MIME: b'', 'text/plain': b''})
    page.save_state.setText('before')
    assert not paste_captions(page) and page.save_state.text() == 'before' and not page.pasted()


def test_a_new_clipboard_owner_with_the_same_text_cannot_restore_caption_objects(board, page):
    page.chosen = ['a', 'b']
    assert copy_captions(page)
    board.keep_text_only()
    assert not paste_captions(page) and not page.pasted()
    assert page.undo_stack.count() == 0
    assert not handle_key(page, key(Qt.Key.Key_V))
    assert '重新复制' in page.save_state.text()


@pytest.mark.parametrize('known', [False, True])
def test_identical_text_is_not_object_ownership_even_when_the_sequence_is_unavailable(board, page, monkeypatch, known):
    if not known:
        monkeypatch.setattr(caption_clipboard, '_changes', lambda: None)
    assert copy_captions(page)
    board.put({'text/plain': board.data['text/plain']})
    assert not paste_captions(page)
    assert not page.pasted()
    assert page.undo_stack.count() == 0


@pytest.mark.parametrize('failed', [False, True])
def test_what_was_copied_elsewhere_since_wins(board, page, failed):
    board.busy = failed
    assert handle_key(page, key(Qt.Key.Key_C))
    board.busy = False
    board.put({'text/plain': '別的文字'.encode()})
    QTest.qWait(250)
    assert board.text() == '別的文字', 'a late copy must not replace it'
    page.save_state.clear()
    assert not handle_key(page, key(Qt.Key.Key_V)) and not page.pasted()
    assert '重新复制' in page.save_state.text()


def test_the_page_stays_quiet_when_ctrl_v_means_something_else(board, page):
    board.put({'text/plain': b'words'})
    assert not handle_key(page, key(Qt.Key.Key_V)) and not page.save_state.text(), 'no caption was ever copied'
    assert handle_key(page, key(Qt.Key.Key_C))
    page.save_state.clear()
    board.put({'text/plain': b'https://www.youtube.com/watch?v=dQw4w9WgXcQ'})
    assert not handle_key(page, key(Qt.Key.Key_V)) and not page.save_state.text(), 'the link card takes this one'
    page.timeline.active_subtitle_layer = 'translation'
    board.put({'text/plain': b'words'})
    assert not handle_key(page, key(Qt.Key.Key_V)) and not page.save_state.text(), 'words become a translation there'


def test_a_clipboard_that_is_never_free_is_given_up_with_a_word(board, page):
    board.busy = True
    assert copy_captions(page)
    held = page._copied_captions
    caption_clipboard._offer_later(page, held, tries=0)
    page.save_state.clear()
    QTest.qWait(150)
    assert page.save_state.text() and paste_captions(page) and page.pasted() == ['第一句']


def test_a_page_that_closed_meanwhile_is_left_alone(board, page):
    import shiboken6
    board.busy = True
    other = Page()
    assert copy_captions(other)
    shiboken6.delete(other)
    QTest.qWait(150)


def test_keys_that_stay_down_copy_and_paste_once(board, page):
    for repeat in (False, True, True):
        assert handle_key(page, key(Qt.Key.Key_C, repeat))
    assert board.tries == 1
    for repeat in (False, True, True):
        assert handle_key(page, key(Qt.Key.Key_V, repeat))
    assert page.pasted() == ['第一句']


def test_captions_from_the_copy_history_are_pasted_from_a_busy_clipboard(board, page, monkeypatch):
    from twobyteasr.studio import clipboard_history
    monkeypatch.setattr(clipboard_history, 'QApplication', caption_clipboard.QApplication)
    assert copy_captions(page)
    mime = board.mimeData()
    board.put({'text/plain': b'words'})
    board.busy = True
    assert clipboard_history.paste(page, None, NS(mime=lambda identity: ('caption', mime)), 1)
    assert page.pasted() == ['第一句']


@pytest.mark.skipif(os.name != 'nt', reason='Win32 message ABI')
def test_a_key_that_ran_a_command_keeps_its_repeats_from_qt(monkeypatch):
    ran, down = [], set()

    def dispatch(sequence, auto_repeat=False, timestamp=0, native=False):
        if sequence not in ('Ctrl+C', 'C', 'Left') or auto_repeat and sequence != 'Left':
            return False
        ran.append(sequence)
        return True
    page = NS(isVisible=lambda: True, _editing_has_focus=lambda: False, _cancel_frame_step=lambda: None,
              window=lambda: NS(winId=lambda: 123), _dispatch_shortcut_key=dispatch)
    monkeypatch.setattr(ctypes, 'windll', NS(user32=NS(IsChild=lambda *args: True,
                                                       GetKeyState=lambda code: 0x8000 if code in down else 0)))
    keys = _StudioNativeKeyFilter(page)

    def press(code, repeat=False):
        message = _WindowsMessage(hwnd=123, message=0x0100, wParam=code, lParam=repeat << 30)
        return keys.nativeEventFilter(b'windows_generic_MSG', ctypes.addressof(message))[0]
    down.add(0x11)
    assert press(0x43) and press(0x43, True) and press(0x43, True)
    down.clear()        # Ctrl let go first: the repeats are plain C now, the razor
    assert press(0x43, True) and ran == ['Ctrl+C']
    assert press(0x25) and press(0x25, True) and ran == ['Ctrl+C', 'Left', 'Left'], 'arrows still walk'
    assert not press(0x4A) and not press(0x4A, True), 'keys without a command stay with Qt'
    assert press(0x43) and ran[-1] == 'C'
