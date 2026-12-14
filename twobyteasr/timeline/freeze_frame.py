"""A freeze frame: one picture of a clip, held for as long as its own clip is long.

2026-12-08 (user): 「工作台要添加个静止帧的功能，这样我能直接抠那一帧然后让其静止一直持续存在」.

The picture is kept the way adjustment layers and colour mattes are (``media_generators``): a
lossless Matroska file holding a single frame, registered in the media pool with
``video_metadata['generator']['kind'] == 'freeze'``. Nothing new is added to the project format, so
the preview, the export, object masks and 「抠出到新轨道」 treat it as they treat a matte. The one
frame lasts an hour; its clip starts at five seconds and can be dragged out as far as that.
"""
from __future__ import annotations

import copy
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import uuid

from PySide6.QtGui import QUndoCommand

from ..projects.studio_project import MediaAsset, studio_data_root
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from .source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets

FREEZE_ASSET_MS = 3_600_000
FREEZE_CLIP_MS = 5_000


def is_freeze(asset):
    """True for the pool asset of a freeze frame."""
    metadata = getattr(asset, 'video_metadata', None) or {}
    return (metadata.get('generator') or {}).get('kind') == 'freeze'


def clock(ms):
    ms = max(0, int(ms))
    return f'{ms//60000:02d}:{ms%60000/1000:06.3f}'


def freeze_asset(pixels, *, source_asset_id='', source_name='', source_ms=0, directory=None):
    """The pool asset for one picture: ``pixels`` is height × width × 4, BGRA."""
    import av
    import numpy as np
    pixels = np.ascontiguousarray(pixels, dtype=np.uint8)
    if pixels.ndim != 3 or pixels.shape[2] != 4 or not (1 <= pixels.shape[1] <= 8192 and 1 <= pixels.shape[0] <= 8192):
        raise ValueError('静止帧的画面无效')
    # FFV1 in BGRA takes any size, but the players expect even sides.
    height, width = pixels.shape[0] & ~1 or 2, pixels.shape[1] & ~1 or 2
    pixels = np.ascontiguousarray(pixels[:height, :width])
    descriptor = {'version': 1, 'backing': 'ffv1-bgra', 'kind': 'freeze', 'width': width, 'height': height,
                  'duration_ms': FREEZE_ASSET_MS, 'source_asset_id': str(source_asset_id),
                  'source_name': str(source_name), 'source_ms': int(source_ms),
                  'pixels': hashlib.sha256(pixels.tobytes()).hexdigest()}
    digest = hashlib.sha256(json.dumps(descriptor, sort_keys=True).encode()).hexdigest()
    folder = Path(directory) if directory is not None else studio_data_root() / 'generated-media'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (digest + '.mkv')
    if not path.is_file():
        temporary = folder / (uuid.uuid4().hex + '.tmp')
        try:
            frame = av.VideoFrame.from_ndarray(pixels, format='bgra')
            frame.pts = 0
            with av.open(str(temporary), mode='w', format='matroska') as container:
                stream = container.add_stream('ffv1', rate=Fraction(1000, FREEZE_ASSET_MS))
                stream.width, stream.height, stream.pix_fmt = width, height, 'bgra'
                for packet in (*stream.encode(frame), *stream.encode()):
                    container.mux(packet)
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

    def __init__(self, project, asset, position_ms, source_track_id='', *, transform=None, duration_ms=FREEZE_CLIP_MS):
        super().__init__('生成静止帧')
        self.project, self.asset = project, asset
        trial = copy.copy(project)
        trial.media_pool = [*project.media_pool, asset]
        selection = SourceSelection(asset.asset_id, 0, int(duration_ms), 'video')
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


def freeze_at(project, position_ms, preferred_clip_id=None, *, directory=None, duration_ms=FREEZE_CLIP_MS):
    """The command that freezes the picture under ``position_ms``; ValueError says why it cannot."""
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
