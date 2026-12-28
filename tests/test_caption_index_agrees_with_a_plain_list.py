"""字幕索引樹是為了讓長片剪輯夠快；答案必須和「把整份清單重做一遍」完全一樣。

同一串隨機剪輯同時做在樹上和一份普通清單上，每一步都比對所有查詢，也確認舊版本（復原用）沒有被改到。
"""
import random
from dataclasses import dataclass, replace

import pytest

from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost


@dataclass(frozen=True)
class Row:
    id: str
    speaker_id: str
    start_ms: int
    end_ms: int
    text: str = ""

    def with_interval(self, start_ms, end_ms):
        return replace(self, start_ms=start_ms, end_ms=end_ms)


def key(row):
    return row.start_ms, row.end_ms, row.id


def ordered(rows):
    return sorted(rows, key=key)


def rows_for(pick, count, speakers=3):
    rows, at = [], 0
    for number in range(count):
        at += pick.choice((0, 0, 20, 300, 1500))  # 同時開始、重疊、留空都有
        rows.append(Row(f"r{number}", f"S{pick.randrange(speakers)}", at, at + pick.choice((40, 900, 2500, 9000)), f"第 {number} 句"))
    return rows


def agree(tree, document, pick):
    """document 是文件裡的順序；以時間為準的查詢都用排好的那一份。"""
    timed = ordered(document)
    ids = [row.id for row in document]
    assert list(tree) == document and len(tree) == len(document)
    assert tree.max_end_ms == max((row.end_ms for row in document), default=0)
    assert sorted(tree.timing_rows()) == sorted((r.id, r.start_ms, r.end_ms, r.text) for r in document)
    assert tree.get_by_id("不存在") is None
    for wrong in (len(document), -len(document) - 1):
        with pytest.raises(IndexError):
            tree[wrong]
    if not document:
        return
    last = tree.max_end_ms
    for index in {0, 1, len(ids) - 1, *(pick.randrange(len(ids)) for _ in range(12))} & set(range(len(ids))):
        row = timed[index]
        assert tree.get_by_id(row.id) == row and tree.row_number(row.id) == index and tree.at_rank(index) == row
        assert tree[index] == document[index] and tree[index - len(ids)] == document[index]
        # 剛好在邊界上的時間最容易錯一格
        for time in (row.start_ms, row.start_ms + 1, row.end_ms, row.end_ms - 1):
            assert tree.starts_before(time) == sum(r.start_ms < time for r in timed)
            assert list(tree.query_range(time, time + 1)) == [r for r in timed if r.start_ms <= time < r.end_ms]
        assert list(tree.from_rank(index)) == timed[index:]
        assert list(tree.ending_by(row.end_ms, window=700)) == sorted((r for r in timed if r.end_ms <= row.end_ms), key=lambda r: (r.end_ms, r.start_ms, r.id), reverse=True)
    for _ in range(4):
        a = pick.randrange(last + 1)
        b = a + pick.choice((0, 1, 700, last))
        assert list(tree.query_range(a, b)) == [r for r in timed if r.start_ms < b and r.end_ms > a and b > a]
        locked = {f"S{pick.randrange(3)}"}
        touched = [r for r in timed if r.speaker_id not in locked and r.end_ms > a and (r.start_ms < a or r.end_ms > b)]
        assert b <= a or tree.first_writer(a, b, locked) == next(iter(touched), None)
        low, high = sorted((pick.randrange(-len(ids), len(ids) + 3), pick.randrange(-len(ids), len(ids) + 3)))
        assert list(tree[low:high]) == document[low:high] and list(tree[::7]) == document[::7]


