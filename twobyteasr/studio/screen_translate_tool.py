"""框选屏幕并翻译: a pinned screen region and, under it, a card with the text read from it and its translation.

The card lives on the GUI thread. Reading the picture (OCR) and translating each run on a short-lived
thread and come back through queued signals. Nothing is written to the project, the settings or the
translation cache; the screenshot goes to the configured text AI service only as the text read from it.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from threading import Event, Lock, Thread

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from . import screen_pin_tool


SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['source', 'translation'],
          'properties': {'source': {'type': 'string'}, 'translation': {'type': 'string'}}}
_ENGLISH_NAMES = {'zh-Hans': 'Simplified Chinese', 'zh-Hant': 'Traditional Chinese',
                  'pt-BR': 'Brazilian Portuguese', 'pt-PT': 'European Portuguese'}
_IDLE_MS = 300_000       # the reading process is kept this long for the next selection
_MIN_WIDTH, _MAX_WIDTH = 360, 760


def target_name(target):
    from ..subtitle_rules.subtitle_translation import LANGUAGE_NAMES, TARGET_LANGUAGE
    return _ENGLISH_NAMES.get(target) or LANGUAGE_NAMES[TARGET_LANGUAGE[target]]


def target_label(target):
    from ..subtitle_rules.subtitle_translation import TARGET_LABELS
    return TARGET_LABELS.get(target, target)


def build_messages(lines, target):
    system = (
        'You translate text that OCR read from a screenshot. The lines may contain misread characters, and '
        'the same passage may appear more than once because several OCR language engines each read it: keep '
        'the reading that makes sense and drop the garbled repeats. Return one JSON object '
        '{"source": the cleaned original text, "translation": that text translated into '
        f'{target_name(target)}}}. Keep separate lines or items on separate lines. Translate all of it and add '
        'no explanations. If the text is already in the target language, return it unchanged as the translation.')
    return [{'role': 'system', 'content': system},
            {'role': 'user', 'content': json.dumps({'lines': list(lines)}, ensure_ascii=False)}]


def parse_reply(payload):
    """(source, translation) from a provider reply, text or already-parsed."""
    if isinstance(payload, (bytes, str)):
        from ..subtitle_rules.subtitle_translation import _strip_fences
        payload = json.loads(_strip_fences(payload.decode('utf-8') if isinstance(payload, bytes) else payload))
    if not isinstance(payload, dict) or not str(payload.get('translation') or '').strip():
        raise ValueError('服务没有返回译文')
    return str(payload.get('source') or '').strip(), str(payload['translation']).strip()


def translate_lines(lines, target, provider, cancel):
    from ..providers.subtitle_request_policy import provider_policy
    policy = provider_policy(provider)
    characters = sum(len(line) for line in lines)
    kwargs = dict(max_tokens=max(600, min(8000, characters * 6)), temperature=0.2, timeout=60.0,
                  stage='subtitle_translation', cancel_check=cancel.is_set, operation_kind='polish',
                  enable_thinking=policy['enable_thinking'], thinking_protocol=policy['thinking_protocol'])
    messages = build_messages(lines, target)
    if callable(getattr(provider, 'structured_complete', None)):
        return parse_reply(provider.structured_complete(messages, SCHEMA, **kwargs))
    return parse_reply(provider.complete(messages, response_format={'type': 'json_object'},
                                         json_schema=SCHEMA, **kwargs))


def prepared(image):
    """Small crops are doubled: both engines read enlarged small text better."""
    if max(image.width(), image.height()) <= 1600 and image.height() <= 700:
        return image.scaled(image.size() * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return image


class Reader:
    """One warm OCR process shared by this page's selections; RapidOCR when downloaded, else Windows OCR."""

    def __init__(self):
        self.lock = Lock()
        self.backend = None

    def _backends(self):
        from ..recognition import visual_ocr
        if self.backend is not None:
            yield self.backend
            return
        try:
            yield visual_ocr.RapidOcr()
        except visual_ocr.BackendUnavailable:
            pass
        yield visual_ocr.WinRTOcr()

    def read(self, image, cancel):
        """(lines, engine name). Any failure closes the process, so a late reply can never be read as the next one."""
        from ..recognition.visual_ocr import BackendUnavailable
        # A picture that cannot be deleted yet (a network temp folder, a scanner still holding it) must not
        # turn a finished reading into an error.
        with self.lock, tempfile.TemporaryDirectory(prefix='2byte-screen-text-', ignore_cleanup_errors=True) as folder:
            path = Path(folder) / 'region.png'
            if not prepared(image).save(str(path), 'PNG'):
                raise OSError('截图没有存成临时文件')
            failure = None
            for backend in self._backends():
                try:
                    lines = [line.text for line in backend.recognize(path, cancel)]
                except BackendUnavailable as exc:
                    failure = exc
                    self._drop(backend)
                except BaseException:
                    self._drop(backend)
                    raise
                else:
                    self.backend = backend
                    return lines, backend.name
            raise failure

    def warm(self):
        """Start the process while the user is still dragging the box. Skipped when a read holds the lock."""
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.backend is None:
                for backend in self._backends():
                    try:
                        backend.start(Event())
                    except Exception:  # noqa: BLE001 - the read itself reports what is wrong
                        self._drop(backend)
                    else:
                        self.backend = backend
                        break
        finally:
            self.lock.release()

    def _drop(self, backend):
        if self.backend is backend:
            self.backend = None
        try:
            backend.close()
        except Exception:  # noqa: BLE001 - a process that is already gone
            pass

    def close(self):
        with self.lock:
            if self.backend is not None:
                self._drop(self.backend)


