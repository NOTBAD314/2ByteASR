"""Which puppet a video clip shows: ``clip.effects['puppet']`` (no Qt).

    {'id': <puppet id>, 'doc': <sha of its document>, 'fps': <optional, 1–240>, ...}

The clip names the document by its sha and never holds the document, so an undo
step that changes the puppet stays a few hundred bytes however large the
document is.  The other keys (keys, animation, speech, physics, ...) are the
clip's performance and kept as they are.  Every time in them (a key's, the
animation's ``start_ms``, the speech's ``span``) is source time, like the
clip's other keyframes: a clip that is split, trimmed, moved or copied takes
the whole record along and each piece goes on where the cut is, so nothing
here has to be changed for it.  A value of any other shape is not a binding: it is ignored,
never raised on.  Nested sequences keep their clips in
``studio_state['nestedSequences'][id]['video_tracks']``; those count too.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import numbers
import threading
from collections import OrderedDict
from collections.abc import Iterator, Mapping

from ..timeline.nested_sequences import KEY as NESTS
from .document import SHA256

KEY = 'puppet'
DEFAULT_FPS = 30.0
_OWN_KEYS = frozenset({'id', 'doc', 'fps'})     # every other key is the clip's performance data
# performance_digest's memo: the records it was last asked about, the least recently asked let go first. One
# entry per puppet clip with performance data that a picture shows (the preview and export painters and
# frame_key share it), so 16 keeps a crowded composition from working digests out every frame. An entry
# holds the record's containers, not a copy: nothing while the record is the clip's, and a replaced record
# (12.7 MB of keys for a 10-minute bake of two pins at 30 fps) only until 16 newer records pushed it out,
# which the undo history usually holds anyway.
_DIGESTS_KEPT = 16
_digests: OrderedDict[tuple, tuple[tuple, str]] = OrderedDict()    # _looked_up_by(data) -> (held, digest)
_digests_lock = threading.Lock()
_SCALARS = (str, int, float)                    # values that cannot change in place (bool is an int)


def _is_sha(value) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def binding(effects: object) -> dict | None:
    """``effects['puppet']`` when it has a non-empty ``id`` and a 64-hex ``doc``, else None."""
    value = effects.get(KEY) if isinstance(effects, Mapping) else None
    if not isinstance(value, Mapping):
        return None
    puppet_id, doc = value.get('id'), value.get('doc')
    if not isinstance(puppet_id, str) or not puppet_id or not _is_sha(doc):
        return None
    return dict(value)


def _fps(value) -> float | None:
    """A puppet frame rate: a finite number from 1 to 240, else None."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    value = float(value)
    return value if math.isfinite(value) and 1 <= value <= 240 else None


def bound(effects: Mapping | None, *, puppet_id: str, doc_sha: str, fps: float | None = None) -> dict:
    """The new ``effects['puppet']``: this puppet and document, the other keys of the current value kept.

    ``fps`` None keeps the current frame rate (or none); a given one must be 1–240 frames a second. The value
    is a deep copy: writers replace a clip's puppet record, never change it or the lists inside it in place
    (``performance_digest`` sees an in-place change only once the record is replaced)."""
    if not isinstance(puppet_id, str) or not puppet_id:
        raise ValueError(f'木偶 id 必须是非空文字（现在是 {puppet_id!r}）')
    if not _is_sha(doc_sha):
        raise ValueError(f'木偶文档的校验值必须是 64 位小写十六进制（现在是 {doc_sha!r}）')
    if fps is not None and _fps(fps) is None:
        raise ValueError(f'木偶帧率必须是 1–240 的有限数（现在是 {fps!r}）')
    current = effects.get(KEY) if isinstance(effects, Mapping) else None
    kept = copy.deepcopy(dict(current)) if isinstance(current, Mapping) else {}
    value = {**kept, 'id': puppet_id, 'doc': doc_sha}
    if fps is not None:
        value['fps'] = round(_fps(fps), 6)
    return value


def frame_rate(value: Mapping | None) -> float:
    """The frame rate in a ``binding(...)`` result; ``DEFAULT_FPS`` when it has none or an invalid one."""
    found = _fps(value.get('fps')) if isinstance(value, Mapping) else None
    return DEFAULT_FPS if found is None else found


