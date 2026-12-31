"""Transient ASR preview ownership, separate from authored project captions."""
from __future__ import annotations
import copy
from dataclasses import asdict

from PySide6.QtGui import QUndoCommand


class HeardCaptions(QUndoCommand):
    """The caption rows a running recognition sends. The batches of one run make one step."""
    gesture = 'recognition'

    def __init__(self, project, records):
        super().__init__('识别到的字幕')
        self.project, self.records = project, records

    def studio_proposal(self, project):
        from ..projects.studio_runtime_state import DirtyDomain as D
        return self.records, (D.CUE_MODEL | D.CUE_CONTENT | D.CUE_TIMING | D.TIMELINE_INDEX | D.TIMELINE_PIXELS
                         | D.NATIVE_SUBTITLE | D.QC | D.AUTOSAVE)


def _time(row):
    return row['start_ms'], row['end_ms'], row['id']


class _Rows:
    """The captions as they are, and what one batch makes of them."""

    def __init__(self, project):
        from ..timeline.managed_caption_fields import managed_root
        self.project = project
        root = managed_root(project)
        # Kept in time order: a batch names its own rows and their places, however long the film is.
        self.tree = root.tree if root is not None and root.tree.original_order is None else None
        self.before = None
        if self.tree is None:
            from .history_drawer_ui import _plain
            self.before = {row['id']: row for row in _plain(project, 'cues')}
        self.gone, self.written = set(), {}

    def __len__(self):
        old = self.before if self.tree is None else self.tree
        return len(old) - len(self.gone) + sum(self.held(key) is None or key in self.gone for key in self.written)

    def held(self, key):
        """The row of the project, or None."""
        if self.tree is None:
            return self.before.get(key)
        row = self.tree.get_by_id(key)
        return row.to_dict() if row is not None else None

    def get(self, key):
        """A row this batch may write to, or None."""
        if key not in self.written:
            row = self.held(key) if key not in self.gone else None
            if row is None:
                return None
            self.written[key] = copy.deepcopy(row)
        return self.written[key]

    def remove(self, key):
        if self.held(key) is not None:
            self.gone.add(key)

    def records(self):
        """What turns the project's rows into these, in time order: records of the edit history."""
        from ..projects.edit_journal import changes
        result = []
        if self.tree is None:
            rows = [self.written.get(key, row) for key, row in self.before.items() if key not in self.gone or key in self.written]
            rows += [row for key, row in self.written.items() if key not in self.before]
            changes(list(self.before.values()), sorted(rows, key=_time), ['cues'], result)
            return result
        from ..projects.studio_project import StudioCue
        from ..projects.studio_revisions import RenderCueDTO
        old = {key: self.held(key) for key in {*self.gone, *self.written}}
        rows = {key: row for key, row in self.written.items() if row != old[key]}
        same = {key for key, row in rows.items() if old[key] is not None and _time(old[key]) == _time(row)}
        away = [key for key, row in old.items() if row is not None and key not in same
                and (key in rows or key in self.gone and key not in self.written)]
        for start, run in _runs(sorted((self.tree.row_number(key), old[key]) for key in away), reverse=True):
            result.append([['cues'], run, [], start])
        after = self.tree.with_visible_rows([*away, *same], [RenderCueDTO.capture(StudioCue(**row)) for row in rows.values()])
        for start, run in _runs(sorted((after.row_number(key), row) for key, row in rows.items() if key not in same)):
            result.append([['cues'], [], run, start])
        for key in same:
            changes(old[key], rows[key], ['cues', after.row_number(key)], result)
        return result


def _runs(rows, reverse=False):
    """``(place, neighbouring rows)`` of ``(place, row)`` in order; the last run first when they are taken away."""
    runs = []
    for place, row in rows:
        if runs and place == runs[-1][0] + len(runs[-1][1]):
            runs[-1][1].append(row)
        else:
            runs.append((place, [row]))
    return reversed(runs) if reverse else runs


def _accepted(page, rows):
    """Whether the writer took the rows. Nothing of the project has changed when it did not."""
    try:
        page.undo_stack.push(HeardCaptions(page.project, rows.records()))
    except (ValueError, RuntimeError) as error:
        page.save_state.setText(str(error))
        return False
    return True


