"""框选屏幕并翻译: selection hand-off, the card's states, and the reading process's lifetime."""
import json
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QMouseEvent, QPixmap, QScreen
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.recognition import visual_ocr
from twobyteasr.studio import screen_pin_tool, screen_translate_tool as tool


class _Page(QWidget):
    def __init__(self):
        super().__init__()
        self.hints = []
        self.project = None

    def _show_studio_hint(self, message):
        self.hints.append(message)


class _Clipboard:
    text = ''

    def setText(self, value):
        self.text = value


class _Provider:
    """Answers like a text service; ``gate`` holds a reply back until the test lets it go."""

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls, self.gate = reply, error, [], None

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.gate is not None:
            self.gate.wait(5)
        if self.error is not None:
            raise self.error
        lines = json.loads(messages[1]['content'])['lines']
        return self.reply or json.dumps({'source': ' '.join(lines), 'translation': '译：' + ' '.join(lines)},
                                        ensure_ascii=False)


@pytest.fixture(scope='module')
def app():
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'offscreen'
    return app


@pytest.fixture
def page(app, monkeypatch):
    clipboard = _Clipboard()
    monkeypatch.setattr(QScreen, 'grabWindow', lambda *a, **k: pytest.fail('the desktop must not be read'))
    monkeypatch.setattr(QGuiApplication, 'clipboard', staticmethod(lambda: clipboard))
    warmed = []
    monkeypatch.setattr(tool.Reader, 'warm', lambda self: warmed.append(self))   # no real OCR process in tests
    page = _Page()
    page.warmed = warmed
    page.clipboard = clipboard
    yield page
    session = getattr(page, '_screen_pin_session', None)
    if session:
        session.end_selection()
        for pin in list(session.pins):
            pin.close()
        reader = getattr(session, 'text_reader', None)
        if reader is not None:
            reader.close()
    page.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)


def _wait(predicate, timeout=8):
    deadline = monotonic() + timeout
    while not predicate() and monotonic() < deadline:
        QApplication.processEvents()
        sleep(0.01)
    assert predicate(), 'timed out waiting for the queued result'


def _mouse(widget, kind, local, origin):
    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(local), QPointF(origin + local), button, buttons,
                                               Qt.NoModifier))


def _select(page, monkeypatch, *, release=True):
    area = QRect(0, 0, 400, 300)
    picture = QImage(400, 300, QImage.Format_ARGB32)
    picture.fill(QColor('#204080'))
    screen = SimpleNamespace(geometry=lambda: area, grabWindow=lambda _id: QPixmap.fromImage(picture))
    monkeypatch.setattr(QGuiApplication, 'screens', staticmethod(lambda: [screen]))
    assert tool.translate_screen(page)
    overlay, = page._screen_pin_session.overlays
    assert overlay.windowTitle() == '框选屏幕翻译'
    _mouse(overlay, QEvent.MouseButtonPress, QPoint(20, 30), area.topLeft())
    _mouse(overlay, QEvent.MouseMove, QPoint(220, 110), area.topLeft())
    if release:
        _mouse(overlay, QEvent.MouseButtonRelease, QPoint(220, 110), area.topLeft())
    return overlay


def _reading(monkeypatch, result):
    """Replace the OCR process: ``result`` is (lines, engine) or an exception."""
    seen = []

    def read(self, image, cancel):
        seen.append((image.width(), image.height()))
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(tool.Reader, 'read', read)
    return seen


def _card(page):
    pin, = page._screen_pin_session.pins
    return pin, pin.companion


def test_command_sits_next_to_screen_pin_with_its_own_key():
    from twobyteasr.studio.quick_command_palette import TOOL_KEYS
    from twobyteasr.studio.shortcut_registry import ACTIONS, BY_ID
    assert TOOL_KEYS.index('screen_translate') == TOOL_KEYS.index('screen_pin') + 1
    action = BY_ID['screen_translate']
    assert (action.label, action.default) == ('框选屏幕并翻译', 'Ctrl+Shift+T')
    assert [a.id for a in ACTIONS if a.scope == action.scope and a.default == 'Ctrl+Shift+T'] == ['screen_translate']


