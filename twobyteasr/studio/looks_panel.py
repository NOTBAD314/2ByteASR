"""The Looks block of the 调色 page: a filter, the grid with this clip's own frame, the strength, and the way to the studio."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QToolButton, QVBoxLayout, QWidget

from ..design.studio_theme import StudioComboBox
from ..i18n import bind_text, tr
from ..playback import looks_catalog, looks_engine as looks
from .looks_widgets import ORIGINAL, LookGrid, LookThumbnails, look_title

GROUPS = (('', '全部外观'), ('favourites', '收藏'), ('recent', '最近使用'), ('custom', '自定义'), *looks_catalog.CATEGORIES)


def stored_look(spec):
    """What the clip keeps: the sparse look, None without one, and unchanged what only a newer version can read."""
    if not spec:
        return None
    try:
        found = looks.look_spec(spec)
    except (ValueError, TypeError):
        return deepcopy(spec)
    return found if found['tools'] else None


class LooksSection(QWidget):
    changed = Signal()              # ``spec`` is another look, or the same one at another strength
    import_wanted = Signal()
    studio_wanted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.library = looks_catalog.Library()
        self.spec, self._busy, self._picture = None, False, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 12)
        layout.setSpacing(8)
        self.open_button = QPushButton(tr('打开 Looks 工作室'))
        self.open_button.setObjectName('colorPrimary')
        self.open_button.setFixedHeight(36)
        self.open_button.setCursor(Qt.PointingHandCursor)
        bind_text(self.open_button, '大图预览、搜索外观，逐个调整蒙版、镜头、胶片和颗粒', property='toolTip')
        self.open_button.clicked.connect(self.studio_wanted)
        layout.addWidget(self.open_button)

        row = QHBoxLayout()
        row.setSpacing(8)
        layout.addLayout(row)
        self.group = StudioComboBox()
        self.group.setAccessibleName(tr('外观分类'))
        for key, name in GROUPS:
            self.group.addItem(tr(name), key)
        self.group.currentIndexChanged.connect(lambda _index: self.refresh_list())
        row.addWidget(self.group, 1)
        cube = QPushButton(tr('导入 .cube…'))
        bind_text(cube, '把外部 .cube 调色文件当作 LUT 叠加（见下方 3D LUT）', property='toolTip')
        cube.clicked.connect(self.import_wanted)
        row.addWidget(cube)

        self.grid = LookGrid(columns=4)
        self.grid.setFixedHeight(268)
        self.grid.chosen.connect(self.choose)
        self.grid.starred.connect(self.star)
        layout.addWidget(self.grid)
        self.empty = QLabel(tr('这里还没有外观'))
        self.empty.setObjectName('colorMuted')
        layout.addWidget(self.empty)

        row = QHBoxLayout()
        row.setSpacing(8)
        layout.addLayout(row)
        caption = QLabel(tr('强度'))
        caption.setObjectName('colorCaption')
        row.addWidget(caption)
        self.strength = QSlider(Qt.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setValue(100)
        self.strength.setAccessibleName(tr('外观强度'))
        self.strength.valueChanged.connect(self._strength_changed)
        row.addWidget(self.strength, 1)
        self.strength_value = QLabel('100%')
        self.strength_value.setObjectName('colorCaption')
        self.strength_value.setFixedWidth(40)
        self.strength_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.strength_value)
        self.eye = QToolButton()
        self.eye.setObjectName('colorIconButton')
        self.eye.setCheckable(True)
        self.eye.setAccessibleName(tr('显示外观'))
        bind_text(self.eye, '显示或隐藏外观，方便和原片对比', property='toolTip')
        self.eye.clicked.connect(self._eye_clicked)
        row.addWidget(self.eye)

        self.thumbnails = LookThumbnails(self)
        self.thumbnails.drawn.connect(self.grid.set_thumbnail)
        # A new frame arrives with every tick while playing or dragging; the cells follow when it rests.
        self.rest = QTimer(self)
        self.rest.setSingleShot(True)
        self.rest.setInterval(220)
        self.rest.timeout.connect(self.draw_thumbnails)
        self._icons = None
        self.refresh_list()
        self.set_spec(None)

    # -- theme
    def apply_theme(self, theme, icon):
        self._icons = icon, theme.text_secondary, theme.text_muted
        self.grid.apply_theme(theme)
        self._show_eye()

    def _show_eye(self):
        if self._icons:
            icon, shown, hidden = self._icons
            self.eye.setIcon(icon('fa5s.eye' if self.eye.isChecked() else 'fa5s.eye-slash', shown if self.eye.isChecked() else hidden))

    # -- the list
    def choose_group(self, key):
        self.group.setCurrentIndex(self.group.findData(key))

    def refresh_list(self):
        found = self.library.looks(self.group.currentData() or '')
        self.grid.set_looks(found, favourites=self.library.favourites, original=True)
        self.empty.setVisible(not found)
        self._mark()

    def reload_library(self):
        """The studio saved, renamed or removed a look."""
        self.library = looks_catalog.Library()
        self.refresh_list()
        self.rest.start()

    def star(self, look_id):
        self.library.toggle_favourite(look_id)
        self.grid.favourites = set(self.library.favourites)
        self.grid.viewport().update()

    def _mark(self):
        preset = (self.spec or {}).get('preset', '')
        self.grid.set_current(preset if self.spec else ORIGINAL)

    # -- the look
    def readable(self):
        try:
            return bool(self.spec) and bool(looks.look_spec(self.spec))
        except (ValueError, TypeError):
            return False

    def set_spec(self, spec):
        """Show ``spec``; nothing is reported."""
        self.spec, self._busy = deepcopy(spec), True
        try:
            readable = self.readable()
            for widget in (self.strength, self.eye):
                widget.setEnabled(readable)
            self.strength.setValue(round(self.spec.get('strength', 1.)*100) if readable else 100)
            self.strength_value.setText(f'{self.strength.value()}%')
            self.eye.setChecked(not readable or self.spec.get('on', True) is not False)
        finally:
            self._busy = False
        self._show_eye()
        self._mark()

    def choose(self, look_id):
        if look_id == ORIGINAL:
            self.set_spec(None)
        else:
            self.set_spec(self.library.spec_of(look_id))
            self.library.used(look_id)
        self.changed.emit()

    def _strength_changed(self, value):
        self.strength_value.setText(f'{value}%')
        if not self._busy and self.spec:
            self.spec['strength'] = value/100
            self.changed.emit()

    def _eye_clicked(self, shown):
        if self.spec:
            self.spec.pop('on', None)
            if not shown:
                self.spec['on'] = False
            self._show_eye()
            self.changed.emit()

    def summary(self):
        if not self.spec:
            return tr('未套用')
        if not self.readable():
            return tr('由更新的版本制作')
        name = look_title(self.spec, self.library)
        return tr('{name} · 已隐藏', name=name) if self.spec.get('on', True) is False else f'{name} · {self.strength.value()}%'

    # -- thumbnails
    def set_picture(self, picture):
        """The clip's graded frame; None clears the cells."""
        self._picture = picture
        if picture is None:
            self.rest.stop()
            self.grid.thumbs.clear()
            self.grid.viewport().update()
        else:
            self.rest.start()

    def draw_thumbnails(self):
        if self._picture is None or not self.isVisible():
            return
        shown = [look_id for look_id in self.grid.ids() if look_id != ORIGINAL]
        others = [look.id for look in self.library.looks() if look.id not in set(shown)]
        self.thumbnails.start(self._picture, {look_id: self.library.spec_of(look_id) for look_id in (*shown, *others)},
                              width=round(self.grid.cell.width()*self.devicePixelRatioF()))

    def showEvent(self, event):
        super().showEvent(event)
        if self._picture is not None:
            self.rest.start()
