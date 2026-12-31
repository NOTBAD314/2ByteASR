"""The small button 「字幕体检」 at the foot of the 样式 page, and under it what the check found.

2026-12-31 (user): another font or outline can be tried on the page itself; what it cannot do is go through the whole
film and say which captions are hard to read. So no page of its own: one press, a list, the repair beside each caption.
"""
from __future__ import annotations

import time
from copy import deepcopy
from dataclasses import asdict
from threading import Event

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from . import caption_check as engine
from ..design.elided_label import ElidedLabel
from ..design.soft_widgets import WrapLayout
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from ..i18n_widgets import user_text
from ..rendering.latest_work import LatestWork

PAGE = 20
PICTURE = QSize(96, 54)
KINDS = ((engine.DIM, '看不清 {count}'), (engine.OUT, '放不下 {count}'), (engine.MISSING, '缺字 {count}'))


def theme_qss(theme=None) -> str:
    from ..design.studio_theme import _active_theme
    from ..design.tray_colours import tray_colours
    from ..design.typography import CONTENT_FONT_STACK
    from ..design.ui_theme import blend_hex
    t = _active_theme(theme)
    c = tray_colours(t)
    return f"""
QWidget#captionCheck QLabel, QPushButton#checkKind {{ font-family: {CONTENT_FONT_STACK}; }}
QLabel#checkSummary {{ color: {t.text}; font-size: 15px; font-weight: 800; }}
QLabel#checkNote, QLabel#checkProgress {{ color: {t.text_secondary}; font-size: 13px; }}
QPushButton#checkKind {{ background: transparent; color: {t.text_secondary}; border: 1px solid {c.card_line}; border-radius: 13px;
    min-height: 26px; max-height: 26px; padding: 0 11px; font-size: 13px; font-weight: 600; }}
QPushButton#checkKind:hover {{ color: {t.text}; border-color: {t.border_strong}; }}
QPushButton#checkKind:checked {{ background: {t.accent_soft}; color: {t.accent_text or t.text}; border-color: {t.accent}; }}
QFrame#checkRow {{ background: {c.card}; border: 1px solid {c.card_line}; border-radius: 10px; }}
QFrame#checkRow:hover {{ background: {blend_hex(c.card, t.text, 0.05)}; }}
QFrame#checkRow:focus {{ border-color: {t.focus}; }}
QFrame#checkRow QLabel {{ background: transparent; }}
QLabel#checkTime {{ color: {t.text_muted}; font-size: 12px; }}
QLabel#checkReason {{ color: {t.text}; font-size: 14px; font-weight: 700; }}
QLabel#checkWords {{ color: {t.text_secondary}; font-size: 13px; }}
"""


def _clock(ms):
    seconds = ms//1000
    hours, minutes = seconds//3600, seconds//60 % 60
    return f'{hours}:{minutes:02d}:{seconds % 60:02d}' if hours else f'{minutes:02d}:{seconds % 60:02d}'


def _label(name, wrap=True):
    label = QLabel()
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    if wrap:
        policy = label.sizePolicy()                     # keeps the height that follows the width
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        label.setSizePolicy(policy)
    return label


def _button(slot, role='tint'):
    button = QPushButton()
    button.setProperty('softRole', role)
    button.setProperty('softSize', 'sm')
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(slot)
    return button