def submit(page, rows, state, payload):
    """Show the rows of one batch in a project the writer holds."""
    from ..projects.document_read import read_cue_by_id, read_cues, read_fields
    from ..projects.studio_project import StudioCue
    project = page.project
    receipts = getattr(page, '_recognition_provisional_receipts', None)
    if receipts is None:
        receipts = page._recognition_provisional_receipts = {}
    states = dict(read_fields(project, 'generation_metadata').get('asr_cue_states') or {})
    after = _Rows(project)
    sent = []
    if state == 'final':
        gone = {key for key, value in states.items() if value == 'provisional'}
        gone |= set(getattr(page, '_recognition_replace_baseline_ids', None) or ())
        states.update(dict.fromkeys(gone, 'invalidated'))
        for key in gone:
            after.remove(key)
    for item in rows:
        key, start = str(item['id']), max(0, int(item.get('start_ms') or 0))
        end = max(start + 20, int(item.get('end_ms') or start + 20))
        if state == 'provisional' and after.held(key) is not None:
            if key not in receipts:
                continue                        # a cache ID never authorizes replacing existing text
            if signature(project, read_cue_by_id(project, key)) != receipts[key]:
                receipts.pop(key, None)
                states.pop(key, None)
                continue                        # retain the user's edit to a preview
        if (row := after.get(key)) is not None:
            row.update(start_ms=start, end_ms=end, text=str(item['text']))
        else:
            cue = StudioCue(id=key, start_ms=start, end_ms=end, text=str(item['text']),
                            speaker_id=str(item.get('speaker_id') or 'S00'), style_id=str(item.get('style_id') or 'default'))
            cue.validate()
            after.written[key] = asdict(cue)
        states[key] = state
        sent.append(key)
    if not _accepted(page, after):
        return
    metadata = project.generation_metadata      # which rows are still to be confirmed: derived, no step
    metadata['asr_cue_states'] = states
    if state == 'final':
        metadata['asr_replacement_mapping'] = dict(payload.get('replacement_mapping') or {})
        page._recognition_replace_baseline_ids = None
        receipts.clear()
    else:
        receipts.update((key, signature(project, read_cue_by_id(project, key))) for key in sent)
    if not page.selected_cue_id and len(after):
        page.select_cue(read_cues(project)[0].id)


def signature(project,cue):
    metadata=project.generation_metadata
    records=(metadata.get('translation_records') or {}).get('records') or {}
    return dict(cue=asdict(cue),translation=copy.deepcopy((metadata.get('translations') or {}).get(cue.id)),
                translation_record=copy.deepcopy(records.get(cue.id)))


def discard(page):
    receipts=getattr(page,'_recognition_provisional_receipts',{}) or {}
    page._recognition_provisional_receipts={}
    project=getattr(page,'project',None)
    if not receipts or project is None:return
    states=project.generation_metadata.get('asr_cue_states') or {}
    owned=[c for c in project.cues if c.id in receipts and states.get(c.id)=='provisional']
    removable={c.id for c in owned if signature(project,c)==receipts[c.id]}
    from ..projects.studio_runtime_state import DirtyDomain,state_for
    if not owned:return
    from ..projects.unified_document import attached
    if attached(project) is not None:
        rows = _Rows(project)
        for key in removable:
            rows.remove(key)
        if _accepted(page, rows):
            project.generation_metadata['asr_cue_states'] = {
                key: value for key, value in states.items() if key not in {cue.id for cue in owned}}
            if getattr(page, 'selected_cue_id', '') in removable and project.cues:
                page.select_cue(project.cues[0].id)
        return
    with state_for(project).transaction(project,action_id='discard_unaccepted_asr_preview',
        dirty=DirtyDomain.CUE_MODEL|DirtyDomain.CUE_TIMING|DirtyDomain.PROJECT_METADATA|DirtyDomain.TIMELINE_INDEX|DirtyDomain.TIMELINE_PIXELS|DirtyDomain.NATIVE_SUBTITLE|DirtyDomain.AUTOSAVE,
        affected_cue_ids={c.id for c in owned}):
        project.cues=[c for c in project.cues if c.id not in removable]
        for cue in owned:
            states.pop(cue.id,None)  # a changed preview belongs to the user's edit
    if getattr(page,'selected_cue_id','') in removable and project.cues:
        page.select_cue(project.cues[0].id)
