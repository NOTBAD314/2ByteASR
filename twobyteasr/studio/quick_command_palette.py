"""Keyboard search across Studio's local sources. Preview never executes a command.

2026-12-04 (user: the window had a Windows title bar, no emphasis, rows ran together and it felt
intimidating; three drafts, picked 「A＋C 合并」): a frameless rounded panel with its own shadow.
Empty, it lists recent projects and common commands under group headers; typing shows the first
hit as a large 「最佳匹配」 card and the rest grouped by kind, with the matched characters (pinyin
too) highlighted. Every row has a kind tile, a second line and its shortcut on the right.
"""
from dataclasses import dataclass, field
from functools import lru_cache
from heapq import nsmallest
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ..design.app_events import listen
from .asset_vault_ui import MediaPreview, queue_insert
from .local_asset_vault import match_score, normalized, search_keys


@dataclass
class Hit:
    kind: str
    title: str
    detail: str
    run: object
    aliases: tuple = ()
    media: dict | None = None
    ident: str = ''          # command id, for the common-command list
    note: str = ''           # second line under the title
    shortcut: str = ''       # key caps on the right (commands)
    hint: str = ''           # muted text on the right (time, source)
    icon: str = ''           # icon name; the kind's icon when empty
    keys: tuple = field(init=False, repr=False)

    def __post_init__(self):
        self.keys = tuple(search_keys(text) for text in (self.title, *self.aliases) if text)


COMMON_COMMANDS = ('split_at_playhead', 'export_video', 'export_subtitles', 'find_replace', 'ai_palette', 'toggle_review')


class Catalog:
    def __init__(self, hits=(), vault=None, insert=None):
        self.hits, self.vault, self.insert = list(hits), vault, insert

    def search(self, text, limit=60):
        query = normalized(text)
        ranked = [(max(match_score(query, keys) for keys in hit.keys), hit) for hit in self.hits if hit.keys]
        if self.vault:
            for row in self.vault.search(query, limit=limit):
                path = row['path']
                ranked.append((row['score'], Hit('素材', Path(path).stem, path,
                               lambda path=path: self.insert(path), media=row,
                               note=Path(path).parent.name, icon=ASSET_ICONS.get(row.get('kind'), ''))))
        matches = (pair for pair in ranked if pair[0] >= 0)
        return [hit for _, hit in nsmallest(limit, matches, key=lambda pair: (-pair[0], pair[1].title.casefold()))]

    def landing(self, projects=3, commands=5):
        """Groups shown before anything is typed: recent projects, then common commands."""
        recent = [hit for hit in self.hits if hit.kind == '工程'][:projects]
        by_id = {hit.ident: hit for hit in self.hits if hit.kind == '命令' and hit.ident}
        common = [by_id[ident] for ident in COMMON_COMMANDS if ident in by_id][:commands]
        return [(title, hits) for title, hits in (('最近工程', recent), ('常用命令', common)) if hits]


# ------------------------------------------------------------------ look

KIND_ICONS = {'工程': 'fa5s.folder', '命令': 'fa5s.bolt', '字幕': 'fa5s.closed-captioning', '素材': 'fa5s.photo-video',
              '术语': 'fa5s.book', '字效': 'fa5s.magic'}
COMMAND_ICONS = {'split_at_playhead': 'fa5s.cut', 'export_video': 'fa5s.file-export', 'export_subtitles': 'fa5s.file-export',
                 'find_replace': 'fa5s.exchange-alt', 'find': 'fa5s.search', 'ai_palette': 'fa5s.magic',
                 'toggle_review': 'fa5s.check-double', 'save': 'fa5s.save', 'open_project': 'fa5s.folder-open',
                 'import_media': 'fa5s.file-import', 'undo': 'fa5s.undo', 'redo': 'fa5s.redo'}
ASSET_ICONS = {'bgm': 'fa5s.music', 'sfx': 'fa5s.volume-up', 'video': 'fa5s.film', 'green': 'fa5s.film',
               'sticker': 'fa5s.smile', 'image': 'fa5s.image'}
# Tile hue per kind: (dark theme, light theme).
KIND_HUES = {'工程': ('#7fb2f0', '#3d6f9e'), '字幕': ('#56d8c8', '#24857a'), '素材': ('#e8b866', '#9a6510'),
             '术语': ('#6fcf97', '#3b7a4f'), '字效': ('#b59cf0', '#6f52aa')}
VERBS = {'工程': '打开', '字幕': '跳到', '术语': '复制', '字效': '应用', '素材': '插入'}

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


