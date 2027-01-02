"""W, Q, undo and redo while the film plays: the sound sets the time and the picture meets it.

The page, the player and the clock are stand-ins, so every order of events is written down here and repeats.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QObject

from twobyteasr.studio import edit_continuity
from twobyteasr.studio.edit_continuity import EditContinuity, continuity_of

APP = QCoreApplication.instance() or QCoreApplication([])


class Plan:
    """The clip (A1, linked) up to ``cut``, then the next film; the BGM (A2) from ``bgm`` on."""

    def __init__(self, cut=None, removed=0):
        self.cut, self.removed = cut, removed

    def audio_at(self, at):
        clip = ('a.mkv', at + self.removed) if self.cut is None or at < self.cut else ('b.mkv', at - self.cut)
        return [dict(audio_track_id='A1', source_path=clip[0], source_ms=clip[1]),
                dict(audio_track_id='A2', source_path='bgm.wav', source_ms=at)]


class Engine:
    def __init__(self):
        self.at, self.offset, self.held, self.silent = 5000., 0, False, []

    def timeline_position_ms(self):
        return None if self.at is None else self.at + self.offset

    def hold_timeline(self):
        self.held = True

    def release_timeline(self):
        self.held = False

    def move_timeline(self, delta):
        self.offset += int(delta)

    def silence_tracks(self, tracks):
        self.silent.append(sorted(tracks))


class Video:
    def __init__(self):
        self.playback_intended, self._paused = True, False
        self._seek_hold_active = self._buffered_play_pending = False
        self._startup_state, self._media_has_video, self._playback_rate = 'READY', True, 1.
        self._clock_only = self._external_clock_enabled = self._playback_source_dead = False
        self._playback_clock = SimpleNamespace(exact_seek_pending=False, generation=7)
        self.shown = 5.
        self.controller = SimpleNamespace(running=True, observed_position=self.observed)
        self.seek_hold = SimpleNamespace(token=1)
        self.resumed, self.asked = [], 0
        self._resume_after_seek_hold = self.resumed.append

    def observed(self):
        return dict(position=self.shown, observed_monotonic_ts=CLOCK.now)

    def visual_position(self):
        return self.shown

    def begin_caption_seek_hold(self):
        self._seek_hold_active = self._paused = True

    def _advance_buffered_play(self):
        self.asked += 1


CLOCK = SimpleNamespace(now=100., monotonic=lambda: CLOCK.now)


class Page(QObject):
    def __init__(self):
        super().__init__()
        self.audio_engine, self.video, self.project = Engine(), Video(), SimpleNamespace(plan=Plan())
        self.timeline = SimpleNamespace(playhead_ms=5000)
        self.sought, self.traces = [], []

    def _studio_trace(self, name, **fields):
        self.traces.append((name, fields))

    def _seek(self, seconds):
        """As the page does it: the continuity says where the picture goes, then the seek is sent."""
        asked = round(seconds * 1000)
        went = continuity_of(self).seek_target(asked)
        self.sought.append((asked, went))
        self.timeline.playhead_ms = went
        self.video.shown = went / 1000
        self.video._playback_clock.exact_seek_pending = True
        self.video._playback_clock.generation += 1
        continuity_of(self).sought()

    def landed(self, late_ms=0.):
        """The first frame at or after the target stands there."""
        self.video._playback_clock.exact_seek_pending = False
        self.video.shown += late_ms / 1000


@pytest.fixture
def page(monkeypatch):
    CLOCK.now = 100.
    monkeypatch.setattr(edit_continuity, 'time', CLOCK)
    monkeypatch.setattr('twobyteasr.playback.playback_plan.playback_plan', lambda project: project.plan)
    monkeypatch.setattr('twobyteasr.timeline.studio_edit_sequence.timeline_duration_ms', lambda _project: 60_000)
    return Page()


def passes(page, ms):
    CLOCK.now += ms / 1000
    page.audio_engine.at += ms


def w(page, silence=('A1',)):
    playing = continuity_of(page)
    at = page.timeline.playhead_ms = round(page.audio_engine.timeline_position_ms())
    assert playing.begin(silence)
    page.project.plan = Plan(cut=at)
    playing.edited(at)
    page._seek(at / 1000)
    return playing, at


def test_w_stops_the_picture_first_and_seeks_it_ahead_of_the_sound(page):
    playing = continuity_of(page)
    assert playing.begin(('A1',))
    assert page.video._paused and page.audio_engine.held and page.audio_engine.silent == [['A1']] and page.sought == []
    playing.edited(5000)
    passes(page, 30)        # what the edit itself took; the sound went on
    page._seek(5.)
    assert page.sought == [(5000, 5030 + edit_continuity.LEAD_MS)]
    assert page.audio_engine.offset == 0


def test_the_picture_starts_when_the_sound_is_there(page):
    playing, _ = w(page)
    target = playing.target_ms
    assert not playing.ready(lambda: False)         # not decoded yet
    page.landed()
    passes(page, 60)
    assert not playing.ready(lambda: True) and playing.timer.isActive()
    passes(page, target - page.audio_engine.at - 1)
    assert playing.ready(lambda: True)
    playing.hold_ended(True)
    assert not playing.active and not page.audio_engine.held


def test_a_frame_past_the_target_is_shown_when_it_is_due(page):
    playing, _ = w(page)
    page.landed(late_ms=25)
    passes(page, playing.target_ms - page.audio_engine.at)
    assert not playing.ready(lambda: True)          # the picture that stands there is of 25 ms later
    passes(page, 25)
    assert playing.ready(lambda: True)


def test_q_takes_the_sound_back_with_the_film(page):
    """The film's own sound is unbroken, only the BGM moves: nothing has to be silenced."""
    playing = continuity_of(page)
    assert playing.begin()
    page.project.plan = Plan(removed=2000)
    playing.edited(3000, 5000)
    passes(page, 20)
    page._seek(3.)
    assert page.audio_engine.offset == -2000
    assert page.sought == [(3000, 3020 + edit_continuity.LEAD_MS)]
    assert page.audio_engine.silent[-1] == []


