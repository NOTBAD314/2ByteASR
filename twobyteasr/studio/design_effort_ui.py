"""The 思考强度 choice of the AI design panels (2026-12-15); the level itself lives in ``design_effort``."""
from __future__ import annotations

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel

from ..caption_design import design_effort
from ..i18n import bind_text, tr

EFFORT_NOTE = '设计时让 AI 想多深。越高，造型和材质越讲究，也越慢、费用越高；低适合快速试方向。'
WAIT_NOTE = '总预算包含生成与技术修复。网络活动、收到正文和完成候选分别显示；可随时安全取消并保留草稿。'
LABELS = {'low': '低', 'medium': '中', 'high': '高', 'max': '最高'}
# What each way of making caption designs really does, and what it costs.
CAPTION_MODES = (('为主题单独设计 3 个（推荐）', 'full3'), ('为主题单独设计 1 个', 'single'), ('用内置模板拼 3 个（最快）', 'drafts'))


def precision_seconds(multiple):
    return 290 if multiple else 240


def caption_detail_combo(page) -> QComboBox:
    """Only subtitle designs use the precision pipeline. Keep each choice across scope changes."""
    detail = page.ai_design_detail = QComboBox(page)
    detail.setObjectName('aiDesignDetail')
    detail.addItem('精绘', 'precision')
    detail.addItem('经典', 'classic')
    bind_text(detail, '创作方式', property='accessibleName')
    mode = page.ai_candidate_mode
    scope = page.ai_effect_scope
    parallel = page.ai_candidate_concurrency
    wait, effort = page.ai_wait_mode, page.ai_effort
    wait_choices = [(wait.itemText(i),wait.itemData(i)) for i in range(wait.count())]
    levels = [(effort.itemText(i),effort.itemData(i)) for i in range(effort.count())]
    level = effort.currentData()
    waits = {'precision': 'configured' if wait.currentData() == 'configured' else 'long30',
             'classic': wait.currentData()}
    selected = {'precision': 'single', 'classic': 'full3'}
    parallelism = {'precision': 2, 'classic': 3}
    current = None
    subtitle = 'precision'

    def update_parallel():
        multiple = mode.currentData() == 'full3'
        parallel.setEnabled(multiple)
        parallel.setCurrentIndex(parallel.findData(parallelism[current] if multiple else 1))
        if current == 'precision':
            wait.setItemText(0, tr('最长 {n} 秒', n=precision_seconds(multiple)))
        refresh_effort_note(page)

    def remember_parallel():
        if mode.currentData() == 'full3':
            parallelism[current] = parallel.currentData()

    def sync():
        nonlocal current, subtitle, level
        full_screen = scope.currentData() != 'subtitle'
        if not full_screen and not detail.property('scopeLocked'):
            subtitle = detail.currentData()
        choice = 'classic' if full_screen else subtitle
        detail.setEnabled(not full_screen)
        detail.setProperty('scopeLocked', full_screen)
        if detail.currentData() != choice:
            with QSignalBlocker(detail):
                detail.setCurrentIndex(detail.findData(choice))
        bind_text(detail, '全画面动效使用经典方式。' if full_screen else
                  '精绘会分步制作图形、字效和动作。经典保留原有的设计方式与内置模板。', property='toolTip')
        if current == choice:
            return
        if current:
            selected[current] = mode.currentData()
            waits[current] = wait.currentData()
            if current == 'classic':
                level = effort.currentData()
        current = choice
        precise = choice == 'precision'
        with QSignalBlocker(mode), QSignalBlocker(parallel), QSignalBlocker(effort), QSignalBlocker(wait):
            mode.clear()
            parallel.clear()
            wait.clear()
            effort.clear()
            for count in range(1, 3 if precise else 4):
                parallel.addItem(str(count), count)
            effort.setEnabled(not precise)
            if precise:
                mode.addItem('3 个构思，精绘 1 稿', 'single')
                mode.addItem('精绘 3 稿', 'full3')
                bind_text(mode, '每稿分步生成和检查，多稿需要更多时间和模型用量。', property='toolTip')
                effort.addItem(tr('不启用'), None)
                bind_text(effort, '精绘分成多个短请求，不启用额外思考。', property='toolTip')
                wait.addItem('', 'long30')
                wait.addItem(tr('自定义时限'), 'configured')
                bind_text(wait, '单稿最长 240 秒，多稿共用 290 秒。自定义时限更短时按较短的时限执行。', property='toolTip')
            else:
                for label, key in CAPTION_MODES:
                    mode.addItem(label, key)
                bind_text(mode, '单独设计会按主题制作字幕。内置模板只更换文字与配色。', property='toolTip')
                for label, key in levels:
                    effort.addItem(label, key)
                effort.setCurrentIndex(effort.findData(level))
                bind_text(effort, EFFORT_NOTE, property='toolTip')
                for label, key in wait_choices:
                    wait.addItem(label, key)
                bind_text(wait, WAIT_NOTE, property='toolTip')
            wait.setCurrentIndex(wait.findData(waits[choice]))
            mode.setCurrentIndex(mode.findData(selected[choice]))
        update_parallel()

    mode.currentIndexChanged.connect(update_parallel)
    parallel.currentIndexChanged.connect(remember_parallel)
    detail.currentIndexChanged.connect(sync)
    scope.currentIndexChanged.connect(sync)
    sync()
    return detail


