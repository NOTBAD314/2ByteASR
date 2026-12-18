"""「更多细调」: the 章节向导's step ② drawer with the look settings the looks leave to the hand (2026-12-10).

User (2026-12-10): step ③'s column (the old window's settings, three screens long) was 「跟草稿差距有點大
太難看了且沒重點」; of three drafts (``tmp/wizard-step3-drafts``) the user chose 「一版加二版红框」, whose
step ③ keeps only the place and the check while the look settings go back to step ②: 「更多细调」 opens
this drawer over the looks list (the shared draft ``step3-d-shared.png``). The first build was 「跟草稿的
形象差距也太大了…需要貼合草稿」, so it follows that draft: a raised panel, 「‹ 回到外观列表」 /
「更多细调」 / the look's name / 「恢复这套的默认值」 on top, groups 形状 / 尺寸 / 颜色 / 图片 / 效果 / 标题 /
播放头 (a 52 px name, a line between groups), sliders two to a row with a small number box, the colours
on one line, 「存为我的外观 · 别的工程也能用」 last.

The drawer writes nothing itself: ``apply(label, **changes)`` writes (or changes the look being
previewed), ``drag(**changes)`` previews a slider while it moves, ``setting()`` is what the picture shows.

Also the small painted things the wizard's steps share: ``swatch`` / ``paint_swatch`` (colour wells that
keep their size), ``glyph_icon`` (play / previous / next / stop / all / picture icons), ``wizard_button``
and ``compact_slider``.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImageReader, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFontComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..playback import chapter_progress_bar as bar
from .chapter_bar_art import is_art
from .chapter_bar_ui import FILL_LABELS, FIT_LABELS, PLATE_LABELS, SHAPE_LABELS

GROUP_LABEL = 52        # the group's name column
SLIDER_LABEL = 72       # a slider's name
NUMBER_BOX = (60, 26)   # a slider's number box


def swatch(name, tip, size=(26, 26)):
    button = QPushButton()
    button.setObjectName(name)
    button.setFixedSize(*size)
    button.swatch_size = size       # its own size: the dialog's style sheet may already have stretched it
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)
    bind_text(button, tip, property='toolTip')
    return button


def paint_swatch(button, colour):
    """``colour`` fills it, else a dashed outline (an optional colour that is off). The sizes are in the
    style sheet too: a dialog's ``QPushButton {min-height}`` would stretch it."""
    width, height = getattr(button, 'swatch_size', None) or (button.width(), button.height())
    border = '1px solid #6d6655' if colour else '1px dashed #7d7666'
    width, height = width - 2, height - 2           # the style sheet's sizes leave the border out
    button.setStyleSheet(f'QPushButton {{background: {colour or "transparent"}; border: {border}; '
                         f'border-radius: 7px; padding: 0; min-width: {width}px; max-width: {width}px; '
                         f'min-height: {height}px; max-height: {height}px;}} '
                         f'QPushButton:disabled {{background: transparent; border: 1px dashed #5b5548;}}')
    button.setProperty('hex', colour)


def glyph_icon(kind, colour, size=12) -> QIcon:
    """A small flat icon drawn here (the emoji fonts would colour ⏮ ⏭ ⏩)."""
    scale = 3
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(colour))
    s, mid = float(size), size / 2

    def triangle(left, right, point_right=True, inset=1.5):
        tip, back = (right, left) if point_right else (left, right)
        painter.drawPolygon(QPolygonF([QPointF(back, inset), QPointF(tip, mid), QPointF(back, s - inset)]))

    if kind == 'play':
        triangle(2.5, s - 1.5)
    elif kind == 'prev':
        painter.drawRoundedRect(QRectF(1.5, 1.5, 2, s - 3), .6, .6)
        triangle(4, s - 1.5, point_right=False)
    elif kind == 'next':
        triangle(1.5, s - 4)
        painter.drawRoundedRect(QRectF(s - 3.5, 1.5, 2, s - 3), .6, .6)
    elif kind == 'all':
        triangle(.8, mid + .4, inset=2)
        triangle(mid - .4, s - .8, inset=2)
    elif kind == 'stop':
        painter.drawRoundedRect(QRectF(2, 2, s - 4, s - 4), 1.5, 1.5)
    elif kind == 'picture':
        painter.setPen(QPen(QColor(colour), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(.8, 1.8, s - 1.6, s - 3.6), 1.5, 1.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colour))
        painter.drawPolygon(QPolygonF([QPointF(2.2, s - 3), QPointF(5, 5.5), QPointF(7.4, s - 3)]))
        painter.drawEllipse(QRectF(s - 4.4, 3.4, 2, 2))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


