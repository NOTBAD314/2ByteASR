"""Translate / generate bilingual subtitles for the open project (Japanese -> Chinese).

One dialog for the whole workflow: choose the scope (all, selected, or only
cues that are untranslated / failed / need an update), the Chinese script and
optional context and term pairs, then run the configured AI text service.
Only subtitle text (with a few neighbouring lines as context) is sent; audio,
timing and speakers stay local and unchanged. Results are applied as one
undoable edit; manual translations are never overwritten silently.
"""
from __future__ import annotations

import json
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget, QApplication)

from ..i18n import bind_text, tr, user_text
from ..projects.document_read import read_value
from .translation_dialog_parts import (LayoutButton, RunNumbers, ScopeCard, StatusBar, build_translation_dialog_qss,
                                       chip, passive, step_badge)
from .translation_issue_panel import IssuePanel

from ..subtitle_rules.recognition_translation import load_cache, save_cache  # noqa: E402

# Derived per-cue states (subtitle_translation.STATUSES), in display order.
STATUS_LABELS = (("untranslated", "未翻译"), ("done", "已翻译"), ("manual", "人工译文"),
                 ("needs_update", "需更新 / 合并后部分缺译"), ("review", "待复核"), ("failed", "失败"))


def failure_reason(code) -> str:
    """Plain words for a failed record's ``error`` code (subtitle_translation.validate_translation)."""
    code = str(code or "")
    if code.startswith("provider_error"):
        return "请求出错"
    if code in ("empty", "missing", "unknown_id", "duplicate_id"):
        return "模型没有给出这一条"
    if code.startswith("terminology_mismatch"):
        return "没用词库里的译名"
    if code == "echo_source":
        return "模型照抄了原文"
    if code == "misaligned":
        return "译文对到了别的字幕上"
    if code == "number_mismatch":
        return "数字和原文对不上"
    if code in ("too_long", "timestamp"):
        return "译文格式不对"
    if code.endswith("_output") or code.startswith("not_") or code == "no_chinese":
        return "译文不是所选语言"
    return "没有通过检查"


def _flag_text(code: str) -> str:
    """Two letters for a language pill: 简 / 繁 for Chinese scripts, else the code (IT, JA, EN …)."""
    code = str(code or "")
    if code in ("zh-Hans", "zh"):
        return "简" if code == "zh-Hans" else "中"
    if code == "zh-Hant":
        return "繁"
    return code.split("-")[0][:2].upper() or "?"


def _european_label(language: str) -> str:
    """西班牙语 / 德语 / 法语 / 葡萄牙语 / 意大利语 / 俄语, or '' (2026-10-19)."""
    from ..subtitle_rules.european_text import LABELS
    return LABELS.get(str(language or ""), "")


def parse_glossary(text: str) -> list[tuple[str, str]]:
    pairs = []
    for line in str(text or "").splitlines():
        for separator in ("=", "＝", "→", "->", "\t"):
            if separator in line:
                left, right = line.split(separator, 1)
                if left.strip() and right.strip():
                    pairs.append((left.strip(), right.strip()))
                break
    return pairs


class _Signals(QObject):
    progress = Signal(int, int, str)
    event = Signal(object)
    finished = Signal(object)


