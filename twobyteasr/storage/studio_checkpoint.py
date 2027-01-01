"""Bounded read-only Studio checkpoint reader. No access to project files or models."""
from hashlib import sha256
import json
import struct
import zlib

FAMILY = b'2BYTES'          # any version of a sealed project
MAGIC = b'2BYTES01'
READER = 1                  # what this program understands; a file that needs more says so in ``min_reader``
_HEADER = struct.Struct('<8sQQ')
_LIMIT = 512 << 20
_TOTAL = 2 << 30
_DIRECTORY = 16 << 20
_JOURNAL = 'editor_branch_journal_v1'
_DIRECTORIES = {'blocks', 'fields', 'cues', 'head', 'revision', 'project_id', 'count', 'summary',
                'live_bytes', 'min_reader', 'studio_state', 'generation_metadata', 'journal', 'nodes', 'foreign'}


def extension_groups(index):
    """Directories of opaque blocks supported by newer writers."""
    return {name: rows for name, rows in index.items() if name not in _DIRECTORIES and isinstance(rows, dict)
            and all(isinstance(key, str) for key in rows.values())}


class NewerProject(ValueError):
    """Whole, but written by a later version of the program: never to be taken for a damaged one."""
    def __init__(self):
        super().__init__('这个工程是用较新版本的 2ByteASR 保存的，请先更新程序再打开。文件没有改动。')


def _check(condition):
    if not condition:
        raise ValueError('Studio 增量工程校验失败，请从上一版备份或已验证的副本恢复')


def unpack(data, count, key):
    _check(type(count) is int and 0 < count <= _LIMIT)
    try:
        decoder = zlib.decompressobj()
        value = decoder.decompress(data, count + 1)
    except zlib.error as exc:
        raise ValueError('Studio 工程压缩内容损坏') from exc
    _check(len(value) == count and decoder.eof and not decoder.unused_data and
           sha256(value).hexdigest() == key)
    return value


def _scan(raw, *, recover=False):
    return _scan_tail(raw, bytes(32), {}, 0, recover=recover)


def _scan_tail(raw, chain, known, prefix_size, *, recover=False):
    """Verify only new frames, continuing an already verified prefix."""
    offset, blocks = 0, dict(known)
    latest = None
    while offset < len(raw):
        try:
            header = raw[offset:offset + _HEADER.size]
            _check(len(header) == _HEADER.size)
            magic, size, length = _HEADER.unpack(header)
            if magic != MAGIC and magic.startswith(FAMILY) and magic[6:].isdigit():
                raise NewerProject
            _check(magic == MAGIC and 0 < length <= min(size, _DIRECTORY) and size <= _TOTAL)
            start = offset + _HEADER.size
            end = start + size
            _check(end + 32 <= len(raw))
            digest = sha256(chain + header)
            digest.update(memoryview(raw)[start:end])
            _check(digest.digest() == raw[end:end + 32])
            index = json.loads(raw[start:start + length])
            _check(isinstance(index, dict) and isinstance(index.get('blocks'), dict))
            version = index.get('min_reader', READER)
            if type(version) is not int or version not in range(READER + 1):
                raise NewerProject
            # Only opaque block directories can be carried through an edit.
            # Unknown metadata cannot safely be dropped, even in recovery mode.
            if index.keys() - _DIRECTORIES - extension_groups(index).keys():
                raise NewerProject
            _check(type(index.get('revision')) is int and index['revision'] >= 0
                   and type(index.get('live_bytes')) is int and 0 < index['live_bytes'] <= _TOTAL
                   and isinstance(index.get('head'), str) and isinstance(index.get('project_id'), str)
                   and type(index.get('count')) is int and isinstance(index.get('cues'), list))
            pos = start + length
            added = {}
            for key, pair in index['blocks'].items():
                _check(isinstance(pair, list) and len(pair) == 2 and key not in blocks)
                packed, count = pair
                _check(type(count) is int and type(packed) is int and
                       0 < count <= _LIMIT and 0 < packed <= _LIMIT and pos + packed <= end)
                added[key] = (prefix_size + pos, packed, count)
                pos += packed
            _check(pos == end)
        except (ValueError, RecursionError) as error:
            if not recover or latest is None or isinstance(error, NewerProject):
                raise
            break
        latest = index
        blocks.update(added)
        offset, chain = end + 32, digest.digest()
    _check(latest is not None)
    return latest, blocks, chain, prefix_size + offset


def complete_part(raw):
    """``raw`` up to its last frame that is whole, or None: what is left when the power went during an append."""
    try:
        return raw[:_scan(raw, recover=True)[3]] if raw.startswith(FAMILY) else None
    except (ValueError, RecursionError, TypeError, KeyError, AttributeError):
        return None


def _decode(raw, limit, extensions):
    index, blocks, _, _ = _scan(raw)
    total = 0

    def read(key):
        nonlocal total
        start, packed, count = blocks[key]
        total += count
        _check(total <= limit)
        return json.loads(unpack(memoryview(raw)[start:start + packed], count, key))

    def directory(group):
        return {key: read(digest) for key, digest in group.items()}

    result = directory(index['fields'])
    for name in ('studio_state', 'generation_metadata'):
        result[name] = directory(index[name])
    if 'journal' in index:
        graph = directory(index['journal'])
        graph['nodes'] = directory(index['nodes'])
        _check(graph['head'] == index['head'])
        result['studio_state'][_JOURNAL] = graph
    else:
        _check(index['head'] == 'root')
    result['cues'] = [cue for block in index['cues'] for cue in read(block)]
    _check(len(result['cues']) == index['count'] and result['project_id'] == index['project_id'])
    if extensions is not None:
        for group, rows in extension_groups(index).items():
            extensions[group] = directory(rows)
    return result


def decode(raw, *, limit=_TOTAL, extensions=None):
    try:
        return _decode(raw, min(limit, _TOTAL), extensions)
    except (RecursionError, TypeError, IndexError, KeyError, AttributeError, zlib.error) as exc:
        raise ValueError('无效的 Studio 增量工程') from exc


def summary(data):
    index, _, _, _ = _scan(data)
    _check(isinstance(index.get('summary'), dict))
    return index['summary']
