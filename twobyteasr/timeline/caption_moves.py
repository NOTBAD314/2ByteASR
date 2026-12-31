"""Many cuts, one move: caption word times that a row of cuts only shifted.

A cut moves every later caption, and ``shift_caption`` reads that caption's words, checks them and
writes them back moved. Doing that cut by cut costs cuts times captions: 733 cuts on 3000 captions
held the window for half a minute (2026-12-22).

What ``shift_caption`` reads depends on the caption's own text, words and clock, never on where the
caption stands. So once it gives back exactly the words that are stored, every further move is only an
addition, and all of them can be made at once. A caption is still moved cut by cut while that is not so:

- its first move may rewrite the words (a word source that is gone, words found again in the evidence);
- a word that ends up before zero fails the next check, so it matters at which cut that happens.

Times that are not whole milliseconds need no rule: moving toward zero loses nothing in a float.
"""
from __future__ import annotations

from bisect import bisect_left, insort
import marshal

from .caption_interval_tree import _walk, addresses_of, first_address_from
from .studio_caption_timeline import KEY, _words, shift_caption
from ..recognition.cue_word_alignment import AlignedWord


def _settled(mini, cue):
    """Every further move of this caption only adds to its times."""
    timeline = mini.studio_state.get(KEY)
    receipt = timeline.get('instances', {}).get(cue.id) if isinstance(timeline, dict) else None
    if not isinstance(receipt, dict) or receipt.get('text') != cue.text or 'words' not in receipt:
        return False
    words, reason = _words(mini, cue)
    return words == receipt['words'] and reason == receipt.get('word_alignment')


def _move_at_once(mini, cue, delta):
    """The whole move of a settled caption; False (nothing changed) when a word would pass zero."""
    receipt = mini.studio_state[KEY]['instances'][cue.id]
    if any(word['start_ms'] + delta < 0 for word in receipt['words']):
        return False
    # Settled: reading the words again would give these very ones.
    words = [{name: word[name] for name in AlignedWord.__dataclass_fields__} for word in receipt['words']]
    shift_caption(mini, cue, delta, known=(words, receipt.get('word_alignment')))
    return True


def _delta(step, row):
    """How far this step moves this row."""
    moved = row is not None and row.start_ms >= step.end > step.start and row.speaker_id not in step.locked
    return step.start - step.end if moved else 0


def _move_step_by_step(mini, identity, steps):
    from .caption_revision import editable
    moved = False
    for step in steps:
        row = step.parent.tree.get_by_id(identity)
        if delta := _delta(step, row):
            shift_caption(mini, editable(row), delta)
            moved = True
    return moved


def rewritten(step):
    """IDs whose row or words this step wrote itself; no move can be carried across it."""
    return {*step.boundaries, *getattr(step, 'splice_ids', ()), *getattr(step, 'split_ids', ())}


def beside(step):
    """The caption a step put another one next to: its own data is as it was, its address in the tree is new."""
    if len(getattr(step, 'splice_ids', ())) != 1:
        return set()
    return {key for key, _ in marshal.loads(step.splice_operations)} - step.splice_ids


def move_one(mini, identity, steps):
    """Move one caption through ``steps``, oldest first; none of them wrote the caption itself.
    Tells whether any of them moved it."""
    from .caption_revision import editable
    last = steps[-1].tree.get_by_id(identity) if steps else None
    if last is None:                    # deleted on the way
        return _move_step_by_step(mini, identity, steps)
    changed, moved = True, False
    for step in steps:
        row = step.parent.tree.get_by_id(identity)
        if changed:
            total = last.start_ms - row.start_ms
            if not total:
                return moved
            if _settled(mini, editable(row)) and _move_at_once(mini, editable(row), total):
                return True
            changed = False
        if delta := _delta(step, row):
            shift_caption(mini, editable(row), delta)
            changed = moved = True
    return moved


class CaptionMoves:
    """Every caption of a document, moved through ``steps`` in order.

    A caption that is not settled yet is moved at each cut before it. A settled one waits with the row
    it had, and gets its whole move when a step writes or deletes it, or at the end.

    ``settled``: captions known to be settled at the start (this same attribute of an earlier replay)."""

    def __init__(self, mini, tree, steps, settled=()):
        self.mini, self.steps = mini, steps
        self.settled = set(settled)
        self.waiting = {}               # id: (row before its first pending move, number of that step)
        self.places = {}                # id: (speaker, address) of the captions that do not wait
        self.lanes = {}                 # speaker: [(address, id)] of those, in time order; may hold old places
        for lane, node in tree.lanes.items():
            self.lanes[lane] = list(addresses_of(node))
            self.places.update((identity, (lane, address)) for address, identity in self.lanes[lane])

    def _arrive(self, identity, index):
        from .caption_revision import editable
        first, since = self.waiting.pop(identity)
        step = self.steps[index]
        row = step.parent.tree.get_by_id(identity)
        if not _move_at_once(self.mini, editable(first), row.start_ms + _delta(step, row) - first.start_ms):
            self.settled.discard(identity)
            _move_step_by_step(self.mini, identity, self.steps[since:index + 1])

    def cut(self, index):
        """The moves of step ``index``, before what it wrote itself."""
        step = self.steps[index]
        if step.end > step.start:
            for lane, node in step.parent.tree.lanes.items():
                if node is None or lane in step.locked:
                    continue
                for row in _walk(node, step.start, step.end):
                    if row.id in self.waiting and step.start <= row.start_ms and row.end_ms <= step.end:
                        self._arrive(row.id, index)         # deleted here: it keeps the times it had
                self._move_later(lane, first_address_from(node, step.end), index)
        for identity in rewritten(step):
            if identity in self.waiting:
                self._arrive(identity, index)
            self.settled.discard(identity)

    def _move_later(self, lane, address, index):
        from .caption_revision import editable
        rows = self.lanes.get(lane)
        if address is None or not rows:
            return
        at = bisect_left(rows, (address,))
        later = dict.fromkeys(rows[at:])
        del rows[at:]
        step = self.steps[index]
        for place in later:
            identity = place[1]
            row = step.parent.tree.get_by_id(identity) if self.places.get(identity) == (lane, place[0]) else None
            if row is None:
                continue
            cue = editable(row)
            if identity in self.settled or _settled(self.mini, cue):
                self.settled.add(identity)
                self.waiting[identity] = row, index
                del self.places[identity]
            else:
                shift_caption(self.mini, cue, step.start - step.end)
                rows.append(place)

    def written(self, index):
        """What step ``index`` wrote is in the state: its captions start again from there."""
        step = self.steps[index]
        tree = step.tree
        for identity in rewritten(step) | (beside(step) - self.waiting.keys()):
            place = tree.place_of(identity)
            if place is None:
                self.places.pop(identity, None)
            elif self.places.get(identity) != place:
                self.places[identity] = place
                insort(self.lanes.setdefault(place[0], []), (place[1], identity))

    def finish(self):
        for identity in tuple(self.waiting):
            self._arrive(identity, len(self.steps) - 1)
