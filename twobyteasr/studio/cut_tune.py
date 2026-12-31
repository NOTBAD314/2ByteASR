"""「细调」 of 「剪掉多余的」: everything the two old panels let one set, in one quiet page (2026-12-22).

Most people never open it: the three strengths on the first page set the first two numbers here.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ..design.interface_zoom import px
from ..design.page_paint import MiniSwitch, draw_glyph
from ..design.soft_widgets import flexible_combo, soft_popup
from ..i18n import bind_text, tr
from .cut_list import LEVELS, VOICE_MODES, Wanted
from .cut_parts import PanelButton, Words, begin, cut_look

MODES = (("听有没有人说话", "smart"), ("只看音量大小", "silence"), ("直播，背景人声也找", "live"),
         ("只认主播在说话", "host"), ("有配乐也算停顿", "compress"), ("没字幕的地方都算", "gaps"))
HOW = {
    "smart": "用本地的人声检测，听得出有没有人在说话", "silence": "声音小到一定程度就算停顿，不用下载模型",
    "live": "字幕之间有背景人声也列出来给你听", "host": "别人的声音不算，只看主播有没有在说",
    "compress": "没人说话但有音乐的过场，也剪短一点", "gaps": "字幕之间的空白全部列出来，先都留着，自己挑"}
MODELS = (("跟着设置", ""), ("DeepSeek Flash", "deepseek-flash"), ("DeepSeek Pro", "deepseek-v4-pro"))


class Seconds(QWidget):
    """− 1.0 秒 ＋: press, hold, or type the number."""

    changed = Signal(float)

    def __init__(self, low, high, step, digits, name, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.spin = QDoubleSpinBox(self)
        self.spin.setRange(low, high)
        self.spin.setSingleStep(step)
        self.spin.setDecimals(digits)
        self.retranslate_ui()
        self.spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setFrame(False)
        self.spin.setKeyboardTracking(False)
        self.spin.setProperty("fieldWidth", "caption")
        bind_text(self.spin, name, property="accessibleName")
        self.spin.valueChanged.connect(self.changed)
        self.less, self.more = _Step(self, "fa5s.minus", tr("少一点")), _Step(self, "fa5s.plus", tr("多一点"))
        self.less.clicked.connect(self.spin.stepDown)
        self.more.clicked.connect(self.spin.stepUp)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.apply_ui_zoom(1)

    def retranslate_ui(self):
        self.spin.setSuffix(tr(" 秒"))
        self.refresh_theme_palette()

    value = property(lambda self: self.spin.value())

    def set_value(self, value):
        with QSignalBlocker(self.spin):
            self.spin.setValue(value)

    def apply_ui_zoom(self, _factor):
        self.setFixedHeight(px(36))
        self._lay_out()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._lay_out()

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        self._lay_out()

    def _lay_out(self):
        side, inset = px(30), px(3)
        self.less.setGeometry(inset, inset, side, side)
        self.more.setGeometry(self.width() - inset - side, inset, side, side)
        self.spin.setGeometry(side + 2 * inset, inset, max(1, self.width() - 2 * side - 4 * inset), side)

    def refresh_theme_palette(self):
        look = cut_look()
        self.spin.setStyleSheet(
            f"QDoubleSpinBox {{ background: transparent; border: 0; padding: 0; margin: 0; min-height: {px(28)}px;"
            f" max-height: {px(30)}px; color: {look.ink}; font-size: {px(15)}px; font-weight: 600; }}")
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        painter.setBrush(QColor(cut_look().fill))
        painter.drawRoundedRect(QRectF(self.rect()), px(11), px(11))
        painter.end()


class _Step(QAbstractButton):
    def __init__(self, parent, icon, name):
        super().__init__(parent)
        self.icon = icon
        self.setAccessibleName(name)
        self.setAutoRepeat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # the number beside it takes the arrow keys

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look, painter = cut_look(), begin(self)
        rect = QRectF(self.rect()).adjusted(0, 0, 0, -px(2))
        painter.setBrush(QColor(look.up_side))
        painter.drawRoundedRect(rect.translated(0, px(2)), px(9), px(9))
        painter.setBrush(QColor(look.up))
        rect.translate(0, px(2) if self.isDown() else 0)
        painter.drawRoundedRect(rect, px(9), px(9))
        draw_glyph(painter, self.icon, look.ink if self.underMouse() else look.link, rect.center(), px(11))
        painter.end()


class _Line(QWidget):
    """One setting: what it is at the left, the control at the right, every control equally wide."""

    def __init__(self, name, control, tip="", *, wide=True, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(10))
        self.name = Words(name, 15, "ink")
        self.name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.control = control
        row.addWidget(self.name, 47)
        if wide:
            control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            row.addWidget(control, 53)
        else:
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignRight)
        if tip:
            bind_text(self, tip, property="toolTip")
        self.setMinimumHeight(px(38))


class CutTune(QWidget):
    """The values live here for as long as the workbench is open; ``apply_to`` puts them into a ``Wanted``."""

    closed = Signal()
    changed = Signal()
    linked_toggled = Signal(bool)
    host_wanted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("cutTune")
        self.host = {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(px(8))
        self.title = Words("细调", 23, "ink", playful=True)
        self.area = QScrollArea()
        self.area.setMinimumHeight(1)
        self.area.setObjectName("cutTuneArea")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inside = QWidget()
        inside.setObjectName("contextContent")
        self.rows = QVBoxLayout(inside)
        self.rows.setContentsMargins(0, 0, px(4), 0)
        self.rows.setSpacing(px(6))
        self.rows.addWidget(self.title)
        self.area.setWidget(inside)
        column.addWidget(self.area, 1)

        self.minimum = Seconds(.5, 60, .1, 1, "停多久才算停顿")
        self.padding = Seconds(.1, 3, .05, 2, "每一头留下")
        self.mode = self._pick(MODES, "怎么找停顿")
        for index, (_name, key) in enumerate(MODES):
            self.mode.setItemData(index, tr(HOW[key]), Qt.ItemDataRole.ToolTipRole)
        self.track = self._pick((("全部声音", ""),), "听哪条声音")
        self.host_button = PanelButton("都算，不分是谁", kind="up", height=33, size=14, pad=10)
        bind_text(self.host_button, "选几句主播说的话，或用存过的声纹", property="toolTip")
        self.speaker = self._pick((("游戏声音", ""),), "谁的声音算背景")
        self.reading = self._pick((("一句一句看", False), ("一段一段看", True)), "字幕怎么看")
        self.model = self._pick(MODELS, "用哪个 AI")
        self.listen = Seconds(.3, 5, .5, 1, "试听前后几秒")
        self.listen.set_value(1.5)
        self.only_good, self.linked = MiniSwitch(), MiniSwitch()
        self.lines = {}
        for heading, lines in (
            ("停顿", (("minimum", "停多久才算停顿", self.minimum, "比这短的空档不动"),
                      ("padding", "每一头留下", self.padding, "剪短后，说话前后各留这么久"),
                      ("mode", "怎么找停顿", self.mode, ""),
                      ("track", "听哪条声音", self.track, "麦克风单独一条轨时选它，更准"),
                      ("host", "主播是谁", self.host_button, ""))),
            ("说的话", (("speaker", "谁的声音算背景", self.speaker, ""),
                        ("reading", "字幕怎么看", self.reading, "一段一段看适合长直播：整段没内容的会列出来，等你点头"),
                        ("model", "用哪个 AI", self.model, "只影响这里的查找"),
                        ("only_good", "只留精彩的，其余都剪", self.only_good, "让 AI 自己挑精彩的地方留下"))),
            ("试听和字幕列表", (("listen", "试听前后几秒", self.listen, ""),
                                ("linked", "列表里删句子，画面一起剪", self.linked,
                                 "在字幕列表删掉一句时，那段画面和声音也剪掉"))),
        ):
            if self.lines:
                self.rows.addSpacing(px(8))
            self.rows.addWidget(Words(heading, 13.5, heavy=True))
            for key, name, control, tip in lines:
                line = self.lines[key] = _Line(name, control, tip, wide=not isinstance(control, MiniSwitch))
                self.rows.addWidget(line)
        self.rows.addStretch(1)
        self.done = PanelButton("好了", kind="main", wide=True)
        column.addWidget(self.done)

        self.done.clicked.connect(self.closed)
        self.host_button.clicked.connect(self.host_wanted)
        self.linked.toggled.connect(self.linked_toggled)
        self.minimum.changed.connect(self.changed)
        self.padding.changed.connect(self.changed)
        self.only_good.toggled.connect(self.changed)
        for combo in (self.mode, self.track, self.speaker, self.reading, self.model):
            combo.currentIndexChanged.connect(self._picked)
        self.set_level("even")
        self.lines["model"].hide()
        self._picked()

    def _pick(self, items, name):
        combo = soft_popup(flexible_combo(QComboBox()))
        for label, value in items:
            combo.addItem(tr(label), value)
        bind_text(combo, name, property="accessibleName")
        return combo

    def _picked(self, *_):
        mode = self.mode.currentData()
        self.mode.setToolTip(tr(HOW[mode]))
        self.lines["host"].setVisible(mode in VOICE_MODES)
        self.lines["track"].setVisible(mode != "gaps")
        self.changed.emit()

    # ---------------------------------------------------------------- what the project offers
    def set_level(self, key):
        self.minimum.set_value(LEVELS[key].minimum_s)
        self.padding.set_value(LEVELS[key].padding_s)

    def set_project(self, project, *, fresh, linked, highlights, models):
        """``fresh``: another film, so nothing chosen for the last one holds."""
        tracks = [(track.name or tr("音轨 {n}", n=index), track.id)
                  for index, track in enumerate(project.audio_tracks if project else (), 1)]
        self._offer(self.track, (("全部声音", ""), *tracks), fresh)
        people = [(speaker.name or speaker.id, speaker.id) for speaker in (project.speakers if project else ())
                  if speaker.id not in ("GAME_BACKGROUND", "UNASSIGNED", "SUBTITLES")]
        self._offer(self.speaker, (("游戏声音", ""), *people), fresh)
        if fresh:
            self.set_host({}, "")
            with QSignalBlocker(self.only_good):
                self.only_good.setChecked(False)
        with QSignalBlocker(self.linked):
            self.linked.setChecked(linked)
        self.linked.setEnabled(project is not None)
        self.lines["only_good"].setVisible(not highlights)      # marked ones are offered on the first page
        self.lines["model"].setVisible(models)
        if not models:
            self.model.setCurrentIndex(0)

    @staticmethod
    def _offer(combo, items, fresh):
        now = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]
        items = [(tr(label) if not value else label, value) for label, value in items]
        chosen = "" if fresh else combo.currentData()
        if now != items:
            with QSignalBlocker(combo):
                combo.clear()
                for label, value in items:
                    combo.addItem(label, value)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))

    def set_host(self, reference, name):
        self.host = dict(reference)
        bind_text(self.host_button, "都算，不分是谁") if not reference else self.host_button.setText(name)

    # ---------------------------------------------------------------- what was chosen
    def apply_to(self, kinds, level) -> Wanted:
        extra = {"paragraph_mode": True} if self.reading.currentData() else {}
        return Wanted(kinds=frozenset(kinds), level=level, minimum_s=round(self.minimum.value, 2),
                      padding_s=round(self.padding.value, 2), mode=self.mode.currentData(),
                      track_id="" if self.lines["track"].isHidden() else self.track.currentData() or "",
                      speaker_id=self.speaker.currentData() or "", extra=extra)

    def refresh_theme_palette(self):
        self.update()
