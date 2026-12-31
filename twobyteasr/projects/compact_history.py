"""How one step of the edit history is written without saying the same thing thousands of times.

2026-12-23. A cut of 0.7 s moves every later caption, and the history kept each moved number twice,
the old and the new one: 40,000 records and 4.8 MB for one key press on 900 captions. A film edited
for an hour was 364 MB, of which 97 % was history, and every save, open and autosave paid for it.

What repeats is the *shape*: the same caption has the same words at the same distances from its
start in every step, only the start and the amount differ. So a step is written as

* its **shapes**: each caption's changed fields, or a whole caption / clip, with the times counted
  from its own start. A shape is written once per project; later steps point at it.
* for each caption, the shape, where it started and how far it moved.

Nothing is left out: :func:`unpack` gives the very same records back, and :func:`pack` checks that
before it answers. A step it cannot reproduce exactly stays written out as it was.

The saved form stays inside the established ``delta`` list, as one record whose field is ``@packed``.
A program older than this opens the project as before; it refuses to walk back over such a step
(``历史字段不存在``) and keeps it untouched when it saves.

No Qt and no project classes here: the worker process imports this module.
"""
from __future__ import annotations

import base64
import binascii
import json
import marshal
import zlib
from collections import OrderedDict
from hashlib import blake2b
from threading import Lock
from weakref import WeakValueDictionary

MARK = '@packed'
# A step points into at most this many earlier ones; past it, it brings the shapes itself.
MOST_SOURCES = 24
_HELD = 32_000_000  # characters of unpacked shapes kept at hand
# The times of a caption, a clip or a segment that move with it.
_MOVING = ('start_ms', 'end_ms', 'timeline_in_ms', 'timeline_out_ms')
_INSTANCES = ('studio_state', 'caption_timeline', 'instances')


def _text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


class Shapes:
    """The shapes one step brought along. Never changes; named by its content.

    One object per content: what a worker sends back is the one the project holds already."""
    __slots__ = ('data', 'name', '__weakref__')

    def __new__(cls, data):
        name = blake2b(data, digest_size=9).hexdigest()
        with _LOCK:
            found = _KNOWN.get(name)
            if found is None:
                found = _KNOWN[name] = object.__new__(cls)
                found.data, found.name = data, name
        return found

    @classmethod
    def of(cls, texts):
        return cls(zlib.compress('\n'.join(texts).encode('utf-8', 'surrogatepass'), 6))

    def __reduce__(self):
        return Shapes, (self.data,)

    def texts(self):
        with _LOCK:
            held = _READ.get(self.name)
            if held is not None:
                _READ.move_to_end(self.name)
                return held
        try:
            texts = zlib.decompress(self.data).decode('utf-8', 'surrogatepass').split('\n')
        except zlib.error as error:
            raise ValueError(DAMAGED) from error
        with _LOCK:
            _READ[self.name] = texts
            _SIZES[self.name] = sum(map(len, texts))
            while len(_READ) > 1 and sum(_SIZES.values()) > _HELD:
                del _SIZES[_READ.popitem(last=False)[0]]
        return texts


_READ: OrderedDict[str, list[str]] = OrderedDict()
_SIZES: dict[str, int] = {}
_KNOWN: WeakValueDictionary = WeakValueDictionary()
_LOCK = Lock()


DAMAGED = '这一步历史缺少内容或已损坏，未更改工程'


class PackedStep:
    """One step's records in the short form. ``sources``: every :class:`Shapes` it points into."""
    __slots__ = ('data', 'count', 'sources', 'own')

    def __init__(self, data, count, sources=(), own=None):
        self.data, self.count, self.sources, self.own = data, count, tuple(sources), own

    def __reduce__(self):
        return PackedStep, (self.data, self.count, self.sources, self.own)

    def records(self):
        return unpack(self)

    def preview(self, limit):
        return unpack(self, limit)

    @property
    def size(self):
        return len(self.data) + (len(self.own.data) if self.own is not None else 0)

    def record(self):
        """The one JSON record this step is saved as."""
        def written(data):
            return base64.b85encode(data).decode('ascii')
        return [[MARK], [written(self.data), written(self.own.data) if self.own is not None else '',
                         [source.name for source in self.sources]], [self.count]]

    def mentions(self, word):
        """Whether the word stands anywhere in the step, without writing the step out. A damaged step says nothing."""
        try:
            return (word in zlib.decompress(self.data).decode('utf-8', 'surrogatepass')
                    or any(word in text for shapes in self.sources for text in shapes.texts()))
        except (ValueError, zlib.error):
            return False


def is_packed(delta):
    """Whether a saved ``delta`` list is a step in the short form."""
    return (type(delta) is list and len(delta) == 1 and type(delta[0]) is list and len(delta[0]) == 3
            and delta[0][0] == [MARK])


