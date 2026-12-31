"""Optional Studio canvas settings panel. No project mutations or playback calls."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from ..caption_style.portrait_layout import SIZES, View, fit, solve


def viewport(plan, area):
    canvas = QRectF(0, 0, *plan.size)
    return View(canvas, fit(canvas, area))


class _Picture(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.drag = None
        self.setMinimumSize(260, 300)

    def paintEvent(self, event):
        owner = self.owner
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), QColor('#181b21'))
            plan = owner.plan
            if plan is None:
                return
            screen = viewport(plan, QRectF(self.rect()))
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.fillRect(screen.target, QColor('#06080b'))
            p.setClipRect(screen.target)
            for v in plan.views:
                p.drawImage(screen.map(v.target), owner.frame, v.source)
            for key, rect in plan.layers.items():
                p.drawImage(screen.map(rect), owner.ink[key])
            if owner.guides.isChecked():
                p.setPen(QPen(QColor('#ffc765'), 1))
                for obstacle in plan.obstacles:
                    p.drawRect(screen.map(obstacle.box))
                p.setPen(QPen(QColor('#73e7cd'), 1, Qt.DashLine))
                p.drawRect(screen.map(plan.safe))
                for key, rect in plan.captions.items():
                    if key in owner.locks:
                        p.setPen(QPen(QColor('#bcabff'), 2))
                        p.drawRect(screen.map(rect))
        finally:
            p.end()

    def mousePressEvent(self, event):
        self.drag = None
        plan = self.owner.plan
        if not plan or event.button() != Qt.LeftButton:
            return
        screen = viewport(plan, QRectF(self.rect()))
        for key, box in plan.captions.items():
            rect = screen.map(box)
            if rect.contains(event.position()):
                self.drag = key, event.position()-rect.center()
                break

    def mouseReleaseEvent(self, event):
        if self.drag and self.owner.plan:
            key, offset = self.drag
            self.drag = None
            screen = viewport(self.owner.plan, QRectF(self.rect())).target
            center = event.position()-offset-screen.topLeft()
            if key in self.owner.plan.captions:
                self.owner.lock(key, (center.x()/screen.width(), center.y()/screen.height()))


class PortraitCanvas(QWidget):
    """Feed the uncomposited frame and tightly cropped transparent caption images."""
    accepted = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ratio, self.mode, self.locks = '16:9', 'fit', {}
        self.history = []
        self.plan = self.frame = None
        self.picture = _Picture(self)
        self.vertical = QPushButton('一键转直屏')
        self.vertical.clicked.connect(lambda: self.configure('9:16', 'follow'))
        self.ratios = QComboBox()
        self.ratios.addItems(list(SIZES))
        self.ratios.activated.connect(lambda i: self.configure(self.ratios.itemText(i), self.mode))
        self.modes = QComboBox()
        for title, value in [('保留全景','fit'), ('人物跟随','follow'), ('游戏在上・主播在下','split')]:
            self.modes.addItem(title, value)
        self.modes.activated.connect(lambda i: self.configure(self.ratio, self.modes.itemData(i)))
        self.guides = QCheckBox('安全区与保护框')
        self.guides.setChecked(True)
        self.guides.toggled.connect(self.picture.update)
        self.undo = QPushButton('撤销')
        self.undo.clicked.connect(self.restore)
        self.unlock = QPushButton('解除拖动锁位')
        self.unlock.clicked.connect(lambda: self.configure(self.ratio, self.mode, {}))
        self.confirm = QPushButton('采用版面参数')
        self.confirm.clicked.connect(lambda: self.accepted.emit(self.plan.parameters()))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout = QVBoxLayout(self)
        def row(*widgets):
            line = QHBoxLayout()
            for widget in widgets:
                line.addWidget(widget)
            layout.addLayout(line)
        row(self.vertical, self.ratios, self.modes)
        layout.addWidget(self.picture, 1)
        row(self.guides, self.unlock, self.undo)
        layout.addWidget(self.status)
        layout.addWidget(self.confirm)
        self._refresh()

    def set_frame(self, image, regions, blocks, ink, *, continuous=False):
        """Set continuous only for adjacent frames from the same shot and source."""
        prior = self.plan if continuous and self.frame is not None and image.size() == self.frame.size() else None
        self.frame, self.regions, self.blocks, self.ink = image, tuple(regions), tuple(blocks), dict(ink)
        self._refresh(prior)

    def configure(self, ratio, mode, locks=None):
        locks = self.locks if locks is None else locks
        if (ratio, mode, locks) != (self.ratio, self.mode, self.locks):
            self.history.append((self.ratio, self.mode, self.locks))
            self.ratio, self.mode, self.locks = ratio, mode, dict(locks)
            self._refresh()

    def lock(self, key, center):
        self.configure(self.ratio, self.mode, {**self.locks, key: center})

    def restore(self):
        if self.history:
            self.ratio, self.mode, self.locks = self.history.pop()
            self._refresh()

    def _refresh(self, prior=None):
        self.picture.drag = None
        self.ratios.setCurrentText(self.ratio)
        self.modes.setCurrentIndex(self.modes.findData(self.mode))
        self.undo.setEnabled(bool(self.history))
        self.unlock.setEnabled(bool(self.locks))
        self.plan = None
        message = '请提供来源画面与字幕'
        if self.frame is not None:
            blocks = [replace(b, lock=self.locks.get(b.key, b.lock)) for b in self.blocks]
            try:
                plan = solve((self.frame.width(), self.frame.height()), self.ratio,
                             self.mode, self.regions, blocks, prior)
                if any(k not in self.ink or self.ink[k].isNull() for k in plan.layers):
                    raise ValueError('缺少字幕图层，请重新取得画面')
                self.plan = plan
                message = ' · '.join(plan.errors or plan.notes or ['拖动字幕即可锁定位置'])
            except ValueError as exc:
                message = str(exc)
        self.status.setText(message)
        self.confirm.setEnabled(self.plan is not None and self.plan.ready)
        self.picture.update()
