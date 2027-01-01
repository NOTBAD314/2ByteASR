"""Cutting by an AI: split, trim, move, delete, cut out and speed, asked for over the bridge (2026-12-23).

Every successful edit goes through ``one_step``: one Ctrl+Z gives back clips, captions, the list of the AI's edits and
the edit sequence as they were, to the last value.
"""
import inspect
import json

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.local_mcp.production_clips import CLIP_WRITES, ClipSteps
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.timeline import cut_compile as cc, cut_sheet as cs, edit_ledger as el, parenting
from twobyteasr.timeline.edit_ledger_commands import withdraw_command
from twobyteasr.timeline.studio_caption_timeline import DISABLED_KEY
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import (add_audio_clip, add_media_asset, create_audio_track,
                                                   update_video_clip_transform)
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition
from twobyteasr.timeline.video_keyframes import MOTION

from .layer_parity import FPS
from .test_ai_cut import media  # noqa: F401  (fixture)
from .test_mcp_effects import SECONDS, SIZE, Desk, movie, second, still  # noqa: F401  (movie is a fixture)
from .test_mcp_layer_tools import mcp  # noqa: F401  (fixture)


def everything(project):
    return json.dumps(dict(project.to_dict(), updated_at=''), ensure_ascii=False, sort_keys=True)      # a second may pass


def differs(first, second, at=''):
    """Where two projects are not the same, as paths."""
    if isinstance(first, str) and not at:
        first, second = json.loads(first), json.loads(second)
    if isinstance(first, dict) and isinstance(second, dict):
        return [line for key in sorted(first.keys() | second.keys()) for line in differs(first.get(key), second.get(key), f'{at}/{key}')]
    if isinstance(first, list) and isinstance(second, list) and len(first) == len(second):
        return [line for n, pair in enumerate(zip(first, second)) for line in differs(*pair, f'{at}/{n}')]
    return [] if first == second else [f'{at}: {str(first)[:120]} / {str(second)[:120]}']


class Table(Desk):
    """The desk with a recording that has sound, and what is on it by name."""

    def one_step(self, tool, **args):
        before, count = everything(self.project), self.stack.count()
        done = self(tool, **args)
        after = everything(self.project)
        assert self.stack.count() == count + 1
        self.stack.undo()
        assert differs(before, everything(self.project)) == []
        self.stack.redo()
        assert differs(after, everything(self.project)) == []
        return done

    def refused(self, tool, **args):
        before = everything(self.project)
        said = super().refused(tool, **args)
        assert differs(before, everything(self.project)) == []
        return said

    def find(self, clip_id):
        return next(clip for tracks in (self.project.video_tracks, self.project.audio_tracks) for track in tracks
                    for clip in track.clips if clip.id == clip_id)

    def when(self, clip_id):
        clip = self.find(clip_id)
        return clip.timeline_in_ms, clip.timeline_out_ms

    def film(self):
        """The main track: where each piece is and what of the recording it shows."""
        return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in self.main.clips]

    def cues(self):
        return [(cue.id, cue.start_ms, cue.end_ms) for cue in self.project.cues]

    def sound(self, start_ms, length_ms, name='音乐.mp3', track='我的音乐', file_ms=60_000, first_ms=0):
        """A sound a person put on a track of its own, from ``first_ms`` of a file of ``file_ms``."""
        asset = add_media_asset(self.project, self.folder/name, duration_ms=file_ms, video_metadata=dict(has_video=False),
                                audio_metadata=dict(has_audio=True, sample_rate=48000, channels=2))
        made = []

        def drop(working):
            working.audio_tracks = [lane for lane in working.audio_tracks            # the one an import makes
                                    if all(clip.asset_id != asset.asset_id for clip in lane.clips)]
            lane = create_audio_track(working)
            lane.name = track
            made.append(add_audio_clip(working, lane.id, asset.asset_id, timeline_in_ms=start_ms, source_in_ms=first_ms,
                                      source_out_ms=first_ms + length_ms).id)
        self.by_hand(drop)
        return made[0]

    def heard(self, clip_id):
        """The pieces of a sound on its own track, as ``film`` gives the picture's."""
        track = next(track for track in self.project.audio_tracks if any(clip.id == clip_id for clip in track.clips))
        return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in track.clips]

    def linked(self, clip_id):
        return next(clip for track in self.project.audio_tracks for clip in track.clips if clip.linked_video_clip_id == clip_id)

    def last(self):
        """The newest line of the list of the AI's edits; ``rows`` has them in the order of the film."""
        return max(self.rows(), key=lambda row: int(row['id'][1:]))

    def lock(self, name, locked=True):
        def change(working):
            next(track for track in [*working.video_tracks, *working.audio_tracks] if track.name == name).locked = locked
        self.by_hand(change)

    def layer(self, start_s, end_s, effect='saturation'):
        """An effect layer of the AI's own."""
        return self('add_effect', effect=effect, start_s=start_s, end_s=end_s)['clip_id']


@pytest.fixture
def desk(movie, tmp_path, monkeypatch):  # noqa: F811
    """12 s of a recording with sound, a caption of 1.5 s every two seconds up to 9.5 s, nobody speaking after that."""
    from twobyteasr.local_mcp import mcp_common as common
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    project = SubtitleProject(StudioMedia(str(movie), movie.name, SECONDS*1000, 'clips', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue(str(n), n*2000, n*2000 + 1500, f'第 {n} 句') for n in range(5)])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    path = save_project(project, tmp_path/'film.2byteproj')
    project = load_project(path)
    bind_studio_reader(project)
    found = Table(project, path)
    yield found
    found.stack.indexChanged.disconnect(found.bridge._bump)
    if getattr(found.bridge, '_production', None) is not None:
        found.bridge._production.stop('test')
    found.stack.clear()             # collected together with its commands, Qt frees them twice


# ---------------------------------------------------------------- split

def test_a_split_makes_two_and_moves_nothing(desk):
    whole = desk.main.clips[0].id
    done = desk.one_step('split_clip', clip_id=whole, at_s=5.013, why='只调后半')
    assert desk.film() == [(0, 5000, 0, 5000), (5000, 12_000, 5000, 12_000)]          # on a frame of the recording
    assert [clip.id for clip in desk.main.clips] == [done['left_clip_id'], done['right_clip_id']] == [whole, done['clip_id']]
    assert desk.linked(done['clip_id']).timeline_in_ms == 5000 and len(desk.cues()) == 5
    row = desk.last()
    assert (row['what'], row['why'], row['state'], row['start_ms']) == ('在 5 秒切开「film.mkv」', '只调后半', 'fixed', 5000)
    assert row['id'] == done['edit_id']


