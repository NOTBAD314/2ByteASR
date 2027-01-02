"""The edit journal's records: small in memory, expanded when somebody reads them.

The saved form is unchanged: ``studio_state['editor_branch_journal_v1']`` holds
``{head, nodes: {id: {parent, time, label, delta, star}}}`` and ``delta`` is a list
of ``[path, old, new(, splice start)]``.

A record knows a caption by its place in the list only. ``captions`` in a node, ``{caption id: its
place after the step}``, names them (2026-12-28): captions are also added and removed outside the
history, and the caption that then stands at a recorded place may hold the same text or style.
A node without a changed caption has no ``captions``, and neither has one of an older version.
``rows`` does the same for clips, tracks and the other lists (``edit_journal_rows``).

A step that removes or splits a caption and moves the later ones used to hold every later caption
twice, whole: 1.8 MB for each cut on 5,000 captions, 64 of the 93 MB of a project with 40 cuts
(2026-12-29). It now says what was taken out and put in, and then the changed fields of the others
(``aligned``), the form a cut that keeps every caption always had: older versions replay it as it is.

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
import sys
import zlib
from collections.abc import Iterator, Sequence
from operator import attrgetter

from .studio_revisions import EDIT_JOURNAL_KEY, DeferredJSON, FrozenBlob, FrozenMap, freeze_json, thaw_json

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
                continue
            previous, current = old[key], new[key]
            if type(previous) is int is type(current):          # a word's times: most of what a cut changes
                if previous != current:
                    out.append([path + [key], [previous], [current]])
            elif previous is not current:
                changes(previous, current, path + [key], out)
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) == len(new):
            if len(path) == 5 and path[4] == INTERVAL and len(old) == 2 and old[0] != new[0] and old[1] != new[1]:
                out.append([path, [old], [new]])
                return
            for index, (previous, current) in enumerate(zip(old, new)):
                if previous is not current:
                    changes(previous, current, path + [index], out)
        else:
            start, tail = 0, 0
            shared = min(len(old), len(new))
            while start < shared and old[start] == new[start]:
                start += 1
            while tail < shared - start and old[-1-tail] == new[-1-tail]:
                tail += 1
            step = (aligned(old, new, _row_id) if path == ['cues'] and len(old)+len(new)-2*(start+tail) >= SPLICE_ROWS else None)
            if step is None:
                out.append([path, old[start:len(old)-tail], new[start:len(new)-tail], start])
                return
            taken, kept = step
            out.extend([path, *rows, at] for at, *rows in taken)
            for index, previous, current in kept:
                changes(previous, current, path + [index], out)
    else:
        out.append([path, [old], [new]])


# Where the words of a caption stood first: ``[start, end]`` in its word receipt. A cut moves both for every later
# caption, and one record for the pair fits exactly where the two fitted (2026-12-29: 27 of the 38 MB of 40 cuts were these).
INTERVAL = 'word_base_interval'
# A splice of this many captions or more is written as what it takes out and puts in.
SPLICE_ROWS = 64


def _row_id(row):
    return row.get('id') if isinstance(row, dict) else None


def aligned(old, new, identity):
    """``([(place, taken out, put in)], [(place after the step, before, after)])`` for two lists of captions.

    The splices come first and in the order of the list, so each stands at its place in what the ones
    before it left. None when the captions that stay changed their order, or two have the same id."""
    before, after = {identity(row) for row in old}, {identity(row) for row in new}
    if len(before) != len(old) or len(after) != len(new) or None in before or None in after:
        return None
    taken, kept, at, place = [], [], 0, 0
    while at < len(old) or place < len(new):
        gone, put = at, place
        while at < len(old) and identity(old[at]) not in after:
            at += 1
        while place < len(new) and identity(new[place]) not in before:
            place += 1
        if at > gone or place > put:
            taken.append((put, old[gone:at], new[put:place]))
        if at == len(old) and place == len(new):
            break
        if at == len(old) or place == len(new) or identity(old[at]) != identity(new[place]):
            return None
        kept.append((place, old[at], new[place]))
        at, place = at+1, place+1
    return taken, kept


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


def caption_changes(before, after, out):
    """``changes`` between the captions of two revisions, without a record of every caption of both.

    Everything before a cut is the same object in both, and what a cut moves differs in its times alone."""
    from dataclasses import fields
    from .studio_revisions import RenderCueDTO, thaw_json
    old, new = list(before.tree), list(after.tree)
    if len(old) != len(new):
        from ..timeline.caption_revision import editable

        def record(row):
            return vars(editable(row))          # made for this one record; a caption holds plain JSON only

        def same(a, b):
            return a is b or a == b or record(a) == record(b)
        start, tail = 0, 0
        shared = min(len(old), len(new))
        while start < shared and same(old[start], new[start]):
            start += 1
        while tail < shared - start and same(old[-1-tail], new[-1-tail]):
            tail += 1
        step = aligned(old, new, attrgetter('id')) if len(old)+len(new)-2*(start+tail) >= SPLICE_ROWS else None
        if step is None:
            out.append([['cues'], [record(row) for row in old[start:len(old)-tail]],
                        [record(row) for row in new[start:len(new)-tail]], start])
            return
        taken, kept = step
        out.extend([['cues'], list(map(record, gone)), list(map(record, put)), at] for at, gone, put in taken)
    else:
        kept = ((index, a, b) for index, (a, b) in enumerate(zip(old, new)))

    def plain(value):
        return list(value) if type(value) is tuple else thaw_json(value)
    names = sorted(field.name for field in fields(RenderCueDTO))
    for index, a, b in kept:
        if a is b:
            continue
        for name in names:
            previous, current = getattr(a, name), getattr(b, name)
            if previous is not current and previous != current:
                changes(plain(previous), plain(current), ['cues', index, name], out)


class CaptionChange:
    """The caption half of one ripple: two immutable roots and the small state beside them."""
    __slots__ = ('before', 'after', 'small')

    def __init__(self, before, after, small):
        self.before, self.after, self.small = before, after, small

    def __reduce__(self):
        return CaptionChange, (self.before, self.after, self.small)

    @staticmethod
    def state(root, small):
        state = root.field('studio_state', history=False)
        return {**small, **{key: state[key] for key in ROOT_STATE if key in state}}

    @staticmethod
    def metadata(root):
        metadata = root.field('generation_metadata')
        return {key: metadata[key] for key in ROOT_METADATA if key in metadata}

    @classmethod
    def fields(cls, root, small):
        from .studio_project import borrowed_record
        return {'cues': [borrowed_record(cue) for cue in root.field('cues')],
                'studio_state': cls.state(root, small), 'generation_metadata': cls.metadata(root)}

    def records(self, kept=None):
        """``kept``: a list that takes the state after one step to the next, whose state before it is."""
        result = []
        before, after = self.before, self.after
        caption_changes(before, after, result)
        old, new = marshal.loads(self.small)
        first = {**old, **kept[0][1]} if kept and kept[0][0] is before else self.state(before, old)
        second = self.state(after, new)
        changes(first, second, ['studio_state'], result)
        if kept is not None:
            kept[:] = [(after, {key: second[key] for key in ROOT_STATE if key in second})]
        if after.parent is not before or after.metadata_patch is not None:
            changes(self.metadata(before), self.metadata(after), ['generation_metadata'], result)
        return result


def _pack(records, level=0):
    data = marshal.dumps(records, 2)
    return zlib.compress(data, level) if level else data


def _unpack(data):
    # marshal writes a list as '[' (or with its reference flag); zlib starts with 0x78.
    data = _part(data)
    if isinstance(data, PackedText):
        return data.records()
    return marshal.loads(zlib.decompress(data) if data[:1] == b'\x78' else data)


class PackedText:
    """JSON text as the project file has it, held compressed and written a piece at a time.

    The records of a long step are kept like this (2026-12-29): undoing, saving and saving again all
    use the same bytes, a twelfth of the text. Before, the window held each step as packed records, its
    text at two bytes a character for saving, and once more in every copy of the project's state."""
    __slots__ = ('data',)
    MARK = b'T'

    def __init__(self, data):
        self.data = data                        # MARK, the length of the UTF-8 text, the zlib stream

    @classmethod
    def of(cls, text, errors=None):
        from ..storage.half_characters import AS_JSON
        written = text.encode('utf-8', errors or AS_JSON)
        return cls(cls.MARK + len(written).to_bytes(8, 'little') + zlib.compress(written, 1))

    def __len__(self):
        return int.from_bytes(self.data[1:9], 'little')

    def __sizeof__(self):
        return object.__sizeof__(self) + sys.getsizeof(self.data)

    def __eq__(self, other):
        return self.data == other.data if isinstance(other, PackedText) else NotImplemented

    __hash__ = None

    def chunks(self, limit=1 << 20):
        """The UTF-8 text in pieces of at most ``limit`` bytes; a piece can end inside a character."""
        stream, rest = zlib.decompressobj(), memoryview(self.data)[9:]
        while rest and not stream.eof:
            yield stream.decompress(rest, limit)
            rest = stream.unconsumed_tail
        yield stream.flush()
        if not stream.eof:
            raise ValueError('编辑历史在内存里不完整')

    def text(self):
        return zlib.decompress(memoryview(self.data)[9:]).decode('utf-8')

    def records(self):
        return json.loads(self.text())

    def __reduce__(self):
        return PackedText, (self.data,)

    def opening(self, limit):
        """The first records of a list, None when they are too long to be read by themselves."""
        read, records, at = json.JSONDecoder().scan_once, [], 1
        head = zlib.decompressobj().decompress(memoryview(self.data)[9:], 1 << 17)
        if len(head) == len(self):
            return json.loads(head)[:limit]
        head = head.decode('utf-8', 'ignore')
        try:
            while len(records) < limit:
                record, at = read(head, at)
                records.append(record)
                if head[at] != ',':
                    return records if head[at] == ']' else None
                at += 1
        except (StopIteration, IndexError, ValueError):
            return None
        return records


