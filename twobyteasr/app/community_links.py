# SPDX-License-Identifier: GPL-3.0-only
"""「加入群聊」: where to find 兔白 and everyone else who uses the app.

2026-12-03 (user): 设置、支持我、说明 and 回报问题 each open one 「加入群聊」 window on the
paper of 「支持我！」 (``support_letter``), listing the QQ group, Discord, Bilibili, YouTube,
GitHub and GitCode. The group number is copied; every link opens in the default browser and
can be copied too; 「复制全部」 copies the whole list. Nothing is sent anywhere. That version was
built in a source tree that was cleaned up before it reached the daily; 2026-12-10 brought it
back onto the current windows.

2026-12-10 (user): 「下版本也默認會先彈出加入群的通知，我打算讓所有人都加入群幫我優化」.
``offer_community_once`` opens the window by itself the first time a version starts (or on
the very first run), before the first-run chooser and the tutorial, once per version. Its
「不再自动弹出」 box turns that off. The record is two fields of the first-run state
(``onboarding/state``): ``community_version``, the version it last opened by itself for, and
``community_auto``, False once the box was ticked.

The group number and the links are defined here and only here. RELEASING.md carries the same
list for the release notes; tests/test_community_links.py compares the two.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from ..design.presentation import button_role
from ..i18n import bind_text, current_language, tr, translate
from .rounded_window import SHADOW
from .support_letter import HighlightNote, LetterDialog, letter_colors, letter_qss
from .ui_zoom import px, set_sheet


@dataclass(frozen=True)
class CommunityChannel:
    key: str
    name: str             # brand names stay; QQ 群 and B 站 have translations
    caption: str          # translated
    value: str            # shown and copied: the group number or the link
    url: str = ''         # opened in the browser; empty: copy only
    icon: str = ''
    color: str = '#888888'
    dark_color: str = ''  # where the brand colour vanishes on a dark sheet


QQ_GROUP = '1124254900'
COMMUNITY_CHANNELS = (
    CommunityChannel('qq', 'QQ 群', '国内交流，提问、反馈和闲聊', QQ_GROUP, '', 'fa5b.qq', '#12b7f5'),
    CommunityChannel('discord', 'Discord', '海外交流，也欢迎中文', 'https://discord.gg/CkfEB5sTRF',
                     'https://discord.gg/CkfEB5sTRF', 'fa5b.discord', '#5865f2'),
    CommunityChannel('bilibili', 'B 站', '教程、更新演示和动态', 'https://space.bilibili.com/3546811079854617',
                     'https://space.bilibili.com/3546811079854617', 'ri.bilibili-fill', '#fb7299'),
    CommunityChannel('youtube', 'YouTube', '教程与更新视频', 'https://www.youtube.com/@2byte314',
                     'https://www.youtube.com/@2byte314', 'fa5b.youtube', '#ff0033'),
    CommunityChannel('github', 'GitHub', '源码、Issues 和正式版下载', 'https://github.com/NOTBAD314/2ByteASR',
                     'https://github.com/NOTBAD314/2ByteASR', 'fa5b.github', '#2f363d', '#6e7781'),
    CommunityChannel('gitcode', 'GitCode', '国内镜像，下载更快', 'https://gitcode.com/Notbad314/2ByteASR',
                     'https://gitcode.com/Notbad314/2ByteASR', 'fa5b.git-alt', '#c71d23'),
)
# Why join, in three short lines (2026-12-10: the user wants everyone in the group to help).
PERKS = (
    ('fa5s.rocket', '第一时间知道新版', '#f08aa8'),
    ('fa5s.comment-dots', '遇到问题直接找我', '#4f9bd9'),
    ('fa5s.magic', '一起优化下一版', '#a07cc8'),
)
COPIED_MS = 1600
WIDTH = 680

# The automatic opening (first start of a version).
AUTO_VERSION_KEY = 'community_version'
AUTO_ENABLED_KEY = 'community_auto'
SUPPRESS_ENV = 'TWOBYTEASR_SKIP_COMMUNITY_POPUP'
READY_RETRY_MS = 500
READY_TRIES = 120          # wait up to a minute for the window to be shown and free
FOLLOW_MS = 350            # the next first-run window opens after this one has gone


def community_text(language: str | None = None) -> str:
    """Every channel as one line of plain text (「复制全部」)."""
    language = current_language() if language is None else language
    colon = '：' if language in ('zh', 'zh-Hant', 'ja') else ': '
    return '\n'.join(f'{translate(channel.name, language)}{colon}{channel.value}' for channel in COMMUNITY_CHANNELS)


def _is_light(t=None) -> bool:
    if t is None:
        from ..design.theme_manager import theme_definition, theme_key
        t = theme_definition(theme_key())
    return bool(t.is_light)


def community_qss(t=None) -> str:
    from ..design.ui_theme import blend_hex
    c = letter_colors(t)
    card = blend_hex(c['paper'], c['rule'], 0.28)
    return f"""
