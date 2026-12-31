"""The parts of a puppet as rows under its clip (``studio/timeline_puppet_rows.py``): the real timeline of a Studio
page, offscreen, with a fake engine and a stand-in for the sway curves."""
from __future__ import annotations

import ast
import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QMouseEvent, QPainter, QPaintEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu

from twobyteasr.local_models import optional_components
from twobyteasr.puppet import rig, store
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.studio import puppet_bake, puppet_session
from twobyteasr.studio.puppet_canvas_tools import PART_COLOURS
from twobyteasr.studio.puppet_commands import set_puppet_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_selection import ClipSelection

from . import puppet_fakes
from .puppet_fakes import quiet_hooks  # noqa: F401
from .studio_layers import select
from .test_puppet_card import rigged
from .test_puppet_project import data_root, page as fresh_page  # noqa: F401
from .test_timeline_static_damage import _picture
from .test_w2e_object_mask_and_tracking import await_gui

ROOT = Path(__file__).resolve().parents[1]
LEFT, RIGHT, MIDDLE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton
NONE, ALT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.AltModifier
PRESS, MOVE, RELEASE = QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseMove, QMouseEvent.Type.MouseButtonRelease
TWICE = QMouseEvent.Type.MouseButtonDblClick
ROW, FOOT = 20, 3
TURN = 'pin:q2.rotation'            # the head's keys in ``rigged``: 0, 400 and 800 ms, 25 frames a second


def previewed(page):
    """The dragged key is shown: a display frame later, or more on a busy machine."""
    await_gui(lambda: bool(page._video_effects_preview_overrides))


class Swings:
    """Stands in for ``puppet_bake.sway``: keeps what was asked until ``answer``."""

    def __init__(self):
        self.asked, self.waiting, self.at_hand = [], {}, False

    def __call__(self, given, part, first, last, done, *, owner=None):
        assert owner is not None
        self.asked.append((part, first, last, owner))
        self.waiting[owner] = first, last, done
        if self.at_hand:
            self.answer()

    def answer(self, curve=lambda frame: 10 * math.sin(frame / 3)):
        waiting, self.waiting = self.waiting, {}
        for first, last, done in waiting.values():
            done(None if curve is None else [curve(frame) for frame in range(first, last + 1)])


@pytest.fixture(autouse=True)
def around(monkeypatch):
    """The pack is there, the engine is a fake one."""
    monkeypatch.setattr(optional_components, 'status', lambda _component: 'ready')
    with puppet_fakes.installed(lambda purpose: puppet_fakes.Mirror()):
        yield


@pytest.fixture(scope='module')
def one_page(tmp_path_factory):
    """The page of all these tests: making one takes seconds."""
    with pytest.MonkeyPatch.context() as patch:
        made = fresh_page.__wrapped__(tmp_path_factory.mktemp('page'), patch)
        page = next(made)  # noqa: F811
        try:
            yield page
        finally:
            made.close()


@pytest.fixture
def page(one_page, data_root):  # noqa: F811
    """The film, and the film again on a track above, nothing chosen, nothing open, no step to undo; tall enough for
    every row (there are tests about low windows)."""
    page, timeline = one_page, one_page.timeline
    before, steps = page.project, page.undo_stack.count()
    assert steps == 0 and timeline.puppet_rows is None
    page.resize(1520, 1400)
    page.activateWindow()
    settle()
    page._apply_default_timeline_height()
    page._video_clip_selected('', '')
    timeline._publish_clip_selection(ClipSelection())
    timeline._unified_selection = False
    timeline.set_visible_window(0, 2000)
    timeline.set_playhead(0)
    timeline.update()                       # drawn anew, whatever the test before left: the rows are made by that
    settle()
    yield page
    timeline.cancel_selection_gesture()
    if timeline.project is not before:
        timeline.set_project(before)
    if timeline.puppet_rows is not None:
        timeline.puppet_rows.leave()
    page.undo_stack.setIndex(0)
    page.undo_stack.clear()
    QTest.qWait(80)                         # the panels follow a step in the next turns: not into the next test
    rows, timeline.puppet_rows, timeline._puppets_open = timeline.puppet_rows, None, {}
    if rows is not None:
        rows.deleteLater()
    timeline.set_tool_mode('selection')
    timeline.set_snap_enabled(True)
    timeline.set_track_heights({})
    timeline.setMaximumHeight(16_777_215)
    for box in page.findChildren(QLineEdit, 'elsewhere'):
        box.deleteLater()
    settle()


@pytest.fixture
def swings(monkeypatch):
    found = Swings()
    monkeypatch.setattr(puppet_bake, 'sway', found)
    return found


def settle(times=6):
    for _turn in range(times):
        QApplication.processEvents()


def upper(page):  # noqa: F811
    return page.project.video_tracks[1]


def bind(page, document=None, record=None, track=None):  # noqa: F811
    if document is None:
        document, record = rigged('rows')
    track = track or upper(page)
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id,
                                            dict(record, doc=store.put_document(document)), '做成木偶'))


def drawn(timeline, dpr=1.):
    settle(2)
    return _picture(timeline, dpr)


def whole(timeline, dpr=1.):
    timeline.update()
    return _picture(timeline, dpr)


def stretched(page, ms):  # noqa: F811
    """The clip of V2, and its film, last this long."""
    def longer(working):
        clip = working.video_tracks[1].clips[0]
        clip.source_out_ms = clip.timeline_out_ms = ms
        next(asset for asset in working.media_pool if asset.asset_id == clip.asset_id).duration_ms = ms
    page.undo_stack.push(media_graph_command(page.project, '长', longer))
    settle()


class Lane:
    """The page's timeline with the puppet of ``rigged`` on V2, two seconds in view."""

    def __init__(self, page, swings, said):  # noqa: F811
        self.page, self.timeline, self.swings, self.said = page, page.timeline, swings, said
        self.seeks = []
        self.timeline.seek_requested.connect(self.seeks.append)

    @property
    def steps(self):
        """Undo steps since the puppet was made."""
        return self.page.undo_stack.index() - 1

    @property
    def rows(self):
        return self.timeline.puppet_rows

    @property
    def clip(self):
        return upper(self.page).clips[0]

    @property
    def keys(self):
        return [row[0] for row in (self.clip.effects[KEY].get('keys') or {}).get(TURN, ())]

    @property
    def there(self) -> bool:
        """Whether the puppet's clip still is."""
        return any(KEY in (clip.effects or {}) for track in self.page.project.video_tracks for clip in track.clips)

    def mouse(self, kind, at, button=LEFT, mods=NONE):
        at = QPointF(at)
        held = Qt.MouseButton.NoButton if kind == RELEASE or button is None else button
        event = QMouseEvent(kind, at, QPointF(self.timeline.mapToGlobal(at.toPoint())),
                            Qt.MouseButton.NoButton if kind == MOVE else button, held, mods)
        QApplication.sendEvent(self.timeline, event)
        return event

    def click(self, at, button=LEFT, mods=NONE):
        self.mouse(PRESS, at, button, mods)
        self.mouse(RELEASE, at, button, mods)
        settle()

    def open(self, track=None):
        track = track or upper(self.page)
        drawn(self.timeline)
        if not self.rows.fold(track.id, track.clips[0].id):
            self.click(self.rows.arrow(track, track.clips[0]).center())
        drawn(self.timeline)
        self.swings.answer()
        drawn(self.timeline)

    def row(self, name, track=None):
        """The rectangle of the row of the part of this name."""
        return next(rect for part, rect in self.rows.rows((track or upper(self.page)).id) if part is not None and part.name == name)

    def part(self, name):
        return next(part for part in puppet_session.of(self.page).parts() if part.name == name)

    def key(self, ms, name='头'):
        """Where the diamond of that key is."""
        return QPointF(self.rows.key_x(self.clip, ms), self.row(name).center().y())

    def drag(self, start, *stops, mods=NONE, drop=True):
        self.mouse(PRESS, start, mods=mods)
        for stop in stops:
            self.mouse(MOVE, stop, mods=mods)
        if drop:
            self.mouse(RELEASE, stops[-1], mods=mods)
            settle()

    def delete(self):
        self.page._delete_current()
        settle()

    def colour(self, at, picture=None):
        return (picture or drawn(self.timeline)).pixelColor(QPointF(at).toPoint())


def near(colour, other, reach=40):
    other = QColor(other)
    return max(abs(colour.red() - other.red()), abs(colour.green() - other.green()), abs(colour.blue() - other.blue())) <= reach


@pytest.fixture
def lane(page, swings, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(page, '_show_studio_hint', said.append)
    bind(page)
    found = Lane(page, swings, said)
    settle()
    drawn(found.timeline)
    yield found
    found.timeline.seek_requested.disconnect(found.seeks.append)


def rectangles(timeline):
    return dict(video=timeline._video_track_rects(), audio=timeline._audio_track_rects(), all=timeline._video_tracks_rect(),
                subtitles=timeline._track_viewport(), rows=timeline._row_layout()[3], minimum=timeline.minimumHeight(),
                pinned=timeline._pinned_bottom_height(), heights=timeline._auto_track_heights())


# ---------------------------------------------------------------- nothing open

def test_folded_everything_is_where_it_was_and_looks_as_it_did(page, swings, monkeypatch):  # noqa: F811
    timeline = page.timeline
    monkeypatch.setattr(timeline, 'filmstrip_visible', False)   # they come when they are ready
    timeline.set_visible_window(0, 2000)
    settle()
    before = rectangles(timeline)
    plain = whole(timeline)
    assert timeline.puppet_rows is None and not timeline._puppets_open
    bind(page)
    settle()
    with_arrow = whole(timeline)
    assert timeline.puppet_rows is not None and not timeline._puppets_open
    assert rectangles(timeline) == before
    clip = upper(page).clips[0]
    arrow = timeline.puppet_rows.arrow(upper(page), clip).toAlignedRect()
    pill = QRect(arrow.topLeft(), QPoint(min(arrow.left() + 260, round(timeline._time_to_x(clip.timeline_out_ms))), arrow.bottom()))
    different = [QPoint(x, y) for y in range(plain.height()) for x in range(plain.width())
                 if plain.pixel(x, y) != with_arrow.pixel(x, y)] if plain != with_arrow else []
    assert different and all(pill.contains(point) for point in different), 'the arrow, and the name makes room for it'
    assert swings.asked == []


def test_a_timeline_without_a_page_shows_no_arrow(page, monkeypatch):  # noqa: F811
    bind(page)
    monkeypatch.setattr(page.timeline, '_fx_page', None)
    page.timeline.puppet_rows = None
    whole(page.timeline)
    assert page.timeline.puppet_rows is None


# ---------------------------------------------------------------- opening

def test_the_arrow_opens_and_folds_selects_and_neither_drags_nor_seeks(lane):
    timeline, clip = lane.timeline, lane.clip
    before = rectangles(timeline)
    place = lane.rows.arrow(upper(lane.page), clip)
    select(lane.page, lane.page.project.video_tracks[0], lane.page.project.video_tracks[0].clips[0])
    undo = lane.page.undo_stack.count()
    event = lane.mouse(PRESS, place.center())
    assert event.isAccepted() and timeline._clip_drag is None and timeline._marquee_origin is None
    lane.mouse(MOVE, place.center() + QPointF(60, 0))
    lane.mouse(RELEASE, place.center() + QPointF(60, 0))
    settle()
    assert lane.rows.fold('V2', clip.id) is True and lane.seeks == []
    assert (timeline.selected_video_track_id, timeline.selected_video_clip_id) == ('V2', clip.id)
    assert puppet_session.of(lane.page).clip() is lane.clip
    assert 'puppet' in str(lane.page.project.video_tracks[1].clips[0].effects.keys())
    assert lane.page.undo_stack.count() == undo and not lane.page.project.studio_state.get('puppet_rows')
    lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())
    assert lane.rows.fold('V2', clip.id) is False and rectangles(timeline) == before
    assert timeline.selected_video_clip_id == clip.id, 'folding leaves the selection alone'