def test_selection_pins_the_region_and_shows_source_and_translation(page, monkeypatch):
    seen = _reading(monkeypatch, (['こんにちは', '世界'], '测试识别'))
    provider = _Provider()
    monkeypatch.setattr(tool, 'text_provider', lambda: (provider, ''))
    _select(page, monkeypatch)
    pin, card = _card(page)
    assert card.status.text() == '正在识别文字…' and card.isVisible()     # the result arrives queued
    _wait(lambda: page.warmed == [page._screen_pin_session.text_reader])   # started with the selection
    assert not any('贴图已置顶' in hint for hint in page.hints)
    _wait(lambda: card.result.isVisible())
    assert seen == [(pin.original.width(), pin.original.height())]
    assert card.result.text() == '译：こんにちは 世界' and card.source.text() == 'こんにちは 世界'
    assert card.status.text() == '测试识别 → 简体中文' and not card.note.isVisible()
    assert not card.download.isVisible()           # offered only when Windows OCR did the reading
    messages, kwargs = provider.calls[0]
    assert 'Simplified Chinese' in messages[0]['content'] and kwargs['cancel_check'] == card.cancel.is_set
    card.copy_result.click()
    assert page.clipboard.text == '译：こんにちは 世界'
    card.copy_source.click()
    assert page.clipboard.text == 'こんにちは 世界'
    # Under the pin, and it stays there.
    assert card.y() >= pin.geometry().bottom() and card.x() == pin.x()
    pin.move(pin.pos() + QPoint(37, 21))
    QApplication.processEvents()
    assert card.x() == pin.x() and card.y() == pin.geometry().bottom() + 7
    pin.close()
    assert card.cancel.is_set() and not card.isVisible()


def test_card_can_close_alone_and_cancelled_selection_leaves_nothing(page, monkeypatch):
    _reading(monkeypatch, (['text'], '测试识别'))
    monkeypatch.setattr(tool, 'text_provider', lambda: (_Provider(), ''))
    _select(page, monkeypatch)
    pin, card = _card(page)
    _wait(lambda: card.result.isVisible())
    card.close()
    assert pin.isVisible() and pin.companion is None
    pin.move(pin.pos() + QPoint(5, 5))            # nothing to follow, nothing breaks
    session = page._screen_pin_session
    _select(page, monkeypatch, release=False)
    assert session.on_selected is not None
    session.end_selection()
    assert session.on_selected is None and session.pins == {pin}
    # The next plain 框选屏幕并贴图 is a plain pin again.
    assert screen_pin_tool.capture_screen(page)
    assert session.on_selected is None


@pytest.mark.parametrize('result,status,note', [
    (([], '测试识别'), '测试识别 · 没有读到文字', '没有读到文字'),
    ((['   '], '测试识别'), '测试识别 · 没有读到文字', '没有读到文字'),
    (visual_ocr.BackendUnavailable('Windows OCR 超时'), '没有读成这块画面的文字', 'Windows OCR 超时'),
])
def test_no_text_and_failed_reading_say_so_without_calling_the_service(page, monkeypatch, result, status, note):
    _reading(monkeypatch, result)
    monkeypatch.setattr(tool, 'text_provider', lambda: pytest.fail('nothing to translate'))
    _select(page, monkeypatch)
    _pin, card = _card(page)
    _wait(lambda: card.note.isVisible())
    assert card.status.text() == status and note in card.note.text()
    assert not card.copy_source.isEnabled() and not card.copy_result.isEnabled() and not card.result.isVisible()


def test_without_a_text_service_the_source_is_still_shown_and_copyable(page, monkeypatch):
    _reading(monkeypatch, (['Hello world'], '测试识别'))
    monkeypatch.setattr(tool, 'text_provider', lambda: (None, '当前文字翻译服务缺少 API Key，请前往设置。'))
    _select(page, monkeypatch)
    _pin, card = _card(page)
    _wait(lambda: card.note.isVisible())
    assert card.source.text() == 'Hello world' and 'API Key' in card.note.text()
    assert card.status.text() == '测试识别 · 已读出原文，没有翻译'
    assert card.copy_source.isEnabled() and card.again.isEnabled() and not card.copy_result.isEnabled()
    card.copy_source.click()
    assert page.clipboard.text == 'Hello world'


def test_service_failure_keeps_the_source_and_retry_works(page, monkeypatch):
    from twobyteasr.providers.ai_providers import AIProviderError
    _reading(monkeypatch, (['Hello'], '测试识别'))
    provider = _Provider(error=AIProviderError('limit sk-secret', category='rate_limited'))
    monkeypatch.setattr(tool, 'text_provider', lambda: (provider, ''))
    _select(page, monkeypatch)
    _pin, card = _card(page)
    _wait(lambda: card.note.isVisible())
    assert card.note.text() == '服务正在限流，请稍后重试。' and card.source.text() == 'Hello'
    provider.error = None
    card.again.click()
    _wait(lambda: card.result.isVisible())
    assert card.result.text() == '译：Hello' and not card.note.isVisible()


