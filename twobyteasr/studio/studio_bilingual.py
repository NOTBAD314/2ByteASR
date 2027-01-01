"""Studio controls for original / translation / bilingual display.

Display settings are ``studio_state["bilingual"]`` (see bilingual_layout).
Changes are undoable commands committed like any visual edit, so the render
revision, the live caption scene and the ASS export all see the same state.
``studio_state["bilingual_mode"]`` is kept in step for older readers.
"""
from __future__ import annotations

import copy

from PySide6.QtGui import QUndoCommand

from ..caption_style.bilingual_layout import BilingualSettings, COMPACT_GAP_EM, MODES, compact_defaults, settings_from_state
from ..i18n import bind_text, tr
from ..storage.atomic_files import whole_characters
from ..timeline.caption_locks import CaptionWrites, begin_caption_edit

MODE_LABELS = {"original": "显示原文", "translation": "显示译文", "bilingual": "显示双语（原文 + 译文）"}


class SetBilingualDisplayCommand(QUndoCommand):
    def __init__(self, project, settings: BilingualSettings, changed=None, label="双语显示"):
        super().__init__(label)
        self.project = project
        state = project.studio_state
        self.before = (copy.deepcopy(state.get("bilingual")), state.get("bilingual_mode"))
        values = settings.to_dict()
        self.after = (values, settings.mode != "original")
        self.changed = changed

    def _apply(self, value):
        from ..timeline.studio_commands import _commit_mutation
        from ..projects.studio_runtime_state import DirtyDomain
        bilingual, flag = value

        def mutate():
            state = self.project.studio_state
            if bilingual is None:
                state.pop("bilingual", None)
            else:
                state["bilingual"] = copy.deepcopy(bilingual)
            if flag is None:
                state.pop("bilingual_mode", None)
            else:
                state["bilingual_mode"] = bool(flag)

        _commit_mutation(self.project, action_id=self.text(),
                         dirty=(DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW
                                | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.AUTOSAVE),
                         cue_ids=(), mutate=mutate, changed=self.changed)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


def current_settings(page) -> BilingualSettings:
    return settings_from_state(page.project.studio_state if page.project else {})


def sync_controls(page, settings: BilingualSettings | None = None) -> None:
    """Reflect the project's display settings in buttons, editor and timeline."""
    settings = settings or current_settings(page)
    shown = settings.mode != "original"
    for name, checked in (("mono_button", not shown), ("bilingual_button", shown),
                          ("mono_display_action", not shown), ("bilingual_display_action", shown),
                          ("bilingual_toggle_button", shown)):
        widget = getattr(page, name, None)
        if widget is not None:
            widget.blockSignals(True)
            widget.setChecked(checked)
            widget.blockSignals(False)
    for mode, action in (getattr(page, "bilingual_mode_actions", None) or {}).items():
        action.blockSignals(True)
        action.setChecked(mode == settings.mode)
        action.blockSignals(False)
    swap = getattr(page, "bilingual_order_action", None)
    if swap is not None:
        swap.blockSignals(True)
        swap.setChecked(settings.order == "original_first")
        swap.setEnabled(settings.mode == "bilingual")
        swap.blockSignals(False)
    text = getattr(page, "translation_text", None)
    if text is not None:
        text.setVisible(shown)
    tools = getattr(page, 'translation_text_tools', None)
    if tools is not None: tools.setVisible(shown)
    timeline = getattr(page, "timeline", None)
    if timeline is not None and hasattr(timeline, "set_bilingual"):
        timeline.set_bilingual(shown)
    model = getattr(page, "cue_model", None)
    if model is not None and hasattr(model, "set_text_layer"):
        from .studio_cue_table import project_has_translations
        if (settings.mode == "bilingual" and project_has_translations(page.project)
                and model.text_layer == "original" and not getattr(model, "_explicit_layer", False)):
            model.set_text_layer("bilingual")
    sync_cue_list_layer_controls(page)


CUE_LIST_LAYERS = (
    ("bilingual", "双行", "同时显示译文（主行）与原文（次行）；双击主行改译文，双击次行改原文"),
    ("original", "原文", "仅显示字幕原文"),
    ("translation", "译文", "仅显示字幕译文"),
)


