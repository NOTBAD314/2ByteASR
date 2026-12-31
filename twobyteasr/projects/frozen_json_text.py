"""Canonical JSON text of frozen persistence revisions, reused by identity.

2026-10-22 (report-eb10 stage 1): every autosave thawed the whole frozen
project back into dicts (~0.3-0.6 s on 2090 cues with 50 MB of recognition
evidence) and encoded all of it again (~0.3 s), in a Python thread that kept
the editor waiting for the GIL. Frozen values are immutable and the revision
store shares unchanged ones between revisions, so the text of a frozen value
seen in the previous autosave is still its text: only changed rows, cues and
fields are encoded now.

The output is the same text ``studio_project._canonical_json`` produces from
``revision.to_payload()`` (compact, sorted keys), so files and content
fingerprints do not change. A part is a list of string pieces; writing and
hashing piece by piece never builds one 60 MB string.
"""
from __future__ import annotations

import json
from json.encoder import INFINITY, encode_basestring
from time import perf_counter_ns
from ..diagnostics.save_trace import current as current_save_trace
from typing import Any, Iterable

from .studio_revisions import CaptionField, DeferredJSON, FrozenBlob, FrozenMap, FrozenReceiptRows, PersistenceRevision, freeze_json, thaw_json
from .recognition_evidence_store import EvidenceRef

# studio_state keys a content fingerprint ignores (studio_project).
FINGERPRINT_IGNORED_STATE = frozenset({"last_opened", "review_risks", "review_confirmations", "cue_statuses"})
FINGERPRINT_IGNORED_KEYS = frozenset({"autosave", "updated_at", "created_at", "project_id"})


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


_float_repr = float.__repr__
_int_repr = int.__repr__


def _float_text(value: float) -> str:
    if value != value:
        return "NaN"
    if value == INFINITY:
        return "Infinity"
    if value == -INFINITY:
        return "-Infinity"
    return _float_repr(value)


def _key_text(key) -> str:
    if isinstance(key, str):
        return key
    if isinstance(key, float):
        return _float_text(key)
    if key is True:
        return "true"
    if key is False:
        return "false"
    if key is None:
        return "null"
    if isinstance(key, int):
        return _int_repr(key)
    raise TypeError(f"keys must be str, int, float, bool or None, not {key.__class__.__name__}")


def _scalar_text(value):
    """json's text of a scalar, or None for a container or an unknown type (json's order)."""
    if isinstance(value, str):
        return encode_basestring(value)
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return _int_repr(value)
    if isinstance(value, float):
        return _float_text(value)
    return None


def _pretty_into(value, pads: list, level: int, out: list) -> None:
    if isinstance(value, dict):
        if not value:
            out.append("{}")
            return
        items, opener, closer = sorted(value.items()), "{", "}"
    elif isinstance(value, (list, tuple)):
        if not value:
            out.append("[]")
            return
        items, opener, closer = value, "[", "]"
    else:
        text = _scalar_text(value)
        if text is None:
            raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")
        out.append(text)
        return
    inner = level + 1
    if inner == len(pads):
        pads.append(pads[-1] + "  ")
    lead = opener + pads[inner]
    following = "," + pads[inner]
    for item in items:
        if opener == "{":
            key, item = item
            lead += encode_basestring(_key_text(key)) + ": "
        text = _scalar_text(item)
        if text is None:
            out.append(lead)
            _pretty_into(item, pads, inner, out)
        else:
            out.append(lead + text)
        lead = following
    out.append(pads[level] + closer)


def pretty(value: Any) -> str:
    """The formal project file's encoding of one value at nesting level 0.

    The same text as ``json.dumps(value, ensure_ascii=False, indent=2,
    sort_keys=True)``. 2026-11-27 (fast-anything scan of
    scripts/benchmark_studio_save_lag.py: 47 % of a formal save): with
    ``indent`` CPython runs its generic pure-Python encoder, where every piece
    climbs back through one generator per nesting level. This encoder keeps
    json's rules (sorted items, key conversion, type order, NaN/Infinity,
    C string escaping) and appends pieces to one list: 1.6x faster. A cycle
    still raises json's own error.
    """
    out: list = []
    try:
        _pretty_into(value, ["\n"], 0, out)
    except RecursionError:
        return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    return "".join(out)


