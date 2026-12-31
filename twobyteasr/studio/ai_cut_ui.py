"""工作台的「AI 剪辑」窗口：左边跟 AI 说怎么剪，右边每镜一张带缩图的卡片。

2026-12-13 起：素材先建索引（镜头切点、可选的画面文字），存在工程旁边的 ``<工程名>.footage/``；AI 拿到字幕表、
素材索引、现在的剪辑稿（时间轴读回来的，带人改过的地方）和用户的话，回一份剪辑稿。「应用到时间轴」才改工程：
删配音里不要的段和放画面合成一步，Ctrl+Z 一次全部退回（剪辑稿文件也跟着退回）。
剪辑稿存成 ``<工程名>.aicut.json``，人可以直接改，下次 AI 也在它的基础上改。

2026-12-14 按用户选的草稿改版（① 分镜板为底，加 ③ 的对话）：左边是一轮轮对话，素材是输入框上的小标签；
右边每镜一张卡片，缩图是这一镜第一段画面的真实一帧（后台取，存在 ``.footage/thumbs/``），字卡和待替换画在
缩图上，AI 这一轮改过的镜头标粉框；上面可以筛「AI 改了」「待替换」「有字卡」，点卡片把镜头号放进输入框。
接着说时 AI 在上一轮还没应用的稿子上改；对话和剪辑稿一起存。

2026-12-22：标题旁边是个切换，另一面「改了什么」给人看 AI 在时间轴上改过的每一处。2026-12-23 起那一面是审片台
（``review_desk_ui``）：看着片子，在画面上圈一块写一句，看完一次交给 AI；全部的清单（``ai_edit_list``）在它里面。
"""
from __future__ import annotations

import hashlib
import math
import re
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QToolButton, QToolTip,
                               QVBoxLayout, QWidget)

from ..app.dialog_workers import DialogWorker
from ..i18n import tr
from ..timeline import cut_ai, cut_board as cb, cut_compile as cc, cut_sheet as cs, edit_ledger

MEDIA_FILTER = '视频和图片 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.png *.jpg *.jpeg *.webp *.gif)'
# one colour per piece of footage, on its chip and on the cards that use it
DOTS = ('#ec8db0', '#7fb2f0', '#7ccf9a', '#c7a2f0', '#f0b37a', '#6fd3d0', '#e9d77a')


def project_path_of(page):
    path = getattr(page, 'project_path', None) or getattr(getattr(page, 'session', None), 'project_path', None)
    return Path(path) if path else None


FILM_SUFFIXES = ('.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v')
_DIGEST = re.compile(r'[0-9a-f]{64}')


same_file = cc.same_file


def footage_of(project, sidecar) -> list[str]:
    """The footage the window starts with: what the sheet already uses, then other films in the pool
    (not the narration, and not the one-frame films behind titles, boxes and placeholders)."""
    found, seen = [], set()

    def add(path):
        key = same_file(path)
        if key not in seen:
            seen.add(key)
            found.append(str(path))
    for entry in ((sidecar or {}).get('media') or {}).values():
        path = entry if isinstance(entry, str) else entry.get('path', '')
        if path:
            add(path)
    narration = cc.narration_asset(project)
    for asset in project.media_pool:
        if narration is not None and asset.asset_id == narration.asset_id:
            continue
        path = Path(str(getattr(asset, 'canonical_source', '') or ''))
        if path.suffix.lower() in FILM_SUFFIXES and not _DIGEST.fullmatch(path.stem) \
                and path.parent.name != 'generated-media' and path.is_file():
            add(path)
    return found


def media_table(paths, sidecar) -> dict:
    """Media keys for the sheet: the sheet's own keys kept, new files named after themselves."""
    old = {}
    for key, entry in ((sidecar or {}).get('media') or {}).items():
        path = entry if isinstance(entry, str) else entry.get('path', '')
        old[same_file(path)] = (key, entry if isinstance(entry, dict) else {'path': path})
    table = {}
    for number, path in enumerate(paths, 1):
        hit = old.get(same_file(path))
        if hit:
            table[hit[0]] = hit[1]
            continue
        key = f'v{number}'
        while key in table:
            key += '_'
        table[key] = {'path': str(path), 'note': Path(path).name}
    return table


def apply_sheet(page, sheet, project_path) -> cc.Report:
    """Compile ``sheet`` onto the page's project as one undo step and save it next to the project."""
    report = cc.apply_on_stack(page.project, sheet, project_path, page.undo_stack, tr('AI 剪辑'))
    refresh_page(page)
    return report


def refresh_page(page) -> None:
    for name in ('_ensure_timeline_lane_space', '_sync_video_empty_state', '_refresh_edit_playback_state'):
        if hasattr(page, name):
            getattr(page, name)()
    timeline = getattr(page, 'timeline', None)
    if timeline is not None and hasattr(timeline, 'refresh_media_graph'):
        timeline.refresh_media_graph()


clock = cb.clock


def shortened(text, *, lines=8, chars=600) -> str:
    """A long message (a pasted script) as it shows in its bubble; the AI gets all of it."""
    rows = text.splitlines()
    if len(rows) <= lines and len(text) <= chars:
        return text
    head = '\n'.join(rows[:lines])[:chars]
    return head + '\n' + tr('…（共 {n} 字，全部发给了 AI）', n=len(text))


def still_key(card) -> str:
    return f'{same_file(card.path)}|{card.source_ms}'


def preview_of(project, project_path, sheet):
    """What ``sheet`` would make of the project; the file beside it knows what earlier rounds cut."""
    return cc.preview(project, sheet, base_dir=project_path.parent, previous=cc.saved_sheet(project, project_path))


# ---------------------------------------------------------------- background jobs

class _CutJob(DialogWorker):
    progress = Signal(str)
    done = Signal(object, object, str)          # sheet, preview, error

    def __init__(self, provider, footage, folder, ocr, request, project, project_path, parent=None):
        super().__init__(parent)
        self.provider, self.footage, self.folder, self.ocr = provider, footage, Path(folder), ocr
        self.request, self.project, self.project_path = request, project, project_path

    def run(self):
        try:
            from ..media.footage_index import prepare_index
            folders = []
            for number, path in enumerate(self.footage, 1):
                self.progress.emit(tr('正在给素材建索引（{n}/{total}）：{name}', n=number, total=len(self.footage),
                                      name=Path(path).name))
                out, _ = prepare_index(self.folder, path, ocr=self.ocr, cancelled=self.isInterruptionRequested)
                folders.append(out)
            if self.isInterruptionRequested():
                raise InterruptedError(tr('已取消'))
            messages = cut_ai.build_messages(footage=cut_ai.footage_pages(folders), **self.request)
            sheet, _reply = cut_ai.ask(self.provider, messages, base_dir=self.project_path.parent,
                                       cancel_check=self.isInterruptionRequested, progress=self.progress.emit)
            self.progress.emit(tr('正在排出镜头…'))
            self.done.emit(sheet, preview_of(self.project, self.project_path, sheet), '')
        except cs.CutSheetError as error:
            self.done.emit(None, None, tr('AI 写的剪辑稿用不了：') + '；'.join(error.problems[:6]))
        except Exception as error:  # noqa: BLE001 - shown to the user
            self.done.emit(None, None, str(error))


