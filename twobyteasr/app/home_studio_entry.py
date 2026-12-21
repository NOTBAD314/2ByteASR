"""字幕工作台 on the home page: its name, pictures of recent projects (or the user's own) and the two ways in.

What the pictures show and when they change is ``home_showcase.Showcase``'s business; here they are painted and
placed.
"""
import os
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal, QTimer,
                            QVariantAnimation)
from PySide6.QtGui import (QColor, QFontMetrics, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRegion)
from PySide6.QtWidgets import QFrame, QSizePolicy, QToolButton, QWidget

from .home_language_panel import TitleTile
from .home_paint import CARD_RADIUS, FRAME_RADIUS, PlateMixin, body_font, draw_glyph, fitted_size, paint_focus
from .ui_zoom import px as _zpx  # painted text follows the interface zoom
from ..design.home_colours import home_colours
from ..design.ui_motion import reduced_motion

from ..i18n import bind_text


def studio_paper_colors(theme):
    """The entrance shares the active theme, including its painted motif."""
    # 2026-10-14: each theme states its card colors in ui_theme.THEME_TRAITS
    # (studio_paper); themes that do not get a quiet brand wash over the card.
    return theme.studio_paper


def latest_studio_entry(records):
    """Use recent-open order and the same canonical cover as the project library."""
    for item in records if isinstance(records, list) else []:
        record = item if isinstance(item, dict) else {"path": str(item)}
        value = str(record.get("path") or "")
        project = Path(value)
        if not value or not project.is_file():
            continue
        canonical = project.parent / "preview" / "project-cover.jpg"
        cover_value = str(record.get("cover_path") or "")
        cover = Path(cover_value) if cover_value else None
        if cover and not cover.is_absolute():
            cover = project.parent / cover
        if canonical.is_file():
            cover = canonical
        from ..projects.project_display_name import display_project_name
        return display_project_name(record, read=False), str(cover) if cover else ""
    return "", ""


def _edited_text(record) -> str:
    from datetime import datetime
    for key in ("last_opened", "modified", "updated_at"):
        raw = str(record.get(key) or "")
        try:
            stamp = datetime.fromisoformat(raw) if raw else None
        except ValueError:
            stamp = None
        if stamp is not None:
            return (stamp.astimezone() if stamp.tzinfo else stamp).strftime("%m-%d %H:%M")
    return ""


def recent_studio_entries(records, limit=12):
    """Openable recent projects in recent-open order, with the library's cover rule."""
    entries = []
    seen = set()
    for item in records if isinstance(records, list) else []:
        record = item if isinstance(item, dict) else {"path": str(item)}
        path = str(record.get("path") or "")
        if not path:
            continue
        key = os.path.normcase(os.path.normpath(path))
        if key in seen:
            continue
        seen.add(key)
        from ..projects.project_display_name import display_project_name
        name = display_project_name(record, read=False)
        cover = str(record.get("cover_path") or "")
        entries.append({"path": str(record.get("path") or ""), "name": name, "cover": cover,
                        "count": int(record.get("cue_count", 0) or 0), "edited": _edited_text(record),
                        "duration_ms": int(record.get("duration_ms", 0) or 0)})
        if len(entries) >= limit:
            break
    return entries


