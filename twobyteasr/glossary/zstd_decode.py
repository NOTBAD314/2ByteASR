"""Zstandard decompression without a native dependency (RFC 8878 frames).

Game corpus packs (``gtd-bundle/1``) carry their JSONL tables zstd-compressed.
The app does not ship ``zstandard``; when it (or ``pyzstd``) is importable it
is used, otherwise this pure-Python decoder reads the frames. It handles
every block type, Huffman literals (1 or 4 streams, treeless reuse), FSE /
RLE / predefined / repeat sequence tables and repeat offsets. Frames that need
a dictionary are refused. The content checksum is not verified: callers parse
JSON right after, which rejects damaged text.

Bit streams that are read backwards are turned into one '0'/'1' string with
``bin()`` (C speed) and sliced; that keeps the per-symbol work to a slice and
a dict lookup.
"""
from __future__ import annotations

ZSTD_MAGIC = 0xFD2FB528
MAX_BLOCK = 128 * 1024


class ZstdError(ValueError):
    """The data is not a zstd stream this decoder can read."""


def decompress(data: bytes, *, max_output: int = 1 << 31) -> bytes:
    """Every frame of ``data`` decoded and joined (skippable frames ignored)."""
    native = _native()
    if native is not None:
        try:
            return native(data, max_output)
        except ZstdError:
            raise
        except Exception:   # a native quirk: fall back to the pure decoder
            pass
    return decompress_pure(data, max_output=max_output)


def _native():
    try:
        import zstandard  # type: ignore
    except Exception:
        zstandard = None
    if zstandard is not None:
        def run(data, limit):
            reader = zstandard.ZstdDecompressor().stream_reader(memoryview(data), read_across_frames=True)
            out = reader.read(limit + 1)
            if len(out) > limit:
                raise ZstdError('解压后超过大小上限')
            return out
        return run
    try:
        import pyzstd  # type: ignore
    except Exception:
        return None

    def run(data, limit):
        out = pyzstd.decompress(data)
        if len(out) > limit:
            raise ZstdError('解压后超过大小上限')
        return out
    return run


def is_zstd(data: bytes) -> bool:
    return len(data) >= 4 and int.from_bytes(data[:4], 'little') == ZSTD_MAGIC


# ---------------------------------------------------------------- tables
LL_CODES = tuple((i, 0) for i in range(16)) + (
    (16, 1), (18, 1), (20, 1), (22, 1), (24, 2), (28, 2), (32, 3), (40, 3), (48, 4), (64, 6),
    (128, 7), (256, 8), (512, 9), (1024, 10), (2048, 11), (4096, 12), (8192, 13), (16384, 14),
    (32768, 15), (65536, 16))
ML_CODES = tuple((i + 3, 0) for i in range(32)) + (
    (35, 1), (37, 1), (39, 1), (41, 1), (43, 2), (47, 2), (51, 3), (59, 3), (67, 4), (83, 4),
    (99, 5), (131, 7), (259, 8), (515, 9), (1027, 10), (2051, 11), (4099, 12), (8195, 13),
    (16387, 14), (32771, 15), (65539, 16))
LL_DEFAULT = (4, 3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 3, 2, 1,
              1, 1, 1, 1, -1, -1, -1, -1)
ML_DEFAULT = (1, 4, 3, 2, 2, 2, 2, 2, 2) + (1,) * 37 + (-1,) * 7
OF_DEFAULT = (1, 1, 1, 1, 1, 1, 2, 2, 2) + (1,) * 15 + (-1,) * 5


def _fse_table(probs, log: int):
    """Decoding table: entry = (symbol, bits to read, base of the next state)."""
    size = 1 << log
    symbols = [0] * size
    next_state = [0] * len(probs)
    high = size - 1
    for symbol, prob in enumerate(probs):
        if prob == -1:
            symbols[high] = symbol
            high -= 1
            next_state[symbol] = 1
        else:
            next_state[symbol] = prob
    step = (size >> 1) + (size >> 3) + 3
    mask = size - 1
    position = 0
    for symbol, prob in enumerate(probs):
        for _ in range(max(0, prob)):
            symbols[position] = symbol
            position = (position + step) & mask
            while position > high:
                position = (position + step) & mask
    if position != 0:
        raise ZstdError('FSE 表分布不完整')
    table = []
    for state in range(size):
        symbol = symbols[state]
        value = next_state[symbol]
        next_state[symbol] += 1
        bits = log - (value.bit_length() - 1)
        table.append((symbol, bits, (value << bits) - size))
    return table


