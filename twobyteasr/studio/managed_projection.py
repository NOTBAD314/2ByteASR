"""Publish any accepted change of a managed project without unpacking the project.

``field_projection`` knows the common shapes of a change. Everything else ends here: the entries the
receipts name are read, the receipts are replayed on them with every check of old values, and the
result becomes one new view of the captions (``timeline.managed_view``). The captions stay managed,
so the edit after an undo costs what it cost before it.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
import marshal
from types import MappingProxyType

from .edit_journal_capture import REVIEW, review_copy

from ..projects.document_read import read_fields
from ..projects.studio_runtime_state import CAPTION_RECORDS, DirtyDomain as D, state_for
from ..timeline.caption_interval_tree import CaptionTree
from ..timeline.managed_view import (KEY, META_BANKS, RECORDS, STATE_BANKS, STATUSES, TERMS, TEXTS, CaptionView, entry,
                                     epochs_after, flatten, published, timeline_header)

_STATE, _META = 'studio_state', 'generation_metadata'
_LANES = ('video_tracks', 'audio_tracks', 'av_track_groups')
_GRAPH = ('media_pool', *_LANES)
_LOOKS = ('styles', 'speakers', 'effects', 'style_recipes')
_WHOLE = frozenset((*_GRAPH, 'edit_sequence', *_LOOKS, 'glossary_ids'))
_VISUAL = D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.TIMELINE_PIXELS | D.QC
_MANY = 200                 # so many named rows are read faster from one pass over the document


class _Rows(list):
    """The captions in stored order. A row is read when a receipt names it.

    ``parts``: runs of untouched rows as ranges over the old document, and rows read as dicts."""

    def __init__(self, tree, many):
        super().__init__()
        self.tree, self.taken = tree, {}
        self.parts = [range(i, i + 1) for i in range(len(tree))] if many else [range(len(tree))]
        self.old = tuple(tree) if many else tree
        self.flat = many
        self.size = len(tree)

    def __len__(self):
        return self.size

    def _place(self, index):
        """The part that begins at row ``index``."""
        if self.flat:
            return index
        at = 0
        for number, part in enumerate(self.parts):
            count = len(part) if type(part) is range else 1
            if index == at:
                return number
            if index < at + count:
                self.parts[number:number + 1] = [part[:index - at], part[index - at:]]
                return number + 1
            at += count
        return len(self.parts)

    def __getitem__(self, key):
        if isinstance(key, slice):
            return [self[i] for i in range(*key.indices(self.size))]
        if not 0 <= key < self.size:
            raise IndexError(key)
        number = self._place(key)
        part = self.parts[number]
        if type(part) is range:
            row = self.old[part[0]]
            self.taken[row.id] = part = row.to_dict()
            if not self.flat:
                self._place(key + 1)
            self.parts[number] = part
        return part

    def __setitem__(self, key, value):
        if not isinstance(key, slice):
            key, value = slice(key, key + 1), [value]
        start, stop, _ = key.indices(self.size)
        self[start:stop]                                    # what goes away is known by its ID
        first, last = self._place(start), self._place(stop)
        self.parts[first:last] = value
        self.size += len(value) - (stop - start)

    def rows(self):
        """``(place, row)`` of every row that was read or written."""
        at = 0
        for part in self.parts:
            if type(part) is range:
                at += len(part)
            else:
                yield at, part
                at += 1

    def order(self):
        ids = self.tree.original_order
        ids = [row.id for row in self.tree] if ids is None else tuple(ids)
        for part in self.parts:
            if type(part) is range:
                yield from ids[part.start:part.stop]
            else:
                yield part['id']


def _same_geometry(rows, changed):
    """Replace payloads in persistent leaves without removing/reinserting ordered addresses.

    Only called for the flat batch path. A splice may move an untouched range
    even if the final length matches, so verify every stored position first.
    """
    from bisect import bisect_right
    if len(rows.parts) != len(rows.old) or any(
            (part.start != i or len(part) != 1) if type(part) is range else part['id'] != rows.old[i].id
            for i, part in enumerate(rows.parts)):
        return None
    tree = rows.tree
    lanes = dict(tree.lanes)
    by_lane = {}
    for key, (place, row) in changed.items():
        old = rows.old[place]
        if (row.id, row.speaker_id, row.start_ms, row.end_ms) != (
                old.id, old.speaker_id, old.start_ms, old.end_ms):
            return None
        location = tree.overrides.get(key) or tree.addresses.get(key)
        if location is None or location[0] != row.speaker_id:
            return None
        by_lane.setdefault(location[0], []).append(location[1])

    def update(node, addresses, lo, hi, offset):
        if lo == hi:
            return node
        offset += node.lazy_offset_ms
        if node.entries is None:
            mid = bisect_right(addresses, node.left.last, lo, hi)
            return replace(node, left=update(node.left, addresses, lo, mid, offset),
                           right=update(node.right, addresses, mid, hi, offset))
        entries = list(node.entries)
        for index, (address, old) in enumerate(entries):
            if lo < hi and address == addresses[lo] and old.id in changed:
                row = changed[old.id][1]
                if offset:
                    row = row.with_interval(row.start_ms-offset, row.end_ms-offset)
                entries[index] = address, row
                lo += 1
        if lo != hi:
            raise ValueError('字幕地址与内容不一致，无法发布本次预览')
        return replace(node, entries=tuple(entries))

    for speaker, addresses in by_lane.items():
        addresses.sort()
        lanes[speaker] = update(lanes[speaker], addresses, 0, len(addresses), 0)
    return replace(tree, lanes=MappingProxyType(lanes), neighbour=None)


def _tree(rows, changed, removed):
    """The caption tree in the writer's order. ``changed``: ``{ID: (place, row)}``."""
    old = rows.tree
    if rows.flat and not removed and changed:
        same = _same_geometry(rows, changed)
        if same is not None:
            return same
    if len(changed) * 4 > len(old):
        return CaptionTree.capture(changed[part['id']][1] if type(part) is dict else rows.old[part[0]]
                                   for part in rows.parts) if rows.flat else CaptionTree.capture(
            changed[key][1] if key in changed else old.get_by_id(key) for key in rows.order())
    tree = old.with_visible_rows([*removed, *changed], [row for _, row in changed.values()])
    if old.original_order is None:
        if all(tree.row_number(key) == place for key, (place, _) in changed.items()):
            return tree
    order = tuple(rows.order())
    if old.original_order is not None and all(
            row.id == key for row, key in zip(tree.query_range(float('-inf'), float('inf')), order)):
        return tree                                         # back in time order
    return replace(tree, original_order=order, original_ranks=MappingProxyType({k: i for i, k in enumerate(order)}))


