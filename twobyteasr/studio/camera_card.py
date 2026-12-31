"""The 「摄像机」 card of the video page: shown when the selected clip is a camera layer.

Kind (two-node keeps looking at its point of interest, one-node looks where it is turned), focal
length (the six presets or any value), point of interest, near and far clipping. Where the camera
stands and how it is turned are its position and 3D values in the 变换 card, as for any 3D layer.
Every change is one undo step (``timeline.space_commands``). Depth of field is stored by the
project but not drawn yet, so the card only says so.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QToolButton, QWidget

from ..i18n import tr
from ..i18n_widgets import bind_text
from ..timeline import camera3d, space_commands
from ..timeline.studio_clip_edit import video_track_locked
from . import space_ui

MODE_LABELS = (('双节点（看向目标点）', 'two_node'), ('单节点', 'one_node'))


class CameraCard(QObject):
    def __init__(self, page, layout, at):
        super().__init__(page)
        from ..design.soft_widgets import FoldCard, SegmentedControl, soft_label
        self.page, self._updating = page, False
        self._given, self._seen = {}, None                  # box -> the number the card put into it; the moment it was read at
        self.card = FoldCard('摄像机', expanded=True)
        self.card.setObjectName('videoCameraCard')
        body = self.card.body_layout

        self.mode = QComboBox()
        self.mode.setObjectName('camera_mode')
        for label, value in MODE_LABELS:
            self.mode.addItem(tr(label), value)
        self.mode.activated.connect(lambda *_: self._commit(dict(mode=self.mode.currentData())))
        self.mode_segments = SegmentedControl(self.mode)
        bind_text(self.mode_segments, '双节点：摄像机一直看着目标点，移动摄像机就是绕着它拍。单节点：朝自己转到的方向看。', property='toolTip')
        body.addWidget(self._row('类型', self.mode_segments))

        self.preset = QComboBox()
        self.preset.setObjectName('camera_preset')
        for value in camera3d.PRESETS:
            self.preset.addItem(f'{value:g}', value)
        self.preset.activated.connect(lambda *_: self._commit(dict(focal_length=float(self.preset.currentData()))))
        self.preset_segments = SegmentedControl(self.preset)
        bind_text(self.preset_segments, '焦距预设（毫米，按 36 毫米宽的胶片算）：数字越小看得越宽，越大越像长焦', property='toolTip')
        self.focal = self._spin('camera_focal_length', *camera3d.SCALARS['focal_length'], 1, ' mm',
                                lambda: self._typed(self.focal) and self._commit(dict(focal_length=self.focal.value())))
        self.focal_key = self._key_button(('focal_length',))
        body.addWidget(self._row('焦距', self.preset_segments))
        body.addWidget(self._row('', self.focal, self.focal_key, stretch=True))

        self.point = [self._spin(f'camera_point_{axis}', -200000., 200000., 0, '', self._commit_point) for axis in 'xyz']
        for spin, name in zip(self.point, ('目标点 X', '目标点 Y', '目标点 Z')):
            bind_text(spin, name, property='accessibleName')
        self.point_key = self._key_button(space_commands.POINT_KEYS)
        self.point_row = self._row('目标点', *self.point, self.point_key)
        bind_text(self.point_row, '双节点摄像机看着的点，单位是画布像素；Z 是深度，正值更远', property='toolTip')
        body.addWidget(self.point_row)

        self.near = self._spin('camera_near', 0., 1000000., 0, '', self._commit_clip)
        self.far = self._spin('camera_far', 0., 1000000., 0, '', self._commit_clip)
        for spin, name in ((self.near, '近裁剪'), (self.far, '远裁剪')):
            spin.setSpecialValueText(tr('自动'))
            bind_text(spin, name, property='accessibleName')
        self.clip_row = self._row('裁剪', self._caption('近'), self.near, self._caption('远'), self.far, stretch=True)
        bind_text(self.clip_row, '比「近」更近、比「远」更远的图层不画，单位是画布像素；0 是自动', property='toolTip')
        body.addWidget(self.clip_row)
        body.addWidget(soft_label('位置和朝向在「变换」里调。景深会保存，但现在还不画。'))

        layout.insertWidget(at, self.card)
        self.card.hide()
        self.timer = QTimer(self, interval=90)
        self.timer.timeout.connect(self.follow)
        self.timer.start()
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self.refresh)

    # ---- building blocks
    @staticmethod
    def _caption(text):
        label = QLabel()
        label.setObjectName('softMeta')
        bind_text(label, text)
        return label

    def _row(self, title, *widgets, stretch=False):
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        name = self._caption(title) if title else QLabel()
        name.setFixedWidth(52)
        line.addWidget(name)
        for widget in widgets:
            line.addWidget(widget, 0 if stretch or isinstance(widget, QToolButton) else 1)
        if stretch:
            line.addStretch(1)
        return row

    @staticmethod
    def _spin(name, low, high, decimals, suffix, commit):
        from .studio_widgets import ScrubDoubleSpinBox
        spin = ScrubDoubleSpinBox()
        spin.setObjectName(name)
        spin.setRange(low, high)
        spin.setDecimals(decimals)
        spin.setSingleStep(1.)
        spin.setSuffix(suffix)
        spin.setMinimumWidth(64)
        spin.setButtonSymbols(ScrubDoubleSpinBox.ButtonSymbols.NoButtons)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.editingFinished.connect(commit)
        spin.scrubFinished.connect(commit)
        return spin

    def _key_button(self, names):
        button = QToolButton()
        button.setObjectName('cameraKeyButton')
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setText('◆')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet('QToolButton { color: #8d96a3; border: none; font-size: 14px; }'
                             'QToolButton:checked { color: #79aeea; } QToolButton:disabled { color: #4a4350; }')
        bind_text(button, '在播放头这里加一个关键帧；已经有的话删掉它', property='toolTip')
        button.clicked.connect(lambda *_: self._toggle_key(names))
        button.names = names
        return button

    # ---- what is selected
    def target(self):
        """(track, clip) when the selected clip is a camera, else (None, None)."""
        if self.page.project is None:
            return None, None
        track, clip = self.page._selected_video_clip()
        return (track, clip) if clip is not None and camera3d.enabled(clip.effects) else (None, None)

    def _canvas(self):
        media = self.page.project.media
        return float(media.width or 1920), float(media.height or 1080)

    def source_ms(self, clip):
        return space_ui.source_ms(self.page, clip)

    def refresh(self, *_args):
        track, clip = self.target()
        self.card.setVisible(clip is not None)
        if clip is None:
            return
        stored = camera3d.cleaned(clip.effects.get(camera3d.KEY))
        moment = self.source_ms(clip)
        lens = camera3d.lens(clip.effects, moment)
        width, height = self._canvas()
        usable = not video_track_locked(self.page.project, track)
        self._updating = True
        try:
            self.mode.setCurrentIndex(max(0, self.mode.findData(lens['mode'])))
            self.preset.setCurrentIndex(self.preset.findData(round(lens['focal_length'], 3)))
            self.focal.setValue(lens['focal_length'])
            for spin, value, unit in zip(self.point, lens['point_of_interest'], (width, height, height)):
                spin.setValue(value*unit)
            self.near.setValue((stored['near'] or 0.)*height)
            self.far.setValue((stored['far'] or 0.)*height)
            self._given = {spin: spin.value() for spin in self._spins()}
            self._seen = (id(clip), moment)
        finally:
            self._updating = False
        keys = stored.get('keys') or {}
        for button in (self.focal_key, self.point_key):
            button.setChecked(all(any(abs(point[0]-moment) < .5 for point in keys.get(name, ())) for name in button.names))
        aimed = lens['mode'] == 'two_node'
        for control in (self.mode, self.preset, self.focal, self.focal_key, self.near, self.far):
            control.setEnabled(usable)
        for control in (*self.point, self.point_key):
            control.setEnabled(usable and aimed)
        self.card.set_summary('{focal} mm · {kind}', focal=f"{lens['focal_length']:g}", kind=tr('双节点' if aimed else '单节点'))

    def _spins(self):
        return (self.focal, *self.point, self.near, self.far)

    def follow(self):
        """Keep the numbers on what the playhead shows (a keyed value moves as it plays), but never under the caret."""
        if not self.card.isVisible() or any(spin.hasFocus() or getattr(spin, '_scrubbing', False) for spin in self._spins()):
            return
        _track, clip = self.target()
        if clip is not None and self._seen != (id(clip), self.source_ms(clip)):
            self.refresh()

    def _typed(self, *spins):
        """Whether the user changed one of these. Leaving a box also counts as "finished" when nothing was typed."""
        return any(spin.value() != self._given.get(spin) for spin in spins)

    # ---- edits
    def _commit(self, changes):
        _track, clip = self.target()
        if clip is None or self._updating:
            return
        project, moment = self.page.project, self.source_ms(clip)
        space_ui.push(self.page, lambda: space_commands.edit_camera(project, clip.id, changes, text=tr('调整摄像机'), at=moment))
        self.refresh()

    def _point_values(self):
        """The point at the playhead; an axis the user typed into has the typed number."""
        width, height = self._canvas()
        _track, clip = self.target()
        now = camera3d.lens(clip.effects, self.source_ms(clip))['point_of_interest']
        return [spin.value()/unit if self._typed(spin) else value for spin, unit, value in zip(self.point, (width, height, height), now)]

    def _commit_point(self):
        if self.target()[1] is not None and self._typed(*self.point):
            self._commit(dict(point_of_interest=self._point_values()))

    def _commit_clip(self):
        _width, height = self._canvas()
        changes = {name: spin.value()/height or None for name, spin in (('near', self.near), ('far', self.far)) if self._typed(spin)}
        if changes:
            self._commit(changes)

    def _toggle_key(self, names):
        _track, clip = self.target()
        if clip is None:
            return
        keys = (camera3d.cleaned(clip.effects.get(camera3d.KEY)) or {}).get('keys') or {}
        project, moment = self.page.project, self.source_ms(clip)
        present = all(any(abs(point[0]-moment) < .5 for point in keys.get(name, ())) for name in names)
        if names == space_commands.POINT_KEYS:
            build = lambda: space_commands.key_camera_point(project, clip.id, moment, None if present else self._point_values())     # noqa: E731
        else:
            value = self.focal.value() if self._typed(self.focal) else camera3d.lens(clip.effects, moment)['focal_length']
            build = lambda: space_commands.key_camera(project, clip.id, names[0], moment, None if present else value)   # noqa: E731
        space_ui.push(self.page, build)
        self.refresh()
