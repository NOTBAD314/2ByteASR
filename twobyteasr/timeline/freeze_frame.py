"""A freeze frame: one picture of a clip, held for as long as its own clip is long.

2026-12-08 (user): 「工作台要添加个静止帧的功能，这样我能直接抠那一帧然后让其静止一直持续存在」.

The picture is kept the way adjustment layers and colour mattes are (``media_generators``): a
lossless Matroska file holding a single frame, registered in the media pool with
``video_metadata['generator']['kind'] == 'freeze'``. Nothing new is added to the project format, so
the preview, the export, object masks and 「抠出到新轨道」 treat it as they treat a matte. The one
frame lasts an hour; its clip gets the length every still starts with (``still_length``) and is pulled out
at either end from there.
"""
from __future__ import annotations

import copy
from fractions import Fraction
import hashlib
import io
import json
import os
from pathlib import Path
import threading
import uuid

from PySide6.QtGui import QUndoCommand

from ..projects.studio_project import MediaAsset, studio_data_root
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from .source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets
from .still_length import default_still_ms

FREEZE_ASSET_MS = 3_600_000
EDITOR_SIDE = 1440                      # the longest side of the paused frame the mask editor works on


def is_freeze(asset):
    """True for the pool asset of a freeze frame."""
    metadata = getattr(asset, 'video_metadata', None) or {}
    return (metadata.get('generator') or {}).get('kind') == 'freeze'


def clock(ms):
    ms = max(0, int(ms))
    return f'{ms//60000:02d}:{ms%60000/1000:06.3f}'


def _even(pixels):
    # FFV1 in BGRA takes any size, but the players expect even sides.
    import numpy as np
    height, width = pixels.shape[0] & ~1 or 2, pixels.shape[1] & ~1 or 2
    return np.ascontiguousarray(pixels[:height, :width])


def encoded_picture(pixels):
    """The one-frame FFV1 file of ``pixels``, in memory."""
    import av
    pixels = _even(pixels)
    height, width = pixels.shape[:2]
    frame = av.VideoFrame.from_ndarray(pixels, format='bgra')
    frame.pts = 0
    data = io.BytesIO()
    with av.open(data, mode='w', format='matroska') as container:
        stream = container.add_stream('ffv1', rate=Fraction(1000, FREEZE_ASSET_MS))
        stream.width, stream.height, stream.pix_fmt = width, height, 'bgra'
        if width * height >= 640 * 360:
            stream.thread_count = 4
            stream.options = {'level': '3', 'slices': '8'}
        for packet in (*stream.encode(frame), *stream.encode()):
            container.mux(packet)
    return data.getvalue()