def reader(known=()):
    """``read(delta list) -> PackedStep`` for the steps of one project, in any order.

    Each step names the shapes it needs; those are kept in the steps that brought them. A step that is
    damaged, or written by a later version in a form this one does not know, raises ValueError."""
    shelf = {shapes.name: shapes for shapes in known}

    def collect(delta):
        try:
            _data, own, _names = delta[0][1]
            shapes = Shapes(base64.b85decode(own)) if own else None
        except (TypeError, ValueError, AttributeError) as error:
            raise ValueError(DAMAGED) from error
        if shapes is not None:
            shelf[shapes.name] = shapes

    def read(delta):
        try:
            data, own, names = delta[0][1]
            sources = [shelf[name] for name in names]
            brought = shelf[Shapes(base64.b85decode(own)).name] if own else None
            return PackedStep(base64.b85decode(data), int(delta[0][2][0]), sources, brought)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, binascii.Error) as error:
            raise ValueError(DAMAGED) from error
    read.collect = collect
    return read


def stand_alone(step):
    """The same step with every shape it points at brought along."""
    texts = [text for shapes in step.sources for text in shapes.texts()]
    own = Shapes.of(texts)
    return PackedStep(step.data, step.count, (own,), own)


def complete(steps):
    """``{key: parts}`` of the steps written together, where each finds its shapes in this very file.

    A step is normally saved beside the ones it points at. Another writer, or an earlier view of the
    history, may hold one without the other: such a step brings its shapes itself."""
    steps = dict(steps)
    while True:
        short = {key: parts[0] for key, parts in steps.items()
                 if parts and len(parts) == 1 and isinstance(parts[0], PackedStep)}
        brought = {step.own.name for step in short.values() if step.own is not None}
        alone = [key for key, step in short.items() if any(shapes.name not in brought for shapes in step.sources)]
        if not alone:
            return steps
        for key in alone:
            steps[key] = (stand_alone(short[key]),)


def _steps(values):
    """Consecutive numbers as differences: long runs of 1, which compress to nothing."""
    previous, result = 0, []
    for value in values:
        result.append(value - previous)
        previous = value
    return result


def _sums(values):
    total, result = 0, []
    for value in values:
        total += value
        result.append(total)
    return result


def _owner(path):
    """``(how many parts name the thing that moved, whether its place belongs to the shape)``."""
    if path[0] == 'cues':
        return (2, False) if len(path) > 2 else (0, False)
    if path[0] == 'studio_state':
        return (4, True) if len(path) > 4 and tuple(path[:3]) == _INSTANCES else (0, False)
    if path[0] in ('video_tracks', 'audio_tracks'):
        return (4, False) if len(path) > 4 and path[2] == 'clips' else (0, False)
    if path[0] == 'edit_sequence':
        return (3, False) if len(path) > 3 and path[1] == 'segments' else (0, False)
    return 0, False


def _moved_number(record):
    if len(record) != 3 or len(record[1]) != 1 or len(record[2]) != 1:
        return None
    old, new = record[1][0], record[2][0]
    return new - old if type(old) is int and type(new) is int else None


def _item_shape(item):
    """``(shape text, start)`` of a caption, clip or segment, or None."""
    if type(item) is not dict:
        return None
    base = item.get('start_ms')
    if type(base) is not int:
        base = item.get('timeline_in_ms')
        if type(base) is not int:
            return None
    return _text({key: value - base if key in _MOVING and type(value) is int else value
                  for key, value in item.items()}), base


class Library:
    """Every shape the steps of a project have brought so far, by its text."""

    def __init__(self, known=()):
        self.where, self.names = {}, set()
        for shapes in known:
            self.add(shapes)

    def add(self, shapes):
        if shapes is None or shapes.name in self.names:
            return
        self.names.add(shapes.name)
        # The newest place wins: a step that gathered shapes from many others stands for them.
        for index, text in enumerate(shapes.texts()):
            self.where[text] = shapes, index


class _Book:
    """Finds a shape in the earlier steps, or notes it as brought by this one."""

    def __init__(self, library, allowed=None):
        self.library, self.allowed = library.where, allowed
        self.mine, self.fresh, self.used = {}, [], {}

    def place(self, text):
        found = self.mine.get(text)
        if found is not None:
            return found
        found = self.library.get(text)
        if found is None or self.allowed is not None and found[0].name not in self.allowed:
            found = None, len(self.fresh)
            self.fresh.append(text)
        else:
            self.used[found[0].name] = [found[0], self.used.get(found[0].name, (None, 0))[1] + 1]
        self.mine[text] = found
        return found


