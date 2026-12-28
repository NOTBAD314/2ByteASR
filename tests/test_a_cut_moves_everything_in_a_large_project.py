"""A large project keeps its captions in an indexed tree and cuts them on a path of its own.

Volume curves, separated voices, fades, caption keyframes and followed clips have to come out of a cut there as
they do on the ordinary path, also when they were set after the project was opened."""
import copy
import json
import os
from dataclasses import asdict

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

import twobyteasr.subtitle_rules.subtitle_translation as translation
from tests.test_caption_parents import pose
from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_managed_text_edits_20261207 import owner, saved
from twobyteasr.caption_style import caption_parents
from twobyteasr.projects.studio_project import VideoClip, VideoTrack, save_project
from twobyteasr.timeline import parenting
from twobyteasr.timeline.audio_keyframes import KEY as CURVES, GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_transitions import KEY as FADES
from twobyteasr.timeline.video_keyframes import MOTION

APP = QApplication.instance() or QApplication([])
FOLLOWING = ('c3', 'c4', 'c5', 'c6', 'c30')


@pytest.fixture(autouse=True)
def the_same_every_time(monkeypatch):
    monkeypatch.setattr(translation, '_now', lambda: '2026-12-07T00:00:00')


def film(folder):
    """90 captions over a long recording. A small picture walks from 7.1 to 27.1 s and five captions follow it."""
    project = recognised(5)
    asset = project.media_pool[0].asset_id
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720)
    leader = VideoClip('leader', asset, 0, 20_000, 7_100, 27_100, audio_enabled=False)
    leader.effects = {MOTION: {'position_x': [[0, .1, 'linear'], [20_000, .9, 'linear']]}}
    arrow = VideoClip('arrow', asset, 0, 14_000, 8_000, 22_000, audio_enabled=False)
    project.video_tracks += [VideoTrack('L', 'leader', [leader], z_index=1), VideoTrack('F', 'arrow', [arrow], z_index=2)]
    project.render_settings['_cue_domain'] = 'timeline'
    project.studio_state[FADES] = [dict(id='fade', type='fade_in_out', media='video', track_id='L', left_clip_id='leader',
                                        right_clip_id='', duration_ms=600)]
    project.cues[4].transform = {'language_layers': {'original': {'keyframes': {'opacity': [[0, 0., 'linear'], [900, 1., 'linear']]}}}}
    project.validate()
    parenting.bind(project, 'arrow', 'leader', 8_000)
    caption_parents.bind_command(project, FOLLOWING, 'leader', 8_000).redo()
    return save_project(project, folder/'film.2byteproj')


def set_volume(project):
    """Set after opening: the large project once cut with the settings it was opened with."""
    lane = project.audio_tracks[0].id
    replace_curve_command(project, lane, 'manual', GainCurve((Keyframe(0, 0.), Keyframe(30_000, -12.)))).redo()


def whole(project):
    rows = dict(zip(('cues', 'state', 'meta'), json.loads(saved(project))))
    tracks = [asdict(track) for track in (*project.video_tracks, *project.audio_tracks)]
    return json.loads(json.dumps(dict(rows, tracks=tracks, sequence=sequence_of(project).to_dict()), default=str))


def differences(first, second, path=()):
    """Where two saved projects differ, instead of a text diff of the whole document."""
    if type(first) is type(second) is dict:
        return [row for key in sorted(first.keys() | second.keys()) for row in differences(first.get(key), second.get(key), (*path, key))]
    if type(first) is type(second) is list and len(first) == len(second):
        return [row for index, pair in enumerate(zip(first, second)) for row in differences(*pair, (*path, index))]
    return [] if first == second else [(path, first, second)]


def renamed(document):
    """``whole`` with the random names of new clips replaced by their place on their track."""
    document = {**document, 'sequence': {key: value for key, value in document['sequence'].items() if key != 'segment_lineage'}}
    text = json.dumps(document)
    for track in document['tracks']:
        for index, clip in enumerate(track['clips']):
            text = text.replace(clip['id'], f"{track['id']}/{index}")
    return json.loads(text)


CUTS = dict(
    front=lambda project: clip_edit_command(project, 'L', 'ripple_start', clip_id=project.video_tracks[1].clips[0].id, time_ms=9_100),
    middle=lambda project: ripple_ranges_command(project, [(9_100, 12_300)]),
    two=lambda project: ripple_ranges_command(project, [(9_100, 10_300), (13_000, 14_500)]),
    end=lambda project: clip_edit_command(project, 'L', 'ripple_end', clip_id=project.video_tracks[1].clips[-1].id, time_ms=18_000),
    split=lambda project: playhead_edit_command(project, 'split', 11_000))


@pytest.mark.parametrize('cuts', [('front',), ('middle',), ('two',), ('end',), ('split', 'middle'), ('middle', 'split', 'end', 'front')],
                         ids='+'.join)
def test_the_large_project_is_cut_like_a_small_one(tmp_path, cuts):
    path, results = film(tmp_path), []
    for managed in (True, False):
        project = opened(path, managed)
        set_volume(project)
        history = [whole(project)]
        commands = []
        for cut in cuts:
            commands.append(CUTS[cut](project))
            commands[-1].redo()
            history.append(whole(project))
        assert owner(project).legacy is not managed
        for index in reversed(range(len(commands))):
            commands[index].undo()
            assert differences(whole(project), history[index]) == []
        for index, command in enumerate(commands):
            command.redo()
            assert differences(whole(project), history[index+1]) == []
        results.append([renamed(document) for document in history])
    assert differences(*results) == []


@pytest.mark.parametrize('cut, came_from', [('front', lambda time: time if time < 7_100 else time+2_000),
                                            ('middle', lambda time: time if time < 9_100 else time+3_200)])
def test_captions_stay_on_the_clip_they_follow(tmp_path, cut, came_from):
    project = opened(film(tmp_path))
    set_volume(project)

    def places():
        view = copy.copy(project)           # reading the captions of the project itself would end the indexed path
        return {time: pose(view, time, cue.id)['position_x'] for cue in view.cues if caption_parents.ref_of(view, cue.id)
                for time in range(-(-cue.start_ms//100)*100, cue.end_ms, 100)}

    before = places()
    command = CUTS[cut](project)
    assert command.caption_roots
    caption_parents.keep_children(project, command, 0).redo()
    after = {time: place for time, place in places().items() if 7_100 <= time and came_from(time) < 27_100}
    assert len(after) > 30
    assert {time: place for time, place in after.items() if place != pytest.approx(before[came_from(time)], abs=.6)} == {}


def test_a_cut_is_still_there_after_saving(tmp_path):
    project = opened(film(tmp_path))
    set_volume(project)
    CUTS['middle'](project).redo()
    again = opened(save_project(project, tmp_path/'again.2byteproj'))
    was, now = whole(project), whole(again)
    for side in (was, now):
        side.update(side.pop('state'))
        side['refs'] = {key: row.get(parenting.KEY) for key, row in side['caption_timeline']['instances'].items()}
    assert was['refs']['c3']['clip_id'] == 'leader' and was['refs']['c6']['clip_id'] in {clip.id for clip in project.video_tracks[1].clips[1:]}
    for name in ('cues', 'tracks', 'sequence', 'refs', FADES, CURVES):
        assert differences(was[name], now[name]) == []
