"""What 问问兔白's page shows before anything was asked: four questions, each with a picture (2026-12-21).

Her words alone left people wondering what to ask. The pictures are made from the open project where there is one,
and most of the questions she answers by herself, so they work without a text AI too.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QWidget

from ..design.chat_colours import ChatColours, chat_colours
from ..design.home_colours import mix
from ..design.plate_paint import draw_glyph, paint_focus
from ..design.ui_theme import contrast_ratio
from ..design.ui_widgets import AnimatedButton
from ..i18n import tr
from . import bunny_draw_data, bunny_persona
from .home_paint import body_font
from .ui_zoom import px


@dataclass(frozen=True)
class Question:
    words: str
    art: str                                         # which picture: a method ``_<art>`` of AskCard
    facts: dict = field(default_factory=dict)        # what the picture shows
    answer: Callable | None = None                   # () -> (BunnyReply, fragment); None: she is asked like any question


def _reply(*lines, card=None, detail=(), suggest=()) -> bunny_persona.BunnyReply:
    return bunny_persona.BunnyReply(lines=[str(tr(line)) for line in lines], mood='happy', card=card, detail=list(detail),
                                    suggest=tuple(str(tr(words)) for words in suggest))


def cut_fragment() -> str:
    """The little game about where a subtitle should break (``assets/bunny-draw/cut.html``)."""
    from ..runtime_paths import detect_install_root
    return (detect_install_root() / 'assets' / 'bunny-draw' / 'cut.html').read_text(encoding='utf-8')


def questions(data: dict, settings: dict | None = None) -> list[Question]:
    """``data``: ``bunny_draw_data.project_data`` of the open project, or its ``EMPTY``."""
    return _about_the_project(data, settings) if data['seconds'] else _about_the_app(settings)


def _about_the_project(data, settings) -> list[Question]:
    if data['issues']:
        parts = bunny_draw_data.card_from({'kind': 'map'}, data)['parts']
        first = Question('拿不准的，先看哪里？', 'bars', dict(values=tuple(len(part) for part in parts)), lambda: (
            _reply('最高的那根，先看那里。', '点一根柱子，看那一段是哪几句；点时间就跳过去。', card={'kind': 'map', 'title': str(tr('要看的地方'))},
                   suggest=('带我看第一处', '哪些能直接帮我改好？')), ''))
    else:
        first = Question('这部片子说了多少话？', 'number', dict(value=f'{data["cue_count"]}', unit=str(tr('条'))), lambda: (
            _reply('都数好了。', card={'kind': 'numbers'}, suggest=('谁说得最多？', '帮我检查字幕')), ''))
    size = bunny_draw_data.card_from({'kind': 'size'}, data)
    big = (size['mbps'] + size['audio']) * data['seconds'] * 125000 if size else 0
    value, unit = (f'{big / 1e9:.1f}', 'GB') if big >= 1e9 else (f'{max(1, round(big / 1e6))}', 'MB')
    return [first, _models(settings),
            Question('字幕看不清，帮我换一个', 'caption', {}, lambda: (
                _reply('挑一个看得清的。', '左边是暗画面，右边是亮画面，两边都读得出来才算数。', card={'kind': 'style'},
                       suggest=('字再大一点', '给每个人不同的颜色')), '')),
            Question('导出来会有多大？', 'number', dict(value=value, unit=unit), lambda: (
                _reply('拖一下就知道大概多大。', '按整部片子的长度算；画面越花，要的码率越高。', card={'kind': 'size'},
                       suggest=('发到网上用多大的码率？', '怎么只导出一段？')), ''))]


def _about_the_app(settings) -> list[Question]:
    return [
        Question('第一次用，先做什么？', 'steps', {}, lambda: (
            _reply('三步就有字幕。', '识别完会留在「识别记录」里，随时能再打开。', card={'kind': 'steps', 'items': [
                {'text': str(tr('把视频拖到首页')), 'note': str(tr('一次放好几个也行'))},
                {'text': str(tr('在「推荐搭配」点一套模型')), 'note': str(tr('没下载过的，会先帮你下载'))},
                {'text': str(tr('按「开始生成字幕」')), 'note': str(tr('做完就能在字幕工作台里改'))}]},
                suggest=('我该下载哪个模型？', '我的电脑能用本机识别吗？')), '')),
        _models(settings),
        Question('字幕怎么断才好读？', 'cut', {}, lambda: (
            _reply('别听我讲，你自己断断看。', '断在一句意思说完的地方，读起来最省力。',
                   suggest=('一行放几个字合适？', '断句能自动做吗？')), cut_fragment())),
        Question('打开最近一次识别结果', 'recent')]


def _models(settings) -> Question:
    from . import bunny_pairings
    code, name = bunny_pairings.spoken('', settings)
    words = f'{name}视频，用哪套模型？' if code != 'auto' else '识别用哪套模型？'         # what ``short_answer`` reads
    shown = str(tr('{name}视频，用哪套模型？', name=tr(name))) if code != 'auto' else words

    def answer():
        combos = bunny_pairings.combos(code if code != 'auto' else 'zh')
        local = next((combo for combo in combos if not bunny_pairings.PRIMARIES[combo.primary].services), None)
        cloud = next((combo for combo in combos if bunny_pairings.PRIMARIES[combo.primary].services), None)
        if local is None or cloud is None:
            lines, rows = bunny_pairings.short_answer(words, settings)
            return bunny_persona.BunnyReply(lines=lines, detail=rows, mood='happy'), ''

        def model(names, key):
            return names[key].name.split('（')[0]
        items = [dict(title=title, best=combo is combos[0], badge=str(tr('先试这套')) if combo is combos[0] else '', rows=[
            dict(name=model(bunny_pairings.PRIMARIES, combo.primary), note=str(tr('听出文字'))),
            dict(name=model(bunny_pairings.TIMELINES, combo.timeline), note=str(tr('量准时间')))])
            for title, combo in ((str(tr('全在自己电脑上')), local), (str(tr('云端帮忙听')), cloud))]
        return bunny_persona.BunnyReply(
            lines=[str(tr('先试 **{model}** 这一套。', model=model(bunny_pairings.PRIMARIES, combos[0].primary))),
                   str(tr('左边不用上网，要有 NVIDIA 显卡；右边不挑电脑，会用掉一点额度。'))],
            mood='happy', card={'kind': 'compare', 'items': items},
            suggest=tuple(str(tr(one)) for one in ('日语视频呢？', '英语视频呢？') if not name or name not in one)), ''
    return Question(shown, 'logos', dict(names=('openmoss', 'qwen', 'firered')), answer)


@lru_cache(maxsize=8)
def _logo(name: str) -> QPixmap:
    from ..runtime_paths import detect_install_root
    return QPixmap(str(detect_install_root() / 'assets' / 'model_logos' / f'{name}.png'))


class AskCard(AnimatedButton):
    """One question: its picture above, its words below, a side one can press."""

    def __init__(self, question: Question, first: bool, parent=None):
        super().__init__(str(tr(question.words)), parent)
        self.question, self.first = question, first
        self.setAccessibleName(self.text())
        self.setProperty('uiZoomOwnSize', True)
        self.setProperty('flexibleWidth', True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(180), px(118))              # they grow with the page; what they need at least is this

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(130), px(118))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        colours = chat_colours()
        face, side, ink = ((colours.rose.face, colours.rose.side, colours.rose.ink) if self.first
                           else (colours.cell, colours.cell_side, colours.ink))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect, radius = QRectF(self.rect()).adjusted(0, 0, 0, -px(5)), px(20)
        painter.setBrush(QColor(side))
        painter.drawRoundedRect(rect.translated(0, px(5)), radius, radius)
        rect.translate(0, px(4) if self.isDown() else 0)
        painter.setBrush(QColor(mix(face, '#ffffff', 0.12) if self.underMouse() and not self.isDown() else face))
        painter.drawRoundedRect(rect, radius, radius)
        if self.hasFocus():
            paint_focus(painter, rect, ink, radius, px(3))
        font = body_font(16, heavy=True)
        inner = rect.adjusted(px(16), px(16), -px(16), -px(14))
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap
        words = QFontMetricsF(font).boundingRect(inner, flags, self.text())
        painter.save()
        art = QRectF(inner.left(), inner.top(), inner.width(), max(1.0, words.top() - px(12) - inner.top()))
        getattr(self, f'_{self.question.art}')(painter, art, colours, face, ink)
        painter.restore()
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(inner, flags, self.text())
        painter.end()

    # -- the pictures; ``at`` is the place above the words
    @staticmethod
    def _loud(colours: ChatColours, face: str, ink: str) -> str:
        return colours.hot if contrast_ratio(colours.hot, face) >= 1.7 else ink

    def _bars(self, painter, at, colours, face, ink):
        values = self.question.facts['values']
        most, gap, painter_pen = max(values) or 1, px(4), Qt.PenStyle.NoPen
        wide = (at.width() - gap * (len(values) - 1)) / len(values)
        painter.setPen(painter_pen)
        for index, value in enumerate(values):
            high = max(px(5), at.height() * value / most)
            painter.setBrush(QColor(self._loud(colours, face, ink) if index == values.index(most) else mix(face, ink, 0.24)))
            left = at.left() + index * (wide + gap)
            painter.drawRoundedRect(QRectF(left, at.bottom() - high, wide, high), min(px(5), wide / 2), min(px(5), wide / 2))

    def _number(self, painter, at, colours, face, ink):
        value, unit = self.question.facts['value'], self.question.facts['unit']
        size = 44.0
        while size > 22 and QFontMetricsF(body_font(size, heavy=True)).horizontalAdvance(value) > at.width() - px(46):
            size -= 2
        metrics = QFontMetricsF(body_font(size, heavy=True))
        base = at.bottom() - px(4)
        painter.setPen(QColor(ink))
        painter.setFont(body_font(size, heavy=True))
        painter.drawText(QPointF(at.left(), base), value)
        painter.setFont(body_font(19, heavy=True))
        painter.drawText(QPointF(at.left() + metrics.horizontalAdvance(value) + px(6), base), str(tr(unit)))

    def _logos(self, painter, at, colours, face, ink):
        names = self.question.facts['names']
        gap = px(9)
        side = min(px(54), at.height(), (at.width() - gap * (len(names) - 1)) / len(names))
        top = at.bottom() - side
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for index, name in enumerate(names):
            tile = QRectF(at.left() + index * (side + gap), top, side, side)
            painter.setBrush(QColor('#ffffff'))
            painter.drawRoundedRect(tile, px(13), px(13))
            logo = _logo(name)
            if logo.isNull():
                continue
            room = side * 0.68
            scale = room / max(logo.width(), logo.height())
            place = QRectF(0, 0, logo.width() * scale, logo.height() * scale)
            place.moveCenter(tile.center())
            painter.drawPixmap(place, logo, QRectF(logo.rect()))

    def _caption(self, painter, at, colours, face, ink):
        path = QPainterPath()
        path.addRoundedRect(at, px(12), px(12))
        painter.setClipPath(path)
        painter.fillRect(at, QColor('#23262b'))
        painter.fillRect(QRectF(at.center().x(), at.top(), at.width() / 2 + 1, at.height()), QColor('#e4e6e3'))
        words, font = str(tr('看得清吗')), body_font(24, heavy=True)
        while QFontMetricsF(font).horizontalAdvance(words) > at.width() - px(16) and font.pixelSize() > 11:
            font.setPixelSize(font.pixelSize() - 1)
        metrics = QFontMetricsF(font)
        text = QPainterPath()
        text.addText(QPointF(at.center().x() - metrics.horizontalAdvance(words) / 2,
                             at.center().y() + (metrics.ascent() - metrics.descent()) / 2), font, words)
        pen = QPen(QColor('#15171a'), px(6))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(text, pen)
        painter.fillPath(text, QColor('#ffd84d'))

    def _steps(self, painter, at, colours, face, ink):
        side = min(px(42), at.height())
        gap = (at.width() - side * 3) / 2
        gap = min(gap, px(46))
        y = at.bottom() - side / 2
        painter.setPen(QPen(QColor(mix(face, ink, 0.3)), px(3)))
        painter.drawLine(QPointF(at.left() + side / 2, y), QPointF(at.left() + side * 2.5 + gap * 2, y))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setFont(body_font(19, heavy=True))
        for index in range(3):
            spot = QRectF(at.left() + index * (side + gap), y - side / 2, side, side)
            painter.setBrush(QColor(colours.accent.face if not index else colours.sheet))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(spot)
            painter.setPen(QColor(colours.accent.ink if not index else colours.ink))
            painter.drawText(spot, Qt.AlignmentFlag.AlignCenter, str(index + 1))

    def _cut(self, painter, at, colours, face, ink):
        font = body_font(17, heavy=True)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        gap = px(7)
        high = min(px(32), (at.height() - gap) / 2)
        lines = ('等一下', '我还没准备好')
        y = at.bottom() - (2 * high + gap)
        for index, words in enumerate(lines):
            tile = QRectF(at.left(), y + index * (high + gap), min(at.width(), metrics.horizontalAdvance(words) + px(22)), high)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colours.sheet if index else self._loud(colours, face, ink)))
            painter.drawRoundedRect(tile, px(9), px(9))
            painter.setPen(QColor(colours.ink if index else colours.hot_ink))
            painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, metrics.elidedText(words, Qt.TextElideMode.ElideRight, tile.width() - px(8)))

    def _recent(self, painter, at, colours, face, ink):
        gap = px(7)
        high = min(px(26), (at.height() - gap) / 2)
        y = at.bottom() - (2 * high + gap)
        for index in range(2):
            top = y + index * (high + gap)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._loud(colours, face, ink) if not index else mix(face, ink, 0.2)))
            painter.drawRoundedRect(QRectF(at.left(), top, high, high), px(8), px(8))
            painter.setBrush(QColor(mix(face, ink, 0.3 if not index else 0.17)))
            painter.drawRoundedRect(QRectF(at.left() + high + px(10), top + px(4), at.width() * (0.56 if not index else 0.4), px(8)), px(4), px(4))
            painter.drawRoundedRect(QRectF(at.left() + high + px(10), top + px(15), at.width() * (0.34 if not index else 0.26), px(6)), px(3), px(3))
        draw_glyph(painter, 'fa5s.play', colours.hot_ink, QPointF(at.left() + high / 2 + px(1), y + high / 2), px(11))


class StartCards(QWidget):
    """The four questions, two by two, filling what is left of the page."""
    picked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.grid = QGridLayout(self)
        self.cards: list[AskCard] = []
        self.hide()

    def show_questions(self, asked):
        if [card.question.words for card in self.cards] != [question.words for question in asked] \
                or [card.question.facts for card in self.cards] != [question.facts for question in asked]:
            for card in self.cards:
                self.grid.removeWidget(card)
                card.hide()
                card.deleteLater()
            self.cards = [AskCard(question, not index, self) for index, question in enumerate(asked)]
            for index, card in enumerate(self.cards):
                card.clicked.connect(lambda _checked=False, question=card.question: self.picked.emit(question))
                self.grid.addWidget(card, index // 2, index % 2)
        self.fit()
        self.show()

    def fit(self, _room: int = 0):
        self.grid.setContentsMargins(0, px(20), 0, px(2))
        self.grid.setSpacing(px(14))


__all__ = ['AskCard', 'Question', 'StartCards', 'cut_fragment', 'questions']
