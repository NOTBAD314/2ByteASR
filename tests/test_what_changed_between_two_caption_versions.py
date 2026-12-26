"""長片用「版本」存字幕：兩版之間哪幾句變了、讀某一列時間、復原時保留使用者另外改的東西，都要和直接比對整份資料一樣。"""
import copy
import random

import pytest

from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost
from twobyteasr.timeline.caption_revision import ChangedIds, TimeColumn, TimelineRowNumbers, TimelineRows, TreeLookup, _merge_borrowed
from twobyteasr.projects.studio_revisions import RenderCueDTO
from twobyteasr.projects.studio_project import StudioCue

MISSING = object()


def captions(pick, count):
    found, at = [], 0
    for n in range(count):
        at += pick.choice((0, 30, 700, 2000))
        found.append(StudioCue(f"c{n}", at, at + pick.choice((300, 1500, 4000)), f"第 {n} 句", speaker_id=f"S{pick.randrange(3)}", appearance_override=pick.choice(({}, dict(bold=True)))))
    return sorted(found, key=lambda c: (c.start_ms, c.end_ms, c.id))


def tree(rows):
    return CaptionTree.capture(RenderCueDTO.capture(c) for c in rows)


@pytest.mark.parametrize("seed", range(25))
def test_views_read_like_the_plain_list(seed):
    pick = random.Random(seed)
    plain = captions(pick, pick.randrange(1, 90))
    made, size = tree(plain), len(plain)
    starts, names, rows, timed = TimeColumn(made, "start_ms"), TimeColumn(made, "id"), TimelineRows(made), TimelineRows(made, chronological=True)
    assert len(starts) == len(rows) == len(timed) == size
    assert list(rows) == list(timed) == plain
    for at in range(-size, size):
        assert (starts[at], names[at], rows[at], timed[at]) == (plain[at].start_ms, plain[at].id, plain[at], plain[at])
    for _ in range(40):
        part = slice(*(pick.choice([None, pick.randrange(-size - 2, size + 3)]) for _ in "ab"), pick.choice([None, 1, 1, 2, 3, -1]))
        assert starts[part] == tuple(c.start_ms for c in plain[part]) and rows[part] == timed[part] == plain[part], part
    for wrong in (size, -size - 1):
        for view in (starts, rows, timed):
            with pytest.raises(IndexError):
                view[wrong]
    look, numbers = TreeLookup(made), TimelineRowNumbers(made)
    assert dict(look) == {c.id: c for c in plain} and dict(numbers) == {c.id: n for n, c in enumerate(plain)}
    assert "nobody" not in look and look.get("nobody") is None and plain[0].id in look
    mine = rows[0]
    mine.text, mine.appearance_override = "改掉", dict(other=1)
    assert rows[0] == plain[0], "讀出來的是副本，改它不會動到版本"


@pytest.mark.parametrize("seed", range(40))
def test_the_changed_lines_are_exactly_the_different_ones(seed):
    pick = random.Random(seed)
    before = captions(pick, pick.randrange(1, 60))
    after = copy.deepcopy(before)
    for _ in range(pick.randrange(0, 6)):
        kind = pick.choice(("text", "time", "gone", "new", "style"))
        if kind == "new" or not after:
            at = pick.randrange(0, 50_000)
            after.append(StudioCue(f"n{pick.random()}", at, at + 500, "新的", speaker_id="S0"))
            continue
        row = pick.choice(after)
        if kind == "text":
            row.text += "！"
        elif kind == "time":
            row.start_ms, row.end_ms = row.start_ms + 7, row.end_ms + 7
        elif kind == "style":
            row.appearance_override = dict(size=9)
        else:
            after.remove(row)
    old, new = {c.id: c for c in before}, {c.id: c for c in after}
    different = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
    after.sort(key=lambda c: (c.start_ms, c.end_ms, c.id))
    for a, b in ((before, after), (after, before)):
        changed = ChangedIds(tree(a), tree(b))
        assert sorted(changed) == sorted(different) and len(changed) == len(different)
        assert {key for key in old.keys() | new.keys() if key in changed} == different and "nobody" not in changed
        assert changed.union({"more"}) == different | {"more"} and changed & {*old} == different & {*old}


def test_moving_everything_after_a_cut_counts_as_changed():
    plain = captions(random.Random(5), 80)
    before = tree(plain)
    start, end = plain[20].start_ms, plain[20].start_ms + 400
    after, _removed, _ranges = before.apply(start, end, frozenset(), lambda row: [], EditCost())
    changed = set(ChangedIds(before, after))
    assert {c.id for c in plain if c.start_ms >= end} <= changed and not {c.id for c in plain if c.end_ms <= start} & changed
    for c in plain:
        if c.start_ms >= end:
            row = after.get_by_id(c.id)
            assert (row.start_ms, row.end_ms, row.text) == (c.start_ms - 400, c.end_ms - 400, c.text)


@pytest.mark.parametrize("seed", range(60))
def test_undo_keeps_other_changes_made_in_the_meantime(seed):
    """``old`` 是編輯當時、``live`` 是現在（使用者又改了別的）、``target`` 是復原要回去的樣子。"""
    pick = random.Random(seed)
    names = "abcdef"

    def some(start):
        found = dict(start)
        for name in names:
            action = pick.randrange(6)
            if action == 0:
                found.pop(name, None)
            elif action == 1:
                found[name] = pick.randrange(100, 104)
        return found
    first = {name: pick.randrange(5) for name in names if pick.random() < .7}
    old, live, target = {"flat": first, "deep": dict(inner=first)}, *(dict(flat=(x := some(first)), deep=dict(inner=dict(x))) for _ in "ab")
    kept = copy.deepcopy((old, live, target))
    result = _merge_borrowed(old, live, target)
    assert (old, live, target) == kept
    assert result["flat"] == result["deep"]["inner"]
    for name in names:
        was, now, back = (side["flat"].get(name, MISSING) for side in (old, live, target))
        got = result["flat"].get(name, MISSING)
        if now == was:
            assert got == back, "使用者沒動過的，照復原的結果"
        elif back == was or back is MISSING and was is MISSING:
            assert got == now, "復原沒有要動的，留下使用者後來改的"
        elif back is not MISSING:
            assert got == back, "兩邊都動了，以復原為準"


def test_undo_wins_when_a_value_is_not_made_of_parts():
    assert _merge_borrowed([1], [1, 2], [0]) == [0] and _merge_borrowed("a", "b", "a") == "b" and _merge_borrowed("a", "a", "c") == "c"
    assert _merge_borrowed(dict(a=1), dict(a=1, b=2), [3]) == [3]
