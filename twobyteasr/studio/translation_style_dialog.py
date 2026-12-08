"""Translation style window (2026-12-08, user picked draft C1 侧栏式).

Left rail: built-in styles and the user's own. Right: the style's name, its
prompt (the one place the user writes in), and a trial that translates up to
three selected subtitles with the prompt as it stands. The trial never writes
to the project or to the translation cache.

Type (user, 2026-12-08): 思源黑体 for everything that is read or typed (prompt, trial lines,
notes, the name box); 猫啃什锦黑 for the short labels that name things — the window title, the
styles in the rail, 「试译」 and the confirm button. 猫啃 has one weight, so those rules ask for 400.

``page=None`` (the home page) has no subtitles: the trial part is left out.

Colour roles: accent = selected / will run, warning_soft = where the prompt is
written, info = the locked rules, danger (coral in the default theme) = the
user's own styles.
"""
from __future__ import annotations

import threading
import uuid

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSizePolicy, QTextEdit, QVBoxLayout, QWidget)

from ..design.typography import PLAYFUL_FONT_STACK, emphasized
from ..i18n import bind_text, tr, user_text
from ..subtitle_rules import translation_styles as styles

TRIAL_LINES = 3
NEW_STYLE_NAME = '新风格'


@emphasized
def build_translation_style_qss(t) -> str:
    return f"""
QDialog#translationStyleDialog {{ background: transparent; }}
QFrame#trStyleCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 26px; }}
QFrame#trStyleCard QLabel {{ background: transparent; }}
QLabel#trStyleTitle {{ color: {t.text}; font-family: {PLAYFUL_FONT_STACK}; font-size: 23px; font-weight: 400; }}
QPushButton#trStyleWindowClose {{ background: transparent; border: 0; border-radius: 17px; color: {t.text_secondary};
    font-size: 20px; font-weight: 600; padding: 0; min-height: 0; min-width: 0; }}
QPushButton#trStyleWindowClose:hover {{ background: {t.selected}; color: {t.text}; }}
QFrame#trStyleRail {{ background: {t.panel}; border: 0; border-bottom-left-radius: 25px; }}
QScrollArea#trStyleRailScroll, QWidget#trStyleRailInner {{ background: transparent; border: 0; }}
QLabel#trStyleGroup {{ color: {t.text_muted}; font-size: 12px; padding: 6px 12px 0 12px; }}
QPushButton#trStyleOption {{ background: transparent; border: 0; border-radius: 15px; text-align: left;
    padding: 4px 12px; min-height: 22px; min-width: 0; font-family: {PLAYFUL_FONT_STACK}; font-size: 15px;
    font-weight: 400; color: {t.text}; }}
QPushButton#trStyleOption:hover {{ background: {t.selected}; }}
QPushButton#trStyleOption[mine="true"] {{ color: {t.danger}; }}
QPushButton#trStyleOption:checked {{ background: {t.accent}; color: {t.text_on_accent}; }}
QPushButton#trStyleAdd {{ background: transparent; border: 1px dashed {t.border_strong}; border-radius: 15px;
    text-align: left; padding: 3px 12px; min-height: 22px; min-width: 0; font-family: {PLAYFUL_FONT_STACK};
    font-size: 15px; font-weight: 400; color: {t.danger}; }}
QPushButton#trStyleAdd:hover {{ background: {t.danger_soft}; }}
QLineEdit#trStyleName {{ background: transparent; border: 0; border-bottom: 1px dashed transparent; border-radius: 0;
    padding: 0; min-height: 28px; color: {t.text}; font-size: 18px; font-weight: 800; }}
QLineEdit#trStyleName:focus {{ border-bottom-color: {t.warning}; }}
QTextEdit#trStylePrompt {{ background: {t.warning_soft}; border: 0; border-radius: 14px; padding: 6px 8px;
    color: {t.text}; font-size: 13px; selection-background-color: {t.warning}; }}
QLabel#trStyleLock {{ color: {t.info}; font-size: 12px; }}
QLabel#trStyleSection {{ color: {t.text}; font-family: {PLAYFUL_FONT_STACK}; font-size: 17px; font-weight: 400; }}
QLabel#trStyleHint {{ color: {t.text_muted}; font-size: 12px; }}
QPushButton#trStyleTry {{ background: {t.accent_soft}; color: {t.accent_text}; border: 0; border-radius: 14px;
    padding: 3px 14px; min-height: 22px; min-width: 0; font-size: 12px; font-weight: 700; }}
QPushButton#trStyleTry:hover {{ background: {t.selected}; }}
QPushButton#trStyleTry:disabled {{ color: {t.disabled}; }}
QFrame#trStyleLine {{ background: {t.border}; border: 0; max-height: 1px; min-height: 1px; }}
QLabel#trStyleSource {{ color: {t.text_secondary}; font-size: 13px; }}
QLabel#trStyleResult {{ color: {t.accent_text}; font-size: 13px; }}
QLabel#trStyleResult[state="idle"] {{ color: {t.text_muted}; }}
QLabel#trStyleResult[state="bad"] {{ color: {t.danger}; }}
QPushButton#trStyleUse {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 20px;
    min-height: 40px; min-width: 0; padding: 0 24px; font-family: {PLAYFUL_FONT_STACK}; font-size: 17px;
    font-weight: 400; }}
QPushButton#trStyleUse:hover {{ background: {t.accent_hover}; }}
QPushButton#trStyleUse:pressed {{ background: {t.accent_pressed}; }}
QPushButton#trStyleSave {{ background: {t.danger_soft}; color: {t.danger}; border: 0; border-radius: 16px;
    min-height: 32px; min-width: 0; padding: 0 16px; font-size: 12px; font-weight: 700; }}
QPushButton#trStyleDelete {{ background: transparent; border: 0; border-radius: 16px; color: {t.text_muted};
    min-height: 32px; min-width: 0; padding: 0 10px; font-size: 12px; font-weight: 500; }}
QPushButton#trStyleDelete:hover {{ background: {t.danger_soft}; color: {t.danger}; }}
"""