def set_cue_list_text_layer(page, layer: str, *, explicit: bool = True) -> None:
    """Switch the left cue list between 双行 / 原文 / 译文 and persist optional preference."""
    model = getattr(page, "cue_model", None)
    if model is None or not hasattr(model, "set_text_layer"):
        return
    if explicit and page.project is not None and isinstance(page.project.studio_state, dict):
        if layer in {"bilingual", "original", "translation"}:
            page.project.studio_state["cue_list_text_layer"] = layer
    model.set_text_layer(layer, explicit=explicit)
    sync_cue_list_layer_controls(page)


def build_cue_layer_switcher(page):
    """Compact ≤6-char segmented switcher (双行 / 原文 / 译文) for bilingual projects."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QSizePolicy

    track = QFrame()
    track.setObjectName("cueLayerTrack")
    row = QHBoxLayout(track)
    row.setContentsMargins(3, 3, 3, 3)
    row.setSpacing(3)
    group = QButtonGroup(track)
    group.setExclusive(True)
    buttons: dict[str, QPushButton] = {}
    for key, caption, tip in CUE_LIST_LAYERS:
        button = QPushButton(tr(caption))
        button.setObjectName("cueLayerChip")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumWidth(0)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_text(button, caption)
        bind_text(button, tip, property="toolTip")
        button.clicked.connect(lambda _checked=False, value=key: set_cue_list_text_layer(page, value, explicit=True))
        group.addButton(button)
        buttons[key] = button
        row.addWidget(button, 1)
    buttons["bilingual"].setChecked(True)
    page.cue_layer_track = track
    page.cue_layer_group = group
    page.cue_layer_buttons = buttons
    track.hide()
    return track


def sync_cue_list_layer_controls(page) -> None:
    """Keep the 双行/原文/译文 switcher and reading row height synchronized with CueTableModel."""
    from .studio_cue_table import CueReadingDelegate, project_has_translations

    model = getattr(page, "cue_model", None)
    table = getattr(page, "cue_table", None)
    track = getattr(page, "cue_layer_track", None)
    buttons = getattr(page, "cue_layer_buttons", None) or {}
    project = getattr(page, "project", None)
    has_translations = project_has_translations(project)
    layer = getattr(model, "text_layer", "original") if model is not None else "original"
    if track is not None:
        visible = bool(project is not None and (has_translations or layer != "original"))
        track.setVisible(visible)
    for key, button in buttons.items():
        button.blockSignals(True)
        button.setChecked(key == layer)
        button.blockSignals(False)
    if table is not None and getattr(table, "reading", False) and model is not None:
        height = CueReadingDelegate.row_height(table.font(), bilingual=bool(getattr(model, "bilingual_cards", False)))
        header = table.verticalHeader()
        if header is not None and header.defaultSectionSize() != height:
            header.setDefaultSectionSize(height)
            table.viewport().update()


def settings_for_changes(project, **changes) -> BilingualSettings:
    """Resolve one display choice without mutating the project or its history."""
    current = settings_from_state(project.studio_state)
    values = current.to_dict()
    values.update({key: value for key, value in changes.items() if value is not None})
    if current.legacy and "mode" in changes and set(changes) == {"mode"}:
        # First explicit choice on an old project starts from the new defaults.
        values.update(BilingualSettings(mode=values["mode"]).to_dict())
    if "bilingual" not in project.studio_state and not current.legacy and "layout" not in changes:
        # A project's first bilingual state uses the compact group layout.
        values.update(compact_defaults())
    return settings_from_state({"bilingual": values})


def apply_display(page, **changes) -> bool:
    """User change of display mode/order/fonts: one undoable visual edit."""
    if not page.project:
        return False
    current = current_settings(page)
    settings = settings_for_changes(page.project, **changes)
    if settings.to_dict() == current.to_dict() and not current.legacy:
        sync_controls(page, current)
        return False
    page.undo_stack.push(SetBilingualDisplayCommand(page.project, settings, None))
    show_display(page)
    return True


def _push_display(step, **changes) -> bool:
    current = settings_from_state(step.project.studio_state)
    settings = settings_for_changes(step.project, **changes)
    if settings.to_dict() == current.to_dict() and not current.legacy:
        return False
    step.push(SetBilingualDisplayCommand(step.project, settings, None))
    return True


def show_display(page) -> None:
    """The controls and the picture follow the project's display settings."""
    sync_controls(page)
    refresh = getattr(page, "_refresh_ass_preview", None)
    if callable(refresh):
        refresh()
    # Refresh captures the final display revision. A paused raster-only
    # player does not get a native ASS redraw or a later transport tick to
    # request that revision; explicitly present it without moving the clock.
    present = getattr(page, "_present_caption_scene", None)
    if callable(present):
        present()


