"""Compact, bounded evidence for a candidate. No paths, HTML or remote image loading."""
import base64
import ipaddress
import re

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..i18n import tr


def safe_page(value):
    if not isinstance(value, str) or len(value)>2048 or re.search(r'[\x00-\x20\\]',value):
        return None
    url=QUrl(value,QUrl.StrictMode)
    host=url.host().lower().rstrip('.')
    if (not url.isValid() or url.scheme()!='https' or url.userInfo() or url.port(443)!=443
            or not host or '.' not in host or host.endswith(('.localhost','.local','.internal','.lan','.home'))):
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if re.fullmatch(r'[a-z0-9.-]+\.[a-z][a-z0-9-]+',host):
            return url
    return None


def thumbnail(encoded):
    if not isinstance(encoded,str) or not 30<=len(encoded)<=409600:
        return None
    try:
        raw=base64.b64decode(encoded,validate=True)
    except ValueError:
        return None
    if not raw.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'):
        return None
    if not all(0<int.from_bytes(raw[i:i+4],'big')<=240 for i in (16,20)):
        return None
    pixmap=QPixmap()
    if pixmap.loadFromData(raw,'PNG'):
        return pixmap


class ReferencePlate(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName('candidateReferencePlate')
        self._signature=None
        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        outer.setSpacing(6)
        label=QLabel(tr('视觉参考'))
        label.setObjectName('railNotes')
        outer.addWidget(label)
        self.items=QHBoxLayout()
        self.items.setSpacing(6)
        outer.addLayout(self.items)
        self.hide()

    def present(self,research):
        data=research.get('thumbnails') if isinstance(research,dict) else None
        rows=data[:3] if isinstance(data,list) else []
        if self._signature==rows:
            return
        self._signature=rows
        while self.items.count():
            old=self.items.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for item in rows:
            if not isinstance(item,dict):
                continue
            pic=thumbnail(item.get('png'))
            if not pic:
                continue
            tile=QFrame()
            box=QVBoxLayout(tile)
            box.setContentsMargins(0,0,0,0)
            box.setSpacing(3)
            photo=QLabel()
            photo.setFixedHeight(56)
            photo.setAlignment(Qt.AlignCenter)
            photo.setPixmap(pic.scaled(78,56,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            box.addWidget(photo)
            swatches=QHBoxLayout()
            swatches.setSpacing(1)
            palette=item.get('palette')
            for color in (palette[:6] if isinstance(palette,list) else []):
                if isinstance(color,str) and re.fullmatch('#[a-fA-F0-9]{6}',color):
                    chip=QFrame()
                    chip.setFixedHeight(6)
                    chip.setStyleSheet('background:'+color+';border:none;')
                    chip.setToolTip(color)
                    swatches.addWidget(chip,1)
            if swatches.count():
                box.addLayout(swatches)
            user=item.get('origin')=='user'
            url=None if user else safe_page(item.get('page_url'))
            if url:
                link=QPushButton(tr('来源 ↗'))
                link.setFlat(True)
                link.setAutoDefault(False)
                link.setCursor(Qt.PointingHandCursor)
                link.setToolTip(url.host())
                link.setAccessibleName(tr('查看来源 ')+url.host())
                link.clicked.connect(lambda _,u=url:QDesktopServices.openUrl(u))
            else:
                link=QLabel(tr('我的参考') if user else tr('公开参考'))
                link.setAlignment(Qt.AlignCenter)
            box.addWidget(link)
            self.items.addWidget(tile,1)
        self.setVisible(bool(self.items.count()))
