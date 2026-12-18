"""The pictures the 动效 page plays an effect or a transition on: the selected clip's own, or both sides of the cut.

Decoding runs on a thread; until it is done, and without a selection, the stage plays on the source video's current
picture, and without a video on the sample pictures. The card view and the text view each hold one ``StageFrames``.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from .effects_stack_ui import STAGE_FRAME

PICTURE_FILES = ('.png', '.jpg', '.jpeg', '.webp', '.bmp')


def _read(path, stamp):
    """The picture of ``path`` at ``stamp`` ms; None when it cannot be read."""
    try:
        picture = QImage(path) if str(path).lower().endswith(PICTURE_FILES) else QImage()
        if picture.isNull():
            from ..media.smart_object_mask import VideoFrames
            rgb = VideoFrames(path, max_side=STAGE_FRAME[0]).at(int(stamp)).rgb
            height, width = rgb.shape[:2]
            picture = QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).copy()
        return picture
    except Exception:  # noqa: BLE001 - an unreadable file leaves the sample pictures on the stage
        return None


def _covering(picture):
    wide, tall = STAGE_FRAME
    scaled = picture.scaled(wide, tall, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation)
    return scaled.copy((scaled.width() - wide) // 2, (scaled.height() - tall) // 2, wide, tall)


class StageFrames(QObject):
    """``pair()`` is what to render on now; ``arrived`` says that the target's own pictures are there."""

    arrived = Signal()
    _decoded = Signal(object, object)
    _samples = None

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page, self.target = page, None
        self.real = None                                  # the target's own pair, once decoded
        self.at_playhead = False                          # it shows the playhead's picture, not the clip's first one
        self.cut_pictures = (QPixmap(), QPixmap())
        self._key, self._decoding, self._still_pair = None, False, None
        self._decoded.connect(self._land)

    def follow(self, target):
        if target != self.target:
            self.target, self.real, self._key = target, None, None
            self.cut_pictures = (QPixmap(), QPixmap())

    def pair(self):
        if self.real is not None:
            return self.real
        from ..caption_style.motion_backdrop import fitted, still_for
        from ..playback import video_effects_engine as engine
        still = still_for(self.page)
        if still is not None and still.image is not None:
            if self._still_pair is None or self._still_pair[0] != still.generation:
                self._still_pair = still.generation, tuple(engine.from_qimage(fitted(image, *STAGE_FRAME).convertToFormat(
                    QImage.Format.Format_RGB888)) for image in (still.image, still.alternate or still.image))
            return self._still_pair[1]
        cls = type(self)
        if cls._samples is None:
            from ..playback.transition_looks import sample_frames
            cls._samples = tuple(engine.from_qimage(frame) for frame in sample_frames(*STAGE_FRAME))
        return cls._samples

    def request(self):
        """Decode the target's pictures when they are not the ones already here."""
        from .effects_library_ui import Target, clip_for
        project, target = self.page.project, self.target
        if project is None or target is None or self._decoding:
            return
        try:
            _, left = clip_for(project, target)
            if target.right:
                right = clip_for(project, Target(target.track, target.right))[1]
                jobs = [(left, max(left.source_in_ms, left.source_out_ms - 60)), (right, right.source_in_ms + 20)]
                key = ('seam', left.id, right.id, left.source_out_ms, right.source_in_ms)
            else:
                from .video_property_keys import playhead_source_ms
                stamp = playhead_source_ms(self.page, left)
                self.at_playhead = stamp is not None and left.source_in_ms <= stamp <= left.source_out_ms
                stamp = stamp if self.at_playhead else left.source_in_ms
                jobs = [(left, int(stamp))]
                key = ('clip', left.id, int(stamp) // 250)
        except (ValueError, AttributeError):
            return
        if key == self._key:
            return
        self._key = key
        assets = {asset.asset_id: asset for asset in project.media_pool}
        work = [(getattr(assets.get(clip.asset_id), 'canonical_source', '') or '', stamp) for clip, stamp in jobs]
        if not all(path for path, _ in work):
            self.real = None
            return
        self._decoding = True

        def read():
            pictures = [_read(path, stamp) for path, stamp in work]
            try:
                self._decoded.emit(key, pictures)
            except RuntimeError:
                pass                                      # the page was closed meanwhile
        threading.Thread(target=read, name='fx-stage-frames', daemon=True).start()

    def _land(self, key, pictures):
        self._decoding = False
        if key != self._key:
            return
        if not pictures or any(picture is None or picture.isNull() for picture in pictures):
            self.real = None
            return
        from ..playback import video_effects_engine as engine
        fitted = [_covering(picture) for picture in pictures]
        if len(fitted) == 2:
            self.real = tuple(engine.from_qimage(picture) for picture in fitted)
            self.cut_pictures = tuple(QPixmap.fromImage(picture) for picture in fitted)
        else:
            self.real = None                              # so that ``pair`` answers the stand-ins
            self.real = engine.from_qimage(fitted[0]), self.pair()[1]
        self.arrived.emit()
