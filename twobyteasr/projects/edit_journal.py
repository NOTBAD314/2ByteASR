"""The edit journal's records: small in memory, expanded when somebody reads them.

``studio_state['editor_branch_journal_v1']`` holds ``{head, nodes: {id: {parent, time,
label, delta, star}}}`` and ``delta`` is a list of ``[path, old, new(, splice start)]``.
Since 2026-12-23 a long step is saved in the short form of ``compact_history``: one record
that gives back the very same list.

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
from threading import RLock
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .compact_history import Library, PackedStep, complete, is_packed, pack, reader
from .studio_revisions import EDIT_JOURNAL_KEY, DeferredJSON, FrozenBlob, FrozenMap, thaw_json
from .recognition_evidence_store import EvidenceRef

KEY = EDIT_JOURNAL_KEY
# A node with more records than this is held as bytes: one object for the garbage
# collector instead of several per record.
PACK_FROM = 256
# A step whose text is shorter than this is saved as plain records.
SHORT = 4096
DEFERRED_SIZE = 2_000_000       # what a step still standing for its caption roots counts as, in a batch
# What a ripple changes and its caption roots can reproduce.
ROOT_STATE = ('caption_timeline', 'cue_statuses', 'term_word_overrides')
ROOT_METADATA = ('translations', 'translation_records')


class HistoryJSON:
    """Compatibility snapshot without cloning an entire Python object graph."""
    __slots__ = ('blob',)

    def __init__(self, value):
        self.blob = value if isinstance(value, EvidenceRef) else marshal.dumps(value, 4)

    def unpack(self):
        return self.blob.thaw() if isinstance(self.blob, EvidenceRef) else marshal.loads(self.blob)

    def __eq__(self, other):
        return isinstance(other, HistoryJSON) and self.blob == other.blob


def history_value(value):
    return value.unpack() if isinstance(value, HistoryJSON) else value


def same_cue_order(old, new):
    """An equal-length permutation is still a splice. A rank and a spelling
    cannot identify a copied caption when opening a saved history branch.
    """
    def identity(cue):
        return cue.get('id') if isinstance(cue, dict) else cue.id

    return len(old) == len(new) and all(a is b or identity(a) == identity(b) for a, b in zip(old, new))


def changes(old, new, path, out):
    """Append the records that turn ``old`` into ``new``."""
    if old == new:
        return
    if isinstance(old, HistoryJSON) or isinstance(new, HistoryJSON):
        old, new = history_value(old), history_value(new)
        if old == new:
            return
    if isinstance(old, dict) and isinstance(new, dict):
        # A request takes ownership of the whole context. Checkout from a branch
        # predating the first observation must also restore the unchanged fields.
        owned = (path[:3] == ['generation_metadata', 'translation_records', 'records']
                 and old.get('source_context_basis') == 'first_observed_project_revision'
                 and (old.get('text') != new.get('text') or
                      ('source_neighbours' in new and new.get('source_context_basis') != old.get('source_context_basis'))))
        for key in sorted(old.keys() | new.keys()):
            if key not in old or key not in new:
                out.append([path + [key], [history_value(old[key])] if key in old else [],
                            [history_value(new[key])] if key in new else []])
            elif owned and key in ('source_context_identity', 'source_context_cues', 'source_context_basis', 'source_neighbours') and old[key] == new[key]:
                out.append([path + [key], [old[key]], [new[key]]])
            else:
                changes(old[key], new[key], path + [key], out)
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) == len(new) and (path != ['cues'] or same_cue_order(old, new)):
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
        state, metadata = root.field('studio_state', history=False), root.field('generation_metadata', inline_only=True)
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


def _own_types(value):
    """The same JSON value without subclasses: words out of ``tr()`` are a ``str`` that marshal refuses."""
    if isinstance(value, dict):
        return {_own_types(key): _own_types(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(map(_own_types, value)) if type(value) in (list, tuple) else list(map(_own_types, value))
    return str(value) if isinstance(value, str) else value


def _pack(records, level=0):
    try:
        data = marshal.dumps(records, 2)
    except ValueError:
        data = marshal.dumps(_own_types(records), 2)
    return zlib.compress(data, level) if level else data


def _unpack(data):
    # marshal writes a list as '[' (or with its reference flag); zlib starts with 0x78.
    return marshal.loads(zlib.decompress(data) if data[:1] == b'\x78' else data)


def _records(part):
    return _unpack(part) if isinstance(part, bytes) else part.records()


@dataclass(frozen=True, slots=True)
class JsonDelta:
    """One JSON array validated and detached by the document reader."""
    data: bytes

    def records(self):
        return json.loads(self.data)

    def preview(self, limit):
        # Opening the history drawer asks every node for its first record.
        # Decode a bounded prefix for labels and descriptions, falling back
        # to the ordinary reader for a single very large record.
        if limit <= 0:
            return []
        import codecs
        text, _ = codecs.utf_8_decode(self.data[:32768], 'strict', False)
        decoder = json.JSONDecoder()
        result = []
        pos = 1
        try:
            while len(result) < limit:
                while pos < len(text) and text[pos].isspace():
                    pos += 1
                if pos < len(text) and text[pos] == ']':
                    return result
                record, pos = decoder.raw_decode(text, pos)
                # Each edit is a complete array, never a partial scalar.
                if not isinstance(record, list):
                    break
                result.append(record)
                if len(result) == limit:
                    return result
                while pos < len(text) and text[pos].isspace():
                    pos += 1
                if pos >= len(text) or text[pos] != ',':
                    break
                pos += 1
        except ValueError:
            pass
        return self.records()[:limit]


class JournalRecords(Sequence):
    """One node's ``delta``. Reads like the list it stands for and keeps none of it."""
    __slots__ = ('_blocks', '_length', 'tried', '__weakref__')
    _proof_guard = RLock()

    def __init__(self, *parts):
        self.parts = parts                      # packed bytes, JsonDelta, PackedStep or CaptionChange
        self._length = None
        self.tried = False                      # history_compaction found no shorter form

    @property
    def parts(self):
        return self._blocks[0]

    @parts.setter
    def parts(self, value):
        self._blocks = value, None

    @staticmethod
    def _immutable(parts):
        """An immutable view of a disk step, without unpacking a single record."""
        blocks = []
        for part in parts:
            if isinstance(part, bytes):
                blocks.append((b'marshal', part))
            elif isinstance(part, JsonDelta):
                blocks.append((b'json', part.data))
            elif isinstance(part, PackedStep):
                blocks.append((b'packed', str(part.count).encode(), part.data,
                               part.own.name.encode() if part.own is not None else b'',
                               part.own.data if part.own is not None else b'',
                               *(chunk for shape in part.sources for chunk in (shape.name.encode(), shape.data))))
            else:
                raise ValueError('历史尚未写入不可变数据块')
        return tuple(blocks)

    def import_proof(self):
        """Bind imported bytes once. Only verified lossless compaction may transfer the proof."""
        with self._proof_guard:
            return self._proof()

    def _proof(self):
        from hashlib import sha256
        selected = self._blocks
        parts, seal = selected
        blocks = self._immutable(parts)
        if seal is not None and seal[0] == blocks:
            return seal[1]
        digest = sha256()
        for block in blocks:
            digest.update(len(block).to_bytes(8, 'little'))
            for data in block:
                if type(data) is not bytes:
                    raise ValueError('历史记录包含可变数据块')
                digest.update(len(data).to_bytes(8, 'little'))
                digest.update(data)
        result = digest.digest()
        if self._blocks is selected:
            self._blocks = parts, (blocks, result)
        return result

    @classmethod
    def of(cls, records, captions=None):
        return cls(*([_pack(records)] if records else []), *([captions] if captions is not None else []))

    def expand(self):
        result = []
        for part in self.parts:
            result.extend(_records(part))
        self._length = len(result)
        return result

    def written(self):
        """The records that are written out: all but the caption half of a ripple."""
        return [record for part in self.parts if isinstance(part, bytes) for record in _unpack(part)]

    @property
    def deferred(self):
        return any(not isinstance(part, _WRITTEN) for part in self.parts)

    @property
    def short(self):
        """The one part of a step held in its short form, else None."""
        parts = self.parts
        return parts[0] if len(parts) == 1 and isinstance(parts[0], PackedStep) else None

    def settle(self, packed, *, checked_parts=None):
        """The same records, written out: the roots are not needed any more."""
        with self._proof_guard:
            original, seal = self._blocks
            if self.short is not None or checked_parts is not None and checked_parts is not original:
                return  # another writer settled it while the encoder was working
            transferred = None
            if (seal is not None and checked_parts is original
                    and self._immutable(checked_parts) == seal[0]):
                transferred = self._immutable((packed,)), seal[1]
            # The save worker must never observe new bytes with the old seal.
            self._blocks = (packed,), transferred

    def __len__(self):
        # list(delta) obtains an iterator followed by a length hint. Expanding
        # again for that hint doubled replay work and peak allocation.
        if self._length is None:
            short = self.short
            self._length = short.count if short is not None else len(self.expand())
        return self._length

    def __bool__(self):
        return bool(self.parts)

    def __iter__(self):
        return iter(self.expand())

    def __getitem__(self, index):
        return self.expand()[index]

    def preview(self, limit):
        """The first records. A ripple's media comes first: its captions are not written out for a label."""
        for part in self.parts:
            if isinstance(part, (JsonDelta, PackedStep)):
                records = part.preview(limit)
            else:
                records = _records(part)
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


