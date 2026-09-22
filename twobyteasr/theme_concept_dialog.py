"""Three actual component previews; the user explicitly chooses one direction."""
from PySide6.QtCore import Qt,Signal
from PySide6.QtGui import QPixmap,QMovie
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QFrame,QPlainTextEdit,QScrollArea,QWidget


class FittedPicture(QLabel):
    def __init__(self,path='',parent=None):
        super().__init__(parent);self.original=QPixmap(path);self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(280,175)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not self.original.isNull():self.setPixmap(self.original.scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))


class MotionPreviewDialog(QDialog):
    def __init__(self,concept,parent):
        super().__init__(parent);self.setWindowTitle(concept['name']+' · 完整动画');self.resize(1000,650)
        layout=QVBoxLayout(self);layout.addWidget(QLabel('完整 16:9 画面 · 6 秒循环 · 灰底仅用于查看透明区域；主体比例与导出一致'))
        self.picture=FittedPicture(parent=self);layout.addWidget(self.picture,1)
        self.movie=QMovie(concept['motion_preview']['gif']);self.movie.setParent(self)
        self.movie.frameChanged.connect(self.refresh);self.movie.start()
        close=QPushButton('关闭预览');close.clicked.connect(self.accept);layout.addWidget(close)
    def refresh(self):
        self.picture.original=self.movie.currentPixmap()
        self.picture.setPixmap(self.picture.original.scaled(self.picture.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
    def done(self,value):
        self.movie.stop();super().done(value)


class ThemeConceptDialog(QDialog):
    retry_requested=Signal(str)
    refine_requested=Signal(str)
    redo_requested=Signal(str)
    def __init__(self,concepts,previews,parent=None):
        super().__init__(parent);self.selected_id=''
        self.setWindowTitle('选择字幕视觉方向');self.resize(1080,500)
        from .studio_theme import build_studio_qss
        self.setStyleSheet(build_studio_qss())
        layout=QVBoxLayout(self)
        intro=QLabel('查看主体细节与完整动画后选择方向；点击应用才修改工程。',self);layout.addWidget(intro)
        scroll=QScrollArea(self);scroll.setWidgetResizable(True);layout.addWidget(scroll,1)
        content=QWidget();row=QHBoxLayout(content);scroll.setWidget(content)
        for concept in concepts:
            card=QFrame(self);card.setObjectName('studioCard');inside=QVBoxLayout(card)
            title=QLabel(concept['name']);title.setObjectName('sectionTitle');inside.addWidget(title)
            picture=FittedPicture(previews.get(concept['id'],''))
            if not previews.get(concept['id']):picture.setText('此方向等待生成' if concept.get('pending') else '此候选尚无有效预览')
            inside.addWidget(picture,2)
            inside.addWidget(QLabel('主体细节放大图 · 完整动画中查看实际画面占比'))
            motion=concept.get('motion_preview',{})
            ready=motion.get('status')=='motion_ready'
            reviewed=concept.get('visual_review',{}).get('accepted') is True
            status=QLabel(('动画已构建 · 画面审核通过' if reviewed else '动画已构建 · 视觉质量待检查') if ready else '尚无完整动画预览')
            inside.addWidget(status)
            if ready:
                play=QPushButton('播放完整动画 · 查看实际占比');inside.addWidget(play)
                play.clicked.connect(lambda checked=False,c=concept:self.play(c))
            description=QLabel(concept['composition']);description.setWordWrap(True);inside.addWidget(description,1)
            choose=QPushButton('采用这个方向');choose.setObjectName('studioPrimary')
            choose.setEnabled((ready or not concept.get('creative_version') and bool(previews.get(concept['id'])))
                and concept.get('technical_status') not in {'failed','pending'} and not concept.get('preview_integrity_error'))
            if concept.get('preview_integrity_error'):
                issue=QLabel('预览依赖已改变，需要重新试渲。'+concept['preview_integrity_error']);issue.setWordWrap(True);inside.addWidget(issue)
            review=concept.get('visual_review',{})
            if concept.get('technical_status')=='failed':
                errors=concept.get('technical_errors',[])
                categories={e.get('category') for e in errors}
                reason=('设计说明已保存；实现请求被输入预算阻断，尚未发送。' if 'request_too_large' in categories else
                    '模型实现正文不完整；原响应已保存，可重新完成此实现。' if categories & {'structured_output_truncated','structured_output_reasoning_exhausted','provider_no_body','output_truncated','reasoning_only'} else
                    '资源不符合支持范围，请修复此稿。' if 'css_url' in categories else
                    '实际动画试渲未通过；源码与错误帧已保存。' if categories & {'runtime_render','render_validation'} else '源码技术校验未通过，可局部修复此稿。')
                failure=QLabel(reason);failure.setWordWrap(True);inside.addWidget(failure);choose.setEnabled(False)
                details=QPlainTextEdit();details.setReadOnly(True);details.setMaximumHeight(135)
                import json
                details.setPlainText(json.dumps(errors,ensure_ascii=False,indent=2));details.hide()
                expand=QPushButton('展开技术详情');expand.setCheckable(True)
                expand.toggled.connect(details.setVisible);inside.addWidget(expand);inside.addWidget(details)
                retry=QPushButton('仅重试这个候选');inside.addWidget(retry)
                retry.clicked.connect(lambda checked=False,key=concept['id']:self.retry_requested.emit(key))
            if review.get('accepted') is False:
                failure=QLabel('未通过画面审核：'+str(review.get('notes','')));failure.setWordWrap(True)
                failure.setStyleSheet('color:#ef9696');inside.addWidget(failure)
                if review.get('blocking'):choose.setEnabled(False)
            choose.clicked.connect(lambda checked=False,key=concept['id']:self.choose(key));inside.addWidget(choose)
            if concept.get('technical_status') not in {'failed','pending'}:
                refine=QPushButton('美术改版这个方向');inside.addWidget(refine)
                refine.clicked.connect(lambda checked=False,key=concept['id']:self.refine_requested.emit(key))
            redo=QPushButton('重做这个方向');inside.addWidget(redo)
            redo.setEnabled(not concept.get('pending'))
            redo.clicked.connect(lambda checked=False,key=concept['id']:self.redo_requested.emit(key))
            row.addWidget(card,1)
        cancel=QPushButton('保留方案，稍后选择');cancel.clicked.connect(self.reject);layout.addWidget(cancel)

    def choose(self,key):
        self.selected_id=key;self.accept()

    def play(self,concept):
        dialog=MotionPreviewDialog(concept,self);dialog.setAttribute(Qt.WA_DeleteOnClose);dialog.show()