def _part(part):
    """Packed text comes from another process as its bytes."""
    return PackedText(part) if isinstance(part, bytes) and part[:1] == PackedText.MARK else part


class JournalRecords(Sequence):
    """One node's ``delta``. Reads like the list it stands for and keeps none of it."""
    __slots__ = ('parts', 'captions')

    def __init__(self, *parts, captions=None):
        self.parts = tuple(map(_part, parts))   # bytes (packed records), PackedText or CaptionChange
        self.captions = captions                # who a ripple's records are about, once it is written out

    @classmethod
    def restored(cls, parts, captions):
        return cls(*parts, captions=captions)

    @classmethod
    def of(cls, records, captions=None):
        return cls(*([_pack(records)] if records else []), *([captions] if captions is not None else []))

    def expand(self, kept=None):
        result, after = [], None
        for part in self.parts:
            if isinstance(part, CaptionChange):
                records, after = part.records() if kept is None else part.records(kept), part.after
            else:
                records = _unpack(part)
                if after is not None and any(record[0][0] == 'cues' for record in records):
                    after = None            # its captions are not the ones after the step any more
            result.extend(records)
        if after is not None:
            self.captions = _moved_captions(result, after)
        return result

    def written(self):
        """The records that are written out: all but the caption half of a ripple."""
        return [record for part in self.parts if not isinstance(part, CaptionChange) for record in _unpack(part)]

    @property
    def deferred(self):
        return any(isinstance(part, CaptionChange) for part in self.parts)

    @property
    def text(self):
        """The records as the project file has them, None when they are not written out like that yet."""
        part = self.parts[0] if len(self.parts) == 1 else None
        return part if isinstance(part, PackedText) else None

    def settle(self, packed, captions=None):
        """The same records, written out: the roots are not needed any more."""
        if isinstance(packed, tuple):
            packed, captions = packed
        if captions:
            self.captions = captions
        self.parts = (_part(packed),)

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
            records = part.opening(limit) if isinstance(part, PackedText) else None
            if records is None:
                records = part.records() if isinstance(part, CaptionChange) else _unpack(part)
            if records:
                return records[:limit]
        return []

    def __eq__(self, other):
        if self is other or isinstance(other, JournalRecords) and self.parts == other.parts:
            return True
        if isinstance(other, (list, JournalRecords)):
            return self.expand() == list(other)
        return NotImplemented

    __hash__ = None

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return JournalRecords.restored, (self.parts, self.captions)


