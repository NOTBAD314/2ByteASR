"""What a character acts out, as blocks under her clip in the timeline, and when she speaks.

``timeline_puppet_rows`` puts these rows (``strips``) before those of the parts when a clip with bones or parameters is
open: 「表演」, a block for each act (``puppet/acts.py``) with her face at its left, and 「说话」, one block, while the
record has a ``speech``. A ``Strip`` stands where the rows have a ``rig.Part``; ``ActRows`` paints it and says what the
pointer does on it, the rest (which rows there are, where, and what Delete means) is ``PuppetRows``'.

A block is drawn from the act's start to its end, the moments before and after in which she gets there and goes back as
faint slopes beside it. Its ends are dragged to make it longer, its middle to move it (``_Pull``, which is
``PuppetRows.drag`` meanwhile); ``acts.timed`` holds it between its neighbours and the clip's ends. Times are the clip's
source ms, as the acts have them.

A click beside the blocks chooses nothing that Delete could take: the clip would be next.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from ..design.studio_theme import _active_theme
from ..design.themed_icons import paint_cached_icon
from ..design.timeline_theme import mix
from ..design.typography import weighted_font
from ..i18n import tr
from ..timeline.clip_time_mapper import clip_timing_from, source_to_project
from . import puppet_session

EDGE = 8.                   # px of a block's end that are the end, of a wide block
BESIDE = 4.                 # px outside a block that still are its end
SNAP = 8.                   # px from which the playhead and the neighbours draw an end
FACE = 46.                  # px of a block her face takes
ROUND = 6.                  # a block's corners
PAD = 2.                    # px a block is lower than its row, above and below
MENU_FACE = 26              # px, in a menu
SLOPE = 12                  # pieces a slope is drawn with
WAVE = 3.                   # px between the points of the mouth's line, at least


@dataclass(frozen=True)
class Strip:
    """A row that is no part's."""
    id: str
    words: str
    icon: str
    high: int
    kind = 'strip'
    key_times = ()
    baked = off = False

    @property
    def name(self) -> str:
        return tr(self.words)


ACTS = Strip('row:acts', '表演', 'fa5s.film', 34)
SPEECH = Strip('row:speech', '说话', 'fa5s.comment', 20)


def strips(record) -> list:
    """The rows a character's clip has before those of its parts."""
    from ..puppet import acts
    rows = [ACTS] if acts.listed(record) else []
    if isinstance(record.get('speech'), Mapping):
        rows.append(SPEECH)
    return rows


@dataclass
class _Pull:
    """A block under the hand."""
    track_id: str
    clip_id: str
    act_id: str
    way: str                # 'start', 'end' or 'move'
    stood: tuple            # its start and end
    at: tuple               # where they are now
    origin: QPointF
    grip: float             # px the pointer is right of the end that is dragged, or of the start
    moved: bool = False
    stuck: bool = False     # the track is locked: said once, and nothing moves
    part_id = ACTS.id


def _clear(colour, share) -> QColor:
    glass = QColor(colour)
    glass.setAlphaF(share)
    return glass