def test_changing_language_drops_the_older_reply(page, monkeypatch):
    _reading(monkeypatch, (['Hello'], '测试识别'))
    provider = _Provider()
    provider.gate = Event()
    monkeypatch.setattr(tool, 'text_provider', lambda: (provider, ''))
    _select(page, monkeypatch)
    _pin, card = _card(page)
    _wait(lambda: len(provider.calls) == 1)
    card.set_target('ja')                          # the first request is still waiting
    _wait(lambda: len(provider.calls) == 2)
    assert 'Japanese' in provider.calls[1][0][0]['content']
    provider.gate.set()
    _wait(lambda: card.result.isVisible())
    QApplication.processEvents()
    assert card.status.text() == '测试识别 → 日本語' and card.language.text() == '译成 日本語 ▾'
    assert page.project is None                    # nothing was written anywhere


def test_default_target_follows_the_open_project(page, monkeypatch):
    from twobyteasr.subtitle_rules import subtitle_translation
    assert tool.default_target(page) == 'zh-Hans'
    page.project = object()
    monkeypatch.setattr(subtitle_translation, 'container_target', lambda project: 'en')
    assert tool.default_target(page) == 'en'


def test_reply_parsing_and_small_crops():
    assert tool.parse_reply('```json\n{"source": "a", "translation": "b"}\n```') == ('a', 'b')
    assert tool.parse_reply({'translation': ' b '}) == ('', 'b')
    with pytest.raises(ValueError):
        tool.parse_reply({'source': 'a', 'translation': ''})
    small, large = QImage(300, 80, QImage.Format_ARGB32), QImage(1800, 900, QImage.Format_ARGB32)
    assert tool.prepared(small).size() == small.size() * 2 and tool.prepared(large).size() == large.size()


def test_reader_keeps_a_working_process_and_closes_a_failed_one(monkeypatch):
    made = []

    class Backend:
        def __init__(self, name, fail=None):
            self.name, self.fail, self.closed, self.paths, self.started = name, fail, 0, [], 0
            made.append(self)

        def start(self, cancel):
            self.started += 1
            if self.fail:
                raise self.fail

        def recognize(self, path, cancel):
            self.paths.append(path.is_file())
            if self.fail:
                raise self.fail
            return (visual_ocr.OcrLine('字'),)

        def close(self):
            self.closed += 1

    monkeypatch.setattr(visual_ocr, 'RapidOcr', lambda: Backend('rapid', visual_ocr.BackendUnavailable('坏了')))
    monkeypatch.setattr(visual_ocr, 'WinRTOcr', lambda: Backend('windows'))
    reader, image = tool.Reader(), QImage(40, 20, QImage.Format_ARGB32)
    assert reader.read(image, Event()) == (['字'], 'windows')
    rapid, windows = made
    assert rapid.closed == 1 and windows.closed == 0 and rapid.paths == [True]
    assert reader.read(image, Event()) == (['字'], 'windows') and made == [rapid, windows]   # warm: no new process
    windows.fail = visual_ocr.ScanCancelled()
    with pytest.raises(visual_ocr.ScanCancelled):
        reader.read(image, Event())
    assert windows.closed == 1 and reader.backend is None          # a late reply can never be read as the next one
    reader.close()
    # Warming starts the first engine that starts, keeps it for the read, and does nothing while one is held.
    del made[:]
    reader.warm()
    rapid, windows = made
    assert (rapid.started, rapid.closed, windows.started, reader.backend) == (1, 1, 1, windows)
    reader.warm()
    assert made == [rapid, windows] and windows.started == 1
    with reader.lock:
        reader.warm()                               # a read is running: skipped, not queued behind it
    assert reader.read(image, Event()) == (['字'], 'windows') and made == [rapid, windows]
    reader.close()