def _moved_captions(records, after):
    """``named_captions`` of a ripple that also took captions out or put some in, else None.

    Its records name each later caption by place only, and a place alone is not trusted once captions
    were added or removed outside the history. A ripple that kept every caption never named them."""
    if any(map(splices_captions, records)) and any(record[0][0] == 'cues' and len(record[0]) > 1 for record in records):
        return named_captions(records, list(after.tree))
    return None


def node_captions(node):
    """The captions a step names, read after its records."""
    moved = getattr(node.get('delta'), 'captions', None)
    return {**moved, **(node.get('captions') or {})} if moved else node.get('captions')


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
            elif isinstance(part, PackedText):
                text = part.text()              # looked through only: a long history has 40 of these, a few MB each
                part = json.loads(text) if path[-1] in text else ()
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
    if isinstance(delta, bytes):                # as the project reader sends it
        return {**node, 'delta': JournalRecords(delta)}
    return node


def packed_node(node):
    """A long node with the text of its records in one ``bytes``: what ``marshal`` can carry to another process.

    A node with half a character in it stays as it is; the Studio takes those out of what it opens."""
    delta = node.get('delta') if isinstance(node, dict) else None
    if isinstance(delta, list) and len(delta) >= PACK_FROM:
        from .frozen_json_text import dump
        try:
            return {**node, 'delta': PackedText.of(dump(delta), errors='strict').data}
        except UnicodeEncodeError:
            pass
    return node


