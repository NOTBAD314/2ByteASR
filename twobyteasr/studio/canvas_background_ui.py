"""The 「画布背景」 card of the 视频 page: what shows where no clip covers the canvas.

2026-12-04 (user): a clip that does not fill the canvas left black beside it. One setting for
the whole project chooses black (as before), a blurred copy of the picture, colours, or an
image; ``playback.canvas_background`` paints it for the preview and for every export route.
The setting lives in ``project.studio_state['canvas_background']`` and each change is one undo step.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QImage, QUndoCommand
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget

from ..i18n import bind_text, tr
from ..playback import canvas_background as background, puppet_layer

MODE_LABELS = (('黑色', 'black'), ('模糊', 'blur'), ('颜色', 'color'), ('图片', 'image'))
IMAGE_FILTER = '图片 (*.png *.jpg *.jpeg *.webp *.bmp)'


class CanvasBackgroundCommand(QUndoCommand):
    def __init__(self, page, after):
        super().__init__(tr('画布背景'))
        self.page, self.project = page, page.project
        self.had = background.KEY in self.project.studio_state
        self.before = deepcopy(self.project.studio_state.get(background.KEY))
        self.after = deepcopy(after)

    def _apply(self, value, present=True):
        from ..projects.studio_runtime_state import DirtyDomain
        from ..timeline.studio_commands import _commit_mutation

        def mutate():
            if present:
                self.project.studio_state[background.KEY] = deepcopy(value)
            else:
                self.project.studio_state.pop(background.KEY, None)

        _commit_mutation(self.project, action_id='canvas_background',
                         dirty=DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.AUTOSAVE,
                         cue_ids=(), studio_state_keys=(background.KEY,), changed=None,
                         snapshot_cues=False, mutate=mutate)
        controller = getattr(self.page, 'canvas_background', None)
        if controller is not None and self.page.project is self.project:
            controller.stored_changed()

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before, present=self.had)


class CanvasBackground(QObject):
    """The card's controls, the value being dragged, and the committed project setting."""

    picked = Signal(object, object)          # (request token, colours | None) from the sampling thread

    def __init__(self, page, card, widgets):
        super().__init__(page)
        self.page, self.card = page, card
        self.mode, self.blur, self.dim = widgets['mode'], widgets['blur'], widgets['dim']
        self.blur_row, self.dim_row = widgets['blur_row'], widgets['dim_row']
        self.swatches, self.sample = widgets['swatches'], widgets['sample']
        self.color_row, self.image_row = widgets['color_row'], widgets['image_row']
        self.image_name, self.image_pick, self.hint = widgets['image_name'], widgets['image_pick'], widgets['hint']
        self.colors = list(background.DEFAULT['colors'])
        self.image = ''
        self.dragging = None                 # the uncommitted value the preview shows
        self._filling = False
        self._asked_in = None                # the project whose frame is being read for its colours
        self._token = None
        self.mode.activated.connect(self.commit)
        for spin in (self.blur, self.dim):
            spin.valueChanged.connect(self.preview)
            spin.editingFinished.connect(self.commit)
        for index, swatch in enumerate(self.swatches):
            swatch.clicked.connect(lambda _checked=False, which=index: self.choose_color(which))
        self.sample.clicked.connect(self.sample_colors)
        self.image_pick.clicked.connect(self.choose_image)
        self.picked.connect(self._picked)
        self.refresh()

    # ---- values
    def stored(self) -> dict:
        project = getattr(self.page, 'project', None)
        return background.of_project(project) if project is not None else background.normalized(None)

    def values(self) -> dict:
        return background.normalized(dict(mode=self.mode.currentData(), blur=self.blur.value(), dim=self.dim.value(),
                                          colors=self.colors, image=self.image))

    def current(self) -> dict:
        """What the preview should show now: the value under the hand, else the project's."""
        return self.dragging if self.dragging is not None else self.stored()

    # ---- panel
    def refresh(self):
        """Put the project's setting into the controls (project opened, undo, redo)."""
        setting = self.stored()
        self._filling = True
        try:
            self.mode.setCurrentIndex(max(0, self.mode.findData(setting['mode'])))
            self.blur.setValue(setting['blur'])
            self.dim.setValue(setting['dim'])
        finally:
            self._filling = False
        self.colors, self.image = list(setting['colors']), setting['image']
        self._show(setting)

    def _show(self, setting):
        mode = setting['mode']
        self.blur_row.sync()
        self.dim_row.sync()
        self.blur_row.setVisible(mode == 'blur')
        self.dim_row.setVisible(mode in ('blur', 'image'))
        self.color_row.setVisible(mode == 'color')
        self.image_row.setVisible(mode == 'image')
        for swatch, colour in zip(self.swatches, setting['colors'] + setting['colors'][-1:] * 3):
            swatch.setStyleSheet(f'background: {colour}; border: 0; border-radius: 9px;')
            swatch.setProperty('hex', colour)
        name = Path(setting['image']).name if setting['image'] else ''
        missing = bool(setting['image']) and not Path(setting['image']).is_file()
        bind_text(self.image_name, '找不到 {name}' if missing else ('{name}' if name else '还没有选图片'), name=name)
        self.image_name.setToolTip(setting['image'])
        summary = dict(black='黑色', color='颜色', image='图片')
        if mode == 'blur':
            self.card.set_summary('模糊 {blur}% · 压暗 {dim}%', blur=setting['blur'], dim=setting['dim'])
        else:
            self.card.set_summary(summary[mode])
        bind_text(self.hint, {
            'black': '画面没铺满画布时，空出来的地方是黑色。',
            'blur': '空出来的地方显示同一画面放大、模糊后的样子。导出和预览一样。',
            'color': '空出来的地方显示这三个颜色的渐变。导出和预览一样。',
            'image': '空出来的地方显示这张图片（铺满画布）。导出和预览一样。',
        }[mode])

    def stored_changed(self):
        self.dragging = None
        self.refresh()
        self._repaint()

    def _repaint(self):
        page = self.page
        timeline = getattr(page, 'timeline', None)
        if timeline is not None and hasattr(page, '_sync_video_compositor') and getattr(page, 'project', None) is not None:
            page._sync_video_compositor(int(timeline.playhead_ms))

    # ---- edits
    def preview(self, *_args):
        if self._filling or getattr(self.page, 'project', None) is None:
            return
        self.dragging = self.values()
        self._show(self.dragging)
        self._repaint()

    def commit(self, *_args):
        if self._filling or getattr(self.page, 'project', None) is None:
            return
        after = self.values()
        if after == self.stored():
            if self.dragging is not None:
                self.stored_changed()
            return
        self.dragging = None
        self.page.undo_stack.push(CanvasBackgroundCommand(self.page, after))     # redo() refreshes the panel

    def withdraw(self) -> bool:
        """Undo pressed while the frame is still being read: its colours are not wanted any more."""
        if self.sample.isEnabledTo(self.sample.parentWidget()) or self._asked_in is not self.page.project:
            return False
        self._token = None
        self.sample.setEnabled(True)
        return True

    def choose_color(self, which):
        from ..caption_style.studio_fill_editors import pick_colour
        current = QColor(self.colors[min(which, len(self.colors) - 1)])
        colour = pick_colour(self.page, current, tr('背景颜色'), tr('画布背景 · 画面后面的颜色'))
        if colour is None:
            return
        colours = (self.colors + self.colors[-1:] * 3)[:3]
        colours[which] = colour.name()
        self.colors = colours
        self.commit()

    def choose_image(self):
        from PySide6.QtWidgets import QFileDialog
        start = str(Path(self.image).parent) if self.image else ''
        path = QFileDialog.getOpenFileName(self.page, tr('选择背景图片'), start, tr(IMAGE_FILTER))[0]
        if not path:
            return
        if QImage(path).isNull():
            bind_text(self.hint, '这张图片打不开，换一张试试。')
            return
        self.image = str(Path(path))
        self.commit()

    def sample_colors(self):
        """「从画面取色」: three muted colours from the lowest clip's frame under the playhead."""
        page = self.page
        self._asked_in = page.project
        try:
            layers = page._multitrack_preview_layers(int(page.timeline.playhead_ms))
        except Exception:
            layers = []
        layer = next((item for item in layers if item.get('source_path')), None)
        if layer is None:
            bind_text(self.hint, '播放头这里没有画面，移到有画面的位置再取色。')
            return
        path, stamp = str(layer['source_path']), int(layer.get('source_ms') or 0)
        self._token = token = page.project, object()
        self.sample.setEnabled(False)

        def read():
            colours = None
            try:
                picture = QImage(path)
                if picture.isNull():
                    from ..media.smart_object_mask import VideoFrames
                    rgb = VideoFrames(path, max_side=256).at(stamp).rgb
                    height, width = rgb.shape[:2]
                    picture = QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).copy()
                colours = background.colors_from(puppet_layer.backdrop_picture(picture, layer.get('effects')))
            except Exception:
                colours = None
            try:
                self.picked.emit(token, colours)
            except RuntimeError:
                pass
        threading.Thread(target=read, name='canvas-background-colours', daemon=True).start()

    def _picked(self, token, colours):
        if token is not self._token:
            return
        self.sample.setEnabled(True)
        if token[0] is not self.page.project:                # the colours are of the film that was open before
            return
        if not colours:
            bind_text(self.hint, '这一帧读不出来，换个位置再取色。')
            return
        self.colors = list(colours)
        self.commit()