class Row(QFrame):
    """One caption: how it looks, why it is here and what repairs it. A press goes to it."""
    chosen = Signal()

    def __init__(self, problem, repair):
        super().__init__()
        self.setObjectName('checkRow')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.problem = problem
        line = QHBoxLayout(self)
        line.setContentsMargins(8, 8, 8, 8)
        line.setSpacing(10)
        picture = QLabel()
        picture.setFixedSize(PICTURE)
        pixmap = QPixmap()
        pixmap.loadFromData(problem.picture)
        ratio = self.devicePixelRatioF()
        pixmap = pixmap.scaled(PICTURE*ratio, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(ratio)
        picture.setPixmap(pixmap)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        reason = _label('checkReason')
        reason.setText('\n'.join(tr(key) for key in problem.reasons))
        words.addWidget(reason)
        shown = problem.text.translate(dict.fromkeys(map(ord, problem.unknown), '□')).replace('\n', ' ')
        text = ElidedLabel(shown, mode=Qt.TextElideMode.ElideRight, minimum=20)
        text.setObjectName('checkWords')
        user_text(text)
        text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        words.addWidget(text)
        foot = QHBoxLayout()
        when = _label('checkTime', wrap=False)
        when.setText(_clock(problem.start))
        foot.addWidget(when)
        foot.addStretch(1)
        self.button = None
        if problem.fix:
            self.button = _button(repair)
            one = len(problem.fix.labels) == 1
            bind_text(self.button, problem.fix.labels[0] if one else '一起修好')
            if not one:
                self.button.setToolTip('\n'.join(tr(label) for label in problem.fix.labels))
            foot.addWidget(self.button)
        else:
            hint = _label('checkTime', wrap=False)
            bind_text(hint, '点这句，自己调一下')
            foot.addWidget(hint)
        words.addLayout(foot)
        line.addLayout(words, 1)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.chosen.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.chosen.emit()
        else:
            super().keyPressEvent(event)


class CaptionCheck(QWidget):
    arrived = Signal(int, str, object)

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.setObjectName('captionCheck')
        self.page = page
        self.worker = None
        self.number, self.stop = 0, Event()
        self.project = self.report = self.look = None
        self.repaired, self.kind, self.limit, self.rows = {}, '', PAGE, []
        self.arrived.connect(self._receive, Qt.ConnectionType.QueuedConnection)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 6, 0, 0)
        body.setSpacing(8)
        head = QHBoxLayout()
        self.button = _button(self.press)
        install_themed_icon(self.button, 'fa5s.stethoscope', 'accent')
        bind_text(self.button, '看一遍全片，找出看不清、放不下和显示不出来的字幕', property='toolTip')
        self.progress = _label('checkProgress', wrap=False)
        head.addWidget(self.button)
        head.addWidget(self.progress)
        head.addStretch(1)
        body.addLayout(head)
        self.summary = _label('checkSummary')
        body.addWidget(self.summary)
        self.kinds = {}
        chips = WrapLayout(spacing=6, fill=False)
        for kind, name in KINDS:
            chip = self.kinds[kind] = QPushButton()
            chip.setObjectName('checkKind')
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, kind=kind: self._pick(kind))
            chips.addWidget(chip)
        body.addLayout(chips)
        self.all = _button(lambda: self.repair(self._listed()))
        body.addWidget(self.all)
        self.list = QVBoxLayout()
        self.list.setSpacing(6)
        body.addLayout(self.list)
        self.more = _button(self._more, 'ghost')
        body.addWidget(self.more)
        self.note = _label('checkNote')
        body.addWidget(self.note)
        self.setStyleSheet(theme_qss())
        self._idle()
        self._draw()
        self._follow = QTimer(self, singleShot=True, interval=0)
        self._follow.timeout.connect(self._sync)
        page.undo_stack.indexChanged.connect(lambda _index: self._follow.start() if self.report else None)
        live = self._live = [self.stop, None]           # the worker outlives the widget; it must not keep it
        self.destroyed.connect(lambda *_: (live[0].set(), live[1] and live[1].close()))

    # ---------------------------------------------------------------- one check
    def press(self):
        if self.running():
            self.stop.set()
        else:
            self.start()

    def running(self):
        return not self.progress.isHidden()

    def _idle(self, again=False):
        self.progress.hide()
        bind_text(self.button, '再检查一次' if again else '字幕体检')

    def _say(self, words, **values):
        bind_text(self.note, words, **values)
        self.note.show()

    def _look(self):
        """What every caption is drawn by besides its own fields."""
        project = self.project
        return [asdict(style) for style in project.styles], deepcopy(project.studio_state.get('bilingual'))

    def start(self):
        from ..projects.project_snapshot import pin_edit
        self.page._commit_style_now()                    # a number still being typed belongs to the check
        self._clear()
        self.project = project = self.page.project
        if project is None or not project.cues:
            self._say('还没有字幕。')
            return
        try:
            unpack = pin_edit(project)
        except (OSError, ValueError, RuntimeError, TypeError):
            self._say('有修改正在写入，请过一会儿再检查。')
            return
        self.look = self._look()
        number, stop, signal = self.number, self.stop, self.arrived
        if self.worker is None:
            self.worker = self._live[1] = LatestWork('caption-check')
        told = [0.]

        def progress(done, total, found):
            if time.monotonic() - told[0] > .1 or done == total:
                told[0] = time.monotonic()
                signal.emit(number, 'progress', (done, total, found))

        def work():
            try:
                signal.emit(number, 'done', engine.check(unpack(), cancelled=stop.is_set, progress=progress))
            except RuntimeError as error:                # the panel is gone, or the engine says why
                try:
                    signal.emit(number, 'failed', str(error))
                except RuntimeError:
                    pass
            except Exception as error:
                signal.emit(number, 'failed', str(error) or type(error).__name__)

        bind_text(self.button, '停止')
        bind_text(self.progress, '正在准备…')
        self.progress.show()
        self.worker.submit(work)

    def _clear(self):
        self.stop.set()
        self.number += 1
        self.stop = self._live[0] = Event()
        self.report = self.project = self.look = None
        self.repaired, self.kind, self.limit = {}, '', PAGE
        self._draw()

    def retire_project(self):
        """The project is closed or another one opens."""
        self._clear()
        self._idle()

    def _receive(self, number, kind, data):
        if number != self.number:
            return
        if kind == 'progress':
            bind_text(self.progress, '{done} / {total}，找到 {found} 句' if data[2] else '{done} / {total}',
                      done=data[0], total=data[1], found=data[2])
            return
        self._idle(again=True)
        if kind == 'failed':
            self._say('没有检查完：{error}', error=data)
            return
        self.report = data
        self._sync()
        if not self.button.visibleRegion().isEmpty():    # still here, not at work further up the page
            self._show_result()

    def _show_result(self):
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None:
            return
        bar = area.verticalScrollBar()

        def reach(*_):
            bar.setValue(self.mapTo(area.widget(), QPoint()).y() - 8)

        link = bar.rangeChanged.connect(reach)           # the rows get their height a little later
        QTimer.singleShot(400, self, lambda: bar.disconnect(link))

    # ---------------------------------------------------------------- what is still wrong
    def _sync(self):
        """After any edit: a repaired caption leaves the list, and comes back when the repair is undone."""
        if self.report is None:
            return
        if self.page.project is not self.project:
            self.retire_project()
            return
        if self._look() != self.look:
            self._clear()
            self._idle(again=True)
            self._say('样式改过了，请再检查一次。')
            return
        now = engine.as_they_are(self.project, self.report.problems)
        states = {key: state for key, (_, state) in now.items()}
        self.open = [p for p in self.report.problems if states.get(p.id) == p.before]
        self.mended = sum(p.id in self.repaired and states.get(p.id) == self.repaired[p.id] for p in self.report.problems)
        if self.kind and not any(self.kind in p.kinds for p in self.open):
            self.kind = ''
        self._draw()

    def _listed(self):
        return [p for p in self.open if not self.kind or self.kind in p.kinds]

    def _pick(self, kind):
        self.kind, self.limit = '' if self.kind == kind else kind, PAGE
        self._draw()

    def _more(self):
        self.limit += PAGE
        self._draw()

    def _draw(self):
        report = self.report
        listed = self._listed() if report else []
        shown = listed[:self.limit]
        if [r.problem for r in self.rows] != shown:
            for row in self.rows:
                self.list.removeWidget(row)
                row.hide()
                row.deleteLater()
            self.rows = []
            for problem in shown:
                row = Row(problem, lambda _checked=False, problem=problem: self.repair([problem]))
                row.chosen.connect(lambda problem=problem: self.go(problem))
                self.list.addWidget(row)
                self.rows.append(row)
        for kind, name in KINDS:
            count = sum(kind in p.kinds for p in self.open) if report else 0
            bind_text(self.kinds[kind], name, count=count)
            self.kinds[kind].setVisible(bool(count))
            self.kinds[kind].setChecked(self.kind == kind)
        ready = sum(bool(p.fix) for p in listed)
        self.all.setVisible(ready > 1)
        bind_text(self.all, '这 {count} 句一起修好' if self.kind else '{count} 句全部修好', count=ready)
        self.more.setVisible(len(listed) > len(shown))
        bind_text(self.more, '再看 {count} 句', count=min(PAGE, len(listed) - len(shown)))
        self.summary.setVisible(report is not None)
        if report is None:
            self.note.setText('')
        else:
            self._words(report)
        self.note.setVisible(bool(self.note.text()))

    def _words(self, report):
        whole = report.checked == report.total
        if self.open:
            bind_text(self.summary, '{total} 句，{count} 句要看' if whole else '查了 {done} / {total} 句，{count} 句要看',
                      total=report.total, done=report.checked, count=len(self.open))
        elif self.mended:
            bind_text(self.summary, '{count} 句都修好了', count=self.mended)
        elif report.problems:
            bind_text(self.summary, '没有要看的了')
        else:
            bind_text(self.summary, '{total} 句都没有问题' if whole else '查了 {done} / {total} 句，没有问题',
                      total=report.total, done=report.checked)
        notes = []
        if later := len(report.problems) - len(self.open) - self.mended:
            notes.append(tr('有 {count} 句后来又改过，再检查一次才知道。', count=later))
        if report.unseen:
            notes.append(tr('有 {count} 句拿不到画面，没有检查看不看得清。', count=report.unseen))
        self.note.setText('\n'.join(notes))

    # ---------------------------------------------------------------- the repair
    def repair(self, problems):
        if self.report is None or self.page.project is not self.project:
            return
        done, locked = engine.apply(self.page, problems, tr('字幕体检修正'))
        self.repaired.update(done)
        self._sync()
        if locked:
            self._say('有 {count} 句锁定了，没有改。', count=locked)

    def go(self, problem):
        if self.page.project is not self.project:
            return
        cue = getattr(self.page.timeline, '_timeline_cue_by_id', {}).get(problem.id)
        start, end = (cue.start_ms, cue.end_ms) if cue is not None else (problem.start, problem.end)
        self.page.select_cue(problem.id)
        self.page._seek((start + end)/2000)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and not getattr(self, '_theming', False):
            self._theming = True
            try:
                self.setStyleSheet(theme_qss())
            finally:
                self._theming = False
