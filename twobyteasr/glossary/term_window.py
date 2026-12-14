"""这次用哪些词库: which libraries proofread and translate, and what they do to these captions.

2026-12-12, the user picked from three drafts: 「以版本一為主，加上版本三」. Left, one line per library
with its two switches and the names these captions really use; right, the captions with those names
marked and the names that still lack a translation, each added to a library with one press. No Windows
title bar, and no second window for names that two libraries translate differently.
"""
from __future__ import annotations

import html
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget)

from ..design.soft_widgets import WrapLayout
from ..design.typography import emphasized
from ..design.ui_widgets import SwitchControl
from ..i18n import tr, user_text
from . import term_usage
from .translation_terms import match_text, normalize
from .translation_terms_import import own_policy, settle_direction_libraries

LINES_SHOWN = 300
PAIRS_SHOWN = 8
CLASHES_SHOWN = 4
ANNOTATION = QTextFormat.Property.UserProperty + 1      # times and small translations are not caption text
WORD = QTextFormat.Property.UserProperty + 2            # a marked name, as the caption writes it


@emphasized
def build_term_window_qss(t) -> str:
    return f"""
QDialog#termWindow {{ background: transparent; color: {t.text}; }}
QFrame#termCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 26px; }}
QFrame#termHeader {{ border: 0; border-top-left-radius: 25px; border-top-right-radius: 25px;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {t.accent_soft}, stop:1 {t.surface}); }}
QDialog#termWindow QLabel {{ background: transparent; color: {t.text}; font-size: 14px; }}
QDialog#termWindow QLabel#termBadge {{ background: {t.accent}; border-radius: 12px; }}
QDialog#termWindow QLabel#termTitle {{ font-size: 20px; font-weight: 800; }}
QDialog#termWindow QLabel#termDirection {{ background: {t.surface_elevated}; border-radius: 15px; padding: 5px 14px;
    font-size: 13px; font-weight: 700; }}
QDialog#termWindow QLabel[tone="muted"] {{ color: {t.text_muted}; font-size: 13px; }}
QDialog#termWindow QLabel[tone="second"] {{ color: {t.text_secondary}; font-size: 13px; }}
QDialog#termWindow QLabel[tone="missing"] {{ color: {t.danger}; font-size: 13px; }}
QDialog#termWindow QLabel[tone="done"] {{ color: {t.success}; font-size: 13px; font-weight: 700; }}
QDialog#termWindow QLabel#termLibraryName {{ font-size: 17px; font-weight: 800; }}
QDialog#termWindow QLabel#termSection {{ font-size: 15px; font-weight: 800; }}
QDialog#termWindow QLabel#termWord {{ font-size: 16px; font-weight: 700; }}
QDialog#termWindow QLabel#termPair {{ font-size: 15px; }}
QFrame#termRule {{ background: {t.border}; border: 0; max-height: 1px; min-height: 1px; }}
QScrollArea#termScroll, QWidget#termScrollBody {{ background: transparent; border: 0; }}
QWidget#termCaptions {{ background: {t.panel}; }}
QTextEdit#termLines {{ background: transparent; color: {t.text}; border: 0; font-size: 15px;
    selection-background-color: {t.accent}; selection-color: {t.text_on_accent}; }}
QFrame#termClash, QFrame#olderLibraries {{ background: {t.warning_soft}; border: 0; border-radius: 16px; }}
QPushButton#termPill {{ background: {t.surface_elevated}; color: {t.text}; border: 0; border-radius: 16px;
    min-height: 32px; min-width: 0; padding: 0 14px; font-size: 13px; font-weight: 700; }}
QPushButton#termPill:hover {{ background: {t.selected}; }}
QPushButton#termPill:disabled {{ color: {t.disabled}; }}
QFrame#termClash QPushButton#termPill, QFrame#olderLibraries QPushButton#termPill {{ background: {t.surface}; }}
QFrame#termClash QPushButton#termPill:checked {{ background: {t.warning}; color: {t.surface}; }}
QPushButton#termOutline {{ background: transparent; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 16px; min-height: 30px; min-width: 0; padding: 0 14px; font-size: 13px; font-weight: 700; }}
QPushButton#termOutline:hover {{ border-color: {t.accent}; }}
QPushButton#termLink {{ background: transparent; color: {t.accent_text}; border: 0; padding: 0 2px; min-height: 22px;
    min-width: 0; font-size: 13px; font-weight: 700; }}
QPushButton#termLink:hover {{ text-decoration: underline; }}
QPushButton#termClose, QPushButton#termSkip {{ background: transparent; border: 0; color: {t.text_secondary};
    padding: 0; min-height: 0; min-width: 0; }}
QPushButton#termClose {{ font-size: 20px; border-radius: 17px; }}
QPushButton#termSkip {{ font-size: 16px; border-radius: 13px; color: {t.text_muted}; }}
QPushButton#termClose:hover, QPushButton#termSkip:hover {{ background: {t.selected}; color: {t.text}; }}
QPushButton#termCancel {{ background: transparent; border: 0; color: {t.text_secondary}; border-radius: 20px;
    padding: 0 16px; min-height: 40px; min-width: 0; font-size: 14px; font-weight: 600; }}
QPushButton#termCancel:hover {{ background: {t.selected}; color: {t.text}; }}
QPushButton#termUse {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 22px;
    min-height: 44px; min-width: 0; padding: 0 28px; font-size: 15px; font-weight: 800; }}
QPushButton#termUse:hover {{ background: {t.accent_hover}; }}
QPushButton#termUse:pressed {{ background: {t.accent_pressed}; }}
QDialog#termWindow QLineEdit {{ background: {t.input_surface}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 12px; padding: 0 11px; min-height: 32px; font-size: 14px; }}
QDialog#termWindow QLineEdit:focus {{ border-color: {t.accent}; }}
QDialog#termWindow QComboBox {{ background: {t.surface_elevated}; color: {t.text}; border: 0; border-radius: 15px;
    padding: 0 12px; min-height: 30px; font-size: 13px; font-weight: 700; }}
QFrame#termFooter {{ background: transparent; border: 0; border-top: 1px solid {t.border}; }}
"""