QFrame#communityRow {{ background: {card}; border: 1px solid {blend_hex(card, c['rule'], 0.6)};
    border-radius: 14px; }}
QLabel#communityName {{ font-size: 14.5px; font-weight: 800; color: {c['title']}; background: transparent; }}
QLabel#communityCaption {{ font-size: 12px; color: {c['muted']}; background: transparent; }}
QLabel#communityValue {{ font-size: 12.5px; color: {c['ink']}; background: transparent; }}
QFrame#communityPerk {{ background: transparent; border: 0; }}
QLabel#communityPerkText {{ font-size: 13.5px; font-weight: 800; color: {c['title']}; background: transparent; }}
QCheckBox#communityAutoBox {{ font-size: 12.5px; color: {c['muted']}; background: transparent; }}
"""


class _Badge(QWidget):
    """A round brand-coloured badge with the channel's white glyph."""

    def __init__(self, icon: str, color: str, parent=None, *, dark_color: str = '', side: int = 38):
        super().__init__(parent)
        self._icon = icon
        self._color = color
        self._dark_color = dark_color or color
        self._side = side
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def sizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(self._side), px(self._side))

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return self.sizeHint()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        from ..design.themed_icons import cached_icon_pixmap
        side = min(self.width(), self.height())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._color if _is_light() else self._dark_color))
        circle = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        painter.drawEllipse(circle)
        glyph = max(10, round(side * 0.5))
        if self._icon:
            pixmap = cached_icon_pixmap(self._icon, '#ffffff', QSize(glyph, glyph),
                                        device_pixel_ratio=self.devicePixelRatioF())
            painter.drawPixmap(round(circle.center().x() - glyph / 2), round(circle.center().y() - glyph / 2), pixmap)
        painter.end()


class _ValueLabel(QLabel):
    """The number or link; a narrow row (long translations) shortens it in the middle, never cuts it off."""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName('communityValue')
        self.setProperty('i18nUserText', True)
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(80), super().minimumSizeHint().height())

    def elided(self) -> str:
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, max(1, self.width()))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.elided())
        painter.end()


class CommunityRow(QFrame):
    """One channel: badge, name, caption, the number or link, and its buttons."""

    def __init__(self, channel: CommunityChannel, dialog: 'CommunityDialog', parent=None):
        super().__init__(parent)
        self.channel = channel
        self.setObjectName('communityRow')
        self.setProperty('channel', channel.key)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 9, 12, 9)
        row.setSpacing(12)
        self.badge = _Badge(channel.icon, channel.color, self, dark_color=channel.dark_color)
        row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.name = QLabel(self)
        self.name.setObjectName('communityName')
        bind_text(self.name, channel.name)
        head.addWidget(self.name, 0, Qt.AlignmentFlag.AlignBaseline)
        self.caption = QLabel(self)
        self.caption.setObjectName('communityCaption')
        self.caption.setWordWrap(True)  # a long translation wraps instead of being cut off
        bind_text(self.caption, channel.caption)
        head.addWidget(self.caption, 1, Qt.AlignmentFlag.AlignBaseline)
        words.addLayout(head)
        self.value = _ValueLabel(channel.value, self)
        words.addWidget(self.value)
        row.addLayout(words, 1)
        self.copy_button = dialog.small_button('复制链接' if channel.url else '复制群号', 'secondary')
        self.copy_button.setObjectName(f'communityCopy_{channel.key}')
        self.copy_button.clicked.connect(lambda _checked=False: dialog.copy_value(self))
        row.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.open_button = None
        if channel.url:
            self.open_button = dialog.small_button('打开', 'primary')
            self.open_button.setObjectName(f'communityOpen_{channel.key}')
            bind_text(self.open_button, '在默认浏览器中打开：{url}', property='toolTip', url=channel.url)
            self.open_button.clicked.connect(lambda _checked=False: dialog.open_channel(channel))
            row.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignVCenter)


class _Perk(QFrame):
    """One reason to join: a small coloured badge and a short line."""

    def __init__(self, icon: str, text: str, color: str, parent=None):
        super().__init__(parent)
        self.setObjectName('communityPerk')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.badge = _Badge(icon, color, self, side=28)
        row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.label = QLabel(self)
        self.label.setObjectName('communityPerkText')
        self.label.setWordWrap(True)
        bind_text(self.label, text)
        row.addWidget(self.label, 1, Qt.AlignmentFlag.AlignVCenter)


