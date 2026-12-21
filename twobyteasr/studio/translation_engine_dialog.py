"""「用哪个翻译」: the AI text service, or Hy-MT3 on this computer (2026-12-20).

One card per choice. A downloaded one is chosen by clicking it; one that is not here yet has its
download button. The download belongs to the app, not to this window: closing the window lets it go
on, and what finished is in use from then on.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QRadioButton, QVBoxLayout, QWidget)

from ..design.typography import emphasized
from ..i18n import bind_text, tr
from ..local_models import local_translation as local
from ..recognition.service import CancelledError

ABOUT = {
    '7b': '{size} · 译文更自然，显存 8 GB 以上选它',
    '1.8b': '{size} · 小而快，没有独立显卡也能用',
    '7b-q8': '{size} · 和 7B 同一个模型，文件更精细，显存 12 GB 以上选它',
}
ORDER = ('7b', '1.8b', '7b-q8')


def size_words(size) -> str:
    return f'{size / 10 ** 9:.1f} GB' if size >= 10 ** 9 else f'{max(1, round(size / 10 ** 6))} MB'


@emphasized
def build_engine_qss(t) -> str:
    return f"""
QDialog#translationEngineDialog {{ background: {t.surface}; }}
QDialog#translationEngineDialog QLabel {{ background: transparent; }}
QLabel#engineGroup {{ color: {t.text}; font-size: 14px; font-weight: 800; }}
QLabel#engineNote, QLabel#engineAbout {{ color: {t.text_muted}; font-size: 12px; }}
QLabel#engineNote[tone="bad"] {{ color: {t.danger}; }}
QFrame#engineCard {{ background: {t.panel}; border: 2px solid {t.border}; border-radius: 18px; }}
QFrame#engineCard:hover {{ border-color: {t.border_strong}; }}
QFrame#engineCard[chosen="true"] {{ background: {t.accent_soft}; border-color: {t.accent}; }}
QRadioButton#engineName {{ background: transparent; color: {t.text}; font-size: 15px; font-weight: 800; spacing: 8px; }}
QPushButton#engineGet {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 16px;
    min-height: 32px; min-width: 0; padding: 0 16px; font-size: 13px; font-weight: 700; }}
QPushButton#engineGet:hover {{ background: {t.accent_hover}; }}
QPushButton#engineGet:disabled {{ background: {t.selected}; color: {t.disabled}; }}
QPushButton#engineOther {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border_strong}; border-radius: 16px;
    min-height: 30px; min-width: 0; padding: 0 14px; font-size: 12px; font-weight: 700; }}
