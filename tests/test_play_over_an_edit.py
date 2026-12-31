"""An edit moves the film under the player: what the loaded edit list still holds plays on from it.

The whole Studio page with its real transport, seek hold and sound requests. Only the player process and the
sound device are replaced: what they are asked is written down, and they answer when the test says so.
"""
from __future__ import annotations

import os
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_cut_jump_playback_20261127 import _project, _segments
from twobyteasr.playback.playback_plan import invalidate_playback_plan
from twobyteasr.studio.studio_media_availability import StudioMediaAvailability
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.studio_edit_sequence import (
    delete_timeline_range, replace_runtime_sequence, sequence_of, split_at_playhead,
)
from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence


class Player:
    """Answers like the player: a load or a seek is on screen as soon as it was asked, at that place."""
    running = True
    source_epoch = 0

    def __init__(self):
        self.asked = []
        self.path, self.at, self.generation, self.paused, self.sequence = '', 0., 0, True, 0
        self.answering = True
        self.end = None

    def did(self, *names):
        return [row for row in self.asked if row[0] in names]

    def post_load_at(self, path, seconds, *, generation, **options):
        self.asked.append(('load', os.path.basename(path), round(seconds * 1000)))
        self.path, self.at, self.generation, self.end = path, seconds, generation, None
        return True

    def post_seek(self, seconds, *, accurate=True, generation=0, **options):
        self.asked.append(('seek', round(seconds * 1000)))
        self.end = options.get('source_out_ms', self.end)
        if self.end is not None and seconds * 1000 >= self.end:
            self.asked.append(('stands at the old end', self.end))
        self.at, self.generation = seconds, generation
        return True

    def post_set_paused(self, paused, *, position_seconds=None):
        self.asked.append(('pause' if paused else 'run',))
        self.paused = paused
        return True

    def post_set_speed(self, value):
        return True

    def post_source_out(self, milliseconds):
        self.end = milliseconds
        return True

    def observed_position(self):
        return dict(position=self.at, source_generation=self.generation, actor_sequence=self.sequence, paused=self.paused,
                    observed_monotonic_ts=time.monotonic(), playback_rate=1., seeking=False, seek_completed=True)

    def observed_properties(self):
        return {}

    def observed_property(self, name, default=None):
        return default

    def set_raw_overlay(self, *args, **kwargs):
        pass

    remove_overlay = set_subtitle_file = set_raw_overlay


class Studio:
    def __init__(self, page, player):
        self.page, self.player, self.project = page, player, page.project
        self.video, self.engine = page.video, page.audio_engine

    def turn(self, seconds=0., until=lambda: False):
        end = time.monotonic() + seconds
        while True:
            QApplication.processEvents()
            if self.player.answering and self.video._playback_clock.exact_seek_pending:
                self.arrive()
            if until() or time.monotonic() >= end:
                return
            time.sleep(.002)

    def arrive(self, at_ms=None):
        """The player shows this place of its file (default: where it was sent)."""
        if at_ms is not None:
            self.player.at = at_ms / 1000
        self.player.sequence += 1
        row = self.player.observed_position()
        snapshot, accepted, reason = self.video._playback_clock.observe(
            self.video._source_position_to_project_ms(row['position']), source_generation=row['source_generation'],
            actor_sequence=row['actor_sequence'], observed_monotonic_ts=row['observed_monotonic_ts'],
            playback_rate=1., paused=self.video._paused, seeking=False, seek_completed=True, discontinuity=True)
        assert accepted, reason
        self.video._adopt_playback_snapshot(snapshot)

    def edit(self, change, target, live=True):
        """What the native edit does: the new film, then the player plays on or is sent to ``target``."""
        sequence = change(sequence_of(self.project))
        replace_runtime_sequence(self.project, sequence)
        sync_primary_video_track_from_sequence(self.project, sequence)
        invalidate_playback_plan(self.project, 'native_ripple')
        self.page._active_video_preview_clip_id = ''            # the page forgets the clip before the player is told
        if not (live and self.page._continue_live_edit(split=False)):
            self.page.timeline.set_playhead(target)
            self.page._seek(target / 1000)

    def cut(self, begin, end, live=True):
        """Q or W: take a stretch out of the film. A trimmed clip keeps its name, as the native edit does it."""
        def change(sequence):
            names = {(s.source_path, s.source_out_ms): s.id for s in sequence.segments}
            changed = delete_timeline_range(sequence, begin, end)
            for s in changed.segments:
                s.id = names.pop((s.source_path, s.source_out_ms), s.id)
            return changed
        self.edit(change, begin, live)

    def list_ready(self):
        cut = self.page._cut_preview
        self.turn(5, until=lambda: cut.worker is None and cut.ready is not None and not cut.writing.isActive())
        assert cut.ready is not None

    def play_from(self, at_ms):
        """A film standing still at a place, its list in the player, then Space."""
        self.page._seek(at_ms / 1000)
        self.list_ready()
        self.turn(.4)
        self.page._toggle_playback()
        self.turn(.05, until=lambda: not self.video._paused)
        assert not self.video._paused
        self.arrive(at_ms)
        self.player.asked.clear()

    @property
    def sound(self):
        return self.engine._last_payload

    def shows(self, project_ms):
        """The source time the edited film has here."""
        clip = next(s for s in _segments(self.project) if s.timeline_in_ms <= project_ms < s.timeline_out_ms)
        return clip.source_in_ms + project_ms - clip.timeline_in_ms

    def plays(self, list_ms):
        """The source time the player's file has at one of its own times."""
        spec = self.page._cut_preview.bound[1]
        begin = 0
        for run in spec.runs:
            if begin <= list_ms < begin + run.end_ms - run.start_ms:
                return run.start_ms + list_ms - begin
            begin += run.end_ms - run.start_ms
        raise AssertionError(f'{list_ms} is not in the list')

    def together(self):
        """Picture and sound come from the same place, and it is the edited film's own."""
        now = int(self.video.visual_position() * 1000)
        file_ms = self.video._media_time_mapping.project_to_source_ms(
            now, timeline_in_ms=self.video._project_timeline_in_ms, source_in_ms=self.video._project_source_in_ms)
        sound_ahead = self.sound['source_ms'] - self.sound['project_ms']
        assert abs(file_ms - now - sound_ahead) <= 1
        assert self.sound['source_path'] == self.player.path
        assert self.plays(int(file_ms)) == self.shows(now)
        return now


