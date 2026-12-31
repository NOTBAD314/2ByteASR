"""The motion tool page: stage bar, parameters, category chips and live cards.

Cards are rendered by the real caption renderer. Every stage choice stays a
draft until 「应用」, through the existing scoped motion workflow.
"""
from __future__ import annotations

from collections import deque
from time import perf_counter

from PySide6.QtCore import Qt, QObject, QSignalBlocker, Signal, QRect, QRectF, QSize, QPoint, QPointF, QTimer
from PySide6.QtGui import QPainter, QColor, QFont, QFontMetrics, QPixmap
from PySide6.QtWidgets import (QWidget, QPushButton, QLabel, QVBoxLayout, QHBoxLayout,
                              QGridLayout, QStackedWidget, QDoubleSpinBox, QSlider, QSpinBox,
                              QScrollArea, QFrame, QSizePolicy, QLayout)

from ..i18n import tr
from .effect_dsl import validate_effect
from .letter_motion import PRESETS
from .motion_catalog import CATEGORIES, ENTRY, EXIT, LOOP, STRENGTH_LIMITS, spec, signature_progress, strength_factor

WORDS = [
    ('none', '整句显示', 'karaoke', '整句一起显示，不按字词变化'),
    ('karaoke_wipe', '蓝白卡拉 OK', 'karaoke', '白字常显，蓝色沿语音连续扫过'),
    ('word_reveal', '逐词出现', 'karaoke', '说到哪个词，哪个词出现'),
    ('karaoke_highlight', '依次点亮', 'karaoke', '说过的词依次变色'),
    ('word_current', '当前词高亮', 'karaoke', '只有正在说的词变色'),
    ('word_pop', '逐词弹出', 'beat', '每个词出声时弹出来'),
    ('word_current_pop', '当前词放大', 'beat', '正在说的词放大并变色'),
    ('word_punch', '逐词重击', 'beat', '每个词出声时闪白一击'),
    ('word_ripple', '回声点亮', 'beat', '每个词出声时荡开一圈回声'),
    *[(key, label, 'curated', hint) for key, (label, hint, _) in PRESETS.items()],
]
STAGES = ('entry', 'exit', 'loop', 'words')
STAGE_TITLES = {'entry': '入场', 'exit': '出场', 'loop': '循环', 'words': '逐词'}
_SPECS = {'entry': ENTRY, 'exit': EXIT, 'loop': LOOP}
CHOICES = {**{stage: [(m.key, m.label) for m in items] for stage, items in _SPECS.items()},
           'words': [(key, label) for key, label, _, _ in WORDS]}
CATEGORY = {**{(m.stage, m.key): m.category for items in _SPECS.values() for m in items},
            **{('words', key): category for key, _, category, _ in WORDS}}
HINTS = {**{(m.stage, m.key): m.hint for items in _SPECS.values() for m in items},
         **{('words', key): hint for key, _, _, hint in WORDS}}
STRENGTHS = [('low', '轻'), ('medium', '标准'), ('high', '强')]
ARROWS = [('left', '←'), ('right', '→'), ('up', '↑'), ('down', '↓')]
# 2026-11-15 (user's pick A, timeline): three tiles per row with larger names
# instead of 2026-11-09's four small ones, so each preset is told apart.
# 2026-11-30 (user: tiles too small to tell apart): bigger stages and text, two per row
# in a normal-width panel, and tiles in view take turns playing without hovering.
# 2026-12-04 (user: dark box with dark names, small, moving only under the pointer): the
# picture is 16:9 of the card's width on the source video, the name sits below it on the
# panel, and every card in view keeps playing its loop (``frame_plan``, ``_TileClock``).
LABEL_HEIGHT = 20
TILE_MIN_WIDTH = 120
PREVIEW_HEIGHT = 72                     # until the grid gives the card its width (``fit_width``)
TILE_HEIGHT = PREVIEW_HEIGHT + LABEL_HEIGHT + 10
TILE_FONT_PX = 12                       # the sample caption's least size (it follows the picture)
GRID_GAP = 4                            # between two cards' rings, as between 画面效果 cards
SHOWCASE_MS = 2600   # kept for callers; the showcase rotation is gone
TILE_GAP_MS = 28  # let the current row paint and input run before another row
TILE_BUDGET_S = .006
# 2026-10-23 (user's design A): the stage track, chips, segments and tiles are
# styled with the other soft controls in design/soft_qss.py (theme colours).


def demo_project(effect, text='字幕动效', duration=2400):
    """A neutral one-cue project with measured words, for cards and examples."""
    from ..projects.studio_project import SubtitleProject, StudioMedia, StudioCue, SubtitleStyle
    project = SubtitleProject(media=StudioMedia(path='motion-card', duration_ms=duration),
        styles=[SubtitleStyle('default', '字幕', font_family='Microsoft YaHei', font_size=72,
                              primary_color='#FFFFFFFF', outline_width=1, shadow=0)],
        cues=[StudioCue('card', 0, duration, text, effect_id='card', evidence_refs=['card'])],
        asr_evidence={'card': {'words': [dict(text=char, start_ms=200+i*500, end_ms=550+i*500)
                                        for i, char in enumerate(text.replace(' ', ''))]}})
    project.effects['card'] = validate_effect(effect)
    return project


def stage_effect(stage, key, *, color=None):
    """The card's effect: one stage only, at its own default timing."""
    effect = {'entry': {'type': 'none'}, 'exit': {'type': 'none'}}
    item = spec(stage, key) if stage != 'words' else None
    if stage in {'entry', 'exit'} and key != 'none':
        if item and not item.legacy:
            effect[stage] = {'type': key}
        else:
            from .effect_dsl import builtin_effects
            effect[stage] = {**builtin_effects()[key]['entry'], 'duration': 650}
            if stage == 'exit' and key == 'scale':
                effect[stage]['scale_from'] = 65
    elif stage == 'loop' and key != 'none':
        effect['loop'] = {'type': key, 'duration': item.duration if item else 1200}
    elif stage == 'words':
        effect['word_highlight'] = {'type': key, 'color': color or ('#4D9FFF' if key == 'karaoke_wipe' else
                                   PRESETS[key][2] if key in PRESETS else '#7DD3FC')}
    return validate_effect(effect)


def poster_ms(stage, key, effect, duration=2400):
    """A moment where the motion is visibly underway, never the settled line."""
    if stage == 'entry':
        length = effect['entry'].get('duration', 400)
        return length*signature_progress(stage, key)
    if stage == 'exit':
        length = effect['exit'].get('duration', 400)
        return duration-length*(1-signature_progress(stage, key))
    if stage == 'loop':
        period = effect.get('loop', {}).get('duration', 1200)
        return 900+period*.3
    return {'word_mist': .94, 'word_sweep': .19, 'word_pulse': .93, 'word_echo': .28,
            'word_float': .875, 'word_dust': .94}.get(key, .45)*duration


