"""Evidence card for a whole-manuscript spelling review. All mutations require a button."""
from __future__ import annotations

from collections import Counter
from html import escape
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)


def clock(ms):
    seconds, fraction = divmod(int(ms), 1000)
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes:02}:{seconds:02}.{fraction:03}'


class VariantEvidenceDialog(QDialog):
    def __init__(self, groups, *, jump, apply, remember, library, parent=None):
        super().__init__(parent)
        self.groups, self.jump, self.apply, self.remember = groups, jump, apply, remember
        self.page_number = 0
        self.setWindowTitle('同音 / 近形变体核对')
        self.setObjectName('variantEvidenceCard')
        self.resize(755, 670)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 17, 22, 16)
        layout.setSpacing(8)
        kicker = QLabel('术语核对   /   原文证据')
        kicker.setObjectName('variantKicker')
        layout.addWidget(kicker)
        self.selector = QComboBox()
        self.selector.addItems(['   /   '.join(group.forms) for group in groups])
        layout.addWidget(self.selector)
        hero = QFrame()
        hero.setObjectName('variantHero')
        header = QHBoxLayout(hero)
        self.badge, self.heading, self.metrics = QLabel(), QLabel(), QLabel()
        self.badge.setObjectName('variantScore')
        self.heading.setObjectName('variantHeading')
        header.addWidget(self.badge)
        summary = QVBoxLayout()
        summary.addWidget(self.heading); summary.addWidget(self.metrics)
        header.addLayout(summary, 1)
        layout.addWidget(hero)
        self.expand = QToolButton()
        self.expand.setCheckable(True)
        self.expand.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        layout.addWidget(self.expand)
        self.reasons = QLabel()
        self.reasons.setWordWrap(True)
        layout.addWidget(self.reasons)
        self.expand.toggled.connect(self._expanded)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        body = QWidget(); self.body = QVBoxLayout(body)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(body); layout.addWidget(scroll, 1)
        pagination = QHBoxLayout()
        self.previous, self.next, self.page_info = QPushButton('上一页'), QPushButton('下一页'), QLabel()
        pagination.addWidget(self.page_info); pagination.addStretch(); pagination.addWidget(self.previous); pagination.addWidget(self.next)
        layout.addLayout(pagination)
        actions = QHBoxLayout()
        actions.addWidget(QLabel('规范词'))
        self.canonical = QComboBox(); actions.addWidget(self.canonical, 1)
        self.unify = QPushButton('统一正文（可撤销）'); self.unify.setObjectName('variantApply')
        self.save_term = QPushButton('只加入词库'); self.save_term.setEnabled(bool(library))
        self.save_term.setToolTip(library or '请先在校对页选择目标词库')
        actions.addWidget(self.save_term); actions.addWidget(self.unify); layout.addLayout(actions)
        self.status = QLabel('核对上下文后再统一；加入词库不会修改正文。'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.previous.clicked.connect(lambda: self._page(-1)); self.next.clicked.connect(lambda: self._page(1))
        self.selector.currentIndexChanged.connect(self._select)
        self.unify.clicked.connect(lambda: self._action(False)); self.save_term.clicked.connect(lambda: self._action(True))
        self.setStyleSheet('QFrame#variantHero {background:#192e36;border-radius:8px;} QFrame#variantHero QLabel {color:#dcf3ef;} '
                           'QLabel#variantScore {color:#85e5cc;font-size:30px;font-weight:700;padding:8px;} '
                           'QLabel#variantHeading {font-size:16px;font-weight:600;} QLabel#variantKicker {font-weight:600;} '
                           'QPushButton#variantApply {background:#176b5c;color:white;border-radius:5px;padding:7px 12px;} '
                           'QPushButton#variantTime {color:#176857;background:#e3f4ef;border-radius:10px;padding:3px 9px;}')
        self._select(self.selector.currentIndex())

    def _expanded(self, checked):
        self.expand.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)
        self.reasons.setVisible(checked)

    def _select(self, index):
        if index < 0:
            self.heading.setText('没有达到重复门槛的变体组'); self.badge.setText('—')
            for control in (self.expand, self.previous, self.next, self.unify, self.save_term, self.reasons):
                control.hide()
            return
        group = self.groups[index]
        counts = Counter(hit.term for hit in group.hits)
        self.page_number = 0
        self.unify.setEnabled(True)
        self.canonical.clear()
        for form in group.forms:
            self.canonical.addItem(f'{form}   ·   {counts[form]} 次', form)
        frame_count = len({item.identity.rsplit(':', 1)[0] for item in group.evidence if item.source == 'OCR'})
        self.badge.setText(f'{group.score}%')
        self.heading.setText('有独立证据 · 待人工确认' if group.evidence else '仅音形相似 · 待人工核对')
        self.metrics.setText(f'{len(group.hits)} 次出现  ·  {len({hit.key for hit in group.hits})} 句  ·  {frame_count} 帧  ·  首现 {clock(group.hits[0].start)}')
        self.expand.setText(f'证据与理由 · {len(group.reasons)} 条评分')
        self.reasons.setText('　　'.join(f'+{points} {label}' for points, label in group.reasons)+'\n此分数是同组线索强度，不是规范写法正确的概率。')
        self._expanded(self.expand.isChecked())
        self._page(0)

    def _page(self, delta):
        group = self.groups[self.selector.currentIndex()]
        self.page_number = max(0, min(self.page_number+delta, (len(group.hits)-1)//6))
        while self.body.count():
            widget = self.body.takeAt(0).widget()
            if widget is not None:
                widget.hide(); widget.deleteLater()
        rows = QWidget(); grid = QGridLayout(rows); grid.setContentsMargins(0,0,0,0); grid.setColumnStretch(1,1)
        self.body.addWidget(QLabel('上下文对比  ·  点击时间定位该句')); self.body.addWidget(rows)
        for number, hit in enumerate(group.hits[self.page_number*6:self.page_number*6+6]):
            stamp = QPushButton(clock(hit.start)); stamp.setObjectName('variantTime')
            stamp.clicked.connect(lambda checked=False, item=hit: self.jump(item))
            start, end = hit.offset, hit.offset+len(hit.term)
            context = QLabel(); context.setWordWrap(True); context.setTextFormat(Qt.TextFormat.RichText)
            context.setText(escape(hit.text[max(0,start-32):start])+'<b>【'+escape(hit.term)+'】</b>'+escape(hit.text[end:end+32]))
            grid.addWidget(stamp,number,0); grid.addWidget(context,number,1)
        self.page_info.setText(f'第 {self.page_number+1} / {(len(group.hits)+5)//6} 页')
        self.previous.setEnabled(self.page_number > 0); self.next.setEnabled((self.page_number+1)*6 < len(group.hits))
        strip = QWidget(); images = QHBoxLayout(strip); images.setContentsMargins(0,0,0,0)
        seen = set()
        for item in group.evidence:
            if not item.thumbnail or item.thumbnail in seen or not Path(item.thumbnail).is_file():
                continue
            seen.add(item.thumbnail)
            reader = QImageReader(item.thumbnail); size = reader.size()
            if not size.isValid():
                continue
            reader.setScaledSize(size.scaled(QSize(140,80), Qt.AspectRatioMode.KeepAspectRatio))
            pixels = reader.read()
            if pixels.isNull():
                continue
            preview = QLabel(); preview.setObjectName('variantThumbnail'); preview.setPixmap(QPixmap.fromImage(pixels)); preview.setToolTip(item.text)
            images.addWidget(preview)
            if images.count() == 4:
                break
        if not images.count():
            images.addWidget(QLabel('无可显示的关联画面；未用占位图充当证据。'))
        images.addStretch(); self.body.addWidget(strip)

    def _action(self, library_only):
        group = self.groups[self.selector.currentIndex()]
        try:
            message = (self.remember if library_only else self.apply)(group, self.canonical.currentData())
        except (ValueError, OSError) as error:
            self.status.setText(str(error)); return
        self.status.setText(message)
        if not library_only:
            self.unify.setEnabled(False)
