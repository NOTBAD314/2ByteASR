"""Where the characters of a text layer are: the kernel's ``layout_text`` answer turned into carets, hits and
selection boxes, straight or along the layer's path (2026-12-11, motion workbench M2).

Everything is in layer pixels; positions count code points as the document does. On a path the kernel gives
distances along it (baseline at 0); ``Track`` turns a distance into a place and a direction by the same rule
as the kernel's ``follow`` (reverse, perpendicular, closed paths go round).

Vertical text (M4) is kept the same way: ``x`` and ``w`` of a line or a character are distances down its
column, and ``y`` grows from column to column, that is to the left. ``place`` turns such a point back into the
layer's; every other answer (``box``, ``caret``, ``boxes``) is in layer pixels already. Characters side by side
in one cell (纵中横) have ``stops``, the places between them across the column: there the caret stands upright.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_right

from ..timeline import content_shapes as cs

FLAT = 24                           # pieces one path segment is cut into to measure it


class Track:
    """A text path measured: distance → (x, y, angle)."""

    def __init__(self, path):
        self.reverse, self.perpendicular = path['reverse'], path['perpendicular']
        shape = cs.source_to_path(path['source'])
        self.closed = bool(shape['closed'])
        points = []
        for index in range(cs.segment_count(shape)):
            curve = cs._segment(shape['pts'], index, self.closed)
            first = 0 if not points else 1
            points += [cs.cubic_point(curve, step / FLAT) for step in range(first, FLAT + 1)]
        self.points, self.sums = points, [0.]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            self.sums.append(self.sums[-1] + math.hypot(x1 - x0, y1 - y0))
        self.length = self.sums[-1]

    def at(self, distance):
        """(x, y, angle) on the path; beyond an open end the line goes straight on (the caret stays in sight)."""
        if self.length <= 0 or len(self.points) < 2:
            return (*(self.points[0] if self.points else (0., 0.)), 0.)
        over = 0.
        if self.closed:
            distance %= self.length
        else:
            held = min(max(distance, 0.), self.length)
            distance, over = held, distance - held
        along = self.length - distance if self.reverse else distance
        index = min(max(1, bisect_right(self.sums, along)), len(self.points) - 1)
        (x0, y0), (x1, y1) = self.points[index - 1], self.points[index]
        span = self.sums[index] - self.sums[index - 1]
        share = (along - self.sums[index - 1]) / span if span > 0 else 0.
        dx, dy = (x0 - x1, y0 - y1) if self.reverse else (x1 - x0, y1 - y0)
        size = math.hypot(dx, dy) or 1.
        x, y = x0 + (x1 - x0) * share + dx / size * over, y0 + (y1 - y0) * share + dy / size * over
        return x, y, math.atan2(dy, dx) if self.perpendicular else 0.

    def nearest(self, x, y):
        """(distance along the text's direction, how far away) of the path's point nearest to (x, y)."""
        best = (0., math.inf)
        for index, ((x0, y0), (x1, y1)) in enumerate(zip(self.points, self.points[1:])):
            dx, dy = x1 - x0, y1 - y0
            size = dx * dx + dy * dy
            share = min(1., max(0., ((x - x0) * dx + (y - y0) * dy) / size)) if size > 0 else 0.
            away = math.hypot(x - x0 - dx * share, y - y0 - dy * share)
            if away < best[1]:
                best = self.sums[index] + share * math.sqrt(size), away
        distance, away = best
        return (self.length - distance if self.reverse else distance), away


class LayoutMap:
    """The carets of one layout. ``layer`` is the cleaned document the layout was made from."""

    def __init__(self, answer, layer):
        data = json.loads(answer) if isinstance(answer, (str, bytes)) else answer
        self.lines, self.clusters = data['lines'], data['clusters']
        self.block, self.missing = tuple(data['block']), list(data.get('missing') or ())
        doc = layer['doc']
        self.length = len(doc['text'])
        self.frame, self.size = doc['frame'], doc['style']['size']
        self.track, self.spread = None, 0.
        if doc['path'] is not None:
            self.track = Track(doc['path'])
            if doc['path']['force'] and len(self.clusters) > 1:
                room = self.track.length - doc['path']['first'] - doc['path']['last']
                self.spread = (room - self.lines[0]['w']) / (len(self.clusters) - 1)
        self.columns = data.get('dir') == 'vertical'
        if self.columns:
            self.lines = [dict(line, x=line['y'], y=-line['x'] - line['w'], w=line['h'], h=line['w'], baseline=-line['baseline'])
                          for line in self.lines]
            self.clusters = [dict(cluster, x=cluster['y'], w=cluster['h']) for cluster in self.clusters]
        self.by_line = [[] for _ in self.lines]
        for order, cluster in enumerate(self.clusters):
            self.by_line[cluster['line']].append((cluster, cluster['x'] + self.spread * order))

    # ---- the box round the text
    def box(self):
        """(x, y, w, h): the text's lines, or its frame's width (columns: height) when it wraps in one."""
        x, y, width, height = self.block
        if self.columns:
            if self.frame['h'] is not None:
                y, height = self.frame['y'], self.frame['h']
        elif self.frame['w'] is not None and self.track is None:
            x, width = self.frame['x'], self.frame['w']
        return x, y, width, height

    def line_boxes(self):
        """(x, y, w, h) of every line that has characters, in layer pixels."""
        return [(-line['y'] - line['h'], line['x'], line['h'], line['w']) if self.columns else (line['x'], line['y'], line['w'], line['h'])
                for line in self.lines if line['end'] > line['start']]

    # ---- caret positions
    def line_of(self, position, lean=False):
        """The line a caret at ``position`` stands on. Where a line wraps, one position is both the end of a line
        and the start of the next: ``lean`` picks the former."""
        found = 0
        for index, line in enumerate(self.lines):
            if line['start'] <= position:
                found = index
        return found - 1 if lean and self.wraps(found - 1) and self.lines[found]['start'] == position else found

    def wraps(self, line):
        """Line ``line`` goes on in the next one without a line break."""
        return 0 <= line < len(self.lines) - 1 and self.lines[line + 1]['start'] == self.lines[line]['end']

    def caret_x(self, position, line=None):
        line = self.line_of(position) if line is None else line
        row = self.by_line[line] if line < len(self.by_line) else []
        edge = self.lines[line]['x'] if self.lines else 0.
        if not row:
            return edge
        for cluster, x in row:
            if cluster['start'] <= position < cluster['end']:
                share = (position - cluster['start']) / (cluster['end'] - cluster['start'])
                return x + cluster['w'] * (1. - share if cluster['rtl'] else share)
        before = [(cluster, x) for cluster, x in row if cluster['end'] <= position]
        if before:
            cluster, x = max(before, key=lambda entry: entry[0]['end'])
            return x if cluster['rtl'] else x + cluster['w']
        cluster, x = min(row, key=lambda entry: entry[0]['start'])
        return x + cluster['w'] if cluster['rtl'] else x

    def caret(self, position, lean=False):
        """((x, y) of its top, (x, y) of its foot) in layer pixels."""
        line = self.line_of(position, lean)
        row = self.lines[line]
        for cluster, at in self.by_line[line] if self.columns else ():
            if 'stops' in cluster and cluster['start'] < position < cluster['end']:
                across = self._stop(cluster, position)
                return (across, at), (across, at + cluster['w'])
        x = self.caret_x(position, line)
        return self.place(x, row['y'], row), self.place(x, row['y'] + row['h'], row)

    @staticmethod
    def _stop(cluster, position):
        """Where between the characters of a shared cell ``position`` is, across the column."""
        last = len(cluster['stops']) - 1
        share = (position - cluster['start']) / (cluster['end'] - cluster['start'])
        return cluster['stops'][round(share * last)]

    def place(self, x, y, line):
        """A point of the straight layout where it is seen (on the path when there is one)."""
        if self.columns:
            return -y, x
        if self.track is None:
            return x, y
        px, py, angle = self.track.at(x)
        rise = y - line['baseline']
        return px - rise * math.sin(angle), py + rise * math.cos(angle)

    # ---- selections
    def boxes(self, start, end):
        """The four corners of each stretch of ``start..end``, one per line (more along a path)."""
        found = []
        for index, line in enumerate(self.lines):
            runs = []
            for cluster, x in sorted(self.by_line[index], key=lambda entry: entry[1]):
                first, last = max(start, cluster['start']), min(end, cluster['end'])
                if first >= last:
                    continue
                if 'stops' in cluster and (first, last) != (cluster['start'], cluster['end']):
                    left, right = self._stop(cluster, first), self._stop(cluster, last)
                    found.append([(left, x), (right, x), (right, x + cluster['w']), (left, x + cluster['w'])])
                    continue
                span = cluster['end'] - cluster['start']
                low, high = (first - cluster['start']) / span, (last - cluster['start']) / span
                if cluster['rtl']:
                    low, high = 1. - high, 1. - low
                left, right = x + cluster['w'] * low, x + cluster['w'] * high
                if self.track is None and runs and abs(runs[-1][1] - left) < .5:
                    runs[-1][1] = right
                else:
                    runs.append([left, right])
            if not runs and start <= line['start'] and line['end'] < end:       # an empty line inside the selection
                runs.append([line['x'], line['x'] + self.size * .2])
            top, foot = line['y'], line['y'] + line['h']
            found += [[self.place(x, y, line) for x, y in ((left, top), (right, top), (right, foot), (left, foot))]
                      for left, right in runs]
        return found

    # ---- the pointer
    def hit(self, x, y):
        """(caret position nearest to the layer point (x, y), whether it leans on the line before)."""
        if not self.lines:
            return 0, False
        if self.track is not None:
            distance, _away = self.track.nearest(x, y)
            if self.track.closed and self.clusters:         # a round path: the turn the text is on
                first = min(at for _cluster, at in self.by_line[0])
                distance = first + (distance - first) % self.track.length
                if distance - first > self.lines[0]['w'] / 2 + self.track.length / 2:
                    distance -= self.track.length           # nearer to the text's start, the short way round
            line, x = 0, distance
        else:
            if self.columns:
                x, y = y, -x
            line = min(range(len(self.lines)), key=lambda index: max(self.lines[index]['y'] - y,
                                                                     y - self.lines[index]['y'] - self.lines[index]['h'], 0.))
            for cluster, at in self.by_line[line] if self.columns else ():
                if 'stops' in cluster and at <= x <= at + cluster['w']:
                    position = min(range(cluster['start'], cluster['end'] + 1), key=lambda stop: abs(self._stop(cluster, stop) + y))
                    return position, position == self.lines[line]['end'] and self.wraps(line)
        return self._in_line(line, x)

    def _in_line(self, line, x):
        stops = {self.lines[line]['start'], self.lines[line]['end']}
        for cluster, _x in self.by_line[line]:
            stops.update(range(cluster['start'], cluster['end'] + 1))
        stops = sorted(stop for stop in stops if stop <= self.lines[line]['end'])
        best = min(stops, key=lambda position: abs(self.caret_x(position, line) - x))
        return best, best == self.lines[line]['end'] and self.wraps(line)

    def contains(self, x, y, slack=0.):
        """Whether (x, y) is on the text (its box; along a path: near enough to the line of type)."""
        if self.track is not None:
            distance, away = self.track.nearest(x, y)
            return away <= self.size * 1.1 + slack
        left, top, width, height = self.box()
        return left - slack <= x <= left + width + slack and top - slack <= y <= top + height + slack

    # ---- moving the caret
    def vertical(self, position, step, goal=None, lean=False):
        """(position one line up or down, lean, the x to keep); the text's start or end past the first or last line."""
        line = self.line_of(position, lean)
        goal = self.caret_x(position, line) if goal is None else goal
        wanted = line + step
        if self.track is not None or not 0 <= wanted < len(self.lines):
            return (0 if step < 0 else self.length), False, goal
        return (*self._in_line(wanted, goal), goal)

    def line_ends(self, position, lean=False):
        """(first position, last position, whether that last one leans) of the line the caret is on."""
        if not self.lines:
            return 0, self.length, False
        line = self.line_of(position, lean)
        return self.lines[line]['start'], self.lines[line]['end'], self.wraps(line)


def anchor_for(box, align, valign, columns=False):
    """Where point text of this box is anchored."""
    x, y, width, height = box
    if columns:
        return (x + {'middle': width / 2, 'top': width}.get(valign, 0.), y + {'center': height / 2, 'end': height}.get(align, 0.))
    return (x + {'center': width / 2, 'end': width}.get(align, 0.), y + {'middle': height / 2, 'bottom': height}.get(valign, 0.))


def framed(frame, box, width, align, side=0, columns=False):
    """``frame`` wrapping at ``width``: the edge opposite ``side`` stays (-1: the left handle was moved, 1: the
    right one, 0: the edge the alignment holds on to). Columns wrap at a height: upper and lower handle."""
    if columns:
        x, y, wide, old = box
        y += old - width if side < 0 else {'center': (old - width) / 2, 'end': old - width}.get(align, 0.) if side == 0 else 0.
        if frame['h'] is None:
            x = anchor_for(box, align, frame['valign'], True)[0]
        return dict(frame, x=x if frame['h'] is None else frame['x'], y=y, h=width, w=None if frame['h'] is None else frame['w'])
    x, y, old, _height = box
    if side < 0:
        x = x + old - width
    elif side == 0:
        x += {'center': (old - width) / 2, 'end': old - width}.get(align, 0.)
    return dict(frame, x=x, y=y if frame['w'] is None else frame['y'], w=width, h=None if frame['w'] is None else frame['h'])


def unframed(frame, box, align, columns=False):
    """``frame`` as point text standing where its box was."""
    x, y = anchor_for(box, align, frame['valign'], columns)
    return dict(frame, x=x, y=y, w=None, h=None)