def build_canvas_background_card(page, layout, FoldCard, SegmentedControl, SliderValueRow, field_row) -> None:
    from .studio_widgets import ScrubDoubleSpinBox
    card = FoldCard('画布背景', expanded=False)
    page.canvas_background_card = card
    body = card.body_layout
    mode = QComboBox()
    mode.setObjectName('canvas_background_mode')
    for label, value in MODE_LABELS:
        mode.addItem(tr(label), value)
    segments = SegmentedControl(mode)
    bind_text(segments, '画面没铺满画布时，空出来的地方显示什么', property='toolTip')
    body.addWidget(segments)

    def level(name, value):
        spin = ScrubDoubleSpinBox()
        spin.setObjectName(name)
        spin.setRange(0.0, 100.0)
        spin.setDecimals(0)
        spin.setSingleStep(1.0)
        spin.setSuffix(' %')
        spin.setValue(float(value))
        return spin

    blur = level('canvas_background_blur', background.DEFAULT['blur'])
    dim = level('canvas_background_dim', background.DEFAULT['dim'])
    widgets = dict(mode=mode, blur=blur, dim=dim)
    controller_box = []
    commit = lambda: controller_box and controller_box[0].commit()
    widgets['blur_row'] = SliderValueRow('模糊', blur, commit)
    widgets['dim_row'] = SliderValueRow('压暗', dim, commit)
    body.addWidget(widgets['blur_row'])
    body.addWidget(widgets['dim_row'])

    color_row = QWidget()
    colors = QHBoxLayout(color_row)
    colors.setContentsMargins(0, 0, 0, 0)
    colors.setSpacing(6)
    swatches = []
    for index in range(3):
        swatch = QPushButton()
        swatch.setObjectName(f'canvas_background_color_{index}')
        swatch.setFixedSize(34, 34)
        swatch.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(swatch, '点击改这个颜色', property='toolTip')
        bind_text(swatch, '背景颜色 {index}', property='accessibleName', index=index + 1)
        swatches.append(swatch)
    sample = QPushButton()
    sample.setObjectName('studioButton')
    sample.setProperty('softRole', 'ghost')
    sample.setProperty('softSize', 'sm')
    bind_text(sample, '从画面取色')
    bind_text(sample, '用播放头这一帧的颜色做渐变', property='toolTip')
    colors.addLayout(field_row('颜色', *((swatch, 0) for swatch in swatches)))
    colors.addStretch(1)
    colors.addWidget(sample)
    body.addWidget(color_row)

    image_row = QWidget()
    images = QHBoxLayout(image_row)
    images.setContentsMargins(0, 0, 0, 0)
    images.setSpacing(6)
    image_name = QLabel()
    image_name.setObjectName('softMeta')
    image_name.setMinimumWidth(40)
    image_pick = QPushButton()
    image_pick.setObjectName('studioButton')
    image_pick.setProperty('softRole', 'ghost')
    image_pick.setProperty('softSize', 'sm')
    bind_text(image_pick, '选择图片…')
    images.addLayout(field_row('图片', (image_name, 1)), 1)
    images.addWidget(image_pick)
    body.addWidget(image_row)

    hint = QLabel()
    hint.setObjectName('softMeta')
    hint.setWordWrap(True)
    body.addWidget(hint)
    layout.addWidget(card)
    widgets.update(swatches=swatches, sample=sample, color_row=color_row, image_row=image_row,
                   image_name=image_name, image_pick=image_pick, hint=hint)
    page.canvas_background = CanvasBackground(page, card, widgets)
    controller_box.append(page.canvas_background)