def _load_cover(path, cache):
    """(key, QImage) for ``path``; reuses ``cache`` while mtime/size match."""
    try:
        stat = Path(path).stat() if path and Path(path).is_file() else None
        key = (path, stat.st_mtime_ns, stat.st_size) if stat else None
    except OSError:
        key = None
    if key == cache[0]:
        return cache
    image = QImage()
    if key:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(1280, 720, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
    return key, image


class _HoverButton(QToolButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def enterEvent(self, event):
        self._hovered = True
        self._update_hover()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._update_hover()
        super().leaveEvent(event)

    def _update_hover(self):
        self.update()


def _entry_meta(entry):
    from ..i18n import tr
    count = entry.get("count", 0)
    edited = entry.get("edited", "")
    return tr('{count} 条字幕 · {edited}', count=count, edited=edited) if edited else tr('{count} 条字幕', count=count)


def _paint_cover(p, rect, radius, image, ground):
    """``image`` fills the rounded ``rect``; without one its ground does. Leaves the painter clipped to it."""
    shape = QPainterPath()
    shape.addRoundedRect(rect, radius, radius)
    p.setClipPath(shape)
    if image.isNull():
        p.fillPath(shape, QColor(ground))
        return
    factor = max(rect.width() / image.width(), rect.height() / image.height())
    w, h = image.width() * factor, image.height() * factor
    p.drawImage(QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h), image)


class ChangePicturesButton(_HoverButton):
    """换图片: a small dark round button in the cover's corner, readable on any picture."""

    SIDE = 36

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("homeChangePictures")
        self.setProperty("uiZoomOwnSize", True)
        bind_text(self, "换图片", property="accessibleName")
        bind_text(self, "换图片：放自己的图片，或让它定时换", property="toolTip")

    def sizeHint(self):
        return QSize(_zpx(self.SIDE), _zpx(self.SIDE))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(12, 10, 18, 215 if self._hovered or self.isDown() else 140))
        rect = QRectF(self.rect())
        p.drawEllipse(rect)
        draw_glyph(p, "fa5s.images", "#ffffff", rect.center(), rect.width() * 0.46)
        if self.hasFocus():
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(rect.adjusted(2, 2, -2, -2))
        p.end()


