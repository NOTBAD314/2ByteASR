"""The checklist behind 「清理用不到的文件」 in storage management, and its summary (2026-12-10).

Draft A of the storage window (user, 2026-12-10): one cleanup button instead of three. It opens
this rounded window: the three kinds of leftovers in plain words, each with a tick (on only when
it has something), its size, one line saying what it is and 「看清单」 for the exact files.
「清掉这些文件」 deletes the ticked kinds, 取消 (the default) deletes nothing. After the deletion
one summary says what went and what stayed and why. Both are built on the candy windows' own
frame (``app/candy_prompt.CandyPrompt``) so they look like the app's other questions.
"""
from __future__ import annotations

from typing import Sequence

from PySide6.QtWidgets import QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton

from ..design.typography import emphasis_qss
from ..i18n import tr
from .storage_leftovers import DOWNLOADS, HISTORY, KINDS, Leftovers, Outcome, kept_lines, preview_lines, size_text

PROMPT_NAME = 'storageCleanupPrompt'


def kind_title(kind: str) -> str:
    if kind == DOWNLOADS:
        return tr('没下完、已经过期的下载')
    if kind == HISTORY:
        return tr('换掉的旧版本模型')
    return tr('不再用到的运行环境')


def _kind_note(item: Leftovers) -> str:
    if item.error:
        return tr('这一项没查完：{error}', error=item.error)
    if item.kind == DOWNLOADS:
        return tr('模型装好后留下的下载文件，和停了 {days} 天以上没接着下的下载。还在下的不会动。', days=item.resume_days)
    if item.kind == HISTORY:
        return tr('以前换下来的旧版本模型。只删登记过的模型文件，不认识的文件会留下。')
    return tr('更新后不再用到的旧运行环境。正在用的和上一个版本会留下。')


def _qss(t, name: str = PROMPT_NAME) -> str:
    from ..design.ui_theme import blend_hex
    root = f'QDialog#{name}'
    return emphasis_qss(f"""
{root} QFrame#cleanupKind {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 14px; }}
{root} QCheckBox#cleanupCheck {{ color: {t.text}; font-size: 15px; font-weight: 800; spacing: 9px; background: transparent; }}
{root} QCheckBox#cleanupCheck:disabled {{ color: {t.text_muted}; }}
{root} QCheckBox#cleanupCheck::indicator {{ width: 18px; height: 18px; border-radius: 7px; border: 2px solid {t.border_strong};
    background: {t.input_surface}; }}
{root} QCheckBox#cleanupCheck::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; }}
{root} QCheckBox#cleanupCheck::indicator:disabled {{ border-color: {t.border}; background: {t.panel}; }}
{root} QLabel#cleanupSize {{ color: {t.text}; font-size: 15px; font-weight: 800; }}
{root} QLabel#cleanupSize[empty="true"] {{ color: {t.text_muted}; font-weight: 500; font-size: 13px; }}
{root} QLabel#cleanupNote {{ color: {t.text_muted}; font-size: 13px; }}
{root} QPushButton#cleanupListButton {{ background: transparent; border: 0; color: {t.accent_text}; font-size: 13px;
    font-weight: 800; padding: 0 2px; min-height: 0; min-width: 0; }}
{root} QPushButton#cleanupListButton:hover {{ color: {blend_hex(t.accent_text, t.text, .35)}; }}
{root} QPlainTextEdit#cleanupList {{ background: {t.input_surface}; color: {t.text_secondary}; border: 1px solid {t.border};
    border-radius: 10px; padding: 4px 6px; font-size: 12px; }}
""")


