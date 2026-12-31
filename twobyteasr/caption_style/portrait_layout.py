"""Frame-local composition. All rectangles are pixel edges, before viewport fitting."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from PySide6.QtCore import QRectF

SIZES = {'16:9': (1920, 1080), '9:16': (1080, 1920),
         '1:1': (1080, 1080), '4:5': (1080, 1350)}
PEOPLE = {'face', 'vtuber', 'host'}


@dataclass(frozen=True)
class Region:
    kind: str
    box: QRectF


@dataclass(frozen=True)
class Block:
    key: str
    width: float
    height: float
    # Normalized center in output coordinates. A bilingual pair shares one lock.
    lock: tuple[float, float] | None = None
    preferred: tuple[float, float] | None = None
    parts: tuple = ()


def from_masks(tagged_masks, source_ms, size):
    """Read tracked alpha at source PTS. Inversion/effect styling is not object geometry."""
    import numpy as np
    result = []
    for kind, mask in tagged_masks:
        (x, y, _, _), alpha, _ = mask.region_alpha(source_ms, size, styled=False)
        rows = np.flatnonzero(alpha.any(axis=1))
        if rows.size:
            cols = np.flatnonzero(alpha.any(axis=0))
            result.append(Region(kind, QRectF(x + int(cols[0]), y + int(rows[0]),
                                              int(cols[-1]-cols[0]+1), int(rows[-1]-rows[0]+1))))
    return result


def from_snapshots(snapshots):
    """Active render instances only. Preserve the renderer's internal translation offsets."""
    from .bilingual_layout import is_companion
    from .collision_layout import solve_layout, visual_bounds
    items = tuple(snapshots)
    if len({(s.playres_x, s.playres_y) for s in items}) > 1:
        raise ValueError('字幕设计尺寸不一致')
    boxes = {}
    for s in items:
        rect = getattr(s, 'collision_bounds', None)
        if rect is None:
            if s.style_recipe.get('webTheme'):
                raise ValueError('请先量测 HTML 字幕边界')
            rect = visual_bounds(s)
        boxes[s.cue_id] = QRectF(rect) if isinstance(rect, QRectF) else QRectF(*rect)
    if len(boxes) != len(items):
        raise ValueError('需要唯一的字幕实例 ID')
    base = solve_layout(items, bounds_for=lambda s: boxes[s.cue_id])
    groups = {}
    for s in items:
        key = s.cue_id[:-3] if is_companion(s.cue_id) else s.cue_id
        groups.setdefault(key, []).append(s)
    blocks = []
    for key, group in groups.items():
        union = QRectF()
        for s in group:
            union = union.united(boxes[s.cue_id])
        first = group[0]
        x = union.center().x()/first.playres_x
        y = union.center().y()/first.playres_y
        lock = (x, y) if any(getattr(s, 'position_locked', False) for s in group) else None
        preferred = (x, y-base.offsets.get(first.cue_id, 0.)/first.playres_y)
        parts = tuple((s.cue_id, boxes[s.cue_id].translated(-union.topLeft())) for s in group)
        blocks.append(Block(key, union.width(), union.height(), lock, preferred, parts))
    return blocks


def fit(src, area):
    scale = min(area.width()/src.width(), area.height()/src.height())
    rect = QRectF(0, 0, src.width()*scale, src.height()*scale)
    rect.moveCenter(area.center())
    return rect


@dataclass(frozen=True)
class View:
    source: QRectF
    target: QRectF

    def map(self, rect):
        x, y = self.target.x(), self.target.y()
        sx = self.target.width()/self.source.width()
        sy = self.target.height()/self.source.height()
        return QRectF(x+(rect.x()-self.source.x())*sx, y+(rect.y()-self.source.y())*sy,
                      rect.width()*sx, rect.height()*sy)


@dataclass
class Plan:
    size: tuple
    safe: QRectF
    views: tuple
    obstacles: list
    captions: dict
    layers: dict
    errors: list
    notes: list
    mode: str

    @property
    def ready(self):
        return not self.errors

    def parameters(self):
        if not self.ready:
            raise ValueError('、'.join(self.errors))
        return dict(size=list(self.size), mode=self.mode, safe=self.safe.getRect(),
                    views=[dict(source=v.source.getRect(), target=v.target.getRect()) for v in self.views],
                    layers={k: v.getRect() for k, v in self.layers.items()})