def effort_combo(parent, scope: str) -> QComboBox:
    """低 / 中 / 高 / 最高 for one design place, showing and remembering its level."""
    combo = QComboBox(parent)
    combo.setObjectName('designEffort')
    for level in design_effort.LEVELS:
        combo.addItem(LABELS[level], level)
    combo.setCurrentIndex(combo.findData(design_effort.current(scope)))
    combo.setAccessibleName('思考强度')
    bind_text(combo, EFFORT_NOTE, property='toolTip')
    # activated: only the user's own choice is remembered, not a program's.
    combo.activated.connect(lambda index: design_effort.remember(scope, combo.itemData(index)))
    return combo


def caption_design_extras(page, layout) -> None:
    """The caption panel's web lookup switch, and the line that says what the chosen service cannot do."""
    from ..caption_design import subject_references
    page.ai_look_up_subject = QCheckBox('联网查主题外观（只发送主题名）', page)
    page.ai_look_up_subject.setChecked(subject_references.enabled())
    bind_text(page.ai_look_up_subject, '只把主题名（例如「泰拉瑞亚」）拿去搜索，读公开网页里写外观的句子给 AI 参考；'
              '不发送字幕、文件名和工程内容。关掉后完全不联网查资料，按 AI 自己的了解设计。', property='toolTip')
    page.ai_look_up_subject.clicked.connect(subject_references.remember_enabled)
    layout.addWidget(page.ai_look_up_subject)
    page.ai_effort_note = QLabel('', page)
    page.ai_effort_note.setObjectName('softMeta')
    page.ai_effort_note.setWordWrap(True)
    page.ai_effort_note.hide()
    layout.addWidget(page.ai_effort_note)
    page.ai_effort.activated.connect(lambda _index: refresh_effort_note(page))
    refresh_effort_note(page)


def refresh_effort_note(page) -> None:
    """Nothing when the level simply works; otherwise what this service really does with it."""
    note = getattr(page, 'ai_effort_note', None)
    if note is None:
        return
    detail = getattr(page, 'ai_design_detail', None)
    if detail is not None and detail.currentData() == 'precision':
        seconds = precision_seconds(page.ai_candidate_mode.currentData() == 'full3')
        bind_text(note, '精绘分步生成，不启用额外思考。最多同时制作 2 稿，本次总时限 {n} 秒，自定义时限更短时以自定义为准。', n=seconds)
        note.show()
        return
    from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    try:
        text = design_effort.delivery(GLOBAL_PROVIDER_REGISTRY.settings(), page.ai_effort.currentData())['note']
    except Exception:  # noqa: BLE001 - no usable service yet: its own notices say so
        text = ''
    bind_text(note, text)
    note.setVisible(bool(text))