class FrozenTextCache:
    """Text of frozen containers and revision DTOs from this and the last use.

    Entries hold the object itself, so its ``id`` cannot be reused while the
    entry lives. ``finish()`` keeps only what the latest revision used.
    ``encoder`` is ``dump`` (autosave) or ``pretty`` (formal save).
    """

    def __init__(self, encoder=dump, *, preserve_journal=False) -> None:
        self._encoder = encoder
        # Compact files may keep a step of the history as the bytes it was read from.
        self._preserve_journal = preserve_journal and encoder is dump
        self._previous: dict[int, tuple] = {}
        self._current: dict[int, tuple] = {}
        self._same: dict[bytes, tuple] = {}         # frozen bytes -> their entry
        self._steps: dict[int, tuple] = {}          # history steps as this file writes them
        self.published_evidence = None
        self.encoded = 0
        self.reused = 0
        self.journal_bytes = 0

    def _state(self, value):
        """What a step of the history holds; its text changes when it is put in its short form."""
        if not isinstance(value, DeferredJSON):
            return None
        pinned = self._steps.get(id(value))
        return pinned[1] if pinned is not None else getattr(value.source, 'parts', None)

    def pin_journal(self, values) -> None:
        """Settle in which form this file writes each step.

        Another writer or ``history_compaction`` can shorten a step at any moment, and a short
        step points at shapes that other steps of the same file must bring."""
        from .compact_history import complete
        steps = {id(value): value for value in values if isinstance(value, DeferredJSON)
                 and hasattr(value.source, 'saved_text')}
        self._steps = {}
        held = complete({key: value.source.parts for key, value in steps.items()})
        self._steps = {key: (steps[key], parts) for key, parts in held.items()}

    def _hit(self, value):
        """The stored text of this very value, else of one with the same content.

        2026-12-23: only identity counted. A document outside the managed path freezes all its
        fields again for every save, so a save of an hour's edit encoded 5,484 pieces and reused 3."""
        key = id(value)
        hit = self._current.get(key) or self._previous.get(key)
        if hit is not None and hit[0] is value:
            return hit if hit[2] == self._state(value) else None
        if isinstance(value, FrozenBlob):
            return self._same.get(value.data)
        return None

    def _store(self, value, text, state=None):
        """``state``: the parts the text of a history step says; None: what it holds."""
        hit = self._current[id(value)] = (value, text, self._state(value) if state is None else state)
        if isinstance(value, FrozenBlob):
            self._same[value.data] = hit

    def _lookup(self, value, make) -> str:
        hit = self._hit(value)
        if hit is not None:
            self._current[id(value)] = hit if hit[0] is value else (value, hit[1], None)
            self.reused += 1
            return hit[1]
        text = make()
        self._store(value, text)
        self.encoded += 1
        return text

    def frozen(self, value) -> str:
        """``encoder(thaw_json(value))``."""
        if isinstance(value, DeferredJSON) and (saved := getattr(value.source, 'saved_text', None)) is not None:
            return self._lookup(value, lambda: saved(self._encoder, self._state(value), self._preserve_journal))
        if isinstance(value, (FrozenMap, FrozenBlob, FrozenReceiptRows, DeferredJSON, CaptionField, EvidenceRef)) or (isinstance(value, tuple) and value):
            return self._lookup(value, lambda: self._encoder(thaw_json(value)))
        return self._encoder(thaw_json(value))

    def dto(self, value) -> str:
        """``encoder(value.to_dict())`` for an immutable revision DTO."""
        return self._lookup(value, lambda: self._encoder(value.to_dict()))

    def finish(self) -> None:
        self._previous, self._current, self._steps = self._current, {}, {}
        self._same = {hit[0].data: hit for hit in self._previous.values() if isinstance(hit[0], FrozenBlob)}

    def known(self, value) -> bool:
        return self._hit(value) is not None

    def reuse_from(self, values, sources) -> tuple[int, int]:
        """Borrow encoded immutable values from compatible bounded target caches."""
        compatible = [source for source in sources
                      if source is not self and source._encoder is self._encoder]
        reused = characters = 0
        for value in values:
            if self.known(value):
                continue
            for source in compatible:
                if (isinstance(value, DeferredJSON) and source._preserve_journal
                        and not self._preserve_journal):
                    continue
                hit = source._hit(value)
                if hit is not None:
                    self._store(value, hit[1], hit[2])
                    reused += 1
                    characters += len(hit[1])
                    break
        return reused, characters

    def prefetch(self, values, *, minimum: int = 256, wait: bool = False) -> int:
        """Encode uncached blobs in the resident worker (stall stage 3).

        The first autosave or formal save of a session encodes every evidence
        row (0.5-1.7 s of Python on 2090 cues, competing with the GUI thread
        for the GIL). The worker does that work; the caller only pickles the
        bytes. Skipped when few are missing or the worker is busy or off.
        """
        missing = [value for value in values if isinstance(value, (FrozenBlob, FrozenReceiptRows, EvidenceRef))
                   and not self.known(value)]
        if len(missing) < minimum and not any(not isinstance(value, FrozenBlob)
                                               or len(value.data) >= 256*1024 for value in missing):
            return 0
        from ..system.resident_worker import persistence_worker
        worker = persistence_worker(wait=wait)
        if worker is None:
            return 0
        # Keep compact bytes on the wire. Block maps and verified attachments
        # otherwise expand into a whole word graph in the editor's process.
        payload = [(v.data, v.plain) if isinstance(v, FrozenBlob) else v for v in missing]
        texts = worker.call("twobyteasr.projects.frozen_json_text:encode_blobs",
                            (self._encoder is pretty, payload), wait=wait)
        if not isinstance(texts, list) or len(texts) != len(missing):
            return 0
        for value, text in zip(missing, texts):
            self._store(value, text)
        self.encoded += len(missing)
        return len(missing)

    def prefetch_captions(self, values, *, wait: bool = False) -> int:
        """Word receipts, statuses and translations at a caption root, replayed in the worker."""
        missing = [value for value in values if isinstance(value, CaptionField) and value.key is not None
                   and not self.known(value)]
        if not missing:
            return 0
        from ..system.resident_worker import persistence_worker
        worker = persistence_worker(wait=wait)
        if worker is None:
            return 0
        from contextlib import nullcontext
        from ..timeline.caption_revision_wire import qc_transport
        from .studio_revisions import EDIT_JOURNAL_KEY
        narrow = all((field.name == 'studio_state' and field.key != EDIT_JOURNAL_KEY)
                     or (field.name == 'generation_metadata' and field.key in {'translations', 'translation_records'})
                     for field in missing)
        # Receipt/translation replay has no use for the edit journal. Limit
        # the packet in this context only, leaving simultaneous saves intact.
        with qc_transport() if narrow else nullcontext():
            texts = worker.call("twobyteasr.projects.frozen_json_text:encode_caption_fields",
                                (self._encoder is pretty, missing), wait=wait)
        if not isinstance(texts, list) or len(texts) != len(missing):
            return 0
        for value, text in zip(missing, texts):
            self._store(value, text)
        self.encoded += len(missing)
        return len(missing)

    def prefetch_journal(self, values, *, wait: bool = False) -> int:
        """Text of packed edit-journal nodes, written out in the resident worker.

        A ripple's node still holds its two caption roots: the worker replays
        them, and the short form it returns replaces the roots in the node.
        A step already in its short form needs no worker; one still in the bytes
        it was read from is copied as it is (``history_compaction`` shortens those).
        """
        from .edit_journal import FrozenNode, JsonNode, shapes_of
        types = (FrozenNode,) if self._preserve_journal else (FrozenNode, JsonNode)
        steps = [value.source for value in values if isinstance(value, DeferredJSON)
                 and isinstance(value.source, (FrozenNode, JsonNode))]
        missing = [value for value in values if isinstance(value, DeferredJSON)
                   and isinstance(value.source, types) and not self.known(value)
                   and value.source.holder.short is None]
        if not missing:
            return 0
        before = [value.source.parts for value in missing]
        from ..system.resident_worker import persistence_worker
        worker = persistence_worker(wait=wait)
        if worker is None:
            return 0
        nodes = [value.source.node if isinstance(value.source, FrozenNode) else value.source
                 for value in missing]
        shapes = shapes_of([dict(delta=source.holder) for source in steps])
        # A deferred ripple diff reads only caption fields. Its input
        # roots must not recursively bring along an older edit journal.
        from ..timeline.caption_revision_wire import qc_transport
        with qc_transport():
            answer = worker.call("twobyteasr.projects.edit_journal:encode_nodes",
                                 (self._encoder is pretty, nodes, shapes), wait=wait)
        if not isinstance(answer, list) or len(answer) != len(missing):
            return 0
        for value, held, (part, text) in zip(missing, before, answer):
            if part is not None:
                value.source.holder.settle(part, checked_parts=held)
                held = (part,)
            self._store(value, text, held)
        self.encoded += len(missing)
        return len(missing)


