"""Studio history drawer. Bound sessions use only Rust-backed Qt cursors."""
from . import edit_journal_capture as local
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import fields
from datetime import datetime, timezone
from uuid import uuid4
from types import SimpleNamespace
from functools import reduce
from ..diagnostics.native_ownership import record_write
from ..i18n import bind_text
from ..projects.document_read import read_records_only
from ..projects.edit_journal import SavedFields, SavedNodes, named_captions, last_written
from ..projects.edit_journal_rows import named_rows, part as _part
from ..projects.edit_journal_replay import CaptionPlaces, replay_step
from ..timeline.history_steps import perform, idle, GaveUp

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QLineEdit, QListWidget, QPushButton, QVBoxLayout

from ..design.studio_theme import apply_secondary_surface_theme
from ..projects import project_fields
from ..projects.document_read import FieldDirectory, read_cues, read_fields, read_value
from ..projects.edit_journal import (HistoryJSON as _HistoryJSON, JournalRecords, JsonDelta, describe_array, summary,
                                     changes as _changes, compact_node,
                                     joined, readable, same_graph)
from ..projects.compact_history import DAMAGED, PackedStep, is_packed
from ..projects.save_ownership import access
from ..projects.recognition_evidence_store import EvidenceDirectory, EvidenceRef, FIELDS as EVIDENCE_FIELDS, with_attachments
from ..projects.studio_project import SubtitleProject, borrowed_record
from ..projects.studio_revisions import EDIT_JOURNAL_KEY
from ..projects.studio_runtime_state import CUE_DOMAINS, MEDIA_DOMAINS, SEQUENCE_DOMAINS, DirtyDomain, state_for
from ..timeline.studio_edit_sequence import EditSequence, replace_runtime_sequence, sequence_of

KEY = EDIT_JOURNAL_KEY
ROOT = 'root'
_LANE_NUMBER = 'stream_ordinal'
_SPEAKER_DEFAULTS = dict(name_color='', name_font='', name_bold=False)
FIELDS = tuple(item.name for item in fields(SubtitleProject) if item.name not in
               {'schema_version', 'project_id', 'created_at', 'updated_at'})


def journal(project):
    graph = read_value(project, 'studio_state', KEY) if project else None
    return graph if isinstance(graph, dict) and isinstance(graph.get('nodes'), dict) else {'head': ROOT, 'nodes': {}}


def _save(project, graph):
    with state_for(project).transaction(project, action_id='history.head',
            dirty=DirtyDomain.AUTOSAVE, snapshot_cues=False,
            studio_state_keys={KEY}, replace_state_keys={KEY}):
        return _store(project, graph)


def _store(project, graph):
    """Put the graph in the project; returns it as stored. Long steps stay packed until a save
    or a reader of the saved form writes them out (``projects/edit_journal.py``)."""
    project.studio_state[KEY] = graph
    return graph


def _plain(project, name, *, capture=False, own=deepcopy):
    """``own``: how the values are copied. A reader that only compares them passes them through."""
    with access(project):
        if capture and name=='asr_evidence':
            if external := vars(project).get('_external_asr'):
                from ..projects.recognition_evidence_store import encoded
                return _HistoryJSON(EvidenceRef(external[0], encoded(external[1])))
            return {key: _HistoryJSON(value) if own is deepcopy else value for key, value in project.asr_evidence.items()}
        if name == 'edit_sequence':
            return sequence_of(project).to_dict()
        if name == 'cues':
            return [own(borrowed_record(cue)) for cue in read_cues(project)]
        if name in ('studio_state', 'generation_metadata'):
            view = read_fields(project, name)
            if name=='generation_metadata':
                # Capture descriptors before reading any values. A command that
                # actually changes a ref still journals its reversible contents.
                if isinstance(getattr(view, 'directory', None), FieldDirectory):
                    view = view.directory.snapshot_metadata(dict)
                refs = view.attachments() if isinstance(view, EvidenceDirectory) else {}
                data = {k: _HistoryJSON(view[k]) if capture and own is deepcopy and k in EVIDENCE_FIELDS else own(view[k])
                        for k in view if k != KEY and k not in refs}
                if capture:
                    data.update({k: _HistoryJSON(ref) for k, ref in refs.items()})
                    return data
                return with_attachments(data, refs)
            return {key: own(view[key]) for key in view if key != KEY}
        return own(borrowed_record(getattr(project, name)))


def _capture(project):
    owner = vars(project).get('_formal_owner')
    if owner is not None and owner.studio_bound and not owner.legacy and owner.snapshot is not None:
        return owner.pin(project, deep=False)
    return {name: _plain(project,name,capture=True) for name in FIELDS}


def _entry(value):
    from ..projects.studio_revisions import thaw_json
    return _HistoryJSON(value) if isinstance(value, EvidenceRef) else thaw_json(value)


def _changed_entries(before, after, name, skip=()):
    """``(old, new)`` of a settings field with only the keys that may differ, or None.

    A pinned document holds one frozen entry per key, and an edit replaces the entries it
    writes. Comparing those first leaves the word archive and the edit history alone."""
    from ..projects.document_read import field_map, same_entry, thawed_fields
    from ..projects.studio_revisions import FrozenMap
    old, new = field_map(getattr(before, name)), field_map(getattr(after, name))
    if not isinstance(old, FrozenMap) or not isinstance(new, FrozenMap):
        return None
    left, right = dict(old.items), dict(new.items)
    keys = {key for key in left.keys() | right.keys() if key != KEY and key not in skip and not
            (key in left and key in right and same_entry(left[key], right[key]))}
    if name == 'studio_state':
        return thawed_fields(old, only=keys), thawed_fields(new, only=keys)
    return ({key: _entry(left[key]) for key in keys if key in left},
            {key: _entry(right[key]) for key in keys if key in right})


def _whole(rows, name):
    """Rows with what a saved form leaves out when it is not set. A step that took the document off its pinned
    form was compared across the two forms, and what only one of them spells out went down as a change."""
    unset = (_SPEAKER_DEFAULTS if name == 'speakers' else
             {'latin_font_family': ''} if name == 'styles' else
             {_LANE_NUMBER: -1} if name == 'audio_tracks' else None)
    return [{**unset, **row} for row in rows] if unset else rows


def _field(record, name):
    if isinstance(record, dict):
        return _whole(record[name], name)
    from ..projects.studio_revisions import FrozenMap, thaw_json
    value = getattr(record, name)
    if name in ('cues', 'styles', 'speakers'):
        return _whole([row.to_dict() for row in value], name)
    if name == 'media':
        return value.to_dict()
    if name == 'glossary_ids':
        return list(value)
    if name == 'generation_metadata':
        from ..projects.document_read import field_map
        frozen = field_map(value)
        if isinstance(frozen, FrozenMap):
            return {k: _entry(v) for k, v in frozen.items}
    if name == 'studio_state':
        from ..projects.document_read import thawed_fields
        return thawed_fields(value, skip=(KEY,))
    return _whole(thaw_json(value), name)


def _diff(before, after):
    result = []
    for name in FIELDS:
        if not isinstance(before, dict) and not isinstance(after, dict):
            if getattr(before, name) is getattr(after, name):
                continue
            if name in ('studio_state', 'generation_metadata'):
                pair = _changed_entries(before, after, name)
                if pair is not None:
                    _changes(*pair, [name], result)
                    continue
        _changes(_field(before, name), _field(after, name), [name], result)
    return result


def _named_rows(project, records):
    """The clips, tracks and so on that a step with these records is about."""
    def live(path):
        first, *rest = path
        value = (sequence_of(project) if first == 'edit_sequence' else read_fields(project, first)
                 if first == 'studio_state' else getattr(project, first))
        try:
            return reduce(_part, rest, value)
        except (KeyError, IndexError, AttributeError):
            return ()
    if isinstance(records, JournalRecords):
        records = records.written()
        # A ripple can keep nested sequences beside its captions, which are not written out here.
        records = [record for record in records if record[0][0] != 'studio_state']
    with access(project):
        return named_rows(records, live)


