"""A temporary source-frame selection on the actual Studio video surface."""
from fractions import Fraction
from PySide6.QtWidgets import QWidget,QPushButton
from PySide6.QtCore import Qt,QRectF,QEvent
from PySide6.QtGui import QPainter,QColor,QPen
from ..caption_style.portrait_layout import fit
from ..caption_style.dual_view import motion_region,validate


def begin(page,auto):
    from ..exports.frame_export import decode_frame
    if not page.project:
        raise ValueError('请先打开录播')
    layers=page._multitrack_preview_layers(page.timeline.playhead_ms)
    if len(layers)!=1:
        raise ValueError('请定位到单条视频轨上的录播画面')
    layer=layers[0]
    path=layer['source_path']
    ms=layer['source_ms']
    # decode_frame compares exact source PTS. A float can put the picker one frame early.
    image=decode_frame(path, Fraction(str(ms))/1000)[0]
    candidate=None
    reason = ''
    if auto:
        try:
            import numpy as np
            from PySide6.QtGui import QImage
            frames=[]
            for delta in (-500,-250,0,250,500):
                t=min(layer['source_out_ms']-1,max(layer['source_in_ms'],ms+delta))
                im=decode_frame(path, Fraction(str(t))/1000)[0].scaled(320,180).convertToFormat(QImage.Format_RGB888)
                frames.append(np.frombuffer(im.constBits(),dtype=np.uint8).reshape(180,320,3).copy())
            candidate=motion_region(frames)
            if candidate is None:
                reason = '运动热区不确定，'
        except (ImportError,ValueError,RuntimeError,OSError):
            reason = '运动分析失败，'
    old=getattr(page,'host_picker',None)
    if old is not None:
        old.close()
    picker=HostSelection(page,image,candidate,reason=reason)
    page.host_picker=picker
    picker.show()
    picker.raise_()
    picker.setFocus()
    prompt = '已标出运动热区，请确认或重画' if candidate else reason+'请拖框选择主播小窗，再点应用。Esc 取消'
    page._show_studio_hint(prompt+'。未使用人脸模型。')


def source_identity(project):
    from copy import deepcopy
    return deepcopy((project.video_tracks,[(a.asset_id,a.canonical_source,a.video_metadata)
                                          for a in project.media_pool]))


class HostSelection(QWidget):
    def __init__(self,page,image,box,*,reason=''):
        super().__init__(page.video)
        self.page,self.image,self.box=page,image,box
        self.project=page.project
        self.revision=source_identity(page.project)
        self.start=None
        self.setGeometry(page.video.rect())
        self.setAttribute(Qt.WA_NativeWindow)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        prompt = '运动热区仅供参考，可拖框重选' if box else reason+'拖框选择主播小窗'
        self.note = '未使用人脸模型 · '+prompt+' · Esc 取消'
        self.confirm=QPushButton('应用上下分区',self)
        self.confirm.owns_shortcut = self.owns_shortcut
        self.confirm.move(max(0,self.width()//2-55),self.height()//2)
        self.confirm.setVisible(bool(box))
        self.confirm.clicked.connect(self.commit)

    def area(self):
        return fit(QRectF(self.image.rect()),QRectF(self.rect()))

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.fillRect(self.rect(),Qt.black)
            area=self.area()
            p.drawImage(area,self.image)
            if self.start is None:
                p.fillRect(0,0,self.width(),24,QColor(10,14,24,190))
                p.setPen(Qt.white)
                p.drawText(8,17,self.note)
            if self.box:
                x,y,r,b=self.box
                p.setPen(QPen(QColor('#70ffe1'),3))
                p.drawRect(QRectF(area.x()+x*area.width(),area.y()+y*area.height(),
                                   (r-x)*area.width(),(b-y)*area.height()))
        finally:
            p.end()

    def mousePressEvent(self,event):
        if event.button()==Qt.RightButton:
            self.close()
        elif self.area().contains(event.position()):
            self.start=event.position()
            self.confirm.hide()

    def mouseMoveEvent(self,event):
        if self.start is None:
            return
        a=self.area()
        rect=QRectF(self.start,event.position()).normalized().intersected(a)
        self.box=((rect.left()-a.left())/a.width(),(rect.top()-a.top())/a.height(),
                  (rect.right()-a.left())/a.width(),(rect.bottom()-a.top())/a.height())
        self.update()

    def mouseReleaseEvent(self,event):
        if self.start is not None:
            self.mouseMoveEvent(event)
            self.start=None
            self.confirm.show()

    @staticmethod
    def owns_shortcut(sequence):
        # Studio asks the focused control before it cancels timeline selection.
        return sequence == 'Esc'

    def event(self, event):
        if (event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Escape
                and event.modifiers() == Qt.NoModifier):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape and event.modifiers()==Qt.NoModifier:
            event.accept()
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self,event):
        self.page.host_picker=None
        self.deleteLater()

    def commit(self):
        from .project_canvas import apply_layout
        if self.project is not self.page.project or self.revision!=source_identity(self.project):
            self.close()
            self.page._show_studio_hint('工程已改变，请重新框选')
            return
        try:
            apply_layout(self.page,'9:16','dual',host=validate(self.box))
        except (ValueError,RuntimeError) as exc:
            self.page._show_studio_hint(str(exc))
            return
        self.close()
