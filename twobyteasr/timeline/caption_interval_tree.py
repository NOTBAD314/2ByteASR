"""Immutable per-speaker interval ropes. Time offsets never change a leaf's ID address.

The indexed rows must be immutable and supply id, speaker_id, start_ms, end_ms
and with_interval(). Building the initial index is linear after sorting. A cut
shares whole prefix, removed and shifted suffix subtrees with its undo handle.
"""
from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
from heapq import merge
from operator import attrgetter, itemgetter
from types import MappingProxyType
from zlib import crc32

timeline_order = _order = attrgetter('start_ms', 'end_ms', 'id')
_address = itemgetter(0)
_BLOCK = 32


@dataclass(slots=True)
class EditCost:
    visits: int = 0
    nodes: int = 0
    boundary_rows: int = 0
    suffix_marks: int = 0
    leaf_checks: int = 0


@dataclass(frozen=True, slots=True, eq=False)
class Node:
    left: Node | None
    right: Node | None
    entries: tuple | None
    first: object
    last: object
    count: int
    height: int
    start_ms: int
    last_start_ms: int
    max_end_ms: int
    lazy_offset_ms: int = 0


def _leaf(entries, delta=0):
    if not entries:
        return None
    return Node(None, None, entries, entries[0][0], entries[-1][0], len(entries), 1,
                entries[0][1].start_ms+delta, entries[-1][1].start_ms+delta,
                max(row.end_ms for _,row in entries)+delta, delta)


def _branch(left, right):
    return Node(left, right, None, left.first, right.last, left.count + right.count,
                1 + max(left.height, right.height), left.start_ms, right.last_start_ms,
                max(left.max_end_ms, right.max_end_ms))


def _shift(node, delta, cost):
    if not delta or node is None:
        return node
    cost.nodes += 1
    return replace(node, start_ms=node.start_ms + delta, last_start_ms=node.last_start_ms + delta,
                   max_end_ms=node.max_end_ms + delta, lazy_offset_ms=node.lazy_offset_ms + delta)


def _children(node, cost):
    return _shift(node.left, node.lazy_offset_ms, cost), _shift(node.right, node.lazy_offset_ms, cost)


def _join(left, right, cost):
    if left is None or right is None:
        return right if left is None else left
    def branch(a, b):
        cost.nodes += 1
        return _branch(a, b)

    def balance(a, b):
        if a.height > b.height + 1:
            outer, inner = _children(a, cost)
            if inner.height > outer.height:
                m, n = _children(inner, cost)
                return branch(branch(outer, m), branch(n, b))
            return branch(outer, branch(inner, b))
        if b.height > a.height + 1:
            inner, outer = _children(b, cost)
            if inner.height > outer.height:
                m, n = _children(inner, cost)
                return branch(branch(a, m), branch(n, outer))
            return branch(branch(a, inner), outer)
        return branch(a, b)

    if left.height > right.height + 1:
        a, b = _children(left, cost)
        return balance(a, _join(b, right, cost))
    if right.height > left.height + 1:
        a, b = _children(right, cost)
        return balance(_join(left, a, cost), b)
    return branch(left, right)


def _value(row, offset):
    return row if not offset else row.with_interval(row.start_ms + offset, row.end_ms + offset)


def _leaf_blocks(node):
    """Yield ordered leaf entries with the accumulated, read-only time offset."""
    if node is None:
        return
    stack = [(node, 0)]
    while stack:
        part, offset = stack.pop()
        offset += part.lazy_offset_ms
        if part.entries is not None:
            yield part.entries, offset
        else:
            stack.append((part.right, offset))
            stack.append((part.left, offset))

def _whole_lane(node):
    """A full read does not need interval pruning for each individual row."""
    for entries, offset in _leaf_blocks(node):
        if offset:
            for _, row in entries:
                yield _value(row, offset)
        else:
            for _, row in entries:
                yield row