def _ancestors(graph, node):
    seen = set()
    while node != ROOT:
        if node in seen or node not in graph['nodes']:
            raise ValueError('历史分支损坏，未更改工程')
        seen.add(node)
        yield node
        node = graph['nodes'][node]['parent']
    yield ROOT


# What the program notes by itself, beside the history: it says nothing about the caption or its translation.
_EPOCH = 'appearance_generation'            # goes up at every undo and redo too, so that no old picture is shown
_RECORDS = ['generation_metadata', 'translation_records', 'records']
_LOG = 'history'                            # what was done to the translations, in words; a list that only grows
_NOTES = project_fields.record_notes()


_RECEIPTS = ['studio_state', 'caption_timeline', 'instances']
# A caption moved and put back has these beside its words; without them they mean the same (until 2026-12-24).
_MOVED = dict(word_clock_offset_ms=0, display_interval=None)


def _outside(message, path):
    error = ValueError(message)
    error.path = path                       # which field, for a report
    return error


def _as_recorded(path, held, recorded):
    """Whether the document still holds what the step says, apart from the program's own notes."""
    if held == recorded:
        return True
    if path[-1] == _EPOCH and path[0] == 'cues':
        return True
    if type(held) is not dict or type(recorded) is not dict:
        return False
    if path[0] == 'cues' and _EPOCH in held:
        return {**held, _EPOCH: 0} == {**recorded, _EPOCH: 0}
    if path[:3] == _RECEIPTS and len(path) == 4:
        return all(held.get(key, _MOVED.get(key)) == recorded.get(key, _MOVED.get(key))
                   for key in held.keys() | recorded.keys() if key != 'display_interval')
    if path in (_RECORDS[:2], _RECORDS):
        return held.keys() == recorded.keys() and all(
            key == _LOG and path != _RECORDS or _as_recorded([*path, key], held[key], recorded[key]) for key in held)
    if path[:3] == _RECORDS and len(path) == 4:         # noted when a project is opened
        return ({key: value for key, value in held.items() if key not in _NOTES}
                == {key: value for key, value in recorded.items() if key not in _NOTES})
    return False


def _replay_inside_note(data, path, old, new, splice):
    """One piece of a note of the program: put in where the note still reads as recorded, else left out.

    A visit to an older step may have taken the whole note away, and opening a project writes some anew;
    the edits after it have to stay within reach all the same."""
    try:
        parent, key = data, path[-1]
        for part in path[:-1]:
            parent = parent[part]
        if splice:
            start, held = splice[0], parent[key]
            if held[start:start+len(old)] == old:
                held[start:start+len(old)] = deepcopy(new)
        elif ([parent[key]] if type(parent) is list or key in parent else []) == old:
            if new:
                parent[key] = deepcopy(new[0])
            else:
                del parent[key]
    except (KeyError, IndexError, TypeError):
        pass


def _settle(data, path, old, new, splice):
    """Follow a record of something the editor owns as far as it still applies."""
    try:
        parent, key = data, path[-1]
        for part in path[:-1]:
            parent = parent[part]
        # A first dismissal can create an empty review/row. Undo must not
        # remove suggestions delivered after that step, nor redo replace them.
        review_container = (path[:2] == ['studio_state', 'glossary_proofread_review']
                            and (len(path) == 2 or len(path) == 4 and path[2] == 'rows')
                            and not (old and new) and any(
                                isinstance(v, dict) and (v == {} or v.get('rows') == {})
                                for v in old + new))
        review_flag = (len(path) == 5 and path[:3] == ['studio_state', 'glossary_proofread_review', 'rows']
                       and key in ('retained', 'dismissed'))
        if not splice and (review_container or review_flag or project_fields.unlisted(path)) and old != (
                [parent[key]] if type(parent) is list or key in parent else []):
            return
        if splice:
            start, held = splice[0], parent[key]
            if held[start:start+len(old)] == old:
                held[start:start+len(old)] = deepcopy(new)
        elif new:
            parent[key] = deepcopy(new[0])
        elif type(parent) is not list:
            parent.pop(key, None)
    except (KeyError, IndexError, TypeError):
        pass


def _replay_media(data, path, old, new, splice):
    """Whole media rows. What was last seen of a file stays with the row, whatever step is replayed."""
    rows = data['media_pool']
    if splice or len(path) == 2:
        start = splice[0] if splice else path[1]
        stop = start + len(old)
    else:
        start, stop, old, new = 0, len(rows), old[0], new[0]
    held = rows[start:stop]
    if list(map(project_fields.formal_media, held)) != list(map(project_fields.formal_media, old)):
        raise _outside('列表已在历史之外改变，未覆盖当前内容', [*path, start])
    rows[start:stop] = project_fields.with_observed_media(deepcopy(new), held)


def _replay(data, record, reverse, strict=False):
    """``strict``: a change made outside the history to an entry this version does not know refuses the step."""
    path, old, new, *splice = record
    if reverse:
        old, new = new, old
    if not path or path[0] not in FIELDS or path[:2] == ['studio_state', KEY]:
        raise ValueError('无效的历史字段')
    if project_fields.owned_by_editor(path) and not (strict and project_fields.unlisted(path)):
        _settle(data, path, old, new, splice)
        return
    if path[0] == 'media_pool' and len(path) <= 2 and isinstance(data['media_pool'], list):
        _replay_media(data, path, old, new, splice)
        return
    if len(path) > 4 and (splice or len(path) > 5) and (
            path[:3] == _RECEIPTS and path[4] == 'display_interval' or path[:3] == _RECORDS and path[4] in _NOTES):
        _replay_inside_note(data, path, old, new, splice)
        return
    parent = data
    for part in path[:-1]:
        parent = parent[part]
    key = path[-1]
    if splice==['speaker_fields_v1'] and path==['cues']:
        if len(old)!=len(new):raise ValueError('无效的说话人历史')
        for previous,updated in zip(old,new):
            rank,identity,speaker,*timing = previous
            if updated[:2]!=previous[:2] or not 0<=rank<len(parent[key]):
                raise ValueError('说话人历史位置已改变')
            cue = parent[key][rank]
            if cue['id']!=identity or cue['speaker_id']!=speaker or (timing and
                    [cue['end_ms'],cue['transform'].get('display_handoff')]!=timing):
                raise ValueError('字幕在历史之外改变，未覆盖当前内容')
            cue['speaker_id'] = updated[2]
            if timing:
                cue['end_ms'] = updated[3]
                if updated[4] is None:cue['transform'].pop('display_handoff',None)
                else:cue['transform']['display_handoff'] = deepcopy(updated[4])
        return
    if splice:
        start = splice[0]
        if path == ['studio_state', 'caption_ripple_disabled_speakers'] and start == 0 and not old:
            parent.setdefault(key, [])
        sequence = parent[key]
        if path == ['speakers']:
            # Histories written before 2026-12-23 leave out what a merged speaker had not set.
            old, new = ([{**_SPEAKER_DEFAULTS, **row} for row in rows] for rows in (old, new))
        held = sequence[start:start+len(old)] if isinstance(sequence, list) and 0 <= start <= len(sequence) else None
        if held is None or held != old and not (len(held) == len(old) and all(
                _as_recorded([*path, None], *pair) for pair in zip(held, old))):
            if path == [*_RECORDS[:2], _LOG]:
                return
            raise _outside('列表已在历史之外改变，未覆盖当前内容', [*path, start])
        sequence[start:start+len(old)] = deepcopy(new)
    else:
        if path[:3] == _RECORDS and len(path) == 5 and key in _NOTES:       # noted again when a project is opened
            parent.update({key: deepcopy(new[0])}) if new else parent.pop(key, None)
            return
        if path[:3] == _RECEIPTS and len(path) == 5 and key in _MOVED and (
                key == 'display_interval' or parent.get(key, 0) == (old[0] if old else 0)):
            parent.update({key: deepcopy(new[0])}) if new else parent.pop(key, None)
            return
        if path == _RECORDS[:2] and not old and key in parent and all(
                row.get('kind') == 'migrate' for row in parent[key].get(_LOG, ())):
            # An old project's translations get their records when the first edit is prepared, before its step begins.
            parent.pop(key)
        unset = -1 if key == _LANE_NUMBER else _SPEAKER_DEFAULTS.get(key) if path[0] == 'speakers' else None
        if unset is not None:               # histories written before 2026-12-24 may call it missing
            old, new = old or [unset], new or [unset]
        # Undo may materialize the default switch or drop an empty render entry.
        # These are equivalent only at these paths. Never forgive a changed value.
        if path == ['studio_state', 'caption_ripple_disabled_speakers']:
            if not old and parent.get(key) == []:
                parent.pop(key)
            elif old == [[]] and key not in parent:
                parent[key] = []
        if path[:2] == ['generation_metadata', 'translations'] and len(path) == 3:
            if old == [''] and key not in parent:
                parent[key] = ''
            elif not old and parent.get(key) == '':
                parent.pop(key)
        present = not isinstance(parent, (dict, EvidenceDirectory)) or key in parent
        if present != bool(old) or (present and not _as_recorded(path, parent[key], old[0])):
            raise _outside('字段已在历史之外改变，未覆盖当前内容', path)
        if new:
            later = key == _EPOCH and path[0] == 'cues' and parent[key] != old[0]
            parent[key] = max(parent[key], new[0]) + 1 if later else deepcopy(new[0])
        else:
            del parent[key]


