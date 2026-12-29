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
hashing piece by piece never builds one 60 MB string. A long step of the edit
history is a piece that stays compressed until then (``edit_journal.PackedText``).
"""
from __future__ import annotations

import json
from json.encoder import INFINITY, encode_basestring
from time import perf_counter_ns
from ..diagnostics.save_trace import current as current_save_trace
from typing import Any, Iterable

from .studio_revisions import CaptionField, DeferredJSON, FrozenBlob, FrozenMap, FrozenReceiptRows, PersistenceRevision, freeze_json, thaw_json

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

    def __init__(self, encoder=dump) -> None:
        self._encoder = encoder
        self._previous: dict[int, tuple[object, str]] = {}
        self._current: dict[int, tuple[object, str]] = {}
        self.encoded = 0
        self.reused = 0

    def _lookup(self, value, make) -> str:
        key = id(value)
        hit = self._current.get(key) or self._previous.get(key)
        if hit is not None and hit[0] is value:
            self._current[key] = hit
            self.reused += 1
            return hit[1]
        text = make()
        self._current[key] = (value, text)
        self.encoded += 1
        return text

    def frozen(self, value) -> str:
        """``encoder(thaw_json(value))``."""
        if isinstance(value, (FrozenMap, FrozenBlob, FrozenReceiptRows, DeferredJSON, CaptionField)) or (isinstance(value, tuple) and value):
            return self._lookup(value, lambda: self._encoder(thaw_json(value)))
        return self._encoder(thaw_json(value))

    def dto(self, value) -> str:
        """``encoder(value.to_dict())`` for an immutable revision DTO."""
        return self._lookup(value, lambda: self._encoder(value.to_dict()))

    def finish(self) -> None:
        self._previous, self._current = self._current, {}

    def known(self, value) -> bool:
        hit = self._current.get(id(value)) or self._previous.get(id(value))
        return hit is not None and hit[0] is value

    def reuse_from(self, values, sources) -> tuple[int, int]:
        """Borrow encoded immutable values from compatible bounded target caches."""
        compatible = [source for source in sources
                      if source is not self and source._encoder is self._encoder]
        reused = characters = 0
        for value in values:
            if self.known(value):
                continue
            key = id(value)
            for source in compatible:
                hit = source._current.get(key) or source._previous.get(key)
                if hit is not None and hit[0] is value:
                    self._current[key] = hit
                    reused += 1
                    characters += len(hit[1]) if isinstance(hit[1], str) else sum(map(len, hit[1]))
                    break
        return reused, characters

    def prefetch(self, values, *, minimum: int = 256, wait: bool = False) -> int:
        """Encode uncached blobs in the resident worker (stall stage 3).

        The first autosave or formal save of a session encodes every evidence
        row (0.5-1.7 s of Python on 2090 cues, competing with the GUI thread
        for the GIL). The worker does that work; the caller only pickles the
        bytes. Skipped when few are missing or the worker is busy or off.
        """
        missing = [value for value in values if isinstance(value, FrozenBlob) and not self.known(value)]
        if len(missing) < minimum and not any(len(value.data)>=256*1024 for value in missing):
            return 0
        from ..system.resident_worker import shared_worker
        worker = shared_worker()
        if worker is None:
            return 0
        texts = worker.call("twobyteasr.projects.frozen_json_text:encode_blobs",
                            (self._encoder is pretty, [(value.data, value.plain) for value in missing]),
                            wait=wait)
        if not isinstance(texts, list) or len(texts) != len(missing):
            return 0
        for value, text in zip(missing, texts):
            self._current[id(value)] = (value, text)
        self.encoded += len(missing)
        return len(missing)


    def prefetch_captions(self, values, *, wait: bool = False) -> int:
        """Word receipts, statuses and translations at a caption root, replayed in the worker."""
        missing = [value for value in values if isinstance(value, CaptionField) and value.key is not None
                   and not self.known(value)]
        if not missing:
            return 0
        from ..system.resident_worker import shared_worker
        worker = shared_worker()
        if worker is None:
            return 0
        texts = worker.call("twobyteasr.projects.frozen_json_text:encode_caption_fields",
                            (self._encoder is pretty, missing), wait=wait)
        if not isinstance(texts, list) or len(texts) != len(missing):
            return 0
        for value, text in zip(missing, texts):
            self._current[id(value)] = (value, text)
        self.encoded += len(missing)
        return len(missing)

    def prefetch_journal(self, values, *, wait: bool = False) -> int:
        """Text of packed edit-journal nodes, written out in the resident worker.

        A ripple's node still holds its two caption roots: the worker replays
        them, and the records it returns replace the roots in the node.
        In compact form the text itself stays in the node (``FrozenNode.pieces``), once for all saves.
        """
        from .edit_journal import FrozenNode, _edits_before
        nodes = [value for value in values if isinstance(value, DeferredJSON) and isinstance(value.source, FrozenNode)]
        compact = self._encoder is dump
        missing = [value for value in nodes if value.source.node['delta'].text is None] if compact else [
            value for value in nodes if not self.known(value)]
        self.reused += len(nodes)-len(missing) if compact else 0
        if not missing:
            return 0
        from ..system.resident_worker import shared_worker
        worker = shared_worker()
        if worker is None:
            return 0
        # The worker keeps the captions of the last revisions it was sent. Oldest edit first, so that it keeps the newest,
        # which the next save goes on from: in the order of the random step names it often kept an earlier one, and the
        # next save worked every cut since the opening out again (2026-12-29: 10 s of 23 s on 100,000 captions).
        missing.sort(key=lambda value: _edits_before(value.source.node['delta']))
        nodes = [value.source.node for value in missing]
        if compact:
            answer = worker.call("twobyteasr.projects.edit_journal:pack_records", [node['delta'] for node in nodes], wait=wait)
            if not isinstance(answer, list) or len(answer) != len(nodes):
                return 0
            for node, written in zip(nodes, answer):
                node['delta'].settle(written)
            self.encoded += len(nodes)
            return len(nodes)
        answer = worker.call("twobyteasr.projects.edit_journal:encode_nodes", (self._encoder is pretty, nodes), wait=wait)
        if not isinstance(answer, list) or len(answer) != len(missing):
            return 0
        for value, node, (packed, text) in zip(missing, nodes, answer):
            if packed is not None:
                node['delta'].settle(packed)
            self._current[id(value)] = (value, text)
        self.encoded += len(missing)
        return len(missing)


    def prefetch_rows(self, tree) -> bool:
        """The captions of a long film, written out in the resident worker.

        After a cut every later caption is a new object with new times: writing out 60,000 of
        them here took over a second of Python on the saving thread, and the window answered a
        click up to 0.2 s late all the while."""
        from ..timeline.caption_interval_tree import CaptionTree
        if (not isinstance(tree, CaptionTree) or len(tree) < ROWS_FROM or self._encoder is not dump
                or self.known(tree) or tree.owner() is None):
            return False
        from ..system.resident_worker import shared_worker
        worker = shared_worker()
        pieces = worker.call("twobyteasr.projects.frozen_json_text:encode_rows", tree) if worker is not None else None
        if not isinstance(pieces, list) or not pieces:
            return False
        self._current[id(tree)] = (tree, [piece.decode("utf-8", "surrogatepass") for piece in pieces])
        self.encoded += len(tree)
        return True

    def rows(self, tree) -> list[str] | None:
        """What ``prefetch_rows`` got for ``tree``: many captions to a piece."""
        hit = self._current.get(id(tree)) or self._previous.get(id(tree))
        if hit is None or hit[0] is not tree or not isinstance(hit[1], list):
            return None
        self._current[id(tree)] = hit
        return hit[1]


# From here on the captions are written out in the worker, so many to a piece.
ROWS_FROM = 2000
ROWS_PER_PIECE = 4000


def encode_rows(tree) -> list[bytes]:
    """Resident-worker job: ``dump(row.to_dict())`` of every caption, joined by commas.

    Bytes, because unpacking one long text stops every thread of the editor until it is done."""
    rows = [dump(row.to_dict()) for row in tree]
    return [",".join(rows[at:at+ROWS_PER_PIECE]).encode("utf-8", "surrogatepass")
            for at in range(0, len(rows), ROWS_PER_PIECE)]


def encode_blobs(request) -> list[str]:
    """Resident-worker job: text of each ``(data, plain)`` FrozenBlob."""
    pretty_text, blobs = request
    encoder = pretty if pretty_text else dump
    trace = current_save_trace()
    started = perf_counter_ns()
    thaw_ms = encode_ms = 0.0
    result = []
    for data, plain in blobs:
        before = perf_counter_ns()
        value = thaw_json(FrozenBlob(data, plain))
        middle = perf_counter_ns()
        result.append(encoder(value))
        ended = perf_counter_ns()
        thaw_ms += (middle-before)/1e6
        encode_ms += (ended-middle)/1e6
    if trace:
        trace.add('json.blob_batch', started, perf_counter_ns(), blob_count=len(blobs),
                  processed_bytes=sum(len(data) for data, _ in blobs),
                  thaw_ms=thaw_ms, json_ms=encode_ms, output_characters=sum(map(len, result)))
    return result


def encode_caption_fields(request) -> list[str]:
    """Resident-worker job: text of each ``CaptionField``; one replay per root and field."""
    pretty_text, fields = request
    encoder = pretty if pretty_text else dump
    replayed: dict = {}
    result = []
    for field in fields:
        key = id(field.revision), field.name
        if key not in replayed:
            replayed[key] = field.revision.field(field.name)
        result.append(encoder(replayed[key][field.key]))
    return result


def _key(name: str) -> str:
    return json.dumps(name, ensure_ascii=False) + ":"


def _node_pieces(value, cache) -> list | None:
    """A long history step in compact form, from the text it keeps itself."""
    from .edit_journal import FrozenNode
    if cache._encoder is dump and isinstance(value, DeferredJSON) and isinstance(value.source, FrozenNode):
        return value.source.pieces()
    return None


def frozen_part(value, cache: FrozenTextCache, *, skip: Iterable[str] = ()) -> list[str]:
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
                pieces.extend(frozen_part(item, cache))
            elif (own := _node_pieces(item, cache)) is not None:
                pieces.extend(own)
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
    for index, text in enumerate(cache.rows(values) or map(cache.dto, values)):
        if index:
            pieces.append(",")
        pieces.append(text)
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
        selected["studio_state"] = frozen_part(revision.studio_state, cache, skip=FINGERPRINT_IGNORED_STATE)
    return object_pieces(selected)
