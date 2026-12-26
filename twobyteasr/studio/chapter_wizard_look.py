"""Step ② 外观 of the 章节向导 (2026-12-10, user chose draft 2).

A large picture of the film at the playhead with the bar (switch the chapter under the picture), the
three choices changed most (titles, playhead, bar height) under it; beside it 「AI 设计」 (one sentence
and/or a reference picture, three looks with drawings of their own per request, thinking as hard as
「思考强度」 says: ``chapter_bar_ai.design_looks``), the 12 built-in
looks and 「我的外观」 on one screen. A click on any look previews it; 「套用」 writes it (one undo step).

「更多细调」 (2026-12-10, with step ③'s new design) puts the drawer ``chapter_bar_tuning.LookTuning`` in
place of the looks list: shape, sizes, colours, pictures, effects, titles and the playhead. Like the
three choices under the picture it changes the look being previewed, else it writes at once. Step ③
(the place and the check) is ``chapter_wizard_place``.
"""
from __future__ import annotations

from pathlib import Path
import time

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog,
                               QLabel, QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..playback import chapter_bar_looks as looks
from ..playback import chapter_progress_bar as bar
from .background_job import BackgroundJob
from .chapter_plan_ai import clock
from .chapter_wizard import FramePreview, error_text, open_ai_settings, small_button, text_ai_missing

QUICK_PLAYHEADS = (('发光圆点', 'dot'), ('竖线', 'line'), ('胶囊', 'capsule'), ('三角', 'triangle'), ('文字', 'text'),
                   ('兔白', 'bunny'), ('自己的图…', 'image'), ('不显示', 'none'))
COLUMNS = 4
CANDIDATE_THUMB = (440, 72)      # wide: a design's drawings run along the whole bar
TILE = QSize(112, 38)


def _scroll(widget):
    area = QScrollArea()
    area.setObjectName('cwScroll')
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


class LookTile(QToolButton):
    """A look as a small picture of the bar with its name under it (styled by the wizard)."""

    def __init__(self, name, values, parent=None):
        super().__init__(parent)
        self.values = values
        self.setObjectName('chapterBarLook')
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(TILE)
        self.setIcon(QIcon(QPixmap.fromImage(looks.thumbnail(values, TILE.width(), TILE.height()))))
        self.setText(tr(name))
        self.setToolTip(tr('换成「{name}」（可以撤销）', name=tr(name)))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


def look_name(setting, mine=()) -> str:
    """What the bar's look is called: a built-in look, one of mine, an AI look, else 自定义."""
    key = looks.matching_look(setting)
    if key:
        return looks.LOOK_NAMES[key]
    values = looks.current_values(setting)
    for row in mine:
        if row['look'] == values:
            return row['name']
    tag = str(setting.get('look') or '')
    for prefix in ('ai:', 'mine:'):
        if tag.startswith(prefix) and tag[len(prefix):]:
            return tag[len(prefix):]
    return '自定义'


class ReferenceInput(QPlainTextEdit):
    """The AI box: words, and a picture pasted or dropped into it becomes the reference."""

    def __init__(self, on_picture, parent=None):
        super().__init__(parent)
        self.on_picture = on_picture

    def canInsertFromMimeData(self, source):
        from ..app.bunny_vision import image_from_mime
        return image_from_mime(source) is not None or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        from ..app.bunny_vision import image_from_mime
        picture = image_from_mime(source)
        if picture is not None:
            self.on_picture(picture)
            return
        super().insertFromMimeData(source)


class DropCard(QFrame):
    def __init__(self, on_picture, parent=None):
        super().__init__(parent)
        self.on_picture = on_picture
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        from ..app.bunny_vision import image_from_mime
        if image_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()

    def dropEvent(self, event):
        from ..app.bunny_vision import image_from_mime
        picture = image_from_mime(event.mimeData())
        if picture is not None:
            self.on_picture(picture)
            event.acceptProposedAction()