def highlight_indices(text, query):
    """Character positions of ``text`` that ``query`` matched: plain, pinyin initials or pinyin."""
    query = normalized(query)
    if not query or not text:
        return set()
    lower = text.casefold()
    at = lower.find(query)
    if at >= 0 and len(lower) == len(text):
        return set(range(at, at + len(query)))
    if not any('㐀' <= char <= '鿿' for char in text):
        return set()
    from pypinyin import lazy_pinyin
    parts = [part.casefold() for part in lazy_pinyin(text, errors=lambda chunk: list(chunk))]
    if len(parts) != len(text):
        return set()
    initials = ''.join(part[:1] or ' ' for part in parts)
    at = initials.find(query)
    if at >= 0:
        return set(range(at, at + len(query)))
    roman, starts = '', []
    for part in parts:
        starts.append(len(roman))
        roman += part
    at = roman.find(query)
    if at < 0:
        return set()
    end = at + len(query)
    return {index for index, start in enumerate(starts) if start < end and start + len(parts[index]) > at}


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
                painter.drawText(rect.adjusted(10, 6, -10, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, data[2])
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
            verb = VERBS.get(hit.kind, '执行')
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
            verb = VERBS.get(hit.kind, '执行')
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
        marked = highlight_indices(hit.title, self.palette_.query.text())
        note = hit.note
        if best:
            label = f'最佳匹配 · {hit.kind}'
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
            x = hint(x, keys, text) + 18
        hint(self.width() - 16, ('Esc',), '关闭', align_right=True)
        painter.end()


class QuickPalette(QDialog):
    WIDTH = 620

    def __init__(self, catalog, parent=None):
        super().__init__(parent)
        self.setWindowTitle('万能秒搜')
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.catalog = catalog
        self.colors = palette_colors()
        self.hits = []
        self.setObjectName('quickPalette')
        self.resize(self.WIDTH + 2 * SHADOW, 500 + 2 * SHADOW)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        layout.setSpacing(0)

        bar = QWidget(self)
        bar.setFixedHeight(58)
        row = QHBoxLayout(bar)
        row.setContentsMargins(18, 0, 18, 0)
        row.setSpacing(12)
        self.search_icon = QLabel(bar)
        self.search_icon.setFixedSize(18, 18)
        pixmap = _icon_pixmap('fa5s.search', self.colors['muted'], 16, self.devicePixelRatioF())
        if pixmap is not None:
            self.search_icon.setPixmap(pixmap)
        self.query = QLineEdit(bar)
        self.query.setObjectName('quickPaletteQuery')
        self.query.setPlaceholderText('搜工程、命令、字幕、素材、术语、字效…（拼音也行）')
        self.query.setFrame(False)
        self.count = QLabel(bar)
        self.count.setObjectName('quickPaletteCount')
        row.addWidget(self.search_icon)
        row.addWidget(self.query, 1)
        row.addWidget(self.count)

        self.results = QListWidget(self)
        self.results.setObjectName('quickPaletteResults')
        self.results.setItemDelegate(RowDelegate(self))
        self.results.setMouseTracking(True)
        self.results.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.results.setUniformItemSizes(False)
        self.results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setFrameShape(QFrame.Shape.NoFrame)
        self.details, self.player = QLabel(self), MediaPreview(self)
        self.details.setObjectName('quickPaletteDetails')
        self.details.setWordWrap(True)
        self.details.hide()
        self.footer = _Footer(self)
        for widget in (bar, self._divider(), self.results, self.details, self.player, self.footer):
            layout.addWidget(widget)
        layout.setStretch(2, 1)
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
                                 f' color: {c["text"].name()}; font-size: 16px; selection-background-color: {c["selected"].name()}; }}')
        self.count.setStyleSheet(f'color: {c["muted"].name()}; font-size: 12px; background: transparent;')
        self.details.setStyleSheet(f'color: {c["text2"].name()}; font-size: 12px; background: transparent; padding: 4px 18px 8px 18px;')
        self.results.setStyleSheet(
            'QListWidget#quickPaletteResults { background: transparent; border: none; outline: none; padding: 4px 8px 8px 8px; }'
            'QListWidget#quickPaletteResults::item { background: transparent; border: none; }'
            f'QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 2px 4px 0; }}'
            f'QScrollBar::handle:vertical {{ background: {c["edge"].name()}; border-radius: 3px; min-height: 28px; }}'
            'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }'
            'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }')
        self.findChild(QFrame, 'quickPaletteDivider').setStyleSheet(f'background: {c["line"].name()}; border: none;')

    # ------------------------------------------------------------ content
    def refresh(self, text):
        self.player.stop()
        self.results.clear()
        rows = []
        if text.strip():
            found = self.catalog.search(text)
            if found:
                rows.append((BEST, found[0], ''))
                order, groups = [], {}
                for hit in found[1:]:
                    if hit.kind not in groups:
                        order.append(hit.kind)
                        groups[hit.kind] = []
                    groups[hit.kind].append(hit)
                for kind in order:
                    rows.append((HEADER, kind, '当前工程' if kind == '字幕' else ''))
                    rows.extend((ROW, hit, '') for hit in groups[kind])
            self.count.setText(f'{len(found)} 项' if found else '')
        else:
            groups = self.catalog.landing() or [('全部', self.catalog.search(''))]
            for title, hits in groups:
                rows.append((HEADER, title, ''))
                rows.extend((ROW, hit, '') for hit in hits)
            self.count.setText('')
        self.hits = []
        first = -1
        for kind, value, extra in rows:
            item = QListWidgetItem()
            if kind == HEADER:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setData(ROLE, (HEADER, value, extra))
            else:
                item.setData(ROLE, (kind, len(self.hits)))
                self.hits.append(value)
                if first < 0:
                    first = self.results.count()
            item.setSizeHint(QSize(0, {HEADER: HEADER_H, ROW: ROW_H, BEST: BEST_H}[kind]))
            self.results.addItem(item)
        self.results.setCurrentRow(first)
        if not self.hits:
            self.details.setText('没有匹配项')
            self.details.show()
        else:
            self.details.hide()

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
            self.details.setText('')
            self.details.hide()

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
            self.details.setText(hit.detail)
            self.details.setVisible(bool(hit.detail))
            if hit.media:
                self.player.play(hit.media, self.catalog.vault)

    def execute(self, *_):
        index = self.current_index()
        if index >= 0:
            action = self.hits[index].run
            self.accept()
            action()

    # ------------------------------------------------------------ window
    def panel_rect(self):
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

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
        painter.save()
        painter.setClipPath(path)
        footer = QRectF(panel.left(), panel.bottom() - self.footer.height(), panel.width(), self.footer.height())
        painter.fillRect(footer, self.colors['foot'])
        painter.setPen(QPen(self.colors['line'], 1))
        painter.drawLine(footer.topLeft(), footer.topRight())
        painter.restore()
        painter.setPen(QPen(self.colors['edge'], 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(panel.adjusted(.5, .5, -.5, -.5), RADIUS, RADIUS)
        painter.end()

    def showEvent(self, event):
        owner = self.parentWidget()
        host = owner.window() if owner is not None else None
        if host is not None and host.isVisible():
            frame = host.geometry()
            x = frame.center().x() - self.width() // 2
            y = frame.top() + max(24, round(frame.height() * .12)) - SHADOW
            self.move(x, y)
        super().showEvent(event)

    def mousePressEvent(self, event):
        if not self.panel_rect().contains(event.position()):
            self.reject()
            return
        super().mousePressEvent(event)

    def hideEvent(self, event):
        self.player.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and not event.modifiers():
            key = event.key()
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
        parts.append(f'{int(count):,} 条字幕')
    if record.get('status') and record.get('status') != '可打开':
        parts.append(str(record['status']))
    return ' · '.join(parts) or Path(path).parent.name


def studio_catalog(page):
    from ..timeline.studio_edit_sequence import projected_cues
    from .shortcut_registry import BY_ID
    from .studio_text_tools import glossary_pairs
    from PySide6.QtWidgets import QApplication

    project, hits = page.project, []
    def jump(cue_id, millis):
        if page.project is project:
            page._seek(millis / 1000); page.select_cue(cue_id)
    if project:
        for cue in projected_cues(project):
            if cue.text:
                hits.append(Hit('字幕', cue.text, f'{cue.start_ms / 1000:.3f} s · {cue.text}',
                                lambda cue=cue: jump(cue.id, cue.start_ms), note=_clock(cue.start_ms)))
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
                hits.append(Hit('字效', combo.itemText(index), '应用到当前选中的字幕', lambda key=preset_id: apply(key),
                                note='字效预设 · 应用到选中的字幕'))
        for name, recipe in project.style_recipes.items():
            if isinstance(recipe, dict):
                hits.append(Hit('字效', str(recipe.get('name') or name), '应用工程中的字效配方',
                                lambda recipe=recipe, name=name: page._apply_saved_ai_style(recipe, name) if page.project is project else None,
                                note='工程里的字效配方'))
    for alias, term in glossary_pairs(project):
        hits.append(Hit('术语', term, f'{alias} → {term}（回车复制，不修改字幕）',
                        lambda term=term: QApplication.clipboard().setText(term), (alias,), note=f'{alias} → {term} · 回车复制'))
    for record in page.recent_project_records():
        path = str(record.get('path') or '')
        if path:
            hits.append(Hit('工程', str(record.get('display_name') or record.get('name') or Path(path).stem), path,
                            lambda path=path: page.open_project(path), (Path(path).stem,), note=_project_note(record, path)))
    for identifier, callback in page._command_callbacks.items():
        if identifier in BY_ID and identifier != 'quick_palette':
            action = BY_ID[identifier]
            hits.append(Hit('命令', action.label, f'{action.category} · {page._shortcut_key_text(identifier)}', callback, (identifier,),
                            ident=identifier, note=action.category, shortcut=page._shortcut_values.get(identifier, ''),
                            icon=COMMAND_ICONS.get(identifier, '')))
    vault = page.media_pool_panel.ensure_vault().vault
    return Catalog(hits, vault, lambda path: queue_insert(page, path))


def open_palette(page):
    dialog = QuickPalette(studio_catalog(page), page)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.open(); dialog.query.setFocus()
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
    page.vault_drop = VaultDrop(page, page.timeline)
    page.marker_colors = MarkerColors(page.timeline, page.undo_stack)
    page.editor_shuttle = Shuttle(page)
    integrate_preview(page)
    page.clipboard_listener = ClipboardListener(page)
    page.double_control = WorkbenchKeys(page)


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
