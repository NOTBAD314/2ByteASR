"""One speed for a clip, and what goes with it on the main track (2026-12-23)."""
import json

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.timeline.clip_speed import clip_speed_command
from twobyteasr.timeline.studio_caption_timeline import DISABLED_KEY, _remember, _words
from twobyteasr.timeline.studio_clip_edit import ClipCollision, clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import (add_audio_clip, add_media_asset, add_video_clip, create_audio_track,
                                                   create_video_track, detach_clip_audio)
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition
from twobyteasr.timeline.video_keyframes import MOTION

SECONDS = 12


class Film:
    """12 s of a recording with sound, cut at 4 and 8 s, a caption every two seconds, and an undo stack."""

    def __init__(self, folder):
        QApplication.instance() or QApplication([])
        project = SubtitleProject(StudioMedia(str(folder/'film.mkv'), 'film.mkv', SECONDS*1000, 'speed', width=320, height=180),
                                  cues=[StudioCue(str(n), n*2000, n*2000 + 1500, f'第 {n} 句') for n in range(6)])
        project.validate()
        project.media_pool[0].video_metadata.update(has_video=True, width=320, height=180, fps=25)
        project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
        self.project = load_project(save_project(project, folder/'film.2byteproj'))
        bind_studio_reader(self.project)
        self.folder, self.stack = folder, QUndoStack()
        self.pool = {}
        for name, length, video in (('贴图.png', 5000, True), ('短片.mp4', 60_000, True), ('音乐.mp3', 60_000, False)):
            self.pool[name] = add_media_asset(self.project, folder/name, duration_ms=length, video_metadata=dict(
                has_video=video, width=320, height=180), audio_metadata=dict(has_audio=not video)).asset_id
        for at_ms in (4000, 8000):
            clip = next(clip for clip in self.main if clip.timeline_in_ms < at_ms < clip.timeline_out_ms)
            self.stack.push(clip_edit_command(self.project, 'V1', 'split', clip_id=clip.id, time_ms=at_ms))

    @property
    def main(self):
        return self.project.video_tracks[0].clips

    def by_hand(self, change):
        self.stack.push(media_graph_command(self.project, '手改', change))

    def put(self, name, start_ms, end_ms, track='', **effects):
        """A file of the pool on a track of its own (or the named one); its clip id."""
        made = []

        def drop(working):
            video = name != '音乐.mp3'
            tracks = working.video_tracks if video else working.audio_tracks
            lane = next((lane for lane in tracks if track and lane.name == track), None)
            if lane is None:
                lane = create_video_track(working, track or name) if video else create_audio_track(working)
                lane.name = track or name
            clip = (add_video_clip if video else add_audio_clip)(
                working, lane.id, self.pool[name], timeline_in_ms=start_ms, source_in_ms=0, source_out_ms=end_ms - start_ms)
            if effects:
                clip.effects = {**clip.effects, **effects}
            made.append(clip.id)
        self.by_hand(drop)
        return made[0]

    def find(self, clip_id):
        return next(clip for tracks in (self.project.video_tracks, self.project.audio_tracks) for track in tracks
                    for clip in track.clips if clip.id == clip_id)

    def when(self, clip_id):
        clip = self.find(clip_id)
        return clip.timeline_in_ms, clip.timeline_out_ms

    def cues(self):
        return [(cue.start_ms, cue.end_ms) for cue in self.project.cues]

    def speed(self, clip_id, rate, **more):
        track = next(track for track in self.project.video_tracks if any(clip.id == clip_id for clip in track.clips))
        self.stack.push(clip_speed_command(self.project, track.id, clip_id, rate, **more))

    def everything(self):
        return json.dumps(self.project.to_dict(), ensure_ascii=False, sort_keys=True)


@pytest.fixture
def film(tmp_path):
    found = Film(tmp_path)
    yield found
    found.stack.clear()


def refused(film, clip_id, rate, **more):
    before = film.everything()
    with pytest.raises(ValueError) as caught:
        film.speed(clip_id, rate, **more)
    assert film.everything() == before
    return str(caught.value)


# ---------------------------------------------------------------- the main track

