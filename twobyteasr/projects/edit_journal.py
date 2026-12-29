"""The edit journal's records: small in memory, expanded when somebody reads them.

The saved form is unchanged: ``studio_state['editor_branch_journal_v1']`` holds
``{head, nodes: {id: {parent, time, label, delta, star}}}`` and ``delta`` is a list
of ``[path, old, new(, splice start)]``.

A record knows a caption by its place in the list only. ``captions`` in a node, ``{caption id: its
place after the step}``, names them (2026-12-28): captions are also added and removed outside the
history, and the caption that then stands at a recorded place may hold the same text or style.
A node without a changed caption has no ``captions``, and neither has one of an older version.
``rows`` does the same for clips, tracks and the other lists (``edit_journal_rows``).

2026-12-07: one ripple on 10,000 bilingual captions moves every later caption and
its word receipts, 22,000-45,000 records. Building them copied and compared every
caption twice inside the key press (3-8 s), and each save compared the whole
journal again. A ripple already owns the two immutable caption roots it switches
between, so its node keeps those; the records are written out of them by the
resident worker when a save needs the text, or by whoever opens the history.

No Qt here: the worker process imports this module.
"""
from __future__ import annotations

import json
import marshal
import zlib
from collections.abc import Iterator, Sequence

from .studio_revisions import EDIT_JOURNAL_KEY, DeferredJSON, FrozenBlob, FrozenMap, thaw_json

KEY = EDIT_JOURNAL_KEY
# A node with more records than this is held as bytes: one object for the garbage
# collector instead of several per record.
PACK_FROM = 256
# What a ripple changes and its caption roots can reproduce.
ROOT_STATE = ('caption_timeline', 'cue_statuses', 'term_word_overrides')
ROOT_METADATA = ('translations', 'translation_records')


class HistoryJSON:
    """Compatibility snapshot without cloning an entire Python object graph."""
    __slots__ = ('blob',)

    def __init__(self, value):
        self.blob = marshal.dumps(value, 4)

    def unpack(self):
        return marshal.loads(self.blob)

    def __eq__(self, other):
        return isinstance(other, HistoryJSON) and self.blob == other.blob


def history_value(value):
    return value.unpack() if isinstance(value, HistoryJSON) else value


def changes(old, new, path, out):
    """Append the records that turn ``old`` into ``new``."""
    if old == new:
        return
    old, new = history_value(old), history_value(new)
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            if key not in old or key not in new:
                out.append([path + [key], [history_value(old[key])] if key in old else [],
                            [history_value(new[key])] if key in new else []])
            else:
                changes(old[key], new[key], path + [key], out)
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) == len(new):
            for index, (previous, current) in enumerate(zip(old, new)):
                changes(previous, current, path + [index], out)
        else:
            start, tail = 0, 0
            shared = min(len(old), len(new))
            while start < shared and old[start] == new[start]:
                start += 1
            while tail < shared - start and old[-1-tail] == new[-1-tail]:
                tail += 1
            out.append([path, old[start:len(old)-tail], new[start:len(new)-tail], start])
    else:
        out.append([path, [old], [new]])


# What a project file leaves out of a speaker or a sound track while it is not set.
UNSET = {'speakers': {'name_color': '', 'name_font': '', 'name_bold': False}, 'audio_tracks': {'stream_ordinal': -1}}


def saved_rows(name, value):
    """Speakers or sound tracks as a project file writes them; any other field as it is."""
    unset = UNSET.get(name)
    if unset is None:
        return value
    if isinstance(value, list):
        return [saved_rows(name, row) for row in value]
    if isinstance(value, dict) and any(key in value and value[key] == unset[key] for key in unset):
        return {key: part for key, part in value.items() if key not in unset or part != unset[key]}
    return value


def saved_record(record):
    """The same record with its speakers or sound tracks as a file writes them; None if nothing is left of it.

    The journal holds them in full or without what is not set: it depends on the command that made
    the step and on whether the project had been saved. Both say the same."""
    path, old, new, *splice = record
    unset = UNSET.get(path[0]) if path else None
    if unset is None:
        return record
    if len(path) < 3:
        old, new = saved_rows(path[0], old), saved_rows(path[0], new)
    elif len(path) == 3 and path[2] in unset:
        old, new = ([] if side == [unset[path[2]]] else side for side in (old, new))
    return [path, old, new, *splice] if old != new else None


