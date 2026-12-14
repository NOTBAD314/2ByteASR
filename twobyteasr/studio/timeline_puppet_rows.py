"""The parts of a puppet as rows under its clip in the timeline: how each one moves, and its keys.

A puppet clip has an arrow before its name (``media_clip_folder.fold_rect``). Open, the clip's lane has a row for each
part under it, in the card's order: a chain's row shows how far its tip swings (``puppet_bake.sway``), a pin's row its
keys. Of a character with bones or parameters, which may have dozens, the bones and parameters come first, but only those
with keys and the chosen one, then its chains and the pins with keys (``_Puppet.listed``). Before them all it has the
rows of what it acts out and says (``timeline_puppet_acts``), and its clip is opened by itself when its first act is made
(``_meet``). One clip a track can be open; which are lives here only, not in the project, and is gone with it.

``of(timeline)`` gives the one ``PuppetRows``, made when a puppet clip is first drawn. With nothing open ``open`` (its
``_puppets_open``) is empty, the geometry asks nothing more and every picture and gesture is what it is without this
module. Open rows are part of the timeline's static picture: a change of theirs damages their own rectangle, an opened
or folded clip lays the timeline out again. Everything that points at a lane (drops, dragged clips, the razor) counts
the rows as the lane above them.

What Delete takes (``delete``; the page asks it first, with the rows folded too): the key chosen here (``chosen``); else
the act or the part chosen in the session, wherever that was, on the picture, in the card or here; else it is not for the
puppet. A click in the timeline that is not on the rows, the ruler or an edge ends that choice, and so does whatever else
is chosen in the timeline (``_follow``): the clip is still chosen, and is what Delete means then. Once a key, an act or a
part was deleted, Delete takes nothing until something is chosen again (``spent``): the clip would be next.

Times are the clip's source ms, as the puppet's keys have them; ``clip_time_mapper`` turns them into project time.
Keys move on the puppet's frames (``rig.frame_time``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from ..design.timeline_theme import mix
from ..design.typography import weighted_font
from ..i18n import tr
from ..playback.puppet_layer import KEY, has_puppet
from ..timeline.clip_time_mapper import project_to_source, source_to_project
from ..timeline.selection_scope import SelectionScope
from ..timeline.studio_clip_edit import video_track_locked
from . import puppet_session
from .media_clip_folder import clip_shape, fold_rect
from .puppet_canvas_tools import BOUND, PART_COLOURS, tool_name
from .shape_card_widgets import look as card_look
from .studio_track_header import CARD_INSET, header_card_color
from .timeline_puppet_acts import ACTS, ActRows, Strip, _Pull, strips

ROW = 20                    # px the row of a part is high; ``tall``
FOOT = 3                    # px under the last one, where the card of the track's head ends
MOST = 6                    # rows of one clip at once; the wheel shows the others
LEAST = 2                   # rows the timeline's minimum height counts: opening a clip must not push the picture out
SHARE, PICTURE = .45, 240   # of the workspace's height for the timeline at most, and px left to the picture, when rows
                            # ask for room: those of the default layout (``_apply_default_timeline_height``)
REACH = 8.                  # px beside a key that are still the key, and how far the playhead draws one
DRAG = 4.                   # px the hand moves before a key does
SWING = 6.                  # px the largest swing is drawn aside of the row's middle
STILL = .01                 # of the canvas' longer side: a chain that swings less is drawn smaller than SWING
BAND = 13.                  # px the bar between a pin's keys is high
DIAMOND = 9.                # px a side
MARKS = 7.                  # px between the small marks of a baked chain, at least
FRAME_MS = 16               # a dragged key is shown on the picture once in this time
DOT_LEFT, NAME_LEFT = 43., 60.
PASSING = ('razor', 'track_forward')        # tools that mean the clip's lane wherever they press on the rows


def tall(part) -> int:
    """Px the row of a part, of a ``Strip`` or of none is high."""
    return part.high if isinstance(part, Strip) else ROW


def _clear(colour, share) -> QColor:
    """``colour`` as a glass of that share."""
    glass = QColor(colour)
    glass.setAlphaF(share)
    return glass


@dataclass(eq=False)
class _Puppet:
    """A clip's puppet as the rows show it; another object when the record is another."""
    value: object           # ``effects['puppet']``, as it is stored
    record: dict
    document: dict | None   # None: its file cannot be read
    parts: list
    data: tuple             # what its curves were worked out from: the document, the performance data, the frame rate

    def listed(self, chosen) -> list:
        """What has a row while the part ``chosen`` (its id) is. Of a puppet with bones or parameters these are on top,
        under what it acts out and says; its pins have one, as they do, when there is something to see in it."""
        rigged = any(part.kind in BOUND for part in self.parts)
        shown = [part for part in self.parts if part.key_times or part.id == chosen
                 or (part.kind == 'chain' if rigged else part.kind not in BOUND)]
        return [*(strips(self.record) if rigged else ()), *sorted(shown, key=lambda part: part.kind not in BOUND)]


@dataclass
class _Drag:
    """A key under the hand."""
    track_id: str
    clip_id: str
    part_id: str
    start: int              # its time
    at: int                 # where it is now
    origin: QPointF
    grip: float             # px the pointer is right of the key
    moved: bool = False
    stuck: bool = False     # the track is locked: said once, and nothing moves


class _Curve(QObject):
    """The swing of one chain, as it was last told."""

    def __init__(self, rows, clip_id):
        super().__init__(rows)
        self.rows, self.clip_id = rows, clip_id
        self.values, self.first, self.peak = None, 0, 0.
        self.have = self.asked = None       # what ``values`` belong to, and what was asked for last

    def take(self, values):
        """``puppet_bake.sway``'s ``done``."""
        self.have = self.asked
        self.values = np.asarray(values, float) if values is not None and len(values) else None
        self.first = self.asked[1] if self.asked else 0
        self.peak = float(np.abs(self.values).max()) if self.values is not None else 0.
        if not self.rows.painting:
            self.rows.touch()


def of(timeline) -> PuppetRows:
    """The timeline's rows, made when they are first asked for."""
    if timeline.puppet_rows is None:
        timeline.puppet_rows = PuppetRows(timeline)
    return timeline.puppet_rows