def _encode(records, library, allowed=None):
    book = _Book(library, allowed)
    parts = []
    index, count = 0, len(records)
    while index < count:
        record = records[index]
        path = record[0]
        # A list whose length changed: every later item is in it, old and new.
        if len(record) == 4 and type(record[3]) is int and len(record[1]) + len(record[2]) >= 4:
            shapes = [[_item_shape(item) for item in side] for side in record[1:3]]
            if all(shape is not None for side in shapes for shape in side):
                parts.append(['l', path, record[3],
                              *([[book.place(text) for text, _base in side], _steps(base for _text, base in side)]
                                for side in shapes)])
                index += 1
                continue
        length, named = _owner(path)
        by = _moved_number(record) if length else None
        if by is None:
            if parts and parts[-1][0] == 'r':
                parts[-1][1].append(record)
            else:
                parts.append(['r', [record]])
            index += 1
            continue
        # Everything of one caption or clip that moved by the same amount, then the next one's.
        family = path[:length - 1]
        places, bases, ranks = [], [], []
        while index < count:
            first = records[index]
            if len(first[0]) <= length or first[0][:length - 1] != family or _moved_number(first) != by:
                break
            owner, base, tails, stop = first[0][length - 1], first[1][0], [], index
            while stop < count:
                other = records[stop]
                if (len(other[0]) <= length or other[0][length - 1] != owner or other[0][:length - 1] != family
                        or _moved_number(other) != by):
                    break
                tails.append([other[0][length:], other[1][0] - base])
                stop += 1
            places.append(book.place(_text([owner if named else None, tails])))
            bases.append(base)
            if not named:
                ranks.append(owner)
            index = stop
        parts.append(['s', family, by, places, _steps(bases), None if named else _steps(ranks)])
    return parts, book


def pack(records, library=None):
    """The records as a :class:`PackedStep`, or None where that would not give them back exactly."""
    records = list(records)
    library = library if library is not None else Library()
    try:
        parts, book = _encode(records, library)
        if len(book.used) > MOST_SOURCES:
            most = sorted(book.used.values(), key=lambda row: -row[1])[:MOST_SOURCES // 2]
            parts, book = _encode(records, library, {shapes.name for shapes, _count in most})
    except (TypeError, ValueError, IndexError, KeyError, AttributeError, RecursionError):
        return None                             # not records this module knows
    own = Shapes.of(book.fresh) if book.fresh else None
    sources = [shapes for shapes, _count in book.used.values()]
    starts, total = {}, 0
    for shapes in sources:
        starts[shapes.name] = total
        total += len(shapes.texts())
    fresh = total

    def numbers(places):
        return _steps((fresh if shapes is None else starts[shapes.name]) + index for shapes, index in places)
    for part in parts:
        if part[0] == 's':
            part[3] = numbers(part[3])
        elif part[0] == 'l':
            part[3][0], part[4][0] = numbers(part[3][0]), numbers(part[4][0])
    if own is not None:
        sources.append(own)
    try:
        step = PackedStep(zlib.compress(_text(parts).encode('utf-8', 'surrogatepass'), 6), len(records), sources, own)
        # The strict comparison: 1, 1.0 and True are three different values.
        if marshal.dumps(unpack(step), 2) != marshal.dumps(records, 2):
            return None
    except (TypeError, ValueError, RecursionError):
        return None
    return step


def unpack(step, limit=None):
    """The records of ``step``, the first ``limit`` of them when given. ValueError where it is damaged."""
    try:
        return _records_of(step, limit)
    except (zlib.error, TypeError, KeyError, IndexError, AttributeError) as error:
        raise ValueError(DAMAGED) from error


def _records_of(step, limit):
    texts = []
    for shapes in step.sources:
        texts.extend(shapes.texts())
    held = {}

    def shape(number):
        if not 0 <= number < len(texts):
            raise ValueError('这一步历史的内容不完整')
        return json.loads(texts[number])
    result = []
    for part in json.loads(zlib.decompress(step.data).decode('utf-8', 'surrogatepass')):
        kind = part[0]
        if kind == 'r':
            result.extend(part[1])
        elif kind == 'l':
            _kind, path, start, *sides = part
            made = []
            for places, bases in sides:
                side = []
                for number, base in zip(_sums(places), _sums(bases), strict=True):
                    item = shape(number)        # its own object each time: a reader may change it
                    for key in _MOVING:
                        if type(item.get(key)) is int:
                            item[key] += base
                    side.append(item)
                made.append(side)
            result.append([path, made[0], made[1], start])
        elif kind == 's':
            _kind, family, by, places, bases, ranks = part
            owners = _sums(ranks) if ranks is not None else [None] * len(places)
            for number, base, rank in zip(_sums(places), _sums(bases), owners, strict=True):
                found = held.get(number)
                if found is None:
                    found = held[number] = shape(number)
                owner, tails = found
                lead = [*family, owner if rank is None else rank]
                for tail, distance in tails:
                    result.append([lead + tail, [base + distance], [base + distance + by]])
                if limit is not None and len(result) >= limit:
                    break
        else:
            raise ValueError('这一步历史由更新的版本写成')
        if limit is not None and len(result) >= limit:
            return result[:limit]
    return result