class FlowLayout(QLayout):
    """Chips wrap to the next line in a narrow panel instead of clipping."""
    def __init__(self, parent=None, spacing=5):
        super().__init__(parent)
        self.items, self._spacing = [], spacing
        self._heights = {}
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item): self.items.append(item)
    def count(self): return len(self.items)
    def itemAt(self, index): return self.items[index] if 0 <= index < len(self.items) else None
    def takeAt(self, index): return self.items.pop(index) if 0 <= index < len(self.items) else None
    def expandingDirections(self): return Qt.Orientations()
    def hasHeightForWidth(self): return True
    def invalidate(self):
        # Child size hints, visibility, style and scale changes invalidate
        # their parent layout. A tab switch may ask for the same width hundreds
        # of times between two such changes.
        self._heights = {}
        super().invalidate()

    def heightForWidth(self, width):
        if width not in self._heights:
            if len(self._heights) >= 8:
                self._heights.clear()
            self._heights[width] = self._place(QRect(0, 0, width, 0), apply=False)
        return self._heights[width]
    def sizeHint(self): return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def _place(self, rect, *, apply):
        x, y, line = rect.x(), rect.y(), 0
        for item in self.items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x > rect.x() and x+hint.width() > rect.right()+1:
                x, y, line = rect.x(), y+line+self._spacing, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width()+self._spacing
            line = max(line, hint.height())
        return y+line-rect.y()


class MotionPanel(QWidget):
    """Keep at least one full row of cards usable in a short workspace."""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        preview = getattr(self, 'responsive_preview', None)
        if preview is not None:
            preview.setVisible(self.height() >= 470)
            heights = getattr(preview, 'stage_heights', None)
            if heights:      # 2026-12-04: a tall panel gets the full stage, a short one the slim preview
                preview.setFixedHeight(heights[0] if self.height() >= 640 else heights[1])


class _TilePreviewQueue(QObject):
    """Render tiles' loops a frame at a time, a few per event-loop turn (2026-11-18, 2026-12-04).

    Each frame is a real renderer snapshot (10-20 ms). A tile coming into view queues its
    loop (``MotionEffectTile.frame_job``); the queue renders frames for at most ``BUDGET_S``
    per turn, so the page keeps answering while the cards fill in, nearest first.
    """
    BUDGET_S = .006  # leave room for input and paints in a 16 ms frame
    GAP_MS = 10   # paints and input go first: the page shows before any preview

    def __init__(self):
        from PySide6.QtWidgets import QApplication
        super().__init__(QApplication.instance())
        self._jobs = deque()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._run)

    def add(self, tile):
        if any(job[0] is tile for job in self._jobs):
            return
        self._jobs.append((tile, tile.frame_job()))
        if not self._timer.isActive():
            self._timer.start(self.GAP_MS)

    def _run(self):
        from shiboken6 import isValid
        began = perf_counter()
        while self._jobs and perf_counter() - began < self.BUDGET_S:
            tile, job = self._jobs[0]
            if not isValid(tile) or not tile.isVisible() or tile.visibleRegion().isEmpty():
                self._jobs.popleft()       # a tile shown again later queues itself again
                continue
            try:
                next(job)
            except StopIteration:
                self._jobs.popleft()
            except RuntimeError:           # the tile went away mid-loop
                self._jobs.popleft()
        if self._jobs:
            self._timer.start(self.GAP_MS)


_PREVIEW_QUEUE = None


def _queue_preview(tile):
    global _PREVIEW_QUEUE
    from shiboken6 import isValid
    if _PREVIEW_QUEUE is None or not isValid(_PREVIEW_QUEUE):
        _PREVIEW_QUEUE = _TilePreviewQueue()
    _PREVIEW_QUEUE.add(tile)


FRAME_STEP_MS = 66          # about 15 pictures a second
MAX_LOOP_FRAMES = 30
EVICT_AFTER_S = 6.0         # a tile out of view this long gives its pictures back