def _read_fse_header(data: bytes, start: int, end: int, max_symbol: int, max_log: int):
    """Normalized counts of an FSE table description; returns (probs, log, next offset)."""
    window = data[start:min(end, start + 512)]
    value = int.from_bytes(window, 'little')
    if not window:
        raise ZstdError('FSE 表描述缺失')
    log = (value & 15) + 5
    if log > max_log:
        raise ZstdError('FSE 精度过大')
    pos = 4
    remaining = (1 << log) + 1
    threshold = 1 << log
    nbits = log + 1
    probs = []
    previous_zero = False
    while remaining > 1 and len(probs) <= max_symbol:
        if previous_zero:
            while True:
                repeat = (value >> pos) & 3
                pos += 2
                probs.extend([0] * repeat)
                if repeat != 3:
                    break
            if len(probs) > max_symbol:
                break
        biggest = (2 * threshold - 1) - remaining
        low = (value >> pos) & (threshold - 1)
        if low < biggest:
            count = low
            pos += nbits - 1
        else:
            count = (value >> pos) & (2 * threshold - 1)
            if count >= threshold:
                count -= biggest
            pos += nbits
        count -= 1
        remaining -= abs(count)
        probs.append(count)
        previous_zero = count == 0
        if remaining < threshold:
            if remaining <= 1:
                break
            nbits = remaining.bit_length()
            threshold = 1 << (nbits - 1)
    if remaining != 1 or len(probs) > max_symbol + 1:
        raise ZstdError('FSE 表描述损坏')
    used = (pos + 7) >> 3
    if used > len(window):
        raise ZstdError('FSE 表描述越界')
    return probs, log, start + used


def _backward_bits(stream: bytes) -> str:
    if not stream or stream[-1] == 0:
        raise ZstdError('位流缺少结束标记')
    return bin(int.from_bytes(stream, 'little'))[3:]


# ---------------------------------------------------------------- huffman
def _huffman_weights_fse(data: bytes, start: int, size: int) -> list[int]:
    end = start + size
    probs, log, offset = _read_fse_header(data, start, end, 255, 6)
    table = _fse_table(probs, log)
    bits = _backward_bits(data[offset:end])
    total = len(bits)
    bits += '0' * 64
    pos = 0

    def read(n):
        nonlocal pos
        if not n:
            return 0
        value = int(bits[pos:pos + n], 2)
        pos += n
        return value

    state1, state2 = read(log), read(log)
    weights = []
    while True:
        symbol, nb, base = table[state1]
        weights.append(symbol)
        state1 = base + read(nb)
        if pos > total:
            weights.append(table[state2][0])
            break
        symbol, nb, base = table[state2]
        weights.append(symbol)
        state2 = base + read(nb)
        if pos > total:
            weights.append(table[state1][0])
            break
        if len(weights) > 255:
            raise ZstdError('Huffman 权重过多')
    return weights


def _huffman_table(data: bytes, start: int):
    """(lookup dict keyed by the next ``log`` bits, log, next offset)."""
    header = data[start]
    if header < 128:
        weights = _huffman_weights_fse(data, start + 1, header)
        offset = start + 1 + header
    else:
        count = header - 127
        size = (count + 1) // 2
        weights = []
        for byte in data[start + 1:start + 1 + size]:
            weights.extend((byte >> 4, byte & 15))
        weights = weights[:count]
        offset = start + 1 + size
    total = sum(1 << (w - 1) for w in weights if w)
    if not total:
        raise ZstdError('Huffman 权重为空')
    log = total.bit_length()
    if log > 11:
        raise ZstdError('Huffman 码长过大')
    rest = (1 << log) - total
    if rest & (rest - 1):
        raise ZstdError('Huffman 权重不成树')
    weights.append(rest.bit_length())
    counts = [0] * (log + 2)
    for weight in weights:
        if weight > log:
            raise ZstdError('Huffman 权重越界')
        counts[weight] += 1
    starts = [0] * (log + 2)
    nxt = 0
    for weight in range(1, log + 1):
        starts[weight] = nxt
        nxt += counts[weight] << (weight - 1)
    if nxt != 1 << log:
        raise ZstdError('Huffman 表不完整')
    entries = [None] * (1 << log)
    for symbol, weight in enumerate(weights):
        if not weight:
            continue
        length = 1 << (weight - 1)
        entry = (symbol, log + 1 - weight)
        first = starts[weight]
        entries[first:first + length] = [entry] * length
        starts[weight] += length
    lookup = {format(index, f'0{log}b'): entry for index, entry in enumerate(entries)}
    return lookup, log, offset


def _huffman_stream(stream: bytes, table, count: int) -> bytes:
    lookup, log = table
    bits = _backward_bits(stream)
    total = len(bits)
    bits += '0' * log
    pos = 0
    out = bytearray(count)
    for index in range(count):
        symbol, nb = lookup[bits[pos:pos + log]]
        out[index] = symbol
        pos += nb
    if pos != total:
        raise ZstdError('Huffman 位流长度不符')
    return bytes(out)