def test_a_plan_that_changes_the_clip_here_silences_that_track_only(page):
    playing = continuity_of(page)
    assert playing.begin()
    page.project.plan = Plan(cut=4000)              # as an undo of W does
    playing.edited(5000)
    page._seek(5.)
    assert page.audio_engine.silent == [['A1']]


def test_the_undo_of_a_far_edit_takes_the_sound_along(page):
    playing = continuity_of(page)
    assert playing.begin()
    playing.edited(1000)
    page._seek(1.)
    assert page.audio_engine.offset == -4000 and page.sought == [(1000, 1000 + edit_continuity.LEAD_MS)]
    assert playing.active and page.audio_engine.held


def test_the_user_seek_wins(page):
    playing, _ = w(page)
    page._seek(20.)
    assert page.sought[-1] == (20000, 20000)
    assert not playing.active and not page.audio_engine.held and playing.target_ms is None


def test_a_picture_that_is_late_is_sought_further_ahead_and_then_the_fence_has_it(page):
    playing, _ = w(page)
    ahead = []
    for _ in range(edit_continuity.TRIES):
        page.landed()
        passes(page, playing.target_ms - page.audio_engine.at + edit_continuity.LATE_MS + 1)
        assert not playing.ready(lambda: True)
        APP.processEvents()
        assert playing.active
        ahead.append(page.sought[-1][1] - page.sought[-1][0])
    assert ahead == sorted(ahead) and ahead[-1] - ahead[0] >= 150
    page.landed()
    passes(page, playing.target_ms - page.audio_engine.at + 500)
    assert not playing.ready(lambda: True)
    APP.processEvents()
    assert not playing.active and page.sought[-1][0] == page.sought[-1][1]


def test_a_retry_does_not_wait_longer_than_a_seek_takes(page):
    """The list is loaded by then. A retry as far ahead as the edit itself stood still for 0.3 s with nothing left to do."""
    playing, _ = w(page)
    playing.lead = 400.
    page.landed()
    passes(page, playing.target_ms - page.audio_engine.at + 100)
    assert not playing.ready(lambda: True)
    lead = playing.lead
    APP.processEvents()
    assert page.sought[-1][1] - page.sought[-1][0] == 150
    page.landed()
    assert not playing.ready(lambda: True) and playing.lead == lead         # its quick seek says nothing about the next edit
    passes(page, 150)
    assert playing.ready(lambda: True)


def test_a_retry_of_the_edit_before_is_void(page):
    playing, _ = w(page)
    page.landed()
    passes(page, playing.target_ms - page.audio_engine.at + 100)
    assert not playing.ready(lambda: True)          # its retry is queued
    w(page)
    count = len(page.sought)
    APP.processEvents()
    assert len(page.sought) == count


def test_w_after_w_keeps_one_hold_and_the_plan_that_is_heard(page):
    playing, _ = w(page)
    heard = playing.plan
    passes(page, 40)
    w(page)
    assert playing.active and playing.plan is heard and page.audio_engine.held


def test_a_pause_while_the_picture_waits_ahead_stands_where_the_sound_was(page):
    """Otherwise the picture stayed 0.15 s ahead of the sound after the next Play, for good."""
    playing, _ = w(page)
    page.landed()
    passes(page, 40)
    page.video.playback_intended = False
    playing.hold_ended(False)
    APP.processEvents()
    assert not playing.active and page.sought[-1] == (5040, 5040)


def test_a_seek_right_after_that_pause_is_not_overruled(page):
    playing, _ = w(page)
    page.video.playback_intended = False
    playing.hold_ended(False)
    page._seek(30.)
    APP.processEvents()
    assert page.sought[-1] == (30000, 30000)