class _PromptEdit(QTextEdit):
    """Asks for its fitted minimum only, so the window is not sized by QTextEdit's default hint."""

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(200, self.minimumHeight())


class _Signals(QObject):
    trial_finished = Signal(object)


class TranslationStyleDialog(QDialog):
    """Pick, write and try a translation style; ``chosen`` holds the accepted one."""

    SHADOW = 14
    RADIUS = 26
    RAIL = 176                                    # the rail's width; up to RAIL_MAX for long names
    RAIL_MAX = 250

    def __init__(self, page, parent=None, *, target='zh-Hans', current=None, game_context='', glossary_pairs=(),
                 trial=None) -> None:
        super().__init__(parent)
        bind_text(self, '翻译风格', property='windowTitle')
        self.setObjectName('translationStyleDialog')
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        from ..design.studio_theme import _active_theme, apply_secondary_surface_theme, build_secondary_surface_qss
        apply_secondary_surface_theme(self)
        self._theme = _active_theme(None)
        try:                                      # 猫啃什锦黑 is registered on first use
            from ..design.loading_font import loading_font
            loading_font()
        except Exception:  # noqa: BLE001 - the labels fall back to 思源黑体 Heavy
            pass
        self.setStyleSheet(build_secondary_surface_qss(self._theme) + build_translation_style_qss(self._theme))
        self.page = page
        self.project = getattr(page, 'project', None)
        self._target = str(target or 'zh-Hans')
        self._game_context = str(game_context or '')
        self._glossary_pairs = tuple(glossary_pairs or ())
        self._trial = trial                       # tests: callable(ids, prompt) -> {id: text}
        self._cancel = threading.Event()
        self._thread = None
        self._signals = _Signals(self)
        self._signals.trial_finished.connect(self._on_trial)
        self.chosen = None
        self._style = None
        self._loading = False
        self._dirty = False
        self._delete_armed = False
        self._options = {}
        self._trial_cues = self._pick_trial_cues()
        self._build()
        wanted = (current or {}).get('id') if isinstance(current, dict) else None
        self._reload_rail(wanted if styles.find_style(wanted, self._target) else styles.STANDARD_ID)
        self.setFixedWidth(760 + 2 * self.SHADOW)
        self.adjustSize()

    # -- layout ------------------------------------------------------------
    def _build(self) -> None:
        from ..design.themed_icons import colored_icon
        theme = self._theme
        frame = QVBoxLayout(self)
        frame.setContentsMargins(self.SHADOW, self.SHADOW - 4, self.SHADOW, self.SHADOW + 4)
        self._card = QFrame()
        self._card.setObjectName('trStyleCard')
        frame.addWidget(self._card)
        outer = QVBoxLayout(self._card)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        header = QWidget()
        head = QHBoxLayout(header)
        head.setContentsMargins(22, 14, 12, 8)
        title = QLabel()
        title.setObjectName('trStyleTitle')
        bind_text(title, '翻译风格')
        self.window_close_button = QPushButton('×')
        self.window_close_button.setObjectName('trStyleWindowClose')
        self.window_close_button.setFixedSize(34, 34)
        self.window_close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.window_close_button, '关闭', property='toolTip')
        self.window_close_button.clicked.connect(self.reject)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.window_close_button)
        header.mousePressEvent = self._drag_window
        outer.addWidget(header)

        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        outer.addLayout(middle, 1)

        # Left rail: one flat tinted column, no boxes inside it.
        rail = QFrame()
        rail.setObjectName('trStyleRail')
        rail.setFixedWidth(self.RAIL)
        self._rail_frame = rail
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 0, 0, 10)
        scroll = QScrollArea()
        scroll.setObjectName('trStyleRailScroll')
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName('trStyleRailInner')
        self._rail = QVBoxLayout(inner)
        self._rail.setContentsMargins(8, 2, 8, 0)
        self._rail.setSpacing(2)
        scroll.setWidget(inner)
        rail_layout.addWidget(scroll)
        middle.addWidget(rail)

        # Right pane: name, prompt, trial, actions, straight on the card's surface.
        pane = QVBoxLayout()
        pane.setContentsMargins(18, 0, 18, 16)
        pane.setSpacing(8)
        middle.addLayout(pane, 1)
        self.name_edit = user_text(QLineEdit())
        self.name_edit.setObjectName('trStyleName')
        self.name_edit.setMaxLength(styles.MAX_NAME_CHARS)
        self.name_edit.textEdited.connect(self._edited)
        pane.addWidget(self.name_edit)
        self.prompt_edit = user_text(_PromptEdit())
        self.prompt_edit.setObjectName('trStylePrompt')
        self.prompt_edit.setAcceptRichText(False)
        self.prompt_edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.prompt_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bind_text(self.prompt_edit, '写下想要的语气，例如：像朋友聊天，用短句，不要书面语', property='placeholderText')
        self.prompt_edit.textChanged.connect(self._prompt_changed)
        pane.addWidget(self.prompt_edit, 1)       # spare height becomes writing room
        lock_row = QHBoxLayout()
        lock_row.setSpacing(6)
        lock = QLabel()
        lock.setPixmap(colored_icon('ph.lock-simple', theme.info).pixmap(13, 13))
        self.lock_note = QLabel()
        self.lock_note.setObjectName('trStyleLock')
        self.lock_note.setWordWrap(True)
        bind_text(self.lock_note, '行数、顺序、术语、输出格式已锁定，这里只管语气')
        lock_row.addWidget(lock, 0, Qt.AlignmentFlag.AlignTop)
        lock_row.addWidget(self.lock_note, 1)
        pane.addLayout(lock_row)

        trial_head = QHBoxLayout()
        trial_head.setContentsMargins(0, 4, 0, 0)
        trial_head.setSpacing(10)
        trial_title = QLabel()
        trial_title.setObjectName('trStyleSection')
        bind_text(trial_title, '试译')
        trial_title.setVisible(self.project is not None)
        self.trial_button = QPushButton()
        self.trial_button.setObjectName('trStyleTry')
        self.trial_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.trial_button.setIcon(colored_icon('ph.play-fill', theme.accent_text))
        self.trial_button.clicked.connect(self._run_trial)
        self.trial_hint = QLabel()
        self.trial_hint.setObjectName('trStyleHint')
        self.trial_hint.setWordWrap(True)
        trial_head.addWidget(trial_title)
        trial_head.addWidget(self.trial_button)
        trial_head.addWidget(self.trial_hint, 1)
        pane.addLayout(trial_head)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 10)
        grid.setColumnStretch(1, 11)
        self._results = {}
        for row, cue in enumerate(self._trial_cues):
            line = QFrame()
            line.setObjectName('trStyleLine')
            grid.addWidget(line, row * 2, 0, 1, 2)
            source = user_text(QLabel(cue.text))
            source.setObjectName('trStyleSource')
            source.setWordWrap(True)
            result = user_text(QLabel())
            result.setObjectName('trStyleResult')
            result.setWordWrap(True)
            grid.addWidget(source, row * 2 + 1, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(result, row * 2 + 1, 1, Qt.AlignmentFlag.AlignTop)
            self._results[cue.id] = result
        pane.addLayout(grid)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.delete_button = QPushButton()
        self.delete_button.setObjectName('trStyleDelete')
        self.delete_button.setIcon(colored_icon('ph.trash', theme.text_muted))
        self.delete_button.clicked.connect(self._delete)
        self.save_button = QPushButton()
        self.save_button.setObjectName('trStyleSave')
        bind_text(self.save_button, '另存为我的风格')
        self.save_button.clicked.connect(self._save_as)
        self.use_button = QPushButton()
        self.use_button.setObjectName('trStyleUse')
        self.use_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.use_button, '使用这个风格')
        self.use_button.clicked.connect(self._use)
        actions.addWidget(self.delete_button)
        actions.addStretch(1)
        actions.addWidget(self.save_button)
        actions.addWidget(self.use_button)
        pane.addLayout(actions)
        # Enter in the name box must not press a button (it would apply the style and close the window).
        for button in (self.trial_button, self.delete_button, self.save_button, self.use_button):
            button.setAutoDefault(False)
        self._reset_trial()

    def _drag_window(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle() is not None:
            self.windowHandle().startSystemMove()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        card = QRectF(self._card.geometry())
        for spread, alpha in ((14, 14), (9, 22), (4, 34)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(card.adjusted(-spread / 2, -spread / 2 + 3, spread / 2, spread / 2 + 5),
                                    self.RADIUS + spread / 2, self.RADIUS + spread / 2)
        painter.end()

    # -- rail --------------------------------------------------------------
    def _reload_rail(self, select_id: str) -> None:
        from ..design.themed_icons import colored_icon
        while self._rail.count():
            item = self._rail.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._options = {}

        def group(text):
            label = QLabel()
            label.setObjectName('trStyleGroup')
            bind_text(label, text)
            self._rail.addWidget(label)

        def option(style):
            button = QPushButton()
            button.setObjectName('trStyleOption')
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty('mine', not style['builtin'])
            if style['builtin']:
                bind_text(button, style['name'])
            else:
                user_text(button).setText(style['name'])
            button.clicked.connect(lambda _checked=False, identity=style['id']: self._select(identity))
            # A long name (other interface languages, the user's own) widens the rail up to
            # RAIL_MAX and is cut after that; it never pushes the list out of the rail.
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.setToolTip(button.text())
            self._rail.addWidget(button)
            self._options[style['id']] = button

        group('内置')
        for style in styles.builtin_styles(self._target):
            option(style)
        group('我的风格')
        for style in styles.user_styles():
            option(style)
        self.add_button = QPushButton()
        self.add_button.setObjectName('trStyleAdd')
        self.add_button.setAutoDefault(False)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.setIcon(colored_icon('ph.plus-bold', self._theme.danger))
        bind_text(self.add_button, '新建')
        self.add_button.clicked.connect(self._new)
        self.add_button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._rail.addWidget(self.add_button)
        self._rail.addStretch(1)
        widest = 0
        for button in self._options.values():
            button.ensurePolished()
            widest = max(widest, button.sizeHint().width())
        self._rail_frame.setFixedWidth(max(self.RAIL, min(self.RAIL_MAX, widest + 24 + 16)))   # check mark, margins
        self._show(styles.find_style(select_id, self._target) or styles.builtin_styles()[0])

    def _show(self, style: dict) -> None:
        from ..design.themed_icons import colored_icon
        self._style = dict(style)
        self._loading = True
        for identity, button in self._options.items():
            chosen = identity == style['id']
            if button.isChecked() == chosen and button.icon().isNull() != chosen:
                continue
            button.setChecked(chosen)
            button.setIcon(colored_icon('ph.check-bold', self._theme.text_on_accent) if chosen else QIcon())
            # Qt keeps the checked colours and weight on a button unchecked from code until it is re-polished.
            button.style().unpolish(button)
            button.style().polish(button)
        if style['builtin']:
            self.name_edit.setText(str(tr(style['name'])))
        else:
            self.name_edit.setText(style['name'])
        self.name_edit.setReadOnly(bool(style['builtin']))
        self.name_edit.setCursorPosition(0)
        self.prompt_edit.setPlainText(styles.shown_prompt(style))
        self._loading = False
        self._dirty = False
        self._delete_armed = False
        self.delete_button.setVisible(not style['builtin'])
        bind_text(self.delete_button, '删除')
        self.save_button.hide()
        self._fit_prompt()
        self._reset_trial()

    def _select(self, style_id: str) -> None:
        self._keep_own_edits()
        self._show(styles.find_style(style_id, self._target) or styles.builtin_styles()[0])

    def _keep_own_edits(self) -> None:
        """Edits to one of the user's own styles are saved when leaving it; built-ins never change."""
        if self._dirty and self._style is not None and not self._style['builtin']:
            saved = styles.save_user_style(self.name_edit.text(), self.prompt_edit.toPlainText(), self._style['id'])
            button = self._options.get(saved['id'])
            if button is not None:
                button.setText(saved['name'])

    def _edited(self, *_args) -> None:
        if self._loading:
            return
        self._dirty = True
        self.save_button.setVisible(bool(self._style and self._style['builtin']))
        self._reset_trial()

    def _prompt_changed(self) -> None:
        self._fit_prompt()
        self._edited()

    def _fit_prompt(self) -> None:
        """The writing area is at least as tall as its text (3 to 9 lines) and takes the pane's spare height."""
        line = self.prompt_edit.fontMetrics().lineSpacing()
        self.prompt_edit.document().setTextWidth(max(120, self.prompt_edit.viewport().width()))
        wanted = int(self.prompt_edit.document().size().height()) + 14
        self.prompt_edit.setMinimumHeight(max(line * 3 + 22, min(wanted, line * 9 + 22)))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        QTimer.singleShot(0, self._settle)

    def _settle(self) -> None:
        self._fit_prompt()
        self.adjustSize()

    # -- own styles --------------------------------------------------------
    def _new(self) -> None:
        self._keep_own_edits()
        created = styles.save_user_style(str(tr(NEW_STYLE_NAME)), '')
        self._reload_rail(created['id'])
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _save_as(self) -> dict | None:
        prompt = styles.clean_prompt(self.prompt_edit.toPlainText())
        if not prompt:
            bind_text(self.trial_hint, '先写下想要的语气，再保存。')
            return None
        base = self.name_edit.text().strip() or str(tr(NEW_STYLE_NAME))
        taken = {style['name'] for style in styles.all_styles()} | {str(tr(style['name']))
                                                                     for style in styles.builtin_styles()}
        name, number = base, 2
        while name in taken:
            name, number = f'{base} {number}', number + 1
        created = styles.save_user_style(name, prompt)
        self._dirty = False
        self._reload_rail(created['id'])
        return created

    def _delete(self) -> None:
        if self._style is None or self._style['builtin']:
            return
        if not self._delete_armed:                # two clicks instead of a second window
            self._delete_armed = True
            bind_text(self.delete_button, '再点一次删除')
            return
        self._dirty = False
        styles.delete_user_style(self._style['id'])
        self._reload_rail(styles.STANDARD_ID)

    def _use(self) -> None:
        style = self._style
        if style is None:
            return
        if style['builtin']:
            if self._dirty and (styles.clean_prompt(self.prompt_edit.toPlainText())
                                != styles.clean_prompt(styles.shown_prompt(style))):
                style = self._save_as()           # an edited built-in is kept as the user's own
                if style is None:
                    return
        else:
            if not styles.clean_prompt(self.prompt_edit.toPlainText()):
                bind_text(self.trial_hint, '先写下想要的语气，再使用。')
                self.prompt_edit.setFocus()
                return
            style = styles.save_user_style(self.name_edit.text(), self.prompt_edit.toPlainText(), style['id'])
        styles.set_default_style(style['id'])
        self.chosen = dict(style)
        self.accept()

    def reject(self) -> None:
        self._cancel.set()
        self._keep_own_edits()
        super().reject()

    def accept(self) -> None:
        self._cancel.set()
        super().accept()

    # -- trial -------------------------------------------------------------
    def _pick_trial_cues(self) -> list:
        """Up to three subtitles: the selected ones that have source text, else the first ones."""
        if self.project is None:
            return []
        try:
            from ..subtitle_rules.subtitle_translation import translation_source
            self._source = translation_source(self.project)
        except Exception:  # noqa: BLE001 - the window still works without a trial
            self._source = None
            return []
        cues = [cue for cue in self._source.cues if str(cue.text or '').strip()]
        by_id = {cue.id: cue for cue in cues}
        selected = list(getattr(self.page, 'selected_cue_ids', lambda: [])() or [])
        picked = []
        if selected:
            from ..timeline.studio_edit_sequence import source_cue_id_of
            canonical = {cue.id for cue in self.project.cues}
            for cue_id in selected:
                cue = by_id.get(cue_id if cue_id in canonical else source_cue_id_of(cue_id))
                if cue is not None and cue not in picked:
                    picked.append(cue)
        self._trial_from_selection = bool(picked)
        return (picked or cues)[:TRIAL_LINES]

    def _reset_trial(self) -> None:
        count = len(self._trial_cues)
        self.trial_button.setVisible(bool(count))
        if count and getattr(self, '_trial_from_selection', False):
            bind_text(self.trial_button, '试译选中的 {count} 句', count=count)
        else:
            bind_text(self.trial_button, '试译前 {count} 句', count=count)
        if self.project is None:
            bind_text(self.trial_hint, '识别完成后，在字幕工作台的翻译窗口里可以先试译几句')
        elif not count:
            bind_text(self.trial_hint, '这个工程没有可以试译的字幕。')
        elif self._thread is None:
            bind_text(self.trial_hint, '先看效果，再翻整片')
        for label in self._results.values():
            self._set_result(label, 'idle', str(tr('点「试译」看结果')))

    def _set_result(self, label: QLabel, state: str, text: str) -> None:
        label.setProperty('state', state)
        label.setText(text)
        label.style().unpolish(label)
        label.style().polish(label)

    def _trial_prompt(self) -> str:
        if self._style and self._style['id'] == styles.STANDARD_ID and not self._dirty:
            return ''
        return styles.clean_prompt(self.prompt_edit.toPlainText())

    def _run_trial(self) -> None:
        if self._thread is not None or not self._trial_cues:
            return
        ids = [cue.id for cue in self._trial_cues]
        prompt = self._trial_prompt()
        if self._trial is not None:               # injected by tests
            self._on_trial(self._trial(ids, prompt))
            return
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..providers.ai_providers import provider_for_stage
        from ..providers.llm_config import text_ai_key_missing
        try:
            settings = GLOBAL_PROVIDER_REGISTRY.settings()
            if text_ai_key_missing(settings, 'polish'):
                bind_text(self.trial_hint, '还没填文字服务的 API Key，试译不了；可以先选好风格。')
                return
            provider = provider_for_stage(settings, 'polish')
        except Exception:  # noqa: BLE001 - shown as a hint, the window stays usable
            bind_text(self.trial_hint, '当前文字翻译服务不可用，请检查 AI 设置。')
            return
        source, target = self._source, self._target
        context, pairs = self._game_context, self._glossary_pairs
        task_id = uuid.uuid4().hex
        label = getattr(getattr(self.project, 'media', None), 'display_name', '')
        self._cancel.clear()
        self.trial_button.setEnabled(False)
        bind_text(self.trial_hint, '正在试译…')
        for widget in self._results.values():
            self._set_result(widget, 'idle', '…')

        def work():
            try:
                from ..providers.usage_ledger import usage_scope
                from ..subtitle_rules.subtitle_translation import translate
                with usage_scope(project_id=source.project_id, task_id=task_id, task_label=label):
                    result = translate(source, ids, provider, target=target, game_context=context,
                                       glossary_pairs=pairs, overwrite_manual=True, overwrite_legacy=True,
                                       suggest_for_manual=False, max_items=len(ids), style_prompt=prompt,
                                       cancel_check=self._cancel.is_set, entrypoint='studio_style_trial')
                outcome = {'texts': {cue_id: item.text for cue_id, item in result.translations.items()},
                           'failed': dict(result.failed), 'error': str(getattr(result, 'fatal_error', '') or '')}
            except Exception as exc:  # noqa: BLE001 - reported in the window
                from ..providers.provider_diagnostics import redact_diagnostics
                outcome = {'texts': {}, 'failed': {}, 'error': str(redact_diagnostics(str(exc))) or 'error'}
            from shiboken6 import isValid
            if isValid(self._signals):
                self._signals.trial_finished.emit(outcome)

        self._thread = threading.Thread(target=work, name='translation-style-trial', daemon=True)
        self._thread.start()

    def _on_trial(self, outcome) -> None:
        self._thread = None
        self.trial_button.setEnabled(True)
        outcome = outcome if isinstance(outcome, dict) else {}
        texts = outcome.get('texts') if 'texts' in outcome else outcome
        failed = outcome.get('failed') or {} if 'texts' in outcome else {}
        from .studio_translation_dialog import failure_reason
        shown = 0
        for cue_id, label in self._results.items():
            if texts.get(cue_id):
                self._set_result(label, 'ok', str(texts[cue_id]))
                shown += 1
            else:
                self._set_result(label, 'bad', str(tr(failure_reason(failed.get(cue_id) or 'missing'))))
        if shown == len(self._results):
            bind_text(self.trial_hint, '这是真实的试译结果，没有写进工程')
        elif outcome.get('error') and not shown:
            bind_text(self.trial_hint, '试译没有成功，请检查 AI 设置或稍后再试。')
        else:
            bind_text(self.trial_hint, '有几句没有译出来，可以改提示词再试')
        self.adjustSize()
