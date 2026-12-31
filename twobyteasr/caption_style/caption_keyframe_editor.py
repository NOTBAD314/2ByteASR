"""Cue-local key lanes for the caption inspector."""
from copy import deepcopy

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ..studio.video_property_keys import PropertyKeys
from .caption_keyframes import FIELDS, layer, put, shown, write
from ..timeline.video_keyframes import sample

NAMES = ('位置 X', '位置 Y', '缩放 X', '缩放 Y', '旋转', '不透明度')


class CaptionKeys(PropertyKeys):
    def __init__(self, editor, keys, title):
        self.editor = editor
        self.clock_owner = editor
        super().__init__(editor.panel.page, keys, title)

    def refresh(self, force=False, *, target=None):
        cue, lang, stamp = target or self.editor.target()
        curves = layer(cue, lang).get('keyframes', {}) if cue else {}
        times = sorted({p[0] for key in self.keys for p in curves.get(key, ())})
        multiple = bool(cue and len(self.editor.panel._scope_snapshot.cue_ids) > 1)
        state = (multiple, stamp is not None, bool(times), stamp in times,
                 bool(times and (stamp is None or times[0] < stamp)),
                 bool(times and (stamp is None or times[-1] > stamp)))
        if not force and self._state == state:
            return
        self._state = state
        self.diamond.setProperty('keyed', bool(times))
        self.diamond.setProperty('on', stamp in times)
        self.diamond.style().unpolish(self.diamond)
        self.diamond.style().polish(self.diamond)
        tip = ('删除' if stamp in times else '添加') + '当前字幕的' + self.title + '关键帧'
        if multiple:
            tip += '（编辑范围将切换为当前字幕）'
        self.diamond.setToolTip(tip)
        self.diamond.setEnabled(stamp is not None)
        self.diamond.setText('◆' if stamp in times else '◇')
        self.diamond.setAccessibleName(self.title + '关键帧')
        self.prev.setEnabled(bool(times) and (stamp is None or times[0] < stamp))
        self.next.setEnabled(bool(times) and (stamp is None or times[-1] > stamp))

    def jump(self, direction):
        cue, lang, stamp = self.editor.target()
        if not cue:
            return
        curves = layer(cue, lang).get('keyframes', {})
        times = sorted({p[0] for key in self.keys for p in curves.get(key, ())}, reverse=direction < 0)
        dest = next((ms for ms in times if stamp is None or (ms-stamp)*direction > 0), None)
        if dest is not None:
            self.editor.seek(dest)

    def toggle(self):
        cue, lang, stamp = self.editor.target()
        if stamp is None:
            return
        curves = deepcopy(layer(cue, lang).get('keyframes', {}))
        remove = any(p[0] == stamp for k in self.keys for p in curves.get(k, ()))
        if remove:
            for key in self.keys:
                curves[key] = [p for p in curves.get(key, ()) if p[0] != stamp]
        else:
            from .caption_layer_transform import resolved_values
            values = shown(cue, lang, resolved_values(self.page.project, cue, lang), cue.start_ms + stamp)
            if values is None:
                return
            for key in self.keys:
                put(curves, key, stamp, values[key])
        self.editor.commit(curves)