def warm(_):
    """Worker job: load what the first save needs."""
    from ..timeline import caption_revision_wire, studio_caption_timeline       # noqa: F401
    from . import edit_journal, recognition_evidence_store                      # noqa: F401
    return True


def encode_blobs(request) -> list[str]:
    """Encode frozen fields off the GUI process, including external evidence."""
    pretty_text, blobs = request
    encoder = pretty if pretty_text else dump
    trace = current_save_trace()
    started = perf_counter_ns()
    thaw_ms = encode_ms = 0.0
    result = []
    processed = 0
    for blob in blobs:
        before = perf_counter_ns()
        if isinstance(blob, FrozenReceiptRows):
            processed += sum(map(len, blob.blocks))
        elif isinstance(blob, EvidenceRef):
            processed += len(blob.manifest)
        else:
            blob = FrozenBlob(*blob)
            processed += len(blob.data)
        value = thaw_json(blob)
        middle = perf_counter_ns()
        result.append(encoder(value))
        ended = perf_counter_ns()
        thaw_ms += (middle-before)/1e6
        encode_ms += (ended-middle)/1e6
    if trace:
        trace.add('json.blob_batch', started, perf_counter_ns(), blob_count=len(blobs),
                  processed_bytes=processed,
                  thaw_ms=thaw_ms, json_ms=encode_ms, output_characters=sum(map(len, result)))
    return result