_WRITTEN = (bytes, JsonDelta, PackedStep)      # parts that need no caption root to say what they hold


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
            elif isinstance(part, (PackedStep, JsonDelta)):
                part = list(part.records())
            for written, _old, new, *_splice in reversed(part):
                if written == path[:len(written)]:
                    for key in path[len(written):]:
                        new = [new[0][key]] if new and key in new[0] else []
                    return new
    return None


def compact_node(node):
    delta = node.get('delta') if isinstance(node, dict) else None
    if isinstance(delta, list) and delta and not is_packed(delta):
        # A few records can still be long: a list whose length changed holds every later item.
        data = _pack(delta)
        if len(delta) >= PACK_FROM or len(data) >= 2 * SHORT:
            return {**node, 'delta': JournalRecords(data)}
    return node


def compact_graph(graph):
    """The same graph with every long node packed, and the short form of saved steps readable."""
    if not well_formed(graph):
        return graph
    graph = readable(graph)
    return {**graph, 'nodes': {key: compact_node(node) for key, node in graph['nodes'].items()}}


def _saved_short(delta):
    """The ``delta`` list of a step saved in its short form, or None."""
    if is_packed(delta):
        return delta
    if isinstance(delta, JournalRecords) and len(delta.parts) == 1 and isinstance(delta.parts[0], JsonDelta):
        data = delta.parts[0].data
        if b'"@packed"' in data[:64]:
            found = json.loads(data)
            return found if is_packed(found) else None
    return None


