"""Drawing techniques, not subjects: a pixel grid, stacked blocks, brush strokes, cut-paper print, streams.

The author supplies the shape of each one, so any subject can be drawn with any technique and techniques mix in
one picture. Numbers are moved into range; only a drawing with nothing in it is refused. Every tool cuts its
picture into a few ``geo-piece`` groups, which is what lets a drawing be put together and taken apart.
"""
from __future__ import annotations

import math
from random import Random
import re

from .precision_vector import fmt, free_path

KINDS = ('pixels', 'blocks', 'brush', 'print', 'flow')
FIELDS = {'pixels': ('rows', 'cell', 'rim'), 'blocks': ('map', 'paint', 'side', 'cell'),
          'brush': ('strokes', 'dry', 'wash', 'seed'), 'print': ('d', 'under', 'shift', 'dots', 'grain'),
          'flow': ('lines', 'width', 'n', 'gap', 'glow')}
PAINTS = dict(l='light', m='metal', d='deep', e='energy', a='accent')
BOX = (640, 270)            # what one drawing may cover beside a caption
RIM = {(0, 1), (1, 0), (0, -1), (-1, 0)}


def _num(row, key, default, low, high):
    value = row.get(key, default)
    if isinstance(value, str) and re.fullmatch(r'\s*[-+]?\d+(\.\d+)?\s*(px)?\s*', value):
        value = float(value.replace('px', ''))
    if type(value) not in (int, float) or not math.isfinite(value):
        value = default
    return min(high, max(low, value))


def tone(color, amount):
    """``color`` towards black (below 0) or white (above 0)."""
    end = 0 if amount < 0 else 255
    return '#'+''.join(f'{round(v+(end-v)*abs(amount)):02x}' for v in bytes.fromhex(color[1:]))


def _ink(letter, color):
    """A capital letter is the darker shade of the same paint."""
    base = color(PAINTS[letter.lower()])
    return tone(base, -.34) if letter.isupper() else base


def _grid(value, letters, rows, columns, what):
    if isinstance(value, str):
        value = re.split(r'[\n/|]', value)
    if not isinstance(value, list) or not value:
        raise ValueError(f'{what}需要逐行的字符串数组')
    lines = [''.join(map(str, line)) if isinstance(line, list) else str(line) for line in value[:rows]]
    lines = [''.join(c if c in letters else '.' for c in line[:columns]) for line in lines]
    wide = max(map(len, lines), default=0)
    return [line.ljust(wide, '.') for line in lines]


def _pixel_cells(row):
    lines = _grid(row.get('rows', row.get('bits')), 'lmdeaLMDEA', 32, 48, '像素图')
    cells = {(x, y): c for y, line in enumerate(lines) for x, c in enumerate(line) if c != '.'}
    if len(cells) < 6:
        raise ValueError('像素图至少需要 6 格颜色，用 l m e a d 五个字母填')
    if row.get('rim', True) is not False:
        for x, y in list(cells):
            for u, v in RIM:
                cells.setdefault((x+u, y+v), 'd')
    left, top = min(x for x, _ in cells), min(y for _, y in cells)
    wide, high = max(x for x, _ in cells)-left+1, max(y for _, y in cells)-top+1
    size = max(3, min(round(_num(row, 'cell', 99, 3, 60)), int(min(BOX[0]/wide, BOX[1]/high))))
    return {(x-left, y-top): c for (x, y), c in cells.items()}, wide, high, size