class SavedNodes:
    """The nodes of a graph, each with its records as ``saved_record`` gives them."""
    __slots__ = ('nodes',)

    def __init__(self, nodes):
        self.nodes = nodes

    def __getitem__(self, key):
        node = self.nodes[key]
        return {**node, 'delta': [record for record in map(saved_record, node['delta']) if record is not None]}


class SavedFields(dict):
    """The fields of a project a jump works on, each as ``saved_rows`` gives it, to match the records."""
    __slots__ = ()

    def __setitem__(self, name, value):
        super().__setitem__(name, saved_rows(name, value))


def splices_captions(record):
    """Whether this record puts captions into the list or takes them out."""
    return record[0] == ['cues'] and len(record) == 4 and isinstance(record[3], int)


def named_captions(records, rows):
    """``{caption id: its place}`` for the captions these records go by. ``rows`` are the captions after them.

    A caption that comes back after it was taken out belongs between its neighbours, so these are named too.
    A ripple that is not written out yet is left out: it moves every later caption, and their times tell
    when one stands elsewhere."""
    if isinstance(records, JournalRecords):
        return {}
    places = set()
    if any(map(splices_captions, records)):
        # From the last record back to the first: ``now`` holds where each caption of that time ends up.
        now = list(range(len(rows)))
        for record in reversed(records):
            if splices_captions(record):
                _path, old, new, start = record
                places.update(now[max(start-1, 0):start], now[start+len(new):start+len(new)+1])
                now[start:start+len(new)] = [None] * len(old)
            elif record[0][0] == 'cues' and len(record[0]) > 1:
                places.update(now[record[0][1]:record[0][1]+1])
        places.discard(None)
    else:
        places.update(record[0][1] for record in records if record[0][0] == 'cues' and len(record[0]) > 1)
    found = ((place, rows[place]) for place in sorted(places)) if len(places) <= 64 else (
        (place, row) for place, row in enumerate(rows) if place in places)
    return {row.id: place for place, row in found}


class CaptionChange:
    """The caption half of one ripple: two immutable roots and the small state beside them."""
    __slots__ = ('before', 'after', 'small')

    def __init__(self, before, after, small):
        self.before, self.after, self.small = before, after, small

    def __reduce__(self):
        return CaptionChange, (self.before, self.after, self.small)

    @staticmethod
    def fields(root, small):
        from .studio_project import borrowed_record
        state, metadata = root.field('studio_state'), root.field('generation_metadata')
        return {'cues': [borrowed_record(cue) for cue in root.field('cues')],
                'studio_state': {**small, **{key: state[key] for key in ROOT_STATE if key in state}},
                'generation_metadata': {key: metadata[key] for key in ROOT_METADATA if key in metadata}}

    def records(self):
        old, new = (self.fields(root, small) for root, small in
                    zip((self.before, self.after), marshal.loads(self.small)))
        result = []
        for name, previous in old.items():
            changes(previous, new[name], [name], result)
        return result


def _pack(records, level=0):
    data = marshal.dumps(records, 2)
    return zlib.compress(data, level) if level else data


def _unpack(data):
    # marshal writes a list as '[' (or with its reference flag); zlib starts with 0x78.
    return marshal.loads(zlib.decompress(data) if data[:1] == b'\x78' else data)


class JournalRecords(Sequence):
    """One node's ``delta``. Reads like the list it stands for and keeps none of it."""
    __slots__ = ('parts',)

    def __init__(self, *parts):
        self.parts = parts                      # bytes (packed records) or CaptionChange

    @classmethod
    def of(cls, records, captions=None):
        return cls(*([_pack(records)] if records else []), *([captions] if captions is not None else []))

    def expand(self):
        result = []
        for part in self.parts:
            result.extend(_unpack(part) if isinstance(part, bytes) else part.records())
        return result

    def written(self):
        """The records that are written out: all but the caption half of a ripple."""
        return [record for part in self.parts if isinstance(part, bytes) for record in _unpack(part)]

    @property
    def deferred(self):
        return any(not isinstance(part, bytes) for part in self.parts)

    def settle(self, packed):
        """The same records, written out: the roots are not needed any more."""
        self.parts = (packed,)

    def __len__(self):
        return len(self.expand())

    def __bool__(self):
        return bool(self.parts)

    def __iter__(self):
        return iter(self.expand())

    def __getitem__(self, index):
        return self.expand()[index]

    def preview(self, limit):
        """The first records. A ripple's media comes first: its captions are not written out for a label."""
        for part in self.parts:
            records = _unpack(part) if isinstance(part, bytes) else part.records()
            if records:
                return records[:limit]
        return []

    def __eq__(self, other):
        if self is other:
            return True
        if isinstance(other, (list, JournalRecords)):
            return self.expand() == list(other)
        return NotImplemented

    __hash__ = None

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return JournalRecords, self.parts