def readable(graph):
    """The graph with its saved short steps as :class:`JournalRecords`; itself when it has none waiting."""
    if not well_formed(graph):
        return graph
    waiting = {}
    for key, node in graph['nodes'].items():
        saved = _saved_short(node.get('delta')) if isinstance(node, dict) else None
        if saved is not None:
            waiting[key] = saved
    if not waiting:
        return graph
    read = reader(shapes_of(graph['nodes'].values()))
    for saved in waiting.values():
        try:
            read.collect(saved)
        except ValueError:
            pass        # the steps that need its shapes stay unread too
    found = {}
    for key, saved in waiting.items():
        try:
            found[key] = {**graph['nodes'][key], 'delta': JournalRecords(read(saved))}
        except ValueError:
            pass        # This one step cannot be walked over. It stays as it was saved, and so does the project.
    return {**graph, 'nodes': {key: found.get(key, node) for key, node in graph['nodes'].items()}}


def shapes_of(nodes):
    """The shapes the steps among ``nodes`` brought along."""
    found = []
    for node in nodes:
        delta = node.get('delta') if isinstance(node, dict) else None
        short = delta.short if isinstance(delta, JournalRecords) else None
        if short is not None and short.own is not None:
            found.append(short.own)
    return found


def shorten(delta, library):
    """``(part, saved list)`` of a step: its short form where that is shorter, else what it says.

    ``part`` is what the step should hold from now on (None: as it is)."""
    short = delta.short if isinstance(delta, JournalRecords) else None
    if short is not None:
        return short, [short.record()]
    records = delta.expand() if isinstance(delta, JournalRecords) else delta
    data = _pack(records)
    if len(data) >= SHORT:
        step = pack(records, library)
        # A character of the short form is one byte of text; marshal is at least as long as JSON here.
        if step is not None and step.size * 5 // 4 < len(data) * 2 // 3:
            library.add(step.own)
            return step, [step.record()]
    if isinstance(delta, JournalRecords) and delta.deferred:
        return zlib.compress(data, 1), records
    return None, records