def _pixels(row, index, color):
    cells, wide, high, size = _pixel_cells(row)
    bands = min(6, max(2, high//3))
    painted = [dict() for _ in range(bands)]
    count = 0
    for band in range(bands):
        lo, hi = high*band//bands, high*(band+1)//bands
        open_runs = {}
        runs = []
        for y in range(lo, hi):
            x, now = 0, {}
            while x < wide:
                c = cells.get((x, y))
                start = x
                while x < wide and cells.get((x, y)) == c:
                    x += 1
                if c:
                    now[start, x-start, c] = open_runs.get((start, x-start, c)) or [start, y, x-start, 0, c]
                    now[start, x-start, c][3] += 1
            runs += [run for key, run in open_runs.items() if key not in now]
            open_runs = now
        runs += open_runs.values()
        count += len(runs)
        for x, y, w, h, c in runs:
            painted[band].setdefault(c, []).append(f'M{x} {y}h{w}v{h}h-{w}z')
    if count > 640:
        raise ValueError('像素图的碎格太多，请合并成大块颜色')
    body = ''.join('<g class="geo-piece">'+''.join(f'<path fill="{_ink(c, color)}" d="{"".join(d)}"/>'
                   for c, d in sorted(band.items(), key=lambda item: item[0].lower() != 'd'))+'</g>' for band in painted if band)
    return f'<g transform="scale({size}) translate({fmt(-wide/2)} {fmt(-high/2)})">{body}</g>', ''


def _block_map(row):
    heights = _grid(row.get('map'), '123456789', 9, 9, '方块高度图')
    columns = {(x, y): int(c) for y, line in enumerate(heights) for x, c in enumerate(line) if c != '.'}
    if not columns:
        raise ValueError('方块高度图需要 1–9 的高度，0 表示空')

    def paints(key):
        if key not in row:
            return {}
        return {(x, y): c for y, line in enumerate(_grid(row[key], 'lmdeaLMDEA', 9, 9, '方块颜色图'))
                for x, c in enumerate(line) if c != '.'}
    top, side = paints('paint'), paints('side')
    points = [((x-y)*1., (x+y)*.5-h) for (x, y), h in columns.items()]
    left, right = min(p[0] for p in points)-1, max(p[0] for p in points)+1
    roof = min(p[1] for p in points)-.5
    floor = max((x+y)*.5 for x, y in columns)+.5
    size = max(7., min(_num(row, 'cell', 99, 7, 90), BOX[0]/(right-left), BOX[1]/(floor-roof)))
    return columns, top, side, size, (left, roof, right, floor)


def _blocks(row, index, color):
    columns, top, side, s, (left, roof, right, floor) = _block_map(row)
    cx, cy = (left+right)/2, (roof+floor)/2

    def at(x, y, h):
        return f'{fmt(((x-y)-cx)*s)} {fmt(((x+y)*.5-h-cy)*s)}'
    ranks, seams = {}, {}
    for (x, y), h in columns.items():
        rank = ranks.setdefault(x+y, {})
        roof_ink = _ink(top.get((x, y), 'e'), color)
        wall = _ink(side.get((x, y), top.get((x, y), 'e')), color)
        a, b, c, d = (x-.5, y-.5), (x+.5, y-.5), (x+.5, y+.5), (x-.5, y+.5)
        rank.setdefault(roof_ink, []).append(f'M{at(*a, h)}L{at(*b, h)} {at(*c, h)} {at(*d, h)}Z')
        for (p, q), behind, shade in (((d, c), columns.get((x, y+1), 0), -.16), ((c, b), columns.get((x+1, y), 0), -.42)):
            if behind < h:
                rank.setdefault(tone(wall, shade), []).append(f'M{at(*p, h)}L{at(*q, h)} {at(*q, behind)} {at(*p, behind)}Z')
                seams.setdefault(x+y, []).extend(f'M{at(*p, level)}L{at(*q, level)}' for level in range(behind+1, h))
    line, width = color('deep'), fmt(max(1., s*.055))
    body = ''
    for key in sorted(ranks):
        body += '<g class="geo-piece">'+''.join(
            f'<path fill="{ink}" stroke="{line}" stroke-width="{width}" d="{"".join(d)}"/>' for ink, d in ranks[key].items())
        if seams.get(key):
            body += f'<path fill="none" stroke="{line}" stroke-width="{width}" opacity=".5" d="{"".join(seams[key])}"/>'
        body += '</g>'
    return body, ''


def _points(value, low, high, fields, bounds):
    result = []
    for point in value if isinstance(value, list) else ():
        if isinstance(point, dict):
            point = [point.get(k) for k in ('x', 'y', 'w')[:fields]]
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        kept = [_num({'v': v}, 'v', 0, -edge, edge) for v, edge in zip(point, bounds)]
        if len(kept) < fields:
            kept.append(None)
        if not result or abs(kept[0]-result[-1][0])+abs(kept[1]-result[-1][1]) >= 3:
            result.append(kept)
    return result[:high] if len(result) >= low else []


def _curve(points, steps):
    """The points of a smooth line through ``points``, with whatever each of them carries."""
    ends = [points[0], *points, points[-1]]
    out = []
    for i in range(1, len(ends)-2):
        a, b, c, d = ends[i-1:i+3]
        for n in range(steps):
            t = n/steps
            out.append([.5*(2*q+(r-p)*t+(2*p-5*q+4*r-s)*t*t+(3*q-p-3*r+s)*t**3) for p, q, r, s in zip(a, b, c, d)])
    return out+[list(points[-1])]


def _ribbon(line, widths, low=0., high=1., offset=0., reverse=False):
    """A closed strip along ``line``. Written backwards it cuts a gap out of the strip around it."""
    last = len(line)-1
    first, final = round(low*last), max(round(low*last)+1, round(high*last))
    upper, lower = [], []
    for i in range(first, min(last, final)+1):
        (x0, y0), (x1, y1) = line[max(0, i-1)][:2], line[min(last, i+1)][:2]
        length = math.hypot(x1-x0, y1-y0) or 1
        nx, ny = -(y1-y0)/length, (x1-x0)/length
        x, y, w = line[i][0], line[i][1], widths[i]
        for side, sign in ((upper, -1), (lower, 1)):
            k = offset*w+sign*w*(1 if not offset and low == 0 else .05)
            side.append(f'{round(x+nx*k)} {round(y+ny*k)}')
    ring = upper+lower[::-1]
    return 'M'+'L'.join(ring[::-1] if reverse else ring)+'Z'


def _brush_strokes(row):
    strokes = row.get('strokes')
    if isinstance(strokes, list) and strokes and isinstance(strokes[0], (list, tuple)) and strokes[0] and not isinstance(strokes[0][0], (list, tuple, dict)):
        strokes = [strokes]
    strokes = [p for p in (_points(s.get('points') if isinstance(s, dict) else s, 2, 9, 3, (560, 215, 70)) for s in (strokes or [])[:6]) if p]
    if not strokes:
        raise ValueError('笔画需要 strokes，每笔是 [x,y,半宽] 的点，至少两点')
    for stroke in strokes:
        for i, point in enumerate(stroke):
            if point[2] is None:
                point[2] = 14*math.sin(math.pi*min(.92, max(.12, (i+.5)/len(stroke))))+3
            point[2] = max(.8, abs(point[2]))
    return strokes


def _brush(row, index, color):
    ink = color(row.get('ink', 'deep') if row.get('ink') != 'none' else 'deep')
    dry, wash = _num(row, 'dry', .45, 0, 1), _num(row, 'wash', 0, 0, 1)
    rng = Random(round(_num(row, 'seed', 7, 0, 99999))+index)
    body = ''
    for stroke in _brush_strokes(row):
        line = _curve(stroke, max(4, min(12, 40//len(stroke))))
        widths = [max(.8, p[2]*rng.uniform(.9, 1.1)) for p in line]
        d = _ribbon(line, widths)
        # Bristles part towards the end of a stroke; the gaps are real holes, so they work on any footage.
        for _ in range(round(dry*9)):
            start = rng.uniform(.18, .72)
            d += _ribbon(line, widths, start, min(1, start+rng.uniform(.16, .42)), rng.uniform(-.8, .8), True)
        soft = (f'<path fill="{ink}" opacity="{fmt(.08+.16*wash)}" d="{_ribbon(line, [w*1.9+7 for w in widths])}"/>' if wash else '')
        body += f'<g class="geo-piece">{soft}<path fill="{ink}" d="{d}"/></g>'
    return body, ''


def _print(row, index, color):
    d = free_path(row.get('d'))
    main = color(row.get('ink', 'energy') if row.get('ink') != 'none' else row.get('fill', 'energy'))
    under = row.get('under', 'accent')
    shift = row.get('shift')
    dx, dy = (_num({'v': v}, 'v', 0, -28, 28) for v in (shift if isinstance(shift, list) and len(shift) == 2 else (9, 7)))
    body = ''
    if under in PAINTS.values():
        body += f'<g class="geo-piece"><path fill="{color(under)}" transform="translate({fmt(dx)} {fmt(dy)})" d="{d}"/></g>'
    body += f'<g class="geo-piece"><path fill="{main}" d="{d}"/></g>'
    dots, extra = row.get('dots'), ''
    if dots in PAINTS.values():
        grain, name = fmt(_num(row, 'grain', 11, 6, 26)), f'dots{index}{dots}'
        extra = (f'<pattern id="{name}" width="{grain}" height="{grain}" patternUnits="userSpaceOnUse" patternTransform="rotate(24)">'
                 f'<circle cx="{fmt(float(grain)/2)}" cy="{fmt(float(grain)/2)}" r="{fmt(float(grain)*.27)}" fill="{color(dots)}"/></pattern>')
        body += f'<g class="geo-piece"><path fill="url(#{name})" d="{d}"/></g>'
    return body, extra


def _flow_lines(row):
    lines = row.get('lines')
    if isinstance(lines, list) and lines and isinstance(lines[0], (list, tuple)) and lines[0] and not isinstance(lines[0][0], (list, tuple, dict)):
        lines = [lines]
    lines = [p for p in (_points(s, 2, 9, 2, (560, 215)) for s in (lines or [])[:5]) if p]
    if not lines:
        raise ValueError('流线需要 lines，每条是 [x,y] 的点，至少两点')
    return lines


def _flow(row, index, color):
    ink = color(row.get('ink', 'energy') if row.get('ink') != 'none' else 'energy')
    glow = color(row['glow']) if row.get('glow') in PAINTS.values() else tone(ink, .55)
    lines = _flow_lines(row)
    copies = min(round(_num(row, 'n', 1, 1, 5)), 10//len(lines))
    wide, gap = _num(row, 'width', 13, 1.5, 60), _num(row, 'gap', 24, 3, 80)
    body = ''
    for points in lines:
        for k in range(copies):
            lift = (k-(copies-1)/2)*gap
            line = _curve([[x, y+lift*(1+.12*math.sin(x/90))] for x, y in points], max(4, min(12, 40//len(points))))
            last = len(line)-1
            widths = [max(.7, wide*(1-.17*k)*math.sin(math.pi*min(1, max(0, i/last)))**.62) for i in range(last+1)]
            crest = 'M'+'L'.join(f'{round(x)} {round(y-w*.55)}' for (x, y), w in zip(line, widths))
            body += (f'<g class="geo-piece"><path fill="{ink}" opacity="{fmt(1-.16*k)}" d="{_ribbon(line, widths)}"/>'
                     f'<path class="geo-stream" fill="none" stroke="{glow}" stroke-width="{fmt(max(1.2, wide*.2))}" stroke-linecap="round" '
                     f'pathLength="100" stroke-dasharray="26 14 8 52" d="{crest}"/></g>')
    return body, ''


_DRAW = dict(pixels=_pixels, blocks=_blocks, brush=_brush, print=_print, flow=_flow)


def draw(row, index, color):
    """``(markup, definitions)``; the markup carries its own paints."""
    return _DRAW[row['kind']](row, index, color)


def bounds(row):
    """Extent before the layer is moved or turned."""
    kind = row['kind']
    if kind == 'pixels':
        _, wide, high, size = _pixel_cells(row)
        return -wide*size/2, -high*size/2, wide*size/2, high*size/2
    if kind == 'blocks':
        _, _, _, s, (left, roof, right, floor) = _block_map(row)
        return (left-right)*s/2, (roof-floor)*s/2, (right-left)*s/2, (floor-roof)*s/2
    if kind == 'print':
        from .precision_language import _bounds
        return _bounds(dict(kind='path', d=free_path(row.get('d'))))
    if kind == 'brush':
        points = [(x, y, w) for stroke in _brush_strokes(row) for x, y, w in stroke]
    else:
        spread = _num(row, 'width', 13, 1.5, 60)+_num(row, 'gap', 24, 3, 80)*(_num(row, 'n', 1, 1, 5)-1)/2
        points = [(x, y, spread) for line in _flow_lines(row) for x, y in line]
    return (min(x-w for x, _, w in points), min(y-w for _, y, w in points),
            max(x+w for x, _, w in points), max(y+w for _, y, w in points))


def pieces(markup):
    return markup.count('class="geo-piece"')
