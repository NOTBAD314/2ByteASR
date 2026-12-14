"""The page of daily use on a character's 「木偶」 card, after the picture the user chose (``tmp/puppet-card-drafts/draft-1.png``):
click a place of hers in the portrait and get the sliders of that place alone, click a face and she makes it, one line
to let her speak.

``PuppetCard`` makes one ``StageCard`` for a document with a rig and shows its ``widget`` while the controls page is open. What
she has is ``puppet/anatomy.py``'s business, what an act is ``puppet/acts.py``'s; everything is written through the page's
``puppet_session``, so a slider here does exactly what the handle on the picture does: it adds keys, or in act mode changes or creates an act. The chosen place is the session's. A part chosen on the picture (a lock of hair, a hand's bone)
shows its place; of several chains it is then that one alone, until 「全部一起」.

Three rows show by default. The act controls remain available for old performances.
The portrait is refreshed only while paused and visible.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QRect, Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QStackedLayout, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from . import puppet_stage_widgets as sw
from .puppet_card_widgets import SCALES, NameEdit, Scale
from .shape_card_widgets import Toggle

LINES = 3                               # of a place; the others are behind 「更多」
FACES = 5                               # in a row
FACE_PX = 88                            # how high a face is asked for; a tile shows the middle of it
TURN = 90.                              # degrees a hand's slider goes to either side
LEAST_S = .2                            # of an act
# What the agreed parameters are called here, whatever language the character was made in.
NAMES = {'head_x': '转头', 'head_y': '点头', 'head_tilt': '歪头', 'eye_open': '睁眼', 'brow_y': '眉毛', 'eye_x': '眼珠左右',
         'eye_y': '眼珠上下', 'mouth_open': '张嘴', 'mouth_form': '嘴形', 'body_x': '身体左右', 'breath': '呼吸'}
SWITCHES = {'eye_open': ('自己眨眼', 'blink'), 'breath': ('自己呼吸', 'breath')}
FELT = {'soft': '柔软', 'bounce': '回弹', 'wind': '风', 'depth': '幅度', 'period': '一次'}
TUNED = {'soft': '调「{name}」的柔软', 'bounce': '调「{name}」的回弹', 'wind': '调「{name}」的风', 'depth': '调「{name}」的幅度',
         'period': '调「{name}」的快慢'}


@dataclass(frozen=True)
class Row:
    """A line of a place."""
    what: str                           # 'param' | 'bone' | 'feel' | 'auto' | 'words'
    key: str                            # the parameter's id, the bone's, the number's name in ``rig.feel``, the sentence
    name: str = ''
    scale: object = None
    times: float = 1.                   # the number shown for one that is stored as 1
    rest: float | None = None           # where it rests, when that is not the left end

    field: str = 'rotation'

    @property
    def channel(self) -> str:
        return f'bone:{self.key}.{self.field}' if self.what == 'bone' else f'{self.what}:{self.key}'


@dataclass
class _Drag:
    line: object
    row: Row
    record: dict                        # when it began
    before: float                       # the number shown then


# ---------------------------------------------------------------- what is read
def bones_of(document, place) -> tuple[str, ...]:
    """The bones that move a place: of a hand all that bend when it is dragged."""
    from ..puppet import skeleton
    out = []
    for bone in place.bones:
        out += [name for name in skeleton._limb(document, bone) if name not in out]
    return tuple(out)


def belongs(document, place):
    """``its(channel)``: whether a channel of acts or keys is one of the place's."""
    params, bones = {f'param:{name}' for name in place.params}, {f'bone:{name}' for name in bones_of(document, place)}
    return lambda channel: channel in params or channel.rpartition('.')[0] in bones


def said_by(document, act, its) -> list[str]:
    """The channels of a place that an act says something of. One that only says no to what its face would do there does
    not count."""
    from ..puppet import acts
    face = acts.values_of(document, {'expression': act.get('expression'), 'values': {}})
    return [channel for channel, value in acts.values_of(document, act).items() if its(channel) and not (
        channel in face and channel in act['values'] and value == acts.rest_of(document, channel))]


def own_keys(record, its) -> list[str]:
    """The channels of a place the user has keys on; the speech's are not his."""
    speech = record.get('speech')
    wrote = speech.get('channels') if isinstance(speech, dict) else None
    return [channel for channel, rows in (record.get('keys') or {}).items()
            if rows and its(channel) and channel not in (wrote if isinstance(wrote, (list, tuple)) else ())]


def moments(document, record, its) -> list[int]:
    """The puppet's frames, in source ms, at which something begins to move a place or a key of the user's is: each the
    first that is not before it."""
    from ..puppet import acts, parameters, rig
    from ..puppet.clip_binding import frame_rate
    found = {act['start_ms'] for act in acts.listed(record) if said_by(document, act, its)}
    for channel in own_keys(record, its):
        found.update(float(row[0]) for row in parameters.rows(record['keys'][channel]))
    frame = 1000. / frame_rate(record)
    return sorted({at if (at := rig.frame_time(record, ms)) >= ms else rig.frame_time(record, ms + frame) for ms in found})


