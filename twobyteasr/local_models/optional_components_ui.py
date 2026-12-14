"""The 扩展组件 page of the model workshop (2026-12-10); storage management lists them itself.

Optional downloadable components (``optional_components``) get a tab after 在线 API only
while one of them can be downloaded. This module is loaded on the first click of that
tab, or by storage management when a component is installed; with nothing to offer the
workshop never imports it. Installing and removing run on threads, never on the GUI thread.
"""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QCoreApplication, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..design.ui_widgets import PillLabel
from ..i18n import bind_text, tr
from . import optional_components
from .optional_components import COMPONENT_IDS, ComponentError
from .storage_leftovers import size_text

_log = logging.getLogger(__name__)


def available_ids() -> list[str]:
    """Components whose status is not 'unavailable' (an entry with an archive), in ``COMPONENT_IDS`` order."""
    return list(optional_components.downloadable())


def _snapshot() -> list[tuple]:
    """(component, status, bytes) per downloadable component: the installed size once installed, else the download."""
    rows = []
    try:
        for key, item in optional_components.downloadable().items():
            state = optional_components.status(key)
            size = optional_components.installed_size(key) if state in ('ready', 'outdated') else item.archive.size
            rows.append((item, state, size))
    except Exception as exc:
        _log.warning('optional components are not offered: %s', exc)
        return []
    return rows


# ---------------------------------------------------------------- threads

# Running threads stay referenced here until they end, whoever started them: a QThread
# destroyed while it runs takes the whole program down.
_RUNNING: set = set()
_QUIT_HOOKED = False


def _keep_until_done(thread) -> None:
    global _QUIT_HOOKED
    _RUNNING.add(thread)
    app = QCoreApplication.instance()
    if app is not None and not _QUIT_HOOKED:
        app.aboutToQuit.connect(_stop_running)
        _QUIT_HOOKED = True


def _stop_running() -> None:
    """On quit: ask every install or removal to stop, then wait for it."""
    for thread in list(_RUNNING):
        thread.cancel()
    for thread in list(_RUNNING):
        thread.wait(15_000)


class _ComponentThread(QThread):
    finished_with = Signal(str)  # '' or ComponentError.code; the message is in .message

    def __init__(self, component_id: str, parent=None):
        super().__init__(parent)
        self.component_id = component_id
        self.message = ''
        self._cancelled = threading.Event()
        self.finished.connect(self._release)

    def cancel(self) -> None:
        self._cancelled.set()

    def start(self, *args):
        _keep_until_done(self)
        super().start(*args)

    def run(self):
        code = ''
        try:
            self._work()
        except ComponentError as exc:
            code, self.message = exc.code, str(exc)
        except ValueError as exc:  # the registry itself cannot be read
            code, self.message = 'unavailable', str(exc)
        except Exception as exc:  # reported like a file error, never raised into Qt
            _log.exception('optional component %s failed', self.component_id)
            code, self.message = 'io', str(exc)
        self.finished_with.emit(code)

    def _work(self):
        raise NotImplementedError

    def _release(self):
        self.wait(5_000)
        QTimer.singleShot(0, lambda: _RUNNING.discard(self))


class InstallThread(_ComponentThread):
    """``optional_components.install`` off the GUI thread; ``progress(done, total)`` in archive bytes.

    Leave ``parent`` empty for long installs: the module keeps the thread alive until it ends.
    """

    progress = Signal('qlonglong', 'qlonglong')  # ints; 64-bit so packs over 2 GB still report

    def __init__(self, component_id: str, parent=None):
        super().__init__(component_id, parent)
        self._reported = 0.0

    def _work(self):
        optional_components.install(self.component_id, progress=self._report, cancelled=self._cancelled.is_set)

    def _report(self, done, total):
        now = time.monotonic()
        if done < total and now - self._reported < .1:
            return
        self._reported = now
        self.progress.emit(int(done), int(total))


class _RemoveThread(_ComponentThread):
    def _work(self):
        optional_components.remove(self.component_id)