@pytest.mark.parametrize('start, span', ((0, 2000), (1900, 1000), (0, 40_000)))
def test_the_arrow_is_hit_where_it_is_drawn(lane, start, span):
    timeline = lane.timeline
    stretched(lane.page, 4000)
    timeline.set_visible_window(start, span)
    assert timeline.visible_start_ms == start or span > 4000
    for dpr in (1., 1.25, 1.5, 2.):
        pictures = []
        for open_ in (False, True):
            lane.rows.open.clear()
            if open_:
                lane.rows.open['V2'] = lane.clip.id
            box = lane.rows.arrow(upper(lane.page), lane.clip)
            assert not box.isEmpty() and box.left() >= timeline.TRACK_HEADER_WIDTH
            picture = whole(timeline, dpr)
            pictures.append(picture.copy(QRect(round(box.left() * dpr), round(box.top() * dpr),
                                               round(box.width() * dpr), round(box.height() * dpr))))
        assert pictures[0] != pictures[1], 'the arrow in this box turns'
    lane.rows.open.clear()
    lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())
    assert lane.rows.fold('V2', lane.clip.id)


def test_beside_the_arrow_the_clip_is_what_it_was(lane):
    box = lane.rows.arrow(upper(lane.page), lane.clip)
    lane.mouse(PRESS, QPointF(box.right() + 12, box.center().y()))
    assert lane.timeline._clip_drag is not None and not lane.rows.open
    lane.mouse(RELEASE, QPointF(box.right() + 12, box.center().y()))
    settle()
    assert len(lane.seeks) == 1


def test_a_low_or_narrow_clip_keeps_an_arrow(lane):
    lane.timeline.set_track_height('video', 32)
    drawn(lane.timeline)
    box = lane.rows.arrow(upper(lane.page), lane.clip)
    row = lane.timeline._video_track_rects()['V2']
    assert not box.isEmpty() and row.top() <= box.top() and box.bottom() <= row.bottom()
    lane.click(box.center())
    assert lane.rows.fold('V2', lane.clip.id)
    lane.timeline.set_visible_window(0, 600_000)                # a clip of two pixels has no room for one
    assert lane.rows.arrow(upper(lane.page), lane.clip).isEmpty()


def test_the_rows_stand_under_the_lane_in_the_order_of_the_card(lane):
    timeline = lane.timeline
    before = rectangles(timeline)
    lane.open()
    rows = lane.rows.rows('V2')
    parts = puppet_session.of(lane.page).parts()
    assert [part.id for part, _rect in rows] == [part.id for part in parts] == \
        [part.id for part in rig.parts(puppet_session.of(lane.page).document(), puppet_session.of(lane.page).record())]
    lanes = timeline._video_track_rects()
    for index, (_part, rect) in enumerate(rows):
        assert (rect.top(), rect.height()) == (lanes['V2'].bottom() + index * ROW, ROW)
    assert lanes['V1'].top() == lanes['V2'].bottom() + len(rows) * ROW + FOOT
    assert timeline._video_tracks_rect().bottom() >= lanes['V1'].bottom()
    assert timeline._pinned_bottom_height() - sum(rect.height() for rect in lanes.values()) \
        - sum(rect.height() for rect in timeline._audio_track_rects().values()) == len(rows) * ROW + FOOT
    assert timeline._track_viewport().bottom() == pytest.approx(lanes['V2'].top())
    assert 0 < timeline.minimumHeight() - before['minimum'] <= 2 * ROW + FOOT


def with_sound(page):  # noqa: F811
    """V2 and V3 both with a puppet; an A lane each, V1 too, and a further stream lane under V2's."""
    from twobyteasr.projects.studio_project import AudioTrack, AVTrackGroup, VideoTrack

    def lanes(working):
        copied = copy.deepcopy(working.video_tracks[1].clips[0])
        copied.id = 'above'
        working.video_tracks.append(VideoTrack('V3', 'V3', [copied], z_index=2))
        working.audio_tracks[:] = [AudioTrack('A1', 'A1'), AudioTrack('A2', 'A2'), AudioTrack('A3', 'A3'),
                                   AudioTrack('A2s', 'A2s', linked_video_track_id='V2', stream_ordinal=1), AudioTrack('M', 'Music')]
        working.av_track_groups[:] = [AVTrackGroup(f'g{n}', f'V{n}', f'A{n}') for n in (1, 2, 3)]
    page.undo_stack.push(media_graph_command(page.project, '音轨', lanes))
    settle()


def test_two_tracks_open_with_audio_lanes_and_a_further_stream(lane):
    timeline, page = lane.timeline, lane.page  # noqa: F811
    with_sound(page)
    page.resize(1520, 2000)
    settle()
    page.workspace_splitter.setSizes([700, 1100])
    settle()
    closed = rectangles(timeline)
    assert set(closed['audio']) == {'A1', 'A2', 'A2s', 'A3', 'M'}
    lane.open()
    lane.open(page.project.video_tracks[2])
    assert set(timeline._puppets_open) == {'V2', 'V3'}
    video, audio = timeline._video_track_rects(), timeline._audio_track_rects()
    for track, sounds in (('V3', ('A3',)), ('V2', ('A2', 'A2s'))):
        at = video[track].bottom()
        for _part, rect in lane.rows.rows(track):
            assert rect.top() == at
            at = rect.bottom()
        assert at == video[track].bottom() + 5 * ROW
        at += FOOT
        for sound in sounds:
            assert audio[sound].top() == at
            at = audio[sound].bottom()
    assert video['V1'].top() == audio['A2s'].bottom() and audio['M'].top() == audio['A1'].bottom()
    pinned = sum(rect.height() for rect in (*video.values(), *audio.values())) + 2 * (5 * ROW + FOOT)
    assert timeline._pinned_bottom_height() == pinned and audio['M'].bottom() == timeline._stack_bottom()
    assert timeline._track_viewport().bottom() == pytest.approx(video['V3'].top())
    for track in page.project.video_tracks[1:]:
        lane.click(lane.rows.arrow(track, track.clips[0]).center())
    assert not timeline._puppets_open and rectangles(timeline) == closed


def test_one_open_clip_per_track(lane):
    first = lane.clip
    again = first.id + '-b'

    def second(working):
        clip = copy.deepcopy(working.video_tracks[1].clips[0])
        clip.id, clip.timeline_in_ms, clip.timeline_out_ms = again, 1000, 2000
        working.video_tracks[1].clips.append(clip)
    lane.page.undo_stack.push(media_graph_command(lane.page.project, '又一个', second))
    settle()
    lane.open()
    lane.click(lane.rows.arrow(upper(lane.page), upper(lane.page).clips[1]).center())
    assert dict(lane.rows.open) == {'V2': again} and lane.timeline.selected_video_clip_id == again


def test_it_closes_when_the_clip_goes_or_is_no_puppet_and_follows_it_to_another_track(lane):
    from twobyteasr.projects.studio_project import VideoTrack
    page, timeline = lane.page, lane.timeline  # noqa: F811
    before = rectangles(timeline)
    lane.open()
    page.undo_stack.push(set_puppet_command(page.project, 'V2', lane.clip.id, None, '变回图片'))
    settle()
    assert not timeline._puppets_open and rectangles(timeline) == before
    page.undo_stack.undo()
    settle()
    lane.open()
    moved = lane.clip.id

    def up(working):
        working.video_tracks.append(VideoTrack('V3', 'V3', [working.video_tracks[1].clips.pop()], z_index=2))
    page.undo_stack.push(media_graph_command(page.project, '上移', up))
    settle()
    assert dict(timeline._puppets_open) == {'V3': moved}
    page.undo_stack.undo()
    settle()
    assert dict(timeline._puppets_open) == {'V2': moved}
    page.undo_stack.push(media_graph_command(page.project, '删掉', lambda working: working.video_tracks[1].clips.clear()))
    settle()
    assert not timeline._puppets_open


def test_after_a_split_the_part_that_kept_the_id_stays_open(lane):
    from twobyteasr.timeline.studio_clip_edit import push_playhead_edit  # noqa: F401
    lane.open()
    whole_id = lane.clip.id
    lane.timeline.video_clip_razor_requested.emit('V2', whole_id, 600)
    settle()
    assert len(upper(lane.page).clips) == 2, [clip.id for clip in upper(lane.page).clips]
    assert dict(lane.rows.open) == {'V2': whole_id}
    kept = next(clip for clip in upper(lane.page).clips if clip.id == whole_id)
    assert (lane.rows.key_x(kept, 800) is None) == (kept.source_out_ms <= 800)


def test_another_project_starts_folded(lane):
    lane.open()
    lane.click(lane.key(400))
    assert lane.rows.chosen is not None
    project = lane.page.project
    lane.timeline.set_project(None)
    assert not lane.timeline._puppets_open and lane.rows.chosen is None and lane.rows.drag is None
    lane.timeline.set_project(project)
    assert not lane.timeline._puppets_open


# ---------------------------------------------------------------- many parts

def crowd(page, count=14):  # noqa: F811
    document, record = rigged('crowd')
    for index in range(count - 5):
        document, _id = rig.add_pin(document, 'position', (120 + 90 * index, 820), name=f'点{index}')
    bind(page, document, record)
    settle()