QPushButton#engineOther:hover {{ border-color: {t.accent}; }}
QPushButton#engineOther:disabled {{ color: {t.disabled}; border-color: {t.border}; }}
QProgressBar#engineProgress {{ background: {t.selected}; border: 0; border-radius: 5px; min-height: 10px; max-height: 10px; }}
QProgressBar#engineProgress::chunk {{ background: {t.accent}; border-radius: 5px; }}
"""


class _Job(QObject):
    """The one download of this app; it outlives the window that started it."""
    changed = Signal()
    _told = Signal(int, str, object)
    _ended = Signal(str)

    def __init__(self):
        super().__init__()
        self.key = self.text = self.error = ''
        self.percent = 0
        self._values = {}
        self._stop = threading.Event()
        self._told.connect(self._tell)
        self._ended.connect(self._end)

    @property
    def running(self) -> bool:
        return bool(self.key)

    def start(self, key: str) -> None:
        if self.running:
            return
        model = next((item for item in local.MODELS if item.key == key), None)
        total = max(1, local.missing_bytes(model) if model else local.ENGINE_BYTES)
        self.key, self.error, self.percent = key, '', 0
        self.text, self._values = '正在连接…', {}
        self._stop.clear()

        def report(phase, done, source):
            if phase == 'verify':
                self._told.emit(99, '正在核对文件…', {})
            else:
                self._told.emit(min(99, int(100 * done / total)), '正在下载：{done} / {size} · {host}',
                                dict(done=size_words(done), size=size_words(total), host=source))

        def work():
            try:
                local.install(self, report, model)
                local.choose(key)
                self._ended.emit('')
            except CancelledError:
                self._ended.emit('已停止，再点一次会从这里继续')
            except Exception as exc:  # noqa: BLE001 - shown in the window
                from ..providers.provider_diagnostics import redact_diagnostics
                self._ended.emit(str(redact_diagnostics(str(exc)))[:300] or type(exc).__name__)
        threading.Thread(target=work, name='local-translation-download', daemon=True).start()
        self.changed.emit()

    def check(self) -> None:
        """Asked by the download about once a second."""
        if self._stop.is_set():
            raise CancelledError()

    def stop(self) -> None:
        self._stop.set()

    def words(self) -> str:
        return str(tr(self.text, **self._values)) if self.text else ''

    def _tell(self, percent, text, values):
        self.percent, self.text, self._values = percent, text, dict(values)
        self.changed.emit()

    def _end(self, error):
        self.key, self.error, self.text = '', error, ''
        self.changed.emit()


_job: _Job | None = None


def download_job() -> _Job:
    global _job
    if _job is None:
        _job = _Job()
        _job.moveToThread(QApplication.instance().thread())
    return _job


class _Card(QFrame):
    picked = Signal()

    def __init__(self, title: str):
        super().__init__()
        self.setObjectName('engineCard')
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 14, 12)
        row.setSpacing(8)
        words = QVBoxLayout()
        words.setSpacing(3)
        self.name = QRadioButton()
        self.name.setObjectName('engineName')
        self.name.setAutoExclusive(False)
        bind_text(self.name, title)
        self.name.clicked.connect(self._clicked)
        self.about = QLabel()
        self.about.setObjectName('engineAbout')
        self.about.setWordWrap(True)
        words.addWidget(self.name)
        words.addWidget(self.about)
        row.addLayout(words, 1)
        self.other = QPushButton()
        self.other.setObjectName('engineOther')
        self.get = QPushButton()
        self.get.setObjectName('engineGet')
        for button in (self.other, self.get):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoDefault(False)
            button.hide()
            row.addWidget(button)

    def _clicked(self):
        self.name.setChecked(self.property('chosen') == 'true')      # shown again from what was saved
        self.picked.emit()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.name.isEnabled() and self.rect().contains(event.position().toPoint()):
            self.picked.emit()
        super().mouseReleaseEvent(event)

    def show_state(self, *, chosen: bool, usable: bool) -> None:
        self.name.setEnabled(usable)
        self.name.setChecked(chosen)
        self.setCursor(Qt.CursorShape.PointingHandCursor if usable and not chosen else Qt.CursorShape.ArrowCursor)
        if self.property('chosen') != str(chosen).lower():
            self.setProperty('chosen', str(chosen).lower())
            self.style().unpolish(self)
            self.style().polish(self)


class TranslationEngineDialog(QDialog):
    """``wants_settings`` is True when the AI text service's own settings were asked for."""

    def __init__(self, parent=None, *, service='', service_ready=True) -> None:
        super().__init__(parent)
        self.wants_settings = False
        self.setObjectName('translationEngineDialog')
        bind_text(self, '用哪个翻译', property='windowTitle')
        from ..design.studio_theme import _active_theme, apply_secondary_surface_theme, build_secondary_surface_qss
        apply_secondary_surface_theme(self)
        theme = _active_theme(None)
        self.setStyleSheet(build_secondary_surface_qss(theme) + build_engine_qss(theme))
        self.job = download_job()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(10)

        self.cards = {'': _Card('AI 文字服务')}
        ai = self.cards['']
        if service_ready:
            bind_text(ai.about, '{name} · 可能产生费用', name=service)
            bind_text(ai.other, '更换')
        else:
            bind_text(ai.about, '{name} 还没填 API Key' if service else '还没有配置 AI 文字服务', **({'name': service} if service else {}))
            bind_text(ai.other, '去填写')
        ai.other.show()
        ai.other.clicked.connect(self._open_settings)
        layout.addWidget(ai)

        group = QLabel()
        group.setObjectName('engineGroup')
        bind_text(group, '在这台电脑上翻译')
        note = self._note('不花钱，字幕不离开电脑。只管翻译；校对和断句照旧用 AI 文字服务。')
        layout.addSpacing(4)
        layout.addWidget(group)
        layout.addWidget(note)
        for key in ORDER:
            model = self._model(key)
            card = self.cards[key] = _Card(model.title)
            card.get.clicked.connect(lambda _=False, key=key: self.job.start(key))
            card.other.clicked.connect(lambda _=False, key=key: self._delete(key))
            layout.addWidget(card)
        own = self.cards['file'] = _Card('用我自己的文件')
        own.other.clicked.connect(self._pick_file)
        own.other.show()
        layout.addWidget(own)
        for key, card in self.cards.items():
            card.picked.connect(lambda key=key: self._choose(key))

        self.progress_row = QWidget()
        row = QHBoxLayout(self.progress_row)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(5)
        self.progress = QProgressBar()
        self.progress.setObjectName('engineProgress')
        self.progress.setTextVisible(False)
        self.progress_text = self._note('')
        words.addWidget(self.progress)
        words.addWidget(self.progress_text)
        row.addLayout(words, 1)
        self.stop_button = QPushButton()
        self.stop_button.setObjectName('engineOther')
        self.stop_button.setAutoDefault(False)
        bind_text(self.stop_button, '停止')
        self.stop_button.clicked.connect(self._stop)
        row.addWidget(self.stop_button)
        layout.addWidget(self.progress_row)
        self.message = self._note('')
        layout.addWidget(self.message)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.done_button = QPushButton()
        self.done_button.setObjectName('engineGet')
        self.done_button.setDefault(True)
        bind_text(self.done_button, '完成')
        self.done_button.clicked.connect(self.accept)
        foot.addWidget(self.done_button)
        layout.addLayout(foot)
        self.setFixedWidth(520)
        self._said = ''
        self.job.changed.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _note(text) -> QLabel:
        label = QLabel()
        label.setObjectName('engineNote')
        label.setWordWrap(True)
        if text:
            bind_text(label, text)
        return label

    @staticmethod
    def _model(key):
        return next(model for model in local.MODELS if model.key == key)

    # -- what the window shows -----------------------------------------------------------------
    def refresh(self) -> None:
        use, busy = local.selected(), self.job.running
        self.cards[''].show_state(chosen=not use, usable=True)
        for key in ORDER:
            model, card = self._model(key), self.cards[key]
            here = model.present and local.engine() is not None
            card.show_state(chosen=use == key and here, usable=here)
            bind_text(card.about, ABOUT[key], size=size_words(model.size))
            card.get.setVisible(not here)
            card.get.setEnabled(not busy)
            bind_text(card.get, '正在下载' if self.job.key == key else '下载并使用')
            card.other.setVisible(model.present)
            card.other.setEnabled(not busy)
            bind_text(card.other, '删除')
        own, path = self.cards['file'], local.own_file()
        usable = path is not None and path.is_file() and local.engine() is not None
        own.show_state(chosen=use == 'file' and usable, usable=usable)
        if path is None:
            bind_text(own.about, '已经有 Hy-MT 的 GGUF 文件？选它就不用再下载')
        else:
            bind_text(own.about, '{name}' if path.is_file() else '找不到 {name}，请重新选择', name=path.name)
        own.about.setToolTip(str(path or ''))
        bind_text(own.other, '选择文件' if path is None else '换一个')
        own.other.setEnabled(not busy)
        self.progress_row.setVisible(busy)
        if busy:
            self.progress.setValue(self.job.percent)
            self.progress_text.setText(self.job.words() + '\n' + str(tr('可以关掉这个窗口，下载会继续')))
            self.stop_button.setEnabled(not self.job._stop.is_set())
        self._say(self._said or self.job.error)
        self._fit()

    def _fit(self) -> None:
        """As tall as the wrapped texts need at this width; adjustSize() squeezes them."""
        for card in self.cards.values():
            card.layout().activate()
        self.layout().activate()
        self.setFixedHeight(self.layout().totalHeightForWidth(self.width()))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._fit()                              # the fonts and the title row are known only now

    def _say(self, text) -> None:
        self.message.setVisible(bool(text) and not self.job.running)
        if text:
            self.message.setText(str(tr(text)))
            self.message.setProperty('tone', 'bad')
            self.message.style().unpolish(self.message)
            self.message.style().polish(self.message)

    # -- what can be done ----------------------------------------------------------------------
    def _choose(self, key) -> None:
        self._said = self.job.error = ''
        local.choose(key)
        self.refresh()

    def _open_settings(self) -> None:
        self.wants_settings = True
        self.accept()

    def _stop(self) -> None:
        self.job.stop()
        self.stop_button.setEnabled(False)

    def _pick_file(self) -> None:
        start = local.own_file()
        path, _kind = QFileDialog.getOpenFileName(self, str(tr('选择 Hy-MT 的 GGUF 文件')), str(start.parent if start else ''),
                                                  'GGUF (*.gguf)')
        if path:
            self.use_file(path)

    def use_file(self, path) -> None:
        self._said = self.job.error = ''
        try:
            local.remember_file(path)
        except ValueError:
            self._said = '这个文件不是 Hy-MT 翻译模型。别的本地模型请在「AI 文字服务」里填它的接口地址。'
        else:
            if local.engine() is None:
                self.job.start('file')           # the program that runs it, about 31 MB
            else:
                local.choose('file')
        self.refresh()

    def _delete(self, key) -> None:
        model = self._model(key)
        question = tr('删除 {name}？会空出 {size}，以后要用得重新下载。', name=model.title, size=size_words(model.size))
        if QMessageBox.question(self, str(tr('删除模型')), str(question)) == QMessageBox.StandardButton.Yes:
            try:
                local.remove(model)
            except OSError as exc:
                self._said = str(exc)
            self.refresh()