def saved_graph(graph):
    """The graph as JSON holds it. Each long step is put in its short form once and stays so."""
    graph = compact_graph(graph)                # a document read as plain JSON holds plain lists
    if not packed(graph):
        return graph
    library = Library(shapes_of(graph['nodes'].values()))
    held, saved = {}, {}
    for key, node in graph['nodes'].items():
        delta = node.get('delta') if isinstance(node, dict) else None
        if isinstance(delta, JournalRecords):
            held_parts = delta.parts
            part, saved[key] = shorten(delta, library)
            if part is not None:
                delta.settle(part, checked_parts=held_parts)
            held[key] = (part,)
    for key, (part,) in complete(held).items():
        if part is not held[key][0]:
            saved[key] = [part.record()]
    return {**graph, 'nodes': {key: {**node, 'delta': saved[key]} if key in saved else node
                               for key, node in graph['nodes'].items()}}


def outline(graph):
    """What tells one history from another without reading a step: its nodes never change."""
    if isinstance(graph, (FrozenBlob, FrozenMap)):
        fields = dict(graph.items) if isinstance(graph, FrozenMap) else thaw_json(graph)
        head = fields.get('head')
        head = thaw_json(head) if isinstance(head, (FrozenBlob, FrozenMap)) else head
    else:
        head = graph.get('head') if isinstance(graph, dict) else None
    def star(held):
        if isinstance(held, DeferredJSON):
            held = held.source.head()
        elif isinstance(held, (FrozenBlob, FrozenMap)):
            held = thaw_json(held)
        return bool(held.get('star')) if isinstance(held, dict) else None
    return {'head': head, 'nodes': {key: star(held) for key, held in _held_nodes(graph)}}


def note_step(project, records, label='打开时自动整理'):
    """One more step for what the program itself changes when it opens a project that has a history.

    Without it the steps before no longer fit the document, and no jump gets past the opening."""
    graph = project.studio_state.get(KEY)
    if not records or not well_formed(graph) or not graph['nodes']:
        return False
    from datetime import datetime, timezone
    from uuid import uuid4
    step = uuid4().hex
    node = dict(parent=graph['head'], time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                label=label, delta=records, star=False)
    project.studio_state[KEY] = {**graph, 'nodes': {**graph['nodes'], step: compact_node(node)}, 'head': step}
    return True


def well_formed(graph):
    return isinstance(graph, dict) and isinstance(graph.get('nodes'), dict)


def plain_node(node, keep=False):
    if isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords):
        delta = node['delta']
        try:
            records = delta.expand()
        except ValueError:
            if delta.short is None:
                raise
            return {**node, 'delta': [delta.short.record()]}    # damaged: as it was saved, never in the way of the project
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


def packed(graph):
    """Whether the graph holds nodes only this module writes out as JSON."""
    return well_formed(graph) and any(isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords)
                                      for node in graph['nodes'].values())


def live_graph(blob):
    """The graph of a document's frozen journal, still packed. No step is written out for it."""
    if isinstance(blob, bytes):
        return compact_graph(marshal.loads(blob))
    fields = dict(blob.items) if isinstance(blob, FrozenMap) else {}
    if not isinstance(fields.get('nodes'), FrozenMap):
        return compact_graph(thaw_json(blob))

    def node(held):
        source = held.source if isinstance(held, DeferredJSON) else None
        if isinstance(source, FrozenNode):
            return source.node
        if isinstance(source, JsonNode):
            return {**marshal.loads(source.header), 'delta': source.holder}
        return compact_node(thaw_json(held))
    return readable({**{key: thaw_json(item) for key, item in blob.items if key != 'nodes'},
                     'nodes': {key: node(held) for key, held in fields['nodes'].items}})