class _PreviewJob(DialogWorker):
    done = Signal(object, object, str)          # sheet, preview, error

    def __init__(self, project, project_path, sheet, parent=None):
        super().__init__(parent)
        self.project, self.project_path, self.sheet = project, project_path, sheet

    def run(self):
        try:
            self.done.emit(self.sheet, preview_of(self.project, self.project_path, self.sheet), '')
        except cs.CutSheetError as error:
            self.done.emit(self.sheet, None, '；'.join(error.problems[:6]))
        except Exception as error:  # noqa: BLE001 - shown to the user
            self.done.emit(self.sheet, None, str(error))


class _StillJob(DialogWorker):
    ready = Signal(str, str)                    # still key, picture file

    def __init__(self, wanted, parent=None):
        super().__init__(parent)
        self.wanted = wanted                    # [(key, film, ms, out)]

    def run(self):
        from ..media.footage_index import still
        for key, film, ms, out in self.wanted:
            if self.isInterruptionRequested():
                return
            try:
                still(film, ms, out)
            except Exception:  # noqa: BLE001 - the card says it has no picture
                self.ready.emit(key, '')
                continue
            self.ready.emit(key, str(out))


# ---------------------------------------------------------------- the cards

def _look():
    from .shape_card_widgets import look
    return look()


def _font(size, bold=False):
    from .shape_canvas_tools import ui_font
    return ui_font(size, bold)


def _elide(painter, text, width):
    return QFontMetrics(painter.font()).elidedText(str(text), Qt.TextElideMode.ElideRight, max(0, int(width)))


def _cover(pixmap, target) -> QRectF:
    """The part of ``pixmap`` that fills ``target`` without bars."""
    width, height = pixmap.width(), pixmap.height()
    scale = max(target.width() / width, target.height() / height)
    part_w, part_h = target.width() / scale, target.height() / scale
    return QRectF((width - part_w) / 2, (height - part_h) / 2, part_w, part_h)


