"""「知识库」window: list, create, edit and delete the Markdown profiles (2026-12-09)."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QInputDialog)

from ..i18n import tr
from . import knowledge_base as kb


class KnowledgeBaseDialog(QDialog):
    def __init__(self, parent=None, *, select_path: str = ''):
        super().__init__(parent)
        self.setObjectName('knowledgeBaseDialog')
        self.setWindowTitle(tr('知识库'))
        self.resize(980, 640)
        self._profile: kb.Profile | None = None
        self._loaded_text = ''
        layout = QVBoxLayout(self)
        intro = QLabel(tr('每份资料是一个 Markdown 文件，分「主播」「游戏或项目」「通用」三类。名字、别名或「match」里的词出现在'
                          '游戏名、所选词库、视频文件名或文件夹名里时，AI 校对和翻译会带上这份资料的摘要、名称和梗；'
                          '「通用」资料默认每次都带。'))
        intro.setWordWrap(True)
        intro.setObjectName('knowledgeIntro')
        layout.addWidget(intro)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        left = QVBoxLayout()
        body.addLayout(left, 1)
        self.list = QListWidget()
        self.list.setObjectName('knowledgeList')
        self.list.currentItemChanged.connect(self._picked)
        left.addWidget(self.list, 1)
        for kind in kb.KIND_ORDER:
            button = QPushButton(tr('新建「{kind}」资料…', kind=tr(kb.KINDS[kind])))
            button.clicked.connect(lambda _c=False, k=kind: self.new_profile(k))
            left.addWidget(button)
        self.delete_button = QPushButton(tr('删除这份资料'))
        self.delete_button.clicked.connect(self.delete_current)
        left.addWidget(self.delete_button)
        folder = QPushButton(tr('打开所在文件夹'))
        folder.clicked.connect(self.open_folder)
        left.addWidget(folder)
        right = QVBoxLayout()
        body.addLayout(right, 3)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setObjectName('knowledgeDetails')
        right.addWidget(self.details)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName('knowledgeEditor')
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.editor.textChanged.connect(self._edited)
        right.addWidget(self.editor, 1)
        row = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName('knowledgeStatus')
        row.addWidget(self.status, 1)
        self.save_button = QPushButton(tr('保存'))
        self.save_button.setObjectName('knowledgeSave')
        self.save_button.clicked.connect(self.save_current)
        row.addWidget(self.save_button)
        close = QPushButton(tr('关闭'))
        close.clicked.connect(self.close)
        row.addWidget(close)
        right.addLayout(row)
        self.reload(select_path)

    # ------------------------------------------------------------ list
    def reload(self, select_path: str = ''):
        self.list.blockSignals(True)
        self.list.clear()
        current = None
        for profile in kb.load_all():
            item = QListWidgetItem(f'{tr(kb.KINDS[profile.kind])} · {profile.name}')
            item.setData(Qt.ItemDataRole.UserRole, str(profile.path))
            self.list.addItem(item)
            if select_path and str(profile.path) == str(select_path):
                current = item
        self.list.blockSignals(False)
        if current is None and self.list.count():
            current = self.list.item(0)
        if current is not None:
            self.list.setCurrentItem(current)
        else:
            self._show(None)

    def _picked(self, item, previous):
        if previous is not None and not self._confirm_discard():
            self.list.blockSignals(True)
            self.list.setCurrentItem(previous)
            self.list.blockSignals(False)
            return
        self._show(kb.load(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None)

    def _show(self, profile):
        self._profile = profile
        self.editor.blockSignals(True)
        if profile is None:
            self._loaded_text = ''
            self.editor.setPlainText('')
            self.editor.setEnabled(False)
            self.details.setText(tr('还没有资料。先新建一份主播、游戏或项目资料。'))
        else:
            self._loaded_text = profile.path.read_text(encoding='utf-8', errors='replace').replace('\r\n', '\n')
            self.editor.setPlainText(self._loaded_text)
            self.editor.setEnabled(True)
            self._describe(profile)
        self.editor.blockSignals(False)
        self.save_button.setEnabled(False)
        self.delete_button.setEnabled(profile is not None)
        self.status.setText('')

    def _describe(self, profile):
        words = '、'.join(profile.keywords()) or tr('（无）')
        bind = tr('每次都带') if profile.always else tr('匹配词：{words}', words=words)
        self.details.setText(tr('{label} · 名称 {names} 条 · 梗 {memes} 条 · {bind}', label=profile.label,
                                names=len(profile.items(kb.NAMES)), memes=len(profile.items(kb.MEMES)), bind=bind))

    def _edited(self):
        self.save_button.setEnabled(self.editor.toPlainText() != self._loaded_text)

    def _confirm_discard(self) -> bool:
        if self._profile is None or self.editor.toPlainText() == self._loaded_text:
            return True
        answer = QMessageBox.question(self, tr('知识库'), tr('「{name}」改了还没保存，要保存吗？', name=self._profile.name),
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                      | QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            return self.save_current()
        return answer == QMessageBox.StandardButton.Discard

    # ------------------------------------------------------------ actions
    def new_profile(self, kind: str):
        if not self._confirm_discard():
            return
        name, ok = QInputDialog.getText(self, tr('新建资料'), tr('「{kind}」的名字：', kind=tr(kb.KINDS[kind])))
        if not ok or not name.strip():
            return
        profile = kb.create(kind, name.strip())
        self._loaded_text = self.editor.toPlainText()
        self.reload(str(profile.path))

    def save_current(self) -> bool:
        if self._profile is None:
            return True
        text = self.editor.toPlainText()
        profile = kb.save(self._profile, text if text.endswith('\n') else text + '\n')
        self._profile = profile
        self._loaded_text = profile.path.read_text(encoding='utf-8').replace('\r\n', '\n')
        self.save_button.setEnabled(False)
        self.status.setText(tr('已保存'))
        self._describe(profile)
        item = self.list.currentItem()
        if item is not None:
            item.setText(f'{tr(kb.KINDS[profile.kind])} · {profile.name}')
        return True

    def delete_current(self):
        if self._profile is None:
            return
        answer = QMessageBox.question(self, tr('删除资料'), tr('删除「{name}」？这个 Markdown 文件会被删除，不能撤销。',
                                                           name=self._profile.name))
        if answer != QMessageBox.StandardButton.Yes:
            return
        kb.delete(self._profile)
        self._loaded_text = self.editor.toPlainText()
        self._profile = None
        self.reload()

    def open_folder(self):
        folder = kb.root()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        if not self._confirm_discard():
            event.ignore()
            return
        super().closeEvent(event)


def open_knowledge_base(parent=None, *, select_path: str = '') -> KnowledgeBaseDialog:
    dialog = KnowledgeBaseDialog(parent, select_path=select_path)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.show()
    return dialog
