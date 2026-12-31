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


def test_the_order_of_the_document_is_read_once_whatever_was_spliced(monkeypatch):
    """A document that is not in the order of time: each splice adds a step to its order."""
    from twobyteasr.timeline import caption_interval_tree as module
    rng = random.Random(77)
    rows = [Row(str(i), str(i % 3), i*10, i*10+30) for i in range(400)]
    rng.shuffle(rows)
    tree, expected, made = CaptionTree.capture(rows), [row.id for row in rows], 0
    for _ in range(30):
        key = expected[rng.randrange(len(expected))]
        row = tree.get_by_id(key)
        kind = rng.randrange(3)
        if kind == 0:
            born = ()
        elif kind == 1:
            born = (row.with_interval(row.start_ms, row.end_ms+5),)
        else:
            made += 1
            born = (row.with_interval(row.start_ms, row.start_ms+4), Row(f'n{made}', row.speaker_id, row.start_ms+4, row.end_ms))
        tree = tree.replace_row(key, born, EditCost())
        at = expected.index(key)
        expected[at:at+1] = [item.id for item in born]
        assert list(tree.original_order) == expected
        assert [row.id for row in tree] == expected
        assert list(tree) == [tree.get_by_id(key) for key in expected]
    with monkeypatch.context() as m:
        m.setattr(module, '_find', lambda *args: (_ for _ in ()).throw(AssertionError('a search for every caption')))
        assert len(list(tree)) == len(expected)
