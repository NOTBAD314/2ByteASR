"""Three actual component previews; the user explicitly chooses one direction."""
from PySide6.QtCore import Qt,Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QFrame


class ThemeConceptDialog(QDialog):
    retry_requested=Signal(str)
    refine_requested=Signal(str)
    def __init__(self,concepts,previews,parent=None):
        super().__init__(parent);self.selected_id=''
        self.setWindowTitle('选择字幕视觉方向');self.resize(1080,500)
        from .studio_theme import build_studio_qss
        self.setStyleSheet(build_studio_qss())
        layout=QVBoxLayout(self)
        intro=QLabel('检查文字、构图与材质后选择方向，随后预览完整动画；点击应用才修改工程。',self);layout.addWidget(intro)
        row=QHBoxLayout();layout.addLayout(row,1)
        for concept in concepts:
            card=QFrame(self);card.setObjectName('studioCard');inside=QVBoxLayout(card)
            title=QLabel(concept['name']);title.setObjectName('sectionTitle');inside.addWidget(title)
            picture=QLabel();picture.setMinimumSize(300,169)
            if previews.get(concept['id']):
                picture.setPixmap(QPixmap(previews[concept['id']]).scaled(320,180,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            else:picture.setText('此候选未通过技术检查')
            inside.addWidget(picture)
            description=QLabel(concept['composition']);description.setWordWrap(True);inside.addWidget(description,1)
            choose=QPushButton('采用这个方向');choose.setObjectName('studioPrimary')
            review=concept.get('visual_review',{})
            if concept.get('technical_status')=='failed':
                errors=concept.get('technical_errors',[])
                failure=QLabel('\n'.join(str(e.get('actual') or e.get('constraint') or e['path']+': '+e['category']) for e in errors))
                failure.setWordWrap(True);inside.addWidget(failure);choose.setEnabled(False)
                retry=QPushButton('仅重试这个候选');inside.addWidget(retry)
                retry.clicked.connect(lambda checked=False,key=concept['id']:self.retry_requested.emit(key))
            if review.get('accepted') is False:
                failure=QLabel('未通过画面审核：'+str(review.get('notes','')));failure.setWordWrap(True)
                failure.setStyleSheet('color:#ef9696');inside.addWidget(failure)
                choose.setEnabled(False)
            choose.clicked.connect(lambda checked=False,key=concept['id']:self.choose(key));inside.addWidget(choose)
            if concept.get('technical_status')!='failed':
                refine=QPushButton('局部微调这个方向');inside.addWidget(refine)
                refine.clicked.connect(lambda checked=False,key=concept['id']:self.refine_requested.emit(key))
            row.addWidget(card,1)
        cancel=QPushButton('保留方案，稍后选择');cancel.clicked.connect(self.reject);layout.addWidget(cancel)

    def choose(self,key):
        self.selected_id=key;self.accept()
