"""Frame holds as in Premiere (2026-12-16, user: 「右键希望能添加静止帧，跟 Premiere 一样的功能」): the clip stands from
a moment on, or a held stretch is put in and the rest moves on. Sound, captions and keys have to stay right."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoTransform
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.timeline.frame_hold import HOLD_MS, hold_from, insert_hold, why_not
from twobyteasr.timeline.freeze_frame import frame_pixels, freeze_at, is_freeze
from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, projected_cues, sequence_of
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.video_keyframes import MOTION, sampled_transform

from .test_freeze_frame_20261208 import FFMPEG, needs_ffmpeg, run_hidden_subprocess

APP = QApplication.instance() or QApplication([])
pytestmark = needs_ffmpeg


@pytest.fixture(scope='module')
def film(tmp_path_factory):
    """Six seconds, 10 pictures a second, every picture its own grey; with a tone."""
    path = tmp_path_factory.mktemp('hold')/'film.mkv'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', "nullsrc=s=64x36:r=10:d=6,geq=lum='16+N*3':cb=128:cr=128",
                           '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6:sample_rate=48000', '-c:v', 'ffv1', '-c:a', 'pcm_s16le',
                           str(path)], purpose='frame hold fixture', check=True, timeout=30)
    return path


@pytest.fixture
def project(film, tmp_path):
    cues = [StudioCue('a', 0, 1500, '前面', 'S1'), StudioCue('b', 2000, 4000, '正在说', 'S1'), StudioCue('c', 4500, 5500, '后面', 'S1')]
    project = SubtitleProject(StudioMedia(str(film), duration_ms=6000, width=64, height=36), speakers=[StudioSpeaker('S1')], cues=cues)
    project.validate()
    asset = project.media_pool[0]
    asset.offline = False
    asset.audio_metadata = {'has_audio': True}
    sequence_of(project).markers = [TimelineMarker(id='m1', time_ms=1000), TimelineMarker(id='m2', time_ms=5000)]
    return project


def main(project):
    return project.video_tracks[0]


def shown(project, track, at):
    """The asset on ``track`` and its grey at the project time ``at``."""
    from twobyteasr.timeline.clip_time_mapper import project_to_source
    from fractions import Fraction
    clip = next(c for c in track.clips if c.timeline_in_ms <= at < c.timeline_out_ms)
    asset = next(a for a in project.media_pool if a.asset_id == clip.asset_id)
    pixels, _ = frame_pixels(asset.canonical_source, Fraction(project_to_source(clip, at), 1000), clear=is_freeze(asset))
    return clip, asset, int(np.median(pixels[:, :, 1]))


def spoken(project):
    return {cue.text: (cue.start_ms, cue.end_ms) for cue in projected_cues(project)}


def heard(project, at):
    return sorted((row['source_in_ms'] + at - row['timeline_in_ms']) for row in capture_audio_graph(project)['segments']
                  if row['audio_enabled'] and row['timeline_in_ms'] <= at < row['timeline_out_ms'])


def state(project):
    return ([(t.id, [vars(c) for c in t.clips]) for t in project.video_tracks], [(t.id, [vars(c) for c in t.clips]) for t in project.audio_tracks],
            spoken(project), [m.time_ms for m in sequence_of(project).markers], [a.asset_id for a in project.media_pool])


def test_the_clip_stands_from_there_on_and_the_sound_goes_on(project, tmp_path):
    before = repr(state(project))
    clip = main(project).clips[0]
    _, _, at_three = shown(project, main(project), 3000)
    stack = QUndoStack()
    stack.push(hold_from(project, 'V1', clip.id, 3000, directory=tmp_path))
    left, right = main(project).clips
    assert (left.timeline_out_ms, right.timeline_in_ms, right.timeline_out_ms) == (3000, 3000, 6000)
    assert [shown(project, main(project), at)[2] for at in (3000, 4400, 5900)] == [at_three]*3
    assert shown(project, main(project), 2900)[2] < at_three
    assert [heard(project, at) for at in (2500, 3500, 5900)] == [[2500], [3500], [5900]]
    assert spoken(project) == {'前面': (0, 1500), '正在说': (2000, 4000), '后面': (4500, 5500)}
    after = repr(state(project))
    save_project(project, tmp_path/'p.2byteproj')
    again = load_project(tmp_path/'p.2byteproj')
    assert [(c.timeline_in_ms, c.timeline_out_ms, c.asset_id) for c in main(again).clips] == [
        (c.timeline_in_ms, c.timeline_out_ms, c.asset_id) for c in main(project).clips]
    stack.undo()
    assert repr(state(project)) == before
    stack.redo()
    assert repr(state(project)) == after


def test_at_its_first_picture_the_whole_clip_stands(project, tmp_path):
    clip = main(project).clips[0]
    command = hold_from(project, 'V1', clip.id, 0, directory=tmp_path)
    command.redo()
    assert len(main(project).clips) == 1 and shown(project, main(project), 5000)[2] == shown(project, main(project), 0)[2]


def test_two_seconds_are_put_in_and_everything_after_moves_on(project, tmp_path):
    before = repr(state(project))
    clip = main(project).clips[0]
    _, _, at_three = shown(project, main(project), 3000)
    _, _, at_five = shown(project, main(project), 5000)
    stack = QUndoStack()
    stack.push(insert_hold(project, 'V1', clip.id, 3000, directory=tmp_path))
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in main(project).clips] == [(0, 3000), (3000, 5000), (5000, 8000)]
    assert [shown(project, main(project), at)[2] for at in (3000, 4900)] == [at_three]*2
    assert shown(project, main(project), 5000+2000)[2] == at_five and HOLD_MS == 2000
    assert [heard(project, at) for at in (2500, 3500, 5500)] == [[2500], [], [3500]]
    assert spoken(project) == {'前面': (0, 1500), '正在说': (2000, 6000), '后面': (6500, 7500)}
    assert [m.time_ms for m in sequence_of(project).markers] == [1000, 7000]
    stack.undo()
    assert repr(state(project)) == before
    stack.redo()
    assert spoken(project)['后面'] == (6500, 7500)


def test_a_held_picture_does_not_make_the_recording_longer(project, tmp_path):
    """The still's own hour was read as the length of the film, which could then be dragged out past its end."""
    insert_hold(project, 'V1', main(project).clips[0].id, 5000, directory=tmp_path).redo()
    assert main(project).clips[1].source_out_ms == 7000
    for project in (SubtitleProject.from_dict(project.to_dict()), load_project(save_project(project, tmp_path/'hold.2byteasr'))):
        assert (project.media_pool[0].duration_ms, project.media.duration_ms) == (6000, 6000)
        assert is_freeze(next(a for a in project.media_pool if a.asset_id == main(project).clips[1].asset_id))