def _walk(node, start, end, offset=0):
    if node is None or node.max_end_ms + offset <= start or node.start_ms + offset >= end:
        return
    offset += node.lazy_offset_ms
    if node.entries is not None:
        for _, row in node.entries:
            if row.start_ms + offset >= end:
                break
            if row.end_ms + offset > start:
                yield _value(row, offset)
    else:
        yield from _walk(node.left, start, end, offset)
        yield from _walk(node.right, start, end, offset)


def _find(node, address):
    if node is None or address < node.first or address > node.last:
        return None
    # The left maximum routes the search. An address in a deleted gap
    # will fail the exact leaf check; no per-level range tests are needed.
    offset = 0
    while node.entries is None:
        offset += node.lazy_offset_ms
        node = node.left if address <= node.left.last else node.right
    i = bisect_left(node.entries, address, key=_address)
    if i < node.count and node.entries[i][0] == address:
        return _value(node.entries[i][1], offset + node.lazy_offset_ms)
    return None


def addresses_of(node):
    """``(address, ID)`` of every row below ``node``, in time order. A cut never changes an address."""
    if node is None:
        return
    if node.entries is not None:
        for address, row in node.entries:
            yield address, row.id
    else:
        yield from addresses_of(node.left)
        yield from addresses_of(node.right)


def leaves_of(tree):
    """The ``entries`` of every leaf. An edit keeps those of all captions it does not touch, moved ones too; the times
    in them lack what was moved since."""
    waiting = [node for node in tree.lanes.values() if node is not None]
    while waiting:
        node = waiting.pop()
        if node.entries is not None:
            yield node.entries
        else:
            waiting += node.left, node.right


def first_address_from(node, time):
    """Address of the first row that starts at ``time`` or later."""
    if node is None or node.last_start_ms < time:
        return None
    offset = 0
    while node.entries is None:
        offset += node.lazy_offset_ms
        node = node.left if node.left.last_start_ms + offset >= time else node.right
    offset += node.lazy_offset_ms
    return node.entries[bisect_left(node.entries, time-offset, key=lambda pair:pair[1].start_ms)][0]


def _first_key(node, offset=0):
    while node.entries is None:
        offset += node.lazy_offset_ms
        node = node.left
    first = node.entries[0][1]
    return node.start_ms + offset, first.end_ms + node.lazy_offset_ms + offset, first.id


def _insert(node, row, low, high, cost):
    if node is None:
        address = (low + high) / 2 if low is not None and high is not None else (
            low + 1 if low is not None else high - 1 if high is not None else 0)
        cost.nodes += 1
        return _leaf(((address, row),)), address
    cost.visits += 1
    if node.entries is not None:
        entries = node.entries
        local = _value(row, -node.lazy_offset_ms)
        i = bisect_left(entries, _order(local), key=lambda pair:_order(pair[1]))
        a = entries[i-1][0] if i else low
        b = entries[i][0] if i < len(entries) else high
        address = (Fraction(a) + b) / 2 if a is not None and b is not None else (
            b - 1 if a is None else a + 1)
        # Replacing the middle row of an integer run usually yields the
        # same integer. Keep exact fractions only for real subdivisions.
        if isinstance(address, Fraction) and address.denominator == 1:
            address = address.numerator
        entries = entries[:i] + ((address, local),) + entries[i:]
        cost.nodes += 1
        if len(entries) <= _BLOCK:
            return _leaf(entries, node.lazy_offset_ms), address
        mid = len(entries)//2
        cost.nodes += 2
        return _branch(_leaf(entries[:mid], node.lazy_offset_ms), _leaf(entries[mid:], node.lazy_offset_ms)), address
    left, right = _children(node, cost)
    if _order(row) < _first_key(right):
        left, address = _insert(left, row, low, right.first, cost)
    else:
        right, address = _insert(right, row, left.last, high, cost)
    return _join(left, right, cost), address


def _split_start(node, point, cost):
    if node is None:
        return None, None
    cost.visits += 1
    if node.start_ms >= point:
        return None, node
    if node.last_start_ms < point:
        return node, None
    if node.entries is not None:
        i = bisect_left(node.entries, point-node.lazy_offset_ms, key=lambda pair:pair[1].start_ms)
        cost.nodes += 2
        return _leaf(node.entries[:i], node.lazy_offset_ms), _leaf(node.entries[i:], node.lazy_offset_ms)
    left, right = _children(node, cost)
    if right.start_ms >= point:
        a, b = _split_start(left, point, cost)
        return a, _join(b, right, cost)
    a, b = _split_start(right, point, cost)
    return _join(left, a, cost), b