def encode_caption_fields(request) -> list[str]:
    """Resident-worker job: text of each ``CaptionField``; one replay per root and field."""
    pretty_text, fields = request
    encoder = pretty if pretty_text else dump
    replayed: dict = {}
    result = []
    from .studio_revisions import EDIT_JOURNAL_KEY
    for field in fields:
        narrow = field.name == 'studio_state' and field.key not in (None, EDIT_JOURNAL_KEY)
        key = id(field.revision), field.name, narrow
        if key not in replayed:
            replayed[key] = field.revision.field(field.name, history=not narrow, lazy=True)
        value = replayed[key][field.key]
        if encoder is dump and field.name == 'studio_state' and field.key == 'caption_timeline':
            result.append(_caption_timeline_text(field.revision, value))
        else:
            result.append(encoder(value))
    return result


def _caption_timeline_text(root, value) -> str:
    """``dump(value)``, the word receipts of ``root``: three quarters of a project file.

    A caption no step since the last root written here edited or moved keeps its text."""
    from ..timeline.caption_moves import rewritten
    rows = value.get('instances') if isinstance(value, dict) else None
    if not isinstance(rows, dict) or not all(type(key) is str for key in rows):
        return dump(value)
    before, touched, moved = root, set(), False
    while before is not None and '_row_texts' not in vars(before):
        if before.parent is not None:
            touched |= rewritten(before)
            moved = moved or before.start != before.end
        before = before.parent
    known = vars(before).pop('_row_texts') if before is not None else {}
    texts = {}
    for key in rows:
        text = known.get(key)
        if text is None or key in touched or moved and not _same_place(before.tree, root.tree, key):
            text = dump(rows[key])
        texts[key] = text
    vars(root)['_row_texts'] = texts
    written = '{' + ','.join(encode_basestring(key) + ':' + texts[key] for key in sorted(texts)) + '}'
    return '{' + ','.join(encode_basestring(_key_text(key)) + ':' + (written if key == 'instances' else dump(value[key]))
                          for key in sorted(value)) + '}'