def _token(value) -> tuple:
    """What ``_looked_up_by`` keeps of one value: text and numbers by type and value (a float by its exact
    bits, so 0.0 and -0.0, equal in Python, stay apart as they do in JSON; 1, 1.0 and True too), None as
    itself, anything else by its identity."""
    if value is None:
        return (None,)
    if isinstance(value, float):
        return (type(value), value.hex())
    if isinstance(value, _SCALARS):
        return (type(value), value)
    return ('id', id(value))


def _looked_up_by(rest: Mapping) -> tuple:
    """What performance data is found again by in the memo: each key with ``_token`` of its value, in order."""
    return tuple((name, _token(value)) for name, value in rest.items())


def performance_digest(value: Mapping) -> str | None:
    """A digest of a ``binding(...)`` result's performance data (every key but id, doc and fps: pins,
    physics, keys, ...), the same in every process and for any key order; None when it has none.

    It is SHA-256 of the data's sorted JSON, which takes milliseconds once a clip carries thousands of
    keyframes, so it is worked out once per record: the memo of the last ``_DIGESTS_KEPT`` records finds a
    record again by its data's values, text and numbers by value and containers (the keys' dict, its lists,
    ...) by identity, and holds those containers while it names them, so no other object can take their id.
    Asking again, through any shallow copy of the record (``binding`` makes one), costs a look at its
    top-level values, nothing in proportion to its keys. ``puppet_layer.frame_key`` and the engine painter
    both ask here, so they give one record the same digest.

    The contract: writers replace a clip's puppet record (``bound``, ``physics.bake``, a project opened, an
    undo step), never change it or the lists inside it in place. A record changed in place anyway keeps the
    digest worked out before the change until it is replaced (or let go by the memo): until then the caches
    keyed on ``frame_key``, the painter's memory of frames and the engine's stored simulation go on under the
    old digest, and a frame drawn meanwhile may show the old data or the new. Replacing the record afterwards
    does not undo that: pictures and simulation states made from the changed data stay filed under the old
    digest, and a record with the old content (an undo) is served them until they are evicted. An editor of
    keys must therefore build a new record for every change. An equal copy (another record
    with the same content) gets the same digest, worked out again."""
    if value.keys() <= _OWN_KEYS:
        return None
    rest = {key: item for key, item in value.items() if key not in _OWN_KEYS}
    try:
        key = _looked_up_by(rest)
        hash(key)
    except Exception:                          # a key that cannot be hashed: worked out on every call
        key = None
    if key is not None:
        with _digests_lock:
            kept = _digests.get(key)
            if kept is not None:
                _digests.move_to_end(key)
                return kept[1]
    text = json.dumps(rest, sort_keys=True, separators=(',', ':'), default=str)
    digest = hashlib.sha256(text.encode('ascii')).hexdigest()
    if key is not None:
        held = tuple(item for item in rest.values() if item is not None and not isinstance(item, _SCALARS))
        with _digests_lock:
            _digests[key] = (held, digest)
            _digests.move_to_end(key)
            while len(_digests) > _DIGESTS_KEPT:
                _digests.popitem(last=False)
    return digest


def _clip_effects(payload: Mapping) -> Iterator[object]:
    """The effects of every video clip in a project dictionary, nested sequences' included."""
    if not isinstance(payload, Mapping):
        return
    groups = [payload.get('video_tracks')]
    state = payload.get('studio_state')
    nests = state.get(NESTS) if isinstance(state, Mapping) else None
    if isinstance(nests, Mapping):
        groups += [record.get('video_tracks') for record in nests.values() if isinstance(record, Mapping)]
    for tracks in groups:
        for track in tracks if isinstance(tracks, (list, tuple)) else ():
            clips = track.get('clips') if isinstance(track, Mapping) else None
            for clip in clips if isinstance(clips, (list, tuple)) else ():
                if isinstance(clip, Mapping):
                    yield clip.get('effects')


def has_puppet(payload: Mapping) -> bool:
    return any(binding(effects) is not None for effects in _clip_effects(payload))


def referenced_docs(payload: Mapping) -> set[str]:
    """The documents the clips show now; an undo history's older documents are not among them."""
    return {found['doc'] for found in map(binding, _clip_effects(payload)) if found is not None}