class CommunityDialog(LetterDialog):
    """「加入群聊」 on the same paper as 「支持我！」.

    ``auto`` (2026-12-10): opened by itself at the first start of a version; only then the
    footer shows 「不再自动弹出」.
    """

    def __init__(self, parent, *, auto: bool = False):
        super().__init__(parent, '加入群聊', '来自兔白的邀请')
        self.setObjectName('communityDialog')
        # Wider than the support letter: each row carries a link and two buttons.
        self.resize(WIDTH + 2 * SHADOW, self.height())
        body = self.surface.body_layout
        self.note = HighlightNote()
        bind_text(self.note, '想让兔白字幕更好用？来群里和我一起优化吧！')
        body.addWidget(self.note)
        body.addSpacing(12)
        self.perks = QWidget(self.surface)
        self.perks.setObjectName('communityPerks')
        perks = QHBoxLayout(self.perks)
        perks.setContentsMargins(4, 0, 4, 0)
        perks.setSpacing(14)
        self.perk_items = []
        for icon, text, color in PERKS:
            perk = _Perk(icon, text, color, self.perks)
            perks.addWidget(perk, 1)
            self.perk_items.append(perk)
        body.addWidget(self.perks)
        body.addSpacing(14)
        self.list = QWidget(self.surface)
        self.list.setObjectName('communityList')
        rows = QVBoxLayout(self.list)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        self.rows = {}
        for channel in COMMUNITY_CHANNELS:
            item = CommunityRow(channel, self, self.list)
            rows.addWidget(item)
            self.rows[channel.key] = item
        body.addWidget(self.list)
        self.auto_box = QCheckBox()
        self.auto_box.setObjectName('communityAutoBox')
        bind_text(self.auto_box, '不再自动弹出')
        bind_text(self.auto_box, '新版本第一次打开时不再自动显示；「说明」菜单里随时能打开「加入群聊」。',
                  property='toolTip')
        self.copy_all_button = self.small_button('复制全部', 'ghost')
        self.copy_all_button.setObjectName('communityCopyAll')
        self.copy_all_button.clicked.connect(self._copy_all)
        self.close_button = self.small_button('关闭', 'secondary')
        self.close_button.setObjectName('communityClose')
        self.close_button.clicked.connect(self.reject)
        footer = self.surface.footer_layout
        footer.addWidget(self.auto_box, 0, Qt.AlignmentFlag.AlignVCenter)
        footer.addStretch(1)
        footer.addWidget(self.copy_all_button)
        footer.addWidget(self.close_button)
        footer.addStretch(1)
        self.close_button.setDefault(True)
        self._restore = {}
        self._apply_community_theme()
        self.set_auto_mode(auto)
        self.close_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_auto_mode(self, on: bool):
        self.auto = bool(on)
        self.auto_box.setVisible(self.auto)
        if not self.auto:
            self.auto_box.setChecked(False)

    def small_button(self, text: str, role: str) -> QPushButton:
        button = button_role(QPushButton(), role, size='compact')
        bind_text(button, text)
        # Enter activates only the explicit default (关闭), never a focused channel.
        button.setAutoDefault(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _apply_community_theme(self):
        # One sheet on the sheet of paper: the letter's own rules plus the rows, perks and box.
        set_sheet(self.surface, letter_qss() + community_qss())
        self.surface.update()

    def refresh_theme_palette(self):
        super().refresh_theme_palette()
        self._apply_community_theme()

    def _copied(self, button: QPushButton, text: str):
        QApplication.clipboard().setText(text)
        source = getattr(button, '_i18n_bindings', {}).get('text', (button.text(), None))[0]
        self._restore.setdefault(button, source)
        bind_text(button, '已复制 ✓')
        timer = getattr(button, '_community_timer', None)
        if timer is None:
            timer = QTimer(button)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda b=button: bind_text(b, self._restore.pop(b, '复制')))
            button._community_timer = timer
        timer.start(COPIED_MS)

    def copy_value(self, row: CommunityRow):
        self._copied(row.copy_button, row.channel.value)

    def _copy_all(self):
        self._copied(self.copy_all_button, community_text())

    def open_channel(self, channel: CommunityChannel):
        try:
            opened = QDesktopServices.openUrl(QUrl(channel.url))
        except Exception:
            opened = False
        if not opened:
            QMessageBox.warning(self, tr('无法打开浏览器'),
                                tr('未能打开浏览器。请手动访问：\n{url}', url=channel.url))