def build_menu(page, menu) -> None:
    """Toolbar "双语 / 翻译" menu.

    2026-11-10 (user): one 翻译 entry on top (all AI translation commands are
    also in the「AI 工具」menu), then how the subtitles are shown, with the
    rarer bilingual layout settings and 简繁转换 in submenus. The disabled
    explanation rows left the menu; 合并并更新翻译 keeps its shortcut and the
    subtitle list ••• menu.
    """
    from PySide6.QtGui import QAction, QActionGroup
    from ..design.rich_menu import add_header, add_rich
    from ..design.studio_theme import create_studio_menu
    from ..design.themed_icons import themed_icon
    from .translation_actions import translate_selected

    def translate():
        if page.project and page.selected_cue_ids():
            translate_selected(page)
        else:
            page._open_translation_dialog(scope='all')
    translate_action = add_rich(menu, themed_icon('fa5s.language', 'accent'), tr('翻译字幕…'),
                                tr('有选取时翻译所选字幕，否则翻译整个工程'), translate)
    page.bilingual_translate_action = translate_action
    menu.addSeparator()
    add_header(menu, tr('显示'))
    group = QActionGroup(menu)
    group.setExclusive(True)
    page.bilingual_mode_actions = {}
    for mode in MODES:
        action = QAction(tr(MODE_LABELS[mode]), menu)
        action.setCheckable(True)
        action.triggered.connect(lambda _checked=False, value=mode: apply_display(page, mode=value))
        group.addAction(action)
        menu.addAction(action)
        page.bilingual_mode_actions[mode] = action
    menu.addSeparator()
    layout_menu = create_studio_menu(menu, theme_on_show=True)
    layout_menu.setObjectName('studioBilingualLayoutMenu')
    bind_text(layout_menu, '双语排版', property='title')
    menu.addMenu(layout_menu)
    order = QAction(tr("双语时原文在上（默认译文在上）"), layout_menu)
    order.setCheckable(True)
    order.triggered.connect(lambda checked: apply_display(
        page, order="original_first" if checked else "translation_first"))
    layout_menu.addAction(order)
    page.bilingual_order_action = order
    fonts = QAction(tr("双语字体与字号…"), layout_menu)
    fonts.triggered.connect(lambda: open_style_dialog(page))
    layout_menu.addAction(fonts)
    compact = QAction(tr("套用紧凑双语排版（可撤销）"), layout_menu)
    compact.triggered.connect(lambda: apply_compact_layout(page))
    layout_menu.addAction(compact)
    # 2026-10-22 (user): 字幕简繁转换 lives here instead of its own toolbar button.
    from .studio_chinese_script import build_menu as build_chinese_script_menu
    script_menu = create_studio_menu(menu, theme_on_show=True)
    script_menu.setObjectName('studioChineseScriptMenu')
    bind_text(script_menu, '字幕简繁转换', property='title')
    menu.addMenu(script_menu)
    page.chinese_script_menu = script_menu
    build_chinese_script_menu(page, script_menu)
    menu.aboutToShow.connect(lambda: (sync_controls(page), translate_action.setEnabled(bool(page.project))))
    if not getattr(page, "_bilingual_history_connected", False):
        from .published_caption_edit import after_stack
        getattr(page.undo_stack, 'captionsIndexChanged', page.undo_stack.indexChanged).connect(lambda _index: after_stack(page,'bilingual',lambda:sync_controls(page)))
        page._bilingual_history_connected = True
    sync_controls(page)