def confirm_removal(parent, title: str, size_bytes: int) -> bool:
    """The app's own question before a component's files are deleted."""
    from ..app.candy_message import CandyChoice, ask_candy
    answer = ask_candy(
        parent, title=tr('卸载扩展组件'), heading=tr('卸载「{title}」？', title=tr(title)),
        detail=tr('会删除它的全部文件（{size}），以后要用时可以再下载。', size=size_text(size_bytes)),
        icon='fa5s.trash-alt', default='cancel',
        choices=[CandyChoice('remove', str(tr('卸载')), tone='drop', icon='fa5s.trash-alt'),
                 CandyChoice('cancel', str(tr('取消')), tone='back', icon='fa5s.undo-alt')])
    return answer == 'remove'


def failure_text(code: str, *, removal: bool = False):
    """What the user is told for a failed install (or, with ``removal``, a failed uninstall) by
    ``ComponentError.code`` (also used by studio/puppet_entry and storage management). The error's own
    message is for the log only."""
    if removal:
        if code == 'io':
            return tr('文件正被使用或没有权限，关闭正在用它的窗口后再试')
        if code == 'busy':
            return tr('这个组件正在安装或卸载，请等它结束')
        return tr('这个组件现在不能卸载')
    if code == 'cancelled':
        return tr('已取消下载')
    if code == 'download_failed':
        return tr('没有下载完成，请检查网络后再试')
    if code == 'bad_archive':
        return tr('下载的文件有问题，请重新下载')
    if code == 'busy':
        return tr('这个组件正在安装或卸载，请等它结束')
    if code == 'io':
        return tr('读写文件失败，请检查磁盘空间和文件权限')
    return tr('这个组件现在不能下载')


def _restyle(widget, **properties) -> None:
    for name, value in properties.items():
        if name == 'objectName':
            widget.setObjectName(value)
        else:
            widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


# ---------------------------------------------------------------- the workshop page