def test_a_picture_that_cannot_be_deleted_yet_does_not_spoil_the_reading(monkeypatch):
    """Seen 2026-12-09 with the temp folder on a network share: the text was read, the temporary picture could
    not be deleted, and the card showed that clean-up error instead of the text."""
    held = []

    class Backend:
        name = 'windows'

        def recognize(self, path, cancel):
            held.append(open(path, 'rb'))                 # Windows refuses to delete a file that is open
            return (visual_ocr.OcrLine('字'),)

        def close(self):
            pass

    monkeypatch.setattr(visual_ocr, 'RapidOcr', lambda: Backend())
    reader = tool.Reader()
    try:
        assert reader.read(QImage(40, 20, QImage.Format_ARGB32), Event()) == (['字'], 'windows')
    finally:
        for handle in held:
            name = handle.name
            handle.close()
            import shutil
            shutil.rmtree(str(Path(name).parent), ignore_errors=True)
        reader.close()
    assert held


def test_tools_menu_lists_translate_under_pin_and_runs_it(app):
    from collections import defaultdict
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio.quick_command_palette import add_tools_menu, editor_callbacks
    from twobyteasr.studio.shortcut_registry import ACTIONS
    called = []
    callbacks = defaultdict(lambda: lambda: None, screen_translate=lambda: called.append('translate'))
    stub = SimpleNamespace(_shortcut_values={action.id: action.default for action in ACTIONS},
                           _command_callbacks=callbacks,
                           double_control=SimpleNamespace(enabled=False, set_enabled=lambda value: None))
    parent = QMenu()
    menu = add_tools_menu(stub, parent)
    texts = [action.text() for action in menu.actions()]
    at = texts.index('框选屏幕并贴图\tCtrl+Shift+A')
    assert texts[at + 1] == '框选屏幕并翻译\tCtrl+Shift+T'
    menu.actions()[at + 1].trigger()
    assert called == ['translate']
    assert 'screen_translate' in editor_callbacks(SimpleNamespace())


def test_windows_reading_offers_rapidocr_and_reads_again_after_the_download(page, monkeypatch):
    from twobyteasr.recognition import visual_ocr_runtime as runtime
    state = dict(status='missing', engine=visual_ocr.WinRTOcr.name, installs=0, closed=0)
    monkeypatch.setattr(runtime, 'status', lambda: state['status'])
    monkeypatch.setattr(runtime, 'download_bytes', lambda root=None: 300 * 2**20)

    def install(progress=None, cancel=None, **kwargs):
        progress('正在下载 RapidOCR 识别组件 1 MB / 300 MB', .01)
        state.update(status='ready', engine='RapidOCR · PP-OCRv6', installs=state['installs'] + 1)
    monkeypatch.setattr(runtime, 'install', install)
    monkeypatch.setattr(tool.Reader, 'read', lambda self, image, cancel: (
        ['読めた' if state['status'] == 'ready' else '乱 ℃ 码'], state['engine']))
    monkeypatch.setattr(tool.Reader, 'close', lambda self: state.update(closed=state['closed'] + 1))
    monkeypatch.setattr(tool, 'text_provider', lambda: (_Provider(), ''))
    _select(page, monkeypatch)
    _pin, card = _card(page)
    _wait(lambda: card.result.isVisible())
    assert card.result.text() == '译：乱 ℃ 码'
    assert card.download.isVisible() and card.download.text() == '下载 RapidOCR（约 300 MB）'
    card.download.click()                          # only this click starts a download
    _wait(lambda: card.result.isVisible() and card.result.text() == '译：読めた')
    assert state['installs'] == 1 and state['closed'] >= 1 and not card.download.isVisible()
    assert card.status.text() == 'RapidOCR · PP-OCRv6 → 简体中文'


def test_failed_download_says_why_and_can_be_tried_again(page, monkeypatch):
    from twobyteasr.recognition import visual_ocr_runtime as runtime
    monkeypatch.setattr(runtime, 'status', lambda: 'missing')
    monkeypatch.setattr(runtime, 'download_bytes', lambda root=None: 300 * 2**20)
    monkeypatch.setattr(runtime, 'install', lambda *a, **k: (_ for _ in ()).throw(runtime.InstallFailed('网络断了')))
    _reading(monkeypatch, (['Hello'], visual_ocr.WinRTOcr.name))
    monkeypatch.setattr(tool, 'text_provider', lambda: (_Provider(), ''))
    _select(page, monkeypatch)
    _pin, card = _card(page)
    _wait(lambda: card.result.isVisible())
    card.download.click()
    _wait(lambda: card.note.isVisible())
    assert card.note.text() == '网络断了' and card.download.isEnabled() and card.result.text() == '译：Hello'
