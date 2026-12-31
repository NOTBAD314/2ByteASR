"""Check a frozen save/export revision against one Rust persistence receipt."""
from dataclasses import fields
from hashlib import sha256
from itertools import islice
from operator import attrgetter, is_
from weakref import ref

import orjson

from . import project_fields
from .document_read import field_map, thawed_fields
from .recognition_evidence_store import EvidenceRef
from .window_first import breathe
from .studio_revisions import (EDIT_JOURNAL_KEY, DeferredJSON, FrozenBlob, FrozenMap, RenderCueDTO,
                               thaw_json)


def _ordered_bytes(value):
    try:
        return orjson.dumps(value, option=orjson.OPT_SORT_KEYS)
    except TypeError as exc:
        if "Integer exceeds 64-bit range" not in str(exc):
            raise
    from .unified_document import _writer_number
    return orjson.dumps(_writer_number(value), option=orjson.OPT_SORT_KEYS)


def _digest(value):
    raw = _ordered_bytes(value)
    # orjson encodes non-finite numbers as null. They must never pass a
    # receipt for a genuine JSON null.
    if b'null' in raw and orjson.loads(raw) != value:
        raise ValueError('工程包含无效 JSON 数值')
    return sha256(raw).hexdigest()


def _pieces(value, depth=3, batch=64):
    """The text of ``_digest``, in pieces of some milliseconds at most."""
    def dumped(part):
        breathe()
        raw = _ordered_bytes(part)
        if b'null' in raw and orjson.loads(raw) != part:
            raise ValueError('工程包含无效 JSON 数值')
        return raw

    large = lambda item: depth and isinstance(item, (dict, list)) and len(item) > batch
    if not depth or not isinstance(value, (dict, list)) or not large(value) and not any(
            map(large, value.values() if isinstance(value, dict) else value)):
        yield dumped(value)
        return
    named = isinstance(value, dict)
    comma, held = b'', {} if named else []
    yield b'{' if named else b'['
    for item in sorted(value) if named else value:
        if named and not isinstance(item, str):
            raise TypeError('Dict key must be str')
        child = value[item] if named else item
        whole = large(child)
        if not whole:
            if named:
                held[item] = child
            else:
                held.append(child)
        if held and (whole or len(held) >= batch):
            yield comma + dumped(held)[1:-1]
            comma, held = b',', {} if named else []
        if whole:
            yield comma + (orjson.dumps(item) + b':' if named else b'')
            yield from _pieces(child, depth - 1, batch)
            comma = b','
    if held:
        yield comma + dumped(held)[1:-1]
    yield b'}' if named else b']'


def _digest_in_steps(value):
    """``_digest`` of something large, letting the window run in between."""
    result = sha256()
    for piece in _pieces(value):
        result.update(piece)
    return result.hexdigest()


def said_of_captions(timeline):
    """The receipts without the notes of a move, as the writer counts them. A caption moved and put back means the same."""
    if not isinstance(timeline, dict) or not isinstance(timeline.get('instances'), dict):
        return timeline
    return {**timeline, 'instances': {
        key: {name: value for name, value in row.items() if name != 'display_interval'
              and not (name == 'word_clock_offset_ms' and value == 0)} if isinstance(row, dict) else row
        for key, row in timeline['instances'].items()}}


def _reject(key):
    raise RuntimeError(f'{key} 与 Rust 不一致，已停止保存')


def _entries(value):
    return dict(value.items) if isinstance(value, FrozenMap) else thaw_json(value)


def _imported(value):
    """``(proof of what stands beside the records, the records as they are held)`` of a step."""
    if isinstance(value, DeferredJSON):
        node, delta = value.source.head(), value.source.holder
    else:
        node = thaw_json(value)
        if not isinstance(node, dict):
            return _digest(node), None
        delta = node.get('delta')
    # Labels and stars are editable drawer annotations.
    return _digest({k: node[k] for k in ('parent', 'rust_fields_v1') if k in node}), delta


def _held_as(delta):
    """The cheap proof of a step: of its packed bytes, or of the list it is."""
    from .edit_journal import JournalRecords
    if isinstance(delta, JournalRecords):
        return _digest(delta.expand()) if delta.deferred else delta.import_proof()
    return _digest(delta)


def _says(delta):
    from .edit_journal import JournalRecords
    return _digest(delta.expand() if isinstance(delta, JournalRecords) else delta)


