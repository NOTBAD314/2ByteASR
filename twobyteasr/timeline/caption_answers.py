"""Answers over all captions of a revision, made from the revision next to it.

Selecting a caption asks which captions there are, which show no translation and which
looks they have. A text edit handed those answers on; a cut (W, Q) did not, so the first
selection after every cut and its undo read all captions again, and each revision in the
undo list kept a copy of its own.

An answer is now made from the nearest revision that has one, in either direction: an undo
goes back over the few captions its edit touched. Only the opened document and the last
few revisions asked keep theirs.
"""
from __future__ import annotations

import json
from collections import deque
from itertools import islice
from weakref import ref

from .studio_edit_sequence import source_cue_id_of

KEEP = 4        # revisions of one document, besides the opened one, that keep an answer
REACH = 12      # edits between two revisions: further apart, reading the captions once is cheaper
_MISSING = object()


def carried(root, name, whole, step):
    """``name`` at ``root``. ``step(edit, old, new, value)`` moves an answer from ``old`` to ``new``.

    One of the two is ``edit``, the other what it started from. ``None`` from a step: this
    one can only be read whole."""
    held = vars(root).get(name, _MISSING)
    if held is not _MISSING:
        return held
    value, route = None, _route(root, name)
    if route:
        value = vars(route[0]).get(name)
        for old, new in zip(route, route[1:]):
            if value is None:
                break
            value = step(new if new.parent is old else old, old, new, value)
    if value is None:
        value = whole(root)
    _keep(root, name, value)
    return value


def _lineage(node, reach=REACH):
    """``node`` and what it was made from; steps that keep every caption cost nothing."""
    while node is not None:
        yield node
        reach -= not node.same_captions
        if reach < 0:
            return
        node = node.parent


def _route(root, name):
    """Neighbouring revisions from the nearest one with an answer to ``root``."""
    up = []
    for node in _lineage(root):
        up.append(node)
        if name in vars(node):
            break
    best = up[::-1] if name in vars(up[-1]) else None
    place = {id(node): index for index, node in enumerate(up)}
    base = vars(root).get('base') or root
    for held in tuple(vars(base).get('_answered', {}).get(name, ())):
        other = held()
        if other is None or name not in vars(other):
            continue
        down = []
        for node in _lineage(other):
            down.append(node)
            if id(node) in place:
                if best is None or len(down)+place[id(node)] < len(best):
                    best = down+up[:place[id(node)]][::-1]
                break
    return best


def _keep(root, name, value):
    vars(root)[name] = value
    base = vars(root).get('base') or root
    if base is root:
        return
    recent = vars(base).setdefault('_answered', {}).setdefault(name, deque())
    recent.append(ref(root))
    while len(recent) > KEEP:
        old = recent.popleft()()
        if old is not None:
            vars(old).pop(name, None)


# ---- what one edit touched

def touched(edit):
    """IDs the edit took away, wrote or made. A caption that only moved is none of these."""
    known = vars(edit).get('_touched')
    if known is None:
        known = set(getattr(edit, 'splice_ids', None) or getattr(edit, 'split_ids', ()))
        if edit.start != edit.end:
            known.update(edit.boundaries)
            known.update(row.id for row in edit.parent.tree.query_range(edit.start, edit.end)
                         if row.speaker_id not in edit.locked)
        vars(edit)['_touched'] = known = frozenset(known)
    return known


def translated_anew(edit):
    """IDs whose own translation the edit may have written or taken away."""
    change = edit.metadata_patch
    if change is None:
        return ()
    ids = set(getattr(change, 'changed_ids', change.added_ids))
    ids.update(row.id for row in getattr(change, 'removed', ()))
    return ids


# ---- which captions, in document order

def _leaves(node):
    stack, offsets = [node], [0]
    while stack:
        node, offset = stack.pop(), offsets.pop()
        if node is None:
            continue
        offset += node.lazy_offset_ms
        if node.entries is not None:
            yield node.entries, offset
        else:
            stack += (node.right, node.left)
            offsets += (offset, offset)


def _document(tree):
    """``(caption ID, speaker ID)`` in document order. No row is copied to its new time for it."""
    if tree.original_order is None:
        lanes = [[(row.start_ms+offset, row.end_ms+offset, row.id, row.speaker_id)
                  for entries, offset in _leaves(node) for _, row in entries] for node in tree.lanes.values()]
        if len(lanes) == 1:
            return tuple((key, speaker) for _, _, key, speaker in lanes[0])
        return tuple((key, speaker) for _, _, key, speaker in sorted(row for lane in lanes for row in lane))
    speakers = {row.id: row.speaker_id for node in tree.lanes.values() for entries, _ in _leaves(node) for _, row in entries}
    edits, below = [], tree
    while hasattr(below.original_order, 'before'):
        edits.append(below.original_order)
        below = below.original_order.before
    order = [key for key, _ in _document(below)] if below.original_order is None else list(below.original_order)
    for edit in reversed(edits):
        order[edit.index:edit.index+1] = edit.children
    return tuple((key, speakers[key]) for key in order)