def wheel(lane, at, delta, mods=NONE):
    event = QWheelEvent(QPointF(at), QPointF(lane.timeline.mapToGlobal(QPointF(at).toPoint())), QPoint(), QPoint(0, delta),
                        Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(lane.timeline, event)
    settle(2)


def test_six_at_most_the_wheel_shows_the_others_and_nothing_else(lane):
    crowd(lane.page)
    lane.open()
    session = puppet_session.of(lane.page)
    every = [part.id for part in session.parts()]
    shown = lambda: [part.id for part, _rect in lane.rows.rows('V2')]
    assert len(every) == 14 and shown() == every[:6]
    over = lane.row('左发').center()
    view = lane.timeline.visible_start_ms, lane.timeline.visible_duration_ms
    wheel(lane, over, -120)
    assert shown() == every[1:7]
    wheel(lane, QPointF(40, over.y()), -240)                    # over the names too
    assert shown() == every[3:9]
    wheel(lane, over, -120 * 40)
    assert shown() == every[-6:]
    wheel(lane, over, -120)
    assert shown() == every[-6:] and (lane.timeline.visible_start_ms, lane.timeline.visible_duration_ms) == view
    session.select(every[0])
    settle()
    assert shown() == every[:6], 'the chosen part is scrolled into view'
    session.select(every[9])
    settle()
    assert shown() == every[4:10]
    wheel(lane, over, 120, Qt.KeyboardModifier.ControlModifier)
    assert lane.timeline.visible_duration_ms < view[1] and shown() == every[4:10], 'Ctrl and the wheel zoom as before'


def test_a_copy_opens_at_its_first_parts(lane):
    """A part with the same id was chosen on the other clip; nothing is chosen on this one."""
    crowd(lane.page)
    with_sound(lane.page)
    session = puppet_session.of(lane.page)
    select(lane.page, upper(lane.page), lane.clip)
    session.select(session.parts()[-1].id)
    settle()
    lane.open(lane.page.project.video_tracks[2])
    assert session.selected is None
    assert [part.id for part, _rect in lane.rows.rows('V3')][0] == session.parts()[0].id


def test_the_wheel_moves_through_time_when_every_part_is_shown(lane):
    lane.open()
    lane.timeline.set_visible_window(0, 500)
    start = lane.timeline.visible_start_ms
    wheel(lane, lane.row('头').center(), -120)
    assert lane.timeline.visible_start_ms > start


def test_a_puppet_without_parts_or_without_its_file_says_so(lane, monkeypatch):
    document, record = rigged('empty')
    for part in rig.parts(document, record):
        document, record = rig.remove(document, record, part.id)
    bind(lane.page, document, record)
    settle()
    lane.open()
    rows = lane.rows.rows('V2')
    assert len(rows) == 1 and rows[0][0] is None
    lane.click(rows[0][1].center())
    assert puppet_session.of(lane.page).selected is None
    lane.page.undo_stack.undo()
    settle()
    assert len(lane.rows.rows('V2')) == 5


# ---------------------------------------------------------------- the names

def test_a_click_on_a_name_chooses_the_part_and_its_clip(lane):
    lane.open()
    session = puppet_session.of(lane.page)
    select(lane.page, lane.page.project.video_tracks[0], lane.page.project.video_tracks[0].clips[0])
    for name in ('头', '左发'):
        lane.click(QPointF(60, lane.row(name).center().y()))
        assert lane.timeline.selected_video_clip_id == lane.clip.id and session.selected == lane.part(name).id
        assert lane.timeline._track_reorder_drag is None and lane.timeline.selected_track_header is None
    lane.click(QPointF(lane.timeline.TRACK_HEADER_WIDTH + 400, lane.row('手').center().y()))
    assert session.selected == lane.part('手').id and lane.seeks == []
    assert lane.timeline._marquee_origin is None and lane.timeline._clip_drag is None


def test_the_dot_has_the_parts_colour_the_chosen_row_the_cards_look_and_an_off_part_is_dim(lane):
    from twobyteasr.studio.shape_card_widgets import look
    lane.open()
    picture = drawn(lane.timeline)
    for part, rect in lane.rows.rows('V2'):
        assert near(lane.colour(lane.rows.dot(rect), picture), PART_COLOURS[part.colour]), part.name
    session = puppet_session.of(lane.page)
    session.select(lane.part('头').id)
    settle()
    row = lane.row('头')
    picture = drawn(lane.timeline)
    assert near(picture.pixelColor(QPoint(190, round(row.center().y()))), look().selected, 8)
    head = lane.part('头').id
    session.edit('关掉', lambda document, record: (rig.switched(document, head, True), record))
    settle()
    assert not near(lane.colour(lane.rows.dot(lane.row('头'))), PART_COLOURS[lane.part('头').colour])


# ---------------------------------------------------------------- the lines

def test_a_line_is_asked_for_once_shown_when_it_comes_and_not_asked_again_for_scrolling(lane):
    timeline, swings = lane.timeline, lane.swings
    drawn(timeline)
    lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())
    drawn(timeline)
    part = lane.part('左发')
    frames = puppet_bake.shown_frames(lane.page.project, upper(lane.page), lane.clip, 25.)
    assert {row[:3] for row in swings.asked} == {(name, *frames) for name in (part.id, lane.part('右耳').id)}
    assert {row[3] for row in swings.asked} == {(lane.clip.id, name) for name in (part.id, lane.part('右耳').id)}
    empty = drawn(timeline)
    swings.answer()
    assert timeline._static_damage is not None, 'the rows are drawn again, and only they'
    line = _picture(timeline, 1.)
    assert timeline._last_paint_stats.get('static_damage_patch') and line != empty
    row = lane.row('左发').toAlignedRect()
    inked = [x for x in range(240, round(lane.rows.key_x(lane.clip, 900)))
             if any(near(line.pixelColor(x, y), PART_COLOURS[part.colour], 70) for y in range(row.top(), row.bottom()))]
    assert len(inked) > 400, 'a line from one end of the clip to the other'
    swings.asked.clear()
    for start, span in ((100, 2000), (100, 700), (0, 60_000), (0, 2000)):
        timeline.set_visible_window(start, span)
        whole(timeline)
    assert swings.asked == []


def test_a_changed_key_asks_again_and_the_old_line_stays_dimmed_until_the_new_one_is_there(lane):
    timeline, swings = lane.timeline, lane.swings
    lane.open()
    before = drawn(timeline)
    swings.asked.clear()
    puppet_session.of(lane.page).edit('挪', lambda document, record: (
        document, rig.key_moved(record, rig.part_of(document, record, lane.part('头').id), 400, 480)))
    settle()
    dim = drawn(timeline)
    row = lane.row('左发').toAlignedRect()
    assert {asked[0] for asked in swings.asked} == {lane.part('左发').id, lane.part('右耳').id}
    assert dim.copy(row) != before.copy(row)
    swings.answer()
    assert drawn(timeline).copy(row) == before.copy(row)


def test_no_curve_is_not_asked_for_again_until_the_rows_open_anew(lane):
    timeline, swings = lane.timeline, lane.swings
    drawn(timeline)
    lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())
    drawn(timeline)
    swings.answer(None)
    swings.asked.clear()
    for _turn in range(3):
        whole(timeline)
    assert swings.asked == []
    for _turn in range(2):
        lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())
    whole(timeline)
    assert swings.asked


def test_numbers_at_hand_are_drawn_at_once(lane):
    lane.swings.at_hand = True
    drawn(lane.timeline)
    lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())
    first = drawn(lane.timeline)
    assert lane.timeline._static_damage is None and first == whole(lane.timeline)


def test_an_off_chain_asks_for_nothing_and_a_baked_one_shows_marks(lane):
    page, swings = lane.page, lane.swings  # noqa: F811
    document, record = rigged('baked')
    hair, ear = [part for part in rig.parts(document, record) if part.kind == 'chain']
    document = rig.switched(document, ear.id, True)
    baked = {f'pin:{node}.{axis}': [[round(frame * 40), 3. * frame, 'linear'] for frame in range(26)]
             for node in hair.pins for axis in 'xy'}
    bind(page, document, dict(record, keys=dict(record['keys'], **baked), baked=[hair.id.partition(':')[2]]))
    settle()
    lane.open()
    assert swings.asked == []
    assert next(part for part, _rect in lane.rows.rows('V2') if part.id == hair.id).baked
    row, colour = lane.row('左发'), PART_COLOURS[hair.colour]
    picture = drawn(lane.timeline)
    marks = [near(picture.pixelColor(QPoint(round(lane.rows.key_x(lane.clip, ms)), round(row.center().y()))), colour, 60)
             for ms in range(80, 960, 40)]                      # at whole seconds too: the time grid is behind them
    assert all(marks), marks
    lane.mouse(PRESS, QPointF(lane.rows.key_x(lane.clip, 400), row.center().y()))
    assert lane.rows.chosen is None and lane.rows.drag is None, 'a baked key is nothing to take'


def test_a_still_chain_looks_nearly_flat_and_a_line_fits_its_row(lane):
    lane.open()
    for height, flat in ((.5, True), (9., False), (900., False)):
        curve = next(iter(lane.rows.curves.values()))
        curve.take([height * math.sin(frame / 3) for frame in range(26)])
        ys = [point.y() for point in lane.rows.line(lane.clip, curve, 25., 1000)]
        assert max(ys) - min(ys) < 1.5 if flat else 8 < max(ys) - min(ys) <= ROW - 4


def test_a_line_has_one_point_a_column_at_most_and_keeps_its_peaks(lane):
    lane.open()
    curve = next(iter(lane.rows.curves.values()))
    curve.take([10. if frame in (7, 8) else 0. for frame in range(26)])      # two frames: in whichever column they fall
    curve.first, curve.values = 0, curve.values.repeat(1)
    lane.timeline.set_visible_window(0, 2000)
    points = lane.rows.line(lane.clip, curve, 25., 1000)
    columns = [math.floor(point.x()) for point in points]
    assert len(columns) == len(set(columns))
    lane.timeline.set_visible_window(0, 120_000)                # the whole clip in under twenty pixels
    points = lane.rows.line(lane.clip, curve, 25., 1000)
    columns = [math.floor(point.x()) for point in points]
    assert 0 < len(columns) == len(set(columns)) < 26, 'fewer than there are frames'
    assert max(point.y() for point in points) - min(point.y() for point in points) > 4


# ---------------------------------------------------------------- the keys

def test_keys_stand_at_their_project_time(lane):
    lane.open()
    picture = drawn(lane.timeline)
    colour = PART_COLOURS[lane.part('头').colour]
    for ms in (0, 400, 800):
        assert lane.rows.key_x(lane.clip, ms) == pytest.approx(lane.timeline._time_to_x(ms), abs=1)
        assert near(lane.colour(lane.key(ms) + QPointF(3, 0), picture), colour)     # beside the time grid's line
    band = lane.colour(lane.key(600), picture)
    assert not near(band, colour) and band != lane.colour(QPointF(lane.rows.key_x(lane.clip, 900), lane.key(0).y()), picture)


def trimmed(page, *, source_in=300, source_out=1000, start=500, rate=2.):  # noqa: F811
    def change(working):
        clip = working.video_tracks[1].clips[0]
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = source_in, source_out, rate
        clip.timeline_in_ms, clip.timeline_out_ms = start, start + round((source_out - source_in) / rate)
    page.undo_stack.push(media_graph_command(page.project, '裁', change))
    settle()


def test_with_speed_and_a_trimmed_start(lane):
    trimmed(lane.page)
    lane.open()
    assert lane.rows.key_x(lane.clip, 0) is None
    assert lane.rows.key_x(lane.clip, 400) == pytest.approx(lane.timeline._time_to_x(550), abs=1)
    assert lane.rows.key_x(lane.clip, 800) == pytest.approx(lane.timeline._time_to_x(750), abs=1)
    lane.click(lane.key(800))
    assert lane.rows.chosen[2] == 800 and lane.seeks == [.75]
    start = lane.key(400)
    lane.drag(start, QPointF(lane.timeline._time_to_x(600), start.y()))
    assert lane.keys == [0, 520, 800]                           # 500 ms of the source: 12.5 frames, drawn as the 13th
    lane.drag(lane.key(520), QPointF(lane.timeline._time_to_x(100), start.y()))
    assert lane.keys == [0, 320, 800], 'it stops at the first frame the clip shows'


def test_a_click_on_a_key_chooses_it_and_goes_there(lane):
    lane.open()
    lane.click(lane.key(400))
    assert lane.rows.chosen == (lane.clip.id, lane.part('头').id, 400)
    assert puppet_session.of(lane.page).selected == lane.part('头').id and lane.seeks == [.4]
    assert lane.keys == [0, 400, 800] and lane.steps == 0
    chosen = drawn(lane.timeline)
    lane.click(QPointF(60, lane.row('头').center().y()))
    assert lane.rows.chosen is None and drawn(lane.timeline) != chosen