def _clamp(value, lo, hi):
    return max(lo, min(value, hi))


def _camera(frame, area, regions, last, notes):
    people = [r.box for r in regions if r.kind in PEOPLE]
    if not people:
        notes.append('未取得人物追踪，保留全景')
        return View(frame, fit(frame, area))
    required = QRectF()
    for r in regions:
        required = required.united(r.box)
    focus = sum(b.center().x() for b in people)/len(people)
    wanted = frame.height()*area.width()/area.height()
    # Keep full source height. Widen when far-apart subjects need more room.
    margin = frame.width()*.025
    width = min(frame.width(), max(wanted, required.width()+2*margin))
    if last and last.width() > width:
        width = max(width, last.width()-frame.width()*.012)
    lo = max(0., required.right()+margin-width)
    hi = min(frame.width()-width, required.left()-margin)
    if lo > hi:
        lo, hi = max(0., required.right()-width), min(frame.width()-width, required.left())
    center = focus
    if last:
        delta = focus-last.center().x()
        center = last.center().x() + (0 if abs(delta) < width*.035 else
                                      _clamp(delta*.25, -width*.04, width*.04))
    crop = QRectF(_clamp(center-width/2, lo, hi), 0, width, frame.height())
    if not all(crop.contains(r.box) for r in regions):
        crop = frame
    if crop.width() > wanted+.01:
        notes.append('已缩小取景以保留保护区')
    return View(crop, fit(crop, area))


def _views(frame, canvas, regions, mode, last, notes, errors):
    if mode == 'fit':
        return (View(frame, fit(frame, canvas)),)
    if mode == 'follow':
        return (_camera(frame, canvas, regions, last, notes),)
    if mode != 'split':
        raise ValueError(mode)
    hosts = [r for r in regions if r.kind in ('host', 'vtuber')]
    if not hosts:
        errors.append('请先指定主播或 VTuber 蒙版')
        return (View(frame, fit(frame, canvas)),)
    cut = canvas.height()*.60
    game = QRectF(0, 0, canvas.width(), cut)
    bottom = QRectF(0, cut, canvas.width(), canvas.height()-cut)
    box = QRectF()
    for host in hosts:
        box = box.united(host.box)
    padded = box.adjusted(-box.width()*.15, -box.height()*.15, box.width()*.15, box.height()*.15)
    crop = frame.intersected(padded)
    if last is not None:
        # Hold through detector noise. Outside that band ease toward the new
        # crop only while the latest subject remains completely visible.
        delta = [end-start for start,end in zip(last.getCoords(), crop.getCoords())]
        if max(map(abs, delta)) < .035*min(last.width(), last.height()):
            candidate = last
        else:
            candidate = last.adjusted(*(n*.25 for n in delta))
        if candidate.contains(box) and frame.contains(candidate):
            crop = candidate
    # Never introduce fragments of a second face or baked-in line at the crop edge.
    while True:
        before = crop
        for r in regions:
            if crop.intersects(r.box):
                crop = crop.united(r.box)
        if before == crop:
            break
    return View(frame, fit(frame, game)), View(crop, fit(crop, bottom))


def _place(block, canvas, safe, occupied, previous):
    scale = min(1., safe.width()/block.width, safe.height()/block.height)
    if block.lock is not None:
        return _slot(block, canvas, safe, occupied, None, scale)
    # Legacy raw-image previews have no text to wrap. Derive the available
    # gaps from actual obstacle edges. Studio text always uses canvas_leases.
    scales = {scale}
    if not block.parts:
        for minimum, maximum, length, start, stop in (
                (safe.left(), safe.right(), block.width, QRectF.left, QRectF.right),
                (safe.top(), safe.bottom(), block.height, QRectF.top, QRectF.bottom)):
            starts = [minimum, *(stop(r)+1 for r in occupied)]
            ends = [maximum, *(start(r)-1 for r in occupied)]
            scales.update((b-a)/length for a in starts for b in ends
                          if minimum <= a < b <= maximum and (b-a)/length <= scale)
    for candidate in sorted(scales, reverse=True):
        box = _slot(block, canvas, safe, occupied, previous, candidate)
        if box is not None:
            return box
    return None


