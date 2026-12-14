"""The 「木偶」 card of the 视频 page: the parts of the chosen clip's puppet in a list, and the numbers of the chosen one.

After the picture the user chose (``tmp/puppet-animation/m15-drafts/merged.png``). Parts are added on the picture only
(``puppet_canvas``); here they are chosen, named, switched off, deleted, told whom to follow, and tuned. What is shown
and every change go through the page's ``puppet_session``, so the picture, this card and the timeline have one choice
and one undo stack. The painted pieces are ``puppet_card_widgets``.

A character with layers, bones or parameters has two pages instead. The primary page is managed by ``puppet_stage_card``. The rig tab has
``rig_card``'s sections (``puppet_rig_card``) and this list and its details between them; it is built when it is first
opened. Her bones and parameters are no rows of the list. One of whom nothing can be adjusted by its place (a picture
with a few bones, most projects of other programs) begins there.

Until a clip with a puppet is chosen the page only gets an empty hidden widget and nothing of the puppets is imported.
The first such clip has the card built, a few milliseconds at a time between the window's own events, and with it the
session and the tools on the picture.

A slider writes once, when it is let go. While a bend pin's turn or size is dragged the picture shows it; a chain's
numbers are not shown on the way, because each place of the slider would need the sway of the whole clip again.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ..i18n import bind_text, tr, user_text
from ..playback.puppet_layer import has_puppet

# What a chain's numbers are called in an undo step.
TUNED = {'x': '调「{name}」', 'y': '调「{name}」', 'soft': '调「{name}」的柔软', 'bounce': '调「{name}」的回弹', 'wind': '调「{name}」的风', 'wind_left': '调「{name}」的风向',
         'depth': '调「{name}」的幅度', 'period': '调「{name}」的快慢', 'rotation': '转动「{name}」', 'scale': '缩放「{name}」'}
# The lines of the details in their order, and which a part has.
LINES = {'x': 'X', 'y': 'Y', 'soft': '柔软', 'bounce': '回弹', 'depth': '幅度', 'period': '一次', 'wind': '风', 'rotation': '转动', 'scale': '大小'}
CHAIN, BREATH, BEND = ('soft', 'bounce', 'wind'), ('depth', 'period'), ('x', 'y', 'rotation', 'scale')
DRIVES = ('wind', 'depth')
SHARES = {'soft', 'bounce', 'wind', 'depth'}        # stored 0..1, shown in per cent
BLOWS = {True: '往左', False: '往右'}


@dataclass
class _Drag:
    part: object                        # the ``rig.Part`` it is about
    field: str
    ms: int                             # the source time its key goes to
    before: float                       # the number shown when it began


class PuppetCard(QObject):
    """``build`` puts the holder into the page; ``refresh`` after the choice of a clip or an undo step."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.holder = self.card = self.session = self.editor = self.rig_card = self.stage = self.speech = None
        self.rig_open = False           # 「骨架和图层」 is turned up
        self._rigged = False            # what was shown last had a rig
        self.ready = False
        self.rows, self.lines = [], {}
        self._building = None           # the steps left of the first build
        self._steps = {}                # a character's page that is being built: {page: (its steps, the timer)}
        self._clip_id = self._seen = None
        self._told_of = None            # (clip id, part id) of the details
        self._bring, self._brought = False, None    # the card is to come into sight; where the page was scrolled for it
        self._open = None               # the id of the part whose tiles are shown
        self._folded = False            # ``show_own``
        self._drag = self._waiting = None
        self._shown_pack = ''
        self._step = QTimer(self, interval=0)
        self._step.timeout.connect(self._build_on)
        self._more = QTimer(self, interval=0, singleShot=True)
        self._more.timeout.connect(self._rows_on)
        self._soon = QTimer(self, interval=16, singleShot=True)
        self._soon.timeout.connect(self._show_waiting)
        self.pack_timer = QTimer(self, interval=1000)
        self.pack_timer.timeout.connect(self._look_for_pack)
        # An undo step that only changes the picture does not go through the page's summaries.
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(lambda *_: self.refresh())

    # ---------------------------------------------------------------- built when it is first needed
    def build(self, layout):
        """The empty holder, over 「变换」 among the clip's cards: with a puppet it is this card one wants."""
        self.holder = QWidget()
        self.holder.setObjectName('videoPuppetHolder')
        self.holder.hide()
        moves = self.page.video_motion_list
        layout.insertWidget(next(index for index in range(layout.count()) if (widget := layout.itemAt(index).widget()) is not None
                                 and widget.isAncestorOf(moves)), self.holder)
        yield

    def refresh(self):
        if self.holder is None or self.page.project is None:
            return
        _track, clip = self.page._selected_video_clip()
        if clip is None or not has_puppet(clip.effects):
            if self.ready:
                self._leave()
        elif self.ready:
            self.session.refresh()      # tells ``redraw`` when there is something new
            if self._clip_id is None:
                self.redraw()
        else:
            if self._building is None:
                self._building = self._construct()
            if not self._step.isActive():
                self._step.start()

    def _build_on(self):
        from ..design.gui_slices import GuiSlice
        if self.page.project is None:   # closed in the meantime
            self._step.stop()
            return
        piece = GuiSlice(6)
        try:
            while not piece.due():
                next(self._building)
        except StopIteration:
            self._step.stop()
            self._building, self.ready = None, True
            self.session.changed.connect(self.redraw)
            self.editor.rename_asked.connect(self.rename)
            self.redraw()
        except Exception:
            self._step.stop()
            self.holder = None          # the page goes on without the card: a build that broke off cannot be taken up again
            raise

    def _construct(self):
        """The session, the tools on the picture and the card, in short steps: a ``yield`` after each."""
        # One module at a time: they read others in, and the first puppet of a run pays for all of them.
        from ..puppet import physics  # noqa: F401
        yield
        from ..puppet import document  # noqa: F401
        yield
        from ..puppet import clip_binding  # noqa: F401
        yield
        from ..puppet import pose  # noqa: F401
        yield
        from ..puppet import rig  # noqa: F401
        yield
        from ..puppet import store  # noqa: F401
        yield
        from . import puppet_session
        yield
        self.session = puppet_session.of(self.page)
        yield
        from . import puppet_canvas_tools  # noqa: F401
        yield
        from .puppet_canvas import PuppetCanvasEditor
        yield
        self.editor = PuppetCanvasEditor(self.session)
        yield
        from ..design.soft_widgets import FoldCard, soft_label
        from . import puppet_card_widgets as pw, puppet_stage_widgets as sw
        yield
        from PySide6.QtWidgets import QButtonGroup, QCheckBox
        from .shape_card_widgets import PageTab, PageTrack
        self.auto_key = QCheckBox()
        self.auto_key.setObjectName('video_puppet_auto_key')
        bind_text(self.auto_key, '自动打帧')
        bind_text(self.auto_key, '关闭后，表情和姿势按表演片段记录', property='toolTip')
        self.auto_key.setChecked(self.session.auto_key)
        self.auto_key.toggled.connect(self.session.set_auto_key)
        actions = QWidget()
        tools = QHBoxLayout(actions)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.addWidget(self.auto_key)
        self.rig_button = pw.IconFlat(None, 'AI 绑骨与摆动链', 'fa5s.bone')
        self.rig_button.setObjectName('video_puppet_auto_rig')
        self.rig_button.clicked.connect(self.auto_rig)
        tools.addSpacing(8)
        tools.addWidget(self.rig_button)
        self.card = FoldCard(tr('木偶{label}', label=''), trailing=actions)
        self.track, self.tabs = PageTrack(), QButtonGroup(self)
        for i, (title, icon) in enumerate((('操控与关键帧', 'play'), ('骨骼与图层', 'shapes'))):
            tab = PageTab(self.track, title, icon)
            tab.setObjectName(f'video_puppet_tab_{i}')
            self.tabs.addButton(tab, i)
            self.track.row.addWidget(tab)
        self.tabs.idClicked.connect(lambda index: self._turn(bool(index)))
        self.card.body_layout.addWidget(self.track)
        self.her_name = sw.HeadName()
        self.her_name.hide()
        self.card.header.layout().insertWidget(2, self.her_name, 3)
        self.card.setObjectName('videoPuppetCard')
        self.card.setProperty('summaryWhenOpen', True)
        self.card.set_expanded(True, notify=False)              # shows the summary too now
        self.card.retranslate_ui = self.retranslate             # called by i18n when the language changes
        around = QVBoxLayout(self.holder)
        around.setContentsMargins(0, 0, 0, 0)
        around.addWidget(self.card)
        body = self.card.body_layout
        body.setSpacing(0)
        yield
        self.pack_row = QWidget()
        line = QHBoxLayout(self.pack_row)
        line.setContentsMargins(0, 0, 0, 8)
        line.setSpacing(8)
        self.pack_words = soft_label('木偶动画还没装好，画面先显示原图')
        self.pack_words.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.pack_button = pw.IconFlat(None, '安装', 'fa5s.download')
        self.pack_button.setObjectName('video_puppet_install')
        self.pack_button.setSizePolicy(pw.FIXED, pw.FIXED)
        self.pack_button.clicked.connect(self.ask_for_pack)
        line.addWidget(self.pack_words, 1)
        line.addWidget(self.pack_button)
        self.pack_row.hide()
        body.addWidget(self.pack_row)
        self.empty = soft_label('')
        self.empty.setStyleSheet('QLabel { font-size: 13px; }')
        self.empty.setContentsMargins(0, 2, 14, 4)
        self.empty.hide()
        body.addWidget(self.empty)
        yield
        from .puppet_rig_card import RigSections
        from .puppet_stage_card import StageCard
        yield
        self.stage, self.rig_card = StageCard(self), RigSections(self)
        body.addWidget(self.stage.widget)
        body.addWidget(self.rig_card.above)
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(3)
        body.addLayout(self.list)
        self.tiles = pw.SwayTiles()
        self.tiles.setObjectName('video_puppet_ways')
        self.tiles.chosen.connect(self._way_chosen)
        self.tiles.hide()
        self.list.addWidget(self.tiles)
        yield
        yield from self._construct_details(pw, body)
        from . import puppet_decompose                          # 「AI 拆层…」, while the puppet is one picture
        self.split_row = puppet_decompose.section(self)
        body.addWidget(self.split_row)
        yield
        if not self.rig_card.wanted():
            self._add_speech()
            yield
        body.addWidget(self.rig_card.below)
        if self.rig_card.wanted():
            yield from self.stage.construct()
        else:
            for _part in self.own_parts():
                self._add_row()
                yield
        self.retranslate()
        yield
        self.redraw()
        yield

    def _construct_details(self, pw, body):
        from ..design.soft_widgets import soft_label
        from .text_card_widgets import Segments
        self.details = QWidget()
        self.details.hide()
        body.addWidget(self.details)            # first: each piece put into it is dressed by the window's sheet in its own step
        stack = QVBoxLayout(self.details)
        stack.setContentsMargins(0, 9, 0, 0)
        stack.setSpacing(0)
        self.head = pw.DetailsHead()
        stack.addWidget(self.head)
        stack.addSpacing(2)
        for field, name in LINES.items():
            line = self.lines[field] = pw.NumberLine(None, name, pw.SCALES[field], keys=field in BEND + DRIVES)
            line.setObjectName(f'video_puppet_{field}')
            line.moved.connect(lambda field=field: self._moved(field))
            line.let_go.connect(lambda field=field: self._let_go(field))
            line.left.connect(self._show_moment)
            if line.key is not None:
                line.key.clicked.connect(lambda _on=False, field=field: self._key_clicked(field))
                self.key_menu(line, lambda field=field: f'{self.chosen().id}.{field}' if field in DRIVES
                              else f'pin:{self.chosen().pins[0]}.{field}')
            line.hide()
            stack.addWidget(line)
            self._dress(line)
            yield

        def row(name, widget):
            holder = QWidget()
            inside = QHBoxLayout(holder)
            inside.setContentsMargins(0, 2, 0, 2)
            inside.setSpacing(10)
            inside.addWidget(pw.Label(name))
            inside.addWidget(widget, 1)
            holder.setFixedHeight(max(33, widget.sizeHint().height() + 4))
            stack.addWidget(holder)
            return holder
        self.blow = Segments(None, ((True, '风往左吹'), (False, '风往右吹')), pw.draw_words(BLOWS))
        self.blow.setObjectName('video_puppet_blow')
        self.blow.chosen.connect(self._blow_chosen)
        self.blow_row = row('吹向', self.blow)
        self.still_note = soft_label('头、身体或整体动起来时才会摆')
        self.still_note.setContentsMargins(0, 2, 0, 4)
        stack.addWidget(self.still_note)
        self.baked_note = soft_label('摆动已经写成关键帧了。要再调手感，先恢复摆动。')
        self.baked_note.setContentsMargins(0, 2, 0, 4)
        stack.addWidget(self.baked_note)
        yield
        self.follow_box = pw.SwayBox(None, '它跟着谁一起动', 27)
        self.follow_box.setObjectName('video_puppet_follow')
        self.follow_box.clicked.connect(self._open_follow_menu)
        self.follow_row = row('跟着', self.follow_box)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 5, 0, 0)
        buttons.setSpacing(8)
        self.bake = pw.IconFlat(None, '烘焙为关键帧', 'fa5s.gem')
        self.bake.setObjectName('video_puppet_bake')
        self.bake.clicked.connect(self._bake_clicked)
        self.reset = pw.IconFlat(None, '回到原样', None, '去掉它的全部关键帧，回到画好时的样子')
        self.reset.setObjectName('video_puppet_reset')
        self.reset.clicked.connect(self._reset_clicked)
        self.remove = pw.BinButton()
        self.remove.setObjectName('video_puppet_remove')
        self.remove.clicked.connect(self._remove_clicked)
        for button in (self.bake, self.reset, self.remove):
            buttons.addWidget(button)
        stack.addLayout(buttons)
        yield

    def _add_row(self):
        from . import puppet_card_widgets as pw
        row = pw.PartRow()
        row.setObjectName(f'video_puppet_row_{len(self.rows)}')
        row.picked.connect(lambda: self._picked(row))
        row.name_asked.connect(lambda: self.rename(row.part.id))
        row.named.connect(lambda name: self._named(row.part, name))
        row.box.clicked.connect(lambda: self._box_clicked(row.part.id))
        row.eye.clicked.connect(lambda: self._eye_clicked(row))
        row.mini.sliderPressed.connect(lambda: self.session.select(row.part.id))
        row.mini.valueChanged.connect(lambda position: self._mini_moved(row, position))
        row.mini.sliderReleased.connect(lambda: self._mini_let_go(row))
        row.hide()
        self.rows.append(row)
        self.list.addWidget(row)
        self._dress(row)

    @staticmethod
    def _dress(widget):
        """Apply the window's style sheet now, not when all of them are shown at once."""
        for part in (widget, *widget.findChildren(QWidget)):
            part.ensurePolished()

    # ---------------------------------------------------------------- showing
    def _leave(self):
        """No clip with a puppet is chosen any more."""
        if self._clip_id is None:
            return
        self._stop_drag()
        self.rig_card.stop()
        self.stage.stop()
        self.close_tiles()
        self.editor.stop()
        self.holder.hide()
        self._back_up()
        self.pack_timer.stop()
        self._clip_id = self._seen = None

    def redraw(self):
        """What the session says now. Nothing is set again that is as it was: while only the playhead moves, the
        numbers at it."""
        session = self.session
        clip = session.clip()
        if clip is None:
            self._leave()
            return
        if clip.id != self._clip_id:
            if self._clip_id is not None:
                self.editor.stop()
            self._clip_id, self._rigged, self._bring = clip.id, False, True
            self._look_for_pack()
        rigged, self._rigged = self._rigged, self.rig_card.wanted()
        if self._rigged != rigged:
            self._first_page()
        seen = (clip.id, session.document(), session.record(), session.editable(), session.selected, session.layer,
                session.hidden_bones, session.place, self.rig_open, session.auto_key)
        if self._seen is None or any(a is not b and (isinstance(a, dict) or a != b) for a, b in zip(seen, self._seen)):
            self._seen = seen
            self._stop_drag()
            self._show_page()
            self._show_parts()
            self._show_details()
            self.rig_card.show()
            self._show_speech()
        self._show_moment()
        self.rig_card.show_moment()
        self.stage.show_moment()
        if self.ready:                  # at last: each piece shown on a page that is seen would be laid out by itself
            self.holder.show()
            if self._bring and not self._steps:
                self._bring = False
                QTimer.singleShot(0, self.card, self._into_sight)

    def _into_sight(self):
        """The card of a clip that was just chosen comes to the top of the page, unless all of it is in sight or the user
        has scrolled to some other place."""
        area = self._area(self.card)
        if area is None or area.widget() is None or not self.card.isVisibleTo(area) or not self.card.is_expanded():
            return
        bar, top = area.verticalScrollBar(), self.card.mapTo(area.widget(), QPoint()).y()
        if bar.value() in (0, self._brought) and top + self.card.height() > bar.value() + area.viewport().height():
            bar.setValue(max(0, top - 6))
            self._brought = bar.value()

    def _back_up(self):
        """The page where it was before the card came, if the user left it there."""
        area, brought, self._brought = self._area(self.card), self._brought, None
        if area is not None and brought and area.verticalScrollBar().value() == brought:
            area.verticalScrollBar().setValue(0)

    # ---------------------------------------------------------------- a character's two pages
    def daily(self) -> bool:
        """Whether the page of daily use is the one to show: a character's, unless 「改骨架」 is open."""
        return self.rig_card.wanted() and not self.rig_open

    def _first_page(self):
        """Where one begins with the puppet that has come, or has got its first bone."""
        self.rig_open = False
        if self._rigged:
            from ..puppet import anatomy
            self.rig_open = not anatomy.places(self.session.document())
            self.editor.show_tools(self.rig_open)

    def _show_page(self):
        rigged, document = self.rig_card.wanted(), self.session.document()
        # Keep the short controls page as compact as before. On the rig page the full
        # layer/bone count needs the space otherwise occupied by the two actions.
        actions = self.card.trailing
        if self.daily() and actions.parentWidget() is not self.card.header:
            self.card.body_layout.removeWidget(actions)
            self.card.header.layout().addWidget(actions)
            actions.show()
        elif not self.daily() and actions.parentWidget() is self.card.header:
            self.card.header.layout().removeWidget(actions)
            self.card.body_layout.insertWidget(0, actions, 0, Qt.AlignmentFlag.AlignRight)
            actions.show()
        self.track.setVisible(rigged)
        self.tabs.button(int(self.rig_open)).setChecked(True)
        self.auto_key.setChecked(self.session.auto_key)
        self.auto_key.setVisible(rigged)
        self.rig_button.setEnabled(self.session.editable() and document is not None)
        self.her_name.setVisible(self.daily())
        self.her_name.show_words(document['name'] if rigged else '')
        if self.rig_open and rigged:
            bind_text(self.card.title, '骨架和图层')
        else:
            bind_text(self.card.title, '木偶{label}', label='')
        self.card.setProperty('summaryWhenOpen', not self.daily())
        self.card.summary.setVisible(not self.daily())
        if self.daily() and not self.stage.ready:
            self._build_later(self.stage)
        self.stage.widget.setVisible(self.daily() and self.stage.ready)
        if self.daily():
            self.stage.show()

    def _build_later(self, page):
        """``page.construct()`` a few milliseconds at a time, then everything is shown again."""
        if not self.ready or page in self._steps:
            return
        steps, timer = page.construct(), QTimer(self, interval=0)
        self._steps[page] = steps, timer

        def on():
            from ..design.gui_slices import GuiSlice
            piece = GuiSlice(6)
            try:
                while self.page.project is not None and not piece.due():
                    next(steps)
                if self.page.project is not None:
                    return
            except StopIteration:
                pass
            except Exception:
                self._steps.pop(page)[1].stop()
                raise
            if self._steps.pop(page, None) is not None:
                timer.stop()
                timer.deleteLater()
                if self.page.project is not None:
                    self._built()
        timer.timeout.connect(on)
        timer.start()

    def _build_now(self, page):
        """What is left of it, at once."""
        found = self._steps.pop(page, None)
        if found is not None:
            found[1].stop()
            found[1].deleteLater()
        for _step in (found[0] if found is not None else () if page.ready else page.construct()):
            pass
        self._built()

    def _built(self):
        """A page has come: its words have the room they need, and it is shown."""
        self.retranslate()

    def auto_rig(self):
        from . import puppet_decompose
        clip = self.session.clip()
        if clip is not None and self.session.editable():
            puppet_decompose.open_dialog(self.page, clip.id, auto_rig=True)

    def open_rig(self):
        """「骨架和图层」: the bones, the layers, the pins and chains, the animations and the bare numbers; on the picture the
        tools for them."""
        self._turn(True)

    def close_rig(self):
        self._turn(False)

    def _turn(self, opened):
        self.keep_names()
        self.rig_open = opened
        self.editor.show_tools(opened)
        self.redraw()

    def _add_speech(self):
        """「跟着说话」 of one picture, under its list; a character has one line of it on her page."""
        from . import puppet_speech
        self.speech, body = puppet_speech.section(self), self.card.body_layout
        body.insertWidget(body.indexOf(self.split_row)+1, self.speech)

    def _show_speech(self):
        single = self.session.document() is not None and not self.rig_card.wanted()
        if single and self.speech is None:
            self._add_speech()
        if self.speech is not None:
            self.speech.setVisible(single)
            self.speech.refresh()

    def own_parts(self):
        """The pins and the sway chains."""
        return [part for part in self.session.parts() if part.kind not in ('bone', 'param')]

    def show_own(self, shown):
        """``rig_card`` folds the list of them, under a head it has over it."""
        if shown == self._folded:
            self._folded = not shown
            self._show_parts()
            self._show_details()

    def title(self, part):
        """The part's name, or what its kind is called."""
        from .puppet_canvas_tools import tool_name
        return part.name or str(tool_name(part.kind))

    def _said(self, part):
        """What stands in the part's row after its name."""
        from .puppet_card_widgets import WAYS
        if part.kind == 'chain':
            return tr('已变成关键帧') if part.baked else tr(WAYS[part.preset])
        if part.kind == 'fixed':
            return tr('钉住')
        return tr('{n} 个关键帧', n=len(part.key_times)) if part.key_times else tr('还没摆过')

    def _rows_on(self):
        if self._clip_id is not None:
            self._show_parts()

    def _show_parts(self):
        from ..design.gui_slices import GuiSlice
        session, piece = self.session, GuiSlice(6)
        parts, document, editable = self.own_parts(), session.document(), session.editable()
        if document is None:
            from ..puppet import store
            from .puppet_session import LOST
            bind_text(self.empty, LOST, folder=store.PROJECT_FOLDER)
            self.card.set_summary('')
        elif self.rig_card.wanted():
            bones = len(document.get('bones') or ())
            self.card.set_summary('{n} 根骨骼' if len(document['parts']) < 2 else '{layers} 个图层 · {n} 根骨骼' if bones else '{layers} 个图层',
                                  layers=len(document['parts']), n=bones)
        elif parts:
            self.card.set_summary('{n} 个部位', n=len(parts))
        else:
            bind_text(self.empty, '先用「固定钉」点住身体，再用「摆动链」沿头发画一笔，它就会摆。')
            self.card.set_summary('还没有部位')
        self.empty.setVisible(document is None or not parts and not self.rig_card.wanted())
        if self._folded or self.daily():
            parts = []
        if self._open is not None and (self._open != session.selected or not any(part.id == self._open for part in parts)):
            self._open = None
        while len(self.rows) < len(parts):
            if piece.due():
                self._more.start()
                break
            self._add_row()
        for row, part in zip(self.rows, parts):
            row.show_part(part, self.title(part), self._said(part), lit=part.id == session.selected,
                          opened=part.id == self._open, editable=editable)
            if part.kind == 'chain' and not part.baked:
                row.mini.show_position(self._position(part))
            if row.isHidden():
                row.show()
        for row in self.rows[len(parts):]:
            row.end_naming()
            row.hide()
        from .puppet_card_widgets import PartRow
        width = min(PartRow.WIDE, max([PartRow.NARROW, *(row.title_width() for row in self.rows[:len(parts)])]))
        for row in self.rows[:len(parts)]:
            row.set_name_width(width)
        self._show_tiles(editable)

    def _numbers(self, part):
        """{line: the number it shows} of a chain, and whether its wind blows to the left."""
        from ..puppet import rig
        felt = rig.feel_at(self.session.document(), self.session.record(), part.id, self.session.source_ms())
        wanted = BREATH if part.preset == 'breath' else CHAIN
        return {field: felt[field] * (100 if field in SHARES else 1) for field in wanted}, felt.get('wind_left', False)

    def _position(self, part):
        """Where the knob of the row's slider is: that of the first line of the details."""
        from .puppet_card_widgets import SCALES
        numbers, _left = self._numbers(part)
        field, number = next(iter(numbers.items()))
        scale = SCALES[field]
        return scale.position(round(number, scale.decimals))

    def _show_tiles(self, editable):
        row = next((row for row in self.rows if row.part is not None and row.part.id == self._open and not row.isHidden()), None)
        if row is None:
            self.tiles.hide()
            return
        if self.list.indexOf(self.tiles) != self.list.indexOf(row) + 1:
            self.list.removeWidget(self.tiles)
            self.list.insertWidget(self.list.indexOf(row) + 1, self.tiles)
        self.tiles.show_choice(row.part.preset, row.part.changed, editable)
        self.tiles.show()

    def chosen(self):
        """The chosen pin or chain, or None."""
        return next((part for part in self.own_parts() if part.id == self.session.selected), None)

    def _show_details(self):
        part, on = self.chosen(), self.session.editable()
        self.details.setVisible(part is not None and (part.kind in ('bend', 'position') if self.daily() else not self._folded))
        if part is None or self.details.isHidden():
            return
        from .puppet_card_widgets import PART_COLOURS
        if self._told_of != (self._clip_id, part.id):           # a number half typed was for the one before
            self._told_of = self._clip_id, part.id
            for line in self.lines.values():
                line.forget_typed()
        chain, numbers, left = part.kind == 'chain', {}, False
        self.head.show_part(self.title(part), PART_COLOURS[part.colour])
        if chain:
            numbers, left = self._numbers(part)
            self.head.show_note(tr('只改这一处'))
        elif part.kind != 'bend':
            self.head.show_note('')
        wanted = BEND if part.kind == 'bend' else ('x', 'y') if part.kind == 'position' else tuple(numbers)
        tunable = on and not part.baked
        for field, line in self.lines.items():
            line.setVisible(field in wanted)
            line.setEnabled(tunable)
            if field in numbers:
                line.show_value(numbers[field])
        windy = round(numbers.get('wind', 0)) > 0
        self.blow_row.setVisible(windy)
        self.blow.setEnabled(tunable)
        self.blow.set_value(left)
        self.still_note.setVisible(chain and not part.baked and 'wind' in numbers and not windy)
        self.baked_note.setVisible(part.baked)
        self.follow_row.setVisible(part.kind != 'fixed')
        self.follow_box.setEnabled(on)
        self.follow_box.show_words(self._followed(part))
        self.bake.setVisible(chain)
        self.bake.setEnabled(on)
        bind_text(self.bake, '恢复摆动' if part.baked else '烘焙为关键帧', property='words')
        self.bake.set_glyph('fa5s.wave-square' if part.baked else 'fa5s.gem')
        self.reset.setVisible(part.kind in ('bend', 'position'))
        self.reset.setEnabled(on and bool(part.key_times))
        self.remove.set_alone(part.kind == 'fixed')
        self.remove.setEnabled(on)

    def _show_moment(self):
        """What depends on the playhead: the numbers of a bend pin there, their diamonds and the time."""
        part = self.chosen()
        if part is not None and part.kind == 'chain' and not self.details.isHidden():
            field = 'depth' if part.preset == 'breath' else 'wind'
            line = self.lines[field]
            ms, record = self.session.source_ms(), self.session.record()
            from ..puppet import parameters
            keys = parameters.rows(parameters.channels(record).get(f'{part.id}.{field}'))
            if not self._drag and not line.typing():
                value = self._numbers(part)[0][field]
                line.show_value(value)
                if field == 'wind':
                    self.blow_row.setVisible(round(value) > 0)
                    self.still_note.setVisible(not part.baked and round(value) == 0)
            line.key.set_state('none' if not keys else 'on' if any(row[0] == ms for row in keys) else 'anim')
            return
        if part is None or part.kind not in ('bend', 'position') or self.details.isHidden():
            return
        from ..puppet import rig
        session, pin = self.session, part.pins[0]
        record, ms = session.record(), session.source_ms()
        self.head.show_note(self.said_time())
        own, keys = rig.own_values(session.document(), record, pin, ms), record.get('keys') or {}
        for field in BEND:
            line, rows = self.lines[field], keys.get(f'pin:{pin}.{field}')
            if self._drag is None or self._drag.field != field:
                if not line.typing():
                    line.show_value(own[field] * (100 if field == 'scale' else 1))
            line.key.set_state('none' if not rows else 'on' if any(row[0] == ms for row in rows) else 'anim')

    def said_time(self):
        """The moment the numbers shown belong to, beside the name of what they are about."""
        clip = self.session.clip()
        at = min(max(int(self.page.timeline.playhead_ms), int(clip.timeline_in_ms)), int(clip.timeline_out_ms) - 1)
        return tr('在 {time} 的样子', time=f'{at // 60000:02d}:{at // 1000 % 60:02d}.{at % 1000:03d}')

    # ---------------------------------------------------------------- the core pack
    def _pack(self):
        from ..local_models import optional_components
        from .puppet_entry import CORE
        try:
            return optional_components.status(CORE)
        except Exception:               # a broken registry: as if there were none, the button says why
            return 'unavailable'

    def _look_for_pack(self):
        """The line about the missing pack, while it is missing: it may come by another way than this card's button."""
        missing = self._pack() != 'ready'
        came = not missing and self.pack_timer.isActive()
        self.pack_row.setVisible(missing)
        if not missing:
            self.pack_timer.stop()
        elif not self.pack_timer.isActive():
            self.pack_timer.start()
        if came and self.page.project is not None:
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def ask_for_pack(self):
        """The offer the right-click menu makes."""
        clip = self.session.clip()
        self._look_for_pack()
        if clip is not None and self.pack_timer.isActive():     # with the pack there, the entry would make a puppet anew
            from . import puppet_entry
            puppet_entry.open_entry(self.page, clip.id)

    # ---------------------------------------------------------------- names, the eye, the ways to sway
    def _picked(self, row):
        part_id = row.part.id           # another part's once a name is kept and the rows are shown again
        self.keep_names()
        self.session.select(part_id)

    def keep_names(self):
        """A name half typed is kept: the rows and boxes do not take the keyboard, so its box cannot notice the click."""
        for row in self.rows:
            if row.naming is not None:
                row.naming.keep()
        self.rig_card.keep_name()
        self.stage.keep_name()

    def rename(self, part_id):
        """Write the part's name in its row; the picture asks for it too."""
        from .puppet_session import LOCKED
        session = self.session
        if all(part.id != part_id for part in session.parts()):
            return
        if self.rig_card.wanted():      # the names are written on the other page
            self.rig_open = True
            if not self.rig_card.ready:
                self._build_now(self.rig_card)
            self.redraw()
        if part_id.startswith('bone:'):
            self.to_the_page()
            self.rig_card.rename(part_id.partition(':')[2])
            return
        self.keep_names()
        session.select(part_id)
        if not session.editable():
            session.say(LOCKED)
            return
        self.to_the_page()
        self.rig_card.unfold_own()
        row = next((row for row in self.rows if row.part is not None and row.part.id == part_id and not row.isHidden()), None)
        if row is not None:
            row.start_naming()
            QTimer.singleShot(0, row, lambda: self.into_view(row))

    def to_the_page(self):
        """The card in sight: its page in front, itself open."""
        drawer = getattr(self.page, 'context_drawer', None)
        if drawer is not None and hasattr(self.page, 'video_transform_tab_index'):
            drawer.setCurrentIndex(self.page.video_transform_tab_index)
        self.card.set_expanded(True)

    @staticmethod
    def _area(widget):
        parent = widget.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        return parent

    @classmethod
    def into_view(cls, row):
        area = cls._area(row)
        if area is not None and row.isVisible():
            area.ensureWidgetVisible(row, 0, 60)

    def _named(self, part, name):
        from ..puppet import rig
        self.session.edit(tr('给「{name}」改名', name=self.title(part)),
                          lambda document, record: (rig.renamed(document, part.id, name), record))

    def _eye_clicked(self, row):
        from ..puppet import rig
        part = row.part
        label = tr('打开「{name}」' if part.off else '关掉「{name}」', name=self.title(part))
        if not self.session.edit(label, lambda document, record: (rig.switched(document, part.id, not part.off), record)):
            row.eye.setChecked(not part.off)

    def _box_clicked(self, part_id):
        if self._open == part_id:
            self.close_tiles()
        else:
            self.open_tiles(part_id)

    def open_tiles(self, part_id):
        """The ways to sway under the part's row; the part is chosen."""
        self.keep_names()
        self.session.select(part_id)
        if self.session.selected == part_id:
            self._open = part_id
            self._show_parts()

    def close_tiles(self):
        if self._open is not None:
            self._open = None
            self._show_parts()

    def _way_chosen(self, way):
        if way is None:                 # 自己调: the numbers are right below
            self.close_tiles()
        elif self._open is not None:
            self.take_preset(self._open, way)

    def take_preset(self, part_id, way):
        from ..puppet import rig
        from .puppet_card_widgets import WAYS
        self.session.edit(tr('换摆法：{name}', name=tr(WAYS[way])),
                          lambda document, record: (rig.with_preset(document, part_id, way), record))

    # ---------------------------------------------------------------- whom it follows
    def _raw(self, part):
        kind, _colon, own = part.id.partition(':')
        return next(item for item in self.session.document()['chains' if kind == 'chain' else 'pins'] if item['id'] == own)

    def _followed(self, part):
        target = next((other for other in self.session.parts() if other.id == part.follow), None)
        if target is None:
            return tr('谁也不跟')
        name = self.title(target)
        return name if self._raw(part).get('follow_by') == 'user' else tr('{name}（自动）', name=name)

    def followable(self, part_id):
        """[(part id, what it is called)] of the parts this one could follow."""
        from ..puppet import rig
        out = []
        for other in self.session.parts():
            if other.off or other.id == part_id or other.kind not in ('bend', 'position'):
                continue
            try:
                rig.following(self.session.document(), part_id, other.id)
            except rig.RigError:        # it follows this one already
                continue
            out.append((other.id, self.title(other)))
        return out

    def follow_menu(self):
        from ..design.studio_theme import create_studio_menu
        part = self.chosen()
        menu = create_studio_menu(self.follow_box)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for target, name in ((None, tr('谁也不跟')), *self.followable(part.id)):
            action = menu.addAction(name.replace('&', '&&') if target else name, lambda target=target: self.follow_part(target))
            if target:
                user_text(action)
            action.setCheckable(True)
            action.setChecked(target == part.follow)
        return menu

    def _open_follow_menu(self):
        if self.chosen() is None:
            return
        box = self.follow_box
        menu = self.follow_menu()
        box.show_words(box.words, opened=True)
        menu.aboutToHide.connect(lambda: box.show_words(box.words, opened=False))
        menu.setMinimumWidth(box.width())
        menu.popup(box.mapToGlobal(box.rect().bottomLeft()))

    def follow_part(self, target):
        from ..puppet import rig
        part = self.chosen()
        if part is None:
            return
        if target is None:
            label = tr('「{name}」谁也不跟', name=self.title(part))
        else:
            other = next(other for other in self.session.parts() if other.id == target)
            label = tr('「{name}」跟着「{other}」', name=self.title(part), other=self.title(other))
        self.session.edit(label, lambda document, record: (rig.following(document, part.id, target), record))

    # ---------------------------------------------------------------- the numbers
    def _mini_moved(self, row, position):
        """The row's short slider is the first line of the details."""
        if self.session.selected != row.part.id:                # moved with the keyboard
            self.session.select(row.part.id)
        self.lines[next(iter(self._numbers(row.part)[0]))].lead(position)
        if not row.mini.isSliderDown():
            self._mini_let_go(row)

    def _mini_let_go(self, row):
        if self._drag is not None:
            self._let_go(self._drag.field)
        else:
            self._show_parts()

    def _moved(self, field):
        """A number is being changed: the same number elsewhere on the card, and a bend pin on the picture."""
        line = self.lines[field]
        if self._drag is None:
            part = self.chosen()
            if part is None or not self.session.editable():
                return
            self._drag = _Drag(part, field, self.session.source_ms(), line.stored())
        drag = self._drag
        if drag.field in BEND:
            self._waiting = self._keyed(self.session.record(), drag, line.value())
            if not self._soon.isActive():
                self._soon.start()
        elif field == next(iter(self._numbers(drag.part)[0])):
            row = next(row for row in self.rows if row.part is not None and row.part.id == drag.part.id)
            if not row.mini.isSliderDown():
                row.mini.show_position(line.bar.value())

    def _show_waiting(self):
        if self._drag is not None and self._waiting is not None:
            self.session.preview(self._waiting)

    @staticmethod
    def _keyed(record, drag, value):
        from ..puppet import rig
        return rig.keyed(record, drag.part.pins[0], drag.ms, **{drag.field: value / 100 if drag.field == 'scale' else value})

    def _let_go(self, field):
        from ..puppet import rig
        drag, value = self._drag, self.lines[field].value()
        self._soon.stop()
        self._drag = self._waiting = None
        if drag is None:
            return
        written = False
        if value != drag.before:
            if field in BEND:
                def change(document, record):
                    return document, self._keyed(record, drag, value)
            else:
                def change(document, record):
                    stored = value / 100 if field in SHARES else value
                    return rig.tune(document, record, drag.part.id, drag.ms, **{field: stored})
            written = self.session.edit(tr(TUNED[field], name=self.title(drag.part)), change)
        if not written:                 # what is stored stands there again
            self.session.drop_preview()
            self._show_parts()
            self._show_details()
            self._show_moment()

    def _stop_drag(self):
        """What is being dragged is no longer what is shown: let it be."""
        if self._drag is None:
            return
        self._drag = self._waiting = None
        self._soon.stop()
        for line in self.lines.values():
            line.stop()
        for row in self.rows:
            row.mini.let_go()
        self.session.drop_preview()

    def _blow_chosen(self, left):
        from ..puppet import rig
        part = self.chosen()
        if part is not None and left != self._numbers(part)[1]:
            self.session.edit(tr(TUNED['wind_left'], name=self.title(part)),
                              lambda document, record: (rig.with_feel(document, part.id, wind_left=left), record))

    # ---------------------------------------------------------------- keys, baking, deleting
    def key_menu(self, line, channel_of):
        def open_menu(point):
            from ..design.studio_theme import create_studio_menu
            from ..puppet import parameters
            session = self.session
            if not session.editable():
                return
            channel, record, ms = channel_of(), session.record(), session.source_ms()
            channels = {channel} if isinstance(channel, str) else set(channel)
            keys = parameters.channels(record)
            times = [row[0] for name in channels for row in parameters.rows(keys.get(name))]
            menu = create_studio_menu(line.key)
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            for label, at in ((tr('上一个关键帧'), max((t for t in times if t < ms), default=None)),
                              (tr('下一个关键帧'), min((t for t in times if t > ms), default=None))):
                menu.addAction(label, lambda at=at: self.stage._seek(at) if session.record() is record else None).setEnabled(at is not None)

            def clear():
                if session.record() is record:
                    session.edit(tr('清除关键帧'), lambda doc, rec: (doc, parameters.without_channels(rec, channels.__contains__)))
            menu.addAction(tr('清除关键帧'), clear).setEnabled(bool(times))
            menu.popup(line.key.mapToGlobal(point))
        line.key.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        line.key.customContextMenuRequested.connect(open_menu)

    def _key_clicked(self, field):
        """Add the key of one number at the playhead, or take it away."""
        from ..puppet import rig
        part, ms = self.chosen(), self.session.source_ms()
        if part is None:
            return
        if field in DRIVES:
            self.session.edit(tr(TUNED[field], name=self.title(part)),
                              lambda doc, rec: (doc, rig.toggle_drive(doc, rec, [part.id], field, ms)))
            return
        pin = part.pins[0]
        channel = f'pin:{pin}.{field}'

        def change(document, record):
            keys = record.get('keys') or {}
            if not here:
                return document, rig.keyed(record, pin, ms, **{field: rig.own_values(document, record, pin, ms)[field]})
            left = rig.key_removed(dict(record, keys={channel: keys[channel]}), (pin,), ms)
            keys = {**{name: rows for name, rows in keys.items() if name != channel}, **(left.get('keys') or {})}
            return document, dict(left, keys=keys) if keys else left
        here = any(row[0] == ms for row in (self.session.record().get('keys') or {}).get(channel) or ())
        label = tr('删掉「{name}」的关键帧' if here else '给「{name}」打关键帧', name=self.title(part))
        if not self.session.edit(label, change):
            self._show_moment()

    def _bake_clicked(self):
        from . import puppet_bake
        part = self.chosen()
        if part is not None:
            (puppet_bake.restore if part.baked else puppet_bake.bake)(self.session, part.id)

    def _reset_clicked(self):
        from ..puppet import rig
        part = self.chosen()
        if part is not None:
            self.session.edit(tr('「{name}」回到原样', name=self.title(part)),
                              lambda document, record: (document, rig.cleared(document, record, part.id)))

    def _remove_clicked(self):
        part = self.chosen()
        if part is not None:
            self.session.remove(part.id)

    # ---------------------------------------------------------------- the language
    def retranslate(self):
        """Every word again, and the room the words of this language need."""
        from . import text_card_widgets as tw
        tw.retranslate(self.card)
        self.rig_card.retranslate()
        self.stage.retranslate()
        for line in (*self.lines.values(), *self.rig_card.number_lines(), *self.stage.number_lines()):
            line.number.say()
        tw.fit_words(self.card)
        if self.ready:
            self._seen = None
            self.redraw()