class CandyListPrompt:
    """A CandyPrompt with this module's extra rules; built lazily (the app layer is imported at call time).
    Also the base of the uninstall questions and notices (``removal_prompts``)."""

    def __init__(self, parent, title: str, width: int, *, name: str = PROMPT_NAME, icon: str = 'fa5s.broom'):
        from ..app.candy_prompt import CandyPrompt
        from ..design.theme_manager import theme_definition, theme_key
        self.theme = theme_definition(theme_key())
        self.dialog = CandyPrompt(parent, object_name=name, title=title, icon=icon)
        self.dialog.WIDTH = width
        self.dialog.setStyleSheet(self.dialog.styleSheet() + _qss(self.theme, name))
        self.body = self.dialog.body

    def tile(self, tone: str, icon: str, title: str):
        from ..projects.save_changes_dialog import _Tile
        colors = {'save': self.theme.text_on_accent, 'back': self.theme.text_secondary, 'drop': self.theme.danger}
        return _Tile(tone, self.dialog.icon_label(icon, colors[tone], 20), title, '')

    def refit(self):
        """The candy windows fix their size to the content; a list opened or closed changes it."""
        self.dialog.finish_layout()

    def list_button(self, box: QPlainTextEdit, closed_text: str | None = None) -> QPushButton:
        """「看清单」 (or ``closed_text``): opens ``box`` and says 「收起清单」, closes it again, and refits."""
        closed = closed_text or tr('看清单')
        button = QPushButton(closed)
        button.setObjectName('cleanupListButton')
        # Real window 2026-12-10: clicked, a list button took the default from 取消 (Qt's auto-default).
        button.setAutoDefault(False)

        def toggle(_checked=False):
            opened = box.isHidden()
            box.setVisible(opened)
            button.setText(tr('收起清单') if opened else closed)
            self.refit()
        button.clicked.connect(toggle)
        return button


def listing_box(lines: list[str]) -> QPlainTextEdit:
    """The exact list behind 「看清单」, hidden until it is opened."""
    box = QPlainTextEdit()
    box.setObjectName('cleanupList')
    box.setReadOnly(True)
    box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    box.setPlainText('\n'.join(lines))
    from ..app.ui_zoom import set_size
    set_size(box, fixed_h=150)
    box.hide()
    return box


