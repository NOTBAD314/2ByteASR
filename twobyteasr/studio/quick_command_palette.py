"""Keyboard search across Studio's local sources. Preview never executes a command.

2026-12-04 (user: the window had a Windows title bar, no emphasis, rows ran together and it felt
intimidating; three drafts, picked 「A＋C 合并」): a frameless rounded panel with its own shadow.
Empty, it lists recent projects and common commands under group headers; typing shows the first
hit as a large 「最佳匹配」 card and the rest grouped by kind, with the matched characters (pinyin
too) highlighted. Every row has a kind tile, a second line and its shortcut on the right.

2026-12-16 (user): Ctrl+Space, beside the pointer, closed by a click anywhere else. It finds effects
too and puts them on what is selected; with something selected it opens as a small box beside that
item (like FX Console in After Effects), what fits the item first. Matching is in ``palette_match``,
other editors' names in ``palette_aliases``, effects in ``palette_effects``, pages and windows in
``palette_places``, the place on the screen and the closing click in ``palette_place``, the key and
the input method in ``palette_key``.
"""
from functools import lru_cache
from heapq import nsmallest
from pathlib import Path
import threading

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ..design.app_events import listen
from ..i18n import bind_text, tr
from .asset_vault_ui import MediaPreview, queue_insert
from .palette_aliases import aliases
from .palette_match import CaptionIndex, Hit, fold, marks as highlight_indices, near, score
from .palette_place import ClickAway

COMMON_COMMANDS = ('split_at_playhead', 'export_video', 'export_subtitles', 'find_replace', 'ai_palette', 'toggle_review')
GOOD = 50                    # from here on a hit is what was asked for; below it are guesses
EFFECT_KINDS = frozenset(('字幕动效', '画面效果', '过渡'))


class Catalog:
    """``captions``: finds (caption id, ms, text); ``jump``: what Enter does with one; ``fits``: the kinds that go first."""

    def __init__(self, hits=(), vault=None, insert=None, *, captions=None, jump=None, fits=(), starters=()):
        self.hits, self.vault, self.insert = list(hits), vault, insert
        self.captions, self.jump, self.fits, self.starters = captions, jump, frozenset(fits), list(starters)

    def search(self, text, limit=60):
        query = fold(text)
        if not query:
            return self.hits[:limit]
        ranked = []
        for hit in self.hits:
            found = score(query, hit)
            if found:
                ranked.append((found + self._fit(hit.kind), hit))
        for identity, start, words in self.captions.search(query) if self.captions else ():
            # A caption that merely holds the word never comes before the command or effect of that name.
            ranked.append((86 if fold(words) == query else 44, Hit(
                '字幕', words, f'{start / 1000:.3f} s · {words}',
                lambda identity=identity, start=start: self.jump(identity, start), ident='cue:' + identity, note=_clock(start))))
        if self.vault:
            for row in self.vault.search(query, limit=20):
                path = row['path']
                ranked.append((row['score'] - 4, Hit('素材', Path(path).stem, path,
                               lambda path=path: self.insert(path), media=row,
                               note=Path(path).parent.name, icon=ASSET_ICONS.get(row.get('kind'), ''))))
        if sum(found >= GOOD for found, _hit in ranked) < 3:
            known = {id(hit) for _found, hit in ranked}
            guesses = near(query, [hit for hit in self.hits if hit.kind not in ('术语', '工程') and id(hit) not in known])
            ranked += [(found + self._fit(hit.kind) // 8, hit) for found, hit in guesses]
        best = nsmallest(limit, ((-found, order) for order, (found, _hit) in enumerate(ranked)))
        return [ranked[order][1] for _found, order in best]

    def _fit(self, kind):
        """Beside a clip, its effects go before a caption motion of the very name that was typed, but not before a page."""
        return 0 if not self.fits else 34 if kind in self.fits else -36 if kind in EFFECT_KINDS else 0

    def landing(self, projects=3, commands=5):
        """Groups shown before anything is typed: what was used on this kind of item, or recent projects and commands."""
        if self.starters and self.fits:
            return self.starters
        recent = [hit for hit in self.hits if hit.kind == '工程'][:projects]
        by_id = {hit.ident: hit for hit in self.hits if hit.kind == '命令' and hit.ident}
        common = [by_id[ident] for ident in COMMON_COMMANDS if ident in by_id][:commands]
        return [(title, hits) for title, hits in (('最近工程', recent), *self.starters, ('常用命令', common)) if hits]


# ------------------------------------------------------------------ look

KIND_ICONS = {'工程': 'fa5s.folder', '命令': 'fa5s.bolt', '字幕': 'fa5s.closed-captioning', '素材': 'fa5s.photo-video',
              '术语': 'fa5s.book', '字效': 'fa5s.magic', '字幕动效': 'fa5s.font', '画面效果': 'fa5s.film', '过渡': 'fa5s.random',
              '功能': 'fa5s.th-large', 'AI': 'fa5s.robot'}
COMMAND_ICONS = {'split_at_playhead': 'fa5s.cut', 'export_video': 'fa5s.file-export', 'export_subtitles': 'fa5s.file-export',
                 'find_replace': 'fa5s.exchange-alt', 'find': 'fa5s.search', 'ai_palette': 'fa5s.magic',
                 'toggle_review': 'fa5s.check-double', 'save': 'fa5s.save', 'open_project': 'fa5s.folder-open',
                 'import_media': 'fa5s.file-import', 'undo': 'fa5s.undo', 'redo': 'fa5s.redo'}
ASSET_ICONS = {'bgm': 'fa5s.music', 'sfx': 'fa5s.volume-up', 'video': 'fa5s.film', 'green': 'fa5s.film',
               'sticker': 'fa5s.smile', 'image': 'fa5s.image'}
# Tile hue per kind: (dark theme, light theme).
KIND_HUES = {'工程': ('#7fb2f0', '#3d6f9e'), '字幕': ('#56d8c8', '#24857a'), '素材': ('#e8b866', '#9a6510'),
             '术语': ('#6fcf97', '#3b7a4f'), '字效': ('#b59cf0', '#6f52aa'), '字幕动效': ('#b59cf0', '#6f52aa'),
             '画面效果': ('#f09cc0', '#a8436e'), '过渡': ('#8fc7f0', '#3d6f9e'), 'AI': ('#f0c27f', '#8a5a12')}
VERBS = {'工程': '打开', '字幕': '跳到', '术语': '复制', '字效': '套用', '素材': '插入', '字幕动效': '套用', '画面效果': '套用', '过渡': '套用',
         '功能': '打开', 'AI': '打开'}

SHADOW = 18
RADIUS = 14
HEADER_H, ROW_H, BEST_H = 30, 46, 68
HEADER, ROW, BEST = range(3)
ROLE = Qt.ItemDataRole.UserRole + 1


def _theme():
    from ..design.theme_manager import theme_definition, theme_key
    return theme_definition(theme_key())


def _mix(a, b, amount):
    a, b = QColor(a), QColor(b)
    return QColor(round(a.red() + (b.red() - a.red()) * amount), round(a.green() + (b.green() - a.green()) * amount),
                  round(a.blue() + (b.blue() - a.blue()) * amount))


def palette_colors(theme=None):
    t = theme or _theme()
    dark = QColor(t.panel).lightness() < 128
    accent = QColor(t.accent)
    strong = accent.lighter(150) if dark and accent.lightness() < 150 else accent
    return {
        'dark': dark, 'panel': QColor(t.panel), 'foot': _mix(t.panel, t.app_background, .6 if dark else .5),
        'line': QColor(t.border), 'edge': QColor(t.border_strong), 'selected': QColor(t.selected),
        'hover': _mix(t.panel, t.selected, .45), 'text': QColor(t.text), 'text2': QColor(t.text_secondary),
        'muted': QColor(t.text_muted), 'accent': accent, 'strong': strong,
        'on_accent': QColor(getattr(t, 'text_on_accent', '') or '#ffffff'),
        'cap': _mix(t.panel, t.surface_elevated, .9), 'cap_edge': QColor(t.border),
    }


def kind_color(kind, colors):
    if kind == '命令':
        return colors['strong']
    dark, light = KIND_HUES.get(kind, ('#a69ba6', '#65645d'))
    return QColor(dark if colors['dark'] else light)


def _icon_pixmap(name, color, size, ratio):
    return _cached_icon(name, QColor(color).name(), size, round(float(ratio), 2))


@lru_cache(maxsize=256)
def _cached_icon(name, color, size, ratio):
    try:
        import qtawesome as qta
        return qta.icon(name, color=color).pixmap(QSize(size, size), ratio)
    except Exception:
        return None


def _font(base, pixels, bold=False):
    font = QFont(base)
    font.setPixelSize(pixels)
    font.setBold(bold)
    return font


def draw_caps(painter, right, center_y, keys, font, colors, *, on_accent=False):
    """Key caps ending at ``right``; returns the left edge."""
    from .shortcut_registry import display
    parts = [part for part in display(keys).split('+') if part] if isinstance(keys, str) else list(keys)
    metrics = QFontMetrics(font)
    widths = [max(20, metrics.horizontalAdvance(part) + 12) for part in parts]
    x = right - sum(widths) - 4 * (len(parts) - 1)
    left = x
    painter.setFont(font)
    for part, width in zip(parts, widths):
        rect = QRectF(x, center_y - 10, width, 20)
        if on_accent:
            painter.setPen(QPen(QColor(255, 255, 255, 70), 1))
            painter.setBrush(QColor(255, 255, 255, 40))
        else:
            painter.setPen(QPen(colors['cap_edge'], 1))
            painter.setBrush(colors['cap'])
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 5, 5)
        painter.setPen(colors['on_accent'] if on_accent else colors['text2'])
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, part)
        x += width + 4
    return left