def _reader(session):
    if not hasattr(session, 'text_reader'):
        session.text_reader = Reader()
        timer = session.text_reader_idle = QTimer(session)
        timer.setSingleShot(True)
        timer.setInterval(_IDLE_MS)
        reader = session.text_reader
        release = lambda *_: Thread(target=reader.close, name='screen-text-close', daemon=True).start()
        timer.timeout.connect(release)
        session.destroyed.connect(release)
    return session.text_reader


def default_target(page):
    from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET, container_target
    project = getattr(page, 'project', None)
    if project is None:
        return DEFAULT_TARGET
    try:
        return container_target(project)
    except Exception:  # noqa: BLE001 - a project without a translation layer
        return DEFAULT_TARGET


def text_provider():
    """(provider, '') or (None, a sentence saying why there is none). GUI thread."""
    from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from ..providers.ai_providers import provider_for_stage
    from ..providers.llm_config import text_ai_key_missing
    from .translation_actions import failure_hint
    try:
        settings = GLOBAL_PROVIDER_REGISTRY.settings()
    except Exception:  # noqa: BLE001
        return None, '还没有配置文字 AI 服务，所以没有译文；请先在 AI 设置里配置。'
    if text_ai_key_missing(settings, 'polish'):
        return None, failure_hint('auth_config')
    try:
        return provider_for_stage(settings, 'polish'), ''
    except Exception as exc:  # noqa: BLE001
        return None, failure_hint(getattr(exc, 'category', '')) or '当前文字 AI 服务不可用，请检查 AI 设置。'


_QSS = '''
QFrame#screenTranslateCard { background:#1d232d; border:1px solid #3a4558; border-radius:8px; }
QLabel { color:#eef2f7; background:transparent; }
QLabel#screenTranslateStatus { color:#93a0b4; font-size:12px; }
QLabel#screenTranslateSource { color:#a9b4c4; font-size:13px; }
QLabel#screenTranslateResult { color:#ffffff; font-size:16px; }
QLabel#screenTranslateNote { color:#ffcf7a; font-size:13px; }
QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:0; }
QScrollBar:vertical { background:transparent; width:8px; margin:0; }
QScrollBar::handle:vertical { background:#4a566b; border-radius:4px; min-height:24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
QPushButton, QToolButton { background:#2b3443; color:#eef2f7; border:0; border-radius:5px; padding:5px 11px; font-size:12px; }
QPushButton:hover, QToolButton:hover { background:#374357; }
QPushButton:disabled { color:#6f7b8e; }
QToolButton::menu-indicator { image:none; }
QToolButton#screenTranslateClose { padding:2px 7px; }
'''


