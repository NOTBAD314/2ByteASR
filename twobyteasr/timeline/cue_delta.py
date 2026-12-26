"""Delta snapshots for commands that replace the project's whole cue list.

``ReplaceCuesCommand`` and ``EditSequenceCommand`` used to keep two deep
copies of every cue and deep-copy the list a third time on each redo/undo
(plus a fourth full copy inside the state transaction). On a 10,000-cue
project that is 200-700 ms and 38-75 MB per undo step.

A :class:`CueListDelta` keeps the two lists' *order* but private copies of
only the rows that differ. Every other entry is the project's own cue object
and is used as an id placeholder: applying a list always resolves such an
entry to the project's *current* object with that id, never to the object
remembered here. That matters because many commands edit cue objects in
place (``SetCueFieldsCommand``, batch timing, style commands...). A shared
reference would otherwise drag later edits into this command's history.

The project never receives an object owned by the delta: private rows are
deep-copied on every apply, exactly like the previous full-list behaviour.

One more writer exists outside the commands: a committing state transaction
reconciles display handoffs and may shorten neighbours of the edited cues
in place. The old full-list restore silently reverted those neighbours on
the next undo/redo. :func:`tracking_handoffs` observes that step and adopts
each touched neighbour into the delta (with its value *before* the touch),
so the delta keeps restoring the same rows the full copy did.
"""

from __future__ import annotations

import copy
from contextlib import contextmanager

_HANDOFF_HOOK = "_journal_handoff_capture"


class CueListDelta:
    __slots__ = ("before", "after", "private", "full", "_positions")

    def __init__(self, live, replacement) -> None:
        live = list(live)
        replacement = list(replacement)
        before_by_id = {cue.id: cue for cue in live}
        after_ids = [cue.id for cue in replacement]
        after_id_set = set(after_ids)
        self._positions: dict[int, dict[str, int]] = {}
        # Duplicate ids cannot be resolved by id. Keep the exact historical
        # behaviour (the transaction rejects the duplicate and rolls back).
        self.full = len(before_by_id) != len(live) or len(after_id_set) != len(after_ids)
        if self.full:
            self.private: set[str] = set(before_by_id) | after_id_set
            self.before = copy.deepcopy(live)
            self.after = copy.deepcopy(replacement)
            return
        private: set[str] = set()
        after = []
        for row in replacement:
            old = before_by_id.get(row.id)
            if old is None or (old is not row and old != row):
                private.add(row.id)
                after.append(copy.deepcopy(row))
            else:
                after.append(old)
        before = []
        for cue in live:
            if cue.id in private or cue.id not in after_id_set:
                private.add(cue.id)
                before.append(copy.deepcopy(cue))
            else:
                before.append(cue)
        self.private = private
        self.before = before
        self.after = after

    @property
    def changed(self) -> bool:
        return bool(self.private) or [c.id for c in self.before] != [c.id for c in self.after]

    def owns(self, rows) -> bool:
        return rows is self.before or rows is self.after

    def _index(self, rows) -> dict[str, int]:
        found = self._positions.get(id(rows))
        if found is None:
            found = self._positions[id(rows)] = {cue.id: index for index, cue in enumerate(rows)}
        return found

    def private_rows(self, rows):
        """The privately stored rows of one list, in list order."""
        if self.full:
            return list(rows)
        index = self._index(rows)
        return [rows[position] for position in sorted(
            index[key] for key in self.private if key in index)]

    def affected(self, rows, live) -> set[str]:
        """Ids whose value differs between the project now and ``rows``."""
        live_by_id = {cue.id: cue for cue in live}
        if self.full:
            target = {cue.id: cue for cue in rows}
            return {key for key in set(live_by_id) | set(target)
                    if live_by_id.get(key) != target.get(key)}
        index = self._index(rows)
        result = set()
        for key in self.private:
            position = index.get(key)
            if live_by_id.get(key) != (rows[position] if position is not None else None):
                result.add(key)
        return result

    def materialize(self, rows, live) -> list:
        """A new project list for ``rows``: private rows copied, the rest shared."""
        if self.full:
            return copy.deepcopy(rows)
        live_by_id = {cue.id: cue for cue in live}
        private = self.private
        result = []
        for row in rows:
            if row.id in private:
                result.append(copy.deepcopy(row))
                continue
            current = live_by_id.get(row.id)
            # A missing id means the history was not replayed in order; the
            # remembered object is then the best available value.
            result.append(current if current is not None else copy.deepcopy(row))
        return result

    def adopt(self, cue) -> None:
        """Start restoring ``cue`` (its current value) on every later apply."""
        if self.full or cue.id in self.private:
            return
        base = copy.deepcopy(cue)
        for rows in (self.before, self.after):
            position = self._index(rows).get(cue.id)
            if position is not None:
                rows[position] = base
        self.private.add(cue.id)


@contextmanager
def tracking_handoffs(project, delta: CueListDelta | None):
    """Adopt cues a committing transaction's handoff reconciliation edits in place.

    Yields the ``(cue, end_ms, transform)`` values seen before each edit so a
    caller that owns rollback can put them back when the transaction fails.
    """
    attrs = vars(project)
    previous = attrs.get(_HANDOFF_HOOK)
    touched: list[tuple[object, int, object]] = []

    def capture(index, cue, values):
        if previous is not None:
            previous(index, cue, values)
        touched.append((cue, cue.end_ms, cue.transform))
        if delta is not None:
            delta.adopt(cue)

    attrs[_HANDOFF_HOOK] = capture
    try:
        yield touched
    finally:
        if previous is None:
            attrs.pop(_HANDOFF_HOOK, None)
        else:
            attrs[_HANDOFF_HOOK] = previous


@contextmanager
def owned_timing_rollback(project, cue_ids):
    """Rollback for a timing-only, in-place edit with ``snapshot_cues=False``.

    Batch timing changes only ``start_ms`` / ``end_ms`` of its targets, and on undo
    puts their hand-off note back in a new ``transform`` (a committing transaction
    may also replan display handoffs in place). Keeping
    those few values replaces a deep copy of every target cue -- the whole
    project for "shift all subtitles" -- inside the state transaction.
    """
    keys = set(cue_ids)
    timings = [(cue, cue.start_ms, cue.end_ms, cue.transform) for cue in project.cues if cue.id in keys]
    with tracking_handoffs(project, None) as touched:
        try:
            yield
        except BaseException:
            for cue, end_ms, transform in reversed(touched):
                cue.end_ms, cue.transform = end_ms, transform
            for cue, start_ms, end_ms, transform in timings:
                cue.start_ms, cue.end_ms, cue.transform = start_ms, end_ms, transform
            from ..projects.studio_runtime_state import state_for

            state_for(project).reindex_cues(project)
            raise


@contextmanager
def owned_cue_rollback(project, delta: CueListDelta | None):
    """Rollback for ``snapshot_cues=False`` whole-list replacements.

    The command builds a *new* list and never edits the previous one, so a
    failed transaction is undone by putting the previous list object back and
    reverting the in-place handoff edits made before the failure.
    """
    previous = project.cues
    with tracking_handoffs(project, delta) as touched:
        try:
            yield
        except BaseException:
            for cue, end_ms, transform in reversed(touched):
                cue.end_ms, cue.transform = end_ms, transform
            project.cues = previous
            from ..projects.studio_runtime_state import state_for

            state_for(project)
            raise