class RecentProjectHero(_HoverButton):
    """One picture of the showcase: a project's cover with a soft scrim, its name and facts, or a picture of
    the user's own with nothing on it. Empty: a quiet placeholder. A project opens with a click."""

    open_requested = Signal(str)
    FADE_MS = 480

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("homeRecentHero")
        self.setProperty("uiZoomOwnSize", True)  # the card gives it its place
        self.entry = {}
        self._cover = (None, QImage())
        self._frames = None         # (before, after) while one fades into the other
        self.change_button = ChangePicturesButton(self)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(self.FADE_MS)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade.valueChanged.connect(lambda _value: self.update())
        self._fade.finished.connect(self._end_fade)
        self.clicked.connect(lambda: self.open_requested.emit(self.entry.get("path", "")))

    def sizeHint(self):
        return QSize(420, 170)

    def minimumSizeHint(self):
        return QSize(160, 90)

    def _update_hover(self):
        # Only the outline changes. Leave the cover, scrim and project name in the backing store,
        # including on a 4K desktop.
        r = self.rect()
        self.update(QRegion(r) - QRegion(r.adjusted(8, 8, -8, -8)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fade.stop()
        self._end_fade()
        self._place_button()

    def apply_ui_zoom(self, _factor):
        self._place_button()
        self.update()

    def _place_button(self):
        side, inset = _zpx(ChangePicturesButton.SIDE), _zpx(10)
        self.change_button.setGeometry(self.width() - side - inset, inset, side, side)

    def set_entry(self, entry, *, fade=False):
        """``fade``: the old picture turns into the new one (with Windows' animations on)."""
        before = self._picture() if fade and self.isVisible() and not reduced_motion() else None
        self._fade.stop()
        self._frames = None
        self.entry = dict(entry or {})
        self.setAccessibleName(self.entry.get("name", ""))
        if "cover_image" in self.entry:
            self._cover = None, self.entry["cover_image"] or QImage()
        else:
            self._cover = _load_cover(self.entry.get("cover") or "", self._cover)
        if before is not None:
            self._frames = (before, self._picture())
            self._fade.start()
        self.update()

    def _end_fade(self):
        self._frames = None
        self.update()

    def _picture(self):
        """What is on the cover now, as one picture."""
        if self._frames is not None:
            return self._frames[1]
        ratio = self.devicePixelRatioF()
        picture = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        p = QPainter(picture)
        self._paint_slide(p)
        p.end()
        return picture

    def paintEvent(self, _event):
        p = QPainter(self)
        if self._frames is None:
            self._paint_slide(p)
        else:
            part = float(self._fade.currentValue() or 0.0)
            p.drawPixmap(0, 0, self._frames[0])
            p.setOpacity(part)
            p.drawPixmap(0, 0, self._frames[1])
            p.setOpacity(1.0)
        if self._hovered or self.hasFocus():
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            radius = _zpx(CARD_RADIUS)
            edge = QColor("#ffffff" if self.entry else home_colours().ink)
            edge.setAlphaF(0.9 if self.hasFocus() else 0.55)
            p.setPen(QPen(edge, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), radius - 1, radius - 1)
        p.end()

    def _paint_slide(self, p):
        from ..i18n import tr
        home = home_colours()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect, radius = QRectF(self.rect()), _zpx(CARD_RADIUS)
        p.save()
        _paint_cover(p, rect, radius, self._cover[1], home.work.cell)
        words = bool(self.entry.get("path"))
        if words:
            # Soft scrim: clear at the top, dark under the text in every theme.
            scrim = QLinearGradient(rect.left(), rect.bottom() - min(rect.height() * 0.65, _zpx(150)),
                                    rect.left(), rect.bottom())
            scrim.setColorAt(0, QColor(12, 10, 18, 0))
            scrim.setColorAt(1, QColor(12, 10, 18, 215))
            p.fillRect(rect, scrim)
        p.restore()

        def line(text, size, top, high, ink, *, heavy=False, elide=Qt.TextElideMode.ElideRight, centred=False):
            font = body_font(size, heavy=heavy)
            p.setFont(font)
            p.setPen(ink)
            inset = _zpx(16)
            room = rect.width() - 2 * inset
            p.drawText(QRectF(inset, top, room, high),
                       (Qt.AlignmentFlag.AlignHCenter if centred else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(font).elidedText(text, elide, int(room)))
        if not self.entry:
            middle = rect.center().y()
            draw_glyph(p, "fa5s.closed-captioning", home.work.link, QPointF(rect.center().x(), middle - _zpx(30)), _zpx(36))
            line(tr('还没有工程'), 16, middle + _zpx(2), _zpx(24), QColor(home.ink), heavy=True, centred=True)
            line(tr('识别完成后会自动建立工程'), 13.5, middle + _zpx(28), _zpx(22), QColor(home.work.cell_soft), centred=True)
        elif words:
            bottom, white = rect.bottom() - _zpx(14), QColor(255, 255, 255)
            line(_entry_meta(self.entry), 14, bottom - _zpx(21), _zpx(21), white)
            line(self.entry.get("name", ""), 20, bottom - _zpx(49), _zpx(28), white, heavy=True,
                 elide=Qt.TextElideMode.ElideMiddle)


class RecentProjectRow(_HoverButton):
    """One small picture of the row; the one the cover shows has a ring. Its name is the tooltip."""

    hovered = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("homeRecentRow")
        self.setProperty("uiZoomOwnSize", True)
        self.entry = {}
        self.current = False

    def set_entry(self, entry):
        self.entry = dict(entry)
        name = self.entry.get("name", "")
        self.setAccessibleName(name)
        self.setToolTip(f"{name}\n{_entry_meta(self.entry)}" if name else "")
        self.update()

    def set_current(self, current):
        if bool(current) != self.current:
            self.current = bool(current)
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hovered.emit(True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hovered.emit(False)

    def paintEvent(self, _event):
        home = home_colours()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect, radius = QRectF(self.rect()), _zpx(10)
        image = self.entry.get("cover_image") or QImage()
        p.save()
        _paint_cover(p, rect, radius, image, home.work.cell)
        if image.isNull():
            font = body_font(12.5, heavy=True)
            p.setFont(font)
            p.setPen(QColor(home.work.cell_soft))
            room = int(rect.width() - 2 * _zpx(8))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                       QFontMetrics(font).elidedText(self.entry.get("name", ""), Qt.TextElideMode.ElideMiddle, room))
        elif not (self.current or self._hovered):
            veil = QColor(home.work.ground)
            veil.setAlphaF(0.3)
            p.fillRect(rect, veil)      # the others step back behind the one on the cover
        p.restore()
        if self.current or self.hasFocus():
            # A line of the frame's ground between the ring and the picture: the ring reads on any picture.
            line = _zpx(30) / 10
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(home.work.ground), line))
            inner = line * 1.3
            p.drawRoundedRect(rect.adjusted(inner, inner, -inner, -inner), radius - line, radius - line)
            p.setPen(QPen(QColor(home.main.face if self.current else home.ink), line))
            p.drawRoundedRect(rect.adjusted(line / 2, line / 2, -line / 2, -line / 2), radius - line / 2, radius - line / 2)
        p.end()


class RecentProjectList(QWidget):
    """The showcase's pictures as small ones, each line as wide as the cover. The pointer over one puts it on the
    cover; a click opens its project. When there are more than fit, those round the current one are shown."""

    open_requested = Signal(str)
    preview_requested = Signal(int)
    TILE, GAP, COLUMNS = 68, 8, 4

    def __init__(self, parent=None, limit=4):
        super().__init__(parent)
        self.limit = limit          # how many small pictures there is room for
        self.rows = []              # the widgets
        self.entries = []           # the pictures in them
        self.lines, self.tall = 1, self.TILE
        self._first, self._current = 0, -1
        self.setProperty('uiZoomOwnSize', True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(320, self.row_height() * self.lines)

    def row_height(self):
        return _zpx(self.tall) + _zpx(self.GAP)

    def apply_ui_zoom(self, _factor):
        self._show_entries()
        self._ask_for_room()

    def minimumSizeHint(self):
        return QSize(60, 10)

    def _ask_for_room(self):
        parent = self.parentWidget()
        if hasattr(parent, 'schedule_recent_fit'):
            parent.schedule_recent_fit()

    def set_entries(self, entries):
        self._all_entries = list(entries)
        self._show_entries()
        self._ask_for_room()

    def set_limit(self, limit, lines=1, tall=None):
        wanted = (limit, max(1, lines), tall or self.TILE)
        if wanted != (self.limit, self.lines, self.tall):
            self.limit, self.lines, self.tall = wanted
            self._show_entries()

    def _show_entries(self):
        every = getattr(self, '_all_entries', [])
        if self._current >= 0 and self.limit:
            self._first = self._current // self.limit * self.limit
        self._first = max(0, min(self._first, len(every) - self.limit))
        self.entries = every[self._first:self._first + self.limit]
        while len(self.rows) < len(self.entries):
            row = RecentProjectRow(self)
            index = len(self.rows)
            row.clicked.connect(lambda _=False, r=row: self.open_requested.emit(r.entry.get("path", "")))
            row.hovered.connect(lambda inside, i=index: self.preview_requested.emit(self._first + i if inside else -1))
            self.rows.append(row)
        for index, row in enumerate(self.rows):
            if index < len(self.entries):
                row.set_entry(self.entries[index])
                row.show()
            else:
                row.hide()
        self._place()
        self._mark()
        self.updateGeometry()

    def _place(self):
        """Every line is as wide as the cover: with seven in two lines the second has three wider ones."""
        count, gap = len(self.entries), _zpx(self.GAP)
        if not count or self.width() < 8:
            return
        lines, start = min(self.lines, count), 0
        for line in range(lines):
            here = count // lines + (1 if line < count % lines else 0)
            for place in range(here):
                left = round(place * (self.width() + gap) / here)
                right = round((place + 1) * (self.width() + gap) / here) - gap
                self.rows[start + place].setGeometry(left, line * self.row_height(), right - left, _zpx(self.tall))
            start += here

    def set_current(self, index):
        """``index`` among all of them; -1: none."""
        self._current = index
        if index >= 0 and not self._first <= index < self._first + len(self.entries):
            self._show_entries()
        else:
            self._mark()

    def _mark(self):
        for position, row in enumerate(self.rows):
            row.set_current(self._first + position == self._current)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()


class StudioEntryPin(QObject):
    """Keep the original left card visible; its button remains inside it."""

    def __init__(self, window):
        super().__init__(window)
        self.window_owner = window
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self.sync)
        window.settings_scroll.viewport().installEventFilter(self)
        window.settings_scroll.verticalScrollBar().valueChanged.connect(self.schedule_sync)
        window.pages.currentChanged.connect(self.sync)
        self.set_card()

    def set_card(self):
        window = self.window_owner
        card = window.studio_entry_card
        old = getattr(self, 'card', None)
        if old is not None and old is not card:
            old.hide()
            old.deleteLater()
        self.card = card
        card.setProperty('uiZoomOwnSize', True)
        card.setParent(window.settings_scroll.viewport())
        card.installEventFilter(self)
        window.studio_entry_slot.installEventFilter(self)
        window.settings_scroll.widget().installEventFilter(self)
        right = getattr(window, 'home_settings_card', None)
        if right is not None:
            right.installEventFilter(self)  # the left card ends with it
        self.schedule_sync()

    def schedule_sync(self, *_args):
        if not self._sync_timer.isActive():
            self._sync_timer.start(0)

    def sync(self, *_args, fit_now=False):
        window = self.window_owner
        home = window.pages.currentWidget() is window.settings_scroll and window.settings_scroll.isVisible()
        self.card.setVisible(home)
        if not home:
            return
        card, viewport, slot = self.card, window.settings_scroll.viewport(), window.studio_entry_slot
        origin = slot.mapTo(viewport,QPoint())
        # The slot scrolls with the settings page. The left card's top follows
        # it until reaching the viewport top, while the card bottom stays in
        # the viewport. No extra row is inserted above the global action bar.
        top = max(0, origin.y())
        bottom = viewport.height()
        # 2026-11-10 (user: the two columns ended on different lines): end with
        # the right settings card whenever that card ends inside the viewport.
        right = getattr(window, 'home_settings_card', None)
        if right is not None and right.isVisible():
            right_bottom = right.mapTo(viewport, QPoint(0, right.height())).y()
            if top < right_bottom <= viewport.height():
                bottom = right_bottom
        height = max(_zpx(200), bottom-top)     # lower than this it runs out of the view like the frames beside it
        # 2026-11-27 (user: every start the left card's cover is squashed for a second or two):
        # the cover was sized by a queued pass, first from the card's default 462x411 before it
        # was placed, then again only after the busy first moments (0.4 s here, longer on the
        # host). The launch screen's picture of Home caught the squashed one too. A new size now
        # fits at once (StudioEntryCard.resizeEvent); the same place only queues a check, as
        # before, since other widgets of Home ask for this sync up to every frame.
        if card.geometry() != QRect(origin.x(), top, slot.width(), height):
            card.setGeometry(origin.x(), top, slot.width(), height)
        elif fit_now:
            card.fit_recent_now()
        else:
            card.schedule_recent_fit()
        card.raise_()

    def eventFilter(self, obj, event):
        if event.type() in {QEvent.Resize, QEvent.Show, QEvent.Hide, QEvent.LayoutRequest, QEvent.FontChange}:
            self.schedule_sync()
        return False


class StudioEntryCard(PlateMixin, QFrame):
    """字幕工作台: its name, the pictures, and the two ways in (the project library, the workbench).

    The cover fills the frame (user, rounds 5 - 8). It is placed by hand from the card's size: a height that
    goes through a layout pass first paints the cover squashed for a moment (2026-11-27).
    """

    clicked = Signal()
    refresh_requested = Signal()
    plate_kind = "work"
    HEAD, PAD, GAP = 62, 12, 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pressed = False
        self._parts = None
        self.grow = 1.0             # larger words on a big page (home_page.fit_home)
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        bind_text(self, '进入工程库', property='accessibleName')
        self.mark = TitleTile("fa5s.closed-captioning", self)
        # Only visible Home polls metadata/stat values, also catching async covers.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1500)
        self._refresh_timer.timeout.connect(self.refresh_requested)
        self._recent_fit = QTimer(self)
        self._recent_fit.setSingleShot(True)
        self._recent_fit.setInterval(0)
        self._recent_fit.timeout.connect(self.fit_recent_now)

    def set_parts(self, title, hero, recent, buttons) -> None:
        """``buttons``: the two ways in, from the left."""
        self._parts = (title, hero, recent, tuple(buttons))
        for part in (title, hero, recent, *buttons):
            part.setParent(self)
        self.fit_recent_now()

    def schedule_recent_fit(self):
        if not self._recent_fit.isActive():
            self._recent_fit.start()

    def fit_recent_now(self):
        """Place everything for the card's current size at once (no queued pass)."""
        self._recent_fit.stop()
        if self._parts is None:
            return
        title, hero, recent, buttons = self._parts
        pad, gap, head = _zpx(self.PAD), _zpx(self.GAP), _zpx(self.HEAD)
        width = max(1, self.width() - 2 * pad)
        # The name: the largest words of the page, with a mark as 字幕语言与输出 has one (user, 2026-12-21).
        side = min(_zpx(42 * self.grow), head - _zpx(12))
        top = (head - side) // 2
        self.mark.setGeometry(pad, top, side, side)
        start = pad + side + _zpx(12)
        title.set_size(fitted_size(title.text(), 26 * self.grow, 15, self.width() - pad - start))
        title.setGeometry(start, top, max(0, self.width() - pad - start), side)
        button = self._place_buttons(buttons, pad, width, gap)
        room = max(_zpx(60), self.height() - pad - button - gap - head)
        shown, lines, tall, listed = self._small_ones(recent, room, width)
        hero.setGeometry(pad, head, width, room - listed)
        recent.setGeometry(pad, head + room - listed + _zpx(recent.GAP), width, max(1, listed - _zpx(recent.GAP)))
        recent.set_limit(shown, lines, tall)
        recent.setVisible(shown > 0)

    def _place_buttons(self, buttons, pad, width, gap) -> int:
        """Side by side, half the card each, their words in one size; returns their height."""
        one = (width - gap * (len(buttons) - 1)) // len(buttons)
        # The icon, the space after it and the least margins, as ThickButton paints them.
        room = one - 2 * _zpx(12) - _zpx(17 * self.grow + 1) - _zpx(8) - 2
        size = min(fitted_size(button.text(), 17 * self.grow, 11, room) for button in buttons)
        for button in buttons:
            button.face_height, button.text_size = 46 * self.grow, size
        tall = buttons[0].sizeHint().height()
        for index, button in enumerate(buttons):
            button.setGeometry(pad + index * (one + gap), self.height() - pad - tall, one, tall)
            button.update()
        return tall

    def _small_ones(self, recent, room, width):
        """(how many small pictures, in how many lines, how tall in 100% px, the room they take in real px)."""
        count, gap = len(getattr(recent, '_all_entries', [])), _zpx(recent.GAP)
        tall = recent.TILE * self.grow
        if count < 2 or room - _zpx(tall) - gap < width * .5:
            return 0, 1, recent.TILE, 0         # one picture, or a low window: the cover keeps its shape
        lines, most = 1, -(-count // recent.COLUMNS)
        while lines < most and room - (lines + 1) * (_zpx(tall) + gap) >= width * .8:
            lines += 1
        # A tall window: the small ones grow before the cover gets taller than it is wide.
        spare = (room - lines * (_zpx(tall) + gap) - width * .9) / lines
        if spare > 0:
            tall = min(tall * 1.7, tall + spare * 100 / _zpx(100))
        return min(count, lines * recent.COLUMNS), lines, tall, lines * (_zpx(tall) + gap)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_recent_now()      # the cover never paints at a size from the card's last size

    def apply_ui_zoom(self, _factor):
        self.schedule_recent_fit()

    def event(self, event):
        # The words changed (interface language).
        if event.type() == QEvent.Type.LayoutRequest and self._parts is not None:
            self.schedule_recent_fit()
        return super().event(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.hasFocus():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_focus(painter, QRectF(self.rect()), home_colours().ink, _zpx(FRAME_RADIUS))
            painter.end()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_requested.emit()
        self._refresh_timer.start()

    def hideEvent(self, event):
        self._refresh_timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        activate = self._pressed and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint())
        self._pressed = False
        if activate:
            event.accept()
            self.clicked.emit()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if not event.isAutoRepeat():
                self.clicked.emit()
            event.accept()
        else:
            super().keyPressEvent(event)
