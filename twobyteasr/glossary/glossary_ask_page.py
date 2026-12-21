"""The words waiting for a nod, one at a time (2026-12-21, draft 甲「一个框」).

Three kinds wait: a word picked from captions the user corrected, a word in the library that spoils
normal speech, a reference word nobody confirmed. Each is one question with three answers. The page
only asks; ``GlossaryPageFlow`` writes.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from html import escape

from PySide6.QtCore import QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..design.page_paint import body_font
from ..design.home_colours import home_colours
from ..design.motion_tokens import PAGE_CROSSFADE, easing_curve
from ..design.ui_motion import reduced_motion
from ..i18n import bind_text, tr
from .glossary_plates import CARD_RADIUS, InkLabel, LinkButton, Plate, PlateButton, field_colour, px

CAPTION, ODD, REFERENCE = 'caption', 'odd', 'reference'
WIDTH = 460


@dataclass
class Question:
    """One word: what it is, what it was heard as, the caption it came from, the library it goes to."""

    key: str
    kind: str
    word: str
    heard: str = ''
    context: str = ''
    library_id: str = ''
    library: str = ''
    reason: str = ''
    data: object = field(default=None, repr=False)


class Progress(QWidget):
    """How far: a flat bar, the done part in the accent."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._shown = 0.0
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._move = QVariantAnimation(self)
        self._move.valueChanged.connect(self._show)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(WIDTH), px(10))

    def _show(self, value) -> None:
        self._shown = float(value)
        self.update()

    def set_part(self, part: float) -> None:
        self._move.stop()
        if reduced_motion() or not self.isVisible():
            self._show(part)
            return
        self._move.setDuration(PAGE_CROSSFADE.ms)
        self._move.setEasingCurve(easing_curve(PAGE_CROSSFADE))
        self._move.setStartValue(self._shown)
        self._move.setEndValue(float(part))
        self._move.start()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect, radius = QRectF(self.rect()), self.height() / 2
        painter.setBrush(QColor(home.calm.cell))
        painter.drawRoundedRect(rect, radius, radius)
        rect.setWidth(max(rect.height(), rect.width() * self._shown))
        painter.setBrush(QColor(home.main.face))
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class RichLine(QLabel):
    """Words with one of them marked; the marks follow the theme."""

    def __init__(self, size: float, *, heavy: bool = False, parent=None):
        super().__init__(parent)
        self.text_size, self.heavy, self._make = size, heavy, None
        self.setProperty("uiZoomOwnSize", True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setObjectName("glossaryRichLine")
        self.setProperty("big", heavy)          # its size under the style sheet (glossary_page_qss)
        self.apply_ui_zoom(1)

    def say(self, make) -> None:
        """``make(home)`` gives the words as rich text."""
        self._make = make
        self.refresh_theme_palette()

    def refresh_theme_palette(self) -> None:
        if self._make is not None:
            self.setText(f'<span style="color:{home_colours().ink}">{self._make(home_colours())}</span>')

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() in (event.Type.StyleChange, event.Type.PaletteChange) and self._make is not None:
            text = f'<span style="color:{home_colours().ink}">{self._make(home_colours())}</span>'
            if text != self.text():
                self.setText(text)

    def apply_ui_zoom(self, _factor) -> None:
        self.setFont(body_font(self.text_size, heavy=self.heavy))


def marked(text: str, part: str, home) -> str:
    """``text`` with ``part`` on the chosen colour."""
    before, found, after = text.partition(part) if part else (text, '', '')
    if not found:
        return escape(text)
    return (f'{escape(before)}<span style="background-color:{home.chosen.face};color:{home.chosen.ink};'
            f'font-weight:800">&nbsp;{escape(found)}&nbsp;</span>{escape(after)}')


class AskPage(Plate):
    """``ask(questions)`` starts; ``answered`` carries the question and yes / no / later."""

    back_requested = Signal()
    answered = Signal(object, str)
    all_wanted = Signal(object)             # the questions that are left
    edit_requested = Signal(object)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(CARD_RADIUS, parent=parent)
        self.questions: list[Question] = []
        self.at = 0
        rows = QVBoxLayout(self)
        rows.setContentsMargins(26, 20, 26, 22)
        rows.setSpacing(12)
        top = QHBoxLayout()
        self.back_button = PlateButton('回到词库', "fa5s.arrow-left")
        self.back_button.clicked.connect(lambda: self.back_requested.emit())
        self.all_button = PlateButton('剩下的全都要', "fa5s.check")
        self.all_button.clicked.connect(lambda: self.all_wanted.emit(self.questions[self.at:]))
        top.addWidget(self.back_button)
        top.addStretch(1)
        top.addWidget(self.all_button)
        rows.addLayout(top)
        rows.addStretch(1)
        rows.addWidget(self._progress(), 0, Qt.AlignmentFlag.AlignHCenter)
        rows.addSpacing(14)
        self.sentence_box = Plate(16, lambda home: (field_colour(home), home.calm.line))
        self.sentence_box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        inside = QVBoxLayout(self.sentence_box)
        inside.setContentsMargins(30, 16, 30, 16)
        self.sentence = RichLine(22)
        self.sentence.setWordWrap(False)
        inside.addWidget(self.sentence)
        rows.addWidget(self.sentence_box, 0, Qt.AlignmentFlag.AlignHCenter)
        rows.addSpacing(10)
        self.title = RichLine(30, heavy=True)
        rows.addWidget(self.title)
        self.note = InkLabel("", 15, lambda home: home.calm.soft)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit_link = LinkButton()
        bind_text(self.edit_link, '改一改')
        self.edit_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_link.clicked.connect(lambda: self.question and self.edit_requested.emit(self.question))
        under = QHBoxLayout()
        under.setSpacing(12)
        under.addStretch(1)
        self.note.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        under.addWidget(self.note)
        under.addWidget(self.edit_link)
        under.addStretch(1)
        rows.addLayout(under)
        rows.addSpacing(14)
        rows.addLayout(self._answers())
        rows.addSpacing(8)
        self.foot = InkLabel("", 15, lambda home: home.calm.soft)
        self.foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rows.addWidget(self.foot)
        rows.addStretch(2)

    def _progress(self) -> QWidget:
        host = QWidget()
        rows = QVBoxLayout(host)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(9)
        words = QHBoxLayout()
        self.place = InkLabel("", 17, heavy=True)
        self.total = InkLabel("", 15, lambda home: home.calm.soft)
        self.total.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        words.addWidget(self.place, 1)
        words.addWidget(self.total, 1)
        rows.addLayout(words)
        self.bar = Progress()
        rows.addWidget(self.bar)
        return host

    def _answers(self) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setSpacing(16)
        line.addStretch(1)
        self.yes_button = PlateButton('要，记住它', "fa5s.check", role="main", height=54, size=18, radius=17, depth=4,
                                      pad=26)
        self.no_button = PlateButton('不要', "fa5s.times", height=54, size=18, radius=17, depth=4, pad=26)
        self.later_button = PlateButton('下次再问', height=54, size=18, radius=17, depth=4, pad=26)
        for button, answer in ((self.yes_button, 'yes'), (self.no_button, 'no'), (self.later_button, 'later')):
            button.clicked.connect(lambda _checked=False, answer=answer: self._answer(answer))
            line.addWidget(button)
        line.addStretch(1)
        return line

    # -- asking
    @property
    def question(self) -> Question | None:
        return self.questions[self.at] if self.at < len(self.questions) else None

    def ask(self, questions: Sequence[Question]) -> None:
        self.questions, self.at = list(questions), 0
        self.show_question()

    def _answer(self, answer: str) -> None:
        question = self.question
        if question is None:
            return
        self.answered.emit(question, answer)

    def go_on(self) -> None:
        """The answer was taken: the next one, or done."""
        self.at += 1
        if self.question is None:
            self.finished.emit()
        else:
            self.show_question()

    def show_question(self) -> None:
        question = self.question
        if question is None:
            return
        bind_text(self.place, '第 {number} 个', number=self.at + 1)
        bind_text(self.total, '一共 {count} 个', count=len(self.questions))
        self.bar.set_part((self.at + 1) / len(self.questions))
        self.sentence_box.setVisible(bool(question.context))
        if question.context:
            self.sentence.say(lambda home: marked(question.context, question.heard or question.word, home))
        self.title.say(lambda home: _title(question, home))
        self._name_answers(question.kind)
        self.edit_link.setVisible(question.kind == CAPTION)
        bind_text(self.note, question.reason if question.kind == ODD else '记进《{library}》',
                  **({} if question.kind == ODD else {'library': question.library}))
        bind_text(self.foot, {CAPTION: '这几句是从你改过的字幕里挑出来的，点一下就换下一个。',
                              ODD: '太短或太常见的词，识别时可能把正常说的话也改掉。',
                              REFERENCE: '这是词库自带的参考词。记住了，识别时才会照它来改。'}[question.kind])
        self.yes_button.setFocus()          # Enter says yes

    def _name_answers(self, kind: str) -> None:
        bind_text(self.yes_button, '留着' if kind == ODD else '要，记住它')
        bind_text(self.no_button, '删掉它' if kind == ODD else '不要')


def _title(question: Question, home) -> str:
    word = f'<span style="color:{home.calm.link}">{escape(question.word)}</span>'
    if question.kind == ODD:
        return str(tr('「{word}」这个词还要留着吗？')).replace('{word}', word)
    if question.kind == REFERENCE:
        return str(tr('「{word}」也记住吗？')).replace('{word}', word)
    if not question.heard or question.heard == question.word:
        return str(tr('以后都写成「{word}」吗？')).replace('{word}', word)
    return (str(tr('以后听成「{heard}」，都改成「{word}」吗？'))
            .replace('{heard}', escape(question.heard)).replace('{word}', word))


__all__ = ['AskPage', 'CAPTION', 'ODD', 'Question', 'REFERENCE', 'RichLine', 'marked']
