"""What the exposure sheet of a paint layer does with its cells (2026-12-11, motion workbench M3).

Small steps on a checked paint document (``timeline/content_paint``), each returning a new layer and leaving
the one it got alone, so the card and the picture share them and tests need no window. No Qt.
"""
from __future__ import annotations

import math

from ..timeline import content_paint as cp

HOLD = 2                            # a new drawing is held two frames ("on twos")


def switched(layer, on, start_ms=0.):
    """Frame by frame on: every drawing in a row, held ``HOLD`` frames, from ``start_ms``. Off: the first
    drawing all the time; the others stay in the document and come back when it is switched on again."""
    if bool(layer['doc']['sheet']) == bool(on):
        return layer
    if not on:
        return cp.with_sheet(layer, None)
    if not layer['doc']['drawings']:
        layer, _id = cp.add_drawing(layer)
    return cp.with_sheet(layer, [(item['id'], HOLD) for item in layer['doc']['drawings']], start_ms)


def current(layer, source_ms):
    """Index of the cell shown at ``source_ms``, or None."""
    found = cp.cell_at(layer, source_ms)
    return None if found is None else found[0]


def cell_times(layer):
    """[(start, end) in source ms] of every cell, the first time round."""
    sheet, step = layer['doc']['sheet'], 1000. / layer['doc']['fps']
    times, at = [], sheet['start_ms']
    for cell in sheet['cells']:
        times.append((at, at + cell['frames'] * step))
        at += cell['frames'] * step
    return times


def drawing_for(layer, source_ms):
    """(layer, drawing id) to draw on at ``source_ms``: the drawing shown there, or a new one. A blank cell
    gets it; after the last cell (when the sheet ends blank) or before the first, the sheet grows to here."""
    shown = cp.drawing_at(layer, source_ms)
    if shown is not None:
        return layer, shown['id']
    layer, made = cp.add_drawing(layer)
    sheet = layer['doc']['sheet']
    if sheet is None:                           # a document without any drawing: the new one is the first
        return layer, made
    found = cp.cell_at(layer, source_ms)
    if found is not None:
        return cp.set_cell(layer, found[0], drawing=made), made
    frame = cp.layer_frame(source_ms - sheet['start_ms'], layer['doc']['fps'])
    cells = [dict(cell) for cell in sheet['cells']]
    start = sheet['start_ms']
    if frame < 0:
        earlier = min(-frame, math.floor(start * layer['doc']['fps'] / 1000. + 1e-6)) or 1
        start = max(0., start - earlier * 1000. / layer['doc']['fps'])
        cells.insert(0, dict(drawing=made, frames=min(HOLD, earlier)))
        if earlier > HOLD:
            cells.insert(1, dict(drawing=None, frames=earlier - HOLD))
    else:
        gap = frame - sum(cell['frames'] for cell in cells)
        if gap > 0:
            cells.append(dict(drawing=None, frames=gap))
        cells.append(dict(drawing=made, frames=HOLD))
    return cp.with_sheet(layer, cells, start, sheet['after']), made


def _after(layer, index):
    return len(layer['doc']['sheet']['cells']) if index is None else index + 1


def new_drawing(layer, index, like=None):
    """(layer, index of the new cell): an empty drawing after cell ``index`` (None: at the end), held as long
    as the cell before it; ``like``: a copy of that drawing's strokes."""
    at = _after(layer, index)
    cells = layer['doc']['sheet']['cells']
    frames = cells[at - 1]['frames'] if at and cells[at - 1]['drawing'] is not None else HOLD
    layer, made = cp.add_drawing(layer, like=like)
    return cp.insert_cell(layer, at, made, min(frames, 24)), at


def new_blank(layer, index):
    at = _after(layer, index)
    return cp.insert_cell(layer, at, None, 1), at


def held(layer, index, frames):
    return cp.set_cell(layer, index, frames=max(1, min(cp.MAX_CELL_FRAMES, int(frames))))


def removed(layer, index):
    """(layer, index to show then): the cell goes, and its drawing with it when no other cell shows it.
    The last cell stays, empty."""
    cells = layer['doc']['sheet']['cells']
    drawing = cells[index]['drawing']
    if len(cells) == 1:
        layer, made = cp.add_drawing(layer)
        layer = cp.set_cell(layer, 0, drawing=made)
        after = 0
    else:
        layer = cp.remove_cell(layer, index)
        after = min(index, len(cells) - 2)
    if drawing is not None and all(cell['drawing'] != drawing for cell in layer['doc']['sheet']['cells']):
        layer = cp.remove_drawing(layer, drawing)
    return layer, after


def moved(layer, index, to):
    """Cell ``index`` put before the cell that is at ``to`` now (``len(cells)``: at the end)."""
    sheet = layer['doc']['sheet']
    cells = [dict(cell) for cell in sheet['cells']]
    cell = cells.pop(index)
    cells.insert(to - 1 if to > index else to, cell)
    return cp.with_sheet(layer, cells, sheet['start_ms'], sheet['after'])


def neighbour(layer, source_ms, direction):
    """Index of the previous (-1) or next (1) cell with a drawing, seen from ``source_ms``; None at the end."""
    cells = layer['doc']['sheet']['cells']
    at = current(layer, source_ms)
    if at is None:
        at = len(cells) if source_ms >= layer['doc']['sheet']['start_ms'] else -1
    at += direction
    while 0 <= at < len(cells):
        if cells[at]['drawing'] is not None:
            return at
        at += direction
    return None


def written(layer, strokes, start_ms, total_ms):
    """``strokes`` written one after another from ``start_ms``, the last done ``total_ms`` later; each takes the
    share of the time it took to draw. Strokes the kernel cannot hurry or slow that much keep its limits."""
    took = [max(20, cp.recorded_ms(stroke)) for stroke in strokes]
    scale = max(1., float(total_ms)) / max(1, sum(took))
    result, at = [], float(start_ms)
    for stroke, long in zip(strokes, took):
        low, high = cp.SPEED_RANGE
        speed = min(high, max(low, max(1, cp.recorded_ms(stroke)) / (long * scale)))
        result.append(cp.clean_stroke(dict(stroke, duration='write_on', t0=round(at, 1), t1=None, speed=round(speed, 4))))
        at += long * scale
    return result
