"""Separate, larger views of one candidate: its whole animation, or one picture to zoom into."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QMovie,QPixmap
from PySide6.QtWidgets import QDialog,QLabel,QPushButton,QScrollArea,QSlider,QVBoxLayout

from ..i18n import bind_text
from .candidate_stage import FittedPicture


class MotionPreviewDialog(QDialog):
    def __init__(self,concept,parent,motion=None):
        super().__init__(parent);bind_text(self, '{value0} · 完整动画', property='windowTitle', value0=concept['name']);self.resize(1000,650)
        motion=motion or concept['motion_preview']
        seconds=motion.get('duration_ms',6000)/1000
        layout=QVBoxLayout(self)
        self.description=bind_text(QLabel(), '字幕本体 · {seconds:g} 秒循环 · 中性底；全程保持统一放大比例', seconds=seconds)
        layout.addWidget(self.description)
        self.picture=FittedPicture(parent=self);layout.addWidget(self.picture,1)
        self.movie=None
        def load(full=False):
            from pathlib import Path
            if self.movie:self.movie.stop();self.movie.deleteLater()
            if motion.get('transparent_frames') and Path(motion['transparent_frames']).is_dir():
                from .candidate_preview_player import CandidatePreviewPlayer
                self.movie=CandidatePreviewPlayer(motion,context=full,parent=self)
            else:
                self.movie=QMovie((motion['context'] if full else motion)['gif']);self.movie.setParent(self)
                self.movie.setCacheMode(QMovie.CacheAll)
            self.movie.frameChanged.connect(self.refresh)
            if isinstance(self.movie,QMovie):self.movie.finished.connect(self.movie.start)
            self.movie.start()
        load()
        self.picture.setCursor(Qt.PointingHandCursor)
        bind_text(self.picture, '点击暂停 / 继续循环', property='toolTip')
        self.picture.clicked.connect(lambda:self.movie.setPaused(self.movie.state()==QMovie.Running))
        if motion.get('context'):
            context=QPushButton('查看视频叠加' if motion['context'].get('background')=='current-media' else '查看完整画面占比')
            context.setCheckable(True);layout.addWidget(context)
            def switch(checked):
                load(checked)
                (bind_text(self.description, '完整画面 · {value0:g} 秒循环 · 实际画面占比', value0=seconds) if checked else bind_text(self.description, '字幕本体 · {value0:g} 秒循环 · 中性底；全程保持统一放大比例', value0=seconds))
                (bind_text(context, '返回字幕本体') if checked else (bind_text(context, '查看视频叠加') if motion['context'].get('background') == 'current-media' else bind_text(context, '查看完整画面占比')))
            context.toggled.connect(switch)
        close=QPushButton('关闭预览');close.clicked.connect(self.accept);layout.addWidget(close)
    def refresh(self):
        self.picture.original=self.movie.currentPixmap()
        self.picture.setPixmap(self.picture.original.scaled(self.picture.contentsRect().size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
    def done(self,value):
        self.movie.stop();super().done(value)


class SubjectPreviewDialog(QDialog):
    """Static subject inspection with pixel-preserving zoom and optional context."""
    def __init__(self,concept,path,parent=None):
        super().__init__(parent);bind_text(self, '{value0} · 字幕本体', property='windowTitle', value0=concept['name']);self.resize(1100,620)
        layout=QVBoxLayout(self);layout.addWidget(QLabel('字幕本体 · 拖动缩放查看字面、冰层与边缘；预览底色不随作品导出'))
        scroll=QScrollArea();scroll.setWidgetResizable(False);scroll.setAlignment(Qt.AlignCenter);layout.addWidget(scroll,1)
        picture=QLabel();picture.setAlignment(Qt.AlignCenter);picture.setStyleSheet('background:#20262e');scroll.setWidget(picture)
        source=QPixmap(path)
        zoom=QSlider(Qt.Horizontal);zoom.setRange(25,200);zoom.setValue(100);layout.addWidget(zoom)
        def update(value):
            if source.isNull():return
            image=source.scaled(source.size()*value/100,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            picture.setPixmap(image);picture.resize(image.size())
        zoom.valueChanged.connect(update);update(100)
        if concept.get('motion_preview',{}).get('status')=='motion_ready':
            play=QPushButton('播放字幕本体完整动画');play.clicked.connect(lambda:MotionPreviewDialog(concept,self).exec());layout.addWidget(play)
        if concept.get('full_frame_preview'):
            context=QPushButton('查看视频叠加 / 完整画面占比');context.setCheckable(True);layout.addWidget(context)
            def switch(checked):
                nonlocal source
                source=QPixmap(concept['full_frame_preview'] if checked else path);update(zoom.value())
            context.toggled.connect(switch)
        close=QPushButton('关闭');close.clicked.connect(self.accept);layout.addWidget(close)