class ShotBoard(QWidget):
    """Every shot as a card, in rows; paints them itself so 100 shots stay light."""
    picked = Signal(str)
    MIN_WIDTH, GAP, TEXT_HEIGHT = 185, 12, 84

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('aiCutBoard')
        self.setMouseTracking(True)
        self.cards, self.shown, self.rects = [], [], []
        self.pictures, self.colors = {}, {}
        self.failed = set()             # still keys with no picture to show
        self.filter = 'all'
        self.empty = ''
        self._hover = None

    def set_cards(self, cards, colors):
        self.cards, self.colors = list(cards), dict(colors)
        self.apply_filter(self.filter)

    def apply_filter(self, name):
        tests = {'all': lambda card: True, 'changed': lambda card: card.changed,
                 'holes': lambda card: bool(card.holes or card.hole), 'titles': lambda card: bool(card.titles)}
        self.filter = name if name in tests else 'all'
        self.shown = [card for card in self.cards if tests[self.filter](card)]
        self._hover = None
        self.relayout()

    def add_picture(self, key, path):
        picture = QPixmap(path) if path else QPixmap()
        if picture.isNull():
            self.failed.add(key)
        else:
            self.pictures[key] = picture
        self.update()

    def relayout(self):
        width = max(self.MIN_WIDTH, self.width())
        columns = max(1, (width + self.GAP) // (self.MIN_WIDTH + self.GAP))
        card_w = (width - self.GAP * (columns - 1)) / columns
        card_h = card_w * 9 / 16 + self.TEXT_HEIGHT
        self.rects = [QRectF(col * (card_w + self.GAP), row * (card_h + self.GAP), card_w, card_h)
                      for row, col in (divmod(index, columns) for index in range(len(self.shown)))]
        rows = math.ceil(len(self.shown) / columns)
        height = int(rows * card_h + max(0, rows - 1) * self.GAP) + 2
        if self.minimumHeight() != height:
            self.setMinimumHeight(height)
        self.update()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.relayout()

    def _at(self, position):
        return next((index for index, rect in enumerate(self.rects) if rect.contains(position)), None)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        index = self._at(event.position())
        if index != self._hover:
            self._hover = index
            self.setCursor(Qt.CursorShape.PointingHandCursor if index is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _event):  # noqa: N802 - Qt override
        self._hover = None
        self.update()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        index = self._at(event.position())
        if index is not None and event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.shown[index].id)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index = self._at(QPointF(event.pos()))
            if index is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(event.globalPos(), self.tip(self.shown[index]), self)
            return True
        return super().event(event)

    @staticmethod
    def tip(card) -> str:
        lines = [f'{card.id}  {clock(card.start_ms)}–{clock(card.end_ms)}  {card.script}', card.what]
        if card.quote:
            lines.append(f'「{card.quote}」')
        if card.source:
            lines.append(tr('画面：') + card.source + (tr('，后面还有 {n} 段', n=card.more) if card.more else ''))
        for what in ([card.hole] if card.hole else []) + card.holes:
            lines.append(tr('待替换：') + what)
        lines.append(tr('点一下：在输入框里写这一镜要怎么改'))
        return '\n'.join(line for line in lines if line)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        c = _look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self.shown:
            painter.setPen(QColor(c.tx2))
            painter.setFont(_font(14))
            painter.drawText(QRectF(self.rect()).adjusted(30, 30, -30, -30),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             self.empty if not self.cards else tr('没有符合的镜头'))
            return
        dirty = QRectF(event.rect())
        for index, (card, rect) in enumerate(zip(self.shown, self.rects)):
            if rect.intersects(dirty):
                self._card(painter, card, rect, index == self._hover, c)

    def _card(self, painter, card, rect, hover, c):
        frame = QPainterPath()
        frame.addRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 11, 11)
        painter.fillPath(frame, QColor(c.raised))
        thumb = QRectF(rect.left(), rect.top(), rect.width(), rect.width() * 9 / 16)
        painter.save()
        painter.setClipPath(frame)
        self._thumb(painter, card, thumb, c)
        painter.restore()
        x, width, y = rect.left() + 12, rect.width() - 24, thumb.bottom() + 10
        painter.setFont(_font(12, True))
        painter.setPen(QColor(c.tx))
        span = f'{clock(card.start_ms)}–{clock(card.end_ms)}'
        painter.drawText(QRectF(x, y, width, 20), Qt.AlignmentFlag.AlignVCenter, span)
        if card.script:
            used = QFontMetrics(painter.font()).horizontalAdvance(span) + 8
            small = _font(11, True)
            words = QFontMetrics(small).elidedText(card.script, Qt.TextElideMode.ElideRight, max(0, int(width - used - 12)))
            if words:
                self._pill(painter, x + used, y, words, small, QColor(c.selected), QColor(c.tx2))
        painter.setFont(_font(13, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(x, y + 23, width, 20), Qt.AlignmentFlag.AlignVCenter, _elide(painter, card.what, width))
        if card.quote:
            painter.setFont(_font(12))
            painter.setPen(QColor(c.tx2))
            painter.drawText(QRectF(x, y + 46, width, 20), Qt.AlignmentFlag.AlignVCenter,
                             _elide(painter, f'「{card.quote}」', width))
        edge = QColor(c.gh) if card.changed else QColor(c.bd2 if hover else c.chip_edge)
        painter.setPen(QPen(edge, 2 if card.changed else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(frame)

    def _thumb(self, painter, card, r, c):
        picture = self.pictures.get(still_key(card)) if card.media else None
        if card.media is None:
            painter.fillRect(r, QColor(c.input))
            stripe = QColor(c.key)
            stripe.setAlpha(34)
            painter.setPen(QPen(stripe, 7))
            step = 18
            for offset in range(-int(r.height()), int(r.width()) + 1, step):
                left = int(r.left() + offset)
                painter.drawLine(left, int(r.bottom()), left + int(r.height()), int(r.top()))
            painter.setPen(QColor(c.key))
            painter.setFont(_font(13, True))
            painter.drawText(r.adjusted(14, 10, -14, -10), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             tr('待替换') + '\n' + card.hole)
        elif picture is not None:
            painter.drawPixmap(r, picture, _cover(picture, r))
        else:
            painter.fillRect(r, QColor(c.input))
            painter.setPen(QColor(c.mu))
            painter.setFont(_font(11))
            painter.drawText(r, Qt.AlignmentFlag.AlignCenter,
                             tr('取不到画面') if still_key(card) in self.failed else tr('取画面中…'))
        bold = _font(11, True)
        self._pill(painter, r.left() + 8, r.top() + 8, card.id, bold, QColor(0, 0, 0, 170), QColor('#ffffff'))
        right = r.right() - 8
        right -= self._pill(painter, right, r.top() + 8, f'{card.duration_ms / 1000:.1f}s', bold, QColor(0, 0, 0, 170),
                            QColor('#ffffff'), from_right=True) + 5
        if card.changed:
            self._pill(painter, right, r.top() + 8, tr('AI 改了'), bold, QColor(c.g), QColor(c.on_g), from_right=True)
        bottom = r.bottom() - 8 - 20
        if card.source:
            words = card.source
            if abs(card.speed - 1) > .01:
                rate = f'{card.speed:g}'
                words += ' · ' + (tr('慢放 {x}×', x=rate) if card.speed < 1 else tr('快放 {x}×', x=rate))
            self._pill(painter, r.left() + 8, bottom, words, bold, QColor(0, 0, 0, 170), QColor('#ffffff'),
                       dot=self.colors.get(same_file(card.path)))
        if card.more:
            self._pill(painter, r.right() - 8, bottom, tr('+{n} 段', n=card.more), bold, QColor(0, 0, 0, 170),
                       QColor('#ffffff'), from_right=True)
        holes = card.holes if card.media else []
        box_w = min(100., r.width() * .4) if holes else 0
        if card.titles:
            words = ' / '.join(card.titles)
            painter.setFont(_font(max(12, min(16, int(r.width() / 17))), True))
            area = QRectF(r.left() + 10, r.top() + r.height() * .3, r.width() - 20 - (box_w + 6 if box_w else 0),
                          r.height() * .3)
            words = _elide(painter, words, area.width())
            painter.setPen(QColor(0, 0, 0, 200))
            painter.drawText(area.translated(1, 2), Qt.AlignmentFlag.AlignCenter, words)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, words)
        if holes:
            box = QRectF(r.right() - 8 - box_w, r.top() + r.height() * .3, box_w, 44)
            painter.setPen(QPen(QColor(c.key), 1))
            painter.setBrush(QColor(38, 30, 8, 225))
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(QColor(c.key))
            painter.setFont(_font(11, True))
            head = tr('待替换') + (f' +{len(holes) - 1}' if len(holes) > 1 else '')
            painter.drawText(box.adjusted(6, 4, -6, -22), Qt.AlignmentFlag.AlignCenter, head)
            name = re.split(r'[（(]', holes[0])[0]
            painter.drawText(box.adjusted(6, 20, -6, -4), Qt.AlignmentFlag.AlignCenter,
                             _elide(painter, name, box.width() - 12))

    @staticmethod
    def _pill(painter, x, y, text, font, back, ink, *, from_right=False, dot=None) -> float:
        painter.setFont(font)
        width = QFontMetrics(font).horizontalAdvance(text) + 14 + (12 if dot else 0)
        rect = QRectF(x - width if from_right else x, y, width, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRoundedRect(rect, 5, 5)
        left = rect.left() + 7
        if dot:
            painter.setBrush(QColor(dot))
            painter.drawEllipse(QRectF(left, rect.center().y() - 3.5, 7, 7))
            left += 12
        painter.setPen(ink)
        painter.drawText(QRectF(left, rect.top(), rect.right() - left, 20), Qt.AlignmentFlag.AlignVCenter, text)
        return width


# ---------------------------------------------------------------- the window

def _style(c) -> str:
    """Three layers, like the draft: the window, darker panels on it, lighter cards and bubbles in them."""
    from ..design.typography import PLAYFUL_FONT_STACK, emphasis_qss
    from ..design.ui_theme import blend_hex as mix
    from .cut_parts import cut_look
    wash = mix(c.raised, c.g, .3)
    tip = mix(c.input, c.g, .14)
    return emphasis_qss(f'''
QDialog#aiCutDialog {{ background: {c.surface}; }}
QDialog#aiCutDialog[desk="true"] {{ background: {cut_look().panel}; }}
QDialog#aiCutDialog[desk="true"] QLabel#aiCutProject {{ background: transparent; border: 0; color: {c.tx2}; font-weight: 600; padding: 0 6px; }}
QScrollArea#reviewPile, QWidget#reviewPileInside {{ background: transparent; border: 0; }}
QFrame#aiCutPanel {{ background: {c.input}; border: 1px solid {c.bd}; border-radius: 14px; }}
QScrollArea#aiCutChatScroll, QScrollArea#aiCutBoardScroll, QWidget#aiCutChatHolder, QWidget#aiCutBoard,
QWidget#aiCutChips, QWidget#aiCutShotHead {{ background: transparent; border: 0; }}
QTableView#aiCutEdits, QTableView#aiCutEdits::item, QTableView#aiCutEdits::item:hover, QTableView#aiCutEdits::item:selected {{
    background: transparent; border: 0; outline: 0; selection-background-color: transparent; }}
QSplitter#aiCutSplit::handle {{ background: transparent; }}
QLabel#aiCutTitle {{ color: {c.tx}; font-family: {PLAYFUL_FONT_STACK}; font-size: 24px; letter-spacing: 1px; }}
QLabel#aiCutSection {{ color: {c.tx}; font-family: {PLAYFUL_FONT_STACK}; font-size: 17px; }}
QLabel#aiCutProject {{ color: {c.gh}; background: {mix(c.surface, c.g, .2)}; border: 1px solid {mix(c.bd, c.g, .45)};
    border-radius: 12px; padding: 2px 12px; font-size: 13px; font-weight: 800; }}
QFrame#aiCutComposer {{ background: {c.surface}; border: 1px solid {c.bd2}; border-radius: 12px; }}
QFrame#aiCutComposer QPlainTextEdit {{ background: transparent; border: 0; color: {c.tx}; font-size: 13px; padding: 0; }}
QFrame#aiCutUser {{ background: {wash}; border: 1px solid {mix(c.bd2, c.g, .5)}; border-radius: 14px;
    border-bottom-right-radius: 4px; }}
QFrame#aiCutReply {{ background: {c.raised}; border: 1px solid {c.chip_edge}; border-radius: 14px;
    border-bottom-left-radius: 4px; }}
QFrame#aiCutReply[tone="error"] {{ border: 1px solid {c.danger}; }}
QFrame#aiCutNote {{ background: {tip}; border: 1px solid {mix(c.bd, c.g, .4)}; border-radius: 12px; }}
QLabel#aiCutBubbleHead {{ color: {c.tx2}; font-size: 12px; font-weight: 800; }}
QFrame#aiCutUser QLabel#aiCutBubbleHead {{ color: {c.gh}; }}
QLabel#aiCutBubbleText {{ color: {c.tx}; font-size: 13px; }}
QLabel#aiCutBubbleFoot {{ color: {c.tx2}; font-size: 12px; }}
QFrame#aiCutChip {{ background: {c.raised}; border: 1px solid {c.chip_edge}; border-radius: 13px; }}
QFrame#aiCutChip QLabel {{ color: {c.tx}; font-weight: 800; font-size: 12px; background: transparent; border: 0; }}
QFrame#aiCutChip QToolButton {{ color: {c.tx2}; background: transparent; border: 0; font-size: 13px; padding: 0 2px; }}
QFrame#aiCutChip QToolButton:hover {{ color: {c.tx}; }}
QPushButton#aiCutChipButton, QPushButton#aiCutToggle, QPushButton#aiCutFilter {{
    border-radius: 13px; min-height: 26px; max-height: 26px; padding: 0 12px; background: {c.raised};
    border: 1px solid {c.chip_edge}; color: {c.tx}; font-weight: 800; font-size: 12px; }}
QPushButton#aiCutChipButton:hover, QPushButton#aiCutToggle:hover, QPushButton#aiCutFilter:hover {{ border-color: {c.bd2}; }}
QPushButton#aiCutToggle:checked {{ background: {wash}; border-color: {c.gh}; color: {c.gh}; }}
QPushButton#aiCutFilter:checked {{ background: {c.g}; border-color: {c.g}; color: {c.on_g}; }}
QPushButton#aiCutRun, QPushButton#aiCutApply {{ background: {c.g}; border: 1px solid {c.g}; color: {c.on_g};
    font-weight: 800; font-size: 14px; border-radius: 9px; min-height: 32px; padding: 0 18px; }}
QPushButton#aiCutRun:hover, QPushButton#aiCutApply:hover {{ background: {c.gh}; border-color: {c.gh}; }}
QPushButton#aiCutRun:disabled, QPushButton#aiCutApply:disabled {{ background: {c.raised}; border-color: {c.bd}; color: {c.mu}; }}
QPushButton#aiCutClose {{ background: {c.raised}; border: 1px solid {c.chip_edge}; color: {c.tx}; font-weight: 800;
    font-size: 13px; border-radius: 9px; min-height: 32px; padding: 0 16px; }}
QPushButton#aiCutClose:hover {{ border-color: {c.bd2}; }}
QPushButton#aiCutFlat {{ background: transparent; border: 0; color: {c.tx2}; font-weight: 800; font-size: 13px;
    padding: 5px 10px; border-radius: 8px; }}
QPushButton#aiCutFlat:hover {{ color: {c.tx}; background: {c.raised}; }}
QLabel#aiCutHint {{ color: {c.mu}; font-size: 12px; }}
QLabel#aiCutCount {{ color: {c.tx2}; font-size: 13px; }}
QLabel#aiCutStatus {{ color: {c.tx2}; font-size: 13px; }}
''')


class AiCutDialog(QDialog):
    def __init__(self, page, project_path, *, provider_factory=None):
        super().__init__(page)
        self.setObjectName('aiCutDialog')
        self.setWindowTitle(tr('AI 剪辑'))
        self.resize(1240, 800)
        self.page, self.project_path, self.provider_factory = page, Path(project_path), provider_factory
        self.project = page.project
        self.sidecar = cc.saved_sheet(page.project, self.project_path)
        self.sheet = None               # a sheet on the board that is not on the timeline yet
        self.shown = None               # the cut_compile.Preview the board shows
        self.conversation = list((self.sidecar or {}).get('conversation') or [])
        self.footage = footage_of(page.project, self.sidecar)
        self._job = self._stills = self._loading = None
        self._pending = None
        self._asked_at = 0.
        self._label = 'AI'
        self.setProperty('ownKeys', True)           # the workbench must not take the keyboard back from the desk
        self._build()
        self.refresh_theme_palette()
        self.finished.connect(self.desk.retire)
        self._show_history()
        if self.sidecar:
            self._load_timeline()
        elif edit_ledger.read(page.project)['changes']:
            self.edits_tab.setChecked(True)         # no shots to show, but an AI has worked on this film

    # ---- layout
    def _build(self):
        from ..design.themed_icons import install_themed_icon
        from .ai_edit_list import EditList
        from .review_desk_ui import ReviewDesk
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 12, 18, 14)
        outer.setSpacing(12)
        self.top = QWidget()                            # ``showEvent`` puts it into the window's own title row
        top = QHBoxLayout(self.top)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        self.title = QLabel(tr('AI 剪辑'))
        self.title.setObjectName('aiCutTitle')
        top.addWidget(self.title)
        top.addWidget(self._sides())
        self.project_name = QLabel(self.project_path.stem)
        self.project_name.setObjectName('aiCutProject')
        top.addWidget(self.project_name, 0, Qt.AlignmentFlag.AlignVCenter)
        self.open_button = QPushButton(tr('读入剪辑稿…'))
        self.reveal_button = QPushButton(tr('剪辑稿所在文件夹'))
        for button, slot, icon in ((self.open_button, self._open_sheet, 'fa5s.file-import'),
                                   (self.reveal_button, self._reveal, 'fa5s.folder-open')):
            button.setObjectName('aiCutFlat')
            install_themed_icon(button, icon, 'secondary')
            button.clicked.connect(slot)
            top.addWidget(button)
        outer.addWidget(self.top)
        self.split = split = QSplitter(Qt.Orientation.Horizontal)
        split.setObjectName('aiCutSplit')
        split.setHandleWidth(12)
        split.setChildrenCollapsible(False)
        split.addWidget(self._chat_column())
        split.addWidget(self._board_column())
        split.setStretchFactor(1, 1)
        split.setSizes([380, 830])
        outer.addWidget(split, 1)
        self.edits = EditList(self.page)
        self.desk = ReviewDesk(self.page, self.edits)
        self.desk.hide()
        outer.addWidget(self.desk, 1)
        top.insertWidget(2, self.desk.hint, 1)
        self.edits_tab.toggled.connect(self._show_edits)
        self.foot = QWidget()
        bottom = QHBoxLayout(self.foot)
        bottom.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel()
        self.status.setObjectName('aiCutStatus')
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)
        close = QPushButton(tr('关闭'))
        close.setObjectName('aiCutClose')
        close.clicked.connect(self.close)
        self.apply_button = QPushButton(tr('应用到时间轴'))
        self.apply_button.setObjectName('aiCutApply')
        self.apply_button.setProperty('studioPrimary', True)
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply)
        bottom.addWidget(close)
        bottom.addWidget(self.apply_button)
        outer.addWidget(self.foot)

    def _chat_column(self):
        from .studio_speaker_board import FlowLayout
        column = QFrame()
        column.setObjectName('aiCutPanel')
        column.setMinimumWidth(330)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)
        section = QLabel(tr('跟 AI 说'))
        section.setObjectName('aiCutSection')
        layout.addWidget(section)
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setObjectName('aiCutChatScroll')
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName('aiCutChatHolder')
        self.chat = QVBoxLayout(holder)
        self.chat.setContentsMargins(0, 0, 8, 0)
        self.chat.setSpacing(10)
        self.chat.addStretch(1)
        self.chat_scroll.setWidget(holder)
        layout.addWidget(self.chat_scroll, 1)
        composer = QFrame()
        composer.setObjectName('aiCutComposer')
        box = QVBoxLayout(composer)
        box.setContentsMargins(10, 10, 10, 8)
        box.setSpacing(8)
        chips = QWidget()
        chips.setObjectName('aiCutChips')
        self.chips = FlowLayout(chips, spacing=6)
        box.addWidget(chips)
        self.add_button = QPushButton('+ ' + tr('素材'))
        self.add_button.setObjectName('aiCutChipButton')
        self.add_button.setToolTip(tr('添加素材（视频或图片）'))
        self.add_button.clicked.connect(self._add_files)
        self.ocr = QPushButton()
        self.ocr.setObjectName('aiCutToggle')
        self.ocr.setCheckable(True)
        self.ocr.toggled.connect(lambda on: self.ocr.setText(('✓ ' if on else '') + tr('扫画面文字')))
        self.ocr.setChecked(True)
        self.ocr.setToolTip(tr('给新素材建索引时扫画面里的文字：慢一些，AI 能读到画面里的台词和字卡'))
        self.brief = QPlainTextEdit()
        self.brief.setObjectName('aiCutBrief')
        self.brief.setPlaceholderText(tr('说怎么剪：贴上脚本（写了素材时间码最好），或者写要求，'
                                         '比如「s12 换成更激烈的战斗」「结尾留 2 秒黑场」'))
        self.brief.setFixedHeight(92)
        box.addWidget(self.brief)
        row = QHBoxLayout()
        hint = QLabel(tr('Ctrl+Enter 发送 · 点右边的镜头只改那一镜'))
        hint.setObjectName('aiCutHint')
        row.addWidget(hint, 1)
        self.run_button = QPushButton(tr('发送'))
        self.run_button.setObjectName('aiCutRun')
        self.run_button.setProperty('studioPrimary', True)
        self.run_button.clicked.connect(self.start)
        row.addWidget(self.run_button)
        box.addLayout(row)
        layout.addWidget(composer)
        for keys in ('Ctrl+Return', 'Ctrl+Enter'):
            shortcut = QShortcut(QKeySequence(keys), self.brief)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.start)
        self._refresh_chips()
        return column

    def _board_column(self):
        column = QFrame()
        column.setObjectName('aiCutPanel')
        layout = QVBoxLayout(column)
        layout.setContentsMargins(14, 10, 6, 6)
        layout.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.count = QLabel()
        self.count.setObjectName('aiCutCount')
        self.count.setTextFormat(Qt.TextFormat.RichText)
        head.addWidget(self.count)
        head.addSpacing(8)
        self.filters = QButtonGroup(self)
        self.filters.setExclusive(True)
        self.filter_buttons = {}
        for key in ('all', 'changed', 'holes', 'titles'):
            button = QPushButton()
            button.setObjectName('aiCutFilter')
            button.setCheckable(True)
            button.clicked.connect(lambda _on=False, name=key: self.board.apply_filter(name))
            self.filters.addButton(button)
            self.filter_buttons[key] = button
            head.addWidget(button)
        head.addStretch(1)
        layout.addLayout(head)
        self.filter_buttons['all'].setChecked(True)
        self.board = ShotBoard()
        self.board.picked.connect(self._pick)
        self.board.empty = tr('还没有剪辑稿。在左边说怎么剪，AI 写好后每一镜会排成一张卡片。')
        scroll = QScrollArea()
        scroll.setObjectName('aiCutBoardScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.board)
        layout.addWidget(scroll, 1)
        self._update_head()
        return column

    def _sides(self):
        """「镜头 | 改了什么」: which of the two the window shows."""
        from .review_parts import Sides
        sides = Sides((('shots', '镜头'), ('edits', '改了什么')))
        self.shots_tab, self.edits_tab = sides.buttons['shots'], sides.buttons['edits']
        self.shots_tab.setChecked(True)
        return sides

    def _show_edits(self, on):
        for widget in (self.split, self.foot, self.open_button, self.reveal_button):
            widget.setVisible(not on)
        self.desk.setVisible(on)
        self.desk.hint.setText('')                      # it keeps its room in the row
        self.setProperty('desk', on)
        for widget in (self, self.project_name):
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def refresh_theme_palette(self):
        """A window without this gets the general sheet in place of its own when the theme changes."""
        from ..app.ui_zoom import set_sheet
        from ..design.dialog_dress import dress_of
        set_sheet(self, _style(_look()), emphasis=False)
        self._update_head()
        worn = dress_of(self)
        if worn is not None:                            # the title row looks at the theme only when the window is shown
            worn.refresh(self)

    def showEvent(self, event):  # noqa: N802 - Qt override
        """In the app the window has the app's title row: the switch and the line beside it stand in that one."""
        from ..design.dialog_dress import dress_of
        worn = dress_of(self)
        if worn is not None and self.top.parentWidget() is not worn.header:
            self.title.hide()
            row = worn.header.layout()
            row.insertWidget(row.indexOf(worn.header.title) + 1, self.top, 1)
            row.setStretch(row.indexOf(worn.header.title), 0)
            self.layout().setContentsMargins(4, 6, 4, 2)
        super().showEvent(event)

    def reject(self):
        """Escape first puts the small box away."""
        if self.desk.isVisible() and self.desk.box.writing:
            self.desk.drop_box()
        else:
            super().reject()

    # ---- footage chips
    def colors(self) -> dict:
        return {same_file(path): DOTS[number % len(DOTS)] for number, path in enumerate(self.footage)}

    def _refresh_chips(self):
        while self.chips.count():
            item = self.chips.takeAt(0)
            widget = item.widget()
            if widget is not None and widget not in (self.add_button, self.ocr):
                widget.deleteLater()
        colors = self.colors()
        for key, entry in media_table(self.footage, self.sidecar).items():
            path = cb.media_path(entry)
            chip = QFrame()
            chip.setObjectName('aiCutChip')
            chip.setToolTip(path)
            row = QHBoxLayout(chip)
            row.setContentsMargins(10, 3, 4, 3)
            row.setSpacing(5)
            dot = QLabel('●')
            dot.setStyleSheet(f'color: {colors.get(same_file(path), DOTS[0])}; font-size: 10px;')
            row.addWidget(dot)
            row.addWidget(QLabel(cb.short_name(key, entry)))
            remove = QToolButton()
            remove.setText('×')
            remove.setToolTip(tr('不用这个素材'))
            remove.clicked.connect(lambda _on=False, gone=path: self._remove(gone))
            row.addWidget(remove)
            self.chips.addWidget(chip)
        self.chips.addWidget(self.add_button)
        self.chips.addWidget(self.ocr)
        self.chips.invalidate()

    def _add_item(self, path):
        if same_file(path) not in {same_file(known) for known in self.footage}:
            self.footage.append(str(path))
            self._refresh_chips()

    def _remove(self, path):
        self.footage = [known for known in self.footage if same_file(known) != same_file(path)]
        self._refresh_chips()

    def paths(self) -> list[str]:
        return list(self.footage)

    def _add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr('添加素材'), str(self.project_path.parent), tr(MEDIA_FILTER))
        for path in files:
            self._add_item(path)

    # ---- conversation
    def _bubble(self, who, text, *, head='', foot='', tone=''):
        frame = QFrame()
        frame.setObjectName({'user': 'aiCutUser', 'ai': 'aiCutReply'}.get(who, 'aiCutNote'))
        if tone:
            frame.setProperty('tone', tone)
        box = QVBoxLayout(frame)
        box.setContentsMargins(12, 9, 12, 10)
        box.setSpacing(4)
        frame.head = QLabel(head)
        frame.head.setObjectName('aiCutBubbleHead')
        frame.head.setVisible(bool(head))
        frame.body = QLabel(text)
        frame.body.setObjectName('aiCutBubbleText')
        frame.body.setWordWrap(True)
        frame.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        frame.foot = QLabel(foot)
        frame.foot.setObjectName('aiCutBubbleFoot')
        frame.foot.setWordWrap(True)
        frame.foot.setVisible(bool(foot))
        for label in (frame.head, frame.body, frame.foot):
            box.addWidget(label)
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(40 if who == 'user' else 0, 0, 0 if who == 'user' else 24, 0)
        row.addWidget(frame)
        self.chat.insertWidget(self.chat.count() - 1, holder)
        QTimer.singleShot(0, self._scroll_chat)
        return frame

    @staticmethod
    def _fill(frame, *, head=None, text=None, foot=None, tone=None):
        for label, value in ((frame.head, head), (frame.body, text), (frame.foot, foot)):
            if value is not None:
                label.setText(value)
                label.setVisible(bool(value) or label is frame.body)
        if tone is not None:
            frame.setProperty('tone', tone)
            frame.style().unpolish(frame)
            frame.style().polish(frame)

    def _scroll_chat(self):
        bar = self.chat_scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _show_history(self):
        for turn in self.conversation:
            if turn.get('who') == 'user':
                self._bubble('user', shortened(str(turn.get('text') or '')) or tr('（没写要求）'),
                             head=tr('你') + (' · ' + turn['at'] if turn.get('at') else ''))
            else:
                self._bubble('ai', str(turn.get('text') or ''), head=str(turn.get('head') or ''),
                             tone='error' if turn.get('failed') else '')
        if self.sidecar:
            words = tr('右边是时间轴现在的样子。说要改哪里，AI 在它上面改，人改过的地方会保留。')
        else:
            words = tr('按配音剪画面：在下面贴脚本或写要求（也可以什么都不写），AI 读字幕和素材索引写一份剪辑稿，'
                       '每一镜排在右边。点「应用到时间轴」才改工程，Ctrl+Z 一次退回；剪辑稿存在工程旁边，可以手改。')
        self._bubble('note', words)

    # ---- the board
    def _update_head(self):
        cards = self.board.cards
        if self.shown is None:
            self.count.setText('')
        else:
            state = tr('还没应用') if self.sheet is not None else tr('时间轴现在的样子')
            self.count.setText(f'<span style="color:{_look().tx}; font-family:\'Source Han Sans SC Heavy\'; font-size:15px">{tr("{n} 镜", n=len(cards))}</span>'
                               f'&nbsp; {clock(self.shown.report.end_ms)} · {state}')
        counts = {'all': len(cards), 'changed': sum(card.changed for card in cards),
                  'holes': sum(bool(card.holes or card.hole) for card in cards),
                  'titles': sum(bool(card.titles) for card in cards)}
        words = {'all': tr('全部'), 'changed': tr('AI 改了'), 'holes': tr('待替换'), 'titles': tr('有字卡')}
        for key, button in self.filter_buttons.items():
            button.setText(f'{words[key]} {counts[key]}')
            button.setVisible(bool(cards) and (key == 'all' or counts[key] > 0))
        if self.filter_buttons[self.board.filter].isHidden():
            self.filter_buttons['all'].setChecked(True)
            self.board.apply_filter('all')

    def _show(self, sheet, shown, changed=()):
        self.sheet, self.shown = sheet, shown
        if sheet is not None:
            self.shots_tab.setChecked(True)             # a new one to look at before it is applied
        self.board.set_cards(cb.cards(shown, changed), self.colors())
        self._update_head()
        self._fetch_stills()
        self.apply_button.setEnabled(sheet is not None)

    def _fetch_stills(self):
        folder = cut_ai.footage_dir(self.project_path) / 'thumbs'
        wanted, seen = [], set()
        for card in self.board.cards:
            key = still_key(card) if card.media else None
            if not key or key in self.board.pictures or key in seen:
                continue
            seen.add(key)
            out = folder / (hashlib.sha1(key.encode('utf-8')).hexdigest()[:16] + '.jpg')
            if out.is_file():
                self.board.add_picture(key, str(out))
            elif Path(card.path).is_file():
                wanted.append((key, card.path, card.source_ms, out))
            else:
                self.board.add_picture(key, '')
        if self._stills is not None:
            self._stills.retire()
            self._stills = None
        if wanted:
            self._stills = _StillJob(wanted, self)
            self._stills.connect_ui(self._stills.ready, self.board.add_picture)
            self._stills.start()

    def _load_timeline(self):
        try:
            sheet = cc.read_back(self.page.project, self.sidecar)
        except Exception as error:  # noqa: BLE001 - shown to the user
            self._bubble('note', tr('时间轴现在的样子读不出来：') + str(error))
            return
        self.status.setText(tr('正在读时间轴现在的样子…'))
        self._preview(sheet, self._timeline_ready)

    def _timeline_ready(self, _sheet, shown, error):
        if error:
            self._bubble('note', tr('时间轴现在的样子读不出来：') + error)
            self.status.setText('')
            return
        self._show(None, shown)
        self.status.setText(tr('这个工程已经有剪辑稿：说要改哪里，AI 在时间轴现在的样子上改。'))

    def _preview(self, sheet, then):
        if self._loading is not None:
            self._loading.retire()
        self._loading = _PreviewJob(self.page.project, self.project_path, sheet, self)
        self._loading.connect_ui(self._loading.done, lambda *result: (setattr(self, '_loading', None), then(*result)))
        self._loading.start()

    def _pick(self, shot_id):
        cursor = self.brief.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        text = self.brief.toPlainText()
        cursor.insertText(('\n' if text and not text.endswith('\n') else '') + f'{shot_id}：')
        self.brief.setTextCursor(cursor)
        self.brief.setFocus()

    # ---- asking the AI
    def _base_sheet(self):
        if self.sheet is not None:
            return self.sheet
        return cc.read_back(self.page.project, self.sidecar) if self.sidecar else None

    def request(self, text='', history='') -> dict:
        project = self.page.project
        return dict(transcript=cc.transcript_table(project), media=media_table(self.paths(), self.sidecar),
                    brief=text, current=self._base_sheet(), history=history,
                    added=cc.user_clips(project, edit_ledger.read(project)))

    def _left_behind(self) -> bool:
        """Another project was opened while this window stayed: the sheet was written for another film."""
        gone = self.page.project is not self.project and project_path_of(self.page) != self.project_path
        if gone:
            self.status.setText(tr('工作台已经换了工程'))
        return gone

    def start(self):
        if self._job is not None:
            self._job.requestInterruption()
            self.status.setText(tr('正在取消…'))
            return
        if self._left_behind():
            return
        text = self.brief.toPlainText().strip()
        if not self.paths():
            self.status.setText(tr('先添加素材。'))
            return
        if not text and self.shown is not None:
            self.status.setText(tr('先写要改哪里。'))
            return
        try:
            provider = self.provider_factory() if self.provider_factory else None
        except Exception as error:  # noqa: BLE001
            self.status.setText(tr('文字 AI 不可用：') + str(error))
            return
        if provider is None:
            self.status.setText(tr('还没有设置文字 AI。请先在设置的 AI 服务里选好服务。'))
            return
        if self.sheet is None:
            self.sidecar = cc.saved_sheet(self.page.project, self.project_path)     # an undo may have put an older sheet back
        history = cb.history_text(self.conversation)
        at = time.strftime('%H:%M')
        self.conversation.append({'who': 'user', 'text': text, 'at': at})
        self._bubble('user', shortened(text) or tr('（没写要求：按配音和素材自己安排）'), head=tr('你') + ' · ' + at)
        self.brief.clear()
        self._label = str(getattr(provider, 'model', '') or getattr(provider, 'provider_id', '') or 'AI')
        self._pending = self._bubble('ai', tr('正在准备…'), head=self._label)
        self._job = _CutJob(provider, self.paths(), cut_ai.footage_dir(self.project_path), self.ocr.isChecked(),
                            self.request(text, history), self.page.project, self.project_path, self)
        self._job.connect_ui(self._job.progress, self._progress)
        self._job.connect_ui(self._job.done, self._finished)
        self._asked_at = time.monotonic()
        self.run_button.setText(tr('取消'))
        self.apply_button.setEnabled(False)
        self.status.setText(tr('AI 在写剪辑稿…'))
        self._job.start()

    def _progress(self, words):
        self.status.setText(words)
        if self._pending is not None:
            self._fill(self._pending, text=words)

    def _finished(self, sheet, shown, error):
        self._job = None
        self.run_button.setText(tr('发送'))
        head = tr('{who} · {n} 秒', who=self._label, n=f'{time.monotonic() - self._asked_at:.0f}')
        at = time.strftime('%H:%M')
        if error:
            words = tr('没有写成：') + error
            self._fill(self._pending, head=head, text=words, tone='error')
            self.conversation.append({'who': 'ai', 'text': words, 'head': head, 'at': at, 'failed': True})
            self.status.setText(words)
            self.apply_button.setEnabled(self.sheet is not None)
            return
        note = ' '.join(str(sheet.pop('note', '') or '').split())
        changed = cb.changed_shots(self.shown, shown) if self.shown is not None else []
        words = note or cb.change_words(self.shown, shown)
        if self.shown is not None and note:
            words += '\n' + tr('（实际变了：{what}）', what=cb.change_words(self.shown, shown))
        holes = len({what for _shot, what in shown.report.missing})
        foot = (tr('待替换 {n} 项 · ', n=holes) if holes else '') + tr('还没应用：看右边，没问题点「应用到时间轴」')
        self._fill(self._pending, head=head, text=words, foot=foot)
        self.conversation.append({'who': 'ai', 'text': words, 'head': head, 'at': at, 'changed': changed})
        self._pending = None
        self._show(sheet, shown, changed)
        self.status.setText(tr('看一下右边，没问题就点「应用到时间轴」。'))

    # ---- sheets from files, applying
    def show_sheet(self, sheet) -> bool:
        """Put ``sheet`` on the board now (worked out on this thread)."""
        try:
            shown = preview_of(self.page.project, self.project_path, sheet)
        except cs.CutSheetError as error:
            self.status.setText(tr('剪辑稿用不了：') + '；'.join(error.problems[:6]))
            return False
        changed = cb.changed_shots(self.shown, shown) if self.shown is not None else []
        self._show(sheet, shown, changed)
        self.status.setText(tr('看一下右边，没问题就点「应用到时间轴」。'))
        return True

    def _open_sheet(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('读入剪辑稿'), str(self.project_path.parent),
                                              tr('剪辑稿') + ' (*.json)')
        if not path:
            return
        try:
            sheet = cs.load(path)
        except (OSError, ValueError) as error:
            self.status.setText(tr('读不了：') + str(error))
            return
        self.status.setText(tr('正在读剪辑稿…'))

        def ready(sheet, shown, error):
            if error:
                self.status.setText(tr('剪辑稿用不了：') + error)
                return
            changed = cb.changed_shots(self.shown, shown) if self.shown is not None else []
            self._bubble('note', tr('读入了 {name}：', name=Path(path).name) + cb.change_words(self.shown, shown))
            self._show(sheet, shown, changed)
            self.status.setText(tr('看一下右边，没问题就点「应用到时间轴」。'))
        self._preview(sheet, ready)

    def _reveal(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project_path.parent)))

    def _asked(self) -> str:
        """Everything the user asked, for the sheet's ``brief`` (what the command line and MCP read)."""
        text = '\n\n'.join(str(turn.get('text') or '') for turn in self.conversation
                           if turn.get('who') == 'user' and turn.get('text'))
        return text[-20000:]

    def apply(self):
        if self.sheet is None or self._left_behind():
            return
        sheet = dict(self.sheet, conversation=self.conversation[-40:], brief=self._asked())
        try:
            report = apply_sheet(self.page, sheet, self.project_path)
        except (cs.CutSheetError, ValueError) as error:
            self.status.setText(tr('没有应用：') + str(error))
            return
        self.sidecar = cc.saved_sheet(self.page.project, self.project_path)
        self.sheet = None
        for card in self.board.cards:
            card.changed = False
        self.board.apply_filter(self.board.filter)
        self._update_head()
        self.apply_button.setEnabled(False)
        self._bubble('note', tr('已应用到时间轴（Ctrl+Z 一次退回）：') + report.summary().splitlines()[0]
                     + self._left(report))
        holes = len({what for _shot, what in report.missing})
        self.status.setText(tr('已应用（Ctrl+Z 可以一次退回）。') +
                            (tr('还有 {n} 项素材待替换，点上面的「待替换」看是哪几镜。', n=holes) if holes else ''))

    @staticmethod
    def _left(report) -> str:
        """What the timeline did not take from the sheet, or took off, a few lines of each."""
        said = ''
        for head, lines in ((tr('你改过，没有动：'), report.kept), (tr('拿掉了：'), report.removed),
                            (tr('要再看一眼：'), report.review)):
            more = len(lines) - 4
            said += ''.join(f'\n{line}' for line in ([head] if lines else []) + ['· ' + line for line in lines[:4]])
            said += '\n· ' + tr('还有 {n} 处', n=more) if more > 0 else ''
        return said

    def closeEvent(self, event):  # noqa: N802 - Qt override
        for job in (self._job, self._stills, self._loading):
            if job is not None:
                job.retire()
        self.desk.retire()
        super().closeEvent(event)