class TranslationCard(QWidget):
    text_read = Signal(object, str, str)         # lines, engine name, error
    translated = Signal(int, str, str, str)      # request number, cleaned source, translation, error
    download_progress = Signal(str)
    download_done = Signal(str)                  # error, or '' when RapidOCR is ready

    def __init__(self, page, pin):
        super().__init__(page, screen_pin_tool._FLAGS)
        self.page, self.pin = page, pin
        self.lines, self.engine, self.target = [], '', default_target(page)
        self.source_text = self.translation_text = ''
        self.request = 0
        self.cancel = Event()
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('屏幕翻译')
        frame = QFrame(self)
        frame.setObjectName('screenTranslateCard')
        frame.setStyleSheet(_QSS)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        box = QVBoxLayout(frame)
        box.setContentsMargins(14, 10, 10, 10)
        box.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.status = QLabel('正在识别文字…')
        self.status.setObjectName('screenTranslateStatus')
        head.addWidget(self.status, 1)
        close = QToolButton()
        close.setObjectName('screenTranslateClose')
        close.setText('×')
        close.setToolTip('只关闭译文卡片，贴图留着')
        close.setFocusPolicy(Qt.NoFocus)
        close.clicked.connect(self.close)
        head.addWidget(close)
        box.addLayout(head)
        self._head = head

        body = QWidget()
        texts = QVBoxLayout(body)
        texts.setContentsMargins(0, 0, 6, 0)
        texts.setSpacing(8)
        self.result = self._text_label('screenTranslateResult')
        self.note = self._text_label('screenTranslateNote')
        self.source = self._text_label('screenTranslateSource')
        for label in (self.result, self.note, self.source):
            texts.addWidget(label)
            label.hide()
        texts.addStretch(1)
        self.body = body
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)
        box.addWidget(self.scroll, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.language = QToolButton()
        self.language.setPopupMode(QToolButton.InstantPopup)
        self.language.setToolTip('换一种语言再翻一次，只对这张卡片生效')
        self.language.setFocusPolicy(Qt.NoFocus)
        menu = QMenu(self.language)
        from ..subtitle_rules.subtitle_translation import TARGETS
        for target in TARGETS:
            menu.addAction(target_label(target)).triggered.connect(
                lambda _checked=False, target=target: self.set_target(target))
        self.language.setMenu(menu)
        self.download = QPushButton()
        self.download.setToolTip('RapidOCR 读中文、英文、日文都比 Windows 自带的识别准；只下载一次，之后离线可用')
        self.download.clicked.connect(self._download_rapidocr)
        self.download.setFocusPolicy(Qt.NoFocus)
        self.download.hide()
        self.copy_result = QPushButton('复制译文')
        self.copy_source = QPushButton('复制原文')
        self.again = QPushButton('重新翻译')
        self.copy_result.clicked.connect(lambda: self._copy(self.translation_text, '译文'))
        self.copy_source.clicked.connect(lambda: self._copy(self.source_text or '\n'.join(self.lines), '原文'))
        self.again.clicked.connect(self.translate)
        buttons.addWidget(self.language)
        buttons.addWidget(self.download)
        buttons.addStretch(1)
        for button in (self.copy_result, self.copy_source, self.again):
            button.setFocusPolicy(Qt.NoFocus)
            button.setEnabled(False)
            buttons.addWidget(button)
        box.addLayout(buttons)
        self._buttons = buttons
        self._show_target()

        self.text_read.connect(self._text_result, Qt.QueuedConnection)
        self.translated.connect(self._translation_result, Qt.QueuedConnection)
        self.download_progress.connect(self.status.setText, Qt.QueuedConnection)
        self.download_done.connect(self._download_result, Qt.QueuedConnection)
        pin.companion = self

    @staticmethod
    def _text_label(name):
        label = QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        return label

    # -- the two background steps ----------------------------------------------------------------

    def start(self):
        self._fit()
        self.show()
        self.read()
        return self

    def read(self):
        session, image, cancel = self.pin.session, self.pin.original.copy(), self.cancel
        reader = _reader(session)
        session.text_reader_idle.stop()

        def work():
            try:
                lines, engine, error = *reader.read(image, cancel), ''
            except Exception as exc:  # noqa: BLE001 - shown on the card
                lines, engine, error = [], '', str(exc) or type(exc).__name__
            try:
                self.text_read.emit(lines, engine, error)
            except RuntimeError:
                pass                     # the card was closed meanwhile
        Thread(target=work, name='screen-text-read', daemon=True).start()

    def _text_result(self, lines, engine, error):
        self.pin.session.text_reader_idle.start()
        self.lines, self.engine = [line for line in lines if line.strip()], engine
        self._offer_rapidocr()
        if error:
            self.status.setText('没有读成这块画面的文字')
            self._set(self.note, error)
        elif not self.lines:
            self.status.setText(f'{engine} · 没有读到文字')
            self._set(self.note, '这块画面里没有读到文字。可以框大一点，或框文字更清楚的地方再试。')
        else:
            self._set(self.source, '\n'.join(self.lines))
            self.copy_source.setEnabled(True)
            self.translate()
            return
        self._fit()

    def _offer_rapidocr(self):
        """Windows OCR read this one and RapidOCR can be downloaded: offer it, on the user's click only."""
        from ..recognition import visual_ocr, visual_ocr_runtime as runtime
        offer = self.engine in ('', visual_ocr.WinRTOcr.name) and runtime.status() == 'missing'
        if offer:
            self.download.setText(f'下载 RapidOCR（约 {runtime.size_text(runtime.download_bytes())}）')
            self.download.setEnabled(True)
        self.download.setVisible(offer)

    def _download_rapidocr(self):
        from ..recognition import visual_ocr_runtime as runtime
        self.download.setEnabled(False)
        self.status.setText('正在准备下载 RapidOCR 识别组件…')
        reader, cancel = _reader(self.pin.session), self.cancel

        def work():
            error = ''
            try:
                runtime.install(lambda text, fraction: self.download_progress.emit(text), cancel.is_set)
                reader.close()               # the next read starts RapidOCR instead of the warm Windows process
            except runtime.InstallCancelled:
                return
            except Exception as exc:  # noqa: BLE001 - shown on the card
                error = str(exc) or type(exc).__name__
            try:
                self.download_done.emit(error)
            except RuntimeError:
                pass
        Thread(target=work, name='screen-text-download', daemon=True).start()

    def _download_result(self, error):
        if error:
            self.status.setText('RapidOCR 没有下载成')
            self._set(self.note, error)
            self.download.setEnabled(True)
            self._fit()
            return
        self.download.hide()
        self.request += 1                    # a translation of the old reading is no longer wanted
        self.status.setText('RapidOCR 已准备好，重新识别文字…')
        for label in (self.result, self.note):
            label.hide()
        self.copy_result.setEnabled(False)
        self._fit()
        self.read()

    def set_target(self, target):
        if target != self.target:
            self.target = target
            self._show_target()
            if self.lines:
                self.translate()

    def _show_target(self):
        self.language.setText(f'译成 {target_label(self.target)} ▾')

    def translate(self):
        if not self.lines:
            return
        self.request += 1
        request, lines, target, cancel = self.request, list(self.lines), self.target, self.cancel
        provider, reason = text_provider()
        self.again.setEnabled(False)
        if provider is None:
            self.status.setText(f'{self.engine} · 已读出原文，没有翻译')
            self._set(self.note, reason)
            self.again.setEnabled(True)
            self._fit()
            return
        self.status.setText(f'{self.engine} · 正在翻译成 {target_label(target)}…')
        self.note.hide()
        self._fit()

        def work():
            source = translation = error = ''
            try:
                source, translation = translate_lines(lines, target, provider, cancel)
            except Exception as exc:  # noqa: BLE001 - shown on the card
                from ..providers.provider_diagnostics import redact_diagnostics
                from .translation_actions import failure_hint
                error = (failure_hint(getattr(exc, 'category', ''))
                         or '翻译没有成功：' + str(redact_diagnostics(str(exc) or type(exc).__name__))[:160])
            try:
                self.translated.emit(request, source, translation, error)
            except RuntimeError:
                pass
        Thread(target=work, name='screen-text-translate', daemon=True).start()

    def _translation_result(self, request, source, translation, error):
        if request != self.request:
            return                       # an older request; a newer one is on its way
        self.again.setEnabled(True)
        if error:
            self.status.setText(f'{self.engine} · 已读出原文，没有翻译')
            self._set(self.note, error)
        else:
            self.translation_text = translation
            self.source_text = source
            self.status.setText(f'{self.engine} → {target_label(self.target)}')
            self._set(self.result, translation)
            if source:
                self._set(self.source, source)
            self.note.hide()
            self.copy_result.setEnabled(True)
        self._fit()

    # -- look and place ----------------------------------------------------------------------------

    def _set(self, label, text):
        label.setText(text)
        label.setVisible(bool(text))

    def _copy(self, text, what):
        if text:
            QGuiApplication.clipboard().setText(text)
            screen_pin_tool._hint(self.page, f'已复制{what}。')

    def _screen_area(self):
        screen = QGuiApplication.screenAt(self.pin.geometry().center()) or self.pin.screen()
        return screen.availableGeometry()

    def _fit(self):
        area = self._screen_area()
        width = max(_MIN_WIDTH, min(_MAX_WIDTH, self.pin.width(), area.width() - 16))
        self.setFixedWidth(width)
        inner = width - 14 - 10 - 6 - 10          # card margins, body right margin, room for a scroll bar
        shown = [label for label in (self.result, self.note, self.source) if not label.isHidden()]
        for label in shown:
            label.ensurePolished()               # the style sheet's font size, before measuring
        text_height = sum(label.heightForWidth(inner) for label in shown) + 8 * max(0, len(shown) - 1)
        chrome = 10 + 10 + 8 + 8 + self._head.sizeHint().height() + self._buttons.sizeHint().height() + 4
        self.setFixedHeight(min(chrome + max(22, text_height), max(160, int(area.height() * 0.55))))
        self.follow()

    def follow(self):
        """Stay under the pin; above it when there is no room below."""
        pin, area = self.pin.geometry(), self._screen_area()
        size = self.size() if self.testAttribute(Qt.WA_WState_Created) else QSize(self.width(), self.height())
        top = pin.bottom() + 7
        if top + size.height() > area.bottom() and pin.top() - 6 - size.height() >= area.top():
            top = pin.top() - 6 - size.height()
        left = max(area.left(), min(pin.left(), area.right() - size.width()))
        self.move(QPoint(left, top))

    def closeEvent(self, event):
        self.cancel.set()
        if getattr(self.pin, 'companion', None) is self:
            self.pin.companion = None
        super().closeEvent(event)


def translate_screen(page) -> bool:
    """框选屏幕并翻译: one frozen selection; the region is pinned and a translation card follows it."""
    started = screen_pin_tool.capture_screen(page, then=lambda pin: TranslationCard(page, pin).start(),
                                             title='框选屏幕翻译')
    if started:
        session = screen_pin_tool._session(page)
        reader = _reader(session)
        session.text_reader_idle.start()
        Thread(target=reader.warm, name='screen-text-warm', daemon=True).start()
    return started