class CaptionKeyframeEditor(QWidget):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.selection = set()
        self.clipboard = []
        self.identity = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.strip = CaptionStrip(self)
        layout.addWidget(self.strip)
        # 2026-12-06: the key tracks of the 视频 page's list (caption_motion_list) replace this strip;
        # the easing row below opens only for a key picked there.
        self.strip.hide()
        self.actions = QWidget()
        row = QHBoxLayout(self.actions)
        row.setContentsMargins(0, 0, 0, 0)
        self.ease = QComboBox()
        for name, value in [('线性','linear'), ('缓入','ease-in'), ('缓出','ease-out'),
                            ('缓入缓出','ease-in-out'), ('定格','hold'), ('贝塞尔','bezier:0.25,0.1,0.25,1')]:
            self.ease.addItem(name, value)
        self.ease.activated.connect(lambda _: self.change('ease'))
        from ..design.soft_widgets import flexible_combo
        flexible_combo(self.ease).setMaximumWidth(180)      # in the narrowest panel 复制 lay over it
        row.addWidget(self.ease, 1)
        for title, action in [('复制','copy'), ('粘贴','paste'), ('删除','delete')]:
            button = QPushButton(title)
            button.setObjectName('studioButton')
            button.setProperty('softRole', 'ghost')
            button.setProperty('softSize', 'sm')
            button.clicked.connect(lambda _, op=action: self.change(op))
            row.addWidget(button)
        row.addStretch()
        layout.addWidget(self.actions)
        self.opened = True
        self.set_open(False)
        self.clock = QTimer(self, interval=90)
        self.clock.timeout.connect(self.refresh)

    def set_open(self, opened):
        """The easing / copy / paste / delete row shows only while a key is picked."""
        opened = bool(opened)
        if opened != self.opened:
            self.opened = opened
            self.actions.setVisible(opened)
        cue, lang, _ = self.target() if opened else (None, None, None)
        if opened and cue is not None:
            curves = layer(cue, lang).get('keyframes', {})
            ease = next((point[2] for key, ms in self.selection for point in curves.get(key, ()) if point[0] == ms), None)
            index = self.ease.findData(ease) if ease else -1
            if index >= 0:
                self.ease.setCurrentIndex(index)

    def target(self):
        page = self.panel.page
        scope = getattr(self.panel, '_scope_snapshot', None)
        lang = self.panel.language.currentData()
        if not scope or page.selected_cue_id not in scope.cue_ids or lang not in ('original', 'translation'):
            return None, lang, None
        cue = getattr(page, '_cue_lookup', {}).get(page.selected_cue_id)
        if cue is None or cue.speaker_id in getattr(page.timeline, 'locked_speakers', ()):
            return None, lang, None
        stamp = int(page.timeline.playhead_ms) - cue.start_ms
        return cue, lang, stamp if 0 <= stamp <= cue.end_ms - cue.start_ms else None

    def seek(self, stamp):
        cue, _, _ = self.target()
        if cue:
            ms = cue.start_ms + stamp
            self.panel.page._seek(ms/1000, cut_jump=True)
            self.panel.page.timeline.set_playhead(ms)
            self.refresh()

    def commit(self, curves):
        cue, lang, _ = self.target()
        if cue:
            scope = self.panel.page.style_scope
            if len(self.panel._scope_snapshot.cue_ids) > 1:
                scope.setCurrentIndex(scope.findData('current'))
            write(self.panel.page, cue, lang, {k:v for k,v in curves.items() if v})
            self.panel.refresh()
        self.refresh()

    def refresh(self):
        target = self.target()
        cue, lang, stamp = target
        identity = (id(self.panel.page.project), cue.id if cue else None, lang)
        if identity != self.identity:
            self.identity = identity
            self.selection.clear()
            self.strip.press = None
        row = layer(cue, lang) if cue else {}
        # The immutable cue view may yield a fresh editable dict on every
        # read. Only actual curve changes should wake the four tracks.
        curves = row.get('keyframes')
        view_state = identity, curves, stamp, (cue.end_ms-cue.start_ms if cue else 0)
        previous = getattr(self, '_view_state', None)
        if view_state == previous:
            return
        snapshot = previous[1] if previous and previous[1] == curves else deepcopy(curves)
        self._view_state = identity, snapshot, stamp, view_state[3]
        for buttons in self.panel.key_buttons.values():
            buttons.refresh(target=target)
        if cue and stamp is not None and not self.panel.gesture:
            self.panel.show_keyed_values(row, stamp)
        self.strip.update()
        listing = getattr(self.panel, 'motion_list', None)
        if listing is not None:
            listing.refresh(target=target)

    def showEvent(self, event):
        super().showEvent(event)
        self.clock.start()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def change(self, action, delta=0):
        cue, lang, stamp = self.target()
        if not cue:
            return
        curves = deepcopy(layer(cue, lang).get('keyframes', {}))
        picked = [(key, *p) for key in FIELDS for p in curves.get(key, ()) if (key,p[0]) in self.selection]
        if action == 'copy':
            self.clipboard = picked
            return
        if action == 'paste':
            if stamp is None or not self.clipboard:
                return
            picked = self.clipboard
            delta = stamp - min(p[1] for p in picked)
        elif not picked:
            return
        if action in ('move', 'paste'):
            if any(not 0 <= ms + delta <= cue.end_ms-cue.start_ms for _, ms, *_ in picked):
                return
            if action == 'move' and any((key, p[0]) not in self.selection and p[0] == ms + delta
                        for key, ms, *_ in picked for p in curves[key]):
                return
        if action in ('move', 'delete'):
            for key in curves:
                curves[key] = [p for p in curves[key] if (key,p[0]) not in self.selection]
        if action != 'delete':
            for key, ms, value, ease in picked:
                put(curves, key, ms+delta, value, self.ease.currentData() if action == 'ease' else ease)
        self.selection = {(key, ms+delta) for key, ms, *_ in picked} if action != 'delete' else set()
        self.commit(curves)