def open_ai_cut(page) -> AiCutDialog | None:
    from ..design.studio_theme import studio_message_box
    project = getattr(page, 'project', None)
    path = project_path_of(page)
    if project is None or not getattr(project, 'cues', None):
        studio_message_box(page, QMessageBox.Icon.Information, tr('AI 剪辑'), tr('先识别出配音的字幕，再按字幕剪画面。'))
        return None
    if path is None:
        studio_message_box(page, QMessageBox.Icon.Information, tr('AI 剪辑'), tr('先保存工程：剪辑稿和素材索引存在工程旁边。'))
        return None

    def provider():
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..providers.ai_providers import provider_for_stage
        from ..providers.llm_config import text_ai_key_missing
        settings = getattr(page, 'runtime_settings', None)     # the main window's, as the Studio's other AI uses
        settings = (GLOBAL_PROVIDER_REGISTRY.bind(settings) if isinstance(settings, dict) and settings.get('models')
                    else GLOBAL_PROVIDER_REGISTRY.settings())
        if text_ai_key_missing(settings, 'polish'):
            raise RuntimeError(tr('还没有设置文字 AI 的 API Key'))
        return provider_for_stage(settings, 'polish')

    for dialog in page.findChildren(AiCutDialog):       # there is one player, so one such window
        if dialog.isVisible() and dialog.project_path == path:
            dialog.raise_()
            dialog.activateWindow()
            return dialog
    dialog = AiCutDialog(page, path, provider_factory=provider)
    dialog.show()
    return dialog