def test_dragging_a_key_is_live_lands_on_frames_and_is_one_step(lane, monkeypatch):
    lane.open()
    session = puppet_session.of(lane.page)
    shown = []
    monkeypatch.setattr(session, 'preview', lambda record, original=session.preview: (shown.append(record), original(record)))
    start = lane.key(400)
    lane.mouse(PRESS, start)
    lane.mouse(MOVE, start + QPointF(2, 0))
    assert not shown and lane.rows.drag is not None and not lane.rows.drag.moved
    for step in range(1, 60):
        lane.mouse(MOVE, QPointF(lane.timeline._time_to_x(400 + step * 3), start.y()))
    assert len(shown) <= 1, 'once for a frame of the display, not for every move'
    assert lane.rows.drag.at == 560                             # 577 ms: frame 14.4
    previewed(lane.page)
    assert [row[0] for row in shown[-1]['keys'][TURN]] == [0, 560, 800]
    assert lane.keys == [0, 400, 800] and lane.steps == 0
    picture = drawn(lane.timeline)
    assert near(lane.colour(QPointF(lane.timeline._time_to_x(560), start.y()), picture), PART_COLOURS[lane.part('头').colour])
    lane.mouse(RELEASE, QPointF(lane.timeline._time_to_x(577), start.y()))
    settle()
    assert lane.keys == [0, 560, 800] and lane.steps == 1
    assert lane.page.undo_stack.undoText() == '移动「头」的关键帧'
    assert lane.rows.chosen == (lane.clip.id, lane.part('头').id, 560) and lane.seeks == []
    lane.page.undo_stack.undo()
    settle()
    assert lane.keys == [0, 400, 800] and lane.rows.chosen == (lane.clip.id, lane.part('头').id, 400)
    lane.page.undo_stack.redo()
    settle()
    assert lane.rows.chosen == (lane.clip.id, lane.part('头').id, 560)


def test_it_stops_a_frame_before_its_neighbours_and_at_the_ends_of_the_clip(lane):
    lane.open()
    y = lane.key(400).y()
    far = lambda ms: QPointF(lane.timeline._time_to_x(ms), y)
    lane.drag(lane.key(400), far(1900))
    assert lane.keys == [0, 760, 800]
    lane.drag(lane.key(760), far(-400))
    assert lane.keys == [0, 40, 800]
    lane.drag(lane.key(800), far(1990))
    assert lane.keys == [0, 40, 999]                            # the clip's last moment, as a key set there has it
    lane.drag(lane.key(0), far(900))
    assert lane.keys == [0, 40, 999], 'no room between the neighbours: it stays'


def test_the_playhead_draws_a_key_when_snapping_is_on(lane):
    lane.open()
    lane.timeline.set_visible_window(0, 8000)
    lane.timeline.set_playhead(600)
    settle()
    y = lane.key(400).y()
    beside = QPointF(lane.timeline._time_to_x(600) + 6, y)
    assert lane.timeline._x_to_time(beside.x()) > 621
    lane.timeline.set_snap_enabled(True)
    lane.drag(lane.key(400), beside)
    assert lane.keys == [0, 600, 800]
    lane.drag(lane.key(600), QPointF(lane.timeline._time_to_x(200), y))
    lane.drag(lane.key(200), beside, mods=ALT)
    assert lane.keys == [0, 640, 800]
    lane.drag(lane.key(640), QPointF(lane.timeline._time_to_x(200), y))
    lane.timeline.set_snap_enabled(False)
    lane.drag(lane.key(200), beside)
    assert lane.keys == [0, 640, 800]


def test_escape_puts_a_dragged_key_back(lane):
    lane.open()
    start = lane.key(400)
    lane.drag(start, start + QPointF(60, 0), drop=False)
    previewed(lane.page)
    session = puppet_session.of(lane.page)
    assert session.shown() is not session.record() and lane.rows.drag.at != 400
    assert lane.timeline._pointer_owns_view()
    assert lane.timeline.cancel_selection_gesture() is True
    settle()
    assert lane.rows.drag is None and session.shown() is session.record() and not lane.timeline._pointer_owns_view()
    lane.mouse(MOVE, start + QPointF(90, 0))
    lane.mouse(RELEASE, start + QPointF(90, 0))
    settle()
    assert lane.keys == [0, 400, 800] and lane.steps == 0
    assert lane.rows.chosen is not None and lane.timeline.selected_video_clip_id == lane.clip.id
    assert lane.timeline.cancel_selection_gesture() is True and lane.rows.chosen is None, 'the next one lets go of the key'
    assert lane.timeline.cancel_selection_gesture() is False, 'and then Esc is what it was'


@pytest.mark.parametrize('noticed', (False, True))
def test_a_key_under_the_hand_is_never_written_into_another_clip(lane, noticed):
    """The other one has the same parts and keys, as a copy has."""
    page, session = lane.page, puppet_session.of(lane.page)  # noqa: F811

    def second(working):
        clip = copy.deepcopy(working.video_tracks[1].clips[0])
        clip.id, clip.timeline_in_ms, clip.timeline_out_ms = 'second', 1000, 1000 + clip.source_out_ms - clip.source_in_ms
        working.video_tracks[1].clips.append(clip)
    page.undo_stack.push(media_graph_command(page.project, '第二个', second))
    settle()
    lane.open()
    other = upper(page).clips[1]
    before, steps = copy.deepcopy([lane.clip.effects[KEY], other.effects[KEY]]), page.undo_stack.index()
    start = lane.key(400)
    lane.drag(start, start + QPointF(60, 0), drop=False)
    previewed(lane.page)
    assert page._video_effects_preview_overrides
    page._video_clip_selected('V2', other.id)
    if noticed:
        session.refresh()
        assert lane.rows.drag is None
    lane.mouse(RELEASE, start + QPointF(60, 0))
    settle()
    assert [clip.effects[KEY] for clip in upper(page).clips] == before
    assert page.undo_stack.index() == steps and lane.rows.drag is None and not page._video_effects_preview_overrides


def test_a_key_dropped_after_it_was_let_go_of_is_let_go_of_again(lane):
    import warnings
    lane.open()
    start = lane.key(400)
    lane.drag(start, start + QPointF(60, 0), drop=False)
    another_box(lane)
    assert lane.rows.chosen is None
    lane.mouse(RELEASE, start + QPointF(60, 0))
    settle()
    assert lane.rows.chosen is not None and lane.keys[1] != 400
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        lane.rows.let_go()


def test_another_project_ends_a_drag(lane):
    lane.open()
    told = []
    listen = lane.timeline.interaction_changed.connect(told.append)
    start = lane.key(400)
    lane.drag(start, start + QPointF(60, 0), drop=False)
    previewed(lane.page)
    assert told == [True] and lane.page._video_effects_preview_overrides
    project = lane.page.project
    lane.timeline.set_project(None)
    assert told == [True, False] and not lane.page._video_effects_preview_overrides and lane.rows.drag is None
    assert not lane.timeline._pointer_owns_view()
    lane.timeline.interaction_changed.disconnect(listen)
    lane.timeline.set_project(project)


def test_undo_in_the_middle_of_a_drag(lane):
    lane.open()
    start = lane.key(400)
    lane.drag(start, QPointF(lane.timeline._time_to_x(600), start.y()))
    assert lane.keys == [0, 600, 800]
    start = lane.key(600)
    lane.drag(start, start + QPointF(40, 0), drop=False)
    lane.page.undo_stack.undo()
    settle()
    assert lane.rows.drag is None and lane.keys == [0, 400, 800]
    lane.mouse(RELEASE, start + QPointF(40, 0))
    settle()
    assert lane.keys == [0, 400, 800] and lane.steps == 0


def test_a_dragged_key_draws_its_own_row_again_and_nothing_else(lane, monkeypatch):
    lane.open()
    lane.swings.answer()
    key, row, timeline = lane.key(400), lane.row('头'), lane.timeline
    lane.mouse(PRESS, key)
    lane.mouse(MOVE, key + QPointF(60, 0))
    whole(timeline)
    lines = []
    monkeypatch.setattr(lane.rows, 'line', lambda *arguments, real=lane.rows.line: lines.append(1) or real(*arguments))
    lane.mouse(MOVE, key + QPointF(160, 0))
    assert timeline._static_damage.boundingRect() == row.toAlignedRect()
    patched = _picture(timeline, 1.)
    assert timeline._last_paint_stats.get('static_damage_patch') and not lines, 'the lines of the other rows stay'
    assert patched == whole(timeline) and lines


def test_a_line_drawn_again_in_part_is_the_same_line(lane):
    """What scrolls in at an edge is drawn alone."""
    lane.open()
    lane.swings.answer()
    timeline = lane.timeline
    exact, row = whole(timeline), lane.row('左发').toAlignedRect()
    for left, right in ((300, 340), (900, 1400), (1401, 1402)):
        timeline.update(QRect(left, row.top(), right - left, row.height()))
        patched = _picture(timeline, 1.)
        assert timeline._last_paint_stats.get('static_damage_patch') and different(patched, exact) <= 2


def test_a_chain_with_keys_of_its_own_moves_them_the_same_way(lane):
    document, record = rigged('posed')
    hair = next(part for part in rig.parts(document, record) if part.name == '左发')
    node = hair.pins[-1]
    document, record = document, dict(record, keys=dict(record['keys'], **{f'pin:{node}.x': [[200, 5., 'linear'], [600, 9., 'linear']],
                                                                          f'pin:{node}.y': [[200, 5., 'linear']]}))
    bind(lane.page, document, record)
    settle()
    lane.open()
    assert lane.part('左发').key_times == (200, 600)
    start = lane.key(200, '左发')
    lane.drag(start, QPointF(lane.timeline._time_to_x(320), start.y()))
    keys = lane.clip.effects[KEY]['keys']
    assert [row[0] for row in keys[f'pin:{node}.x']] == [320, 600] and [row[0] for row in keys[f'pin:{node}.y']] == [320]
    assert lane.page.undo_stack.undoText() == '移动「左发」的关键帧'
    lane.delete()
    assert lane.part('左发').key_times == (600,) and lane.page.undo_stack.undoText() == '删掉「左发」的关键帧'


def test_sixty_keys_each_is_the_one_under_the_pointer(lane):
    document, record = rigged('sixty')
    record['keys'] = {TURN: [[40 * index, float(index % 7), 'linear'] for index in range(60)]}
    page = lane.page  # noqa: F811
    bind(page, document, record)
    stretched(page, 2400)
    lane.open()
    lane.timeline.set_visible_window(0, 2600)
    y = lane.row('头').center().y()
    for index in (0, 1, 2, 29, 30, 58, 59):
        lane.mouse(PRESS, QPointF(lane.rows.key_x(lane.clip, 40 * index), y))
        assert lane.rows.chosen[2] == 40 * index
        lane.timeline.cancel_selection_gesture()
        lane.mouse(RELEASE, QPointF(lane.rows.key_x(lane.clip, 40 * index), y))
    for _turn in range(3):
        lane.click(lane.key(40 * 30))
        lane.delete()
        lane.page.undo_stack.undo()
        settle()
    assert len(lane.keys) == 60 and upper(page).clips


# ---------------------------------------------------------------- Delete

def take(lane, ms=400):
    lane.open()
    lane.click(lane.key(ms))
    assert lane.timeline.hasFocus() and lane.rows.chosen == (lane.clip.id, lane.part('头').id, ms)


def test_delete_takes_the_key_then_nothing_and_after_a_click_the_clip_as_before(lane):
    take(lane)
    lane.delete()
    assert lane.keys == [0, 800] and lane.page.undo_stack.undoText() == '删掉「头」的关键帧'
    assert lane.rows.chosen is None and len(upper(lane.page).clips) == 1
    nothing_more(lane)
    clip_id = lane.clip.id
    same_clip(lane)
    lane.delete()
    assert all(clip.id != clip_id for track in lane.page.project.video_tracks for clip in track.clips)
    lane.page.undo_stack.undo()
    settle()
    assert lane.keys == [0, 800]