def _cut(node, start, end, crossings, cost):
    if node is None:
        return None
    cost.visits += 1
    if node.max_end_ms <= start:
        return node
    if node.start_ms >= start and node.max_end_ms <= end:
        return None
    if node.entries is not None:
        kept = []
        for entry in node.entries:
            row = entry[1]
            a, b = row.start_ms + node.lazy_offset_ms, row.end_ms + node.lazy_offset_ms
            cost.leaf_checks += 1
            if b <= start:
                kept.append(entry)
            elif a < start or b > end:
                cost.boundary_rows += 1
                crossings.append(_value(row, node.lazy_offset_ms))
        cost.nodes += bool(kept)
        return _leaf(tuple(kept), node.lazy_offset_ms)
    left, right = _children(node, cost)
    return _join(_cut(left, start, end, crossings, cost),
                 _cut(right, start, end, crossings, cost), cost)


def _build(rows, start, stop):
    if start == stop:
        return None
    if stop - start <= _BLOCK:
        return _leaf(tuple((i, rows[i]) for i in range(start, stop)))
    mid = (start + stop) // 2
    return _branch(_build(rows, start, mid), _build(rows, mid, stop))


@dataclass(frozen=True, slots=True)
class AddressChanges:
    """Sparse persistent 16-way radix index for reinserted/born IDs."""
    root: tuple = ()
    small: tuple = ()

    def get(self, key):
        if not self.root:
            for identity, location in self.small:
                if identity == key:
                    return location
            return None
        bits = crc32(key.encode('utf-8', 'surrogatepass'))
        node = self.root
        for shift in range(0, 32, 4):
            if not node:
                return None
            node = node[(bits >> shift) & 15]
        return next((value for k, value in node or () if k == key), None)

    def put(self, key, value, cost):
        if not self.root:
            entries = tuple((k,v) for k,v in self.small if k != key) + ((key,value),)
            if len(entries) <= 8:
                cost.nodes += 1
                return AddressChanges(small=entries)
            index = AddressChanges(root=(None,)*16)
            for identity, location in entries:
                index = index.put(identity, location, cost)
            return index
        bits = crc32(key.encode('utf-8', 'surrogatepass'))
        def updated(node, shift):
            cost.nodes += 1
            if shift == 32:
                return tuple((k, v) for k, v in node or () if k != key) + ((key, value),)
            branch = list(node or (None,) * 16)
            index = (bits >> shift) & 15
            branch[index] = updated(branch[index], shift + 4)
            return tuple(branch)
        return AddressChanges(updated(self.root, 0))


_DEEPEST_ORDER = 24


class ReplacementOrder(Sequence):
    def __init__(self,before,parent,children):
        self.before,self.parent,self.children=before,parent,children
        self.index=before.original_ranks[parent] if before.original_ranks is not None else before.row_number(parent)
        self.ranks=_ReplacementRanks(self)
        self.depth=1+getattr(before.original_order,'depth',0)
    def __len__(self):return len(self.before)+len(self.children)-1
    def __getitem__(self,index):
        if index<0:index+=len(self)
        if index<0 or index>=len(self):raise IndexError(index)
        if self.index<=index<self.index+len(self.children):
            return self.children[index-self.index]
        old=index if index<self.index else index-len(self.children)+1
        return self.before[old].id
    def __iter__(self):
        # A chain of splices, read once from the oldest list on. Asking each step for the rows before it
        # read every caption by its ID once per step.
        steps,order=[],self
        while isinstance(order,ReplacementOrder):
            steps.append(order)
            before,order=order.before,order.before.original_order
        ids=[row.id for row in before] if order is None else list(order)
        for step in reversed(steps):
            ids[step.index:step.index+1]=step.children
        return iter(ids)


