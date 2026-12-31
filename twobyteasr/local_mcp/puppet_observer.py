"""Pictures of a puppet for an external agent: the real engine's frames with what the agent asks to see over them.

``Observer`` is one thread with an engine of its own, so a picture never waits for the GUI, nor the preview for a
picture. ``submit(draw)`` gives a ticket at once; ``state(ticket)`` says whether the file is there (``Tickets``, which
``production_look`` uses for pictures of the film). The files are in
``<settings folder>/mcp/puppet-observe/``; the newest ``KEPT`` of the last ``DAYS`` days stay. The engine is started for
the first picture and ended after ``IDLE_S`` without one, when the core pack's files are about to change, and on
``close``.

``layout`` says where a puppet's parts, bones and pins are at a moment, without the engine: what ``puppet_get_bounds``
answers and what the overlays are drawn at. A part that pins bend (ARAP) is only estimated there (``approximate``); the
picture under the overlay is always the engine's.

Nothing of ``twobyteasr.puppet`` is imported before a function here is called.
"""
from __future__ import annotations

import math
import queue
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from . import mcp_common as common

OVERLAYS = ('wireframe', 'bones', 'weights', 'pins', 'names', 'grid')
KEPT, DAYS, IDLE_S = 60, 2, 20.
SIDES = 128, 2048                       # of a picture that is sent back
TICKETS = 64                            # remembered; their files may live longer
MAX_PIXELS, MAX_EDGE = 7680*4320, 8192  # of one engine frame (puppet/README.md)
SURVEY_SIDE, MARGIN = 256, .06          # finding what is drawn: the stage's longer side; air round it, of its longer side
COLOURS = ('#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#12a5b5', '#f032e6', '#7a9a01', '#b35c5c', '#008080',
           '#8f5fd0', '#9a6324', '#c99700', '#800000', '#2f8f5b', '#808000', '#c9703a', '#000075')
PIN_COLOURS = {'fixed': '#e6194b', 'bend': '#f58231', 'position': '#3cb44b'}


class NotReady(Exception):
    """No engine to draw with. ``args[0]``: why, for the person."""


class Refused(Exception):
    """The engine would not draw this document."""


def folder() -> Path:
    return common.settings_root()/'mcp'/'puppet-observe'


def prune(directory: Path, *, days=DAYS, kept=KEPT, made=lambda path: True) -> None:
    """Remove old pictures; never fails. ``made``: which files of the folder are ours to remove."""
    try:
        files = sorted((path for path in directory.iterdir() if path.is_file() and made(path)),
                       key=lambda path: path.stat().st_mtime, reverse=True)
        oldest = time.time()-days*86400
        for number, path in enumerate(files):
            if number >= kept or path.stat().st_mtime < oldest:
                path.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------- where things are

def _mapped(matrix, points):
    """``points`` (N, 2) through [a, b, c, d, tx, ty]: x' = a x + c y + tx, y' = b x + d y + ty."""
    import numpy as np
    a, b, c, d, tx, ty = matrix
    return np.stack([a*points[:, 0]+c*points[:, 1]+tx, b*points[:, 0]+d*points[:, 1]+ty], -1)


def _root_matrix(document, root):
    x, y = document['canvas']['width']/2, document['canvas']['height']/2
    a, b = root['scale']*math.cos(root['rotation']), root['scale']*math.sin(root['rotation'])
    return a, b, -b, a, x+root['x']-a*x+b*y, y+root['y']-b*x-a*y