class _ComponentCard(QFrame):
    """A model-list row for one component: title, use, version, size, state and one button."""

    changed = Signal()

    def __init__(self, component_id: str, parent=None):
        super().__init__(parent)
        self.component_id = component_id
        self.worker: _ComponentThread | None = None
        self.status = ''
        self._title = ''
        self._size = 0
        self.setObjectName('workshopModelCard')
        self.setProperty('selected', False)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(16)
        from .model_icons import component_tile_pixmap
        self.icon = QLabel(self)
        self.icon.setPixmap(component_tile_pixmap(component_id, 44, self.devicePixelRatioF()))
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(4)
        self.title_label = QLabel()
        self.title_label.setObjectName('workshopModelTitle')
        self.title_label.setWordWrap(True)
        text.addWidget(self.title_label)
        self.summary = QLabel()
        self.summary.setObjectName('workshopMuted')
        self.summary.setWordWrap(True)
        text.addWidget(self.summary)
        facts = QHBoxLayout()
        facts.setSpacing(5)
        self.state = PillLabel('', 'workshopStateBadge')
        self.version_label = PillLabel('', 'workshopSizeText')
        self.size_label = PillLabel('', 'workshopSizeText')
        for pill in (self.state, self.version_label, self.size_label):
            facts.addWidget(pill)
        facts.addStretch(1)
        text.addLayout(facts)
        self.progress = QProgressBar()
        self.progress.setObjectName('workshopDownloadActivityProgress')
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.hide()
        text.addWidget(self.progress)
        self.note = QLabel()
        self.note.setObjectName('workshopMuted')
        self.note.setWordWrap(True)
        self.note.hide()
        text.addWidget(self.note)
        row.addLayout(text, 1)
        actions = QVBoxLayout()
        actions.setSpacing(5)
        actions.addStretch(1)
        self.action = QPushButton()
        self.action.setObjectName('workshopAction')
        self.action.setMinimumWidth(82)
        self.action.clicked.connect(self._act)
        actions.addWidget(self.action)
        self.cancel_button = bind_text(QPushButton(), '取消')
        self.cancel_button.setObjectName('workshopSecondary')
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.hide()
        actions.addWidget(self.cancel_button)
        actions.addStretch(1)
        row.addLayout(actions)

    def show_status(self, item, status: str, size_bytes: int) -> None:
        self.status, self._title, self._size = status, item.title, size_bytes
        bind_text(self.title_label, item.title)
        bind_text(self.summary, item.summary)
        bind_text(self.version_label, '版本 {value0}', value0=item.version)
        self.size_label.setText(size_text(size_bytes))
        if status == 'ready':
            bind_text(self.state, '已就绪')
            bind_text(self.action, '卸载')
        elif status == 'outdated':
            bind_text(self.state, '需要更新')
            bind_text(self.action, '更新')
        elif status == 'partial':
            bind_text(self.state, '下载未完成')
            bind_text(self.action, '继续下载')
        else:
            bind_text(self.state, '未安装')
            bind_text(self.action, '下载')
        _restyle(self.state, tone='ready' if status == 'ready' else 'missing')
        name = 'workshopCardUninstall' if status == 'ready' else 'workshopAction'
        if self.action.objectName() != name:
            _restyle(self.action, objectName=name)

    def _act(self):
        if self.worker is not None:
            return
        if self.status == 'ready':
            if not confirm_removal(self.window(), self._title, self._size):
                return
            thread = _RemoveThread(self.component_id)
            self._busy(thread, downloading=False)
        else:
            thread = InstallThread(self.component_id)
            thread.progress.connect(self._progress)
            self._busy(thread, downloading=True)
        thread.finished_with.connect(self._finish)
        thread.start()

    def _busy(self, thread, *, downloading: bool):
        self.worker = thread
        self.note.hide()
        self.action.setEnabled(False)
        self.action.setVisible(not downloading)
        self.progress.setValue(0)
        self.progress.setVisible(downloading)
        self.cancel_button.setEnabled(True)
        self.cancel_button.setVisible(downloading)

    def _progress(self, done, total):
        self.progress.setValue(min(1000, int(done * 1000 / total)) if total > 0 else 0)

    def _cancel(self):
        if self.worker is not None:
            self.worker.cancel()
            self.cancel_button.setEnabled(False)

    def _finish(self, code: str):
        thread, self.worker = self.worker, None
        self.progress.hide()
        self.cancel_button.hide()
        self.action.show()
        self.action.setEnabled(True)
        if code:
            removal = isinstance(thread, _RemoveThread)
            log = _log.info if code == 'cancelled' else _log.warning
            log('optional component %s: %s ended with %s: %s', self.component_id,
                'removal' if removal else 'install', code, thread.message if thread is not None else '')
            bind_text(self.note, failure_text(code, removal=removal))
            self.note.setToolTip('')
            self.note.show()
        self.changed.emit()


class ComponentsPanel(QWidget):
    """One card per component whose status is not 'unavailable'."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('workshopComponentsPanel')
        self._cards: dict[str, _ComponentCard] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setObjectName('workshopComponentsScroll')
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName('workshopScrollHost')
        self._list = QVBoxLayout(host)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(8)
        self._empty = bind_text(QLabel(), '现在没有可以下载的扩展组件')
        self._empty.setObjectName('workshopMuted')
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setMinimumHeight(100)
        self._list.addWidget(self._empty)
        self._list.addStretch(1)
        scroll.setWidget(host)
        outer.addWidget(scroll)
        self.refresh()

    def card_ids(self) -> list[str]:
        return [key for key in COMPONENT_IDS if key in self._cards]

    def refresh(self) -> None:
        """Read the registry and each status once; a card whose install is running keeps its progress."""
        rows = _snapshot()
        wanted = {item.id for item, _status, _size in rows}
        for key, card in list(self._cards.items()):
            if key not in wanted and card.worker is None:
                self._list.removeWidget(card)
                card.deleteLater()
                del self._cards[key]
        for item, status, size in rows:
            card = self._cards.get(item.id)
            if card is None:
                card = _ComponentCard(item.id, self._list.parentWidget())
                card.changed.connect(self.refresh)
                order = COMPONENT_IDS.index
                self._list.insertWidget(sum(order(key) < order(item.id) for key in self._cards), card)
                self._cards[item.id] = card
            card.show_status(item, status, size)
        self._empty.setVisible(not self._cards)

    def refresh_if_shown(self) -> None:
        if self.isVisible():
            self.refresh()


# What acts on the hidden model list: hidden while the panel shows (with the detail column).
_MODEL_TOOLS = ('search', 'sort_filter_button', 'compact_details_button')


def _hide_model_tools(page) -> None:
    """Hide the search box, 排序与筛选, 模型详情 and the model detail column, remembering how they were.

    ``page._model_tools_hidden`` tells the workshop's resizeEvent to leave them alone meanwhile."""
    if page.__dict__.get('_model_tools_saved') is not None:
        return
    split, detail = page._responsive_split, page._responsive_detail
    docked = detail.parentWidget() is split               # not while 模型详情 has it in its own window
    page._model_tools_saved = dict(
        hidden={name: getattr(page, name).isHidden() for name in _MODEL_TOOLS},
        detail_hidden=detail.isHidden() if docked else None, sizes=split.sizes(),
        compact=getattr(page, '_detail_is_compact', None), search=page.search.text())
    page._model_tools_hidden = True
    page.sort_filter_popover.hide()
    for name in _MODEL_TOOLS:
        getattr(page, name).hide()
    if docked:
        detail.hide()
    # The search box was the strip's only stretching item: without one the other buttons widen into its room.
    strip = page.tool_strip.layout()
    strip.insertStretch(strip.indexOf(page.search) + 1, 1)
    page._model_tools_saved['spacer'] = strip.itemAt(strip.indexOf(page.search) + 1)