def look_box(document) -> tuple | None:
    """(left, top, right, bottom), in fractions of ``anatomy.face_box``, of what a small wide picture of her face shows:
    the eyes and the mouth with a little air, more of it above for the brows."""
    from ..puppet import anatomy
    whole = anatomy.face_box(document)
    if whole is None:
        return None
    left, top, right, bottom = whole
    boxes = [box for place in anatomy.places(document) if place.kind in ('eyes', 'mouth') for box in place.boxes]
    aspect, across, down = 1.6, right - left, bottom - top
    if not boxes:
        high = min(down, across / aspect)
        return 0., .5 - high / down / 2, 1., .5 + high / down / 2
    x0, y0, x1, y1 = (pick(box[k] for box in boxes) for k, pick in enumerate((min, min, max, max)))
    high = min(max((y1 - y0) * 1.35, (x1 - x0) * 1.1 / aspect), down, across / aspect)
    x, y = (x0 + x1) / 2, (y0 + y1) / 2 - .12 * high
    x = min(max(x, left + high * aspect / 2), right - high * aspect / 2)
    y = min(max(y, top + high / 2), bottom - high / 2)
    return ((x - high * aspect / 2 - left) / across, (y - high / 2 - top) / down,
            (x + high * aspect / 2 - left) / across, (y + high / 2 - top) / down)