def test_a_split_outside_or_of_a_sound_is_refused(desk):
    whole = desk.main.clips[0].id
    for at in (0, 12, 40):
        assert '0–12 秒' in desk.refused('split_clip', clip_id=whole, at_s=at)
    music = desk.sound(0, 12_000)
    assert 'trim_clip' in desk.refused('split_clip', clip_id=music, at_s=5)
    said = desk.refused('split_clip', clip_id=desk.linked(whole).id, at_s=5)
    assert whole in said and 'film.mkv' in said
    assert '找不到' in desk.refused('split_clip', clip_id='nothing', at_s=5)


# ---------------------------------------------------------------- trim

def test_trimming_a_layer_moves_nothing_else(desk):
    clip = desk.layer(2, 4)
    other = desk.layer(6, 7)
    done = desk.one_step('trim_clip', clip_id=clip, end_s=3)
    assert desk.when(clip) == (2000, 3000) and (done['start_s'], done['end_s']) == (2, 3)
    assert desk.when(other) == (6000, 7000) and desk.film() == [(0, 12_000, 0, 12_000)]
    assert desk.last()['what'].endswith('结尾剪掉 1 秒') and desk.last()['state'] == 'on'
    desk.one_step('trim_clip', clip_id=clip, start_s=1, end_s=5)        # its own, and longer is fine
    assert desk.when(clip) == (1000, 5000)
    said = desk.refused('trim_clip', clip_id=clip, end_s=6.5)
    assert '0–6 秒' in said


def test_trimming_the_recording_closes_the_film_up(desk):
    whole = desk.main.clips[0].id
    late = desk.layer(6, 7)
    done = desk.one_step('trim_clip', clip_id=whole, start_s=2)
    assert desk.film() == [(0, 10_000, 2000, 12_000)] and desk.main.clips[0].id == whole
    assert [segment.id for segment in sequence_of(desk.project).segments] == [whole]
    assert desk.when(late) == (4000, 5000) and desk.cues()[0] == ('1', 0, 1500)
    assert done['captions_removed'] == ['0'] and done['cut_s'] == 2 and (done['start_s'], done['end_s']) == (0, 10)
    assert '提前了 2 秒' in done['note'] and desk.linked(whole).timeline_out_ms == 10_000
    row = desk.last()
    assert row['state'] == 'fixed' and row['what'] == '「film.mkv」开头剪掉 2 秒'
    desk.one_step('trim_clip', clip_id=whole, end_s=9)
    assert desk.film() == [(0, 9000, 2000, 11_000)]


def test_a_persons_picture_is_trimmed_only_when_asked(desk, tmp_path):
    sticker = still(desk, tmp_path/'兔白.png', (64, 48), start_ms=2000, length_ms=3000)
    said = desk.refused('trim_clip', clip_id=sticker, end_s=4)
    assert '兔白.png' in said and '用户放的' in said and 'asked=true' in said
    desk.one_step('trim_clip', clip_id=sticker, end_s=4, asked=True)
    assert desk.when(sticker) == (2000, 4000)


def test_a_layer_a_person_worked_on_is_theirs(desk):
    clip = desk.layer(2, 4)
    desk.by_hand(lambda working: update_video_clip_transform(working, next(
        track.id for track in working.video_tracks if any(item.id == clip for item in track.clips)), clip, {'opacity': .5}))
    said = desk.refused('trim_clip', clip_id=clip, end_s=3)
    assert '你加的' in said and '透明度' in said
    desk.one_step('trim_clip', clip_id=clip, end_s=3, asked=True)


def test_a_sound_is_trimmed_on_the_millisecond(desk):
    music = desk.sound(1000, 6000)
    desk.one_step('trim_clip', clip_id=music, start_s=1.507, asked=True)
    clip = desk.find(music)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) == (1507, 7000, 507)


# ---------------------------------------------------------------- move

def test_a_layer_moves_to_a_free_place(desk):
    clip, other = desk.layer(2, 4), desk.layer(6, 7)
    done = desk.one_step('move_clip', clip_id=clip, to_s=8)
    assert desk.when(clip) == (8000, 10_000) and (done['start_s'], done['was_start_s']) == (8, 2)
    assert desk.last()['what'].endswith('移到 8 秒')
    said = desk.refused('move_clip', clip_id=clip, to_s=5.5)
    assert '6–7' in said or '5.5–7.5 秒已经有' in said
    assert '最近的空位从 4 秒开始' in said                                   # 4–6 is the nearest two seconds
    assert desk.when(other) == (6000, 7000)


def test_a_layer_goes_to_another_track(desk, tmp_path):
    clip = desk.layer(2, 4)
    still(desk, tmp_path/'兔白.png', (64, 48), start_ms=6000, length_ms=1000)
    lane = desk.project.video_tracks[-1]
    done = desk.one_step('move_clip', clip_id=clip, track_id=lane.id)
    assert done['track_id'] == lane.id and desk.when(clip) == (2000, 4000)
    assert [track.id for track in desk.project.video_tracks if any(item.id == clip for item in track.clips)] == [lane.id]
    assert '没有轨道' in desk.refused('move_clip', clip_id=clip, track_id='V77')
    desk.lock('贴图')
    assert '解锁' in desk.refused('move_clip', clip_id=clip, to_s=9)


def test_the_recording_moves_only_when_asked_and_leaves_its_captions(desk):
    whole = desk.main.clips[0].id
    right = desk('split_clip', clip_id=whole, at_s=6)['clip_id']
    said = desk.refused('move_clip', clip_id=right, to_s=8)
    assert '录像本身' in said and '字幕' in said
    done = desk.one_step('move_clip', clip_id=right, to_s=8, asked=True)
    assert desk.film() == [(0, 6000, 0, 6000), (8000, 14_000, 6000, 12_000)]
    assert desk.cues()[3] == ('3', 6000, 7500) and '字幕留在原处' in done['note'] and '3、4' in done['note']
    assert desk.last()['state'] == 'fixed' and desk.last()['start_ms'] == 8000
    assert '已经有' in desk.refused('move_clip', clip_id=right, to_s=3, asked=True)