def _slot(block, canvas, safe, occupied, previous, scale):
    w = min(safe.width(), block.width*scale)
    h = min(safe.height(), block.height*scale)
    if block.lock is not None:
        x, y = block.lock
        return QRectF(x*canvas.width()-w/2, y*canvas.height()-h/2, w, h)
    px, py = block.preferred or (.5, 1.)
    left, top = safe.left(), safe.top()
    right, bottom = max(left, safe.right()-w), max(top, safe.bottom()-h)
    x = _clamp(px*canvas.width()-w/2, left, right)
    y = _clamp(py*canvas.height()-h/2, top, bottom)
    if previous is not None:
        x = _clamp(previous.center().x()-w/2, left, right)
        y = _clamp(previous.center().y()-h/2, top, bottom)
    preferred = QRectF(x, y, w, h)
    if not any(preferred.intersects(r) for r in occupied):
        return preferred
    xs, ys = {left, right, x}, {top, bottom, y}
    for box in occupied:
        xs.update((box.left()-w-1, box.right()+1))
        ys.update((box.top()-h-1, box.bottom()+1))
    for a, b in sorted(((a,b) for a in xs if left <= a <= right
                        for b in ys if top <= b <= bottom),
                       key=lambda p: ((p[0]-x)**2*2+(p[1]-y)**2, p[1], p[0])):
        candidate = QRectF(a,b,w,h)
        if not any(candidate.intersects(r) for r in occupied):
            return candidate
    return None


def solve(source_size, ratio, mode, regions, blocks, previous=None, inset=(.05,.08)):
    width, height = SIZES[ratio]
    canvas = QRectF(0, 0, width, height)
    frame = QRectF(0, 0, *source_size)
    if not all(isfinite(v) for v in source_size) or not frame.isValid() or not all(0 <= n < .5 for n in inset):
        raise ValueError('画布尺寸或安全区无效')
    dx, dy = width*inset[0], height*inset[1]
    safe = canvas.adjusted(dx,dy,-dx,-dy)
    regions, blocks = tuple(regions), tuple(blocks)
    if any(not all(isfinite(n) for n in r.box.getRect()) or not r.box.isValid() or not frame.contains(r.box) for r in regions):
        raise ValueError('保护区超出来源尺寸')
    if len({b.key for b in blocks}) != len(blocks):
        raise ValueError('字幕群组重复')
    if previous and (previous.size != (width,height) or previous.mode != mode or not previous.ready):
        previous = None
    notes, errors = [], []
    last = previous.views[-1].source if previous else None
    views = _views(frame, canvas, regions, mode, last, notes, errors)
    obstacles = [Region(r.kind, v.map(r.box)) for v in views for r in regions
                 if v.source.intersects(r.box)]
    result = Plan((width,height), safe, views, obstacles, {}, {}, errors, notes, mode)
    gap = min(width,height)*.008
    occupied = [r.box.adjusted(-gap,-gap,gap,gap) for r in obstacles]
    for b in sorted(blocks, key=lambda c: (c.lock is None, -c.width*c.height, c.key)):
        if not all(isfinite(n) and n > 0 for n in (b.width, b.height)):
            raise ValueError('字幕尺寸无效')
        if any(not isfinite(n) for pair in (b.lock, b.preferred) if pair for n in pair):
            raise ValueError('字幕锚点无效')
        prior = previous.captions.get(b.key) if previous else None
        box = _place(b, canvas, safe, occupied, prior)
        if box is None:
            errors.append(f'{b.key} 找不到安全空位，请改全景或调整字幕大小')
            continue
        if (not safe.adjusted(-1e-6,-1e-6,1e-6,1e-6).contains(box)
                or any(box.intersects(r) for r in occupied)):
            errors.append(f'{b.key} 锁定位置冲突，请解锁或移回安全区')
        if box.width() < min(b.width, safe.width())-.01:
            notes.append(f'{b.key} 已等比缩小以避让，请确认可读性')
        result.captions[b.key] = box
        occupied.append(box.adjusted(-gap,-gap,gap,gap))
        local = QRectF(0,0,b.width,b.height)
        transform = View(local, box)
        for key, part in b.parts or ((b.key, local),):
            if not part.isValid() or key in result.layers or not local.adjusted(-1e-6,-1e-6,1e-6,1e-6).contains(part):
                raise ValueError('字幕图层 ID 重复或边界无效')
            result.layers[key] = transform.map(part)
    return result