def _check_edge(key, value, expected, previous, verified):
    """One admitted edge at a time. Do not expand previously checked blocks."""
    old = previous.get(key)
    if isinstance(value, DeferredJSON):
        node = value.source.head()
        partial = (node.get('parent'), node.get('rust_fields_v1') is True)
        holder = value.source.holder
        if not holder.deferred:
            verified[key] = expected, partial, holder.import_proof(), ref(holder)
            if old and old[:3] == verified[key][:3]:
                return
            if old and len(old) == 4 and old[3]() is holder:
                _reject(EDIT_JOURNAL_KEY + '.nodes.' + key)
        records = holder.expand()
    else:
        if isinstance(value, (FrozenBlob, FrozenMap)):
            verified[key] = expected, None, value
            if old and old[0] == expected and old[2] is value:
                return
        node = thaw_json(value)
        if not isinstance(node, dict):
            _reject(EDIT_JOURNAL_KEY + '.nodes')
        partial = (node.get('parent'), node.get('rust_fields_v1') is True)
        records = node.get('delta')
    if _digest([*partial, records]) != expected:
        _reject(EDIT_JOURNAL_KEY + '.nodes.' + key)


_clock = attrgetter('start_ms', 'end_ms')
_content = attrgetter(*(f.name for f in fields(RenderCueDTO) if f.name not in ('start_ms', 'end_ms')))


def _same_row(old, new):
    """The caption tree hands out a shifted caption as a new row sharing every other field object."""
    if old is new:
        return True
    a, b = _clock(old), _clock(new)
    return a == b and set(map(type, a + b)) == {int} and all(map(is_, _content(old), _content(new)))


