"""收成一段（嵌套）前後，聽到的要完全一樣：關掉、隱藏的聲音不會自己回來，獨奏的聲音軌不會變成無聲。"""
import random
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack

from tests.test_a_nest_keeps_every_sound import film, lanes, rows
from tests.test_the_sound_of_a_nest_follows_its_picture import drawn, everything, nested
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, VideoClip, VideoTrack, load_project, save_project
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import (detach_clip_audio, set_audio_master_track, set_video_clip_audio_enabled,
                                                   set_video_track_state)


def heard(project):
    """All that goes into the film: which sound of which file, when, from where, how loud. Pieces that join are one."""
    parts = sorted([part['asset_id'], part['stream_index'], round(part['gain_db'], 3), repr(part['audio_envelopes']),
                    part['timeline_in_ms'], part['timeline_out_ms'], part['source_in_ms'] - part['timeline_in_ms']]
                   for part in capture_audio_graph(project)['segments'])
    joined = []
    for part in parts:
        if joined and joined[-1][:4] == part[:4] and joined[-1][5] == part[4] and joined[-1][6] == part[6]:
            joined[-1][5] = part[5]
        else:
            joined.append(part)
    return joined


def files(project):
    return {part[0] for part in heard(project)}


def with_music(project, lane_id='A9', start=40_000, name='music'):
    if all(asset.asset_id != 'm' for asset in project.media_pool):
        project.media_pool.append(MediaAsset('m', 'D:/m.mp3', 'm', 'm', 60_000, {'has_video': False}, {'has_audio': True}))
    if all(lane.id != lane_id for lane in project.audio_tracks):
        project.audio_tracks.append(AudioTrack(lane_id, '音乐'))
    lane, = [lane for lane in project.audio_tracks if lane.id == lane_id]
    lane.clips.append(AudioClip(name, 'm', 0, 3000, start, start + 3000))
    project.validate()
    return project


def first_lane(project):
    return lanes(project)[0]


def listed(project, track_id):
    project.studio_state['audio_solo_track_ids'] = [track_id]


SWITCHES = dict(
    nothing=lambda p: None,
    sound_of_the_clip_off=lambda p: set_video_clip_audio_enabled(p, 'V2', 'cx', False),
    clip_hidden=lambda p: setattr(p.video_tracks[1].clips[0], 'enabled', False),
    track_hidden=lambda p: set_video_track_state(p, 'V2', enabled=False),
    track_muted=lambda p: set_video_track_state(p, 'V2', muted=True),
    only_the_picture_track_muted=lambda p: setattr(p.video_tracks[1], 'muted', True),
    sound_lane_off=lambda p: setattr(first_lane(p), 'enabled', False),
    track_soloed=lambda p: set_video_track_state(p, 'V2', soloed=True),
    solo_of_an_old_project=lambda p: listed(p, 'V2'),
    solo_of_an_old_project_by_its_lane=lambda p: listed(p, first_lane(p).id),
    another_track_soloed=lambda p: set_video_track_state(p, 'V1', soloed=True),
    soloed_and_muted=lambda p: set_video_track_state(p, 'V2', soloed=True, muted=True),
    chosen_as_the_only_sound=lambda p: set_audio_master_track(p, 'V2'),
    another_chosen_as_the_only_sound=lambda p: set_audio_master_track(p, 'V1'))


@pytest.mark.parametrize('sounds', [1, 2, 3])
@pytest.mark.parametrize('switch', SWITCHES)
def test_nothing_sounds_different(switch, sounds, tmp_path):
    project = with_music(film(sounds, ('stays', 30_000)))
    SWITCHES[switch](project)
    project.validate()
    before, there, played = everything(project), rows(project), heard(project)
    command, _info = nests.nest_command(project, ['cx'], render=drawn)
    command.redo()
    after = everything(project)
    assert heard(project) == played and rows(project) == there
    assert heard(load_project(save_project(project, tmp_path / 'nest.2byteproj'))) == played
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after


