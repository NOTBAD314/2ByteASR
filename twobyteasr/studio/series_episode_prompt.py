"""「这像是『<方案名>』的新一集」 at the top of the subtitle list (2026-12-10, series folder draft 2).

Opening a project that is not bound to a scheme, the guess in ``projects/series_guess.py`` may find
the saved scheme it continues (same video folder as an earlier episode, the scheme's name in the
title, or the same title with another episode number). One line then asks whether to apply that
scheme's term library, names and subtitle style: 「套用」 binds and applies it once, 「不是」 stops
asking for this project. 「提醒我套用」 (settings, ``studio_preferences.series_episode_prompt``, on by
default) turns the question off everywhere.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..design.soft_qss import soft_tokens
from ..design.theme_manager import theme_key
from ..design.typography import TITLE_FONT_STACK, UI_FONT_STACK
from ..design.ui_theme import blend_hex, theme_definition
from ..i18n import tr


class EpisodePromptBar(QFrame):
    """The one-line question; ``offer(guess)`` fills it, the buttons call back into the flow."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.guess = None
        self.setObjectName('seriesEpisodePrompt')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(9)
        self.face = QLabel()
        self.face.setObjectName('seriesPromptFace')
        self.face.setFixedSize(34, 34)
        row.addWidget(self.face, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(1)
        self.title = QLabel()
        self.title.setObjectName('seriesPromptTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.detail = QLabel(tr('要套用它的术语库、人名和字幕样式吗？'))
        self.detail.setObjectName('seriesPromptDetail')
        self.detail.setWordWrap(True)
        text.addWidget(self.title)
        text.addWidget(self.detail)
        row.addLayout(text, 1)
        self.apply_button = QPushButton(tr('套用'))
        self.apply_button.setObjectName('seriesPromptApply')
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_button.clicked.connect(self._apply)
        row.addWidget(self.apply_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.no_button = QPushButton(tr('不是'))
        self.no_button.setObjectName('seriesPromptNo')
        self.no_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.no_button.setToolTip(tr('这个工程不再问；以后不想被问，在「专名与方案」的「换」里关掉提醒'))
        self.no_button.clicked.connect(self._decline)
        row.addWidget(self.no_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.refresh_theme()
        self.hide()

    def offer(self, guess) -> None:
        self.guess = guess
        if guess is None:
            self.hide()
            return
        self.title.setText(str(tr('这像是「{name}」的新一集', name=guess.name)))
        reason = {'folder': tr('和之前用这个方案的视频在同一个文件夹'), 'name': tr('标题里有方案的名字'),
                  'title': tr('标题和之前用这个方案的一集只差集数')}.get(guess.reason, '')
        self.title.setToolTip(str(reason))
        self._paint_face()
        self.show()

    def _apply(self) -> None:
        from .series_folder_flow import use_scheme
        if self.guess is not None:
            use_scheme(self.page, self.guess.series_id)
        self.hide()

    def _decline(self) -> None:
        from .series_folder_flow import decline_episode_prompt
        if self.guess is not None:
            decline_episode_prompt(self.page, self.guess.series_id)
        self.hide()

    def _paint_face(self) -> None:
        try:
            from ..design.bunny_mascot import bunny_face_pixmap
            self.face.setPixmap(bunny_face_pixmap(34, self.devicePixelRatioF()))
        except Exception:  # noqa: BLE001 - no picture: the words alone
            self.face.clear()

    def refresh_theme(self) -> None:
        t = theme_definition(theme_key())
        k = soft_tokens(t)
        bg = blend_hex(t.surface, t.accent, 0.13 if t.is_light else 0.20)
        edge = blend_hex(t.border, t.accent, 0.45)
        self.setStyleSheet(f"""
            QFrame#seriesEpisodePrompt {{ background: {bg}; border: 1px solid {edge}; border-radius: 14px; }}
            QFrame#seriesEpisodePrompt QLabel {{ background: transparent; color: {t.text}; font-family: {UI_FONT_STACK}; }}
            QLabel#seriesPromptTitle {{ font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 800; }}
            QLabel#seriesPromptDetail {{ color: {t.text_secondary}; font-size: 11px; }}
            QPushButton#seriesPromptApply {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 9px;
                min-height: 28px; padding: 0 12px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 800; }}
            QPushButton#seriesPromptApply:hover {{ background: {t.accent_hover}; }}
            QPushButton#seriesPromptNo {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 9px;
                min-height: 28px; padding: 0 9px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 800; }}
            QPushButton#seriesPromptNo:hover {{ background: {k.fill}; color: {t.text}; }}
        """)

    refresh_theme_palette = refresh_theme  # the theme manager calls this when the theme changes


def prompt_bar(page, *, create: bool = True):
    """The page's bar, placed above the subtitle list's filters (made on first use)."""
    bar = getattr(page, 'series_episode_prompt', None)
    if bar is not None or not create:
        return bar
    anchor = getattr(page, 'cue_filter_track', None)
    holder = anchor.parentWidget() if anchor is not None else None
    layout = holder.layout() if holder is not None else None
    if layout is None or layout.indexOf(anchor) < 0:
        return None
    bar = EpisodePromptBar(page, holder)
    layout.insertWidget(layout.indexOf(anchor), bar)
    page.series_episode_prompt = bar
    return bar


def show_prompt(page, guess) -> None:
    """Offer ``guess`` (a ``SeriesGuess``) or hide the bar (None)."""
    bar = prompt_bar(page, create=guess is not None)
    if bar is not None:
        bar.offer(guess)


__all__ = ['EpisodePromptBar', 'prompt_bar', 'show_prompt']
