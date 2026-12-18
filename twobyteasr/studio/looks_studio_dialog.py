"""The Looks studio: the large picture, categories and a film strip of looks below, the look's tools in a drawer on
the right, in the product's own rounded window: the top bar is the title bar (drag to move, double-click to
maximise) with the window buttons at its end.

Everything happens in a draft (``LookDraft``); 确定 writes it to the layer as one undo step. A look under the mouse
in the strip, or a tool under the mouse in the library, is shown on the large picture before it is chosen; pinned
tools stay when another look is chosen. Pins live only while the window is open. The library draws what each tool
does as a small picture of its own (``looks_pictograms``); only the strip's cards and the large picture are drawn
from the user's frame.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sys

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton, QStackedWidget, QToolButton,
                               QToolTip, QVBoxLayout, QWidget)

from ..app.rounded_window import SHADOW, RoundedWindow, WindowButtons
from ..design.studio_theme import apply_secondary_surface_theme, create_studio_menu
from ..i18n import bind_text, tr
from ..playback import color_grading_engine as color
from ..playback import looks_catalog, looks_engine as looks
from ..playback import looks_variations as variations
from .color_grading_ui import apply_effects, color_target, look_picture
from .looks_drawer import ToolLibrary, ToolList
from .looks_icons import STAGE_COLOURS, look_icon, stage_ink
from .looks_panel import GROUPS, stored_look
from .looks_stage import PILL_INK, CategoryBar, LookStage
from .looks_tools_ui import LookDraft, _theme
from .looks_widgets import ORIGINAL, LookGrid, LookRenderer, LookThumbnails, look_title

LONGEST = 1280              # pixels of the large picture's longer side
DRAWER = 340                # width of the tools drawer
STRIP_CELL = 176            # width of a card in the film strip
HOVER_MS = 90               # the mouse rests this long on a card or a library row before the picture shows it
SAID = 440                  # px of a message beside the title (it must not crowd the search box); all of it is in its tooltip
WINDOW_BUTTON = 34          # side of a window button, as the icon buttons of the top bar


class StudioWindowButtons(WindowButtons):
    """Minimise, maximise / restore and close at the end of the top bar. Minimising takes the window the studio
    belongs to along: the studio is modal to it and has no taskbar button of its own to come back from."""

    def __init__(self, window):
        super().__init__(window)
        self.minimize_button = self._button('fa5s.minus', '最小化', self.minimize)
        self.layout().insertWidget(0, self.minimize_button)
        for button in (self.minimize_button, self.maximize_button, self.close_button):
            button.setFixedSize(WINDOW_BUTTON, WINDOW_BUTTON)
            button.setAutoDefault(False)

    def minimize(self):
        owner = self.window_.parentWidget()
        (owner.window() if owner is not None else self.window_).showMinimized()


class LooksStudioDialog(QDialog):
    _loaded = Signal(object, str)

    def __init__(self, page, identity, spec, layers, stamp, aspect, parent=None, *, masks=()):
        super().__init__(parent or page)
        self.page, self.identity, self.picture, self.finished_once = page, identity, None, False
        self.library = looks_catalog.Library()
        self.unreadable, self.previewing = False, None
        try:
            self.draft = LookDraft(spec, self)
        except (ValueError, TypeError):
            self.draft, self.unreadable = LookDraft(None, self), True
        self.setObjectName('looksStudio')
        self.setWindowTitle(tr('Looks 工作室'))
        apply_secondary_surface_theme(self)     # before the children: one polish instead of three
        from ..app import ui_zoom               # at the zoom already: no second polish when it shows
        ui_zoom.set_sheet(self, ui_zoom.logical_sheet(self)+self._style(), emphasis=False)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        outer = QVBoxLayout(self)               # its margin is the frame's shadow
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QFrame()
        self.root.setObjectName('looksRoot')
        outer.addWidget(self.root)
        layout = QVBoxLayout(self.root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_top())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        layout.addLayout(body, 1)
        body.addWidget(self._build_left(), 1)
        body.addWidget(self._build_drawer(masks))
        # The product's frame instead of the Windows one: the top bar moves the window, a double-click on it
        # maximises and restores, the edges resize.
        self.chrome = RoundedWindow(self, self.root, title_areas=[self.top_bar], buttons=self.window_buttons)

        self.thumbnails = LookThumbnails(self)
        self.thumbnails.drawn.connect(self._thumbnail)
        self.renderer = LookRenderer(self)
        self.renderer.rendered.connect(self._rendered)
        self.renderer.failed.connect(self._failed)
        self.hover_timer = QTimer(self, singleShot=True, interval=HOVER_MS)
        self.hover_timer.timeout.connect(self._show_hovered)
        self._hovered = ('', '')
        self.draft.changed.connect(self._draft_changed)
        self._loaded.connect(self._picture_arrived)
        self._reader = reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix='looks-studio-frame')
        self.destroyed.connect(lambda *_: reader.shutdown(wait=False, cancel_futures=True))
        self.finished.connect(self._finished)
        self.apply_theme()
        self.refresh_list()
        if self.draft.state('grade') or not self.draft.spec['tools']:
            self.tools.open('grade')        # temperature and vibrance in view from the start
        self._draft_changed()
        self._fit_screen()
        grade = None
        track_clip = self._clip()
        if track_clip is not None:
            grade = track_clip[1].effects.get(color.GRADE)
        self._reader.submit(self._read, layers, identity[2], color.grade_spec(grade), stamp, aspect)

    # ---- construction
    def _build_top(self):
        bar = self.top_bar = QFrame()
        bar.setObjectName('looksTopBar')
        bar.setFixedHeight(56)
        row = QHBoxLayout(bar)
        row.setContentsMargins(18, 0, 11, 0)
        row.setSpacing(10)
        heading = QLabel(tr('Looks 工作室'))
        heading.setObjectName('looksHeading')
        row.addWidget(heading)
        self.title = QLabel()
        self.title.setObjectName('looksLookName')
        row.addWidget(self.title)
        self.status = QLabel()
        self.status.setObjectName('looksStatus')    # padded always: a warning only changes its colours
        row.addWidget(self.status, 0, Qt.AlignVCenter)      # as tall as its words: a warning is a pill, not a band
        row.addStretch(1)
        self.search = QLineEdit()
        self.search.setObjectName('looksSearch')
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(200)
        self.search.addAction(look_icon('search', _theme().text_muted), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setAccessibleName(tr('搜索外观'))
        bind_text(self.search, '中文、英文或拼音', property='placeholderText')
        self.search.textChanged.connect(self._searched)
        row.addWidget(self.search)
        self.compare = self._top_button('split', '前后对比：左边原片，右边外观；拖动画面上的分隔线', checkable=True)
        self.compare.toggled.connect(self.canvas_compare)
        row.addWidget(self.compare)
        self.save_button = self._top_button('save', '保存为我的外观：存进「自定义」，以后任何工程都能用')
        self.save_button.clicked.connect(self._ask_save)
        row.addWidget(self.save_button)
        row.addWidget(self._divider())
        self.cancel_button = QPushButton(tr('取消'))
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QPushButton(tr('确定'))
        self.ok_button.setObjectName('looksPrimary')
        self.ok_button.clicked.connect(self.apply)
        for button in (self.cancel_button, self.ok_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addWidget(self._divider())
        self.window_buttons = StudioWindowButtons(self)
        row.addWidget(self.window_buttons)
        return bar

    @staticmethod
    def _divider():
        line = QFrame()
        line.setObjectName('looksDivider')
        line.setFixedSize(1, 24)
        return line

    def _top_button(self, icon, tip, *, checkable=False):
        button = QToolButton()
        button.setObjectName('looksTopIcon')
        button.setCheckable(checkable)
        button.setFixedSize(34, 34)
        button.setIconSize(QSize(18, 18))
        button.setIcon(look_icon(icon, _theme().text_secondary, _theme().disabled))
        button.setCursor(Qt.PointingHandCursor)
        button.setAccessibleName(tr(tip.split('：')[0]))
        bind_text(button, tip, property='toolTip')
        return button

    def _build_left(self):
        left = QWidget()
        left.setObjectName('looksLeft')
        column = QVBoxLayout(left)
        column.setContentsMargins(16, 12, 16, 12)
        column.setSpacing(10)
        self.stage = LookStage()
        self.canvas = self.stage.canvas
        self.strength = self.stage.pill.slider
        self.strength.valueChanged.connect(lambda value: self.draft.set_strength(value/100))
        self.canvas.centre_moved.connect(lambda x, y: self.draft.set_values('radial', dict(x=x, y=y)))
        self.canvas.set_message(tr('正在读取当前画面…'))
        column.addWidget(self.stage, 1)
        self.categories = CategoryBar(GROUPS)
        self.categories.picked.connect(lambda _key: self.refresh_list())
        column.addWidget(self.categories)
        self.grid = LookGrid(strip=True, cell_width=STRIP_CELL)
        self.grid.chosen.connect(self.choose)
        self.grid.starred.connect(self.star)
        self.grid.menu_wanted.connect(self._menu)
        self.grid.hovered.connect(lambda look_id: self._hover('look', look_id))
        column.addWidget(self.grid)
        self.nothing = QLabel()
        self.nothing.setObjectName('looksEmpty')
        self.nothing.setAlignment(Qt.AlignCenter)
        self.nothing.setWordWrap(True)
        self.nothing.setFixedHeight(self.grid.height())
        column.addWidget(self.nothing)
        return left

    def _build_drawer(self, masks):
        self.drawer = QStackedWidget()
        self.drawer.setObjectName('looksDrawer')
        self.drawer.setFixedWidth(DRAWER)
        self.tools = ToolList(self.draft, masks)
        self.tools.add_wanted.connect(self.show_library)
        self.tools.opened.connect(lambda *_: self._show_ring())
        self.drawer.addWidget(self.tools)
        self._tool_library = None
        return self.drawer

    @property
    def tool_library(self):
        if self._tool_library is None:
            library = self._tool_library = ToolLibrary()
            library.back.connect(self.show_tools)
            library.hovered.connect(lambda tool: self._hover('tool', tool))
            library.picked.connect(self.add_tool)
            self.drawer.addWidget(library)
        return self._tool_library

    @property
    def pinned(self):
        return self.tools.pinned

    def _fit_screen(self):
        screen = self.screen().availableGeometry()
        edge = 2*SHADOW                     # the shadow around the frame belongs to the window
        self.setMinimumSize(min(1180+edge, screen.width()-40), min(700+edge, screen.height()-60))
        self.resize(min(1440+edge, screen.width()-80), min(900+edge, screen.height()-80))

    def apply_theme(self):
        theme = _theme()
        self.canvas.set_colours(theme.media, theme.accent)
        self.grid.apply_theme(theme)

    @staticmethod
    def _style():
        theme = _theme()
        on_accent = getattr(theme, 'text_on_accent', '') or '#ffffff'
        side = WINDOW_BUTTON

        def wash(colour, alpha):
            found = QColor(colour)
            return f'rgba({found.red()},{found.green()},{found.blue()},{alpha})'
        # Every label rule names the dialog: ``QDialog#looksStudio QLabel`` (two names and an id) outranks a bare
        # ``QLabel#name``, which left the heading at 13 px and the pill's words dark on its dark pill.
        stages = ''.join(f'QDialog#looksStudio QLabel#looksCardTitle[stage="{stage}"], QDialog#looksStudio QLabel#looksShelfTitle[stage="{stage}"] '
                         f'{{color:{stage_ink(stage, theme)}}}\n' for stage in STAGE_COLOURS)
        return stages+f'''
QDialog#looksStudio {{background:transparent;color:{theme.text}}}
QFrame#looksRoot {{background:{theme.app_background};border:none}}
QDialog#looksStudio QLabel {{background:transparent;color:{theme.text_secondary};font-size:13px}}
QFrame#looksTopBar {{background:{theme.panel};border-bottom:1px solid {theme.border}}}
QFrame#looksDivider {{background:{theme.border}}}
QDialog#looksStudio QLabel#looksHeading {{color:{theme.text};font-size:16px;font-weight:700}}
QDialog#looksStudio QLabel#looksLookName {{color:{theme.text_muted};font-size:14px;padding-left:4px}}
QDialog#looksStudio QLabel#looksDrawerTitle {{color:{theme.text};font-size:15px;font-weight:700}}
QDialog#looksStudio QLabel#looksPageTitle {{color:{theme.text};font-size:16px;font-weight:700}}
QDialog#looksStudio QLabel#looksMuted {{color:{theme.text_muted};font-size:12px}}
QDialog#looksStudio QLabel#looksStatus {{color:{theme.text_muted};font-size:12px;padding:4px 10px;border:1px solid transparent;border-radius:8px}}
QDialog#looksStudio QLabel#looksStatus[tone="error"] {{background:{theme.warning_soft};color:{theme.text};border-color:{theme.warning}}}
QDialog#looksStudio QLabel#looksHint {{color:{theme.text_muted};font-size:12px}}
QDialog#looksStudio QLabel#looksCount {{color:{theme.text_muted};font-size:12px}}
QDialog#looksStudio QLabel#looksCardTitle {{font-size:13px;font-weight:700}}
QDialog#looksStudio QLabel#looksShelfTitle {{font-size:14px;font-weight:700}}
QDialog#looksStudio QLabel#looksToolValue {{color:{theme.text_muted};font-size:12px}}
QDialog#looksStudio QLabel#looksEmpty {{color:{theme.text_muted};font-size:13px;background:{theme.panel};border-radius:10px}}
QDialog#looksStudio QLabel#looksCaption {{color:{theme.text_secondary};font-size:12px}}
QDialog#looksStudio QLabel#looksPillText {{color:{PILL_INK};font-size:13px}}
QDialog#looksStudio QLabel#looksNotice {{background:{theme.warning_soft};color:{theme.text};border-radius:8px;padding:8px 10px;font-size:12px}}
QDialog#looksStudio QFrame#looksToolHead {{background:transparent;border:none;border-radius:8px}}
QDialog#looksStudio QFrame#looksToolHead[open="true"] {{background:{wash(theme.text, 14)}}}
QDialog#looksStudio QToolButton#looksStageAdd {{background:{wash(theme.text, 14)};border:none;border-radius:6px}}
QDialog#looksStudio QToolButton#looksStageAdd:hover {{background:{theme.selected}}}
QDialog#looksStudio QToolButton#looksBack {{background:{theme.surface_elevated};border:none;border-radius:8px}}
QDialog#looksStudio QToolButton#looksBack:hover {{background:{theme.selected}}}
QStackedWidget#looksDrawer {{background:{theme.panel};border-left:1px solid {theme.border}}}
QWidget#looksFields, QScrollArea#looksDrawerScroll, QScrollArea#looksDrawerScroll > QWidget > QWidget {{background:transparent;border:none}}
QFrame#looksPill {{background:rgba(18,14,20,215);border:1px solid rgba(255,255,255,30);border-radius:20px}}
QDialog#looksStudio QPushButton {{background:{theme.surface_elevated};color:{theme.text};border:none;border-radius:8px;padding:0 14px;min-height:32px;font-size:13px}}
QDialog#looksStudio QPushButton:hover {{background:{theme.selected}}}
QDialog#looksStudio QPushButton:disabled {{color:{theme.disabled}}}
QDialog#looksStudio QPushButton#looksPrimary {{background:{theme.accent};color:{on_accent};font-weight:700;padding:0 26px}}
QDialog#looksStudio QPushButton#looksPrimary:hover {{background:{theme.accent_hover}}}
QDialog#looksStudio QPushButton#looksAdd {{background:{theme.accent_soft};color:{theme.text};min-height:28px;border-radius:14px;padding:0 12px 0 8px;font-size:12px;font-weight:700}}
QDialog#looksStudio QPushButton#looksAdd:hover {{background:{theme.accent}}}
QDialog#looksStudio QPushButton#looksToolName {{background:transparent;color:{theme.text};text-align:left;padding:0 2px;min-height:28px;font-size:13px}}
QDialog#looksStudio QPushButton#looksToolName:checked {{font-weight:700}}
QDialog#looksStudio QPushButton#looksToolName[faded="true"] {{color:{theme.text_muted}}}
QDialog#looksStudio QPushButton#looksCategory {{background:transparent;color:{theme.text_secondary};border:1px solid {theme.border};border-radius:16px;min-height:30px;padding:0 12px 0 6px;font-size:12px}}
QDialog#looksStudio QPushButton#looksCategory:hover {{background:{theme.surface_elevated};color:{theme.text}}}
QDialog#looksStudio QPushButton#looksCategory:checked {{background:{theme.accent_soft};border-color:{theme.accent};color:{theme.text};font-weight:700}}
QDialog#looksStudio QPushButton#looksMore {{background:{wash(theme.text, 18)};min-height:28px;font-size:12px;border-radius:14px;padding:0 10px}}
QDialog#looksStudio QPushButton#looksMore:hover {{background:{wash(theme.text, 34)}}}
QDialog#looksStudio QPushButton#looksMore:checked {{background:{theme.accent_soft};color:{theme.text};font-weight:700}}
QDialog#looksStudio QPushButton#looksSmall {{min-height:26px;font-size:12px;padding:0 10px;background:transparent;border:1px solid {theme.border}}}
QDialog#looksStudio QPushButton#windowControl, QDialog#looksStudio QPushButton#windowControlClose {{background:transparent;border:none;border-radius:8px;padding:0;min-width:{side}px;max-width:{side}px;min-height:{side}px;max-height:{side}px}}
QDialog#looksStudio QPushButton#windowControl:hover {{background:{theme.surface_elevated}}}
QDialog#looksStudio QPushButton#windowControl:pressed {{background:{theme.selected}}}
QDialog#looksStudio QPushButton#windowControlClose:hover, QDialog#looksStudio QPushButton#windowControlClose:pressed {{background:{theme.danger}}}
QDialog#looksStudio QToolButton#looksIcon {{background:transparent;border:none;border-radius:6px}}
QDialog#looksStudio QToolButton#looksIcon:hover {{background:{theme.surface_elevated}}}
QDialog#looksStudio QFrame#looksPill QToolButton#looksIcon:hover {{background:rgba(255,255,255,30)}}
QDialog#looksStudio QToolButton#looksTopIcon {{background:transparent;border:none;border-radius:8px}}
QDialog#looksStudio QToolButton#looksTopIcon:hover {{background:{theme.surface_elevated}}}
QDialog#looksStudio QToolButton#looksTopIcon:checked {{background:{theme.accent_soft}}}
QDialog#looksStudio QLineEdit#looksSearch {{background:{theme.input_surface};border:1px solid {theme.border};border-radius:16px;color:{theme.text};padding:0 8px;min-height:30px;font-size:13px}}
QDialog#looksStudio QLineEdit#looksSearch:focus {{border-color:{theme.accent}}}
QDialog#looksStudio QDoubleSpinBox {{background:{theme.input_surface};border:1px solid {theme.border};border-radius:6px;color:{theme.text};padding:0 4px;min-height:24px;max-height:24px;font-size:12px}}
QDialog#looksStudio QDoubleSpinBox:focus {{border-color:{theme.accent}}}
'''

    # ---- the picture
    def _read(self, layers, selected, grade, stamp, aspect):
        picture, error = None, ''
        try:
            picture = look_picture(layers, selected, grade, stamp, aspect, LONGEST)
        except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
            error = str(exc)
        try:
            self._loaded.emit(picture, error)
        except RuntimeError:                # closed while reading
            pass

    def _picture_arrived(self, picture, error):
        if self.finished_once:
            return
        if picture is None:
            self.canvas.set_message(error or tr('播放头处没有这个片段的画面；把播放头移到片段上再打开。'))
            return
        self.picture = picture
        self.canvas.set_message('')
        self.canvas.set_pictures(color.rgba_image(picture.pixels), None)
        self.stage.place_pill()
        self._draw()
        self.draw_thumbnails()

    def _shown_spec(self):
        return self.previewing if self.previewing is not None else self.draft.stored()

    def _draw(self):
        if self.picture is not None:
            self.renderer.request(self.picture, self._shown_spec())

    def _rendered(self, image, _spec):
        self.canvas.set_message('')
        self.canvas.set_pictures(self.canvas.before, image)
        self.stage.place_pill()

    def _failed(self, message):
        self.canvas.set_message(message)

    def canvas_compare(self, on):
        self.canvas.set_compare(on)

    def draw_thumbnails(self):
        if self.picture is not None:
            shown = self.grid.ids()
            others = [look.id for look in self.library.looks() if look.id not in set(shown)]
            self.thumbnails.start(self.picture, {look_id: self.library.spec_of(look_id) for look_id in (*shown, *others)
                                                 if look_id != ORIGINAL},
                                  width=round(self.grid.cell.width()*self.devicePixelRatioF()))

    def _thumbnail(self, look_id, image):
        self.grid.set_thumbnail(look_id, image)
        self.categories.thumbnail_arrived(look_id, image)

    # ---- before a click: the look or tool under the mouse
    def _hover(self, kind, key):
        self._hovered = (kind, key)
        self.hover_timer.start()

    def _show_hovered(self):
        kind, key = self._hovered
        if not key:
            self.preview(None)
        elif kind == 'look':
            chosen = None if key == ORIGINAL else self.library.spec_of(key)
            name = tr('原片') if key == ORIGINAL else self.grid.index_of(key).data() or ''
            self.preview(variations.pinned_into(chosen, self.draft.stored(), self.pinned) or {}, tr('预览：{name}', name=name))
        else:
            self.preview(variations.with_tool(self.draft.stored(), key),
                         tr('预览：加上{name}', name=tr(looks.TOOLS[key].name)))

    def preview(self, spec, tag=''):
        """Show ``spec`` (a look, {} for none) instead of the draft until ``preview(None)``."""
        if spec is None and self.previewing is None:
            return
        self.previewing = spec
        self.canvas.set_tag(tag if spec is not None else '')
        self._draw()

    # ---- the list
    def current_group(self):
        return self.categories.current()

    def choose_group(self, key):
        self.categories.set_current(key)
        self.refresh_list()

    def _searched(self, text):
        if text.strip() and self.current_group():
            self.categories.set_current('')     # words are looked for everywhere; a group can be picked afterwards
        self.refresh_list()

    def refresh_list(self):
        found = self.library.looks(self.current_group(), self.search.text())
        searching = bool(self.search.text().strip())
        self.grid.set_looks(found, favourites=self.library.favourites, original=not searching and self.current_group() == '')
        self.grid.setVisible(bool(found))
        self.nothing.setVisible(not found)
        self.nothing.setText(tr('没有找到外观，换个词试试') if searching else {
            'favourites': tr('把鼠标移到外观上，点星标就会收藏到这里'), 'recent': tr('用过的外观会出现在这里'),
            'custom': tr('调好后点上方的保存，就会存到这里')}.get(self.current_group(), ''))
        self._mark_current()

    def _mark_current(self):
        self.grid.set_current(self.draft.spec.get('preset', '') or (ORIGINAL if not self.draft.spec['tools'] else ''))

    def choose(self, look_id):
        chosen = None if look_id == ORIGINAL else self.library.spec_of(look_id)
        self.previewing = None
        self.canvas.set_tag('')
        self.draft.load(variations.pinned_into(chosen, self.draft.stored(), self.pinned))

    def star(self, look_id):
        self.library.toggle_favourite(look_id)
        if self.current_group() == 'favourites':
            self.refresh_list()
        else:
            self.grid.favourites = set(self.library.favourites)
            self.grid.viewport().update()

    def _menu(self, look_id, position):
        menu = create_studio_menu(self)
        marked = look_id in self.library.favourites
        menu.addAction(tr('取消收藏') if marked else tr('收藏'), lambda: self.star(look_id))
        if self.library.get(look_id).category == 'custom':
            menu.addAction(tr('重命名…'), lambda: self._ask_rename(look_id))
            menu.addAction(tr('删除'), lambda: self.delete_look(look_id))
        menu.popup(position)

    # ---- the user's looks
    def _ask(self, title, text=''):
        name, accepted = QInputDialog.getText(self, title, tr('外观名称'), text=text)
        return name.strip() if accepted else ''

    def _ask_save(self):
        if name := self._ask(tr('保存为我的外观'), look_title(self.draft.stored(), self.library)):
            self.save_look(name)

    def _ask_rename(self, look_id):
        if name := self._ask(tr('重命名外观'), self.library.get(look_id).name):
            self.rename_look(look_id, name)

    def say(self, text, *, error=False):
        """The line beside the title. A refusal shows there as a warning, not in the muted grey of a note."""
        tone = 'error' if error else None
        if self.status.property('tone') != tone:
            self.status.setProperty('tone', tone)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        shown = self.status.fontMetrics().elidedText(text, Qt.ElideRight, SAID)   # one line beside the title
        self.status.setText(shown)
        self.status.setToolTip(text if error or shown != text else '')

    def save_look(self, name):
        try:
            saved = self.library.save(name, self.draft.stored())
        except (ValueError, OSError) as exc:
            self.say(str(exc), error=True)
            return
        object_mask = self.draft.spec['tools'].get('object', {}).get('mask_id')
        self.draft.load(dict(self.library.spec_of(saved.id), strength=self.draft.spec['strength']))
        if object_mask:                     # the library's copy names no object of this clip; the clip's keeps it
            self.draft.set_value('object', 'mask_id', object_mask)
        self.search.clear()
        self.choose_group('custom')
        self.draw_thumbnails()
        self.say(tr('已保存「{name}」', name=saved.name))

    def rename_look(self, look_id, name):
        try:
            self.library.rename(look_id, name)
        except (ValueError, OSError) as exc:
            self.say(str(exc), error=True)
        self.refresh_list()
        self._show_title()

    def delete_look(self, look_id):
        try:
            self.library.delete(look_id)
        except OSError as exc:
            self.say(str(exc), error=True)
        self.refresh_list()
        self._show_title()

    # ---- the tools
    def show_library(self, stage=''):
        """The tool library, at ``stage``'s tools (from that stage's +) or at the top."""
        self.drawer.setCurrentWidget(self.tool_library)
        self.tool_library.refresh(self.draft.spec['tools'])
        self.tool_library.show_stage(stage)

    def show_tools(self):
        self.drawer.setCurrentIndex(0)
        self.preview(None)

    def add_tool(self, tool):
        self.preview(None)
        self.draft.set_values(tool, {})
        self.show_tools()
        self.tools.open(tool)

    def _show_ring(self):
        shown = 'radial' in self.tools.open_tools() and self.draft.state('radial')
        self.canvas.set_ring(tuple(self.draft.value('radial', key) for key in ('x', 'y', 'radius', 'stretch', 'feather')) if shown else None)

    def _draft_changed(self):
        strength = round(self.draft.spec['strength']*100)
        self.strength.blockSignals(True)
        self.strength.setValue(strength)
        self.strength.blockSignals(False)
        self.strength.update()
        self.stage.pill.value.setText(f'{strength}%')
        self.save_button.setEnabled(looks.active(self.draft.stored()))
        if self._tool_library is not None:
            self._tool_library.refresh(self.draft.spec['tools'])
        self._mark_current()
        self._show_title()
        self._show_ring()
        self._draw()

    def _show_title(self):
        name = look_title(self.draft.stored(), self.library)
        self.title.setText(name or tr('原片'))
        self.canvas.set_names(tr('原片'), name or tr('原片'))
        if self.unreadable:
            self.status.setText(tr('片段上的外观由更新的版本制作，这里读不出来；点「确定」会用新的外观替换它。'))

    # ---- the end
    def _clip(self):
        from .color_grading_ui import _clip_by_identity
        return _clip_by_identity(self.page, self.identity)

    def apply(self):
        value = stored_look(self.draft.stored())
        found = self._clip()
        if self.unreadable and value is None:
            self.reject()
            return
        before = found[1].effects.get(looks.KEY) if found else None
        if before and before.get('on', True) is False and value is not None and dict(before, on=True) == dict(value, on=True):
            value = deepcopy(before)        # looked at, not changed: it stays hidden
        stack = self.page.undo_stack
        steps = stack.index()
        try:
            apply_effects(self.page, {looks.KEY: value}, 'clip', self.identity, label=tr('Looks 外观'))
        except Exception as exc:    # noqa: BLE001 - every failure is said here; an unexpected one is also recorded
            # 2026-12-10 (user: 确定 did nothing, case not reproduced): the window stays with the draft and says why.
            # A refusal (ValueError / OSError before the step) is the reason itself. Anything else, or a failure
            # after the step was written (the picture's refresh), also goes where an unhandled exception goes.
            landed = stack.index() != steps
            if isinstance(exc, (ValueError, OSError)) and not landed:
                if str(exc) != '效果没有变化':
                    self.say(tr(str(exc)), error=True)
                    return
            else:
                _record(exc)
                reason = f'{type(exc).__name__}: {exc}'
                self.say(tr('Looks 已写入（可撤销），但刷新画面时出错：{reason}', reason=reason) if landed
                         else tr('Looks 没有写入：{reason}', reason=reason), error=True)
                return
        else:
            if value and value.get('preset'):
                try:
                    self.library.used(value['preset'])
                except OSError:
                    pass                    # the list of recent looks is not worth an error
        self.accept()

    def _finished(self, _result):
        self.finished_once = True
        self.hover_timer.stop()
        for worker in (self.thumbnails, self.renderer):
            worker.close()
        self._reader.shutdown(wait=False, cancel_futures=True)
        if getattr(self.page, '_looks_studio', None) is self:
            self.page._looks_studio = None
        panel = getattr(self.page, '_color_panel', None)
        if panel is not None:
            panel.looks.reload_library()
            QTimer.singleShot(0, panel, panel.refresh_target)


def open_looks_studio(page):
    """The studio for the colour page's clip (``color_target``); None, with the reason at the button, without one."""
    if (current := getattr(page, '_looks_studio', None)) is not None:
        current.raise_()
        current.activateWindow()
        return current
    from .color_grading_ui import selected_clip
    caption = _caption_chosen(page)
    try:
        track, clip = color_target(page)
    except ValueError as exc:
        _say(page, tr('选中的是字幕，播放头处也没有视频。Looks 只能调视频：先点一个视频片段，再打开。') if caption else str(exc))
        return None
    try:
        picked = selected_clip(page)[1] is clip
    except ValueError:
        picked = False
    if not picked:
        # 2026-12-16 (user: 「我选到字幕了而非视频，最好有相应的提醒」): say which clip is open, and why that one
        name = next((asset.display_name for asset in page.project.media_pool if asset.asset_id == clip.asset_id), track.name)
        text = tr('选中的是字幕，Looks 只能调视频：现在打开的是播放头处的「{name}」', name=name) if caption else \
            tr('没有选中视频，现在打开的是播放头处的「{name}」', name=name)
    from ..timeline.studio_clip_edit import video_track_locked
    if video_track_locked(page.project, track):
        _say(page, tr('{value0} 已锁定：点轨道左侧的锁解锁后再打开', value0=track.name))
        return None
    from .legacy_source_monitor import _pause_project
    _pause_project(page)
    stamp = int(getattr(page.timeline, 'playhead_ms', 0))
    media = page.project.media
    aspect = min(4., max(.25, (media.width or 16)/(media.height or 9)))
    dialog = page._looks_studio = LooksStudioDialog(page, (id(page.project), track.id, clip.id), clip.effects.get(looks.KEY),
                                                    deepcopy(page._multitrack_preview_layers(stamp)), stamp, aspect,
                                                    masks=clip.effects.get('object_masks'))
    if not picked:
        dialog.say(str(text))
        if callable(hint := getattr(page, '_show_studio_hint', None)):
            hint(str(text))
    dialog.open()
    return dialog


def _caption_chosen(page):
    """Whether what is selected on the timeline is a caption and no clip."""
    selection = getattr(page.timeline, 'clip_selection', None)
    if selection is None:
        return False
    chosen = selection()
    return bool(chosen.cue_ids) and not chosen.video_ids


def _record(exc):
    """The whole stack goes where an unhandled exception goes: the diagnostics record (``PYTHON_EXCEPTION``, the hook
    ``editor_diagnostics`` installs) and the console. The studio only adds its own line to that."""
    sys.excepthook(type(exc), exc, exc.__traceback__)


def _say(page, text):
    panel = getattr(page, '_color_panel', None)
    if panel is not None:
        panel.status.setText(text)          # at the foot of a long page: the button says it too
        button = panel.looks.open_button
        if button.isVisible():
            QToolTip.showText(button.mapToGlobal(button.rect().bottomLeft()), text, button, button.rect(), 5000)
            return
    if callable(hint := getattr(page, '_show_studio_hint', None)):      # opened by a key or the quick search
        hint(str(text))