def test_other_layers_music_and_locked_rows(project, film, tmp_path):
    """A picture over the cut stays longer, a film over it is cut as well, music plays on, a locked row stays."""
    from PIL import Image
    Image.new('RGB', (20, 20), 'red').save(tmp_path/'logo.png')
    (tmp_path/'music.wav').write_bytes(b'not decoded here')
    logo = add_media_asset(project, tmp_path/'logo.png', duration_ms=5000, video_metadata={'has_video': True, 'width': 20, 'height': 20},
                           audio_metadata={'has_audio': False})
    add_media_asset(project, tmp_path/'music.wav', duration_ms=6000, audio_metadata={'has_audio': True})
    rows = {}
    for name, asset, start in (('picture', logo, 1000), ('film', project.media_pool[0], 1000), ('locked', logo, 4000)):
        track = create_video_track(project, name)
        add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=start)
        rows[name] = track.id
    next(t for t in project.video_tracks if t.id == rows['locked']).locked = True
    insert_hold(project, 'V1', main(project).clips[0].id, 3000, directory=tmp_path).redo()
    spans = {name: [(c.timeline_in_ms, c.timeline_out_ms) for t in project.video_tracks if t.id == key for c in t.clips]
             for name, key in rows.items()}
    assert spans == {'picture': [(1000, 8000)], 'film': [(1000, 3000), (5000, 9000)], 'locked': [(4000, 9000)]}
    music = [(c.timeline_in_ms, c.timeline_out_ms) for t in project.audio_tracks for c in t.clips
             if c.asset_id not in (project.media_pool[0].asset_id, logo.asset_id)]
    assert music == [(0, 6000)]


def test_its_own_detached_sound_is_cut_with_it(project, tmp_path):
    from twobyteasr.timeline.studio_media_pool import detach_clip_audio
    detach_clip_audio(project, 'V1', main(project).clips[0].id)
    insert_hold(project, 'V1', main(project).clips[0].id, 3000, directory=tmp_path).redo()
    assert [heard(project, at) for at in (2500, 3500, 5500)] == [[2500], [], [3500]]


def test_a_moving_clip_stands_in_the_held_stretch(project, tmp_path):
    """Keys: the inserted stretch keeps the pose of that moment; a hold to the end goes on moving, as in Premiere."""
    clip = main(project).clips[0]
    clip.effects[MOTION] = {'position_x': [[0, .2, 'linear'], [6000, .8, 'linear']]}
    place = lambda c, at: sampled_transform(vars(c.transform), c.effects, c.source_in_ms + at - c.timeline_in_ms)['position_x']
    insert_hold(project, 'V1', clip.id, 3000, directory=tmp_path).redo()
    left, held, right = main(project).clips
    assert [place(held, at) for at in (3000, 4999)] == pytest.approx([.5, .5])
    assert place(right, 5000) == pytest.approx(.5) and place(left, 1000) == pytest.approx(.3)
    hold_from(project, 'V1', right.id, 6000, directory=tmp_path).redo()
    last = main(project).clips[-1]
    assert place(last, 7000) == pytest.approx(.7)


def test_after_the_first_hour_the_keys_come_along(project, tmp_path, monkeypatch):
    from twobyteasr.timeline import frame_hold
    monkeypatch.setattr(frame_hold, 'FREEZE_ASSET_MS', 5000)       # the picture "lasts" five seconds here
    clip = main(project).clips[0]
    clip.effects[MOTION] = {'position_x': [[0, .2, 'linear'], [6000, .8, 'linear']]}
    hold_from(project, 'V1', clip.id, 3000, directory=tmp_path).redo()
    right = main(project).clips[-1]
    assert (right.source_in_ms, right.source_out_ms) == (0, 3000)
    project.validate()
    assert sampled_transform(vars(right.transform), right.effects, 1000)['position_x'] == pytest.approx(.6)


def test_what_cannot_be_held_says_why(project, tmp_path):
    clip = main(project).clips[0]
    assert why_not(project, 'V1', clip.id) == ''
    command = freeze_at(project, 1000, directory=tmp_path)
    command.redo()
    assert '静止' in why_not(project, command.track_id, command.clip_id)
    main(project).locked = True
    assert '锁定' in why_not(project, 'V1', clip.id)
    with pytest.raises(ValueError, match='锁定'):
        hold_from(project, 'V1', clip.id, 1000, directory=tmp_path)
    assert why_not(project, 'V1', 'gone')