def open_canvas_background(page):
    """「•••」→ 设置 → 画布背景… (2026-12-05, user: 画布背景 belongs in the settings, not the 视频 page).

    The same card, still one setting per project, in a small window of its own.
    """
    card = getattr(page, 'canvas_background_card', None)
    if card is None:
        return None
    dialog = getattr(page, '_canvas_background_dialog', None)
    if dialog is None:
        from PySide6.QtWidgets import QDialog, QFrame, QVBoxLayout
        dialog = page._canvas_background_dialog = QDialog(page)
        dialog.setObjectName('canvasBackgroundDialog')
        dialog.setWindowTitle(tr('画布背景'))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        # The tool panel's soft styles are scoped to QFrame#contextPanel; the same frame here
        # makes the card look exactly as it did on the 视频 page.
        body = QFrame(dialog)
        body.setObjectName('contextPanel')
        layout.addWidget(body)
        inner = QVBoxLayout(body)
        inner.setContentsMargins(14, 12, 14, 14)
        inner.addWidget(card)
        inner.addStretch(1)
        dialog.resize(400, 250)
    from ..design.studio_theme import build_studio_qss
    dialog.setStyleSheet(build_studio_qss())  # cached per theme; follows a theme change on reopen
    card.set_expanded(True)
    card.show()
    controller = getattr(page, 'canvas_background', None)
    if controller is not None:
        controller.refresh()
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
