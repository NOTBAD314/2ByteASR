"""Project-owned reversible edit journal; the Qt stack still owns live commands."""
import sys
from . import edit_journal_capture as local
from copy import deepcopy
from dataclasses import fields
from datetime import datetime, timezone
from functools import reduce
from types import SimpleNamespace
from uuid import uuid4

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout

from ..design.studio_theme import apply_secondary_surface_theme
from ..i18n import bind_text
from ..projects.document_read import FieldDirectory, StudioState, read_cues, read_fields, read_records_only, read_value
from ..projects.edit_journal import (HistoryJSON as _HistoryJSON, JournalRecords, SavedFields, SavedNodes,
                                     changes as _changes, compact_node,
                                     joined, last_written, named_captions, node_captions, plain_graph,
                                     same_graph)
from ..projects.edit_journal_replay import CaptionPlaces, replay, replay_step
from ..projects.edit_journal_rows import named_rows, part as _part
from ..projects.save_ownership import access
from ..projects.studio_project import SubtitleProject, borrowed_record
from ..projects.studio_revisions import EDIT_JOURNAL_KEY
from ..projects.studio_runtime_state import CUE_DOMAINS, MEDIA_DOMAINS, SEQUENCE_DOMAINS, DirtyDomain, state_for
from ..timeline.history_steps import GaveUp, idle, perform
from ..timeline.selection_scope import kept_selection
from ..timeline.studio_edit_sequence import EditSequence, replace_runtime_sequence, sequence_of

KEY = EDIT_JOURNAL_KEY
ROOT = 'root'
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
    """Put the graph in the project; returns it as stored.

    A published document's directory holds packed nodes and writes them out for
    a save; so does the state it leaves behind for commands that borrow the whole document.
    Any other state is an ordinary dictionary: it gets the saved form."""
    state = project.studio_state
    if not isinstance(state, (FieldDirectory, StudioState)):
        graph = plain_graph(graph, keep=True)
    state[KEY] = graph
    return graph


def _plain(project, name, *, capture=False):
    with access(project):
        if capture and name=='asr_evidence':
            return _HistoryJSON(project.asr_evidence)
        if name == 'edit_sequence':
            return sequence_of(project).to_dict()
        if name == 'cues':
            return [deepcopy(borrowed_record(cue)) for cue in read_cues(project)]
        if name in ('studio_state', 'generation_metadata'):
            view = read_fields(project, name)
            if capture and name=='generation_metadata':
                # Compatibility commands can mutate evidence metadata in place.
                # Freeze its value without duplicating every dictionary/list node.
                heavy = {'speaker_recovery','speech_coverage','independent_asr_runs',
                         'transcript_acceptance','segmentation_source_spans'}
                def value(key):
                    part = view[key]
                    if key in heavy:
                        return _HistoryJSON(part)
                    return deepcopy(part)
                return {key:value(key) for key in view if key!=KEY}
            return {key: deepcopy(view[key]) for key in view if key != KEY}
        return deepcopy(borrowed_record(getattr(project, name)))


def _capture(project):
    owner = vars(project).get('_formal_owner')
    if owner is not None and owner.studio_bound and not owner.legacy and owner.snapshot is not None:
        return owner.pin(project, deep=False)
    return {name: _plain(project,name,capture=True) for name in FIELDS}


def _field(record, name):
    if isinstance(record, dict):
        return record[name]
    from ..projects.studio_revisions import FrozenMap, thaw_json
    value = getattr(record, name)
    if name in ('cues', 'styles', 'speakers'):
        return [row.to_dict() for row in value]
    if name == 'media':
        return value.to_dict()
    if name == 'glossary_ids':
        return list(value)
    if name == 'studio_state':
        if isinstance(value, FrozenMap):
            return {key: thaw_json(part) for key, part in value.items if key != KEY}
        return {key: part for key, part in thaw_json(value).items() if key != KEY}
    return thaw_json(value)


def _diff(before, after):
    result = []
    for name in FIELDS:
        if not isinstance(before, dict) and not isinstance(after, dict) and getattr(before, name) is getattr(after, name):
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


def _check(record):
    path = record[0]
    if not path or path[0] not in FIELDS or path[:2] == ['studio_state', KEY]:
        raise ValueError('无效的历史字段')


def _replay(data, record, reverse):
    _check(record)
    replay(data, record, reverse)


