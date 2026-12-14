"""A small PSD writer: layers (the bottom one first) with groups, masks, clipping and blend modes, for samples and tests."""
import struct

import numpy as np


def _packed(row) -> bytes:
    """PackBits of one row."""
    out, at, data = bytearray(), 0, bytes(row)
    while at < len(data):
        run = 1
        while run < 128 and at + run < len(data) and data[at + run] == data[at]:
            run += 1
        if run > 2:
            out += bytes([257 - run, data[at]])
            at += run
            continue
        end = at + 1
        while end < len(data) and end - at < 128 and not (end + 2 < len(data) and data[end] == data[end + 1] == data[end + 2]):
            end += 1
        out += bytes([end - at - 1]) + data[at:end]
        at = end
    return bytes(out)


def _plane(plane, how) -> bytes:
    if how == 'raw':
        return struct.pack('>H', 0) + plane.tobytes()
    rows = [_packed(row) for row in plane]
    return struct.pack('>H', 1) + b''.join(struct.pack('>H', len(row)) for row in rows) + b''.join(rows)


def _block(key, data) -> bytes:
    data += b'\0' * (len(data) % 2)
    return b'8BIM' + key + struct.pack('>I', len(data)) + data


def _record(name, box, channels, *, blend=b'norm', opacity=1., clipped=False, visible=True, divider=None, mask=None) -> bytes:
    out = struct.pack('>4iH', *box, len(channels)) + b''.join(struct.pack('>hI', number, len(data)) for number, data in channels)
    short = name.encode('ascii', 'replace')[:255]
    pascal = bytes([len(short)]) + short
    pascal += b'\0' * (-len(pascal) % 4)
    extra = struct.pack('>I', 0) if mask is None else struct.pack('>I4iBBxx', 20, *mask, 0, 0)
    extra += struct.pack('>I', 0) + pascal + _block(b'luni', struct.pack('>I', len(name)) + name.encode('utf-16-be'))
    if divider is not None:
        extra += _block(b'lsct', struct.pack('>I', divider))
    return out + b'8BIM' + blend + struct.pack('>BBBxI', round(opacity * 255), clipped, 0 if visible else 2, len(extra)) + extra


def write_psd(path, size, layers) -> None:
    """``layers``: dicts with name, rgba, x, y and optionally opacity, visible, clipped, blend, how ('rle' or 'raw'),
    mask ((h, w) uint8 in the layer's place), or with group (its name), layers, visible, opacity."""
    records, planes = [], []

    def add(record, channels):
        records.append(record)
        planes.append(b''.join(data for _number, data in channels))

    def walk(rows):
        for row in rows:
            if 'group' in row:
                empty = [(number, struct.pack('>H', 0)) for number in (-1, 0, 1, 2)]
                add(_record('</Layer group>', (0, 0, 0, 0), empty, divider=3), empty)
                walk(row['layers'])
                add(_record(row['group'], (0, 0, 0, 0), empty, divider=1, blend=b'pass', opacity=row.get('opacity', 1.),
                            visible=row.get('visible', True)), empty)
                continue
            rgba, how = np.asarray(row['rgba']), row.get('how', 'rle')
            box = row['y'], row['x'], row['y'] + rgba.shape[0], row['x'] + rgba.shape[1]
            channels = [(-1, _plane(rgba[..., 3], how))] + [(k, _plane(rgba[..., k], how)) for k in range(3)]
            mask = row.get('mask')
            if mask is not None:
                channels.append((-2, _plane(mask, how)))
            add(_record(row['name'], box, channels, blend=row.get('blend', b'norm'), opacity=row.get('opacity', 1.),
                        clipped=row.get('clipped', False), visible=row.get('visible', True), mask=None if mask is None else box), channels)
    walk(layers)
    info = struct.pack('>h', len(records)) + b''.join(records) + b''.join(planes)
    info += b'\0' * (-len(info) % 4)
    section = struct.pack('>I', len(info)) + info + struct.pack('>I', 0)
    with open(path, 'wb') as stream:
        stream.write(b'8BPS' + struct.pack('>H6xHIIHH', 1, 3, size[1], size[0], 8, 3) + struct.pack('>II', 0, 0))
        stream.write(struct.pack('>I', len(section)) + section)
        stream.write(struct.pack('>H', 0) + bytes(3 * size[0] * size[1]))