class _Named:
    """Which entries the receipts name; ``unknown`` when one of them is outside this projection."""

    def __init__(self, records):
        self.rows, self.fields, self.unknown = set(), set(), False
        self.state, self.meta = set(), set()                # plain entries
        self.ids = {}                                       # bank: {caption} or None for all of it
        self.review_paths = []
        self.cues = False
        for record, _ in records:
            self._add(*record[:3], record[3:])

    def _bank(self, name, path, depth):
        if len(path) <= depth:
            self.ids[name] = None
        elif self.ids.get(name, ()) is not None:
            self.ids.setdefault(name, set()).add(path[depth])

    def _add(self, path, old, new, splice):
        field = path[0]
        if field == 'cues':
            self.cues = True
            if len(path) > 1:
                self.rows.add(path[1])
            elif not splice:
                self.unknown = True
            elif splice == ['speaker_fields_v1']:
                self.rows.update(row[0] for row in old)
            else:
                self.rows.update(range(splice[0], splice[0] + max(len(old), len(new))))
        elif field == _STATE and len(path) > 1:
            name = path[1]
            if name not in STATE_BANKS:
                self.state.add(name)
                if name == REVIEW:
                    self.review_paths.append(path)
            elif name == KEY and len(path) > 2 and path[2] != 'instances':
                self.ids.setdefault(name, set())
            else:
                self._bank(name, path, 3 if name == KEY else 2)
        elif field == _META and len(path) > 1:
            name = path[1]
            if name not in META_BANKS:
                self.meta.add(name)
            elif name == RECORDS and len(path) > 2 and path[2] != 'records':
                self.ids.setdefault(name, set())
            else:
                self._bank(name, path, 3 if name == RECORDS else 2)
        elif field in _WHOLE:
            self.fields.add(field)
        else:
            self.unknown = True

    @property
    def captions(self):
        return self.cues or bool(self.ids)


def _present(values):
    return {key: value for key, value in values if value is not None}