def freeze_asset(pixels, *, source_asset_id='', source_name='', source_ms=0, directory=None, encoded=None):
    """The pool asset for one picture: ``pixels`` is height × width × 4, BGRA. When this returns, the file is whole
    and on the disk: a project that names it never points at a missing or half-written picture, not even after a
    power cut. ``encoded`` is ``encoded_picture(pixels)`` when it was made ahead."""
    import numpy as np
    pixels = np.ascontiguousarray(pixels, dtype=np.uint8)
    if pixels.ndim != 3 or pixels.shape[2] != 4 or not (1 <= pixels.shape[1] <= 8192 and 1 <= pixels.shape[0] <= 8192):
        raise ValueError('静止帧的画面无效')
    pixels = _even(pixels)
    height, width = pixels.shape[:2]
    descriptor = {'version': 1, 'backing': 'ffv1-bgra', 'kind': 'freeze', 'width': width, 'height': height,
                  'duration_ms': FREEZE_ASSET_MS, 'source_asset_id': str(source_asset_id),
                  'source_name': str(source_name), 'source_ms': int(source_ms),
                  'pixels': hashlib.sha256(pixels).hexdigest()}
    digest = hashlib.sha256(json.dumps(descriptor, sort_keys=True).encode()).hexdigest()
    folder = Path(directory) if directory is not None else studio_data_root() / 'generated-media'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (digest + '.mkv')
    if not path.is_file():
        temporary = folder / (uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('wb') as file:
                file.write(encoded or encoded_picture(pixels))
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    name = '静止帧 · ' + (Path(str(source_name)).stem + ' ' if source_name else '') + clock(source_ms)
    return MediaAsset('gen-' + uuid.uuid4().hex, str(path), name, digest, FREEZE_ASSET_MS,
                      {'generator': descriptor, 'has_video': True, 'width': width, 'height': height},
                      {'has_audio': False})


def frame_pixels(path, seconds, effects=None, *, clear=False):
    """The exact source frame shown at ``seconds``, as BGRA pixels at its display size. With a puppet in
    ``effects`` it is the frame drawn at that moment, whose margins are clear. ``clear``: the source may have
    clear parts, and they stay clear."""
    import numpy as np
    from PySide6.QtGui import QImage
    from ..exports.frame_export import decode_frame
    from ..media.animated_gif import is_frame_image
    from ..playback import puppet_layer
    image, receipt = decode_frame(path, seconds)
    if puppet_layer.has_puppet(effects):
        image = puppet_layer.layer_picture(image, effects, float(seconds)*1000, purpose='export')
    image = image.convertToFormat(QImage.Format_ARGB32)
    plane = np.frombuffer(image.constBits(), np.uint8, image.sizeInBytes()).reshape(image.height(), image.bytesPerLine())
    pixels = plane[:, :image.width()*4].reshape(image.height(), image.width(), 4).copy()
    if not (clear or is_frame_image(path)):
        pixels[:, :, 3] = 255
    return pixels, receipt


class FreezeFrameCommand(QUndoCommand):
    """Register the picture and lay its clip on a free track above the source, as one history step."""

    def __init__(self, project, asset, position_ms, source_track_id='', *, transform=None, duration_ms=None):
        super().__init__('生成静止帧')
        self.project, self.asset = project, asset
        trial = copy.copy(project)
        trial.media_pool = [*project.media_pool, asset]
        self.duration_ms = default_still_ms() if duration_ms is None else int(duration_ms)
        selection = SourceSelection(asset.asset_id, 0, self.duration_ms, 'video')
        target, audio = resolve_insert_targets(trial, selection, position_ms, source_track_id)
        self.insertion = SourceInsertCommand(trial, selection, position_ms, target, audio)
        self.insertion.project = project
        self.track_id = self.insertion.placement['video_track_id']
        videos = self.insertion.after[0]
        clip = next(clip for track in videos for clip in track.clips if clip.asset_id == asset.asset_id)
        self.clip_id = clip.id
        if transform is not None:
            clip.transform = copy.deepcopy(transform)      # it sits exactly where its source sits

    def redo(self):
        with state_for(self.project).transaction(self.project, action_id='freeze_frame_add', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
            self.project.media_pool = [*self.project.media_pool, self.asset]
            self.insertion.redo()

    def undo(self):
        with state_for(self.project).transaction(self.project, action_id='freeze_frame_remove', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
            self.insertion.undo()
            self.project.media_pool = [asset for asset in self.project.media_pool if asset.asset_id != self.asset.asset_id]


def source_clip_at(project, position_ms, preferred_clip_id=None):
    """The clip a freeze at ``position_ms`` is taken from: the selected one when the playhead is on
    it, else the topmost picture there. Adjustment layers have no picture of their own."""
    from ..playback.playback_plan import playback_plan
    from .object_masks import is_adjustment
    plan = playback_plan(project)
    rows = [(track, clip, plan.assets.get(clip.asset_id)) for track, clip in plan.video_at(int(position_ms))]
    rows = [row for row in rows if row[2] is not None and not is_adjustment(row[1], row[2])]
    if not rows:
        return None
    chosen = next((row for row in rows if row[1].id == preferred_clip_id), None)
    return chosen or max(rows, key=lambda row: row[0].z_index)


def freeze_at(project, position_ms, preferred_clip_id=None, *, directory=None, duration_ms=None):
    """The command that freezes the picture under ``position_ms``; ValueError says why it cannot.
    Without ``duration_ms`` it is as long as every new still (``still_length``)."""
    from .clip_time_mapper import project_to_source
    row = source_clip_at(project, position_ms, preferred_clip_id)
    if row is None:
        raise ValueError('播放头处没有视频画面，先把播放头停在要定住的那一帧上。')
    track, clip, asset = row
    if asset.offline:
        raise ValueError('这个片段的素材已离线，无法取帧。')
    source_ms = project_to_source(clip, int(position_ms))
    if source_ms is None:
        raise ValueError('播放头不在这个片段里。')
    if is_freeze(asset):
        source_ms = 0                                          # a freeze of a freeze is the same picture
    pixels, receipt = frame_pixels(asset.canonical_source, Fraction(int(source_ms), 1000), clip.effects,
                                   clear=is_freeze(asset))
    picture = freeze_asset(pixels, source_asset_id=asset.asset_id, source_name=asset.display_name,
                           source_ms=round(receipt['frame_seconds']*1000), directory=directory)
    return FreezeFrameCommand(project, picture, int(position_ms), track.id, transform=clip.transform, duration_ms=duration_ms)


class PictureAhead:
    """The exact picture under the playhead, decoded and encoded while the user still looks at the selection.

    Reading one frame of a film means decoding from the keyframe before it, about a quarter of a second at
    1080p60; that was most of the wait after 「抠为静态图片」. One picture is kept, in memory only: nothing is
    written to the disk until the user asks for the still, so a selection leaves no file behind.
    """

    def __init__(self):
        self.lock, self.made, self.wanted = threading.Lock(), None, None

    @staticmethod
    def key(asset, effects, source_ms):
        """What the picture depends on; None when it is not worth keeping (a drawn puppet, a file that went away)."""
        from ..playback import puppet_layer
        try:
            stat = os.stat(asset.canonical_source)
        except OSError:
            return None
        if puppet_layer.has_puppet(effects):
            return None
        return str(asset.canonical_source), stat.st_mtime_ns, stat.st_size, is_freeze(asset), Fraction(source_ms)

    def prepare(self, asset, effects, source_ms):
        from ..playback import masked_picture              # noqa: F401 - the first click does not wait for it
        from . import source_selection, video_keyframes    # noqa: F401
        from .object_masks import load_tools
        load_tools()
        key = self.wanted = self.key(asset, effects, source_ms)
        with self.lock:
            if key is None or key != self.wanted or self.made and self.made[0] == key:
                return
            self.made = None
            pixels, receipt = frame_pixels(asset.canonical_source, Fraction(source_ms, 1000), effects, clear=is_freeze(asset))
            if key == self.wanted:                          # the playhead may have moved on, or the editor closed
                self.made = key, pixels, receipt, encoded_picture(pixels)

    def take(self, asset, effects, source_ms):
        """(pixels, receipt, encoded); waits for a picture that is being made, and makes it if there is none."""
        key = self.key(asset, effects, source_ms)
        if key is not None and key == self.wanted:
            with self.lock:
                if self.made and self.made[0] == key:
                    return self.made[1:]
        return *frame_pixels(asset.canonical_source, Fraction(source_ms, 1000), effects, clear=is_freeze(asset)), None

    def drop(self):
        self.wanted = self.made = None


def selection_picture(asset, effects, source_ms, mask, stamp, *, directory=None, preview=False, ahead=None):
    """Decode at full resolution off the GUI thread. Keep the matte separately editable.

    Together the one-frame BGRA asset and its time-independent alpha plane are a
    static cutout. Extending the clip never reads or tracks the original movie.
    """
    import numpy as np
    from dataclasses import replace
    from .object_masks import Key, Shape, load_tools
    if not mask.active_at(stamp):
        raise ValueError('当前帧没有选区，请回到对象所在的画面。')
    load_tools()                        # a large picture is first drawn by the window
    pixels, receipt, encoded = (ahead or PictureAhead()).take(asset, effects, source_ms)
    size = pixels.shape[1::-1]
    if not np.any(np.minimum(pixels[:, :, 3], mask.alpha(stamp, size))):
        raise ValueError('选区内没有可见像素。')
    key = next((k for k in mask.keys if k.ms == stamp), None)
    if key is None:
        key = mask.keys[0] if len(mask.keys) == 1 else Key(0, Shape.bitmap(mask.alpha(stamp, size, styled=False)))
    held = replace(mask, keys=(replace(key, ms=0, manual=True),), start_ms=0, end_ms=FREEZE_ASSET_MS,
                   range_locked=False, use='cutout', above_text=False)
    picture = freeze_asset(pixels, source_asset_id=asset.asset_id, source_name=asset.display_name,
                           source_ms=round(receipt['frame_seconds']*1000), directory=directory, encoded=encoded)
    picture.display_name = '静态抠图 · ' + picture.display_name.removeprefix('静止帧 · ')
    if not preview or any(n % 2 for n in size):
        return picture, held
    # Return the actual pixels we just wrote. The editor otherwise seeks and decodes
    # the file it created. Never attach these arrays to the undo command.
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from ..media.smart_object_mask import Frame
    from ..playback.masked_picture import masked_picture
    image, full = QImage(pixels.data, *size, pixels.strides[0], QImage.Format_ARGB32), size
    if max(size) > EDITOR_SIDE:
        # The editor reads its paused frame no larger than this. A 1080p film used to get no picture here at all,
        # so the window read the new file again and drew everything three or four times over.
        scale = EDITOR_SIDE/max(size)
        size = tuple(max(1, round(n*scale)) for n in size)
        image = image.scaled(*size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32)
        pixels = np.frombuffer(image.constBits(), np.uint8).reshape(size[1], image.bytesPerLine())[:, :size[0]*4].reshape(size[1], size[0], 4)
    alpha = pixels[:, :, 3].copy() if pixels[:, :, 3].min() < 255 else None
    rgb = image.convertToFormat(QImage.Format_RGB888)
    data = np.frombuffer(rgb.constBits(), np.uint8).reshape(size[1], rgb.bytesPerLine())
    frame = Frame(0, data[:, :size[0]*3].reshape(size[1], size[0], 3).copy(), FREEZE_ASSET_MS, alpha)
    return picture, held, (frame, masked_picture(image, [held], 0, source_size=full))      # a feather is in pixels of the film


def transparent_object(asset, effects, source_ms, mask, stamp):
    """Use the same straight-alpha combination and edge cleanup as a cutout in the film."""
    from dataclasses import replace
    from PySide6.QtGui import QImage
    from ..playback.masked_picture import masked_picture
    if not mask.active_at(stamp):
        raise ValueError('当前帧没有选区。')
    pixels, _ = frame_pixels(asset.canonical_source, Fraction(source_ms, 1000), effects, clear=is_freeze(asset))
    image = QImage(pixels.data, *pixels.shape[1::-1], pixels.strides[0], QImage.Format_ARGB32)
    return masked_picture(image, [replace(mask, use='cutout')], stamp)


def bake_picture(asset, mask, stamp, *, directory=None):
    import numpy as np
    if not is_freeze(asset) or mask.use != 'cutout' or len(mask.keys) != 1:
        raise ValueError('请先抠为静态图片。')
    image = transparent_object(asset, {}, 0, mask, stamp)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4)
    if not pixels[:, :, 3].any():
        raise ValueError('选区内没有可见像素。')
    picture = freeze_asset(pixels, source_asset_id=asset.asset_id, source_name=asset.display_name, directory=directory)
    picture.display_name = '透明图片 · ' + asset.display_name.removeprefix('静态抠图 · ')
    return picture


def bake_command(project, track_id, clip_id, mask, picture):
    """Retarget this clip only. Other copies keep their original picture and matte."""
    from .object_masks import EFFECT_KEY
    from .studio_clip_edit import video_track_locked
    track = next(t for t in project.video_tracks if t.id == track_id)
    clip = next(c for c in track.clips if c.id == clip_id)
    if video_track_locked(project, track) or clip.asset_id != picture.video_metadata['generator']['source_asset_id']:
        raise ValueError('视频轨已锁定或素材已变更。')
    original = clip.asset_id
    records = clip.effects.get(EFFECT_KEY, ())
    if len(records) != 1 or records[0]['id'] != mask.id or mask.above_text or (
            mask.start_ms > clip.source_in_ms or mask.end_ms < clip.source_out_ms):
        raise ValueError('固化要求整个片段只使用一个静态抠图蒙版，并关闭文字遮挡。')
    dirty = (D.ASSET_CATALOG | D.MEDIA_TIMING | D.SEQUENCE_STRUCTURE | D.VIDEO_TRACKS |
             D.TIMELINE_INDEX | D.VIDEO_COMPOSITION | D.TIMELINE_PIXELS | D.AUTOSAVE)

    class Bake(QUndoCommand):
        def _apply(self, baked):
            with state_for(project).transaction(project, action_id='bake_cutout', dirty=dirty, snapshot_cues=False):
                target = next(c for t in project.video_tracks if t.id == track_id for c in t.clips if c.id == clip_id)
                if baked:
                    project.media_pool = [*project.media_pool, picture]
                    target.asset_id = picture.asset_id
                    target.effects = {key: value for key, value in target.effects.items() if key != EFFECT_KEY}
                else:
                    target.asset_id = original
                    target.effects = {**target.effects, EFFECT_KEY: records}
                    project.media_pool = [a for a in project.media_pool if a.asset_id != picture.asset_id]

        def redo(self):
            self._apply(True)

        def undo(self):
            self._apply(False)

    return Bake('固化为透明图片')


def save_object_png(path, image, layer, size, *, crop=False):
    """Render the isolated object on the project canvas and embed its pixel origin."""
    from PIL import Image, PngImagePlugin
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import Qt
    from ..exports.video_export import paint_layer
    width, height = size
    output = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    if output.isNull():
        raise ValueError('无法创建画布。')
    output.fill(Qt.transparent)
    painter = QPainter(output)
    try:
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.Antialiasing)
        paint_layer(painter, width, height, image, layer)
    finally:
        painter.end()
    rgba = output.convertToFormat(QImage.Format_RGBA8888)
    picture = Image.frombuffer('RGBA', size, rgba.constBits(), 'raw', 'RGBA', rgba.bytesPerLine(), 1)
    bounds = picture.getchannel('A').getbbox()
    if not bounds:
        raise ValueError('画布内没有可见的选区。')
    info = PngImagePlugin.PngInfo()
    if crop:
        picture = picture.crop(bounds)
    info.add_text('CanvasSize', f'{width},{height}')
    info.add_text('CanvasOrigin', f'{bounds[0]},{bounds[1]}' if crop else '0,0')
    path = Path(path)
    temporary = path.with_name(uuid.uuid4().hex + '.tmp')
    try:
        picture.save(temporary, 'PNG', pnginfo=info)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path