class SubtitleTranslationDialog(QDialog):
    translation_finished = Signal(bool, dict)

    def __init__(self, page, parent=None, *, scope=None, cue_ids=None, target=None, atomic_display=False) -> None:
        super().__init__(parent)
        bind_text(self, '翻译 / 生成双语字幕', property='windowTitle')
        # 2026-11-11 (user picked 方案 A): three steps instead of one long column of text.
        self.setObjectName('translationDialog')
        # 2026-11-11 (user): not the Windows title bar; a round card in the app's own style.
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumWidth(580 + 2 * self.SHADOW)
        from ..design.studio_theme import _active_theme, apply_secondary_surface_theme, build_secondary_surface_qss
        apply_secondary_surface_theme(self)
        self._theme = _active_theme(None)
        self.setStyleSheet(build_secondary_surface_qss(self._theme) + build_translation_dialog_qss(self._theme))
        self._phase = 'idle'
        self.page = page
        self.project = page.project
        self._atomic_display = bool(atomic_display)
        self._session_generation = getattr(getattr(page, 'session', None), 'generation', None)
        self._cancel = threading.Event()
        self._thread = None
        self._result = None
        self._log = None
        self._signals = _Signals(self)
        self._signals.progress.connect(self._on_progress)
        self._signals.finished.connect(self._on_finished)
        self._signals.event.connect(self._on_event)
        from ..subtitle_rules.subtitle_translation import migrate
        migrate(self.project)
        frame = QVBoxLayout(self)
        frame.setContentsMargins(self.SHADOW, self.SHADOW - 4, self.SHADOW, self.SHADOW + 4)
        self._card = QFrame()
        self._card.setObjectName('translationCard')
        frame.addWidget(self._card)
        outer = QVBoxLayout(self._card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        from ..subtitle_rules.language_rules import project_language
        from ..subtitle_rules.subtitle_translation import _translation_language
        language = _translation_language(self.project)
        self._language = language
        from ..projects.subtitle_import import language_label
        theme = self._theme
        from ..design.themed_icons import colored_icon

        # -- header: what goes into what ------------------------------------
        header = QFrame()
        header.setObjectName('translationHeader')
        head = QVBoxLayout(header)
        head.setContentsMargins(24, 20, 24, 12)
        head.setSpacing(12)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        badge = QLabel()
        badge.setObjectName('translationBadge')
        badge.setFixedSize(34, 34)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(colored_icon('ph.translate', theme.text_on_accent).pixmap(20, 20))
        title = QLabel()
        title.setObjectName('translationTitle')
        bind_text(title, '翻译字幕')
        title_row.addWidget(badge)
        title_row.addWidget(title)
        title_row.addStretch(1)
        self.window_close_button = QPushButton('×')
        self.window_close_button.setObjectName('translationWindowClose')
        self.window_close_button.setFixedSize(34, 34)
        self.window_close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.window_close_button, '关闭', property='toolTip')
        self.window_close_button.clicked.connect(lambda: self._cancel_or_close())
        title_row.addWidget(self.window_close_button, 0, Qt.AlignmentFlag.AlignTop)
        head.addLayout(title_row)
        pair = QHBoxLayout()
        pair.setSpacing(10)
        source_pill, _flag = self._language_pill(_flag_text(language) if language else '?', target=False)
        self.source_language_label = QLabel(language_label(language) if language else tr('未记录'))
        self.source_language_label.setObjectName('translationLangName')
        source_pill.layout().addWidget(self.source_language_label)
        arrow = QLabel('→')
        arrow.setObjectName('translationArrow')
        target_pill, self.target_flag = self._language_pill('', target=True)
        # Any target in another language than the source (2026-10-14); native names.
        from ..subtitle_rules.subtitle_translation import TARGET_LABELS, targets_for
        self.script = user_text(QComboBox())
        self.script.setObjectName('translationTargetCombo')
        self.script.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for language_target in targets_for(language):
            self.script.addItem(TARGET_LABELS[language_target], language_target)
        stored = (target or (read_value(self.project, 'generation_metadata', 'translation_records') or {}).get("target")
                  or (self.project.generation_metadata.get("subtitle_output") or {}).get("translation_script")
                  or "zh-Hans")
        self.script.setCurrentIndex(max(0, self.script.findData(stored)))
        target_pill.layout().addWidget(self.script)
        pair.addWidget(source_pill)
        pair.addWidget(arrow)
        pair.addWidget(target_pill)
        pair.addStretch(1)
        head.addLayout(pair)
        note_row = QHBoxLayout()
        note_row.setSpacing(6)
        lock = QLabel()
        lock.setPixmap(colored_icon('ph.lock-simple', theme.text_muted).pixmap(13, 13))
        lock.setAlignment(Qt.AlignmentFlag.AlignTop)
        lock.setContentsMargins(0, 2, 0, 0)
        self.language_note = QLabel()
        self.language_note.setObjectName('translationSafeNote')
        self.language_note.setWordWrap(True)
        bind_text(self.language_note, '翻译读取已提交的正文。', property='toolTip')
        self._language_doubt = ('旧工程没有记录原文语言，按日语处理，请确认。' if not language else
                                '' if project_language(self.project) else '语言依据导入标记或明确词库方向，请确认。')
        note_row.addWidget(lock)
        note_row.addWidget(self.language_note, 1)
        head.addLayout(note_row)
        outer.addWidget(header)
        header.mousePressEvent = self._drag_window   # no title bar: the header moves the window

        self._header = header
        body = QWidget()
        body.setObjectName('translationBody')
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 4, 24, 12)
        layout.setSpacing(16)
        self._body = body
        # Small screens: the steps scroll, header and buttons stay (_fit_height).
        self._scroll = QScrollArea()
        self._scroll.setObjectName('translationScroll')
        self._scroll.viewport().setObjectName('translationScrollViewport')
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setMinimumHeight(160)
        # Languages with longer words: the rows share the width there is, or the buttons at the right end
        # (「定位」 among them) would lie outside the window with no way to scroll to them.
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._scroll.setWidget(body)
        outer.addWidget(self._scroll, 1)
        # 2026-12-12 (user): after a failed run the result and its 定位 sat below the fold.
        # What happened, and where, comes before the steps.
        self._outcome = QVBoxLayout()
        self._outcome.setContentsMargins(0, 0, 0, 0)
        self._outcome.setSpacing(10)
        layout.addLayout(self._outcome)

        # -- 1 翻译哪些 ------------------------------------------------------
        self.scope_section = QWidget()
        section = QVBoxLayout(self.scope_section)
        section.setContentsMargins(0, 0, 0, 0)
        section.setSpacing(10)
        section.addWidget(self._section_header(1, '翻译哪些'))
        self.scope_group = QButtonGroup(self)
        self.scope_group.setExclusive(True)
        selected = list(cue_ids if cue_ids is not None else (getattr(page, "selected_cue_ids", lambda: [])() or []))
        self._selected = selected
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.scope_buttons = {}
        for key, label in (("pending", tr("待处理")), ("all", tr("全部")), ("selected", tr("选中的"))):
            card = ScopeCard(key, label)
            self.scope_group.addButton(card)
            self.scope_buttons[key] = card
            cards.addWidget(card, 1)
        bind_text(self.scope_buttons['pending'], '需更新：翻译之后，这一条或它前后的原文改过。', property='toolTip')
        section.addLayout(cards)
        layout.addWidget(self.scope_section)
        self.scope_buttons["selected"].set_values(len(selected), tr("时间轴上选中的") if selected
                                                  else tr("先在列表或时间轴上选中"))
        self.scope_buttons["selected"].setEnabled(bool(selected))
        initial_scope = scope if scope in ('all', 'pending') else ('selected' if selected else 'pending')
        self.scope_buttons[initial_scope].setChecked(True)
        self.scope_group.buttonToggled.connect(lambda *_args: self._refresh_start_label())

        # -- 2 译文语气（2026-12-08：内置几套风格，或自己写提示词） -------------
        from ..design.elided_label import ElidedLabel
        from ..subtitle_rules.translation_styles import project_style
        self._style = project_style(self.project, self._target())
        # 2026-12-08 (user: no box inside a box): one line on the card itself — step, the style's
        # name as the only filled chip, the start of its prompt, and a text link.
        self.style_section = QWidget()
        self.style_section.setObjectName('translationSectionHeader')
        row = self._header_row(self.style_section, 2, '译文语气')
        self.style_pill = user_text(QLabel())
        self.style_pill.setObjectName('translationStylePill')
        self.style_peek = user_text(ElidedLabel(mode=Qt.TextElideMode.ElideRight))
        self.style_peek.setObjectName('translationStylePeek')
        self.style_peek.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.style_button = QPushButton(tr('更换'))
        self.style_button.setObjectName('translationLink')
        self.style_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.style_button.setToolTip(tr('选一套翻译风格，或自己写提示词并试译'))
        self.style_button.clicked.connect(self._open_styles)
        row.addWidget(self.style_pill)
        row.addWidget(self.style_peek, 1)
        row.addWidget(self.style_button)
        self.local_tone_note = ElidedLabel(mode=Qt.TextElideMode.ElideRight)
        self.local_tone_note.setObjectName('translationStylePeek')
        self.local_tone_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bind_text(self.local_tone_note, '对 Hy-MT3 不起作用，背景说明也是；术语库照用')
        row.addWidget(self.local_tone_note, 1)
        # 2026-12-09 精翻: literal → reflection → polish; unticked = the single-step translation.
        self.refine_check = QCheckBox(tr('精翻'))
        self.refine_check.setObjectName('translationRefine')
        self.refine_check.setToolTip(tr('直译 → 反思 → 润色：每批多发两次请求，译文更自然；'
                                        '润色后没通过检查的句子保留直译。不勾就是原来的一步翻译'))
        self.refine_check.setChecked(self.project.generation_metadata.get('translation_mode') == 'refined')
        row.addWidget(self.refine_check)
        layout.addWidget(self.style_section)
        self._refresh_style()

        # -- 3 让 AI 更懂这部作品（默认收起） ---------------------------------
        self.advanced_section = QWidget()
        section = QVBoxLayout(self.advanced_section)
        section.setContentsMargins(0, 0, 0, 0)
        section.setSpacing(10)
        self.advanced_toggle = LayoutButton()
        self.advanced_toggle.setObjectName('translationSectionToggle')
        self.advanced_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle_row = self._header_row(self.advanced_toggle, 3, '让 AI 更懂这部作品')
        toggle_row.addWidget(chip(tr('可选')))
        toggle_row.addStretch(1)
        self.context_chip, self.terms_chip = chip(), chip()
        toggle_row.addWidget(self.context_chip)
        toggle_row.addWidget(self.terms_chip)
        self.advanced_caret = passive(QLabel())
        toggle_row.addWidget(self.advanced_caret)
        self.advanced_toggle.clicked.connect(self._toggle_advanced)
        section.addWidget(self.advanced_toggle)
        self.advanced = QFrame()
        self.advanced.setObjectName('translationAdvanced')
        inner = QVBoxLayout(self.advanced)
        inner.setContentsMargins(14, 12, 14, 14)
        inner.setSpacing(10)
        self.context = QLineEdit(str(self.project.generation_metadata.get("translation_context")
                                     or getattr(page, "_content_name", "") or ""))
        self.context.setObjectName('translationContext')
        bind_text(self.context, '背景（可选）：作品 / 游戏名、角色关系，帮助译名一致', property='placeholderText')
        inner.addWidget(self.context)
        from ..glossary.translation_terms_ui import project_widget
        self.term_libraries = project_widget(page, self, choices=lambda: dict(source=self._language or '', target=self._target()))
        self.term_libraries.summary.setObjectName('translationLibText')
        self.term_libraries.manage.setObjectName('translationSecondary')
        self.term_libraries.manage.clicked.connect(self._libraries_changed)
        inner.addWidget(self._library_row('ph.book-open', self.term_libraries))
        self.source_terms_label = QLabel(self._source_terms_text())
        self.source_terms_label.setObjectName('translationLibText')
        self.source_terms_label.setWordWrap(True)
        inner.addWidget(self._library_row('ph.check-bold', self.source_terms_label))
        self.glossary = QPlainTextEdit()
        self.glossary.setObjectName('translationGlossary')
        self.glossary.setMaximumHeight(90)
        self._glossary_hint()
        pairs = self.project.generation_metadata.get("translation_glossary") or []
        self.glossary.setPlainText("\n".join(f"{a} = {b}" for a, b in pairs if a and b))
        inner.addWidget(self.glossary)
        self.advanced.hide()
        section.addWidget(self.advanced)
        layout.addWidget(self.advanced_section)
        self.context.textChanged.connect(self._refresh_advanced_summary)
        self.glossary.textChanged.connect(self._refresh_advanced_summary)

        # -- 翻译中 -----------------------------------------------------------
        self.run_box = QFrame()
        self.run_box.setObjectName('translationRunBox')
        run = QVBoxLayout(self.run_box)
        run.setContentsMargins(16, 14, 16, 14)
        run.setSpacing(10)
        run_top = QHBoxLayout()
        run_top.setSpacing(10)
        self.run_percent = QLabel('0%')
        self.run_percent.setObjectName('translationRunPercent')
        self.run_detail = QLabel()
        self.run_detail.setObjectName('translationRunDetail')
        self.run_detail.setWordWrap(True)
        run_top.addWidget(self.run_percent, 0, Qt.AlignmentFlag.AlignBottom)
        run_top.addWidget(self.run_detail, 1, Qt.AlignmentFlag.AlignBottom)
        run.addLayout(run_top)
        self.progress = QProgressBar()
        self.progress.setObjectName('translationProgress')
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        run.addWidget(self.progress)
        run_hint = QLabel()
        run_hint.setObjectName('translationHint')
        run_hint.setWordWrap(True)
        bind_text(run_hint, '可以先去编辑别的字幕；结束后一起写入，期间改过的字幕不会被覆盖。')
        run.addWidget(run_hint)
        self.run_box.hide()
        layout.addWidget(self.run_box)

        # -- 结果 / 提示 --------------------------------------------------------
        self.result_card = QFrame()
        self.result_card.setObjectName('translationResultCard')
        result = QVBoxLayout(self.result_card)
        result.setContentsMargins(16, 12, 16, 14)
        result.setSpacing(6)
        title_row = QHBoxLayout()
        title_row.setSpacing(12)
        self.result_title = QLabel()
        self.result_title.setObjectName('translationResultTitle')
        self.result_title.setWordWrap(True)
        self.result_time = QLabel()
        self.result_time.setObjectName('translationResultTime')
        title_row.addWidget(self.result_title, 1)
        title_row.addWidget(self.result_time, 0, Qt.AlignmentFlag.AlignTop)
        self.run_numbers = RunNumbers()
        # 2026-12-23: the numbers of a run and of the project are two things; one line says why they differ.
        self.run_note = QLabel()
        self.run_note.setObjectName('translationStatus')
        self.run_note.setWordWrap(True)
        self.run_note.hide()
        self.status = QLabel()
        self.status.setObjectName('translationStatus')
        self.status.setWordWrap(True)
        self.accept_suggestions_button = QPushButton(tr("用 AI 结果替换这些人工译文"))
        self.accept_suggestions_button.setObjectName('translationSecondary')
        self.accept_suggestions_button.hide()
        self.accept_suggestions_button.clicked.connect(self._accept_suggestions)
        result.addLayout(title_row)
        result.addWidget(self.run_numbers)
        result.addWidget(self.run_note)
        result.addWidget(self.status)
        result.addWidget(self.accept_suggestions_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.result_card.hide()
        self._outcome.addWidget(self.result_card)

        # -- 4 这个工程翻到哪了 -------------------------------------------------
        self.overview = QWidget()
        section = QVBoxLayout(self.overview)
        section.setContentsMargins(0, 0, 0, 0)
        section.setSpacing(10)
        section.addWidget(self._section_header(4, '这个工程翻到哪了'))
        self.status_bar = StatusBar()
        section.addWidget(self.status_bar)
        self.counts = QLabel()
        self.counts.setObjectName('translationLegend')
        self.counts.setTextFormat(Qt.TextFormat.RichText)
        self.counts.setWordWrap(True)
        section.addWidget(self.counts)
        # 2026-10-27 (user): in a long video one failed line was impossible to find.
        self.news = QLabel()                              # what 重新检查 found, also when nothing is left to list
        self.news.setObjectName('translationNews')
        self.news.setWordWrap(True)
        self.news.hide()
        self._outcome.addWidget(self.news)
        self.failed_box, self.review_box = IssuePanel(theme, 'failed'), IssuePanel(theme, 'review')
        for panel in (self.failed_box, self.review_box):
            panel.locate.connect(lambda cue_id, panel=panel: self._locate(panel, cue_id))
            panel.adopt.connect(lambda cue_id, panel=panel: self._adopt(panel, cue_id))
            panel.edit.connect(lambda cue_id, panel=panel: self._edit(panel, cue_id))
            panel.retry.connect(self._retry)
            panel.recheck.connect(self._recheck)
            panel.keep.connect(self._keep_present)
            panel.resized.connect(self._fit_height)
            self._outcome.addWidget(panel)
        self.failed_title, self.failed_note = self.failed_box.title, self.failed_box.note
        self.locate_failed_button = self.failed_box.locate_button
        self._job = None                                  # the running run's answers on disk
        self._retry_ids = None                            # only these, when the run repeats failed captions
        self._run = None                                  # numbers of the last run, see _remember_run
        # An edit, an undo or a caption fixed by hand changes the numbers here without reopening the window.
        self._stale = QTimer(self)
        self._stale.setSingleShot(True)
        self._stale.setInterval(150)
        self._stale.timeout.connect(self._refresh_if_stale)
        stack = getattr(page, 'undo_stack', None)
        if stack is not None:
            stack.indexChanged.connect(self._project_edited)
        locks = getattr(getattr(page, 'timeline', None), 'subtitle_lock_changed', None)
        if locks is not None:
            locks.connect(self._project_edited)           # not an undo step
        self._skipped_locked = 0                          # captions the last run left out for their lock
        layout.addWidget(self.overview)

        # -- 请求日志与用量（默认收起） -------------------------------------------
        self.log_toggle = QPushButton()
        self.log_toggle.setObjectName('translationLogToggle')
        self.log_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_toggle.setIcon(colored_icon('ph.list-bullets', theme.text_muted))
        self.log_toggle.clicked.connect(self._toggle_log)
        self.log_panel = QWidget()
        log = QVBoxLayout(self.log_panel)
        log.setContentsMargins(0, 0, 0, 0)
        log.setSpacing(6)
        self.log_note = QLabel(tr("请求日志只保留批次、用量与验证摘要；要分享字幕内容，请在「回报问题」中选择。"))
        self.log_note.setObjectName('translationHint')
        self.log_note.setWordWrap(True)
        self.request_log = QPlainTextEdit()
        self.request_log.setObjectName('translationLog')
        self.request_log.setReadOnly(True)
        self.request_log.setMaximumBlockCount(1000)
        self.request_log.setFixedHeight(125)
        self.request_log.setPlaceholderText(tr("开始后显示每批请求、耗时、用量、失败原因和重试过程。"))
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.copy_log_button = QPushButton(tr("复制请求日志"))
        self.copy_log_button.setObjectName('translationSecondary')
        self.copy_log_button.setIcon(colored_icon('ph.copy', theme.text))
        self.copy_log_button.setEnabled(False)
        self.copy_log_button.clicked.connect(self._copy_log)
        self.usage_button = QPushButton(tr('用量与估算费用'))
        self.usage_button.setObjectName('translationSecondary')
        self.usage_button.clicked.connect(self._show_usage)
        tools.addWidget(self.copy_log_button)
        tools.addWidget(self.usage_button)
        tools.addStretch(1)
        self._usage_task_id = ''
        log.addLayout(tools)
        log.addWidget(self.request_log)
        log.addWidget(self.log_note)
        self.log_panel.hide()
        layout.addWidget(self.log_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.log_panel)
        layout.addStretch(1)  # spare height stays below the steps

        # -- footer: which service, start / close --------------------------------
        footer = QFrame()
        footer.setObjectName('translationFooter')
        self._footer_layout = QHBoxLayout(footer)
        self._footer_layout.setContentsMargins(24, 12, 24, 16)
        self._footer_layout.setSpacing(8)
        status_row = QHBoxLayout()
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.service_dot = QLabel()
        self.service_dot.setObjectName('translationServiceDot')
        self.service_dot.setFixedSize(8, 8)
        self.service = QLabel()
        self.service.setObjectName("translationService")
        # 2026-11-11 (user: the service name was cut off): it wraps onto a second line instead.
        self.service.setWordWrap(True)
        self.service.setMinimumWidth(150)
        self.service.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.settings_button = QPushButton(tr('更换'))
        self.settings_button.setObjectName('translationLink')
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.setToolTip(tr('前往设置：AI 文字翻译服务 / API Key'))
        self.settings_button.clicked.connect(self._go_to_settings)
        self.engine_button = QPushButton()          # 2026-12-20: the AI service or Hy-MT3 on this computer
        self.engine_button.setObjectName('translationLink')
        self.engine_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.engine_button, '选 AI 文字服务，或者在这台电脑上用 Hy-MT3 翻译', property='toolTip')
        self.engine_button.clicked.connect(self._choose_engine)
        self.start_button = QPushButton(tr("开始翻译"))
        self.start_button.setObjectName("translationStart")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._start_scope)
        self.cancel_button = QPushButton(tr("关闭"))
        self.cancel_button.setObjectName('translationClose')
        self.cancel_button.clicked.connect(self._cancel_or_close)
        status_row.addWidget(self.service_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_row.addSpacing(2)
        status_row.addWidget(self.service, 1)
        self._footer_layout.addLayout(status_row, 1)
        self._footer_layout.addLayout(buttons)
        buttons.addWidget(self.settings_button)
        buttons.addWidget(self.engine_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.start_button)
        outer.addWidget(footer)
        self._footer = footer

        self._show_engine()
        self._refresh_counts()
        self._recheck(opening=True)
        self._show_earlier_run()
        self._refresh_target_flag()
        self._refresh_advanced_summary()
        self._refresh_log_toggle()
        self.script.currentIndexChanged.connect(self._target_changed)
        self._fit_height()

    def _refresh_style(self) -> None:
        from ..subtitle_rules.translation_styles import shown_prompt
        name = self._style.get('name') or ''
        self.style_pill.setText(str(tr(name)) if self._style.get('builtin') else name)
        self.style_peek.setText(shown_prompt(self._style))

    def _open_styles(self) -> None:
        from ..subtitle_rules.translation_styles import find_style
        from .translation_style_dialog import TranslationStyleDialog
        dialog = TranslationStyleDialog(self.page, self, target=self._target(), current=self._style,
                                        game_context=self.context.text().strip(),
                                        glossary_pairs=parse_glossary(self.glossary.toPlainText()))
        accepted = dialog.exec()
        if accepted and dialog.chosen:
            self._style = dict(dialog.chosen)
        else:   # closed without choosing: the current style may still have been renamed, edited or deleted
            self._style = find_style(self._style.get('id'), self._target()) or find_style('standard')
        dialog.deleteLater()
        self._refresh_style()
        self._fit_height()

    def _go_to_settings(self):
        from .translation_actions import open_translation_settings
        open_translation_settings(self)

    def _show_usage(self):
        from .usage_dialog import open_usage
        open_usage(self, project=self.project, task_id=self._usage_task_id)

    # -- layout pieces -------------------------------------------------------
    def _language_pill(self, flag_text: str, *, target: bool):
        pill = QFrame()
        pill.setObjectName('translationLangPill')
        pill.setProperty('target', target)
        row = QHBoxLayout(pill)
        row.setContentsMargins(7, 6, 16, 6)
        row.setSpacing(8)
        flag = QLabel(flag_text)
        flag.setObjectName('translationLangFlag')
        flag.setProperty('target', target)
        flag.setFixedSize(30, 30)
        flag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(flag)
        return pill, flag

    @staticmethod
    def _header_row(owner: QWidget, number: int, title: str) -> QHBoxLayout:
        """Step badge + title at x = 0 of ``owner``: the three steps line up (2026-11-11 user)."""
        row = QHBoxLayout(owner)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        label = passive(QLabel())
        label.setObjectName('translationSectionTitle')
        bind_text(label, title)
        row.addWidget(step_badge(number))
        row.addWidget(label)
        return row

    def _section_header(self, number: int, title: str) -> QWidget:
        header = QWidget()
        header.setObjectName('translationSectionHeader')
        self._header_row(header, number, title).addStretch(1)
        return header

    def _library_row(self, icon: str, content: QWidget) -> QFrame:
        from ..design.themed_icons import colored_icon
        frame = QFrame()
        frame.setObjectName('translationLibRow')
        row = QHBoxLayout(frame)
        row.setContentsMargins(12, 8, 8, 8)
        row.setSpacing(10)
        glyph = QLabel()
        glyph.setPixmap(colored_icon(icon, self._theme.text_secondary).pixmap(16, 16))
        row.addWidget(glyph, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(content, 1)
        return frame

    def _toggle_advanced(self) -> None:
        self.advanced.setVisible(self.advanced.isHidden())
        self._refresh_advanced_summary()
        self._fit_height()

    def _source_terms_text(self) -> str:
        import subtitle_core as legacy
        catalog = {str(row['id']): str(row['name']) for row in legacy.glossary_catalog()}
        names = '、'.join(catalog.get(identity, identity) for identity in self.project.glossary_ids) or tr('未选择')
        if not self.project.generation_metadata.get('source_glossary_enabled', True):
            names = tr('已关闭') + ' · ' + names
        return tr('原文校对术语库') + '：' + names

    def _libraries_changed(self) -> None:
        self.source_terms_label.setText(self._source_terms_text())
        self._refresh_advanced_summary()

    def _refresh_advanced_summary(self) -> None:
        from ..design.themed_icons import colored_icon
        from ..glossary.translation_terms import normalize, policy_of
        opened = not self.advanced.isHidden()
        self.advanced_caret.setPixmap(colored_icon('ph.caret-up' if opened else 'ph.caret-down',
                                                   self._theme.text_muted).pixmap(14, 14))
        self.context_chip.setVisible(not opened)
        self.terms_chip.setVisible(not opened)
        bind_text(self.context_chip, '背景 已填' if self.context.text().strip() else '背景 未填')
        try:
            policy = normalize(policy_of(self.project))
            libraries = len(policy['selected_ids']) if policy['enabled'] else 0
        except Exception:  # noqa: BLE001 - only a summary chip
            libraries = 0
        libraries += len(self.project.glossary_ids or ()) if self.project.generation_metadata.get(
            'source_glossary_enabled', True) else 0
        if libraries or parse_glossary(self.glossary.toPlainText()):
            bind_text(self.terms_chip, '术语 已设')
        else:
            bind_text(self.terms_chip, '术语库 未选')

    def _toggle_log(self) -> None:
        self.log_panel.setVisible(self.log_panel.isHidden())
        self._refresh_log_toggle()
        self._fit_height()

    def _refresh_log_toggle(self) -> None:
        lines = self.request_log.blockCount() if self.request_log.toPlainText() else 0
        arrow = '▴' if not self.log_panel.isHidden() else '▾'
        if lines:
            bind_text(self.log_toggle, '请求日志与用量 · {count} 行 {arrow}', count=lines, arrow=arrow)
        else:
            bind_text(self.log_toggle, '请求日志与用量 {arrow}', arrow=arrow)

    def _refresh_target_flag(self) -> None:
        self.target_flag.setText(_flag_text(self._target()))

    def _refresh_start_label(self) -> None:
        card = next((card for card in self.scope_buttons.values() if card.isChecked()), None)
        bind_text(self.start_button, '开始翻译 · {count} 条', count=card.count() if card is not None else 0)
        held = getattr(self, '_locked_by_scope', {}).get(card, 0)
        self.start_button.setToolTip(tr('跳过锁定的字幕 {count} 条', count=held) if held else '')

    SHADOW = 14                                          # room around the round card for its soft shadow
    RADIUS = 26

    def _drag_window(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle() is not None:
            self.windowHandle().startSystemMove()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        card = QRectF(self._card.geometry()) if hasattr(self, '_card') else QRectF(self.rect())
        for spread, alpha in ((14, 14), (9, 22), (4, 34)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(card.adjusted(-spread / 2, -spread / 2 + 3, spread / 2, spread / 2 + 5),
                                    self.RADIUS + spread / 2, self.RADIUS + spread / 2)
        painter.end()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        # Sizes before the first show predate the style sheet's fonts and paddings.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._fit_height)

    def _fit_height(self) -> None:
        """Grow to the content, at most the screen's free height; the steps scroll beyond that."""
        if not hasattr(self, '_footer'):
            return
        def height(widget, width):
            # Wrapped labels: the height at the real width, not the size hint's guess.
            layout = widget.layout()
            if layout is not None and layout.hasHeightForWidth():
                return layout.totalHeightForWidth(width)
            return widget.sizeHint().height()

        width = max(self.width(), self.minimumWidth())
        inner = width - 2 * self.SHADOW
        wanted = (height(self._header, inner) + height(self._body, inner) + height(self._footer, inner) + 2
                  + 2 * self.SHADOW)
        screen = self.screen() or QApplication.primaryScreen()
        limit = screen.availableGeometry().height() - 80 if screen is not None else wanted
        self.resize(max(self.width(), self.minimumWidth()), max(360, min(wanted, limit)))
        if screen is not None and self.isVisible():       # it grew downwards: the buttons stay on the screen
            below = self.geometry().bottom() - screen.availableGeometry().bottom()
            if below > 0:
                self.move(self.x(), max(screen.availableGeometry().top(), self.y() - below))

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _set_phase(self, phase: str) -> None:
        """idle / run / done: what the dialog shows around the same controls."""
        self._phase = phase
        running = phase == 'run'
        for widget in (self.scope_section, self.style_section, self.advanced_section, self.overview):
            widget.setVisible(not running)
        for panel in (self.failed_box, self.review_box):
            panel.setVisible(not running and bool(panel.ids))
        self.run_box.setVisible(running)
        self.start_button.setVisible(not running)
        if running:
            self.result_card.hide()
            self.news.hide()
            self.failed_box.say()
            self.review_box.say()
            self.run_percent.setText('0%')
        self.cancel_button.setProperty('stop', running)
        bind_text(self.cancel_button, '停止' if running else '关闭')
        self._repolish(self.cancel_button)
        self._fit_height()

    def _show_result(self, tone: str, title: str, **values) -> None:
        """The card above the overview: ``tone`` ok / bad / info, ``self.status`` holds the details."""
        self.result_card.setProperty('tone', tone)
        bind_text(self.result_title, title, **values)
        self.status.setVisible(bool(self.status.text()))
        self._show_run_numbers()
        self._repolish(self.result_card)
        for child in self.result_card.findChildren(QLabel):
            self._repolish(child)
        self.result_card.show()
        self._fit_height()
        self._scroll.verticalScrollBar().setValue(0)

    # -- state -------------------------------------------------------------
    def _target(self) -> str:
        return str(self.script.currentData() or "zh-Hans")

    def _target_changed(self, _index: int) -> None:
        from ..subtitle_rules.translation_styles import find_style
        # 台湾用语 exists for 繁體中文 only: a style that does not fit the new language falls back to 标准.
        self._style = find_style(self._style.get('id'), self._target()) or find_style('standard')
        self._refresh_style()
        self._glossary_hint()
        self._refresh_target_flag()
        self._refresh_counts()

    def _glossary_hint(self) -> None:
        chinese_target = self._target() in ("zh-Hans", "zh-Hant")
        if chinese_target and self._language == "en":
            hint = '术语对照（可选，每行一条）：英文 = 中文，例如 Paimon = 派蒙'
        elif chinese_target and self._language == "ko":
            hint = '术语对照（可选，每行一条）：韩文 = 中文，例如 페이몬 = 派蒙'
        elif chinese_target and _european_label(self._language):
            hint = '术语对照（可选，每行一条）：原文 = 中文，例如 Paimon = 派蒙'
        elif chinese_target:
            hint = '术语对照（可选，每行一条）：日文 = 中文，例如 ゆっこ = 由子'
        else:
            hint = '术语对照（可选，每行一条）：原文 = 译文，例如 派蒙 = Paimon'
        bind_text(self.glossary, hint, property='placeholderText')

    @property
    def _failed_ids(self) -> list[str]:
        return self.failed_box.ids

    def _project_edited(self, *_args) -> None:
        if self._thread is None:
            self._stale.start()

    def _refresh_if_stale(self) -> None:
        if self._thread is None and self._owns_project():
            self._refresh_counts()
            self._fit_height()

    def _refresh_counts(self) -> None:
        """Everything that says how the project stands now, from one look at the project."""
        from .translation_actions import present_state
        self._stale.stop()
        run = self._result if getattr(self._result, 'target', None) == self._target() else None
        from .translation_actions import locked_captions, project_ids
        locked = locked_captions(self.page, self.project)
        state = present_state(self.project, self._target(), attempted=getattr(run, 'failed', None) or (), locked=locked)
        counts, reachable, t = state.counts, state.open, self._theme
        colors = {"untranslated": t.text_muted, "done": t.success, "manual": t.accent_text,
                  "needs_update": t.warning, "review": t.text_secondary, "failed": t.danger}
        self.counts.setText("&nbsp;&nbsp;&nbsp;".join(
            f'<span style="color:{colors[key]}">●</span>&nbsp;{tr(label)}&nbsp;<b>{counts[key]}</b>'
            for key, label in STATUS_LABELS if key != "review" or counts[key]))
        self.status_bar.set_segments([(counts[key], colors[key])
                                      for key in ("done", "manual", "needs_update", "review", "failed")], t.selected,
                                     counts["untranslated"])
        pending = sum(reachable[key] for key in ("untranslated", "failed", "needs_update"))
        detail = tr("失败 {failed} · 未译 {untranslated} · 需更新 {update}", failed=reachable["failed"],
                    untranslated=reachable["untranslated"], update=reachable["needs_update"])
        if counts["review"]:
            # Finished captions: a new translation of 待处理 leaves them alone, so the big number does too.
            detail += ' · ' + str(tr("另有 {count} 条待复核", count=counts["review"]))
        if self._thread is None:
            from ..subtitle_rules.translation_jobs import recovery_items
            recovery = recovery_items(self.project, self._target())
            if recovery['ready']:
                detail += ' · ' + str(tr("{count} 条上次已翻好，设置没变就直接使用", count=len(recovery['ready'])))
            if recovery['verify']:
                detail += ' · ' + str(tr("{count} 条回复待本机校验", count=len(recovery['verify'])))
            if recovery['unknown']:
                detail += ' · ' + str(tr("{count} 条结果待核对，暂勿重发", count=len(recovery['unknown'])))
        self.scope_buttons["pending"].set_values(pending, detail)
        shut = sum(counts.values()) - sum(reachable.values())
        self._locked_by_scope = {self.scope_buttons["all"]: shut}
        self.scope_buttons["all"].set_values(sum(reachable.values()), tr("人工译文会保留；锁住的 {count} 条不翻", count=shut)
                                             if shut else tr("人工译文会保留"))
        if self._selected:
            shut = len(locked.intersection(project_ids(self.project, self._selected)))
            self._locked_by_scope[self.scope_buttons["selected"]] = shut
            self.scope_buttons["selected"].set_values(len(self._selected) - shut, tr("锁住的 {count} 条不翻", count=shut)
                                                      if shut else tr("时间轴上选中的"))
        self._refresh_start_label()
        self._refresh_issues(state)
        self._refresh_run_note()

    def _cue_number(self, cue_id: str) -> str:
        """The caption's number in the workbench list (#), else its id."""
        index = (getattr(self.page, "_cue_jump_index", None) or {}).get(str(cue_id))
        return str(index + 1) if index is not None else str(cue_id)

    def _issue_rows(self, rows) -> list[dict]:
        from .studio_cue_table import _speaker_name
        wanted = {row['id'] for row in rows}
        cues = {cue.id: cue for cue in self.project.cues if cue.id in wanted} if wanted else {}
        return [dict(row, number=self._cue_number(row['id']), start_ms=cues[row['id']].start_ms,
                     speaker=_speaker_name(self.project, cues[row['id']].speaker_id))
                for row in rows if row['id'] in cues]

    def _refresh_issues(self, state) -> None:
        self.failed_box.set_rows(self._issue_rows(state.failed))
        self.review_box.set_rows(self._issue_rows(state.review))
        def big(count, colour):
            return f'<b style="color:{colour}; font-size:15px">{count}</b>'
        if state.review:
            self.review_box.title.setText(str(tr('{count} 条译文待复核',
                                                 count=big(len(state.review), self._theme.warning))))
            bind_text(self.review_box.note, '数字的写法没法自动判断对错，译文已经写入，请看一眼。')
        failed = self.failed_box.rows.rows
        if not failed:
            return
        self.failed_title.setText(str(tr('{count} 条没翻成功', count=big(len(failed), self._theme.danger))))
        def described(row):
            text = f"#{row['number']} {tr(failure_reason(row['reason']))}"
            kind, _, names = row['reason'].partition(":")
            names = names.strip() if kind == "terminology_mismatch" else ""
            return f"{text}（{names if len(names) <= 40 else names[:39] + '…'}）" if names else text
        items = " · ".join(described(row) for row in failed[:3])
        if len(failed) > 3:
            items += " · " + tr("等 {count} 条", count=len(failed))
        if any(row['kept'] for row in failed):
            bind_text(self.failed_note, "失败的字幕：{items}。原来的译文还在", items=items)
        else:
            bind_text(self.failed_note, "失败的字幕：{items}", items=items)

    # -- one failed caption --------------------------------------------------
    def _locate(self, panel, cue_id: str) -> None:
        """Go to the caption in the workbench and open what is known about it; the dialog stays open."""
        if not self._owns_project():
            return
        from .translation_actions import locate_caption
        said = locate_caption(self.page, cue_id)
        for other in (self.failed_box, self.review_box):
            other.say()
        panel.open(cue_id)
        if said:
            panel.say('{what}。', what=said)
            self._fit_height()
        QTimer.singleShot(0, panel, lambda: self._bring_into_view(panel))      # its new height is known then

    def _bring_into_view(self, panel) -> None:
        """A low screen: the caption's details if they fit, the heading with 下一条 in any case."""
        self._scroll.ensureWidgetVisible(panel.detail, 0, 8)
        self._scroll.ensureWidgetVisible(panel.title, 0, 24)

    def _locked(self, panel, cue_id: str) -> bool:
        from .translation_actions import locked_captions
        if not locked_captions(self.page, self.project, (cue_id,)):
            return False
        panel.say('这条字幕所在的轨道已锁定，没有改动；先解锁再试。')
        self._fit_height()
        return True

    def _write(self, before, after, cue_ids, label: str) -> bool:
        """One undo step. The numbers and the lists follow at once."""
        from .studio_bilingual import ApplyTranslationSnapshotCommand
        command = ApplyTranslationSnapshotCommand(self.project, before, after, cue_ids, label=label,
                                                  refresh_text_ids=cue_ids)
        outcome = command.outcome                          # the stack may delete a failed command
        self._submit(command, outcome)
        self._refresh_counts()
        return bool(outcome['applied'])

    def _submit(self, command, outcome) -> None:
        """A refused write is told here: raised out of a finished run it would take the paid answers along."""
        try:
            self.page.undo_stack.push(command)
        except (RuntimeError, ValueError) as error:
            outcome.update(applied=False, error=error)
            state = getattr(self.page, 'save_state', None)
            if state is not None:
                state.setText(tr("翻译结果未写入：{error}", error=str(error)))

    def _adopt(self, panel, cue_id: str) -> None:
        """The person says this text is right: the refused candidate, or a finished one with unsure numbers."""
        if self._thread is not None or not self._owns_project() or self._locked(panel, cue_id):
            return
        from ..subtitle_rules.translation_failures import adopt
        row, text = panel.row(cue_id), None
        if row is None:
            return
        if panel is self.review_box:
            text = str((read_value(self.project, 'generation_metadata', 'translations') or {}).get(cue_id) or '')
        before, after = adopt(self.project, cue_id, text, commit=False)
        if self._write(before, after, (cue_id,), tr('采用译文')):
            if panel is self.review_box:
                panel.say('#{number} 已确认，算作人工译文；可以撤销。', number=row['number'])
            else:
                panel.say('#{number} 已采用，算作人工译文；可以撤销。', number=row['number'])
        self._fit_height()

    def _edit(self, panel, cue_id: str) -> None:
        if self._thread is not None or not self._owns_project() or self._locked(panel, cue_id):
            return
        from .studio_translation_edit import edit_candidate
        row = panel.row(cue_id)
        if row is not None and not edit_candidate(self.page, cue_id, row['candidate'] if panel is self.failed_box else ''):
            panel.say('没能打开这条字幕的译文编辑框。')
            self._fit_height()

    def _retry(self, cue_ids) -> None:
        """Send these failed captions again and nothing else."""
        if self._thread is not None or not self._owns_project():
            return
        from .translation_actions import locked_captions
        locked = locked_captions(self.page, self.project, cue_ids)
        wanted = [cue_id for cue_id in cue_ids if cue_id not in locked]
        if not wanted:
            self.failed_box.say('这些字幕所在的轨道已锁定，没有发送；先解锁再试。')
            self._fit_height()
            return
        self._retry_ids = wanted
        self._start()

    def _keep_present(self, cue_ids) -> None:
        """The person is content with the text these captions still have."""
        if self._thread is not None or not self._owns_project():
            return
        from ..subtitle_rules.translation_failures import keep_present
        from .translation_actions import locked_captions
        locked = locked_captions(self.page, self.project, cue_ids)
        numbers = {row['id']: row['number'] for row in self.failed_box.rows.rows}
        before, after, ids = keep_present(self.project, [cue_id for cue_id in cue_ids if cue_id not in locked],
                                          commit=False)
        if not ids:
            if locked:
                self.failed_box.say('这条字幕所在的轨道已锁定，没有改动；先解锁再试。')
        elif self._write(before, after, ids, tr('保留现在的译文')):
            if len(ids) == 1:
                self._tell('#{number} 保留了现在的译文；可以撤销。', number=numbers.get(ids[0], ids[0]))
            else:
                self._tell('{count} 条保留了现在的译文；可以撤销。', count=len(ids))
        self._fit_height()

    def _tell(self, text: str, **values) -> None:
        """News about the failed list; on its own line only when that list is gone."""
        left = bool(self._failed_ids)
        self.news.setVisible(not left)
        if left:
            self.failed_box.say(text, **values)
        else:
            bind_text(self.news, text, **values)

    def _recheck(self, *, opening=False) -> None:
        """Look at the refused answers again with today's rules: free, and nothing is sent.

        Opening the window only writes when nothing is lost by it: a new step would clear what can still be
        redone, and a caption whose check was undone in this session stays as the person left it.
        """
        kept = [row for row in self.failed_box.rows.rows if row['candidate']]
        if not kept or self._thread is not None or not self._owns_project() or opening and self.page.undo_stack.canRedo():
            return
        written = getattr(self.page, '_rechecked_captions', None) or set()
        project_id = self.project.project_id
        from ..subtitle_rules.subtitle_translation import RECORDS_KEY, RENDER_KEY
        from ..subtitle_rules.translation_failures import NUMBER, recheck
        from .translation_actions import locked_captions
        before, after, passed = recheck(self.project, target=self._target(), commit=False)
        locked = locked_captions(self.page, self.project, passed)
        undone = {cue_id for cue_id in passed if (project_id, cue_id) in written} if opening else set()
        locked |= undone
        for key, part in ((RECORDS_KEY, 'records'), (RENDER_KEY, None)):
            for cue_id in locked:              # these keep what they have
                old, new = ((state.get(key) or {}).get(part, {}) if part else state.get(key) or {}
                            for state in (before, after))
                if cue_id in old:
                    new[cue_id] = old[cue_id]
                else:
                    new.pop(cue_id, None)
        kinds = {row['id']: row['kind'] for row in kept}
        passed = [cue_id for cue_id in passed if cue_id not in locked]
        if passed and self._write(before, after, passed, tr('重新检查译文')):
            self.page._rechecked_captions = written | {(project_id, cue_id) for cue_id in passed}
            text = ('重新检查了 {count} 条留下的译文：{passed} 条通过，已经写入（数字写法不同，数值相同）。'
                    if all(kinds.get(cue_id) == NUMBER for cue_id in passed) else
                    '重新检查了 {count} 条留下的译文：{passed} 条通过，已经写入。')
        else:
            if undone:
                return
            text = '重新检查了 {count} 条留下的译文：没有新通过的。'
        self._tell(text, count=max(len(kept), len(passed)), passed=len(passed))
        self._fit_height()

    # -- the last run, next to how things stand now ----------------------------
    def _remember_run(self, *, total, done, failed, manual, at, target, ids=None) -> None:
        self._run = dict(total=max(total, done + failed + manual), done=done, failed=failed, manual=manual,
                         at=at, target=target, ids=ids)

    def _show_earlier_run(self) -> None:
        """The window was opened again, maybe on a saved project: what the last run did is in its records."""
        from datetime import datetime
        container = read_value(self.project, 'generation_metadata', 'translation_records') or {}
        entry = next((row for row in reversed(container.get('history') or ())
                      if row.get('kind') == 'ai' and row.get('requested')), None)
        if entry is None or entry.get('target') != self._target():
            return
        try:
            at = datetime.fromisoformat(str(entry.get('at'))).astimezone()
        except ValueError:
            at = None
        self._remember_run(total=int(entry['requested']), done=int(entry.get('succeeded') or 0),
                           failed=int(entry.get('failed') or 0), at=at, target=entry['target'],
                           manual=max(int(entry.get('suggestions') or 0), int(entry.get('skipped_manual') or 0)))
        run = self._run
        if run['failed'] or run['total'] > run['done'] + run['manual'] or self._failed_ids:
            self._show_result('info', '上次翻译的结果')

    def _show_run_numbers(self) -> None:
        run = self._run
        self.run_numbers.setVisible(run is not None)
        self.result_time.setVisible(run is not None and run['at'] is not None)
        if run is None:
            self.run_note.hide()
            return
        self.run_numbers.set_values(run)
        if run['at'] is not None:
            from datetime import datetime
            at = run['at']
            if at.date() == datetime.now().astimezone().date():
                bind_text(self.result_time, '今天 {time}', time=f'{at:%H:%M}')
            else:
                self.result_time.setText(f'{at:%m-%d %H:%M}')
        self._refresh_run_note()

    def _refresh_run_note(self) -> None:
        """Why the failures of that run and the failures now are two numbers, when they are."""
        run, now = self._run, self._failed_ids
        self.run_note.hide()
        if run is None or run['target'] != self._target():
            return
        if run['ids'] is not None:
            fixed, older = len(run['ids'] - set(now)), len(set(now) - run['ids'])
        else:
            fixed, older = max(0, run['failed'] - len(now)), max(0, len(now) - run['failed'])
        if not fixed and not older:
            return
        values = dict(run=run['failed'], fixed=fixed, older=older, now=len(now))
        if fixed and older:
            text = '这轮失败的 {run} 条里，{fixed} 条后来处理好了；另有 {older} 条是更早留下的，现在共 {now} 条。'
        elif fixed and now:
            text = '这轮失败的 {run} 条里，{fixed} 条后来处理好了，现在还剩 {now} 条。'
        elif fixed:
            text = '这轮失败的 {run} 条后来都处理好了。'
        elif run['failed']:
            text = '除了这轮失败的 {run} 条，还有 {older} 条是更早留下的，现在共 {now} 条。'
        else:
            text = '这轮没有失败；下面的 {older} 条是更早留下的。'
        bind_text(self.run_note, text, **values)
        self.run_note.show()

    def _show_engine(self) -> None:
        """Who translates, and what that one can take besides the text."""
        from ..local_models import local_translation
        self._engine_identity, choice = local_translation.selection()
        cloud = self._engine_identity == 'cloud'
        self._provider_ready = self._describe_service() if cloud else self._describe_local(choice)
        self.settings_button.setVisible(cloud and (
            not local_translation.offered() or self.service_dot.property('state') != 'ready'))
        self.engine_button.setVisible(local_translation.offered())
        both = self.settings_button.isVisibleTo(self._footer) and local_translation.offered()
        bind_text(self.engine_button, '用本机翻译' if both else '更换')
        # With both setup links visible, keep the full action row inside the card.
        direction = QHBoxLayout.Direction
        self._footer_layout.setDirection(direction.TopToBottom if both else direction.LeftToRight)
        if self.isVisible():
            self._fit_height()
        self._enable_tone()
        bind_text(self.language_note, '只发字幕文字，不发音频；译文单独保存，原文、说话人和时间都不动。' if cloud
                  else '在这台电脑上翻译，字幕不会发出去；译文单独保存，原文、说话人和时间都不动。')
        if self._language_doubt:
            self.language_note.setText(self.language_note.text() + str(tr(self._language_doubt)))

    def _enable_tone(self) -> None:
        """Hy-MT3 only translates: it takes neither a tone nor a second, polishing pass."""
        from ..local_models import local_translation
        chat = not local_translation.selected()
        self.style_button.setEnabled(chat)
        self.refine_check.setEnabled(chat)
        for widget in (self.style_pill, self.style_peek, self.style_button, self.refine_check):
            widget.setVisible(chat)
        self.local_tone_note.setVisible(not chat)

    def _describe_local(self, choice) -> bool:
        ready = bool(choice and choice.ready)
        if ready:
            bind_text(self.service, '本机 {name} · 离线翻译', name=choice.title)
        else:
            bind_text(self.service, '找不到本机的 {name}，请重新选择', name=choice.title if choice else 'Hy-MT3')
        self.service.setToolTip(str(choice.path) if choice else '')
        self.service_dot.setProperty('state', 'ready' if ready else 'none')
        self._repolish(self.service_dot)
        self.start_button.setEnabled(ready)
        return ready

    def _choose_engine(self) -> None:
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from .translation_engine_dialog import TranslationEngineDialog, download_job
        name, ready = '', False
        try:
            settings = GLOBAL_PROVIDER_REGISTRY.settings()
            selection = GLOBAL_PROVIDER_REGISTRY.selection(settings, stage='polish')
            ready, _source = GLOBAL_PROVIDER_REGISTRY.credential(selection)
            model = str(getattr(selection, 'model', '') or '')
            name = f"{selection.service or selection.provider}{' · ' + model if model else ''}"
        except Exception:  # noqa: BLE001 - shown as "not configured"
            pass
        job = download_job()
        job.changed.connect(self._engine_changed, Qt.ConnectionType.UniqueConnection)
        dialog = TranslationEngineDialog(self, service=name, service_ready=ready)
        dialog.exec()
        wants_settings = dialog.wants_settings
        dialog.deleteLater()
        self._show_engine()
        if wants_settings:
            self._go_to_settings()

    def _engine_changed(self) -> None:
        """A download that went on after its window closed has ended."""
        if self._thread is None:
            self._show_engine()

    def _describe_service(self) -> bool:
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..providers.llm_config import text_ai_key_missing
        missing = False
        try:
            settings = GLOBAL_PROVIDER_REGISTRY.settings()
            selection = GLOBAL_PROVIDER_REGISTRY.selection(settings, stage="polish")
            ready, _source = GLOBAL_PROVIDER_REGISTRY.credential(selection)
            model = str(getattr(selection, "model", "") or "")
            name = f"{selection.service or selection.provider}{' · ' + model if model else ''}"
            missing = not ready and text_ai_key_missing(settings, "polish")
        except Exception:  # noqa: BLE001 - shown to the user as "not configured"
            ready, name = False, ""
        # 2026-11-11: one short line in the footer; the full sentence is the tooltip.
        if ready:
            bind_text(self.service, "{name} · 可能产生费用", name=name)
            bind_text(self.service, "使用已配置的 AI 文字服务：{name}。只发送字幕文字和前后几句上下文（不发送音频），"
                                    "按批请求，可能产生费用；不会改用其他模型。", name=name, property='toolTip')
            bind_text(self.settings_button, '更换')
        elif missing:
            # 2026-10-15: only the key is missing — 开始翻译 stays clickable and explains it.
            bind_text(self.service, '{name} 还没填 API Key', name=name)
            bind_text(self.service, '文字翻译服务 {name} 尚未填写 API Key。请前往“字幕校对”服务设置；不是语音识别 ASR 的 Key。',
                      name=name, property='toolTip')
            bind_text(self.settings_button, '去填写')
        else:
            bind_text(self.service, "还没有配置 AI 文字服务")
            bind_text(self.service, "还没有配置 AI 文字服务：请先在设置中配置“字幕校对”使用的服务，再回来翻译。",
                      property='toolTip')
            bind_text(self.settings_button, '前往设置')
        self.service_dot.setProperty('state', 'ready' if ready else 'missing' if missing else 'none')
        self._repolish(self.service_dot)
        self.start_button.setEnabled(ready or missing)
        return ready or missing

    def _scope_ids(self, project=None):
        from ..subtitle_rules.subtitle_translation import ids_with_status
        project = self.project if project is None else project
        if self._retry_ids is not None:
            return list(self._retry_ids)
        if self.scope_buttons["selected"].isChecked():
            return list(self._selected)
        if self.scope_buttons["all"].isChecked():
            return None
        wanted = ids_with_status(project, {"untranslated", "failed", "needs_update"}, target=self._target())
        extra = set(self._failed_ids).difference(wanted)   # failed again, and the earlier text is still good
        if not extra:
            return wanted
        extra.update(wanted)
        return [cue.id for cue in sorted(project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
                if cue.id in extra]

    # -- run ---------------------------------------------------------------
    def _owns_project(self) -> bool:
        return (not getattr(self.page, '_close_requested', False)
                and self.page.project is self.project
                and getattr(getattr(self.page, 'session', None), 'generation', None) == self._session_generation)

    def _log_disowned_result(self, result=None) -> None:
        from ..diagnostics.studio_events import background_result
        decision = ("discarded_project_changed" if self.page.project is not self.project else
                    "discarded_page_closed" if getattr(self.page, "_close_requested", False) else
                    "discarded_session_changed")
        background_result(getattr(self, "_diagnostic", {}), self.page.project,
                          decision=decision, cancelled=bool(getattr(result, "cancelled", False)),
                          applied_count=0)

    def _start_scope(self) -> None:
        self._retry_ids = None              # 开始翻译 means the range that is shown, not a retry left unfinished
        self._start()

    def _start(self) -> None:
        if self._thread is not None:
            return
        if not self._owns_project():
            self._run = None
            bind_text(self.status, '工程已切换或关闭，请在当前工程重新打开翻译。')
            self._show_result('info', '没有开始')
            return
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..subtitle_rules.subtitle_translation import translation_source
        from copy import copy
        pairs = parse_glossary(self.glossary.toPlainText())
        from ..projects.version_service import snapshot
        snapshot(self.page, "翻译前")
        scope_project = copy(self.project)
        scope_project.generation_metadata = dict(self.project.generation_metadata,
            translation_glossary=[list(pair) for pair in pairs])
        ids = self._scope_ids(scope_project)
        from .translation_actions import locked_captions, project_ids
        source = translation_source(self.project, locked_ids=locked_captions(self.page, self.project))
        eligible = {cue.id for cue in source.cues}
        if ids is not None:
            ids = [cue_id for cue_id in project_ids(self.project, ids) if cue_id in eligible]
        locked = source.locked_ids.intersection(eligible if ids is None else ids)
        self._skipped_locked = len(locked)
        if locked:
            ids = [cue_id for cue_id in (ids if ids is not None else (cue.id for cue in source.cues)) if cue_id not in locked]
        if ids is not None and not ids:
            self._retry_ids = self._run = None
            bind_text(self.status, '这些字幕所在的轨道已锁定，没有发送；先解锁再试。' if locked else
                      "所选内容没有属于本次源语言的待处理原文；独立译文轨道请使用译文校对。")
            self._show_result('info', '没有要翻译的字幕')
            return
        from ..local_models import local_translation
        from ..providers.llm_config import text_ai_key_missing
        identity, choice = local_translation.selection()
        if identity != self._engine_identity or (identity != 'cloud' and not (choice and choice.ready)):
            self._show_engine()
            bind_text(self.status, '翻译引擎已更换或不可用，请重新选择后再翻译。')
            self._show_result('info', '没有开始')
            return
        if choice is None and text_ai_key_missing(GLOBAL_PROVIDER_REGISTRY.settings(), 'polish'):
            self._describe_service()
            self._run = None
            bind_text(self.status, '翻译没有运行：请点击右下角“去填写”填写当前文字服务的 API Key；保存后会检查原文并继续。')
            self._show_result('info', '还差一步：填写 API Key')
            self.settings_button.setFocus()
            return
        self.request_log.clear()
        self.accept_suggestions_button.hide()
        self._result = self._run = None
        from ..subtitle_rules.translation_diagnostics import TranslationLog
        self._log = TranslationLog()
        self.copy_log_button.setEnabled(True)
        self.request_log.appendPlainText(tr("日志文件：{path}", path=str(self._log.path)))
        self._refresh_log_toggle()
        self.project.generation_metadata["translation_glossary"] = [list(pair) for pair in pairs]
        self.project.generation_metadata["translation_context"] = self.context.text().strip()
        from ..subtitle_rules.translation_styles import clean_prompt, remember_project_style
        remember_project_style(self.project, self._style)
        if choice is not None:
            pass                                    # what was chosen for the AI service stays in the project
        elif self.refine_check.isChecked():
            self.project.generation_metadata["translation_mode"] = "refined"
        else:
            self.project.generation_metadata.pop("translation_mode", None)
        from dataclasses import replace
        from ..subtitle_rules.subtitle_translation import normalize_glossary
        source = replace(source, inline_pairs=normalize_glossary(pairs))
        self._session_generation = getattr(getattr(self.page, "session", None), "generation", None)
        try:
            provider = local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings(),
                                                               engine_identity=identity)
        except Exception as exc:
            self._log({"event": "error", "error": str(exc)})
            self._on_finished(exc)
            return
        performance = GLOBAL_PROVIDER_REGISTRY.settings().get('performance', {})
        workers = (max(1, min(4, int(performance.get('cloud_batch_workers', 4))))
                   if performance.get('parallel_cloud_batches', True) else 1)
        from ..subtitle_rules.subtitle_translation import RECOMMENDED_BATCH_ITEMS
        options = dict(entrypoint="studio", target=self._target(), game_context=self.context.text().strip(), glossary_pairs=pairs,
                       workers=workers, max_items=RECOMMENDED_BATCH_ITEMS,
                       style_prompt=clean_prompt(self._style.get('prompt')),
                       mode='refined' if self.refine_check.isChecked() else 'single')
        self._request_target = options['target']
        import uuid
        self._usage_task_id = uuid.uuid4().hex
        self._cancel.clear()
        self.start_button.setEnabled(False)
        self.script.setEnabled(False)
        self.style_button.setEnabled(False)
        self.refine_check.setEnabled(False)
        self.settings_button.setEnabled(False)
        self.engine_button.setEnabled(False)
        for button in self.scope_buttons.values():
            button.setEnabled(False)
        bind_text(self.cancel_button, "停止")
        bind_text(self.status, "正在翻译…")
        self._run_total = len(ids) if ids is not None else len(source.cues)
        bind_text(self.run_detail, '正在把 {count} 条翻成{target}', count=self._run_total, target=self.script.currentText())
        self.progress.setValue(0)
        self._set_phase('run')
        from .translation_actions import source_revision
        from ..subtitle_rules.translation_jobs import TranslationJob
        self._job = job = TranslationJob(source.project_id, revision=source_revision(self.project), project=self.project)
        cache = load_cache()

        def record(event):
            self._log(event)
            from shiboken6 import isValid
            if isValid(self._signals):
                self._signals.event.emit(event)

        def progress(done, total, message=''):
            from shiboken6 import isValid
            if isValid(self._signals):
                self._signals.progress.emit(int(done), int(total), str(message or ''))

        def work():
            from ..subtitle_rules.subtitle_translation import translate
            try:
                if isinstance(provider, local_translation.LocalTranslator):
                    progress(0, self._run_total, tr('正在载入本机翻译模型，第一次约需半分钟…'))
                    provider.start(self._cancel.is_set)
                from ..providers.usage_ledger import usage_scope
                with usage_scope(project_id=source.project_id, task_id=self._usage_task_id,
                                 task_label=getattr(getattr(self.project, 'media', None), 'display_name', '')):
                    result = translate(source, ids, provider, cancel_check=self._cancel.is_set,
                                       progress=progress, cache=cache, suggest_for_manual=True,
                                       event=record, job=job, **options)
            except Exception as exc:  # noqa: BLE001 - reported in the dialog
                from ..providers.provider_diagnostics import redact_diagnostics
                record({"event": "error", "error": str(redact_diagnostics(str(exc)))})
                result = exc
            try:
                save_cache(cache)                           # a run that failed half way was paid for as far as it went
                if not isinstance(result, Exception):
                    job.cached()
            except Exception as exc:  # noqa: BLE001 - the answers are on disk with the job; the cache only spares a later request
                record({"event": "error", "category": "cache", "error": f'{type(exc).__name__}: {exc}'})
            job.finish()                                    # also when the window is gone by now
            from shiboken6 import isValid
            if isValid(self._signals):
                self._signals.finished.emit(result)

        from ..diagnostics.studio_events import background_ticket
        self._diagnostic = background_ticket(self.project,"translation",ids=ids)
        from ..diagnostics.event_log import context
        original_work = work
        def bound_work():
            with context(**self._diagnostic):
                original_work()
        self._thread = threading.Thread(target=bound_work, name="subtitle-translation", daemon=True)
        self._thread.start()

    def _on_progress(self, done: int, total: int, message: str) -> None:
        percent = int(100 * done / max(1, total))
        self.progress.setValue(percent)
        self.run_percent.setText(f"{percent}%")
        bind_text(self.status, "已完成 {done}/{total} 条 {message}", done=done, total=total, message=message)
        if not self._cancel.is_set():
            bind_text(self.run_detail, "已完成 {done} / {total} 条 {message}", done=done, total=total, message=message)

    def _on_event(self, event: dict) -> None:
        from ..providers.provider_diagnostics import redact_diagnostics
        event = redact_diagnostics(event)
        kind, batch = event.get("event"), event.get("batch", "")
        prefix = f"[{event.get('at', '')}] "
        if kind == "request":
            text = tr("第 {batch} 批 · {provider} / {model} · {count} 条 · 输出上限 {tokens}",
                      batch=batch, provider=event.get("provider"), model=event.get("model"),
                      count=len(event.get("ids", [])), tokens=event.get("max_tokens"))
        elif kind == "response":
            usage = event.get("usage") or {key: value for key, value in event.get("response_metadata", {}).items()
                                          if key in {"prompt_tokens", "completion_tokens", "total_tokens"}}
            text = tr("第 {batch} 批返回 · {seconds} 秒 · 用量 {usage}", batch=batch,
                      seconds=event.get("elapsed_seconds"), usage=json.dumps(usage, ensure_ascii=False) if usage else tr("未返回用量"))
        elif kind == "validated":
            text = tr("第 {batch} 批校验 · 接受 {count} 条 · 问题 {problems}", batch=batch,
                      count=event.get("accepted"), problems=json.dumps(event.get("problems", {}), ensure_ascii=False))
        elif kind == 'terminology_conflict':
            mappings = '; '.join(f"{row['source']} → {row['target']}" for row in event.get('required', ()))
            text = tr('术语冲突 · 字幕 {cue} · AI候选「{candidate}」与用户约定「{rules}」不同，已退回重试。',
                      cue=self._cue_number(event.get('id', '')), candidate=str(event.get('offered') or ''), rules=mappings)
        elif kind == "error":
            from .translation_actions import failure_hint
            text = tr("第 {batch} 批失败 · {category} · {error}", batch=batch,
                      category=event.get("category", ""), error=event.get("error", ""))
            text += ' ' + failure_hint(event.get('category'))
        elif kind == "retry":
            text = tr("第 {batch} 批重试 · 剩余 {count} 条 · 等待 {seconds} 秒 · 输出至少 {tokens}",
                      batch=batch, count=len(event.get("ids", [])), seconds=event.get("wait_seconds"),
                      tokens=event.get("output_floor"))
        elif kind == "started":
            text = tr("开始翻译：{count} 条 · {provider} / {model}", count=event.get("requested"),
                      provider=event.get("provider"), model=event.get("model"))
        elif kind == "finished":
            summary = event.get("summary", {})
            text = tr("翻译结束：成功 {done} 条，失败 {failed} 条，请求 {requests} 批", done=summary.get("succeeded", 0),
                      failed=summary.get("failed", 0), requests=summary.get("requests", 0))
        elif kind == "cache":
            text = tr("缓存命中 {count} 条", count=event.get("count", 0))
        elif kind == "split":
            text = tr("拆分批次：{count} 条 · {reason}", count=len(event.get("ids", [])), reason=event.get("reason"))
        else:
            # Request/answer bodies stay in the copyable file; the visible log
            # remains readable while a long project is running.
            text = json.dumps({key: value for key, value in event.items()
                               if key not in {"at", "provider", "model", "target", "failed"}}, ensure_ascii=False)
        self.request_log.appendPlainText(prefix + text)
        self.request_log.verticalScrollBar().setValue(self.request_log.verticalScrollBar().maximum())
        self._refresh_log_toggle()

    def _copy_log(self) -> None:
        from ..providers.provider_diagnostics import redact_diagnostics
        text = self.request_log.toPlainText()
        if self._log is not None:
            try:
                text = self._log.path.read_text(encoding="utf-8")
            except OSError:
                pass
        QApplication.clipboard().setText(str(redact_diagnostics(text)))

    def _on_finished(self, result) -> None:
        job, self._job = self._job, None
        try:
            self._finish_run(result, job)
        finally:
            if job is not None:
                job.finish()

    def _finish_run(self, result, job) -> None:
        from ..storage.project_stage_history import record_stage
        from .translation_actions import kept_note, refused_write, source_revision
        def tell(text, **values):
            """Do not promise recovery in a different file or after a journal failure."""
            note = kept_note(job)
            if job is not None and (job.error or not job.owns(self.project)):
                note = tr('请先保留当前工程并核对原工程的记录，暂勿重发。')
            if note:
                self.status.setText(f'{tr(text, **values)}\n{note}')
            else:
                bind_text(self.status, text, **values)

        project_id = getattr(self.project, "project_id", "")
        self._thread = self._retry_ids = None
        self._set_phase('done')
        self.script.setEnabled(True)
        self._enable_tone()
        self.settings_button.setEnabled(True)
        self.engine_button.setEnabled(True)
        for key, button in self.scope_buttons.items():
            button.setEnabled(key != 'selected' or bool(self._selected))
        if not self._owns_project() or (job is not None and not job.owns(self.project)):
            self._log_disowned_result(result)
            record_stage(project_id, "translation", "failed")
            self._result = None
            self.start_button.setEnabled(False)
            self.accept_suggestions_button.hide()
            bind_text(self.cancel_button, '关闭')
            tell('工程已切换或关闭，这次翻译结果未写入。')
            self._show_result('info', '结果没有写入')
            self.translation_finished.emit(False, {})
            return
        self.start_button.setEnabled(self._provider_ready)
        bind_text(self.cancel_button, "关闭")
        if self._log is not None and self._log.error:
            self.request_log.appendPlainText(tr("日志文件写入失败：{error}", error=self._log.error))
        if isinstance(result, Exception):
            from ..diagnostics.studio_events import background_result
            from ..diagnostics.event_log import emit, exception_info
            background_result(getattr(self,"_diagnostic",{}),self.page.project,decision="failed",cancelled=self._cancel.is_set())
            emit("translation.failed",level="ERROR",result="failed",exception=exception_info(result),**getattr(self,"_diagnostic",{}))
            record_stage(project_id, "translation", "cancelled" if self._cancel.is_set() else "failed")
            from ..providers.provider_diagnostics import redact_diagnostics
            from .translation_actions import failure_hint
            error = failure_hint(getattr(result, 'category', '')) + str(redact_diagnostics(str(result)))
            self.request_log.appendPlainText(error)
            tell("翻译没有完成：{error}。已完成的部分没有写入，可以再试。", error=error[:200])
            self._refresh_counts()
            self._show_result('bad', '这一次没翻成功')
            self._refresh_log_toggle()
            self.translation_finished.emit(False, {})
            return
        from ..diagnostics.studio_events import background_result
        self._result = result
        if result.target != self._target():
            record_stage(project_id, "translation", "failed")
            background_result(getattr(self,"_diagnostic",{}), self.project,
                              decision="discarded_target_changed", cancelled=result.cancelled, applied_count=0)
            tell('目标语言已变化，迟到的翻译结果没有写入。')
            self._show_result('info', '结果没有写入')
            self.translation_finished.emit(False, {})
            return
        if (self.page.project is not self.project
                or getattr(self, "_session_generation", None) != getattr(getattr(self.page, "session", None), "generation", None)):
            self._log_disowned_result(result)
            tell('工程已切换，迟到的翻译结果没有写入。请求用量仍保留在记录中。')
            self._show_result('info', '结果没有写入')
            self.translation_finished.emit(False, {})
            return
        from ..subtitle_rules.subtitle_translation import apply_translation_result
        from .studio_bilingual import (ApplyTranslationSnapshotCommand, current_settings,
                                      settings_for_changes, sync_controls)
        from ..diagnostics.event_log import context
        display = None
        with context(**getattr(self, "_diagnostic", {})):
            from .translation_actions import locked_captions
            before, after = apply_translation_result(self.project, result, commit=False,
                                                     locked=locked_captions(self.page, self.project))
            changed_ids = sorted(set(result.translations) | set(result.failed))
            if before != after:
                display = (settings_for_changes(self.project, mode="bilingual")
                           if result.translations and current_settings(self.page).mode == "original"
                           else None)
                command = ApplyTranslationSnapshotCommand(self.project, before, after, changed_ids,
                                                           label="AI 翻译字幕", display_settings=display, refresh_text_ids=result.translations)
                outcome = command.outcome
                self._submit(command, outcome)
                if not outcome["applied"]:
                    from ..diagnostics.event_log import emit, exception_info
                    error = outcome["error"] or RuntimeError("translation transaction was not committed")
                    emit("translation.failed", level="ERROR", result="failed", exception=exception_info(error))
                    record_stage(project_id, "translation", "failed")
                    tell("翻译结果未写入：{error}", error=refused_write(outcome))
                    self._refresh_counts()
                    self._show_result('bad', '结果没有写入')
                    self.translation_finished.emit(False, {})
                    return
            if job is not None:
                job.written(result.translations if before != after else (), source_revision(self.project))
                job.left({**result.discarded, **dict.fromkeys(result.suggestions, 'manual')})
            decision = ("partially_accepted" if result.discarded and result.translations else
                        "discarded_stale" if result.discarded else
                        "accepted" if result.translations else
                        "waiting" if result.suggestions else
                        "cancelled" if result.cancelled else "failed" if result.failed else "skipped")
            background_result(getattr(self,"_diagnostic",{}), self.project, decision=decision,
                              cancelled=result.cancelled, stale_ids=result.discarded,
                              applied_count=len(result.translations) if before != after else 0,
                              discard_reasons=result.discarded)
        written = len(result.translations) if before != after else 0
        incomplete = len(result.failed) + len(result.discarded) + len(result.suggestions)
        outcome = ("cancelled" if result.cancelled and not written else
                   "partial" if written and (incomplete or result.cancelled) else
                   "completed" if written else "suggestion" if result.suggestions else
                   "failed" if incomplete else "unchanged")
        record_stage(project_id, "translation", outcome,
                     applied=written, failed=len(result.failed), stale=len(result.discarded),
                     suggested=len(result.suggestions))
        from datetime import datetime
        self._remember_run(total=len(result.requested), done=len(result.translations), failed=len(result.failed),
                           manual=len(set(result.suggestions) | set(result.skipped_manual)), at=datetime.now().astimezone(),
                           target=result.target, ids=set(result.failed))
        parts = []                          # the numbers stand above; these are the rest
        if result.terminology_warnings:
            parts.append(tr('译名或语境需核对 {count} 条；可打开AI词库校对，选择译文', count=len(result.terminology_warnings)))
        shut = sum(reason == 'locked' for reason in result.discarded.values())
        if len(result.discarded) > shut:
            parts.append(tr('跳过 {count} 条已修改、撤销或删除的字幕', count=len(result.discarded) - shut))
        if shut:
            parts.append(tr('跳过锁定的字幕 {count} 条，翻译期间已锁定，未写入', count=shut))
        if self._skipped_locked:
            parts.append(tr('跳过锁定的字幕 {count} 条，未发送', count=self._skipped_locked))
        if result.cache_hits:
            parts.append(tr("其中 {count} 条来自翻译缓存", count=len(result.cache_hits)))
        refine = getattr(result, 'refine', None)
        if refine is not None:
            parts.append(tr('精翻润色 {count} 条，{same} 条直译已合适，{kept} 条保留直译',
                            count=len(refine.polished), same=len(refine.unchanged), kept=len(refine.kept_literal)))
            if refine.problems:
                parts.append(refine.problems[0])
        if result.failed:
            from ..providers.provider_diagnostics import redact_diagnostics
            # The service, not the captions: one reason for all of them, the last one it gave.
            told = [text for text in result.failed.values() if text.startswith('provider_error')]
            service = result.fatal_error or (told[-1] if len(told) == len(result.failed) else '')
            reason = str(redact_diagnostics(service or next(iter(result.failed.values()))))
            if service:
                from .translation_actions import failure_hint
                category, _, words = reason.removeprefix('provider_error:').partition(': ')
                parts.append(tr("失败原因：{error}（详情见请求日志）", error=(failure_hint(category) or words or reason)[:180]))
            elif len(result.failed) == 1:   # several: each has its own reason in the list below
                code, _, names = reason.partition(':')
                words = tr(failure_reason(reason))
                if names.strip():
                    words = f'{words}（{names.strip()[:180]}）'
                parts.append(tr("没有通过检查：{reason}（请求日志里记作 {code}）", reason=words, code=code[:80]))
        if result.suggestions:
            parts.append(tr("人工译文保留不变，AI 的结果可以选择替换"))
            self.accept_suggestions_button.show()
        if getattr(result, "pending", None):
            parts.append(tr("还有 {count} 条没轮到", count=len(result.pending)))
        if result.cancelled:
            parts.append(tr("已停止，请核对已完成的译文并保存工程"))
            out = sum(map(len, list(job.out.values()))) if job is not None and not job.error else 0
            if out:
                parts.append(tr("仍有 {count} 条等待回复，请先核对，暂勿重发", count=out))
        if job is not None and job.error:
            parts.insert(0, tr("请先保存或另存工程，恢复记录异常，重开后可能无法取回，暂勿重发"))
        bind_text(self.status, "；".join(str(part) for part in parts) + "。" if parts else "")
        if result.failed and result.translations:
            self._show_result('bad', '翻好 {done} 条，{failed} 条没成功', done=len(result.translations),
                              failed=len(result.failed))
        elif result.failed:
            self._show_result('bad', '这一次没翻成功')
        elif result.cancelled:
            self._show_result('info', '已停止')
        elif result.translations:
            self._show_result('ok', '翻好了 {count} 条', count=len(result.translations))
        else:
            self._show_result('info', '这次没有新的译文')
        self.progress.setValue(100)
        self._refresh_counts()
        self._fit_height()
        if result.translations and (display is not None or self._atomic_display):
            sync_controls(self.page)
            for name in ("_refresh_ass_preview", "_present_caption_scene"):
                callback = getattr(self.page, name, None)
                if callable(callback): callback()
        self.translation_finished.emit(bool(result.translations), dict(result.translations))

    def _accept_suggestions(self) -> None:
        if self._result is None:
            return
        if not self._owns_project():
            self._log_disowned_result(self._result)
            return
        from ..subtitle_rules.subtitle_translation import accept_suggestions
        from .studio_bilingual import ApplyTranslationSnapshotCommand
        from ..diagnostics.studio_events import background_result
        from ..diagnostics.event_log import context
        from .translation_actions import locked_captions
        locked = locked_captions(self.page, self.project, self._result.suggestions)
        with context(**getattr(self, "_diagnostic", {})):
            before, after = accept_suggestions(self.project, self._result, locked=locked, commit=False)
            taken = [cue_id for cue_id in self._result.suggestions if cue_id not in locked]
            if before != after:
                command = ApplyTranslationSnapshotCommand(self.project, before, after, taken, label="采用 AI 译文")
                outcome = command.outcome
                self._submit(command, outcome)
                if not outcome['applied']:
                    bind_text(self.status, "翻译结果未写入：{error}", error=str(outcome['error'] or ''))
                    return
            background_result(getattr(self,"_diagnostic",{}), self.project,
                              decision="accepted" if before != after else "skipped",
                              stale_ids=self._result.discarded, discard_reasons=self._result.discarded,
                              applied_count=len(taken) if before != after else 0)
        self.accept_suggestions_button.setVisible(bool(locked))
        if locked:
            bind_text(self.status, '锁住的 {count} 条没有改动；解锁后可以再采用。', count=len(locked))
        self._refresh_counts()

    def _cancel_or_close(self) -> None:
        if self._thread is not None:
            self._cancel.set()
            bind_text(self.status, "正在停止：等待当前这一批返回…")
            bind_text(self.run_detail, "正在停止：等待当前这一批返回…")
            return
        self.reject()

    def reject(self) -> None:
        if self._thread is not None:
            self._cancel.set()
            return
        super().reject()