def _read(project, root, named):
    """Only what the receipts name, in the shape of the document."""
    data, ids = {}, named.ids
    if named.cues:
        data['cues'] = _Rows(root.tree, len(named.rows) > _MANY)
    state, meta = {}, {}
    if ids.keys() & STATE_BANKS:
        # A bank that a receipt takes or gives as a whole is compared as a whole.
        whole = None
        for name, part in ((KEY, 0), (TERMS, 1)):
            if name not in ids or name not in root.state_keys:
                continue
            if ids[name] is None:
                if name == TERMS and isinstance(root, CaptionView) and TERMS not in root.base.state_keys:
                    # Undoing the first word override: each one added since open has
                    # its own receipt. The rest of the opening state stays packed.
                    state[name] = _present((key, root.row_state(key)[1]) for key in root.native_receipts)
                    continue
                if whole is None:
                    whole = root.field(_STATE, history=False)
                state[name] = whole[name]
                continue
            rows = _present((key, root.row_state(key)[part]) for key in ids[name])
            state[name] = {**timeline_header(root), 'instances': rows} if name == KEY else rows
        if STATUSES in ids and STATUSES in root.state_keys:
            state[STATUSES] = deepcopy(dict(read_fields(project, _STATE).get(STATUSES) or {}))
    if ids.keys() & META_BANKS:
        whole = None
        if any(ids.get(name, ()) is None for name in META_BANKS):
            # Only these two. The recognition's own metadata beside them is ten times their size.
            whole = root.translation_banks()
            if whole is None:
                whole = root.field(_META, inline_only=True)
        header = root.translation_record_header()
        for name in ids.keys() & META_BANKS:
            if whole is not None:
                if name in whole:
                    meta[name] = whole[name]
            elif name == TEXTS:
                if TEXTS in read_fields(project, _META):
                    meta[name] = _present((key, root.translation_at(key)) for key in ids[name])
            elif header is not None:
                meta[name] = {**header, 'records': _present((key, root.translation_at(key, record=True))
                                                            for key in ids[name])}
    for group, held, names in ((_STATE, state, named.state), (_META, meta, named.meta)):
        current = read_fields(project, group)
        for key in names:
            if key in current:
                held[key] = (review_copy(current[key], named.review_paths)
                             if group == _STATE and key == REVIEW else deepcopy(current[key]))
        if held or names or (group == _STATE and ids.keys() & STATE_BANKS) or (group == _META and ids.keys() & META_BANKS):
            data[group] = held
    return data