def _same_place(before, after, key) -> bool:
    old, new = before.get_by_id(key), after.get_by_id(key)
    return old is not None and new is not None and (old.start_ms, old.end_ms) == (new.start_ms, new.end_ms)


def _key(name: str) -> str:
    return json.dumps(name, ensure_ascii=False) + ":"


def frozen_part(value, cache: FrozenTextCache, *, skip: Iterable[str] = (), binary=False):
    """``_canonical_json(thaw_json(value), 1)`` as pieces (children cached)."""
    skipped = frozenset(skip)
    if isinstance(value, FrozenMap):
        items = [(key, item) for key, item in value.items if key not in skipped]
        if not items:
            return ["{}"]
        pieces = ["{"]
        for index, (key, item) in enumerate(items):
            if index:
                pieces.append(",")
            pieces.append(_key(key))
            if isinstance(item, FrozenMap):
                pieces.extend(frozen_part(item, cache, binary=binary))
            elif binary and cache._preserve_journal and isinstance(item, DeferredJSON):
                from .edit_journal import JsonDelta, JsonNode
                parts = cache._state(item)
                if (isinstance(item.source, JsonNode) and len(parts) == 1
                        and isinstance(parts[0], JsonDelta)):
                    # A compactor may replace holder.parts during publication.
                    # Use this save's selected representation for both operations.
                    pieces.extend(item.source.compact_parts(parts))
                    cache.journal_bytes += len(parts[0].data)
                    cache.reused += 1
                else:
                    pieces.append(cache.frozen(item))
            else:
                pieces.append(cache.frozen(item))
        pieces.append("}")
        return pieces
    if isinstance(value, tuple) and value:
        pieces = ["["]
        for index, item in enumerate(value):
            if index:
                pieces.append(",")
            pieces.append(cache.frozen(item))
        pieces.append("]")
        return pieces
    if isinstance(value, FrozenBlob) and not skipped:
        # Depth-1 canonical text of a whole value equals its compact dump.
        return [cache.frozen(value)]
    if isinstance(value, FrozenBlob):
        return frozen_part(freeze_json(thaw_json(value)), cache, skip=skipped)
    return [dump(thaw_json(value))]


def _dto_list_part(values, cache: FrozenTextCache) -> list[str]:
    if not values:
        return ["[]"]
    pieces = ["["]
    for index, value in enumerate(values):
        if index:
            pieces.append(",")
        pieces.append(cache.dto(value))
    pieces.append("]")
    return pieces


def _plain_part(value) -> list[str]:
    from .studio_project import _canonical_json
    return [_canonical_json(value, 1)]