def _replacements(edit):
    """The places in the document an edit gave to other captions, the first one first."""
    found, tree, stop = [], edit.tree, edit.parent.tree
    while tree.original_order is not stop.original_order:
        order = tree.original_order
        if not hasattr(order, 'before'):
            return None
        found.append(order)
        tree = order.before
    return found[::-1]


def _order_step(pick):
    def step(edit, old, new, value):
        if edit.same_captions:
            return value
        if edit.start != edit.end:
            return _over_cut(edit, old, new, value, pick)
        places = _replacements(edit)
        if places is None:
            return None

        def item(tree, key):
            row = tree.get_by_id(key)
            return pick(key, row.speaker_id if row is not None else '')      # '': a later place takes it away again
        if new is edit:
            for place in places:
                value = value[:place.index]+tuple(item(new.tree, key) for key in place.children)+value[place.index+1:]
        else:
            for place in reversed(places):
                value = value[:place.index]+(item(new.tree, place.parent),)+value[place.index+len(place.children):]
        for key in touched(edit):
            a, b = old.tree.get_by_id(key), new.tree.get_by_id(key)
            if a is not None and b is not None and a.speaker_id != b.speaker_id:
                rank = new.tree.original_ranks[key] if new.tree.original_ranks is not None else new.tree.row_number(key)
                if (own := pick(key, b.speaker_id)) != value[rank]:
                    value = value[:rank]+(own,)+value[rank+1:]
        return value if len(value) == len(new.tree) else None
    return step


def _over_cut(edit, old, new, value, pick):
    """Everything before and after the cut keeps its order; what lies at the cut is read again."""
    long, short = edit.parent.tree, edit.tree
    if long.original_order is not None or short.original_order is not None or edit.locked.intersection(long.lanes):
        return None
    start, end = edit.start, edit.end
    # What was cut into may begin later than the cut now: at its first whole word.
    at_cut = [(long.get_by_id(key), short.get_by_id(key)) for key in touched(edit)]
    at_cut = [pair for pair in at_cut if pair[0] is None or pair[0].start_ms < end]
    first = min([start, *(row.start_ms for row, _ in at_cut if row is not None)])
    last = max([start, *(row.start_ms for _, row in at_cut if row is not None)])
    # No caption beyond ``last`` was touched: in the longer document they lie ``end-start`` later.
    rest = (long if new is edit else short).starts_before(last+1 + (end-start if new is edit else 0))
    tree, last = (short, last) if new is edit else (long, last+end-start)
    head = tree.starts_before(first)
    near = tuple(pick(row.id, row.speaker_id) for row in tree.query_range(first, last+1) if row.start_ms >= first)
    value = value[:head]+near+value[rest:]
    return value if len(value) == len(new.tree) else None


def identities(root):
    return carried(root, '_identities', lambda node: _document(node.tree), _order_step(lambda key, speaker: (key, speaker)))


def caption_ids(root):
    return carried(root, '_caption_ids', lambda node: tuple(key for key, _ in identities(node)),
                   _order_step(lambda key, speaker: key))


# ---- captions made from another one show that one's translation

def derived(root):
    """``{caption ID: the ID it was made from}`` for the captions a cut or split made."""
    def whole(node):
        return {key: source for key in caption_ids(node) if (source := source_cue_id_of(key)) != key}

    def step(edit, old, new, value):
        if edit.same_captions:
            return value
        ids = touched(edit)
        gone = [key for key in ids if key in value and new.tree.get_by_id(key) is None]
        born = {key: source for key in ids if key not in value and (source := source_cue_id_of(key)) != key
                and new.tree.get_by_id(key) is not None}
        if not gone and not born:
            return value
        return {**{key: source for key, source in value.items() if key not in gone}, **born}
    return carried(root, '_derived_ids', whole, step)


def _translated(node):
    """The IDs with a translation of their own, read in one go: asking 100,000 captions one by one takes 0.1 s."""
    from marshal import loads
    base = getattr(node, 'base', None) or node
    found = {key for key, packed in base.translation_view.data.items() if loads(packed)}
    for key, (text, _) in node._translation_changes()[0].items():
        (found.add if text else found.discard)(key)
    return found


