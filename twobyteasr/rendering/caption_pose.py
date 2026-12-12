"""Draw a caption raster at another pose: own keyframes, a live drag, or a parent (2026-12-09)."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter


def apply_pose(painter, snapshot, pose, width, height, offset=0.):
    """Map a raster of ``snapshot`` to ``pose`` (project pixels, percent, degrees clockwise).

    ``offset`` is the collision shift that is already inside the raster."""
    px, py = width/max(1, snapshot.playres_x), height/max(1, snapshot.playres_y)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setOpacity(pose.get('opacity', 1.))
    painter.translate(pose['position_x']*px, (pose['position_y']-offset)*py)
    painter.rotate(pose.get('rotation', snapshot.rotation)-snapshot.rotation)
    painter.scale(pose['scale_x']/100/max(.0001, snapshot.scale_x), pose['scale_y']/100/max(.0001, snapshot.scale_y))
    painter.translate(-snapshot.position_x*px, -(snapshot.position_y-offset)*py)


def carried_still(snapshot, offset, carrier, ms, *, width, height, diagnostics=None):
    """A static caption at the place its parents give it. An enlarged one is drawn from twice the pixels."""
    from ..caption_style.caption_keyframes import snapshot_pose
    from ..caption_style.collision_layout import shifted_snapshot
    from .advanced_live_renderer import render_live_snapshot
    own = snapshot_pose(snapshot, 0)
    pose = carrier.pose(own, ms)
    factor = 2 if max(pose['scale_x']/own['scale_x'], pose['scale_y']/own['scale_y']) > 1.01 else 1
    raster = render_live_snapshot(shifted_snapshot(snapshot, offset), width=width*factor, height=height*factor,
                                  diagnostics=diagnostics)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        apply_pose(painter, snapshot, pose, width, height, offset)
        painter.drawImage(QRect(0, 0, width, height), raster)
    finally:
        painter.end()
    return image