def joined(left, right):
    """``left + right`` where either may be packed (the steps of one macro)."""
    if isinstance(left, list) and isinstance(right, list):
        left.extend(right)
        return left
    parts = []
    for records in (left, right):
        if isinstance(records, JournalRecords):
            parts.extend(records.parts)
        elif records:
            parts.append(_pack(records))
    return JournalRecords(*parts)


def last_written(steps, path):
    """What the newest step that names ``path`` left there: ``[value]``, ``[]`` for nothing; None when none does.

    ``steps`` are the ``delta`` of each step, the newest first. Records that never write the last key of
    ``path`` are not unpacked, and of a ripple only its later root is read: it holds every word receipt."""
    word = path[-1].encode()
    for delta in steps:
        for part in reversed(delta.parts if isinstance(delta, JournalRecords) else (delta,)):
            if isinstance(part, CaptionChange):
                part = [[path[:1], [], [part.after.field(path[0])]]]
            elif isinstance(part, bytes):
                data = zlib.decompress(part) if part[:1] == b'\x78' else part
                part = marshal.loads(data) if word in data else ()
            for written, _old, new, *_splice in reversed(part):
                if written == path[:len(written)]:
                    for key in path[len(written):]:
                        new = [new[0][key]] if new and key in new[0] else []
                    return new
    return None


def compact_node(node):
    delta = node.get('delta') if isinstance(node, dict) else None
    if isinstance(delta, list) and len(delta) >= PACK_FROM:
        return {**node, 'delta': JournalRecords.of(delta)}
    return node


def compact_graph(graph):
    """The same graph with every long node packed."""
    if not well_formed(graph):
        return graph
    return {**graph, 'nodes': {key: compact_node(node) for key, node in graph['nodes'].items()}}


def well_formed(graph):
    return isinstance(graph, dict) and isinstance(graph.get('nodes'), dict)


def plain_node(node, keep=False):
    if isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords):
        delta = node['delta']
        records = delta.expand()
        if keep and delta.deferred:
            delta.settle(_pack(records, 1))
        return {**node, 'delta': records}
    return node


def plain_graph(graph, keep=False):
    """The saved form. The very same object when nothing in it is packed.

    ``keep``: a ripple's step is written out once and stays written, as after a save. A project
    that has left the managed path asks for the saved form at every undo, redo and edit; working
    each ripple out again from its two caption roots took about 1.5 s apiece on 10,000 captions
    (2026-12-08)."""
    if not well_formed(graph) or not any(isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords)
                                         for node in graph['nodes'].values()):
        return graph
    return {**graph, 'nodes': {key: plain_node(node, keep) for key, node in graph['nodes'].items()}}


def same_graph(left, right):
    """Nodes are append-only under unique ids; only the head and a star can differ."""
    if left is right:
        return True
    if not (well_formed(left) and well_formed(right)) or left.get('head') != right.get('head'):
        return False
    a, b = left['nodes'], right['nodes']
    return a is b or (a.keys() == b.keys() and all(
        a[key] is b[key] or a[key].get('star') == b[key].get('star') for key in a))


class FrozenNode:
    """What a save holds for one packed node."""
    __slots__ = ('node',)

    def __init__(self, node):
        self.node = node

    def thaw(self):
        return plain_node(self.node)