def test_a_sound_stays_on_its_track_when_it_moves(desk):
    music = desk.sound(1000, 3000)
    assert '用户放的' in desk.refused('move_clip', clip_id=music, to_s=2)
    desk.one_step('move_clip', clip_id=music, to_s=2.5, asked=True)
    assert desk.when(music) == (2500, 5500)
    lane = next(track.id for track in desk.project.audio_tracks if track.name != '我的音乐')
    assert '不能换轨道' in desk.refused('move_clip', clip_id=music, track_id=lane, asked=True)


# ---------------------------------------------------------------- delete

def test_deleting_a_layer_leaves_the_rest(desk):
    clip, other = desk.layer(2, 4), desk.layer(6, 7)
    done = desk.one_step('delete_clip', clip_id=clip)
    assert done['deleted_clip_id'] == clip and desk.when(other) == (6000, 7000) and desk.film() == [(0, 12_000, 0, 12_000)]
    assert desk.last()['what'].startswith('删掉「') and desk.last()['state'] == 'on'


def test_deleting_a_piece_of_the_recording_closes_up(desk):
    whole = desk.main.clips[0].id
    middle = desk('split_clip', clip_id=whole, at_s=4)['clip_id']
    last = desk('split_clip', clip_id=middle, at_s=8)['clip_id']
    done = desk.one_step('delete_clip', clip_id=middle)
    assert desk.film() == [(0, 4000, 0, 4000), (4000, 8000, 8000, 12_000)]
    assert [clip.id for clip in desk.main.clips] == [whole, last] and done['captions_removed'] == ['2', '3']
    assert desk.cues()[-1] == ('4', 4000, 5500) and desk.last()['state'] == 'fixed'
    desk('delete_clip', clip_id=last)
    assert '一点都不剩' in desk.refused('delete_clip', clip_id=whole)


def test_a_persons_picture_is_deleted_only_when_asked(desk, tmp_path):
    sticker = still(desk, tmp_path/'兔白.png', (64, 48), start_ms=2000, length_ms=3000)
    clip = desk.layer(2, 4)
    desk.by_hand(lambda working: parenting.bind(working, clip, sticker, 2000))
    assert '用户放的' in desk.refused('delete_clip', clip_id=sticker)
    done = desk.one_step('delete_clip', clip_id=sticker, asked=True)
    assert '不再跟随' in done['note']
    assert sticker not in {item.id for track in desk.project.video_tracks for item in track.clips}


# ---------------------------------------------------------------- cut out

def test_a_stretch_goes_with_its_captions_and_sound(desk):
    whole = desk.main.clips[0].id
    music, late, inside = desk.sound(0, 12_000), desk.layer(8, 9), desk.layer(4.2, 5)
    desk('camera_move', start_s=8, end_s=8.8, zoom=1.3)
    done = desk.one_step('cut_out', start_s=4, end_s=5.6, why='停顿')
    assert desk.film() == [(0, 4000, 0, 4000), (4000, 10_400, 5600, 12_000)] and desk.main.clips[0].id == whole
    assert (done['start_s'], done['end_s'], done['cut_s'], done['film_s']) == (4, 5.6, 1.6, 10.4)
    assert done['captions_removed'] == ['2'] and desk.cues()[2] == ('3', 4400, 5900)
    assert desk.when(music) == (0, 10_400) and desk.when(late) == (6400, 7400)      # the music is one piece still
    assert '一起没了' in done['note'] and inside not in {c.id for t in desk.project.video_tracks for c in t.clips}
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in desk.project.audio_tracks[0].clips] == [(0, 4000), (4000, 10_400)]
    row = desk.last()
    assert (row['what'], row['why'], row['state'], row['start_ms']) == ('删掉 00:04–00:05.6（1.6 秒）', '停顿', 'fixed', 4000)
    assert desk.pose(7200)['scale_x'] == pytest.approx(1.3)                 # the move is where it was in the recording


def test_what_a_person_put_there_is_named(desk, tmp_path):
    sticker = still(desk, tmp_path/'兔白.png', (64, 48), start_ms=4500, length_ms=500)
    said = desk.refused('cut_out', start_s=4, end_s=5.5)
    assert '兔白.png' in said and '会被整个删掉' in said and 'asked=true' in said
    desk.refused('cut_out', start_s=4.75, end_s=5.5)
    done = desk.one_step('cut_out', start_s=4, end_s=5.5, asked=True)
    assert '兔白.png' in done['note'] and sticker not in {c.id for t in desk.project.video_tracks for c in t.clips}


def test_locked_tracks_stop_a_cut_before_them(desk, tmp_path):
    still(desk, tmp_path/'兔白.png', (64, 48), start_ms=8000, length_ms=500)
    desk.lock('贴图')
    said = desk.refused('cut_out', start_s=4, end_s=5)
    assert '贴图' in said and '兔白.png' in said and '解锁' in said
    desk.one_step('cut_out', start_s=9, end_s=10)                           # what is before it does not move
    desk.lock('贴图', False)
    speaker = desk.project.cues[0].speaker_id
    desk.project.studio_state['locked_speakers'] = [speaker]
    assert '字幕锁住了' in desk.refused('cut_out', start_s=2, end_s=3)


def test_captions_that_do_not_follow_are_mentioned(desk):
    desk.project.studio_state[DISABLED_KEY] = [desk.project.cues[0].speaker_id]
    before = desk.cues()
    done = desk.one_step('cut_out', start_s=4, end_s=5)
    assert desk.cues() == before and '3 句字幕' in done['note'] and '留在原处' in done['note']


def test_a_transition_the_cut_takes_is_mentioned(desk):
    whole, lane = desk.main.clips[0].id, desk.main.id
    middle = desk('split_clip', clip_id=whole, at_s=4)['clip_id']
    last = desk('split_clip', clip_id=middle, at_s=8)['clip_id']
    desk.by_hand(lambda working: [set_transition(working, 'video', lane, *pair, 'seam', 400)
                                  for pair in ((whole, middle), (middle, last))])
    assert len(desk.project.studio_state[TRANSITIONS]) == 2
    kept = desk.one_step('trim_clip', clip_id=middle, start_s=5)
    assert '转场' not in kept['note'] and len(desk.project.studio_state[TRANSITIONS]) == 2      # they still meet there
    done = desk.one_step('delete_clip', clip_id=middle)
    assert '少了转场' in done['note'] and len(desk.project.studio_state[TRANSITIONS]) == 1      # what is left meets in one