def open_community_dialog(parent, *, auto: bool = False):
    """Show 「加入群聊」 for ``parent``'s window; raise it when it is already open.

    One window per top-level window, kept (hidden) after closing and shown again on the next
    click: no delete-on-close, so no Python override runs while Qt destroys it (2026-12-03).
    Opened from a modal window (settings, the update offer) it is that window's child, so it
    takes input. ``auto`` opens it window-modal with the 「不再自动弹出」 box.
    """
    from shiboken6 import isValid
    holder = parent.window() if isinstance(parent, QWidget) else None
    dialog = holder.__dict__.get('_community_dialog') if holder is not None else None
    if dialog is None or not isValid(dialog):
        dialog = CommunityDialog(parent)
        if holder is not None:
            holder._community_dialog = dialog
    if not dialog.isVisible():
        dialog.set_auto_mode(auto)
        dialog.setWindowModality(Qt.WindowModality.WindowModal if auto else Qt.WindowModality.NonModal)
        dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


# ----------------------------------------------------------- the first start of a version

def auto_popup_suppressed() -> bool:
    """Automated runs keep their historic first screen (as the first-run chooser does)."""
    if os.environ.get(SUPPRESS_ENV, '').strip().lower() in ('1', 'true', 'yes'):
        return True
    if os.environ.get('TWOBYTEASR_SKIP_FIRST_RUN_WIZARD') == '1':
        return True
    if any(os.environ.get(name) for name in ('TWOBYTEASR_ACCEPTANCE_DIR', 'PYTEST_CURRENT_TEST')):
        return True
    return any(os.environ.get(name) == '1'
               for name in ('TWOBYTEASR_STARTUP_OPEN_STUDIO', 'TWOBYTEASR_STARTUP_EXIT_AFTER_INTERACTIVE'))


def auto_popup_due(state: dict, version: str) -> bool:
    """Not turned off, and not yet opened by itself for this version (a first run has no record)."""
    state = state if isinstance(state, dict) else {}
    return state.get(AUTO_ENABLED_KEY, True) is not False and str(state.get(AUTO_VERSION_KEY) or '') != str(version)


def _window_ready(window) -> bool:
    """Shown, painted once (the main window says so) and not covered by a modal window.

    The app's dimmed-backdrop dialogs (settings, update offer, quick chooser: SpringDialog) run
    their own loop with Qt modality off, so ``activeModalWidget()`` misses them; they list
    themselves in ``_spring_visible_dialogs`` while shown."""
    if not window.isVisible() or window.isMinimized():
        return False
    painted = window.__dict__.get('_startup_has_painted', not hasattr(type(window), '_after_startup_interactive'))
    if not painted or QApplication.activeModalWidget() is not None:
        return False
    from shiboken6 import isValid
    shown = getattr(QApplication.instance(), '_spring_visible_dialogs', None) or ()
    return not any(isValid(dialog) and dialog.isVisible() for dialog in shown)


def offer_community_once(window, then=None, _tries: int = 0):
    """Open 「加入群聊」 by itself at the first start of a version; ``then`` runs once it is closed.

    ``then`` (the first-run chooser and tutorial) runs at once when there is nothing to show,
    so the two never stack. Returns the dialog when it opened.
    """
    def proceed():
        if then is not None:
            then()

    try:
        if auto_popup_suppressed():
            proceed()
            return None
        from . import onboarding
        from .updater import current_version
        version = current_version()
        if not auto_popup_due(onboarding.ensure_state(), version):
            proceed()
            return None
    except Exception as exc:  # noqa: BLE001 - never in the way of the app starting
        print(f'[community] not offered: {type(exc).__name__}: {exc}')
        proceed()
        return None
    if not _window_ready(window):
        if _tries < READY_TRIES:
            QTimer.singleShot(READY_RETRY_MS, window, lambda: offer_community_once(window, then, _tries + 1))
        else:
            proceed()  # not marked: the next start offers it again
        return None
    onboarding.save_state(dict(onboarding.load_state(), **{AUTO_VERSION_KEY: version}))
    dialog = open_community_dialog(window, auto=True)

    def finished(_result=0):
        try:
            dialog.finished.disconnect(finished)
        except (RuntimeError, TypeError):
            pass
        if dialog.auto_box.isChecked():
            onboarding.save_state(dict(onboarding.load_state(), **{AUTO_ENABLED_KEY: False}))
        QTimer.singleShot(FOLLOW_MS, window, proceed)

    dialog.finished.connect(finished)
    return dialog


__all__ = ['COMMUNITY_CHANNELS', 'QQ_GROUP', 'CommunityDialog', 'auto_popup_due', 'community_text',
           'offer_community_once', 'open_community_dialog']
