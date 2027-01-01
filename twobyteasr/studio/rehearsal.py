"""Try a command on a copy of the accepted document, so that the writer decides before anything is shown.

A command whose result nobody can state beforehand runs here: its project is a draft, its windows and
callbacks are held back. What it changed on the draft goes to the writer as records. The project on
screen stays what it was until they are accepted; a refusal leaves nothing to undo.

The draft of a managed project shares the immutable captions and copies any other field when it is asked
for. A command on a few captions costs what it costs on the project itself.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
from copy import deepcopy
import marshal
import os
from types import FunctionType, MethodType

from PySide6.QtCore import QObject
from PySide6.QtGui import QUndoCommand

from ..projects.document_read import EDIT_JOURNAL_KEY, FieldDirectory, IndexedDictionary, _HEAVY_META, _HEAVY_STATE, read_cues
from ..projects.edit_journal import changes, history_value
from ..projects.save_ownership import OwnedProject, SaveOwner, access
from ..projects.studio_project import StudioCue, SubtitleProject, borrowed_record
from ..projects.studio_revisions import thaw_json
from ..projects.studio_runtime_state import DirtyDomain as D, ProjectStateRuntime, state_for

# Rows of these point at each other: they are copied together.
_FILM = ('media', 'media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'edit_sequence')
_SEQUENCE = '_edit_sequence_runtime'
_CAPTIONS = ('cues', 'studio_state', 'generation_metadata')
_OTHERS = frozenset(name for name in SubtitleProject.__dataclass_fields__
                    if name not in (*_FILM, *_CAPTIONS, 'asr_evidence', 'render_settings'))
_LAZY = _OTHERS | {*_FILM, _SEQUENCE}
_NOTES = ('_external_asr', '_caption_view_state', '_editorial_visibility_signature', '_hold_cue_ids')
# What a command tells other parts of the program. It is said once, after the writer accepted.
_CALLBACKS = ('changed', 'refreshed', 'refresh', 'tracks_changed', 'learning_observer', 'observer', 'published',
              '_text_applied')


class _Fields(FieldDirectory):
    """The settings of the project as they were, each copied when it is asked for."""

    def __init__(self, held, root, owner):
        self.held, self.source = {}, None
        super().__init__(root, held.name, owner)
        held.frozen_value()                                 # brings ``replacements`` up to date
        self.held = {key: value for key, value in held.replacements.items() if key != EDIT_JOURNAL_KEY}
        self.replacements = dict(held.replacements)
        self.deleted = set(held.deleted)
        self.journal, self.journal_serial = held.journal, held.journal_serial
        self._journal_frozen = held._journal_frozen
        dict.clear(self)
        for key in held.keys():
            dict.__setitem__(self, key, None)
        self.source = held

    def peek(self, key, default=None):
        """Only looked at: what the project has unpacked already serves here too."""
        source = self.source
        if (source is not None and self.released is None and source.released is None and key != EDIT_JOURNAL_KEY
                and key not in self.live and key not in self.read_cache and key in self and key not in self.held
                and (key not in self.structural or self.root is source.root)):
            self.read_cache[key] = source.peek(key, default)
        if self._timeline_header is None and source is not None:
            self._timeline_header = source._timeline_header     # the settings of the whole caption track: long to unpack
        return super().peek(key, default)

    def bind(self, root):
        for key in self.structural if self.held else ():
            self.held.pop(key, None)
        super().bind(root)
        for key in self.held:
            dict.__setitem__(self, key, None)

    def _decode(self, key):
        if key in self.held and key in self and key not in self.deleted:
            return thaw_json(self.held[key])
        return super()._decode(key)

    def __setitem__(self, key, value):
        self.held.pop(key, None)
        super().__setitem__(key, value)

    def __delitem__(self, key):
        self.held.pop(key, None)
        super().__delitem__(key)

    def _load(self):
        if self.released is None:
            for key in list(self.held):
                if key not in self.live and key in self:
                    self.live[key] = self._decode(key)      # reading it by name keeps only lists and dicts there

    def release(self):
        self._load()
        return super().release()

    def snapshot_metadata(self, clone):
        self._load()
        return super().snapshot_metadata(clone)

    def scope_review(self, command):
        """The single-row text command lends its draft's writable caption list.

        That normally releases the entire state bank, unpacking the saved review
        and its replacement. Keep only the proposal row the command reads and
        replaces. Any possible timing or import dependency keeps every caption.
        """
        from ..timeline.studio_commands import BatchReplaceTextCommand
        from .edit_journal_capture import REVIEW
        if (type(command) is not BatchReplaceTextCommand or not command.proofread_after
                or not command.proofread_round or command.translation_values or len(command.after) != 1
                or command.before == command.after
                or command.proofread_keys != tuple(command.after)
                or getattr(command.first_check, 'checks_text_only', False) is not True):
            return
        review = self.source.peek(REVIEW)
        if (not isinstance(review, dict) or review.get('version') != 1
                or review.get('round_id') != command.proofread_round or not isinstance(review.get('rows'), dict)):
            return
        key, = command.proofread_keys
        rows = review['rows']
        scoped = {key: deepcopy(rows[key])} if key in rows else {}
        # A fresh draft has no live fields yet. Decode each other entry, taking
        # the same immutable replacements and append-only journal as release().
        values = {k: self._decode(k) for k in self if k not in (REVIEW, EDIT_JOURNAL_KEY) and k not in self.structural}
        values[REVIEW] = dict(deepcopy({k: v for k, v in review.items() if k != 'rows'}), rows=scoped)
        if EDIT_JOURNAL_KEY in self:
            values[EDIT_JOURNAL_KEY] = self.peek(EDIT_JOURNAL_KEY)
        draft = self.owner.project()
        tree = self.root.tree
        if self._independent_text(draft, tree) and (row := tree.get_by_id(key)) is not None:
            from ..timeline.caption_revision import editable
            # The caption never moves. Carry its real position into the journal,
            # so the writer still validates it against the full document.
            vars(draft)['cues'] = [editable(row)]
            vars(draft)['_review_row'] = key, tree.row_number(key)
            for name in self.structural.intersection(self):
                bank = self.source.peek(name)
                if name == 'caption_timeline':
                    instances = bank['instances']
                    selected = {key: deepcopy(instances[key])} if key in instances else {}
                    values[name] = dict(deepcopy({k: v for k, v in bank.items() if k != 'instances'}), instances=selected)
                else:
                    values[name] = {key: deepcopy(bank[key])} if key in bank else {}
        else:
            values.update((k, self._decode(k)) for k in self.structural.intersection(self))
        self.released = values

    @staticmethod
    def _independent_text(draft, tree):
        """Display reconciliation may reach a different row through an existing handoff."""
        from ..projects.document_read import read_fields
        from ..projects.studio_revisions import FrozenMap
        live = vars(draft)['_draft_of']
        if (tree.original_ranks is not None or vars(live).get('_handoffs_seen')
                or read_fields(live, 'generation_metadata').get('subtitle_imports')):
            return False
        return all(isinstance(row.transform, FrozenMap) and not any(
            key == 'display_handoff' for key, _ in row.transform.items) for row in tree)


class Draft(OwnedProject):
    """A project of its own whose fields come from another one at the first look at them."""

    def __getattribute__(self, name):
        if name in _LAZY:
            attrs = object.__getattribute__(self, '__dict__')
            if name not in attrs and attrs.get('_draft_of') is not None:
                _fetch(self, attrs, name)
        return super().__getattribute__(name)

    def __setattr__(self, name, value):
        if name in _FILM and name not in vars(self):
            _fetch(self, vars(self), name)                  # the rest of the film keeps its links
        super().__setattr__(name, value)

    def __copy__(self):
        self._whole()
        result = super().__copy__()
        vars(result).pop('_draft_of', None)
        return result

    def __deepcopy__(self, memo):
        self._whole()
        memo[id(vars(self)['_draft_of'])] = None            # the project itself is not part of a copy
        result = super().__deepcopy__(memo)
        vars(result).pop('_draft_of', None)
        return result

    def _whole(self):
        for name in _LAZY:
            getattr(self, name, None)


def _fetch(draft, attrs, name):
    live, owner = vars(attrs['_draft_of']), attrs.get('_formal_owner')
    names = (*_FILM, _SEQUENCE) if name in _FILM or name == _SEQUENCE else (name,)
    held = {key: live[key] for key in names if key in live}
    attrs.update(deepcopy(held))
    if owner is not None:
        owner.exposed.update(key for key in held)


def _own(value):
    """A deep copy. Plain data goes through marshal, ten times faster."""
    try:
        copy = marshal.loads(marshal.dumps(value))
    except ValueError:
        return deepcopy(value)
    return copy if copy == value else deepcopy(value)       # marshal writes a numpy number as bytes


def _own_captions(cues):
    if any(type(cue) is not StudioCue for cue in cues):
        return deepcopy(cues)
    copies = [object.__new__(StudioCue) for _ in cues]
    for cue, fields in zip(copies, _own([vars(cue) for cue in cues])):
        vars(cue).update(fields)
    return copies


def draft_of(project):
    """A copy that a command can change. Rows of recognition are shared: editing code only adds or replaces them."""
    live = vars(project)
    owner = live.get('_formal_owner')
    managed = owner is not None and owner.studio_bound and not owner.legacy and owner.snapshot is not None \
        and live.get('_caption_revision') is not None and not any(name in live for name in _CAPTIONS)
    draft = object.__new__(Draft if managed else SubtitleProject)
    attrs = vars(draft)
    attrs.update((name, live[name]) for name in _NOTES if name in live)
    with access(project):
        attrs['render_settings'] = deepcopy(project.render_settings)
        if '_external_asr' not in live:
            held = live.get('asr_evidence')
            attrs['asr_evidence'] = dict(held) if type(held) is dict else held
        if managed:
            attrs['_draft_of'] = project
            attrs['_caption_revision'] = root = live['_caption_revision']
            own = attrs['_formal_owner'] = SaveOwner()
            from weakref import ref
            own.project, own.studio_bound, own.snapshot = ref(draft), True, owner.snapshot
            own.field_signatures = dict(owner.field_signatures)
            own._evidence = dict(owner._evidence)
            if type(attrs.get('asr_evidence')) is dict:
                for kind, (subject, rows) in owner._evidence.items():
                    own._evidence[kind] = subject, rows
            for name in ('studio_state', 'generation_metadata'):
                own.banks[name] = _Fields(owner.directory(project, name), root, own)
        else:
            from ..projects.document_read import read_fields
            from ..projects.edit_journal import set_aside
            attrs.update(deepcopy({name: live[name] for name in (*_FILM, *_OTHERS, _SEQUENCE) if name in live}))
            attrs['cues'] = _own_captions(project.cues)
            state, history = set_aside(project.studio_state)
            attrs['studio_state'] = {key: _own(value) for key, value in state.items()}
            if history is not None:
                attrs['studio_state'][EDIT_JOURNAL_KEY] = history
            attrs['generation_metadata'] = {key: _own(value) for key, value in project.generation_metadata.items()}
            if (root := live.get('_caption_revision')) is not None:
                # A step made on it is laid over what was written since. Without it the step's own view of the settings
                # replaced them, and the writer took what was missing for deleted.
                attrs['_caption_revision'] = root
    _runtime(draft, project)
    return draft


def _runtime(draft, project):
    attrs, live = vars(draft), state_for(project)
    waits = '_draft_of' in attrs and _SEQUENCE not in attrs
    if waits:
        attrs[_SEQUENCE] = None                             # looked at later, with the rest of the film
    state = attrs['_studio_state_runtime'] = ProjectStateRuntime(draft)
    if waits:
        del attrs[_SEQUENCE]
    for name in ('revision', 'language_source_revision', 'presentation_revision', 'playback_revision', 'qc_revision',
                 'selected_cue_id', 'entity_epoch_sequence'):
        setattr(state, name, getattr(live, name))
    state.entity_epochs = dict(live.entity_epochs)


# --- the command -------------------------------------------------------------------------------------------------

class _Said:
    """A callback of a command: what it was told is passed on after the acceptance."""

    def __init__(self, name, call, said):
        self.name, self.call, self.said = name, call, said

    def __call__(self, *args, **options):
        self.said.append((self.name, self.call, args, options))


def _parts(command, seen):
    """The command, the commands it is made of, and the helpers that hold the project for it."""
    if id(command) in seen:
        return
    seen.add(id(command))
    yield command
    held = list(vars(command).values())
    held.extend(value for cell in _cells(command) if isinstance(value := cell.cell_contents, (QUndoCommand, list, tuple)))
    for value in held:
        for item in value if type(value) in (list, tuple) and len(value) < 5000 else (value,):
            if isinstance(item, QUndoCommand):
                yield from _parts(item, seen)
            elif (hasattr(item, '__dict__') and 'project' in vars(item) and type(item).__module__.startswith('twobyteasr')
                    and not isinstance(item, QObject)):
                yield from _parts(item, seen)


def _cells(command):
    """The variables that a command class written inside a function took from that function."""
    seen, todo = set(), [value for kind in type(command).__mro__ if '<locals>' in kind.__qualname__
                         for value in vars(kind).values()]
    while todo:
        function = todo.pop()
        function = getattr(function, 'fget', None) or getattr(function, '__func__', function)
        if type(function) is not FunctionType or id(function) in seen:
            continue
        seen.add(id(function))
        for cell in function.__closure__ or ():
            try:
                value = cell.cell_contents
            except ValueError:                              # not assigned yet
                continue
            if id(cell) not in seen:
                seen.add(id(cell))
                yield cell
            if type(value) is FunctionType:
                todo.append(value)


@contextmanager
def _on(draft, project, command, said, outcomes):
    attributes, cells, screens = [], [], []
    exchange = {id(project): draft, id(vars(project)['_studio_state_runtime']): vars(draft)['_studio_state_runtime']}
    # A command made during a step was made from the draft. It ends up with the project like any other.
    back = {id(value): held for held, value in ((project, draft), (state_for(project), state_for(draft)))}
    for part in list(_parts(command, set())):
        attrs = vars(part)
        for name, value in list(attrs.items()):
            if id(value) in back:
                attributes.append((attrs, name, back[id(value)]))
                continue
            if id(value) in exchange:
                replacement = exchange[id(value)]
            elif name in ('page', '_page') and value is not None:
                replacement = None
            elif name in _CALLBACKS and callable(value) and not isinstance(value, _Said):
                replacement = _Said(name, value, said)
            elif name == 'outcome' and type(value) is dict:
                replacement = dict(value)
                outcomes.append((value, replacement))
            else:
                continue
            attributes.append((attrs, name, value))
            attrs[name] = replacement
        if hasattr(part, 'on_screen'):
            screens.append(attrs)
            attrs['on_screen'] = lambda: None
        for cell in _cells(part):
            value = cell.cell_contents
            if id(value) in back:
                cells.append((cell, back[id(value)]))
            elif id(value) in exchange:
                cells.append((cell, value))
                cell.cell_contents = exchange[id(value)]
            elif type(value) is MethodType and isinstance(value.__self__, QObject):
                cells.append((cell, value))                 # tells a window
                cell.cell_contents = _Said('', value, said)
    try:
        yield
    finally:
        for attrs, name, value in attributes:
            attrs[name] = value
        for attrs in screens:
            del attrs['on_screen']
        for cell, value in cells:
            cell.cell_contents = value


# --- the difference ----------------------------------------------------------------------------------------------

def _cue_records(before, after, out):
    from ..projects.edit_journal import same_cue_order
    old, new = list(before), list(after)
    row = lambda cue: cue.to_dict() if hasattr(cue, 'to_dict') else borrowed_record(cue)
    if same_cue_order(old, new):
        for rank, (a, b) in enumerate(zip(old, new)):
            if a is not b and a != b:
                changes(row(a), row(b), ['cues', rank], out)
        return
    same = lambda a, b: a is b or a == b or row(a) == row(b)
    start, tail, shared = 0, 0, min(len(old), len(new))
    while start < shared and same(old[start], new[start]):
        start += 1
    while tail < shared - start and same(old[-1 - tail], new[-1 - tail]):
        tail += 1
    out.append([['cues'], [row(cue) for cue in old[start:len(old) - tail]],
                [row(cue) for cue in new[start:len(new) - tail]], start])


def _same_evidence(project, draft):
    held, tried = vars(project), vars(draft)
    if '_external_asr' in held:
        return tried.get('_external_asr') is held['_external_asr'] or dict(draft.asr_evidence) == dict(project.asr_evidence)
    a, b = held.get('asr_evidence'), tried.get('asr_evidence')
    return a is b or a is not None and b is not None and len(a) == len(b) and all(b.get(key) is a[key] for key in a)


class _Banks:
    """What the steps of a draft did to the entries that hold something for every caption.

    Reading such an entry as a whole writes out every caption twice: a second on 10,000. The draft's captions were
    made from those of the project, step by step, so the captions that a step touched are known."""

    def __init__(self, project, draft):
        self.old, self.new = vars(project).get('_caption_revision'), vars(draft).get('_caption_revision')
        self.sides = [{name: vars(side)['_formal_owner'].directory(side, name) for name in ('studio_state', 'generation_metadata')}
                      for side in (project, draft)] if self.old is not None and self.new is not None else None
        self.steps, node = [], self.new
        while node is not None and node is not self.old:
            self.steps.append(node)
            node = node.parent
        if node is None or self.sides is None or any(side is None or side.released is not None
                                                     for held in self.sides for side in held.values()):
            self.steps = None

    def _touched(self):
        old, new = list(self.old.tree), list(self.new.tree)
        kept, held = {id(row) for row in new}, {id(row) for row in old}
        ids = {row.id for row in old if id(row) not in kept} | {row.id for row in new if id(row) not in held}
        return ids.union(*(step.boundaries for step in self.steps))

    def records(self, name, key, out):
        """False: this entry has to be compared as a whole."""
        if self.steps is None:
            return False
        old, new = (side[name] for side in self.sides)
        if key not in old or key not in new or key in old.live or key in new.live:
            return False
        a, b = old.peek(key), new.peek(key)
        if type(a) is not dict and not isinstance(a, IndexedDictionary) or b is None:
            return False
        path = [name, key]
        if key == 'cue_statuses':
            changes(a, b, path, out)
        elif key in ('caption_timeline', 'term_word_overrides'):
            if self.ids is None:
                self.ids = self._touched()
            inner = 'instances' if key == 'caption_timeline' else None
            if len(self.steps) > 3 and len(self.ids) >= max(128, len(self.old.tree) // 4):
                # Many cuts moved most rows. Individual lookups would walk
                # every ancestor of each cue. The directory's own complete
                # reader replays those cuts together with CaptionMoves.
                def complete(bank):
                    indexed = bank.get(inner) if inner else bank
                    if not isinstance(indexed, IndexedDictionary):
                        return bank
                    return {**bank, inner: indexed.full()} if inner else indexed.full()
                a, b = complete(a), complete(b)
            return self._some(a, b, inner, self.ids, path, out)
        else:
            (left, first), (right, last) = self.old._translation_changes(), self.new._translation_changes()
            if first is not last:                           # an old project got its records in one of the steps
                return False
            ids = [item for item in {**left, **right} if left.get(item) is not right.get(item)]
            return self._some(a, b, 'records' if key == 'translation_records' else None, ids, path, out)
        return True

    ids = None

    @staticmethod
    def _some(a, b, inner, ids, path, out):
        pick = lambda bank: {item: value for item in ids if (value := bank.get(item)) is not None}
        if inner is None:
            a, b = pick(a), pick(b)
        else:
            if inner not in a or inner not in b:
                return False
            a, b = ({**bank, inner: pick(bank[inner])} for bank in (a, b))
        changes(a, b, path, out)
        return True


def _seen(project, name):
    """A field to compare, not to keep: nothing is copied."""
    from .history_drawer_ui import _plain
    return list(read_cues(project)) if name == 'cues' else _plain(project, name, capture=True, own=lambda value: value)


def _as_it_is(project):
    """The project before a trial, which leaves it alone: pinned, or its own fields."""
    from .history_drawer_ui import FIELDS, _capture
    owner = vars(project).get('_formal_owner')
    if owner is not None and owner.studio_bound and not owner.legacy and owner.snapshot is not None:
        return _capture(project)
    with access(project):
        return {name: _seen(project, name) for name in FIELDS}


def difference(project, before, draft):
    """The records that turn ``project`` (``before``: ``_as_it_is``) into ``draft``. They still hold values of both."""
    from .history_drawer_ui import FIELDS, _changed_entries, _field
    attrs = vars(draft)
    owner = attrs.get('_formal_owner')
    whole = not isinstance(before, dict) and owner is not None and not owner.legacy
    after = owner.pin(draft, deep=False) if whole else None
    banks = _Banks(project, draft) if whole else None
    result = []
    with access(project), access(draft):
        for name in FIELDS:
            if '_draft_of' in attrs and name in _LAZY and name not in attrs:
                continue                                    # nobody looked at it
            if name == 'asr_evidence' and _same_evidence(project, draft):
                continue
            if whole:
                old, new = getattr(before, name), getattr(after, name)
                if old is new:
                    continue
                if name == 'cues':
                    _cue_records(old, new, result)
                    continue
                if name in ('studio_state', 'generation_metadata'):
                    known = {key for key in sorted(_HEAVY_STATE | _HEAVY_META) if banks.records(name, key, result)}
                    pair = _changed_entries(before, after, name, skip=known)
                    if pair is not None:
                        changes(*pair, [name], result)
                        continue
                changes(_field(before, name), _field(after, name), [name], result)
            elif name == 'cues':
                _cue_records(before['cues'] if isinstance(before, dict) else before.cues, draft.cues, result)
            else:
                changes(_field(before, name), _field({name: _seen(draft, name)}, name), [name], result)
    return result


class Rehearsed:
    """What a command did on the draft: the records for the writer, and what is left to do on the screen."""

    def __init__(self, command, records, dirty, said, selected, outcomes):
        self.command, self.records, self.dirty = command, records, dirty
        self.said, self.selected, self.outcomes = said, selected, outcomes
        self.draft = None                                   # kept only for the check
        self.run_again = False

    @contextmanager
    def shown(self, project):
        """The step that shows the records also moves the selection, as the command does."""
        state = state_for(project)
        state.selection_wanted = self.selected
        showing = getattr(self.command, 'showing', None)
        try:
            with showing() if showing is not None else nullcontext():
                yield
        finally:
            state.selection_wanted = None

    def again(self, project):
        """Show the accepted step by running its commands once more, now on the project."""
        done = []
        try:
            for command in getattr(self.command, 'commands', None) or [self.command]:
                with _on(project, project, command, [], []):        # what they tell others is told once, in ``tell``
                    command.redo()
                done.append(command)
        except Exception:
            for command in reversed(done):
                command.undo()
            raise

    def tell(self, cursor, project):
        """After the acceptance: what the command told others on the draft. The cursor speaks for some of them."""
        if self.draft is not None and (differs := _different(_content(project), _content(self.draft))):
            raise RuntimeError(f'{type(self.command).__name__}: the project shows something else than the copy had: {differs}')
        for held, value in self.outcomes:
            held.clear()
            held.update(value)
        last = None
        for message in self.said:
            name, call, args, options = message
            if (message == last or name == '_text_applied' or name == 'learning_observer' and cursor.learning
                    or name == 'changed' and not state_for(project).has_subscribers and cursor.changed):
                continue
            try:
                call(*args, **options)
            except Exception as error:                      # the step stands; it is not reported as failed
                page = cursor.owner().page
                if hasattr(page, 'save_state'):
                    page.save_state.setText(str(error))
            last = message                                  # a hundred captions of one step refresh the list once


def can_rehearse(project, command):
    """A command says which project it works on. One that hides it cannot be sent to a draft."""
    if getattr(project, '_caption_preview_active', False):
        return False
    return any(vars(part).get('project') is project or any(cell.cell_contents is project for cell in _cells(part))
               for part in _parts(command, set()))


def _content(project):
    """Everything a save keeps, to check that a rehearsal leaves it alone."""
    from .history_drawer_ui import FIELDS, _plain
    with access(project):
        content = {name: deepcopy(_plain(project, name, capture=True)) for name in FIELDS}
    content['studio_state'].pop(EDIT_JOURNAL_KEY, None)
    return content


def _different(a, b, path=''):
    """The first place where two contents differ, or ''."""
    a, b = history_value(a), history_value(b)
    if a == b:
        return ''
    if isinstance(a, dict) and isinstance(b, dict):
        return next((found for key in [*a, *(key for key in b if key not in a)]
                     if (found := _different(a.get(key, '(missing)'), b.get(key, '(missing)'), f'{path}/{key}'))), '')
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return next((found for rank, pair in enumerate(zip(a, b)) if (found := _different(*pair, f'{path}/{rank}'))), '')
    return f'{path}: {str(a)[:200]} / {str(b)[:200]}'


CHECK = os.environ.get('TWOBYTE_CHECK_REHEARSAL') == '1'


def rehearse(project, command):
    """Run ``command`` on a draft of ``project``. None when it has become void."""
    from . import edit_journal_capture as local
    from .media_proposals import clip_view
    describe = getattr(command, 'journal_delta', None)
    spec = local.scope(command) if describe is None else None
    before = None if describe is not None else local.capture(project, spec) if spec else _as_it_is(project)
    content = _content(project) if CHECK else None
    live = state_for(project)
    revision, draft = live.revision, draft_of(project)
    if not CHECK and spec and '_draft_of' in vars(draft) and getattr(command, 'proofread_after', None):
        vars(draft)['_formal_owner'].banks['studio_state'].scope_review(command)
    said, deltas, moved, outcomes = [], [], [], []
    runtime = vars(draft)['_studio_state_runtime']
    runtime.subscribe(deltas.append)
    if spec:
        def handoff(rank, cue, new):
            if cue.id not in spec[0]:
                changes(cue.end_ms, new[0], ['cues', rank, 'end_ms'], moved)
                changes(deepcopy(cue.transform), deepcopy(new[1]), ['cues', rank, 'transform'], moved)
        vars(draft)['_journal_handoff_capture'] = handoff
    with _on(draft, project, command, said, outcomes):
        prepare = getattr(command, 'journal_before', None)
        if prepare is not None:
            command._journal_inputs = prepare(draft)
        command.redo()
        if command.isObsolete():
            return None
        records = (describe(draft, changes) if describe is not None else
                   local.delta(before, local.capture(draft, spec, before), changes) if spec else
                   difference(project, before, draft))
    if live.revision != revision or CHECK and _different(content, _content(project)):
        raise RuntimeError(f'{type(command).__name__} changed the open project while it was tried on a copy')
    records = [*records, *moved]
    for part in _parts(command, set()):
        if (view := clip_view(part)) is not None:
            command._media_view = view
    dirty = D.NONE
    for delta in deltas:
        dirty |= delta.dirty
    selected = runtime.selected_cue_id if runtime.selected_cue_id != live.selected_cue_id else None
    tried = Rehearsed(command, deepcopy(records), dirty or None, said, selected, outcomes)
    if place := vars(draft).get('_review_row'):
        tried.review_row = place[0]
    tried.draft = draft if CHECK else None
    return tried


# --- several commands as one step --------------------------------------------------------------------------------

class Step:
    """Commands that belong together, tried one after another on the same draft."""

    def __init__(self, project):
        self.live, self.commands, self.pending = project, [], []
        self.refused = False
        self.run_again = False      # the views had these commands as a preview: running them is their smallest refresh
        self._before = _as_it_is(project)
        self._content = _content(project) if CHECK else None
        self._revision, self.project = state_for(project).revision, draft_of(project)
        self._said, self._deltas, self._outcomes = [], [], []
        self._runtime = vars(self.project)['_studio_state_runtime']
        self._runtime.subscribe(self._deltas.append)

    def run(self, command):
        with _on(self.project, self.live, command, self._said, self._outcomes):
            prepare = getattr(command, 'journal_before', None)
            if prepare is not None:
                command._journal_inputs = prepare(self.project)
            command.redo()
        if command.isObsolete():
            return False
        self.commands.append(command)
        return True

    def tried(self):
        """What the commands made together of the project."""
        from .media_proposals import clip_view
        with access(self.live):
            records = difference(self.live, self._before, self.project)
        moved = state_for(self.live).revision - self._revision
        if moved or CHECK and (moved := _different(self._content, _content(self.live))):
            raise RuntimeError(f'the open project changed while a step was tried on a copy: {moved}')
        views = [view for command in self.commands for part in _parts(command, set()) if (view := clip_view(part))]
        command = self.commands[0] if len(self.commands) == 1 else Several(self.commands)
        if views:
            command._media_view = dict(views[-1], before=views[0]['before'])
        dirty = D.NONE
        for delta in self._deltas:
            dirty |= delta.dirty
        chosen = self._runtime.selected_cue_id
        tried = Rehearsed(command, _own(records), dirty or None, self._said,
                          chosen if chosen != state_for(self.live).selected_cue_id else None, self._outcomes)
        tried.draft = self.project if CHECK else None
        tried.run_again = self.run_again and 'cues' in vars(self.live)      # else the accepted captions are one new view
        return tried


class Several:
    """The commands of one step, for the entry in the history."""

    def __init__(self, commands):
        self.commands = commands

    @contextmanager
    def showing(self):
        with ExitStack() as stack:
            for command in self.commands:
                if (showing := getattr(command, 'showing', None)) is not None:
                    stack.enter_context(showing())
            yield

    def on_screen(self):
        shows = [show for command in self.commands if hasattr(command, 'on_screen')
                 and (show := command.on_screen()) is not None]

        def show(undone):
            for part in reversed(shows) if undone else shows:
                part(undone)
        return show if shows else None


class _Direct:
    """The step of a history without a writer: the commands run on the project itself."""
    refused = False

    def __init__(self, project, push):
        self.project, self.push = project, push


@contextmanager
def one_step(stack, project, text):
    """Several commands as one entry of the history, all or none of them.

    ``step.push`` takes a command, ``step.project`` is what the commands before it left: read that to make the
    next one. The project on screen changes at the end of the step, once the writer accepted the whole of it."""
    try_step = getattr(stack, 'trying', None)
    if try_step is not None and (trying := try_step(project, text)) is not None:
        with trying as step:
            yield step
        return
    from ..timeline.edit_ledger_commands import drop_last_macro
    stack.beginMacro(text)
    try:
        yield _Direct(project, stack.push)
    except BaseException:
        stack.endMacro()
        if hasattr(stack, 'undo'):                          # a planner on a disposable copy has none
            drop_last_macro(stack)
        raise
    stack.endMacro()


def in_step(stack, project):
    """The project as an open step has left it so far, to read from; the project itself outside a step."""
    step = getattr(stack, 'step', None)
    return step.project if step is not None and step.live is project else project
