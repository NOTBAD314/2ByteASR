"""「这些声音可能是同一个人」: tick, listen, join (2026-12-31).

A row per candidate, the ones that talk the most first, with what the comparison heard said in words. Very
similar rows start ticked. Below them stand the big voices of different parts that are not offered, each with
the reason: a pair used to be missing without a word. Nothing changes until 「合并」, which is one undo step.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget

from ..app.candy_prompt import CandyPrompt
from ..design.themed_icons import themed_icon
from ..design.typography import emphasized
from ..i18n import tr

VERY_SIMILAR = .65
SIMILAR = .45
WHY = {
    'different': '声音听起来不是同一个人',
    'mixed': '其中一位里混了别人的声音，比不准',
    'too_little': '清楚说话的时间太少，比不了',
    'overlap': '两位有同时说话的地方',
    'decided': '你已经分别给他们取过名字或选过用途',
}


def in_words(similarity) -> str:
    if similarity is None:
        return tr('声音相近')
    word = tr('很像') if similarity >= VERY_SIMILAR else tr('比较像') if similarity >= SIMILAR else tr('有点像，请仔细听')
    return tr('{word} · 相似度 {percent}%', word=word, percent=round(100 * similarity))


@emphasized
def build_voice_match_qss(root: str, t) -> str:
    from ..design.soft_qss import _check, qss_svg
    check = qss_svg('check', _check(t.text_on_accent))
    return f"""
{root} QScrollArea#voiceScroll, {root} QWidget#voiceList {{ background: transparent; border: 0; }}
{root} QFrame#voiceRow {{ background: {t.surface_elevated}; border: 2px solid {t.border}; border-radius: 16px; }}
{root} QFrame#voiceRow[chosen="true"] {{ background: {t.accent_soft}; border-color: {t.accent}; }}
{root} QCheckBox#voiceTick {{ background: transparent; color: {t.text}; font-size: 14px; font-weight: 800; spacing: 9px; }}
{root} QCheckBox#voiceTick::indicator {{ width: 18px; height: 18px; border-radius: 7px; border: 2px solid {t.border_strong};
    background: {t.surface}; }}
{root} QCheckBox#voiceTick::indicator:checked {{ background: {t.accent}; border-color: {t.accent};
    image: url({check}); }}
{root} QCheckBox#voiceTick:focus {{ outline: 0; color: {t.accent_text}; }}
{root} QLabel#voiceName {{ color: {t.text}; font-size: 16px; font-weight: 800; }}
{root} QLabel#voiceMeta {{ color: {t.text_secondary}; font-size: 13px; }}
{root} QToolButton#voicePlay {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 15px; }}
{root} QToolButton#voicePlay:hover, {root} QToolButton#voicePlay:focus {{ border-color: {t.accent}; background: {t.accent_soft}; }}
{root} QPushButton#voiceAgain {{ background: transparent; border: 0; color: {t.text_secondary}; font-size: 13px;
    text-decoration: underline; padding: 4px 6px; min-height: 0; min-width: 0; text-align: left; }}
{root} QPushButton#voiceAgain:hover, {root} QPushButton#voiceAgain:focus {{ color: {t.accent_text}; outline: 0; }}
"""


class VoiceMatchDialog(CandyPrompt):
    WIDTH = 600
    LIST_HEIGHT = 380
    merge_chosen = Signal(list)
    compare_again = Signal()

    def __init__(self, parent, rows, left_out, listen):
        super().__init__(parent, object_name='voiceMatchDialog', title=tr('声纹比对'), icon='fa5s.fingerprint')
        from ..design.theme_manager import theme_definition, theme_key
        from ..projects.save_changes_dialog import _Tile
        t = theme_definition(theme_key())
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.rows, self.ticks, self.players = rows, [], {}
        self.body.addWidget(self.label(tr('这些声音可能是同一个人') if rows else tr('没有找到能合并的声音'), 'candyHeading'))
        self.body.addWidget(self.label(
            tr('按 ▶ 听一听再决定。勾选的会合并成一位，字幕的文字和时间不变，可按 Ctrl+Z 一次撤销。') if rows
            else tr('字幕和说话人都没有改动。'), 'candyMuted', wrap=True))
        self._list = QWidget()
        self._list.setObjectName('voiceList')
        column = QVBoxLayout(self._list)
        column.setContentsMargins(0, 4, 4, 4)
        column.setSpacing(8)
        for row in rows:
            column.addWidget(self._row(row, listen))
        if left_out:
            column.addWidget(self.label(tr('说话多、但没有列为候选的：'), 'candySub'))
            for names, why in left_out:
                column.addWidget(self.label(tr('{names}：{reason}', names=names, reason=tr(WHY[why])), 'candyMuted', wrap=True))
        self.scroll = QScrollArea()
        self.scroll.setObjectName('voiceScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setProperty('uiZoomOwnSize', True)          # finish_layout measures it, at the zoom
        self.scroll.setWidget(self._list)
        self.scroll.setVisible(bool(rows or left_out))
        self.body.addWidget(self.scroll)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.merge_tile = None
        if rows:
            self.merge_tile = _Tile('save', self.icon_label('fa5s.user-friends', t.text_on_accent, 20), tr('合并选中的'), '')
            self.merge_tile.clicked.connect(self._merge)
            buttons.addWidget(self.merge_tile, 1)
        self.close_tile = _Tile('back', self.icon_label('fa5s.times' if rows else 'fa5s.check', t.text_secondary, 20),
                                tr('暂不合并') if rows else tr('知道了'), '')
        self.close_tile.clicked.connect(self.reject)
        buttons.addWidget(self.close_tile, 1)
        self.body.addLayout(buttons)
        self.again = QPushButton(tr('重新比对'))
        self.again.setObjectName('voiceAgain')
        self.again.setAutoDefault(False)
        self.again.setCursor(Qt.CursorShape.PointingHandCursor)
        self.again.clicked.connect(self._again)
        self.body.addWidget(self.again, 0, Qt.AlignmentFlag.AlignLeft)
        self._refresh()
        self.close_tile.setDefault(True)
        self.close_tile.setFocus()
        self.finish_layout()

    def restyle(self):
        super().restyle()
        from ..design.theme_manager import theme_definition, theme_key
        self.setStyleSheet(self.styleSheet() + build_voice_match_qss('QDialog#' + self.objectName(), theme_definition(theme_key())))

    def finish_layout(self):
        scroll = getattr(self, 'scroll', None)
        if scroll is not None:
            from ..app.ui_zoom import px
            self.remeasure()
            margins = self.body.contentsMargins()
            width = min(px(self.WIDTH), self.room_on_screen()) - margins.left() - margins.right()
            layout = self._list.layout()
            height = layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height()
            scroll.setFixedHeight(min(height + 2, px(self.LIST_HEIGHT)))
        super().finish_layout()

    def _row(self, row, listen):
        frame = QFrame()
        frame.setObjectName('voiceRow')
        column = QVBoxLayout(frame)
        column.setContentsMargins(14, 10, 14, 10)
        column.setSpacing(6)
        tick = QCheckBox(in_words(row['similarity']))
        tick.setObjectName('voiceTick')
        tick.setAccessibleName(' · '.join(person['name'] for person in row['people']) + '：' + tick.text())
        tick.setChecked(row['similarity'] is not None and row['similarity'] >= VERY_SIMILAR)
        tick.toggled.connect(self._refresh)
        column.addWidget(tick)
        self.ticks.append(tick)
        for person in row['people']:
            line = QHBoxLayout()
            line.setSpacing(9)
            play = QToolButton()
            play.setObjectName('voicePlay')
            play.setFixedSize(30, 30)
            play.setIconSize(QSize(12, 12))
            play.setIcon(themed_icon('fa5s.play', 'accent'))
            play.setCursor(Qt.CursorShape.PointingHandCursor)
            play.setToolTip(tr('试听 {name}', name=person['name']))
            play.setAccessibleName(play.toolTip())
            play.clicked.connect(lambda _=False, label=person['label']: listen(label))
            self.players[person['label']] = play
            line.addWidget(play)
            dot = QFrame()
            dot.setFixedSize(10, 10)
            dot.setStyleSheet(f"background: {person['color']}; border: 0; border-radius: 5px;")
            line.addWidget(dot)
            line.addWidget(self.label(person['name'], 'voiceName'))
            line.addWidget(self.label(person['meta'], 'voiceMeta'))
            line.addStretch(1)
            column.addLayout(line)
        return frame

    def chosen(self):
        return [row['group'] for row, tick in zip(self.rows, self.ticks) if tick.isChecked()]

    def _refresh(self, *_args):
        for tick in self.ticks:
            frame = tick.parentWidget()
            frame.setProperty('chosen', tick.isChecked())
            frame.style().unpolish(frame)
            frame.style().polish(frame)
        if self.merge_tile is not None:
            count = len(self.chosen())
            self.merge_tile.setEnabled(bool(count))
            self.merge_tile.title.setText(tr('合并选中的 {count} 组', count=count) if count else tr('先勾选要合并的'))

    def _merge(self):
        chosen = self.chosen()
        if chosen:
            self.accept()
            self.merge_chosen.emit(chosen)

    def _again(self):
        self.reject()
        self.compare_again.emit()


__all__ = ['VoiceMatchDialog', 'build_voice_match_qss', 'in_words']