def test_what_follows_comes_earlier_and_the_words_are_said_faster(film):
    middle, last = film.main[1].id, film.main[2].id
    late, whoosh = film.put('贴图.png', 9000, 10_000), film.put('音乐.mp3', 8500, 9000)
    sequence = sequence_of(film.project)
    sequence.markers = [TimelineMarker('m1', 6000), TimelineMarker('m2', 10_000)]
    sequence.in_point_ms, sequence.out_point_ms = 1000, 9000
    cue = film.project.cues[2]
    spoken = ((0, 4200, 4600), (2, 5000, 5400), (4, 5400, 5500))
    _remember(film.project, cue, cue, [dict(text=cue.text[at], char_start=at, char_end=at + 1, start_ms=start, end_ms=end,
                                            evidence_ref='') for at, start, end in spoken], 'exact_token_text')
    before = film.everything()
    film.speed(middle, 2)
    assert film.when(middle) == (4000, 6000) and film.find(middle).playback_rate == 2.
    assert (film.find(middle).source_in_ms, film.find(middle).source_out_ms) == (4000, 8000)
    assert film.when(last) == (6000, 10_000) and film.when(late) == (7000, 8000) and film.when(whoosh) == (6500, 7000)
    assert film.cues() == [(0, 1500), (2000, 3500), (4000, 4750), (5000, 5750), (6000, 7500), (8000, 9500)]
    words, _reason = _words(film.project, film.project.cues[2])
    assert [(word['start_ms'], word['end_ms']) for word in words] == [(4100, 4300), (4500, 4700), (4700, 4750)]
    sequence = sequence_of(film.project)
    assert [mark.time_ms for mark in sequence.markers] == [5000, 8000]
    assert (sequence.in_point_ms, sequence.out_point_ms) == (1000, 7000)
    assert [(part.timeline_in_ms, part.timeline_out_ms) for part in sequence.segments] == [(0, 4000), (4000, 6000), (6000, 10_000)]
    sound = next(clip for clip in film.project.audio_tracks[0].clips if clip.linked_video_clip_id == middle)
    assert (sound.timeline_in_ms, sound.timeline_out_ms, sound.playback_rate) == (4000, 6000, 2.)
    film.stack.undo()
    assert film.everything() == before
    film.stack.redo()
    assert film.when(late) == (7000, 8000) and film.cues()[4] == (6000, 7500)


def test_slower_pushes_what_follows(film):
    middle, last = film.main[1].id, film.main[2].id
    late = film.put('贴图.png', 8000, 9000)
    film.speed(middle, .5)
    assert film.when(middle) == (4000, 12_000) and film.when(last) == (12_000, 16_000) and film.when(late) == (12_000, 13_000)
    assert film.cues()[2:5] == [(4000, 7000), (8000, 11_000), (12_000, 13_500)]


def test_a_caption_across_the_edge_is_scaled_only_inside(film):
    cue = film.project.cues[1]
    cue.end_ms = 5000
    film.speed(film.main[1].id, 2)
    assert film.cues()[1] == (2000, 4500)


def test_captions_that_do_not_follow_cuts_stay(film):
    film.project.studio_state[DISABLED_KEY] = [film.project.cues[0].speaker_id]
    before = film.cues()
    film.speed(film.main[1].id, 2)
    assert film.cues() == before


@pytest.mark.parametrize('start, end', [(5000, 6000), (3000, 5000), (7000, 9000)])
def test_a_picture_that_is_not_across_all_of_it_is_named(film, start, end):
    film.put('贴图.png', start, end)
    said = refused(film, film.main[1].id, 2)
    assert '贴图.png' in said and '4–8' not in said.split('贴图.png')[0]


def test_a_held_picture_across_all_of_it_lasts_as_long(film):
    keys = {MOTION: {'scale_x': [[500, 1., 'linear'], [2000, 1.2, 'linear'], [6000, 1.5, 'linear']]}}
    over = film.put('贴图.png', 3000, 10_000, **keys)
    film.speed(film.main[1].id, 2)
    assert film.when(over) == (3000, 8000) and film.find(over).source_out_ms == 5000
    # what was keyed on it stays with the moment of the film it was keyed for: 3.5, 5 and 9 s
    assert [point[0] for point in film.find(over).effects[MOTION]['scale_x']] == [500, 1500, 4000]


def test_a_film_across_all_of_it_would_be_out_of_step(film):
    film.put('短片.mp4', 0, 12_000)
    assert '短片.mp4' in refused(film, film.main[1].id, 2)


def test_music_ends_earlier_and_is_never_stretched(film):
    music = film.put('音乐.mp3', 0, 12_000)
    middle = film.main[1].id
    film.speed(middle, 2)
    assert film.when(music) == (0, 10_000) and film.find(music).source_out_ms == 10_000
    film.stack.undo()
    film.speed(middle, .5)
    assert film.when(music) == (0, 12_000) and film.find(music).source_out_ms == 12_000