class CandidateCard(QFrame):
    def __init__(self, index, name, note, values, on_pick, parent=None):
        super().__init__(parent)
        self.name, self.values = name, values
        self.setObjectName('cwCandidate')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(6)
        picture = QLabel()
        picture.setPixmap(QPixmap.fromImage(looks.thumbnail(values, *CANDIDATE_THUMB)))
        picture.setFixedSize(*CANDIDATE_THUMB)
        box.addWidget(picture)
        row = QHBoxLayout()
        row.setSpacing(10)
        box.addLayout(row)
        column = QVBoxLayout()
        column.setSpacing(2)
        self.title = QLabel(f'{index + 1} · {name}')
        self.title.setObjectName('cwHeading')
        column.addWidget(self.title)
        words = QLabel(note or '')
        words.setObjectName('cwMuted')
        words.setWordWrap(True)
        column.addWidget(words)
        row.addLayout(column, 1)
        self.button = small_button('选这套', lambda: on_pick(self))
        row.addWidget(self.button)
        self.on_pick = on_pick

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_pick(self)

    def set_previewing(self, on, applied=False):
        self.setProperty('previewing', 'true' if on else 'false')
        self.style().unpolish(self)
        self.style().polish(self)
        bind_text(self.button, '已套用' if applied else ('预览中' if on else '选这套'))