def _view(root, named, before, data):
    """The view after the replay, ``{caption}`` by kind of change, and the dirty domains of it."""
    from ..projects.studio_project import StudioCue
    from ..projects.studio_revisions import RenderCueDTO
    opening, bands, entries, facts = flatten(root)
    dirty = D.NONE
    tree, changed, removed, inserted = root.tree, {}, set(), set()
    if named.cues:
        rows = data['cues']
        for place, row in rows.rows():
            cue = StudioCue(**row)
            cue.validate()
            if cue.id in changed:
                raise ValueError('字幕编号重复，未覆盖当前内容')
            changed[cue.id] = place, RenderCueDTO.capture(cue)
        removed = rows.taken.keys() - changed.keys()
        inserted = changed.keys() - rows.taken.keys()
        if any(root.tree.get_by_id(key) is not None for key in inserted):
            raise ValueError('字幕编号重复，未覆盖当前内容')
        tree = _tree(rows, changed, removed)
        if removed or inserted:
            dirty |= D.CUE_MODEL | D.CUE_CONTENT | D.CUE_TIMING | D.TIMELINE_INDEX
        for key in changed.keys() - inserted:
            old, new = root.tree.get_by_id(key), changed[key][1]
            if (old.start_ms, old.end_ms) != (new.start_ms, new.end_ms):
                dirty |= D.CUE_TIMING | D.TIMELINE_INDEX
            if old.speaker_id != new.speaker_id:
                dirty |= D.CUE_MODEL | D.CUE_TIMING | D.TIMELINE_INDEX | D.CUE_STYLE
            if old.text != new.text:
                dirty |= D.CUE_CONTENT
            if old.appearance_override != new.appearance_override or old.style_id != new.style_id:
                dirty |= D.CUE_STYLE | D.CUE_CONTENT
            if old.transform != new.transform:
                dirty |= D.CUE_STYLE | D.TRANSFORM
        dirty |= _VISUAL
    state, meta = data.get(_STATE, {}), data.get(_META, {})
    banks = {KEY: state.get(KEY, {}).get('instances') or {}, TERMS: state.get(TERMS) or {},
             TEXTS: meta.get(TEXTS) or {}, RECORDS: (meta.get(RECORDS) or {}).get('records') or {}}
    # A whole bank names the captions it had and the captions it has now.
    ids = {name: (before[name] | banks[name].keys() if keys is None else keys)
           for name, keys in named.ids.items() if name in banks}
    words = {*changed, *removed, *ids.get(KEY, ()), *ids.get(TERMS, ())}
    for key in words:
        row = tree.get_by_id(key)
        held = root.row_state(key)
        now = [banks[name].get(key) if name in ids and key in ids[name] else kept
               for name, kept in zip((KEY, TERMS), held)]
        entries[key] = entry(row.start_ms if row is not None else None, *now)
    keys = facts.state_keys
    for name in named.ids.keys() & STATE_BANKS:
        keys = keys | {name} if name in state else keys - {name}
    header = facts.timeline_header
    if KEY in named.ids and KEY in state:
        fields = {name: value for name, value in state[KEY].items() if name != 'instances'}
        if fields != timeline_header(root):
            header = marshal.dumps(fields, 2)
    statuses = facts.statuses
    if STATUSES in named.ids:
        held = marshal.loads(opening.state_blobs[STATUSES]) if STATUSES in opening.state_blobs else {}
        now = state.get(STATUSES) or {}
        statuses = MappingProxyType({key: now.get(key) for key in held.keys() | now.keys() if held.get(key) != now.get(key)})
    if named.ids.keys() & STATE_BANKS:
        dirty |= D.CUE_CONTENT | D.QC
    facts = replace(facts, state_keys=frozenset(keys), timeline_header=header, statuses=statuses)
    if named.ids.keys() & META_BANKS:
        written = {}
        for key in {*ids.get(TEXTS, ()), *ids.get(RECORDS, ())}:
            text = banks[TEXTS].get(key) if key in ids.get(TEXTS, ()) else root.translation_at(key)
            record = banks[RECORDS].get(key) if key in ids.get(RECORDS, ()) else root.translation_at(key, record=True)
            written[key] = text, record
        found = facts.meta_banks
        for name in named.ids.keys() & META_BANKS:
            found = found | {name} if name in meta else found - {name}
        record_header = facts.record_header
        if RECORDS in named.ids:
            record_header = (marshal.dumps({k: v for k, v in meta[RECORDS].items() if k != 'records'}, 2)
                             if RECORDS in meta else None)
        facts = replace(facts, translations=MappingProxyType({**facts.translations, **written}), meta_banks=found,
                        record_header=record_header, epochs=epochs_after(facts, written))
        dirty |= D.CUE_CONTENT | _VISUAL
    if not facts.parents and KEY in ids:
        from ..timeline.parenting import KEY as parent
        facts = replace(facts, parents=any(parent in (banks[KEY].get(key) or ()) for key in ids[KEY]))
    view = CaptionView(opening, tree, bands, entries, facts)
    if len(removed) + len(inserted) == 1 and len(changed) == len(inserted) and tree.neighbour is None:
        object.__setattr__(tree, 'neighbour', (root.tree, next(iter(removed or inserted))))
    modified = changed.keys() - inserted
    published(root, view, removed=removed, inserted=inserted, modified=modified)
    touched = frozenset((*changed, *removed, *(key for keys in ids.values() for key in keys)))
    return view, touched, dirty


def _fields_dirty(fields):
    dirty = D.NONE
    if fields & {*_GRAPH, 'edit_sequence'}:
        dirty |= (D.MEDIA_POOL | D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_TIMING | D.VIDEO_COMPOSITION | D.AUDIO_GAIN
                  | D.SEQUENCE_STRUCTURE | D.TIMELINE_INDEX | D.CLIP_STATUS | D.TRANSFORM | D.TIMELINE_PIXELS | D.QC)
    if 'media_pool' in fields:
        dirty |= D.ASSET_CATALOG
    if fields & set(_LOOKS):
        dirty |= D.CUE_STYLE | D.CUE_CONTENT | D.TRANSFORM | _VISUAL
    return dirty