def test_a_cut_leaves_the_fades_of_other_pieces_alone(desk):
    left = desk.main.clips[0].id
    right = desk('split_clip', clip_id=left, at_s=5)['clip_id']
    desk('set_fade', clip_id=left, out_s=.5)
    desk('set_fade', clip_id=right, in_s=.5, out_s=.5)
    done = desk.one_step('cut_out', start_s=9, end_s=10)
    last = desk.main.clips[-1].id
    assert [clip.id for clip in desk.main.clips[:2]] == [left, right] and last not in (left, right)
    assert '淡' not in done['note']
    here = [row for row in desk.project.studio_state[TRANSITIONS] if row['media'] == 'video']
    assert {(row['edge'], row.get('left_clip_id') or row.get('right_clip_id')): row['start_ms'] for row in here} == {
        ('out', left): 4500, ('in', right): 5000, ('out', last): 10_500}
    done = desk.one_step('delete_clip', clip_id=left)
    assert '一起没了：4.5 秒的「淡出」' in done['note'] and '10.5' not in done['note']
    assert [row['edge'] for row in desk.project.studio_state[TRANSITIONS] if row['media'] == 'video'] == ['in', 'out']


def test_times_outside_the_film_are_refused(desk):
    assert '0–12 秒' in desk.refused('cut_out', start_s=12, end_s=14)
    assert '太短' in desk.refused('cut_out', start_s=4, end_s=4.01)
    desk.refused('cut_out', start_s=5, end_s=4)
    assert '一点都不剩' in desk.refused('cut_out', start_s=0, end_s=40)
    assert desk('cut_out', start_s=11, end_s=40)['cut_s'] == 1


def test_a_cut_through_a_layer_of_its_own_keeps_it_its_own(desk):
    """The piece that is left had a new id, was taken for the person's, and could not be touched any more."""
    clip = desk.layer(4, 8)
    desk('cut_out', start_s=3, end_s=5)
    assert desk.when(clip) == (3000, 6000)
    assert not el.hand(el.capture(desk.project), next(iter(el.read(desk.project)['objects'].values())))
    desk.one_step('move_clip', clip_id=clip, to_s=1)
    assert desk.when(clip) == (1000, 4000)


# ---------------------------------------------------------------- speed

def test_a_silent_stretch_plays_faster(desk):
    whole = desk.main.clips[0].id
    quiet = desk('split_clip', clip_id=whole, at_s=10)['clip_id']
    done = desk.one_step('set_clip_speed', clip_id=quiet, speed=2, why='走路快放')
    assert desk.when(quiet) == (10_000, 11_000) and desk.linked(quiet).playback_rate == 2
    assert (done['speed'], done['end_s'], done['was_end_s']) == (2, 11, 12)
    assert 'Premiere' in done['note'] and '提前了 1 秒' in done['note']
    row = desk.last()
    assert (row['what'], row['state'], row['start_ms'], row['end_ms']) == ('「film.mkv」变成 2 倍速', 'fixed', 10_000, 11_000)


def test_speech_is_not_retimed_unasked(desk):
    whole = desk.main.clips[0].id
    said = desk.refused('set_clip_speed', clip_id=whole, speed=1.5)
    assert '有人说话' in said and '5 句' in said and 'split_clip' in said
    desk('camera_move', start_s=2, end_s=3, zoom=1.3)
    done = desk.one_step('set_clip_speed', clip_id=whole, speed=2, asked=True)
    assert desk.cues()[1] == ('1', 1000, 1750) and '字幕跟着缩短' in done['note'] and '运镜跟着变快' in done['note']
    assert desk.pose(1500)['scale_x'] == pytest.approx(1.3) and desk.pose(960)['scale_x'] == 1.


def test_what_lies_on_part_of_it_is_named(desk, tmp_path):
    quiet = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=10)['clip_id']
    still(desk, tmp_path/'兔白.png', (64, 48), start_ms=10_500, length_ms=500)
    assert '兔白.png' in desk.refused('set_clip_speed', clip_id=quiet, speed=2)
    assert '0.125' in desk.refused('set_clip_speed', clip_id=quiet, speed=20)


def test_a_slower_clip_does_not_run_into_the_next(desk, movie):  # noqa: F811
    from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
    made = []

    def drop(working):
        lane = create_video_track(working, '小窗')
        for start in (1000, 4000):
            made.append(add_video_clip(working, lane.id, working.media_pool[0].asset_id, timeline_in_ms=start, source_in_ms=0,
                                       source_out_ms=2000, audio_enabled=False).id)
    desk.by_hand(drop)
    assert '用户放的' in desk.refused('set_clip_speed', clip_id=made[0], speed=2)
    said = desk.refused('set_clip_speed', clip_id=made[0], speed=.5, asked=True)
    assert '最慢 0.67 倍' in said
    desk.one_step('set_clip_speed', clip_id=made[0], speed=.67, asked=True)
    assert desk.when(made[1]) == (4000, 6000) and desk.film() == [(0, 12_000, 0, 12_000)]
    sticker_like = desk.layer(6, 7)
    assert '静止' in desk.refused('set_clip_speed', clip_id=sticker_like, speed=2)


def test_its_own_layer_over_a_second_file_stays_its_own(desk):
    second(desk)
    layer = desk.layer(18, 19)
    desk.cut((2, 3))
    assert desk.when(layer) == (17_000, 18_000) and desk.last()['hand'] == ''
    desk.one_step('trim_clip', clip_id=layer, end_s=17.5)


# ---------------------------------------------------------------- films of several files, sounds recorded beside them

def test_a_second_recording_is_cut_and_retimed_like_the_first(desk):
    clip = second(desk)
    desk.one_step('cut_out', start_s=11, end_s=13)                      # a pause over the join
    assert desk.film() == [(0, 11_000, 0, 11_000), (11_000, 22_000, 1000, 12_000)] and desk.main.clips[1].id == clip
    late = desk.one_step('split_clip', clip_id=clip, at_s=15)['clip_id']
    desk.one_step('trim_clip', clip_id=late, end_s=20)
    desk.one_step('set_clip_speed', clip_id=late, speed=2)
    assert desk.film()[1:] == [(11_000, 15_000, 1000, 5000), (15_000, 17_500, 5000, 10_000)]
    assert desk.linked(late).playback_rate == 2.
    for tool, args in (('move_clip', dict(to_s=30)), ('delete_clip', {})):
        assert '用户放的' in desk.refused(tool, clip_id=late, **args)
    desk.project.cues.append(StudioCue('said', 11_500, 12_500, '第二段也有人说话'))
    said = desk.refused('set_clip_speed', clip_id=clip, speed=2)
    assert '有人说话' in said and 'asked=true' in said