class Both:
    """同一個動作各做一次：樹上做，清單上也做。"""

    def __init__(self, pick, rows):
        self.pick, self.rows, self.tree, self.born = pick, rows, CaptionTree.capture(rows), 0

    def new_id(self):
        self.born += 1
        return f"n{self.born}"

    def moment(self):
        """一半的時間正好落在某句的頭或尾。"""
        row = self.pick.choice(self.rows)
        return self.pick.choice((row.start_ms, row.end_ms, self.pick.randrange(1 + max(r.end_ms for r in self.rows))))

    def cut(self):
        start = self.moment()
        end = start + self.pick.choice((1, 40, 900, 6000))
        locked = {speaker for speaker in ("S0", "S1", "S2") if self.pick.random() < .3}

        def keep(row):
            """跨過切口的句子：兩邊都還有就分成兩句，否則留下剩的那邊。"""
            left = [row.with_interval(row.start_ms, start)] if row.start_ms < start else []
            right = [row.with_interval(start, row.end_ms - end + start)] if row.end_ms > end else []
            if left and right:
                right = [replace(right[0], id=row.id + "'", text="後半")] if row.id + "'" not in names else []
            return left + right
        names = {row.id for row in self.rows}
        result = []
        for row in self.rows:
            if row.speaker_id in locked or row.end_ms <= start:
                result.append(row)
            elif row.start_ms >= end:
                result.append(row.with_interval(row.start_ms - end + start, row.end_ms - end + start))
            elif row.start_ms < start or row.end_ms > end:
                result.extend(keep(row))
        after, undo, dirty = self.tree.apply(start, end, locked, keep)
        assert undo is self.tree and dirty == ((start, max(end, self.tree.max_end_ms)),)
        self.tree, self.rows = after, ordered(result)

    def gap(self):
        point, width = self.moment(), self.pick.choice((1, 500, 4000))
        locked = {speaker for speaker in ("S0", "S1", "S2") if self.pick.random() < .3}
        self.tree = self.tree.open_gap(point, width, locked)
        self.rows = ordered(row.with_interval(row.start_ms + width, row.end_ms + width)
                            if row.speaker_id not in locked and row.start_ms >= point else row for row in self.rows)

    def words(self):
        picked = self.pick.sample(self.rows, min(5, len(self.rows)))
        changes = {row.id: replace(row, text=f"改過 {self.new_id()}") for row in picked}
        self.tree = self.tree.map_rows(changes, EditCost())
        self.rows = [changes.get(row.id, row) for row in self.rows]

    def split(self):
        """一句變幾句（或消失、或換人說）；在文件裡留在原來的位置。"""
        index = self.pick.randrange(len(self.rows))
        row = self.rows[index]
        middle = (row.start_ms + row.end_ms) // 2
        parts = self.pick.choice((
            [], [replace(row, text="同一句")], [replace(row, start_ms=max(0, row.start_ms - 3000), end_ms=middle)],
            [replace(row, end_ms=middle), replace(row, id=self.new_id(), start_ms=middle)],
            [replace(row, id=self.new_id(), speaker_id="S2"), replace(row, speaker_id="S0"), replace(row, id=self.new_id(), speaker_id="新的人")]))
        self.tree = self.tree.replace_row(row.id, parts, EditCost())
        self.rows = self.rows[:index] + parts + self.rows[index + 1:]

    def visible(self):
        gone = self.pick.sample(self.rows, min(4, len(self.rows)))
        back = [row.with_interval(row.start_ms + 7, row.end_ms + 900) for row in gone[:2]]
        self.tree = self.tree.with_visible_rows([row.id for row in gone] + ["早就不在"], back)
        self.rows = ordered([row for row in self.rows if row not in gone] + back)


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("sorted_input", [True, False], ids=["in time order", "in another order"])
def test_every_answer_matches_the_plain_list_after_every_edit(seed, sorted_input):
    pick = random.Random(seed)
    rows = rows_for(pick, pick.choice((40, 230)))
    rows = ordered(rows)
    if not sorted_input:
        pick.shuffle(rows)
    both = Both(pick, rows)
    agree(both.tree, both.rows, pick)
    earlier = []
    for _ in range(26):
        if not both.rows:
            break
        earlier.append((both.tree, list(both.rows)))
        getattr(both, pick.choice(("cut", "cut", "gap", "words", "split", "split", "visible")))()
        agree(both.tree, both.rows, pick)
    for tree, kept in earlier:
        assert list(tree) == kept, "復原要回到的那一份不可以被後面的剪輯改到"


def test_an_id_can_never_name_two_captions():
    rows = [Row("a", "S0", 0, 1000), Row("b", "S0", 2000, 3000), Row("c", "S1", 2500, 9000)]
    tree = CaptionTree.capture(rows)
    with pytest.raises(ValueError):
        CaptionTree.capture([*rows, Row("a", "S1", 5000, 6000)])
    for parts in ([replace(rows[0], end_ms=500), Row("b", "S0", 500, 1000)],
                  [Row("d", "S0", 0, 500), Row("d", "S0", 500, 1000)]):
        with pytest.raises(ValueError):
            tree.replace_row("a", parts, EditCost())
    with pytest.raises(KeyError):
        tree.replace_row("沒有這句", [], EditCost())
    for born in ("a", "c"):  # 已經有的 ID；c 是同時被切開的那句自己
        with pytest.raises(ValueError):
            tree.apply(2600, 2700, (), lambda row: [row.with_interval(row.start_ms, 2600), replace(row, id=born, start_ms=2600)] if born == "a"
                       else [row.with_interval(row.start_ms, 2600)] * 2)
    with pytest.raises(ValueError):
        tree.apply(500, 500, (), lambda row: [row])
    assert list(tree) == rows


def test_a_long_project_stays_shallow_after_hundreds_of_cuts():
    """每刀只碰幾十個節點：剪了幾百刀以後也一樣，否則長片會越剪越卡。"""
    tree = CaptionTree.capture(Row(f"r{n}", "S0", n * 1000, n * 1000 + 800) for n in range(20000))
    worst = 0
    for number in range(400):
        at, cost = (number * 7919) % 15000 * 1000 + 900, EditCost()
        tree, _, _ = tree.apply(at, at + 1000, (), lambda row: [], cost)
        worst = max(worst, cost.nodes + cost.visits + cost.leaf_checks)
    root, = tree.lanes.values()
    assert worst < 400 and root.height < 16