@pytest.fixture
def studio(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_CUT_PREVIEW', '')
    project = _project(tmp_path)
    for asset in project.media_pool:
        asset.offline = False
        asset.video_metadata = dict(has_video=True, width=1920, height=1080, fps=25)
        asset.audio_metadata = dict(has_audio=True, sample_rate=48000)
    monkeypatch.setattr(StudioMediaAvailability, '_apply_checked', lambda *_args: None)   # the recording is an empty file
    page = SubtitleStudioPage()
    player = Player()
    page.project = project
    page.timeline.project = project
    video, engine = page.video, page.audio_engine
    video.controller = player
    video._startup_state, video._media_attached, video._media_path = 'READY', True, project.media.path
    video._navigation_visible = True
    monkeypatch.setattr(page, 'isVisible', lambda: True)
    monkeypatch.setattr(engine, '_flush_sync', lambda: None)
    monkeypatch.setattr(engine, 'ready_for_playback', lambda: not getattr(player, 'silent', False))
    invalidate_playback_plan(project, 'test')
    page._refresh_edit_playback_state()
    made = Studio(page, player)
    try:
        yield made
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_an_edit_behind_the_playhead_sends_the_player_nothing(studio):
    """Q while playing: the head of the clip goes, the sample on screen and all that follows stays."""
    studio.play_from(24_000)
    generation = studio.sound['transport_generation']
    studio.cut(20_000, 24_000)
    assert studio.player.did('load', 'seek', 'pause') == []
    assert not studio.video._paused
    assert studio.sound['transport_generation'] == generation
    now = studio.together()
    assert 20_000 <= now < 20_500
    assert abs(studio.page.timeline.playhead_ms - now) < 100


def test_ten_edits_in_a_row_while_playing_keep_the_place(studio):
    studio.play_from(24_000)
    for _ in range(10):
        at = int(studio.video.visual_position() * 1000)
        begin = next(s for s in _segments(studio.project) if s.timeline_in_ms <= at < s.timeline_out_ms).timeline_in_ms
        studio.cut(begin, at)
        studio.together()
        studio.arrive(studio.player.at * 1000 + 300)              # the film runs on
    assert studio.player.did('load', 'seek', 'pause') == []
    assert studio.together() < 20_500


def test_cutting_what_plays_next_is_one_seek_in_the_loaded_list(studio):
    """W while playing: the film goes on with the next clip, which is in the list already."""
    studio.play_from(24_000)
    studio.cut(24_000, 30_000)
    studio.turn(.1, until=lambda: not studio.video._paused)
    assert studio.player.did('load') == []
    assert studio.player.did('seek') == [('seek', 30_000)]
    assert not studio.video._paused
    assert abs(studio.together() - 24_000) < 300


def test_captions_nobody_sees_are_written_after_the_cut_and_seen_ones_at_once(studio, monkeypatch):
    """The page draws the captions itself in most projects. The player's own copy is hidden then, and can wait."""
    page, asked = studio.page, []
    monkeypatch.setattr(page, '_refresh_ass_preview', lambda: asked.append('now'))
    page._preview_timer.timeout.disconnect()
    page._preview_timer.timeout.connect(lambda: asked.append('later'))
    for drawn, first in ((True, []), (False, ['now'])):
        monkeypatch.setattr(page, '_caption_scene', SimpleNamespace(active=drawn, close=lambda: None), raising=False)
        page._preview_timer.stop()
        asked.clear()
        page._cut_preview.captions_moved()
        assert asked == first
        assert page._preview_timer.isActive() is drawn
    monkeypatch.setattr(page, '_caption_scene', SimpleNamespace(active=True, close=lambda: None))
    asked.clear()
    page._cut_preview.captions_moved()
    studio.turn(.4, until=lambda: asked)
    assert asked == ['later']                     # never left out


def test_a_sample_that_is_gone_is_not_found_in_another_use_of_the_same_shot(studio):
    """The same recording twice in the film: cutting one of them never continues in the other."""
    import dataclasses

    def twice(sequence):
        rows = [dataclasses.replace(s, id=s.id + '-again', timeline_in_ms=s.timeline_in_ms + 50_000,
                                    timeline_out_ms=s.timeline_out_ms + 50_000) for s in sequence.segments]
        sequence.segments = [*sequence.segments, *rows]
        return sequence
    studio.edit(twice, 0)
    studio.play_from(24_000)
    studio.cut(24_000, 30_000)
    studio.turn(.1, until=lambda: not studio.video._paused)
    assert abs(studio.together() - 24_000) < 300


def test_an_edit_further_on_plays_on_and_hands_over_there(studio):
    studio.play_from(24_000)
    studio.cut(32_000, 34_000)
    assert studio.player.did('load', 'seek', 'pause') == []
    studio.arrive(31_970)
    studio.page._position_changed(31.97, _bypass_throttle=True)
    studio.turn(.2, until=lambda: bool(studio.player.did('load', 'seek')) and not studio.video._paused)
    assert studio.player.did('load', 'seek') == [('seek', 34_000)]
    assert abs(studio.together() - 32_000) < 300
    assert not studio.player.did('stands at the old end')     # it played on into what was cut out (2026-12-25)


def test_after_an_edit_standing_still_play_only_runs(studio):
    """The list of the film as it is now is in the player before Space, whatever was cut."""
    studio.play_from(24_000)
    studio.page._toggle_playback()
    assert studio.video._paused
    studio.edit(lambda sequence: delete_timeline_range(sequence, 21_000, 23_000), 22_000)
    studio.list_ready()
    studio.turn(.6)
    studio.player.asked.clear()
    studio.page._toggle_playback()
    studio.turn(.05, until=lambda: not studio.video._paused)
    assert studio.player.asked == [('run',)]
    studio.together()


def test_undo_while_standing_still_finds_the_list_still_loaded(studio):
    studio.play_from(24_000)
    studio.page._toggle_playback()
    before = sequence_of(studio.project)
    import copy
    before = copy.deepcopy(before)
    studio.cut(20_000, 24_000)
    studio.player.asked.clear()
    studio.edit(lambda _sequence: before, 24_000)
    studio.turn(.5)
    assert studio.player.did('load') == []
    studio.page._toggle_playback()
    studio.turn(.05, until=lambda: not studio.video._paused)
    assert abs(studio.together() - 24_000) < 300


def test_the_original_is_not_loaded_when_the_new_list_is_there(studio):
    """Loaded once at the place, with no second exact seek behind it."""
    studio.play_from(24_000)
    cut = studio.page._cut_preview
    studio.page._toggle_playback()
    cut.abandon()
    studio.player.asked.clear()
    studio.page._seek(33.)
    studio.turn(.6)
    loads = [row for row in studio.player.did('load') if row[1].endswith('.edl')]
    assert len(loads) == 1
    assert loads and loads[-1][2] == 33_000
    after = studio.player.asked[studio.player.asked.index(loads[-1]) + 1:]
    assert [row for row in after if row[0] == 'seek'] == []


def test_pause_during_the_wait_of_an_edit_wins(studio):
    studio.play_from(24_000)
    studio.player.answering = False
    studio.player.silent = True
    studio.cut(24_000, 30_000)
    studio.turn(.05)
    assert studio.video.playback_intended
    studio.page._toggle_playback()
    studio.player.answering, studio.player.silent = True, False
    studio.turn(.3)
    assert studio.video._paused and not studio.video.playback_intended
    assert studio.player.did('run') == []


def test_no_start_without_sound_after_an_edit(studio):
    studio.play_from(24_000)
    studio.player.silent = True
    studio.cut(24_000, 30_000)
    studio.turn(.3)
    assert studio.player.did('run') == [] and studio.video._paused and studio.video.playback_intended
    studio.player.silent = False
    studio.video._advance_buffered_play()
    assert studio.player.did('run') == [('run',)]


def test_a_razor_while_playing_leaves_the_player_alone(studio):
    studio.play_from(24_000)
    studio.edit(lambda sequence: split_at_playhead(sequence, 24_000), 24_000)
    assert studio.player.did('load', 'seek', 'pause') == []
    studio.together()


def test_nothing_wakes_up_while_the_film_stands_still(studio):
    studio.play_from(24_000)
    studio.page._toggle_playback()
    studio.cut(20_000, 24_000)
    studio.list_ready()
    studio.turn(.8)
    cut = studio.page._cut_preview
    assert not cut.settling.isActive() and cut.worker is None


@pytest.mark.parametrize('early', (.3, 2.3, 4.9))
def test_the_last_picture_of_what_was_cut_out_does_not_load_another_list(studio, early):
    """The player reported a place 3 ms before the new piece: not in the film, so the newest list was loaded, 0.6 s."""
    studio.play_from(24_000)
    studio.player.answering = False
    studio.cut(24_000, 30_000)
    studio.turn(.05)
    assert studio.player.did('seek', 'load') == [('seek', 30_000)]
    studio.arrive(30_000 - early)
    studio.turn(4, until=lambda: not studio.video._paused)
    assert studio.player.did('seek', 'load') == [('seek', 30_000)] and not studio.video._paused
    assert studio.page.timeline.playhead_ms >= 24_000


def test_the_player_is_sent_past_the_last_picture_of_what_was_cut_out(studio, monkeypatch):
    from twobyteasr.playback import studio_mpv
    sent = lambda place: studio.video._player_target(place / 1000 + 5, place, 'list.edl')
    assert sent(24_000) == 29                                     # another player keeps the plain place
    monkeypatch.setattr(studio_mpv, 'MpvController', Player)
    begins = [piece.timeline_in_ms for piece in _segments(studio.project)]
    assert len(begins) > 2
    for place in begins:
        if place == 0:
            assert sent(place) == 5
            continue
        # The earliest acceptable picture must still be in this list piece,
        # even with a seek three milliseconds into it.
        start = place / 1000 + 5
        assert start < sent(place) - studio_mpv.LANDS_EARLY_S < start + .0001
        assert sent(place + 3) == pytest.approx(sent(place))
        assert sent(place + 6) == (place + 6) / 1000 + 5
        assert studio.video._player_target(start, place, 'source.mp4') == start
    assert studio.video._player_target(0., 0) == 0.


@pytest.mark.parametrize('early', (1, 4))
@pytest.mark.parametrize('fps', (60, 30, 24, 23.976))
@pytest.mark.parametrize('key', 'QW')
def test_a_picture_that_begins_just_before_the_new_piece_does_not_stop_the_film(studio, monkeypatch, fps, early, key):
    """The player answers an exact seek with the picture that covers the place, up to 5 ms before it (2026-12-25).

    It was sent there again for every such answer: the film stood still for ever, and the button said it played."""
    studio.project.media_pool[0].video_metadata['fps'] = fps
    monkeypatch.setattr(type(studio.page._cut_preview), 'place', lambda *_args: '')      # no list yet: the recording itself plays
    studio.page._seek(24)
    studio.turn(.2)
    studio.page._cut_preview.abandon()
    studio.page._refresh_edit_playback_state()
    studio.page._toggle_playback()
    studio.turn(.5, until=lambda: not studio.video._paused)
    assert studio.page._playback_mode == 'mapped' and not studio.video._paused
    studio.player.asked.clear()
    studio.player.answering = False
    begin, end, into = (20_000, 24_000, 24_000) if key == 'Q' else (24_000, 30_000, 30_000)
    studio.cut(begin, end, live=False)
    studio.turn(.05)
    assert studio.player.did('seek') == [('seek', into)]
    studio.arrive(into - early)
    studio.turn(4, until=lambda: not studio.video._paused)      # the recording here is an empty file: its reader has to fail first
    assert studio.player.did('seek', 'load') == [('seek', into)] and not studio.video._paused
    assert not studio.video._seek_hold_active and abs(studio.page.timeline.playhead_ms - begin) < 700
