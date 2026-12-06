"""Source-time samples for transparent timeline clips. Only QImages leave the worker."""
from PySide6.QtGui import QColor, QImage, QPainter

from ..media.smart_object_mask import VideoFrames
from ..playback.masked_picture import masked_picture
from ..timeline.object_masks import ObjectMask


def checker_tile():
    tile = QImage(12, 12, QImage.Format_RGB32)
    tile.fill(QColor('#64636a'))
    painter = QPainter(tile)
    for offset in (0, 6):
        painter.fillRect(offset, offset, 6, 6, QColor('#828189'))
    painter.end()
    return tile


def cutout_sample(source, records, stamp):
    # The range belongs to source time. Avoid opening a decoder for an empty cell.
    cutouts = [r for r in records if r.get('use') == 'cutout']
    if any(not r.get('start_ms', 0) <= stamp < r.get('end_ms', 2**63-1) for r in cutouts):
        return QImage()
    masks = [ObjectMask.from_dict(r) for r in cutouts]
    frame = VideoFrames(source, max_side=160).at(stamp)
    rgb = frame.rgb
    image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
    return masked_picture(image, masks, stamp)
