"""Give an ordinary project its managed captions back.

Commands without a managed form (a bulk style, a whole translation) and old
readers borrow the live caption list. Every later edit of that session then
compares and copies all captions. Once the document is at rest, ``prepare``
captures it off the GUI thread and ``take`` makes that capture the document.

Nothing proves that no one kept a borrowed caption. ``take`` finds the ones
still referenced and remembers their content; ``SaveOwner.watched_change``
compares them before each edit and save and puts a late write into the document.
"""
from __future__ import annotations

import marshal
from dataclasses import dataclass, replace
from operator import is_
from sys import getrefcount

from .document_read import EDIT_JOURNAL_KEY, FieldDirectory
from .edit_journal import compact_graph
from .save_ownership import MUTABLE_FIELDS

SMALLEST = 64               # fewer captions: copying them all costs nothing worth a second thread
WATCH_LIMIT = 1500          # more captions still in use elsewhere: not at rest
LIVE_VALUE_BYTES = 64_000   # a larger setting is compared by the owner of its command, as a save does
_BANKS = ('studio_state', 'generation_metadata')


@dataclass(frozen=True)
class Prepared:
    revision: int
    root: object
    cues: list
    content: list
    evidence: dict
    same_order: bool
    leftover: list              # the old document, see ``discard``


def wanted(project):
    attrs = vars(project)
    owner, runtime = attrs.get('_formal_owner'), attrs.get('_studio_state_runtime')
    return bool(owner is not None and owner.legacy and owner.studio_bound and runtime is not None
                and runtime._active is None and not attrs.get('_caption_preview_active')
                and attrs.get('render_settings', {}).get('_cue_domain') == 'timeline' and len(project.cues) >= SMALLEST)


def prepare(project, revision):
    """Worker thread. The caller checks that ``revision`` is still the latest when it takes the result."""
    from ..timeline.caption_revision import CaptionRevision
    cues = project.cues
    try:
        root = CaptionRevision.capture(project, journal_blob=False)     # ``take`` hands the history over
        if root is None:
            return None
        ordered = sorted(cues, key=lambda cue: cue.start_ms)         # the table's order, document order on a tie
        same = root.tree.original_order is None and all(
            a.id == b.id for a, b in zip(ordered, root.tree.query_range(float('-inf'), float('inf'))))
        root.identities()
        return Prepared(revision, root, cues, marshal.loads(root.wire_cues), dict(project.asr_evidence), same, [])
    except (RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return None             # edited while it was read


def discard(prepared):
    """Worker thread. Free the old document a little at a time: in one piece it held every thread for 100 ms."""
    import time
    # ``(value, references it may have)``: this function's own two, plus the one holder each
    # top-level value is known to keep (``prepared.cues``, ``prepared.content``, the store's memo).
    # A value found inside has no known holder. 2026-12-07: it was allowed one too, so the edit
    # history still held by the undo stack (the same dictionary as in the old settings) was
    # emptied; the next undo then saved a history without steps and the next edit raised KeyError.
    stack = [(item, 3) for item in (prepared.cues, *prepared.leftover)]
    prepared.leftover.clear()
    while stack:
        item, allowed = stack.pop()
        # A FieldDirectory can still own a released evidence bank. Calling
        # its public popitem() would decode files and mutate aliased data.
        # Only dismantle plain containers. Drop wrappers by reference.
        if type(item) in (dict, list) and len(item) > 400 and getrefcount(item) <= allowed:
            while item:
                for _ in range(min(200, len(item))):
                    item.popitem() if isinstance(item, dict) else item.pop()
                time.sleep(.001)
        elif type(item) is dict and getrefcount(item) <= allowed:
            while item:
                stack.append((item.popitem()[1], 2))
        del item


def _referenced(cues):
    """Captions that something besides ``cues`` still holds (or holds one of their values)."""
    probe = [object()]
    base = next(getrefcount(item) for item in probe)
    return [cue for cue in cues if getrefcount(cue) > base
            or getrefcount(cue.transform) > 2 or getrefcount(cue.appearance_override) > 2]


def _unshared(attrs, owner):
    for name in _BANKS:
        bank = owner.banks.get(name)
        if bank is not None:
            vars(bank).pop('read_view', None)        # read-only, and it points back at its directory
        released = bank is not None and bank.released is attrs.get(name)
        if name not in attrs or getrefcount(attrs[name]) > 2+released or bank is not None and getrefcount(bank) > 3:
            return False
    return True


def take(project, prepared, store, rebind):
    """GUI thread. ``rebind(runtime)`` points every view at the new captions. Returns an outcome word."""
    attrs = vars(project)
    owner, runtime = attrs['_formal_owner'], attrs['_studio_state_runtime']
    cues, root = attrs.get('cues'), prepared.root
    if not wanted(project) or runtime.revision != prepared.revision or cues is not prepared.cues:
        return 'changed'
    if [vars(cue) for cue in cues] != prepared.content:
        return 'changed'
    evidence = attrs.get('asr_evidence') or {}
    if len(evidence) != len(prepared.evidence) or not all(map(is_, evidence.values(), map(prepared.evidence.get, evidence))):
        return 'changed'
    attrs.pop('_caption_evidence_view', None)        # a read-only view of the old directories
    if not _unshared(attrs, owner):
        return 'in use'         # someone may still write to a whole dictionary
    plain = {name: attrs.pop(name) for name in _BANKS}
    prepared.leftover.extend((plain, owner.banks, prepared.content, attrs.get('_caption_revision'), getattr(store, '_manual_cue_memo', None)))
    del attrs['cues']
    attrs.pop('_caption_view_state', None)
    attrs['_caption_revision'] = root
    owner.legacy, owner.banks = False, {}
    for name, values in plain.items():
        bank = owner.banks[name] = FieldDirectory(root, name, owner)
        if name == 'studio_state' and EDIT_JOURNAL_KEY in values:
            bank[EDIT_JOURNAL_KEY] = compact_graph(values[EDIT_JOURNAL_KEY])
        blobs = bank.blobs
        for key, value in values.items():
            # The object itself stays the live value: a panel may hold it.
            if (isinstance(value, (dict, list)) and key not in bank.structural and key != EDIT_JOURNAL_KEY
                    and len(blobs.get(key, b'')) <= LIVE_VALUE_BYTES):
                dict.__setitem__(bank, key, value)
                bank.live[key] = value
                bank.signatures[key] = blobs.get(key)
    owner.exposed = set(MUTABLE_FIELDS) - {'cues', *_BANKS}
    owner.field_signatures, owner._last_pin, owner._evidence = {}, None, {}
    owner.know_evidence('root', root, evidence)
    frozen = store._persistence
    owner.publish(replace(frozen, cues=root.tree))
    rows = getattr(store, '_evidence_rows', None) or {}
    if (frozen.asr_evidence is getattr(store, '_evidence_frozen', None) and len(rows) == len(evidence)
            and all((hit := rows.get(key)) is not None and hit[0] is row for key, row in evidence.items())):
        owner.know_evidence('pin', frozen.asr_evidence, evidence)
    runtime.adopt_caption_root(project, root)
    store._cues = store._timeline_cues = root.tree
    store._manual_cue_memo = {}
    store._qc_base_current = False
    store.render = replace(store.materialize_render(), cues=(), timeline_cues=root.tree)
    rebind(runtime)
    held = _referenced(cues)
    if len(held) > WATCH_LIMIT:
        owner.retire()
        attrs['cues'] = cues
        runtime.reindex_cues(project)
        rebind(runtime)
        return 'in use'
    owner.watched = [(cue, marshal.dumps(vars(cue), 2)) for cue in held]
    return 'taken'