def in_step(desk, *sounds):
    """Every sound has the picture's pieces: the same moments at the same times and speed."""
    pieces = [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, clip.playback_rate)
              for clip in desk.main.clips]
    for sound in sounds:
        track = next(track for track in desk.project.audio_tracks if any(clip.id == sound for clip in track.clips))
        assert [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, clip.playback_rate)
                for clip in track.clips] == pieces
    return True


def test_a_microphone_is_cut_where_the_film_is_and_music_is_not(desk):
    mic = desk.sound(0, 12_000, '麦克风.wav', '麦克风', file_ms=12_900)
    music = desk.sound(0, 12_000)
    desk('set_fade', clip_id=mic, in_s=1, out_s=1)
    done = desk.one_step('cut_out', start_s=4, end_s=5)
    assert in_step(desk, mic) and desk.heard(music) == [(0, 11_000, 0, 11_000)]
    cut, _, whole = done['note'].partition('音乐.mp3')
    assert '「麦克风.wav」' in cut and '对得上' in cut and '没有切开' in whole and 'Ctrl+Z' in whole
    last = desk.heard(mic)[-1]
    assert sorted((row['edge'], row['start_ms']) for row in desk.project.studio_state[TRANSITIONS]) == [('in', 0), ('out', 10_000)]
    desk.one_step('trim_clip', clip_id=desk.main.clips[0].id, start_s=.4)
    end = desk('split_clip', clip_id=desk.main.clips[-1].id, at_s=9)['clip_id']
    assert len(desk.heard(mic)) == 2 and last[1] == 11_000
    done = desk.one_step('set_clip_speed', clip_id=end, speed=2)
    desk('split_clip', clip_id=desk.main.clips[0].id, at_s=1)           # a cut of the picture alone changes nothing one hears
    assert [clip.playback_rate for clip in desk.main.clips] == [1., 1., 1., 2.]
    track = next(track for track in desk.project.audio_tracks if track.name == '麦克风')
    assert [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, clip.playback_rate)
            for clip in track.clips] == [(0, 3600, 400, 4000, 1.), (3600, 9000, 5000, 10_400, 1.), (9000, 9800, 10_400, 12_000, 2.)]
    assert '「麦克风.wav」跟着一起变速' in done['note'] and '「音乐.mp3」' in done['note']
    assert len(desk.heard(music)) == 1
    done = desk.one_step('set_clip_speed', clip_id=end, speed=.5)       # and slower than it was: what follows it waits
    assert desk.heard(mic)[-1] == (9000, 12_200, 10_400, 12_000)


def test_which_long_sound_was_recorded_beside_the_film(desk):
    def is_cut(sound):
        found = len(desk.heard(sound))
        desk.stack.undo()
        return found == 2
    early = desk.sound(0, 11_000, '录音笔.m4a', '一', file_ms=12_500, first_ms=1000)     # it was switched on a second before
    song = desk.sound(4000, 8000, '歌.mp3', '二', file_ms=12_000)                        # as long as the film, begins later
    ours = desk.sound(0, 12_000, '我的旁白.mp3', '三', file_ms=12_000)
    named = desk.sound(0, 12_000, 'Track 2.wav', '麦克风')                               # it ran on for long: only its name tells
    written, plugged = desk.sound(0, 12_000, 'Track 3.wav', '麥克風'), desk.sound(0, 12_000, 'Mic_Aux.wav', '四')
    other = desk.sound(0, 12_000, 'dynamic.wav', '五')
    for sound, cut in ((early, True), (song, False), (ours, True), (named, True), (written, True), (plugged, True), (other, False)):
        desk('cut_out', start_s=5, end_s=6)
        assert is_cut(sound) == cut


def test_a_microphone_over_two_recordings_stays_with_both(desk):
    second(desk)
    mic = desk.sound(0, 24_000, '麦克风.wav', '麦克风', file_ms=24_000)
    desk('cut_out', start_s=11, end_s=13)
    desk('cut_out', start_s=15, end_s=16)
    assert desk.heard(mic) == [(0, 11_000, 0, 11_000), (11_000, 15_000, 13_000, 17_000), (15_000, 21_000, 18_000, 24_000)]


@pytest.mark.parametrize('chat', [False, True])
def test_the_pause_cuts_and_the_chats_own_cut_keep_the_sounds_in_step(desk, chat):
    from twobyteasr.studio.studio_autocut import rough_cut_apply_command
    from twobyteasr.timeline.cut_ripple import push_listed
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    mic = desk.sound(0, 12_000, '麦克风.wav', '麦克风', file_ms=12_000)
    music, late = desk.sound(0, 12_000), desk.sound(10_000, 500, '叮.wav', '音效')
    desk('set_fade', clip_id=mic, out_s=1)
    before, count, ranges = everything(desk.project), desk.stack.count(), [(4000, 5000), (7000, 7500)]
    make = rough_cut_apply_command if chat else ripple_ranges_command
    told = push_listed(desk.project, desk.stack, make(desk.project, ranges), ranges, '停顿')
    assert ['wav' in line for line in told] == ([] if chat else [True, False])
    assert desk.stack.count() == count + 1 and in_step(desk, mic) and desk.when(late) == (8500, 9000)
    assert len(desk.heard(music)) == (3 if chat else 1)                 # her own cut has always gone through all sounds
    if not chat:
        assert [row['start_ms'] for row in desk.project.studio_state[TRANSITIONS]] == [9500]
    desk.stack.undo()
    assert differs(before, everything(desk.project)) == []


# ---------------------------------------------------------------- several steps

def test_a_plan_goes_on_with_the_piece_it_just_cut(desk):
    whole = desk.main.clips[0].id
    done = desk.one_step('run_edit_plan', steps=[
        {'tool': 'split_clip', 'args': {'clip_id': whole, 'at_s': 9.6}},
        {'tool': 'split_clip', 'args': {'clip_id': '@1', 'at_s': 11}},
        {'tool': 'set_clip_speed', 'args': {'clip_id': '@1', 'speed': 2, 'why': '没人说话'}},
        {'tool': 'grade_clip', 'args': {'clip_id': '@2', 'grade': {'exposure': .5}}}])
    first, second, third, _last = done['steps']
    assert [clip.id for clip in desk.main.clips] == [whole, first['clip_id'], second['clip_id']]
    assert third['clip_id'] == first['clip_id'] and desk.when(first['clip_id']) == (9600, 10_300)
    assert desk.when(second['clip_id']) == (10_300, 11_300) and 'colorGradeV1' in desk.clip(second['clip_id']).effects
    assert len(desk.rows()) == 4