# ---------------------------------------------------------------- blocks
class _Frame:
    __slots__ = ('huffman', 'tables', 'reps')

    def __init__(self):
        self.huffman = None
        self.tables = [None, None, None]   # literal lengths, offsets, match lengths
        self.reps = [1, 4, 8]


def _literals(data: bytes, pos: int, end: int, frame: _Frame):
    b0 = data[pos]
    kind = b0 & 3
    size_format = (b0 >> 2) & 3
    if kind in (0, 1):
        if size_format in (0, 2):
            regen, head = b0 >> 3, 1
        elif size_format == 1:
            regen, head = (b0 >> 4) + (data[pos + 1] << 4), 2
        else:
            regen, head = (b0 >> 4) + (data[pos + 1] << 4) + (data[pos + 2] << 12), 3
        pos += head
        if kind == 0:
            if pos + regen > end:
                raise ZstdError('原样字面量越界')
            return data[pos:pos + regen], pos + regen
        return bytes((data[pos],)) * regen, pos + 1
    head, width = ((3, 10), (3, 10), (4, 14), (5, 18))[size_format]
    value = int.from_bytes(data[pos:pos + head], 'little')
    mask = (1 << width) - 1
    regen = (value >> 4) & mask
    size = (value >> (4 + width)) & mask
    pos += head
    stop = pos + size
    if stop > end:
        raise ZstdError('压缩字面量越界')
    if kind == 2:
        lookup, log, offset = _huffman_table(data, pos)
        frame.huffman = (lookup, log)
    else:
        if frame.huffman is None:
            raise ZstdError('缺少可沿用的 Huffman 表')
        offset = pos
    table = frame.huffman
    if size_format == 0:
        return _huffman_stream(data[offset:stop], table, regen), stop
    s1 = int.from_bytes(data[offset:offset + 2], 'little')
    s2 = int.from_bytes(data[offset + 2:offset + 4], 'little')
    s3 = int.from_bytes(data[offset + 4:offset + 6], 'little')
    a = offset + 6
    b, c, d = a + s1, a + s1 + s2, a + s1 + s2 + s3
    if d > stop:
        raise ZstdError('Huffman 分流越界')
    each = (regen + 3) // 4
    last = regen - 3 * each
    if last < 0:
        raise ZstdError('Huffman 分流长度错误')
    return (_huffman_stream(data[a:b], table, each) + _huffman_stream(data[b:c], table, each)
            + _huffman_stream(data[c:d], table, each) + _huffman_stream(data[d:stop], table, last)), stop


_DEFAULTS = None


def _default_tables():
    global _DEFAULTS
    if _DEFAULTS is None:
        _DEFAULTS = ((_fse_table(LL_DEFAULT, 6), 6), (_fse_table(OF_DEFAULT, 5), 5), (_fse_table(ML_DEFAULT, 6), 6))
    return _DEFAULTS


def _sequence_table(mode: int, slot: int, data: bytes, pos: int, end: int, frame: _Frame):
    limits = ((35, 9), (31, 8), (52, 9))[slot]
    if mode == 0:
        table = _default_tables()[slot]
    elif mode == 1:
        if pos >= end:
            raise ZstdError('RLE 表缺少符号')
        symbol = data[pos]
        if symbol > limits[0]:
            raise ZstdError('RLE 符号越界')
        table = ([(symbol, 0, 0)], 0)
        pos += 1
    elif mode == 2:
        probs, log, pos = _read_fse_header(data, pos, end, limits[0], limits[1])
        table = (_fse_table(probs, log), log)
    else:
        table = frame.tables[slot]
        if table is None:
            raise ZstdError('缺少可沿用的序列表')
    frame.tables[slot] = table
    return table, pos


