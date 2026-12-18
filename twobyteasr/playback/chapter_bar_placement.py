"""Where the 章节进度条 can sit without covering the captions (2026-12-10, 章节向导).

User (2026-12-10, draft 2 chosen): the bar's default place (bottom, 40 px from the edge) was exactly
where the captions are. With 「自动避开字幕」 on, the wizard measures the captions (rectangles in
picture pixels, from the caption renderer's own bounds) and moves the bar to the nearest place where
its visible parts stay clear of every one of them. The result is ordinary ``position`` / ``edge`` /
``y`` values: ``chapter_progress_bar.paint_on`` draws them as before, so the preview and every export
show the same place. Plain geometry: safe off the GUI thread.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF

from . import chapter_progress_bar as bar

GAP = 8                 # px of a 1080-line picture kept between the bar and a caption
EDGE_STEP = 2           # px tried between two places on the same side
Y_STEP = .5             # % tried between two custom heights
OTHER_SIDE_COST = 2000  # moving to the other edge only when the side the user chose has no room


def occupied(setting, width, height) -> QRectF:
    """What the bar visibly covers on a ``width`` x ``height`` picture: plate, titles, segments and the
    playhead's solid part (the soft glow of a dot may touch a caption; it does not hide it)."""
    layout = bar.Layout(setting, width, height)
    scale = layout.scale
    left, right = layout.x0, layout.x1
    top, bottom = layout.top - layout.title_room, layout.top + layout.thickness
    if setting['title_mode'] == 'inside':
        top = layout.top
    if setting['plate'] != 'none' or setting.get('plate_image'):
        plate, _path = bar._plate_path(layout, setting)
        left, right = min(left, plate.left()), max(right, plate.right())
        top, bottom = min(top, plate.top()), max(bottom, plate.bottom())
    kind = setting['playhead']
    size = setting['playhead_size'] * scale
    middle = layout.middle + setting['playhead_offset'] * scale
    if kind == 'triangle':
        apex = layout.top + layout.thickness + 2 * scale + setting['playhead_offset'] * scale
        top, bottom = min(top, apex), max(bottom, apex + size * .7)
    elif kind != 'none':
        reach = dict(dot=.45, line=.5, capsule=.31, image=.5, text=.75).get(kind, .5) * size
        top, bottom = min(top, middle - reach), max(bottom, middle + reach)
    return QRectF(left, top, right - left, bottom - top)


def collisions(setting, rects, width, height, gap=GAP) -> list[int]:
    """Indexes of the ``rects`` (picture pixels) the bar would cover, ``gap`` included."""
    if not setting.get('chapters'):
        return []
    room = gap * max(1e-3, float(height) / 1080.)
    box = occupied(setting, width, height).adjusted(-room, -room, room, room)
    return [index for index, rect in enumerate(rects) if box.intersects(QRectF(rect))]


def clear_place(setting, rects, width, height) -> dict | None:
    """The changes (``position`` / ``edge`` / ``y``) that keep the bar off every rect, nearest to where it
    is now: {} when it already is clear, None when there is no such place on the picture."""
    setting = bar.normalized(setting)
    rects = [QRectF(rect) for rect in rects or () if not QRectF(rect).isEmpty()]
    if not rects or not setting['chapters'] or not collisions(setting, rects, width, height):
        return {}
    unit = float(height) / 1080.
    candidates = []
    position = setting['position']
    if position == 'custom':
        steps = round(100 / Y_STEP)
        for step in range(steps + 1):
            y = step * Y_STEP
            candidates.append((abs(y - setting['y']) * height / 100., dict(y=y)))
    else:
        for edge in range(0, 401, EDGE_STEP):
            candidates.append((abs(edge - setting['edge']) * unit, dict(edge=edge)))
        other = 'top' if position == 'bottom' else 'bottom'
        for edge in range(0, 401, EDGE_STEP * 2):
            candidates.append((OTHER_SIDE_COST + edge * unit, dict(position=other, edge=edge)))
    candidates.sort(key=lambda item: item[0])
    for _cost, changes in candidates:
        if not collisions(dict(setting, **changes), rects, width, height):
            return changes
    return None


def clearance(setting, rects, width, height) -> tuple[float, str] | None:
    """How far the bar is from the nearest caption under or over it (picture pixels) and on which side
    of it the bar is ('above' / 'below'); 0 when it covers one, None without chapters or captions."""
    rects = [QRectF(rect) for rect in rects or () if not QRectF(rect).isEmpty()]
    if not rects or not setting.get('chapters'):
        return None
    box = occupied(setting, width, height)
    found = None
    for rect in rects:
        if rect.right() <= box.left() or rect.left() >= box.right():
            continue
        if box.bottom() <= rect.top():
            gap = (rect.top() - box.bottom(), 'above')
        elif rect.bottom() <= box.top():
            gap = (box.top() - rect.bottom(), 'below')
        else:
            gap = (0., 'above' if box.center().y() < rect.center().y() else 'below')
        if found is None or gap[0] < found[0]:
            found = gap
    return found


def zones(rects, gap=0.) -> list[QRectF]:
    """The rects merged wherever they touch or lie within ``gap`` of each other: where the captions are, as
    the wizard frames them (one frame for the usual line at the bottom, another for a moved caption)."""
    merged = [QRectF(rect) for rect in rects or () if not QRectF(rect).isEmpty()]
    joined = True
    while joined:
        joined, out = False, []
        for rect in merged:
            reach = rect.adjusted(-gap, -gap, gap, gap)
            for index, other in enumerate(out):
                if reach.intersects(other):
                    out[index], joined = other.united(rect), True
                    break
            else:
                out.append(rect)
        merged = out
    return merged


def scaled_rects(rects, from_size, to_size) -> list[QRectF]:
    """Caption bounds measured on the captions' play resolution, in the picture's pixels."""
    (fw, fh), (tw, th) = from_size, to_size
    sx, sy = tw / max(1., float(fw)), th / max(1., float(fh))
    return [QRectF(rect.x() * sx, rect.y() * sy, rect.width() * sx, rect.height() * sy) for rect in rects]