def nothing_more(lane):
    """After a deletion Delete takes nothing, however often, and says why; a step back does not change that."""
    parts, keys, steps = names(lane), lane.keys, lane.steps
    lane.said.clear()
    for pause in (0, 250):                  # the page has caught up with the change by then
        QTest.qWait(pause)
        lane.delete()
        assert (names(lane), lane.keys, lane.steps, len(upper(lane.page).clips)) == (parts, keys, steps, 1)
    assert len(lane.said) == 2 and all('Delete' in words for words in lane.said)
    lane.page.undo_stack.undo()
    settle()
    parts, keys = names(lane), lane.keys
    lane.delete()
    assert (names(lane), lane.keys, len(upper(lane.page).clips)) == (parts, keys, 1)
    lane.page.undo_stack.redo()
    settle()


def names(lane):
    """Of the parts the clip has, whether it is open or not."""
    record = next(clip.effects[KEY] for track in lane.page.project.video_tracks for clip in track.clips
                  if KEY in (clip.effects or {}))
    return [part.name for part in rig.parts(store.get_document(record['doc']), record)]


def test_delete_goes_through_the_pages_keys(lane):
    take(lane)
    for _again in range(3):
        QTest.keyClick(lane.timeline, Qt.Key.Key_Delete)
        settle()
    assert lane.keys == [0, 800] and len(names(lane)) == 5 and len(upper(lane.page).clips) == 1


def test_a_held_delete_takes_one_key_and_never_the_clip(lane):
    from PySide6.QtGui import QKeyEvent
    take(lane)
    for repeated in (False, True, True, True):
        QApplication.sendEvent(lane.timeline, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, NONE, '', repeated))
        settle(2)
    assert lane.keys == [0, 800] and len(upper(lane.page).clips) == 1


def another_clip(lane):
    track = lane.page.project.video_tracks[0]
    rect = lane.timeline._video_track_rects()[track.id]
    lane.click(QPointF(lane.timeline._time_to_x(500), rect.bottom() - 12))


def same_clip(lane):
    rect = lane.timeline._video_track_rects()['V2']
    lane.click(QPointF(lane.timeline._time_to_x(500), rect.bottom() - 12))


def a_caption(lane):
    cue = lane.page.project.cues[0]
    rect = lane.timeline._track_layout()[0][cue.speaker_id]
    lane.click(QPointF(lane.timeline._time_to_x(450), rect.center().y()))


def the_empty_lane(lane):
    rect = lane.timeline._video_track_rects()['V2']
    lane.click(QPointF(lane.timeline._time_to_x(1500), rect.center().y()))


def everything(lane):
    lane.timeline.select_all_clips()
    settle()


def another_part_elsewhere(lane):
    elsewhere(lane, '手')


def elsewhere(lane, name):
    """The part is chosen as on the picture or in the card."""
    session = puppet_session.of(lane.page)
    session.select(lane.part(name).id)
    settle()
    assert session.selected == lane.part(name).id


def a_seam(lane):
    """In the list of transitions: the timeline is not told."""
    lane.timeline.selected_transition_id = 'seam'


def the_track(lane):
    rect = lane.timeline._video_track_rects()['V2']
    lane.click(QPointF(60, rect.top() + 8))


def the_ruler(lane):
    lane.click(QPointF(lane.timeline._time_to_x(1200), 25))


def folding(lane):
    lane.click(lane.rows.arrow(upper(lane.page), lane.clip).center())


def another_box(lane):
    lane.box = QLineEdit(lane.page, objectName='elsewhere')
    lane.box.show()
    lane.box.setFocus()
    settle()


def escape(lane):
    assert lane.timeline.cancel_selection_gesture()
    settle()


def the_right_button(lane):
    rect = lane.timeline._video_track_rects()['V1']
    lane.mouse(PRESS, QPointF(lane.timeline._time_to_x(500), rect.center().y()), RIGHT)
    lane.mouse(RELEASE, QPointF(lane.timeline._time_to_x(500), rect.center().y()), RIGHT)
    settle()


WAYS = (another_clip, same_clip, a_caption, the_empty_lane, everything, the_track, the_right_button, a_seam)
KEY_WAYS = {another_part_elsewhere: '手', folding: '头', another_box: '头', escape: '头'}     # the part that is next then


def playing(lane):
    for at in (100, 300, 700, 950):
        lane.timeline.set_playhead(at)
        lane.page.cue_controller.clear_clock_selection_for_video()
        puppet_session.of(lane.page).refresh()
        settle(2)


def scrolling(lane):
    lane.timeline.set_visible_window(300, 2000)
    settle()
    lane.timeline.set_visible_window(0, 2000)
    settle()


def zooming(lane):
    lane.timeline.set_visible_window(0, 4000)
    settle()
    lane.timeline.set_visible_window(0, 2000)
    settle()


def a_lanes_edge(lane):
    """Taken to make the lanes higher."""
    timeline = lane.timeline
    edge = next(target for target in timeline._track_resize_targets() if target[0] == 'audio' or target[1] == 'V1')
    at = QPointF(60, edge[2])
    assert timeline._track_resize_target_at(at.toPoint()) is not None
    lane.drag(at, at + QPointF(0, 6))
    timeline.set_track_heights({})
    settle()


def a_pan(lane):
    """With the middle button."""
    at = QPointF(lane.timeline._time_to_x(1500), lane.timeline._video_track_rects()['V2'].center().y())
    lane.mouse(PRESS, at, MIDDLE)
    lane.mouse(RELEASE, at, MIDDLE)
    settle()


@pytest.mark.parametrize('way', (the_ruler, a_pan, playing, scrolling, zooming, a_lanes_edge))
def test_what_chooses_nothing_leaves_the_key_or_the_part_to_delete(lane, way):
    take(lane)
    way(lane)
    lane.delete()
    assert lane.keys == [0, 800] and len(names(lane)) == 5
    way(lane)
    nothing_more(lane)
    for choose in (aim, elsewhere):
        choose(lane, '头' if choose is aim else '手')
        way(lane)
        assert asked(lane) == [True]
        way(lane)
        nothing_more(lane)
    assert not {'头', '手'} & set(names(lane)) and len(upper(lane.page).clips) == 1


def test_every_way_to_let_go_of_a_key(lane):
    """The key is not chosen any more, and is seen not to be. Delete means the part then, when that is still chosen, and
    else what it meant before."""
    for way in (*WAYS, *KEY_WAYS):
        let_go(lane, way)
        lane.timeline.selected_transition_id = ''
        lane.page.undo_stack.setIndex(1)
        settle()


def let_go(lane, way):
    take(lane)
    lit = drawn(lane.timeline).copy(lane.row('头').toAlignedRect())
    before = names(lane)
    way(lane)
    if way is a_seam:
        lane.rows.look()
    assert lane.rows.chosen is None, way.__name__
    if 'V2' in lane.rows.open:
        place = lane.key(400)
        box = QRect(round(place.x()) - 9, round(place.y()) - 9, 18, 18)
        row = lane.row('头').toAlignedRect()
        assert drawn(lane.timeline).copy(box) != lit.copy(box.translated(0, -row.top())), way.__name__
    if way is another_box:
        lane.timeline.setFocus()
        settle()
    part = KEY_WAYS.get(way)
    assert asked(lane) == [part is not None], way.__name__
    assert part is None or lane.there, way.__name__
    if lane.there:
        assert names(lane) == [name for name in before if name != part], way.__name__
        if lane.page.project.video_tracks[1:]:
            assert lane.keys == ([] if part == '头' else [0, 400, 800]), f'{way.__name__}: a key was taken that nobody meant'


def test_a_transition_chosen_after_a_key_is_what_delete_takes(lane):
    """On the puppet's own clip, which stays chosen meanwhile."""
    from twobyteasr.timeline.studio_transitions import set_transition, transition_records
    page, timeline = lane.page, lane.timeline  # noqa: F811
    page.undo_stack.push(media_graph_command(page.project, '淡入', lambda working: set_transition(
        working, 'video', 'V2', right_clip_id=working.video_tracks[1].clips[0].id, edge='in', duration_ms=300)))
    settle()
    take(lane)
    (record, box), = timeline._transition_rects()
    lane.click(box.center())
    assert timeline.selected_transition_id == record['id'] and lane.rows.chosen is None
    lane.delete()
    assert transition_records(page.project) == []
    assert lane.keys == [0, 400, 800] and len(upper(page).clips) == 1
    page.undo_stack.undo()
    settle()
    lane.click(timeline._transition_rects()[0][1].center())
    lane.click(lane.key(400))
    lane.delete()
    assert lane.keys == [0, 800] and len(transition_records(page.project)) == 1, 'and the other way round'


def test_a_sound_chosen_after_a_key_is_what_delete_takes(lane):
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    page, timeline = lane.page, lane.timeline  # noqa: F811

    def sound(working):
        film = working.video_tracks[0].clips[0]
        working.audio_tracks.append(AudioTrack('M', 'Music', [AudioClip(
            'song', film.asset_id, source_out_ms=1500, timeline_out_ms=1500)]))
    page.undo_stack.push(media_graph_command(page.project, '声音', sound))
    settle()

    def songs():
        return [clip.id for track in page.project.audio_tracks if track.id == 'M' for clip in track.clips]
    take(lane)
    middle = QPointF(timeline._time_to_x(700), timeline._audio_track_rects()['M'].center().y())
    at = middle + QPointF(0, 11)
    lane.click(middle)
    assert 'song' in timeline.selected_audio_clip_ids and lane.rows.chosen is None, \
        'a click on the volume line is a click on the sound under it (2026-12-18)'
    lane.click(at)
    assert 'song' in timeline.selected_audio_clip_ids and lane.rows.chosen is None
    lane.delete()
    assert songs() == [] and lane.keys == [0, 400, 800] and len(upper(page).clips) == 1
    page.undo_stack.undo()
    settle()
    lane.click(at)
    lane.click(lane.key(400))
    lane.delete()
    assert lane.keys == [0, 800] and songs() == ['song'] and len(upper(page).clips) == 1, 'and the other way round'


def test_the_key_stays_chosen_while_the_film_plays_and_the_caption_changes(lane):
    take(lane)
    for at in (100, 300, 700, 950):
        lane.timeline.set_playhead(at)
        lane.page.cue_controller.clear_clock_selection_for_video()
        puppet_session.of(lane.page).refresh()
        settle(2)
    assert lane.rows.chosen is not None
    lane.delete()
    assert lane.keys == [0, 800] and len(upper(lane.page).clips) == 1


def test_undoing_the_chosen_key_away_lets_go_of_it(lane):
    lane.open()
    session = puppet_session.of(lane.page)
    session.edit('加', lambda document, record: (document, rig.keyed(record, 'q2', 600, rotation=3.)))
    settle()
    lane.click(lane.key(600))
    assert lane.rows.chosen[2] == 600
    lane.page.undo_stack.undo()
    settle()
    assert lane.keys == [0, 400, 800] and lane.rows.chosen is None


def test_removing_the_part_of_the_chosen_key_lets_go_of_it(lane):
    take(lane)
    head = lane.part('头').id
    puppet_session.of(lane.page).edit('删', lambda document, record: rig.remove(document, record, head))
    settle()
    assert lane.rows.chosen is None and len(lane.rows.rows('V2')) == 4
    nothing_more(lane)


def test_a_key_trimmed_away_is_not_the_chosen_one(lane):
    """Trimmed with the keyboard nothing else is chosen meanwhile; Delete must not take a key nobody sees."""
    take(lane)
    chosen = lane.rows.chosen[2]

    def shorter(working):
        clip = working.video_tracks[1].clips[0]
        clip.source_out_ms = clip.timeline_out_ms = chosen
    lane.page.undo_stack.push(media_graph_command(lane.page.project, '短', shorter))
    settle()
    assert lane.rows.chosen is None and chosen in lane.keys


