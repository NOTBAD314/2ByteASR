"""Edit a caption in place in the caption list (2026-12-09).

Double-clicking a list row used to open the canvas caption card. The card
stays for canvas clicks, the edit button and E/Enter; a double-click on the
list now edits right there, over the row's sentence lines:

- single-layer view: one field for the layer that was clicked;
- bilingual view: translation over original in the same card, as the row
  shows them; Tab / Shift+Tab move between the two.

Keys (flow editing): Enter commits and stays on the row, Shift+Enter is a new
line, Ctrl+Enter commits and edits the next caption (the video seeks to its
start), Ctrl+Shift+Enter goes to the previous one, Esc discards and gives the
keyboard back to the list so the global playback keys work again. Clicking
elsewhere commits.

Commits go through ``cue_controller.set_text`` / ``set_translation`` (the
incremental text path) with the same checks as the caption card (deleted
caption, locked track, conflicting write, IME candidate). Both layers of one
caption are one undo step, and every caption committed here is its own undo
step: the run of merged text edits is sealed when the editor moves on.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QLabel, QPlainTextEdit,
                               QStyleOptionViewItem, QVBoxLayout)

from ..i18n import tr

LAYERS = ('translation', 'original')
HINT = '回车提交 · Ctrl+回车 提交并编辑下一句 · Tab 切换原文/译文 · Esc 取消'
HINT_SINGLE = '回车提交 · Ctrl+回车 提交并编辑下一句 · Esc 取消'


class InlineListField(QPlainTextEdit):
    """One text layer of the list editor; owns its keys while focused."""

    submit_requested = Signal(int)   # 0 stay, +1 next caption, -1 previous caption
    cancel_requested = Signal()
    switch_requested = Signal(int)
    MAX_LINES = 5

    def __init__(self, layer: str, parent=None):
        super().__init__(parent)
        self.layer = layer
        self.composing = False
        self.setObjectName('cueListInlineField')
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTabChangesFocus(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(2)
        self.setPlaceholderText(tr('译文') if layer == 'translation' else tr('原文'))

    def event(self, event) -> bool:
        # The page's shortcuts (Space, Q/W, Ctrl+Z…) must not fire while typing.
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            if not self.composing:
                backwards = (event.key() == Qt.Key.Key_Backtab
                             or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                self.switch_requested.emit(-1 if backwards else 1)
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.composing:
                event.accept()
                return
            ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
            shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
            if shift and not ctrl:
                super().keyPressEvent(event)
                return
            self.submit_requested.emit((-1 if shift else 1) if ctrl else 0)
            event.accept()
            return
        if key == Qt.Key.Key_Escape and not self.composing:
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def inputMethodEvent(self, event) -> None:
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def chrome(self) -> tuple[int, int]:
        """(horizontal, vertical) pixels around the text: margins, frame, document margin."""
        margins = self.contentsMargins()
        document = 2 * int(round(self.document().documentMargin()))
        frame = 2 * self.frameWidth()
        return (margins.left() + margins.right() + document + frame,
                margins.top() + margins.bottom() + document + frame)

    def height_for_width(self, width: int) -> int:
        horizontal, vertical = self.chrome()
        lines = self.wrapped_line_count(width - horizontal - 2)
        return lines * QFontMetrics(self.font()).lineSpacing() + vertical + 2

    def wrapped_line_count(self, width: int) -> int:
        """Lines the text takes at ``width`` (QPlainTextEdit's layout counts blocks)."""
        width = max(16, int(width))
        lines = 0
        for paragraph in (self.toPlainText() or ' ').split('\n'):
            layout = QTextLayout(paragraph or ' ', self.font())
            layout.beginLayout()
            while True:
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(width)
                lines += 1
                if lines == self.MAX_LINES:
                    # The editor is scrollable past this height. A long paste
                    # need not lay out the rest of the manuscript twice.
                    layout.endLayout()
                    return lines
            layout.endLayout()
        return max(1, min(self.MAX_LINES, lines))


@dataclass
class _LayerTarget:
    target: object        # caption_editor.CaptionEditTarget
    before: str           # stored text when the editor opened
    opening: str          # text the field showed when it opened


class CueListInlineEditor(QFrame):
    """The floating in-place editor over one caption list row."""

    PAD = 6

    def __init__(self, page):
        table = page.cue_table
        super().__init__(table.viewport())
        self.page = page
        self.table = table
        self.setObjectName('cueListInlineEditor')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.cue_id = ''
        self.focus_layer = 'original'
        self._targets: dict[str, _LayerTarget] = {}
        self._project_id = ''
        self._generation = None
        self._busy = False
        self._closing = False
        self._last_top = 0
        self._scrolled_for_room = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(self.PAD + 2, self.PAD, self.PAD + 2, self.PAD - 1)
        layout.setSpacing(5)
        self.fields: dict[str, InlineListField] = {}
        for layer in LAYERS:
            field = InlineListField(layer, self)
            field.submit_requested.connect(self.commit)
            field.cancel_requested.connect(self.cancel)
            field.switch_requested.connect(self._switch)
            field.textChanged.connect(self._schedule_place)
            field.hide()
            layout.addWidget(field)
            self.fields[layer] = field
        self.error_label = QLabel(self)
        self.error_label.setObjectName('cueListInlineError')
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)
        self.hint_label = QLabel(self)
        self.hint_label.setObjectName('cueListInlineHint')
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        self.hide()
        self._place_timer = QTimer(self)
        self._place_timer.setSingleShot(True)
        self._place_timer.setInterval(0)
        self._place_timer.timeout.connect(self.place)
        table.verticalScrollBar().valueChanged.connect(self._schedule_place)
        # Switching workspaces changes the stretched caption column without
        # necessarily scrolling or editing. Follow the actual row width.
        table.horizontalHeader().sectionResized.connect(self._schedule_place)
        model = table.model()
        for signal in (model.modelReset, model.layoutChanged, model.rowsInserted, model.rowsRemoved):
            signal.connect(self._schedule_place)
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._focus_changed)

    # ------------------------------------------------------------ state
    @property
    def is_open(self) -> bool:
        # A hidden *parent* can be a temporarily folded panel. Its draft is
        # still live for Save and for the unsaved-changes check.
        return bool(self.cue_id) and not self.isHidden()

    def visible_fields(self) -> list[InlineListField]:
        return [self.fields[layer] for layer in LAYERS if layer in self._targets]

    def has_pending_changes(self) -> bool:
        return bool(self.cue_id) and any(
            self.fields[layer].composing or self.fields[layer].toPlainText() != entry.opening
            for layer, entry in self._targets.items())

    def commit_for_save(self) -> bool:
        if any(field.composing for field in self.visible_fields()):
            return self._reject('输入法候选尚未确认，请先确认候选再保存')
        return self.commit(restore_focus=False)

    def owns_keyboard(self) -> bool:
        """For the page's shortcut gate: typing here (IME may briefly clear focus)."""
        if not self.is_open:
            return False
        focus = QApplication.focusWidget()
        return focus is None or focus is self or self.isAncestorOf(focus)

    def layers_for(self, cue, layer: str) -> tuple[str, ...]:
        model = self.page.cue_model
        can_translate = bool(model.editing_translation(cue))
        if model.text_layer == 'bilingual' and can_translate:
            return LAYERS
        if layer == 'translation' and can_translate:
            return ('translation',)
        return ('original',)

    # ------------------------------------------------------------ open
    def open(self, cue_id: str, layer: str) -> bool:
        page = self.page
        project = getattr(page, 'project', None)
        if project is None:
            return False
        if self.is_open:
            if self.cue_id == str(cue_id):
                self._focus(layer if layer in self._targets else self.focus_layer)
                return True
            if not self.commit(0, restore_focus=False):
                return False
        model = page.cue_model
        row = model.row_for_cue_id(str(cue_id))
        if row < 0:
            return False
        cue = model.cue_at(row)
        # One editor owns a caption at a time: settle the canvas card first.
        if getattr(page, '_caption_draft', None) is not None or getattr(page, '_caption_following', False):
            if not page._end_caption_editor(keep_open=False, restore_focus=False):
                return False
        layers = self.layers_for(cue, layer)
        layer = layer if layer in layers else layers[-1]
        if page.cue_controller.keeps_locked(cue):
            return False
        locked = page.timeline.locked_speakers
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_text
        styled = not add_mode_editing(project)
        targets: dict[str, _LayerTarget] = {}
        for name in layers:
            target = page._resolve_caption_edit_target(cue.id, name)
            if target is None:
                continue
            if target.track_id in locked or (name == 'translation' and 'translation' in locked):
                if name == layer:
                    page.save_state.setText(tr('轨道已锁定，请先解锁'))
                    return False
                continue
            stored = target.read(project)
            if stored is None:
                continue
            shown = stored
            if styled:
                shown = model.translation_text(cue) if name == 'translation' else model.original_text(cue)
            elif name == 'original':
                shown = editor_text(project, cue)  # with the automatic 、。 (2026-12-13, user)
            targets[name] = _LayerTarget(target, stored, shown)
        if layer not in targets:
            return False
        self.cue_id = cue.id
        self._targets = targets
        self._project_id = project.project_id
        self._generation = page.session.generation
        self.focus_layer = layer
        self._scrolled_for_room = False
        two = len(targets) > 1
        from .studio_cue_table import CueReadingDelegate
        base = self.table.font()
        for name in LAYERS:
            field = self.fields[name]
            entry = targets.get(name)
            field.setVisible(entry is not None)
            if entry is None:
                continue
            field.setFont(CueReadingDelegate.primary_font(base) if two and name == 'translation'
                          else CueReadingDelegate.secondary_font(base) if two
                          else CueReadingDelegate.text_font(base))
            field.blockSignals(True)
            field.setPlainText(entry.opening)
            field.document().clearUndoRedoStacks()
            field.blockSignals(False)
            field.composing = False
            field.moveCursor(field.textCursor().MoveOperation.End)
        self.hint_label.setText(tr(HINT if two else HINT_SINGLE))
        self.error_label.hide()
        self._apply_theme()
        self.show()
        self.raise_()
        self.place()
        self._focus(layer)
        return True

    # ------------------------------------------------------------ geometry
    def _schedule_place(self, *_args) -> None:
        if self.is_open:
            self._place_timer.start()

    def _row_area(self) -> QRect | None:
        model = self.page.cue_model
        row = model.row_for_cue_id(self.cue_id)
        if row < 0:
            return None
        index = model.index(row, 3)
        rect = self.table.visualRect(index)
        if not rect.isValid() or rect.isEmpty():
            return None
        delegate = getattr(self.page, 'cue_reading_delegate', None)
        if getattr(self.table, 'reading', False) and delegate is not None:
            option = QStyleOptionViewItem()
            option.rect = rect
            option.font = self.table.font()
            return delegate._text_rect(option).adjusted(-self.PAD - 2, -self.PAD, self.PAD + 2, self.PAD)
        return rect

    def place(self) -> None:
        if not self.is_open:
            return
        area = self._row_area()
        viewport = self.table.viewport().rect()
        if area is None:
            if self.page.cue_model.row_for_cue_id(self.cue_id) < 0 and not self._cue_exists():
                self._close(restore_focus=True)
                self.page.save_state.setText(tr('这条字幕已删除或被合并，编辑已关闭'))
            return
        height = self._height_for(area.width(), hint=True)
        if height > viewport.height():
            height = self._height_for(area.width(), hint=False)   # a very short list: drop the hint line
        if area.top() + height > viewport.bottom() + 1 and not self._scrolled_for_room:
            # Make room below the row once, keeping the row's top in view.
            bar = self.table.verticalScrollBar()
            needed = min(area.top() + height - viewport.bottom(), max(0, area.top() - viewport.top()))
            self._scrolled_for_room = True
            if needed > 0 and bar.value() < bar.maximum():
                bar.setValue(min(bar.maximum(), bar.value() + needed))
                area = self._row_area() or area
        top = area.top()
        if getattr(self.table, 'reading', False) and height > area.height():
            # A wrapped shortcut hint can reach the next caption's timestamp.
            # Use the space in this card first. Long drafts still use the
            # normal floating editor without resizing any table rows.
            row = self.page.cue_model.row_for_cue_id(self.cue_id)
            if row >= 0 and height <= self.table.rowHeight(row):
                top = max(viewport.top(), self.table.rowViewportPosition(row), area.bottom() + 1 - height)
        if top + height > viewport.bottom():
            top = max(viewport.top(), viewport.bottom() - height)
        self._last_top = top
        # The wrapped hint still contributes its previous fixed width to
        # the frame minimum until Qt refreshes the layout.
        self.layout().activate()
        self.setGeometry(area.left(), top, area.width(), height)

    def _height_for(self, width: int, *, hint: bool) -> int:
        margins = self.layout().contentsMargins()
        inner = max(40, width - margins.left() - margins.right())
        height = margins.top() + margins.bottom()
        shown = 0
        for field in self.visible_fields():
            field_h = field.height_for_width(inner)
            if field.minimumHeight() != field_h or field.maximumHeight() != field_h:
                field.setFixedHeight(field_h)
            height += field_h
            shown += 1
        self.hint_label.setVisible(hint)
        for label in (self.error_label, self.hint_label):
            if not label.isHidden():
                if label.minimumWidth() != inner or label.maximumWidth() != inner:
                    label.setFixedWidth(inner)
                height += label.heightForWidth(inner) if label.wordWrap() else label.sizeHint().height()
                shown += 1
        return height + self.layout().spacing() * max(0, shown - 1)

    def _cue_exists(self) -> bool:
        project = getattr(self.page, 'project', None)
        entry = next(iter(self._targets.values()), None)
        return bool(project is not None and entry is not None and entry.target.resolve(project) is not None)

    def _apply_theme(self) -> None:
        from .studio_cue_table import _paint_theme
        from ..design.ui_theme import blend_hex
        theme, _palette, _status = _paint_theme()
        self._theme = theme
        field_css = (f"QPlainTextEdit#cueListInlineField {{ background: transparent; border: none; padding: 0px; margin: 0px; "
                     f"color: {theme.text}; selection-background-color: {blend_hex(theme.surface_elevated, theme.accent, 0.35)}; }}")
        for field in self.fields.values():
            field.setStyleSheet(field_css)
        self.hint_label.setStyleSheet(f"QLabel#cueListInlineHint {{ color: {theme.text_muted}; font-size: 11px; }}")
        self.error_label.setStyleSheet(f"QLabel#cueListInlineError {{ color: {theme.danger}; font-size: 12px; }}")

    def paintEvent(self, event) -> None:
        theme = getattr(self, '_theme', None)
        if theme is None:
            return super().paintEvent(event)
        from ..design.ui_theme import blend_hex
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(theme.accent), 1.6))
        painter.setBrush(QColor(blend_hex(theme.surface_elevated, theme.accent, 0.07)))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.8, 0.8, -0.8, -0.8), 9, 9)
        fields = self.visible_fields()
        if len(fields) > 1:
            y = fields[1].geometry().top() - self.layout().spacing() / 2.0
            painter.setPen(QPen(QColor(blend_hex(theme.surface_elevated, theme.text, 0.16)), 1.0))
            painter.drawLine(QPointF(self.PAD + 2, y), QPointF(self.width() - self.PAD - 2, y))
        painter.end()

    # ------------------------------------------------------------ focus
    def _focus(self, layer: str) -> None:
        field = self.fields.get(layer)
        if field is None or layer not in self._targets:
            return
        self.focus_layer = layer
        field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _switch(self, direction: int) -> None:
        layers = [layer for layer in LAYERS if layer in self._targets]
        if len(layers) < 2:
            return
        current = layers.index(self.focus_layer) if self.focus_layer in layers else 0
        self._focus(layers[(current + direction) % len(layers)])

    def _focus_changed(self, _old, new) -> None:
        if not self.is_open or self._closing or self._busy:
            return
        if not self.isVisible() or self.page.panel_layout.view.changing:
            return
        if new is not None and (new is self or self.isAncestorOf(new)):
            if isinstance(new, InlineListField):
                self.focus_layer = new.layer
            return
        if new is None or QApplication.activePopupWidget() is not None:
            return  # IME start-up, or the text box's own context menu
        if any(field.composing for field in self.visible_fields()):
            return
        if not new.isVisible() or not new.window().isVisible():
            # A hidden, pre-built window focusing its own field (the find
            # dialog warms up in the background) is not a click elsewhere.
            QTimer.singleShot(0, self._reclaim_focus)
            return
        QTimer.singleShot(0, self._commit_after_focus_left)

    def _reclaim_focus(self) -> None:
        focus = QApplication.focusWidget()
        if self.is_open and not self._busy and (focus is None or not focus.isVisible()
                                                 or not focus.window().isVisible()):
            self._focus(self.focus_layer)

    def _commit_after_focus_left(self) -> None:
        if not self.is_open or self._busy or not self.isVisible() or self.page.panel_layout.view.changing:
            return
        focus = QApplication.focusWidget()
        if focus is not None and (focus is self or self.isAncestorOf(focus)):
            return
        self.commit(0, restore_focus=False)

    # ------------------------------------------------------------ commit
    def _reject(self, message: str) -> bool:
        self.error_label.setText(tr(message))
        self.error_label.show()
        self.page.save_state.setText(tr(message))
        self.place()
        return False

    def neighbor_id(self, direction: int) -> str:
        model = self.page.cue_model
        row = model.row_for_cue_id(self.cue_id)
        target = row + (1 if direction > 0 else -1)
        if row < 0 or not 0 <= target < model.rowCount():
            return ''
        return model.cue_at(target).id

    def commit(self, navigate: int = 0, *, restore_focus: bool = True) -> bool:
        if not self.is_open or self._busy:
            return False
        page = self.page
        project = getattr(page, 'project', None)
        self._busy = True
        try:
            for field in self.visible_fields():
                if field.composing:
                    method = QApplication.inputMethod()
                    if method is not None:
                        method.commit()
                    if field.composing:
                        return self._reject('输入法候选尚未确认，请先确认候选再提交')
            if (project is None or project.project_id != self._project_id
                    or page.session.generation != self._generation):
                return self._reject('工程已切换，输入已保留；请复制后在当前工程里重新编辑')
            next_id = self.neighbor_id(navigate) if navigate else ''
            from ..subtitle_rules.subtitle_translation import clean_translation
            locked = page.timeline.locked_speakers
            plan = []
            for layer in LAYERS:
                entry = self._targets.get(layer)
                if entry is None:
                    continue
                value = self.fields[layer].toPlainText()
                cue = entry.target.resolve(project)
                if cue is None:
                    return self._reject('这条字幕已删除或被合并，输入已保留')
                current = entry.target.read(project)
                if current is None:
                    return self._reject('译文目标语言已变化，输入已保留')
                if layer == 'translation':
                    value = clean_translation(value)
                if cue.speaker_id in locked or (layer == 'translation' and 'translation' in locked):
                    return self._reject('当前字幕轨道已锁定，输入已保留；解锁后可直接重试')
                if page.cue_controller.keeps_locked(cue):
                    return self._reject('字幕已锁定，请先解锁')
                stored, end_mark = value, None
                if layer == 'original' and value != entry.opening:
                    from ..subtitle_rules.punctuation_style import add_mode_editing, editor_value
                    if add_mode_editing(project):
                        stored, end_mark = editor_value(project, cue, value)
                if current != entry.before and current != stored:
                    return self._reject('同一文本已有其他修改，输入已保留；请比较当前文本后再提交')
                if value != entry.opening and (current == entry.before or current != stored):
                    plan.append((layer, entry, stored, end_mark))
            if plan and not self._apply(plan):
                return self._reject('字幕写入未成功，输入已保留，可重试')
            layer = self.focus_layer
            self._close(restore_focus=restore_focus and not next_id)
        finally:
            self._busy = False
        if next_id:
            self.go_to(next_id, layer)
        return True

    def _apply(self, plan) -> bool:
        page = self.page
        project = page.project
        stack = page.undo_stack
        from contextlib import nullcontext
        from .rehearsal import one_step
        ok = True
        with one_step(stack, project, tr('编辑字幕与译文')) if len(plan) > 1 else nullcontext():
            for layer, entry, value, end_mark in plan:
                if layer == 'translation':
                    done = page.cue_controller.set_translation(entry.target.cue_id, value,
                                                               target=entry.target.language)
                else:
                    done = page.cue_controller.set_text(
                        entry.target.cue_id, value, **({} if end_mark is None else {'end_mark': end_mark}))
                ok = bool(done) and ok
        if any(entry.target.read(project) != value for _layer, entry, value, _mark in plan):
            ok = False
        if ok:
            from ..timeline.studio_commands import seal_undo_merge
            from ..subtitle_rules.current_issues import invalidate
            seal_undo_merge(stack)
            invalidate(project)
            refresh = getattr(page, '_refresh_ass_preview', None)
            if callable(refresh):
                refresh()
        return ok

    def cancel(self) -> None:
        if self.is_open and not self._busy:
            self._close(restore_focus=True)

    def _close(self, *, restore_focus: bool) -> None:
        self._closing = True
        try:
            self._place_timer.stop()
            self.cue_id = ''
            self._targets = {}
            self.error_label.hide()
            for field in self.fields.values():
                field.composing = False
            self.hide()
            if restore_focus:
                self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        finally:
            self._closing = False

    # ------------------------------------------------------------ flow
    def go_to(self, cue_id: str, layer: str) -> bool:
        page = self.page
        model = page.cue_model
        row = model.row_for_cue_id(cue_id)
        if row < 0:
            return False
        cue = model.cue_at(row)
        page.select_cue(cue.id)
        page._seek(cue.start_ms / 1000.0)
        self.table.scrollTo(model.index(row, 3), QAbstractItemView.ScrollHint.EnsureVisible)
        sync_timeline_layer(page, layer)
        return self.open(cue.id, layer)


def editor_for(page) -> CueListInlineEditor | None:
    editor = getattr(page, '_list_inline_editor', None)
    if editor is None and getattr(page, 'cue_table', None) is not None:
        editor = page._list_inline_editor = CueListInlineEditor(page)
    return editor


def sync_timeline_layer(page, layer: str) -> None:
    if layer not in LAYERS:
        return
    page._syncing_layer_from_table = True
    try:
        page.timeline.set_subtitle_layer(layer)
    finally:
        page._syncing_layer_from_table = False


def begin_list_inline_edit(page, cue_id: str, layer: str) -> bool:
    """Double-click entry: select the caption and edit it in its list row."""
    editor = editor_for(page)
    if editor is None:
        return False
    page.select_cue(cue_id)
    sync_timeline_layer(page, layer)
    return editor.open(cue_id, layer)
