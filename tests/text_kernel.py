"""The text kernel for tests of the text layer's interface: the real one, or a small stand-in (2026-12-11, M2).

``use(monkeypatch)`` returns the real kernel when this checkout has one with ``render_text`` and
``layout_text``; otherwise it puts a stand-in in its place: every Chinese character is one em wide, other
ones half an em, lines break anywhere, letters are drawn as blocks. Enough to click, type and drag on; it
says nothing about typography (``test_text_layer_hooks`` and the Rust tests do).
"""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

from twobyteasr.playback import content_layer


def _style(frame, at):
    style = dict(frame['style'])
    for span in frame['spans']:
        if span['start'] <= at < span['end']:
            style.update({key: value for key, value in span.items() if key not in ('start', 'end')})
    return style


def _lay(frame):
    text, place = frame['text'], frame['frame']
    wrap = None if frame['path'] else place['w']
    if frame['path']:
        text = text.replace('\n', ' ')
    leading, lines, at = frame['para']['leading'], [], 0
    for part in text.split('\n'):
        row, width, start = [], 0., at
        for offset, char in enumerate(part):
            style = _style(frame, at + offset)
            wide = style['size'] * style['scale_x'] * (1. if ord(char) > 0x2e7f else .5) + style['size'] * style['tracking'] / 1000
            if wrap is not None and row and width + wide > wrap:
                lines.append((start, at + offset, row, width))
                row, width, start = [], 0., at + offset
            row.append((at + offset, width, wide, style))
            width += wide
        lines.append((start, at + len(part), row, width))
        at += len(part) + 1
    heights = [max([entry[3]['size'] for entry in row] or [frame['style']['size']]) * leading for _s, _e, row, _w in lines]
    total = sum(heights)
    top = place['y'] - {'top': 0., 'middle': total / 2, 'bottom': total}[place['valign']] if wrap is None else place['y']
    return lines, heights, top, total, wrap


class StandIn:
    TEXT_VERSION = 'stand-in'

    def __init__(self):
        self.keys, self.calls = set(), dict(render=0, layout=0)

    def register_font(self, key, data, index):
        self.keys.add(key)
        return json.dumps(dict(family='', style='', upem=1000, weight=400, axes=[]))

    def font_registered(self, key):
        return key in self.keys

    def font_to_sfnt(self, data):
        raise ValueError('stand-in')

    def layout_text(self, described):
        self.calls['layout'] += 1
        frame = json.loads(described)
        lines, heights, top, total, wrap = _lay(frame)
        align, x0 = frame['para']['align'], frame['frame']['x']
        out, clusters = [], []
        for index, ((start, end, row, width), height) in enumerate(zip(lines, heights)):
            room = wrap or 0.
            x = x0 + {'center': (room - width) / 2, 'end': room - width}.get(align, 0.)
            y = top
            if frame['path']:
                x, y = frame['path']['offset'] + frame['path']['first'], -height * .8
            out.append(dict(start=start, end=end, x=x, y=y, w=width, h=height, baseline=y + height * .8))
            clusters += [dict(start=at, end=at + 1, line=index, x=x + left, w=wide, rtl=False) for at, left, wide, _style_ in row]
            top += height
        left = min(line['x'] for line in out)
        right = max(line['x'] + line['w'] for line in out)
        block = [left, out[0]['y'], right - left, total]
        return json.dumps(dict(block=block, ink=None, lines=out, clusters=clusters, missing=[]))

    def outline_text(self, described):
        placed = json.loads(self.layout_text(described))
        rows = []
        for cluster in placed['clusters']:
            line = placed['lines'][cluster['line']]
            x0, x1, y0, y1 = cluster['x'] + 2, cluster['x'] + cluster['w'] - 2, line['y'] + 4, line['baseline']
            points = [[x, y, x, y, x, y] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            rows.append(dict(start=cluster['start'], end=cluster['end'], word=0, line=cluster['line'], color=None,
                             paths=[dict(closed=True, pts=points)]))
        return json.dumps(dict(clusters=rows))

    def render_text(self, described, width, height, layout):
        self.calls['render'] += 1
        frame = json.loads(described)
        placed = json.loads(self.layout_text(described))
        picture = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(width / frame['size'][0], height / frame['size'][1])
        paint, count = frame['paint'], max(1, len(placed['clusters']))
        if paint['plate']:
            x, y, w, h = placed['block']
            plate = paint['plate']
            painter.setBrush(QColor.fromRgbF(*plate['color']))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(x - plate['pad_x'], y - plate['pad_y'], w + 2 * plate['pad_x'], h + 2 * plate['pad_y']),
                                    plate['r'], plate['r'])
        for order, cluster in enumerate(placed['clusters']):
            if frame['text'][cluster['start']].isspace():
                continue
            line, style = placed['lines'][cluster['line']], _style(frame, cluster['start'])
            opacity, dx, dy = paint['opacity'], 0., 0.
            for item in frame['animators']:
                chosen, props = item['range'], item['props']
                here = 100. * (order + .5) / count - chosen['offset']
                span = max(1e-6, chosen['end'] - chosen['start'])
                cover = min(1., max(0., (here - chosen['start']) / span)) if chosen['shape'] == 'ramp_up' else \
                    1. - min(1., max(0., (here - chosen['start']) / span)) if chosen['shape'] == 'ramp_down' else \
                    float(chosen['start'] <= here <= chosen['end'])
                cover *= chosen['amount'] / 100.
                if item['wiggle']:
                    cover *= math.sin(order * 2. + item['wiggle']['time'] * 20.)
                opacity *= 1. + (props['opacity'] - 1.) * abs(cover)
                dx, dy = dx + props['x'] * cover, dy + props['y'] * cover
            size = style['size']
            box = QRectF(cluster['x'] + dx + size * .08, line['baseline'] - size * .8 + dy - style['baseline'],
                         cluster['w'] - size * .16, size * .86)
            glyph = QPainterPath()
            glyph.addRect(box)
            glyph.addRect(box.adjusted(size * .16, size * .16, -size * .16, -size * .16))
            painter.setOpacity(min(1., max(0., opacity)))
            reach = sum(stroke['width'] for stroke in paint['strokes'])
            for stroke in reversed(paint['strokes']):
                pen = QPen(QColor.fromRgbF(*stroke['paint'].get('color', (1, 1, 1, 1))), 2 * reach)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.strokePath(glyph, pen)
                reach -= stroke['width']
            if paint['fill']:
                colour = style.get('color') or paint['fill'].get('color') or paint['fill']['gradient']['stops'][0][1]
                painter.fillPath(glyph, QColor.fromRgbF(*colour))
        painter.end()
        straight = picture.convertToFormat(QImage.Format.Format_ARGB32)
        return bytes(straight.constBits())


def use(monkeypatch):
    content_layer.forget()
    from twobyteasr.playback import gpu_engine
    real = gpu_engine.module()
    if real is not None and all(hasattr(real, name) for name in ('render_text', 'layout_text', 'outline_text')):
        return real
    stand_in, original = StandIn(), content_layer.module
    monkeypatch.setattr(content_layer, 'module',
                        lambda call='render_shapes': stand_in if hasattr(stand_in, call) else original(call))
    return stand_in