def test_typing_keeps_delete_to_the_box(lane, monkeypatch):
    take(lane)
    monkeypatch.setattr(lane.page, '_editing_has_focus', lambda: True)
    lane.delete()
    assert lane.keys == [0, 400, 800] and len(upper(lane.page).clips) == 1


def test_delete_in_the_middle_of_a_drag_removes_nothing(lane):
    lane.open()
    start = lane.key(400)
    lane.drag(start, start + QPointF(40, 0), drop=False)
    lane.delete()
    assert lane.keys == [0, 400, 800] and len(upper(lane.page).clips) == 1 and lane.rows.drag is not None
    lane.timeline.cancel_selection_gesture()


# ---------------------------------------------------------------- Delete with a part chosen

def aim(lane, name='头', x=60):
    """A click on the part's row: on its name, or at this x."""
    lane.open()
    lane.click(QPointF(x, lane.row(name).center().y()))
    assert lane.timeline.hasFocus() and lane.rows.chosen is None
    assert puppet_session.of(lane.page).selected == lane.part(name).id


def asked(lane):
    """Delete is pressed: what the rows say to it, False when it is not for the puppet."""
    answers, real = [], type(lane.rows).delete.__get__(lane.rows)
    lane.rows.delete = lambda: answers.append(real()) or answers[-1]
    try:
        lane.delete()
    finally:
        del lane.rows.delete
    return answers


def row_picture(lane, name='头'):
    """(the name, the row beside it) as they are drawn."""
    row, edge = lane.row(name).toAlignedRect(), lane.timeline.TRACK_HEADER_WIDTH
    picture = drawn(lane.timeline)
    return (picture.copy(QRect(0, row.top(), edge, row.height())),
            picture.copy(QRect(edge, row.top(), row.width() - edge, row.height())))


@pytest.mark.parametrize('name, beside', (('头', False), ('头', True), ('左发', False), ('左发', True), ('身体', True)))
def test_delete_after_a_click_on_a_row_takes_the_part_and_never_the_clip(lane, name, beside):
    lane.open()
    before, record = names(lane), lane.clip.effects[KEY]
    aim(lane, name, lane.timeline._time_to_x(600) if beside else 60)
    assert lane.seeks == []
    lane.delete()
    assert names(lane) == [other for other in before if other != name] and len(before) == 5
    assert lane.page.undo_stack.undoText() == f'删掉「{name}」' and lane.steps == 1
    assert len(upper(lane.page).clips) == 1 and lane.rows.chosen is None and len(lane.rows.rows('V2')) == 4
    assert lane.keys == ([] if name == '头' else [0, 400, 800])
    nothing_more(lane)
    lane.page.undo_stack.undo()
    settle()
    assert names(lane) == before and lane.clip.effects[KEY] == record and lane.rows.chosen is None
    same_clip(lane)
    lane.delete()
    assert not lane.there


def test_delete_for_a_part_goes_through_the_pages_keys_and_held_takes_one(lane):
    from PySide6.QtGui import QKeyEvent
    aim(lane)
    for repeated in (False, True, True, True):
        QApplication.sendEvent(lane.timeline, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, NONE, '', repeated))
        settle(2)
    for _again in range(2):
        QTest.keyClick(lane.timeline, Qt.Key.Key_Delete)
        settle()
    assert len(names(lane)) == 4 and '头' not in names(lane) and len(upper(lane.page).clips) == 1


def test_after_a_deletion_the_next_click_says_what_delete_means(lane):
    """A part, a key, another part, a part after a key."""
    aim(lane, '手')
    lane.delete()
    lane.click(lane.key(400))
    assert asked(lane) == [True] and lane.keys == [0, 800] and len(names(lane)) == 4
    aim(lane, '左发')
    assert asked(lane) == [True] and names(lane).count('左发') == 0 and len(names(lane)) == 3
    a_caption(lane)
    assert asked(lane) == [False]


def test_a_key_chosen_on_the_row_of_the_part_wins(lane):
    aim(lane)
    lane.click(lane.key(400))
    assert lane.rows.chosen == (lane.clip.id, lane.part('头').id, 400)
    lane.delete()
    assert lane.keys == [0, 800] and len(names(lane)) == 5
    nothing_more(lane)
    lane.click(lane.key(800))
    aim(lane)
    lane.delete()
    assert len(names(lane)) == 4, 'and the row clicked after the key'


@pytest.mark.parametrize('choose', (aim, elsewhere))
@pytest.mark.parametrize('opened', (True, False))
def test_every_way_to_choose_something_else_after_a_part(lane, choose, opened):
    """Delete means what it meant before then, with the rows open and folded, wherever the part was chosen."""
    session = puppet_session.of(lane.page)
    for way in WAYS:
        lane.open()
        same_clip(lane)
        choose(lane, '头')
        lit = row_picture(lane)
        if not opened:
            folding(lane)
            assert not lane.rows.open and session.selected is not None
        way(lane)
        if way is a_seam:
            lane.rows.look()
        assert session.selected is None, way.__name__
        if 'V2' in lane.rows.open:
            assert all(now != then for now, then in zip(row_picture(lane), lit)), way.__name__
        before = names(lane)
        assert asked(lane) == [False], way.__name__
        assert not lane.there or names(lane) == before, way.__name__
        lane.timeline.selected_transition_id = ''
        lane.page.undo_stack.setIndex(1)
        settle()


@pytest.mark.parametrize('choose', (aim, elsewhere))
def test_folding_does_not_end_the_parts_choice(lane, choose):
    lane.open()
    choose(lane, '头')
    folding(lane)
    assert not lane.rows.open
    lane.delete()
    assert '头' not in names(lane) and len(upper(lane.page).clips) == 1
    nothing_more(lane)
    folding(lane)
    nothing_more(lane)
    same_clip(lane)
    lane.delete()
    assert not lane.there, 'the clip was clicked'


def test_a_part_chosen_with_the_rows_never_opened(lane):
    select(lane.page, upper(lane.page), lane.clip)
    elsewhere(lane, '头')
    lane.delete()
    assert '头' not in names(lane) and len(upper(lane.page).clips) == 1
    nothing_more(lane)
    elsewhere(lane, '手')
    the_track(lane)
    assert asked(lane) == [False]


# ---- the three ways the clip went though a part was lit
def test_a_pin_just_placed_goes_and_not_the_clip_after_a_click_in_the_ruler(lane):
    from .test_puppet_canvas import DOWN, UP, editor_of, mouse, on, ready
    page = lane.page  # noqa: F811
    select(page, upper(page), lane.clip)
    editor = editor_of(page)
    ready(editor)
    before = names(lane)
    assert editor.set_tool('bend')
    try:
        spot = on(editor, 500, 620)
        mouse(page, DOWN, spot)
        mouse(page, UP, spot)
        settle()
        placed = puppet_session.of(page).selected
        assert placed is not None and len(names(lane)) == len(before) + 1
        the_ruler(lane)
        assert puppet_session.of(page).selected == placed
        QTest.keyClick(lane.timeline, Qt.Key.Key_Delete)
        settle()
        assert names(lane) == before and len(upper(page).clips) == 1
        nothing_more(lane)
    finally:
        editor.stop()


def a_box(lane):
    """Drawn over both clips, from the empty end of the upper lane."""
    rects = lane.timeline._video_track_rects()
    lane.drag(QPointF(lane.timeline._time_to_x(1500), rects['V2'].center().y()),
              QPointF(lane.timeline._time_to_x(1200), rects['V1'].center().y()),
              QPointF(lane.timeline._time_to_x(300), rects['V1'].center().y()))


def a_second_clip(lane):
    """Both, as a click with Ctrl leaves them."""
    same_clip(lane)
    other = lane.page.project.video_tracks[0].clips[0].id
    lane.timeline._publish_clip_selection(ClipSelection(video_ids={lane.clip.id, other}))
    settle()


@pytest.mark.parametrize('several', (everything, a_box, a_second_clip))
def test_a_part_chosen_after_several_clips_is_what_delete_takes(lane, several):
    select(lane.page, upper(lane.page), lane.clip)
    several(lane)
    assert lane.timeline._unified_selection and lane.timeline.clip_selection().count > 1
    lane.timeline.selected_video_track_id, lane.timeline.selected_video_clip_id = 'V2', lane.clip.id
    clips = [clip.id for track in lane.page.project.video_tracks for clip in track.clips]
    elsewhere(lane, '头')
    lane.delete()
    assert '头' not in names(lane)
    for _again in range(2):
        assert asked(lane) == [True]
    assert [clip.id for track in lane.page.project.video_tracks for clip in track.clips] == clips
    elsewhere(lane, '手')
    everything(lane)
    assert asked(lane) == [False] and not lane.there, 'and the other way round'


def test_with_the_picture_in_front_and_the_film_running_the_part_goes(lane):
    """The tools let go of the picture's keys while the film runs: the page gets them."""
    from .test_puppet_canvas import editor_of
    page = lane.page  # noqa: F811
    scene = page.video_compositor
    select(page, upper(page), lane.clip)
    editor = editor_of(page)
    assert editor.set_tool('select')
    try:
        elsewhere(lane, '头')
        scene.setFocus()
        page.video.playback_state_changed.emit(False)
        scene._paused = False
        settle()
        assert scene.hasFocus() and scene._crop_editing() is None
        for _again in range(3):
            QTest.keyClick(scene, Qt.Key.Key_Delete)
            settle()
        assert len(names(lane)) == 4 and '头' not in names(lane) and len(upper(page).clips) == 1
    finally:
        scene._paused = True
        page.video.playback_state_changed.emit(True)
        editor.stop()


def test_a_transition_chosen_after_a_part_is_what_delete_takes(lane):
    """Chosen in the list of transitions, which tells nobody, with the puppet's clip still chosen."""
    from twobyteasr.timeline.studio_transitions import set_transition, transition_records
    page = lane.page  # noqa: F811
    page.undo_stack.push(media_graph_command(page.project, '淡入', lambda working: set_transition(
        working, 'video', 'V2', right_clip_id=working.video_tracks[1].clips[0].id, edge='in', duration_ms=300)))
    settle()
    aim(lane)
    lane.timeline.selected_transition_id = transition_records(page.project)[0]['id']
    lane.delete()
    assert transition_records(page.project) == [] and len(names(lane)) == 5 and len(upper(page).clips) == 1
    page.undo_stack.undo()
    settle()
    lane.timeline.selected_transition_id = transition_records(page.project)[0]['id']
    elsewhere(lane, '手')
    lane.delete()
    assert '手' not in names(lane) and len(transition_records(page.project)) == 1, 'and the other way round'


def test_another_part_is_the_one_delete_takes(lane):
    aim(lane)
    aim(lane, '手')
    lane.delete()
    assert '头' in names(lane) and '手' not in names(lane)


@pytest.mark.parametrize('spent', (False, True))
def test_a_caption_chosen_with_the_keyboard_after_a_part(lane, spent):
    aim(lane)
    if spent:
        lane.delete()
    before = names(lane)
    lane.page._step_cue(1)
    settle()
    assert lane.timeline.selected_video_clip_id == '' and asked(lane) == [False]
    assert not lane.there or names(lane) == before


def differ(now, then):
    """In how many pixels."""
    return [sum(a.pixel(x, y) != b.pixel(x, y) for x in range(a.width()) for y in range(a.height())) for a, b in zip(now, then)]


