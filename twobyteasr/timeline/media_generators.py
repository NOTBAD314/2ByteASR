"""Native pool assets for neutral adjustment layers, editable colour mattes, shape and text layers.

A shape layer (2026-12-10) or a text layer (2026-12-11) is a transparent picture like the adjustment
layer's; its clip carries the drawing in ``effects['contentLayer']`` (``content_shapes``,
``content_text``), made when the clip is placed. ``shape``
names the first shape and is written into the descriptor only for that kind, so the other kinds keep
their descriptors and files."""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from PySide6.QtGui import QUndoCommand

from ..projects.studio_project import MediaAsset, studio_data_root
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from .source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets


@dataclass(frozen=True)
class GeneratorSpec:
    kind: str
    first: str = '#5777cf'
    second: str = ''
    width: int = 1920
    height: int = 1080
    duration_ms: int = 5000
    shape: str = ''                 # kind 'shape': rect / ellipse / polygon / star / path (an empty pen layer)

    def __post_init__(self):
        if self.kind not in ('adjustment', 'matte', 'shape', 'text', 'paint'):
            raise ValueError('未知生成器')
        if not (1 <= self.width <= 8192 and 1 <= self.height <= 8192 and self.width*self.height <= 34000000
                and 1 <= self.duration_ms <= 86400000):
            raise ValueError('生成素材尺寸或时长无效')
        for color in (self.first, self.second or self.first):
            if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('颜色须为 #RRGGBB')
        if self.shape and (self.kind != 'shape' or self.shape not in ('rect', 'ellipse', 'polygon', 'star', 'path')):
            raise ValueError('未知形状')

    def asset(self, directory=None):
        from PIL import Image, ImageColor
        folder = Path(directory) if directory is not None else studio_data_root() / 'generated-media'
        folder.mkdir(parents=True, exist_ok=True)
        descriptor = {'version': 1, 'backing': 'ffv1-bgra',
                      **{key: value for key, value in asdict(self).items() if key != 'shape' or self.kind == 'shape'}}
        digest = hashlib.sha256(json.dumps(descriptor, sort_keys=True).encode()).hexdigest()
        path = folder / (digest + '.mkv')
        if not path.is_file():
            if self.kind in ('adjustment', 'shape', 'text', 'paint'):
                image = Image.new('RGBA', (self.width, self.height), (0, 0, 0, 0))
            elif self.second:
                begin, end = map(ImageColor.getrgb, (self.first, self.second))
                strip = bytes(round(start+(stop-start)*column/max(1, self.width-1))
                              for column in range(self.width) for start, stop in zip(begin, end))
                image = Image.frombytes('RGB', (self.width, 1), strip).resize((self.width, self.height))
            else:
                image = Image.new('RGB', (self.width, self.height), self.first)
            temporary = folder / (uuid.uuid4().hex + '.tmp')
            try:
                import av
                import numpy as np
                frame = av.VideoFrame.from_ndarray(np.asarray(image.convert('RGBA')), format='rgba').reformat(format='bgra')
                frame.pts = 0
                with av.open(str(temporary), mode='w', format='matroska') as container:
                    stream = container.add_stream('ffv1', rate=Fraction(1000, self.duration_ms))
                    stream.width, stream.height, stream.pix_fmt = self.width, self.height, 'bgra'
                    for packet in (*stream.encode(frame), *stream.encode()):
                        container.mux(packet)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        name = ({'adjustment': '调整图层', 'shape': '形状图层', 'text': '文字图层', 'paint': '画笔图层'}.get(self.kind)
                or ('渐变色块' if self.second else '纯色色块'))
        return MediaAsset('gen-'+uuid.uuid4().hex, str(path), name, digest, self.duration_ms,
                          {'generator': descriptor, 'has_video': True, 'width': self.width, 'height': self.height},
                          {'has_audio': False})


class CreateGeneratorCommand(QUndoCommand):
    """Asset registration and placement share one history entry; validation precedes both."""
    def __init__(self, project, spec, position_ms, track_id='', *, directory=None):
        self.asset = spec.asset(directory)
        super().__init__('新建并落轨：' + self.asset.display_name)
        self.project = project
        trial = copy.copy(project)
        trial.media_pool = [*project.media_pool, self.asset]
        selection = SourceSelection(self.asset.asset_id, 0, spec.duration_ms, 'video')
        target, audio = resolve_insert_targets(trial, selection, position_ms, track_id)
        self.insertion = SourceInsertCommand(trial, selection, position_ms, target, audio)
        self.insertion.project = project

    def redo(self):
        with state_for(self.project).transaction(self.project, action_id='generator_add', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
            self.project.media_pool = [*self.project.media_pool, self.asset]
            self.insertion.redo()

    def undo(self):
        with state_for(self.project).transaction(self.project, action_id='generator_remove', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
            self.insertion.undo()
            self.project.media_pool = [asset for asset in self.project.media_pool if asset.asset_id != self.asset.asset_id]