def draw_marked(painter, rect, text, marked, font, color, mark_color):
    """Text elided to ``rect`` with the ``marked`` characters bold in ``mark_color``."""
    bold = QFont(font)
    bold.setBold(True)
    plain_metrics, bold_metrics = QFontMetrics(font), QFontMetrics(bold)
    advance = lambda index, char: (bold_metrics if index in marked else plain_metrics).horizontalAdvance(char)
    width = sum(advance(index, char) for index, char in enumerate(text))
    count = len(text)
    ellipsis = plain_metrics.horizontalAdvance('…')
    if width > rect.width():
        width = ellipsis
        count = 0
        for index, char in enumerate(text):
            step = advance(index, char)
            if width + step > rect.width():
                break
            width += step
            count = index + 1
    x = rect.left()
    baseline = rect.top() + (rect.height() + plain_metrics.ascent() - plain_metrics.descent()) / 2
    run, run_marked = '', None
    def flush():
        nonlocal x, run
        if run:
            painter.setFont(bold if run_marked else font)
            painter.setPen(mark_color if run_marked else color)
            painter.drawText(QPoint(round(x), round(baseline)), run)
            x += (bold_metrics if run_marked else plain_metrics).horizontalAdvance(run)
            run = ''
    for index in range(count):
        is_marked = index in marked
        if is_marked != run_marked:
            flush()
            run_marked = is_marked
        run += text[index]
    flush()
    if count < len(text):
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(QPoint(round(x), round(baseline)), '…')


