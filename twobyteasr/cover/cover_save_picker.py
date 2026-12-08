"""Image destination and overwrite confirmation owned by the cover editor."""
from __future__ import annotations

from pathlib import Path
from stat import S_ISDIR

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from ..design.app_events import listen, unlisten
from ..i18n import tr
from .cover_export_path import checked_export_path


class CoverSavePicker(QDialog):
    LIVE_OPEN = True
    SURFACE_MOTION = True
    _blocked_input = {QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
                      QEvent.Wheel, QEvent.ContextMenu, QEvent.KeyPress}
    _filtered_events = _blocked_input | {QEvent.Resize, QEvent.FocusIn, QEvent.Shortcut}

    def __init__(self, owner, job_type):
        super().__init__(owner)
        self.setWindowFlags(Qt.Widget)
        self.setObjectName('coverImageSavePicker')
        self.setAttribute(Qt.WA_StyledBackground)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAccessibleName(tr('导出封面图片'))
        self._job_type = job_type
        self._return_focus = None
        self._check = None
        self._browser = None
        self._confirmation = None
        self.path = None
        self.suffix = '.png'

        title = QLabel(tr('导出封面图片'))
        title.setObjectName('coverSectionTitle')
        fields = QFormLayout()
        self.name = QLineEdit()
        self.name.setObjectName('fileNameEdit')
        self.folder = QLineEdit()
        self.folder.setObjectName('exportDirectoryEdit')
        browse = QPushButton(tr('浏览…'))
        browse.clicked.connect(self._browse)
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.folder)
        layout.addWidget(browse)
        for caption, buddy, control in (
            ('文件名', self.name, self.name),
            ('保存位置', self.folder, row),
        ):
            label = QLabel(tr(caption))
            label.setBuddy(buddy)
            buddy.setAccessibleName(label.text())
            fields.addRow(label, control)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._validate)
        self.buttons.rejected.connect(self.reject)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.addWidget(title)
        outer.addLayout(fields)
        outer.addWidget(self.message)
        outer.addWidget(self.buttons)
        self.name.textChanged.connect(self._cancel_validation)
        self.folder.textChanged.connect(self._cancel_validation)
        self.name.returnPressed.connect(self._validate)
        self.folder.returnPressed.connect(self._validate)
        self._tab_order = (self.name, self.folder, browse,
                           self.buttons.button(QDialogButtonBox.Save),
                           self.buttons.button(QDialogButtonBox.Cancel))
        # Child widgets otherwise show automatically on their owner's first
        # show, before the user has requested a destination.
        self.hide()

    def refresh_theme(self, theme):
        self.setStyleSheet(
            f'QDialog#coverImageSavePicker {{ background: {theme.surface}; '
            f'border: 1px solid {theme.border_strong}; }}')

    def _position(self):
        owner = self.parentWidget()
        self.resize(min(550, owner.width() - 40), self.sizeHint().height())
        self.move(owner.width() - self.width() - 24, 96)

    def choose(self, target: Path):
        self._return_focus = self.parentWidget().focusWidget()
        self.suffix = target.suffix
        self.path = None
        self.name.setText(target.name)
        self.folder.setText(str(target.parent))
        self.message.hide()
        self._position()
        listen(self, self._filtered_events)
        self.raise_()
        self.show()
        self.name.setFocus(Qt.OtherFocusReason)
        self.name.setSelection(0, len(target.stem))

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in self._filtered_events:
            return False
        owner = self.parentWidget()
        if watched is owner and kind == QEvent.Resize:
            self._position()
        elif isinstance(watched, QWidget) and watched.window() is owner:
            inside = watched is self or self.isAncestorOf(watched)
            if kind == QEvent.KeyPress and inside and event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
                controls = [widget for widget in self._tab_order if widget.isEnabled() and widget.isVisible()]
                index = controls.index(watched) if watched in controls else -1
                step = -1 if event.key() == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier else 1
                if controls:
                    controls[(index + step) % len(controls)].setFocus(Qt.TabFocusReason)
                return True
            if not inside:
                if kind == QEvent.FocusIn:
                    QTimer.singleShot(0, self, self._keep_focus)
                elif kind in self._blocked_input:
                    return True
        elif kind == QEvent.Shortcut:
            parent = watched.parent()
            if isinstance(parent, QWidget) and parent.window() is owner and not self.isAncestorOf(parent):
                return True
        return False

    def _keep_focus(self):
        focus = QApplication.focusWidget()
        if self.isVisible() and self.parentWidget().isActiveWindow() and (focus is None or not self.isAncestorOf(focus)):
            self.name.setFocus(Qt.OtherFocusReason)

    def _browse(self):
        if self._browser is not None:
            return
        browser = QFileDialog(self)
        browser.setOption(QFileDialog.DontUseNativeDialog)
        browser.setOption(QFileDialog.DontUseCustomDirectoryIcons)
        browser.setFileMode(QFileDialog.Directory)
        browser.setDirectory(self.folder.text())
        self._browser = browser

        def finished(result):
            if self._browser is browser:
                self._browser = None
                if result == QDialog.Accepted and (paths := browser.selectedFiles()):
                    self.folder.setText(paths[0])
            browser.deleteLater()

        browser.finished.connect(finished)
        browser.open()

    def _status(self, text):
        self.message.setText(text)
        was_visible = self.message.isVisible()
        self.message.setVisible(bool(text))
        if self.isVisible() and was_visible != bool(text):
            self._position()

    def _cancel_validation(self):
        self._check = None
        self.buttons.button(QDialogButtonBox.Save).setEnabled(True)
        self._status('')

    def _validate(self):
        if self._check is not None or self._confirmation is not None:
            return
        try:
            path = checked_export_path(self.folder.text(), self.name.text(), self.suffix)
        except ValueError as exc:
            self._status(str(exc))
            return
        job = self._check = self._job_type(self)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(False)
        missing_folder = tr('保存位置不存在或无法访问。')
        existing_folder = tr('此文件名已用于一个文件夹。')

        def probe():
            if not path.parent.is_dir():
                raise OSError(missing_folder)
            try:
                info = path.stat()
            except FileNotFoundError:
                return False
            if S_ISDIR(info.st_mode):
                raise OSError(existing_folder)
            return True

        def retire():
            current = self._check is job and self.isVisible()
            if current:
                self._cancel_validation()
            job.deleteLater()
            return current

        def success(exists):
            if retire():
                self._confirm_overwrite(path) if exists else self._accepted_path(path)

        def failed(message):
            if retire():
                self._status(message)

        job.finished.connect(success, Qt.QueuedConnection)
        job.failed.connect(failed, Qt.QueuedConnection)
        job.start(probe)

    def _confirm_overwrite(self, path):
        # Rounded in-app question instead of a Windows message box (2026-12-06).
        from ..app.candy_message import CandyChoice, open_candy
        holder = {}

        def finished(value):
            box = holder.get('box')
            if self._confirmation is box:
                self._confirmation = None
                if value == 'overwrite':
                    self._accepted_path(path)

        holder['box'] = self._confirmation = open_candy(
            self, finished, title=tr('确认另存为'), heading=tr('目标位置已有同名文件。要覆盖吗？'),
            detail=path.name, icon='fa5s.copy', default='keep', cancel_value='keep',
            choices=[CandyChoice('overwrite', str(tr('覆盖')), str(tr('替换原来的文件')), 'drop', 'fa5s.exchange-alt'),
                     CandyChoice('keep', str(tr('不覆盖')), str(tr('换个名字再存')), 'back', 'fa5s.undo-alt')])

    def _accepted_path(self, path):
        self.path = path
        super().accept()

    def done(self, result):
        unlisten(self)
        self._cancel_validation()
        for attr in ('_browser', '_confirmation'):
            child = getattr(self, attr)
            if child is not None:
                setattr(self, attr, None)
                child.reject()
        previous, self._return_focus = self._return_focus, None
        super().done(result)
        if previous is not None and previous.isVisible() and previous.isEnabled():
            previous.setFocus(Qt.OtherFocusReason)
