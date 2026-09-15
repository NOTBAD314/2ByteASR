"""Three actual component previews; the user explicitly chooses one direction."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QFrame


class ThemeConceptDialog(QDialog):
    def __init__(self,concepts,previews,parent=None):
        super().__init__(parent);self.selected_id=''
        self.setWindowTitle('选择字幕视觉方向');self.resize(1080,500)
        from .studio_theme import build_studio_qss
        self.setStyleSheet(build_studio_qss())
        layout=QVBoxLayout(self)
        intro=QLabel('先看构图与材质，再生成所选方向的完整动画。',self);layout.addWidget(intro)
        row=QHBoxLayout();layout.addLayout(row,1)
        for concept in concepts:
            card=QFrame(self);card.setObjectName('studioCard');inside=QVBoxLayout(card)
            title=QLabel(concept['name']);title.setObjectName('sectionTitle');inside.addWidget(title)
            picture=QLabel();picture.setMinimumSize(300,169)
            picture.setPixmap(QPixmap(previews[concept['id']]).scaled(320,180,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            inside.addWidget(picture)
            description=QLabel(concept['composition']);description.setWordWrap(True);inside.addWidget(description,1)
            choose=QPushButton('采用这个方向');choose.setObjectName('studioPrimary')
            review=concept.get('visual_review',{})
            if review.get('accepted') is False:
                failure=QLabel('未通过画面审核：'+str(review.get('notes','')));failure.setWordWrap(True)
                failure.setStyleSheet('color:#ef9696');inside.addWidget(failure)
                choose.setEnabled(False)
            choose.clicked.connect(lambda checked=False,key=concept['id']:self.choose(key));inside.addWidget(choose)
            row.addWidget(card,1)
        cancel=QPushButton('保留方案，稍后选择');cancel.clicked.connect(self.reject);layout.addWidget(cancel)

    def choose(self,key):
        self.selected_id=key;self.accept()