def _find_words(project, data):
    """What an opening does for the captions without word times, in the document being replayed."""
    from ..timeline.studio_caption_timeline import recover_caption_words
    with access(project):
        rows = data['cues'] if 'cues' in data else _plain(project, 'cues')
        recover_caption_words(SimpleNamespace(
            cues=[SimpleNamespace(**row) for row in rows], studio_state=data['studio_state'],
            render_settings=data.get('render_settings', project.render_settings),
            asr_evidence=data.get('asr_evidence', project.asr_evidence)), allow_realign=False)


def _earlier_deltas(nodes, route):
    for identity in route:
        delta = nodes[identity]['delta']
        if is_packed(delta):
            raise ValueError(DAMAGED)
        yield delta


def _prepare(project, graph, source, target):
    graph = readable(graph)
    backward, forward = list(_ancestors(graph, source)), list(_ancestors(graph, target))
    destinations = set(forward)
    common = next(node for node in backward if node in destinations)
    route = [(node, True) for node in backward[:backward.index(common)]]
    route.extend((node, False) for node in reversed(forward[:forward.index(common)]))
    nodes = graph['nodes']
    graph = {'nodes': SavedNodes(nodes)}
    data, places = SavedFields(), CaptionPlaces()
    for step, (node, reverse) in enumerate(route):
        if is_packed(nodes[node]['delta']):
            raise ValueError(DAMAGED)
        changes = list(graph['nodes'][node]['delta'])
        for change in changes:
            if not change[0] or change[0][0] not in FIELDS or change[0][:2] == ['studio_state', KEY]:
                raise ValueError('无效的历史字段')
            field = change[0][0]
            if field not in data:
                data[field] = _plain(project, field)
        replay_step(data, changes, reverse, lambda known: _find_words(project, known),
                    graph['nodes'][node].get('captions'), places, graph['nodes'][node].get('rows'),
                    # Asked on the way back only, where the route follows ``backward``.
                    lambda path: last_written(_earlier_deltas(nodes, backward[step+1:-1]), path))
    if not data:
        return {}
    return _decode(project, data, names=True)


def _decode(project, data, names=False):
    """``names``: the way of a history without a writer, whose recorded steps count on the names filled in here."""
    if not data:
        return {}
    payload = {'schema_version': project.schema_version, 'project_id': project.project_id, 'media': _plain(project, 'media'), **data}
    for name in ('media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'styles', 'speakers'):
        if name not in payload and (('cues' in data and name in ('styles', 'speakers')) or
                set(data).intersection({'media_pool','video_tracks','audio_tracks','av_track_groups'})):
            payload[name] = _plain(project, name)
    # A film of sound alone has no picture on purpose: without this the reader takes it for an old project and adds one.
    payload.setdefault('edit_sequence', {'empty_timeline': sequence_of(project).empty_timeline})
    metadata = payload.get('generation_metadata')
    if isinstance(metadata, EvidenceDirectory):
        payload['generation_metadata'] = metadata.plain
    if not names and isinstance(payload.get('generation_metadata'), dict):
        # Building the project writes a given name for each new speaker. The writer knows nothing of it: what is
        # shown is what it accepted, and the names come with the next step or save that asks for them.
        payload['generation_metadata'] = dict(payload['generation_metadata'])
        if 'speaker_names' in payload['generation_metadata']:
            payload['generation_metadata']['speaker_names'] = deepcopy(payload['generation_metadata']['speaker_names'])
    if 'studio_state' not in payload and 'audio_tracks' in payload:
        state = _plain(project, 'studio_state')
        payload['studio_state'] = {key: state[key] for key in
                                   ('audio_master_track_id', 'audio_track_gain_db', 'audio_keyframes') if key in state}
    decoded = SubtitleProject.from_dict(payload, owned=True)
    return {name: getattr(decoded, name) if name not in ('studio_state', 'generation_metadata', 'edit_sequence') else data[name] for name in data}


def _changed_cues(project, rows):
    """The captions that are new, gone or different in ``rows``. All of them when their order changed."""
    before = {cue.id: cue for cue in read_cues(project)}
    after = {cue.id: cue for cue in rows}
    if [key for key in before if key in after] != [key for key in after if key in before]:
        return before.keys() | after.keys()
    return {key for key, cue in after.items() if before.get(key) != cue} | (before.keys() - after.keys())


def _changed_captions(project, replacements):
    changed = _changed_cues(project, replacements['cues']) if 'cues' in replacements else set()
    for field, name, sub in (('generation_metadata', 'translations', None),
                             ('generation_metadata', 'translation_records', 'records'),
                             ('studio_state', 'caption_timeline', 'instances'),
                             ('studio_state', 'term_word_overrides', None)):
        if field not in replacements:
            continue
        before = read_value(project, field, name) or {}
        after = replacements[field].get(name) or {}
        if sub:
            before, after = before.get(sub, {}), after.get(sub, {})
        changed.update(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))
    return changed