class CaptionStrip(QWidget):
    left = 60
    row = 29
    ruler = 18

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setMinimumHeight(self.ruler + self.row * len(FIELDS))
        self.setFocusPolicy(Qt.StrongFocus)
        self.press = self.cursor_pt = self.hit = None
        self.setToolTip('点击跳转，拖动菱形改时间，拖动空白处框选。')

    def geometry_data(self):
        cue, lang, stamp = self.editor.target()
        duration = max(1, cue.end_ms-cue.start_ms) if cue else 1
        curves = layer(cue, lang).get('keyframes', {}) if cue else {}
        return curves, duration, stamp

    def x(self, ms, duration):
        return self.left + ms / duration * max(1, self.width()-self.left-8)

    def ms(self, x, duration):
        return max(0,min(duration,round((x-self.left)*duration/max(1,self.width()-self.left-8))))

    def points(self, curves, duration):
        for index, key in enumerate(FIELDS):
            points = curves.get(key, ())
            if points:
                limits = self.limits(points)
                for ms, value, _ in points:
                    yield (key, ms), QPointF(self.x(ms, duration), self.y(index, limits, value))

    @staticmethod
    def limits(points):
        return min(p[1] for p in points), max(p[1] for p in points)

    def y(self, index, limits, value):
        low, high = limits
        return self.ruler + self.row*(index+.5) - (0 if high == low else ((value-low)/(high-low)-.5)*15)

    def paintEvent(self, event):
        curves, duration, stamp = self.geometry_data()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
        painter.setPen(QColor(theme.text_secondary))
        for fraction in (0., .5, 1.):
            ms = round(duration*fraction)
            label = f'{ms/1000:.2f}s'
            left = self.x(ms,duration) - painter.fontMetrics().horizontalAdvance(label)*fraction
            painter.drawText(round(left), self.ruler-4, label)
        for index, key in enumerate(FIELDS):
            painter.setPen(QColor(theme.text_secondary))
            painter.drawText(2, self.ruler+self.row*index+18, NAMES[index])
            points = curves.get(key)
            if points:
                limits = self.limits(points)
                path = QPainterPath()
                for i in range(81):
                    ms = duration*i/80
                    pt = QPointF(self.x(ms,duration), self.y(index,limits,sample(points,ms,0)))
                    if i == 0:
                        path.moveTo(pt)
                    else:
                        path.lineTo(pt)
                painter.setPen(QColor(theme.accent))
                painter.drawPath(path)
        if stamp is not None:
            painter.setPen(QColor(theme.accent))
            painter.drawLine(round(self.x(stamp,duration)),0,round(self.x(stamp,duration)),self.height())
        for token, pt in self.points(curves, duration):
            if self.press is not None and self.hit and token in self.editor.selection:
                pt += QPointF(self.cursor_pt.x()-self.press.x(), 0)
            color = QColor(theme.warning if token in self.editor.selection else theme.text)
            painter.setBrush(color)
            painter.setPen(color)
            painter.drawPolygon(QPolygonF([pt+QPointF(x,y) for x,y in ((0,-5),(5,0),(0,5),(-5,0))]))
        if self.press is not None and not self.hit:
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(self.press,self.cursor_pt).normalized())
        painter.end()

    def mousePressEvent(self, event):
        curves, duration, _ = self.geometry_data()
        cue, lang, _ = self.editor.target()
        self.drag_target = (id(cue), lang)
        self.press = self.cursor_pt = event.position()
        self.hit = next((token for token,pt in self.points(curves,duration)
                         if (self.press-pt).manhattanLength() < 11), None)
        if self.hit and self.hit not in self.editor.selection:
            if not event.modifiers() & Qt.ControlModifier:
                self.editor.selection.clear()
            self.editor.selection.add(self.hit)
        self.update()

    def mouseMoveEvent(self, event):
        self.cursor_pt = event.position()
        self.update()

    def mouseReleaseEvent(self, event):
        if self.press is None:
            return
        curves, duration, _ = self.geometry_data()
        start, end, hit = self.press, event.position(), self.hit
        self.press = self.hit = None
        cue, lang, _ = self.editor.target()
        if (id(cue), lang) != self.drag_target:
            self.update()
            return
        if (end-start).manhattanLength() <= 4:
            self.editor.seek(hit[1] if hit else self.ms(end.x(),duration))
        elif hit:
            self.editor.change('move', self.ms(end.x(),duration)-self.ms(start.x(),duration))
        else:
            area = QRectF(start,end).normalized()
            self.editor.selection = {token for token,pt in self.points(curves,duration) if area.contains(pt)}
        self.update()

    def keyPressEvent(self, event):
        from PySide6.QtGui import QKeySequence
        for shortcut, action in ((QKeySequence.Copy,'copy'),(QKeySequence.Paste,'paste'),(QKeySequence.Delete,'delete')):
            if event.matches(shortcut):
                self.editor.change(action)
                return
        super().keyPressEvent(event)
