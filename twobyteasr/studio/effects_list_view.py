"""The 动效 page as text (2026-12-16, the user's pick, draft 3 「分类栏＋一句说明」).

On the left the kinds, on the right one line per name with a sentence about it. A click opens the line where it is:
its picture, its values and 套用; up and down go to the next one, Enter or a double click puts it on. One view lists
all three halves; ``tool_panel_pages.MotionPage`` swaps it with the cards and owns the search box.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import current_language, tr
from . import effects_list_data as data
from . import palette_effects
from .effects_list_card import OpenCard, theme
from .effects_list_data import EFFECT, FAMILIES, FAVOURITE, MOTION, TRANSITION
from .effects_list_rows import PlaceList, ROLE, RowList

NARROW = 340                 # below this the sentences wait for the opened row


class EffectsListView(QWidget):
    counted = Signal(object)             # {family: how many are found, or how many there are}

    def __init__(self, page, parent=None):
        super().__init__(parent)
        from ..caption_style.motion_card_prefs import prefs
        from .effects_stage_frames import StageFrames
        self.page = page
        self.setObjectName('fxList')
        self.family, self.query, self.cut = MOTION, '', None
        self.caption_targets = None
        self._places = {}                # family -> the place last open in it
        self._language, self._stale, self._still = current_language(), False, None
        self.source = data.Rows(page)
        self.frames = StageFrames(page, self)
        self.card = OpenCard(page)
        self.card.frames = self.frames
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        self.places = PlaceList()
        self.places.setAccessibleName(str(tr('动效分类')))
        edge = QFrame()
        edge.setObjectName('fxlEdge')
        edge.setFixedWidth(1)
        self.list = RowList(self.card, self.source)
        self.nothing = QLabel()
        self.nothing.setObjectName('fxlNothing')
        self.nothing.setWordWrap(True)
        self.nothing.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.nothing.hide()
        line.addWidget(self.places)
        line.addWidget(edge)
        line.addWidget(self.list, 1)
        line.addWidget(self.nothing, 1)
        column.addLayout(line, 1)
        foot = QWidget()
        foot.setObjectName('fxlFoot')
        self.foot_line = QVBoxLayout(foot)
        self.foot_line.setContentsMargins(10, 6, 10, 8)
        self.foot_line.setSpacing(0)
        self.foot_line.addWidget(self._target_bar())
        column.addWidget(foot)
        self.places.currentItemChanged.connect(self._place_chosen)
        self.places.itemClicked.connect(self._place_chosen)
        self.places.to_rows.connect(self.enter)
        self.list.opened.connect(self.open)
        self.list.closed.connect(self.close_row)
        self.list.used.connect(self.put)
        self.list.starred.connect(lambda row: prefs().toggle_favourite(row.card))
        self.list.customContextMenuRequested.connect(self._menu_at)
        self.card.use.connect(lambda: self.take_off() if self.card.on else self.put())
        self.card.apply.connect(self.put)
        self.card.chosen.connect(self._value_chosen)
        self.card.starred.connect(lambda: prefs().toggle_favourite(self.card.row.card))
        self.card.menu.connect(lambda point: self._menu(self.card.row, point))
        self.card.resized.connect(self.list.refit)
        self.frames.arrived.connect(self.card.play)
        prefs().changed.connect(self._prefs_changed)
        self.refresh_theme_palette()
        self.rebuild()

    # ---- which rows
    @property
    def place(self):
        return self._places.get(self.family) or self.source.first_place(self.family)

    @property
    def stage(self):
        """The caption stage the list stands at, for the card view."""
        at = (self._places.get(MOTION) or '').partition('/')[0]
        return at if at in data.STAGES else data.STAGES[0]

    def stand_at(self, stage):
        if stage != self.stage:
            self._places[MOTION] = stage
            if self.family == MOTION:
                self.rebuild(keep=False)

    def shown(self):
        """How many rows are listed."""
        return len(self.list.rows())

    def show_family(self, family):
        """Bring one half to the front; while searching, scroll to what was found in it."""
        if family != self.family:
            self.family = family
            self.rebuild(keep=False)
            self.refresh_state()
        elif self.query:
            self._go_to(family)

    def set_query(self, text):
        text = str(text or '').strip()
        if text != self.query:
            self.query = text
            self.rebuild()

    def rebuild(self, keep=True):
        """List the place or the search again; with ``keep`` the open row stays open when it is still listed."""
        if self.query:
            chosen = self.family
            sections, places, counts = self.source.search(self.query, self.family)
        else:
            chosen = self.place
            sections, places = self.source.sections(self.family, chosen), self.source.places(self.family, chosen)
            counts = {family: len(self.source.of(family)) for family in FAMILIES}
        self.list.marked = self.query
        was = self.list.fill(sections)
        self.places.fill(places, chosen)
        self._fit()
        self._mark_places()
        self.list.setVisible(bool(sections))
        self.nothing.setVisible(not sections)
        if not sections:
            self.nothing.setText(str(tr('没有匹配的效果，换个词或分类试试。') if self.query else
                                     tr('还没有收藏：点名字右边的星标收藏。') if chosen == FAVOURITE else
                                     tr('还没有用过：套用过的会排在这里。')))
        if not (keep and was and self.list.open_item(was)):
            self.list.blockSignals(True)
            self.list.setCurrentRow(-1)
            self.list.blockSignals(False)
            self.list.verticalScrollBar().setValue(0)
        self._tell_target()
        self.counted.emit(counts)

    def _place_chosen(self, item, *_):
        place = item.data(ROLE) if item is not None else None
        if place is None:
            return
        if self.query:
            self._go_to(place.key)
        elif place.key != self.place:
            self._places[self.family] = place.key
            QTimer.singleShot(0, self, lambda: self.rebuild(keep=False))      # not inside the list's own signal

    def _go_to(self, key):
        """While searching, the column on the left scrolls to a part of what was found."""
        family, _, stage = key.partition(':')
        for at, row in enumerate(self.list.item(at).data(ROLE) for at in range(self.list.count())):
            if row is not None and row.family == family and (not stage or row.stage == stage):
                self.list.scrollToItem(self.list.item(at - 1), QAbstractItemView.ScrollHint.PositionAtTop)
                return

    def _mark_places(self):
        """A dot on the kinds that hold what the selection has; an open stage leaves it to the kind inside it."""
        held = [self.source.by_ident[ident] for ident in self.list.applied if ident in self.source.by_ident]
        stage = self.place.partition('/')[0]
        self.places.holding = {key for row in held if row.family == self.family and not self.query
                               for key in (row.place, row.stage) if key and not (key == row.stage == stage)}
        self.places.viewport().update()

    def enter(self):
        """From the search box or the kinds into the names; opens the first one."""
        self.list.setFocus()
        rows = self.list.rows()
        if rows and not self.list.open_ident:
            self.open(rows[0].ident)

    # ---- the open row
    def open(self, ident):
        row = self.source.by_ident[ident]
        self._show(row)
        self.list.open_item(ident)
        self._follow_target()
        self._tell_target()
        self.card.play()

    def reveal(self, ident):
        """Open ``ident`` wherever it is listed: 万能秒搜 put it on, or its cut point was clicked on the timeline."""
        row, host = self.source.by_ident[ident], self.page.motion_page
        host.show_segment(FAMILIES.index(row.family))
        self.refresh_state()
        if self.list.item_of(ident) is None:
            host.search.clear()
            self._places[row.family] = row.place
            self.rebuild(keep=False)
        self.open(ident)

    def close_row(self):
        self.list.close_item()
        self.list.doItemsLayout()
        self._tell_target()

    def _show(self, row):
        instance = self.list.applied.get(row.ident)
        on = instance is not None
        self.card.show_row(row, data.values(self.page, row, instance, self.cut), on, way=data.direction(self.page, row, on),
                           colour=data.word_colour(self.page, row, on))

    # ---- putting it on
    def put(self):
        """套用: the open row, at its values as they stand, on what is selected."""
        row = self.card.row
        if not self.list.open_ident:
            return
        if self.card.on:
            self.page._show_studio_hint(str(tr('「{name}」已经套用了', name=row.name)))
        elif not palette_effects.put(self.page, row.ident, self.card.settings(), cut=self.cut):
            self.refresh_state()

    def take_off(self):
        row = self.card.row
        data.remove(self.page, row, self.list.applied[row.ident], self.cut)
        self.refresh_state()

    def _value_chosen(self, key, value):
        if self.card.on:                  # before 套用 the values wait in the card
            row = self.card.row
            data.change(self.page, row, key, value, self.list.applied[row.ident], self.cut)
            self.refresh_state()

    # ---- following the workbench
    def refresh_state(self):
        """What the selection carries may have changed: the dots, the target line and the open row."""
        from ..caption_style.studio_style_controller import motion_refresh
        from .effects_library_ui import default_seam
        if current_language() != self._language:
            self._language = current_language()
            self._read_again()
        self.cut = default_seam(self.page, self.cut)
        refresh = motion_refresh(self.page)
        refresh.watch(self)
        refresh.settle()
        self.list.applied = data.applied(self.page, self.cut)
        self._follow_target()
        row = self.card.row
        if self.list.open_ident and not self.card.held:
            instance = self.list.applied.get(row.ident)
            if (instance is not None) != self.card.on:
                self._show(row)
                self.list.refit()
            elif self.card.on:
                self.card.follow(data.values(self.page, row, instance, self.cut))
        self._mark_places()
        self._tell_target()
        self.list.viewport().update()

    @property
    def target_family(self):
        """Whose target the foot tells: the open row's, else the half in front."""
        return self.card.row.family if self.list.open_ident else self.family

    def _follow_target(self):
        family = self.target_family
        self.frames.follow(self.cut if family == TRANSITION else
                           palette_effects.chosen_clips(self.page)[1] if family == EFFECT and self.page.project else None)
        self.frames.request()

    def _target_bar(self):
        from .effects_stack_ui import icon_button
        self.bar = QWidget()
        line = QHBoxLayout(self.bar)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        self.target_label = QLabel()
        self.target_label.setObjectName('fxlTarget')
        self.target_label.setMinimumWidth(1)
        self.target_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.back = icon_button('fa5s.chevron-left', '上一个剪接点')
        self.next = icon_button('fa5s.chevron-right', '下一个剪接点')
        self.back.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        line.addWidget(self.target_label, 1)
        line.addWidget(self.back)
        line.addWidget(self.next)
        self.bar.setFixedHeight(28)
        return self.bar

    def hold_caption_targets(self, widget):
        """The captions' 「应用到 … 语言 …」 card stands at this view's foot while the view is shown."""
        self.caption_targets = widget
        self.foot_line.addWidget(widget)
        self._tell_target()

    def _tell_target(self):
        from .effects_library_ui import _clock, clip_for, seam_targets
        family, project = self.target_family, self.page.project
        if self.caption_targets is not None:
            self.caption_targets.setVisible(family == MOTION)
        self.bar.setVisible(family != MOTION)
        self.back.setVisible(family == TRANSITION)
        self.next.setVisible(family == TRANSITION)
        if family == MOTION:
            return
        if family == EFFECT:
            clips = palette_effects.chosen_clips(self.page)[0] if project is not None else []
            text = tr('加到选中的 {count} 个片段', count=len(clips)) if clips else tr('先在时间轴上选中片段、图片或调整图层')
        else:
            seams = seam_targets(project)
            text = tr('时间线上还没有相接的两个片段。')
            if self.cut in seams:
                text = tr('加到剪接点 {index} / {count} · {time}', index=seams.index(self.cut) + 1, count=len(seams),
                          time=_clock(clip_for(project, self.cut)[1].timeline_out_ms))
            self.back.setEnabled(len(seams) > 1)
            self.next.setEnabled(len(seams) > 1)
        self.target_label.setText(str(text))
        self.target_label.setToolTip(str(text))

    def _step(self, step):
        from .effects_library_ui import go_to_seam
        self.cut = go_to_seam(self.page, self.cut, step) or self.cut
        self.refresh_state()

    # ---- favourites, the user's own names
    def _read_again(self):
        self.source = self.list.source = data.Rows(self.page)
        at = self.list.verticalScrollBar().value()
        self.rebuild()
        self.list.verticalScrollBar().setValue(at)

    def _prefs_changed(self, _key):
        self._stale = not self.isVisible()
        if not self._stale:
            self._read_again()
            self.card.refresh_star()

    def _menu_at(self, point):
        item = self.list.itemAt(point)
        row = item.data(ROLE) if item is not None else None
        if row is not None:
            self._menu(row, self.list.viewport().mapToGlobal(point))

    def _menu(self, row, point):
        from ..caption_style.motion_card_prefs import add_menu_items
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.list, theme_on_show=True)
        add_menu_items(menu, row.card, row.name, caption=row.family == MOTION, parent=self)
        menu.exec(point)

    # ---- size, show, colours
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        self.list.narrow = self.places.narrow = narrow = self.width() < NARROW
        self.places.setFixedWidth(max(64 if narrow else 96, min(self.places.needed(), round(self.width() * .36))))

    def showEvent(self, event):
        super().showEvent(event)
        from ..caption_style.motion_backdrop import still_for
        still = still_for(self.page)
        if still is not None:
            if still is not self._still:
                self._still = still
                still.changed.connect(self._still_changed)
            still.attach(self)
        if self._stale:
            self._stale = False
            self._read_again()
        self._still_changed()
        self.refresh_state()

    def hideEvent(self, event):
        if self._still is not None:
            self._still.detach(self)
        super().hideEvent(event)

    def _still_changed(self):
        if self._still is not None and self._still.image is not None:
            self.card.words.set_backdrop(self._still.image, shade=.22)
        self.card.play()

    def refresh_theme_palette(self):
        t = theme()
        self.setStyleSheet(f'''QWidget#fxList, QWidget#fxlFoot {{ background: {t.panel}; }}
            QListWidget#fxlRows, QListWidget#fxlPlaces {{ background: transparent; border: 0; outline: 0; padding: 4px 0; }}
            QFrame#fxlEdge {{ background: {t.border}; border: 0; }}
            QLabel#fxlNothing {{ background: transparent; color: {t.text_muted}; font-size: 13px; padding: 14px; }}
            QLabel#fxlTarget {{ background: transparent; color: {t.text_secondary}; font-size: 12px; }}
            QToolButton#fxIcon {{ background: transparent; border: 0; border-radius: 8px; }}
            QToolButton#fxIcon:hover {{ background: {t.surface_elevated}; }}''')
        self.card.refresh_theme_palette()


__all__ = ['EffectsListView']