def _apply(project, replacements):
    if not replacements:
        return
    graph = journal(project)
    dirty = DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS
    if {'cues', 'styles', 'effects', 'speakers', 'studio_state', 'generation_metadata'} & replacements.keys():
        dirty |= CUE_DOMAINS | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.QC
    if 'cues' in replacements or 'speakers' in replacements:
        dirty |= DirtyDomain.TIMELINE_INDEX         # else the timeline keeps the captions where they were
    if {'media', 'media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'edit_sequence'} & replacements.keys():
        dirty |= MEDIA_DOMAINS | SEQUENCE_DOMAINS | DirtyDomain.TRANSFORM | DirtyDomain.AUDIO_GAIN | DirtyDomain.ASSET_CATALOG
    with state_for(project).transaction(project, action_id='history.checkout', dirty=dirty,
            replace_cues='cues' in replacements, replace_media=bool(MEDIA_DOMAINS & dirty),
            affected_cue_ids=_changed_captions(project, replacements)):
        # The sequence fills in what it lacks from the film: that one goes first.
        for name, value in sorted(replacements.items(), key=lambda item: item[0] == 'edit_sequence'):
            if name == 'edit_sequence':
                replace_runtime_sequence(project, EditSequence.from_dict(value, media=project.media))
            elif name == 'studio_state':
                project.studio_state = {**value, KEY: graph}
            else:
                setattr(project, name, value)


class _Checkout(QUndoCommand):
    arrived = False

    def __init__(self, project, graph, target):
        super().__init__('跳转到历史节点')
        self.project, self.graph, self.source, self.target = project, graph, graph['head'], target
        self.prepared = _prepare(project, graph, self.source, self.target)

    def go(self, back=False):
        """Make the jump, or take it back, before Qt counts it: Qt swallows an error raised in
        ``redo`` or ``undo`` and counts the step as done, and the history would point at a step
        the captions are not on. The ``redo`` or ``undo`` that follows has nothing left to do."""
        source, target = (self.target, self.source) if back else (self.source, self.target)
        _apply(self.project, _prepare(self.project, self.graph, source, target) if self.prepared is None else self.prepared)
        self.prepared = None
        self.arrived = True

    def redo(self):
        if not self.arrived:
            self.go()
        self.arrived = False

    def undo(self):
        if not self.arrived:
            self.go(back=True)
        self.arrived = False


class _HistoryPageLifetime:
    """A top-level history host and its stack keep one another alive.

    A worker can collect this cycle. Keep the Qt tree intact until its
    owner thread can destroy it. A Qt-owned page, or a page already
    retired by the workbench, needs no extra deletion.
    """
    from ..design.widget_teardown import delete_tree_before_collection as _dispose

    def __init__(self, page):
        self.page = page

    def __del__(self):
        type(self)._dispose(self.page)


class HistoryStack(QUndoStack):
    travelled = Signal(object)
    editPublished = Signal(object)  # A new committed edit, excluding checkout, undo and redo.
    documentIndexChanged = Signal(int)
    captionsIndexChanged = Signal(int)
    inspectorIndexChanged = Signal(int)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        if not hasattr(page, '_history_page_lifetime'):
            page._history_page_lifetime = _HistoryPageLifetime(page)
        self.bound = None
        self.route = []
        self.recording = False
        self._staged = self._stage_start = None
        self.step = None                                    # commands that are being tried together
        self._confirmed_index = 0
        self.macro_depth = 0
        self._notified_delta = None
        self.macro_node = None
        self._notified_index = 0
        from .adaptive_capture import attach
        self.memory_observer = attach()
        self.indexChanged.connect(self._notify_domains)
        self.indexChanged.connect(self._moved)

    def _notify_domains(self, index):
        project = getattr(self.page, 'project', None)
        runtime = vars(project).get('_studio_state_runtime') if project is not None else None
        delta = getattr(runtime, 'last_delta', None)
        fresh = self._notified_delta is not delta
        self._notified_delta = delta
        previous, self._notified_index = self._notified_index, index
        if fresh and delta and delta.retained_razor:
            # Caption inputs and transformed pixels are unchanged. Rebind
            # auxiliary media controls once the timeline cut has painted.
            def rebind():
                if self.page.project is project and self._notified_delta is delta:
                    self.documentIndexChanged.emit(index)
                    self.inspectorIndexChanged.emit(index)
            QTimer.singleShot(0, self, rebind)
            return
        caption_index=bool(delta and (delta.local_caption_state or delta.caption_revision is not None or delta.action_id in ("speaker_edit", "history_checkout"))
                           and not delta.affected_sequence_ids)
        sequence_domains=SEQUENCE_DOMAINS & ~DirtyDomain.TIMELINE_INDEX if caption_index else SEQUENCE_DOMAINS
        if fresh and delta and ((delta.dirty & CUE_DOMAINS and not delta.dirty & (MEDIA_DOMAINS|sequence_domains))
                                or delta.dirty & (MEDIA_DOMAINS|DirtyDomain.VIDEO_KEYFRAMES)):
            keyframes = delta.dirty == DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE
            words = self._caption_text_only(delta, previous, index)
            # The Qt index, journal head and project subscriptions stay synchronous.
            # These three signals rebind panels which can share the next GUI turn.
            timer=getattr(self,'_panel_timer',None)
            if timer is None:
                timer=self._panel_timer=QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(self._publish_panels)
            prior, inspector, document, captions = getattr(self, '_panel_request', (None, False, False, False))
            if prior is not project or not timer.isActive():
                inspector = document = captions = False
            # Only a single isolated proofread command can prove which row to
            # refresh. Coalesced edits, jumps and macros require a full refresh.
            self._panel_review = None
            if (not captions and not self.macro_depth and abs(index - previous) == 1
                    and delta.local_caption_state and min(index, previous) < self.count()):
                key = getattr(self.command(min(index, previous)), 'review_row', None)
                if key and delta.affected_cue_ids == {key}:
                    self._panel_review = (delta, key)
            # A following keystroke must not cancel an earlier clip update.
            self._panel_request = (project, inspector or not words, document or not (keyframes or words),
                                   captions or not keyframes)
            timer.start(0)
            return
        self.inspectorIndexChanged.emit(index)
        if fresh and delta and delta.dirty == DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE:
            return
        self.documentIndexChanged.emit(index)
        self.captionsIndexChanged.emit(index)

    def _publish_panels(self):
        p,inspector,document,captions=self._panel_request
        review, self._panel_review = getattr(self, '_panel_review', None), None
        self._panel_request = (None, False, False, False)
        if self.page.project is p:
            idx=self.index()
            if inspector:
                self.inspectorIndexChanged.emit(idx)
            if document:
                self.documentIndexChanged.emit(idx)
            if captions:
                self._delivering_review = review
                try:
                    self.captionsIndexChanged.emit(idx)
                finally:
                    self._delivering_review = None

    @property
    def review_row(self):
        """Only while delivering the exact delta that produced this signal."""
        review = getattr(self, '_delivering_review', None)
        if review and self.bound is not None and self.bound is self.page.project:
            runtime = vars(self.bound).get('_studio_state_runtime')
            if getattr(runtime, 'last_delta', None) is review[0]:
                return review[1]
        return None

    def _caption_text_only(self, delta, previous, index):
        """Only a known single text command leaves the clip panels and compositor untouched."""
        if not delta.local_caption_state or not delta.dirty & DirtyDomain.CUE_CONTENT:
            return False
        allowed = (DirtyDomain.CUE_CONTENT | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.QC
                   | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.AUTOSAVE)
        if delta.dirty & ~allowed or self.macro_depth or abs(index - previous) > 1:
            return False
        # A macro (also on undo), checkout or index jump can publish several
        # different deltas. Never infer the whole operation from just the last.
        from ..timeline.studio_commands import SetCueFieldsCommand
        slot = index if index < previous else index - 1
        cmd=self.command(slot) if 0 <= slot < self.count() else None
        return type(cmd) is SetCueFieldsCommand or (getattr(cmd,'_rust_edit',False) and getattr(cmd,'_coalesce_text',False))

    def _bind(self):
        project = self.page.project
        if self.bound is not project or not self.route:
            self.graph = journal(project)
            self.bound, self.route = project, [self.graph['head']] * (self.index() + 1)
            if project is not None:
                from weakref import ref
                vars(project)['_studio_history_ref']=ref(self)
        return project

    def _publish(self, project, graph, *, accompanying_edit=True):
        self.graph = graph
        # The edit already invalidated persistence and scheduled autosave. Moving
        # its journal head is part of that same GUI turn, including undo/redo.
        runtime = vars(project).get('_studio_state_runtime')
        delta = getattr(runtime, 'last_delta', None)
        if (accompanying_edit and delta is not None and delta is not getattr(self, '_saved_delta', None)
                and delta.dirty & DirtyDomain.AUTOSAVE):
            self.graph = _store(project, graph)
        else:
            self.graph = _save(project, graph)
        self._saved_delta = getattr(runtime, 'last_delta', None)

    def _moved(self, index):
        if self.recording or self.bound is None or self.page.project is not self.bound or index >= len(self.route):
            return
        previous = self.graph
        from ..projects.unified_document import attached
        if (session := attached(self.bound)) is not None:
            try:
                if getattr(self,'_native_error',None) is not None:
                    error,self._native_error=self._native_error,None
                    raise error
                session.checkout(self.route[index])
            except Exception as error:
                self.recording=True
                try:
                    super().setIndex(self._confirmed_index)
                finally:
                    self.recording=False
                if hasattr(self.page,'save_state'):
                    self.page.save_state.setText(str(error))
                return
            self._confirmed_index=index
        self._publish(self.bound, {**self.graph, 'head': self.route[index]})
        if self.memory_observer:
            self.memory_observer.move(self.bound, previous, self.route[index])

        self.travelled.emit(self._notified_delta)

    def here(self):
        """The step the project stands on; inside a macro, the step that macro will become."""
        self._bind()
        return self.macro_node if self.macro_depth else self.graph['head']

    def held(self, steps):
        """Those of ``steps`` the project still contains: not undone, not on another branch."""
        self._bind()
        missing = set(steps)
        if self.macro_depth:
            missing.discard(self.macro_node)
        try:
            for node in _ancestors(self.graph, self.graph['head']):
                if not missing:
                    break
                missing.discard(node)
        except ValueError:
            pass  # A damaged journal: what lies behind the damage cannot be proven to be there.
        return set(steps) - missing

    def native_playhead(self,action,at,track):
        from .native_intent import playhead
        return playhead(self.page,action,at,track)

    def native_delete(self,selection):
        from .native_intent import delete
        return delete(self.page,selection)

    def submit_native(self,session,command,label,target=None):
        """One Rust edge. Never call a legacy command after a successful admission."""
        from ..projects.unified_document import ANCHOR,attached
        from .native_intent import NativeCursor,after_view,capture_view,project_patch,refresh
        project=self._bind()
        parent=self.graph['head']
        if attached(project) is not session or parent!=session.head or self.recording or self.macro_depth:
            raise ValueError('工程版本已变化，请重新选择')
        target=target or uuid4().hex
        if getattr(self.page, '_versions_enabled', False):
            from ..projects.version_service import before_command
            before_command(self.page, command, operation=command['op'], label=label)
        typing=command['op']=='manual_text'
        if typing:
            from .native_text import note
            human=note(command)
            pending=self.memory_observer.prepare(project,human) if self.memory_observer else None
            before,after=human.before,human.after
        else:
            before=capture_view(self.page)
            after=after_view(command,before)
        old_index,front=self.index(),self._front_at_limit()
        split=command['op']=='split'
        self.recording=True
        try:
            try:
                publish_token=uuid4().hex
                result=session._send('studio_native',parent=parent,target=target,command=command,
                                     publish_token=publish_token)
            except RuntimeError as exc:
                if session.head==parent and not session.client._failed and str(exc).startswith('unsupported:'):
                    session.note('compatibility',intent=command['op'],reason=str(exc))
                    return False
                raise ValueError(str(exc)) from exc
            try:
                wire=result['wire']
                if not isinstance(wire,str) or not wire or result['head']!=target:
                    raise ValueError('无效的原生交易回执')
                project_patch(session,self.page,result)
            except Exception as exc:
                try:
                    session.abort_projection(target,parent,publish_token)
                except Exception:
                    session.distrust()
                raise ValueError(f'无法安装编辑结果，已停止操作：{exc}') from exc
            # Persist a single opaque receipt with the drawer metadata. It is
            # never expanded into per-object Python undo records.
            item=dict(parent=parent,time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                      label=str(label),star=False,delta=[[['@studio_native'],[],[wire]]])
            self.graph['nodes'][target]=item
            self.graph[ANCHOR]=session.anchor
            cursor=NativeCursor(self,label,parent,target,before,after,split)
            if typing:
                cursor.cue_id=human.cue_id
                cursor._coalesce_text=True
            super().push(cursor)
            self._confirmed_index=self.index()
            if self.index()==old_index and front is not None and self.command(0) is not front:
                self.route=self.route[1:old_index+1]+[target]
            else:
                del self.route[self.index():]
                self.route.append(target)
            self._publish(project,{**self.graph,'head':target})
            record_write(session, 'native')
            if typing:
                if self.memory_observer and pending:
                    merged=self.index()==old_index and old_index and (front is None or self.command(0) is front)
                    self.memory_observer.commit(project,target,(pending,),previous=parent,
                        coalesced=self.command(old_index-1) if merged else None)
            else:
                refresh(self.page,after,split=split)
            self.editPublished.emit(project)
            return True
        finally:
            self.recording=False

    def clear(self):
        self.route, self.bound = [], None
        if not self.recording and not self.macro_depth:
            # The journal belongs to its document. Detach our references without
            # clearing the journal that a parked document or a save still uses.
            self.graph = self._saved_delta = None
        super().clear()

    def _revision(self):
        project = self.page.project
        return getattr(vars(project).get('_studio_state_runtime'), 'revision', 0) if project is not None else 0

    def undo(self):
        """Back by one step. A refused undo moves nothing: neither the project nor the history."""
        from ..projects.unified_document import attached
        if self.page.project is not None and attached(self.page.project) is not None:
            return super().undo()
        index = self.index()
        if self.macro_depth or not index:
            return super().undo()                       # Qt says why not
        command = self.command(index-1)
        if command.isObsolete():
            # Qt only drops it. The project keeps what it did, so the history stays on its step.
            del self.route[index-1:index]
            return super().undo()
        self._travel(command, 'undo', super().undo)

    def redo(self):
        """Forward by one step, under the same promise as ``undo``."""
        from ..projects.unified_document import attached
        if self.page.project is not None and attached(self.page.project) is not None:
            return super().redo()
        index = self.index()
        if self.macro_depth or index >= self.count():
            return super().redo()
        command = self.command(index)
        if command.isObsolete():
            del self.route[index+1:index+2]             # dropped without being redone
            return super().redo()
        self._travel(command, 'redo', super().redo)

    def _travel(self, command, way, move):
        try:
            late = perform(command, way, self._revision)
        except GaveUp as refusal:
            refusal.command.setObsolete(False)          # the project still stands on it: it can be tried again
            return
        except Exception as error:
            shown = getattr(self.page, 'save_state', None)
            if shown is not None:
                bind_text(shown, '没有完成：{error}', error=error)
                shown.setToolTip(str(error))            # the line at the top cuts a long reason off
            raise
        with idle(command, way):
            move()
        if late is not None:
            raise late

    def _front_at_limit(self):
        if self.undoLimit() and self.count() == self.undoLimit():
            return self.command(0)
        return None

    def _finish(self, project, old_index, old_front, before, label, target=None, delta=None, observations=(), direct=None, tried=None, macro_key=None):
        cursor=None
        graph = self.graph
        head = graph['head']
        from ..projects.unified_document import attached
        session = attached(project)
        if session and target is not None:
            session.checkout(target)
        if target is None:
            if delta is None:
                delta = _diff(before, _capture(project))
            if delta:
                target = macro_key or uuid4().hex
                # A macro's label is whatever its caller passed, often tr(...): a str subclass the
                # export snapshot (marshal) refuses, so every export failed after it (2026-12-13).
                item = dict(parent=head, time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                            label=str(label), delta=delta, star=False)
                if session is None:
                    if macro_key is not None and self._macro_caption_ids:
                        # Only positions at the end are valid after inserts or a ripple.
                        names = {cue.id: i for i, cue in enumerate(read_records_only(project))
                                 if cue.id in self._macro_caption_ids}
                    else:
                        names = named_captions(delta, read_records_only(project))
                    if names:
                        item["captions"] = names
                    media_names = _named_rows(project, delta)
                    if media_names:
                        item["rows"] = media_names
                # Nodes are append-only. Pinned saves have already frozen the
                # dictionary, and sibling branches retain their parent links.
                node = compact_node(item)
                if session:
                    if direct is not None:
                        publish_token=uuid4().hex
                        session._publishing_token=publish_token
                    try:
                        receipt=session.commit(head,target,delta,getattr(self,'_rust_listen',None))
                    finally:
                        if direct is not None:
                            del session._publishing_token
                    if direct is not None:
                        from .field_projection import project_records
                        durable=getattr(direct[0],'_durable_checkpoint',None)
                        projected=False
                        try:
                            if 'accepted_delta' in receipt:
                                delta = receipt['accepted_delta']
                                if not delta:
                                    return
                                item['delta'] = delta
                                node = compact_node(item)
                            view=getattr(direct[0],'_media_view',None)
                            if getattr(direct[0],'_prepared_caption_switch',False):
                                from .splice_proposal import install
                                install(direct[0])
                            elif tried is not None and tried.run_again:
                                with tried.shown(project):
                                    tried.again(project)
                            elif view is None:
                                with tried.shown(project) if tried is not None else nullcontext():
                                    project_records(self.page, [dict(delta=delta, reverse=False)], direct[1])
                            else:
                                from .media_proposals import defer_seek
                                with defer_seek(self.page,view), tried.shown(project) if tried is not None else nullcontext():
                                    project_records(self.page,[dict(delta=delta,reverse=False)],direct[1])
                            projected=True
                            if durable:
                                saved_node=dict(node,rust_fields_v1=True) if receipt.get('rust_fields_v1') else node
                                durable(self.page,{**graph,'nodes':{**graph['nodes'],target:saved_node},'head':target})
                        except Exception:
                            try:
                                session.abort_projection(target,head,publish_token)
                                if durable and projected:
                                    project_records(self.page, [dict(delta=delta,reverse=True)],direct[1])
                                    _save(project,graph)
                                    session.playback_revision=state_for(project).playback_revision
                            except Exception:
                                session.distrust()
                            raise
                        session.playback_revision = state_for(project).playback_revision
                    if receipt.get('rust_fields_v1'):
                        node = dict(node, rust_fields_v1=True)
                    if receipt.get('normalized_paint'):
                        canonical=list(delta)
                        for position,base,*row in receipt['normalized_paint']:
                            record=canonical[position]
                            old=[base]
                            if row:                         # one of the captions that a splice takes out
                                old=list(record[1])
                                old[row[0]]=dict(old[row[0]],appearance_generation=base)
                            canonical[position]=[record[0],old,*record[2:]]
                        node=compact_node(dict(item,delta=canonical))
                graph['nodes'][target] = node
            else:
                target = head
        if session and (self._staged is not None or direct is not None):
            from .native_intent import FieldCursor
            steps,self._staged=(getattr(direct[0],'commands',None) or [direct[0]] if direct else self._staged),None
            self._stage_start = None
            if not steps or target == head:
                return
            group=getattr(self,'_listen_import',None) if getattr(self,'_rust_listen',None) else None
            hint=state_for(project).last_delta if len(steps)==1 else None
            cursor=FieldCursor(self,'载入人工标注' if group else str(label),head,target,steps,group,
                               direct[1] if direct else getattr(hint,'dirty',None))
            cursor.review_row = getattr(tried, 'review_row', None)
            if direct and 'accepted_delta' in receipt:
                from ..projects.rust_native_commands import connect_notifications
                connect_notifications(cursor, direct[0])
            if direct and len(steps)>1:
                cursor.media_view=getattr(direct[0],'_media_view',None)
            super().push(cursor)
        if session:
            self._confirmed_index=self.index()
        if head != target or not same_graph(journal(project), graph):
            self._publish(project, {**graph, 'head': target})
        if head != target and self.memory_observer:
            if observations:
                merged = (old_index>0 and self.index()==old_index and
                          (old_front is None or self.command(0) is old_front))
                self.memory_observer.commit(project, target, observations,
                    coalesced=self.command(old_index-1) if merged else None, previous=head)
            else:
                self.memory_observer.move(project, graph, target)
        if self.index() == old_index and old_front is not None and self.command(0) is not old_front:
            self.route = self.route[1:old_index+1] + [target]
        else:
            del self.route[self.index():]
            self.route.append(target)
        if direct is not None:
            if 'patch' not in receipt and 'patches' not in receipt:
                receipt={**receipt,'patch':dict(delta=delta)}   # who learns from the words reads them here
            cursor.published(self,False,receipt)
            if tried is not None:
                tried.tell(cursor,project)
        elif session and target!=head and cursor is not None:
            cursor.review_published(self,False)
        if delta and target != head:
            if session:
                record_write(session, 'rehearsal' if tried is not None else 'delta' if direct else 'staged')
            self.editPublished.emit(project)

    def _playhead(self):
        return int(getattr(getattr(self.page, 'timeline', None), 'playhead_ms', 0))

    def _rollback_staged(self):
        """Take back what ran on the open project before the writer was asked."""
        project, before = self.bound, self._stage_start
        if self.macro_depth:
            self._rejected_macro = True
        try:
            for command in reversed(self._staged or []):
                try:
                    command.undo()
                except Exception:
                    # A compatibility command can also return without undoing
                    # anything. In either case the before-image decides.
                    continue
            if before is not None and (left := _diff(_capture(project), before)):
                from .field_projection import project_records
                if self.page.project is not project:
                    raise RuntimeError('工程已切换，无法还原未提交的操作')
                project_records(self.page, [dict(delta=left, reverse=False)], None)
                if _diff(_capture(project), before):
                    raise RuntimeError('撤回未提交的操作失败，请重新打开工程')
        except Exception:
            from ..projects.unified_document import attached
            if (session := attached(project)):
                session.broken = True
            raise
        finally:
            self._staged = self._stage_start = None

    def trying(self, project, text):
        """A step whose commands run on a copy and are accepted together (``rehearsal.one_step``).
        None when they have to run on the project itself: no writer, or a macro that already does so."""
        from ..projects.unified_document import attached
        if self._bind() is None or attached(self.bound) is None or self.macro_depth and self.step is None:
            return None
        if project is not self.bound and (self.step is None or project is not self.step.project):
            raise ValueError('工程已切换，未执行过期命令')
        if self.step is not None:
            return nullcontext(self.step)                   # part of the larger step
        return self._try_step(text)

    @contextmanager
    def _try_step(self, text):
        from .rehearsal import Step
        if self.recording:
            raise RuntimeError('工程交易进行中，无法嵌套提交')
        if not self.macro_depth and getattr(self.page, "_versions_enabled", False):
            from ..projects.version_service import before_command
            before_command(self.page, None, operation='batch', label=text)
        project,index,front=self.bound,self.index(),self._front_at_limit()
        self.recording=True
        try:
            self.step=Step(project)
            self.step.push=self.push
            try:
                yield self.step
            finally:
                step,self.step=self.step,None
            if step.refused or not step.commands:
                return
            tried=step.tried()
            if tried.records:
                self._finish(project,index,front,None,text,delta=tried.records,observations=step.pending[:64],
                             direct=(tried.command,tried.dirty),tried=tried)
        finally:
            self.recording=False

    def _push_to_step(self, command):
        step=self.step
        if step.refused:
            return
        working=step.project
        owner=getattr(command,'project',working)
        if owner is not working and owner is not step.live or self.page.project is not step.live:
            step.refused=True
            raise ValueError('工程已切换，未提交其他工程的操作')
        from ..timeline.caption_locks import command_blocked
        try:
            if type(command).__name__=='ApplyTranslationSnapshotCommand':
                from .caption_proposals import check_translation_scope
                with access(working):
                    check_translation_scope(working,command)
            if command_blocked(working,command,self.page):
                step.refused=True
                if hasattr(self.page,'save_state'):
                    self.page.save_state.setText('字幕轨道已锁定，未修改。')
                return
            pending=self.memory_observer.prepare(working,command) if self.memory_observer else None
            from ..caption_style.caption_parents import keep_children
            if step.run(keep_children(working,command,self._playhead())) and pending:
                step.pending.append(pending)
        except BaseException:
            step.refused=True                               # also when the caller goes on after the error
            raise

    def push(self, command):
        # A failed preflight (before redo) also cancels earlier commands in
        # this macro, even when its caller catches the error and continues.
        try:
            return self._push(command)
        except Exception:
            if self.macro_depth and self._rust_macro and self._staged is not None:
                self._rollback_staged()
            raise

    def _push(self, command):
        from ..projects.unified_document import attached
        if self.step is not None:
            return self._push_to_step(command)
        project=self.page.project
        owner=getattr(command,'project',project)
        session=attached(project)
        macro=self.macro_depth and self._rust_macro
        if macro and getattr(self,'_rejected_macro',False):
            return
        if (isinstance(owner,SubtitleProject) and owner is not project
                or macro and self.macro[0] is not project):
            if macro:
                self._rejected_macro=True
                self._rollback_staged()
            raise ValueError('工程已切换，未提交其他工程的操作')
        project = self._bind()
        from ..timeline.caption_locks import command_blocked
        if session and type(command).__name__=='ApplyTranslationSnapshotCommand':
            from .caption_proposals import check_translation_scope
            try:
                with access(project):
                    check_translation_scope(project,command)
            except Exception:
                if macro:
                    self._rejected_macro=True
                    self._rollback_staged()
                raise
        if project and command_blocked(project,command,self.page):
            if macro:
                self._rejected_macro=True
                self._rollback_staged()
            if hasattr(self.page,'save_state'):
                self.page.save_state.setText('字幕轨道已锁定，未修改。')
            return
        if not project or (self.recording and not self.macro_depth):
            if session:
                raise RuntimeError('工程交易进行中，无法嵌套提交')
            return super().push(command)
        if not self.macro_depth and getattr(self.page, "_versions_enabled", False):
            from ..projects.version_service import before_command
            before_command(self.page, command)
        pending = self.memory_observer.prepare(project, command) if self.memory_observer else None
        from ..caption_style.caption_parents import keep_children
        command = keep_children(project, command, self._playhead())
        if session and getattr(command,'project',project) is not project:
            if macro:
                self._rejected_macro=True
                self._rollback_staged()
            raise ValueError('工程已切换，未执行过期命令')
        # A command that can say exactly what it changed (``journal_delta(project, changes)``,
        # the same records a before / after comparison of the whole project gives) spares the
        # two deep copies of every caption: 30 ms on 250 captions, more on a long project.
        describe = getattr(command, 'journal_delta', None)
        index, front, label = self.index(), self._front_at_limit(), command.text()
        if session and not self.macro_depth and not getattr(self, '_rust_listen', None):
            from .field_projection import proposal
            with access(project):
                prepared=proposal(project, command)
            if prepared is not None:
                records,dirty=prepared
                if not records:
                    return
                self.recording=True
                try:
                    self._finish(project,index,front,None,label,delta=records,
                                 observations=(pending,),direct=(command,dirty))
                finally:
                    self.recording=False
                return
            from .rehearsal import can_rehearse
            if can_rehearse(project,command):
                self._rehearsed(project,command,(index,front,label),pending)
                return
        spec = local.scope(command) if describe is None else None
        before = None if describe is not None else local.capture(project,spec) if spec else _capture(project)
        prepare = getattr(command, 'journal_before', None)
        if prepare is not None:
            command._journal_inputs = prepare(project)
        self.recording = True
        indirect=[]
        if spec:
            def handoff(rank,cue,new):
                if cue.id not in spec[0]:
                    _changes(cue.end_ms,new[0],['cues',rank,'end_ms'],indirect)
                    _changes(deepcopy(cue.transform),deepcopy(new[1]),['cues',rank,'transform'],indirect)
            project._journal_handoff_capture=handoff
        try:
            if session:
                if self._staged is None:
                    self._staged,self._stage_start=[],before if describe is None and spec is None else _capture(project)
                    session.note('compatibility',reason='tried_on_the_project',command=type(command).__name__)
                if type(command).__name__=='AdoptReviewCandidateCommand':
                    command._after_admission=True
                runtime=state_for(project)
                if (getattr(command,'playhead_before',None) is not None
                        and hasattr(getattr(self.page,'timeline',None),'clip_selection')):
                    from .native_intent import capture_view
                    command._history_view = capture_view(self.page)
                version=runtime.revision
                try:
                    command.redo()
                except Exception:
                    if runtime.revision!=version:
                        self._staged.append(command)
                    raise
                if command.isObsolete():
                    self._rollback_staged()
                    return
                self._staged.append(command)
            else:
                super().push(command)
            records = (describe(project,_changes) if describe is not None else
                       local.delta(before,local.capture(project,spec,before),_changes) if spec else
                       _diff(before,_capture(project)))
            if indirect:
                records.extend(indirect)
            if self.macro_depth:
                if session is None:
                    self._macro_caption_ids.update(named_captions(records, read_records_only(project)))
                self._macro_records = joined(self._macro_records, records)
                if pending and len(self._memory_macro) < 64:
                    self._memory_macro.append(pending)
            else:
                self._finish(project,index,front,None,label,delta=records,observations=(pending,))
        except Exception:
            if session and self._staged is not None:
                self._rollback_staged()
                self._macro_records=[]
                self._memory_macro=[]
            raise
        finally:
            if spec: vars(project).pop("_journal_handoff_capture",None)
            self.recording = bool(self.macro_depth)

    def _rehearsed(self, project, command, place, pending):
        """Try the command on a draft, have the result accepted, and only then show it."""
        from .rehearsal import rehearse
        self.recording=True
        try:
            tried=rehearse(project,command)
            if tried is None:
                return
            if tried.records:
                self._finish(project,*place[:2],None,place[2],delta=tried.records,observations=(pending,),
                             direct=(command,tried.dirty),tried=tried)
        finally:
            self.recording=False

    def beginMacro(self, text):
        if self.step is not None:
            return                                          # part of the step
        project = self._bind()
        from ..projects.unified_document import attached
        if not self.macro_depth:
            if getattr(self.page, "_versions_enabled", False):
                from ..projects.version_service import before_command
                before_command(self.page, None, operation='macro', label=text)
            self.macro_node = uuid4().hex
            self._rust_macro=bool(attached(project))
            if self._rust_macro:
                self._rejected_macro=False
                self._staged=[]
                self._stage_start=_capture(project)
                attached(project).note('compatibility',reason='tried_on_the_project',command=str(text))
        if not self.macro_depth and project:
            self.macro = (project, self.index(), self._front_at_limit(), None, text)
            self._macro_caption_ids = set()
            self._macro_records = []
            self._memory_macro = []
            self.recording = True
        self.macro_depth += 1
        if not self._rust_macro:
            super().beginMacro(text)

    def endMacro(self):
        if self.step is not None:
            return
        if not self._rust_macro:
            super().endMacro()
        self.macro_depth -= 1
        if not self.macro_depth and self.recording:
            group = self.macro
            try:
                if not (self._rust_macro and self._rejected_macro):
                    self._finish(*group, delta=self._macro_records, observations=self._memory_macro, macro_key=self.macro_node)
            except Exception:
                self._rollback_staged()
                raise
            finally:
                # Drop the document and command references from this group only.
                # Publishing it can synchronously begin another group.
                if self.macro is group:
                    self.macro = None
                    self._macro_records = []
                    self._memory_macro = []
                    self.recording = False

    def checkout(self, target):
        project = self._bind()
        graph = self.graph
        if not project or graph['head'] == target:
            return False
        from ..projects.unified_document import attached
        if (session:=attached(project)) is not None:
            from .native_intent import NativeCursor, capture_view, project_patch, refresh
            prior=graph['head']
            view=capture_view(self.page) if hasattr(self.page, "_seek") and hasattr(getattr(self.page, "timeline", None), "clip_selection") else None
            index,front=self.index(),self._front_at_limit()
            self.recording=True
            try:
                receipt=session.checkout(target)
                if all(p['op']=='studio_edit' for p in (receipt.get('patches') or [receipt['patch']])):
                    view=None
                try:
                    project_patch(session,self.page,receipt)
                except Exception:
                    session.checkout(prior)
                    raise
                super().push(NativeCursor(self,'跳转到历史节点',prior,target,view,view,False))
                self._finish(project,index,front,None,'',target)
                self.travelled.emit(self._notified_delta)
                if view is not None:
                    refresh(self.page,view)
                return True
            finally:
                self.recording=False
        command = _Checkout(project, graph, target)
        index, front = self.index(), self._front_at_limit()
        self.recording = True
        try:
            late = perform(command, 'redo', self._revision)
            with idle(command, 'redo'):
                super().push(command)
            self._finish(project, index, front, None, '', target)
        finally:
            self.recording = False
        self.travelled.emit(self._notified_delta)
        if late is not None:
            raise late
        return True

    def star(self, target):
        project = self._bind()
        graph = self.graph
        if target in graph['nodes']:
            item = graph['nodes'][target]
            self._publish(project, {**graph, 'nodes': {**graph['nodes'], target: {**item, 'star': not item['star']}}}, accompanying_edit=False)
            self.resetClean()


def _large_array(delta):
    if not isinstance(delta,JournalRecords):
        return None
    if len(delta.parts)==1 and isinstance(delta.parts[0],JsonDelta):
        return delta.parts[0].data
    # A settled record has packed bytes. A live ripple keeps only its
    # immutable roots and a small prefix. Pin the parts before a later
    # save can swap them for packed records.
    if any((isinstance(part,bytes) and len(part)>=32768) or
           (hasattr(part,"before") and len(part.before.tree)>=1000) or
           (isinstance(part,PackedStep) and part.count>=1000) or
           isinstance(part,JsonDelta) for part in delta.parts):
        return delta.parts
    return None


def _array_category(data):
    # Peek only at the path. A single record can itself contain a previous
    # caption archive, so even asking for the first record is not bounded.
    import json
    try:
        path = data[:4096].decode("utf8","ignore").lstrip()[1:].lstrip()[1:].lstrip()
        path, _ = json.JSONDecoder().raw_decode(path)
        return str(path[0]) if isinstance(path,list) and path else ""
    except (ValueError,TypeError,IndexError):
        return ""


def _drawer_work(tasks, stop, result):
    # A closed dialog never receives a callback. The GUI polls a Future,
    # and a new request replaces the sole queued request for the dialog.
    from ..system.resident_worker import shared_worker
    from ..timeline.caption_revision_wire import qc_transport
    try:
        worker=shared_worker()
        answers={}
        for key, payload in tasks:
            if stop.is_set():
                break
            with qc_transport():
                answer=(worker.call("twobyteasr.projects.edit_journal:describe_array",
                                    payload,discard_if=stop.is_set) if worker else None)
            if answer is None and not stop.is_set():
                answer=describe_array(payload)
            answers[key]=answer
        result.set_result(answers)
    except Exception as error:
        result.set_exception(error.with_traceback(None))


def opening(delta, limit):
    try:
        return delta.preview(limit) if isinstance(delta, JournalRecords) else [] if is_packed(delta) else delta[:limit]
    except ValueError:
        return []                           # damaged: the step stays in the list, without its contents


def _written_out(delta):
    try:
        return [] if is_packed(delta) else list(delta)
    except ValueError:
        return []                           # damaged


class HistoryDetails(QPlainTextEdit):
    """Keep the text accessor used by the earlier single-label history UI."""
    def text(self):
        return self.toPlainText()


class HistoryDrawer(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.stack, self.project = page.undo_stack, page.project
        self.setWindowTitle('工程操作历史 · 所有分支')
        self.resize(680, 430)
        self.query, self.rows, self.info = QLineEdit(), QListWidget(), HistoryDetails()
        self.info.setReadOnly(True)
        self.info.setMinimumHeight(self.info.fontMetrics().lineSpacing()*4+18)
        self.query.setPlaceholderText('搜索操作、字段、前后内容，输入 ★ 筛选里程碑')
        layout = QVBoxLayout(self)
        for widget in (self.query, self.rows, self.info):
            layout.addWidget(widget)
        actions = QHBoxLayout(); layout.addLayout(actions)
        for label, callback in [('★ 标记里程碑', self.star), ('跳转到此步', self.jump)]:
            button = QPushButton(label); actions.addWidget(button); button.clicked.connect(callback)
        self._pending = self._active = None
        self._serial = 0
        self._poll = QTimer(self)
        self._poll.setInterval(16)
        self._poll.timeout.connect(self._dispatch)
        self.finished.connect(self._retire)
        lifetime = self._lifetime = [None]
        self.destroyed.connect(lambda *_: lifetime[0] is not None and lifetime[0].set())
        layout.setStretch(1, 3)
        layout.setStretch(2, 1)
        self.query.textChanged.connect(self.refresh)
        self.rows.currentRowChanged.connect(self.describe)
        self.rows.itemDoubleClicked.connect(self.jump)
        apply_secondary_surface_theme(self)
        self.refresh()

    def _retire(self, *_):
        self._serial += 1
        if self._active:
            self._active[0].set()
        self._pending = None
        self._poll.stop()

    def _start(self, tasks, kind):
        self._retire()
        self._pending = (self._serial, tasks, kind)
        self._poll.start()

    def _dispatch(self):
        from concurrent.futures import Future
        from threading import Event, Thread
        if self.stack.page.project is not self.project:
            self._retire()
            return
        if self._active:
            stop, future, serial, kind = self._active
            if not future.done():
                return
            self._active = None
            if not stop.is_set() and serial == self._serial:
                try:
                    result = future.result()
                except Exception:
                    self.info.setPlainText("这份历史记录无法读取。")
                else:
                    if kind is None:
                        self._show_rows(result)
                    else:
                        self.info.setPlainText(result.get(kind, ""))
        if self._pending:
            serial, tasks, kind = self._pending
            self._pending = None
            stop, future = Event(), Future()
            self._active = stop, future, serial, kind
            self._lifetime[0] = stop
            Thread(target=_drawer_work, args=(tasks,stop,future),daemon=True,
                   name="history-drawer-read").start()
        else:
            self._poll.stop()

    def refresh(self, *_):
        self._retire()
        self.rows.clear()
        self.entries = []
        self._matches = []
        graph = readable(journal(self.project))
        latest = sorted(graph["nodes"].items(), key=lambda pair: pair[1]["time"], reverse=True)
        latest.append((ROOT, {"time":"","label":"工程初始状态","delta":[],"parent":"","star":False}))
        query = self.query.text().casefold()
        tasks = []
        for key, node in latest:
            delta = node["delta"]
            parent = graph["nodes"].get(node["parent"], {}).get("label", "初始")
            raw = _large_array(delta)
            if raw is not None:
                category = _array_category(raw) if isinstance(raw,bytes) else ""
            else:
                first = opening(delta, 1)
                category = str(first[0][0][0]) if first and first[0] and first[0][0] else ""
            icon = {"cues":"字", "video_tracks":"影", "audio_tracks":"音", "styles":"样", "edit_sequence":"剪"}.get(category, "编")
            stamp = datetime.fromisoformat(node["time"]).astimezone().strftime("%m-%d %H:%M:%S") if node["time"] else ""
            text = f'{"●" if key == graph["head"] else "○"} {"★" if node["star"] else ""} [{icon}] {stamp}  {node["label"]}  ← {parent}'
            found = query in text.casefold()
            if not found and raw is not None:
                tasks.append((key, (raw, text, query)))
            elif not found:
                found = query in (text + "\n".join(map(summary, _written_out(delta)))).casefold()
            if found or raw is not None:
                self._matches.append((key, delta, text, found))
        if tasks:
            self.info.setPlainText("正在检索历史…")
            self._start(tasks, None)
        else:
            self._show_rows({})

    def _show_rows(self, extra):
        for key, delta, text, found in self._matches:
            if found or extra.get(key):
                self.entries.append((key,delta))
                self.rows.addItem(text)
        if not self.entries:
            self.info.clear()
        self.rows.setCurrentRow(0)

    def describe(self, index):
        self._retire()
        if index < 0:
            self.info.clear()
            return
        key,delta = self.entries[index]
        raw = _large_array(delta)
        if raw is not None:
            self.info.setPlainText("正在读取这一步…")
            self._start([(key,(raw,"",""))],key)
        else:
            shown = opening(delta, 60)
            self.info.setPlainText("\n".join(map(summary, shown))[:600] if shown or not delta else DAMAGED)

    def star(self):
        if self.rows.currentRow() >= 0 and self.stack.page.project is self.project:
            self.stack.star(self.entries[self.rows.currentRow()][0]); self.refresh()

    def jump(self, *_):
        if self.rows.currentRow() >= 0 and self.stack.page.project is self.project:
            try:
                self.stack.checkout(self.entries[self.rows.currentRow()][0]); self.refresh()
            except (ValueError, IndexError, KeyError, TypeError, RuntimeError, OSError) as error:
                self.info.setPlainText(str(error))


def open_history(page):
    if page.project:
        dialog = HistoryDrawer(page); dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose); dialog.open()
        return dialog
