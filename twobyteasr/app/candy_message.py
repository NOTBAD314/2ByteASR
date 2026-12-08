"""Rounded in-app questions and notices in the candy style (2026-12-06).

User (2026-12-06): the cover editor still opened plain Windows message boxes (yellow
exclamation mark, 「保存可编辑封面工程后关闭？」) while the rest of the app asks in the
rounded candy windows. ``SaveChangesDialog`` covers save / don't save / cancel; this is the
same look for everything else: a heading, a muted line, and one rounded tile per answer.

``ask_candy`` blocks like ``QMessageBox.question``; ``open_candy`` is window-modal and
calls back like ``QMessageBox.open``. Esc and the round ✕ give ``cancel_value``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from ..i18n import tr
from .candy_prompt import CandyPrompt


@dataclass(frozen=True)
class CandyChoice:
    value: str
    title: str
    note: str = ''
    tone: str = 'back'          # 'save' (accent) / 'drop' (soft red) / 'back' (plain)
    icon: str = 'fa5s.check'
    badge: str = ''


class CandyMessage(CandyPrompt):
    WIDTH = 480

    def __init__(self, parent, *, title: str, heading: str, detail: str = '',
                 choices: Sequence[CandyChoice], default: str = '', cancel_value: str = 'cancel',
                 icon: str = 'fa5s.info-circle', bunny_mood: str = ''):
        super().__init__(parent, object_name='candyMessage', title=str(title), icon=icon)
        from ..design.theme_manager import theme_definition, theme_key
        from ..projects.save_changes_dialog import _Tile
        t = theme_definition(theme_key())
        self.cancel_value = cancel_value
        self.choice = cancel_value
        self.body.setContentsMargins(18, 0, 18, 16)
        head = QHBoxLayout()
        head.setSpacing(12)
        mascot = self.bunny(56, bunny_mood)
        if mascot is not None:
            head.addWidget(mascot, 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(3)
        self._heading = self.label(str(heading), 'candyHeading', wrap=True)
        words.addWidget(self._heading)
        self._detail = None
        if detail:
            self._detail = self.label(str(detail), 'candyMuted', wrap=True)
            words.addWidget(self._detail)
        head.addLayout(words, 1)
        self.body.addLayout(head)
        self.body.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(10)
        colors = {'save': t.text_on_accent, 'drop': t.danger, 'back': t.text_secondary}
        self.tiles = {}
        for choice in choices:
            tile = _Tile(choice.tone, self.icon_label(choice.icon, colors.get(choice.tone, t.text_secondary), 18),
                         str(choice.title), str(choice.note), str(choice.badge))
            tile.setObjectName('candyTile')
            tile.clicked.connect(lambda _=False, value=choice.value: self._choose(value))
            row.addWidget(tile, 1)
            self.tiles[choice.value] = tile
        self.body.addLayout(row)
        focus = self.tiles.get(default) or next(iter(self.tiles.values()), None)
        if focus is not None:
            focus.setDefault(True)
            focus.setFocus()
        self.finish_layout()

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        for tile in self.tiles.values():
            tile.place_badge()

    def text(self) -> str:
        return self._heading.text()

    def informativeText(self) -> str:  # noqa: N802 - kept from QMessageBox
        return self._detail.text() if self._detail is not None else ''

    def _choose(self, value: str):
        self.choice = value
        if value == self.cancel_value:
            self.reject()
        else:
            self.accept()

    def reject(self):
        self.choice = self.cancel_value
        super().reject()


def ask_candy(parent, **options) -> str:
    """Blocking question; returns the chosen ``CandyChoice.value``."""
    dialog = CandyMessage(parent, **options)
    try:
        dialog.exec()
        return dialog.choice
    finally:
        dialog.deleteLater()


def open_candy(parent, on_done: Callable[[str], None], **options) -> CandyMessage:
    """Window-modal question that calls ``on_done(value)`` once, like ``QMessageBox.open``."""
    dialog = CandyMessage(parent, **options)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)

    def finished(_result):
        try:
            on_done(dialog.choice)
        finally:
            dialog.deleteLater()

    dialog.finished.connect(finished)
    dialog.open()
    return dialog


def inform_candy(parent, *, title: str, heading: str, detail: str = '', icon: str = 'fa5s.info-circle') -> None:
    """A notice with one 「知道了」 tile."""
    ask_candy(parent, title=title, heading=heading, detail=detail, icon=icon, cancel_value='ok',
              choices=[CandyChoice('ok', str(tr('知道了')), tone='save', icon='fa5s.check')], default='ok')


__all__ = ['CandyChoice', 'CandyMessage', 'ask_candy', 'inform_candy', 'open_candy']
