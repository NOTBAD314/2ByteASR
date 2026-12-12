"""A picture is held for as long as its clip is, so a clip of one may run far past the five seconds its
asset is listed with (``media_edit_limit``). Relinking the picture and seam transitions go by that limit
too, not by the asset's own duration: a lengthened picture keeps its clips and its transitions.

Every edit is the command the timeline issues (trim, razor, relink, placing on a track above).
"""
import copy
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PIL import Image
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.media.animated_gif import STILL_IMAGE_DURATION_MS
from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.studio.studio_helpers import probe_media_identity
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import active_video_clips, add_video_clip, relink_media_asset
from twobyteasr.timeline.studio_transitions import KEY, reconcile_transitions, set_transition, transition_windows

APP = QApplication.instance() or QApplication([])
LONG, CUT = 12_000, 7_000


def picture(path, colour='red'):
    Image.new('RGB', (64, 48), colour).save(path)
    return path


def gif(path, *delays):
    frames = [Image.new('RGB', (64, 48), colour) for colour, _delay in zip(('red', 'lime', 'blue'), delays)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=list(delays), loop=0)
    return path


def film(duration_ms, fingerprint='film'):
    """What the relink dialog's check says of a film; nothing here reads the file."""
    return dict(fingerprint=fingerprint, duration_ms=duration_ms, has_video=True, has_audio=False, width=64, height=48, fps=25.)


def asset_of(path, identity):
    return MediaAsset('still', str(path), path.name, 'first', identity['duration_ms'],
                      {'has_video': True, 'width': 64, 'height': 48}, {'has_audio': False})


def overlay_project(path, identity=None):
    """A film on V1; on V2 a clip of ``path`` as long as the file is listed, at 1 s."""
    identity = identity or probe_media_identity(path)
    asset = asset_of(path, identity)
    clip = VideoClip('p', 'still', 0, asset.duration_ms, 1000, 1000 + asset.duration_ms, audio_enabled=False)
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=30_000, width=64, height=48))
    project.validate()
    project.media_pool.append(asset)
    project.video_tracks.append(VideoTrack('V2', 'V2', [clip], z_index=1))
    project.validate()
    return project


def primary_project(path):
    """The picture itself on V1, as when it is the first thing put into an empty project."""
    project = SubtitleProject(StudioMedia(str(path), path.name, STILL_IMAGE_DURATION_MS, 'first', width=64, height=48),
                              media_pool=[asset_of(path, probe_media_identity(path))])
    project.validate()
    return project


def lengthened(project, track_id, *, cut=CUT, long=LONG):
    """The right edge dragged until the clip is ``long``, then cut ``cut`` after its start."""
    stack = QUndoStack()
    clip = clips_of(project, track_id)[0]
    start = clip.timeline_in_ms
    stack.push(clip_edit_command(project, track_id, 'trim', clip_id=clip.id, start=start, end=start + long))
    if cut:
        stack.push(clip_edit_command(project, track_id, 'split', clip_id=clip.id, time_ms=start + cut))
    return stack


def clips_of(project, track_id):
    return next(track for track in project.video_tracks if track.id == track_id).clips


def spans(clips):
    return [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in clips]


def relink(stack, project, path, identity):
    asset = next(a for a in project.media_pool if a.asset_id == 'still')
    stack.push(media_graph_command(project, '重新链接素材', lambda working: relink_media_asset(
        working, asset.asset_id, path, fingerprint=str(identity['fingerprint']), identity=identity)))


def graph(project):
    return copy.deepcopy((project.media, project.media_pool, project.video_tracks, project.audio_tracks,
                          project.av_track_groups, sequence_of(project)))


# ---------------------------------------------------------------- relinking

def test_relinking_a_lengthened_picture_to_a_picture_keeps_every_clip(tmp_path):
    project = overlay_project(picture(tmp_path/'old.png'))
    stack = lengthened(project, 'V2')
    before, spot = graph(project), copy.deepcopy(clips_of(project, 'V2'))
    assert spans(spot) == [(0, 7000, 1000, 8000), (7000, 12000, 8000, 13000)]
    new = picture(tmp_path/'new.png', 'blue')
    relink(stack, project, new, probe_media_identity(new))
    assert project.media_pool[-1].canonical_source == str(new)
    assert clips_of(project, 'V2') == spot
    stack.undo()
    assert graph(project) == before
    stack.redo()
    assert clips_of(project, 'V2') == spot


