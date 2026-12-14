"""A small thumbnail and texture contours per part. Read them outside the UI thread."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainterPath, QPen


def pictures(document):
    import cv2
    from ..puppet import layer_split
    from .puppet_split_canvas import image as _image
    found = {}
    for part in document['parts']:
        try:
            rgba = layer_split.image(document, part['id'])
        except (OSError, ValueError, RuntimeError):
            continue
        h, w = rgba.shape[:2]
        scale = min(1., 600 / max(w, h))
        small = cv2.resize(rgba, (max(1, round(w*scale)), max(1, round(h*scale))), interpolation=cv2.INTER_AREA)
        thumb = _image(small).scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        paths, _ = cv2.findContours((small[..., 3] > 8).astype('uint8'), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        # Keep holes. The overlay is a guide, never the source used for rendering or further splits.
        shapes = []
        for path in sorted(paths, key=cv2.contourArea, reverse=True)[:64]:
            outline = cv2.approxPolyDP(path, .85, True).reshape(-1, 2)
            shapes.append([((x+.5)/small.shape[1], (y+.5)/small.shape[0]) for x, y in outline])
        found[part['id']] = (thumb, shapes)
    return found


def draw(painter, space, session, part_id, paths):
    from ..puppet import pose, skeleton
    from .puppet_canvas_face import _warped
    doc = session.document()
    part = next((p for p in doc['parts'] if p['id'] == part_id), None)
    if not part or not paths:
        return
    state = pose.state_at(doc, session.shown(), session.source_ms())
    root = pose.root_matrix(doc, state.root)
    affine, _, warp = state.parts.get(part_id, (None, None, None))
    mesh = next((item['id'] for item in doc['meshes'] if item['part'] == part_id and item.get('weights')), None)
    x, y, w, h = part['rect']
    path = QPainterPath()
    for outline in paths:
        for i, (u, v) in enumerate(outline):
            at = (x+w*u, y+h*v)
            transform = affine if mesh is None else pose.place_matrix(doc, state, mesh, at)
            if warp is not None:
                at = _warped(part, warp, at)
            if transform is not None:
                at = skeleton.moved(transform, at)
            point = space.point(*skeleton.moved(root, at))
            (path.lineTo if i else path.moveTo)(point)
        path.closeSubpath()
    painter.save()
    painter.setPen(QPen(QColor('#36e9df'), 1.5))
    painter.setBrush(QColor(54, 233, 223, 50))
    painter.drawPath(path)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor('#36e9df'), 1., Qt.DashLine))
    painter.drawRect(path.boundingRect())
    painter.restore()
