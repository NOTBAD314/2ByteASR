"""「用哪个翻译」: the AI text service, or Hy-MT3 on this computer (2026-12-20).

One card per choice. A downloaded one is chosen by clicking it; one that is not here yet has its
download button. The download belongs to the app, not to this window: closing the window lets it go
on, and what finished is in use from then on.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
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
    selection_changed = Signal()
    _told = Signal(int, str, object)
    _ended = Signal(str)

    def __init__(self):
        super().__init__()
        self.key = self.text = self.error = ''
        self.source = 'auto'
        self.notice = ''
        self.percent = 0
        self._values = {}
        self._stop = threading.Event()
        self._told.connect(self._tell)
        self._ended.connect(self._end)

    @property
    def running(self) -> bool:
        return bool(self.key)

    def start(self, key: str, *, choice='auto', archive=None, path=None) -> None:
        if self.running:
            return
        model = next((item for item in local.MODELS if item.key == key), None)
        total = max(1, local.missing_bytes(model) if model else local.ENGINE_BYTES)
        self.key, self.error, self.percent = key, '', 0
        self.text, self._values = '正在连接…', {}
        self._stop.clear()

        self.notice = ''
        stage = '引擎' if local.engine() is None or archive else '模型'

        def report(phase, done, source):
            nonlocal stage
            part, _, action = phase.partition(' · ')
            action = action or part
            words = {'connect': '连接', 'resume': '从断点续传', 'download': '下载', 'verify': '核对 SHA-256',
                     'retry': '连接中断，准备重试或切源', 'done': '已校验'}
            stage = f'{part} · {words.get(action, action)} · {source}'
            self._told.emit(min(99, int(100 * done / total)), '{step}　{done} / {size}',
                            dict(step=stage, done=size_words(done) if done else '0 MB', size=size_words(total)))

        def work():
            try:
                if archive is not None:
                    local.install(self, report, archive=archive)
                elif model is not None and choice != 'auto':
                    local.install(self, report, model, source=choice)
                else:
                    local.install(self, report, model)
                self.check()
                if path is not None:
                    local.activate_file(path)
                elif archive is None:
                    local.choose(key)
                self._ended.emit('')
            except CancelledError:
                self._ended.emit('已停止，已下载部分保留，可继续下载或换源' if not archive else '已停止导入，原文件未改动')
            except Exception as exc:  # noqa: BLE001
                from ..providers.provider_diagnostics import redact_diagnostics
                reason = str(redact_diagnostics(str(exc)))[:300] or type(exc).__name__
                self._ended.emit(f'{stage} 失败 · {reason}')
        threading.Thread(target=work, name='local-translation-download', daemon=True).start()
        self.changed.emit()

    def check(self) -> None:
        """Asked by the download about once a second."""
        if self._stop.is_set():
            raise CancelledError()

    def stop(self) -> None:
        self._stop.set()
        self.changed.emit()

    def words(self) -> str:
        return str(tr(self.text, **self._values)) if self.text else ''

    def _tell(self, percent, text, values):
        self.percent, self.text, self._values = percent, text, dict(values)
        self.changed.emit()

    def _end(self, error):
        self.notice = '' if error else ('引擎已就绪，请选择模型' if self.key == 'engine' else '本机翻译已就绪')
        self.key, self.error, self.text = '', error, ''
        self.changed.emit()
        if not error:
            self.selection_changed.emit()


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
        source_row = QHBoxLayout()
        label = QLabel()
        bind_text(label, '权重来源')
        source_row.addWidget(label)
        self.source = QComboBox()
        self.source.addItem(str(tr('自动测速')), 'auto')
        self.source.addItem(str(tr('中国大陆 · ModelScope')), 'ModelScope')
        self.source.addItem('Hugging Face', 'Hugging Face')
        self.source.addItem('hf-mirror', 'hf-mirror')
        self.source.setCurrentIndex(max(0, self.source.findData(self.job.source)))
        self.source.currentIndexChanged.connect(self._source_changed)
        source_row.addWidget(self.source, 1)
        self.import_engine = QPushButton()
        self.import_engine.setAutoDefault(False)
        bind_text(self.import_engine, '导入引擎 ZIP')
        self.import_engine.clicked.connect(self._import_engine)
        source_row.addWidget(self.import_engine)
        layout.addLayout(source_row)
        self.engine_note = self._note('')
        layout.addWidget(self.engine_note)
        for key in ORDER:
            model = self._model(key)
            card = self.cards[key] = _Card(model.title)
            card.get.clicked.connect(lambda _=False, key=key: self._download(key))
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
        self.setFixedWidth(570)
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
        self.source.setEnabled(not busy)
        self.source.setToolTip(str(tr('指定权重来源时只访问该权重站。自动测速会访问清单内的多个站点。')))
        installed = local.engine() is not None
        self.import_engine.setEnabled(not busy and not installed)
        if installed:
            bind_text(self.engine_note, '引擎 {version} 已安装 · 以上来源仅用于三个模型的 GGUF 权重', version=local.ENGINE)
        else:
            prefix = local.partial_bytes()
            bind_text(self.engine_note, '引擎 {version}（{size}）优先从 GitHub 下载，失败后自动换镜像并核对 SHA-256。'
                      '离线使用请点「导入引擎 ZIP」，选择未解压的 {name}，再选 GGUF 文件。{resume}',
                      version=local.ENGINE, size=size_words(local.ENGINE_BYTES), name=local.ENGINE_ARCHIVE,
                      resume=(' 引擎可续传：' + size_words(prefix)) if prefix else '')
            self.import_engine.setToolTip(f"{local.ENGINE_SOURCES[0]['url']}/{local.ENGINE_ARCHIVE}\n"
                                          f"SHA-256  {local.ENGINE_SHA256}")
        self.cards[''].show_state(chosen=not use, usable=True)
        for key in ORDER:
            model, card = self._model(key), self.cards[key]
            here = model.present and local.engine() is not None
            card.show_state(chosen=use == key and here, usable=here)
            bind_text(card.about, ABOUT[key], size=size_words(model.size))
            card.get.setVisible(not here)
            card.get.setEnabled(not busy)
            action = '安装引擎并使用' if model.present else '下载并使用'
            if not here and not model.present and not busy and (saved := local.partial_bytes(model)):
                action = '续传并使用'
                card.about.setText(card.about.text() + ' · ' + str(tr('已下载 {size}', size=size_words(saved))))
            bind_text(card.get, '准备中' if self.job.key == key else action)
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
            stopping = self.job._stop.is_set()
            if stopping:
                hint = tr('正在停止，请等待当前步骤结束…')
            elif self.job.key == 'engine':
                hint = tr('可以关掉这个窗口，导入会继续')
            else:
                hint = tr('可以关掉这个窗口，下载会继续')
            self.progress_text.setText(self.job.words() + '\n' + str(hint))
            self.stop_button.setEnabled(not stopping)
        self._say(self._said or self.job.error or self.job.notice)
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
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setVisible(bool(text) and not self.job.running)
        if text:
            self.message.setText(str(tr(text)))
            self.message.setProperty('tone', 'bad' if self._said or self.job.error else '')
            self.message.style().unpolish(self.message)
            self.message.style().polish(self.message)

    # -- what can be done ----------------------------------------------------------------------
    def _choose(self, key) -> None:
        self._said = self.job.error = self.job.notice = ''
        local.choose(key)
        self.job.selection_changed.emit()
        self.refresh()

    def _open_settings(self) -> None:
        self.wants_settings = True
        self.accept()

    def _stop(self) -> None:
        self.job.stop()

    def _source_changed(self, _index):
        self.job.source = self.source.currentData()
        self._said = ''
        self.refresh()

    def _download(self, key):
        self._said = ''
        self.job.start(key, choice=self.source.currentData())

    def _import_engine(self):
        path, _ = QFileDialog.getOpenFileName(
            self, str(tr('选择固定版本引擎包')), '', f'{local.ENGINE_ARCHIVE} ({local.ENGINE_ARCHIVE})')
        if path:
            self._said = ''
            self.job.start('engine', archive=path)

    def _pick_file(self) -> None:
        start = local.own_file()
        path, _kind = QFileDialog.getOpenFileName(self, str(tr('选择 Hy-MT 的 GGUF 文件')), str(start.parent if start else ''),
                                                  'GGUF (*.gguf)')
        if path:
            self.use_file(path)

    def use_file(self, path) -> None:
        self._said = self.job.error = self.job.notice = ''
        try:
            if local.engine() is None:
                local.validate_file(path)
                self.job.start('file', path=path)
            else:
                local.activate_file(path)
                self.job.selection_changed.emit()
        except (ValueError, OSError):
            self._said = '这个文件不是 Hy-MT 翻译模型。别的本地模型请在「AI 文字服务」里填它的接口地址。'
        self.refresh()

    def _delete(self, key) -> None:
        model = self._model(key)
        question = tr('删除 {name}？会空出 {size}，以后要用得重新下载。', name=model.title, size=size_words(model.size))
        if QMessageBox.question(self, str(tr('删除模型')), str(question)) == QMessageBox.StandardButton.Yes:
            try:
                local.remove(model)
                self.job.selection_changed.emit()
            except OSError as exc:
                self._said = str(exc)
            self.refresh()
