"""新手教学 as a page of the window: what this film needs now (2026-12-21).

User: 「现在看着太过素，且没什么重点，也不知道学什么 … 如果有能更融入他们日常使用的教程就好了」, then of three drafts:
「二和三都挺不错的，这两个结合吧」. So the page starts from the film in the user's hands. On top the five steps of its
kind (draft 三) with what is done; below, the one thing worth doing now and up to two more, found in the film itself
(draft 二). 「换一种」 shows the six kinds. The fifteen demonstrations stay: the field at the top finds them, and
the step to do now offers its own.

A film open in the workbench is read there; else the last one is read from its file on a thread. Nothing on this
page changes a file: every button that does something opens the film in the workbench first.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QMenu, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..design.home_colours import home_colours
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from . import film_facts, film_notes, film_recipes
from .film_parts import (AskCard, ChipLine, FilmPicture, HowRow, InkText, KindCard, LineRow, PictureButton, RecipeCell, Says, Sheet,
                         StepCard, Still, recipe_picture)
from .home_paint import InkLabel, LinkButton, ThickButton, body_font
from .ui_zoom import px

POSES = {'game': 'cheer', 'live': 'think', 'talk': 'nod', 'teach': 'write', 'movie': 'read', 'song': 'beam'}
NARROW = 1180            # logical px: under this the two small sheets go below the big one


class _Reader(QObject):
    """Brings what a thread read back to the window."""

    read = Signal(int, object, object)
    exported = Signal(int)                   # its history says so; that can come later


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def _button(text: str, role: str, icon: str = '', *, height: int = 46, size: float = 16.5, pad: int = 18, playful: bool = False,
            values: dict | None = None) -> ThickButton:
    button = ThickButton(role=role, height=height, depth=5 if height > 40 else 4, size=size, pad=pad, playful=playful)
    bind_text(button, text, **(values or {}))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        install_themed_icon(button, icon, 'primary')
    return button


class FilmPage(QScrollArea):
    """``window``: the main window. ``show_now()`` is called each time the page is opened."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName('filmPage')
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setStyleSheet('QScrollArea#filmPage, QWidget#filmBody {background: transparent; border: none;}')
        body = QWidget()
        body.setObjectName('filmBody')
        self.setWidget(body)
        self.viewport().setAutoFillBackground(False)
        self.root = QVBoxLayout(body)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.entry, self.facts, self.kind, self.picked, self.asking = {}, None, '', '', False
        self.cover, self.now, self.done, self._token, self._shape = QPixmap(), -1, [], 0, None
        self.finding = False                  # the list of demonstrations is shown
        self.cards, self.kind_cards, self.cells, self.found = [], [], [], []      # what is on the page now
        self._size = QSize()
        self._reader = _Reader(self)
        self._reader.read.connect(self._was_read)
        self._reader.exported.connect(self._was_exported)
        self._build_head()
        self.holder = QWidget()
        self.view = QVBoxLayout(self.holder)
        self.view.setContentsMargins(0, 0, 0, 0)
        self.root.addWidget(self.holder, 1)
        self.verticalScrollBar().rangeChanged.connect(self._bar_room)
        self.apply_ui_zoom(None)

    # ------------------------------------------------------------ the head
    def _build_head(self) -> None:
        self.head = QHBoxLayout()
        self.title = InkLabel('', 32, elide=Qt.TextElideMode.ElideRight)
        self.title.text_font = lambda: body_font(self.title.text_size, playful=True)
        self.head.addWidget(self.title, 1)
        self.film_button = PictureButton(menu=True)
        self.film_button.clicked.connect(self._choose_film)
        self.kind_button = PictureButton()
        self.kind_button.clicked.connect(self.ask_kind)
        self.find = QLineEdit()
        self.find.setObjectName('filmFind')
        bind_text(self.find, '想做的事，比如：剪掉开头', property='placeholderText')
        self.find.textEdited.connect(lambda _text: self._find())
        self.find.installEventFilter(self)
        self.find.setClearButtonEnabled(True)
        self.keys_button = _button('快捷键', 'pill', 'fa5s.keyboard', height=44, size=16, pad=15)
        self.keys_button.clicked.connect(self._open_shortcuts)
        self.close_button = _button('关掉', 'pill', 'fa5s.times', height=44, size=16, pad=15)
        self.close_button.clicked.connect(self._leave)
        for widget in (self.film_button, self.kind_button, self.find, self.keys_button, self.close_button):
            self.head.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self.root.addLayout(self.head)

    def _bar_room(self, _low=0, high=None) -> None:
        """The scroll bar gets its own strip instead of lying on the last card. Only a new view or a new window size
        takes the strip back: narrower pictures are lower, so the same view would go back and forth for ever."""
        if (self.verticalScrollBar().maximum() if high is None else high) > 0:
            self._set_strip(px(16))

    def _set_strip(self, room: int) -> None:
        margins = self.root.contentsMargins()
        if margins.right() != room:
            self.root.setContentsMargins(margins.left(), margins.top(), room, margins.bottom())

    def _style_find(self) -> None:
        home = home_colours()
        self.find.setFixedHeight(px(44))
        self.find.setStyleSheet(
            f'QLineEdit#filmFind {{background: {home.calm.cell}; color: {home.ink}; border: 1.5px solid {home.calm.line};'
            f' border-radius: {px(13)}px; padding: 0 {px(14)}px; min-height: {px(41)}px; max-height: {px(41)}px; font-size: {px(16)}px;'
            f' selection-background-color: {home.main.face};'
            f' selection-color: {home.main.ink};}} QLineEdit#filmFind:focus {{border-color: {home.main.face};}}')

    def refresh_theme_palette(self) -> None:
        self._style_find()
        self.update()

    def apply_ui_zoom(self, _factor) -> None:
        self.root.setSpacing(px(16))
        self.root.setContentsMargins(0, px(4), 0, px(8))
        self.head.setSpacing(px(12))
        self.view.setSpacing(px(16))
        self._style_find()
        if self.view.count():
            self.rebuild()

    def retranslate(self) -> None:
        self.rebuild()

    # ------------------------------------------------------------ which film
    def _studio(self):
        studio = self.window_.built_page('studio')
        return studio if studio is not None and getattr(studio, 'project', None) is not None else None

    def show_now(self) -> None:
        """The page comes on screen: the film may have changed since."""
        self.find.clear()
        self.finding = False
        studio = self._studio()
        if studio is not None:
            path = str(getattr(studio, 'project_path', '') or '')
            entry = dict(path=path, name=film_facts.project_name(studio))
        elif self.entry.get('path') and self.picked:
            entry = self.entry
        else:
            recent = self.window_.__dict__.get('_studio_recent_entries') or []
            entry = dict(recent[0]) if recent else {}
        self.take(entry)

    def take(self, entry: dict) -> None:
        """Read this film and show it."""
        self.entry, self.facts, self.asking = dict(entry or {}), None, False
        self._token += 1
        token, path, studio = self._token, str(self.entry.get('path') or ''), self._studio()
        self.cover = QPixmap()
        _clear(self.view)
        if not path:
            self.kind = film_notes.last_kind() or film_recipes.DEFAULT_KIND
            self.rebuild()
            return
        live = studio is not None and str(getattr(studio, 'project_path', '') or '') == path
        if live:
            from ..studio.studio_finish_flow import project_glossaries
            ids, project_id = tuple(project_glossaries(studio)[0]), str(studio.project.project_id)
        else:
            ids, project_id = tuple(self._home_glossaries()), ''
        store = getattr(studio, '_learning_store', None)
        # Most films are read before anybody could see that she is reading.
        QTimer.singleShot(250, self, lambda: self.rebuild() if token == self._token and self.facts is None else None)

        def work():
            facts, extra = None, {}
            try:
                extra['terms'] = film_facts.own_terms(ids) if live else None
                if not live:
                    if store is None:
                        from ..glossary.glossary_learning import GlossaryLearningStore
                        learned = GlossaryLearningStore()
                    else:
                        learned = store
                    facts = film_facts.read_file(path, str(self.entry.get('name') or ''), store=learned, library_ids=ids)
            except Exception:  # noqa: BLE001 - an unreadable project file: the page says so
                extra['failed'] = True
            try:
                from .recent_project_checks import read_project_cover
                extra['cover'] = read_project_cover(path)[1]
            except Exception:  # noqa: BLE001 - no picture
                pass
            try:
                self._reader.read.emit(token, facts, extra)
                from ..storage.project_stage_history import recent_stages
                rows = recent_stages(project_id or (facts.project_id if facts else ''), 64).result(timeout=20)
                if film_facts.was_exported(rows):
                    self._reader.exported.emit(token)
            except Exception:  # noqa: BLE001 - the window was closed meanwhile, or there is no history
                pass
        threading.Thread(target=work, daemon=True, name='film-page').start()

    def _home_glossaries(self) -> list:
        try:
            return list(self.window_._enabled_glossary_ids())
        except Exception:  # noqa: BLE001 - the home page is not built yet
            return []

    def _was_read(self, token: int, facts, extra: dict) -> None:
        if token != self._token:
            return
        studio = self._studio()
        if facts is None and studio is not None and str(getattr(studio, 'project_path', '') or '') == self.entry.get('path'):
            facts = film_facts.read_page(studio, terms=extra.get('terms') or [])
        image = extra.get('cover')
        self.cover = QPixmap.fromImage(image) if isinstance(image, QImage) and not image.isNull() else QPixmap()
        self.facts = facts
        if facts is None:                                # the file is gone or cannot be read
            self.entry = {}
            self.kind = film_notes.last_kind() or film_recipes.DEFAULT_KIND
        else:
            kind, _ticked = film_notes.film(facts.project_id)
            known = kind or film_facts.guess_kind(facts) or film_notes.last_kind()
            self.asking = not known                      # never asked before: that comes first
            self.kind = known or film_recipes.DEFAULT_KIND
        self.rebuild()

    def _was_exported(self, token: int) -> None:
        if token == self._token and self.facts is not None and not self.facts.exported:
            self.facts.exported = True
            self.rebuild()

    def _choose_film(self) -> None:
        menu = QMenu(self)
        entries = self.window_.__dict__.get('_studio_recent_entries') or []
        for entry in entries[:8]:
            action = menu.addAction(str(entry.get('name') or entry.get('path')))
            action.setCheckable(True)
            action.setChecked(entry.get('path') == self.entry.get('path'))
            action.triggered.connect(lambda _checked=False, chosen=dict(entry): self._film_chosen(chosen))
        if entries:
            menu.addSeparator()
        menu.addAction(str(tr('选一段新的视频')), self.begin_new)
        menu.addAction(str(tr('先用范例工程练手')), self.window_._open_sample_project)
        menu.exec(self.film_button.mapToGlobal(self.film_button.rect().bottomLeft()))

    def _film_chosen(self, entry: dict) -> None:
        self.picked = entry.get('path') or ''
        self.take(entry)

    # ------------------------------------------------------------ building a view
    def rebuild(self) -> None:
        """Draw what is known now. Everything below the head is made anew: it is a few dozen painted widgets."""
        _clear(self.view)
        self.cards, self.kind_cards, self.cells, self.found = [], [], [], []
        finding, self._shape = self.finding, self._shape_now()
        self._set_strip(0)
        film = bool(self.entry.get('path')) and not self.asking
        self.film_button.setVisible(bool(self.entry.get('path')))
        self.kind_button.setVisible(film and not finding)
        self.keys_button.setVisible(not film or finding)
        bind_text(self.close_button, '返回' if finding else '关掉')
        install_themed_icon(self.close_button, 'fa5s.arrow-left' if finding else 'fa5s.times', 'primary')
        recipe = film_recipes.kind_of(self.kind)
        self.film_button.set(self.cover, str(self.entry.get('name') or ''))
        self.kind_button.set(recipe_picture('kind-' + recipe.key), str(tr('换一种') if self._shape[0] else tr('{kind}，换一种', kind=tr(recipe.name))))
        self.film_button.most = 200 if self._shape[0] else 300
        self.find.setFixedWidth(px(170 if self._shape[0] else 236))
        if finding:
            self._show_found()
        elif not film:
            self._show_kinds()
        elif self.facts is None:
            self._show_reading()
        else:
            self._show_film()
        self.verticalScrollBar().setValue(0)

    def _set_title(self, text: str, **values) -> None:
        bind_text(self.title, text, **values)

    def _show_reading(self) -> None:
        self._set_title('我先看看这支片')
        sheet = Sheet()
        row = QHBoxLayout(sheet)
        row.setContentsMargins(px(30), px(40), px(30), px(40))
        row.addWidget(Says(str(tr('看看做到哪一步了，马上好。')), pose='read', height=150))
        self.view.addWidget(sheet)
        self.view.addStretch(1)

    # ---- the film
    def _show_film(self) -> None:
        recipe, facts = film_recipes.kind_of(self.kind), self.facts
        _kind, ticked = film_notes.film(facts.project_id)
        self.done, self.now = film_facts.progress(recipe, facts, ticked)
        step = recipe.steps[self.now] if self.now >= 0 else None
        self._set_title(film_recipes.HEADS[step.id] if step is not None else '这支片做好了')
        main, rest = film_facts.arrange(recipe, facts, self.now)
        self.view.addLayout(self._road(recipe, main))
        self.grid = QGridLayout()
        self.grid.setSpacing(px(18))
        self.big = self._thing_sheet(main) if main is not None else self._step_sheet(step) if step is not None else self._finished_sheet()
        used = {step.picture} if main is None and step is not None else set()
        self.small = [self._small_sheet(thing, used) for thing in rest]
        self.flexible = [len(thing.rows) > 1 for thing in rest]
        if len(self.small) < 2 and step is not None and step.chapter:
            self.small.append(self._demonstration_sheet(step, used))
            self.flexible.append(False)
        self._place_sheets()
        self.view.addLayout(self.grid, 1)
        self.view.addLayout(self._foot(step))

    def _place_sheets(self) -> None:
        grid = self.grid
        while grid.count():
            grid.takeAt(0)
        for row in range(4):
            grid.setRowStretch(row, 0)
        if self._shape[0] or not self.small:
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 0)
            for row, sheet in enumerate((self.big, *self.small)):
                grid.addWidget(sheet, row, 0)
            return
        grid.addWidget(self.big, 0, 0, len(self.small), 1)
        for row, sheet in enumerate(self.small):
            grid.addWidget(sheet, row, 1)
            grid.setRowStretch(row, 1 if self.flexible[row] or not any(self.flexible) else 0)
        grid.setColumnStretch(0, 1000)
        grid.setColumnStretch(1, 576)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self._size != self.size():             # the window's, not the room the scroll bar takes
            self._size = self.size()
            self._set_strip(0)
        if self._shape is not None and self._shape != self._shape_now():
            QTimer.singleShot(0, self, lambda: self.rebuild() if self._shape != self._shape_now() else None)

    def _shape_now(self) -> tuple[bool, int, int]:
        """(narrow, lines a small sheet has room for, width of its picture): the page is laid out again only when one
        of these changes."""
        tall = max(0, self.height() - px(780))
        return (self.width() < px(NARROW), min(3, max(1, 1 + (self.height() - px(740)) // px(56))),
                min(288, 168 + tall // px(20) * 16))

    def _road(self, recipe, main):
        row = QHBoxLayout()
        row.setSpacing(px(12))
        self.cards = []
        for index, step in enumerate(recipe.steps):
            card = StepCard(str(tr(step.title)), recipe_picture(step.picture))
            state = 'now' if index == self.now else 'done' if self.done[index] else 'later'
            card.set_state(state, self._note(step, state, main))
            card.clicked.connect(lambda _checked=False, key=step.id: self.show_step(key))
            row.addWidget(card, 128 if state == 'now' else 100)
            self.cards.append(card)
        return row

    def _note(self, step, state: str, main) -> str:
        """What this film has of it, in one line."""
        facts = self.facts
        if state == 'done':
            if step.id == 'captions':
                return str(tr('{count} 句，都在了', count=len(facts.rows)))
            if step.id == 'colours':
                return (str(tr('{count} 个人，分得开', count=len(facts.speakers))) if len(facts.speakers) > 1
                        else str(tr('没分说话人，不用管')))
            if step.id == 'sections':
                return str(tr('分好 {count} 段了', count=facts.chapters))
            if step.id == 'translate':
                return str(tr('{count} 句有翻译', count=facts.translated))
            return str(tr('做好了'))
        if state == 'now':
            if main is not None and main.rows:
                left = sum(item.count for item in facts.wrong) if step.id == 'names' and facts.wrong else len(main.rows)
                return str(tr('还有 {count} 处', count=left)) if step.id == 'names' else str(tr('现在做这个'))
            return str(tr('现在做这个'))
        return str(tr(step.line))

    def _sheet(self, *, margins=(24, 20, 24, 22), gap: int = 14):
        sheet = Sheet()
        box = QVBoxLayout(sheet)
        box.setContentsMargins(*(px(side) for side in margins))
        box.setSpacing(px(gap))
        return sheet, box

    def _picture(self, picture: QPixmap, ratio: float = 16 / 9) -> FilmPicture:
        shown = FilmPicture(ratio=ratio)
        shown.set_picture(picture)
        shown.highest = lambda: max(px(150), self.height() - px(400))
        return shown

    @staticmethod
    def _heading(text: str, size: float = 25) -> InkText:
        return InkText(text, size, playful=True)

    def _thing_sheet(self, thing) -> Sheet:
        """The one thing to do now, with the lines it is about."""
        sheet, box = self._sheet()
        columns = QHBoxLayout()
        columns.setSpacing(px(26))
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(px(14))
        right.setSpacing(px(9))
        left.addWidget(self._heading(str(tr(thing.title, **thing.values)), 27))
        picture = self._picture(self.cover)
        left.addWidget(picture)
        left.addWidget(InkText(str(tr(thing.note, **thing.values)), 16.5))
        buttons = QHBoxLayout()
        buttons.setSpacing(px(12))
        act = _button(thing.act, 'main', values=thing.values, height=50, size=18, pad=20)
        act.clicked.connect(lambda: self.do_thing(thing))
        buttons.addWidget(act)
        if thing.learn:
            learn = _button(thing.learn, 'pill', height=50, size=17)
            learn.clicked.connect(lambda: self.show_step(thing.step))
            buttons.addWidget(learn)
        buttons.addStretch(1)
        left.addLayout(buttons)
        left.addStretch(1)
        for row in thing.rows[:6]:
            right.addWidget(self._line(row, thing))
        step = film_recipes.step_of(self.kind, thing.step)
        if not thing.rows and step is not None:
            for number, line in enumerate(step.how, 1):
                right.addWidget(HowRow(number, str(tr(line))))
        more = len(thing.rows) - 6 if thing.key != 'doubtful' else thing.values.get('count', 0) - len(thing.rows)
        if more > 0:
            right.addWidget(InkLabel(str(tr('还有 {count} 句', count=more)), 15, lambda home: home.calm.soft))
        right.addStretch(1)
        right.addWidget(Says(str(tr(thing.say or '做好了会自己打勾，不用回来报告。'))))
        columns.addLayout(left, 50)
        columns.addLayout(right, 50)
        box.addLayout(columns, 1)
        return sheet

    def _line(self, row, thing) -> LineRow:
        colour = (row.look or '#ffffff') if thing.key in ('colours', 'nameless') else ''
        line = LineRow(row.start_ms, row.text, thing.swap, colour=colour)
        line.setToolTip(str(tr('去工作台听这一句')))
        line.clicked.connect(lambda: self.in_workbench(lambda studio: self._go_to(studio, row.id)))
        return line

    def _step_sheet(self, step) -> Sheet:
        """Nothing in the film tells of it: the step itself, and what to press."""
        sheet, box = self._sheet()
        columns = QHBoxLayout()
        columns.setSpacing(px(26))
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(px(14))
        right.setSpacing(px(10))
        left.addWidget(self._heading(str(tr(step.line)), 24))
        picture = self._picture(recipe_picture(step.picture), 16 / 10)
        left.addWidget(picture)
        buttons = QHBoxLayout()
        buttons.setSpacing(px(12))
        go = _button(step.go, 'main', height=50, size=18, pad=20)
        go.clicked.connect(lambda: self.show_step(step.id))
        buttons.addWidget(go)
        buttons.addStretch(1)
        left.addLayout(buttons)
        left.addStretch(1)
        for number, line in enumerate(step.how, 1):
            right.addWidget(HowRow(number, str(tr(line))))
        right.addStretch(1)
        right.addWidget(Says(str(tr('点「带我去做」，我指给你看。')), pose='nod'))
        columns.addLayout(left, 52)
        columns.addLayout(right, 48)
        box.addLayout(columns, 1)
        return sheet

    def _finished_sheet(self) -> Sheet:
        sheet, box = self._sheet()
        columns = QHBoxLayout()
        columns.setSpacing(px(26))
        picture = self._picture(self.cover)
        right = QVBoxLayout()
        right.setSpacing(px(14))
        right.addWidget(self._heading(str(tr('五步都做好了')), 27))
        right.addWidget(InkText(str(tr('名字和颜色都记住了，下一支片会省不少事。')), 17))
        buttons = QHBoxLayout()
        buttons.setSpacing(px(12))
        new = _button('再做一支新的', 'main', 'fa5s.plus', height=50, size=18, pad=20)
        new.clicked.connect(self.begin_new)
        back = _button('打开这支片', 'pill', height=50, size=17)
        back.clicked.connect(lambda: self.in_workbench(None))
        buttons.addWidget(new)
        buttons.addWidget(back)
        buttons.addStretch(1)
        right.addLayout(buttons)
        right.addStretch(1)
        right.addWidget(Says(str(tr('辛苦啦，成片给我也看看！')), pose='cheer', height=130))
        columns.addWidget(picture, 47)
        columns.addLayout(right, 53)
        box.addLayout(columns, 1)
        return sheet

    def _beside(self, box, words, name: str, used: set) -> None:
        """``words``, with the picture ``name`` at their right unless this view has it already."""
        if not name or name in used or self._shape[0]:
            box.addWidget(words)
            return
        used.add(name)
        row = QHBoxLayout()
        row.setSpacing(px(16))
        row.addWidget(words, 1, Qt.AlignmentFlag.AlignTop)
        row.addWidget(Still(recipe_picture(name), width=self._shape[2]), 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(row)

    def _small_sheet(self, thing, used: set) -> Sheet:
        sheet, box = self._sheet(margins=(22, 18, 22, 20), gap=11)
        box.addWidget(self._heading(str(tr(thing.title, **thing.values)), 23))
        for row in thing.rows[:self._shape[1]]:
            box.addWidget(self._line(row, thing))
        words = InkText(str(tr(thing.note, **thing.values)), 16)
        self._beside(box, words, '' if thing.rows else film_recipes.THING_PICTURES.get(thing.key, ''), used)
        box.addStretch(1)
        act = _button(thing.act, 'enter', values=thing.values)
        act.clicked.connect(lambda: self.do_thing(thing))
        box.addWidget(act, 0, Qt.AlignmentFlag.AlignLeft)
        return sheet

    def _demonstration_sheet(self, step, used: set) -> Sheet:
        from .tutorial_chapters import BY_ID
        chapter = BY_ID[step.chapter]
        sheet, box = self._sheet(margins=(22, 18, 22, 20), gap=11)
        box.addWidget(self._heading(str(tr('还是不太会？看我做一遍')), 23))
        words = InkText(str(tr('「{title}」，约 {minutes} 分钟，用示范素材，不会动到你的片子。', title=tr(chapter.title), minutes=chapter.minutes)), 16)
        self._beside(box, words, step.picture, used)
        box.addStretch(1)
        go = _button('看示范', 'enter', 'fa5s.play')
        go.clicked.connect(lambda: self.demonstrate(chapter.id))
        box.addWidget(go, 0, Qt.AlignmentFlag.AlignLeft)
        return sheet

    def _foot(self, step):
        row = QHBoxLayout()
        row.setSpacing(px(12))
        if step is not None:
            ready = _button('这步好了，下一步', 'pill', 'fa5s.check', height=40, size=16, pad=16)
            ready.clicked.connect(lambda: self.tick(step.id))
            row.addWidget(ready)
            row.addWidget(InkLabel(str(tr('后面几步先不用管，做到那里再说。')), 15.5, lambda home: home.ink_window), 1)
        else:
            row.addStretch(1)
        row.addWidget(InkLabel(str(tr('做片时要不要我提醒')), 15.5, lambda home: home.ink_window))
        row.addWidget(self._reminders())
        return row

    def _reminders(self) -> QWidget:
        """How often 兔白 may speak up in the workbench (``micro_upgrade``)."""
        from .home_language_panel import SegmentedChoice
        from .micro_upgrade import MicroUpgradeTracker
        studio = self.window_.built_page('studio')
        tracker = getattr(studio, '_micro_upgrade_tracker', None) or MicroUpgradeTracker()
        combo = QComboBox()
        for key, words in (('all', '遇到重复的手工活就提一句'), ('less', '一次最多提两句，隔久一点'), ('off', '做片时不提醒')):
            combo.addItem(str(tr(words)), key)
        combo.setCurrentIndex(max(0, combo.findData(tracker.level)))
        combo.currentIndexChanged.connect(lambda _index: tracker.set_level(combo.currentData()))
        choice = SegmentedChoice(combo, {'all': '遇到就说', 'less': '少一点', 'off': '不要'}, name='做片时要不要我提醒')
        choice.setFixedWidth(px(270))
        return choice

    # ---- the kinds
    def ask_kind(self) -> None:
        self.asking = True
        self.rebuild()

    def _show_kinds(self) -> None:
        recipe = film_recipes.kind_of(self.kind)
        self._set_title('你平常做哪一种片？')
        self.kind_button.setVisible(False)
        cards = QHBoxLayout()
        cards.setSpacing(px(12))
        self.kind_cards = []
        for kind in film_recipes.KINDS:
            card = KindCard(str(tr(kind.name)), recipe_picture('kind-' + kind.key))
            card.setChecked(kind.key == recipe.key)
            card.clicked.connect(lambda _checked=False, key=kind.key: self._look_at(key))
            cards.addWidget(card, 1)
            self.kind_cards.append(card)
        self.view.addLayout(cards)
        sheet, box = self._sheet(margins=(26, 14, 26, 16), gap=14)
        top = QHBoxLayout()
        top.setSpacing(px(14))
        words = QVBoxLayout()
        words.setSpacing(px(6))
        words.addStretch(1)
        words.addWidget(self._heading(str(tr(recipe.title)), 29))
        words.addWidget(InkText(str(tr(recipe.line)), 17))
        words.addStretch(1)
        top.addLayout(words, 1)
        top.addWidget(self._pose(POSES[recipe.key]), 0, Qt.AlignmentFlag.AlignBottom)
        film = bool(self.entry.get('path')) and self.facts is not None
        if film:
            go = _button('照这套做「{name}」', 'main', values=dict(name=self._short(self.entry.get('name') or '')), height=54, size=19, pad=24, playful=True)
            go.clicked.connect(self.use_kind)
            other = _button('选一段新的视频', 'pill', height=48, size=16.5)
            other.clicked.connect(self.begin_new)
        else:
            go = _button(recipe.first, 'main', height=54, size=19, pad=24, playful=True)
            go.clicked.connect(self.begin_new)
            other = _button('先用范例工程练手', 'pill', height=48, size=16.5)
            other.clicked.connect(lambda: self._practise())
        top.addWidget(other, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(go, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(top)
        cells = QHBoxLayout()
        cells.setSpacing(px(12))
        self.cells = []
        for step in recipe.steps:
            cell = RecipeCell(str(tr(step.title)), str(tr(step.line)), recipe_picture(step.picture))
            cell.clicked.connect(lambda _checked=False, key=step.chapter: self.demonstrate(key))
            bind_text(cell, '只看这一步的示范', property='toolTip')
            cells.addWidget(cell, 1)
            self.cells.append(cell)
        box.addLayout(cells)
        foot = QHBoxLayout()
        chips = ChipLine()
        if not film:
            chips.set_items(str(tr('点了会先帮你')), [(icon, str(tr(text))) for icon, text in recipe.sets])
        foot.addWidget(chips, 1)
        foot.addWidget(InkLabel(str(tr('只想学其中一步，点那张图就行')), 15, lambda home: home.calm.soft))
        box.addLayout(foot)
        self.view.addWidget(sheet)
        self.view.addStretch(1)

    @staticmethod
    def _short(name: str, most: int = 12) -> str:
        return name if len(name) <= most else name[:most - 1] + '…'

    def _pose(self, move: str) -> QWidget:
        from ..design.bunny_mascot import BunnyMascot
        mascot = BunnyMascot(height=px(96), motion='bob')
        QTimer.singleShot(0, mascot, lambda: mascot.play(move))
        return mascot

    def _look_at(self, key: str) -> None:
        self.kind = key
        self.rebuild()

    def use_kind(self) -> None:
        """This film is one of these: its page, with the steps it has already."""
        film_notes.set_kind(self.kind, self.facts.project_id)
        film_notes.set_strip(self.facts.project_id, True)
        self._tell_studio()
        self.asking = False
        self.rebuild()

    def _tell_studio(self) -> None:
        studio = self._studio()
        if studio is not None and self.facts is not None and str(studio.project.project_id) == self.facts.project_id:
            from .film_guide import guide_of
            guide_of(studio).opened()

    # ------------------------------------------------------------ finding a demonstration
    def _find(self) -> None:
        """Every demonstration there is, those the typed words mean first."""
        self.finding = True
        self.rebuild()
        self.find.setFocus()

    def _leave(self) -> None:
        """「返回」 from the list to the film, 「关掉」 to the home page."""
        if not self.finding:
            self.window_._return_to_settings()
            return
        self.finding = False
        self.find.clear()
        self.find.clearFocus()
        self.rebuild()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.find:
            if event.type() == QEvent.Type.MouseButtonPress and not self.finding:
                QTimer.singleShot(0, self, self._find)
            elif event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape and self.finding:
                self._leave()
                return True
        return super().eventFilter(watched, event)

    def _show_found(self) -> None:
        from . import onboarding, tutorial_chapters
        from .tutorial_centre import matches
        typed = self.find.text().strip()
        seen = set(onboarding.load_state().get('chapters_done') or ())
        every = [chapter for chapter in tutorial_chapters.CATALOG if not chapter.soon]
        found = [chapter for chapter in every if matches(chapter.id, typed)]
        self._set_title('这几个是你要的吗？' if typed and found else '想做哪件事？')
        sheet, box = self._sheet(gap=16)
        self.found = [chapter.id for chapter in found]
        if not found:
            box.addWidget(Says(str(tr('没找到「{words}」。换个说法试试，或者直接问我。', words=typed)), pose='think', height=130))
            ask = _button('问问兔白', 'main', 'fa5s.comment-dots', height=48)
            ask.clicked.connect(lambda: self.window_._open_bunny_chat())
            box.addWidget(ask, 0, Qt.AlignmentFlag.AlignLeft)
        self._ask_cards(box, found, seen)
        self.view.addWidget(sheet)
        others = [chapter for chapter in every if chapter not in found]
        if others:
            sheet, box = self._sheet(gap=14)
            box.addWidget(self._heading(str(tr('别的也可以看看')), 22))
            self._ask_cards(box, others, seen)
            self.view.addWidget(sheet)
        self.view.addStretch(1)

    def _ask_cards(self, box, chapters, seen) -> None:
        from .tutorial_centre import ICONS, question
        grid = QGridLayout()
        grid.setSpacing(px(12))
        across = 2 if self._shape[0] else 3
        for index, chapter in enumerate(chapters):
            card = AskCard(ICONS.get(chapter.id, 'fa5s.play'), str(tr(question(chapter.id))),
                           str(tr('{title}，约 {minutes} 分钟', title=tr(chapter.title), minutes=chapter.minutes)),
                           seen=chapter.id in seen)
            card.clicked.connect(lambda _checked=False, key=chapter.id: self.demonstrate(key))
            grid.addWidget(card, index // across, index % across)
        for column in range(across):
            grid.setColumnStretch(column, 1)
        box.addLayout(grid)

    def demonstrate(self, chapter: str) -> None:
        """A demonstration on its own material; it ends on this page, with this film."""
        self.picked = self.entry.get('path') or ''
        self.window_._tutorial_back_to_film = True
        self.window_._start_home_tour(chapter)

    def _open_shortcuts(self) -> None:
        from .feature_search import _settings
        _settings(self.window_, '快捷键')()

    # ------------------------------------------------------------ doing it
    def tick(self, step: str) -> None:
        film_notes.tick(self.facts.project_id, step)
        if not film_notes.film(self.facts.project_id)[0]:
            film_notes.set_kind(self.kind, self.facts.project_id)
        self._tell_studio()
        self.rebuild()

    def begin_new(self) -> None:
        """No film yet: what the button says it sets up first, then the way in that this kind has."""
        window = self.window_
        film_notes.set_kind(self.kind)
        window._return_to_settings()

        def go():
            if self.kind == 'live':
                from .link_download_controller import show_link_download
                show_link_download(window)
                return
            if self.kind == 'game':
                from .bunny_chat import reveal_widget
                reveal_widget(window.content_tiles)
                window.content_tiles.more().click()
                return
            if self.kind == 'movie' and window._ai_unlocked():
                index = window.subtitle_output.findData('bilingual')
                if index >= 0:
                    window.subtitle_output.setCurrentIndex(index)
            window._choose_media()
        QTimer.singleShot(250, window, go)

    def _practise(self) -> None:
        film_notes.set_kind(self.kind)
        self.window_._open_sample_project()

    def in_workbench(self, then) -> None:
        """This film in the workbench, then ``then(studio)``."""
        studio, path = self._studio(), str(self.entry.get('path') or '')
        project_id = self.facts.project_id if self.facts is not None else ''
        kind = self.kind

        def ready(page):
            if page is None or page.project is None or (project_id and str(page.project.project_id) != project_id):
                return
            from .film_guide import guide_of
            guide_of(page).start(kind)
            if then is not None:
                QTimer.singleShot(200, page, lambda: then(page))
        if studio is not None and str(getattr(studio, 'project_path', '') or '') == path:
            self.window_.open_studio_project()
            QTimer.singleShot(0, studio, lambda: ready(studio))
        else:
            self.window_.open_studio_project(path, on_ready=ready)

    @staticmethod
    def _go_to(studio, cue_id: str) -> None:
        from .film_places import go_to_row
        go_to_row(studio, cue_id)

    def do_thing(self, thing) -> None:
        def run(studio):
            from .film_guide import guide_of
            from .film_places import do_thing
            # The file was read a while ago: only what is still true in the open film is done.
            here = film_facts.read_page(studio, terms=guide_of(studio).terms())
            found = next((item for item in film_facts.things(here) if item.key == thing.key), None)
            if found is None:
                studio._show_studio_hint(str(tr('这一处已经改好了')))
            else:
                do_thing(studio, found)
        self.in_workbench(run)

    def show_step(self, step: str) -> None:
        """「带我去做」. Before there are captions, the way in is the home page."""
        if step == 'captions' and (self.facts is None or not self.facts.rows):
            self.begin_new()
            return

        def run(studio):
            from .film_guide import guide_of
            guide_of(studio).show_step(step)
        self.in_workbench(run)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(1200), px(760))


__all__ = ['FilmPage']