def test_an_edit_that_failed_gets_its_picture_back(page):
    playing = continuity_of(page)
    assert playing.begin(('A1',)) and playing.forgotten.isActive()
    passes(page, edit_continuity.FORGOTTEN_MS)
    playing.forgotten.timeout.emit()
    assert page.sought == [(5600, 5600 + edit_continuity.LEAD_MS)]
    assert not playing.forgotten.isActive()


def test_an_edit_of_the_captions_seeks_once_the_page_is_painted(page):
    playing = continuity_of(page)
    assert playing.begin()
    playing.edited(5000)
    page._published_seek = object()
    playing.finish_edit()
    assert page.sought == []
    playing.forgotten.timeout.emit()        # the paint never came
    assert len(page.sought) == 1


def started(page, late_ms):
    """The picture is told to start with the sound, and does ``late_ms`` later."""
    playing, _ = w(page)
    page.landed()
    passes(page, playing.target_ms - page.audio_engine.at)
    assert playing.ready(lambda: True)
    playing.hold_ended(True)
    page.video._paused = page.video._seek_hold_active = False
    passes(page, 200)
    page.video.shown += (200 - late_ms) / 1000
    count = len(page.sought)
    playing._settled()
    return playing, len(page.sought) - count


@pytest.mark.parametrize('late, again', [(0, 0), (35, 0), (-20, 0), (130, 1)])
def test_a_picture_that_a_busy_player_started_late_is_put_right_once(page, late, again):
    playing, sought = started(page, late)
    assert sought == again and playing.active == bool(again)
    if again:
        page.landed()
        passes(page, playing.target_ms - page.audio_engine.at)
        assert playing.ready(lambda: True)
        playing.hold_ended(True)
        page.video._paused = page.video._seek_hold_active = False
        passes(page, 200)
        playing._settled()              # late again: this computer does not do better, the picture is left alone
        assert len(page.sought) == 2 and not playing.active


def test_the_look_after_an_edit_means_nothing_after_a_seek(page):
    playing, _ = w(page)
    page.landed()
    passes(page, playing.target_ms - page.audio_engine.at)
    playing.hold_ended(True)
    page.video._paused = page.video._seek_hold_active = False
    page._seek(30.)
    count = len(page.sought)
    page.video._playback_clock.exact_seek_pending = False
    playing._settled()
    assert len(page.sought) == count


@pytest.mark.parametrize('why', ['paused', 'speed', 'shuttle', 'no sound', 'user seek', 'own clock', 'dead', 'review'])
def test_where_the_sound_cannot_go_on_the_ordinary_seek_does_it(page, why):
    video = page.video
    if why == 'paused':
        video.playback_intended = False
    elif why == 'speed':
        video._playback_rate = 1.25
    elif why == 'shuttle':
        page._shuttle_speed = 2.
    elif why == 'no sound':
        page.audio_engine.at = None
    elif why == 'user seek':
        video._seek_hold_active = True
    elif why == 'own clock':
        video._external_clock_enabled = True
    elif why == 'dead':
        video._playback_source_dead = True
    else:
        page._review_playback = object()
    playing = continuity_of(page)
    assert not playing.begin(('A1',))
    assert not page.audio_engine.held and page.audio_engine.silent == []
    page._seek(5.)
    assert page.sought == [(5000, 5000)]


def test_near_the_end_of_the_film_the_ordinary_seek_does_it(page):
    page.audio_engine.at = 59_900.
    playing, at = w(page)
    assert not playing.active and page.sought == [(at, at)]


def test_only_the_films_own_sound_counts_as_linked():
    def clip(at, end, link=None, name=''):
        return SimpleNamespace(id=name, timeline_in_ms=at, timeline_out_ms=end, linked_video_clip_id=link)
    video = SimpleNamespace(id='V1', locked=False, clips=[clip(0, 4000, name='v')])
    project = SimpleNamespace(video_tracks=[video], audio_tracks=[
        SimpleNamespace(id='own', clips=[clip(0, 4000, 'v')]),
        SimpleNamespace(id='bgm', clips=[clip(0, 9000)]),
        SimpleNamespace(id='shared', clips=[clip(0, 4000, 'v'), clip(4000, 5000)]),
        SimpleNamespace(id='later', clips=[clip(6000, 9000, 'v')])])
    import twobyteasr.timeline.studio_clip_edit as edits
    keep = edits.video_track_locked
    edits.video_track_locked = lambda *_a: False
    try:
        assert edit_continuity.linked_audio_tracks(project, 1000) == ['own', 'shared']
        assert edit_continuity.linked_audio_tracks(project, 3500) == ['own']        # an effect of its own follows at once
    finally:
        edits.video_track_locked = keep


def test_a_page_without_player_or_engine_has_no_continuity():
    assert continuity_of(SimpleNamespace()) is None
    assert continuity_of(QObject()) is None
    assert isinstance(continuity_of(Page()), EditContinuity)