def test_relinking_the_picture_on_the_main_track_keeps_clips_and_cuts(tmp_path):
    project = primary_project(picture(tmp_path/'old.png'))
    stack = lengthened(project, 'V1')
    before, spot = graph(project), copy.deepcopy(clips_of(project, 'V1'))
    assert spans(spot) == spans(sequence_of(project).segments) == [(0, 7000, 0, 7000), (7000, 12000, 7000, 12000)]
    new = picture(tmp_path/'new.png', 'blue')
    relink(stack, project, new, probe_media_identity(new))
    assert clips_of(project, 'V1') == spot and spans(sequence_of(project).segments) == spans(spot)
    assert {segment.source_path for segment in sequence_of(project).segments} == {str(new)}
    stack.undo()
    assert graph(project) == before


def unnamed_segments(project):
    """Older projects name a segment and its clip on V1 differently: the sequence then follows the rule itself."""
    sequence = sequence_of(project)
    for number, segment in enumerate(sequence.segments):
        segment.id = f'seg-{number}'
    project._edit_sequence_runtime.reindex(validate=False)


def test_segments_without_a_clip_of_their_name_follow_the_same_rule(tmp_path):
    project = primary_project(picture(tmp_path/'old.png'))
    stack = lengthened(project, 'V1')
    unnamed_segments(project)
    spot = spans(sequence_of(project).segments)
    new = picture(tmp_path/'new.png', 'blue')
    relink(stack, project, new, probe_media_identity(new))
    assert spans(sequence_of(project).segments) == spot == spans(clips_of(project, 'V1'))
    stack.undo()
    relink(stack, project, tmp_path/'film.mp4', film(8000))
    assert spans(sequence_of(project).segments) == [(0, 7000, 0, 7000), (7000, 8000, 7000, 8000)] == spans(clips_of(project, 'V1'))


@pytest.mark.parametrize('duration, kept', [
    (20_000, [(0, 7000, 1000, 8000), (7000, 12000, 8000, 13000)]),
    (8_000, [(0, 7000, 1000, 8000), (7000, 8000, 8000, 9000)]),
    (6_000, [(0, 6000, 1000, 7000)]),
])
def test_relinking_a_lengthened_picture_to_a_film_still_cuts_at_its_end(tmp_path, duration, kept):
    project = overlay_project(picture(tmp_path/'old.png'))
    stack = lengthened(project, 'V2')
    relink(stack, project, tmp_path/'film.mp4', film(duration))
    assert spans(clips_of(project, 'V2')) == kept


def test_relinking_a_film_to_a_shorter_film_still_cuts_and_a_longer_one_still_lengthens(tmp_path):
    project = overlay_project(tmp_path/'old.mp4', film(10_000))
    stack = QUndoStack()
    stack.push(clip_edit_command(project, 'V2', 'split', clip_id='p', time_ms=8000))
    relink(stack, project, tmp_path/'short.mp4', film(9000, 'short'))
    assert spans(clips_of(project, 'V2')) == [(0, 7000, 1000, 8000), (7000, 9000, 8000, 10000)]
    stack.undo()
    relink(stack, project, tmp_path/'shorter.mp4', film(6000, 'shorter'))
    assert spans(clips_of(project, 'V2')) == [(0, 6000, 1000, 7000)]
    stack.undo()
    relink(stack, project, tmp_path/'long.mp4', film(15_000, 'long'))
    assert spans(clips_of(project, 'V2')) == [(0, 7000, 1000, 8000), (7000, 15000, 8000, 16000)]


def test_relinking_a_film_to_a_picture_holds_the_picture_for_every_clip(tmp_path):
    project = overlay_project(tmp_path/'old.mp4', film(10_000))
    stack = QUndoStack()
    stack.push(clip_edit_command(project, 'V2', 'split', clip_id='p', time_ms=8000))
    spot = copy.deepcopy(clips_of(project, 'V2'))
    new = picture(tmp_path/'new.png')
    relink(stack, project, new, probe_media_identity(new))
    assert clips_of(project, 'V2') == spot


def test_relinking_an_animation_repeats_the_new_one_for_every_clip(tmp_path):
    project = overlay_project(gif(tmp_path/'old.gif', 100, 300, 200))
    stack = lengthened(project, 'V2', long=2400, cut=1500)
    spot = copy.deepcopy(clips_of(project, 'V2'))
    assert spans(spot) == [(0, 1500, 1000, 2500), (1500, 2400, 2500, 3400)]
    new = gif(tmp_path/'new.gif', 100, 150)
    relink(stack, project, new, probe_media_identity(new))
    assert project.media_pool[-1].duration_ms == 250 and clips_of(project, 'V2') == spot