class ProjectionVerifier:
    """Reuse verified, immutable leaves only. No project or revision cache.

    The editor, QC, export and save workers can finish out of order. Each
    compares with its own Rust ticket and replaces the memo atomically.
    """
    def __init__(self, anchor, graph):
        from .edit_journal import JournalRecords, compact_node, readable
        self._anchor = dict(anchor) if anchor is not None else None
        self._restored = graph.get('rust_anchor_v1') is not None
        self._original = {}
        # A step that is read later as the file has it, or the other way round, says the same.
        for key, node in readable(graph)['nodes'].items():
            header, delta = _imported(node)
            # Kept apart from the step the window holds: one that is written out later must not change this one as well.
            whole = delta.expand() if isinstance(delta, JournalRecords) and delta.deferred else delta
            held = compact_node({'delta': whole})['delta']       # a long list is not kept beside its packed form
            # As it was given, too: a step that cannot be read is handed on as it is, and must not stop the saving.
            given = _imported(graph['nodes'][key])[1]
            self._original[key] = header, {_held_as(step) for step in (delta, held, given)}, held
        self._edges = {}
        self._memo = {}
        self.unlisted = set()
        self._cues = ()
        self._captions = None

    def check_cues(self, projected, cues):
        """Compare every caption with Rust. False when only the paint counter differs.

        Qt increments that counter again on Undo and Redo; Rust's own value is
        the one that is saved. Packed blocks whose immutable rows already
        matched the same checksum are not expanded again.
        """
        from .unified_storage import CueBlocks

        def content(row):
            return {k: v for k, v in row.items() if k != 'appearance_generation'}

        def compare(rows, accepted):
            same = True
            for dto, row in zip(rows, accepted, strict=True):
                value = dto.to_dict()
                if value != row:
                    if content(value) != content(row):
                        raise RuntimeError('字幕投影与 Rust 不一致，已停止保存')
                    same = False
            return same

        if len(projected) != len(cues):
            raise RuntimeError('字幕投影与 Rust 不一致，已停止保存')
        if not isinstance(cues, CueBlocks):
            return compare(projected, cues)
        previous, checked, same = self._cues, [], True
        source = iter(projected)
        for number, (block, size) in enumerate(zip(cues.blocks, cues.sizes, strict=True)):
            breathe()
            rows, digest = tuple(islice(source, size)), block.source.digest
            old = previous[number] if number < len(previous) else None
            if old is not None and old[1] == digest and len(old[0]) == size and all(map(_same_row, old[0], rows)):
                checked.append(old)
                continue
            if _digest([dto.to_dict() for dto in rows]) == digest:
                checked.append((rows, digest))
                continue
            checked.append(None)
            same = compare(rows, block.thaw()) and same
        self._cues = tuple(checked)
        return same

    def _read(self, key, delta):
        """A step as the file holds it, in its short form, with the shapes the other steps brought along."""
        from .edit_journal import _saved_short, readable
        if _saved_short(delta) is None:
            return delta
        nodes = {name: {'delta': row[2]} for name, row in self._original.items()}
        return readable({'nodes': {**nodes, key: {'delta': delta}}})['nodes'][key]['delta']

    def verify_import(self, key, node):
        """A step from before this session still says what it said.

        The proof is of its packed bytes, so that a long history is not read at every save. The same step
        can be packed anew meanwhile (``caption_reclaim`` builds the history again once the captions are at
        rest): then what it says decides. 2026-12-26: that was refused, and nothing could be saved any more."""
        held = self._original.get(key)
        if held is None:
            return
        header, proofs, before = held
        now, delta = _imported(node)
        proof = _held_as(delta)
        if now == header and proof in proofs:
            return
        try:
            same = now == header and _held_as(before) in proofs and _says(self._read(key, delta)) == _says(before)
        except ValueError:                  # a damaged step can only be compared as it is packed
            same = False
        if not same:
            _reject(EDIT_JOURNAL_KEY + '.nodes.' + key)
        proofs.add(proof)

    def _check_history(self, graph, head, proof):
        # Preserve unvisited legacy branches as imported. A branch acquired
        # through checkout gains a Rust proof as soon as Rust accepts it.
        expected = proof.get('journal')
        if not isinstance(expected, dict):
            _reject(EDIT_JOURNAL_KEY)
        if graph is None:
            if head != 'root' or expected or self._original or self._restored:
                _reject(EDIT_JOURNAL_KEY)
            return
        fields = _entries(graph)
        if not isinstance(fields, dict):
            _reject(EDIT_JOURNAL_KEY)
        nodes = _entries(fields.get('nodes'))
        if not isinstance(nodes, dict) or nodes.keys() != self._original.keys() | expected.keys():
            _reject(EDIT_JOURNAL_KEY + '.nodes')
        if thaw_json(fields.get('head')) != head or (head != 'root' and head not in nodes):
            _reject(EDIT_JOURNAL_KEY + '.head')
        baseline = thaw_json(fields.get('rust_anchor_v1'))
        if ((self._restored or proof.get('native')) and baseline is None
                or baseline is not None and baseline != self._anchor):
            _reject(EDIT_JOURNAL_KEY + '.rust_anchor_v1')
        previous, verified = self._edges, {}
        for key in self._original.keys() - expected.keys():
            self.verify_import(key, nodes[key])
        for key, digest in expected.items():
            _check_edge(key, nodes[key], digest, previous, verified)
        self._edges = verified

    def take_captions(self, digest):
        """The receipts of every caption as the last check read them, once: a save writes out the same
        ones, and reading them took it as long as everything else together."""
        held, self._captions = self._captions, None
        return held[1] if held is not None and held[0] == digest else None

    def check(self, revision, root, head):
        proof = root.get('persistence_sha256')
        if not isinstance(proof, dict):
            _reject('persistence_sha256')
        for name in ('project_id', 'schema_version', 'created_at', 'report_path'):
            value = getattr(revision, name)
            if type(root.get(name)) is not type(value) or root[name] != value:
                _reject(name)

        previous, verified = self._memo, {}

        def known(path, source, expected):
            # Never retain CaptionField: it points back to the whole tree.
            if not isinstance(source, (FrozenBlob, FrozenMap, EvidenceRef)):
                return False
            verified[path] = source, expected
            old = previous.get(path)
            return old is not None and old[0] is source and old[1] == expected

        for name in ('asr_evidence', 'edit_history', 'original_outputs'):
            source = getattr(revision, name)
            expected = proof.get(name)
            if not known(name, source, expected) and _digest_in_steps(thaw_json(source)) != expected:
                _reject(name)
        for name in ('studio_state', 'generation_metadata'):
            expected = proof.get(name)
            if not isinstance(expected, dict):
                _reject(name)
            source = field_map(getattr(revision, name))
            # Only a command changes formal content. What the editor or a background job owns is
            # saved as they have it, and so is a key nobody has listed: none of it is an edit.
            def formal(keys, group=name):
                return {key for key in keys if project_fields.formal(group, key)}
            required = formal(expected)
            self.unlisted |= {f'{name}.{key}' for key in expected
                              if project_fields.kind(name, key) == project_fields.UNKNOWN}
            if isinstance(source, FrozenMap):
                entries = dict(source.items)
                if name == 'studio_state':
                    self._check_history(entries.pop(EDIT_JOURNAL_KEY, None), head, proof)
                keys = formal(entries)
                if keys != required:
                    _reject(name + '.' + min(keys ^ required))
                todo = {k for k in keys if not known((name, k), entries[k], expected[k])}
                breathe()
                values = thawed_fields(source, only=todo)
            else:
                values = thaw_json(source)
                if name == 'studio_state':
                    self._check_history(values.pop(EDIT_JOURNAL_KEY, None), head, proof)
                keys = formal(values)
                if keys != required:
                    _reject(name + '.' + min(keys ^ required))
                todo = keys
            for key in todo:
                value = said_of_captions(values[key]) if key == 'caption_timeline' else values[key]
                if _digest_in_steps(value) != expected[key]:
                    _reject(name + '.' + key)
                if key == 'caption_timeline':
                    self._captions = expected[key], values[key]
        self._memo = verified