class RowDelegate(QStyledItemDelegate):
    def __init__(self, palette):
        super().__init__(palette)
        self.palette_ = palette

    def sizeHint(self, option, index):
        kind = index.data(ROLE)[0]
        return QSize(option.rect.width(), {HEADER: HEADER_H, ROW: ROW_H, BEST: BEST_H}[kind])

    def paint(self, painter, option, index):
        data = index.data(ROLE)
        colors, base = self.palette_.colors, self.palette_.font()
        rect = QRectF(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if data[0] == HEADER:
            painter.setFont(_font(base, 12))
            painter.setPen(colors['muted'])
            painter.drawText(rect.adjusted(10, 6, -10, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, data[1])
            if data[2]:
                metrics = QFontMetrics(painter.font())
                note = metrics.elidedText(data[2], Qt.TextElideMode.ElideRight, int(rect.width()) - 40 - metrics.horizontalAdvance(data[1]))
                painter.drawText(rect.adjusted(10, 6, -10, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, note)
            painter.restore()
            return
        hit = self.palette_.hits[data[1]]
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        card = rect.adjusted(0, 1, 0, -1)
        best = data[0] == BEST
        if best:
            gradient = QLinearGradient(card.topLeft(), card.topRight())
            first, last = QColor(colors['accent']), QColor(colors['accent'])
            first.setAlphaF(.30 if selected else .20)
            last.setAlphaF(.10 if selected else .05)
            gradient.setColorAt(0, first)
            gradient.setColorAt(1, last)
            painter.setPen(QPen(QColor(colors['accent']).lighter(110) if selected else colors['line'], 1))
            painter.setBrush(gradient)
            painter.drawRoundedRect(card.adjusted(.5, .5, -.5, -.5), 11, 11)
        elif selected or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors['selected'] if selected else colors['hover'])
            painter.drawRoundedRect(card, 9, 9)
            if selected:
                painter.setBrush(colors['strong'])
                painter.drawRoundedRect(QRectF(card.left(), card.top() + 11, 3, card.height() - 22), 1.5, 1.5)
        # Kind tile.
        hue = kind_color(hit.kind, colors)
        tile_size = 40 if best else 30
        tile = QRectF(card.left() + (14 if best else 10), card.center().y() - tile_size / 2, tile_size, tile_size)
        fill = QColor(hue)
        fill.setAlphaF(.16 if colors['dark'] else .13)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(tile, 10 if best else 8, 10 if best else 8)
        icon = hit.icon or KIND_ICONS.get(hit.kind, 'fa5s.circle')
        size = 18 if best else 14
        pixmap = _icon_pixmap(icon, hue, size, painter.device().devicePixelRatioF())
        if pixmap is not None and not pixmap.isNull():
            painter.drawPixmap(QRectF(tile.center().x() - size / 2, tile.center().y() - size / 2, size, size).toRect(), pixmap)
        # Right side.
        right = card.right() - 12
        caps_font = _font(base, 11)
        center = card.center().y()
        if best:
            verb = str(tr(VERBS.get(hit.kind, '执行')))
            label_font = _font(base, 13, True)
            caps_width = 22
            width = QFontMetrics(label_font).horizontalAdvance(verb) + caps_width + 30
            pill = QRectF(right - width, center - 17, width, 34)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors['accent'])
            painter.drawRoundedRect(pill, 9, 9)
            painter.setFont(label_font)
            painter.setPen(colors['on_accent'])
            painter.drawText(pill.adjusted(12, 0, -(caps_width + 14), 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, verb)
            draw_caps(painter, pill.right() - 9, center, ['↵'], caps_font, colors, on_accent=True)
            right = pill.left() - 12
        elif selected:
            verb = str(tr(VERBS.get(hit.kind, '执行')))
            left = draw_caps(painter, right, center, ['↵'], caps_font, colors)
            painter.setFont(_font(base, 12))
            painter.setPen(colors['text2'])
            metrics = QFontMetrics(painter.font())
            painter.drawText(QRectF(left - 6 - metrics.horizontalAdvance(verb), card.top(), metrics.horizontalAdvance(verb), card.height()),
                             Qt.AlignmentFlag.AlignVCenter, verb)
            right = left - 12 - metrics.horizontalAdvance(verb)
        if not best and hit.shortcut:
            right = draw_caps(painter, right, center, hit.shortcut, caps_font, colors) - 12
        elif not best and hit.hint and not selected:
            painter.setFont(_font(base, 11))
            painter.setPen(colors['muted'])
            metrics = QFontMetrics(painter.font())
            width = min(140, metrics.horizontalAdvance(hit.hint))
            painter.drawText(QRectF(right - width, card.top(), width, card.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                             metrics.elidedText(hit.hint, Qt.TextElideMode.ElideRight, width))
            right -= width + 12
        # Title and second line.
        left = tile.right() + (14 if best else 12)
        text_rect = QRectF(left, card.top(), max(10, right - left), card.height())
        marked = highlight_indices(hit.title, self.palette_.query.text()) if hit.marked is None else hit.marked
        note = hit.note
        if best:
            label = f"{tr('最佳匹配')} · {tr(hit.kind)}"
            painter.setFont(_font(base, 11))
            painter.setPen(colors['strong'])
            painter.drawText(QRectF(left, center - 27, text_rect.width(), 16), Qt.AlignmentFlag.AlignVCenter, label)
            draw_marked(painter, QRectF(left, center - 11, text_rect.width(), 22), hit.title, marked,
                        _font(base, 16, True), colors['text'], colors['strong'])
            if note:
                painter.setFont(_font(base, 11))
                painter.setPen(colors['muted'])
                painter.drawText(QRectF(left, center + 11, text_rect.width(), 16), Qt.AlignmentFlag.AlignVCenter,
                                 QFontMetrics(painter.font()).elidedText(note, Qt.TextElideMode.ElideRight, int(text_rect.width())))
        else:
            title_font = _font(base, 14)
            if note:
                draw_marked(painter, QRectF(left, center - 19, text_rect.width(), 20), hit.title, marked,
                            title_font, colors['text'], colors['strong'])
                painter.setFont(_font(base, 11))
                painter.setPen(colors['muted'])
                painter.drawText(QRectF(left, center + 1, text_rect.width(), 17), Qt.AlignmentFlag.AlignVCenter,
                                 QFontMetrics(painter.font()).elidedText(note, Qt.TextElideMode.ElideRight, int(text_rect.width())))
            else:
                draw_marked(painter, text_rect, hit.title, marked, title_font, colors['text'], colors['strong'])
        painter.restore()


class _Footer(QWidget):
    HINTS = ((('↑', '↓'), '选择'), (('Space',), '预览'), (('Enter',), '执行'))

    def __init__(self, palette):
        super().__init__(palette)
        self.palette_ = palette
        self.setFixedHeight(40)

    def paintEvent(self, event):
        colors, base = self.palette_.colors, self.palette_.font()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        caps, label = _font(base, 11), _font(base, 12)
        metrics = QFontMetrics(label)
        center = self.height() / 2

        def hint(x, keys, text, *, align_right=False):
            cap_widths = sum(max(20, QFontMetrics(caps).horizontalAdvance(key) + 12) for key in keys) + 4 * (len(keys) - 1)
            total = cap_widths + 6 + metrics.horizontalAdvance(text)
            start = x - total if align_right else x
            draw_caps(painter, start + cap_widths, center, list(keys), caps, colors)
            painter.setFont(label)
            painter.setPen(colors['muted'])
            painter.drawText(QRectF(start + cap_widths + 6, 0, metrics.horizontalAdvance(text) + 2, self.height()),
                             Qt.AlignmentFlag.AlignVCenter, text)
            return start + total
        x = 16
        for keys, text in self.HINTS:
            x = hint(x, keys, str(tr(text))) + 18
        hint(self.width() - 16, ('Esc',), str(tr('关闭')), align_right=True)
        painter.end()


class _Results(QListWidget):
    def mouseReleaseEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and item == self.currentItem() and event.button() == Qt.MouseButton.LeftButton:
            data = item.data(ROLE)
            if data[0] != HEADER:
                panel = self.parentWidget()
                hit = panel.hits[data[1]]
                if VERBS.get(hit.kind) == '套用':
                    card = self.visualItemRect(item)
                    width = QFontMetrics(_font(panel.font(), 13, True)).horizontalAdvance(str(tr('套用'))) + 52
                    area = QRectF(card.right() - 12 - width, card.center().y() - 17, width, 34)
                    if area.contains(event.position()):
                        super().mouseReleaseEvent(event)
                        panel.execute()
                        return
        super().mouseReleaseEvent(event)

    def startDrag(self, actions):
        from PySide6.QtGui import QDrag
        from .palette_drop import mime_for
        panel = self.parentWidget()
        index = panel.current_index()
        if index < 0:
            return
        mime = mime_for(panel.hits[index].ident)
        if mime is None:
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        from ..system.qt_threads import native_action

        def deliver():
            # Windows OLE still owns the source window until exec returns.
            # Hiding that HWND could crash on the next native mouse move.
            if panel.away is not None:
                panel.away.finish()
                panel.away = None
            panel.player.stop()
            screens = QApplication.screens()
            panel.move(min(s.geometry().left() for s in screens) - panel.width() - 64,
                       min(s.geometry().top() for s in screens) - panel.height() - 64)
            try:
                drag.exec(Qt.DropAction.CopyAction)
            finally:
                import shiboken6
                if shiboken6.isValid(panel):
                    panel.reject()

        native_action(self, deliver)


class QuickPalette(QDialog):
    WIDTH, HEIGHT = 620, 500
    SMALL_WIDTH, SMALL_HEIGHT = 400, 330
    FULL_HINT = '搜工程、命令、功能、字幕、素材、动效、效果…（拼音也行）'
    SMALL_HINTS = {'caption': '给字幕加动效…', 'clip': '给片段加效果…', 'cut': '给剪接点加过渡…'}

    def __init__(self, catalog, parent=None, *, what='', acts_on='', upward=False, toggle_key=''):
        """``what``: the kind of item it stands beside ('caption', 'clip', 'cut'): the small box; '' the full panel.

        ``acts_on``: the word for that item. ``upward``: the line to type in is at the bottom and the results run up.
        """
        super().__init__(parent)
        bind_text(self, '万能秒搜', property='windowTitle')
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.catalog, self.small, self.acts_on = catalog, bool(what), acts_on
        self.upward, self.toggle_key, self.away = upward, toggle_key, None
        self.colors = palette_colors()
        self.hits = []
        self.more = ('', [])                     # (what was typed, groups the search engine found for it)
        self.setObjectName('quickPalette')
        self.resize((self.SMALL_WIDTH if self.small else self.WIDTH) + 2 * SHADOW,
                    (self.SMALL_HEIGHT if self.small else self.HEIGHT) + 2 * SHADOW)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        layout.setSpacing(0)

        self.bar = bar = QWidget(self)
        bar.setFixedHeight(46 if self.small else 58)
        row = QHBoxLayout(bar)
        row.setContentsMargins(14 if self.small else 18, 0, 14 if self.small else 18, 0)
        row.setSpacing(10 if self.small else 12)
        self.search_icon = QLabel(bar)
        self.search_icon.setFixedSize(18, 18)
        pixmap = _icon_pixmap('fa5s.search', self.colors['muted'], 16, self.devicePixelRatioF())
        if pixmap is not None:
            self.search_icon.setPixmap(pixmap)
        self.query = QLineEdit(bar)
        self.query.setObjectName('quickPaletteQuery')
        bind_text(self.query, self.SMALL_HINTS.get(what, self.FULL_HINT), property='placeholderText')
        self.query.setFrame(False)
        self.count = QLabel(bar)
        self.count.setObjectName('quickPaletteCount')
        row.addWidget(self.search_icon)
        row.addWidget(self.query, 1)
        row.addWidget(self.count)

        self.results = _Results(self)
        self.results.setDragEnabled(True)
        self.results.setObjectName('quickPaletteResults')
        self.results.setItemDelegate(RowDelegate(self))
        self.results.setMouseTracking(True)
        self.results.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.results.setUniformItemSizes(False)
        self.results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setFrameShape(QFrame.Shape.NoFrame)
        self.results.setMinimumHeight(1)
        self.details, self.player = QLabel(self), MediaPreview(self)
        self.details.setObjectName('quickPaletteDetails')
        self.details.setWordWrap(True)
        self.details.hide()
        self.footer = _Footer(self)
        self.footer.setVisible(not self.small)
        parts = [bar, self._divider(), self.results, self.details, self.player, self.footer]
        self.parts = parts[::-1] if upward else parts          # what is typed stays next to the pointer
        # The window keeps the size it got; the panel in it is as high as what it shows, from the typed line on.
        if upward:
            layout.addStretch(1)
        for widget in self.parts:
            layout.addWidget(widget, 1000 if widget is self.results else 0)
        if not upward:
            layout.addStretch(1)
        self._style()
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.query.installEventFilter(self)
        self.query.textChanged.connect(self.refresh)
        self.results.currentRowChanged.connect(self._changed)
        self.results.itemClicked.connect(self._clicked)
        self.results.itemDoubleClicked.connect(self._double_clicked)
        self.refresh('')

    def _divider(self):
        line = QFrame(self)
        line.setFixedHeight(1)
        line.setObjectName('quickPaletteDivider')
        return line

    def _style(self):
        # The Studio popup sheet paints QDialog / QWidget backgrounds, which would fill the
        # shadow margin of this translucent window, so the palette styles itself.
        c = self.colors
        self.setStyleSheet(f'QDialog#quickPalette {{ background: transparent; }}'
                           f'QDialog#quickPalette QLabel {{ color: {c["text2"].name()}; background: transparent; }}')
        self.query.setStyleSheet(f'QLineEdit#quickPaletteQuery {{ background: transparent; border: none; padding: 0;'
                                 f' color: {c["text"].name()}; font-size: {14 if self.small else 16}px;'
                                 f' selection-background-color: {c["selected"].name()}; }}')
        self.count.setStyleSheet(f'color: {c["muted"].name()}; font-size: 12px; background: transparent;')
        self.results.setStyleSheet(
            'QListWidget#quickPaletteResults { background: transparent; border: none; outline: none; padding: 4px 8px 8px 8px; }'
            'QListWidget#quickPaletteResults::item { background: transparent; border: none; }'
            f'QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 2px 4px 0; }}'
            f'QScrollBar::handle:vertical {{ background: {c["edge"].name()}; border-radius: 3px; min-height: 28px; }}'
            'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }'
            'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }')
        self.findChild(QFrame, 'quickPaletteDivider').setStyleSheet(f'background: {c["line"].name()}; border: none;')

    # ------------------------------------------------------------ content
    def _groups(self, text):
        """(best hit or None, [(header, note on its right, hits)]), nearest to the typed line first."""
        if not text.strip():
            return None, [(str(tr(title)), '', hits) for title, hits in
                          self.catalog.landing() or [('全部', self.catalog.search(''))]]
        found = self.catalog.search(text)
        groups = {}
        for hit in found[1:]:
            groups.setdefault(hit.kind, []).append(hit)
        return (found[0] if found else None,
                [(str(tr(kind)), str(tr('当前工程')) if kind == '字幕' else '', hits) for kind, hits in groups.items()]
                + (self.more[1] if self.more[0] == text else []))

    def refresh(self, text):
        self.player.stop()
        best, groups = self._groups(text)
        self.hits = ([best] if best else []) + [hit for _title, _note, hits in groups for hit in hits]
        rows, at = [], 0
        if best:
            rows.append([(BEST, 0)])
            at = 1
        for title, note, hits in groups:
            block = [(ROW, at + index) for index in range(len(hits))]
            at += len(hits)
            rows.append([(HEADER, title, note), *(reversed(block) if self.upward else block)])
        self.results.blockSignals(True)
        self.results.clear()
        first, height = -1, 12
        for data in (data for block in (reversed(rows) if self.upward else rows) for data in block):
            item = QListWidgetItem()
            if data[0] == HEADER:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            elif data[1] == 0:
                first = self.results.count()
            item.setData(ROLE, data)
            size = {HEADER: HEADER_H, ROW: ROW_H, BEST: BEST_H}[data[0]]
            height += size
            item.setSizeHint(QSize(0, size))
            self.results.addItem(item)
        self.results.setMaximumHeight(height if rows else 1)
        self.results.setCurrentRow(first)
        self.results.blockSignals(False)
        if self.upward:
            self.results.scrollToBottom()
        self.count.setText(self.acts_on if self.small else str(tr('{count} 项', count=len(self.hits))) if self.hits and text.strip() else '')
        self.say('' if self.hits else str(tr('没有匹配项')))

    def say(self, text, *, strong=False):
        """A line by the results: the preview's detail, or why a hit cannot run on what is selected."""
        colors = self.colors
        self.details.setStyleSheet(f'color: {colors["strong" if strong else "text2"].name()}; font-size: 12px;'
                                   ' background: transparent; padding: 8px 18px;')
        self.details.setText(text)
        self.details.setVisible(bool(text))
        self.update()

    def vault_ready(self, vault):
        self.catalog.vault = vault
        self._list_late(self.query.text())

    def _list_late(self, text):
        """What was found later joins the list, unless the user already went to a line, or reads why one cannot run."""
        if (self.isVisible() and not QApplication.mouseButtons() and text.strip() and self.current_index() <= 0 and
                not (self.hits and self.details.text())):
            self.refresh(text)

    def heard(self, text, groups):
        """The search engine's ``groups`` for ``text`` (palette_ask): they come later and go below what is listed."""
        self.more = (text, groups)
        if text == self.query.text():
            self._list_late(text)

    def current_index(self):
        item = self.results.currentItem()
        data = item.data(ROLE) if item is not None else None
        return data[1] if data and data[0] != HEADER else -1

    def _move(self, step):
        row = self.results.currentRow()
        count = self.results.count()
        candidate = row + step
        while 0 <= candidate < count:
            if self.results.item(candidate).data(ROLE)[0] != HEADER:
                self.results.setCurrentRow(candidate)
                return
            candidate += step
        if step < 0 and row > 0:
            self.results.scrollToTop()

    def _changed(self, index):
        self.player.stop()
        if self.hits:
            self.say('')

    def _clicked(self, item):
        if item.data(ROLE)[0] == HEADER:
            return
        self.query.setFocus()

    def _double_clicked(self, item):
        if item.data(ROLE)[0] != HEADER:
            self.execute()

    def preview(self):
        index = self.current_index()
        if index >= 0:
            hit = self.hits[index]
            self.say(hit.detail)
            if hit.media:
                self.player.play(hit.media, self.catalog.vault)

    def execute(self, *_):
        index = self.current_index()
        if index >= 0:
            hit = self.hits[index]
            reason = hit.check() if hit.check is not None else ''
            if reason:
                self.say(reason, strong=True)
                return
            action = hit.run
            self.accept()
            action()

    # ------------------------------------------------------------ window
    def stand(self, rect):
        """The panel (its shadow lies outside) takes ``rect`` of the screen."""
        self.setGeometry(rect.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))

    def panel_rect(self):
        self.layout().activate()
        shown = [part.geometry() for part in self.parts if not part.isHidden()]
        return QRectF(SHADOW, shown[0].top(), self.width() - 2 * SHADOW, shown[-1].bottom() + 1 - shown[0].top())

    def event(self, event):
        answer = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self.update()                        # the panel and its shadow are painted here, by this window
        return answer

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        panel = self.panel_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        steps = SHADOW
        for step in range(steps, 0, -2):
            shade = QColor(0, 0, 0, round(46 * (1 - step / steps) ** 2) + 2)
            painter.setBrush(shade)
            painter.drawRoundedRect(panel.adjusted(-step, -step + 4, step, step + 4), RADIUS + step, RADIUS + step)
        path = QPainterPath()
        path.addRoundedRect(panel, RADIUS, RADIUS)
        painter.fillPath(path, self.colors['panel'])
        if not self.small:
            painter.save()
            painter.setClipPath(path)
            footer = QRectF(self.footer.geometry())
            painter.fillRect(footer, self.colors['foot'])
            painter.setPen(QPen(self.colors['line'], 1))
            inner = footer.bottom() if self.upward else footer.top()
            painter.drawLine(QPointF(footer.left(), inner), QPointF(footer.right(), inner))
            painter.restore()
        painter.setPen(QPen(self.colors['edge'], 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(panel.adjusted(.5, .5, -.5, -.5), RADIUS, RADIUS)
        painter.end()

    def showEvent(self, event):
        super().showEvent(event)
        if self.away is None:
            self.away = ClickAway(self)

    def mousePressEvent(self, event):
        if not self.panel_rect().contains(event.position()):
            self.reject()
            return
        super().mousePressEvent(event)

    def hideEvent(self, event):
        self.player.stop()
        away, self.away = self.away, None
        if away is not None:
            away.closed()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if not event.modifiers():
                if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    self._move(1 if key == Qt.Key.Key_Down else -1)
                elif key == Qt.Key.Key_Space:
                    self.preview()
                elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self.execute()
                elif key == Qt.Key.Key_Escape:
                    self.reject()
                else:
                    return False
                return True
            if self.toggle_key and not event.isAutoRepeat() and self.toggle_key == QKeySequence(
                    event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText):
                self.reject()                    # the key that opened it closes it
                return True
        return super().eventFilter(watched, event)


def _clock(millis):
    seconds, ms = divmod(max(0, int(millis)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return (f'{hours}:{minutes:02d}:{seconds:02d}.{ms:03d}' if hours else f'{minutes:02d}:{seconds:02d}.{ms:03d}')


def _project_note(record, path):
    parts = []
    modified = str(record.get('modified') or '').replace('T', ' ')[:16]
    if modified:
        parts.append(modified)
    count = record.get('cue_count') or 0
    if count:
        parts.append(str(tr('{count} 条字幕', count=f'{int(count):,}')))
    if record.get('status') and record.get('status') != '可打开':
        parts.append(str(record['status']))
    return ' · '.join(parts) or Path(path).parent.name


class _Captions:
    """The project's captions as they stand now, indexed once the palette has been drawn, not before it opens."""

    def __init__(self, page):
        self.page, self.index, self.lines = page, None, ()

    def prepare(self):
        if self.index is None:
            from ..timeline.studio_edit_sequence import projected_cues
            self.lines = [(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in projected_cues(self.page.project)]
            self.index = CaptionIndex([(identity, start, text) for identity, start, _end, text, _speaker in self.lines])
        return self.index

    def search(self, query, limit=20):
        return self.prepare().search(query, limit)


def _warm(palette, captions, hits):
    """Makes ready what the first letter would wait for, a piece at a time between two drawn frames."""
    def pieces():
        if captions is not None:
            yield captions.prepare
            yield lambda: captions.search('zz')          # the pinyin of every caption
        for start in range(0, len(hits), 80):
            yield lambda: [hit.names() and hit.sounds() for hit in hits[start:start + 80]]
    work = pieces()
    # The dictionaries are normally loaded soon after a Chinese project opens (StudioReadiness). When
    # they are not, loading them here would stop the window for up to half a second, once per run.
    words = threading.Thread(target=lambda: __import__('pypinyin'), daemon=True, name='quick-search-pinyin')
    def step():
        if words.is_alive():
            QTimer.singleShot(15, palette, step)
        elif (piece := next(work, None)) is not None:
            piece()
            QTimer.singleShot(0, palette, step)
    def begin():
        words.start()
        step()
    QTimer.singleShot(30, palette, begin)


def studio_catalog(page, what=''):
    """``what``: the kind of item the search stands beside ('caption', 'clip', 'cut'); what fits it goes first."""
    from . import palette_effects
    from .ai_actions import ACTIONS
    from .ai_palette_ui import open_ai_palette
    from .palette_places import PLACES
    from .shortcut_registry import BY_ID
    from .studio_text_tools import glossary_pairs

    project, hits = page.project, []
    def jump(cue_id, millis):
        if page.project is project:
            page._seek(millis / 1000); page.select_cue(cue_id)
    if project:
        combo = getattr(page, 'style_preset', None)
        def apply(preset_id):
            if page.project is project:
                index = combo.findData(preset_id)
                if index < 0:
                    return
                combo.setCurrentIndex(index)
                combo.activated.emit(index)
        for index in range(combo.count() if combo is not None else 0):
            preset_id = combo.itemData(index)
            if preset_id:
                hits.append(Hit('字效', combo.itemText(index), str(tr('应用到当前选中的字幕')), lambda key=preset_id: apply(key),
                                ident='preset:' + str(preset_id), note=str(tr('字效预设 · 应用到选中的字幕'))))
        for name, recipe in project.style_recipes.items():
            if isinstance(recipe, dict):
                hits.append(Hit('字效', str(recipe.get('name') or name), str(tr('应用工程中的字效配方')),
                                lambda recipe=recipe, name=name: page._apply_saved_ai_style(recipe, name) if page.project is project else None,
                                ident='recipe:' + str(name), note=str(tr('工程里的字效配方'))))
        hits.extend(palette_effects.hits(page))
        for place in PLACES:
            hits.append(Hit('功能', str(tr(place.title)), str(tr(place.note)), lambda place=place: place.open(page),
                            (place.title, *aliases('place:' + place.id)), ident='place:' + place.id,
                            note=str(tr(place.note)), icon=place.icon))
        for action in ACTIONS:
            hits.append(Hit('AI', str(tr(action.title)), str(tr(action.caption)),
                            lambda action=action: open_ai_palette(page).query.setText(action.title),
                            (action.title, *action.aliases), ident='ai:' + action.id, note=str(tr(action.caption)), icon=action.icon))
    # None: with the project it walks every caption and takes nothing from them.
    for alias, term in glossary_pairs(None):
        hits.append(Hit('术语', term, str(tr('{alias} → {term}（回车复制，不修改字幕）', alias=alias, term=term)),
                        lambda term=term: QApplication.clipboard().setText(term), (alias,),
                        note=str(tr('{alias} → {term} · 回车复制', alias=alias, term=term))))
    for record in page.recent_project_records():
        path = str(record.get('path') or '')
        if path:
            hits.append(Hit('工程', str(record.get('display_name') or record.get('name') or Path(path).stem), path,
                            lambda path=path: page.open_project(path), (Path(path).stem,), note=_project_note(record, path)))
    for identifier, callback in page._command_callbacks.items():
        if identifier in BY_ID and identifier != 'quick_palette':
            action = BY_ID[identifier]
            hits.append(Hit('命令', str(tr(action.label)), f'{tr(action.category)} · {page._shortcut_key_text(identifier)}', callback,
                            (action.label, identifier, *aliases('command:' + identifier)),
                            ident=identifier, note=str(tr(action.category)), shortcut=page._shortcut_values.get(identifier, ''),
                            icon=COMMAND_ICONS.get(identifier, '')))
    by_ident = {hit.ident: hit for hit in hits if hit.ident}
    if what:
        starters = palette_effects.starters(what, by_ident)
        fits = {palette_effects.FITS[what]} | ({'字效'} if what == 'caption' else set())
    else:
        used = [by_ident[ident] for ident in palette_effects.recent() if ident in by_ident][:3]
        starters, fits = [('最近用过的效果', used)] if used else [], ()
    panel = page.media_pool_panel.vault_panel
    return Catalog(hits, panel.vault if panel is not None else None, lambda path: queue_insert(page, path),
                   captions=_Captions(page) if project else None, jump=jump, starters=starters, fits=fits)


class _VaultOpener(QObject):
    """Opens the 本机素材库 index off the window's thread: the first time that took up to half a second."""
    opened = Signal()

    def __init__(self, page, palette):
        super().__init__(palette)
        self.opened.connect(lambda: palette.vault_ready(page.media_pool_panel.ensure_vault().vault))
        threading.Thread(target=self._open, daemon=True, name='quick-search-vault').start()

    def _open(self):
        from .local_asset_vault import AssetVault
        try:
            AssetVault()
            self.opened.emit()
        except (OSError, RuntimeError):      # RuntimeError: the palette is closed already
            pass


def open_palette(page):
    """Open above the current material or timeline. A second invocation closes it."""
    from . import palette_ask, palette_effects
    from PySide6.QtCore import QRect
    from .palette_place import above_timeline, screen_area
    current = getattr(page, '_quick_palette', None)
    if current is not None:
        current.reject()
        return None
    pick = palette_effects.picked(page)
    width, height = ((QuickPalette.SMALL_WIDTH, QuickPalette.SMALL_HEIGHT) if pick.what
                     else (QuickPalette.WIDTH, QuickPalette.HEIGHT))
    item, x = palette_effects.anchor(page, pick, width)
    window = page.window()
    area = screen_area(QPoint(x, item.top()))
    bounds = area.intersected(QRect(window.mapToGlobal(QPoint()), window.size()))
    spot = above_timeline(item, x, width, height, bounds if not bounds.isEmpty() else area, SHADOW)
    catalog = studio_catalog(page, pick.what)
    dialog = page._quick_palette = QuickPalette(
        catalog, page, what=pick.what, acts_on=palette_effects.label(pick), upward=spot.upward,
        toggle_key=page._shortcut_values.get('quick_palette', ''))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.finished.connect(lambda _answer: setattr(page, '_quick_palette', None))
    dialog.stand(spot.rect)
    dialog.show(); dialog.raise_(); dialog.activateWindow(); dialog.query.setFocus()
    _warm(dialog, catalog.captions, catalog.hits)
    palette_ask.attach(page, dialog, catalog.captions)
    if catalog.vault is None:
        _VaultOpener(page, dialog)
    return dialog


TOOL_KEYS = ('quick_palette', 'ai_palette', 'screen_pin', 'screen_translate', 'operation_history', 'clipboard_history')
GLOBAL_HOTKEYS_ENABLED = False


def _focused(page):
    return (page.isVisible() and QApplication.activeWindow() == page.window()
            and QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None
            and not getattr(page, '_studio_ime_composing', False) and not page._native_keys_blocked())


class WorkbenchKeys(QObject):
    def __init__(self, page):
        super().__init__(page)
        from .local_asset_vault import tools_dir
        self.page, self.preference = page, tools_dir() / 'double-control.enabled'
        self.enabled, self.armed, self.elapsed = self.preference.is_file(), False, QElapsedTimer()
        listen(self, (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease,
                      QEvent.Type.ApplicationDeactivate, QEvent.Type.WindowDeactivate))

    def set_enabled(self, enabled):
        try:
            if enabled:
                self.preference.parent.mkdir(parents=True, exist_ok=True)
                self.preference.touch()
            else:
                self.preference.unlink(missing_ok=True)
        except OSError as error:
            self.page._show_studio_hint(f'无法保存双击 Ctrl 设置：{error}')
        else:
            self.enabled = enabled
        self.armed = False
        self.elapsed.invalidate()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.ApplicationDeactivate, QEvent.Type.WindowDeactivate):
            self.armed = False
            self.elapsed.invalidate()
            return False
        modified = kind != QEvent.Type.KeyRelease and bool(event.modifiers())
        if not (modified or self.enabled) or not isinstance(watched, QWidget) or watched is not QApplication.focusWidget():
            return False
        if (watched is not self.page and not self.page.isAncestorOf(watched)) or not _focused(self.page):
            return False
        if modified:
            sequence = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
            command = self.page._shortcut_lookup.get(sequence)
            if command in TOOL_KEYS:
                self.armed = False
                self.elapsed.invalidate()
                if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    self.page._command_callbacks[command]()
                event.accept()
                return True
        if not self.enabled or kind == QEvent.Type.ShortcutOverride:
            return False
        if event.key() != Qt.Key.Key_Control or event.modifiers() & ~Qt.KeyboardModifier.ControlModifier:
            self.armed = False
            self.elapsed.invalidate()
        elif not event.isAutoRepeat():
            if kind == QEvent.Type.KeyPress:
                self.armed = True
            elif self.armed:
                self.armed = False
                if self.elapsed.isValid() and self.elapsed.elapsed() <= QApplication.doubleClickInterval():
                    self.elapsed.invalidate()
                    open_palette(self.page)
                    return True
                self.elapsed.start()
        return False


def install_editor_tools(page):
    from ..timeline.pip_keyframes import integrate_preview
    from ..timeline.timeline_markers import MarkerColors, Shuttle
    from .asset_vault_ui import VaultDrop
    from .clipboard_history import ClipboardListener
    from .palette_key import PaletteKey
    page.vault_drop = VaultDrop(page, page.timeline)
    page.marker_colors = MarkerColors(page.timeline, page.undo_stack)
    page.editor_shuttle = Shuttle(page)
    integrate_preview(page)
    page.clipboard_listener = ClipboardListener(page)
    page.double_control = WorkbenchKeys(page)
    page.palette_key = PaletteKey(page)


def editor_callbacks(page):
    from . import clipboard_history, history_drawer_ui, screen_pin_tool, screen_translate_tool
    from .ai_palette_ui import open_ai_palette
    from ..timeline import timeline_markers

    def pip_action(pop):
        from ..timeline import pip_keyframes
        return (pip_keyframes.apply_pop if pop else pip_keyframes.edit_keyframes)(page)

    callbacks = {
        'quick_palette': lambda: open_palette(page), 'ai_palette': lambda: open_ai_palette(page),
        'operation_history': lambda: history_drawer_ui.open_history(page),
        'clipboard_history': lambda: clipboard_history.open_clipboard(page), 'copy_style': lambda: clipboard_history.copy_style(page),
        'copy_fragment': lambda: clipboard_history.copy_clip(page), 'screen_pin': lambda: screen_pin_tool.capture_screen(page),
        'screen_translate': lambda: screen_translate_tool.translate_screen(page),
        'pin_frame': lambda: screen_pin_tool.capture_video(page),
        'pin_frame_region': lambda: screen_pin_tool.capture_video(page, region=True),
        'restore_pins': lambda: screen_pin_tool.restore_pins(page),
        'add_marker': lambda: timeline_markers.add_or_edit(page), 'previous_marker': lambda: timeline_markers.jump_marker(page, -1),
        'next_marker': lambda: timeline_markers.jump_marker(page, 1), 'pip_keyframes': lambda: pip_action(False), 'pip_pop': lambda: pip_action(True),
    }
    for command, direction in (('reverse', -1), ('pause', 0), ('forward', 1)):
        callbacks[command] = lambda direction=direction: page.editor_shuttle.run(direction)
    return callbacks


def add_tools_menu(page, parent_menu):
    from .shortcut_registry import BY_ID
    menu = parent_menu.addMenu('剪辑与桌面工具')
    from .palette_places import open_clip_retime
    menu.addAction(str(tr('片段变速与音高…'))).triggered.connect(lambda: open_clip_retime(page))
    for group in (TOOL_KEYS, ('pin_frame', 'pin_frame_region', 'restore_pins', 'copy_fragment'),
                  ('add_marker', 'previous_marker', 'next_marker', 'pip_keyframes', 'pip_pop')):
        if menu.actions():
            menu.addSeparator()
        for key in group:
            text = BY_ID[key].label
            binding = page._shortcut_values.get(key, '')
            action = menu.addAction(f'{text}\t{binding}' if binding else text)
            action.triggered.connect(lambda _checked=False, key=key: page._command_callbacks[key]())
    menu.addSeparator()
    gesture = menu.addAction('窗口内双击 Ctrl 打开秒搜')
    gesture.setCheckable(True)
    gesture.setChecked(page.double_control.enabled)
    gesture.toggled.connect(page.double_control.set_enabled)
    return menu