class JournalFreezer:
    """Frozen form of the graph; a node already frozen keeps its object, so its text is reused."""

    def __init__(self):
        self._nodes = {}

    def freeze(self, graph):
        nodes = {}
        for key, node in graph['nodes'].items():
            previous = self._nodes.get(key)
            if previous is None or previous[0] is not node:
                packed = isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords)
                previous = node, DeferredJSON(FrozenNode(node)) if packed else FrozenBlob.capture(node)
            nodes[key] = previous
        self._nodes = nodes
        rest = {key: FrozenBlob.capture(value) for key, value in graph.items() if key != 'nodes'}
        rest['nodes'] = FrozenMap(tuple(sorted((key, frozen) for key, (_node, frozen) in nodes.items())))
        return FrozenMap(tuple(sorted(rest.items())))


def encode_nodes(request):
    """Resident-worker job: ``(packed records, JSON text)`` of each journal node."""
    from .frozen_json_text import dump, pretty
    pretty_text, nodes = request
    encoder = pretty if pretty_text else dump
    result = []
    for node in nodes:
        delta = node['delta']
        records = delta.expand()
        result.append((_pack(records, 1) if delta.deferred else None, encoder({**node, 'delta': records})))
    return result


# ---------------------------------------------------------------- words in the history (2026-12-10)
# A save or an open looks for the puppet documents the undo history names (puppet/project_io.py).

def _held_nodes(graph):
    """``(node id, node as held)`` of a history, reading no node."""
    if isinstance(graph, FrozenBlob):
        try:
            graph = thaw_json(graph)
        except (ValueError, EOFError, TypeError):
            return ()
    if isinstance(graph, FrozenMap):
        nodes = next((value for key, value in graph.items if key == 'nodes'), None)
        return nodes.items if isinstance(nodes, FrozenMap) else ()
    return graph['nodes'].items() if well_formed(graph) else ()


def _node(held):
    """A held node as ``journal_nodes`` gives it, None when it cannot be read."""
    if isinstance(held, DeferredJSON) and isinstance(held.source, FrozenNode):
        return held.source.node
    if isinstance(held, (FrozenBlob, FrozenMap)):
        try:
            return thaw_json(held)
        except (ValueError, EOFError, TypeError):
            return None
    return held


def journal_nodes(graph) -> Iterator[tuple[str, object]]:
    """``(node id, node)`` of a history: a plain graph, the frozen one ``JournalFreezer.freeze`` gives, a whole
    graph held as a ``FrozenBlob``, or None. A node is a plain dict or a packed one (``delta`` a
    ``JournalRecords``); a node that cannot be read is skipped."""
    for key, held in _held_nodes(graph):
        node = _node(held)
        if node is not None:
            yield key, node


def searchable(node) -> str:
    """One node as JSON text, to look for a word in. Of a ripple's caption half only the small state beside
    the captions is read (``CaptionChange.small``: changed studio_state keys such as nestedSequences); the
    captions themselves never hold a clip's effects, and writing them out takes seconds on a long project.
    A state part that cannot be decoded is skipped."""
    delta = node.get('delta') if isinstance(node, dict) else None
    if isinstance(delta, JournalRecords):
        states = []
        for part in delta.parts:
            if not isinstance(part, bytes):
                try:
                    states.append(marshal.loads(part.small))
                except (AttributeError, TypeError, ValueError, EOFError):
                    continue
        records = JournalRecords(*(part for part in delta.parts if isinstance(part, bytes))).expand()
        node = {**node, 'delta': records, 'ripple_state': states}
    return json.dumps(node, ensure_ascii=False, default=str)


# (node id, word) of nodes whose text lacks the word. Ids are uuid4 hex and a written node never changes
# (only its star), so the answer holds; cleared when full.
_LACKING: set[tuple[str, str]] = set()
_LACKING_MAX = 50_000


def texts_mentioning(graph, word: str) -> list[str]:
    """The ``searchable`` text of each node of ``graph`` (as ``journal_nodes`` reads it) that contains
    ``word``. A node once found without it is not read again, nor thawed."""
    found = []
    for key, held in _held_nodes(graph):
        if (key, word) in _LACKING:
            continue
        node = _node(held)
        if node is None:
            continue
        text = searchable(node)
        if word in text:
            found.append(text)
        else:
            if len(_LACKING) >= _LACKING_MAX:
                _LACKING.clear()
            _LACKING.add((key, word))
    return found