class PuppetRows(QObject):
    """Which clips are open, their rows, and what the pointer does on them."""

    def __init__(self, timeline):
        super().__init__(timeline)
        self.timeline, self.page = timeline, timeline._fx_page
        self.open = timeline._puppets_open = {}     # track id -> clip id
        self.first = {}                             # track id -> the first row shown, of more than fit
        self.curves = {}                            # (clip id, part id) -> _Curve
        self.chosen = None                          # (clip id, part id, ms): the chosen key
        self.spent = None                           # the clip a key, an act or a part was deleted of, and nothing chosen since
        self._part = None                           # (clip id, part id or None, act id or None) as the session had them last
        self._bare, self._met = set(), set()        # clips seen without an act, and those that have had one: ``_meet``
        self._others = set()                        # ``_beside`` then
        self.drag = None
        self.painting = False
        self._known = {}                            # clip id -> _Puppet
        self._places = {}                           # clip id -> where it was last in its track's clips
        self._trail = None                          # (from, to) of the chosen key's last move: undo takes it back
        self._seen = self._laid = None
        self._held = self._over = self._turned_now = False
        self._named = None                          # the part on whose name the clip's menu is asked for
        self._divided = None                        # the workspace's sizes before the rows had more room made
        self._turned = 0.
        self.acts = ActRows(self)
        self._later = QTimer(self, singleShot=True, interval=0)     # laid out again when a clip closed by itself
        self._later.timeout.connect(self._lay_out)
        self._opening = QTimer(self, singleShot=True, interval=0)   # a clip opens by itself when the change is done
        self._opening.timeout.connect(self._open_chosen)
        self._show = QTimer(self, singleShot=True, interval=FRAME_MS, timerType=Qt.TimerType.PreciseTimer)
        self._show.timeout.connect(self._preview)
        undo = self.page.undo_stack
        self.session.changed.connect(self.look)
        self.session.picked.connect(self._picked)
        getattr(undo, 'inspectorIndexChanged', undo.indexChanged).connect(self.look)
        for told in (timeline.video_clip_selected, timeline.segment_selection_changed, timeline.transition_selected,
                     timeline.subtitle_layer_changed):
            told.connect(self.look)
        timeline.selection_count_changed.connect(self._counted)

    @property
    def session(self):
        return puppet_session.of(self.page)

    # ---------------------------------------------------------------- what is open
    def fold(self, track_id, clip_id) -> bool:
        """Whether this clip is open."""
        return self.open.get(track_id) == clip_id

    def toggle(self, track_id, clip_id):
        if self.fold(track_id, clip_id):
            self._close(track_id)
            self._lay_out()
            return
        if track_id in self.open:
            self._close(track_id)
        self.open[track_id] = clip_id
        found = self._puppet(track_id)
        if found is not None:
            self._choose(found[0], found[1])
        self.first.pop(track_id, None)      # the part chosen on another clip may have been looked for in this one
        self._lay_out()
        self._show_chosen()

    def _meet(self):
        """The chosen clip has got its first act or keys: it is opened, once; folded by hand it stays folded."""
        clip = self.session.clip()
        if clip is None or clip.id in self._met:
            return
        record = self.session.record()
        if not record.get('acts') and not record.get('keys'):
            self._bare.add(clip.id)
            return
        self._met.add(clip.id)
        if clip.id in self._bare and clip.id not in self.open.values():
            self._opening.start()

    def _open_chosen(self):
        clip = self.session.clip()
        track = next((track for track in self.timeline.project.video_tracks if any(other is clip for other in track.clips)),
                     None) if clip is not None and self.timeline.project is not None else None
        if track is None or self.fold(track.id, clip.id) or self.drag is not None:
            return
        if track.id in self.open:
            self._close(track.id)
        self.open[track.id] = clip.id
        self._lay_out()
        self._show_chosen()

    def leave(self):
        """Another project, or none: everything is folded."""
        if self.drag is not None:
            self._put_back()
        self.let_go()
        self._seen = self.spent = self._part = None
        self._bare, self._met = set(), set()
        self._opening.stop()
        for track_id in list(self.open):
            self._close(track_id)
        if self._divided is not None:
            self._divider_moved()

    def _make_room(self):
        """Move the divider under the picture up until every row has room, at most to where the default layout puts it."""
        divider = getattr(self.page, 'workspace_splitter', None)
        if divider is None or divider.count() != 2:
            return
        above, below = divider.sizes()
        timeline = self.timeline
        layout = timeline.parentWidget().layout()
        layout.invalidate()
        beside = layout.totalMinimumSize().height() - timeline.minimumHeight()      # the bars over the timeline
        needed = timeline.height() + sum(sum(rows) + FOOT for rows in self._wanted().values()) - self._spare()
        px = min(needed + beside - below, round((above + below) * SHARE) - below, above - PICTURE)
        if px > 0:
            if self._divided is None:
                self._divided = above, below
                divider.splitterMoved.connect(self._divider_moved)
            divider.setSizes([above - px, below + px])

    def divided(self) -> list:
        """The workspace's sizes as the user has them: those from before the rows had more room made. The project keeps
        these; opened again its clips are folded."""
        return self.page.workspace_splitter.sizes() if self._divided is None else list(self._divided)

    def _divider_moved(self, *_):
        """By hand: it stays there when the rows are folded."""
        self._divided = None
        self.page.workspace_splitter.splitterMoved.disconnect(self._divider_moved)

    def _give_room_back(self):
        if self._divided is not None:
            sizes = self._divided
            self._divider_moved()
            self.timeline.parentWidget().layout().activate()    # its minimum is lower again from now on
            self.page.workspace_splitter.setSizes(list(sizes))

    def _close(self, track_id):
        clip_id = self.open.pop(track_id, None)
        self.first.pop(track_id, None)
        self._known.pop(clip_id, None)
        self._places.pop(clip_id, None)
        for key in [key for key in self.curves if key[0] == clip_id]:
            self.curves.pop(key).deleteLater()
        if self.chosen is not None and self.chosen[0] == clip_id:
            self.let_go()
        if self.drag is not None and self.drag.clip_id == clip_id:
            self._put_back()

    def _puppet(self, track_id):
        """(track, clip, its _Puppet) of the open clip of a track; None when it is gone or no puppet any more."""
        project, clip_id = self.timeline.project, self.open.get(track_id)
        track = next((track for track in project.video_tracks if track.id == track_id), None) if project else None
        if track is None:
            return None
        at = self._places.get(clip_id, 0)
        if at >= len(track.clips) or track.clips[at].id != clip_id:
            at = self._places[clip_id] = next((at for at, clip in enumerate(track.clips) if clip.id == clip_id), len(track.clips))
        clip = track.clips[at] if at < len(track.clips) else None
        if clip is None or not has_puppet(clip.effects):
            return None
        value = clip.effects[KEY]
        known = self._known.get(clip_id)
        if known is None or known.value is not value:
            from ..puppet import rig, store
            from ..puppet.clip_binding import binding, frame_rate, performance_digest
            record = binding(clip.effects)
            if record is None:
                return None
            if known is not None and known.record['doc'] == record['doc']:
                document = known.document
            else:
                try:
                    document = store.get_document(record['doc'])
                except (store.PuppetStoreError, ValueError, OSError):
                    document = None
            known = self._known[clip_id] = _Puppet(
                value, record, document, [] if document is None else rig.parts(document, record, rig.GROUPS),
                (record['doc'], performance_digest(record), frame_rate(record)))
        return track, clip, known

    def _opened(self) -> dict:
        """{track id: ``_puppet``}; a clip that was moved to another track is found there, any other that is not on
        its track as a puppet is folded."""
        found, gone = {}, []
        for track_id in self.open:
            one = self._puppet(track_id)
            if one is None:
                gone.append(track_id)
            else:
                found[track_id] = one
        for track_id in gone:
            clip_id = self.open.get(track_id)
            if clip_id is None:
                continue
            project = self.timeline.project
            place = next((track.id for track in (project.video_tracks if project else ()) if track.id not in self.open
                          and any(clip.id == clip_id and has_puppet(clip.effects) for clip in track.clips)), None)
            if place is None:
                self._close(track_id)
            else:
                del self.open[track_id]
                self.open[place] = clip_id
                self.first[place] = self.first.pop(track_id, 0)
                found[place] = self._puppet(place)
            self._later.start()
        return found

    # ---------------------------------------------------------------- room
    def _wanted(self) -> dict:
        """{track id: how high the rows are that its puppet would have with all the room there is}."""
        wanted = {}
        for track_id, (_track, clip, known) in self._opened().items():
            parts = self._listed(clip, known)[:MOST]
            if parts or not known.parts:  # keep the empty hint only for a puppet with no parts
                wanted[track_id] = tuple(tall(part) for part in parts or [None])
        return wanted

    def _listed(self, clip, known) -> list:
        return known.listed(self._selected(clip))

    def _spare(self) -> int:
        """Px there are for rows when the subtitles and the waveforms are as low as they go."""
        timeline = self.timeline
        return (timeline._canvas_bottom() - timeline.RULER_HEIGHT - timeline._subtitle_minimum_height()
                - timeline._pinned_bottom_height(minimum=True) + self.least())

    def least(self) -> int:
        """Px of rows the timeline's minimum height counts."""
        return sum(sum(rows[:LEAST]) + FOOT for rows in self._wanted().values())

    def room(self) -> dict:
        """{track id: px of rows under its lane}: at most ``MOST`` rows, fewer while the timeline is too low."""
        wanted = self._wanted()
        given = {track_id: min(LEAST, len(rows)) for track_id, rows in wanted.items()}
        spare, grown = self._spare() - self.least(), True
        while grown:
            grown = False
            for track_id, rows in wanted.items():
                if given[track_id] < len(rows) and rows[given[track_id]] <= spare:
                    spare -= rows[given[track_id]]
                    given[track_id] += 1
                    grown = True
        return {track_id: sum(rows[:given[track_id]]) + FOOT for track_id, rows in wanted.items()}

    def block(self, track_id) -> QRectF:
        """All rows under a lane; empty without any."""
        lane, room = self.timeline._video_track_rects().get(track_id), self.timeline._puppet_room().get(track_id)
        if lane is None or not room:
            return QRectF()
        return QRectF(0, lane.bottom(), self.timeline.width() + self.timeline._render_extra_px, room - FOOT)

    def rows(self, track_id) -> list:
        """[(``rig.Part`` or ``Strip``, its row)] as they are shown, top to bottom; [(None, row)] for a puppet without
        parts."""
        found, block = self._opened().get(track_id), self.block(track_id)
        if found is None or block.isEmpty():
            return []
        parts, shown, top = self._listed(*found[1:]), [], block.top()
        for part in parts[self._first(track_id, parts, block.height()):] or [None]:
            if top + tall(part) > block.bottom() + .5:
                break
            shown.append((part, QRectF(0, top, block.width(), tall(part))))
            top += tall(part)
        return shown

    def _first(self, track_id, parts, px) -> int:
        """The first of the rows shown in ``px``: turned no further than until the last one is there."""
        last = len(parts)
        while last and tall(parts[last - 1]) <= px:
            px -= tall(parts[last - 1])
            last -= 1
        return min(max(0, self.first.get(track_id, 0)), last)

    def boxes(self) -> list:
        """What the rows cover right of the names, for the static picture's fast paths."""
        left, right = self.timeline.TRACK_HEADER_WIDTH, self.timeline._content_right()
        return [QRect(left, box.top(), right - left, box.height())
                for box in (self.block(track_id).toAlignedRect() for track_id in self.open) if not box.isEmpty()]

    def touch(self, part_id=None):
        """Draw the rows again, or those of one part, and nothing else."""
        timeline = self.timeline
        with timeline._in_picture(timeline._picture_view()):
            for track_id in list(self.open):
                for rect in [self.block(track_id)] if part_id is None else [
                        rect for part, rect in self.rows(track_id) if part is not None and part.id == part_id]:
                    box = rect.toAlignedRect() & timeline._picture_rect()
                    if not box.isEmpty():
                        timeline.update(box)

    def _lay_out(self):
        """The rows take more or less room than they did."""
        self._seen, self._laid = self._state(), self._wanted()
        self.timeline._apply_track_heights_changed()
        if self._laid:
            self._make_room()
        else:
            self._give_room_back()

    # ---------------------------------------------------------------- what changes it
    def _selected(self, clip):
        """The part chosen in the session, when its clip is this one."""
        chosen = self.session.clip() if clip.id == self.timeline.selected_video_clip_id else None
        return self.session.selected if chosen is not None and chosen.id == clip.id else None

    def _acting(self, clip):
        """The act chosen in the session, when its clip is this one."""
        chosen = self.session.clip() if clip.id == self.timeline.selected_video_clip_id else None
        return self.session.acting if chosen is not None and chosen.id == clip.id else None

    def _state(self):
        project = self.timeline.project
        return [(track_id, clip.id, known, (self._selected(clip), self._acting(clip)), video_track_locked(project, track),
                 track.enabled, clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms,
                 clip.playback_rate, self.acts._mouth(clip))
                for track_id, (track, clip, known) in self._opened().items()]

    def look(self, *_):
        """Something may be different. Called for every step of the playhead while the film plays: nothing is drawn
        again that is as it was."""
        self._follow()
        self._meet()
        if not self.open:
            return
        before, self._seen = self._seen, self._state()
        drag = self.drag
        if drag is not None:
            found = self._puppet(drag.track_id)
            there = (self.acts.holds(drag, found) if isinstance(drag, _Pull)
                     else found is not None and drag.start in self._times(found[2], drag.part_id))
            if not there or not self._holds(drag):
                self._put_back()            # a step back in the middle of a drag, or another clip was chosen
        if self.chosen is not None:
            self._follow_trail()
            if not self.stands():
                self.let_go()
        if self._seen == before:
            return
        chosen = [row[3] for row in self._seen]
        if before is None or chosen != [row[3] for row in before]:
            self._show_chosen()
        if self._wanted() != self._laid:
            self._lay_out()
        else:
            self.touch()

    def _show_chosen(self):
        """Scroll the chosen part, or the acts when one is chosen, into view."""
        for track_id, (_track, clip, known) in self._opened().items():
            part_id = ACTS.id if self._acting(clip) is not None else self._selected(clip)
            parts = self._listed(clip, known)
            index = next((index for index, part in enumerate(parts) if part.id == part_id), None)
            px = self.timeline._puppet_room().get(track_id, 0) - FOOT
            if index is not None and px > 0:
                first = min(self._first(track_id, parts, px), index)
                while first < index and sum(map(tall, parts[first:index + 1])) > px:
                    first += 1
                self.first[track_id] = first

    # ---------------------------------------------------------------- what Delete means
    @staticmethod
    def _times(known, part_id) -> tuple:
        return next((part.key_times for part in known.parts if part.id == part_id), ())

    def stands(self) -> bool:
        """Whether the chosen key is there, where the clip shows it, and the only thing that is chosen besides its clip
        and its part."""
        if self.chosen is None or self.timeline.project is None:
            return False
        clip_id, part_id, ms = self.chosen
        track_id = next((track_id for track_id, open_id in self.open.items() if open_id == clip_id), None)
        found = self._puppet(track_id)
        return (found is not None and found[1].source_in_ms <= ms < found[1].source_out_ms
                and ms in self._times(found[2], part_id) and self._selected(found[1]) == part_id
                and not self.timeline._unified_selection and not self._beside())

    def _beside(self) -> set:
        """What is chosen in the timeline besides the clip, but for the caption, which goes with the film."""
        timeline = self.timeline
        single = (('gap', timeline.selected_gap), ('transition', timeline.selected_transition_id),
                  ('track', timeline.selected_track_header),
                  ('translation', timeline.active_subtitle_layer == 'translation'))
        return {*((kind, what) for kind, what in single if what),
                *(('clip', other) for other in set(timeline.selected_segment_ids) - {timeline.selected_video_clip_id}),
                *(('sound', other) for other in timeline.selected_audio_clip_ids)}

    def _follow(self):
        """What became of the chosen part or act since the last look: it is gone, with nothing else chosen in its place,
        so it was deleted, here, in the card or on the picture; or something else was chosen after it. What was chosen
        before it does not count: the part is the later choice."""
        session, clip, before, beside = self.session, self.session.clip(), self._part, self._beside()
        part = None if clip is None else (clip.id, session.selected, session.acting)
        new, self._part, self._others = beside - self._others, part, beside
        if part == before:
            if new:
                self._other()
            return
        gone = before is not None and part == (before[0], None, None) and (
            before[1] is not None and all(other.id != before[1] for other in session.parts())
            or before[2] is not None and all(act['id'] != before[2] for act in session.acts()))
        if gone:
            self._spend(part[0])
        elif part is None or part[0] != self.spent or part[1:] != (None, None):
            self._spend(None)

    def _picked(self):
        """A part or an act was chosen, whatever else had been."""
        self._others = self._beside()
        self._spend(None)

    def _counted(self, clips):
        """Several clips are chosen at once, or none."""
        if clips:
            self._other()
        self.look()

    def _other(self):
        """Something else is chosen in the timeline: neither a key, an act nor a part is what Delete means now."""
        self.let_go()
        self._spend(None)
        if self.session.selected is not None:
            self.session.select(None)
        if self.session.acting is not None:
            self.session.select_act(None)

    def _spend(self, clip_id):
        if self.spent != clip_id:
            self.spent = clip_id
            self.touch()                    # ``aimed``

    def _holds(self, drag) -> bool:
        """Whether the clip of the key under the hand is the one the session writes into."""
        clip = self.session.clip()
        return clip is not None and clip.id == drag.clip_id

    def _take(self, clip_id, part_id, ms):
        if self.chosen is None:
            QApplication.instance().focusChanged.connect(self._focus_moved)
        if self.chosen != (clip_id, part_id, ms):
            self.chosen, self._trail = (clip_id, part_id, ms), None
            self.touch()

    def let_go(self):
        """No key is chosen any more."""
        if self.chosen is not None:
            self.chosen = self._trail = None
            QApplication.instance().focusChanged.disconnect(self._focus_moved)
            self.touch()

    def _focus_moved(self, _old, now):
        # None: a menu is open, or another window is in front; the key is what it was when they are gone.
        if now is not None and now is not self.timeline:
            self.let_go()

    def _follow_trail(self):
        """After a step back or forth over the chosen key's move it is the same key at its other time."""
        clip_id, part_id, ms = self.chosen
        if self._trail is None or ms not in self._trail:
            return
        other = self._trail[0] if ms == self._trail[1] else self._trail[1]
        known = self._known.get(clip_id)
        times = () if known is None else self._times(known, part_id)
        if ms not in times and other in times:
            self.chosen = clip_id, part_id, other

    def delete(self) -> bool:
        """Delete was pressed: True when it was for the puppet. The chosen key, act or part is gone then, or refused to
        go; or one has just gone, and the clip is not next."""
        session = self.session
        session.refresh()                   # the session and the rows are told of a choice a moment later than it is made
        self.look()
        if self.drag is not None:
            return True                     # it is under the hand
        if self.chosen is not None:         # ``look`` let go of one that is not there
            self._remove_key()
            return True
        if session.acting is not None:
            self._remove_act(session.acting)
            return True
        if self.spent is not None:
            session.say('先点一下要删的部位或片段，再按 {key}', key=self.timeline._delete_key_text())
            return True
        if session.selected is None:
            return False
        self._remove_part(session.selected)
        return True

    def _remove_key(self):
        from ..puppet import rig
        clip_id, part_id, ms = self.chosen
        if self.session.edit(
                tr('删掉「{name}」的关键帧', name=self._name(part_id)),
                lambda document, record: (document, rig.key_removed(record, rig.part_of(document, record, part_id), ms))):
            self.let_go()
            self._spend(clip_id)

    def _remove_part(self, part_id):
        self.session.remove(part_id)
        self.session.refresh()              # it is not the chosen one any more: ``_follow``

    def _remove_act(self, act_id):
        self.session.remove_act(act_id)
        self.session.refresh()

    def _name(self, part_id) -> str:
        return next((self.title(part) for part in self.session.parts() if part.id == part_id), '')

    @staticmethod
    def title(part) -> str:
        """The part's name, or what its kind is called."""
        return part.name or str(tool_name(part.kind))

    # ---------------------------------------------------------------- where things are
    def arrow(self, track, clip) -> QRectF:
        """Where the clip's arrow is; empty when there is none."""
        timeline, row = self.timeline, self.timeline._video_track_rects().get(track.id)
        left, right = timeline._time_to_x(clip.timeline_in_ms), timeline._time_to_x(clip.timeline_out_ms)
        if row is None or not has_puppet(clip.effects) or right < timeline.TRACK_HEADER_WIDTH or left > timeline._content_right():
            return QRectF()
        shape = clip_shape(left, right, row.top() + 4, row.height() - 8, timeline.TRACK_HEADER_WIDTH, timeline._content_right())
        return fold_rect(shape.body, timeline.TRACK_HEADER_WIDTH, timeline._content_right())

    def _arrow_at(self, point):
        """(track, clip) whose arrow is under ``point``."""
        timeline = self.timeline
        if timeline.project is None or not timeline.TRACK_HEADER_WIDTH <= point.x() <= timeline._content_right():
            return None
        row = next(((track_id, rect) for track_id, rect in timeline._video_track_rects().items() if rect.contains(point)), None)
        track = next((track for track in timeline.project.video_tracks if row is not None and track.id == row[0]), None)
        clip = None if track is None else timeline._video_clip_at(track.id, timeline._x_to_time(point.x()))
        if clip is None or not self.arrow(track, clip).adjusted(-3, -3, 2, 3).contains(point):
            return None
        return track, clip

    def _row_at(self, point):
        """(track, clip, its _Puppet, the part or None, its row) under ``point``."""
        if point.x() > self.timeline._content_right():
            return None
        for track_id, found in self._opened().items():
            if self.block(track_id).contains(point):
                rows = self.rows(track_id)          # the last one reaches down to the end of them all
                return next(((*found, part, rect) for part, rect in rows if rect.contains(point)),
                            (*found, *rows[-1]) if rows else None)
        return None

    def over(self, point) -> bool:
        """Whether ``point`` is on the rows."""
        return any(self.block(track_id).contains(QPointF(point)) for track_id in self.open)

    def key_x(self, clip, ms):
        """Where a key at this source time stands; None when the clip does not show that moment."""
        if not clip.source_in_ms <= ms < clip.source_out_ms:
            return None
        at = source_to_project(clip, ms)
        return None if at is None else self.timeline._time_to_x(at)

    def _key_at(self, clip, part, x):
        """The part's key under ``x``: the nearest one. The keys of a baked chain are nothing to take: ``rig`` refuses."""
        if part.baked:
            return None
        near = [(abs(at - x), ms) for ms in part.key_times if (at := self.key_x(clip, ms)) is not None and abs(at - x) <= REACH]
        return min(near)[1] if near else None

    # ---------------------------------------------------------------- the pointer
    def _choose(self, track, clip):
        """The clip is chosen, as by a click on it, and nothing else is."""
        timeline = self.timeline
        timeline.setFocus(Qt.FocusReason.MouseFocusReason)
        if (timeline.selected_video_track_id, timeline.selected_video_clip_id, set(timeline.selected_segment_ids)) == (
                track.id, clip.id, {clip.id}) and timeline.active_subtitle_layer == 'original' and not (
                timeline._unified_selection or timeline.selected_audio_clip_ids or timeline.selected_ids
                or timeline.selected_gap or timeline.selected_track_header or timeline.selected_transition_id):
            return
        if timeline.active_subtitle_layer == 'translation':
            timeline.set_selected('')
        timeline.set_subtitle_layer('original')
        timeline.selected_gap = timeline.selected_track_header = None
        timeline.selected_transition_id = timeline.selected_audio_track_id = ''
        timeline._unified_selection = False
        timeline.selected_audio_clip_ids.clear()
        timeline.selection_count_changed.emit(0)
        timeline.selected_video_track_id = track.id
        timeline.video_track_action_requested.emit(track.id, 'select')
        timeline.selected_ids.clear()
        timeline.selection_scope = SelectionScope.empty()
        timeline.selection_changed.emit(set())
        timeline.selected_video_clip_id = timeline.selected_segment_id = clip.id
        timeline.selected_segment_ids = {clip.id}
        timeline.segment_selected.emit(clip.id)
        timeline.segment_selection_changed.emit({clip.id})
        timeline.video_clip_selected.emit(track.id, clip.id)
        timeline.update()

    def _seek(self, clip, ms):
        at = source_to_project(clip, ms)
        if at is not None:
            self.timeline.seek_requested.emit(self.timeline._bounded_time_ms(at) / 1000.)

    def press(self, event) -> bool:
        """A button went down anywhere on the timeline; True when it was on an arrow or on a row."""
        timeline, button, point = self.timeline, event.button(), event.position()
        if self.drag is not None:
            return True
        if event.buttons() & ~button:
            return False                    # another button is down: a gesture is under way
        turned, self._turned_now = self._turned_now, False
        self._held = turned and event.type() == QEvent.Type.MouseButtonDblClick
        if self._held:
            return True                     # the second half of a double click on an arrow: the lanes have moved since
        if button == Qt.MouseButton.MiddleButton or point.y() < timeline.RULER_HEIGHT:
            return False                    # the view or the playhead moves: nothing is chosen
        if button == Qt.MouseButton.LeftButton and (hit := self._arrow_at(point)) is not None:
            self.let_go()
            self._quiet()
            timeline.setFocus(Qt.FocusReason.MouseFocusReason)
            self.toggle(hit[0].id, hit[1].id)
            self._held = self._turned_now = True
            return True
        hit = self._row_at(point) if self.open else None
        if (hit is None or button not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton)
                or timeline.tool_mode in PASSING and point.x() >= timeline.TRACK_HEADER_WIDTH):
            higher = (hit is None and button == Qt.MouseButton.LeftButton       # a lane's edge: nothing is chosen there
                      and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                      and timeline._track_resize_target_at(point.toPoint()) is not None)
            if not higher:
                self._other()
            return False
        self._held = True
        track, clip, _known, part, _row = hit
        if isinstance(part, Strip):
            self.acts.press(hit, event)
            return True
        key = None if part is None or point.x() < timeline.TRACK_HEADER_WIDTH else self._key_at(clip, part, point.x())
        if key is None:
            self.let_go()
        self._choose(track, clip)
        if part is None:
            self._other()
            return True
        self.session.select(part.id)
        if key is not None:
            self._take(clip.id, part.id, key)
        if key is not None and button == Qt.MouseButton.LeftButton:
            self.drag = _Drag(track.id, clip.id, part.id, key, key, QPointF(point), point.x() - self.key_x(clip, key))
            timeline.interaction_changed.emit(True)
        return True

    def move(self, event) -> bool:
        timeline, drag = self.timeline, self.drag
        if drag is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._drag_to(event.position(), event.modifiers())
            else:
                self.cancel()               # let go of outside the window
            return True
        if self._held and event.buttons() != Qt.MouseButton.NoButton:
            return True                     # it was pressed on a row: nothing there is dragged
        if event.buttons() != Qt.MouseButton.NoButton or timeline._pointer_owns_view():
            return False
        point = event.position()
        arrow, hit = self._arrow_at(point), None
        if arrow is None and self.open:
            hit = self._row_at(point)
            if hit is not None and timeline.tool_mode in PASSING and point.x() >= timeline.TRACK_HEADER_WIDTH:
                hit = None
        if arrow is None and hit is None:
            if self._over:
                self._over = False
                timeline.setToolTip('')
            return False
        self._over = True
        self._quiet()
        shape = Qt.CursorShape.PointingHandCursor
        if arrow is not None:
            timeline.setToolTip(tr('收起木偶的部位') if self.fold(arrow[0].id, arrow[1].id) else tr('展开木偶的部位'))
        else:
            _track, clip, _known, part, _row = hit
            words = '' if part is None else self.title(part)
            if isinstance(part, Strip):
                shape = Qt.CursorShape.ArrowCursor
            if isinstance(part, Strip) and point.x() >= timeline.TRACK_HEADER_WIDTH:
                shape, words = self.acts.hover(hit, point.x())
            elif point.x() >= timeline.TRACK_HEADER_WIDTH:
                key = None if part is None else self._key_at(clip, part, point.x())
                shape, words = Qt.CursorShape.ArrowCursor, ''
                if key is not None:
                    shape = Qt.CursorShape.SizeHorCursor
            timeline.setToolTip(words)
        timeline.setCursor(shape)
        return True

    def _quiet(self):
        """What the pointer lit beside the rows is out."""
        timeline = self.timeline
        if timeline._hover_header_action is not None:
            before, timeline._hover_header_action = timeline._hover_header_action, None
            timeline._update_header_hover(before, None)
        if getattr(timeline, '_resize_hover', None) is not None or getattr(timeline, '_media_edge_hover', None) is not None:
            timeline._resize_hover = timeline._media_edge_hover = None
            QWidget.update(timeline)
        if timeline._track_resize_hover_target:
            timeline._track_resize_hover = False
            timeline._track_resize_hover_kind = timeline._track_resize_hover_target = ''
            QWidget.update(timeline)
        timeline._clear_razor_preview()

    def release(self, event) -> bool:
        drag = self.drag
        if drag is None:
            held, self._held = self._held, False
            return held
        if event.button() != Qt.MouseButton.LeftButton:
            return True
        self._held = False
        found = self._puppet(drag.track_id)
        if isinstance(drag, _Pull):
            self._end_drag()
            if self.acts.holds(drag, found) and self._holds(drag):
                self.acts.dropped(drag, *found[1:])
            else:
                self.session.drop_preview()
                self.touch(ACTS.id)
            return True
        moved, at = drag.moved and not drag.stuck, drag.at
        self._end_drag()
        if found is None or not self._holds(drag):
            self.session.drop_preview()
            self.touch()
        elif not drag.moved:
            self._seek(found[1], drag.start)
        elif moved and at != drag.start:
            self._write(drag, at)
        else:
            self.session.drop_preview()
            self.touch()
        return True

    def _write(self, drag, at):
        from ..puppet import rig
        self._take(drag.clip_id, drag.part_id, at)
        self._trail = drag.start, at
        if not self.session.edit(
                tr('移动「{name}」的关键帧', name=self._name(drag.part_id)),
                lambda document, record: (document, rig.key_moved(record, rig.part_of(document, record, drag.part_id),
                                                                  drag.start, at))):
            if self.chosen is not None:
                self._take(drag.clip_id, drag.part_id, drag.start)
        self.touch()

    def _end_drag(self):
        self.drag = None
        self._show.stop()
        self.timeline.interaction_changed.emit(False)

    def _put_back(self):
        """The key or the block under the hand is where it was."""
        self._end_drag()
        self.session.drop_preview()
        self.touch()

    def cancel(self) -> bool:
        """Esc: a key or a block under the hand goes back; without one the chosen key is let go of. False: neither was
        there. The part and the act stay chosen: the clip is, too, and would be what Delete means instead."""
        if self.drag is not None:
            self._put_back()
            return True
        if self.chosen is None:
            return False
        stood = self.stands()
        self.let_go()
        return stood

    # ---------------------------------------------------------------- dragging a key
    def _drag_to(self, point, modifiers):
        drag = self.drag
        if not drag.moved:
            if abs(point.x() - drag.origin.x()) < DRAG:
                return
            drag.moved = True
            if not self.session.editable():
                drag.stuck = True
                self.session.say(puppet_session.LOCKED)
        found = self._puppet(drag.track_id)
        if drag.stuck or found is None:
            return
        if isinstance(drag, _Pull):
            if self.acts.holds(drag, found) and self.acts.pull(
                    drag, found, point.x(), bool(modifiers & Qt.KeyboardModifier.AltModifier)):
                self.touch(ACTS.id)
                if not self._show.isActive():
                    self._show.start()
            return
        at = self._place(found[1], found[2], drag, point.x() - drag.grip, bool(modifiers & Qt.KeyboardModifier.AltModifier))
        self.timeline.setCursor(Qt.CursorShape.SizeHorCursor)
        if at != drag.at:
            drag.at = at
            self.touch(drag.part_id)
            if not self._show.isActive():
                self._show.start()

    def _place(self, clip, known, drag, x, free) -> int:
        """The time of a dragged key with its middle at ``x``: that of a frame the clip shows, at least one frame from
        the part's other keys, and the playhead's when it is near and snapping is on (``free``: not now)."""
        from ..puppet import rig
        from ..puppet.picture import frame_index
        timeline, fps = self.timeline, known.data[2]
        width = max(1, timeline._content_right() - timeline.TRACK_HEADER_WIDTH)
        at = timeline.visible_start_ms + (x - timeline.TRACK_HEADER_WIDTH) * timeline.visible_duration_ms / width
        if (timeline.snap_enabled and not free and clip.timeline_in_ms <= timeline.playhead_ms < clip.timeline_out_ms
                and abs(at - timeline.playhead_ms) <= REACH * timeline.visible_duration_ms / width):
            at = timeline.playhead_ms
        at = min(max(round(at), clip.timeline_in_ms), clip.timeline_out_ms - 1)
        first, last = int(clip.source_in_ms), max(int(clip.source_in_ms), int(clip.source_out_ms) - 1)
        frame = lambda ms: frame_index(ms, fps)
        others = [ms for ms in self._times(known, drag.part_id) if ms != drag.start]
        low = max([frame(first), *(frame(ms) + 1 for ms in others if ms < drag.start)])
        high = min([frame(last), *(frame(ms) - 1 for ms in others if ms > drag.start)])
        wanted = min(max(frame(project_to_source(clip, at)), low), high)
        if low > high or wanted == frame(drag.start):
            return drag.start
        return min(max(rig.frame_time(known.record, wanted * 1000 / fps), first), last)

    def _preview(self):
        """The picture with the key where the hand has it."""
        from ..puppet import rig
        drag, session = self.drag, self.session
        if isinstance(drag, _Pull):
            self.acts.preview(drag)
            return
        record, document = session.record(), session.document()
        if drag is None or document is None or self._selected_part(drag.part_id) is None:
            return
        if drag.at == drag.start:
            session.drop_preview()
        else:
            session.preview(rig.key_moved(record, self._selected_part(drag.part_id), drag.start, drag.at))

    def _selected_part(self, part_id):
        return next((part for part in self.session.parts() if part.id == part_id), None)

    # ---------------------------------------------------------------- the wheel and the menus
    def wheel(self, event, delta) -> bool:
        """The plain wheel over the rows of a clip that has more than are shown: the next ones."""
        if event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return False
        hit = self._row_at(event.position())
        if hit is None:
            return False
        track_id, parts = hit[0].id, self._listed(*hit[1:3])
        px = self.block(track_id).height()
        if sum(map(tall, parts)) <= px:
            return False
        self._turned -= delta / (ROW if event.angleDelta().isNull() else 120)
        steps, first = math.trunc(self._turned), self._first(track_id, parts, px)
        self._turned -= steps
        self.first[track_id] = first + steps
        self.first[track_id] = self._first(track_id, parts, px)
        if self.first[track_id] != first:
            self.touch()
        return True

    def menu(self, event) -> bool:
        """The right button on a row: a key's or a block's own menu, beside the blocks the faces to put there, anywhere
        else the clip's, on a name with the part's end in it."""
        point = QPointF(event.pos())
        hit = self._row_at(point) if self.open else None
        if hit is None:
            return False
        track, clip, _known, part, _row = hit
        strip = isinstance(part, Strip)
        if strip and self.acts.menu(hit, event):
            return True
        key = None if strip or part is None or point.x() < self.timeline.TRACK_HEADER_WIDTH else self._key_at(clip, part, point.x())
        self._choose(track, clip)
        if key is None:
            if part is not None and not strip and point.x() < self.timeline.TRACK_HEADER_WIDTH:
                self.session.select(part.id)
                self._named = part.id
            try:
                self.timeline.video_track_menu_requested.emit(track.id, clip.id, event.globalPos())
            finally:
                self._named = None
            return True
        self.session.select(part.id)
        self._take(clip.id, part.id, key)
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.page)
        menu.addAction(tr('删掉这个关键帧'), lambda: self.stands() and self._remove_key()).setEnabled(self.session.editable())
        menu.addAction(tr('跳到这里'), lambda: self._seek(clip, key))
        menu.exec(event.globalPos())
        menu.deleteLater()
        return True

    def _chain_control(self, menu, part_id):
        """An unbaked chain can be tuned from its row without leaving the timeline."""
        from PySide6.QtWidgets import QInputDialog
        from ..puppet import rig
        from .puppet_card import LINES, TUNED
        part = next((item for item in self.session.parts() if item.id == part_id), None)
        if part is None or part.baked:
            return
        clip = self.session.clip()
        field = 'depth' if part.preset == 'breath' else 'wind'
        label = tr(LINES[field])
        ms = self.session.source_ms()
        before = round(100 * rig.feel_at(self.session.document(), self.session.record(), part_id, ms)[field])

        def tune():
            value, ok = QInputDialog.getInt(self.page, self.title(part), label + ' (%)', before,
                                            0, 50 if field == 'depth' else 100)
            if ok and value != before and self.session.clip() is clip and self.session.selected == part_id:
                self.session.edit(tr(TUNED[field], name=self.title(part)),
                                  lambda doc, record: rig.tune(doc, record, part_id, ms, **{field: value / 100}))

        menu.addAction(f'{label}  {before}%…', tune).setEnabled(self.session.editable())

    def add_to_menu(self, menu):
        """The clip's menu is being made: asked for on a part's name it can take the part away, too."""
        part_id = self._named
        if part_id is not None:
            if part_id.startswith('chain:'):
                self._chain_control(menu, part_id)
            taken = menu.addAction(tr('「{name}」回到原样' if part_id.startswith('param:') else '删掉「{name}」', name=self._name(part_id)),
                                   lambda: self.session.selected == part_id and self._remove_part(part_id))
            taken.setEnabled(self.session.editable())
            menu.addSeparator()

    # ---------------------------------------------------------------- painting
    def paint(self, painter, palette):
        """The rows of every open clip, names and all, into the timeline's static picture."""
        timeline = self.timeline
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.painting = True
        try:
            for track_id, (track, clip, known) in self._opened().items():
                block = self.block(track_id)
                if block.isEmpty() or not timeline._patch_intersects(block):
                    continue
                selected, shown, edge = self._selected(clip), self._dragged(track_id, clip), timeline.TRACK_HEADER_WIDTH
                aimed = self.chosen is None and self.spent is None      # Delete takes the part that is chosen
                for part, rect in self.rows(track_id):
                    # A patch reaches a pixel further than what is copied from it: not a reason to draw the next row.
                    chosen, inner = part is not None and part.id == selected, rect.adjusted(0, 2, 0, -2)
                    if timeline._patch_intersects(inner.intersected(QRectF(0, inner.top(), edge, rect.height()))):
                        self._paint_name(painter, palette, part, rect, chosen, aimed)
                    lane = QRectF(edge, rect.top(), max(0., timeline._content_right() - edge), rect.height())
                    if not timeline._patch_intersects(lane.intersected(inner)):
                        continue
                    painter.save()
                    painter.setClipRect(lane, Qt.ClipOperation.IntersectClip)
                    painter.setOpacity(1. if track.enabled else .5)
                    if isinstance(part, Strip):
                        self.acts.paint(painter, palette, shown, known, part, rect)
                    else:
                        self._paint_row(painter, palette, track, clip, shown, known, part, rect, chosen, aimed)
                    painter.restore()
                self._paint_position(painter, palette, track_id, self._listed(clip, known), block)
        finally:
            self.painting = False
            painter.restore()

    def _dragged(self, track_id, clip):
        """The clip as a drag of it has it, while it stays on its lane."""
        from .timeline_lane_target import painting_snapshot
        snapshot = painting_snapshot(self.timeline._clip_drag)
        return next((other for track in (snapshot[0] if snapshot else ()) if track.id == track_id
                     for other in track.clips if other.id == clip.id), clip)

    @staticmethod
    def dot(rect) -> QPointF:
        """The middle of the dot in a row's name."""
        return QPointF(DOT_LEFT + 4.5, rect.center().y())

    def _paint_name(self, painter, palette, part, rect, chosen, aimed):
        width = self.timeline.TRACK_HEADER_WIDTH
        cell = QRectF(CARD_INSET + 10, rect.top() + .5, width - 2 * CARD_INSET - 17, rect.height() - 1)
        painter.save()
        painter.setClipRect(QRectF(0, rect.top(), width, rect.height()), Qt.ClipOperation.IntersectClip)
        card = header_card_color(palette)
        if chosen:
            colours = card_look()
            painter.setPen(QPen(QColor(palette.clip_selected_border), 2) if aimed else QPen(mix(colours.selected, colours.g, .6), 1))
            painter.setBrush(QColor(colours.selected))
            painter.drawRoundedRect(cell.adjusted(1, 1, -1, -1) if aimed else cell.adjusted(.5, .5, -.5, -.5), 6, 6)
        else:
            painter.setPen(QPen(mix(card, palette.grid_major, .35), 1))
            painter.drawLine(QPointF(cell.left() + 4, rect.top() + .5), QPointF(cell.right() - 4, rect.top() + .5))
        if part is not None:
            if part.off:
                painter.setOpacity(.45)
            painter.setPen(Qt.PenStyle.NoPen)
            if isinstance(part, Strip):
                self.acts.paint_icon(painter, palette, part, self.dot(rect))
            else:
                painter.setBrush(QColor(PART_COLOURS[part.colour]))
                painter.drawEllipse(self.dot(rect), 4.5, 4.5)
            font = QFont(painter.font())
            font.setPointSizeF(8.5)
            font.setItalic(False)
            weighted_font(font, 700)
            painter.setFont(font)
            painter.setPen(QColor(palette.header_name if part.name else palette.header_letter))
            room = width - CARD_INSET - 16 - NAME_LEFT
            painter.drawText(QRectF(NAME_LEFT, rect.top(), room, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             QFontMetricsF(font).elidedText(self.title(part), Qt.TextElideMode.ElideRight, room))
        painter.restore()

    def _paint_position(self, painter, palette, track_id, parts, block):
        """Beside the names: which of more rows than fit are shown."""
        whole = sum(map(tall, parts))
        if whole <= block.height():
            return
        x, height = self.timeline.TRACK_HEADER_WIDTH - 11., block.height() - 6
        painter.setPen(Qt.PenStyle.NoPen)
        for colour, top, share in ((mix(palette.header, palette.header_letter, .2), 0., 1.),
                                   (mix(palette.header, palette.header_letter, .75), sum(map(
                                       tall, parts[:self._first(track_id, parts, block.height())])) / whole, block.height() / whole)):
            painter.setBrush(QColor(colour))
            painter.drawRoundedRect(QRectF(x, block.top() + 3 + top * height, 3, share * height), 1.5, 1.5)

    def _paint_row(self, painter, palette, track, stored, clip, known, part, rect, chosen, aimed):
        """``clip``: ``stored`` as it is shown now (``_dragged``)."""
        timeline = self.timeline
        left, right = timeline._time_to_x(clip.timeline_in_ms), timeline._time_to_x(clip.timeline_out_ms)
        start = max(float(timeline.TRACK_HEADER_WIDTH), left)
        lane = QRectF(start, rect.top(), max(0., timeline._content_right() - start), ROW - 1)
        painter.fillRect(lane, _clear(palette.track_alternate, .5))         # the time grid is seen through it
        if chosen:
            painter.fillRect(lane, _clear(palette.clip_selected_border, .16))
            if aimed:                               # a line around it, as around everything Delete takes
                edge = timeline._content_right() + 10.
                painter.setPen(QPen(QColor(palette.clip_selected_border), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(QRectF(QPointF(max(start - 10, left) + 1, rect.top() + 1),
                                               QPointF(min(edge, right) - 1, rect.bottom() - 2)), 4, 4)
        if part is None:
            painter.setPen(QColor(palette.header_letter))
            font = QFont(painter.font())
            font.setPointSizeF(8.5)
            painter.setFont(font)
            painter.drawText(rect.adjusted(start + 8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             self._why_none(known))
            return
        colour = QColor(PART_COLOURS[part.colour])
        if not palette.dark:
            colour = mix(colour, palette.clip_text, .18)        # the pale colours are lost on a pale lane
        if part.off:
            painter.setOpacity(painter.opacity() * .45)
        if part.kind == 'chain':
            if part.baked:
                self._paint_marks(painter, clip, part, rect, colour)
                return
            self._paint_line(painter, track, stored, clip, known, part, rect, colour, left, right)
        self._paint_keys(painter, palette, clip, part, rect, colour)

    @staticmethod
    def _why_none(known):
        if known.document is not None:
            return tr('还没有部位')
        from ..puppet.store import PROJECT_FOLDER
        return tr(puppet_session.LOST, folder=PROJECT_FOLDER)

    def _paint_line(self, painter, track, stored, clip, known, part, rect, colour, left, right):
        """The chain's swing, or a faint band until it is known."""
        curve = None if part.off else self._curve(track, stored, known, part)
        if curve is None or curve.values is None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_clear(colour, .12))
            painter.drawRoundedRect(QRectF(left, rect.center().y() - BAND / 2, right - left, BAND), 4, 4)
            return
        size = max(known.document['canvas']['width'], known.document['canvas']['height'])
        for left, right in self._spans(left, right, rect):
            points = self.line(clip, curve, known.data[2], size, left, right)
            if len(points) < 2:
                continue
            painter.save()
            painter.setClipRect(QRectF(left, rect.top(), right - left, ROW), Qt.ClipOperation.IntersectClip)
            painter.setOpacity(painter.opacity() * (.85 if curve.have == curve.asked else .35))
            # bevelled: a round join is drawn twice where the line turns, seen as a tick at every crest
            painter.setPen(QPen(colour, 2., Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.BevelJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.translate(0, rect.center().y() - .5)
            painter.drawPolyline(QPolygonF(points))
            painter.restore()

    def _curve(self, track, clip, known, part):
        """The part's curve, asked for when it is not that of the clip's data and frames. The same question at every
        repaint is one question (``puppet_bake.sway``)."""
        from . import puppet_bake
        first, last = puppet_bake.shown_frames(self.timeline.project, track, clip, known.data[2])
        curve = self.curves.get((clip.id, part.id))
        if curve is None:
            curve = self.curves[clip.id, part.id] = _Curve(self, clip.id)
        wanted = known.data, first, last
        if curve.have != wanted or curve.asked != wanted:
            curve.asked = wanted
            puppet_bake.sway(clip.effects, part.id, first, last, curve.take, owner=(clip.id, part.id))
        return curve

    def _spans(self, left, right, rect) -> list:
        """[(left, right)] of a row that are being drawn now: all that is seen, or less of it in a patch."""
        timeline = self.timeline
        left, right = max(left, float(timeline.TRACK_HEADER_WIDTH)), min(right, float(timeline._content_right()))
        region = timeline._static_patch_region
        if region is None:
            return [(left, right)] if right > left else []
        found = []
        row = QRectF(left, rect.top() + 2, max(0., right - left), ROW - 4).toAlignedRect()
        for box in sorted(region & QRegion(row), key=QRect.left):
            if found and box.left() <= found[-1][1]:
                found[-1][1] = max(found[-1][1], min(right, box.left() + box.width()))
            else:
                found.append([max(left, box.left()), min(right, box.left() + box.width())])
        return found

    def line(self, clip, curve, fps, size, left=-math.inf, right=math.inf) -> list:
        """The points of a curve in the view, or what is between ``left`` and ``right`` of it: at most one a column of
        pixels, about a middle of 0. ``size``: the canvas' longer side. With many frames a column the columns show
        their highest and their lowest in turn, so a fast swing stays as wide as it is."""
        timeline = self.timeline
        rate = float(clip.playback_rate or 1.)
        pixels = (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) / max(1, timeline.visible_duration_ms)   # a ms
        step = 1000 / fps / rate * pixels                       # px a frame
        origin = timeline._time_to_x(clip.timeline_in_ms) - clip.source_in_ms / rate * pixels + curve.first * step
        left = max(float(timeline.TRACK_HEADER_WIDTH), timeline._time_to_x(clip.timeline_in_ms), left - 4)
        right = min(float(timeline._content_right()), timeline._time_to_x(clip.timeline_out_ms), right + 4)
        count, scale = len(curve.values), -SWING / max(curve.peak, STILL * size)
        if right <= left or not count:
            return []
        if step >= 1:
            low, high = max(0, math.floor((left - origin) / step)), min(count - 1, math.ceil((right - origin) / step))
            return [QPointF(origin + index * step, curve.values[index] * scale) for index in range(low, high + 1)]
        columns = np.arange(math.floor(left), math.ceil(right) + 1)
        frames = np.ceil((columns - origin) / step).astype(int)
        kept = (frames[:-1] < count) & (frames[1:] > 0) & (frames[1:] > frames[:-1])
        starts, ends = np.clip(frames[:-1][kept], 0, count), np.clip(frames[1:][kept], 0, count)
        points = []
        for column, start, end in zip(columns[:-1][kept], starts, ends):
            if end > start:
                held = curve.values[start:end]
                value = (held.max() if column % 2 else held.min()) if end - start > 4 else held[(end - start) // 2]
                points.append(QPointF(column + .5, value * scale))
        return points

    def _paint_marks(self, painter, clip, part, rect, colour):
        """A chain turned into keys: a small mark where its keys are, as many as there is room for."""
        shown = [x for x in (self.key_x(clip, ms) for ms in part.key_times) if x is not None]
        if not shown:
            return
        every = max(1, math.ceil(MARKS * (len(shown) - 1) / max(1., shown[-1] - shown[0])))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_clear(colour, .8))
        for x in shown[::every]:
            if -5 < x < self.timeline._content_right() + 5:
                self._diamond(painter, QPointF(x, rect.center().y()), 4.)

    def _paint_keys(self, painter, palette, clip, part, rect, colour):
        drag = self.drag
        moving = drag if drag is not None and (drag.clip_id, drag.part_id) == (clip.id, part.id) else None
        times = [moving.at if moving is not None and ms == moving.start else ms for ms in part.key_times]
        places = [(ms, x) for ms in times if (x := self.key_x(clip, ms)) is not None]
        middle = rect.center().y() - .5
        if part.kind != 'chain' and len(times) > 1 and times[0] < clip.source_out_ms and times[-1] >= clip.source_in_ms:
            ends = [self.key_x(clip, min(max(ms, clip.source_in_ms), clip.source_out_ms - 1)) for ms in (times[0], times[-1])]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_clear(colour, .26))
            painter.drawRoundedRect(QRectF(ends[0], middle - BAND / 2, ends[1] - ends[0], BAND), 4, 4)
        chosen = None
        if moving is not None:
            chosen = moving.at
        elif self.chosen is not None and self.chosen[:2] == (clip.id, part.id):
            chosen = self.chosen[2]
        painter.setBrush(colour)
        painter.setPen(Qt.PenStyle.NoPen)
        before = None
        for ms, x in places:
            if ms != chosen and (before is None or x - before >= 1.5) and -8 < x < self.timeline._content_right() + 8:
                self._diamond(painter, QPointF(x, middle), DIAMOND)
                before = x
        x = next((x for ms, x in places if ms == chosen), None)
        if x is not None:
            painter.setPen(QPen(QColor(palette.clip_text), 1.8))
            self._diamond(painter, QPointF(x, middle), DIAMOND + 1)

    @staticmethod
    def _diamond(painter, middle, side):
        painter.save()
        painter.translate(middle)
        painter.rotate(45)
        painter.drawRoundedRect(QRectF(-side / 2, -side / 2, side, side), min(2., side / 4), min(2., side / 4))
        painter.restore()