def test_the_part_delete_takes_is_seen_to_be_it_on_its_row_and_in_the_card(lane):
    card = lane.page.puppet_card

    def in_the_card():
        return [row.part.name for row in card.rows if row.part is not None and not row.isHidden() and row.lit]
    lane.open()
    elsewhere(lane, '头')
    lit = row_picture(lane)
    assert drawn(lane.timeline) == whole(lane.timeline) and in_the_card() == ['头']
    aim(lane, '手')
    assert in_the_card() == ['手'] and min(differ(row_picture(lane), lit)) > 300
    aim(lane)
    assert differ(row_picture(lane), lit) == [0, 0], 'it is the same wherever it was chosen'
    lane.click(lane.key(400))
    assert differ(row_picture(lane), lit)[0] > 150, 'the key is next, not the part'
    lane.delete()
    assert differ(row_picture(lane), lit)[0] > 150, 'nothing is next'
    elsewhere(lane, '头')
    assert differ(row_picture(lane), lit)[0] == 0, 'chosen again'
    lane.delete()
    assert '头' not in names(lane) and in_the_card() == []


def test_a_part_deleted_on_the_picture_or_in_the_card_is_followed_by_nothing(lane):
    """Delete there takes the part; the next one lands here, and the clip would be next."""
    from .test_puppet_canvas import editor_of
    page, editor = lane.page, editor_of(lane.page)  # noqa: F811
    aim(lane)
    assert editor.set_tool('select')
    try:
        elsewhere(lane, '手')
        page.video_compositor.setFocus()
        settle()
        assert page.video_compositor.hasFocus()
        QTest.keyClick(page.video_compositor, Qt.Key.Key_Delete)
        settle()
        assert '手' not in names(lane) and '头' in names(lane)
        nothing_more(lane)
    finally:
        editor.stop()
    lane.timeline.setFocus()
    nothing_more(lane)
    elsewhere(lane, '左发')
    page.puppet_card.remove.click()
    settle()
    assert '左发' not in names(lane)
    nothing_more(lane)
    aim(lane)
    QTest.keyClick(lane.timeline, Qt.Key.Key_Delete)
    settle()
    assert '头' not in names(lane) and len(names(lane)) == 2 and len(upper(page).clips) == 1
    nothing_more(lane)


def test_after_a_key_the_same_part_chosen_again_is_what_delete_takes(lane):
    """Nothing in the session is another than it was then."""
    for choose in (aim, elsewhere):
        lane.open()
        ms = lane.keys[0]
        lane.click(lane.key(ms))
        lane.delete()
        assert ms not in lane.keys and asked(lane) == [True] and '头' in names(lane)
        choose(lane, '头')
        lane.delete()
        assert '头' not in names(lane) and len(upper(lane.page).clips) == 1
        lane.page.undo_stack.setIndex(1)
        settle()


def test_typing_keeps_delete_to_the_box_with_a_part_chosen_too(lane, monkeypatch):
    aim(lane)
    monkeypatch.setattr(lane.page, '_editing_has_focus', lambda: True)
    lane.delete()
    assert len(names(lane)) == 5 and len(upper(lane.page).clips) == 1


def test_esc_leaves_the_part_to_delete(lane):
    aim(lane)
    QTest.keyClick(lane.timeline, Qt.Key.Key_Escape)
    settle()
    lane.delete()
    assert '头' not in names(lane) and len(upper(lane.page).clips) == 1


def test_a_part_taken_away_by_undo_is_followed_by_nothing(lane):
    session = puppet_session.of(lane.page)
    aim(lane)
    head = lane.part('头').id
    session.edit('删', lambda document, record: rig.remove(document, record, head))
    settle()
    nothing_more(lane)
    lane.page.undo_stack.undo()
    added = []

    def more(document, record):
        document, part = rig.add_pin(document, 'position', (300, 820), name='尾巴')
        added.append(part)
        return document, record
    session.edit('加', more)
    settle()
    aim(lane, '尾巴')
    lane.page.undo_stack.undo()
    settle()
    assert asked(lane) == [True] and len(names(lane)) == 5 and len(upper(lane.page).clips) == 1


def test_another_project_forgets_the_part(lane):
    for deleted in (False, True):
        aim(lane, '手' if deleted else '头')
        if deleted:
            lane.delete()
        project = lane.page.project
        lane.timeline.set_project(None)
        puppet_session.of(lane.page).refresh()
        assert puppet_session.of(lane.page).selected is None and lane.rows.spent is None
        lane.timeline.set_project(project)
        settle()
        assert lane.rows.delete() is False


def test_on_a_locked_track_the_part_stays(lane, monkeypatch):
    lane.open()
    monkeypatch.setattr(upper(lane.page), 'locked', True)
    puppet_session.of(lane.page).refresh()
    settle()
    aim(lane)
    lane.said.clear()
    lane.delete()
    assert len(names(lane)) == 5 and len(upper(lane.page).clips) == 1 and lane.steps == 0
    assert len(lane.said) == 1 and '锁定' in lane.said[0] and puppet_session.of(lane.page).selected is not None


def test_the_row_of_a_puppet_without_parts_is_the_clip(lane):
    document, record = rigged('bare')
    for part in rig.parts(document, record):
        document, record = rig.remove(document, record, part.id)
    bind(lane.page, document, record)
    settle()
    lane.open()
    (part, rect), = lane.rows.rows('V2')
    lane.click(QPointF(60, rect.center().y()))
    assert part is None and lane.rows.chosen is None and asked(lane) == [False]


# ---------------------------------------------------------------- menus, locks

@pytest.fixture
def menus(monkeypatch):
    """What the menus hold; the first action whose words are in ``pick`` is picked."""
    from twobyteasr.design import studio_theme
    from twobyteasr.studio import studio_video_flow

    class Menus(list):
        pick = ''
    found = Menus()

    class Shown(QMenu):
        def exec(self, *_args):
            found.append({action.text(): action.isEnabled() for action in self.actions() if action.text()})
            for action in self.actions():
                if found.pick and action.text() == found.pick:
                    action.trigger()
    for module in (studio_theme, studio_video_flow):
        monkeypatch.setattr(module, 'create_studio_menu', lambda parent=None, **_options: Shown(parent))
    return found


def menu_at(lane, at):
    at = QPointF(at)
    lane.mouse(PRESS, at, RIGHT)
    lane.mouse(RELEASE, at, RIGHT)
    QApplication.sendEvent(lane.timeline, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at.toPoint(),
                                                            lane.timeline.mapToGlobal(at.toPoint())))
    settle()


def test_the_menu_of_a_key(lane, menus, monkeypatch):
    lane.open()
    asked = []
    monkeypatch.setattr(lane.page.timeline, 'video_track_menu_requested',
                        SimpleNamespace(emit=lambda *what: asked.append(what[:2])))
    menus.pick = '跳到这里'
    menu_at(lane, lane.key(800))
    assert menus == [{'删掉这个关键帧': True, '跳到这里': True}] and asked == []
    assert lane.rows.chosen[2] == 800 and lane.seeks == [.8]
    menus.pick = '删掉这个关键帧'
    menu_at(lane, lane.key(400))
    assert lane.keys == [0, 800] and lane.page.undo_stack.undoText() == '删掉「头」的关键帧'
    menu_at(lane, QPointF(lane.rows.key_x(lane.clip, 600), lane.row('头').center().y()))
    menu_at(lane, QPointF(50, lane.row('左发').center().y()))
    assert len(menus) == 2 and asked == [('V2', lane.clip.id)] * 2
    assert lane.timeline.selected_track_header is None