def set_aside(state):
    """``(state without its history, history)`` where the history is packed, else ``(state, None)``.

    2026-12-23: a document that left the managed path carried its history as plain
    records. Leaving it wrote every ripple out on the GUI thread (11 s for 20 of them)
    and each later edit copied all of them again. The history stays packed there too:
    its nodes never change, so a detached copy of the settings shares them."""
    if type(state) is dict and packed(state.get(KEY)):
        return {key: value for key, value in state.items() if key != KEY}, state[KEY]
    return state, None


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

    def head(self):
        return self.node

    @property
    def parts(self):
        return self.node['delta'].parts

    @property
    def holder(self):
        return self.node['delta']

    def saved_text(self, encoder, parts, verbatim=False):
        return encoder({**self.node, 'delta': _saved_parts(parts)})


def _saved_parts(parts):
    if len(parts) == 1 and isinstance(parts[0], PackedStep):
        return [parts[0].record()]
    return JournalRecords(*parts).expand()


@dataclass(frozen=True, slots=True)
class JsonNode:
    """Pin a node independently of the mutable graph and its star/head.

    Only the reader can supply a pre-validated array. Its bytes never go
    through marshal, even on a compatibility read. The header is local.
    ``holder`` is the live step: once that is put in its short form, nothing keeps the bytes.
    """
    header: bytes
    holder: JournalRecords

    def head(self):
        return marshal.loads(self.header)

    @property
    def parts(self):
        return self.holder.parts

    def thaw(self):
        return {**marshal.loads(self.header), 'delta': self.holder.expand()}

    def compact_text(self):
        return ''.join(item.decode('utf-8') if isinstance(item, bytes) else item
                       for item in self.compact_parts())

    def compact_parts(self, parts=None):
        """Keep the reader-validated UTF-8 array intact, even for a new header."""
        from .frozen_json_text import dump
        parts = self.parts if parts is None else parts
        if len(parts) != 1 or not isinstance(parts[0], JsonDelta):
            yield self.saved_text(dump, parts)
            return
        node = marshal.loads(self.header)
        node['delta'] = None
        yield '{'
        for i, key in enumerate(sorted(node)):
            yield (',' if i else '') + dump(key) + ':'
            yield parts[0].data if key == 'delta' else dump(node[key])
        yield '}'

    def saved_text(self, encoder, parts, verbatim=False):
        node = marshal.loads(self.header)
        if verbatim and len(parts) == 1 and isinstance(parts[0], JsonDelta):
            from .frozen_json_text import dump
            node['delta'] = None
            return '{' + ','.join(
                dump(k) + ':' + (parts[0].data.decode('utf-8') if k == 'delta' else dump(node[k]))
                for k in sorted(node)) + '}'
        return encoder({**node, 'delta': _saved_parts(parts)})


class JournalFreezer:
    """Frozen form of the graph; a node already frozen keeps its object, so its text is reused."""

    def __init__(self):
        self._nodes = {}

    def freeze(self, graph):
        nodes = {}
        for key, node in graph['nodes'].items():
            previous = self._nodes.get(key)
            if previous is None or previous[0] is not node:
                delta = node.get('delta') if isinstance(node, dict) else None
                if not isinstance(delta, JournalRecords):
                    frozen = FrozenBlob.capture(node)
                elif len(delta.parts) == 1 and isinstance(delta.parts[0], JsonDelta):
                    header = marshal.dumps({k: v for k, v in node.items() if k != 'delta'}, 2)
                    frozen = DeferredJSON(JsonNode(header, delta))
                else:
                    frozen = DeferredJSON(FrozenNode(node))
                previous = node, frozen
            nodes[key] = previous
        self._nodes = nodes
        rest = {key: FrozenBlob.capture(value) for key, value in graph.items() if key != 'nodes'}
        rest['nodes'] = FrozenMap(tuple(sorted((key, frozen) for key, (_node, frozen) in nodes.items())))
        return FrozenMap(tuple(sorted(rest.items())))


def freezer_of(holder):
    """One freezer per open document: a node keeps its frozen object, and with it the text a
    save wrote for it, when the captions leave the managed path and come back."""
    found = vars(holder).get('_journal_freezer')
    if found is None:
        found = vars(holder)['_journal_freezer'] = JournalFreezer()
    return found