# ---------------------------------------------------------------- the page
class StageCard(QObject):
    def __init__(self, card):
        super().__init__(card)
        self.card, self.page = card, card.page
        self.widget = QWidget()
        self.widget.setObjectName('videoPuppetStage')
        self.widget.hide()
        self.ready, self.kind, self.alone = False, None, None       # the place shown, and the one chain of it
        self.more = False
        self.lines, self.tiles, self.places, self.rows = [], [], [], []
        self._told = self._clip_id = self._document = self._laid = self._look = None
        self._drag = self._waiting = self._naming = self._fresh = self._act_drag = None
        self._soon = QTimer(self, interval=16, singleShot=True)
        self._soon.timeout.connect(self._show_waiting)

    @property
    def session(self):
        return self.card.session

    # ---------------------------------------------------------------- built when it is first needed
    def construct(self):
        """In short steps: a ``yield`` after each."""
        from ..puppet import acts, anatomy, parameters, skeleton  # noqa: F401
        yield
        from . import puppet_pictures, puppet_speech
        yield
        self.pictures = puppet_pictures.of(self.page)
        self.pictures.drawn.connect(self._pictures_came)
        told = getattr(getattr(self.page, 'video', None), 'playback_state_changed', None)
        if told is not None:
            told.connect(lambda paused: self._ask() if paused else None)
        stack = QVBoxLayout(self.widget)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        self.portrait = sw.Portrait()
        self.portrait.setObjectName('video_puppet_portrait')
        self.portrait.chosen.connect(self.choose)
        self.portrait.seen.connect(self._ask)
        stack.addWidget(self.portrait)
        yield
        # ---- the place
        head = QHBoxLayout()
        head.setContentsMargins(0, 3, 0, 0)
        head.setSpacing(4)
        self.name = sw.PlaceName()
        self.together = sw.TextButton('全部一起', '整个部位一起调，不只调这一条')
        self.together.setObjectName('video_puppet_together')
        self.together.clicked.connect(lambda: self.choose(self.kind))
        self.other = sw.TextButton('其他', '不属于上面哪个部位的')
        self.other.setObjectName('video_puppet_other')
        self.other.clicked.connect(lambda: self.choose('other'))
        self.unfold = sw.TextButton('收起')
        self.unfold.setObjectName('video_puppet_more')
        self.unfold.clicked.connect(self._unfold)
        self.strip = sw.KeyStrip()
        self.strip.setObjectName('video_puppet_strip')
        self.strip.before.clicked.connect(lambda: self._step_to(-1))
        self.strip.after.clicked.connect(lambda: self._step_to(1))
        self.strip.key.clicked.connect(self._key_clicked)
        self.back = sw.TextButton('还原', '这个部位回到原来的样子')
        self.back.setObjectName('video_puppet_back')
        self.back.clicked.connect(self.restore)
        head.addWidget(self.name, 1)
        for widget in (self.together, self.other, self.unfold, self.strip, self.back):
            head.addWidget(widget)
        stack.addLayout(head)
        self.panel = QWidget()
        self.rows_box = QVBoxLayout(self.panel)
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(0)
        stack.addWidget(self.panel)
        yield
        self.words = sw.Sentence()
        self.switch_row = QWidget()
        self.switch_row.setFixedHeight(sw.ROW)
        line = QHBoxLayout(self.switch_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(10)
        self.switch_name, self.switch = sw.Caption(), Toggle(scale=.8)
        self.switch.setObjectName('video_puppet_auto')
        self.switch.clicked.connect(self._switched)
        line.addWidget(self.switch_name)
        line.addWidget(self.switch)
        line.addStretch(1)
        self.blow = sw.FitBox('往哪吹', 25)
        self.blow.setObjectName('video_puppet_blow_to')
        self.blow.clicked.connect(lambda: self._pop_up(self.blow, self.blow_menu()))
        for widget in (self.words, self.switch_row, self.blow):
            widget.setParent(self.panel)
            widget.hide()
        yield
        for _line in range(LINES):
            self._new_line()
            yield
        # ---- the faces
        self.faces = QWidget()
        self.faces.setObjectName('video_puppet_faces')
        self.grid = QGridLayout(self.faces)
        self.grid.setContentsMargins(0, 4, 0, 0)
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(3)
        for column in range(FACES):
            self.grid.setColumnStretch(column, 1)
        self.plus = sw.PlusTile()
        self.plus.setObjectName('video_puppet_face_add')
        self.plus.clicked.connect(self.keep_face)
        stack.addWidget(self.faces)
        yield
        for _tile in range(FACES):
            self._new_tile()
            yield
        # ---- what she does now, and the speech
        holder = QWidget()
        self.act_holder = holder
        holder.setFixedHeight(sw.ActLine.HEIGHT)
        self.now = QStackedLayout(holder)
        self.now.setContentsMargins(0, 0, 0, 0)
        self.hint = sw.Sentence(height=sw.ActLine.HEIGHT)
        bind_text(self.hint, '点一张脸，她就从播放头做起，做完自己回到平常', property='words')
        self.act = sw.ActLine()
        self.act.setObjectName('video_puppet_act')
        self.act.long.connect(self._long)
        self.act.strong.connect(self._strong)
        self.act.after.clicked.connect(lambda: self._pop_up(self.act.after, self.after_menu()))
        self.act.bin.clicked.connect(self._drop_act)
        self.now.addWidget(self.hint)
        self.now.addWidget(self.act)
        stack.addWidget(holder)
        yield
        self.speech = puppet_speech.SpeechLine(self.session)
        stack.addWidget(self.speech)
        from .puppet_auto_faces import FacesButton
        self.auto_faces = FacesButton(self.session)
        line = self.speech.layout()
        line.insertWidget(line.indexOf(self.speech.make), self.auto_faces)
        yield
        self.card._dress(self.widget)
        self.ready = True
        yield

    def _new_line(self):
        line = sw.PlaceLine(self.panel)
        line.setObjectName(f'video_puppet_place_{len(self.lines)}')
        line.hide()
        line.key.clicked.connect(lambda: self._line_key(line.row))
        self.card.key_menu(line, lambda: self._line_channels(line.row))
        line.moved.connect(lambda: self._moved(line))
        line.let_go.connect(lambda: self._let_go(line))
        line.left.connect(self.show_moment)
        self.lines.append(line)
        return line

    def _line_channels(self, row):
        if row.what != 'feel':
            return [row.channel]
        return [f'{part.id}.{row.key}' for part in self._chains(self.place())
                if not part.baked and (part.preset == 'breath') == (row.key == 'depth')]

    def _line_key(self, row):
        from ..puppet import rig
        channels = self._line_channels(row)
        label = tr('调「{name}」', name=row.name)
        if row.what == 'feel':
            parts, ms = [name.rpartition('.')[0] for name in channels], self.session.source_ms()
            self.session.edit(label, lambda doc, rec: (doc, rig.toggle_drive(doc, rec, parts, row.key, ms)))
        else:
            self.session.toggle_keys(channels, label)

    def _new_tile(self):
        tile = sw.FaceTile()
        tile.setObjectName(f'video_puppet_face_{len(self.tiles)}')
        tile.hide()
        tile.clicked.connect(lambda: self._face_clicked(tile))
        tile.menu_asked.connect(lambda: self._face_menu(tile))
        self.grid.addWidget(tile, len(self.tiles) // FACES, len(self.tiles) % FACES)
        self.tiles.append(tile)
        return tile

    def number_lines(self):
        return self.lines

    def retranslate(self):
        if self.ready:
            self._document = self._laid = None
            for box in self.act.number_boxes():
                box.say()
            self.speech.refresh()
            self.auto_faces.refresh()

    # ---------------------------------------------------------------- showing
    def show(self):
        """What the session says now."""
        if not self.ready:
            return
        self._stop_drag()
        self._act_drag = None
        session = self.session
        clip, document = session.clip(), session.document()
        if clip.id != self._clip_id:
            self._clip_id, self._told, self.kind, self.alone, self.more = clip.id, None, None, None, False
            self.portrait.show_picture(None)
            self.end_naming()
        if document is not self._document:
            from ..puppet import anatomy
            self._document, self._laid = document, None
            self.places, self._look = anatomy.places(document), look_box(document)
            self.portrait.show_places(document, [place for place in self.places if place.kind != 'other'], anatomy.drawn_box(document))
        self._follow_choice()
        place = self.place()
        self.portrait.set_kind(place.kind if place is not None else None)
        bind_text(self.strip, '松手在播放头打关键帧，右键菱形可跳转或清除', property='toolTip')
        bind_text(self.strip.key, '添加或删除关键帧' if self.session.auto_key else '在播放头处给它摆一段，或者从这一段里拿掉', property='toolTip')
        self._show_place(place)
        self._show_faces(document)
        self.auto_faces.refresh()
        self.show_moment()

    def _follow_choice(self):
        """The place the session was last told: a place itself, or a part's that was chosen."""
        session, told = self.session, (self.session.place, self.session.selected)
        before, self._told = self._told or (None, None), told
        if told[0] != before[0] and told[0] is not None:
            self.kind, self.alone, self.more = told[0], None, False
        if told[1] == before[1]:
            return
        kind, _colon, own = (told[1] or '').partition(':')
        if kind != 'chain':
            self.alone = None
        found = next((place for place in self.places if own and own in {
            'chain': place.chains, 'param': place.params, 'bone': bones_of(session.document(), place) if kind == 'bone' else ()}.get(kind, ())), None)
        if found is not None:
            self.more = self.more and found.kind == self.kind
            self.kind, self.alone = found.kind, own if kind == 'chain' else None

    def place(self):
        """The place shown: the chosen one, else the head."""
        return next((place for kind in (self.kind, 'head') for place in self.places if place.kind == kind),
                    self.places[0] if self.places else None)

    def choose(self, kind):
        """A place was clicked in the portrait: all of it, whatever part of it was chosen before."""
        self.card.keep_names()
        session = self.session
        if session.selected is not None:
            session.select(None)
        self.more = self.more and kind == self.kind
        self.kind, self.alone = kind, None
        session.select_place(kind)
        self.show()                     # the session says nothing when it was that place already

    def _chains(self, place):
        """The chains meant: the one that was chosen, or all of the place's."""
        mine = [self.alone] if self.alone in place.chains else place.chains
        found = {part.id: part for part in self.session.parts()}
        return [found[f'chain:{name}'] for name in mine if f'chain:{name}' in found]

    def _rows_of(self, document, place) -> list[Row]:
        if place is None:
            return [Row('words', '到「骨骼与图层」添加骨骼或摆动链')]
        rows, behind = [], []
        known = {param['id']: param for param in document.get('parameters') or ()}
        if self.alone is None:
            for name in place.params:
                param = known[name]
                if name != 'breath':
                    low, high = float(param['min']), float(param['max'])
                    times = 100. if max(abs(low), abs(high)) <= 1 else 1.
                    low, high = low * times, max(high, low + 1e-6) * times
                    decimals = 0 if high - low >= 50 else 1 if high - low >= 5 else 2
                    (behind if name in ('eye_x', 'eye_y') else rows).append(Row(
                        'param', name, tr(NAMES[name]) if name in NAMES else param['name'] or name,
                        _scale(low, high, '', decimals), times, float(param['default'])))
                if name in SWITCHES:
                    behind.insert(0, Row('auto', name, tr(SWITCHES[name][0])))
            if place.bones:
                rows.append(Row('words', '在画面上拖着她的手走，松手记录'))
                bones = {bone['id']: bone for bone in document.get('bones') or ()}
                rows += [Row('bone', name, bones[name]['name'] or tr('骨骼'), _scale(-TURN, TURN, '°', 0), 1., 0.) for name in place.bones]
                behind += [Row('bone', name, f"{bones[name]['name'] or tr('骨骼')} {axis.upper()}", SCALES[axis], 1., 0., axis)
                           for name in place.bones for axis in ('x', 'y')]
        chains = self._chains(place)
        if chains and all(part.baked for part in chains):
            rows.append(Row('words', '摆动已经写成关键帧了。要再调手感，到「骨骼与图层」里先恢复摆动。'))
        elif chains:
            fields = ('depth', 'period') if all(part.preset == 'breath' for part in chains if not part.baked) else ('soft', 'bounce', 'wind')
            rows += [Row('feel', field, tr(FELT[field]), SCALES[field], 1. if field == 'period' else 100.) for field in fields]
        return [*rows, *behind]

    def _show_place(self, place):
        session, document, editable = self.session, self.session.document(), self.session.editable()
        rows = self._rows_of(document, place)
        shown = rows if self.more else [row for row in rows if row.what != 'bone' or row.field == 'rotation'][:LINES]
        self.rows = shown
        alone = next(iter(self._chains(place)), None) if place is not None and self.alone is not None else None
        self.name.show_words('' if place is None else self.card.title(alone) if alone is not None else sw.said(place.title))
        self.together.setVisible(alone is not None and len(place.chains) > 1)
        self.other.setVisible(any(one.kind == 'other' for one in self.places))
        self.other.set_lit(place is not None and place.kind == 'other')
        self.unfold.setVisible(len(rows) > LINES)
        self.unfold.setWords(str(tr('收起') if self.more else sw.said('更多')))
        self.strip.setVisible(place is not None and self.alone is None and bool(place.params or place.bones))
        self.back.setVisible(place is not None)
        lines = iter(self.lines + [self._new_line() for _row in range(
            sum(row.scale is not None for row in shown) - len(self.lines))])
        laid, windy = [], None
        for row in shown:
            if row.what == 'words':
                self.words.setWords(tr(row.key))
                laid.append(self.words)
            elif row.what == 'auto':
                self.switch_name.show_words(row.name)
                self.switch_row.row = row
                laid.append(self.switch_row)
            else:
                line = next(lines)
                line.show_row(row)
                line.setEnabled(editable)
                laid.append(line)
                windy = line if row.channel == 'feel:wind' else windy
        for line in self.lines:
            line.set_tail(self.blow if line is windy else None)
        self.blow.setVisible(windy is not None)
        if laid != self._laid:
            self._laid = laid
            while self.rows_box.count():
                self.rows_box.takeAt(0)
            for widget in laid:
                self.rows_box.addWidget(widget)
                widget.show()
            self.rows_box.addStretch(1)
            for widget in (*self.lines, self.words, self.switch_row):
                if widget not in laid:
                    widget.hide()
            self.panel.setFixedHeight(sw.ROW * max(LINES, len(laid)))
        captions = [line.caption for line in laid if line in self.lines] + [self.switch_name] * (self.switch_row in laid)
        across = min(sw.Caption.WIDE, max([sw.Caption.NARROW, *(caption.needs() for caption in captions)]))
        for caption in captions:
            caption.setFixedWidth(across)
        self._show_feel(place, document, editable)
        for row in shown:
            if row.what == 'auto':
                param = next(param for param in document['parameters'] if param['id'] == row.key)
                self.switch.setChecked(param.get('auto') is not None)
                self.switch.setEnabled(editable)

    def _show_feel(self, place, document, editable):
        """The numbers of the chains: what they are on average."""
        chains = [part for part in self._chains(place) if not part.baked] if place is not None else []
        if not chains:
            return
        from ..puppet import parameters, rig
        record, ms = self.session.record(), self.session.source_ms()
        keys = parameters.channels(record)
        felt = [rig.feel_at(document, record, part.id, ms) for part in chains]
        for line in self.lines:
            if line in self._laid and line.row.what == 'feel':
                numbers = [one[line.row.key] for one in felt if line.row.key in one]
                if not line.typing() and (self._drag is None or self._drag.line is not line):
                    line.show_raw(sum(numbers) / len(numbers))
                if line.row.key in ('wind', 'depth'):
                    tracks = [parameters.rows(keys.get(channel)) for channel in self._line_channels(line.row)]
                    here = all(any(key[0] == ms for key in track) for track in tracks)
                    line.key.set_state('on' if here else 'anim' if any(tracks) else 'none')
        left = [one['wind_left'] for one in felt if 'wind_left' in one]
        self.blow.show_words(tr('往左') if left and sum(left) * 2 > len(left) else tr('往右'))
        self.blow.setEnabled(editable and any(one.get('wind', 0) > .005 for one in felt))

    def _show_faces(self, document):
        faces = [(None, tr('平常'))] + [(one['id'], one['name'] or one['id']) for one in document.get('expressions') or ()]
        self.faces.setVisible(bool(document.get('parameters')))
        while len(self.tiles) < len(faces):
            self._new_tile()
        editable = self.session.editable()
        for tile, (expression, words) in zip(self.tiles, faces):
            tile.show_face(expression, words)
            tile.setEnabled(editable)
            tile.setVisible(True)
        for tile in self.tiles[len(faces):]:
            tile.hide()
        row, at = (len(faces) - 1) // FACES, self.grid.indexOf(self.plus)
        if at < 0 or self.grid.getItemPosition(at)[0] != row:       # at the end of the last row
            self.grid.removeWidget(self.plus)
            self.grid.addWidget(self.plus, row, FACES, Qt.AlignmentFlag.AlignTop)
        self.plus.setEnabled(editable)
        self._show_images()
        if self._fresh is not None:     # one was just kept: its name is asked for
            made, self._fresh = self._fresh, None
            tile = next((tile for tile in self.tiles if not tile.isHidden() and tile.expression == made), None)
            if tile is not None:
                QTimer.singleShot(0, tile, lambda: self.start_naming(tile))

    def _show_images(self):
        if self._look is None:
            return
        high = round(FACE_PX * self.widget.devicePixelRatioF())
        for tile in self.tiles:
            if not tile.isHidden():
                tile.set_image(self.pictures.face(tile.expression, high), self._look)

    def _pictures_came(self):
        if self._clip_id is not None and self.session.document() is self._document and self._document is not None:
            self._show_images()
            self._ask()

    def _ask(self):
        """The portrait as she stands now: asked for while the film stands still and the card is seen."""
        if self._document is None or self.session.document() is not self._document or not self.portrait.isVisible() \
                or not getattr(self.page.video_compositor, '_paused', True):
            return
        image, _now = self.pictures.now(self.portrait.stage_height())
        if image is not None:
            self.portrait.show_picture(image)

    def show_moment(self):
        """What depends on the playhead."""
        session = self.session
        document, record = session.document(), session.record()
        if not self.ready or document is None or document is not self._document or self.widget.isHidden():
            return
        place, act, ms, editable = self.place(), session.act(), session.source_ms(), session.editable()
        for line in self._laid or ():
            if line in self.lines and line.row.what in ('param', 'bone') and (self._drag is None or self._drag.line is not line) \
                    and not line.typing():
                line.show_raw(session.own_value(line.row.channel))
                self.card.rig_card._show_key(line, line.row.channel, ms)
        if place is not None:
            if place.chains:
                self._show_feel(place, document, editable)
            its = belongs(document, place)
            here = act is not None and bool(said_by(document, act, its))
            if not self.strip.isHidden():
                stops = moments(document, record, its)
                if session.auto_key:
                    here = any(row[0] == ms for key in own_keys(record, its) for row in record['keys'][key])
                self.strip.key.set_state('on' if here else 'anim' if stops else 'none')
                self.strip.key.setEnabled(editable)
                self.strip.before.setEnabled(any(stop < ms for stop in stops))
                self.strip.after.setEnabled(any(stop > ms for stop in stops))
            self.back.setEnabled(editable and (here or bool(own_keys(record, its)) or any(
                not part.baked and (part.changed or any(record.get('keys', {}).get(f'{part.id}.{field}')
                    for field in ('wind', 'depth'))) for part in self._chains(place))))
        expression = session.keyed_expression()
        for tile in self.tiles:
            tile.set_lit(tile.expression == expression and (expression is not None or act is None))
        self._show_act(act, document, record, editable)
        self._ask()

    # ---------------------------------------------------------------- the sliders
    def _moved(self, line):
        session = self.session
        if self._drag is None:
            if line.row is None or not session.editable():
                return
            self._drag = _Drag(line, line.row, session.record(), line.stored())
        if self._drag.line is line and line.row.what != 'feel':
            self._waiting = line.raw()
            if not self._soon.isActive():
                self._soon.start()

    def _show_waiting(self):
        if self._drag is not None and self._waiting is not None:
            self.session.show_pose({self._drag.row.channel: self._waiting}, self._drag.record)
            self._ask()

    def _let_go(self, line):
        drag = self._drag
        self._soon.stop()
        self._drag = self._waiting = None
        if drag is None:
            return
        written = False
        if line.value() != drag.before:
            if drag.row.what == 'feel':
                written = self._feel(tr(TUNED[drag.row.key], name=self.name.words), **{drag.row.key: line.raw()})
            else:
                written = self.session.pose({drag.row.channel: line.raw()}, tr('调「{name}」', name=drag.row.name))
        if not written:                 # what is stored stands there again
            self.session.drop_preview()
            self._show_feel(self.place(), self.session.document(), self.session.editable())
            self.show_moment()

    def _stop_drag(self):
        """What is being dragged is no longer what is shown: let it be."""
        if self._drag is None:
            return
        line, self._drag, self._waiting = self._drag.line, None, None
        self._soon.stop()
        line.stop()
        self.session.drop_preview()

    def stop(self):
        """The clip is left."""
        self._stop_drag()
        self.end_naming()
        self._clip_id = self._act_drag = None

    def _feel(self, label, **values) -> bool:
        """Every chain meant is tuned so, one undo step."""
        from ..puppet import rig
        chains = [part for part in self._chains(self.place()) if not part.baked]

        def change(document, record):
            for part in chains:
                if set(values) <= set(rig.feel(document, part.id)):
                    document, record = rig.tune(document, record, part.id, self.session.source_ms(), **values)
            return document, record
        return self.session.edit(label, change)

    def blow_menu(self):
        now = self.blow.words == tr('往左')
        return self._menu(self.blow, [(False, tr('往右')), (True, tr('往左'))], now, lambda left: self._feel(
            tr('调「{name}」的风向', name=self.name.words), wind_left=left))

    def _switched(self, on):
        """She blinks, or breathes, by herself."""
        from ..puppet import parameters
        row = self.switch_row.row
        label = tr('打开「{name}」' if on else '关掉「{name}」', name=row.name)
        if not self.session.edit(label, lambda document, record: (
                parameters.with_auto(document, row.key, {'kind': SWITCHES[row.key][1]} if on else None), record)):
            self.switch.setChecked(not on)

    def _unfold(self):
        self.more = not self.more
        self._show_place(self.place())
        self.show_moment()

    # ---------------------------------------------------------------- the strip
    def _seek(self, ms):
        """The playhead to a source time, or as little behind it as makes the puppet's frame there no earlier one."""
        from ..puppet import rig
        from ..timeline.clip_time_mapper import project_to_source, source_to_project
        session, timeline = self.session, self.page.timeline
        clip = session.clip()
        at = source_to_project(clip, round(ms))
        if at is None:
            return
        for later in range(90):         # a frame takes at most so many ms
            source = project_to_source(clip, at + later)
            if source is not None and rig.frame_time(session.record(), source) >= round(ms):
                at += later
                break
        timeline.seek_requested.emit(timeline._bounded_time_ms(at) / 1000.)

    def _step_to(self, way):
        session, place = self.session, self.place()
        ms, stops = session.source_ms(), moments(session.document(), session.record(), belongs(session.document(), place))
        found = [stop for stop in stops if (stop > ms if way > 0 else stop < ms)]
        if found:
            self._seek(min(found) if way > 0 else max(found))

    def _key_clicked(self):
        """An act with the place as it is now, or the place out of the act that is there."""
        from ..puppet import acts
        session, place = self.session, self.place()
        document, act, its = session.document(), session.act(), belongs(session.document(), place)
        here = said_by(document, act, its) if act is not None else []
        name = sw.said(place.title)
        if session.auto_key:
            channels = [row.channel for row in self._rows_of(document, place) if row.what in ('param', 'bone')]
            session.toggle_keys(channels, tr('调「{name}」', name=name))
            return
        if here:
            ms = session.source_ms()
            done = session.edit(tr('从这一段里拿掉「{name}」', name=name),
                                lambda document, record: (document, acts.without(document, record, ms, here)))
        else:
            channels = [f'param:{one}' for one in place.params if one != 'breath'] + [
                f'bone:{one}.rotation' for one in bones_of(document, place)]
            done = session.pose({channel: session.own_value(channel) for channel in channels}, tr('给「{name}」摆一段', name=name))
        if not done:
            self.show_moment()

    def restore(self):
        """The place as it was: out of the act that is here, else without the user's own keys, the chains with the numbers of
        their way to sway."""
        from ..puppet import acts, parameters, rig
        session, place = self.session, self.place()
        document, act, its, ms = session.document(), session.act(), belongs(session.document(), place), session.source_ms()
        here = said_by(document, act, its) if act is not None and self.alone is None else []
        keys = [] if here or self.alone is not None else own_keys(session.record(), its)
        chains = [part for part in self._chains(place) if not part.baked]

        def change(document, record):
            for part in chains:
                if part.changed:
                    document = rig.with_preset(document, part.id, part.preset)
                record = rig.without_drives(record, part.id)
            if here:
                record = acts.without(document, record, ms, here)
            elif keys:
                record = parameters.without_channels(record, set(keys).__contains__)
            return document, record
        session.edit(tr('「{name}」回到原样', name=self.name.words), change)

    # ---------------------------------------------------------------- the faces
    def _face_clicked(self, tile):
        self.card.keep_names()
        if not self.session.face(tile.expression):
            self.show_moment()

    def keep_face(self):
        """How she stands now becomes one of her faces: what differs from the plain one."""
        from ..puppet import parameters
        session = self.session
        document, values = session.document(), {}
        self.card.keep_names()
        for param in document.get('parameters') or ():
            value = session.own_value(f'param:{param["id"]}')
            if param['id'] != 'breath' and abs(value - float(param['default'])) > 5e-3:
                values[param['id']] = value
        if not values:
            session.say('她现在就是平常的样子。先换个表情或拖一下滑杆，再存成一张脸')
            return
        taken, made = {one['name'] for one in document.get('expressions') or ()}, []
        name = next(name for name in (str(tr('表情 {n}', n=n)) for n in range(1, len(taken) + 2)) if name not in taken)

        def change(document, record):
            document, expression = parameters.expression_added(document, name, values)
            made.append(expression)
            self._fresh = expression
            return document, record
        if not session.edit(tr('存下表情「{name}」', name=name), change):
            self._fresh = None

    def face_menu(self, tile):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(tile)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr('改名'), lambda: self.start_naming(tile))
        menu.addAction(tr('删掉这张脸'), lambda: self.remove_face(tile.expression))
        return menu

    def _face_menu(self, tile):
        if tile.expression is not None and self.session.editable():
            self.face_menu(tile).popup(tile.mapToGlobal(tile.rect().bottomLeft()))

    def remove_face(self, expression):
        from ..puppet import acts, parameters
        name = acts.title(self.session.document(), {'expression': expression, 'values': {}})
        self.session.edit(tr('删掉「{name}」', name=name), lambda document, record: parameters.expression_removed(document, record, expression))

    def start_naming(self, tile):
        self.end_naming()
        edit = self._naming = NameEdit(self.faces, tile.words)
        edit.expression = tile.expression
        across = max(tile.width(), 104)
        left = min(max(0, tile.x() + (tile.width() - across) // 2), max(0, self.faces.width() - across))
        edit.setGeometry(QRect(left, min(tile.y() + tile.PICTURE - 4, self.faces.height() - 25), across, 25))
        edit.done.connect(self._named)
        edit.show()
        edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def end_naming(self):
        edit, self._naming = self._naming, None
        if edit is not None:
            edit.done.disconnect(self._named)
            edit.hide()
            edit.deleteLater()

    def keep_name(self):
        if self._naming is not None:
            self._naming.keep()

    def _named(self, name):
        from ..puppet import parameters
        expression = self._naming.expression
        self.end_naming()
        before = next((one['name'] for one in self.session.document().get('expressions') or () if one['id'] == expression), None)
        if name and name.strip() and before is not None and name.strip() != before:
            self.session.edit(tr('给「{name}」改名', name=before), lambda document, record: (
                parameters.expression_renamed(document, expression, name.strip()), record))

    # ---------------------------------------------------------------- what she does now
    def _rate(self):
        """Source ms per ms of the timeline."""
        return float(self.session.clip().playback_rate or 1.)

    def _show_act(self, act, document, record, editable):
        self.act_holder.setVisible(bool(record.get('acts')) or not self.session.auto_key)
        if act is None:
            if not self.act.busy():
                self.now.setCurrentWidget(self.hint)
            return
        from ..puppet import acts
        if self._act_drag is None:
            self.act.show_act(acts.title(document, act) or tr('姿势'), (act['end_ms'] - act['start_ms']) / self._rate() / 1000,
                              act['strength'] * 100, self._held(act, record), editable)
        self.now.setCurrentWidget(self.act)

    def _bounds(self):
        return float(self.session.clip().source_in_ms), float(self.session.until())

    def _held(self, act, record) -> bool:
        """Whether it goes on until the next one or the clip's end."""
        from ..puppet import acts
        return act['end_ms'] >= acts.neighbours(record, act['id'], *self._bounds())[1] - 1

    def _changed(self, label, over, change):
        """``change(record, act)`` gives the record: shown while the number is dragged, written when it is let go."""
        session = self.session
        if self._act_drag is None:
            act = session.act()
            if act is None or not session.editable():
                self.show_moment()
                return
            self._act_drag = act, session.record()
        act, record = self._act_drag
        if not over:
            session.preview(change(record, act))
            self._ask()
            return
        self._act_drag = None
        self.act.seconds.lineEdit().setModified(False)
        self.act.percent.lineEdit().setModified(False)
        session.edit(label(act), lambda document, record: (document, change(record, act)))
        now = next((one for one in session.acts() if one['id'] == act['id']), None)
        if now is not None and not now['start_ms'] <= session.source_ms() < now['end_ms']:
            self._seek(now['start_ms'])         # made shorter than the playhead was far in: it stays in sight
        self.show_moment()

    def _name_of(self, act):
        from ..puppet import acts
        return acts.title(self.session.document(), act) or str(tr('姿势'))

    def _long(self, seconds, over):
        from ..puppet import acts
        length = max(LEAST_S, seconds) * 1000 * self._rate()
        self._changed(lambda act: tr('改「{name}」的长短', name=self._name_of(act)), over, lambda record, act: acts.timed(
            record, act['id'], act['start_ms'], act['start_ms'] + length, *self._bounds()))

    def _strong(self, percent, over):
        from ..puppet import acts
        self._changed(lambda act: tr('改「{name}」的明显程度', name=self._name_of(act)), over,
                      lambda record, act: acts.strengthened(record, act['id'], percent / 100))

    def after_menu(self):
        act = self.session.act()
        held = act is not None and self._held(act, self.session.record())
        return self._menu(self.act.after, [(False, tr('回到平常')), (True, tr('停着'))], held, self.hold)

    def hold(self, held):
        """It goes on until the next one or the clip's end, or it is as long as such a thing usually is."""
        from ..puppet import acts
        session, act = self.session, self.session.act()
        if act is None or held == self._held(act, session.record()):
            return
        last = acts.neighbours(session.record(), act['id'], *self._bounds())[1]
        usual = act['start_ms'] + (acts.FACE_MS if act.get('expression') else acts.POSE_MS)
        end = last if held else min(usual, max(act['start_ms'] + acts.LEAST_MS, last - 2 * acts.TAIL_MS))
        label = tr('「{name}」做完停着' if held else '「{name}」做完回到平常', name=self._name_of(act))
        session.edit(label, lambda document, record: (document, acts.timed(record, act['id'], act['start_ms'], end, *self._bounds())))
        if session.act() is None:
            self._seek(act['start_ms'])

    def _drop_act(self):
        act = self.session.act()
        if act is not None:
            self.session.remove_act(act['id'])

    # ---------------------------------------------------------------- menus
    def _menu(self, box, choices, chosen, take):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(box)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for what, words in choices:
            action = menu.addAction(words, lambda what=what: take(what))
            action.setCheckable(True)
            action.setChecked(what == chosen)
        return menu

    @staticmethod
    def _pop_up(box, menu):
        box.show_words(box.words, opened=True)
        menu.aboutToHide.connect(lambda: box.show_words(box.words, opened=False))
        menu.setMinimumWidth(box.width())
        menu.popup(box.mapToGlobal(box.rect().bottomLeft()))


def _scale(low, high, unit, decimals):
    """The same object for the same numbers: a line is set anew only when they are others."""
    key = low, high, unit, decimals
    if key not in _scales:
        _scales[key] = Scale(low, high, unit=unit, grain=10. ** -decimals, decimals=decimals)
    return _scales[key]


_scales = {}