def persistence_parts(revision: PersistenceRevision, cache: FrozenTextCache) -> dict[str, list[str]]:
    """Canonical text pieces of each ``revision.to_payload()`` value."""
    parts = {
        "media": _plain_part(revision.media.to_dict()),
        "cues": _dto_list_part(revision.cues, cache),
        "speakers": _dto_list_part(revision.speakers, cache),
        "styles": _dto_list_part(revision.styles, cache),
        "glossary_ids": _plain_part(list(revision.glossary_ids)),
        "report_path": [dump(revision.report_path)],
        "project_id": [dump(revision.project_id)],
        "created_at": [dump(revision.created_at)],
        "updated_at": [dump(revision.updated_at)],
        "schema_version": [dump(revision.schema_version)],
    }
    for name in ("media_pool", "video_tracks", "audio_tracks", "av_track_groups", "effects", "style_recipes",
                 "generation_metadata", "asr_evidence", "edit_history", "render_settings", "original_outputs",
                 "studio_state", "edit_sequence"):
        parts[name] = frozen_part(getattr(revision, name), cache)
    return parts


def object_pieces(parts: dict[str, list[str]]) -> list[str]:
    """Pieces of ``{"key":part,...}`` with keys sorted, as ``_join_canonical_object``."""
    pieces = ["{"]
    for index, key in enumerate(sorted(parts)):
        if index:
            pieces.append(",")
        pieces.append(_key(key))
        pieces.extend(parts[key])
    pieces.append("}")
    return pieces


def pretty_map_pieces(value: FrozenMap, cache: FrozenTextCache, level: int) -> list[str]:
    """``pretty(thaw_json(value))`` as written for a value at nesting ``level``
    (children indented one level deeper), as pieces; children from ``cache``."""
    if not value.items:
        return ["{}"]
    pad = "  " * (level + 1)
    pieces = ["{\n"]
    for index, (key, item) in enumerate(value.items):
        if index:
            pieces.append(",\n")
        pieces.append(pad + json.dumps(key, ensure_ascii=False) + ": ")
        if isinstance(item, FrozenMap):
            pieces.extend(pretty_map_pieces(item, cache, level + 1))
        else:
            pieces.append(cache.frozen(item).replace("\n", "\n" + pad))
    pieces.append("\n" + "  " * level + "}")
    return pieces


def pretty_document_pieces(payload: dict, frozen: dict, cache: FrozenTextCache) -> list[str]:
    """``json.dumps(payload, indent=2, sort_keys=True) + "\\n"`` as pieces.

    ``frozen`` maps some top-level keys to frozen values whose thawed content
    equals ``payload[key]``; their text comes from ``cache``.
    """
    pieces = ["{\n"]
    for index, key in enumerate(sorted(payload)):
        if index:
            pieces.append(",\n")
        pieces.append("  " + json.dumps(key, ensure_ascii=False) + ": ")
        value = frozen.get(key)
        if isinstance(value, FrozenMap):
            pieces.extend(pretty_map_pieces(value, cache, 1))
        else:
            text = cache.frozen(value) if value is not None else pretty(payload[key])
            pieces.append(text.replace("\n", "\n  "))
    pieces.append("\n}\n")
    return pieces


def fingerprint_pieces(revision: PersistenceRevision, parts: dict[str, list[str]],
                       cache: FrozenTextCache) -> list[str]:
    """Pieces whose UTF-8 SHA-256 is ``_content_fingerprint_payload(payload)``."""
    selected = {key: part for key, part in parts.items() if key not in FINGERPRINT_IGNORED_KEYS}
    if isinstance(revision.studio_state, FrozenMap):
        from .edit_journal import KEY, outline
        state = {key: frozen_part(value, cache) if isinstance(value, FrozenMap) else [cache.frozen(value)]
                 for key, value in revision.studio_state.items
                 if key not in FINGERPRINT_IGNORED_STATE and key != KEY}
        history = dict(revision.studio_state.items).get(KEY)
        if history is not None:
            state[KEY] = [dump(outline(history))]
        selected["studio_state"] = object_pieces(state)
    return object_pieces(selected)