def _sequences(data: bytes, pos: int, end: int, frame: _Frame, literals: bytes, out: bytearray) -> None:
    b0 = data[pos]
    if b0 == 0:
        out += literals
        return
    if b0 < 128:
        count, pos = b0, pos + 1
    elif b0 < 255:
        count, pos = ((b0 - 128) << 8) + data[pos + 1], pos + 2
    else:
        count, pos = data[pos + 1] + (data[pos + 2] << 8) + 0x7F00, pos + 3
    modes = data[pos]
    pos += 1
    if modes & 3:
        raise ZstdError('序列压缩模式保留位非零')
    (ll_table, ll_log), pos = _sequence_table(modes >> 6, 0, data, pos, end, frame)
    (of_table, of_log), pos = _sequence_table((modes >> 4) & 3, 1, data, pos, end, frame)
    (ml_table, ml_log), pos = _sequence_table((modes >> 2) & 3, 2, data, pos, end, frame)
    bits = _backward_bits(data[pos:end])
    total = len(bits)
    bits += '0' * 64
    at = 0

    def read(n):
        nonlocal at
        if not n:
            return 0
        value = int(bits[at:at + n], 2)
        at += n
        return value

    ll_state, of_state, ml_state = read(ll_log), read(of_log), read(ml_log)
    reps = frame.reps
    lit = 0
    for index in range(count):
        of_code = of_table[of_state][0]
        ll_code = ll_table[ll_state][0]
        ml_code = ml_table[ml_state][0]
        if of_code > 31 or ll_code > 35 or ml_code > 52:
            raise ZstdError('序列代码越界')
        offset_value = (1 << of_code) + read(of_code)
        base, extra = ML_CODES[ml_code]
        match = base + read(extra)
        base, extra = LL_CODES[ll_code]
        length = base + read(extra)
        if offset_value > 3:
            offset = offset_value - 3
            reps[2], reps[1], reps[0] = reps[1], reps[0], offset
        else:
            which = offset_value - 1 + (length == 0)
            if which == 0:
                offset = reps[0]
            elif which == 1:
                offset = reps[1]
                reps[1], reps[0] = reps[0], offset
            elif which == 2:
                offset = reps[2]
                reps[2], reps[1], reps[0] = reps[1], reps[0], offset
            else:
                offset = reps[0] - 1
                reps[2], reps[1], reps[0] = reps[1], reps[0], offset
        if length:
            if lit + length > len(literals):
                raise ZstdError('字面量不足')
            out += literals[lit:lit + length]
            lit += length
        if offset <= 0 or offset > len(out):
            raise ZstdError('匹配偏移越界')
        start = len(out) - offset
        if offset >= match:
            out += out[start:start + match]
        else:
            chunk = bytes(out[start:])
            out += (chunk * (match // offset + 1))[:match]
        if index + 1 < count:
            _, nb, base = ll_table[ll_state]
            ll_state = base + read(nb)
            _, nb, base = ml_table[ml_state]
            ml_state = base + read(nb)
            _, nb, base = of_table[of_state]
            of_state = base + read(nb)
    if at != total:
        raise ZstdError('序列位流长度不符')
    out += literals[lit:]


def decompress_pure(data: bytes, *, max_output: int = 1 << 31) -> bytes:
    data = bytes(data)
    result = bytearray()
    pos = 0
    size = len(data)
    if size < 4:
        raise ZstdError('不是 zstd 数据')
    while pos < size:
        if size - pos < 4:
            raise ZstdError('zstd 帧被截断')
        magic = int.from_bytes(data[pos:pos + 4], 'little')
        if 0x184D2A50 <= magic <= 0x184D2A5F:
            skip = int.from_bytes(data[pos + 4:pos + 8], 'little')
            pos += 8 + skip
            continue
        if magic != ZSTD_MAGIC:
            if pos == 0:
                raise ZstdError('不是 zstd 数据')
            raise ZstdError('zstd 帧之后有多余数据')
        pos += 4
        descriptor = data[pos]
        pos += 1
        if descriptor & 0x08:
            raise ZstdError('zstd 帧头保留位非零')
        single = (descriptor >> 5) & 1
        checksum = (descriptor >> 2) & 1
        if not single:
            pos += 1
        id_size = (0, 1, 2, 4)[descriptor & 3]
        if id_size and int.from_bytes(data[pos:pos + id_size], 'little'):
            raise ZstdError('这个 zstd 帧需要字典，暂不支持')
        pos += id_size
        pos += ((1 if single else 0), 2, 4, 8)[descriptor >> 6]
        frame = _Frame()
        out = bytearray()
        while True:
            if pos + 3 > size:
                raise ZstdError('zstd 块被截断')
            header = int.from_bytes(data[pos:pos + 3], 'little')
            pos += 3
            last = header & 1
            kind = (header >> 1) & 3
            block = header >> 3
            if kind == 0:
                if pos + block > size:
                    raise ZstdError('原样块越界')
                out += data[pos:pos + block]
                pos += block
            elif kind == 1:
                out += bytes((data[pos],)) * block
                pos += 1
            elif kind == 2:
                if block > MAX_BLOCK or pos + block > size:
                    raise ZstdError('压缩块越界')
                end = pos + block
                literals, at = _literals(data, pos, end, frame)
                _sequences(data, at, end, frame, literals, out)
                pos = end
            else:
                raise ZstdError('zstd 块类型保留')
            if len(result) + len(out) > max_output:
                raise ZstdError('解压后超过大小上限')
            if last:
                break
        if checksum:
            pos += 4
        result += out
    return bytes(result)