def test_a_plan_knows_its_own_move_on_the_piece_it_cut(desk):
    whole = desk.main.clips[0].id
    desk.one_step('run_edit_plan', steps=[
        {'tool': 'camera_move', 'args': {'start_s': 1, 'end_s': 2, 'zoom': 1.2}},
        {'tool': 'cut_out', 'args': {'start_s': 4, 'end_s': 5}},
        {'tool': 'split_clip', 'args': {'clip_id': whole, 'at_s': 3}},
        {'tool': 'camera_move', 'args': {'start_s': 3.2, 'end_s': 3.8, 'zoom': 1.4}}])
    assert desk.pose(3800)['scale_x'] == pytest.approx(1.4)


def test_a_plan_that_fails_changes_nothing(desk, tmp_path):
    whole = desk.main.clips[0].id
    sticker = still(desk, tmp_path/'兔白.png', (64, 48), start_ms=7000, length_ms=500)
    said = desk.refused('run_edit_plan', steps=[
        {'tool': 'split_clip', 'args': {'clip_id': whole, 'at_s': 5}},
        {'tool': 'cut_out', 'args': {'start_s': 2, 'end_s': 3}},
        {'tool': 'delete_clip', 'args': {'clip_id': sticker}}])
    assert '第 3 步' in said and '用户放的' in said


def test_a_plan_may_delete_the_first_half_and_work_on_the_second(desk):
    clip = desk.layer(2, 6)
    desk.one_step('run_edit_plan', steps=[
        {'tool': 'split_clip', 'args': {'clip_id': clip, 'at_s': 4}},
        {'tool': 'delete_clip', 'args': {'clip_id': clip}},
        {'tool': 'set_clip_transform', 'args': {'clip_id': '@1', 'opacity': .5}}])
    left = [item for track in desk.project.video_tracks[1:] for item in track.clips]
    assert [(item.timeline_in_ms, item.timeline_out_ms, item.transform.opacity) for item in left] == [(4000, 6000, .5)]


# ---------------------------------------------------------------- the list, and what the person takes back

def test_the_second_half_of_its_own_layer_is_still_its_own(desk):
    clip = desk.layer(2, 6)
    right = desk('split_clip', clip_id=clip, at_s=4)['clip_id']
    desk('delete_clip', clip_id=clip)
    desk('move_clip', clip_id=right, to_s=8)
    assert desk.when(right) == (8000, 10_000)
    table = el.read(desk.project)
    assert right in cc.ai_clips(desk.project, table)
    assert not any(el.hand(el.capture(desk.project, table), item) for item in table['objects'].values())


@pytest.mark.parametrize('tool, args, about, said', [
    ('trim_clip', {'end_s': 3}, '剪掉', '撤掉过'), ('move_clip', {'to_s': 8}, '移到', '撤掉过'),
    ('delete_clip', {}, '删掉', '用户放的')])                         # what a person put back is theirs
def test_one_edit_is_taken_back_and_not_made_again(desk, tool, args, about, said):
    clip = desk.layer(2, 4)
    before = desk.when(clip)
    done = desk(tool, clip_id=clip, **args)
    assert about in desk.last()['what']
    command, result = withdraw_command(desk.project, [done['edit_id']])
    assert result['taken'] == [done['edit_id']]
    desk.stack.push(command)
    assert desk.when(clip) == before
    assert said in desk.refused(tool, clip_id=clip, **args)
    desk(tool, clip_id=clip, **args, asked=True)


# ---------------------------------------------------------------- beside a cut sheet

def sheet(at='0:01'):
    return {'format': cs.FORMAT, 'fps': 25, 'size': list(SIZE), 'media': {},
            'narration': {'drop': [{'vo_from': '0:06', 'vo_to': '0:07', 'why': '口误'}]},
            'shots': [{'id': 's01', 'reason': '全片', 'layers': [
                {'id': 'l1', 'kind': 'title', 'text': '标题', 'at': at, 'dur': 1.}]}]}


def test_a_trim_taken_back_gives_the_fades_their_length_again(desk):
    clip = desk.layer(2, 6)
    sound = desk.sound(2000, 4000)
    for identity in (clip, sound):
        desk('set_fade', clip_id=identity, in_s=1, out_s=1)
        done = desk('trim_clip', clip_id=identity, end_s=2.5, asked=True)

        def lengths(clip_id=identity):
            return [row['duration_ms'] for row in desk.project.studio_state[TRANSITIONS]
                    if clip_id in (row.get('left_clip_id'), row.get('right_clip_id'))]
        assert lengths() == [500, 500]
        command, result = withdraw_command(desk.project, [done['edit_id']])
        desk.stack.push(command)
        assert result == dict(taken=[done['edit_id']], kept=[]) and desk.when(identity) == (2000, 6000)
        assert lengths() == [1000, 1000] and all(not row['hand'] for row in desk.rows())


def test_what_a_sheet_placed_is_changed_in_the_sheet(desk):
    cc.apply_on_stack(desk.project, sheet(), desk.folder/'film.2byteproj', desk.stack)
    title = el.read(desk.project)['objects']['s01/layer/l1']['id']
    for tool, args in (('trim_clip', {'end_s': 1.5}), ('move_clip', {'to_s': 3}), ('delete_clip', {}),
                       ('split_clip', {'at_s': 1.5}), ('set_clip_speed', {'speed': 2})):
        said = desk.refused(tool, clip_id=title, asked=True, **args)
        assert '标题' in said and '镜头 s01 的 layers 里的 l1' in said and 'apply_cut_sheet' in said


def test_a_sheet_does_not_bring_back_what_a_tool_cut(desk):
    path = desk.folder/'film.2byteproj'
    cc.apply_on_stack(desk.project, sheet(), path, desk.stack)
    assert desk.film() == [(0, 6000, 0, 6000), (6000, 11_000, 7000, 12_000)]
    desk('cut_out', start_s=8, end_s=9, why='停顿')             # 9–10 s of the recording
    film = desk.film()
    assert film == [(0, 6000, 0, 6000), (6000, 8000, 7000, 9000), (8000, 10_000, 10_000, 12_000)]
    found = cc.preview(desk.project, sheet(), base_dir=desk.folder, previous=cc._load_sidecar(cc.sidecar_path(path)))
    assert not found.cuts and not any('删' in line for line in found.report.warnings), found.report.warnings
    report = cc.apply_on_stack(desk.project, sheet(), path, desk.stack)
    assert desk.film() == film and not report.kept and not report.removed and not any('删' in line for line in report.warnings)
    assert cc.hand_changes(desk.project, el.read(desk.project)) == {} and not el.read(desk.project)['unwanted']
    assert cc.user_clips(desk.project, el.read(desk.project)) == []


