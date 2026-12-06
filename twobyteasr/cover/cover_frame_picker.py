"""Bounded local video seeks, visual sharpness ranking and exact-PTS extraction."""
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem,
                               QVBoxLayout)

from .cover_blend_styles import qt_image
from .cover_widgets import style_tool_dialog


@dataclass
class Candidate:
    pts: int
    seconds: float
    image: Image.Image
    score: float


def sharpness_score(image):
    gray = image.convert('L')
    gray.thumbnail((320,320),Image.Resampling.LANCZOS)
    pixels = np.asarray(gray,dtype=np.float32)
    if min(pixels.shape)<3:
        return 0.
    lap = (pixels[:-2,1:-1]+pixels[2:,1:-1]+pixels[1:-1,:-2]+pixels[1:-1,2:]-4*pixels[1:-1,1:-1])
    return float(lap.var())


def _decode_at(container,stream,pts,exact=False):
    container.seek(int(pts),stream=stream,backward=True,any_frame=False)
    for frame in islice(container.decode(stream),360):
        if frame.pts is not None and frame.pts>=pts:
            return frame if not exact or frame.pts==pts else None
    return None


def _picture(frame,thumbnail=False):
    if thumbnail:
        scale = min(1.,320/max(frame.width,frame.height))
        image = frame.to_image(width=max(1,round(frame.width*scale)),height=max(1,round(frame.height*scale)))
    else:
        image = frame.to_image()
    rotation = getattr(frame,'rotation',0)
    return image.rotate(rotation,expand=True) if rotation in (90,-90,180,-180,270) else image


def sample_frames(filename,count=12):
    import av
    count = min(24,max(2,count))
    candidates,seen = [],set()
    with av.open(str(filename)) as container:
        if not container.streams.video:
            raise ValueError('文件没有视频轨。')
        stream = container.streams.video[0]
        tick = float(stream.time_base)
        start = stream.start_time or 0
        length = stream.duration or int((container.duration or 0)/av.time_base/tick)

        def add(frame):
            if frame is not None and frame.pts is not None and frame.pts not in seen:
                image = _picture(frame,True)
                seen.add(frame.pts)
                candidates.append(Candidate(frame.pts,(frame.pts-start)*tick,image,sharpness_score(image)))

        if length>0:
            for index in range(count):
                try:
                    add(_decode_at(container,stream,start+int(length*index/count)))
                except av.FFmpegError:
                    continue
        if not candidates:
            with av.open(str(filename)) as sequential:
                for index,frame in enumerate(islice(sequential.decode(video=0),count*12)):
                    if not index%12:
                        add(frame)
    if not candidates:
        raise ValueError('没有可解码的视频画面。')
    return candidates


def full_frame(filename,pts):
    import av
    with av.open(str(filename)) as container:
        stream = container.streams.video[0]
        try:
            frame = _decode_at(container,stream,pts,True)
        except av.FFmpegError:
            frame = None
    if frame is None:
        with av.open(str(filename)) as sequential:
            frame = next((frame for frame in islice(sequential.decode(video=0),360) if frame.pts==pts),None)
    if frame is None:
        raise ValueError('找不到选定时间戳；文件可能已更换。底图保持不变。')
    return _picture(frame)


class FramePicker(QDialog):
    def __init__(self,path,candidates,parent=None):
        super().__init__(parent)
        style_tool_dialog(self,'coverFramePicker')
        self.setWindowTitle('视频选帧 · '+Path(path).name)
        self.resize(760,475)
        layout = QVBoxLayout(self)
        self.photo = QLabel(alignment=Qt.AlignCenter)
        self.photo.setMinimumSize(320,180)
        layout.addWidget(self.photo,1)
        self.caption = QLabel()
        layout.addWidget(self.caption)
        self.strip = QListWidget()
        self.strip.setObjectName('coverFrameStrip')
        self.strip.setViewMode(QListWidget.IconMode)
        self.strip.setFlow(QListWidget.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListWidget.Static)
        self.strip.setIconSize(QSize(116,66))
        self.strip.setGridSize(QSize(125,102))
        self.strip.setFixedHeight(118)
        layout.addWidget(self.strip)
        self.candidates = candidates
        ranked = max(range(len(candidates)),key=lambda index:candidates[index].score)
        for index,candidate in enumerate(candidates):
            pix = QPixmap.fromImage(qt_image(candidate.image))
            item = QListWidgetItem(QIcon(pix),f'{candidate.seconds:.2f}s'+(' · 推荐' if index==ranked else ''))
            self.strip.addItem(item)
        self.strip.currentRowChanged.connect(self.pick)
        self.strip.setCurrentRow(ranked)
        self.strip.itemDoubleClicked.connect(lambda *_:self.accept())
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('使用原分辨率帧作为底图')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def pick(self,index):
        self.current = self.candidates[index]
        pix = QPixmap.fromImage(qt_image(self.current.image))
        self.photo.setPixmap(pix.scaled(480,250,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.caption.setText(f'{self.current.seconds:.3f} 秒  ·  清晰度 {self.current.score:.1f}  ·  从 {len(self.candidates)} 个采样画面推荐，可手动选择')