def packed(graph):
    """Whether a history has packed nodes: no longer the plain data of the project file."""
    return well_formed(graph) and any(isinstance(node, dict) and isinstance(node.get('delta'), (JournalRecords, bytes))
                                      for node in graph['nodes'].values())


def _copy(value):
    from .project_snapshot import copy_json_value
    return copy_json_value(value)


def _own(node, delta, copy=_copy):
    """``node`` with these records, and nothing else that another holder of the node could change."""
    return {**copy({**node, 'delta': None}), 'delta': delta}


def stored_graph(graph, copy=_copy):
    """The history with its long nodes packed, for keeping: nobody who has the given one can change it."""
    nodes = {}
    for key, node in graph['nodes'].items():
        node = compact_node(node)
        delta = node.get('delta') if isinstance(node, dict) else None
        nodes[key] = _own(node, delta, copy) if isinstance(delta, JournalRecords) else copy(node)
    return {**copy({key: value for key, value in graph.items() if key != 'nodes'}), 'nodes': nodes}


def written_graph(graph):
    """The saved form for a caller who may keep and change it, however the given one is held."""
    nodes = {}
    for key, node in stored_graph(graph)['nodes'].items():
        nodes[key] = plain_node(node)
    return {**_copy({key: value for key, value in graph.items() if key != 'nodes'}), 'nodes': nodes}


def held_graph(frozen):
    """The history of a saved state (``JournalFreezer.freeze``) with its long nodes still packed, or None."""
    if not isinstance(frozen, FrozenMap):
        return None
    graph = {key: thaw_json(value) for key, value in frozen.items if key != 'nodes'}
    nodes = dict(frozen.items).get('nodes')
    if not isinstance(nodes, FrozenMap):
        return None
    return stored_graph({**graph, 'nodes': {key: _node(held, strict=True) for key, held in nodes.items}})


def compact_graph(graph):
    """The same graph with every long node packed."""
    if not well_formed(graph):
        return graph
    return {**graph, 'nodes': {key: compact_node(node) for key, node in graph['nodes'].items()}}


def well_formed(graph):
    return isinstance(graph, dict) and isinstance(graph.get('nodes'), dict)


def plain_node(node, keep=False):
    node = compact_node(node) if isinstance(node, dict) and isinstance(node.get('delta'), bytes) else node
    if isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords):
        delta = node['delta']
        records = delta.expand()
        if keep and delta.deferred:
            delta.settle(_pack(records, 1))
        return _written(node, records)
    return node


def _written(node, records):
    """``node`` as it is saved, with these records of it written out."""
    captions = node_captions(node)
    return {**node, 'delta': records, **({'captions': captions} if captions else {})}


def _around_the_records(node):
    """The compact text of ``node`` before and after its records."""
    from .frozen_json_text import dump
    node = _written(node, None)
    before = dump({key: value for key, value in node.items() if key < 'delta'})
    after = dump({key: value for key, value in node.items() if key > 'delta'})
    return (before[:-1] + (',' if before != '{}' else '') + '"delta":',
            ',' + after[1:] if after != '{}' else '}')