def apply_compact_layout(page, **also) -> bool:
    """Explicit command: compact bilingual group layout for this project, one undo step.

    Lines that overlap other speakers' lines and were placed automatically are
    re-allocated with the group height; hand-placed lines are never moved.
    ``also``: display settings that are part of the same step.
    """
    if not page.project:
        return False
    from ..caption_style.subtitle_stacking import _cluster_overlaps, manual_position, rearrange_subtitles_command
    from .rehearsal import one_step
    with one_step(page.undo_stack, page.project, tr("套用紧凑双语排版")) as step:
        changed = _push_display(step, layout="ink_v1", gap_ratio=COMPACT_GAP_EM,
                                mode="bilingual" if settings_from_state(step.project.studio_state).mode == "original" else None)
        crowded = [cue.id for cluster in _cluster_overlaps(list(step.project.cues)) if len(cluster) > 1
                   for cue in cluster if not manual_position(cue)]
        if crowded:
            command, _layout = rearrange_subtitles_command(step.project, crowded)
            if command is not None:
                step.push(command)
                changed = True
        if also:
            changed = _push_display(step, **also) or changed
    show_display(page)
    return changed


def open_style_dialog(page) -> None:
    from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFontComboBox,
                                   QFormLayout, QLabel, QVBoxLayout)
    settings = current_settings(page)
    dialog = QDialog(page.window() or page)
    dialog.setWindowTitle(tr("双语字体与字号"))
    layout = QVBoxLayout(dialog)
    note = QLabel(tr("字号按当前字幕样式的百分比计算；预览和导出视频使用同一设置。"))
    note.setWordWrap(True)
    layout.addWidget(note)
    form = QFormLayout()
    inherit = QCheckBox(tr("译文字体跟随字幕样式"), dialog)
    inherit.setChecked(settings.translation_font == "")
    font = QFontComboBox(dialog)
    if settings.translation_font:
        font.setCurrentText(settings.translation_font)
    font.setEnabled(not inherit.isChecked())
    inherit.toggled.connect(lambda checked: font.setEnabled(not checked))
    translation_size = QDoubleSpinBox(dialog)
    original_size = QDoubleSpinBox(dialog)
    for box, value in ((translation_size, settings.translation_scale), (original_size, settings.original_scale)):
        box.setRange(40, 160)
        box.setSuffix(" %")
        box.setDecimals(0)
        box.setValue(round(value * 100))
    form.addRow(inherit)
    form.addRow(tr("译文字体"), font)
    form.addRow(tr("译文字号"), translation_size)
    form.addRow(tr("原文字号（双语时）"), original_size)
    layout.addLayout(form)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dialog)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.Accepted:
        return
    apply_display(page, translation_font="" if inherit.isChecked() else font.currentText().strip(),
                  translation_scale=translation_size.value() / 100.0, original_scale=original_size.value() / 100.0)