def frame_plan(stage, key, effect, duration=2400):
    """One loop of a card as [(local ms or None for the bare picture, how long it shows)].

    2026-12-04 (user: the cards only moved under the pointer; make every one keep showing how it
    moves): an entrance plays, stays a moment and starts again; an exit shows the line, then
    leaves; a loop runs one period; word modes play the whole line.
    """
    if key == 'none':
        return [(duration * .5, 1000)]

    def run(start, end, limit=MAX_LOOP_FRAMES):
        span = max(1.0, float(end) - float(start))
        step = max(FRAME_STEP_MS, span / limit)
        count = max(2, int(span // step) + 1)
        return [(start + span * index / (count - 1), round(step)) for index in range(count)]
    if stage == 'entry':
        length = float(effect['entry'].get('duration', 400) or 400)
        frames = run(0, min(duration - 1, length))
        return frames + [(min(duration - 1, length + 120), 950), (None, 280)]
    if stage == 'exit':
        length = float(effect['exit'].get('duration', 400) or 400)
        start = max(0.0, duration - length)
        return [(max(0.0, start - 120), 700)] + run(start, duration - 1) + [(None, 320)]
    if stage == 'loop':
        period = float(effect.get('loop', {}).get('duration', 1200) or 1200)
        return run(900, 900 + period)[:-1]
    frames = run(0, duration - 1, limit=26)
    frames[-1] = (frames[-1][0], 600)
    return frames


class _TileClock(QObject):
    """One timer for every card: each shows the picture of its loop for this moment."""
    INTERVAL_MS = 33

    def __init__(self):
        from PySide6.QtWidgets import QApplication
        super().__init__(QApplication.instance())
        self.tiles = []
        self.timer = QTimer(self)
        self.timer.setInterval(self.INTERVAL_MS)
        self.timer.timeout.connect(self.tick)
        self.began = perf_counter()

    def add(self, tile):
        if tile not in self.tiles:
            self.tiles.append(tile)
        if not self.timer.isActive():
            self.timer.start()

    def remove(self, tile):
        if tile in self.tiles:
            self.tiles.remove(tile)
        if not self.tiles:
            self.timer.stop()

    def tick(self):
        from shiboken6 import isValid
        now = perf_counter()
        for tile in list(self.tiles):
            if not isValid(tile):
                self.tiles.remove(tile)
                continue
            tile.advance(now)
        if not self.tiles:
            self.timer.stop()


_CLOCK = None


def _tile_clock():
    global _CLOCK
    from shiboken6 import isValid
    if _CLOCK is None or not isValid(_CLOCK):
        _CLOCK = _TileClock()
    return _CLOCK


class _TileStar(QWidget):
    """The favourite star over a tile's picture (2026-12-09). The picture is a child widget, so the
    tile cannot paint on it; the tile still takes the star's clicks (``MotionEffectTile._on_star``)."""

    def __init__(self, tile):
        super().__init__(tile.preview)
        from ..design.card_grid import STAR
        self.tile = tile
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(STAR + 8, STAR + 8)

    def place(self):
        self.move(self.parentWidget().width() - self.width(), 0)
        self.raise_()

    def paintEvent(self, event):
        from ..design.card_grid import paint_star
        from .motion_card_prefs import prefs
        on = prefs().is_favourite(self.tile.card_key)
        if not on and not self.tile.underMouse():
            return
        parent = self.parentWidget()
        painter = QPainter(self)
        paint_star(painter, QRectF(self.width() - parent.width(), 0, parent.width(), parent.height()), on,
                   hot=self.tile._star_hot)
        painter.end()


class MotionEffectTile(QPushButton):
    """A card: the motion playing on the source picture, its name underneath (2026-12-04).

    The loop is rendered once into pictures (``frame_job``) when the card first comes into view
    and then played by the shared ``_TileClock``; nothing is rendered per frame afterwards.
    """
    hovered = Signal(bool)           # the pointer came onto the tile / left it

    def __init__(self, stage, key, label, parent):
        super().__init__(parent)
        self.stage, self.key = stage, key
        # 2026-12-09: favourites and the user's own name, words and picture (``motion_card_prefs``).
        from .motion_card_prefs import card_key, prefs
        self.card_key = card_key('caption', stage, key)
        self.label = label
        self._star_hot = self._star_pressed = False
        self._sample_text = prefs().sample_text(self.card_key)
        self.setMouseTracking(True)
        self.setObjectName('motionEffectTile')
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(TILE_MIN_WIDTH)
        self._card_height = TILE_HEIGHT
        self.setFixedHeight(TILE_HEIGHT)
        self.setAccessibleName(tr(label))
        # 2026-12-04 (user's pick C): what the card does is told by the bar above the grid
        # (``design/card_info``), not by a tooltip over the cards.
        self.setAccessibleDescription(tr(HINTS.get((stage, key), '')))
        # The picture sits as far in as a 画面效果 card's (``card_grid``: the ring goes round it),
        # its corners rounded alike; the name is drawn under it by ``paintEvent``.
        from ..design import card_grid
        side = card_grid.CARD_INSET - GRID_GAP // 2      # (their cell margin is half our grid gap)
        box = QVBoxLayout(self); box.setContentsMargins(side, card_grid.PICTURE_TOP, side, 0); box.setSpacing(0)
        from .motion_controls_ui import MotionSample
        self.preview = MotionSample(self, shared=True, corner_radius=card_grid.PICTURE_RADIUS)
        self.preview.passive = True          # pictures come from the loop, never drawn live
        self.preview.setMinimumHeight(0); self.preview.setMaximumHeight(16777215)
        self.preview.setFixedHeight(PREVIEW_HEIGHT)
        self.preview.setScaledContents(True)
        self.preview.auto_play = False
        self.preview.font_pixel_size = TILE_FONT_PX
        self.preview.setAttribute(Qt.WA_TransparentForMouseEvents)
        box.addWidget(self.preview)
        # The name is drawn by ``paintEvent`` (``card_grid.paint_card``, as on the 画面效果 page);
        # the label keeps it for callers.
        self.caption = caption = QLabel(prefs().shown_name(self.card_key, tr(label)), self)
        caption.setObjectName('motionTileLabel')
        caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        caption.hide()
        box.addStretch(1)
        # The chosen tile: a tinted fill, an accent ring and a check (design A).
        self.check = QLabel(self.preview)
        self.check.setObjectName('motionTileCheck')
        self.check.setFixedSize(16, 16)
        self.check.setAlignment(Qt.AlignCenter)
        self.check.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.check.move(5, 5)
        self.check.hide()
        item = spec(stage, key) if stage != 'words' else None
        badge = '逐字' if item and item.per_char else '方向' if item and item.directional else (
            '语音' if stage == 'words' and key != 'none' else '')
        self.badge = None
        if badge:
            self.badge = QLabel(tr(badge), self.preview); self.badge.setObjectName('motionBadge')
            self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.badge.setAlignment(Qt.AlignCenter)
            self.badge.ensurePolished()
            metrics = self.badge.fontMetrics()
            self.badge.setFixedSize(metrics.horizontalAdvance(self.badge.text())+12, metrics.height()+2)
        self.star = _TileStar(self)
        self.color = None
        self.backdrop = None
        self.backdrop_generation = None
        self._built = False                  # the snapshot exists
        self._frames = []                    # [(QPixmap, hold ms)] of one loop
        self._frames_key = None
        self._cycle_ms = 0
        self._shown = -1
        self._seen_at = perf_counter()
        self.showcasing = False

    # ---- what is drawn
    def build(self):
        """The snapshot the loop is rendered from (made when the card is first needed)."""
        if self._built:
            return
        from .visual_snapshot import build_visual_cue_snapshot
        self._built = True
        effect = self._effect = stage_effect(self.stage, self.key, color=self.color)
        project = demo_project(effect, text=self._sample_text)
        self.preview.poster_ms = poster_ms(self.stage, self.key, effect)
        self.preview.snapshot = build_visual_cue_snapshot(project, 'card')
        if self.preview.rasterizer is None:
            from .motion_controls_ui import _shared_rasterizer
            self.preview.rasterizer = _shared_rasterizer()

    def _wanted_key(self):
        size = self.preview.size()
        return (size.width(), size.height(), round(float(self.devicePixelRatioF()), 2),
                self.backdrop_generation, self.color, self._sample_text)

    def frames_ready(self):
        return bool(self._frames) and self._frames_key == self._wanted_key()

    def frame_job(self):
        """A generator rendering this card's loop, one picture per step (``_TilePreviewQueue``)."""
        self.build()
        key = self._wanted_key()
        width, height, dpr = key[0], key[1], key[2]
        if width < 20 or height < 12:
            return
        effect = self._effect
        frames = []
        for local, hold in frame_plan(self.stage, self.key, effect):
            if local is None:
                image = self.preview._fitted_backdrop(round(width * dpr), round(height * dpr))
                if image is None:
                    from PySide6.QtGui import QImage
                    image = QImage(round(width * dpr), round(height * dpr), QImage.Format.Format_ARGB32_Premultiplied)
                    image.fill(Qt.transparent)
            else:
                image = self.preview.render_image(local, width, height, dpr)
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(dpr)
            frames.append((pixmap, max(16, int(hold))))
            if len(frames) == 1 and not self._frames:
                self.preview.setPixmap(pixmap)       # something to look at while the rest render
            yield
        if self._wanted_key() != key:
            return                                   # resized or recoloured meanwhile: queued again
        self._frames, self._frames_key = frames, key
        self._cycle_ms = sum(hold for _, hold in frames)
        self._shown = -1
        self.advance(perf_counter())

    def advance(self, now):
        """Shared clock: show this moment's picture; queue the loop when it is missing."""
        if not self.isVisible() or self.visibleRegion().isEmpty():
            if self._frames and now - self._seen_at > EVICT_AFTER_S:
                self._frames, self._frames_key, self._shown = [], None, -1
            return
        self._seen_at = now
        if not self.frames_ready():
            _queue_preview(self)
            if not self._frames:
                return
        elapsed = ((now - _tile_clock().began) * 1000) % max(1, self._cycle_ms)
        index = 0
        for index, (_, hold) in enumerate(self._frames):
            if elapsed < hold:
                break
            elapsed -= hold
        if index != self._shown:
            self._shown = index
            self.preview.setPixmap(self._frames[index][0])

    def set_backdrop(self, image, generation):
        if generation == self.backdrop_generation:
            return
        self.backdrop, self.backdrop_generation = image, generation
        self.preview.set_backdrop(image, shade=.3)

    def recolor(self, color):
        if self.stage == 'words' and color != self.color:
            self.color, self._built = color, False

    def fit_width(self, width):
        """The card's picture is 16:9 of its width and the card as tall as a 画面效果 card of that
        width (``card_grid``); the sample caption keeps to the picture's scale."""
        from ..design import card_grid
        picture = max(24, card_grid.picture_size(width + GRID_GAP)[1])
        # The card keeps this width (the 画面效果 grid's cells do too): stretched by the grid, its
        # picture would no longer be 16:9, and the scroll bar coming would change every card.
        if self.width() != width or self.minimumWidth() != width:
            self.setFixedWidth(width)
        if self.preview.height() != picture:
            self.preview.setFixedHeight(picture)
            self.preview.font_pixel_size = max(TILE_FONT_PX, round(picture * .26))
            self.preview._backdrop_cache = None
            self._card_height = picture + card_grid.NAME_ROOM - GRID_GAP
            self.setFixedHeight(self._card_height)

    def showEvent(self, event):
        super().showEvent(event)
        _tile_clock().add(self)

    def hideEvent(self, event):
        _tile_clock().remove(self)
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 2026-12-16 (user's picture: the chosen card sat too low, cut off and without its name):
        # styling one card again gives it the app's button height (30-40 px). theme_manager does
        # that to every button shown or chosen once a sheet with a bold ``QPushButton:checked`` was
        # used (the 链接下载 window's). The height is the card's own, so it is put back here.
        if self.height() != self._card_height:
            self.setFixedHeight(self._card_height)
        self.star.place()
        if self.badge is not None:
            # Left of the favourite star (2026-12-09), which has the corner.
            self.badge.move(self.preview.width()-self.badge.width()-self.star.width()-2, 5)

    def set_selected(self, selected):
        if self.isChecked() == selected and self.caption.property('selected') == selected:
            return
        self.setChecked(selected)
        if selected:
            import qtawesome as qta
            from ..design.ui_theme import theme_definition
            from ..design.theme_manager import theme_key
            color = theme_definition(theme_key()).text_on_accent
            self.check.setPixmap(qta.icon('fa5s.check', color=color).pixmap(10, 10))
        # The card paints the ring. Keep the hidden check available to callers.
        self.caption.setProperty('selected', bool(selected))
        self.update()

    def paintEvent(self, event):
        """2026-12-04 (user's pick C): the ring round the picture and the name pill under it,
        as a 画面效果 card is drawn (the picture is the ``preview`` child's)."""
        from PySide6.QtCore import QRectF
        from ..design import card_grid
        painter = QPainter(self)
        card_grid.paint_card(painter, QRectF(self.preview.geometry()), self.caption.text(),
                             hovered=self.underMouse(), selected=self.isChecked(),
                             font=card_grid.name_font(self.font()), room=self.width() - 4)
        painter.end()

    # ---- the star and the right-click menu (2026-12-09)
    def _on_star(self, point):
        from ..design.card_grid import star_rect
        return star_rect(QRectF(self.preview.geometry())).adjusted(-2, -2, 2, 2).contains(QPointF(point))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._on_star(event.position()):
            from .motion_card_prefs import prefs
            self._star_pressed = True
            prefs().toggle_favourite(self.card_key)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self._on_star(event.position()):
            self._star_pressed = True
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        if self._star_pressed:
            self._star_pressed = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        hot = self._on_star(event.position())
        if hot != self._star_hot:
            self._star_hot = hot
            self.star.update()
        super().mouseMoveEvent(event)

    def contextMenuEvent(self, event):
        from ..design.studio_theme import create_studio_menu
        from .motion_card_prefs import add_menu_items
        menu = create_studio_menu(self, theme_on_show=True)
        add_menu_items(menu, self.card_key, tr(self.label), caption=True, parent=self.window())
        menu.exec(event.globalPos())

    def refresh_prefs(self):
        """The user changed this card (or every card): its name, words and star again."""
        from .motion_card_prefs import prefs
        store = prefs()
        self.caption.setText(store.shown_name(self.card_key, tr(self.label)))
        self.setAccessibleName(self.caption.text())
        text = store.sample_text(self.card_key)
        if text != self._sample_text:
            self._sample_text, self._built = text, False
        self.update()
        self.star.update()

    def play(self, on):
        """Kept for callers: every card in view plays all the time now."""
        self.showcasing = bool(on)

    def enterEvent(self, event):
        self.hovered.emit(True)
        super().enterEvent(event)
        self.update()
        self.star.update()

    def leaveEvent(self, event):
        self.hovered.emit(False)
        self._star_hot = False
        super().leaveEvent(event)
        self.update()
        self.star.update()


def _slim(field, width=64):
    """2026-12-04 (user): the number beside a slider is about as tall as the slider's handle."""
    field.setProperty('slim', True)
    field.layout().setContentsMargins(7, 0, 6, 0); field.layout().setSpacing(2)
    field.setMinimumHeight(0); field.setFixedSize(width, 22)
    return field


def _chip_sheet():
    """2026-12-04 (user): category chips are outlined rounded boxes, the picked one tinted."""
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    t = theme_definition(theme_key())
    return (f'QPushButton#motionChip {{ background: transparent; color: {t.text_secondary};'
            f' border: 1px solid {t.border_strong}; border-radius: 12px; min-height: 22px; max-height: 22px;'
            f' padding: 0 11px; font-size: 11px; font-weight: 600; }}'
            f' QPushButton#motionChip:hover {{ color: {t.text}; border-color: {t.text_muted}; }}'
            f' QPushButton#motionChip:checked {{ background: {t.accent_soft}; color: {t.accent_text};'
            f' border-color: {t.accent}; }}')


def _chip(text, parent, name='motionChip'):
    button = QPushButton(tr(text), parent)
    button.setObjectName(name)
    button.setCheckable(True)
    button.setCursor(Qt.PointingHandCursor)
    button.setFocusPolicy(Qt.TabFocus)
    return button


class MotionInspector(QWidget):
    def __init__(self, workflow):
        super().__init__()
        self.workflow, self.page = workflow, workflow.page
        self.stages = STAGES
        self._cards, self.grids, self.hosts, self.chips = {}, {}, {}, {}
        # 2026-10-22: the ~80 effect tiles (each a live preview with its own
        # style sheet and timer) were built with the Studio page and both
        # crashes of the user's 22:01/22:03 sessions happened while building
        # them. They are built per stage when the 动效 page is first shown.
        self._grid_hosts, self._tiles_built, self._tiles_allowed = {}, set(), False
        self._tiles_pending = {}   # stage -> (key, label) still to create
        self._tile_timer = QTimer(self)
        self._tile_timer.setSingleShot(True)
        self._tile_timer.timeout.connect(self._continue_tiles)
        self._placed = {}
        self.category = dict.fromkeys(STAGES, 'all')
        self.favourites_only = dict.fromkeys(STAGES, False)       # 2026-12-09: the ★ 收藏 chip
        self.favourite_chips, self.empty_notes = {}, {}
        self.wanted = None               # what the 动效 page's search found: {'motion:entry:…'}; None: everything
        self.directions = {'entry': None, 'exit': None}
        self.columns = 0
        self._showcase_row = 0
        self._showcase_tiles = []
        self._showcase = QTimer(self)
        self._showcase.setInterval(SHOWCASE_MS)
        self._showcase.timeout.connect(self._showcase_next)
        # 2026-12-04 (pick D): the tile under the pointer plays on the stage above, on this
        # cue's own words. A short wait keeps a sweep across the grid from rebuilding it per tile.
        self._try_key = None
        self._try_timer = QTimer(self)
        self._try_timer.setSingleShot(True)
        self._try_timer.timeout.connect(self._apply_try)
        self._register_choices()
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(7)
        # 2026-11-15 (user's pick A): the stage tabs are a timeline in playback
        # order; its handles drag the entry/exit duration as one undo step.
        from .motion_timeline_ui import MotionTimeline
        self.tabs = MotionTimeline(self)
        self.tabs.setAccessibleName(tr('动效分类'))
        self.tabs.durationDragStarted.connect(lambda _stage: workflow.begin_gesture())
        self.tabs.durationDragged.connect(self.drag_duration)
        self.tabs.durationDragFinished.connect(lambda _stage: workflow.end_gesture())
        # Parameters for the stage in front, in one card (design A): duration,
        # strength, direction, the word colour and what the stage does.
        from ..design.soft_widgets import UnitField, soft_card
        self.params_card, params = soft_card(margins=(12, 8, 12, 8), spacing=6)
        self.duration_row = QWidget(); row = QHBoxLayout(self.duration_row); row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.duration_label = QLabel(tr('持续时间')); self.duration_label.setObjectName('softLabel')
        row.addWidget(self.duration_label)
        self.slider = QSlider(Qt.Horizontal); self.slider.setRange(1, 80); self.slider.setAccessibleName(tr('动效持续时间'))
        row.addWidget(self.slider, 1)
        self.seconds = QDoubleSpinBox(); self.seconds.setDecimals(2); self.seconds.setRange(.01, 4.)
        self.seconds.setSingleStep(.05); self.seconds.setSuffix(tr(' 秒'))
        self.seconds.setKeyboardTracking(False); self.seconds.setAccessibleName(tr('动效持续时间（秒）'))
        self.seconds_field = _slim(UnitField(self.seconds))
        row.addWidget(self.seconds_field)
        params.addWidget(self.duration_row)
        # 2026-12-04 (user): 强度 is a number dragged left and right, 20%–200% of the
        # stage's own movement, laid out like 持续时间. Letting go is one undo step.
        self.strength_row = QWidget(); row = QHBoxLayout(self.strength_row); row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.strength_label = QLabel(tr('强度')); self.strength_label.setObjectName('softLabel')
        for label in (self.duration_label, self.strength_label):
            label.setMinimumWidth(58)             # both sliders start at the same x
        row.addWidget(self.strength_label)
        low, high = (round(limit*100) for limit in STRENGTH_LIMITS)
        self.strength_slider = QSlider(Qt.Horizontal); self.strength_slider.setRange(low, high)
        self.strength_slider.setAccessibleName(tr('动效强度'))
        self.strength_slider.sliderPressed.connect(workflow.begin_gesture)
        self.strength_slider.sliderReleased.connect(workflow.end_gesture)
        row.addWidget(self.strength_slider, 1)
        self.strength_spin = QSpinBox(); self.strength_spin.setRange(low, high); self.strength_spin.setSingleStep(5)
        self.strength_spin.setSuffix('%'); self.strength_spin.setKeyboardTracking(False)
        self.strength_spin.setAccessibleName(tr('动效强度（百分比）'))
        self.strength_field = _slim(UnitField(self.strength_spin))
        row.addWidget(self.strength_field)
        self.strength_slider.valueChanged.connect(self.strength_spin.setValue)
        self.strength_spin.valueChanged.connect(lambda value: self.set_strength(value/100))
        params.addWidget(self.strength_row)
        self.tuning_row = QWidget(); FlowLayout(self.tuning_row, spacing=10)
        self.direction_group = QWidget(self.tuning_row); tuning = QHBoxLayout(self.direction_group)
        tuning.setContentsMargins(0, 0, 0, 0); tuning.setSpacing(6)
        self.tuning_row.layout().addWidget(self.direction_group)
        self.direction_label = QLabel(tr('方向')); self.direction_label.setObjectName('softLabel'); tuning.addWidget(self.direction_label)
        self.direction_buttons = {}
        for value, text in ARROWS:
            button = _chip(text, self.direction_group, 'motionDirection')
            button.setAccessibleName(tr({'left': '从左', 'right': '从右', 'up': '从上', 'down': '从下'}[value]))
            button.clicked.connect(lambda _=False, value=value: self.set_direction(value))
            tuning.addWidget(button); self.direction_buttons[value] = button
        params.addWidget(self.tuning_row)
        self.color_row = QWidget()
        color_layout = QHBoxLayout(self.color_row); color_layout.setContentsMargins(0, 0, 0, 0); color_layout.setSpacing(8)
        color_label = QLabel(tr('强调颜色')); color_label.setObjectName('softLabel')
        color_layout.addWidget(color_label); color_layout.addWidget(self.page.motion_word_color, 1)
        params.addWidget(self.color_row)
        # What the stage does is the timeline segment's tooltip (2026-11-15);
        # the label is kept for callers but no longer takes a row.
        self.explanation = QLabel(self); self.explanation.setObjectName('softMeta'); self.explanation.setWordWrap(True)
        self.explanation.hide()
        # 2026-11-15 (pick A): the parameters of the stage being edited sit
        # right under the timeline instead of below every tile.
        # Category chips and the card grid share one scroll area per stage.
        self.stack = QStackedWidget()
        self.cards_scroll = QScrollArea(); self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setFrameShape(QFrame.NoFrame)
        self.cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # In short workspaces the fixed timeline and footer still fit. Parameters
        # scroll before the tiles rather than shrinking/overlapping the timeline.
        self.cards_scroll.setMinimumHeight(TILE_HEIGHT + 16)  # retain one themed tile plus border/scale rounding
        self.cards_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        scroll_content = QWidget()
        scroll_column = QVBoxLayout(scroll_content)
        scroll_column.setContentsMargins(0, 0, 0, 0)
        scroll_column.setSpacing(10)
        # 2026-12-06 (user): 入场 / 停留 / 出场 scroll with the cards, so scrolling down shows more
        # cards; scroll back up to switch. The preview above stays.
        scroll_column.addWidget(self.tabs)
        scroll_column.addWidget(self.params_card)
        scroll_column.addWidget(self.stack)
        scroll_column.addStretch(1)
        self.cards_scroll.setWidget(scroll_content)
        layout.addWidget(self.cards_scroll, 1)
        # 2026-12-04 (user's pick C): the bar under the chips tells the card under the pointer,
        # or the chosen one; it holds at the top of the view while the cards scroll under it.
        from ..design.card_info import HEIGHT as INFO_HEIGHT, CardInfo, StickyCardInfo
        self.info_slots = {}
        for stage in STAGES:
            host = QWidget(); column = QVBoxLayout(host); column.setContentsMargins(0, 0, 4, 0); column.setSpacing(8)
            chips = QWidget(); flow = FlowLayout(chips)
            self.chips[stage] = {}
            for category, text in [('all', '全部'), *CATEGORIES[stage]]:
                chip = _chip(text, chips)
                chip.clicked.connect(lambda _=False, stage=stage, category=category: self.filter(stage, category))
                flow.addWidget(chip); self.chips[stage][category] = chip
            # 2026-12-09 (user): only the starred cards, with whichever category is picked.
            star = _chip('★ 收藏', chips)
            star.setToolTip(tr('只显示收藏的卡片（点卡片右上角的星标收藏）'))
            star.toggled.connect(lambda on, stage=stage: self.show_favourites(stage, on))
            flow.addWidget(star); self.favourite_chips[stage] = star
            column.addWidget(chips)
            slot = QWidget(); slot.setFixedHeight(INFO_HEIGHT)
            column.addWidget(slot); self.info_slots[stage] = slot
            grid_host = QWidget(); grid = QGridLayout(grid_host); grid.setContentsMargins(0, 0, 0, 0); grid.setSpacing(GRID_GAP)
            grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            self.grids[stage] = grid
            self._grid_hosts[stage] = grid_host
            column.addWidget(grid_host)
            note = QLabel(tr('还没有收藏：点卡片右上角的星标收藏，或右键选「收藏」。'))
            note.setObjectName('softMeta'); note.setWordWrap(True); note.hide()
            column.addWidget(note); self.empty_notes[stage] = note
            column.addStretch(1)
            self.hosts[stage] = host
            self.stack.addWidget(host)
        self.info = CardInfo()
        self.sticky = StickyCardInfo(self.cards_scroll, self.info)
        self.tabs.currentChanged.connect(self.stage_changed)
        self.seconds.valueChanged.connect(self.duration_changed)
        self.slider.valueChanged.connect(lambda value: self.seconds.setValue(value*.05))
        self.page.motion_word_color.currentIndexChanged.connect(self._recolor_words)
        for stage in STAGES:
            self.chips[stage]['all'].setChecked(True)
        from .motion_card_prefs import prefs
        prefs().changed.connect(self._prefs_changed)
        self.refresh_theme_palette()
        self.reflow(3)
        self.stage_changed(0)

    def _register_choices(self):
        """Hidden draft combos carry every catalog key (new ones included)."""
        page = self.page
        for stage, combo in (('entry', page.effect_preset), ('exit', page.effect_exit),
                             ('loop', page.effect_loop), ('words', page.motion_word_mode)):
            for key, label in CHOICES[stage]:
                if combo.findData(key) < 0:
                    combo.addItem(tr(label), key)

    @property
    def cards(self):
        """Every tile, built on first use (internal code reads ``_cards``)."""
        missing = [stage for stage in STAGES if stage not in self._tiles_built or stage in self._tiles_pending]
        if missing:
            self._tiles_allowed = True
            for stage in missing:
                self._build_tiles(stage)
                self._create_tiles(stage)
            self.reflow(self.columns or 3)
        return self._cards

    def _build_tiles(self, stage):
        """Build one visible row first. A page switch cancels further work."""
        if stage in self._tiles_built:
            return False
        self._tiles_built.add(stage)
        self._tiles_pending[stage] = deque(CHOICES[stage])
        self._create_tiles(stage, max(1, self.columns))
        self._schedule_tiles(stage)
        return True

    def _schedule_tiles(self, stage, delay=TILE_GAP_MS):
        if (stage in self._tiles_pending and self.isVisible()
                and stage == self.stages[self.tabs.currentIndex()] and not self._tile_timer.isActive()):
            self._tile_timer.start(delay)

    def _matches(self, stage, key):
        if self.category[stage] not in ('all', CATEGORY.get((stage, key))):
            return False
        if self.wanted is not None and f'motion:{stage}:{key}' not in self.wanted:
            return False
        if self.favourites_only.get(stage, False):
            from .motion_card_prefs import card_key, prefs
            return prefs().is_favourite(card_key('caption', stage, key))
        return True

    def _create_tiles(self, stage, limit=None):
        pending = self._tiles_pending.get(stage)
        host = self._grid_hosts[stage]
        # Searches and category changes can happen before the full catalog
        # exists. Fill their visible results first, in catalog order.
        if pending and limit and not self._matches(stage, pending[0][0]):
            pending = self._tiles_pending[stage] = deque(sorted(
                pending, key=lambda entry: not self._matches(stage, entry[0])))
        started = perf_counter()
        made = 0
        while pending and (limit is None or made < limit):
            key, label = pending.popleft()
            tile = MotionEffectTile(stage, key, label, host)
            tile.clicked.connect(lambda _=False, stage=stage, key=key: self.choose(stage, key))
            tile.hovered.connect(lambda on, stage=stage, key=key: self._hover(stage, key, on))
            self._cards[stage, key] = tile
            made += 1
            if limit and perf_counter() - started >= TILE_BUDGET_S:
                break
        if not pending:
            self._tiles_pending.pop(stage, None)
        if made and stage == 'words':
            self._recolor_words()
        return made

    def _continue_tiles(self):
        stage = self.stages[self.tabs.currentIndex()]
        if stage not in self._tiles_pending or not self.isVisible():
            return
        made = self._create_tiles(stage, max(1, self.columns))
        self.reflow(self.columns or 3)
        if self.stages[self.tabs.currentIndex()] == stage:
            self.fit_stack()
        # Only the new tiles need their selection state; a full sync() would
        # also restart the chosen tile's animation on every turn.
        chosen = self.selected(stage)
        new = [(key, tile) for (tile_stage, key), tile in self._cards.items() if tile_stage == stage][-made:] if made else []
        for key, tile in new:
            tile.set_selected(key == chosen)
        self._schedule_tiles(stage)

    def _hover(self, stage, key, on):
        if on:
            self._try_key = (stage, key)
        elif self._try_key == (stage, key):
            self._try_key = None
        self._try_timer.start(140 if on else 220)
        self.tell(stage, key if on else None)

    def tell(self, stage, key=None):
        """The bar above the cards: ``key``'s card, else the stage's chosen one."""
        info = getattr(self, 'info', None)
        if info is None:
            return
        key = key or self.selected(stage)
        label = dict(CHOICES[stage]).get(key)
        if label is None:
            info.invite()
            return
        group = dict(CATEGORIES[stage]).get(CATEGORY.get((stage, key)), '')
        tag = tr(STAGE_TITLES[stage]) + (' · ' + tr(group) if group else '')
        info.show_card(tr(label), '', tr(HINTS.get((stage, key), '')), tag, key=(stage, key))

    def _apply_try(self):
        if self._try_key is not None and self.isVisible():
            self.workflow.try_on(*self._try_key)
        else:
            self.workflow.stop_trying()

    def _ensure_current_tiles(self):
        if not self._tiles_allowed or not self.isVisible():
            return
        stage = self.stages[self.tabs.currentIndex()]
        if self._build_tiles(stage):
            self.reflow(self.columns or 3)
            self.fit_stack()
            self.sync()
        else:
            # First rows are already interactive. Resume below-fold creation
            # only if the user stays on this tab through the switch.
            self._schedule_tiles(stage, 90)

    # --------------------------------------------------------- showcase --
    def _tiles_in_view(self):
        stage = self.stages[self.tabs.currentIndex()]
        tiles = [tile for (tile_stage, _key), tile in self._cards.items()
                 if tile_stage == stage and tile.isVisible() and not tile.visibleRegion().isEmpty()]
        return sorted(tiles, key=lambda tile: (tile.mapTo(self, QPoint(0, 0)).y(), tile.mapTo(self, QPoint(0, 0)).x()))

    def _showcase_next(self):
        from shiboken6 import isValid
        for tile in self._showcase_tiles:
            if isValid(tile):
                tile.play(False)
        tiles = self._tiles_in_view()
        if not tiles or not self.isVisible():
            self._showcase_tiles = []
            return
        columns = max(1, self.columns or 2)
        rows = max(1, (len(tiles) + columns - 1) // columns)
        row = self._showcase_row % rows
        self._showcase_row = row + 1
        self._showcase_tiles = tiles[row*columns:(row+1)*columns]
        for tile in self._showcase_tiles:
            tile.play(True)

    def hideEvent(self, event):
        self._tile_timer.stop()
        self._showcase.stop()
        from .motion_backdrop import still_for
        still = still_for(self.page)
        if still is not None:
            still.detach(self)
        self._try_timer.stop()
        self._try_key = None
        self.workflow.stop_trying()
        for tile in self._showcase_tiles:
            tile.play(False)
        self._showcase_tiles = []
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # 2026-12-04: every card in view plays its own loop; the stage and the cards play on the
        # source video's current picture.
        from .motion_backdrop import still_for
        still = still_for(self.page)
        if still is not None:
            if not getattr(self, '_still_connected', False):
                still.changed.connect(self._backdrop_changed)
                self._still_connected = True
            still.attach(self)
            self._backdrop_changed()
        stage = self.stages[self.tabs.currentIndex()]
        if stage not in self._tiles_built or stage in self._tiles_pending:
            self._tiles_allowed = True
            # 2026-11-18: the page (timeline, parameters, chips) paints first;
            # its tiles follow on the next turn (_build_tiles, _TilePreviewQueue).
            QTimer.singleShot(0, self, self._ensure_current_tiles)

    def _backdrop_changed(self):
        if not self.isVisible():
            return
        from .motion_backdrop import still_for
        still = still_for(self.page)
        if still is not None and still.image is not None:
            sample = getattr(self.page, 'motion_sample', None)
            if sample is not None and hasattr(sample, 'set_backdrop'):
                sample.set_backdrop(still.image, shade=.22)
        for tile in self._cards.values():
            self._tile_backdrop(tile, still)

    @staticmethod
    def _tile_backdrop(tile, still):
        """The tile plays on its own picture or colour when the user chose one (2026-12-09)."""
        from .motion_card_prefs import prefs
        store = prefs()
        token = store.background_token(tile.card_key)
        own = store.background_picture(tile.card_key) if token is not None else None
        if own is not None:
            tile.set_backdrop(own, ('own', *token))
        elif still is not None and still.image is not None:
            tile.set_backdrop(still.image, still.generation)

    def show_only(self, wanted):
        """Only the cards the 动效 page's search found; None shows every card again."""
        if wanted != self.wanted:
            self.wanted = wanted
            self.reflow(self.columns)
            self.fit_stack()
            self.cards_scroll.verticalScrollBar().setValue(0)

    def show_favourites(self, stage, on):
        self.favourites_only[stage] = bool(on)
        self.reflow(self.columns)
        self.fit_stack()
        self.cards_scroll.verticalScrollBar().setValue(0)

    def _prefs_changed(self, key):
        from .motion_card_prefs import EVERY_CARD
        if key != EVERY_CARD and not key.startswith('caption/'):
            return
        still = getattr(self.page, '_motion_backdrop_still', None)
        for tile in self._cards.values():
            if key in (EVERY_CARD, tile.card_key):
                tile.refresh_prefs()
                self._tile_backdrop(tile, still)
        if any(self.favourites_only.values()):
            self.reflow(self.columns)
            self.fit_stack()

    def _grid_width(self):
        """The width the cards share: the scroll area less the scroll bar's room (kept whether it
        shows or not, as on the 画面效果 page) and the column's right margin."""
        from ..design import card_grid
        if not hasattr(self, 'cards_scroll'):
            return self.width()
        return self.cards_scroll.width() - card_grid.scrollbar_room(self.cards_scroll.verticalScrollBar()) - 4

    def _tile_width(self, columns):
        return max(TILE_MIN_WIDTH, (self._grid_width() - GRID_GAP * (columns - 1)) // max(1, columns))

    # ------------------------------------------------------------ layout --
    def reflow(self, columns):
        changed = self.columns != columns
        self.columns = columns
        for stage, choices in CHOICES.items():
            if stage not in self._tiles_built:
                continue
            grid = self.grids[stage]
            made = [key for key, _ in choices if (stage, key) in self._cards]
            favourites = self.favourites_only.get(stage, False)
            shown = [key for key in made if self._matches(stage, key)]
            # A progressive load normally just appends the next two rows.
            # Keep the previous grid and tile geometry in that case.
            width = self._tile_width(columns)
            old_columns, old_width, old = self._placed.get(stage, (0, 0, ()))
            prefix = len(old) if old_columns == columns and tuple(shown[:len(old)]) == old else 0
            if not prefix:
                while grid.count():
                    grid.takeAt(0)
            for key in made:
                tile = self._cards[stage, key]
                if tile.isHidden() == (key in shown):
                    tile.setVisible(key in shown)
            note = self.empty_notes.get(stage)
            if note is not None:
                note.setText(tr('还没有收藏：点卡片右上角的星标收藏，或右键选「收藏」。') if self.wanted is None else
                             tr('没有匹配的效果，换个词或分类试试。'))
                note.setVisible(not shown and (favourites or self.wanted is not None))
            still = getattr(self.page, '_motion_backdrop_still', None)
            for i, key in enumerate(shown):
                tile = self._cards[stage, key]
                if i < prefix and width == old_width:
                    continue
                tile.fit_width(width)
                if i >= prefix:
                    self._tile_backdrop(tile, still)
                    grid.addWidget(tile, i//columns, i % columns)
            self._placed[stage] = columns, width, tuple(shown)
        if changed:
            self.fit_stack()

    def fit_stack(self):
        stage = self.stages[self.tabs.currentIndex()]
        host = self.hosts[stage]
        # Re-filtering re-adds tiles; until the layouts recompute, the cached
        # hint is the previous filter's (全部 after 柔和 sized for 9 tiles and
        # the 33 fixed-height tiles were drawn on top of each other).
        for layout in (self.grids[stage], host.layout()):
            layout.invalidate()
            layout.activate()
        for i in range(self.stack.count()):
            widget = self.stack.widget(i)
            widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if widget is host else QSizePolicy.Ignored)
        self.stack.setFixedHeight(host.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 2026-12-04 (user): as many a row as the 画面效果 page shows at this width (three in the
        # usual panel), from the same rule.
        from ..design import card_grid
        self.reflow(card_grid.columns_for(self._grid_width()))
        QTimer.singleShot(0, self, self.fit_stack)

    def filter(self, stage, category):
        self.category[stage] = category
        for name, chip in self.chips[stage].items():
            chip.setChecked(name == category)
        self.reflow(self.columns)
        self.fit_stack()
        self.cards_scroll.verticalScrollBar().setValue(0)

    def stage_changed(self, index):
        self._tile_timer.stop()
        self.stack.setCurrentIndex(index)
        self.sticky.follow(self.info_slots[self.stages[index]])
        if self._tiles_allowed and self.isVisible() and self._build_tiles(self.stages[index]):
            self.reflow(self.columns or 3)
        elif self.isVisible():
            self._schedule_tiles(self.stages[index])
        self.fit_stack(); self.sync()
        self.cards_scroll.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------- state --
    def selected(self, stage):
        return str(getattr(self.page, {'entry': 'effect_preset', 'exit': 'effect_exit',
                                      'loop': 'effect_loop', 'words': 'motion_word_mode'}[stage]).currentData() or 'none')

    def direction(self, stage):
        item = spec(stage, self.selected(stage))
        if not item or not item.directional:
            return None
        return self.directions.get(stage) or item.directional

    def load_effect(self, effect):
        """Restore direction choices from a saved cue effect."""
        for stage in ('entry', 'exit'):
            self.directions[stage] = (effect.get(stage) or {}).get('direction')
        self.sync()

    def choose(self, stage, key):
        page = self.page
        item = spec(stage, key) if stage != 'words' else None
        if stage == 'entry':
            # Loading an entrance must not replace the independently chosen exit/loop.
            exit_index, exit_duration = page.effect_exit.currentIndex(), page.effect_out_duration.value()
            page._updating_style_ui = True
            try:
                page._set_combo_data(page.effect_preset, key); self.workflow.controller._load_motion_controls(key, include_other_stages=False)
                page.effect_exit.setCurrentIndex(exit_index); page.effect_out_duration.setValue(exit_duration)
            finally: page._updating_style_ui = False
            self.directions['entry'] = None
            self.workflow.motion_changed()
        elif stage in {'exit', 'loop'}:
            control = page.effect_exit if stage == 'exit' else page.effect_loop
            duration = page.effect_out_duration if stage == 'exit' else page.effect_loop_duration
            with QSignalBlocker(control): page._set_combo_data(control, key)
            if item and not item.legacy:
                # Curated presets start at the timing they were designed for.
                with QSignalBlocker(duration): duration.setValue(item.duration)
            if stage == 'exit':
                self.directions['exit'] = None
            self.workflow.motion_changed()
        else:
            with QSignalBlocker(page.motion_word_mode): page._set_combo_data(page.motion_word_mode, key)
            if key == 'karaoke_wipe': page._set_combo_data(page.motion_word_color, '#4D9FFF')
            elif key in PRESETS: page._set_combo_data(page.motion_word_color, PRESETS[key][2])
            self.workflow.draft_changed()
        self.sync()

    def refresh_theme_palette(self):
        if hasattr(self, 'info'):
            self.info.refresh_theme()
        sheet = _chip_sheet()
        for chips in self.chips.values():
            host = next(iter(chips.values())).parentWidget()
            host.setStyleSheet(sheet)

    def set_strength(self, value):
        """'low' / 'medium' / 'high' or a factor such as 1.15 (the slider gives a factor)."""
        from .studio_style_controller import set_strength_data
        set_strength_data(self.page, value)
        self.sync()

    def set_direction(self, value):
        stage = self.stages[self.tabs.currentIndex()]
        if stage in self.directions:
            self.directions[stage] = value
            self.workflow.motion_changed()
        self.sync()

    def duration_control(self, stage=None):
        """The duration of ``stage``, else of the stage in front."""
        return getattr(self.page, {'entry': 'effect_duration', 'exit': 'effect_out_duration',
                                  'loop': 'effect_loop_duration'}.get(stage or self.stages[self.tabs.currentIndex()], 'effect_duration'))

    def drag_duration(self, stage, milliseconds):
        """A timeline handle moved: the same edit as typing the duration."""
        control = self.page.effect_duration if stage == 'entry' else self.page.effect_out_duration
        control.setValue(int(milliseconds))
        self.sync()

    def timeline_durations(self):
        entry, leave = self.selected('entry'), self.selected('exit')
        return (self.page.effect_duration.value() if entry not in {'none', 'visual_graph'} else 0,
                self.page.effect_out_duration.value() if leave != 'none' else 0)

    def duration_changed(self, seconds):
        control = self.duration_control()
        control.setValue(round(seconds*1000))
        with QSignalBlocker(self.slider): self.slider.setValue(round(seconds/.05))

    def _recolor_words(self, *_):
        color = str(self.page.motion_word_color.currentData() or '')
        for (stage, key), tile in self._cards.items():
            if stage == 'words' and key not in PRESETS and key != 'karaoke_wipe':
                tile.recolor(color)

    def summary(self, stage):
        key = self.selected(stage)
        label = dict(CHOICES[stage]).get(key)
        if label is None:
            label = 'AI 动效' if key == 'visual_graph' else key
        return tr(label), key not in {'none', 'visual_graph'}

    def sync(self):
        page = self.page; stage = self.stages[self.tabs.currentIndex()]
        choices = {name: self.selected(name) for name in self.stages}
        for (card_stage, key), card in self._cards.items():
            card.set_selected(choices[card_stage] == key)
        self.tell(stage, self._try_key[1] if self._try_key and self._try_key[0] == stage else None)
        for i, name in enumerate(self.stages):
            text, active = self.summary(name)
            self.tabs.buttons[i].set_value(text, active)
        current = self.selected(stage)
        timed = stage != 'words'
        self.duration_row.setVisible(timed)
        self.duration_label.setText(tr('循环周期' if stage == 'loop' else '持续时间'))
        with QSignalBlocker(self.seconds):
            self.seconds.setMinimum(.12 if stage == 'loop' else .01)
            self.seconds.setValue(self.duration_control().value()/1000)
        with QSignalBlocker(self.slider): self.slider.setValue(round(self.seconds.value()/.05))
        self.duration_row.setEnabled(current not in {'none', 'visual_graph'})
        from .studio_style_controller import strength_data
        percent = round(strength_factor(strength_data(page))*100)
        self.strength_row.setVisible(timed)
        self.strength_row.setEnabled(current not in {'none', 'visual_graph'})
        with QSignalBlocker(self.strength_spin): self.strength_spin.setValue(percent)
        with QSignalBlocker(self.strength_slider): self.strength_slider.setValue(percent)
        direction = self.direction(stage) if stage in self.directions else None
        for widget in (self.direction_label, *self.direction_buttons.values()):
            widget.setVisible(direction is not None)
        self.direction_group.setVisible(direction is not None)
        self.tuning_row.setVisible(timed and direction is not None)    # 方向 is all it holds now
        for value, button in self.direction_buttons.items():
            button.setChecked(value == direction)
        self.color_row.setVisible(stage == 'words' and current not in {'none', 'word_reveal', 'word_pop'})
        self.params_card.setVisible(timed or not self.color_row.isHidden())
        self.tabs.set_durations(*self.timeline_durations())
        host = getattr(page, 'motion_page', None)
        if host is not None and hasattr(host, 'refresh_counts'):
            host.refresh_counts()
        hint = HINTS.get((stage, current), '')
        self.explanation.setText(tr({'entry': '字幕开始时播放', 'exit': '字幕结束前播放', 'loop': '入场后循环，出场前收起',
                                    'words': '跟随语音中的字词时间'}[stage]) + (' · '+tr(hint) if hint and current != 'none' else ''))
        self.tabs.setTabToolTip(self.tabs.currentIndex(), self.explanation.text())
