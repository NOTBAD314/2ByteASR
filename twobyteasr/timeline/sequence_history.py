"""Private edit deltas. Serializers still see ordinary project records."""
from collections.abc import Sequence
from copy import copy, deepcopy
from dataclasses import dataclass


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Ancestors(Sequence):
    """Newest parent first. All children can safely share the immutable tail."""
    parent: str
    tail: object
    root: str
    depth: int

    @classmethod
    def child(cls, lineage, parent):
        tail = lineage.get(parent, ())
        if not isinstance(tail, cls):
            # Legacy rows can contain duplicates, including the parent.
            tail = tuple(dict.fromkeys(k for k in tail if k != parent))
        return cls(parent, tail, tail[-1] if tail else parent, len(tail) + 1)

    def __len__(self):
        return self.depth

    def __iter__(self):
        node = self
        while isinstance(node, Ancestors):
            yield node.parent
            node = node.tail
        yield from node

    def __getitem__(self, index):
        if index == -1:
            return self.root
        if index == 0:
            return self.parent
        return tuple(self)[index]

    def __eq__(self, other):
        if self is other:
            return True
        if not isinstance(other, (list, tuple, Ancestors)):
            return NotImplemented
        return len(self) == len(other) and all(a == b for a, b in zip(self, other))

    def __hash__(self):
        return hash(tuple(self))

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        # Avoid recursion in transient worker handoffs.
        return list, (tuple(self),)


def clone_sequence(sequence):
    """Segments own scalar fields only. Draft validation mutates candidate data."""
    result = copy(sequence)
    result.segments = [copy(s) for s in sequence.segments]
    result.segment_lineage = {k: v if isinstance(v, Ancestors) else deepcopy(v)
                              for k, v in sequence.segment_lineage.items()}
    result.markers = deepcopy(sequence.markers)
    result.clip_candidates = deepcopy(sequence.clip_candidates)
    return result


class SequenceEdit:
    """Restore changed segment IDs and lineage entries against the live side."""

    @classmethod
    def pair(cls, before, after):
        old = {s.id: s for s in before.segments}
        new = {s.id: s for s in after.segments}
        unique = len(old) == len(before.segments) and len(new) == len(after.segments)
        updated = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
        left, right = before.segment_lineage, after.segment_lineage
        keys = {k for k in left.keys() | right.keys() if left.get(k) != right.get(k)}
        candidates = before.clip_candidates != after.clip_candidates
        left_order, right_order = tuple(old), tuple(new)
        if left_order == right_order:
            right_order = left_order
        return (cls(before, updated, keys, candidates, left_order, unique),
                cls(after, updated, keys, candidates, right_order, unique))

    def __init__(self, seq, updated, keys, candidates, order, unique):
        shell = self.shell = copy(seq)
        # The rough-cut command adjusts markers after preflight.
        self.markers = shell.markers = deepcopy(seq.markers)
        shell.clip_candidates = deepcopy(seq.clip_candidates) if candidates else None
        shell.segment_lineage = {k: deepcopy(seq.segment_lineage.get(k)) for k in keys}
        self.order = order
        self.unique = unique
        shell.segments = [copy(s) for s in seq.segments if not unique or s.id in updated]

    def resolve(self, live):
        result = copy(self.shell)
        if self.unique:
            by_id = {s.id: s for s in live.segments}
            by_id.update((s.id, s) for s in self.shell.segments)
            result.segments = [copy(by_id[key]) for key in self.order]
        else:
            result.segments = [copy(s) for s in self.shell.segments]
        result.segment_lineage = {k: v if isinstance(v, Ancestors) else deepcopy(v)
                                  for k, v in live.segment_lineage.items()}
        for key, value in self.shell.segment_lineage.items():
            if value is None:
                result.segment_lineage.pop(key, None)
            else:
                result.segment_lineage[key] = deepcopy(value)
        result.markers = deepcopy(self.markers)
        candidates = self.shell.clip_candidates
        result.clip_candidates = deepcopy(live.clip_candidates if candidates is None else candidates)
        return result

    def journal_view(self, live, now=None):
        """``now``: the sequence as it stands after the edit, whatever a check has done to it since."""
        # Only changed lineage keys need expansion into the legacy list format.
        result = self.resolve(live) if now is None else clone_sequence(now)
        result.segment_lineage = {k: result.segment_lineage[k] for k in self.shell.segment_lineage
                                  if k in result.segment_lineage}
        if self.shell.clip_candidates is None:
            result.clip_candidates = []
        return result.to_dict()
