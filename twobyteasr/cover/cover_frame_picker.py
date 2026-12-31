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
    from ..playback.video_decode_worker import exact
    if thumbnail:
        scale = min(1.,320/max(frame.width,frame.height))
        image = frame.to_image(width=max(1,round(frame.width*scale)),height=max(1,round(frame.height*scale)),**exact(frame))
    else:
        image = frame.to_image(**exact(frame))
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
        ranked = 0 if isinstance(candidates[0], EventFrame) else max(
            range(len(candidates)),key=lambda index:candidates[index].score)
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
        if not 0 <= index < len(self.candidates):
            return
        self.current = self.candidates[index]
        pix = QPixmap.fromImage(qt_image(self.current.image))
        self.photo.setPixmap(pix.scaled(480,250,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        if isinstance(self.current, EventFrame):
            frame = self.current
            self.caption.setTextFormat(Qt.TextFormat.PlainText)
            self.caption.setWordWrap(True)
            space = f"建议在{frame.safe_side}放标题" if frame.signals["space"]>=.44 else "没有明显的标题留白"
            self.caption.setText(
                f"{frame.title[:40]} · 成片 {frame.timeline_ms/1000:.3f} 秒 · 原片 {frame.seconds:.3f} 秒 · PTS {frame.pts}\n"
                f"{space} · 按清晰度、曝光、信息量、画面差异与留白挑选\n"
                f"本地画面信号 · 未启用人物模型，不判断表情 · 共 {len(self.candidates)} 张"
                + ("，可用画面不足三张" if len(self.candidates)<3 else ""))
            return
        self.caption.setText(f'{self.current.seconds:.3f} 秒  ·  清晰度 {self.current.score:.1f}  ·  从 {len(self.candidates)} 个采样画面推荐，可手动选择')


@dataclass
class EventFrame(Candidate):
    index: int
    event: str
    title: str
    source_ms: int
    timeline_ms: int
    time_base: tuple[int, int]
    origin_pts: int
    stamp: tuple
    signals: dict
    safe_side: str


def media_stamp(filename):
    if not filename or "://" in str(filename) or str(filename).replace("\\","/").startswith("//"):
        raise ValueError("请选择本地素材")
    path = Path(filename).resolve(strict=True)
    from ..media.recording_identity import file_identity
    identity = file_identity(path)
    if not identity:
        raise ValueError("原片不可读，请重新连接素材")
    return (str(path), *identity)


def _event_samples(windows):
    # A long chapter should not consume the whole seek budget. Rotate through events and
    # then make additional passes near the actual cue and within each of its source cuts.
    by_event = {}
    for win in windows:
        by_event.setdefault(win["event"], []).append(win)
    buckets = list(by_event.values())
    if len(buckets)>24:
        buckets = [buckets[round(i*(len(buckets)-1)/23)] for i in range(24)]
    ordered = []
    for i in range(24):
        for bucket in buckets:
            if i<len(bucket):
                ordered.append(bucket[i])
                if len(ordered)==24:
                    break
        if len(ordered)==24 or all(i+1>=len(b) for b in buckets):
            break
    seen = set()
    for offset in (0, .48, .78, .24, .92, .62, .36, .12):
        for row in ordered:
            a,b = row.get("sample_range",(row["start"],row["end"]))
            sample = max(a,min(b-1,row["focus"])) if not offset else a+int(offset*(b-a))
            if (row["index"],sample) not in seen and a<=sample<b:
                yield row,sample
                seen.add((row["index"],sample))
                if len(seen)>=64:
                    return


def _neighbors(container, stream, pts, back):
    """Decode around the target. Only actual PTS from this stream can become a selection."""
    container.seek(max(stream.start_time or 0, pts-back), stream=stream, backward=True, any_frame=False)
    previous = current = None
    for frame in islice(container.decode(stream), 360):
        if frame.pts is None:
            continue
        if frame.pts<pts:
            previous = frame
        elif current is None:
            current = frame
        elif frame.pts>current.pts:
            return previous, current, frame
    return previous, current, None


def _seek_millisecond(ms, end, following):
    """Studio accepts integer ms. Rounding toward an earlier PTS can show the preceding VFR frame."""
    from math import ceil
    at = ceil(ms)
    if at >= end or (following is not None and at >= following):
        return None
    return at


def event_frames(filename, windows, count=6, *, cancelled=lambda:False):
    """Source occurrence -> selected stream PTS -> final film clock, including non-1x cuts."""
    import av
    from fractions import Fraction
    from .cover_event_signals import measure, diverse

    stamp = media_stamp(filename)
    options, seen = [], set()
    with av.open(stamp[0]) as container:
        if not container.streams.video:
            raise ValueError("这份素材没有视频轨")
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 1
        start = stream.start_time or 0
        tick = Fraction(stream.time_base)
        for window, sample in _event_samples(windows):
            if cancelled():
                return []
            delta = Fraction(sample,1000)/tick
            target = start + (delta.numerator+delta.denominator-1)//delta.denominator
            try:
                prev, frame, nxt = _neighbors(container,stream,target,max(1,int(Fraction(1,4)/tick)))
            except av.FFmpegError:
                continue
            if frame is None or frame.pts in seen:
                continue
            ms = (frame.pts-start)*tick*1000
            a,b = window["start"],window["end"]
            lo,hi = window.get("sample_range",(a,b))
            if not a<=ms<b or not lo<=ms<hi or ms-sample>800:
                continue
            following = (nxt.pts-start)*tick*1000 if nxt is not None else None
            seek_ms = _seek_millisecond(ms,hi,following)
            if seek_ms is None:
                continue
            seen.add(frame.pts)
            image = _picture(frame,True)
            sharpness = sharpness_score(image)
            result = measure(_picture(prev,True) if prev else None, image,
                             _picture(nxt,True) if nxt else None, sharpness)
            if not result:
                continue
            signals, side, descriptor = result
            at = window["at"]
            final = at+int((ms-a)*(window["finish"]-at)/(b-a))
            candidate = EventFrame(frame.pts,float(ms/1000),image,sharpness,window["index"],
                                   window["event"],window["title"],seek_ms,final,
                                   (tick.numerator,tick.denominator),start,stamp,signals,side)
            options.append((candidate,descriptor))
    if media_stamp(filename)!=stamp:
        raise ValueError("素材已更换，已丢弃取帧结果")
    return diverse(options, min(6,max(3,count)))


def event_document(filename, frame, *, project_id, film_id):
    """Make a new cover; do not reuse or modify another open editor's document."""
    from .cover_document import CoverDocument
    from io import BytesIO
    if media_stamp(filename)!=frame.stamp:
        raise ValueError("素材已更换，请重新推荐画面")
    image = full_frame(filename,frame.pts)
    if media_stamp(filename)!=frame.stamp:
        raise ValueError("读取时素材已更换，未创建封面")
    data = BytesIO()
    image.save(data,format="PNG")
    document = CoverDocument(width=image.width,height=image.height)
    document.source = dict(project_id=project_id, film_id=film_id, video_path=frame.stamp[0],
                           milliseconds=frame.source_ms, timeline_ms=frame.timeline_ms,
                           pts=frame.pts, time_base=list(frame.time_base), origin_pts=frame.origin_pts,
                           captured_at=document.created_at, decode="pyav", subtitles=False)
    document.add_image(data.getvalue(), f"{Path(filename).stem} · PTS {frame.pts}", image.size, background=True)
    return document
