"""Verified text-command submission shared by review and find/replace."""
from dataclasses import dataclass, field
from uuid import uuid4

from ..diagnostics.event_log import emit
from ..projects.studio_runtime_state import state_for


# What an operation is to 兔白记忆. The command's own origin stays: it also steers punctuation and refused machine text.
_MEMORY_ORIGIN = {'adopt': 'model_adoption', 'adopt_selected': 'model_adoption', 'adopt_all': 'model_adoption',
                  'revert': 'restore', 'restore': 'restore', 'manual_edit': 'user_edit'}


@dataclass
class TextEditResult:
    operation_id: str = field(default_factory=lambda: uuid4().hex)
    states: dict = field(default_factory=dict)
    error: str = ''
    revision_before: int = 0
    revision_after: int = 0
    cue_count: int = 0

    @property
    def changed(self):
        return {key for key, state in self.states.items() if state == 'changed'}


def submit_text_changes(page, values, expected, *, label, operation='replace', operation_id=None, **command_options):
    from .subtitle_text_targets import entry_lookup
    from ..timeline.studio_commands import BatchReplaceTextCommand
    project = page.session.project
    result = TextEditResult(operation_id=operation_id or uuid4().hex)
    result.revision_before = state_for(project).revision
    live = entry_lookup(project, targets=[entry.target for entry in expected.values()])
    # 添加标点: captions whose automatic final mark this edit turns off or back on.
    end_marks = dict(command_options.pop('end_marks', None) or {})
    accepted = {}
    from .replace_targets import replacement_locks, stored_replacement
    blocked = replacement_locks(project, page)
    for key, value in values.items():
        before, now = expected.get(key), live.get(key)
        if now is not None:
            value = stored_replacement(now.target, value)
        if before is None or now is None or before.target != now.target:
            result.states[key] = 'missing'
        elif blocked(now.target):
            result.states[key] = 'locked'
        elif now.text == value and not (now.target.storage == 'cue' and now.target.cue_id in end_marks):
            result.states[key] = 'already_target'
        elif now != before:
            result.states[key] = 'conflict'
        else:
            accepted[key] = value
    if not accepted and 'locked' in result.states.values():
        from ..i18n import tr
        result.error = tr('这条字幕或它的轨道已锁定，请先解锁')
    emit('text_edit.command', module=__name__, operation_id=result.operation_id,
         action=operation, project_id=project.project_id, project_object=id(project),
         revision_before=result.revision_before,
         targets=[dict(key=key, **expected[key].target.to_dict()) for key in accepted])
    if accepted:
        try:
            options = dict(command_options)
            records = options.get('proofread_records')
            if records is not None:
                options['proofread_records'] = {key: record for key, record in records.items() if key in accepted}
            marks = {live[key].target.cue_id: end_marks[live[key].target.cue_id] for key in accepted
                     if live[key].target.storage == 'cue' and live[key].target.cue_id in end_marks}
            if marks:
                options['end_marks'] = marks
            command = BatchReplaceTextCommand(project,
                {live[key].target.cue_id: text for key, text in accepted.items() if live[key].target.storage == 'cue'},
                translation_values={live[key].target.cue_id: (text, live[key].target.language)
                                    for key, text in accepted.items() if live[key].target.storage == 'translation'},
                needle=label, changed=page._changed, **options)
            command.setText(label)
            command.memory_origin = _MEMORY_ORIGIN.get(operation)
            # QUndoStack invokes Python virtual redo through Qt: an exception can reach
            # sys.excepthook while push() still returns normally. The first redo keeps it
            # and drops the command, so nothing half done enters the history. Applying
            # inside push() is what lets the version history and 兔白记忆 see the edit.
            def written():
                # What the command works on: a draft while the step is tried, the film itself without a writer.
                actual = entry_lookup(command.project, targets=[live[key].target for key in accepted])
                for key, value in accepted.items():
                    # An emptied text has no entry any more, and a translation is stored without outer spaces.
                    stored = actual[key].text if key in actual else ''
                    same = stored == value or live[key].target.storage == 'translation' and stored == value.strip()
                    result.states[key] = 'changed' if same or not stored and not value.strip() else 'failed'
                return bool(result.changed)
            # Rehearsal may omit unrelated proofread proposals. This check reads
            # the edited text targets only. An arbitrary first_check needs all rows.
            written.checks_text_only = all(live[key].target.layer == 'original' for key in accepted)
            command.first_check = written
            page.session.undo_stack.push(command)
            if command.failure is not None:
                raise command.failure
        except Exception as exc:
            result.error = str(exc)
            result.states.update({key: 'failed' for key in accepted})
    result.revision_after = state_for(project).revision
    result.cue_count = len({live[key].target.cue_id for key in result.changed})
    page._last_text_edit_result = result
    if result.changed:
        history = getattr(page, '_text_edit_operations', None)
        if history is None:
            history = page._text_edit_operations = []
        history.append((project.project_id, result.revision_after, result.operation_id))
        del history[:-128]
    emit('text_edit.result', module=__name__, operation_id=result.operation_id, action=operation,
         project_id=project.project_id, revision_before=result.revision_before,
         revision_after=result.revision_after, states=result.states,
         changed_count=len(result.changed), cue_count=result.cue_count, error=result.error)
    return result


def save_operation_ids(page, project, revision):
    """Capture before starting the writer; later edits get no saved receipt."""
    return tuple(operation_id for project_id, edited_revision, operation_id in
                 getattr(page, '_text_edit_operations', ())
                 if project_id == project.project_id and edited_revision <= revision)


def record_text_save(operation_ids, *, kind, revision, generation, error=''):
    for operation_id in operation_ids:
        emit('text_edit.save', module=__name__, operation_id=operation_id,
             save_kind=kind, saved_revision=revision, saved_generation=generation,
             result='failed' if error else 'saved', error=str(error))