class ApplyTranslationSnapshotCommand(QUndoCommand):
    """One undo step for translation records + render view (AI batch or manual edit)."""

    def __init__(self, project, before, after, cue_ids=(), label="翻译字幕", changed=None, *, display_settings=None, refresh_text_ids=(), beside=()):
        """``beside``: captions that are not on the timeline, of ignored speakers, whose records change as well."""
        super().__init__(label)
        from ..projects.document_read import read_selected, read_fields
        self.project = project
        self._caption_revision = getattr(getattr(project, '_studio_state_runtime', None), 'revision', 0)
        self.before, self.after = copy.deepcopy(before), copy.deepcopy(after)
        self.cue_ids, self.beside = tuple(str(item) for item in cue_ids), frozenset(beside)
        self.changed = changed
        from ..caption_style.text_marks import translation_text_override
        previous = (before.get('translation_records') or {}).get('records', {})
        following = (after.get('translation_records') or {}).get('records', {})
        explicit = set(refresh_text_ids)
        self.appearance_before, self.appearance_after = {}, {}
        for cue in read_selected(project, self.cue_ids):
            old = str(previous.get(cue.id, {}).get('text') or '')
            new = str(following.get(cue.id, {}).get('text') or '')
            if old != new or cue.id in explicit:
                override = translation_text_override(cue, old, new)
                if override != cue.appearance_override:
                    self.appearance_before[cue.id] = copy.deepcopy(cue.appearance_override)
                    self.appearance_after[cue.id] = override
        self.display_before = self.display_after = None
        if display_settings is not None:
            state = read_fields(project, 'studio_state')
            self.display_before = (copy.deepcopy(state.get("bilingual")), state.get("bilingual_mode"))
            self.display_after = (display_settings.to_dict(), display_settings.mode != "original")
        self.outcome = {"applied": False, "error": None}

    def _apply(self, state):
        from ..timeline.studio_commands import _commit_mutation
        from ..projects.studio_runtime_state import DirtyDomain
        from ..subtitle_rules.subtitle_translation import restore_snapshot
        def mutate():
            restore_snapshot(self.project, state)
            if stored := getattr(self, '_stored_script', None):
                stored.apply(self.project, state is self.after)
            appearance = self.appearance_after if state is self.after else self.appearance_before
            for cue in self.project.cues:
                if cue.id in appearance: cue.appearance_override = copy.deepcopy(appearance[cue.id])
            display = self.display_after if state is self.after else self.display_before
            if display is not None:
                for key, value in zip(("bilingual", "bilingual_mode"), display):
                    if value is None:
                        self.project.studio_state.pop(key, None)
                    else:
                        self.project.studio_state[key] = copy.deepcopy(value)
        _commit_mutation(self.project, action_id=self.text(),
                         dirty=(DirtyDomain.CUE_CONTENT | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.NATIVE_SUBTITLE
                                | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.QC | DirtyDomain.AUTOSAVE
                                | DirtyDomain.PROJECT_METADATA | DirtyDomain.CUE_STYLE),
                         cue_ids=self.cue_ids, mutate=mutate,
                         changed=self.changed)

    def caption_writes(self):
        return CaptionWrites(translations=self.cue_ids)

    def redo(self):
        if not begin_caption_edit(self):
            return
        self.outcome.update(applied=False, error=None)
        try:
            self._apply(self.after)
        except Exception as exc:
            self.outcome["error"] = exc
            self.setObsolete(True)
            return
        self.outcome["applied"] = True

    def undo(self):
        self._apply(self.before)
        self.outcome["applied"] = False


