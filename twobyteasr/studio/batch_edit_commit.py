"""Adopt the checked manuscript changes as one existing Studio history operation."""
from __future__ import annotations

from itertools import zip_longest
from weakref import ref

from ..projects.document_read import EvidenceReadView, published_root, read_fields, read_records_only
from ..projects.save_ownership import access
from ..projects.unified_document import attached
from ..timeline.caption_locks import command_blocked
from ..timeline.studio_commands import BatchReplaceTextCommand, MutationOrigin
from .batch_edit_source import Manuscript, STALE


def _check_source(page, preview):
    previous = preview.source
    if not previous.current(page, preview.scope):
        raise ValueError(STALE)
    current = Manuscript(page)
    if current.policy != previous.policy or current.version != previous.version:
        raise ValueError(STALE)
    # A published root is immutable. Legacy callers may still edit a list or change
    # manual confirmations in place without notifying any revision or stack.
    if current.root is None or current.root is not previous.root:
        if any(a != b for a, b in zip_longest(current.blocks(), preview.blocks)):
            raise ValueError(STALE)
    editor = getattr(page, 'translation_text', None)
    inline = getattr(getattr(page, 'timeline', None), '_inline_editor', None)
    if (getattr(page, '_caption_draft', None) is not None or getattr(editor, 'dirty', False)
            or getattr(getattr(page, '_list_inline_editor', None), 'is_open', False)
            or (inline is not None and inline.isVisible()) or getattr(page, '_studio_ime_composing', False)
            or getattr(editor, 'composing', False) or getattr(current.project, '_caption_preview_active', False)):
        raise ValueError('还有未结束的编辑，请先完成编辑后重新预览。')


def _limit_translation_writes(command):
    # The regular editor reconciles legacy render-only rows when it builds a
    # translation snapshot. Unchecked siblings must keep their exact representation.
    before, after = command.translation_before, command.translation_after
    if before is None:
        return
    bank = before['translation_records']
    if not bank:
        raise ValueError(STALE)
    new = after['translation_records']
    records = dict(bank['records'])
    view = dict(before['translations'] or {})
    for key in command.translation_values:
        records[key] = new['records'][key]
        view[key] = after['translations'][key]
    from ..subtitle_rules.subtitle_translation import MAX_HISTORY
    # Any legacy reconciliation accompanied a changed full bank that we
    # intentionally did not install. Keep just the actual manual edit receipt.
    event = new['history'][-1]
    if event.get('kind') != 'manual_batch' or set(event['cue_ids']) != set(command.translation_values):
        raise ValueError(STALE)
    history = [*(bank.get('history') or ()), event][-MAX_HISTORY:]
    after['translation_records'] = dict(bank, records=records, history=history)
    after['translations'] = view


def _written(command):
    project = command.project
    with access(project):
        rows = read_records_only(project)
        values = command.after
        if values:
            lookup = getattr(rows, 'get_by_id', None)
            if lookup is None:
                lookup = {c.id: c for c in rows if c.id in values}.get
            if any((row := lookup(k)) is None or row.text != val for k, val in values.items()):
                return False
        if command.translation_values:
            meta = read_fields(project, 'generation_metadata')
            records = (meta.get('translation_records') or {}).get('records', {})
            view = meta.get('translations') or {}
            for key, (value, _) in command.translation_values.items():
                item = records.get(key) or {}
                if item.get('text') != value or item.get('origin') != 'manual' or view.get(key) != value:
                    return False
    return True


class _FullBatch(BatchReplaceTextCommand):
    """The draft rehearsal temporarily shadows the class hook until the writer accepts."""

    def on_screen(self):
        return self._notify


def _after_checkout(page, project, translations):
    from ..subtitle_rules.current_issues import invalidate
    from ..subtitle_rules.subtitle_translation import mark_manual_intent
    owner, window = ref(project), ref(page)
    keys = tuple(translations)

    def update(_undone):
        p, current = owner(), window()
        if p is None or current is None or current.session.project is not p:
            return
        if keys:
            for key in keys:
                mark_manual_intent(p, key)
            invalidate(p, keys)
        # On an already borrowed list the writer replaces mutable row objects.
        # The old objects retained by the table must not survive a checkout.
        table = getattr(current, 'cue_model', None)
        if table is not None and table.project is p and published_root(p) is None:
            table.refresh()

    return update


def adopt(page, preview, *, confirmed=False):
    if not confirmed:
        return 0
    if not preview.can_apply:
        raise ValueError('请先完成预览并勾选可以采用的行。')
    project = preview.source.project
    stack = page.session.undo_stack
    if getattr(stack, 'recording', False) or getattr(stack, 'macro_depth', 0):
        raise ValueError('工作台正在执行其他操作，请稍后再试。')
    with access(project):
        _check_source(page, preview)
        from ..subtitle_rules.punctuation_style import PLAIN_MARKS
        plain, translations = {}, {}
        marks, translated_marks = {}, {}

        def signs(text):
            return ''.join(c for c in text if c in PLAIN_MARKS)

        for change in preview.selected():
            target = change.line.target
            value = change.result.after
            # Changing a name must not reveal punctuation hidden by the
            # existing display style. An explicit punctuation change is literal.
            old_marks = signs(change.line.text)
            changed_marks = signs(value) != old_marks
            if target.storage == 'translation':
                translations[target.cue_id] = value, target.language
                translated_marks[target.cue_id] = changed_marks or not old_marks
            else:
                plain[target.cue_id] = value
                marks[target.cue_id] = changed_marks
        total = len(plain) + len(translations)
        if not total or preview.accepted != total:
            raise ValueError(STALE)
        from .batch_edit_projection import prepare_command
        options = dict(verbatim=marks, verbatim_translations=translated_marks)
        command = prepare_command(page, preview, plain, translations, options)
        if command is None:
            # The compatibility planner may need the full timing neighbourhood.
            # Let it read a detached view, including when same-time cues overlap.
            inputs = project
            if published_root(project) is not None:
                # Even a source-only command inspects term_word_overrides.
                # Read that bank through its immutable directory. A mutable
                # loan here retires the table root before history admission.
                inputs = EvidenceReadView(project)
                if not translations:
                    from ..timeline.studio_commands import _command_inputs
                    inputs.cues = _command_inputs(project, plain)
            need_callback = attached(project) is not None and (translations or published_root(project) is None)
            command_type = _FullBatch if need_callback else BatchReplaceTextCommand
            command = command_type(
                inputs, plain, changed=page._changed, origin=MutationOrigin.SEARCH_REPLACE,
                translation_values=translations, needle='多规则整理', **options)
            command.project = project
            if not translations and len(plain) >= 128 and len(plain) * 8 >= preview.source.total:
                command._batch_source_root = preview.source.root
            _limit_translation_writes(command)
            if need_callback:
                command._notify = _after_checkout(page, project, translations)
        command.setText(f'多规则整理 · {total} 条文字')
        if command_blocked(project, command, page) or page.session.project is not project:
            raise ValueError(STALE)
        # An attached writer validates and publishes the complete delta before
        # adding its cursor. Plain Qt stacks need the first-redo rollback check.
        if attached(project) is None:
            command.first_check = lambda: _written(command)
    preview.cancel('')
    stack.push(command)
    if command.failure is not None:
        raise ValueError(f'整批修改失败 · {command.failure}') from command.failure
    if not _written(command):
        raise ValueError('工作台未确认整批写入，请检查历史记录。')
    return total