@pytest.mark.parametrize('sounds', [1, 2])
def test_the_buttons_of_the_track_still_work_afterwards(sounds):
    """Whatever was pressed before the clip was nested can be let go afterwards, and pressed again."""
    for button in ('muted', 'soloed'):
        project = with_music(film(sounds))
        everywhere = heard(project)
        set_video_track_state(project, 'V2', **{button: True})
        pressed = heard(project)
        assert pressed != everywhere
        nested(project, ['cx'])
        assert heard(project) == pressed
        set_video_track_state(project, 'V2', **{button: False})
        assert heard(project) == everywhere
        set_video_track_state(project, 'V2', **{button: True})
        assert heard(project) == pressed


def test_a_silent_sound_still_follows_its_picture():
    project = film(1)
    SWITCHES['sound_of_the_clip_off'](project)
    nested(project, ['cx'])
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=20_000).redo()
    assert [clip.timeline_in_ms for clip in first_lane(project).clips] == [20_000] and 'x' not in files(project)


# ---------------------------------------------------------------- S means the whole lane

def test_solo_plays_every_sound_on_that_lane_and_none_elsewhere():
    project = film(1)
    with_music(with_music(project, first_lane(project).id), 'A9', start=20_000, name='elsewhere')
    set_video_track_state(project, 'V2', soloed=True)
    assert [part[:1] + part[4:6] for part in heard(project)] == [['m', 40_000, 43_000], ['x', 10_000, 16_000]]


def test_the_chosen_sound_is_that_lane_only_by_either_name():
    """Old projects name one track that is heard alone: the video track, or its sound lane."""
    project = film(1)
    with_music(project, first_lane(project).id)
    set_audio_master_track(project, 'V2')
    assert files(project) == {'x', 'm'}
    project.studio_state['audio_master_track_id'] = first_lane(project).id
    assert files(project) == {'x', 'm'}
    nested(project, ['cx'])
    assert files(project) == {'x', 'm'}
    set_audio_master_track(project, 'V1')
    assert not files(project) & {'x', 'm'}


def test_a_sound_taken_off_its_picture_by_hand_stays_soloed():
    project = with_music(film(1))
    set_video_track_state(project, 'V2', soloed=True)
    played = heard(project)
    assert played
    detach_clip_audio(project, 'V2', 'cx')
    project.validate()
    assert heard(project) == played


def test_what_plays_instead_of_a_soloed_or_chosen_sound():
    """A separated voice stands in for all sound of its lane, with and without a picture, also for the chosen track."""
    for chosen in (False, True):
        project = film(1, ('stays', 30_000))
        project.media_pool.append(MediaAsset('voice', 'D:/v.wav', 'v', 'v', 60_000, {'has_video': False}, {'has_audio': True}))
        project.audio_tracks.append(AudioTrack('A9', '人声', [AudioClip('v', 'voice', 0, 30_000, 8000, 38_000)]))
        project.studio_state['audio_stem_replacements'] = [dict(source=first_lane(project).id, lanes=['A9'], start=8000, end=38_000)]
        if chosen:
            set_audio_master_track(project, 'V2')
        project.validate()
        played = heard(project)
        assert 'voice' in files(project) and 'x' not in files(project)
        nested(project, ['cx'])
        assert heard(project) == played


# ---------------------------------------------------------------- the way back