class ManualTranslationCommand(QUndoCommand):
    """One record and render entry; unrelated translations keep their identity."""
    def __init__(self, project, cue, value, changed=None, *, target=None):
        super().__init__('编辑译文')
        from ..subtitle_rules import subtitle_translation as st
        from ..timeline.managed_caption_fields import managed_root
        self.project, self.cue_id, self.changed = project, cue.id, changed
        value = whole_characters(str(value or ''))
        self._caption_revision = getattr(getattr(project, '_studio_state_runtime', None), 'revision', 0)
        from ..projects.unified_document import attached
        if attached(project) is not None:
            # Legacy reconciliation belongs to the same writer decision as the edit.
            from .caption_proposals import describe_manual
            describe_manual(self, cue, value, target)
            return
        root = managed_root(project)
        if root is not None:
            self._prepare_managed(root, cue, value, target)
            return
        meta = project.generation_metadata
        if not st._valid_container(meta.get(st.RECORDS_KEY)):
            st.migrate(project)
        else:
            container = meta[st.RECORDS_KEY]
            rendered = meta.get(st.RENDER_KEY, {}).get(cue.id, '')
            record = container['records'].get(cue.id)
            if str(rendered or '').strip() and (not isinstance(record, dict) or str(record.get('text') or '') != str(rendered)):
                # Reuse the legacy reconciliation on just this target. Do not
                # deepcopy or overwrite unrelated records / in-flight results.
                small = dict(container, records={cue.id: record} if record else {})
                reconciled, _ = st._migrated_container({st.RECORDS_KEY:small,st.RENDER_KEY:{cue.id:rendered}},[cue])
                updated = dict(container['records']);updated[cue.id] = reconciled['records'][cue.id]
                meta[st.RECORDS_KEY] = dict(container, records=updated, history=reconciled['history'])
        self.target = st.container_target(project)
        if target is not None and st.normalize_target(target) != self.target:
            raise ValueError('译文语言已切换，请重新选择字幕后编辑')
        self._describe(copy.deepcopy(st.read_records(project).get(cue.id)), cue, value)
        self.had_container = st._valid_container(meta.get(st.RECORDS_KEY))
        self.had_render = st.RENDER_KEY in meta
        self.before_render = meta.get(st.RENDER_KEY, {}).get(cue.id)

    def _describe(self, before, cue, value):
        from ..subtitle_rules import subtitle_translation as st
        from ..projects.document_read import read_fields
        self.before = before
        self.after = st._record(value, cue.text, origin=st.ORIGIN_MANUAL, target=self.target,
                               previous=st._pushed_previous(self.before), cleared=True if not value else None)
        from ..subtitle_rules.punctuation_style import punctuation_epoch
        self.after['manual_punctuation_epoch'] = punctuation_epoch(read_fields(self.project, 'studio_state'))
        self.history = {'at': st._now(), 'kind': 'manual', 'cue_id': cue.id,
                        'target': self.target, 'cleared': not bool(value)}

    def _prepare_managed(self, root, cue, value, target):
        """The same facts from the published captions; nothing is lent or rewritten."""
        from ..subtitle_rules import subtitle_translation as st
        from ..projects.document_read import read_fields
        from ..timeline.managed_caption_fields import ensure_records
        root = ensure_records(self.project, root)
        header = root.translation_record_header()
        self.target = st.container_target_value(header or {})
        if target is not None and st.normalize_target(target) != self.target:
            raise ValueError('译文语言已切换，请重新选择字幕后编辑')
        record, rendered = root.translation_at(cue.id, record=True), root.translation_at(cue.id)
        self.reconciled = ()
        if header is not None and str(rendered or '').strip() and (
                not isinstance(record, dict) or str(record.get('text') or '') != str(rendered)):
            small = dict(header, records={cue.id: record} if record else {})
            small, _ = st._migrated_container({st.RECORDS_KEY: small, st.RENDER_KEY: {cue.id: rendered}}, [cue])
            self.reconciled = tuple(small['history'][len(header.get('history', ())):])
            record = small['records'][cue.id]
        self._describe(record, cue, value)
        self.had_container = header is not None
        self.had_render = st.RENDER_KEY in read_fields(self.project, 'generation_metadata')
        self.before_render = rendered

    def _apply_managed(self, record, redo, dirty):
        from ..subtitle_rules import subtitle_translation as st
        from ..subtitle_rules.current_issues import invalidate
        from ..timeline.caption_revision import editable
        from ..timeline.managed_caption_fields import commit_fields, managed_root, reviewed_inputs
        import marshal
        root = managed_root(self.project)
        row = root.tree.get_by_id(self.cue_id) if root is not None else None
        if row is None:
            return False
        header = root.translation_record_header()
        if header is None:
            header = st._empty_container()
            header['target'] = self.target
            header.pop('records')
        if st.container_target_value(header) != self.target:
            raise ValueError('译文语言已变化，不能向另一语言写入旧编辑')
        history = list(header.get('history', ()))
        if not redo and self.history in history:
            del history[len(history) - 1 - history[::-1].index(self.history)]       # two edits can share a second
        history.extend(entry for entry in getattr(self, 'reconciled', ()) if entry not in history)
        if redo:
            history.append(self.history)
        header['history'] = history[-st.MAX_HISTORY:]
        text = str(record.get('text') or '') if record is not None else self.before_render
        patch = marshal.dumps(({self.cue_id: text or None}, {self.cue_id: record}, header), 4)
        if not redo and not self.had_container:
            # Undo of the very first translation leaves no container behind.
            base = root
            while vars(base).get('row_owner') == (self.cue_id, 'translation'):
                base = base.parent
            if base.translation_record_header() is None:
                patch = None
        runtime = commit_fields(self.project, root, editable(row), 'translation', action_id=self.text(), dirty=dirty,
                                state=reviewed_inputs(self.project), metadata_fields=(st.RECORDS_KEY, st.RENDER_KEY),
                                translations=patch, stamp=self.history['at'])
        st.mark_manual_intent(self.project, self.cue_id)
        invalidate(self.project, (self.cue_id,))
        if self.changed is not None and not runtime.has_subscribers:
            self.changed()
        return True

    def _apply(self, record, *, redo):
        from ..subtitle_rules import subtitle_translation as st
        from ..timeline.studio_commands import _commit_mutation
        from ..projects.studio_runtime_state import DirtyDomain
        from ..subtitle_rules.current_issues import invalidate
        def mutate():
            meta = self.project.generation_metadata
            container = meta.get(st.RECORDS_KEY)
            if not st._valid_container(container):
                # A macro or a timing handoff can still take the original
                # transaction after construction deferred legacy migration.
                container = copy.deepcopy(getattr(self, 'migration', None)) or st._empty_container(self.target)
                meta[st.RECORDS_KEY] = container
            if st.container_target_value(container) != self.target:
                raise ValueError('译文语言已变化，不能向另一语言写入旧编辑')
            records = dict(container['records'])
            if record is None:
                records.pop(self.cue_id, None)
            else:
                records[self.cue_id] = copy.deepcopy(record)
            container['records'] = records
            history = [entry for entry in container.get('history', ()) if entry is not self.history]
            if not redo and len(history) == len(container.get('history', ())) and self.history in history:
                # Captions borrowed or reopened since the edit hold an equal copy of its entry.
                del history[len(history) - 1 - history[::-1].index(self.history)]
            if redo:
                history.extend(entry for entry in getattr(self, 'reconciled', ()) if entry not in history)
                history.append(self.history)
            container['history'] = history[-st.MAX_HISTORY:]
            view = dict(meta.get(st.RENDER_KEY, {}))
            value = str(record.get('text') or '') if record is not None else self.before_render
            if value:view[self.cue_id] = value
            else:view.pop(self.cue_id, None)
            if view or self.had_render or redo:meta[st.RENDER_KEY] = view
            else:meta.pop(st.RENDER_KEY, None)
            if not redo and not self.had_container and not records:
                meta.pop(st.RECORDS_KEY, None)
            st.mark_manual_intent(self.project, self.cue_id)
            invalidate(self.project, (self.cue_id,))
        dirty = (DirtyDomain.CUE_CONTENT | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.NATIVE_SUBTITLE |
                 DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.AUTOSAVE | DirtyDomain.PROJECT_METADATA)
        if self._apply_managed(record, redo, dirty):
            return
        _commit_mutation(self.project, action_id=self.text(), cue_ids=(self.cue_id,), dirty=dirty,
            mutate=mutate, changed=self.changed,
            studio_state_keys=(),
            generation_metadata_keys=(st.RECORDS_KEY, st.RENDER_KEY))

    def caption_writes(self):
        return CaptionWrites(translations=(self.cue_id,))

    def redo(self):
        if begin_caption_edit(self):
            self._apply(self.after, redo=True)
    def undo(self):self._apply(self.before, redo=False)