def _label(text='', *, name='', tone='', wrap=False):
    label = user_text(QLabel(str(text)))        # the words were translated when they were put together
    if name: label.setObjectName(name)
    if tone: label.setProperty('tone', tone)
    label.setWordWrap(wrap)
    return label


def _button(text, name, clicked):
    button = user_text(QPushButton(str(text))); button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)                # Enter in a name field adds the name; it never closes the window
    button.clicked.connect(lambda _checked=False: clicked())
    return button


def _rule():
    line = QFrame(); line.setObjectName('termRule')
    return line


def _clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide(); item.widget().deleteLater()


class _Column(QWidget):
    """The inside of a scroll area: rows whose words wrap need their real height, or they are squeezed."""
    def event(self, event):
        done = super().event(event)
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize) and self.layout() is not None:
            layout = self.layout()
            self.setMinimumHeight(layout.totalHeightForWidth(self.width()) if layout.hasHeightForWidth()
                                  else layout.totalSizeHint().height())
        return done


def _scroller(body):
    area = QScrollArea(); area.setObjectName('termScroll'); area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True); area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body.setObjectName('termScrollBody'); area.viewport().setObjectName('termScrollBody')
    area.setWidget(body)
    return area


class OlderLibrariesNotice(QFrame):
    """One strip for the one-direction libraries a project may still carry.

    2026-12-12 (user: 之前的譯文庫沒刪掉): they are no longer edited. The words were typed by hand,
    so they leave only by a choice, and only once the window is confirmed.
    """
    def __init__(self, libraries, active, parent=None):
        super().__init__(parent)
        self.choice, self.active = '', active
        self.names = '、'.join(lib['name'] for lib in libraries)
        self.count = sum(len(lib['terms']) for lib in libraries)
        self.setObjectName('olderLibraries')
        layout = QVBoxLayout(self); layout.setContentsMargins(16, 12, 16, 12); layout.setSpacing(10)
        self.text = _label(wrap=True); self.text.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.text)
        row = QHBoxLayout(); row.setSpacing(8); layout.addLayout(row)
        self.move_button = _button(tr('并进多语言词库'), 'termPill', lambda: self.choose('move'))
        self.drop_button = _button(tr('删除'), 'termPill', lambda: self.choose('drop'))
        self.undo_button = _button(tr('撤销'), 'termPill', lambda: self.choose(''))
        for button in (self.move_button, self.drop_button, self.undo_button): row.addWidget(button)
        row.addStretch(1)
        self.choose('')

    def choose(self, choice):
        self.choice = choice
        text = {'move': '按「就用这些」后，旧译文词库「{names}」的 {count} 条词会并进多语言词库。',
                'drop': '按「就用这些」后，旧译文词库「{names}」的 {count} 条词会删掉，以后识别的字幕也不再带上。'}.get(
            choice, '旧译文词库「{names}」还在，共 {count} 条词，翻译时仍在使用。' if self.active else
                    '旧译文词库「{names}」还在，共 {count} 条词，翻译时没有使用。')
        self.text.setText(tr(text, names=self.names, count=self.count))
        self.move_button.setVisible(not choice); self.drop_button.setVisible(not choice)
        self.undo_button.setVisible(bool(choice))