@pytest.fixture
def menu(monkeypatch):
    """The right-click menu of a sound lane: only its looks are made up."""
    from twobyteasr.design import studio_theme
    from twobyteasr.studio import clip_gain_popup
    from twobyteasr.timeline.studio_track_delete import track_menu
    monkeypatch.setattr(clip_gain_popup, 'chosen', lambda _page: [])
    stack = QUndoStack()

    def opened(project, lane, chosen):
        entries = {}

        class Menu:
            def addAction(self, text, run=None):
                entry = entries[text.strip()] = SimpleNamespace(run=run, enabled=True)
                return SimpleNamespace(setEnabled=lambda on: setattr(entry, 'enabled', on))

            def addSeparator(self):
                pass

            def exec(self, _at):
                pass
        monkeypatch.setattr(studio_theme, 'create_studio_menu', lambda _page: Menu())
        page = SimpleNamespace(project=project, undo_stack=stack, _shortcut_key_text=lambda _key: '',
                               timeline=SimpleNamespace(playhead_ms=0, selected_audio_clip_ids=set(chosen)))
        track_menu(page, 'audio', lane.id, None)
        return entries
    yield opened, stack
    stack.clear()


def test_a_silent_sound_can_be_switched_on_again(menu):
    opened, stack = menu
    project = with_music(film(1, ('stays', 30_000)))
    project.audio_tracks[-1].clips[0].enabled = False                   # another silent one: nobody asks for it
    everywhere = heard(project)
    SWITCHES['sound_of_the_clip_off'](project)
    nested(project, ['cx'])
    lane, silent = first_lane(project), everything(project)
    left, = [clip.id for clip in lane.clips if clip.timeline_in_ms == 10_000]
    other, = [clip.id for clip in lane.clips if clip.timeline_in_ms == 30_000]
    assert '启用片段' not in opened(project, lane, []) and '启用片段' not in opened(project, lane, [other])
    opened(project, lane, [left, other])['启用片段'].run()
    assert heard(project) == everywhere and '启用片段' not in opened(project, first_lane(project), [left])
    stack.undo()
    assert everything(project) == silent
    first_lane(project).locked = True
    assert not opened(project, first_lane(project), [left])['启用片段'].enabled


# ---------------------------------------------------------------- everything at once

def any_film(chance):
    project = film(chance.choice((1, 1, 2, 3)), *[(f'other{number}', 20_000 + number * 5000) for number in range(chance.randrange(3))])
    if chance.random() < .5:
        project.media_pool.append(MediaAsset('y', 'D:/y.mp4', 'y', 'y', 40_000, {'has_video': True}, {'has_audio': True}))
        project.video_tracks.append(VideoTrack('V3', 'V3', [VideoClip('cy', 'y', 0, 5000, 12_000, 17_000)], z_index=2))
        project.validate()
    with_music(project, chance.choice(['A9', *(lane.id for lane in project.audio_tracks if lane.stream_ordinal < 0 and lane.id != 'A1')]))
    for track in (*project.video_tracks, *project.audio_tracks):
        for switch, often in (('enabled', .12), ('muted', .2), ('soloed', .12)):
            if chance.random() < often:
                setattr(track, switch, not getattr(track, switch))
        for clip in track.clips:
            clip.enabled = chance.random() > .1
            if hasattr(clip, 'audio_enabled'):
                clip.audio_enabled = chance.random() > .15
    if chance.random() < .25:
        listed(project, chance.choice([track.id for track in (*project.video_tracks, *project.audio_tracks)]))
    if chance.random() < .25:
        set_audio_master_track(project, chance.choice(project.video_tracks).id)
    project.validate()
    return project


def test_any_mix_of_switches():
    silent = loud = 0
    for seed in range(150):
        chance = random.Random(seed)
        project = any_film(chance)
        there = {clip.id for track in project.video_tracks for clip in track.clips}
        ids = [name for name in chance.choice((['cx'], ['cy'], ['cx', 'cy'], ['cx', 'other0'])) if name in there]
        if not ids:
            continue
        before, played = everything(project), heard(project)
        command, _info = nests.nest_command(project, ids, render=drawn)
        command.redo()
        assert heard(project) == played, (seed, ids)
        command.undo()
        assert everything(project) == before, (seed, ids)
        silent, loud = silent + ('x' not in {part[0] for part in played}), loud + ('x' in {part[0] for part in played})
    assert silent > 20 and loud > 20
