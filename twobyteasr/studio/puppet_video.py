"""Source time shared by live video puppets and frame extraction for layered characters."""
from fractions import Fraction


def source_at(page, clip, asset):
    from ..media.animated_gif import is_one_picture
    from ..timeline.clip_time_mapper import project_to_source
    path = asset.canonical_source
    if is_one_picture(path, asset.duration_ms, (asset.video_metadata or {}).get('fps')):
        return path
    at = max(clip.timeline_in_ms, min(page.timeline.playhead_ms, clip.timeline_out_ms - 1))
    moment = project_to_source(clip, int(at))
    return path, int(clip.source_in_ms if moment is None else moment)


def read_frame(source, stopped=lambda: False):
    import numpy as np
    from PySide6.QtGui import QImage
    from ..exports.frame_export import decode_frame
    from .puppet_make import PictureUnreadable
    if stopped():
        raise InterruptedError
    path, ms = source
    try:
        image, _ = decode_frame(path, Fraction(ms, 1000))
        image = image.convertToFormat(QImage.Format_RGBA8888)
    except Exception as exc:
        raise PictureUnreadable(str(exc)) from exc
    if stopped():
        raise InterruptedError
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4).copy()