class LibraryRow(QWidget):
    """One library: its name, what it can do here, the names in these captions, and its two switches."""

    def __init__(self, window, row, *, source_on, translate_on):
        super().__init__()
        from .multilingual_terms import library_entry
        self.window_, self.id, self.name = window, str(row['id']), str(row['name'])
        key = library_entry(window.legacy, self.id, window.legacy._learned_term_payload_view())[0]
        self.stored = 'concept-library:' + key if key else ''       # how a project names it as the preferred one
        self.library, self.expanded = None, False
        grid = QGridLayout(self); grid.setContentsMargins(24, 13, 18, 14)
        grid.setHorizontalSpacing(0); grid.setVerticalSpacing(5); grid.setColumnStretch(0, 1)
        head = QHBoxLayout(); head.setSpacing(10); grid.addLayout(head, 0, 0)
        head.addWidget(_label(self.name, name='termLibraryName'))
        self.state = _label(tone='second'); head.addWidget(self.state, 1)
        self.pairs = QWidget(); self.pairs_layout = WrapLayout(self.pairs, spacing=6, fill=False)
        grid.addWidget(self.pairs, 1, 0, 1, 3); self.pairs.hide()
        missing = QHBoxLayout(); missing.setSpacing(8); grid.addLayout(missing, 2, 0, 1, 3)
        self.missing = _label(tone='missing'); self.missing.setMinimumWidth(1); missing.addWidget(self.missing); self.missing.hide()
        self.fill = _button(tr('现在补上'), 'termLink', lambda: window.show_name(self.missing_words()))
        missing.addWidget(self.fill); missing.addStretch(1); self.fill.hide()
        self.source, self.translate = SwitchControl(''), SwitchControl('')
        for column, switch, on, title in ((1, self.source, source_on, '校对原文'), (2, self.translate, translate_on, '翻译译名')):
            switch.setFixedSize(50, 28); switch.setChecked(on); switch.setAccessibleName(f'{self.name} {tr(title)}')
            if column == 1 and window.source_ids is None: continue
            holder = QWidget(); holder.setFixedWidth(84)
            box = QHBoxLayout(holder); box.setContentsMargins(0, 0, 0, 0); box.addWidget(switch, 0, Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(holder, 0, column, 1, 1, Qt.AlignmentFlag.AlignTop)
            switch.toggled.connect(window.switches_changed)

    def used(self):
        return bool(self.library is not None and self.library.words)

    def missing_words(self):
        return [word for word in self.library.words if not word.target] if self.library is not None else []

    def show_library(self, *, captions):
        library = self.library
        words = [word for word in library.words if word.target]
        self.state.setText(tr('能用 {count} 个，字幕里出现 {used} 个', count=library.usable, used=len(library.words)) if captions
                           else tr('能用 {count} 个', count=library.usable))
        _clear(self.pairs_layout)
        muted = self.window_.theme.text_muted
        for word in words if self.expanded else words[:PAIRS_SHOWN]:
            pair = _label(f'<span style="color:{muted}">{html.escape(word.source)}</span>&nbsp; '
                          f'<b>{html.escape(word.target)}</b>', name='termPair')
            pair.setContentsMargins(0, 0, 12, 0)
            pair.setTextFormat(Qt.TextFormat.RichText); pair.setToolTip(tr('出现 {count} 次', count=word.count))
            self.pairs_layout.addWidget(pair); pair.show()      # Qt shows it one turn later: a row measured now is too low
        if len(words) > PAIRS_SHOWN:
            self.pairs_layout.addWidget(_button(tr('收起') if self.expanded else tr('还有 {count} 个', count=len(words) - PAIRS_SHOWN),
                                                'termLink', lambda: QTimer.singleShot(0, self._expand)))
        self.pairs.setVisible(bool(words))
        missing = self.missing_words() if self.translate.isChecked() else []
        names = '、'.join(word.source for word in missing[:4]) + ('…' if len(missing) > 4 else '')
        self.missing.setText(tr('{count} 个还没有译名：{names}', count=len(missing), names=names))
        self.missing.setVisible(bool(missing)); self.fill.setVisible(bool(missing))

    def _expand(self):
        self.expanded = not self.expanded
        self.show_library(captions=True)


class NameRow(QWidget):
    """One name to add: where it came from, the translation to write, and the button that writes it."""

    def __init__(self, window, source, *, proposal='', note='', word=None):
        super().__init__()
        self.window_, self.source, self.word, self.undo = window, source, word, None
        self.picked = False                     # the user picked these characters; a rescan must not drop them
        row = QVBoxLayout(self); row.setContentsMargins(0, 8, 0, 9); row.setSpacing(6)
        head = QHBoxLayout(); head.setSpacing(9); row.addLayout(head)
        head.addWidget(_label(source, name='termWord'))
        self.note = _label(note, tone='muted'); head.addWidget(self.note, 1)
        self.skip = _button('×', 'termSkip', lambda: window.skip_name(self)); self.skip.setFixedSize(26, 26)
        self.skip.setToolTip(tr('这个不加')); self.skip.setAccessibleName(tr('这个不加')); head.addWidget(self.skip)
        self.form = QWidget(); row.addWidget(self.form)
        form = QHBoxLayout(self.form); form.setContentsMargins(0, 0, 0, 0); form.setSpacing(8)
        self.field = user_text(QLineEdit(proposal)); self.field.setPlaceholderText(window.target_hint)
        self.field.setAccessibleName(source); self.field.returnPressed.connect(self.add); form.addWidget(self.field, 1)
        changes = word is not None and bool(word.target)            # the name already has a translation
        self.button = _button(tr('保存') if changes else tr('加入'), 'termPill', self.add); form.addWidget(self.button)
        self.done = QWidget(); row.addWidget(self.done)
        done = QHBoxLayout(self.done); done.setContentsMargins(0, 0, 0, 0); done.setSpacing(8)
        self.result = _label(tone='done'); done.addWidget(self.result)
        done.addWidget(_button(tr('撤销'), 'termLink', self.take_back)); done.addStretch(1); self.done.hide()
        self.field.textChanged.connect(lambda text: self.button.setEnabled(bool(text.strip())))
        self.button.setEnabled(bool(proposal.strip()))

    def add(self):
        if self.undo is None and self.field.text().strip():
            self.window_.add_name(self)

    def finished(self, library, undo):
        self.undo = undo
        self.result.setText(tr('{name}，已写进「{library}」', name=self.field.text().strip(), library=library))
        self.form.hide(); self.skip.hide(); self.done.show()

    def take_back(self):
        if self.window_.take_back(self):
            self.done.hide(); self.form.show(); self.skip.show()


class _Signals(QObject):
    scanned = Signal(int, object)
    suggested = Signal(int, object)


class TermWindow(QDialog):
    """``lines`` are ``(cue_id, start_ms, text)``; without them only the library list shows.

    ``source_ids`` None means the caller has no proofreading selection to change.
    """
    SHADOW, RADIUS = 14, 26

    def __init__(self, policy, *, source_ids=None, direction=('', 'zh-Hans'), lines=(), games=(), parent=None):
        super().__init__(parent)
        import subtitle_core as legacy
        from ..design.studio_theme import _active_theme, apply_secondary_surface_theme, build_secondary_surface_qss
        from ..design.themed_icons import colored_icon
        from ..projects.subtitle_import import language_label
        from ..subtitle_rules.subtitle_translation import TARGET_LABELS
        self.setObjectName('termWindow'); self.setWindowTitle(tr('这次用哪些词库'))
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        apply_secondary_surface_theme(self)
        self.theme = _active_theme(None)
        self.setStyleSheet(build_secondary_surface_qss(self.theme) + build_term_window_qss(self.theme))
        self.legacy, self.games = legacy, tuple(games)
        self.policy = own_policy(policy)
        self.source_ids = None if source_ids is None else [self._identity(i) for i in source_ids]
        self.translate_ids = [self._identity(i) for i in self.policy['concept_library_ids']] if self.policy['enabled'] else []
        self.source_language, self.target_language = direction
        self.lines = list(lines) if self.source_language else []
        self.usage, self.rows, self.name_rows = None, {}, []
        self.skipped, self.show_all, self.all_clashes, self._generation = set(), not self.lines, False, 0
        self._suggestions_ready = False
        self._stop = threading.Event()
        self._signals = _Signals(); self._signals.scanned.connect(self._scanned); self._signals.suggested.connect(self._suggested)
        self.settled = ('', [])      # what accept() did with the older libraries, and their ids
        target_name = TARGET_LABELS.get(self.target_language, self.target_language)
        self.target_hint = tr('{language}译名', language=target_name)

        frame = QVBoxLayout(self)
        frame.setContentsMargins(self.SHADOW, self.SHADOW - 4, self.SHADOW, self.SHADOW + 4)
        self._card = QFrame(); self._card.setObjectName('termCard'); frame.addWidget(self._card)
        outer = QVBoxLayout(self._card); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        header = QFrame(); header.setObjectName('termHeader'); header.mousePressEvent = self._drag_window; outer.addWidget(header)
        head = QHBoxLayout(header); head.setContentsMargins(24, 18, 18, 12); head.setSpacing(11)
        badge = QLabel(); badge.setObjectName('termBadge'); badge.setFixedSize(34, 34); badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(colored_icon('ph.books', self.theme.text_on_accent).pixmap(20, 20)); head.addWidget(badge)
        head.addWidget(_label(tr('这次用哪些词库'), name='termTitle'))
        source_name = language_label(self.source_language) if self.source_language else tr('自动识别')
        head.addWidget(_label(f'{source_name} → {target_name}', name='termDirection')); head.addStretch(1)
        self.close_button = _button('×', 'termClose', self.reject); self.close_button.setFixedSize(34, 34)
        self.close_button.setToolTip(tr('关闭')); self.close_button.setAccessibleName(tr('关闭')); head.addWidget(self.close_button)
        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0); outer.addLayout(body, 1)
        body.addWidget(self._build_libraries(), 10)
        self.captions = self._build_captions(); body.addWidget(self.captions, 9)
        if not self.lines: self.captions.hide()
        footer = QFrame(); footer.setObjectName('termFooter'); outer.addWidget(footer)
        foot = QHBoxLayout(footer); foot.setContentsMargins(24, 12, 22, 16); foot.setSpacing(8)
        words = QVBoxLayout(); words.setSpacing(2); foot.addLayout(words, 1)
        self.summary = _label(tone='second'); words.addWidget(self.summary)
        self.note = _label(tone='missing', wrap=True); words.addWidget(self.note); self.note.hide()
        foot.addWidget(_button(tr('取消'), 'termCancel', self.reject))
        self.use_button = _button(tr('就用这些'), 'termUse', self.accept); foot.addWidget(self.use_button)
        self._load_catalog()
        self._fit()
        QTimer.singleShot(0, self._scan)

    # ---- pieces ------------------------------------------------------------
    def _build_libraries(self):
        body = _Column(); layout = QVBoxLayout(body); layout.setContentsMargins(0, 2, 0, 12); layout.setSpacing(0)
        self.older = None
        if self.policy['libraries']:
            active = self.policy['enabled'] and any(lib['id'] in self.policy['selected_ids'] for lib in self.policy['libraries'])
            self.older = OlderLibrariesNotice(self.policy['libraries'], active)
            holder = QHBoxLayout(); holder.setContentsMargins(24, 4, 18, 12); holder.addWidget(self.older); layout.addLayout(holder)
        titles = QHBoxLayout(); titles.setContentsMargins(24, 2, 18, 8); titles.setSpacing(0); titles.addStretch(1); layout.addLayout(titles)
        for text in (('校对原文',) if self.source_ids is not None else ()) + ('翻译译名',):
            label = _label(tr(text), tone='muted'); label.setFixedWidth(84); label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            titles.addWidget(label)
        self.library_list = QVBoxLayout(); self.library_list.setSpacing(0); layout.addLayout(self.library_list)
        more = QHBoxLayout(); more.setContentsMargins(22, 6, 18, 0); layout.addLayout(more)
        self.more = _button('', 'termLink', self._toggle_all); more.addWidget(self.more); more.addStretch(1)
        self.clashes = QVBoxLayout(); self.clashes.setContentsMargins(24, 8, 18, 0); self.clashes.setSpacing(8); layout.addLayout(self.clashes)
        actions = QHBoxLayout(); actions.setContentsMargins(24, 12, 18, 0); actions.setSpacing(8); layout.addLayout(actions)
        self.new_button = _button(tr('新建词库'), 'termOutline', self._ask_name); actions.addWidget(self.new_button)
        self.new_field = user_text(QLineEdit()); self.new_field.setPlaceholderText(tr('词库名字'))
        self.new_field.returnPressed.connect(self._create_library); actions.addWidget(self.new_field, 1); self.new_field.hide()
        self.new_confirm = _button(tr('新建'), 'termPill', self._create_library); actions.addWidget(self.new_confirm); self.new_confirm.hide()
        self.import_button = _button(tr('从文件导入'), 'termOutline', self._import_file); actions.addWidget(self.import_button)
        actions.addStretch(1); layout.addStretch(1)
        return _scroller(body)

    def _build_captions(self):
        pane = QWidget(); pane.setObjectName('termCaptions'); pane.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(pane); layout.setContentsMargins(20, 12, 8, 8); layout.setSpacing(6)
        head = QHBoxLayout(); head.setContentsMargins(0, 0, 10, 0); head.setSpacing(8); layout.addLayout(head)
        self.names_title = _label(tr('正在看字幕里有哪些词…'), name='termSection'); head.addWidget(self.names_title, 1)
        self.into_label = _label(tr('加进'), tone='muted'); head.addWidget(self.into_label)
        self.into = user_text(QComboBox()); self.into.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.into.setMinimumContentsLength(8); self.into.setAccessibleName(tr('加进')); head.addWidget(self.into)
        body = _Column(); self.names = QVBoxLayout(body); self.names.setContentsMargins(0, 0, 12, 0); self.names.setSpacing(0)
        self.names_area = _scroller(body); layout.addWidget(self.names_area, 5)
        find = QHBoxLayout(); find.setContentsMargins(0, 6, 10, 0); find.setSpacing(8); layout.addLayout(find)
        find.addWidget(_label(tr('字幕里用到的'), name='termSection'), 1)
        self.search = user_text(QLineEdit()); self.search.setPlaceholderText(tr('找字幕')); self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(190); find.addWidget(self.search)
        self._search_timer = QTimer(self); self._search_timer.setSingleShot(True); self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._show_lines); self.search.textChanged.connect(lambda _text: self._search_timer.start())
        layout.addWidget(_label(tr('点标色的词可以改译名；选中任意的字，也能加进词库。'), tone='muted', wrap=True))
        self.text = user_text(QTextEdit()); self.text.setObjectName('termLines'); self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame); self.text.viewport().installEventFilter(self)
        layout.addWidget(self.text, 6)
        return pane

    # ---- libraries ---------------------------------------------------------
    def _identity(self, value):
        return self.legacy.resolve_glossary_identity(value) or str(value)

    def _load_catalog(self, added=()):
        self.translate_ids = [*self.selection(), *added]
        if self.source_ids is not None: self.source_ids = [*self.source_selection(), *added]
        for row in self.rows.values(): row.hide(); row.deleteLater()
        self.rows = {}; _clear(self.library_list)
        source, translate = self.source_ids or [], self.translate_ids
        self.catalog = list(self.legacy.glossary_catalog())
        for row in sorted(self.catalog, key=lambda row: str(row['id']) not in {*source, *translate}):
            widget = LibraryRow(self, row, source_on=str(row['id']) in source, translate_on=str(row['id']) in translate)
            self.rows[widget.id] = widget
        keep = self.into.currentData()
        self.into.clear()
        for widget in self.rows.values(): self.into.addItem(widget.name, widget.id)
        first = next((i for i in (*added, keep, *translate, *source) if i in self.rows), None)
        self.into.setCurrentIndex(max(0, self.into.findData(first)))
        self.into.setVisible(bool(self.rows)); self.into_label.setVisible(bool(self.rows))
        self._arrange(); self._summarize()

    def _arrange(self):
        """Libraries in use or with names in these captions; the rest wait behind one line."""
        while self.library_list.count():
            widget = self.library_list.takeAt(0).widget()
            if widget is not None and not isinstance(widget, LibraryRow): widget.hide(); widget.deleteLater()
        rows = list(self.rows.values())
        front = [row for row in rows if row.source.isChecked() or row.translate.isChecked() or row.used()]
        rest = [row for row in rows if row not in front] if len(rows) > 4 else []
        if not rest: front = rows
        for row in front + (rest if self.show_all else []):
            self.library_list.addWidget(_rule()); self.library_list.addWidget(row); row.show()
        for row in [] if self.show_all else rest: row.hide()
        self.more.setText(tr('收起') if self.show_all else tr('还有 {count} 个词库', count=len(rest)))
        self.more.setVisible(bool(rest))

    def _toggle_all(self):
        self.show_all = not self.show_all; self._arrange()

    def selection(self):
        """The libraries that translate; ones this computer does not have stay chosen in the project."""
        return [i for i in self.translate_ids if i not in self.rows or self.rows[i].translate.isChecked()] + [
            i for i, row in self.rows.items() if row.translate.isChecked() and i not in self.translate_ids]

    def source_selection(self):
        if self.source_ids is None: return None
        return [i for i in self.source_ids if i not in self.rows or self.rows[i].source.isChecked()] + [
            i for i, row in self.rows.items() if row.source.isChecked() and i not in self.source_ids]

    def switches_changed(self, _on=False):
        self._summarize()
        if self.usage is not None: self._show_usage(names=True)

    def _summarize(self):
        on = [row for row in self.rows.values() if row.translate.isChecked()]
        count = sum(row.library.usable for row in on if row.library is not None)
        self.summary.setText(tr('翻译会带上 {count} 个译名，来自 {libraries} 个词库', count=count, libraries=len(on)) if on
                             else tr('翻译时不用多语言词库'))

    def _ask_name(self):
        self.new_button.hide(); self.import_button.hide(); self.new_field.show(); self.new_confirm.show(); self.new_field.setFocus()

    def _create_library(self):
        name = self.new_field.text().strip()
        if name:
            identity = self._write(lambda: self.legacy.create_learned_content(name, create_new=True))
            if identity is None: return
            self._use_new(identity)
        self.new_field.clear(); self.new_field.hide(); self.new_confirm.hide(); self.new_button.show(); self.import_button.show()

    def _use_new(self, identity):
        self._load_catalog((identity,)); self._scan()

    def _import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('从文件导入'), '', 'JSON / CSV / TSV (*.json *.csv *.tsv *.txt)')
        if path: self.import_path(path)

    def import_path(self, path):
        from .multilingual_terms import import_concepts, parse_import
        def work():
            rows = parse_import(Path(path).read_text('utf-8-sig'))
            if not rows: raise ValueError(tr('这个文件里没有读到词条。'))
            identity = self.legacy.create_learned_content(Path(path).stem, create_new=True)
            import_concepts(self.legacy, identity, rows)
            return identity
        identity = self._write(work)
        if identity is not None: self._use_new(identity)

    def _write(self, work):
        """Run one glossary write; a refusal is shown in the footer and changes nothing."""
        try:
            value = work()
        except OSError as exc:
            self.note.setText(tr('保存失败：{reason}', reason=exc.strerror or exc)); self.note.show(); return None
        except (ValueError, KeyError, TypeError) as exc:
            self.note.setText(tr(str(exc))); self.note.show(); return None
        self.note.hide()
        return value

    # ---- what the captions say -----------------------------------------------
    def _scan(self, names=True):
        self._generation += 1
        generation, stop, signals = self._generation, self._stop, self._signals
        legacy, catalog = self.legacy, self.catalog
        games = (*self.games, *(row.name for row in self.rows.values() if row.translate.isChecked()))
        lines = [(cue_id, text) for cue_id, _start, text in self.lines]
        source, target = self.source_language, self.target_language
        def cancelled(): return stop.is_set() or generation != self._generation
        def work():
            try:
                usage = term_usage.scan(legacy, catalog, lines, source, target, cancelled=cancelled)
                if usage is None: return
                signals.scanned.emit(generation, usage)
                if names and lines:
                    signals.suggested.emit(generation, term_usage.suggest(usage, lines, games, cancelled=cancelled))
            except RuntimeError:             # the window closed while this was running
                if not stop.is_set(): raise
        threading.Thread(target=work, name='term-window-scan', daemon=True).start()

    def _scanned(self, generation, usage):
        if generation != self._generation: return
        first = self.usage is None
        usage.suggestions = [] if first else self.usage.suggestions
        self.usage = usage
        for library in usage.libraries:
            if library.id in self.rows: self.rows[library.id].library = library
        self._show_usage(names=first)
        self._arrange(); self._summarize()

    def _suggested(self, generation, suggestions):
        if generation != self._generation or self.usage is None: return
        self.usage.suggestions, self._suggestions_ready = suggestions, True
        self._show_names()

    def words_of(self, surface):
        """This name in the libraries that translate, the preferred one alone if the user named one."""
        words = [word for word in self.usage.words.get(surface, ())
                 if word.library_id in self.rows and self.rows[word.library_id].translate.isChecked()]
        preferred = self.policy['preferred_libraries'].get(surface)
        return [word for word in words if word.target and self.rows[word.library_id].stored == preferred] or words

    def state_of(self, surface):
        """'' (no library in use has it), 'missing', 'clash' or 'ready', and the translation that will be sent."""
        words = self.words_of(surface)
        targets = {word.target for word in words if word.target}
        if len(targets) > 1: return 'clash', ''
        return ('ready', targets.pop()) if targets else ('missing' if words else '', '')

    def _show_usage(self, *, names):
        for row in self.rows.values():
            if row.library is not None: row.show_library(captions=bool(self.lines))
        self._show_clashes()
        if self.lines:
            if names: self._show_names()
            self._show_lines()

    def _clash_options(self, surface):
        """{library id: (name, its translations)} when the libraries in use disagree about one name."""
        options = {}
        for word in self.usage.words.get(surface, ()):
            if word.target and word.library_id in self.rows and self.rows[word.library_id].translate.isChecked():
                options.setdefault(word.library_id, (word.source, []))[1].append(word.target)
        same = len({target for _source, targets in options.values() for target in targets}) < 2
        return {} if len(options) < 2 or same else options

    def _show_clashes(self):
        _clear(self.clashes)
        counts = dict.fromkeys(self.usage.words, 0)
        for spans in self.usage.marks.values():
            for _start, _end, surface in spans: counts[surface] += 1
        found = [(surface, options) for surface in sorted(counts, key=lambda key: -counts[key])
                 if (options := self._clash_options(surface))]
        for surface, options in found if self.all_clashes else found[:CLASHES_SHOWN]:
            card = QFrame(); card.setObjectName('termClash')
            layout = QVBoxLayout(card); layout.setContentsMargins(16, 11, 16, 13); layout.setSpacing(8)
            source = next(iter(options.values()))[0]
            title = _label(f'<b>{html.escape(source)}</b>&nbsp;&nbsp; {html.escape(str(tr("几个词库的译法不同，翻译时听谁的？")))}', wrap=True)
            title.setTextFormat(Qt.TextFormat.RichText); layout.addWidget(title)
            row = QWidget(); picks = WrapLayout(row, spacing=8, fill=False); layout.addWidget(row)
            chosen = self.policy['preferred_libraries'].get(surface, '')
            choices = [(self.rows[i].stored, ' / '.join(dict.fromkeys(targets)) + '　' + self.rows[i].name)
                       for i, (_source, targets) in options.items()]
            if chosen not in [value for value, _text in choices]: chosen = ''
            for value, text in (*choices, ('', tr('不指定，让 AI 看上下文'))):
                pick = _button(text, 'termPill', lambda value=value, surface=surface: self.prefer(surface, value))
                pick.setCheckable(True); pick.setChecked(value == chosen); picks.addWidget(pick)
            self.clashes.addWidget(card)
        if len(found) > CLASHES_SHOWN and not self.all_clashes:
            self.clashes.addWidget(_button(tr('还有 {count} 个译法不同的词', count=len(found) - CLASHES_SHOWN), 'termLink', self._all_clashes))

    def _all_clashes(self):
        self.all_clashes = True; QTimer.singleShot(0, self._show_clashes)

    def prefer(self, surface, stored):
        if stored: self.policy['preferred_libraries'][surface] = stored
        else: self.policy['preferred_libraries'].pop(surface, None)
        QTimer.singleShot(0, lambda: self._show_usage(names=False))     # the pressed button is replaced

    # ---- names to add --------------------------------------------------------
    def _wanted_names(self):
        """(source, proposal, where it comes from, word) for every name without a translation here."""
        seen, result, missing = set(self.skipped), [], {}
        for surface in self.usage.words:
            if self.state_of(surface)[0] == 'missing':
                for word in self.words_of(surface): missing.setdefault(word.concept_id, word)
        for word in sorted(missing.values(), key=lambda word: -word.count):
            key = match_text(word.source)
            if key in seen: continue
            seen.add(key)
            result.append((word.source, word.proposal, tr('出现 {count} 次，「{library}」里缺译名', count=word.count,
                                                          library=self.rows[word.library_id].name), word))
        for row in self.usage.suggestions:
            key = match_text(row.source)
            if key in seen or key in self.usage.words: continue
            seen.add(key)
            result.append((row.source, row.target, tr('出现 {count} 次，官方词典里的译名', count=row.count) if row.origin == 'official'
                           else tr('出现 {count} 次，词库里没有', count=row.count), None))
        return result

    def _show_names(self):
        drafts = {row.source: row.field.text() for row in self.name_rows if row.undo is None and row.field.isModified()}
        kept = [row for row in self.name_rows if row.undo is not None or row.picked]
        for row in kept: self.names.removeWidget(row)
        _clear(self.names)
        done = {match_text(row.source) for row in kept}
        self.name_rows = kept
        for source, proposal, note, word in self._wanted_names():
            if match_text(source) in done: continue
            row = NameRow(self, source, proposal=drafts.get(source, proposal), note=note, word=word)
            if source in drafts: row.field.setModified(True)
            self.name_rows.append(row)
        for row in self.name_rows: self.names.addWidget(row)
        self.names.addStretch(1)
        self._count_names()

    def _count_names(self):
        waiting = sum(row.undo is None for row in self.name_rows)
        self.names_title.setText(tr('{count} 个名字可以加进词库', count=waiting) if waiting else
                                 tr('字幕里的名字都处理好了') if self._suggestions_ready else tr('正在看字幕里有哪些词…'))
        self.names_area.setVisible(bool(self.name_rows))

    def _focus_name(self, row):
        QTimer.singleShot(0, row, lambda: (self.names_area.ensureWidgetVisible(row), row.field.setFocus()))

    def show_name(self, words):
        wanted = {match_text(word.source) for word in words}
        for row in self.name_rows:
            if row.undo is None and match_text(row.source) in wanted:
                self._focus_name(row); return
        if words: self.name_selected(words[0].source)      # put aside before: the link brings it back

    def skip_name(self, row):
        row.picked = False
        self.skipped.add(match_text(row.source)); QTimer.singleShot(0, self._show_names)

    def add_name(self, row):
        library = row.word.library_id if row.word is not None else self.into.currentData()
        if library is None:
            library = self._write(lambda: self.legacy.create_learned_content(str(tr('我的词库')), create_new=True))
            if library is None: return
            self._load_catalog((library,))
        source = row.word.source if row.word is not None else row.source
        written = self._write(lambda: term_usage.add_name(self.legacy, library, self.source_language, source,
                                                          self.target_language, row.field.text().strip()))
        if written is None: return
        row.finished(self.rows[library].name, written[1])
        self.rows[library].translate.setChecked(True)         # a name in a library that is off would do nothing
        self._count_names(); self._scan(names=False)
        at = self.name_rows.index(row) if row in self.name_rows else 0
        following = next((other for other in self.name_rows[at + 1:] + self.name_rows[:at] if other.undo is None), None)
        if following is not None: self._focus_name(following)

    def take_back(self, row):
        if self._write(lambda: (row.undo(), True)) is None: return False
        row.undo = None
        self._count_names(); self._scan(names=False)
        return True

    def name_selected(self, text):
        """Characters picked in the captions become a name to add, or to correct if a library has it."""
        text = ' '.join(text.split())
        if not text or len(text) > 40 or self.usage is None: return
        key = match_text(text)
        row = next((row for row in self.name_rows if match_text(row.source) == key and row.undo is None), None)
        if row is None:
            self.skipped.discard(key)
            word = next(iter(self.words_of(key)), None)
            note = tr('「{library}」里的译名', library=self.rows[word.library_id].name) if word is not None else tr('选中的字')
            row = NameRow(self, text, proposal=(word.target or word.proposal) if word is not None else '', note=note, word=word)
            row.picked = True
            self.name_rows.insert(0, row); self.names.insertWidget(0, row); self._count_names()
        self._focus_name(row)

    # ---- the captions ----------------------------------------------------------
    def _show_lines(self):
        if self.usage is None: return
        wanted = match_text(self.search.text())
        states = {surface: self.state_of(surface) for surface in self.usage.words}
        rows = []
        for cue_id, start, text in self.lines:
            spans = [span for span in self.usage.marks.get(cue_id, ()) if states[span[2]][0] and span[0] >= 0]
            if wanted in match_text(text) if wanted else spans: rows.append((start, str(text), spans))
        theme, view = self.theme, self.text
        colours = {'ready': (theme.success, theme.success_soft), 'missing': (theme.danger, theme.danger_soft),
                   'clash': (theme.warning, theme.warning_soft)}
        scroll = view.verticalScrollBar().value()
        view.clear(); cursor = QTextCursor(view.document()); cursor.beginEditBlock()
        plain = QTextCharFormat(); plain.setForeground(QColor(theme.text))
        small = QTextCharFormat(); small.setProperty(ANNOTATION, True); small.setForeground(QColor(theme.text_muted))
        small.setProperty(QTextFormat.Property.FontPixelSize, 12)
        block = cursor.blockFormat(); block.setTopMargin(5); block.setBottomMargin(6)
        for number, (start, text, spans) in enumerate(rows[:LINES_SHOWN]):
            if number: cursor.insertBlock(block)
            else: cursor.setBlockFormat(block)
            seconds, at = int(start) // 1000, 0
            cursor.insertText(f'{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}   ', small)
            for begin, end, surface in spans:
                state, target = states[surface]
                ink, paper = (QColor(value) for value in colours[state])
                marked = QTextCharFormat(); marked.setForeground(ink); marked.setBackground(paper); marked.setProperty(WORD, text[begin:end])
                beside = QTextCharFormat(small); beside.setForeground(ink)
                cursor.insertText(text[at:begin].replace('\n', ' '), plain); cursor.insertText(text[begin:end], marked)
                cursor.insertText(' ' + (target or str(tr('没有译名') if state == 'missing' else tr('译法不同'))) + ' ', beside)
                at = end
            cursor.insertText(text[at:].replace('\n', ' '), plain)
        if not rows or len(rows) > LINES_SHOWN:
            if rows: cursor.insertBlock(block)
            cursor.insertText(str(tr('还有 {count} 条没列出，可以在上面找。', count=len(rows) - LINES_SHOWN) if rows else
                                  tr('没有找到这样的字幕。') if wanted else tr('开着的词库里，没有词出现在这份字幕里。')), small)
        cursor.endEditBlock(); view.moveCursor(QTextCursor.MoveOperation.Start)
        if not wanted: view.verticalScrollBar().setValue(scroll)

    def selected_text(self):
        """What is selected in the captions, without the times and small translations."""
        cursor = self.text.textCursor()
        start, end, pieces = cursor.selectionStart(), cursor.selectionEnd(), []
        walker = self.text.document().findBlock(start).begin()
        while not walker.atEnd():
            fragment = walker.fragment()
            begin = fragment.position()
            if not fragment.charFormat().hasProperty(ANNOTATION):
                pieces.append(fragment.text()[max(0, start - begin):max(0, end - begin)])
            walker += 1
        return ''.join(pieces).strip()

    def word_at(self, point):
        """The marked name under the mouse; a caret sits before or after the character that was pressed."""
        cursor = self.text.cursorForPosition(point)
        for _side in range(2):
            if cursor.charFormat().hasProperty(WORD): return str(cursor.charFormat().property(WORD))
            cursor.movePosition(QTextCursor.MoveOperation.Right)
        return ''

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.MouseButtonRelease and watched is self.text.viewport():
            point = event.position().toPoint()
            QTimer.singleShot(0, self, lambda: self.name_selected(
                self.selected_text() if self.text.textCursor().hasSelection() else self.word_at(point)))
        return super().eventFilter(watched, event)

    # ---- the answer --------------------------------------------------------
    def value(self):
        policy = normalize(self.policy)
        older = self.older is not None and self.older.active
        # Older libraries that were off stay off: turning a shared library on must not bring them back.
        if not older: policy['selected_ids'] = []
        policy['concept_library_ids'] = self.selection()
        policy['enabled'] = bool(policy['concept_library_ids']) or older
        return policy

    def accept(self):
        value = self.value()
        if self.older is not None and self.older.choice:
            ids = [lib['id'] for lib in value['libraries']]
            settled = self._write(lambda: settle_direction_libraries(self.legacy, value, self.older.choice, ids))
            if settled is None: return          # nothing was confirmed: the words stay where they were
            settled['enabled'] = bool(settled['concept_library_ids'])
            self.settled, value = (self.older.choice, ids), settled
        self.result_policy, self.result_source_ids = value, self.source_selection()
        super().accept()

    def done(self, code):
        self._stop.set()
        super().done(code)

    # ---- window ------------------------------------------------------------
    def _fit(self):
        screen = self.screen() or QApplication.primaryScreen()
        room = screen.availableGeometry()
        width, height = (1120, 740) if self.lines else (700, 600)
        self.setMinimumSize(620, 420)
        self.resize(min(width, room.width() - 40), min(height, room.height() - 60))

    def _drag_window(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle() is not None:
            self.windowHandle().startSystemMove()

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing); painter.setPen(Qt.PenStyle.NoPen)
        card = QRectF(self._card.geometry())
        for spread, alpha in ((14, 14), (9, 22), (4, 34)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(card.adjusted(-spread / 2, -spread / 2 + 3, spread / 2, spread / 2 + 5),
                                    self.RADIUS + spread / 2, self.RADIUS + spread / 2)
        painter.end()
