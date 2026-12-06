from dataclasses import dataclass, replace
import random

from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost


@dataclass(frozen=True)
class Row:
    id: str
    speaker_id: str
    start_ms: int
    end_ms: int

    def with_interval(self, start_ms, end_ms):
        return replace(self, start_ms=start_ms, end_ms=end_ms)


def test_random_overlaps_repeated_cuts_and_stable_id_index():
    rng = random.Random(8109)
    rows = [Row(str(i), str(i % 3), i*10, i*10+rng.randint(2, 320)) for i in range(730)]
    rng.shuffle(rows)
    tree = CaptionTree.capture(rows)
    original = tree
    assert list(tree) == rows
    for _ in range(34):
        start = rng.randrange(0, 6800)
        end = start + rng.randrange(1, 125)
        def trim(row):
            a = min(row.start_ms, start)
            b = row.end_ms - (end-start) if row.end_ms > end else start
            return [row.with_interval(a, b)] if a < b else []
        expected = []
        for row in rows:
            if row.speaker_id == '1' or row.end_ms <= start:
                expected.append(row)
            elif row.start_ms >= end:
                expected.append(row.with_interval(row.start_ms-end+start, row.end_ms-end+start))
            else:
                expected.extend(trim(row))
        rows = sorted(expected, key=lambda c:(c.start_ms,c.end_ms,c.id))
        after, undo, dirty = tree.apply(start, end, {'1'}, trim)
        assert undo is tree and dirty
        tree = after
        assert list(tree) == rows
        assert list(tree.query_range(start, end)) == [c for c in rows if c.start_ms < end and c.end_ms > start]
        for index in range(0, len(rows), 37):
            assert tree.get_by_id(rows[index].id) == rows[index]
            assert tree.row_number(rows[index].id) == index
            assert tree.at_rank(index) == rows[index]
    assert len(original) == 730


def test_suffix_allocations_do_not_scale_with_suffix_size():
    for n in (1000,10000):
        root = CaptionTree.capture(Row(str(i), str(i%2), i*10, i*10+8) for i in range(n))
        cost = EditCost()
        after, before, _ = root.apply(n, 2*n, (), lambda row: (), cost)
        assert cost.visits < 100 and cost.nodes < 100
        assert cost.boundary_rows == 0 and cost.suffix_marks == 2
        assert before.get_by_id(str(n-1)).end_ms - after.get_by_id(str(n-1)).end_ms == n