def test_the_menu_of_a_chain_can_tune_wind(lane, menus, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from twobyteasr.puppet import rig
    lane.open()
    session = puppet_session.of(lane.page)
    name = lane.part('左发').id
    before = rig.feel(session.document(), name)['wind']
    menus.pick = f'风  {round(100 * before)}%…'
    wanted = 72 if round(100 * before) != 72 else 38
    monkeypatch.setattr(QInputDialog, 'getInt', lambda *_: (wanted, True))
    menu_at(lane, QPointF(60, lane.row('左发').center().y()))
    assert menus[-1][menus.pick] and rig.feel(session.document(), name)['wind'] == pytest.approx(wanted / 100)
    lane.page.undo_stack.undo()
    settle()
    assert rig.feel(session.document(), name)['wind'] == pytest.approx(before)


def test_the_menu_on_a_name_offers_to_delete_the_part(lane, menus):
    lane.open()
    for at in (QPointF(lane.rows.key_x(lane.clip, 600), lane.row('头').center().y()),
               QPointF(lane.timeline._time_to_x(500), lane.timeline._video_track_rects()['V2'].bottom() - 12)):
        menu_at(lane, at)
    assert len(menus) == 2 and not [words for menu in menus for words in menu if '「' in words]
    assert '删除视频片段' in menus[0], 'the clip\'s own menu'
    menus.clear()
    menus.pick = '删掉「头」'
    menu_at(lane, QPointF(60, lane.row('头').center().y()))
    assert len(menus) == 1 and next(iter(menus[0].items())) == ('删掉「头」', True) and '删除视频片段' in menus[0]
    assert '头' not in names(lane) and lane.page.undo_stack.undoText() == '删掉「头」' and len(upper(lane.page).clips) == 1
    nothing_more(lane)
    menus.clear()
    menus.pick = ''
    menu_at(lane, QPointF(60, lane.row('手').center().y()))
    assert '删掉「手」' in menus[0] and puppet_session.of(lane.page).selected == lane.part('手').id
    lane.delete()
    assert '手' not in names(lane) and len(upper(lane.page).clips) == 1, 'the row is what was clicked last'


def test_on_a_locked_track_everything_is_shown_and_nothing_moves(lane, menus, monkeypatch):
    lane.open()
    monkeypatch.setattr(upper(lane.page), 'locked', True)
    puppet_session.of(lane.page).refresh()
    settle()
    lane.said.clear()
    lane.click(lane.key(400))
    assert lane.rows.chosen[2] == 400 and lane.said == [] and lane.seeks == [.4]
    lane.drag(lane.key(400), lane.key(400) + QPointF(90, 0))
    assert lane.keys == [0, 400, 800] and len(lane.said) == 1 and '锁定' in lane.said[0]
    lane.delete()
    assert lane.keys == [0, 400, 800] and len(upper(lane.page).clips) == 1 and lane.rows.chosen is not None
    menu_at(lane, lane.key(400))
    assert menus == [{'删掉这个关键帧': False, '跳到这里': True}]
    menu_at(lane, QPointF(60, lane.row('头').center().y()))
    assert menus[1]['删掉「头」'] is False


# ---------------------------------------------------------------- playing, and the picture that is kept

def test_playing_draws_nothing_again(lane):
    take(lane)
    timeline = lane.timeline
    drawn(timeline)
    lane.swings.asked.clear()
    for at in range(0, 1000, 90):
        timeline.set_playhead(at)
        puppet_session.of(lane.page).refresh()
        settle(1)
        assert timeline._static_damage is None and not timeline._static_timeline_dirty
    assert lane.swings.asked == []


@pytest.mark.parametrize('dpr', (1., 1.25, 1.5, 2.))
def test_what_is_drawn_again_is_what_a_whole_picture_would_show(lane, dpr):
    timeline = lane.timeline
    lane.open()
    whole(timeline, dpr)
    session = puppet_session.of(lane.page)
    steps = (lambda: session.select(lane.part('头').id), lambda: lane.click(lane.key(400)),
             lambda: lane.drag(lane.key(400), lane.key(400) + QPointF(50, 0), drop=False),
             lambda: timeline.cancel_selection_gesture(), lambda: lane.click(QPointF(60, lane.row('右耳').center().y())))
    for index, step in enumerate(steps):
        step()
        patched = drawn(timeline, dpr)
        assert patched == whole(timeline, dpr), index
        if index in (0, 2, 3):
            assert not timeline._static_timeline_dirty


def test_panning_zooming_and_thumbnails_keep_the_rows_right(lane, monkeypatch):
    timeline = lane.timeline
    stretched(lane.page, 6000)
    lane.open()
    timeline.set_visible_window(0, 2000)
    whole(timeline)
    for start in (200, 590, 330, 1100):
        timeline.set_visible_window(start, 2000)
        moved = _picture(timeline, 1.)
        assert timeline._last_paint_stats.get('static_pan_patch'), timeline._last_paint_stats
        # the scrolled picture is that of the start it was scrolled to, part of a pixel beside
        monkeypatch.setattr(timeline, 'visible_start_ms', timeline._static_timeline_cache[3][0])
        rows = QRect(0, 0, timeline._content_right(), timeline.height()) & lane.rows.block('V2').toAlignedRect()
        assert different(moved.copy(rows), whole(timeline).copy(rows)) <= 2, start
        timeline.visible_start_ms = start
        whole(timeline)
    boxes = timeline._video_lane_boxes()
    assert not any(box.contains(lane.row('头').center().toPoint()) for box in boxes), 'only the lanes have labels that stick'
    before = whole(timeline)
    assert timeline._paint_static_rects(timeline._static_timeline_cache[1], timeline._timeline_palette(), 1., boxes,
                                        timeline._static_timeline_cache[3][4])
    assert timeline._static_timeline_cache[1].toImage() == before


def different(a, b):
    """The largest difference of a channel of a pixel."""
    import numpy as np
    assert a.size() == b.size()
    first, second = (np.frombuffer(image.constBits(), np.uint8, image.sizeInBytes()).astype(np.int16) for image in (a, b))
    return int(np.abs(first - second).max())


def test_a_ripple_slides_the_picture_and_the_rows_are_right(lane):
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    timeline = lane.timeline
    lane.open()
    timeline.reindex_project()
    whole(timeline)
    command = ripple_ranges_command(lane.page.project, [(500, 620)])
    lane.page.undo_stack.push(command)
    timeline.publish_caption_view(state_for(lane.page.project))
    slid = _picture(timeline, 1.)
    rows = QRect(0, 0, timeline._content_right(), timeline.height()) & lane.rows.block('V2').toAlignedRect()
    exact = whole(timeline)
    assert different(slid.copy(rows), exact.copy(rows)) <= 2


def test_the_rows_are_part_of_the_layout_the_picture_stands_for(lane):
    timeline = lane.timeline
    folded = timeline._static_layout_signature()
    lane.open()
    assert timeline._static_layout_signature() != folded
    bottom = lane.rows.block('V2').bottom()
    assert timeline._video_tracks_rect().contains(QRectF(0, bottom - ROW, 10, ROW - 1))


# ---------------------------------------------------------------- what comes over the rows

def test_a_drop_a_dragged_clip_and_the_razor_over_the_rows_mean_the_clips_lane(lane):
    from twobyteasr.studio import timeline_lane_target as lanes
    from twobyteasr.studio.effects_library_ui import at_point
    timeline = lane.timeline
    lane.open()
    over = QPoint(round(timeline._time_to_x(600)), round(lane.row('右耳').center().y()))
    assert timeline._video_track_at(over) == 'V2' and timeline._audio_track_at(over) == ''
    target = lanes.resolve(timeline, over)
    assert (target.kind, target.track_id) == ('track', 'V2')
    assert timeline._media_target_at(over)[2].id == lane.clip.id
    assert at_point(timeline, over, 'effect').clip == lane.clip.id
    under = QPoint(over.x(), round(timeline._video_track_rects()['V1'].center().y()))
    assert lanes.resolve(timeline, under).track_id == 'V1'
    band = lanes.placeholder(timeline, 1)
    assert band[1] == timeline._video_track_rects()['V2'].top() or band[1] >= lane.rows.block('V2').bottom()
    # 2026-12-17: a lane's edge is dragged by its ↕ handle at the right end, never over the rows.
    grip = timeline._track_resize_grip(lane.rows.block('V2').top()).center()
    assert timeline._track_resize_target_at(QPoint(round(grip.x()), round(grip.y()) + 2)) is None
    assert timeline._track_resize_target_at(QPoint(round(grip.x()), round(grip.y()) - 2)) is not None
    assert timeline._track_resize_target_at(QPoint(over.x(), round(grip.y()) - 2)) is None
    assert timeline._media_edge_at(QPoint(round(timeline._time_to_x(lane.clip.timeline_out_ms)), over.y())) is None
    timeline.set_tool_mode('razor')
    lane.mouse(PRESS, over)
    lane.mouse(RELEASE, over)
    settle()
    assert len(upper(lane.page).clips) == 2


def test_the_pointer_over_the_rows_shows_what_it_can_do(lane):
    lane.open()
    timeline = lane.timeline
    lane.mouse(MOVE, lane.key(400), None)
    assert timeline.cursor().shape() == Qt.CursorShape.SizeHorCursor
    lane.mouse(MOVE, QPointF(60, lane.row('头').center().y()), None)
    assert timeline.cursor().shape() == Qt.CursorShape.PointingHandCursor and timeline.toolTip() == '头'
    lane.mouse(MOVE, lane.rows.arrow(upper(lane.page), lane.clip).center(), None)
    assert timeline.cursor().shape() == Qt.CursorShape.PointingHandCursor and timeline.toolTip() == '收起木偶的部位'
    rect = timeline._video_track_rects()['V2']
    lane.mouse(MOVE, QPointF(timeline._time_to_x(500), rect.center().y() + 8), None)
    assert timeline.cursor().shape() == Qt.CursorShape.ArrowCursor and timeline.toolTip() == ''


def test_a_double_click_is_one_click_and_renames_no_track(lane):
    asked = []
    lane.timeline.video_track_action_requested.connect(lambda track, action: asked.append(action))
    at = lane.rows.arrow(upper(lane.page), lane.clip).center()
    for kind in (PRESS, RELEASE, TWICE, RELEASE):
        lane.mouse(kind, at)
    settle()
    assert lane.rows.open == {'V2': lane.clip.id} and lane.seeks == [] and not asked.count('rename')
    for kind in (PRESS, RELEASE, TWICE, RELEASE):
        lane.mouse(kind, QPointF(60, lane.row('头').center().y()))
    settle()
    assert 'rename' not in asked and lane.rows.open


def test_a_repaint_of_the_heads_or_of_the_lanes_alone_draws_the_rows_too(lane):
    timeline = lane.timeline
    lane.open()
    lane.swings.answer()
    timeline.set_playhead(1700)
    exact, block, video = whole(timeline), lane.rows.block('V2').toAlignedRect(), timeline._video_tracks_rect().toAlignedRect()
    heads = QRect(0, block.top(), timeline.TRACK_HEADER_WIDTH - 1, block.height())
    for part, seen in ((heads, heads), (video.adjusted(0, 1, 0, -1), QRect(heads.topLeft(), QPoint(800, heads.bottom())))):
        picture = exact.copy()
        painter = QPainter(picture)
        painter.setClipRect(part)
        timeline._paint_timeline_contents(painter, QPaintEvent(part), timeline._timeline_palette())
        if painter.isActive():
            painter.end()
        wrong = {x for y in range(seen.top(), seen.bottom() + 1) for x in range(seen.left(), seen.right() + 1)
                 if picture.pixel(x, y) != exact.pixel(x, y)}
        # but for the lines of the time grid, which that path has never drawn
        lines = [timeline.TRACK_HEADER_WIDTH, *(timeline._time_to_x(ms) for ms in range(0, 2001, 100))]
        assert not [x for x in wrong if min(abs(x - line) for line in lines) > 2], part


# ---------------------------------------------------------------- the room there is

@pytest.mark.parametrize('height, every', ((760, False), (1400, True)))
def test_opening_takes_room_from_the_picture_up_to_the_default_share_and_gives_it_back(lane, height, every):
    page, timeline = lane.page, lane.timeline  # noqa: F811
    page.resize(1520, height)
    settle()
    page._apply_default_timeline_height()
    settle()
    before, folded = page.workspace_splitter.sizes(), rectangles(timeline)
    lane.open()
    above, below = page.workspace_splitter.sizes()
    assert below <= max(round(sum(before) * .45), before[1] + 2 * ROW + FOOT) + 1 and above >= 240
    assert (len(lane.rows.rows('V2')) == 5) is every and len(lane.rows.rows('V2')) >= 2
    lane.click(lane.rows.arrow(upper(page), lane.clip).center())
    assert page.workspace_splitter.sizes() == before and rectangles(timeline) == folded
    if every:
        lane.open()
        page.workspace_splitter.setSizes([above - 60, below + 60])
        page.workspace_splitter.splitterMoved.emit(above - 60, 1)
        moved = page.workspace_splitter.sizes()
        lane.click(lane.rows.arrow(upper(page), lane.clip).center())
        assert page.workspace_splitter.sizes() == moved, 'where the user put it'


def test_the_project_keeps_the_divider_where_it_is_with_everything_folded(lane):
    page, divider = lane.page, lane.page.workspace_splitter  # noqa: F811

    def kept():
        page._capture_studio_state()
        return list(page.project.studio_state['layout']['workspace_sizes'])
    divider.setSizes([10_000, 1])           # no room for rows
    settle()
    folded = divider.sizes()
    assert kept() == folded
    lane.open()
    assert divider.sizes()[1] > folded[1] and kept() == folded, 'the rows made room for themselves'
    folding(lane)
    assert divider.sizes() == folded == kept()
    lane.open()
    divider.moveSplitter(divider.sizes()[0] - 30, 1)
    settle()
    assert kept() == divider.sizes() != folded, 'moved by hand: that is where the user wants it'


def test_a_small_timeline_shows_fewer_rows_and_never_fewer_than_its_minimum_counts(lane):
    crowd(lane.page)
    lane.open()
    timeline = lane.timeline
    least = timeline.horizontal_scrollbar.height() if timeline.horizontal_scrollbar.isVisible() else 0
    for height in (timeline.minimumHeight(), timeline.minimumHeight() + 50, timeline.minimumHeight() + 400):
        timeline.setFixedHeight(height)
        settle()
        rows = lane.rows.rows('V2')
        assert 2 <= len(rows) <= 6
        assert timeline._stack_bottom() <= timeline._canvas_bottom()
        assert timeline._track_viewport().height() >= 56 - least, 'as folded at its minimum'
        assert timeline._video_track_rects()['V1'].bottom() <= timeline._canvas_bottom() + 1
    assert len(rows) == 6


# ---------------------------------------------------------------- words

def test_every_sentence_is_translated():
    source = ROOT / 'twobyteasr/studio/timeline_puppet_rows.py'
    spoken = {call.args[0].value for call in ast.walk(ast.parse(source.read_text(encoding='utf-8')))
              if isinstance(call, ast.Call) and getattr(call.func, 'id', getattr(call.func, 'attr', '')) in ('tr', 'bind_text', 'say')
              for call in [ast.Call(func=call.func, args=[arg for arg in call.args if isinstance(arg, ast.Constant)
                                                         and isinstance(arg.value, str)][:1], keywords=[])] if call.args}
    assert len(spoken) >= 7, spoken
    for language in ('en', 'ja'):
        catalogue = json.loads((ROOT / f'twobyteasr/locales/{language}.json').read_text(encoding='utf-8'))
        assert not [words for words in spoken if not catalogue.get(words)], language