class _ReplacementRanks:
    def __init__(self,order):self.order=order
    def __getitem__(self,identity):
        order=self.order
        if identity in order.children:return order.index+order.children.index(identity)
        before=order.before
        old=before.original_ranks[identity] if before.original_ranks is not None else before.row_number(identity)
        return old if old<order.index else old+len(order.children)-1


@dataclass(frozen=True, slots=True, eq=False)
class CaptionTree(Sequence):
    lanes: object
    addresses: object
    overrides: object
    count: int
    original_order: tuple | None = None
    original_ranks: object = None
    _transport_owner: object = field(default=None,init=False,repr=False,compare=False)
    # (tree, caption ID): that tree and this one differ by the presence of that one caption.
    neighbour: object = field(default=None,repr=False,compare=False)

    @classmethod
    def capture(cls, rows):
        lanes, addresses = {}, {}
        ordered = []
        last = None
        sorted_input = True
        for row in rows:
            key = _order(row)
            sorted_input &= last is None or last <= key
            last = key
            ordered.append(row.id)
            lanes.setdefault(row.speaker_id, []).append(row)
        roots = {}
        for lane, values in lanes.items():
            values.sort(key=_order)
            for index, row in enumerate(values):
                if row.id in addresses:
                    raise ValueError('duplicate caption ID')
                addresses[row.id] = lane, index
            roots[lane] = _build(values, 0, len(values))
        return cls(MappingProxyType(roots), MappingProxyType(addresses), AddressChanges(),
                   len(ordered), None if sorted_input else tuple(ordered),
                   None if sorted_input else MappingProxyType({k:i for i,k in enumerate(ordered)}))

    def first_writer(self, start, end, locked):
        def find(node, offset=0):
            if node is None or node.max_end_ms + offset <= start:
                return None
            if node.start_ms + offset >= start and node.max_end_ms + offset <= end:
                return None
            offset += node.lazy_offset_ms
            if node.entries is not None:
                return next((_value(r, offset) for _,r in node.entries if r.end_ms+offset > start
                             and (r.start_ms+offset < start or r.end_ms+offset > end)), None)
            return find(node.left, offset) or find(node.right, offset)
        return min((row for lane, root in self.lanes.items() if lane not in locked
                    and (row := find(root)) is not None), key=_order, default=None)

    def get_by_id(self, identity):
        entry = self.overrides.get(identity) or self.addresses.get(identity)
        if entry is None:
            return None
        lane, address = entry
        row = _find(self.lanes.get(lane), address)
        return row if row is not None and row.id == identity else None

    def place_of(self, identity):
        """``(speaker, address)`` of a row that is in this tree, else None."""
        return ((self.overrides.get(identity) or self.addresses.get(identity))
                if self.get_by_id(identity) is not None else None)

    def query_range(self, start_ms, end_ms):
        if end_ms <= start_ms:
            return iter(())
        return merge(*(_walk(root, start_ms, end_ms) for root in self.lanes.values()), key=_order)

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        owner=self._transport_owner() if self._transport_owner is not None else None
        if owner is not None:
            from .caption_revision_wire import tree_of
            return tree_of,(owner,)
        return type(self).capture, (tuple(self),)

    def identities_in_order(self):
        """File ID/speaker pairs without constructing time-shifted render DTOs.

        A stem's lazy time offset changes how lanes interleave, never the
        relative order of its own leaves. Walk each already ordered lane once.
        """
        if self.original_order is not None:
            return tuple((key, (self.overrides.get(key) or self.addresses[key])[0])
                         for key in self.original_order)

        def values(node):
            for entries, offset in _leaf_blocks(node):
                for _, r in entries:
                    yield r.start_ms + offset, r.end_ms + offset, r.id, r.speaker_id

        roots = [v for v in self.lanes.values() if v is not None]
        if len(roots) == 1:
            return tuple((r.id, r.speaker_id) for entries, _ in _leaf_blocks(roots[0]) for _, r in entries)
        return tuple((key, lane) for _, _, key, lane in merge(*(values(root) for root in roots)))

    def timing_rows(self):
        """Scalar timing journal projection; independent of presentation materialization."""
        for node in self.lanes.values():
            for entries, offset in _leaf_blocks(node):
                for _, row in entries:
                    yield row.id, row.start_ms + offset, row.end_ms + offset, row.text

    def row_number(self, identity):
        row = self.get_by_id(identity)
        if row is None:
            raise KeyError(identity)
        key = _order(row)
        rank = 0
        for node in self.lanes.values():
            offset = 0
            while node is not None and node.entries is None:
                offset += node.lazy_offset_ms
                if key < _first_key(node.right, offset):
                    node = node.left
                else:
                    rank += node.left.count
                    node = node.right
            if node is not None:
                delta = offset + node.lazy_offset_ms
                rank += bisect_left(node.entries, (key[0]-delta, key[1]-delta, key[2]), key=lambda pair:_order(pair[1]))
        return rank

    def __len__(self):
        return self.count

    def __iter__(self):
        if self.original_order is not None:
            rows = {row.id: row for node in self.lanes.values() for row in _whole_lane(node)}
            return map(rows.get, self.original_order)
        streams = [_whole_lane(node) for node in self.lanes.values() if node is not None]
        return streams[0] if len(streams) == 1 else merge(*streams, key=_order)

    @staticmethod
    def _starts_before(node, time):
        count = offset = 0
        while node is not None:
            if node.last_start_ms + offset < time:
                return count + node.count
            if node.start_ms + offset >= time:
                return count
            offset += node.lazy_offset_ms
            if node.entries is not None:
                return count + bisect_left(node.entries, time-offset, key=lambda pair:pair[1].start_ms)
            if node.right.start_ms + offset >= time:
                node = node.left
            else:
                count += node.left.count
                node = node.right
        return count

    def starts_before(self, time):
        return sum(self._starts_before(node, time) for node in self.lanes.values())

    def from_rank(self, index):
        """Rows in time order from ``index`` on, read as they are asked for."""
        if index >= len(self):
            return iter(())
        from itertools import islice
        low = self.at_rank(index).start_ms
        rows = (r for r in self.query_range(low, float('inf')) if r.start_ms >= low)
        return islice(rows, index-self.starts_before(low), None)

    def ending_by(self, time, window=60_000):
        """Rows that ended by ``time``, the last to end first; far ones are read only when asked for."""
        high = time
        first = min((node.start_ms for node in self.lanes.values() if node is not None), default=high)
        while high > first:
            low = max(high-window, first)
            yield from sorted((r for r in self.query_range(low, high) if low < r.end_ms <= high),
                              key=attrgetter('end_ms', 'start_ms', 'id'), reverse=True)
            high, window = low, window*2

    def at_rank(self, index):
        if index < 0 or index >= len(self):
            raise IndexError(index)
        roots = [node for node in self.lanes.values() if node is not None]
        if len(roots)>1 and index in (0,len(self)-1):
            edge_rows=[]
            for node in roots:
                offset=0
                while node.entries is None:
                    offset+=node.lazy_offset_ms
                    node=node.left if index==0 else node.right
                edge_rows.append(_value(node.entries[0 if index==0 else -1][1],offset+node.lazy_offset_ms))
            return (min if index==0 else max)(edge_rows,key=_order)
        if len(roots) == 1:
            node, offset = roots[0], 0
            while node.entries is None:
                offset += node.lazy_offset_ms
                if index < node.left.count:
                    node = node.left
                else:
                    index -= node.left.count
                    node = node.right
            return _value(node.entries[index][1], offset+node.lazy_offset_ms)
        low, high = min(r.start_ms for r in roots), max(r.last_start_ms for r in roots)
        while low < high:
            mid = (low+high)//2
            if self.starts_before(mid+1) <= index:
                low = mid+1
            else:
                high = mid
        rows = (r for r in self.query_range(low, low+1) if r.start_ms == low)
        from itertools import islice
        position = index-self.starts_before(low)
        return next(islice(rows, position, position+1))

    def __getitem__(self, index):
        if isinstance(index, slice):
            positions = range(*index.indices(len(self)))
            if len(positions) > 64:
                return tuple(self)[index]
            return tuple(self[i] for i in positions)
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        if self.original_order is not None:
            return self.get_by_id(self.original_order[index])
        return self.at_rank(index)

    @property
    def max_end_ms(self):
        return max((r.max_end_ms for r in self.lanes.values() if r), default=0)

    def without_rows(self, identities, cost):
        """Prune all selected leaves in a single descent per affected lane."""
        from bisect import bisect_right

        gone = set(identities)
        by_lane = {}
        for key in gone:
            location = self.place_of(key)
            if location is None:
                raise KeyError(key)
            lane, address = location
            by_lane.setdefault(lane, []).append(address)

        def remove(node, addresses, first, stop):
            if first == stop:
                return node
            cost.visits += 1
            if stop - first == node.count:
                return None
            if node.entries is not None:
                kept = tuple(entry for entry in node.entries if entry[1].id not in gone)
                cost.nodes += 1
                return _leaf(kept, node.lazy_offset_ms)
            left, right = _children(node, cost)
            mid = bisect_right(addresses, left.last, first, stop)
            return _join(remove(left, addresses, first, mid), remove(right, addresses, mid, stop), cost)

        lanes = dict(self.lanes)
        for lane, addresses in by_lane.items():
            addresses.sort()
            lanes[lane] = remove(lanes[lane], addresses, 0, len(addresses))
        order = ranks = None
        if self.original_order is not None:
            order = tuple(key for key in self.original_order if key not in gone)
            ranks = MappingProxyType({key: i for i, key in enumerate(order)})
        return CaptionTree(MappingProxyType(lanes), self.addresses, self.overrides, len(self)-len(gone), order, ranks)

    def replace_row(self, identity, inserted, cost):
        """Local structural replacement with a separate persistent document order."""
        location=self.overrides.get(identity) or self.addresses.get(identity)
        if location is None or self.get_by_id(identity) is None:raise KeyError(identity)
        lane,address=location
        def remove(node):
            cost.visits+=1
            if node.entries is not None:
                live=tuple(e for e in node.entries if e[0]!=address)
                cost.nodes+=bool(live)
                return _leaf(live,node.lazy_offset_ms)
            left,right=_children(node,cost)
            if address <= left.last:left=remove(left)
            else:right=remove(right)
            return _join(left,right,cost)
        lanes=dict(self.lanes)
        lanes[lane]=remove(lanes[lane])
        changes=self.overrides
        seen=set()
        for row in inserted:
            if row.id in seen or (row.id!=identity and self.get_by_id(row.id) is not None):
                raise ValueError("duplicate caption ID after replacement")
            seen.add(row.id)
            lanes[row.speaker_id],label=_insert(lanes.get(row.speaker_id),row,None,None,cost)
            changes=changes.put(row.id,(row.speaker_id,label),cost)
        if len(inserted)==1 and inserted[0].id==identity and self.original_order is not None:
            return CaptionTree(MappingProxyType(lanes),self.addresses,changes,len(self),self.original_order,self.original_ranks)
        kept=[row for row in inserted if row.id!=identity]
        neighbour=((self,identity) if not inserted else
                   (self,kept[0].id) if len(kept)==1 and len(inserted)==2 and self.get_by_id(identity) in inserted else None)
        if self.original_order is None:
            # Captions in time order stay in time order, so there is no separate order to keep.
            # Every deleted, added or split caption used to put one more layer between a row and
            # its place; some 300 of them ended in a RecursionError (2026-12-23).
            candidate=CaptionTree(MappingProxyType(lanes),self.addresses,changes,len(self)+len(inserted)-1,neighbour=neighbour)
            first=self.row_number(identity)
            if all(candidate.row_number(row.id)==first+i for i,row in enumerate(inserted)):
                return candidate
        order=ReplacementOrder(self,identity,tuple(r.id for r in inserted))
        if order.depth<_DEEPEST_ORDER:
            return CaptionTree(MappingProxyType(lanes),self.addresses,changes,len(order),order,order.ranks,neighbour=neighbour)
        flat=tuple(order)
        return CaptionTree(MappingProxyType(lanes),self.addresses,changes,len(flat),flat,
                           MappingProxyType({key:i for i,key in enumerate(flat)}),neighbour=neighbour)

    def with_visible_rows(self, identities, replacements):
        """Update only rows whose filter membership or boundary payload changed."""
        cost=EditCost()
        # The result is in the order of time. Keeping an order of its own up to date for each row that
        # goes cost 19 s for one step forward on a real project (2026-12-25).
        tree=replace(self,original_order=None,original_ranks=None)
        for key in identities:
            if tree.get_by_id(key) is not None:
                tree=tree.replace_row(key,(),cost)
        lanes=dict(tree.lanes)
        addresses=tree.overrides
        for row in replacements:
            lanes[row.speaker_id],address=_insert(lanes.get(row.speaker_id),row,None,None,cost)
            addresses=addresses.put(row.id,(row.speaker_id,address),cost)
        return CaptionTree(MappingProxyType(lanes),tree.addresses,addresses,
                           sum(node.count for node in lanes.values() if node))

    def open_gap(self, point, width, locked):
        cost=EditCost()
        lanes=dict(self.lanes)
        for lane,node in self.lanes.items():
            if lane in locked:continue
            left,right=_split_start(node,point,cost)
            lanes[lane]=_join(left,_shift(right,width,cost),cost)
        return replace(self,lanes=MappingProxyType(lanes),original_order=None,original_ranks=None,neighbour=None)

    def map_rows(self, changes, cost):
        roots = dict(self.lanes)
        def swap(node, address, row, offset=0):
            cost.visits += 1
            cost.nodes += 1
            offset += node.lazy_offset_ms
            if node.entries is not None:
                index = bisect_left(node.entries, address, key=_address)
                entries = node.entries[:index] + ((address, _value(row, -offset)),) + node.entries[index+1:]
                return replace(node, entries=entries)
            if address <= node.left.last:
                return replace(node, left=swap(node.left, address, row, offset))
            return replace(node, right=swap(node.right, address, row, offset))
        for identity, row in changes.items():
            lane, address = self.overrides.get(identity) or self.addresses[identity]
            roots[lane] = swap(roots[lane], address, row)
        return replace(self, lanes=MappingProxyType(roots))

    def apply(self, start_ms, end_ms, locked, boundary, cost=None):
        """Return (new root, undo root, dirty ranges) for a half-open deletion."""
        if end_ms <= start_ms:
            raise ValueError('empty caption removal')
        cost = cost if cost is not None else EditCost()
        roots = dict(self.lanes)
        changed, crossings = {}, []
        for lane, root in self.lanes.items():
            if lane in locked:
                continue
            prefix, suffix = _split_start(root, end_ms, cost)
            prefix = _cut(prefix, start_ms, end_ms, crossings, cost)
            if suffix is not None:
                cost.suffix_marks += 1
            roots[lane] = _join(prefix, _shift(suffix, start_ms - end_ms, cost), cost)
        # Split IDs and translation-group births follow the original cue order,
        # even when several speakers cross both edges of the same deletion.
        crossings.sort(key=_order if self.original_ranks is None else lambda r:self.original_ranks[r.id])
        for parent in crossings:
            for row in boundary(parent):
                if row.id in changed:
                    raise ValueError('duplicate caption ID after cut')
                if row.id != parent.id:
                    prior = self.overrides.get(row.id) or self.addresses.get(row.id)
                    live = _find(roots.get(prior[0]), prior[1]) if prior else None
                    if live is not None and live.id == row.id:
                        raise ValueError('duplicate caption ID after cut')
                lane = row.speaker_id
                roots[lane], address = _insert(roots.get(lane), row, None, None, cost)
                changed[row.id] = lane, address
        overrides = self.overrides
        for identity, location in changed.items():
            overrides = overrides.put(identity, location, cost)
        after = CaptionTree(MappingProxyType(roots), self.addresses, overrides,
                            sum(r.count for r in roots.values() if r))
        return after, self, ((start_ms, max(end_ms, self.max_end_ms)),)