def test_an_untrimmed_animation_still_grows_to_a_longer_one(tmp_path):
    """What the dialog says of a longer file ("the last piece reaches its new end") stays true."""
    project = overlay_project(gif(tmp_path/'old.gif', 100, 150))
    stack = QUndoStack()
    new = gif(tmp_path/'new.gif', 100, 300, 200)
    relink(stack, project, new, probe_media_identity(new))
    assert spans(clips_of(project, 'V2')) == [(0, 600, 1000, 1600)]


# ---------------------------------------------------------------- seam transitions

def test_a_lengthened_picture_takes_a_seam_transition_and_keeps_it(tmp_path):
    project = overlay_project(picture(tmp_path/'old.png'))
    stack = lengthened(project, 'V2')
    left, right = clips_of(project, 'V2')
    item = set_transition(project, 'video', 'V2', left.id, right.id, duration_ms=1000)
    assert (item['start_ms'], item['end_ms'], item['duration_ms']) == (7500, 8500, 1000)
    assert [t['id'] for t in reconcile_transitions(project)] == [item['id']]
    windows = transition_windows(project, 'video')
    assert windows[left.id]['source_out_ms'] == 7500 and windows[right.id]['source_in_ms'] == 6500
    assert [clip.id for _track, clip in active_video_clips(project, 8200)] == [left.id, right.id]
    # The next edit on the timeline goes through reconcile_transitions: the transition moves along.
    stack.push(clip_edit_command(project, 'V2', 'move', clip_id=left.id, clip_ids=[left.id, right.id], start=2000))
    record, = project.studio_state[KEY]
    assert record['id'] == item['id'] and (record['start_ms'], record['end_ms']) == (8500, 9500)


def test_a_transition_survives_relinking_its_film_to_a_picture(tmp_path):
    """The relink leaves the transition's record alone; the next edit checks it against the new file, where the
    seam is past five seconds of picture."""
    project = overlay_project(tmp_path/'old.mp4', film(10_000))
    stack = QUndoStack()
    stack.push(clip_edit_command(project, 'V2', 'split', clip_id='p', time_ms=8000))
    left, right = clips_of(project, 'V2')
    item = set_transition(project, 'video', 'V2', left.id, right.id, duration_ms=800)
    new = picture(tmp_path/'new.png')
    relink(stack, project, new, probe_media_identity(new))
    assert left.id in transition_windows(project, 'video')
    stack.push(clip_edit_command(project, 'V2', 'trim', clip_id=right.id, start=8000, end=12_000))
    assert [(t['id'], t['start_ms'], t['end_ms']) for t in project.studio_state[KEY]] == [(item['id'], 7600, 8400)]


def test_a_film_cut_at_its_end_still_has_no_handle(tmp_path):
    project = overlay_project(tmp_path/'old.mp4', film(10_000))
    track = clips_of(project, 'V2')
    track.append(VideoClip('q', 'still', 2000, 6000, 11_000, 15_000, audio_enabled=False))
    with pytest.raises(ValueError, match='余量不足'):
        set_transition(project, 'video', 'V2', 'p', 'q', duration_ms=800)
    track[0].source_out_ms, track[0].timeline_out_ms, track[1].timeline_in_ms, track[1].timeline_out_ms = 9900, 10_900, 10_900, 14_900
    assert set_transition(project, 'video', 'V2', 'p', 'q', duration_ms=800)['duration_ms'] == 200


# ---------------------------------------------------------------- placing a piece of a lengthened picture

def test_a_piece_past_five_seconds_can_be_placed_on_another_track(tmp_path):
    """「上移到叠加轨」 hands ``add_video_clip`` the piece's own source range."""
    project = overlay_project(picture(tmp_path/'old.png'))
    clip = add_video_clip(project, 'V2', 'still', timeline_in_ms=20_000, source_in_ms=7000, source_out_ms=12_000)
    assert spans([clip]) == [(7000, 12000, 20_000, 25_000)]
    assert spans([add_video_clip(project, 'V2', 'still', timeline_in_ms=30_000)]) == [(0, 5000, 30_000, 35_000)]
    film_project = overlay_project(tmp_path/'old.mp4', film(10_000))
    clip = add_video_clip(film_project, 'V2', 'still', timeline_in_ms=20_000, source_in_ms=7000, source_out_ms=12_000)
    assert spans([clip]) == [(7000, 10_000, 20_000, 23_000)]