class LookStep(QWidget):
    def __init__(self, wizard):
        super().__init__()
        from .chapter_bar_ui import TITLE_LABELS
        from ..design.soft_widgets import SegmentedControl
        self.wizard, self.controller = wizard, wizard.controller
        self.make_provider = None               # tests and the real-window check put a fake model here
        self.look_up = None                     # … and what the subject looks like (no network)
        self.reference = None                   # QImage
        self.candidates: list[CandidateCard] = []
        self._job = None
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._show_progress)
        self._filling = False
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(18)

        left = QVBoxLayout()
        left.setSpacing(10)
        stage = QGridLayout()
        stage.setContentsMargins(0, 0, 0, 0)
        self.preview = FramePreview(wizard, 1, fit_width=True)
        stage.addWidget(self.preview, 0, 0)
        self.pill = QFrame()
        self.pill.setObjectName('cwPill')
        pill = QHBoxLayout(self.pill)
        pill.setContentsMargins(12, 4, 6, 4)
        pill.setSpacing(6)
        self.pill_text = QLabel()
        pill.addWidget(self.pill_text)
        self.apply_button = small_button('套用', lambda: self.wizard.adopt_pending(1), 'cwAccent')
        self.apply_button.setObjectName('chapter_wizard_apply_look')
        pill.addWidget(self.apply_button)
        pill.addWidget(small_button('不用', lambda: self.wizard.set_pending_look(None, None)))
        stage.addWidget(self.pill, 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        left.addLayout(stage)

        chips = QHBoxLayout()
        caption = QLabel()
        caption.setObjectName('cwMuted')
        bind_text(caption, '看哪一章：')
        chips.addWidget(caption)
        self.chip_holder = QWidget()
        self.chip_row = QHBoxLayout(self.chip_holder)
        self.chip_row.setContentsMargins(0, 0, 0, 0)
        self.chip_row.setSpacing(6)
        chip_area = QScrollArea()
        chip_area.setObjectName('cwScroll')
        chip_area.setWidgetResizable(True)
        chip_area.setFrameShape(QFrame.Shape.NoFrame)
        chip_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chip_area.setFixedHeight(40)
        chip_area.setWidget(self.chip_holder)
        chips.addWidget(chip_area, 1)
        left.addLayout(chips)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        self._chips_key = None

        quick = QFrame()
        quick.setObjectName('cwCard')
        grid = QGridLayout(quick)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.title_mode = QComboBox()
        self.title_mode.setObjectName('chapter_wizard_title_mode')
        for label, value in TITLE_LABELS:
            self.title_mode.addItem(tr(label), value)
        self.title_mode.activated.connect(lambda _i: self._filling or self.quick(
            '章节标题位置', title_mode=self.title_mode.currentData()))
        self.playhead = QComboBox()
        self.playhead.setObjectName('chapter_wizard_playhead')
        for label, value in QUICK_PLAYHEADS:
            self.playhead.addItem(tr(label), value)
        self.playhead.activated.connect(lambda _i: self._filling or self._playhead_picked(self.playhead.currentData()))
        for index, (label, widget) in enumerate((('标题', SegmentedControl(self.title_mode)),
                                                 ('播放头', SegmentedControl(self.playhead)))):
            caption = QLabel()
            caption.setObjectName('cwHeading')
            bind_text(caption, label)
            grid.addWidget(caption, index, 0)
            grid.addWidget(widget, index, 1, 1, 2)
        caption = QLabel()
        caption.setObjectName('cwHeading')
        bind_text(caption, '条高')
        grid.addWidget(caption, 2, 0)
        from .studio_widgets import ScrubDoubleSpinBox
        from .video_inspector_widgets import SliderValueRow
        self.height_spin = ScrubDoubleSpinBox()
        self.height_spin.setObjectName('chapter_wizard_height')
        self.height_spin.setRange(2., 80.)
        self.height_spin.setDecimals(0)
        self.height_spin.setSuffix(' px')
        self.height_spin.valueChanged.connect(lambda value: self._filling or self.dragged(height=value))
        self.height_row = SliderValueRow('', self.height_spin, lambda: self._filling or self.quick(
            '章节进度条条高', height=self.height_spin.value()), inline=True)
        self.height_row.title.hide()
        self.height_row.field.setFixedSize(78, 28)
        self.height_row.field.setProperty('cwCompact', True)
        self.height_row.field.layout().setContentsMargins(6, 0, 7, 0)
        self.height_spin.editingFinished.connect(self.height_row.on_commit)
        grid.addWidget(self.height_row, 2, 1)
        from .chapter_bar_tuning import wizard_button
        self.more_button = wizard_button('更多细调 ›', self.toggle_tuning, 'cwSm', name='chapter_wizard_more_tuning',
                                         tip='圆角、颜色、图片、描边、发光、标题字体、播放头大小')
        self.more_button.setCheckable(True)
        grid.addWidget(self.more_button, 2, 2)
        grid.setColumnStretch(1, 1)
        left.addWidget(quick)
        left.addStretch(1)
        row.addLayout(left, 3)

        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 6, 0)
        column.setSpacing(10)
        ai = DropCard(self.set_reference)
        ai.setObjectName('cwCard')
        box = QVBoxLayout(ai)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel()
        title.setObjectName('cwHeading')
        bind_text(title, '✨ AI 设计')
        bind_text(title, '用设置里的文字 AI（润色）', property='toolTip')
        head.addWidget(title)
        head.addStretch(1)
        note = QLabel()
        note.setObjectName('cwField')
        bind_text(note, '思考强度')
        head.addWidget(note)
        from .design_effort_ui import effort_combo
        self.effort = effort_combo(ai, 'chapter')
        self.effort.setFixedHeight(28)
        head.addWidget(self.effort)
        box.addLayout(head)
        self.ai_input = ReferenceInput(self.set_reference)
        self.ai_input.setObjectName('cwInput')
        self.ai_input.setPlaceholderText(tr('一句话描述想要的样子，例如：热血游戏实况、霓虹感、播放头换成闪电'))
        self.ai_input.setFixedHeight(64)
        box.addWidget(self.ai_input)
        line = QHBoxLayout()
        self.reference_chip = QFrame()
        self.reference_chip.setObjectName('cwSources')
        chip = QHBoxLayout(self.reference_chip)
        chip.setContentsMargins(6, 4, 4, 4)
        chip.setSpacing(6)
        self.reference_picture = QLabel()
        self.reference_picture.setFixedSize(44, 28)
        chip.addWidget(self.reference_picture)
        self.reference_words = QPushButton()
        self.reference_words.setObjectName('cwSource')
        self.reference_words.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.reference_words, '参考图：拖进来、Ctrl+V 或点这里')
        self.reference_words.clicked.connect(self.pick_reference)
        chip.addWidget(self.reference_words)
        self.reference_clear = QToolButton()
        self.reference_clear.setText('×')
        bind_text(self.reference_clear, '不用参考图', property='toolTip')
        self.reference_clear.clicked.connect(lambda: self.set_reference(None))
        chip.addWidget(self.reference_clear)
        line.addWidget(self.reference_chip)
        line.addStretch(1)
        self.ai_button = small_button('生成 3 套', self.run_ai, 'cwAccent')
        self.ai_button.setObjectName('chapter_wizard_ai_looks')
        line.addWidget(self.ai_button)
        box.addLayout(line)
        self.status = QLabel()
        self.status.setObjectName('cwMuted')
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.settings_button = small_button('去设置', lambda: open_ai_settings(self.wizard.page, self.refresh))
        self.settings_button.hide()
        box.addWidget(self.settings_button, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(ai)
        self.candidate_box = QVBoxLayout()
        self.candidate_box.setSpacing(8)
        column.addLayout(self.candidate_box)

        head = QHBoxLayout()
        title = QLabel()
        title.setObjectName('cwHeading')
        bind_text(title, '内置外观')
        head.addWidget(title)
        count = QLabel()
        count.setObjectName('cwMuted')
        bind_text(count, '{count} 套，一屏放完', count=len(looks.LOOKS))
        head.addWidget(count)
        head.addStretch(1)
        self.save_button = small_button('★ 存为我的外观', self.save_mine)
        self.save_button.setObjectName('chapter_wizard_save_look')
        head.addWidget(self.save_button)
        column.addLayout(head)
        tiles = QGridLayout()
        tiles.setSpacing(6)
        self.tiles = {}
        for index, (key, name, values) in enumerate(looks.LOOKS):
            tile = self.tiles[key] = LookTile(name, looks.look_values(values))
            tile.setProperty('look', key)
            tile.setToolTip(tr('先在左边看看「{name}」，「套用」才换', name=tr(name)))
            tile.clicked.connect(lambda _c=False, look=key, label=name: self.pick(label, looks.builtin(look)))
            tiles.addWidget(tile, index // COLUMNS, index % COLUMNS)
        column.addLayout(tiles)
        self.mine_title = QLabel()
        self.mine_title.setObjectName('cwHeading')
        bind_text(self.mine_title, '我的外观（右键可删除）')
        column.addWidget(self.mine_title)
        self.mine_grid = QGridLayout()
        self.mine_grid.setSpacing(6)
        column.addLayout(self.mine_grid)
        self.mine_tiles = []
        column.addStretch(1)
        from .chapter_bar_tuning import LookTuning
        self.tuning = LookTuning(wizard.page, lambda: self.wizard.shown(1), self.quick, self.dragged,
                                 back=self.close_tuning, save=self.save_mine, reset=self.reset_look)
        self.side = QStackedWidget()
        self.side.addWidget(_scroll(side))
        self.side.addWidget(_scroll(self.tuning))
        self.side.setMinimumWidth(500)
        row.addWidget(self.side, 2)
        self.load_mine()

    # ---- picking
    def pick(self, name, values):
        """A look previewed (the one already on the bar: nothing to preview)."""
        values = dict(values)
        if looks.current_values(dict(self.controller.stored(), **values)) == looks.current_values(self.controller.stored()) \
                and self.wizard.pending_look is None:
            return
        self.wizard.set_pending_look(name, values)

    def quick(self, label, **changes):
        """The three choices under the picture: the previewed look while there is one, else written."""
        if self.wizard.pending_look is not None:
            name, values = self.wizard.pending_look
            self.wizard.set_pending_look(name, dict(values, **changes))
        else:
            self.controller.commit(dict(self.controller.stored(), **changes), label)

    def dragged(self, **changes):
        """A slider moving (bar height, a 「更多细调」 slider): the preview follows, nothing is written."""
        if self.wizard.pending_look is not None:
            self.wizard.drag_pending(look_changes=changes)
        else:
            self.controller.preview(dict(self.controller.stored(), **changes))

    # ---- 「更多细调」
    def toggle_tuning(self):
        if self.side.currentIndex():
            self.close_tuning()
        else:
            self.side.setCurrentIndex(1)
            self.refresh()

    def close_tuning(self):
        self.side.setCurrentIndex(0)
        self.refresh()

    def base_look(self, setting) -> tuple[str, dict] | None:
        """The look ``setting`` started from (a built-in look, one of mine, an AI look shown here): its
        name and values, or None when that is not known."""
        tag = str(setting.get('look') or '')
        if tag in looks.LOOK_NAMES:
            return looks.LOOK_NAMES[tag], looks.builtin(tag)
        if tag.startswith('mine:'):
            for row in self.mine:
                if f"mine:{row['name']}" == tag:
                    return row['name'], dict(looks.look_values(row['look']), look=tag)
        for card in self.candidates:
            if card.values.get('look') == tag:
                return card.name, dict(looks.look_values(card.values), look=tag)
        return None

    def reset_look(self):
        """「恢复这套的默认值」: the look's own values again (the previewed one while there is one)."""
        base = self.base_look(self.wizard.shown(1))
        if base is None:
            return
        name, values = base
        if self.wizard.pending_look is not None:
            self.wizard.set_pending_look(self.wizard.pending_look[0], values)
        else:
            self.controller.commit(dict(self.controller.stored(), **values), tr('恢复「{name}」的默认值', name=tr(name)))

    def _playhead_picked(self, kind):
        setting = self.wizard.shown(1)
        if kind == 'bunny':
            self.quick('播放头图片', playhead='image', playhead_image='builtin:bunny',
                       playhead_size=max(setting['playhead_size'], 44))
        elif kind == 'image':
            own = setting['playhead_image'] and setting['playhead_image'] not in bar.BUILTIN_IMAGES
            start = str(Path(setting['playhead_image']).parent) if own else ''
            path = QFileDialog.getOpenFileName(self, tr('选择播放头图片'), start, tr(bar.IMAGE_FILTER))[0]
            if path and not QImage(path).isNull():
                self.quick('播放头图片', playhead='image', playhead_image=str(Path(path)))
            else:
                self.refresh()
        elif kind == 'text':
            self.quick('播放头', playhead='text', playhead_text=setting['playhead_text'] or '★')
        else:
            self.quick('播放头', playhead=kind)

    # ---- my looks
    def _settings(self):
        return QSettings('2ByteASR', '2ByteASR')

    def load_mine(self):
        self.mine = looks.parse_my_looks(self._settings().value(looks.MY_LOOKS_KEY, '', type=str))
        for tile in self.mine_tiles:
            self.mine_grid.removeWidget(tile)
            tile.deleteLater()
        self.mine_tiles = []
        for index, row in enumerate(self.mine):
            tile = LookTile(row['name'], looks.look_values(row['look']))
            tile.setText(row['name'])
            tile.setToolTip(tr('先在左边看看「{name}」，「套用」才换', name=row['name']))
            tile.clicked.connect(lambda _c=False, at=index: self.pick(
                self.mine[at]['name'], dict(looks.look_values(self.mine[at]['look']), look=f"mine:{self.mine[at]['name']}")))
            tile.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            tile.customContextMenuRequested.connect(lambda _pos, at=index: self.menu_mine(at))
            self.mine_grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
            self.mine_tiles.append(tile)
        self.mine_title.setVisible(bool(self.mine))

    def save_mine(self):
        setting = self.wizard.shown(1)
        suggested = look_name(setting, self.mine)
        if suggested in ('自定义', '') or suggested in looks.LOOK_NAMES.values():
            suggested = tr('我的外观 {count}', count=len(self.mine) + 1)
        name, ok = QInputDialog.getText(self, tr('存为我的外观'), tr('外观名'), text=suggested)
        name = ' '.join(str(name or '').split())[:24]
        if not ok or not name:
            return
        mine = [row for row in self.mine if row['name'] != name]
        mine.insert(0, dict(name=name, look=looks.current_values(setting)))
        self._settings().setValue(looks.MY_LOOKS_KEY, looks.dump_my_looks(mine[:looks.MY_LOOKS_LIMIT]))
        self.load_mine()
        bind_text(self.status, '已存为「{name}」，别的工程也能用。', name=name)
        bind_text(self.tuning.status, '已存为「{name}」，别的工程也能用。', name=name)
        self.refresh()

    def menu_mine(self, index):
        if not 0 <= index < len(self.mine):
            return
        menu = QMenu(self)
        remove = menu.addAction(tr('删除「{name}」', name=self.mine[index]['name']))
        if menu.exec(self.mine_tiles[index].mapToGlobal(self.mine_tiles[index].rect().center())) is remove:
            mine = [row for at, row in enumerate(self.mine) if at != index]
            self._settings().setValue(looks.MY_LOOKS_KEY, looks.dump_my_looks(mine))
            self.load_mine()
            self.refresh()

    # ---- the reference picture
    def set_reference(self, picture):
        self.reference = picture if picture is not None and not picture.isNull() else None
        self.refresh()

    def pick_reference(self):
        path = QFileDialog.getOpenFileName(self, tr('选择参考图'), '', tr(bar.IMAGE_FILTER))[0]
        if path:
            picture = QImage(path)
            if picture.isNull():
                bind_text(self.status, '这张图片打不开，换一张试试。')
                return
            self.set_reference(picture)

    # ---- AI 设计
    def run_ai(self):
        if self._job is not None:
            self._job.cancel()
            return
        text = self.ai_input.toPlainText().strip()
        if not text and self.reference is None:
            bind_text(self.status, '先写一句想要的样子，或者放一张参考图。')
            self.ai_input.setFocus()
            return
        if text_ai_missing():
            bind_text(self.status, '还没有设置文字 AI 的 API Key：在「设置 → AI 服务」里填写，再用 AI 设计。'
                                   '不用 AI 也行：下面 12 套内置外观点一下就能预览。')
            self.settings_button.show()
            return
        self.settings_button.hide()
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..caption_design import subject_references
        from . import chapter_bar_ai
        settings = GLOBAL_PROVIDER_REGISTRY.settings()
        look_up, effort, film_size = self.look_up, self.effort.currentData(), self.wizard.film_size
        current = self.wizard.shown(1)
        titles = [row['title'] for row in self.controller.stored()['chapters']]
        picture = QImage(self.reference) if self.reference is not None else None
        make = self.make_provider

        def work(cancelled, report):
            reference = {}
            if picture is not None:
                from ..app.bunny_vision import support
                from ..runtime_paths import user_data_root
                reference = chapter_bar_ai.reference_of(picture, can_see=support(settings)[0],
                                                        folder=user_data_root() / 'chapter-bar')
            notes = ''
            if text and (look_up is not None or subject_references.enabled()):
                report(('looking', 0))
                notes = (look_up or subject_references.subject_notes)(text, cancelled=cancelled)
            report(('thinking', 0))
            found = chapter_bar_ai.design_looks(text, current, titles=titles, reference=reference, notes=notes,
                                                film_size=film_size, effort=effort,
                                                provider=make(settings) if make else None,
                                                runtime_settings=settings, cancel_check=cancelled,
                                                progress=lambda stage, count: report((stage, count)))
            return found, 'picture' in reference

        self._began, self._stage = time.monotonic(), ('thinking', 0)
        self._job = BackgroundJob(self, work, self._finished, on_progress=self._progress, name='chapter-wizard-ai-looks')
        bind_text(self.ai_button, '取消')
        self._clock.start()
        self._show_progress()

    def _progress(self, stage):
        if stage != self._stage:
            self._stage = stage
            self._show_progress()

    def _show_progress(self):
        """What the model is doing and for how long: a careful design takes minutes."""
        stage, count = self._stage
        words = {'looking': '正在查题材长什么样…（{time}）', 'drawing': 'AI 正在画第 {count} 套，共 3 套…（{time}）'}.get(
            stage, 'AI 正在构思 3 套…（{time}）')
        bind_text(self.status, words, count=count, time=clock(int((time.monotonic() - self._began) * 1000)))

    def _finished(self, kind, value):
        self._job = None
        self._clock.stop()
        bind_text(self.ai_button, '生成 3 套')
        if kind == 'cancelled':
            bind_text(self.status, '已取消。')
            return
        if kind == 'failed':
            bind_text(self.status, 'AI 没有设计成功：{error}', error=error_text(value))
            return
        found, saw = value
        self.show_candidates(found)
        if self.reference is not None:
            bind_text(self.status, '参考图已发给 AI 看。' if saw else '这个模型看不了图：只把参考图的主色告诉了 AI。')
        else:
            self.status.clear()

    def show_candidates(self, found):
        for card in self.candidates:
            self.candidate_box.removeWidget(card)
            card.deleteLater()
        self.candidates = [CandidateCard(index, name, note, values, self._candidate_picked)
                           for index, (name, note, values) in enumerate(found)]
        for card in self.candidates:
            self.candidate_box.addWidget(card)
        if self.candidates:
            self._candidate_picked(self.candidates[0])

    def _candidate_picked(self, card):
        self.wizard.set_pending_look(card.name, card.values)

    def closing(self):
        if self._job is not None:
            self._job.cancel()

    # ---- showing
    def entered(self):
        self._chips_key = None

    def info(self) -> str:
        stored = self.controller.stored()
        text = tr('{count} 章 · 外观「{name}」', count=len(stored['chapters']), name=tr(look_name(stored, self.mine)))
        if self.wizard.pending_look is not None:
            text += ' · ' + tr('预览「{name}」，「套用」才换', name=tr(self.wizard.pending_look[0]))
        return text

    def _fill_chips(self, chapters):
        key = tuple((row['id'], row['title']) for row in chapters)
        if key == self._chips_key:
            return
        self._chips_key = key
        while self.chip_row.count():
            item = self.chip_row.takeAt(0)
            if item.widget() is not None:
                self.chip_group.removeButton(item.widget())
                item.widget().deleteLater()
        for index, row in enumerate(chapters):
            button = QPushButton(f"{index + 1} {row['title']}".strip()[:16])
            button.setObjectName('cwChip')
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(f"{row['title']} · {clock(row['start_ms'])}")
            # A third into the chapter: its title is the current one and the bar part-way through it.
            button.clicked.connect(lambda _c=False, found=row: self.wizard.seek(
                found['start_ms'] + (found['end_ms'] - found['start_ms']) // 3))
            self.chip_group.addButton(button, index)
            self.chip_row.addWidget(button)
        self.chip_row.addStretch(1)

    def refresh(self):
        from .chapter_plan_ai import chapter_at
        setting = self.wizard.shown(1)
        stored = self.controller.stored()
        pending = self.wizard.pending_look
        self._filling = True
        try:
            self.title_mode.setCurrentIndex(max(0, self.title_mode.findData(setting['title_mode'])))
            kind = setting['playhead']
            if kind == 'image':
                kind = 'bunny' if setting['playhead_image'] in bar.BUILTIN_IMAGES else 'image'
            self.playhead.setCurrentIndex(max(0, self.playhead.findData(kind)))
            if not self.height_spin.hasFocus():
                self.height_spin.setValue(float(setting['height']))
                self.height_row.sync()
        finally:
            self._filling = False
        self._fill_chips(stored['chapters'])
        current = chapter_at(stored['chapters'], self.wizard.time_ms)
        button = self.chip_group.button(current)
        if button is not None:
            button.setChecked(True)
        self.pill.setVisible(pending is not None)
        if pending is not None:
            self.pill_text.setText(tr('预览：{name}', name=tr(pending[0])))
        values = looks.current_values(setting)
        builtin = looks.matching_look(setting)
        for key, tile in self.tiles.items():
            tile.setChecked(key == builtin)
        for row, tile in zip(self.mine, self.mine_tiles):
            tile.setChecked(not builtin and row['look'] == values)
        stored_values = looks.current_values(stored)
        for card in self.candidates:
            card_values = looks.current_values(dict(stored, **card.values))
            showing = pending is not None and pending[0] == card.name and card_values == values
            card.set_previewing(showing, applied=pending is None and card_values == stored_values)
        has = self.reference is not None
        self.reference_clear.setVisible(has)
        if has:
            self.reference_picture.setPixmap(QPixmap.fromImage(self.reference).scaled(
                44, 28, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
            bind_text(self.reference_words, '参考图（点这里换一张）')
        else:
            self.reference_picture.setPixmap(QIcon().pixmap(1, 1))
            bind_text(self.reference_words, '参考图：拖进来、Ctrl+V 或点这里')
        self.reference_picture.setVisible(has)
        tuning = bool(self.side.currentIndex())
        self.more_button.setChecked(tuning)
        name = tr(look_name(setting, self.mine))
        base = self.base_look(setting)
        changed = base is not None and looks.current_values(dict(setting, **base[1])) != values
        if changed and not looks.matching_look(setting):
            name = tr('{name} · 改过', name=tr(base[0]))
        self.preview.badge = tr('{name} · 改了马上看到', name=name) if tuning and pending is None else ''
        if tuning:
            self.tuning.name.setText(name + (' · ' + tr('预览中，「套用」才换') if pending is not None else ''))
            self.tuning.reset.setEnabled(changed)
            self.tuning.refresh()
        self.preview.update()