class CleanupChecklist:
    """The checklist window. ``result``: the ticked kinds after 「清掉这些文件」, else None."""

    WIDTH = 580

    def __init__(self, parent, leftovers: Sequence[Leftovers]):
        self.result: list[str] | None = None
        self._leftovers = {item.kind: item for item in leftovers}
        self._prompt = prompt = CandyListPrompt(parent, tr('清理用不到的文件'), self.WIDTH)
        self.dialog = prompt.dialog
        label = self.dialog.label
        self.heading = label('', 'candyHeading', wrap=True)
        prompt.body.addWidget(self.heading)
        prompt.body.addWidget(label(tr('勾上要清掉的。正在用的模型和运行环境不会动。'), 'candyMuted', wrap=True))
        prompt.body.addSpacing(4)
        self.checks, self.size_labels, self.notes, self.list_buttons, self.lists = {}, {}, {}, {}, {}
        for kind in KINDS:
            if kind in self._leftovers:
                prompt.body.addWidget(self._kind_card(self._leftovers[kind]))
        prompt.body.addSpacing(4)
        self.warning = label(tr('这些文件会直接删掉，不进回收站，删了就找不回来。'), 'candyError', wrap=True)
        prompt.body.addWidget(self.warning)
        prompt.body.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.confirm_button = prompt.tile('save', 'fa5s.broom', tr('清掉这些文件'))
        self.cancel_button = prompt.tile('back', 'fa5s.undo-alt', tr('取消'))
        row.addWidget(self.confirm_button, 1)
        row.addWidget(self.cancel_button, 1)
        prompt.body.addLayout(row)
        self.confirm_button.clicked.connect(self._confirm)
        self.cancel_button.clicked.connect(self.dialog.reject)
        # Deleting is never the default: Enter on the window is 取消.
        self.cancel_button.setDefault(True)
        self.cancel_button.setFocus()
        self._update()
        prompt.refit()

    def _kind_card(self, item: Leftovers) -> QFrame:
        card = QFrame()
        card.setObjectName('cleanupKind')
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 11, 14, 11)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(3)
        check = QCheckBox(kind_title(item.kind))
        check.setObjectName('cleanupCheck')
        check.setChecked(item.offered)
        check.setEnabled(item.offered)
        check.toggled.connect(lambda _on: self._update())
        size = QLabel(size_text(item.size_bytes) if item.offered else tr('没有'))
        size.setObjectName('cleanupSize')
        size.setProperty('empty', not item.offered)
        note = QLabel(_kind_note(item))
        note.setObjectName('cleanupNote')
        note.setWordWrap(True)
        note.setContentsMargins(27, 0, 0, 0)          # under the words, not under the tick
        lines = preview_lines(item)
        listing = listing_box(lines)
        button = self._prompt.list_button(listing)
        button.setVisible(bool(lines) and not item.error)
        grid.addWidget(check, 0, 0)
        grid.addWidget(size, 0, 1)
        grid.addWidget(note, 1, 0)
        grid.addWidget(button, 1, 1)
        grid.addWidget(listing, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        from PySide6.QtCore import Qt
        grid.setAlignment(size, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.setAlignment(button, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.checks[item.kind], self.size_labels[item.kind], self.notes[item.kind] = check, size, note
        self.list_buttons[item.kind], self.lists[item.kind] = button, listing
        return card

    def chosen(self) -> list[str]:
        return [kind for kind in KINDS if kind in self.checks and self.checks[kind].isEnabled()
                and self.checks[kind].isChecked()]

    def _update(self):
        chosen = self.chosen()
        if chosen:
            self.heading.setText(tr('可以腾出 {size}', size=size_text(sum(self._leftovers[k].size_bytes for k in chosen))))
        else:
            self.heading.setText(tr('没有勾选要清掉的文件'))
        self.confirm_button.setEnabled(bool(chosen))

    def _confirm(self):
        self.result = self.chosen()
        if self.result:
            self.dialog.accept()

    def exec(self) -> list[str] | None:
        self.dialog.exec()
        return self.result


def ask_cleanup(parent, leftovers: Sequence[Leftovers]) -> list[str] | None:
    """Blocking: the ticked kinds to delete, or None."""
    checklist = CleanupChecklist(parent, leftovers)
    try:
        return checklist.exec()
    finally:
        checklist.dialog.deleteLater()


class CleanupSummary:
    """What the cleanup removed per kind, and what stayed (the exact list behind 「看清单」)."""

    WIDTH = 560

    def __init__(self, parent, outcomes: Sequence[Outcome], error: str = ''):
        self._prompt = prompt = CandyListPrompt(parent, tr('清理用不到的文件'), self.WIDTH)
        self.dialog = prompt.dialog
        label = self.dialog.label
        clean = not error and all(item.clean for item in outcomes)
        stopped = bool(error) or any(item.error for item in outcomes)
        self.heading = label(tr('没有清理完') if stopped else (tr('清理完了') if clean else tr('清理完了，有些文件留下了')),
                             'candyHeading', wrap=True)
        prompt.body.addWidget(self.heading)
        if error:
            prompt.body.addWidget(label(tr('清理没有开始：{error}', error=error), 'candyMuted', wrap=True))
        details = []
        freed = 0
        for item in outcomes:
            title = kind_title(item.kind)
            if item.error:
                prompt.body.addWidget(label(tr('{title}：没有清理。{error}', title=title, error=item.error), 'candySub', wrap=True))
                continue
            prompt.body.addWidget(label(tr('{title}：删掉 {count} 个文件，腾出 {size}', title=title, count=item.removed,
                                           size=size_text(item.freed_bytes)), 'candySub', wrap=True))
            freed += item.freed_bytes
            stayed = []
            if item.retained:
                stayed.append(tr('{count} 个不认识或共用的文件没有动', count=len(item.retained)))
            if item.failures:
                stayed.append(tr('{count} 处没删掉', count=len(item.failures)))
            if item.skipped:
                stayed.append(tr('{count} 个下载留着没删', count=len(item.skipped)))
            if stayed:
                prompt.body.addWidget(label('· ' + '，'.join(str(part) for part in stayed), 'candyMuted', wrap=True))
                lines = kept_lines(item)
                details.extend([str(title), *(f'    {line}' for line in lines)])
        self.caveat = None
        if freed:
            # The sizes are the files' own; a file another model also uses frees nothing on the disk.
            self.caveat = label(tr('腾出的大小按文件算：如果有文件和别的模型共用，磁盘上实际多出来的空间会少一些。'),
                                'candyMuted', wrap=True)
            prompt.body.addWidget(self.caveat)
        self.details = listing_box(details)
        self.list_button = None
        if details:
            self.list_button = prompt.list_button(self.details, tr('看留下的清单'))
            prompt.body.addWidget(self.list_button)
        prompt.body.addWidget(self.details)
        prompt.body.addSpacing(6)
        self.ok_button = prompt.tile('save', 'fa5s.check', tr('知道了'))
        self.ok_button.clicked.connect(self.dialog.accept)
        self.ok_button.setDefault(True)
        prompt.body.addWidget(self.ok_button)
        prompt.refit()


def show_cleanup_summary(parent, outcomes: Sequence[Outcome], error: str = '') -> None:
    summary = CleanupSummary(parent, outcomes, error)
    try:
        summary.dialog.exec()
    finally:
        summary.dialog.deleteLater()


__all__ = ['CandyListPrompt', 'CleanupChecklist', 'CleanupSummary', 'PROMPT_NAME', 'ask_cleanup', 'kind_title',
           'listing_box', 'show_cleanup_summary']