def _restore_model_tools(page) -> None:
    """Put back what ``_hide_model_tools`` hid, as it was: visibility, splitter sizes and the search text.
    When the window crossed the narrow-width line meanwhile, the detail column and 模型详情 follow the
    width now, as the workshop's resizeEvent would have set them."""
    saved = page.__dict__.pop('_model_tools_saved', None)
    page._model_tools_hidden = False
    if saved is None:
        return
    split, detail = page._responsive_split, page._responsive_detail
    page.tool_strip.layout().removeItem(saved['spacer'])
    if page.search.text() != saved['search']:
        page.search.setText(saved['search'])
    hidden = dict(saved['hidden'])
    compact = getattr(page, '_detail_is_compact', None)
    resized = compact != saved['compact']
    if resized:
        hidden['compact_details_button'] = not compact
    for name in _MODEL_TOOLS:
        getattr(page, name).setVisible(not hidden[name])
    if detail.parentWidget() is not split:
        return
    if resized:
        detail.setVisible(not compact)
    elif saved['detail_hidden'] is not None:
        detail.setVisible(not saved['detail_hidden'])
        split.setSizes(saved['sizes'])


def show_in_workshop(page) -> ComponentsPanel:
    """Put the components where the workshop's model list is; any speech tab brings the list back.

    ``page.browser_role`` stays as it was: the panel is not a role. While the panel shows, the tools that
    act on the model list and the model detail column are hidden; they come back as they were.
    """
    scroll = page._drag_scroll.scroll
    content = scroll.parentWidget()
    panel = page.__dict__.get('components_panel')
    built = panel is None
    if built:
        panel = ComponentsPanel(content)
        panel.hide()
        layout = content.layout()
        layout.insertWidget(layout.indexOf(scroll) + 1, panel, 1)
        page.components_panel = panel
        page.tab_group.buttonToggled.connect(lambda _button, checked: checked and _show_model_list(page))
        page.models_refreshed.connect(panel.refresh_if_shown)
    elif not panel.isHidden():
        page.components_tab.setChecked(True)  # a click on the checked tab unchecked it
        return panel
    group = page.tab_group
    group.setExclusive(False)  # an exclusive group cannot uncheck its checked button
    for button in group.buttons():
        button.setChecked(False)
    group.setExclusive(True)
    page.components_tab.setChecked(True)
    scroll.hide()
    _hide_model_tools(page)
    panel.show()
    if not built:
        panel.refresh()
    return panel


def _show_model_list(page) -> None:
    panel = page.__dict__.get('components_panel')
    if panel is None or panel.isHidden():
        return
    page.components_tab.setChecked(False)
    panel.hide()
    page._drag_scroll.scroll.show()
    _restore_model_tools(page)