def untranslated(root):
    def whole(node):
        have = _translated(node)
        return frozenset(key for key in caption_ids(node)
                         if key not in have and (source_cue_id_of(key) == key or empty(node, key)))

    def empty(node, key):
        text = node.translation_at(key)
        return not (node.translation_at(source_cue_id_of(key)) if text is None else text)

    def step(edit, old, new, value):
        ids = set(() if edit.same_captions else touched(edit))
        flipped = {key for key in translated_anew(edit) if bool(old.translation_at(key)) != bool(new.translation_at(key))}
        if flipped:
            ids |= flipped
            ids.update(key for key, source in derived(new).items() if source in flipped)
        if len(ids)*4 > len(new.tree):
            return None
        out, into = [], []
        for key in ids:
            shown = new.tree.get_by_id(key) is not None and empty(new, key)
            if shown != (key in value):
                (into if shown else out).append(key)
        return value.difference(out).union(into) if out or into else value
    return carried(root, '_untranslated', whole, step)


# ---- how many captions look the same

def face_of(cue, language):
    """What decides how a caption looks in one language, apart from the styles of the project."""
    from ..caption_style.caption_layer_transform import LAYER_KEY, layer_values
    from ..projects.studio_project import StudioCue
    if type(cue) is not StudioCue:
        from .caption_revision import editable
        cue = editable(cue)
    return (cue.style_id, cue.base_preset_id, cue.speaker_id,
            json.dumps(cue.appearance_override, sort_keys=True, ensure_ascii=False) if cue.appearance_override else '',
            cue.transform.get('font_size'),
            json.dumps(layer_values(cue, language), sort_keys=True) if cue.transform.get(LAYER_KEY) else '', language)


def faces(root, language):
    """``{face: (number of captions, the first one's ID)}``; for a translation only captions that have their own."""
    def shows(node, key):
        return language != 'translation' or bool(node.translation_at(key))

    def whole(node):
        # Most captions share the very objects of their look: telling these apart costs a third of comparing
        # what they hold. ``kept``: an object that is gone could leave its address to another one.
        looks, same, kept, found = {}, {}, [], {}
        have = _translated(node) if language == 'translation' else None
        for row in _by_speaker(node):
            if have is not None and row.id not in have:
                continue
            style, preset, speaker, override, transform = (
                row.style_id, row.base_preset_id, row.speaker_id, row.appearance_override, row.transform)
            seen = same.get((style, preset, speaker, id(override), id(transform)))
            if seen is None:
                seen = looks.setdefault((style, preset, speaker, override, transform), [0, row])
                same[style, preset, speaker, id(override), id(transform)] = seen
                kept.append((override, transform))
            seen[0] += 1
        for count, row in looks.values():           # in the order in which each look first appears
            face = face_of(row, language)
            known = found.get(face)
            found[face] = (count, row.id) if known is None else (known[0]+count, known[1])
        return found

    def step(edit, old, new, value):
        ids = {*touched(edit), *translated_anew(edit)}         # a new caption's own look comes with its translation
        if (len(ids)*4 > len(new.tree) or not edit.same_captions and edit.start != edit.end
                and edit.parent.tree.original_order is not None):       # a cut also puts such a document in order of time
            return None
        rank = _rank(new.tree)
        value = dict(value)
        lost = set()
        for key in ids:
            before, after = old.tree.get_by_id(key), new.tree.get_by_id(key)
            left = face_of(before, language) if before is not None and shows(old, key) else None
            now = face_of(after, language) if after is not None and shows(new, key) else None
            if left is not None:
                count, leader = value[left]
                if count > 1:
                    value[left] = count-1, leader
                    if leader == key:
                        lost.add(left)
                else:
                    del value[left]
                    lost.discard(left)
            if now is not None:
                count, leader = value.get(now, (0, key))
                value[now] = count+1, leader
                if now not in lost and leader != key:
                    if new.tree.get_by_id(leader) is None:
                        lost.add(now)           # gone: the next one may be a caption this edit did not touch
                    elif rank(key) < rank(leader):
                        value[now] = count+1, key
        for face in lost:
            leader = _first_with(new, face, language, shows)
            if leader is None:
                return None
            value[face] = value[face][0], leader
        return value
    return carried(root, f'_faces_{language}', whole, step)


def _rank(tree):
    if tree.original_ranks is not None:
        return tree.original_ranks.__getitem__

    def place(key):
        row = tree.get_by_id(key)
        return row.start_ms, row.end_ms, row.id
    return place


def _by_speaker(node, speaker=None):
    """The rows of each speaker in document order. One face belongs to one speaker, so its first caption comes first."""
    tree = node.tree
    if tree.original_order is not None:
        rows = map(tree.get_by_id, caption_ids(node))
        yield from rows if speaker is None else (row for row in rows if row.speaker_id == speaker)
        return
    for lane, root in tree.lanes.items():
        if speaker is None or lane == speaker:
            for entries, _ in _leaves(root):
                for _, row in entries:
                    yield row


def _first_with(node, face, language, shows):
    looks = {}
    for row in _by_speaker(node, face[2]):
        look = row.style_id, row.base_preset_id, row.appearance_override, row.transform
        if look not in looks:
            looks[look] = face_of(row, language) == face
        if looks[look] and shows(node, row.id):
            return row.id
    return None