class ActRows(QObject):
    """The two rows of every open character."""

    def __init__(self, rows):
        super().__init__(rows)
        self.rows, self.timeline, self.page = rows, rows.timeline, rows.page
        self._pictures = None
        self._missing = {}                  # faces a block was drawn without: what ``PuppetPictures.face`` was asked

    @property
    def session(self):
        return puppet_session.of(self.page)

    # ---------------------------------------------------------------- her face
    def face(self, known, act, height):
        """``PuppetPictures.face`` for an act of an open clip, whether that is the chosen one or not."""
        if self._pictures is None:
            from . import puppet_pictures
            self._pictures = puppet_pictures.of(self.page)
            self._pictures.drawn.connect(self._drawn)
        asked = (act.get('expression'), height, act.get('values')), (known.document, known.record)
        found = self._pictures.face(*asked[0], whose=asked[1])
        if found is None:
            self._missing[known.record['doc'], act['id'], height] = asked
        return found

    def _drawn(self):
        """A picture came; only one that a block waits for is a reason to draw the row again."""
        missing = list(self._missing.values())
        if any(self._pictures.face(*asked, whose=whose) is not None for asked, whose in missing):
            self._missing.clear()
            self.rows.touch(ACTS.id)

    # ---------------------------------------------------------------- where things are
    def x(self, clip, ms) -> float:
        """Where a moment of the source stands; one the clip does not show, at the clip's end that is nearer."""
        at = source_to_project(clip, min(max(round(ms), clip.source_in_ms), clip.source_out_ms))
        return self.timeline._time_to_x(clip.timeline_out_ms if at is None else at)

    def shown(self, clip, known) -> list:
        """The acts the clip shows some of, the one under the hand where the hand has it."""
        from ..puppet import acts
        pull, record = self.rows.drag, known.record
        if isinstance(pull, _Pull) and pull.clip_id == clip.id and pull.at != pull.stood:
            record = acts.timed(record, pull.act_id, *pull.at, clip.source_in_ms, clip.source_out_ms)
        return [act for act in acts.listed(record) if act['start_ms'] < clip.source_out_ms and act['end_ms'] > clip.source_in_ms]

    def block(self, clip, act, rect) -> QRectF:
        left, right = self.x(clip, act['start_ms']), self.x(clip, act['end_ms'])
        return QRectF(left, rect.top() + PAD, max(2., right - left), rect.height() - 2 * PAD)

    def at(self, clip, known, rect, x):
        """(the act under ``x``, 'start', 'end' or 'move'), or None."""
        near = None
        for act in self.shown(clip, known):
            box = self.block(clip, act, rect)
            left, right, edge = box.left(), box.right(), min(EDGE, box.width() / 3)
            if left <= x < right:
                return act, 'start' if x - left < edge else 'end' if right - x <= edge else 'move'
            beside = left - x if x < left else x - right
            if beside <= BESIDE and (near is None or beside < near[0]):
                near = beside, act, 'start' if x < left else 'end'
        return None if near is None else near[1:]

    @staticmethod
    def spoken(clip, known):
        """(from, to) of what she says in the clip, in source ms."""
        speech = known.record.get('speech')
        span = speech.get('span') if isinstance(speech, Mapping) else None
        if not (isinstance(span, (list, tuple)) and len(span) == 2 and all(isinstance(ms, (int, float)) for ms in span)):
            span = clip.source_in_ms, clip.source_out_ms
        start, end = max(span[0], clip.source_in_ms), min(span[1], clip.source_out_ms)
        return (start, end) if end > start else None

    def _speaking(self, clip, known, x) -> bool:
        span = self.spoken(clip, known)
        return span is not None and self.x(clip, span[0]) <= x < self.x(clip, span[1])

    def name(self, document, act) -> str:
        from ..puppet import acts
        return acts.title(document, act) or tr('姿势')

    def says(self, known) -> str:
        """Whose subtitles she speaks, with the name the card has for them."""
        speaker = known.record['speech'].get('speaker')
        if not isinstance(speaker, str) or not speaker:
            return tr('跟着所有人说话')
        return tr('跟着 {name} 说话', name=next((one.name or one.id for one in self.timeline.project.speakers if one.id == speaker), speaker))

    # ---------------------------------------------------------------- the pointer
    def press(self, hit, event):
        """A button went down on one of the rows."""
        rows, timeline, session = self.rows, self.timeline, self.session
        track, clip, known, strip, rect = hit
        x, left = event.position().x(), event.button() == Qt.MouseButton.LeftButton
        on_lane = x >= timeline.TRACK_HEADER_WIDTH
        found = self.at(clip, known, rect, x) if on_lane and strip is ACTS else None
        rows.let_go()
        rows._choose(track, clip)
        if found is None:
            self._nothing(clip)
            if strip is SPEECH and on_lane and self._speaking(clip, known, x):
                session.select_place('mouth')
            elif left and on_lane and event.type() == QEvent.Type.MouseButtonDblClick and self._moment(clip, known, x) is not None:
                timeline.seek_requested.emit(timeline._bounded_time_ms(timeline._x_to_time(x)) / 1000.)
            return
        act, way = found
        session.select_act(act['id'])
        if left:
            stood = act['start_ms'], act['end_ms']
            rate = clip_timing_from(clip).rate
            held = (timeline._time_to_x(clip.timeline_in_ms + (stood[0] - clip.source_in_ms) / rate) if way == 'move'
                    else self.x(clip, stood[way == 'end']))     # an end the clip cuts off is taken where it is seen
            rows.drag = _Pull(track.id, clip.id, act['id'], way, stood, stood, QPointF(event.position()), x - held)
            timeline.interaction_changed.emit(True)

    def _nothing(self, clip):
        """Beside the blocks: neither an act nor a part is chosen, and Delete does not go on to the clip."""
        self.rows._other()
        self.session.refresh()
        self.rows.look()
        self.rows._spend(clip.id)

    def _moment(self, clip, known, x):
        """The source ms of the puppet's frame under ``x``; None beside the clip."""
        from ..puppet import rig
        at = self.timeline._x_to_time(x)
        if not clip.timeline_in_ms <= at < clip.timeline_out_ms:
            return None
        timing = clip_timing_from(clip)
        ms = rig.frame_time(known.record, timing.source_in_ms + (at - timing.timeline_in_ms) * timing.rate)
        return min(max(ms, timing.source_in_ms), max(timing.source_in_ms, timing.source_out_ms - 1))

    def hover(self, hit, x) -> tuple:
        """(the pointer's shape, the words beside it)."""
        _track, clip, known, strip, rect = hit
        shape = Qt.CursorShape.ArrowCursor
        if strip is SPEECH:
            if not self._speaking(clip, known, x):
                return shape, ''
            return Qt.CursorShape.PointingHandCursor, tr('点右键可以再生成一次，或者不跟着说话')
        found = self.at(clip, known, rect, x)
        if found is None:
            return shape, '' if self._moment(clip, known, x) is None else tr('点右键放一张脸 · 双击把播放头移到这里')
        shape = Qt.CursorShape.OpenHandCursor if found[1] == 'move' else Qt.CursorShape.SizeHorCursor
        return shape, tr('拖中间挪动 · 拖两头改长短 · Delete 删掉 · 点右键换一张脸')

    # ---------------------------------------------------------------- dragging
    def holds(self, pull, found) -> bool:
        """Whether the act under the hand is still there as it was when the hand took it."""
        from ..puppet import acts
        act = None if found is None else acts.act_of(found[2].record, pull.act_id)
        return act is not None and (act['start_ms'], act['end_ms']) == pull.stood

    def pull(self, pull, found, x, free) -> bool:
        """The hand is at ``x``: whether the block has moved. ``free``: snapping is off now."""
        at = self._place(found[1], found[2], pull, x - pull.grip, free)
        self.timeline.setCursor(Qt.CursorShape.ClosedHandCursor if pull.way == 'move' else Qt.CursorShape.SizeHorCursor)
        changed, pull.at = at != pull.at, at
        return changed

    def _place(self, clip, known, pull, x, free) -> tuple:
        """(start, end) with the dragged end, or the start of a moved block, at ``x``."""
        from ..puppet import acts, rig
        timeline, timing = self.timeline, clip_timing_from(clip)
        first, last = timing.source_in_ms, timing.source_out_ms
        step = timeline.visible_duration_ms / max(1, timeline._content_right() - timeline.TRACK_HEADER_WIDTH) * timing.rate
        wanted = first + (timeline.visible_start_ms - timing.timeline_in_ms) * timing.rate + (x - timeline.TRACK_HEADER_WIDTH) * step
        length = pull.stood[1] - pull.stood[0]
        ends = (0, length) if pull.way == 'move' else (0,)
        near = []
        if timeline.snap_enabled and not free:
            marks = [edge for act in acts.listed(known.record) if act['id'] != pull.act_id for edge in (act['start_ms'], act['end_ms'])]
            if timing.active_at(timeline.playhead_ms):
                marks.append(rig.frame_time(known.record, first + (timeline.playhead_ms - timing.timeline_in_ms) * timing.rate))
            near = [(abs(mark - wanted - end), mark - end) for mark in (*marks, first, last) for end in ends
                    if abs(mark - wanted - end) <= SNAP * step]
        wanted = min(near)[1] if near else rig.frame_time(known.record, max(0, wanted))
        start, end = {'start': (wanted, pull.stood[1]), 'end': (pull.stood[0], wanted),
                      'move': (wanted, wanted + length)}[pull.way]
        act = acts.act_of(acts.timed(known.record, pull.act_id, start, end, first, last), pull.act_id)
        return act['start_ms'], act['end_ms']

    def preview(self, pull):
        """She is shown as she would be with the block where the hand has it."""
        from ..puppet import acts
        session, clip = self.session, self.session.clip()
        if clip is None or clip.id != pull.clip_id or session.document() is None:
            return
        if pull.at == pull.stood:
            session.drop_preview()
        else:
            session.preview(acts.timed(session.record(), pull.act_id, *pull.at, clip.source_in_ms, clip.source_out_ms))

    def dropped(self, pull, clip, known):
        """The hand let go of the block on its own clip."""
        from ..puppet import acts
        session = self.session
        if not pull.moved:
            self._go_to(clip, known, pull.stood)
        elif pull.stuck or pull.at == pull.stood:
            session.drop_preview()
        else:
            name = self.name(known.document, acts.act_of(known.record, pull.act_id))
            session.edit(tr('挪动「{name}」' if pull.way == 'move' else '改「{name}」的长短', name=name),
                         lambda document, record: (document, acts.timed(record, pull.act_id, *pull.at,
                                                                        clip.source_in_ms, clip.source_out_ms)))
        self.rows.touch(ACTS.id)

    def _go_to(self, clip, known, act):
        """The playhead goes to the first frame the clip has of the act, unless it is inside."""
        from ..puppet import rig
        start, end = act
        playhead = self.timeline.playhead_ms
        if clip.timeline_in_ms <= playhead < clip.timeline_out_ms and start <= self.session.source_ms() < end:
            return
        ms, fps = max(start, clip.source_in_ms), known.data[2]
        at = rig.frame_time(known.record, ms)
        self.rows._seek(clip, at if at >= ms else min(rig.frame_time(known.record, ms + 1000 / fps), clip.source_out_ms - 1))

    # ---------------------------------------------------------------- the menus
    def _clear_acts(self, clip_id):
        from ..puppet import acts
        session = self.session
        if session.clip() is not None and session.clip().id == clip_id and session.editable():
            session.edit(tr('清空表演'), lambda doc, record: (doc, {k: v for k, v in record.items() if k != acts.KEY}))
            session.refresh()

    def menu(self, hit, event) -> bool:
        """The right button on one of the rows; False: the clip's own menu."""
        track, clip, known, strip, rect = hit
        x = float(event.pos().x())
        if x < self.timeline.TRACK_HEADER_WIDTH:
            if strip is not ACTS:
                return False
            from ..design.studio_theme import create_studio_menu
            self.rows._choose(track, clip)
            menu = create_studio_menu(self.page)
            menu.addAction(tr('清空表演'), lambda: self._clear_acts(clip.id)).setEnabled(self.session.editable())
            menu.exec(event.globalPos())
            menu.deleteLater()
            return True
        found = self.at(clip, known, rect, x) if strip is ACTS else None
        ms = self._moment(clip, known, x)
        if strip is SPEECH and not self._speaking(clip, known, x) or strip is ACTS and found is None and (
                ms is None or not known.document.get('expressions')):
            return False
        from ..design.studio_theme import create_studio_menu
        self.rows._choose(track, clip)
        menu, stop = create_studio_menu(self.page), None
        if strip is SPEECH:
            self._speech_menu(menu)
        elif found is None:
            stop = self._faces(menu, known, None, lambda expression: self._put(clip, ms, expression))
        else:
            self.session.select_act(found[0]['id'])
            stop = self._act_menu(menu, clip, known, found[0])
        menu.exec(event.globalPos())
        if stop is not None:
            stop()
        menu.deleteLater()
        return True

    def _act_menu(self, menu, clip, known, act):
        editable, stop = self.session.editable(), None
        if any(item['id'] != act.get('expression') for item in known.document.get('expressions') or ()):
            faces = menu.addMenu(tr('换成…'))
            faces.setEnabled(editable)
            stop = self._faces(faces, known, act.get('expression'), lambda expression: self._changed(clip, act, expression))
        menu.addAction(tr('在播放头再放一次'), lambda: self._again(clip, act)).setEnabled(editable)
        menu.addSeparator()
        menu.addAction(tr('删掉'), lambda: self.rows._remove_act(act['id'])).setEnabled(editable)
        return stop

    def _faces(self, menu, known, has, take):
        """Her faces but the one she ``has`` in a menu, with their pictures; one that is not drawn yet comes while the menu
        is open. What ends the waiting for them comes back."""
        from . import puppet_pictures
        pictures, editable = puppet_pictures.of(self.page), self.session.editable()
        ratio = max(1., self.timeline.devicePixelRatioF())
        waiting = {}

        def fill():
            for action, expression in list(waiting.items()):
                face = pictures.face(expression, round(2 * MENU_FACE * ratio), whose=(known.document, known.record))
                if face is not None:
                    action.setIcon(QIcon(QPixmap.fromImage(face)))
                    del waiting[action]
        menu.setStyleSheet(f'{menu.styleSheet()}\nQMenu {{ icon-size: {MENU_FACE}px; }}')
        for item in known.document.get('expressions') or ():
            if item['id'] == has:
                continue
            action = menu.addAction(str(item.get('name') or item['id']).replace('&', '&&'),
                                    lambda expression=item['id']: take(expression))
            action.setEnabled(editable)
            waiting[action] = item['id']
        fill()
        pictures.drawn.connect(fill)
        return lambda: pictures.drawn.disconnect(fill)

    def _speech_menu(self, menu):
        from . import puppet_speech
        ready = self.session.editable() and not puppet_speech.busy(self.page)
        menu.addAction(tr('再生成一次'), lambda: puppet_speech.generate(self.session, *puppet_speech.chosen(self.session))).setEnabled(ready)
        menu.addAction(tr('不跟着说话'), lambda: puppet_speech.toggle(self.page)).setEnabled(ready)

    def _put(self, clip, ms, expression):
        """A face from ``ms`` on, and the playhead there."""
        self._made(clip, expression, lambda acts, document, record: acts.faced(document, record, ms, clip.source_out_ms, expression))
        self.rows._seek(clip, ms)

    def _changed(self, clip, act, expression):
        """Another face for the act."""
        self._made(clip, expression, lambda acts, document, record: acts.faced(document, record, act['start_ms'], clip.source_out_ms, expression))

    def _again(self, clip, act):
        """The act once more, from the playhead on."""
        session, playhead = self.session, self.timeline.playhead_ms
        if not clip.timeline_in_ms <= playhead < clip.timeline_out_ms:
            session.say('播放头不在这个片段上，先把它移过来')
        elif session.act() is not None:
            session.say('播放头那里已经有一段了，先把它移到空的地方')
        else:
            ms = session.source_ms()
            self._made(clip, act.get('expression'), lambda acts, _document, record: acts.copied(record, act['id'], ms, clip.source_out_ms),
                       tr('再放一次「{name}」', name=self.name(session.document(), act)))

    def _made(self, clip, expression, change, label=None):
        """One undo step of ``change(acts, document, record)``, which gives the record and the act that is chosen then."""
        from ..puppet import acts
        session, made = self.session, []
        if session.clip() is None or session.clip().id != clip.id or session.document() is None:
            return
        if label is None:
            label = tr('表情「{name}」', name=acts.title(session.document(), {'expression': expression, 'values': {}}))

        def done(document, record):
            record, act_id = change(acts, document, record)
            made.append(act_id)
            return document, record
        if session.edit(label, done):
            session.select_act(made[0])

    # ---------------------------------------------------------------- painting
    def colours(self, palette) -> tuple:
        """(a block, the chosen one, the speech), from the theme."""
        from .shape_card_widgets import look
        accent, lane = look().g, palette.track_alternate
        return mix(mix(lane, palette.header_letter, .32), accent, .05), mix(lane, accent, .52 if palette.dark else .34), mix(lane, _active_theme(None).success, .3)

    def paint(self, painter, palette, clip, known, strip, rect):
        """One of the rows, over the clip's length."""
        left, right = self.timeline._time_to_x(clip.timeline_in_ms), self.timeline._time_to_x(clip.timeline_out_ms)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(mix(palette.background, palette.track_alternate, .8)))
        painter.drawRoundedRect(QRectF(left, rect.top() + PAD, right - left, rect.height() - 2 * PAD), ROUND - 1, ROUND - 1)
        painter.setClipRect(QRectF(left, rect.top(), right - left, rect.height()), Qt.ClipOperation.IntersectClip)
        font = QFont(painter.font())
        font.setPointSizeF(8.5)
        font.setItalic(False)
        weighted_font(font, 700)
        painter.setFont(font)
        if strip is SPEECH:
            self._paint_speech(painter, palette, clip, known, rect)
        else:
            self._paint_acts(painter, palette, clip, known, rect, left, right)

    def _paint_acts(self, painter, palette, clip, known, rect, left, right):
        plain, strong, _speech = self.colours(palette)
        chosen, pull = self.rows._acting(clip), self.rows.drag
        there = self.shown(clip, known)
        boxes = [(act, self.block(clip, act, rect)) for act in there]
        for act, box in boxes:
            self._paint_slopes(painter, clip, act, box, strong if act['id'] == chosen else plain)
        for act, box in boxes:
            if box.right() < self.timeline.TRACK_HEADER_WIDTH or box.left() > self.timeline._content_right():
                continue
            mine = act['id'] == chosen
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(strong if mine else plain)
            shape = QPainterPath()
            shape.addRoundedRect(box, ROUND, ROUND)
            painter.drawPath(shape)
            words = box.adjusted(8, 0, -14 if mine else -6, 0)          # the chosen one has a grip there
            if box.width() >= 14:
                words.setLeft(self._paint_face(painter, known, act, box, shape) + 6)
            painter.setPen(QColor(palette.clip_text))
            pulled = mine and getattr(pull, 'act_id', None) == act['id'] and pull.moved and not pull.stuck
            if pulled:                      # how long it is, at its right end
                length = tr('{seconds} 秒', seconds=f'{(act["end_ms"] - act["start_ms"]) / clip_timing_from(clip).rate / 1000:.1f}')
                wide = QFontMetricsF(painter.font()).horizontalAdvance(length)
                if words.width() > wide + 8:
                    painter.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, length)
                    words.setRight(words.right() - wide - 8)
            self._words(painter, words, self.name(known.document, act))
            if mine:
                self._paint_chosen(painter, palette, box)
        if not boxes:
            painter.setPen(QColor(palette.header_letter))
            start = max(left, float(self.timeline.TRACK_HEADER_WIDTH)) + 10
            self._words(painter, QRectF(start, rect.top(), max(0., right - 8 - start), rect.height()), tr('点她的一张脸，这里就多一段'))

    @staticmethod
    def _words(painter, room, words):
        if room.width() > 12:
            painter.drawText(room, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             QFontMetricsF(painter.font()).elidedText(words, Qt.TextElideMode.ElideRight, room.width()))

    def _paint_chosen(self, painter, palette, box):
        """The line round everything Delete takes, and a grip at either end."""
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(palette.clip_selected_border), 2))
        painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), ROUND - 1, ROUND - 1)
        if box.width() < 4 * EDGE:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.clip_selected_border))
        for x in (box.left() + 3.5, box.right() - 6.5):
            painter.drawRoundedRect(QRectF(x, box.center().y() - 7, 3, 14), 1.5, 1.5)

    def _paint_face(self, painter, known, act, box, shape) -> float:
        """Her face at the left end, as much of it as there is room for; where it ends."""
        device = painter.device()
        ratio = max(1., float(device.devicePixelRatioF() if device is not None else 1.))
        image = self.face(known, act, round(FACE * ratio))
        if image is None or image.isNull():
            return box.left() + 2
        side = FACE * image.width() / image.height()
        share = box.height() / FACE             # of the picture's height: the middle, where the eyes and the mouth are
        source = QRectF(0, image.height() * (1 - share) * .56, image.width(), image.height() * share)
        painter.save()
        painter.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(QRectF(box.left(), box.top(), side, box.height()), image, source)
        painter.restore()
        return min(box.left() + side, box.right())

    def _paint_slopes(self, painter, clip, act, box, colour):
        """How she gets there before the block and goes back after it."""
        from ..puppet import acts
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_clear(colour, .42))
        height, scale = box.height() - 2, (self.x(clip, clip.source_out_ms) - self.x(clip, clip.source_in_ms)) / max(
            1, clip.source_out_ms - clip.source_in_ms)
        for edge, way, ms in ((box.left(), -1, acts.LEAD_MS), (box.right(), 1, acts.TAIL_MS)):
            wide = ms * scale
            if wide < 2:
                continue
            line = [QPointF(edge + way * wide * step / SLOPE, box.bottom() - 1 - height * acts._smooth(1 - step / SLOPE))
                    for step in range(SLOPE + 1)]
            inside = edge - way * ROUND         # under the block's round corner
            painter.drawPolygon(QPolygonF([QPointF(inside, box.bottom() - 1), QPointF(inside, box.top() + 1), *line]))

    def _paint_speech(self, painter, palette, clip, known, rect):
        span = self.spoken(clip, known)
        if span is None:
            return
        left, right = (self.x(clip, ms) for ms in span)
        box, colour = QRectF(left, rect.top() + PAD, right - left, rect.height() - 2 * PAD), self.colours(palette)[2]
        painter.setPen(QPen(QColor(_active_theme(None).success), 1.4) if self._mouth(clip) else Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        painter.drawRoundedRect(box.adjusted(.7, .7, -.7, -.7), ROUND - 2, ROUND - 2)
        wave = self._wave(clip, known, box)
        if wave is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_clear(_active_theme(None).success, .34))
            painter.drawPolygon(wave)
        painter.setPen(mix(_active_theme(None).success, palette.clip_text, .72))
        start = max(left, float(self.timeline.TRACK_HEADER_WIDTH)) + 8
        self._words(painter, QRectF(start, box.top(), max(0., right - 6 - start), box.height()), self.says(known))

    def _mouth(self, clip) -> bool:
        """Whether the place she speaks with is the one that is looked at."""
        session = self.session
        return session.place == 'mouth' and session.clip() is not None and session.clip().id == clip.id

    def _wave(self, clip, known, box):
        """How far her mouth opens, above and below the middle of the block; None without keys of it."""
        keys = (known.record.get('keys') or {}).get('param:mouth_open')
        if not isinstance(keys, (list, tuple)) or len(keys) < 2:
            return None
        # Ten minutes of speech are thousands of keys: only those in view, and reckoned without ``source_to_project``.
        first, scale = self.x(clip, clip.source_in_ms), (self.x(clip, clip.source_out_ms) - self.x(clip, clip.source_in_ms)) / max(
            1, clip.source_out_ms - clip.source_in_ms)
        ends = [clip.source_in_ms + (x - first) / scale if scale else 0 for x in (
            self.timeline.TRACK_HEADER_WIDTH - 20, self.timeline._content_right() + 20)]
        start = max(0, bisect_left(keys, max(ends[0], clip.source_in_ms), key=lambda row: row[0]) - 1)
        stop = bisect_right(keys, min(ends[1], clip.source_out_ms), key=lambda row: row[0]) + 1
        points, middle, reach = [], box.center().y(), box.height() / 2 - 1.5
        for row in keys[start:stop]:
            x, open_ = first + (row[0] - clip.source_in_ms) * scale, min(max(float(row[1]), 0.), 1.) * reach
            if points and x - points[-1][0] < WAVE:
                points[-1] = points[-1][0], max(points[-1][1], open_)
            else:
                points.append((x, open_))
        if len(points) < 2:
            return None
        return QPolygonF([*(QPointF(x, middle - open_) for x, open_ in points), *(QPointF(x, middle + open_) for x, open_ in reversed(points))])

    @staticmethod
    def paint_icon(painter, palette, strip, middle):
        """Before the row's name, where a part has its dot."""
        paint_cached_icon(painter, strip.icon, QColor(palette.header_icon).name(),
                          QRect(round(middle.x() - 6), round(middle.y() - 6), 12, 12))

