"""Tool entries: icon above a short label, one row in a tinted track.

2026-11-09: icon-above-text entries replaced two wrapped rows of icon-beside-text
buttons. 2026-12-03 (user, design ③): the panel gained 蒙版 / 调色 / 关键帧
pages, so the track shows short labels (full names in tooltips), follows a
user-chosen order, can hide pages, and ends with a manage button. Pages keep
their drawer index; order and visibility live only here, so code that opens a
page by index keeps working.
"""
from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QSizePolicy, QToolButton, QWidget
from ..design.typography import emphasis_qss

SHORT_LABELS = {'AI设计': 'AI', '剪辑助手': '剪辑'}


class ToolTabSelector(QWidget):
    LABEL_PX = 12
    ICON_PX = 17
    manageRequested = Signal()
    picked = Signal(int)            # a page the user opened here, not one a command brought up

    def __init__(self, drawer, parent=None, *, order=None, hidden=(), manage=False):
        super().__init__(parent)
        self.drawer=drawer
        self.setObjectName('contextToolSelector')
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.grid=QGridLayout(self)
        # 2026-11-12 (user, design A): the entries sit in one tinted track;
        # the chosen one is a raised tile, like the cue filter track.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.grid.setContentsMargins(4,3,4,5)
        self.grid.setSpacing(2)
        self.group=QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons=[]
        self._layout_key=None
        self._theme=None
        self.order=list(range(drawer.count()))
        self.hidden=set()
        self._primary_only = None
        self._drawer_active = True
        for index in range(drawer.count()):
            button=QToolButton(self)
            button.setObjectName('contextToolTab')
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setCursor(Qt.PointingHandCursor)
            font=button.font(); font.setPixelSize(self.LABEL_PX); button.setFont(font)
            button.clicked.connect(lambda _checked=False, i=index:self._select(i))
            self.group.addButton(button,index)
            self.buttons.append(button)
        self.manage_button=None
        if manage:
            from ..design.themed_icons import themed_icon
            self.manage_button=QToolButton(self)
            self.manage_button.setObjectName('contextToolManage')
            self.manage_button.setAutoRaise(True)
            self.manage_button.setCursor(Qt.PointingHandCursor)
            self.manage_button.setIcon(themed_icon('fa5s.sliders-h','secondary'))
            self.manage_button.setIconSize(QSize(14,14))
            self.manage_button.setToolTip('管理工具面板：显示、隐藏、调整顺序')
            self.manage_button.setAccessibleName('管理工具面板')
            self.manage_button.setFixedWidth(26)
            self.manage_button.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Expanding)
            self.manage_button.clicked.connect(self.manageRequested.emit)
        drawer.currentChanged.connect(self._selection_changed)
        self.set_layout(order, hidden, sync=False)
        self._restyle()
        self.sync()

    # ---- order / visibility
    def set_layout(self, order=None, hidden=(), sync=True):
        count=len(self.buttons)
        chosen=[i for i in (order or ()) if isinstance(i,int) and 0<=i<count]
        chosen=list(dict.fromkeys(chosen))
        self.order=chosen+[i for i in range(count) if i not in chosen]
        self.hidden={i for i in hidden if isinstance(i,int) and 0<=i<count}
        if len(self.hidden)>=count:
            self.hidden.discard(self.order[0])
        if sync:
            self.sync()

    def visible_order(self):
        return [i for i in self.order if i not in self.hidden]

    def label(self, index):
        text=self.drawer.tabText(index)
        return SHORT_LABELS.get(text,text)

    def _restyle(self):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        key=theme_key()
        if key==self._theme:return
        self._theme=key
        t=theme_definition(key)
        from ..design.ui_theme import blend_hex
        # 2026-12-04 (user: the grey slab with a grey tile looked out of place): no slab. The
        # entries sit on the panel itself above a hairline, and the chosen one is the same soft
        # accent pill as the list tabs on the left (字幕列表 / AI / 源素材).
        hover=blend_hex(t.panel,t.text,0.07)
        self.setStyleSheet(emphasis_qss(f'''QWidget#contextToolSelector {{ background:transparent; border:0;
            border-bottom:1px solid {t.border}; border-radius:0; }}
            QToolButton#contextToolTab {{ color:{t.text_secondary}; background:transparent;
            border:1px solid transparent; border-radius:10px; padding:5px 1px 4px 1px; font-weight:500; }}
            QToolButton#contextToolTab:hover {{ color:{t.text}; background:{hover}; }}
            QToolButton#contextToolTab:checked {{ color:{t.accent_text}; background:{t.accent_soft}; font-weight:700;
            border:1px solid {blend_hex(t.accent_soft,t.accent,0.35)}; }}
            QToolButton#contextToolManage {{ background:transparent; border:0; border-radius:7px; }}
            QToolButton#contextToolManage:hover {{ background:{hover}; }}'''))

    def _select(self, index):
        if index == self.drawer.currentIndex():
            return
        # QButtonGroup has already toggled the check state. Present that small
        # strip before first-use tools synchronously create their controls.
        if self.isVisible():
            self.repaint()
        self.drawer.setCurrentIndex(index)
        self.picked.emit(index)

    def _selection_changed(self, index):
        previous = getattr(self, '_selected', -1)
        if self._primary_only is not None:
            self.sync()
            self.show_for_drawer(self._drawer_active)
            return
        if previous in self.hidden or index in self.hidden or min(previous, index) < 0:
            self.sync()
            return
        self._sync_buttons((previous, index))

    def sync(self, *_args):
        self._sync_buttons(range(len(self.buttons)))
        self._reflow()

    def _sync_buttons(self, indices):
        # A hidden page can still be opened by a command (e.g. 对象蒙版 in the
        # top bar); _shown() keeps its tab visible while it is current.
        current=self.drawer.currentIndex()
        named=self.drawer.property('_themed_tab_icons') or ()
        self._selected = current
        for index in indices:
            button = self.buttons[index]
            full=self.drawer.tabText(index)
            button.setText(self.label(index))
            button.setAccessibleName(full)
            button.setToolTip(self.drawer.tabToolTip(index) or full)
            icon=self.drawer.tabIcon(index)
            entry=named[index] if index<len(named) else None
            if index==current and entry and entry[0]:
                # the chosen page's icon takes the accent with its label
                from ..design.themed_icons import themed_icon
                try:icon=themed_icon(str(entry[0]),'accent')
                except Exception:pass  # noqa: BLE001 - an unknown glyph keeps the tab's own icon
            button.setIcon(icon)
            button.setIconSize(QSize(self.ICON_PX,self.ICON_PX))
            button.setChecked(index==current)

    def focus_on(self, index=None):
        """A temporary filter. Keep the user's order and hidden tabs intact."""
        if index != self._primary_only:
            self._primary_only = index
            self.sync()
            self.show_for_drawer(self._drawer_active)

    def show_for_drawer(self, active):
        self._drawer_active = active
        self.setVisible(active and self.drawer.currentIndex() != self._primary_only)

    def _shown(self):
        current=self.drawer.currentIndex()
        if self._primary_only is not None:
            # Explicit commands may still open a professional tool. Keep
            # its tab and a way back to Style without changing the preset.
            return list(dict.fromkeys(i for i in (self._primary_only, current) if 0 <= i < len(self.buttons)))
        return [i for i in self.order if i not in self.hidden or i==current]

    def _cell_widths(self, shown):
        """The width each entry needs to draw its label whole in bold (the chosen entry's weight):
        measured, the label shows in full from its text width + 4. 2026-12-10: with 素材库 the
        buttons' own size hints (text + 15–17) no longer fit one row of a ~360 px panel, the layout
        squeezed them below these columns, and the chosen 素材库 showed as "…"; _reflow now makes
        these widths the buttons' minimums, so the layout never goes below them."""
        widths = []
        for i in shown:
            button = self.buttons[i]
            font = QFont(button.font()); font.setBold(True)
            text = QFontMetrics(font).horizontalAdvance(button.text())
            widths.append(max(text, button.iconSize().width()) + 6)
        return widths

    def _reflow(self):
        if not self.buttons:return
        self._restyle()
        shown=self._shown()
        widths=self._cell_widths(shown)
        spacing=self.grid.horizontalSpacing()
        margins=self.grid.contentsMargins()
        manage = self.manage_button if self._primary_only is None else None
        if self.manage_button is not None:
            self.manage_button.setVisible(manage is not None)
        extra=(manage.width()+spacing) if manage else 0
        room=self.width()-margins.left()-margins.right()-extra
        count=max(1,len(shown))
        options=list(dict.fromkeys((count,(count+1)//2,(count+2)//3,(count+3)//4,1)))
        for columns in options:
            minima=[max(widths[i::columns],default=0) for i in range(columns)]
            if sum(minima)+(columns-1)*spacing<=room:
                break
        key=(tuple(shown),columns,self._primary_only)
        if key!=self._layout_key:
            while self.grid.count():self.grid.takeAt(0)
            for old in range(self.grid.columnCount()+1):
                self.grid.setColumnStretch(old,0);self.grid.setColumnMinimumWidth(old,0)
            for index,button in enumerate(self.buttons):
                button.setVisible(index in shown)
            for slot,index in enumerate(shown):
                self.grid.addWidget(self.buttons[index],slot//columns,slot%columns)
            for column in range(columns):self.grid.setColumnStretch(column,1)
            rows=(len(shown)+columns-1)//columns
            if manage:
                self.grid.addWidget(manage,0,columns,rows,1)
            self._layout_key=key
        for column in range(columns):
            self.grid.setColumnMinimumWidth(column, minima[column])
        for index,width in zip(shown,widths):
            self.buttons[index].setMinimumWidth(width)   # instead of the size hint, which is wider
        rows=(len(shown)+columns-1)//columns
        tallest=max((self.buttons[i].sizeHint().height() for i in shown),default=40)
        height=tallest*rows+self.grid.verticalSpacing()*(rows-1)+margins.top()+margins.bottom()
        if self.height()!=height:self.setFixedHeight(height)

    def sizeHint(self):
        margins = self.grid.contentsMargins()
        shown=self._shown()
        width = (sum(self._cell_widths(shown)) + margins.left() + margins.right()
                 + max(0, len(shown) - 1) * self.grid.horizontalSpacing())
        if self.manage_button and self._primary_only is None:
            width+=self.manage_button.width()+self.grid.horizontalSpacing()
        return QSize(width,max((b.sizeHint().height() for b in self.buttons),default=40))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._reflow()

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type() in (QEvent.StyleChange, QEvent.FontChange, QEvent.PaletteChange,
                            QEvent.LanguageChange):
            self._queue_sync()

    def retranslate_ui(self):
        # Translation can change the labels without resizing the drawer.
        self._queue_sync()

    def _queue_sync(self):
        if getattr(self, '_sync_waiting', False):
            return
        self._sync_waiting = True
        QTimer.singleShot(0, self, self._sync_after_change)

    def _sync_after_change(self):
        self._sync_waiting = False
        self.sync()