def plain_graph(graph, keep=False):
    """The saved form. The very same object when nothing in it is packed.

    ``keep``: a ripple's step is written out once and stays written, as after a save. A project
    that has left the managed path asks for the saved form at every undo, redo and edit; working
    each ripple out again from its two caption roots took about 1.5 s apiece on 10,000 captions
    (2026-12-08)."""
    if not packed(graph):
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

    def pieces(self):
        """The node's text in compact form. Its records come as one ``PackedText``, shared with the node."""
        from .frozen_json_text import dump
        delta = self.node['delta']
        if delta.text is None:
            delta.settle(pack_records([delta])[0])
        before, after = _around_the_records(self.node)
        return [before, delta.text if delta.text is not None else dump(delta.expand()), after]


def _frozen(value):
    """As bytes; what they cannot hold (a translated name is not a plain ``str``) as any other saved value."""
    try:
        return FrozenBlob.capture(value)
    except (TypeError, ValueError):
        return freeze_json(value)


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
                previous = node, DeferredJSON(FrozenNode(node)) if packed else _frozen(node)
            nodes[key] = previous
        self._nodes = nodes
        rest = {key: _frozen(value) for key, value in graph.items() if key != 'nodes'}
        rest['nodes'] = FrozenMap(tuple(sorted((key, frozen) for key, (_node, frozen) in nodes.items())))
        return FrozenMap(tuple(sorted(rest.items())))


def encode_nodes(request):
    """Resident-worker job: ``(packed records, JSON text)`` of each journal node."""
    from .frozen_json_text import dump, pretty
    pretty_text, nodes = request
    encoder = pretty if pretty_text else dump
    result = [None]*len(nodes)
    # The oldest step first: each caption state is made from the one before it.
    for place in sorted(range(len(nodes)), key=lambda place: _edits_before(nodes[place]['delta'])):
        node = nodes[place]
        delta = node['delta']
        records = delta.expand()
        result[place] = (_pack(records, 1), delta.captions) if delta.deferred else None, encoder(_written(node, records))
    return result


def pack_records(deltas):
    """Resident-worker job: ``(text of the records, captions they name)`` of each step, for ``settle``."""
    from .frozen_json_text import dump
    result, kept = [None]*len(deltas), []
    for place in sorted(range(len(deltas)), key=lambda place: _edits_before(deltas[place])):
        delta = deltas[place]
        records = delta.expand(kept)
        text = dump(records)
        result[place] = PackedText.of(text).data if _reads_back(records) else _pack(records, 1), delta.captions
    return result


def _reads_back(records):
    """Whether JSON gives exactly these records back. A tuple or a number as a key would become something
    else, and a step only fits the values it recorded. Parsing the text to compare took as long as making it."""
    simple = {str, int, bool, type(None)}
    stack = [records]
    while stack:
        value = stack.pop()
        kind = type(value)
        if kind is list:
            stack += [item for item in value if type(item) not in simple]
        elif kind is dict:
            if set(map(type, value)) - {str}:
                return False
            stack += [item for item in value.values() if type(item) not in simple]
        elif kind is float:
            if value != value:
                return False
        elif kind not in simple:
            return False
    return True


def _edits_before(delta):
    """How many edits lie between the opened document and this step."""
    count = 0
    for part in delta.parts:
        root = part.after if isinstance(part, CaptionChange) else None
        while root is not None:
            count, root = count+1, root.parent
    return count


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


def _node(held, strict=False):
    """A held node as ``journal_nodes`` gives it, None when it cannot be read (an error when ``strict``)."""
    if isinstance(held, DeferredJSON) and isinstance(held.source, FrozenNode):
        return held.source.node
    if isinstance(held, (FrozenBlob, FrozenMap)):
        try:
            return thaw_json(held)
        except (ValueError, EOFError, TypeError):
            if strict:
                raise
            return None
    return compact_node(held)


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
        if delta.text is not None:
            before, after = _around_the_records(node)
            return before + delta.text.text() + after
        states = []
        for part in delta.parts:
            if isinstance(part, CaptionChange):
                try:
                    states.append(marshal.loads(part.small))
                except (AttributeError, TypeError, ValueError, EOFError):
                    continue
        records = JournalRecords(*(part for part in delta.parts if not isinstance(part, CaptionChange))).expand()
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