def wizard_button(text, slot, kind='cwBtn', *, name='', icon='', trailing=False, tip=''):
    """The wizard's buttons as the drafts draw them: ``cwBtn`` (34 px), ``cwBtnPri``, ``cwBtnGhost``,
    ``cwSm`` / ``cwSmGhost`` (28 px); ``icon`` a ``glyph_icon`` kind (after the words when ``trailing``).
    The kind is the object name unless ``name`` is given, then it is the ``cwKind`` property."""
    button = QPushButton()
    button.setObjectName(name or kind)
    button.setProperty('cwKind', kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)
    bind_text(button, text)
    if tip:
        bind_text(button, tip, property='toolTip')
    if icon:
        set_glyph(button, icon)
    if trailing:
        button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    button.clicked.connect(slot)
    return button


def set_glyph(button, kind):
    from .chapter_wizard import _theme
    theme = _theme()
    on_accent = getattr(theme, 'text_on_accent', '') or '#1d2a1d'
    primary = button.property('cwKind') == 'cwBtnPri'
    small = str(button.property('cwKind')).startswith('cwSm')
    button.setIcon(glyph_icon(kind, on_accent if primary else theme.text, 10 if small else 11))


def compact_slider(title, key, low, high, suffix, label_width, box, *, moved, done):
    """A name, a slider and a small number box on one line (the drafts' ``srow`` / ``mini``): ``moved(value)``
    while it moves, ``done()`` when let go or typed."""
    from .studio_widgets import ScrubDoubleSpinBox
    from .video_inspector_widgets import SliderValueRow
    spin = ScrubDoubleSpinBox()
    spin.setObjectName(f'chapter_bar_{key}')
    spin.setRange(float(low), float(high))
    spin.setDecimals(0)
    spin.setSingleStep(1.0)
    spin.setSuffix(suffix)
    spin.setValue(float(bar.DEFAULT[key]))
    spin.valueChanged.connect(moved)
    row = SliderValueRow(title, spin, done, inline=True, label_width=label_width)
    row.title.setObjectName('cwField')
    row.field.setFixedSize(*box)
    row.field.setProperty('cwCompact', True)
    row.field.layout().setContentsMargins(6, 0, 7, 0)
    row.field.layout().setSpacing(3)
    row.layout().itemAt(0).layout().setSpacing(8 if box[0] < 70 else 12)
    spin.editingFinished.connect(row.on_commit)
    row.key = key
    return row