@contextmanager
def _put_back(project, root, groups, fields):
    """The transaction restores captions, media and settings; the rest of a refused change goes back here."""
    before = {name: getattr(project, name) for name in fields if name not in (*_GRAPH, 'edit_sequence')}
    banks = {name: {key: read_fields(project, name)[key] for key in keys if key in read_fields(project, name)}
             for name, keys in groups.items()}
    try:
        yield
    except BaseException:
        for name, value in before.items():
            setattr(project, name, value)
        if vars(project).get('_caption_revision') is root:
            for bank in vars(project)['_formal_owner'].banks.values():
                bank.bind(root)
            for name, keys in groups.items():
                for key in keys:
                    if key in banks[name]:
                        getattr(project, name)[key] = banks[name][key]
                    else:
                        getattr(project, name).pop(key, None)
        raise


def project_managed(project, patches, dirty=None, *, captions=False):
    """Publish the receipts; False when the project or a receipt needs the ordinary route.

    ``captions``: only when they touch captions."""
    from .field_projection import _updates
    from .history_drawer_ui import _decode, _plain, _replay
    from ..timeline.managed_caption_fields import managed_root
    from ..timeline.studio_edit_sequence import EditSequence, replace_runtime_sequence, sequence_of
    records = list(_updates(patches))
    named = _Named(records)
    if named.unknown or captions and not named.captions:
        return False
    root = managed_root(project)
    if root is None:
        return False
    data = _read(project, root, named)
    before = {name: set((bank.get('instances' if name == KEY else 'records') or ()) if name in (KEY, RECORDS) else bank)
              for group in (_STATE, _META) for name, bank in data.get(group, {}).items()
              if name in named.ids and named.ids[name] is None and name != STATUSES}
    before = {name: before.get(name, set()) for name in (*STATE_BANKS, *META_BANKS)}
    for field in named.fields:
        data[field] = _plain(project, field)
    for record, reverse in records:
        _replay(data, record, reverse)
    values = {name: data[name] for name in named.fields}
    if named.fields & set(_GRAPH):
        # The empty-sequence mark and the sound routing decide whether a lane is made up on reading.
        routing = {key: value for key in ('audio_track_gain_db', 'audio_master_track_id', 'primary_video_track_id')
                   if (value := data.get(_STATE, {}).get(key) if key in named.state
                       else read_fields(project, _STATE).get(key)) is not None}
        extra = {_STATE: deepcopy(routing), 'edit_sequence': {'empty_timeline': sequence_of(project).empty_timeline}}
        decoded = _decode(project, {**extra, **values})
    else:
        decoded = _decode(project, values)
    if 'edit_sequence' in named.fields:
        decoded['edit_sequence'] = EditSequence.from_dict(values['edit_sequence'], media=project.media)
    # A style or a speaker changes how captions look: a view goes with it even when no caption changed.
    view, ids, change = _view(root, named, before, data)
    domains = (dirty or D.NONE) | D.AUTOSAVE | _fields_dirty(named.fields) | change
    if len(ids) <= 400:
        spans = tuple((row.start_ms, row.end_ms) for key in ids for tree in (root.tree, view.tree)
                      if (row := tree.get_by_id(key)) is not None)
    else:
        spans = ((0, max(root.tree.max_end_ms, view.tree.max_end_ms)),)
    if named.state or named.meta:
        domains |= D.PROJECT_METADATA | D.TIMELINE_PIXELS
        if not dirty:
            domains |= _VISUAL | D.AUDIO_GAIN | D.VIDEO_COMPOSITION
    groups = {_STATE: named.state, _META: named.meta}
    media = bool(named.fields & {*_GRAPH, 'edit_sequence'})
    local = bool(ids) and not named.fields and not domains & (D.CUE_MODEL | D.CUE_TIMING)
    with _put_back(project, root, groups, named.fields), state_for(project).transaction(
            project, action_id='history_checkout', dirty=domains, replace_media=media, snapshot_cues=False,
            replace_cues=True, caption_switch=(root, view), affected_cue_ids=ids, affected_ranges=spans,
            studio_state_keys=named.state, replace_state_keys=named.state,
            generation_metadata_keys=named.meta, replace_generation_keys=named.meta) as transaction:
        transaction.local_caption_state, transaction.caption_ids = local, ids
        transaction.captions_alone = not named.fields and (named.state | named.meta) <= CAPTION_RECORDS
        view.install(project, previous=root)
        for name in named.fields - {'edit_sequence'}:
            setattr(project, name, decoded[name])
        if 'edit_sequence' in named.fields:
            replace_runtime_sequence(project, decoded['edit_sequence'])
        for group, names in groups.items():
            for key in names:
                if key in data.get(group, {}):
                    getattr(project, group)[key] = data[group][key]
                else:
                    getattr(project, group).pop(key, None)
    return True