def weight_table(mesh):
    """(vertices, bones) of a mesh's ``weights``, or None."""
    import numpy as np
    weights = mesh.get('weights') if mesh else None
    if not weights or not weights.get('bones'):
        return None
    table, data, at = np.zeros((len(mesh['vertices'])//2, len(weights['bones']))), weights['data'], 0
    for vertex in range(len(table)):
        count = int(data[at])
        for k in range(count):
            table[vertex, int(data[at+1+2*k])] += data[at+2+2*k]
        at += 1+2*count
    return table


def _sheet(rect, cells=4):
    """A plain grid over a part that has no mesh of its own."""
    import numpy as np
    x, y, width, height = rect
    points = np.array([(x+width*i/cells, y+height*j/cells) for j in range(cells+1) for i in range(cells+1)], float)
    corners = [(j*(cells+1)+i, j*(cells+1)+i+1, (j+1)*(cells+1)+i) for j in range(cells) for i in range(cells)]
    corners += [(j*(cells+1)+i+1, (j+1)*(cells+1)+i+1, (j+1)*(cells+1)+i) for j in range(cells) for i in range(cells)]
    return points, np.array(corners, int)


def _warped(points, part, warp):
    """``points`` moved by a part's warp grid: ``(cols+1) x (rows+1)`` displacements, row by row."""
    import numpy as np
    cols, rows = (part.get('warp') or {}).get('cols', 4), (part.get('warp') or {}).get('rows', 4)
    grid = np.asarray(warp, float).reshape(rows+1, cols+1, 2)
    x, y, width, height = part['rect']
    u, v = np.clip((points[:, 0]-x)/width, 0, 1)*cols, np.clip((points[:, 1]-y)/height, 0, 1)*rows
    i, j = np.minimum(u.astype(int), cols-1), np.minimum(v.astype(int), rows-1)
    s, t = (u-i)[:, None], (v-j)[:, None]
    return points+(1-t)*((1-s)*grid[j, i]+s*grid[j, i+1])+t*((1-s)*grid[j+1, i]+s*grid[j+1, i+1])


def layout(document, record, ms) -> dict:
    """Where everything is at source time ``ms``, in canvas pixels, root included:

    ``parts``: {id: {points (N, 2), triangles (M, 3), mesh, opacity, visible, approximate}}, ``bones``: {id: (head,
    tail)}, ``pins``: {id: (x, y)}."""
    import numpy as np
    from ..puppet import rig
    from ..puppet.pose import pose_at
    drawn = rig.drawn_document(document)
    pose = pose_at(drawn, record, ms)
    root = _root_matrix(document, pose['root'])
    meshes = {mesh['part']: mesh for mesh in reversed(document['meshes'])}
    skins, states, shapes = pose.get('bones') or {}, pose.get('parts') or {}, pose.get('shapes') or {}
    identity = 1., 0., 0., 1., 0., 0.
    parts = {}
    for part in document['parts']:
        mesh, state = meshes.get(part['id']), states.get(part['id']) or {}
        if mesh is not None and mesh['vertices']:
            points, triangles = np.asarray(mesh['vertices'], float).reshape(-1, 2), np.asarray(mesh['triangles'], int).reshape(-1, 3)
        else:
            points, triangles = _sheet(part['rect'])
        approximate = False
        if mesh is not None:                        # bent by pins: the engine's business, guessed here
            moved = [(pin['position'], (pose['pins'][pin['id']]['x']-pin['position'][0],
                                        pose['pins'][pin['id']]['y']-pin['position'][1]))
                     for pin in drawn['pins'] if pin['mesh'] == mesh['id'] and pin['id'] in pose['pins']]
            turned = any(pose['pins'][pin['id']].get('rotation') for pin in drawn['pins']
                         if pin['mesh'] == mesh['id'] and pin['id'] in pose['pins'])
            if turned or any(by != (0, 0) for _at, by in moved):
                approximate = True
                moved += [(pin['position'], (0, 0)) for pin in drawn['pins']
                          if pin['mesh'] == mesh['id'] and pin['id'] not in pose['pins']]
                at, by = np.array([at for at, _by in moved], float), np.array([by for _at, by in moved], float)
                pull = 1/(((points[:, None]-at[None])**2).sum(-1)+1.)
                points = points+(pull@by)/pull.sum(1, keepdims=True)
            for shape in document.get('shapes') or ():
                if shape['mesh'] == mesh['id'] and shapes.get(shape['id']):
                    points = points+shapes[shape['id']]*np.asarray(shape['offsets'], float).reshape(-1, 2)
        if state.get('warp'):
            points = _warped(points, part, state['warp'])
        table = weight_table(mesh)
        if table is not None and skins:
            bones = mesh['weights']['bones']
            points = sum(table[:, k:k+1]*_mapped(skins.get(bone, identity), points) for k, bone in enumerate(bones))
        if state.get('m'):
            points = _mapped(state['m'], points)
        parts[part['id']] = dict(points=_mapped(root, points), triangles=triangles, mesh=mesh, approximate=approximate,
                                 opacity=float(state.get('opacity', part.get('opacity', 1.))), visible=part['visible'])
    bones = {}
    for bone in document.get('bones') or ():
        ends = np.array([bone['head'], bone['tail']], float)
        ends = _mapped(root, _mapped(skins.get(bone['id'], identity), ends))
        bones[bone['id']] = tuple(ends[0]), tuple(ends[1])
    pins = {name: place[:2] for name, place in rig.handles(document, record, ms).items() if name != 'root'}
    return dict(parts=parts, bones=bones, pins=pins)


def box(points) -> dict:
    left, top = points.min(0)
    right, bottom = points.max(0)
    return dict(x=round(float(left), 1), y=round(float(top), 1), width=round(float(right-left), 1),
                height=round(float(bottom-top), 1))


# ---------------------------------------------------------------- one picture

class View:
    """What one picture shows: ``roi`` (x, y, width, height) in canvas pixels, the whole stage without."""

    def __init__(self, document, roi=None):
        stage = document['stage']
        self.stage = stage['x'], stage['y'], stage['width'], stage['height']
        self.box = tuple(map(float, roi)) if roi else tuple(map(float, self.stage))

    def scale(self, side) -> float:
        """Picture pixels per canvas pixel for a picture at most ``side`` on its longer side."""
        wide, high = self.stage[2:]
        wanted = side/max(self.box[2:])
        return min(wanted, MAX_EDGE/wide, MAX_EDGE/high, math.sqrt(MAX_PIXELS/(wide*high)))


def _checkers(height, width):
    import numpy as np
    y, x = np.mgrid[0:height, 0:width]
    return np.where(((x//12+y//12) % 2 == 0)[..., None], 236., 212.).repeat(3, 2)


def columns_for(count, box) -> int:
    """How many of ``count`` pictures of ``box`` (x, y, width, height) go side by side in one sheet."""
    return min(count, max(1, round(math.sqrt(count*box[3]/box[2]*1.4))))


def _stage_frame(painter, document, record, ms, scale):
    """The engine's frame of the whole stage at ``scale`` picture pixels per canvas pixel: (h, w, 4) uint8 BGRA."""
    from ..puppet import clip_binding, picture
    stage = document['stage']
    width, height = max(1, round(stage['width']*scale)), max(1, round(stage['height']*scale))
    fps = clip_binding.frame_rate(record)
    number = picture.frame_index(ms, fps)
    drawn = painter.render(picture.PuppetFrame(binding=record, frame=number, fps=fps, time_ms=number*1000/fps,
                                               pixels=picture.size_only(height, width), purpose='export'))
    if drawn is None:
        raise Refused(_why(painter, record['doc']))
    return drawn


def framed(painter, document, moments, overlays=(), cancelled=lambda: False) -> tuple | None:
    """(x, y, width, height) in canvas pixels round what the engine draws at any of ``moments`` ((record, ms, ...)),
    and round the parts, bones and pins the ``overlays`` draw, with ``MARGIN`` of air, within the stage. A stage has
    free room on every side for what sways out; most of it is empty in most frames. None when nothing is drawn."""
    import numpy as np
    whole = View(document)
    scale = whole.scale(SURVEY_SIDE)
    x, y, wide, high = whole.stage
    found = []
    for record, ms, *_said in moments:
        if cancelled():
            raise InterruptedError
        alpha = _stage_frame(painter, document, record, ms, scale)[..., 3]
        across, down = np.flatnonzero(alpha.any(0)), np.flatnonzero(alpha.any(1))
        if len(across):
            found.append((x+across[0]/scale, y+down[0]/scale, x+(across[-1]+1)/scale, y+(down[-1]+1)/scale))
        if set(overlays)-{'grid'}:
            where = layout(document, record, ms)
            points = [state['points'] for part, state in ((part, where['parts'][part['id']]) for part in document['parts'])
                      if part['visible'] and state['opacity'] > 0]
            points += [np.array(ends, float) for ends in where['bones'].values()]
            points += [np.array([place], float) for place in where['pins'].values()]
            if points:
                every = np.concatenate(points)
                found.append((*every.min(0), *every.max(0)))
    if not found:
        return None
    left, top = min(row[0] for row in found), min(row[1] for row in found)
    right, bottom = max(row[2] for row in found), max(row[3] for row in found)
    air = max(8., MARGIN*max(right-left, bottom-top))
    left, top = max(left-air, x), max(top-air, y)
    right, bottom = min(right+air, x+wide), min(bottom+air, y+high)
    if right-left < 4 or bottom-top < 4:
        return None
    return left, top, right-left, bottom-top


def frame(painter, document, record, ms, view, side):
    """(BGR picture of the view (h, w, 3) uint8 over a checker board, picture pixels per canvas pixel)."""
    import numpy as np
    scale = view.scale(side)
    x, y, wide, high = view.stage
    width, height = max(1, round(wide*scale)), max(1, round(high*scale))
    drawn = _stage_frame(painter, document, record, ms, scale)
    left, top = round((view.box[0]-x)*scale), round((view.box[1]-y)*scale)
    right, bottom = round((view.box[0]+view.box[2]-x)*scale), round((view.box[1]+view.box[3]-y)*scale)
    out = _checkers(max(1, bottom-top), max(1, right-left))
    x0, y0, x1, y1 = max(left, 0), max(top, 0), min(right, width), min(bottom, height)
    if x1 > x0 and y1 > y0:
        part = drawn[y0:y1, x0:x1].astype(np.float32)
        alpha, place = part[..., 3:]/255, (slice(y0-top, y1-top), slice(x0-left, x1-left))
        out[place] = out[place]*(1-alpha)+part[..., :3]*alpha
    return np.rint(out).astype(np.uint8), scale


def _why(painter, sha) -> str:
    """The engine's own words for a document it does not draw."""
    from ..puppet import engine_process
    try:
        entry = painter._document(sha)
        if entry is not None and painter._engine is not None:
            painter._engine.call('open', timeout=20, doc=sha, document=entry.document, textures=entry.textures)
    except engine_process.EngineUnavailable as exc:
        return exc.remote_message or str(exc)
    except Exception as exc:  # noqa: BLE001 - only a hint
        return str(exc)
    return '木偶文档或贴图读不出来，或这一刻的姿态引擎画不了'


def _colour(index):
    from PySide6.QtGui import QColor
    return QColor(COLOURS[index % len(COLOURS)])


def _font():
    """For ids, which an agent has to read letter by letter: never a caption font that happens to be loaded."""
    from PySide6.QtGui import QFont
    font = QFont()
    font.setFamilies(['Segoe UI', 'Microsoft YaHei UI', 'Microsoft YaHei', 'PingFang SC', 'Source Han Sans SC'])
    font.setPixelSize(13)
    return font


def decorate(pixels, document, record, ms, view, scale, overlays, bone=''):
    """``pixels`` as a QImage with the overlays drawn over it. Returns (image, notes)."""
    import numpy as np
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
    height, width = pixels.shape[:2]
    data = np.dstack([pixels, np.full((height, width), 255, np.uint8)]).copy()
    image = QImage(data.data, width, height, width*4, QImage.Format.Format_RGB32).copy()
    notes = []
    if not overlays:
        return image, notes
    where = layout(document, record, ms)
    bones = {item['id']: number for number, item in enumerate(document.get('bones') or ())}

    def at(point):
        return QPointF((point[0]-view.box[0])*scale, (point[1]-view.box[1])*scale)
    shown = [(part, where['parts'][part['id']]) for part in sorted(document['parts'], key=lambda part: part['order'])
             if part['visible'] and where['parts'][part['id']]['opacity'] > 0]
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_font())

        def label(point, text, colour):
            rect = painter.fontMetrics().boundingRect(text)
            x = min(max(0., point.x()), max(0., width-rect.width()-6.))
            y = min(max(15., point.y()), height-3.)
            painter.fillRect(QRectF(x, y-13, rect.width()+6, 17), QColor(0, 0, 0, 170))
            painter.setPen(QColor(colour).lighter(150))
            painter.drawText(QPointF(x+3, y), text)
        if 'grid' in overlays:
            step = next(n*10**e for e in range(0, 6) for n in (1, 2, 5) if n*10**e*scale >= 64)
            painter.setPen(QPen(QColor(0, 60, 160, 90), 1))
            for axis in (0, 1):
                value = math.ceil(view.box[axis]/step)*step
                while value < view.box[axis]+view.box[2+axis]:
                    place = (value-view.box[axis])*scale
                    painter.setPen(QPen(QColor(0, 60, 160, 90), 1))
                    painter.drawLine(*((QPointF(place, 0), QPointF(place, height)) if axis == 0 else
                                       (QPointF(0, place), QPointF(width, place))))
                    label(QPointF(place+2, 14) if axis == 0 else QPointF(0, place+14), str(value), '#88b0ff')
                    value += step
        if 'weights' in overlays:
            painted = False
            for part, state in shown:
                table = weight_table(state['mesh'])
                if table is None:
                    continue
                names = state['mesh']['weights']['bones']
                if bone:
                    heat = table[:, names.index(bone)] if bone in names else np.zeros(len(table))
                    colours = np.stack([255*np.clip(2*heat, 0, 1), 255*np.clip(2-2*heat, 0, 1)*(heat > .003)+60*(heat <= .003),
                                        np.where(heat <= .003, 200, 40)], -1)
                else:
                    palette = np.array([_colour(bones.get(name, 0)).getRgb()[:3] for name in names], float)
                    colours = table@palette
                painted = True
                painter.setPen(Qt.PenStyle.NoPen)
                for corners in state['triangles']:
                    red, green, blue = colours[corners].mean(0)
                    painter.setBrush(QColor(int(min(red, 255)), int(min(green, 255)), int(min(blue, 255)), 150))
                    painter.drawPolygon(QPolygonF([at(state['points'][corner]) for corner in corners]))
            if not painted:
                notes.append('没有零件带骨骼权重，weights 没有可画的')
        if 'wireframe' in overlays:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            generated = []
            for number, (part, state) in enumerate(shown):
                colour = _colour(number)
                colour.setAlpha(190)
                if state['mesh'] is not None and not state['mesh']['vertices']:
                    generated.append(part['id'])
                painter.setPen(QPen(colour, 1))
                for corners in state['triangles']:
                    painter.drawPolygon(QPolygonF([at(state['points'][corner]) for corner in corners]))
            if generated:
                notes.append('这些零件的网格由引擎按轮廓现做，文档里没有存顶点，线框只画示意方格：'+', '.join(generated[:12]))
        if any(state['approximate'] for _part, state in shown) and {'wireframe', 'weights'} & set(overlays):
            notes.append('被图钉拉动的零件，线框和权重画的是估计的位置；底下的画面是引擎画的，以画面为准')
        if 'names' in overlays:
            for number, (part, state) in enumerate(shown):
                found, colour = box(state['points']), _colour(number)
                corner = at((found['x'], found['y']))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(colour, 1.5, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(corner, at((found['x']+found['width'], found['y']+found['height']))))
                tags = '/'.join(tag for tag in part['tags'] if not tag.startswith('group:'))
                label(corner+QPointF(2, 14), f"{part['id']} {part['name']}"+(f' [{tags}]' if tags else ''), colour)
        if 'bones' in overlays:
            for item in document.get('bones') or ():
                head, tail = map(at, where['bones'][item['id']])
                colour = _colour(bones[item['id']])
                thick = 4 if item['id'] == bone else 2
                side = QPointF(tail.y()-head.y(), head.x()-tail.x())*.09
                middle = head+(tail-head)*.18
                painter.setPen(QPen(QColor(0, 0, 0, 200), thick))
                painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), 150))
                painter.drawPolygon(QPolygonF([head, middle+side, tail, middle-side]))
                painter.setBrush(colour)
                painter.drawEllipse(head, 4, 4)
                label(head+(tail-head)*.5+QPointF(6, 4), item['id'] if item['id'] == item['name'] else
                      f"{item['id']} {item['name']}", colour)
            if not document.get('bones'):
                notes.append('这个木偶没有骨骼')
        if 'pins' in overlays:
            for chain in document['chains']:
                nodes = [at(where['pins'][node]) for node in chain.get('nodes') or () if node in where['pins']]
                if chain['kind'] == 'pins' and len(nodes) > 1:
                    painter.setPen(QPen(QColor('#ffffff'), 4))
                    painter.drawPolyline(QPolygonF(nodes))
                    painter.setPen(QPen(QColor('#c2187a'), 2))
                    painter.drawPolyline(QPolygonF(nodes))
            on_chain = {node for chain in document['chains'] for node in chain.get('nodes') or ()}
            for pin in document['pins']:
                if pin['id'] not in where['pins']:
                    continue
                place, colour = at(where['pins'][pin['id']]), QColor(PIN_COLOURS[pin['kind']])
                painter.setPen(QPen(QColor('#ffffff'), 2))
                painter.setBrush(colour)
                painter.drawEllipse(place, 5, 5)
                label(place+QPointF(8, 4), f"{pin['id']} {pin['kind']}" if pin['id'] not in on_chain else pin['id'], colour)
            if not document['pins']:
                notes.append('这个木偶没有图钉')
    finally:
        painter.end()
    return image, notes


def sheet(images, captions, columns):
    """Pictures of one size side by side in one, ``columns`` wide, each with its caption in the corner."""
    from PySide6.QtGui import QColor, QImage, QPainter
    rows, gap = math.ceil(len(images)/columns), 4
    wide, high = images[0].width(), images[0].height()
    whole = QImage(columns*(wide+gap)-gap, rows*(high+gap)-gap, QImage.Format.Format_RGB32)
    whole.fill(QColor('#202020'))
    brush = QPainter(whole)
    try:
        brush.setFont(_font())
        for number, (image, caption) in enumerate(zip(images, captions)):
            x, y = (number % columns)*(wide+gap), (number//columns)*(high+gap)
            brush.drawImage(x, y, image)
            _lettered(brush, x, y, caption)
    finally:
        brush.end()
    return whole


def _lettered(painter, x, y, text):
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor
    rect = painter.fontMetrics().boundingRect(text)
    painter.fillRect(QRectF(x, y, rect.width()+8, 18), QColor(0, 0, 0, 190))
    painter.setPen(QColor('#ffffff'))
    painter.drawText(QPointF(x+4, y+13), text)


def snapshot(document, moments, *, columns=1, roi=None, overlays=(), bone='', side=1024):
    """The work for one picture: ``moments`` are (record, source ms, caption), several are laid out ``columns`` wide
    (None: as suits their shape). Without ``roi`` it shows what is drawn (``framed``), or the whole stage when nothing is.
    The work gets the engine's painter and the file to write, and returns what is said about it."""
    def draw(painter, path):
        nonlocal columns
        view = View(document, roi or framed(painter, document, moments, overlays))
        if columns is None:
            columns = columns_for(len(moments), view.box)
        images, notes, scale = [], [], 1.
        for record, ms, _caption in moments:
            pixels, scale = frame(painter, document, record, ms, view, side/columns if len(moments) > 1 else side)
            image, said = decorate(pixels, document, record, ms, view, scale, overlays, bone)
            images.append(image)
            notes += [note for note in said if note not in notes]
        said = dict(overlays=list(overlays), notes=notes, view=_shown_box(view, roi))
        if len(images) == 1:
            shown = images[0]
            said['canvas_at'] = dict(x=round(view.box[0], 2), y=round(view.box[1], 2), pixels_per_canvas_pixel=round(scale, 5),
                                     note='canvas = x + picture_px / pixels_per_canvas_pixel')
        else:
            said['cells'] = [caption for _record, _ms, caption in moments]
            said['columns'] = columns
            shown = sheet(images, said['cells'], columns)
        said.update(width=shown.width(), height=shown.height())
        temporary = path.with_name(path.name+'.tmp')
        if not shown.save(str(temporary), 'PNG'):
            raise OSError('图片写不进设置目录')
        temporary.replace(path)
        return said
    return draw


def film(document, moments, *, fps, roi=None, side=512, progress=None, cancelled=lambda: False):
    """The work for a moving picture (animated WebP) of (record, source ms) moments."""
    def draw(painter, path):
        from PIL import Image
        view, images = View(document, roi or framed(painter, document, moments, cancelled=cancelled)), []
        for number, (record, ms) in enumerate(moments):
            if cancelled():
                raise InterruptedError
            pixels, _scale = frame(painter, document, record, ms, view, side)
            images.append(Image.fromarray(pixels[..., ::-1].copy()))
            if progress is not None and number % 5 == 0:
                progress({'done': number, 'total': len(moments)})
        temporary = path.with_name(path.name+'.tmp')
        images[0].save(temporary, 'WEBP', save_all=True, append_images=images[1:], duration=round(1000/fps), loop=0,
                       quality=80, method=2)
        temporary.replace(path)
        return dict(width=images[0].width, height=images[0].height, frames=len(images), fps=fps, view=_shown_box(view, roi))
    return draw


def _shown_box(view, roi) -> dict:
    """What part of the canvas a picture shows, in canvas pixels, and whether it was asked for or framed by itself."""
    return dict(x=round(view.box[0], 2), y=round(view.box[1], 2), width=round(view.box[2], 2), height=round(view.box[3], 2),
                framing='roi' if roi else 'drawn' if view.box != view.stage else 'stage')


# ---------------------------------------------------------------- the thread

def unavailable(code: str) -> str:
    """Why there is no engine and what the person has to do, for a code of ``engine_process`` or ``picture``."""
    if code in ('not_installed', 'outdated', 'entry_tampered', 'core_pack_busy', 'core_pack_changed'):
        size = ''
        try:
            from ..local_models import optional_components
            archive = optional_components.component('puppet-core-pack').archive
            if archive is None:
                return '这个版本的兔白字幕还没有可下载的木偶动画核心包，画不了木偶；MCP 不会代为下载。'
            size = f'（约 {max(1, round(archive.size/1048576))} MB）'
        except Exception:  # noqa: BLE001 - the size is a nicety
            pass
        return f'要先在 模型工坊 → 扩展组件 下载或更新「木偶动画核心包」{size}；MCP 不会代为下载。'
    if code == 'node_missing':
        return '程序自带的 Node 运行环境缺失或损坏，请修复安装后再试。'
    if code == 'protocol_mismatch':
        return '已安装的木偶动画核心包和这一版程序不配套，请在 模型工坊 → 扩展组件 更新。'
    return f'木偶引擎没能启动（{code}）。'


class _Release:
    def __init__(self):
        self.done = threading.Event()


class Tickets:
    """Files made one after another on a thread of its own: a ticket at once, its state whenever somebody asks."""

    def __init__(self, name):
        self._name, self._queue, self._thread, self._lock = name, queue.SimpleQueue(), None, threading.Lock()
        self._tickets: OrderedDict[str, dict] = OrderedDict()
        self._closed = False

    def submit(self, draw, suffix='') -> str:
        """A ticket for what ``draw(ticket)`` makes; it returns what is added to the ticket's state."""
        ticket = uuid.uuid4().hex
        with self._lock:
            if self._closed:
                raise NotReady('MCP 访问已关闭')
            self._tickets[ticket] = dict(status='pending', done=threading.Event())
            while len(self._tickets) > TICKETS:
                self._tickets.popitem(last=False)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()
        self._queue.put((ticket, draw, suffix))
        return ticket

    def state(self, ticket) -> dict | None:
        """``status`` pending, ready (with ``file`` and what the work said) or failed (with ``error``, (code, text))."""
        with self._lock:
            found = self._tickets.get(str(ticket))
            return None if found is None else {key: value for key, value in found.items() if key != 'done'}

    @property
    def closed(self) -> bool:
        """Nobody wants the work any more: what is running may stop."""
        return self._closed

    def wait(self, ticket, cancelled=lambda: False) -> dict:
        """For a worker thread: the state once the work is over."""
        with self._lock:
            done = self._tickets[ticket]['done']
        while not done.wait(.1):
            if cancelled() or self._closed:
                raise InterruptedError
        return self.state(ticket)

    def close(self) -> None:
        with self._lock:
            self._closed, thread = True, self._thread
        if thread is not None:
            self._queue.put(None)
            thread.join(1.5)

    def _run(self):
        while (job := self._queue.get()) is not None and not self._closed:
            ticket, draw, _suffix = job
            try:
                result = dict(status='ready', **draw(ticket))
            except BaseException as exc:  # noqa: BLE001 - told to whoever asks for the ticket
                result = dict(status='failed', error=self._error(exc))
            self._settle(ticket, result)

    def _settle(self, ticket, result):
        with self._lock:
            found = self._tickets.get(ticket)
            if found is not None:
                found.update(result)
                found['done'].set()

    @staticmethod
    def _error(exc):
        if isinstance(exc, InterruptedError):
            return 'cancelled', '已取消'
        return 'execution_failed', f'没有画出来：{type(exc).__name__}: {exc}'


def told(tickets, ticket) -> dict:
    """What the stdio process hears that asks for a ticket: its state, or the error the work ended with."""
    from .mcp_bridge import BridgeError
    state = tickets.state(ticket) if tickets is not None else None
    if state is None:
        raise BridgeError('not_found', '没有这张图片，请重新请求')
    if state['status'] == 'failed':
        raise BridgeError(*state['error'])
    return state


class Observer(Tickets):
    """``submit(draw, suffix)``: ``draw(painter, path)`` gets the engine's painter and the file to write."""

    def __init__(self):
        super().__init__('puppet-observer')
        self._unhold = None

    def _release(self):
        """The core pack's files are about to change: let the engine go."""
        mark = _Release()
        self._queue.put(mark)
        mark.done.wait(2)

    def _run(self):
        painter = None
        while True:
            try:
                job = self._queue.get(timeout=IDLE_S) if painter is not None else self._queue.get()
            except queue.Empty:
                painter = self._let_go(painter)
                continue
            if job is None or self._closed:
                self._let_go(painter)
                if self._unhold is not None:
                    self._unhold()
                return
            if isinstance(job, _Release):
                painter = self._let_go(painter)
                job.done.set()
                continue
            ticket, draw, suffix = job
            try:
                painter = painter or self._painter()
                directory = folder()
                directory.mkdir(parents=True, exist_ok=True)
                prune(directory)
                path = directory/(ticket+suffix)
                result = dict(status='ready', file=path.name, **self._drawn(painter, draw, path))
            except BaseException as exc:  # noqa: BLE001 - told to whoever asks for the ticket
                result = dict(status='failed', error=self._error(exc))
                if not isinstance(exc, (Refused, InterruptedError)):
                    painter = self._let_go(painter)
            self._settle(ticket, result)

    @staticmethod
    def _drawn(painter, draw, path):
        from ..puppet import picture
        try:
            return draw(painter, path)
        except picture.Unavailable as exc:
            if exc.reason != 'core_pack_changed':
                raise
            painter.warm()                      # the pack was updated meanwhile: once more with the new one
            return draw(painter, path)

    def _painter(self):
        from ..local_models import optional_components
        from ..puppet import picture
        if picture.renderer_identity() == 'none':
            raise picture.Unavailable('not_installed')
        if self._unhold is None:
            self._unhold = optional_components.on_release(picture.CORE_PACK, self._release)
        from ..puppet.engine_renderer import EngineRenderer
        painter = EngineRenderer('export')      # waits long and keeps no frames
        painter.warm()
        return painter

    @staticmethod
    def _let_go(painter):
        if painter is not None:
            try:
                painter.close()
            except Exception:  # noqa: BLE001 - it is gone either way
                pass

    @staticmethod
    def _error(exc):
        from ..puppet import engine_process, picture
        if isinstance(exc, picture.Unavailable):
            return 'configuration_required', unavailable(exc.reason)
        if isinstance(exc, engine_process.EngineUnavailable):
            if exc.code in ('not_installed', 'outdated', 'entry_tampered', 'node_missing', 'protocol_mismatch'):
                return 'configuration_required', unavailable(exc.code)
            return ('timeout' if exc.code == 'timeout' else 'execution_failed'), f'木偶引擎没有画出来：{exc}'
        if isinstance(exc, Refused):
            return 'refused', f'引擎不画这个木偶：{exc}'
        return Tickets._error(exc)