class LookTuning(QWidget):
    def __init__(self, owner, setting, apply, drag, *, back=None, save=None, reset=None, parent=None):
        super().__init__(parent)
        from ..design.soft_widgets import SegmentedControl
        self.owner, self.setting, self.apply, self.drag = owner, setting, apply, drag
        self._filling = False
        self._rows = []
        self.swatches = {}
        self.setObjectName('chapterBarTuning')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 12, 16, 12)
        column.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.back = self.reset = self.save = None
        if back is not None:
            self.back = wizard_button('‹ 回到外观列表', back, 'cwSmGhost', name='chapter_bar_tuning_back',
                                      tip='回到 AI 设计、内置外观和我的外观')
            head.addWidget(self.back)
        title = QLabel()
        title.setObjectName('cwDrawerTitle')
        bind_text(title, '更多细调')
        head.addSpacing(4)
        head.addWidget(title)
        self.name = QLabel()
        self.name.setObjectName('cwMuted')
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.name, 1)
        if reset is not None:
            self.reset = wizard_button('恢复这套的默认值', reset, 'cwSmGhost', name='chapter_bar_tuning_reset')
            head.addWidget(self.reset)
        column.addLayout(head)
        column.addSpacing(8)

        body = self._group(column, '形状')
        self.shape = self._combo('chapter_bar_shape', SHAPE_LABELS, 'shape')
        body.addWidget(SegmentedControl(self.shape))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.fill = self._combo('chapter_bar_fill', FILL_LABELS, 'fill')
        row.addWidget(SegmentedControl(self.fill), 1)
        self.plate = self._combo('chapter_bar_plate', PLATE_LABELS, 'plate')
        row.addWidget(SegmentedControl(self.plate), 1)
        body.addLayout(row)

        grid = self._grid(self._group(column, '尺寸'))
        self._slider(grid, 0, '圆角', 'radius', 0, 40, ' px')
        self._slider(grid, 1, '分段间隙', 'gap', 0, 60, ' px')
        self.outline_row = self._slider(grid, 2, '描边粗细', 'outline_width', 0, 12, ' px')

        body = self._group(column, '颜色')
        line = QHBoxLayout()
        line.setSpacing(0)
        self.gradient = QCheckBox()
        self.gradient.setObjectName('chapter_bar_gradient')
        self.gradient.toggled.connect(self._gradient_toggled)
        self.outline_on = QCheckBox()
        self.outline_on.setObjectName('chapter_bar_outline_on')
        self.outline_on.toggled.connect(self._outline_toggled)
        for key, label, tip, check in (('track', '未播', '还没播到的部分', None),
                                       ('played', '已播', '已经播过的部分', None),
                                       ('played_end', '渐变到', '已播进度从左到右渐变到这个颜色', self.gradient),
                                       ('current', '当前章', '正在播的这一章还没播到的部分', None),
                                       ('plate_color', '底板', '半透明底板的颜色', None),
                                       ('outline', '描边', '每一段的描边颜色', self.outline_on)):
            if check is not None:
                line.addWidget(check)
                line.addSpacing(2)
            caption = QLabel()
            caption.setObjectName('cwField')
            bind_text(caption, label)
            line.addWidget(caption)
            line.addSpacing(6)
            button = self.swatches[key] = swatch(f'chapter_bar_{key}', tip)
            button.clicked.connect(lambda _c=False, name=key, text=label: self._pick(name, text))
            line.addWidget(button)
            line.addSpacing(12)
        line.addStretch(1)
        body.addLayout(line)

        body = self._group(column, '图片')
        row = QHBoxLayout()
        row.setSpacing(8)
        self.track_pick = wizard_button('未播部分…', lambda: self._pick_skin('track_image'), 'cwSm', icon='picture',
                                        name='chapter_bar_track_image', tip='PNG / WebP / GIF：画在还没播到的部分')
        self.played_pick = wizard_button('已播部分…', lambda: self._pick_skin('played_image'), 'cwSm', icon='picture',
                                         name='chapter_bar_played_image', tip='PNG / WebP / GIF：画在已经播过的部分')
        self.skin_clear = wizard_button('清除', lambda: self.apply('清除章节进度条图片', track_image='', played_image='',
                                                                 plate_image=''),
                                        'cwSmGhost', name='chapter_bar_clear_images', tip='去掉条和底板上的图片，回到颜色')
        self.fit = self._combo('chapter_bar_image_fit', FIT_LABELS, 'image_fit')
        self.fit.setFixedHeight(30)
        for widget in (self.track_pick, self.played_pick, self.skin_clear, self.fit):
            row.addWidget(widget)
        row.addStretch(1)
        body.addLayout(row)
        self.skin_name = QLabel()
        self.skin_name.setObjectName('cwMuted')
        self.skin_name.setWordWrap(True)
        body.addWidget(self.skin_name)

        grid = self._grid(self._group(column, '效果'))
        self._slider(grid, 0, '霓虹发光', 'glow', 0, 100, ' %')
        self._slider(grid, 1, '未播不透明', 'track_opacity', 0, 100, ' %')
        self.plate_row = self._slider(grid, 2, '底板不透明', 'plate_opacity', 0, 100, ' %')
        self.shadow = QCheckBox(tr('阴影'))
        self.shadow.setObjectName('chapter_bar_shadow')
        self.shadow.toggled.connect(lambda on: self._filling or self.apply('章节进度条阴影', shadow=on))
        grid.addWidget(self.shadow, 1, 1)

        grid = self._grid(self._group(column, '标题'))
        self._slider(grid, 0, '字号', 'title_size', 10, 120, ' px')
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        caption = QLabel()
        caption.setObjectName('cwField')
        bind_text(caption, '字体')
        row.addWidget(caption)
        self.font = QFontComboBox()
        self.font.setObjectName('chapter_bar_font')
        self.font.setFixedHeight(30)
        self.font.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.font.currentFontChanged.connect(lambda font: self._filling or self.apply('章节标题字体', title_font=font.family()))
        row.addWidget(self.font, 1)
        self.swatches['title_color'] = swatch('chapter_bar_title_color', '标题文字颜色')
        self.swatches['title_color'].clicked.connect(lambda: self._pick('title_color', '标题颜色'))
        row.addWidget(self.swatches['title_color'])
        holder = QWidget()
        holder.setLayout(row)
        grid.addWidget(holder, 0, 1)

        body = self._group(column, '播放头')
        grid = self._grid(body)
        self._slider(grid, 0, '大小', 'playhead_size', 6, 200, ' px')
        self._slider(grid, 1, '竖直偏移', 'playhead_offset', -300, 300, ' px')
        row = QHBoxLayout()
        row.setSpacing(8)
        caption = QLabel()
        caption.setObjectName('cwField')
        caption.setFixedWidth(SLIDER_LABEL)
        bind_text(caption, '颜色')
        row.addWidget(caption)
        self.swatches['playhead_color'] = swatch('chapter_bar_playhead_color', '播放头颜色')
        self.swatches['playhead_color'].clicked.connect(lambda: self._pick('playhead_color', '播放头颜色'))
        row.addWidget(self.swatches['playhead_color'])
        row.addSpacing(10)
        self.playhead_text = QLineEdit()
        self.playhead_text.setObjectName('chapter_bar_playhead_text')
        self.playhead_text.setMaxLength(8)
        self.playhead_text.setFixedHeight(28)
        self.playhead_text.setPlaceholderText(tr('播放头文字：一个表情或一两个字'))
        self.playhead_text.editingFinished.connect(self._text_edited)
        row.addWidget(self.playhead_text, 1)
        self.image_name = QLabel()
        self.image_name.setObjectName('cwMuted')
        self.image_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.image_name, 1)
        row.addStretch(1)
        body.addLayout(row)

        foot = QFrame()
        foot.setObjectName('cwGroup')
        row = QHBoxLayout(foot)
        row.setContentsMargins(GROUP_LABEL + 12, 10, 0, 0)
        row.setSpacing(10)
        if save is not None:
            self.save = wizard_button('★ 存为我的外观', save, 'cwSm', name='chapter_bar_tuning_save',
                                      tip='存进「我的外观」')
            row.addWidget(self.save)
        self.status = QLabel()
        self.status.setObjectName('cwMuted')
        self.status.setWordWrap(True)
        bind_text(self.status, '别的工程也能用')
        row.addWidget(self.status, 1)
        column.addWidget(foot)
        column.addStretch(1)

    # ---- building blocks
    def _group(self, column, title):
        frame = QFrame()
        frame.setObjectName('cwGroup')
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 10, 0, 10)
        row.setSpacing(12)
        caption = QLabel()
        caption.setObjectName('cwGroupLabel')
        caption.setFixedWidth(GROUP_LABEL)
        bind_text(caption, title)
        holder = QVBoxLayout()
        holder.setContentsMargins(0, 5, 0, 0)
        holder.addWidget(caption)
        holder.addStretch(1)
        row.addLayout(holder)
        body = QVBoxLayout()
        body.setSpacing(8)
        row.addLayout(body, 1)
        column.addWidget(frame)
        return body

    @staticmethod
    def _grid(body):
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        body.addLayout(grid)
        return grid

    def _combo(self, name, labels, key):
        combo = QComboBox()
        combo.setObjectName(name)
        for label, value in labels:
            combo.addItem(tr(label), value)
        combo.activated.connect(lambda _index, field=key, box=combo: self._filling
                                or self.apply('章节进度条', **{field: box.currentData()}))
        return combo

    def _slider(self, grid, at, title, key, low, high, suffix):
        row = compact_slider(title, key, low, high, suffix, SLIDER_LABEL, NUMBER_BOX,
                             moved=lambda value, field=key: self._filling or self.drag(**{field: value}),
                             done=lambda field=key: self._filling or self.apply('章节进度条', **{field: self._value(field)}))
        grid.addWidget(row, at // 2, at % 2)
        self._rows.append(row)
        return row

    def _value(self, key):
        return next(row.spin.value() for row in self._rows if row.key == key)

    # ---- showing the setting
    def refresh(self):
        setting = self.setting()
        self._filling = True
        try:
            for combo, key in ((self.shape, 'shape'), (self.fill, 'fill'), (self.plate, 'plate'),
                               (self.fit, 'image_fit')):
                combo.setCurrentIndex(max(0, combo.findData(setting[key])))
            for row in self._rows:
                if not row.spin.hasFocus():
                    row.spin.setValue(float(setting[row.key]))
                    row.sync()
            self.shadow.setChecked(setting['shadow'])
            self.gradient.setChecked(bool(setting['played_end']))
            self.outline_on.setChecked(bool(setting['outline']))
            for key, button in self.swatches.items():
                paint_swatch(button, setting[key] or ('' if key in ('played_end', 'outline') else bar.DEFAULT[key]))
            if not self.playhead_text.hasFocus():
                self.playhead_text.setText(setting['playhead_text'])
            self.font.setCurrentFont(QFont(setting['title_font'] or bar.DEFAULT_FONT))
        finally:
            self._filling = False
        self.swatches['played_end'].setEnabled(bool(setting['played_end']))
        self.swatches['outline'].setEnabled(bool(setting['outline']))
        self.outline_row.spin.setEnabled(bool(setting['outline']))
        plate = setting['plate'] != 'none'
        self.plate_row.spin.setEnabled(plate)
        self.swatches['plate_color'].setEnabled(plate)
        parts = dict(track_image='未播', played_image='已播', plate_image='底板')
        skins = [(key, setting[key]) for key in parts if setting[key]]
        names = [tr('{part}：{name}', part=tr(parts[key]), name=tr('AI 画的') if is_art(path) else Path(path).name)
                 + (tr('（找不到）') if bar.image_missing(path) else '') for key, path in skins]
        self.skin_name.setText('；'.join(names + [tr('没选图片的部分用上面的颜色画')]))
        self.fit.setEnabled(bool(skins))
        self.skin_clear.setEnabled(bool(skins))
        kind, image = setting['playhead'], setting['playhead_image']
        self.playhead_text.setVisible(kind == 'text')
        self.image_name.setVisible(kind == 'image')
        name = (tr('兔白头像') if image in bar.BUILTIN_IMAGES else tr('AI 画的') if is_art(image)
                else Path(image).name if image else '')
        bind_text(self.image_name, '找不到 {name}' if bar.image_missing(image) else ('图片：{name}' if name else '还没有选图片'),
                  name=name)
        self.image_name.setToolTip('' if image in bar.BUILTIN_IMAGES else image)

    # ---- edits
    def _pick(self, key, title):
        from ..caption_style.studio_fill_editors import pick_colour
        setting = self.setting()
        colour = pick_colour(self.owner, QColor(setting[key] or bar.DEFAULT.get(key) or setting['played']),
                             tr(title), tr('章节进度条'))
        if colour is not None:
            self.apply('章节进度条颜色', **{key: colour.name()})

    def _gradient_toggled(self, on):
        if not self._filling:
            self.apply('章节进度条渐变', played_end=(self.setting()['played_end'] or '#7ef9ff') if on else '')

    def _outline_toggled(self, on):
        if not self._filling:
            setting = self.setting()
            self.apply('章节进度条描边', outline=(setting['outline'] or '#111111') if on else '',
                       outline_width=setting['outline_width'] or 2)

    def _text_edited(self):
        text = self.playhead_text.text().strip()
        if text and text != self.setting()['playhead_text']:
            self.apply('播放头文字', playhead='text', playhead_text=text)

    def _pick_skin(self, key):
        setting = self.setting()
        start = str(Path(setting[key]).parent) if setting[key] else ''
        title = '选择未播部分的图片' if key == 'track_image' else '选择已播部分的图片'
        path = QFileDialog.getOpenFileName(self, tr(title), start, tr(bar.IMAGE_FILTER))[0]
        if not path:
            return
        if not QImageReader(path).canRead():
            bind_text(self.status, '这张图片打不开，换一张试试。')
            return
        bind_text(self.status, '别的工程也能用')
        self.apply('章节进度条图片', **{key: str(Path(path))})