def _find_words(project, data):
    """What an opening does for the captions without word times, in the document being replayed."""
    from ..timeline.studio_caption_timeline import recover_caption_words
    with access(project):
        rows = data['cues'] if 'cues' in data else _plain(project, 'cues')
        recover_caption_words(SimpleNamespace(
            cues=[SimpleNamespace(**row) for row in rows], studio_state=data['studio_state'],
            render_settings=data.get('render_settings', project.render_settings),
            asr_evidence=data.get('asr_evidence', project.asr_evidence)), allow_realign=False)


def _prepare(project, graph, source, target):
    backward, forward = list(_ancestors(graph, source)), list(_ancestors(graph, target))
    destinations = set(forward)
    common = next(node for node in backward if node in destinations)
    route = [(node, True) for node in backward[:backward.index(common)]]
    route.extend((node, False) for node in reversed(forward[:forward.index(common)]))
    nodes = graph['nodes']
    graph = {'nodes': SavedNodes(nodes)}
    data, places = SavedFields(), CaptionPlaces()
    for step, (node, reverse) in enumerate(route):
        changes = list(graph['nodes'][node]['delta'])
        for change in changes:
            _check(change)
            field = change[0][0]
            if field not in data:
                data[field] = _plain(project, field)
        replay_step(data, changes, reverse, lambda known: _find_words(project, known),
                    node_captions(nodes[node]), places, graph['nodes'][node].get('rows'),
                    # Asked on the way back only, where the route follows ``backward``.
                    lambda path: last_written((nodes[older]['delta'] for older in backward[step+1:-1]), path))
    if not data:
        return {}
    payload = {'schema_version': project.schema_version, 'project_id': project.project_id, 'media': _plain(project, 'media'), **data}
    for name in ('media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'styles', 'speakers'):
        if name not in payload and (('cues' in data and name in ('styles', 'speakers')) or
                set(data).intersection({'media_pool','video_tracks','audio_tracks','av_track_groups'})):
            payload[name] = _plain(project, name)
    if 'studio_state' not in payload and 'audio_tracks' in payload:
        # What keeps an empty lane of silent pictures; without it the lane would be left out here.
        with access(project):
            state = read_fields(project, 'studio_state')
            payload['studio_state'] = {key: deepcopy(state[key]) for key in
                                       ('audio_master_track_id', 'audio_track_gain_db', 'audio_keyframes') if key in state}
    decoded = SubtitleProject.from_dict(payload, owned=True)
    return {name: getattr(decoded, name) if name not in ('studio_state', 'generation_metadata', 'edit_sequence') else data[name] for name in data}


def _selection(project, replacements):
    selected = state_for(project).selected_cue_id
    if not selected or 'cues' not in replacements:
        return selected
    return kept_selection(selected, [cue.id for cue in read_cues(project)], [cue.id for cue in replacements['cues']])


def _changed_captions(project, replacements):
    """The captions that a jump changes, before and after it.

    The canvas, the caption list, the editor and the autosave take the others for unchanged. The other
    way round, a translation under way is thrown away for each caption named here."""
    before = {cue.id: cue for cue in read_cues(project)}
    after = {cue.id: cue for cue in replacements['cues']} if 'cues' in replacements else before
    if any(name in replacements and getattr(project, name) != replacements[name]
           for name in ('styles', 'speakers', 'effects', 'style_recipes')):
        return before.keys() | after.keys()
    tables = [(before, after)]
    for field, *path in (('generation_metadata', 'translations'), ('generation_metadata', 'translation_records', 'records'),
                         ('studio_state', 'caption_timeline', 'instances'), ('studio_state', 'term_word_overrides')):
        if field in replacements:
            old, new = read_value(project, field, path[0]), replacements[field].get(path[0])
            for key in path[1:]:
                old, new = (old or {}).get(key), (new or {}).get(key)
            tables.append((old or {}, new or {}))
    return {key for old, new in tables for key in old.keys() | new.keys() if old.get(key) != new.get(key)}


def _apply(project, replacements):
    if not replacements:
        return
    graph = journal(project)
    dirty = DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS
    if {'cues', 'styles', 'effects', 'speakers', 'studio_state', 'generation_metadata'} & replacements.keys():
        # The index: which captions the timeline draws and hits. A jump can add and remove some.
        dirty |= CUE_DOMAINS | DirtyDomain.TIMELINE_INDEX | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.QC
    if {'media', 'media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'edit_sequence'} & replacements.keys():
        dirty |= MEDIA_DOMAINS | SEQUENCE_DOMAINS | DirtyDomain.TRANSFORM | DirtyDomain.AUDIO_GAIN | DirtyDomain.ASSET_CATALOG
    with state_for(project).transaction(project, action_id='history.checkout', dirty=dirty,
            affected_cue_ids=_changed_captions(project, replacements), selection_after=_selection(project, replacements),
            replace_cues='cues' in replacements, replace_media=bool(MEDIA_DOMAINS & dirty)):
        for name, value in replacements.items():
            if name == 'edit_sequence':
                replace_runtime_sequence(project, EditSequence.from_dict(value, media=project.media))
            elif name == 'studio_state':
                project.studio_state = StudioState(value, graph)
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


class HistoryStack(QUndoStack):
    documentIndexChanged = Signal(int)
    captionsIndexChanged = Signal(int)
    inspectorIndexChanged = Signal(int)
    travelled = Signal(object)  # undo, redo or a jump, with its state delta; the journal head has moved

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.bound = None
        self.route = []
        self.recording = False
        self.macro_depth = 0
        self.macro_node = None
        self._notified_delta = None
        self.indexChanged.connect(self._notify_domains)
        self.indexChanged.connect(self._moved)

    def _notify_domains(self, index):
        project = getattr(self.page, 'project', None)
        runtime = vars(project).get('_studio_state_runtime') if project is not None else None
        delta = getattr(runtime, 'last_delta', None)
        fresh = self._notified_delta is not delta
        self._notified_delta = delta
        if fresh and delta and delta.retained_razor:
            # Caption inputs and transformed pixels are unchanged. Rebind
            # auxiliary media controls once the timeline cut has painted.
            def rebind():
                if self.page.project is project and self._notified_delta is delta:
                    self.documentIndexChanged.emit(index)
                    self.inspectorIndexChanged.emit(index)
            QTimer.singleShot(0, self, rebind)
            return
        caption_index=bool(delta and (delta.local_caption_state or delta.caption_revision is not None or delta.action_id=="speaker_edit")
                           and not delta.affected_sequence_ids)
        sequence_domains=SEQUENCE_DOMAINS & ~DirtyDomain.TIMELINE_INDEX if caption_index else SEQUENCE_DOMAINS
        if fresh and delta and ((delta.dirty & CUE_DOMAINS and not delta.dirty & (MEDIA_DOMAINS|sequence_domains))
                                or delta.dirty & (MEDIA_DOMAINS|DirtyDomain.VIDEO_KEYFRAMES)):
            inspector_only = delta.dirty == DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE
            # The Qt index, journal head and project subscriptions stay synchronous.
            # These three signals rebind panels which can share the next GUI turn.
            timer=getattr(self,'_panel_timer',None)
            if timer is None:
                timer=self._panel_timer=QTimer(self)
                timer.setSingleShot(True)
                def publish():
                    p,all_panels=self._panel_request
                    if self.page.project is p:
                        idx=self.index()
                        self.inspectorIndexChanged.emit(idx)
                        if all_panels:
                            self.documentIndexChanged.emit(idx)
                            self.captionsIndexChanged.emit(idx)
                timer.timeout.connect(publish)
            prior=getattr(self,'_panel_request',(None,False))
            self._panel_request=(project,not inspector_only or bool(timer.isActive() and prior[0] is project and prior[1]))
            timer.start(0)
            return
        self.inspectorIndexChanged.emit(index)
        if fresh and delta and delta.dirty == DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE:
            return
        self.documentIndexChanged.emit(index)
        self.captionsIndexChanged.emit(index)

    def _bind(self):
        project = self.page.project
        if self.bound is not project or not self.route:
            self.graph = journal(project)
            self.bound, self.route = project, [self.graph['head']] * (self.index() + 1)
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
        self._publish(self.bound, {**self.graph, 'head': self.route[index]})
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

    def clear(self):
        self.route, self.bound = [], None
        super().clear()

    def drop_panel_request(self):
        """The project the panels were to be shown for is gone."""
        if getattr(self, '_panel_timer', None) is not None:
            self._panel_timer.stop()
            self._panel_request = None, False

    def _front_at_limit(self):
        if self.undoLimit() and self.count() == self.undoLimit():
            return self.command(0)
        return None

    def _finish(self, project, old_index, old_front, before, label, target=None, delta=None, node=None, captions=None):
        graph = self.graph
        head = graph['head']
        if target is None:
            if delta is None:
                delta = _diff(before, _capture(project))
            if delta:
                target = node or uuid4().hex
                # A macro's label is whatever its caller passed, often tr(...): a str subclass the
                # export snapshot (marshal) refuses, so every export failed after it (2026-12-13).
                item = dict(parent=head, time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                            label=str(label), delta=delta, star=False)
                if captions:
                    item['captions'] = captions
                rows = _named_rows(project, delta)
                if rows:
                    item['rows'] = rows
                # Nodes are append-only. Pinned saves have already frozen the
                # dictionary, and sibling branches retain their parent links.
                graph['nodes'][target] = compact_node(item)
            else:
                target = head
        if head != target or not same_graph(journal(project), graph):
            self._publish(project, {**graph, 'head': target})
        if self.index() == old_index and old_front is not None and self.command(0) is not old_front:
            self.route = self.route[1:old_index+1] + [target]
        else:
            del self.route[self.index():]
            self.route.append(target)

    def _revision(self):
        project = self.page.project
        return getattr(vars(project).get('_studio_state_runtime'), 'revision', 0) if project is not None else 0

    def undo(self):
        """Back by one step. A refused undo moves nothing: neither the project nor the history."""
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

    def _playhead(self):
        return int(getattr(getattr(self.page, 'timeline', None), 'playhead_ms', 0))

    def push(self, command):
        project = self._bind()
        if not project or (self.recording and not self.macro_depth):
            return super().push(command)
        from ..caption_style.caption_parents import keep_children
        command = keep_children(project, command, self._playhead())
        if command.isObsolete():
            return                                      # it says itself that there is nothing to do
        # A command that can say exactly what it changed (``journal_delta(project, changes)``,
        # the same records a before / after comparison of the whole project gives) spares the
        # two deep copies of every caption: 30 ms on 250 captions, more on a long project.
        describe = getattr(command, 'journal_delta', None)
        index, front, label = self.index(), self._front_at_limit(), command.text()
        early = vars(command).pop('_journal_before', None)
        spec = early[0] if early else local.scope(command) if describe is None else None
        before = (early[1] if early else None if describe is not None else
                  local.capture(project,spec) if spec else _capture(project))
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
            try:
                error, refused = perform(command, 'redo', self._revision), False
            except Exception as failure:
                error, refused = failure, True
            records = ([] if refused and describe is not None else
                       describe(project,_changes) if describe is not None else
                       local.delta(before,local.capture(project,spec,before),_changes) if spec else
                       _diff(before,_capture(project)))
            if indirect:
                records.extend(indirect)
            # What an undo leaves standing on purpose is what this step came from, for a jump as well.
            # Otherwise the way back to the step finds something else there than it was told.
            for (name, key), left in () if refused else getattr(command, 'leaves', {}).items():
                records = [record for record in records if record[0][:2] != [name, key]]
                _changes(left, read_value(project, name, key), [name, key], records)
            # A refused edit is no step, not even an empty one. One that changed something all the
            # same is: nothing may change without the history knowing.
            if records or not refused:
                with idle(command, 'redo'):
                    super().push(command)
                captions = named_captions(records, read_records_only(project))
                if self.macro_depth:
                    self._macro_records = joined(self._macro_records, records)
                    self._macro_captions.update(captions)
                else:
                    self._finish(project,index,front,None,label,delta=records,captions=captions)
        finally:
            if spec: vars(project).pop("_journal_handoff_capture",None)
            self.recording = bool(self.macro_depth)
        if error is not None and not isinstance(error, GaveUp):
            if self.macro_depth:
                raise error
            # Qt reported an error in here and ``push`` returned. Its many callers count on both.
            sys.excepthook(type(error), error, error.__traceback__)

    def beginMacro(self, text):
        project = self._bind()
        if not self.macro_depth and project:
            self.macro = (project, self.index(), self._front_at_limit(), None, text)
            self._macro_records, self._macro_captions = [], set()
            self.macro_node = uuid4().hex
            self.recording = True
        self.macro_depth += 1
        super().beginMacro(text)

    def endMacro(self):
        super().endMacro()
        self.macro_depth -= 1
        if not self.macro_depth and self.recording:
            try:
                # Later commands of the macro can have moved them: named by their places at its end.
                rows = enumerate(read_records_only(self.macro[0])) if self._macro_captions else ()
                self._finish(*self.macro,delta=self._macro_records,node=self.macro_node,
                             captions={row.id: place for place, row in rows if row.id in self._macro_captions})
            finally:
                self.recording = False

    def checkout(self, target):
        project = self._bind()
        graph = self.graph
        if not project or graph['head'] == target:
            return False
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


def summary(change):
    path, old, new, *_ = change
    def brief(values):
        if not values:
            return '∅'
        value = values[0]
        if isinstance(value, dict):
            return str(value.get('text') or value.get('label') or value.get('id') or f'{len(value)} 字段')[:55]
        return str(value)[:55]
    return f'{".".join(map(str, path))}: {brief(old)} → {brief(new)}'


def opening(delta, limit):
    return delta.preview(limit) if isinstance(delta, JournalRecords) else delta[:limit]


class HistoryDrawer(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.stack, self.project = page.undo_stack, page.project
        self.setWindowTitle('工程操作历史 · 所有分支')
        self.resize(680, 430)
        self.query, self.rows, self.info = QLineEdit(), QListWidget(), QLabel()
        self.info.setWordWrap(True)
        self.query.setPlaceholderText('搜索操作、字段、前后内容，输入 ★ 筛选里程碑')
        layout = QVBoxLayout(self)
        for widget in (self.query, self.rows, self.info):
            layout.addWidget(widget)
        actions = QHBoxLayout(); layout.addLayout(actions)
        for label, callback in [('★ 标记里程碑', self.star), ('跳转到此步', self.jump)]:
            button = QPushButton(label); actions.addWidget(button); button.clicked.connect(callback)
        self.query.textChanged.connect(self.refresh)
        self.rows.currentRowChanged.connect(self.describe)
        self.rows.itemDoubleClicked.connect(self.jump)
        apply_secondary_surface_theme(self)
        self.refresh()

    def refresh(self, *_):
        self.rows.clear(); self.entries = []
        graph = journal(self.project)
        latest = sorted(graph['nodes'].items(), key=lambda pair: pair[1]['time'], reverse=True)
        latest.append((ROOT, {'time':'', 'label':'工程初始状态', 'delta':[], 'parent':'', 'star':False}))
        query = self.query.text().casefold()
        for key, node in latest:
            delta = node['delta']
            parent = graph['nodes'].get(node['parent'], {}).get('label', '初始')
            first = opening(delta, 1)
            category = first[0][0][0] if first else ''
            icon = {'cues':'字', 'video_tracks':'影', 'audio_tracks':'音', 'styles':'样', 'edit_sequence':'剪'}.get(category, '编')
            stamp = datetime.fromisoformat(node['time']).astimezone().strftime('%m-%d %H:%M:%S') if node['time'] else ''
            text = f'{"●" if key == graph["head"] else "○"} {"★" if node["star"] else ""} [{icon}] {stamp}  {node["label"]}  ← {parent}'
            # One ripple can hold tens of thousands of records: read them only for a search that needs them.
            if query in text.casefold() or query in (text + '\n'.join(map(summary, delta))).casefold():
                self.entries.append((key,delta)); self.rows.addItem(text)
        self.rows.setCurrentRow(0)

    def describe(self, index):
        self.info.setText('\n'.join(map(summary, opening(self.entries[index][1], 60)))[:600] if index >= 0 else '')

    def star(self):
        if self.rows.currentRow() >= 0 and self.stack.page.project is self.project:
            self.stack.star(self.entries[self.rows.currentRow()][0]); self.refresh()

    def jump(self, *_):
        if self.rows.currentRow() >= 0 and self.stack.page.project is self.project:
            try:
                self.stack.checkout(self.entries[self.rows.currentRow()][0]); self.refresh()
            except (ValueError, IndexError, KeyError, TypeError, OSError) as error:
                self.info.setText(str(error))


def open_history(page):
    if page.project:
        dialog = HistoryDrawer(page); dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose); dialog.open()
        return dialog