def encode_nodes(request):
    """Resident-worker job: ``(what the step holds from now on or None, JSON text)`` of each journal node.

    ``shapes``: those the project's other steps brought along already."""
    from .frozen_json_text import dump, pretty
    pretty_text, nodes, shapes = request
    encoder = pretty if pretty_text else dump
    library = Library(shapes)
    result = []
    for node in nodes:
        if isinstance(node, JsonNode):
            node = {**node.head(), 'delta': node.holder}
        part, saved = shorten(node['delta'], library)
        result.append((part, encoder({**node, 'delta': saved})))
    return result


def long_steps(graph):
    """The steps still held as they were read, written out or left for later, oldest first."""
    if not well_formed(graph):
        return []
    found = []
    for node in graph['nodes'].values():
        delta = node.get('delta') if isinstance(node, dict) else None
        if (isinstance(delta, JournalRecords) and delta.short is None and not delta.tried
                and (delta.deferred or sum(map(_part_size, delta.parts)) >= SHORT)):
            found.append((str(node.get('time') or ''), delta))
    return [delta for _time, delta in sorted(found, key=lambda row: row[0])]


def _part_size(part):
    if isinstance(part, bytes):
        return len(part)
    return len(part.data) if isinstance(part, _WRITTEN) else DEFERRED_SIZE


def shorten_steps(request):
    """Worker job of ``history_compaction``: what each step should hold from now on, None: as it is."""
    steps, shapes = request
    library = Library(shapes)
    result = []
    for parts in steps:
        part, _saved = shorten(JournalRecords(*parts), library)
        result.append(part)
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
    if isinstance(held, DeferredJSON) and isinstance(held.source, JsonNode):
        return held.thaw()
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


def summary(change):
    if not isinstance(change,(tuple,list)) or len(change)<3:
        return "无法显示该历史记录"
    path, old, new, *_ = change
    if not isinstance(path,(tuple,list)) or not all(isinstance(v,(tuple,list)) for v in (old,new)):
        return "无法显示该历史记录"
    def brief(values):
        if not values:
            return '∅'
        value = values[0]
        if isinstance(value, dict):
            return str(value.get('text') or value.get('label') or value.get('id') or f'{len(value)} 字段')[:55]
        return str(value)[:55]
    return f'{".".join(map(str, path))}: {brief(old)} → {brief(new)}'


def describe_array(request):
    """Pure worker operation. No document instances, Qt bindings or untrusted marshal."""
    data, caption, query = request
    if type(data) is tuple:
        records = JournalRecords(*data)
        changes = records.expand() if query else records.preview(60)
    else:
        array = JsonDelta(data)
        changes = array.records() if query else array.preview(60)
    descriptions = map(summary, changes)
    if not query:
        return "\n".join(descriptions)[:600]
    # Preserve substring matching across the line separators as well.
    tail = caption.casefold()
    for line in descriptions:
        combined = tail + line.casefold()
        if query in combined:
            return True
        tail = (combined+"\n")[-len(query):]
    return False


def searchable(node) -> str:
    """One node as JSON text, to look for a word in. Of a ripple's caption half only the small state beside
    the captions is read (``CaptionChange.small``: changed studio_state keys such as nestedSequences); the
    captions themselves never hold a clip's effects, and writing them out takes seconds on a long project.
    A state part that cannot be decoded is skipped."""
    delta = node.get('delta') if isinstance(node, dict) else None
    if isinstance(delta, JournalRecords):
        states = []
        for part in delta.parts:
            if not isinstance(part, _WRITTEN):
                try:
                    states.append(marshal.loads(part.small))
                except (AttributeError, TypeError, ValueError, EOFError):
                    continue
        records = JournalRecords(*(part for part in delta.parts if isinstance(part, _WRITTEN))).expand()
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
        delta = node.get('delta') if isinstance(node, dict) else None
        short = delta.short if isinstance(delta, JournalRecords) else None
        text = '' if short is not None and not short.mentions(word) else searchable(node)
        if word in text:
            found.append(text)
        else:
            if len(_LACKING) >= _LACKING_MAX:
                _LACKING.clear()
            _LACKING.add((key, word))
    return found
