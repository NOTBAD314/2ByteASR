"""Document-space free transform and alignment. No screen DPI or session state."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen


AXES = ((-1,-1),(1,-1),(-1,1),(1,1),(0,-1),(1,0),(0,1),(-1,0))


def rotate(point, degrees):
    radians = math.radians(degrees)
    sine, cosine = math.sin(radians), math.cos(radians)
    return QPointF(cosine*point.x()-sine*point.y(), sine*point.x()+cosine*point.y())


def free_transform(bounds, rotation, handle, start, point, aspect=False, symmetric=False):
    center = bounds.center()
    if handle == 8:
        def angle(at):
            return math.degrees(math.atan2(at.y()-center.y(), at.x()-center.x()))
        result = rotation + angle(point)-angle(start)
        return QRectF(bounds), (round(result/15)*15 if aspect else result) % 360
    axis_x, axis_y = AXES[handle]
    delta = rotate(point-start, -rotation) * (2 if symmetric else 1)
    width, height = bounds.width(), bounds.height()
    factor_x, factor_y = 1 + axis_x*delta.x()/width, 1 + axis_y*delta.y()/height
    if aspect:
        if axis_x and axis_y:
            factor = (factor_x*width**2 + factor_y*height**2)/(width**2+height**2)
        else:
            factor = factor_x if axis_x else factor_y
        factor = max(1/min(width,height), min(32768/max(width,height), factor))
        new_w, new_h = width*factor, height*factor
    else:
        new_w, new_h = max(1,min(32768,width*factor_x)), max(1,min(32768,height*factor_y))
    if not symmetric:
        center += rotate(QPointF(axis_x*(new_w-width)/2, axis_y*(new_h-height)/2), rotation)
    return QRectF(center.x()-new_w/2, center.y()-new_h/2, new_w, new_h), rotation


def safe_axes(length):
    return length*.05, length*.95


def snap_rect(rect, canvas, neighbors, tolerance):
    offsets, guides = [], []
    for axis, length in enumerate((canvas.width(), canvas.height())):
        def interval(box, dim):
            return (box.left(), box.right()) if dim == 0 else (box.top(), box.bottom())
        low, high = interval(rect, axis)
        probes = (low,(low+high)/2,high)
        targets = [(value, 'line') for value in (0,length/2,length,*safe_axes(length))]
        candidates = []
        across_low, across_high = interval(rect, 1-axis)
        aligned = []
        for box in neighbors:
            first,last = interval(box, axis)
            targets.extend((v,'line') for v in (first,(first+last)/2,last))
            cross1,cross2 = interval(box, 1-axis)
            if min(across_high,cross2) > max(across_low,cross1):
                aligned.append((first,last))
        for target, kind in targets:
            for probe in probes:
                candidates.append((target-probe, kind, (target,)))
        aligned.sort()
        for (first,last),(next_first,next_last) in zip(aligned, aligned[1:]):
            gap = next_first-last
            if gap <= 0:
                continue
            if gap >= high-low:
                offset = (last+next_first-low-high)/2
                candidates.append((offset,'gap',(last,low+offset,high+offset,next_first)))
            candidates.append((first-gap-high,'gap',(first-gap,first,last,next_first)))
            candidates.append((next_last+gap-low,'gap',(last,next_first,next_last,next_last+gap)))
        offset, kind, markers = min(candidates, key=lambda row:(abs(row[0]),row[1] != 'gap'))
        if abs(offset) <= tolerance:
            guides.append((axis,kind,markers))
            offsets.append(offset)
        else:
            offsets.append(0.)
    return QPointF(*offsets), guides


def draw_aids(painter, view):
    doc = view.session.document
    scale = max(.02,view.transform().m11())
    def pen(color, style=Qt.SolidLine):
        result = QPen(QColor(color),1,style)
        result.setCosmetic(True)
        return result
    painter.save()
    region = QRectF(0,0,doc.width,doc.height)
    painter.setClipRect(region)
    step = 2**math.ceil(math.log2(40/scale))
    if view.grid:
        painter.setPen(pen('#605a9298',Qt.DotLine))
        for coord in range(0,doc.width,max(1,round(step))):
            painter.drawLine(QPointF(coord,0),QPointF(coord,doc.height))
        for coord in range(0,doc.height,max(1,round(step))):
            painter.drawLine(QPointF(0,coord),QPointF(doc.width,coord))
    if view.safe_frame:
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen('#c1d39f53',Qt.DashLine))
        painter.drawRect(region.adjusted(doc.width*.05,doc.height*.05,-doc.width*.05,-doc.height*.05))
    painter.setPen(pen('#ff209c'))
    for axis, kind, markers in view.guides:
        for coord in markers:
            if axis == 0:
                painter.drawLine(QPointF(coord,0),QPointF(coord,doc.height))
            else:
                painter.drawLine(QPointF(0,coord),QPointF(doc.width,coord))
    painter.restore()
    if not view.rulers:
        return
    painter.save()
    painter.resetTransform()
    width, height = view.viewport().width(), view.viewport().height()
    painter.fillRect(QRectF(0,0,width,17),QColor('#e52b3838'))
    painter.fillRect(QRectF(0,17,24,height),QColor('#e52b3838'))
    painter.setPen(QColor('white'))
    font = painter.font(); font.setPixelSize(9); painter.setFont(font)
    step = max(1,round(step))
    scene = view.mapToScene(view.viewport().rect()).boundingRect()
    for tick in range(math.floor(scene.left()/step)*step, math.ceil(scene.right())+1,step):
        pixel = view.mapFromScene(QPointF(tick,0)).x()
        painter.drawText(pixel+2,10,str(tick)); painter.drawLine(pixel,12,pixel,16)
    for tick in range(math.floor(scene.top()/step)*step, math.ceil(scene.bottom())+1,step):
        pixel = view.mapFromScene(QPointF(0,tick)).y()
        painter.drawText(1,pixel-2,str(tick)); painter.drawLine(18,pixel,23,pixel)
    painter.restore()