def test_every_refusal_says_what_to_do_first(film):
    middle = film.main[1].id
    for put, step in ((('贴图.png', 5800, 6800), '切开'), (('短片.mp4', 0, 12_000), '剪短'), (('音乐.mp3', 5000, 5400), '移开')):
        film.put(*put)
        said = refused(film, middle, 2)
        assert step in said.split('对不上')[-1] and '点名' in said
        assert f'{put[1]/1000:g}–{put[2]/1000:g} 秒' in said and '00:' not in said
        film.stack.undo()
    film.by_hand(lambda working: detach_clip_audio(working, 'V1', working.video_tracks[0].clips[1].id))
    assert '先删掉它' in refused(film, middle, 2)


def test_a_short_sound_inside_is_named(film):
    film.put('音乐.mp3', 5000, 5400, track='音效')
    said = refused(film, film.main[1].id, 2)
    assert '音乐.mp3' in said and '音效' in said


def test_the_recordings_own_sound_taken_off_the_picture_is_named(film):
    film.by_hand(lambda working: detach_clip_audio(working, 'V1', working.video_tracks[0].clips[1].id))
    assert '分离' in refused(film, film.main[1].id, 2)


def test_locked_tracks_are_not_left_behind(film):
    middle = film.main[1].id
    film.put('贴图.png', 9000, 10_000)
    film.by_hand(lambda working: setattr(working.video_tracks[-1], 'locked', True))
    said = refused(film, middle, 2)
    assert '贴图.png' in said and '解锁' in said
    film.stack.undo()
    film.put('音乐.mp3', 9000, 9500, track='音效')
    film.by_hand(lambda working: setattr(working.audio_tracks[-1], 'locked', True))
    assert '音效' in refused(film, middle, 2)
    film.stack.undo()
    speaker = film.project.cues[0].speaker_id
    film.stack.undo()
    film.stack.undo()
    assert '字幕锁住了' in refused(film, middle, 2, locked_speakers={speaker})
    film.speed(middle, 2, locked_speakers={'别人'})


# ---------------------------------------------------------------- another track

def test_on_another_track_only_its_own_end_moves(film):
    clip, after = film.put('短片.mp4', 1000, 5000, track='上面'), film.put('短片.mp4', 6000, 7000, track='上面')
    before, main = film.everything(), [film.when(piece.id) for piece in film.main]
    film.speed(clip, 2)
    assert film.when(clip) == (1000, 3000) and film.when(after) == (6000, 7000)
    assert [film.when(piece.id) for piece in film.main] == main and film.cues()[2] == (4000, 5500)
    film.stack.undo()
    assert film.everything() == before
    film.speed(clip, .8)
    assert film.when(clip) == (1000, 6000)
    film.stack.undo()
    with pytest.raises(ClipCollision):
        film.speed(clip, .5)


def test_a_transition_goes_when_the_two_no_longer_meet(film):
    clip, _after = film.put('短片.mp4', 1000, 5000, track='上面'), film.put('短片.mp4', 5000, 7000, track='上面')
    lane = film.project.video_tracks[-1]
    film.by_hand(lambda working: set_transition(working, 'video', lane.id, clip, _after, 'seam', 400))
    assert len(film.project.studio_state[TRANSITIONS]) == 1
    film.speed(clip, 2)
    assert not film.project.studio_state[TRANSITIONS]


def test_a_grade_keyed_from_the_clips_start_keeps_its_place(film):
    grade = {'exposure': 0., 'keyframes': {'exposure': [[0, 0.], [2000, 1.]]}}
    clip = film.put('短片.mp4', 1000, 5000, track='上面', colorGradeV1=grade)
    film.speed(clip, 2)
    assert [point[0] for point in film.find(clip).effects['colorGradeV1']['keyframes']['exposure']] == [0, 1000]


def test_a_picture_has_no_speed(film):
    clip = film.put('贴图.png', 1000, 3000)
    assert '静止' in refused(film, clip, 2)


@pytest.mark.parametrize('rate', [0, .1, 9, float('nan')])
def test_only_speeds_that_play(film, rate):
    assert '0.125' in refused(film, film.main[1].id, rate)


def test_the_speed_it_has(film):
    assert '1 倍' in refused(film, film.main[1].id, 1)