def set_manual_translation(page, cue_id, text, changed=None, *, target=None) -> bool:
    """One manual text transaction, preserving/remapping the daily's local formatting."""
    from ..subtitle_rules.subtitle_translation import clean_translation, source_sha
    from ..caption_style.text_marks import layer_marks, remap_marks, with_marks
    from ..timeline.studio_commands import SetCueFieldsCommand
    project = page.session.project if hasattr(page, "session") else page.project
    if not project:
        return False
    from .rehearsal import in_step, one_step
    stack = page.session.undo_stack
    project = in_step(stack, project)
    from ..projects.document_read import read_selected, read_value
    cue = next(iter(read_selected(project, (str(cue_id),))), None)
    if cue is None:
        return False
    old = (read_value(project, "generation_metadata", "translations") or {}).get(cue.id, "")
    value = clean_translation(text)
    from ..caption_style.text_marks import translation_text_override
    override = translation_text_override(cue, old, value)
    command = ManualTranslationCommand(project, cue, value, changed, target=target)
    style_changed = override != cue.appearance_override
    if old == value and not style_changed and (command.before or {}).get('manual_punctuation_epoch',0)==command.after['manual_punctuation_epoch'] and (command.before is None or command.before.get('origin') == 'manual' and command.before.get('status') != 'failed' and command.before.get('source_sha') == source_sha(cue.text) and not command.before.get('legacy')):
        return False
    if not style_changed:
        stack.push(command)
        return True
    with one_step(stack, project, "编辑译文") as step:
        step.push(command)
        step.push(SetCueFieldsCommand(step.project, cue.id, {"appearance_override": override}, "保留译文局部格式", changed))
    return True