def test_a_sheet_cuts_a_piece_a_tool_made_faster_at_the_right_words(desk):
    """The times of a sheet's cuts are the recording's own; the piece plays them in half the time."""
    path = desk.folder/'film.2byteproj'
    quiet = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=10)['clip_id']
    desk('set_clip_speed', clip_id=quiet, speed=2)
    film = sheet()
    film['narration']['drop'] = [{'vo_from': '0:10.4', 'vo_to': '0:11.4', 'why': '停顿'}]
    report = cc.apply_on_stack(desk.project, film, path, desk.stack)
    assert desk.film() == [(0, 10_000, 0, 10_000), (10_000, 10_200, 10_000, 10_400), (10_200, 10_500, 11_400, 12_000)]
    assert {clip.playback_rate for clip in desk.main.clips[1:]} == {2} and not report.kept
    title = el.read(desk.project)['objects']['s01/layer/l1']['id']
    assert desk.when(title) == (1000, 2000)


# ---------------------------------------------------------------- the less usual

def test_a_later_step_finds_the_piece_a_cut_left_of_an_earlier_one(desk):
    """The cut takes the left half and the head of the right one: what is left goes by one of the two ids, told in the answer."""
    clip = desk.layer(4, 8)
    done = desk.one_step('run_edit_plan', steps=[
        {'tool': 'split_clip', 'args': {'clip_id': clip, 'at_s': 6}},
        {'tool': 'cut_out', 'args': {'start_s': 3, 'end_s': 7}},
        {'tool': 'move_clip', 'args': {'clip_id': '@1', 'to_s': 1}}])
    left = [item.id for track in desk.project.video_tracks[1:] for item in track.clips]
    assert left == [done['steps'][2]['clip_id']] == [done['steps'][0]['clip_id']] and desk.when(left[0]) == (1000, 2000)
    table = el.read(desk.project)
    assert not any(el.hand(el.capture(desk.project, table), item) for item in table['objects'].values())


def test_what_was_done_to_a_piece_the_ai_deleted_was_not_deleted_by_a_person(desk):
    left = desk.main.clips[0].id
    right = desk('split_clip', clip_id=left, at_s=5)['clip_id']
    move = desk('camera_move', start_s=1, end_s=2, zoom=1.3)            # still that near where the other half begins
    crop = desk('set_clip_crop', clip_id=left, left=10)
    desk('delete_clip', clip_id=left)
    rows = {row['id']: (row['state'], row['hand']) for row in desk.rows()}
    assert desk.main.clips[0].id == right and desk.pose(0)['scale_x'] == pytest.approx(1.3)
    assert (rows[crop['edit_id']], rows[move['edit_id']]) == (('fixed', ''), ('on', ''))
    desk('withdraw_edits', ids=[move['edit_id']])
    assert desk.pose(0)['scale_x'] == 1.


def test_a_picture_on_the_main_track_is_the_persons(desk, tmp_path):
    from PySide6.QtGui import QImage
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    right = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=6)['clip_id']
    desk.stack.push(clip_edit_command(desk.project, desk.main.id, 'move', clip_id=right, start=8000))
    QImage(*SIZE, QImage.Format_RGB32).save(str(tmp_path/'照片.png'))
    asset, made = add_media_asset(desk.project, tmp_path/'照片.png', video_metadata=dict(width=SIZE[0], height=SIZE[1])), []
    desk.by_hand(lambda working: made.append(add_video_clip(
        working, desk.main.id, asset.asset_id, timeline_in_ms=6000, source_in_ms=0, source_out_ms=2000, audio_enabled=False).id))
    photo = made[0]
    assert '照片.png' in desk.refused('cut_out', start_s=5, end_s=7)
    for tool, args in (('delete_clip', {}), ('trim_clip', {'end_s': 7}), ('split_clip', {'at_s': 7}), ('move_clip', {'to_s': 20})):
        assert '用户放的' in desk.refused(tool, clip_id=photo, **args)
    desk.one_step('trim_clip', clip_id=photo, end_s=7, asked=True)
    assert desk.when(photo) == (6000, 7000) and desk.when(right) == (7000, 13_000)
    desk.one_step('delete_clip', clip_id=photo, asked=True)
    assert desk.film() == [(0, 6000, 0, 6000), (6000, 12_000, 6000, 12_000)]


def test_a_piece_of_the_recording_goes_onto_another_track_when_asked(desk, tmp_path):
    from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
    right = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=10)['clip_id']
    still(desk, tmp_path/'兔白.png', (64, 48), start_ms=0, length_ms=1000)
    silent = desk.project.video_tracks[-1].id
    window = []

    def drop(working):
        window.append(create_video_track(working, '小窗').id)
        add_video_clip(working, window[0], working.media_pool[0].asset_id, timeline_in_ms=0, source_in_ms=0, source_out_ms=1000)
    desk.by_hand(drop)
    lane = window[0]
    said = desk.refused('move_clip', clip_id=right, to_s=4, track_id=silent, asked=True)
    assert '没有声音轨' in said and f'小窗（track_id={lane}）' in said          # it brings its sound
    done = desk.one_step('move_clip', clip_id=right, to_s=4, track_id=lane, asked=True)
    assert desk.film() == [(0, 10_000, 0, 10_000)] and desk.when(right) == (4000, 6000) and '空出来了' in done['note']
    assert '已经有' in desk.refused('move_clip', clip_id=right, to_s=4, track_id=desk.main.id, asked=True)
    done = desk.one_step('move_clip', clip_id=right, to_s=10, track_id=desk.main.id, asked=True)
    assert desk.film()[-1] == (10_000, 12_000, 10_000, 12_000) and desk.last()['state'] == 'fixed'


def test_the_recording_grows_only_into_a_gap_and_when_asked(desk):
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    right = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=6)['clip_id']
    desk.stack.push(clip_edit_command(desk.project, desk.main.id, 'trim', clip_id=right, start=8000, end=12_000))
    assert desk.film()[1] == (8000, 12_000, 8000, 12_000)
    assert '录像本身' in desk.refused('trim_clip', clip_id=right, start_s=7)
    assert '6–12 秒' in desk.refused('trim_clip', clip_id=right, start_s=5, asked=True)
    done = desk.one_step('trim_clip', clip_id=right, start_s=7, end_s=11, asked=True)
    assert desk.film()[1] == (7000, 11_000, 7000, 11_000) and done['cut_s'] == 1
    assert desk.last()['what'] == '「film.mkv」开头放长 1 秒、结尾剪掉 1 秒'


def test_a_sticker_over_a_piece_is_named_when_the_piece_is_deleted(desk, tmp_path):
    middle = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=4)['clip_id']
    desk('split_clip', clip_id=middle, at_s=8)
    still(desk, tmp_path/'兔白.png', (64, 48), start_ms=5000, length_ms=500)
    for asked in (False, True):                                     # they named the piece, not the sticker
        said = desk.refused('delete_clip', clip_id=middle, asked=asked)
        assert '兔白.png' in said and 'cut_out' in said


def test_the_sound_of_a_picture_on_a_locked_track_holds_it(desk):
    whole = desk.main.clips[0].id
    desk.lock(desk.project.audio_tracks[0].name)
    for tool, args in (('split_clip', {'at_s': 5}), ('trim_clip', {'end_s': 9}), ('delete_clip', {}), ('set_clip_speed', {'speed': 2})):
        assert '解锁' in desk.refused(tool, clip_id=whole, asked=True, **args)
    assert '解锁' in desk.refused('cut_out', start_s=1, end_s=2, asked=True)


def test_a_film_longer_than_its_file_does_not_make_the_file_longer(desk):
    """Slowed down and back again, the recording must not seem to go on after its end."""
    right = desk('split_clip', clip_id=desk.main.clips[0].id, at_s=6)['clip_id']
    desk('set_clip_speed', clip_id=right, speed=.5, asked=True)
    assert desk.project.media.duration_ms == 12_000 and desk.film()[-1][1] == 18_000
    desk('set_clip_speed', clip_id=right, speed=1, asked=True)
    assert '12' in desk.refused('trim_clip', clip_id=right, end_s=13.5)


def test_a_cut_behind_the_recording_shortens_what_lies_there(desk, tmp_path):
    sticker = still(desk, tmp_path/'兔白.png', (64, 48), start_ms=13_200, length_ms=1800)
    assert '兔白.png' in desk.refused('cut_out', start_s=13, end_s=14)
    desk.one_step('cut_out', start_s=13, end_s=14, asked=True)
    assert desk.film() == [(0, 12_000, 0, 12_000)]
    assert desk.when(sticker) == (13_000, 14_000)


# ---------------------------------------------------------------- in the real window, and the declarations

def test_the_window_shows_the_film_as_long_as_it_is(mcp):  # noqa: F811
    from .test_w2e_object_mask_and_tracking import await_gui

    page, bridge, call = mcp
    # studio_layers already supplies the correct fingerprint when saving.
    # The probe still fills in the silent file's stream metadata after open.
    await_gui(lambda: page.project.media_pool[0].audio_metadata.get("has_audio") is False
              and page.project.media_pool[0].video_metadata.get("codec"),
              lambda: page.project.media_pool[0].audio_metadata, seconds=20)
    page.project.audio_tracks = []
    before, length = everything(page.project), page.timeline._duration_ms()
    whole = page.project.video_tracks[0].clips[0]
    cut = whole.timeline_out_ms // 4
    done = call('cut_out', start_s=0, end_s=cut / 1000)
    QApplication.processEvents()
    assert done['undoable'] and page.project.video_tracks[0].clips[0].timeline_out_ms == whole.timeline_out_ms - round(done['cut_s'] * 1000)
    assert page.timeline._duration_ms() < length
    page.undo_stack.undo()
    QApplication.processEvents()
    undone = [line for line in differs(before, everything(page.project)) if 'editor_branch_journal' not in line]
    assert undone == [] and page.timeline._duration_ms() == length


def test_every_tool_is_declared_as_it_works():
    from twobyteasr.local_mcp.production_clip_tools import register_clip_tools
    declared, sent = {}, []

    class Server:
        def tool(self, annotations):
            assert annotations['readOnlyHint'] is False
            return lambda function: declared.setdefault(function.__name__, function)
    register_clip_tools(Server(), lambda tool, _ctx, **args: sent.append((tool, args)))
    assert set(declared) == set(CLIP_WRITES)
    for name, function in declared.items():
        takes = [key for key in inspect.signature(getattr(ClipSteps, name)).parameters if key != 'self']
        offers = [key for key in inspect.signature(function).parameters if key not in ('ctx', 'project_id', 'revision', 'why')]
        assert sorted(takes) == sorted(offers), name
        assert 'one short sentence in' in function.__doc__
        assert len(' '.join(function.__doc__.split()).split('. ')[0]) < 420
        function(None, 'p', 1, **{key: 1 for key in offers})
    assert sorted(tool for tool, _args in sent) == sorted(CLIP_WRITES)
    assert all(args['project_id'] == 'p' and args['revision'] == 1 for _tool, args in sent)


@pytest.mark.parametrize('tool, args', [('cut_out', dict(start_s=2, end_s=4)), ('add_effect', dict(effect='saturation', start_s=5, end_s=6))])
def test_the_first_write_in_a_film_of_many_captions_just_opened(movie, tmp_path, monkeypatch, tool, args):  # noqa: F811
    """Its captions are in the compact form, and what the recognition noted is read out of that only when somebody asks:
    the copy the step is tried on has to have it too."""
    from twobyteasr.local_mcp import mcp_common as common
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    project = SubtitleProject(StudioMedia(str(movie), movie.name, 3_600_000, 'long', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue(str(n), n*10_000, n*10_000 + 1500, f'第 {n} 句') for n in range(300)])
    project.validate()
    project.generation_metadata['language'] = {'code': 'zh'}
    project = load_project(save_project(project, tmp_path/'long.2byteproj'))
    bind_studio_reader(project)
    long = Table(project, tmp_path/'long.2byteproj')
    assert 'generation_metadata' not in vars(project)
    long(tool, **args)
    long.one_step('cut_out', start_s=1000, end_s=1002)
    assert project.cues[-1].start_ms == 2_990_000 - (4000 if tool == 'cut_out' else 2000) and project.generation_metadata['language'] == {'code': 'zh'}
    long.stack.indexChanged.disconnect(long.bridge._bump)
    long.stack.clear()
