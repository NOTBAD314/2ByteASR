"""Camera moves, effects and transitions by an AI (2026-12-22).

Asked for the way the outside tools ask: over the bridge, under the edit permission. Where a test speaks of the picture
it is the one the export draws; where it speaks of a person's change, that went through the window's own commands.
"""
import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QObject
from PySide6.QtGui import QImage, QUndoStack

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.playback import layer_crop
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.timeline import edit_ledger as el, layer3d, parenting
from twobyteasr.timeline.edit_ledger_commands import withdraw_command
from twobyteasr.timeline.layer_placement import placement, point, then
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition
from twobyteasr.timeline.video_keyframes import MOTION, sampled_effects, sampled_transform

from .layer_parity import FPS, pattern, rgb_of, write_movie
from .studio_layers import studio

SIZE = 320, 180
ASPECT = SIZE[0]/SIZE[1]
SECONDS = 12
LANES = ('position_x', 'position_y', 'scale_x', 'scale_y')


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    """12 lossless seconds, bright to the edge: a black border is background, not picture."""
    return write_movie(tmp_path_factory.mktemp('film')/'film.mkv', SECONDS*FPS, lambda index: pattern(index, SIZE))


class Desk:
    """A project on an undo stack with the tools on it, without the window around it."""

    def __init__(self, project, path):
        from twobyteasr.local_mcp import mcp_common as common
        from twobyteasr.local_mcp.mcp_bridge import McpBridge
        self.project, self.stack, self.folder = project, QUndoStack(), path.parent
        self.window = QObject()
        self.window.studio_page = SimpleNamespace(project=project, undo_stack=self.stack, timeline=SimpleNamespace(playhead_ms=0),
                                                  session=SimpleNamespace(project_path=path))
        self.bridge = McpBridge(self.window)
        self.bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        self.bridge._page()                                 # follows the undo stack from now on

    def __call__(self, tool, **args):
        return self.bridge._production_call(tool, dict(args, project_id=self.project.project_id,
                                                       revision=self.bridge.revision))

    def refused(self, tool, **args):
        """The words of a refusal, which must leave the project and the undo stack as they were."""
        before, count = el.capture(self.project).rows, self.stack.count()
        with pytest.raises(BridgeError) as caught:
            self(tool, **args)
        assert el.capture(self.project).rows == before and self.stack.count() == count and not self.stack.canRedo()
        return str(caught.value)

    @property
    def main(self):
        return self.project.video_tracks[0]

    def clip(self, clip_id):
        return next(c for t in self.project.video_tracks for c in t.clips if c.id == clip_id)

    def by_hand(self, change):
        """A person's change, as the window's panels make it."""
        self.stack.push(media_graph_command(self.project, '手改', change))

    def cut(self, *spans):
        self.stack.push(ripple_ranges_command(self.project, [(start*1000, end*1000) for start, end in spans]))

    def razor(self, at_ms):
        clip = next(c for c in self.main.clips if c.timeline_in_ms < at_ms < c.timeline_out_ms)
        self.stack.push(clip_edit_command(self.project, self.main.id, 'split', clip_id=clip.id, time_ms=at_ms))

    def rows(self):
        return el.rows(self.project)

    def pose(self, at_ms, track=None):
        """The transform the painters use at a timeline time."""
        clip = next(c for c in (track or self.main).clips if c.timeline_in_ms <= at_ms < c.timeline_out_ms)
        return sampled_transform(dict(vars(clip.transform)), clip.effects,
                                 clip.source_in_ms + (at_ms - clip.timeline_in_ms)*clip.playback_rate)

    def spot(self, at_ms, x, y):
        """Where a point of the recording is on the canvas, by the painters' own formula."""
        clip = next(c for c in self.main.clips if c.timeline_in_ms <= at_ms < c.timeline_out_ms)
        across, down = point(placement(ASPECT, self.pose(at_ms), clip.effects, *SIZE), x, y)
        return across/ASPECT, down

    def picture(self, at_ms):
        """The composited frame, from the export's painter."""
        from twobyteasr.exports.frame_export import save_project_frame
        from twobyteasr.exports.video_export import capture_video_graph
        saved = save_project_frame(self.project, capture_video_graph(self.project), at_ms, self.folder, 'look', subtitles=False)
        return rgb_of(QImage(saved['path'])).copy()


@pytest.fixture
def desk(movie, tmp_path, monkeypatch):
    from twobyteasr.local_mcp import mcp_common as common
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    mark = GLOBAL_MEDIA_SERVICE.metadata(str(movie)).to_dict()['fingerprint']   # another film's does not open with the writer
    project = SubtitleProject(StudioMedia(str(movie), movie.name, SECONDS*1000, mark, width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue(str(n), n*2000, n*2000 + 1500, f'第 {n} 句') for n in range(5)])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    path = save_project(project, tmp_path/'film.2byteproj')
    project = load_project(path)
    bind_studio_reader(project)
    found = Desk(project, path)
    yield found
    found.stack.indexChanged.disconnect(found.bridge._bump)
    if getattr(found.bridge, '_production', None) is not None:
        found.bridge._production.stop('test')
    found.stack.clear()             # collected together with its commands, Qt frees them twice


def still(desk, path, size, start_ms=0, length_ms=3000, **transform):
    """A picture of its own size on a track above, as a person drops it there; its clip id."""
    from PIL import Image
    Image.fromarray(pattern(0, size)).save(path)
    add_media_asset(desk.project, path, duration_ms=5000, video_metadata=dict(has_video=True, width=size[0], height=size[1]))
    made = []

    def drop(working):
        lane = create_video_track(working, '贴图')
        clip = add_video_clip(working, lane.id, working.media_pool[-1].asset_id, timeline_in_ms=start_ms,
                              source_in_ms=0, source_out_ms=length_ms, audio_enabled=False)
        for name, value in transform.items():
            setattr(clip.transform, name, value)
        made.append(clip.id)
    desk.by_hand(drop)
    return made[0]


def second(desk, path='第二段.mkv'):
    """A second recording of 12 s with its own sound, on the main track behind the first; its clip id."""
    import shutil
    shutil.copy(desk.project.media_pool[0].canonical_source, desk.folder/path)
    asset = add_media_asset(desk.project, desk.folder/path, duration_ms=SECONDS*1000,
                            video_metadata=dict(desk.project.media_pool[0].video_metadata),
                            audio_metadata=dict(desk.project.media_pool[0].audio_metadata))
    made = []

    def drop(working):
        made.append(add_video_clip(working, working.video_tracks[0].id, asset.asset_id, timeline_in_ms=SECONDS*1000,
                                   source_in_ms=0, source_out_ms=SECONDS*1000).id)
    desk.by_hand(drop)
    return made[0]


# ---------------------------------------------------------------- the camera

@pytest.mark.parametrize('tool, args', [('add_effect', dict(effect='saturation')), ('create_adjustment_layer', {})])
def test_a_layer_has_its_file_beside_the_project(desk, tool, args):
    """In the program's own data folder it was missing on every other computer the project was opened on."""
    known = {asset.asset_id for asset in desk.project.media_pool}
    desk(tool, start_s=1, end_s=2, **args)
    asset, = [asset for asset in desk.project.media_pool if asset.asset_id not in known]
    file = Path(asset.canonical_source)
    assert file.is_file() and file.parent == desk.folder/'generated-media'
    desk('camera_move', start_s=3, end_s=4, zoom=1.2)
    assert len(list(file.parent.iterdir())) == 1


def test_a_push_in_keeps_the_point_and_never_shows_an_edge(desk):
    at_rest = desk.picture(2000)
    done = desk('camera_move', start_s=2, end_s=2.8, zoom=1.3, x=.72, y=.69, why='看清血条')
    for at_ms in range(2000, 2900, 50):
        x, y = desk.spot(at_ms, .72, .69)
        assert abs(x - .72) < .002 and abs(y - .69) < .002
    assert desk.pose(2800)['scale_x'] == pytest.approx(1.3) and desk.pose(1960)['scale_x'] == 1.
    left, top, right, bottom = done['visible']
    assert right - left == pytest.approx(1/1.3, abs=.001) and bottom - top == pytest.approx(1/1.3, abs=.001)
    assert left <= .72 <= right and top <= .69 <= bottom
    row = desk.rows()[0]
    assert (row['what'], row['why'], row['start_ms'], row['end_ms']) == ('推近到 1.3 倍', '看清血条', 2000, 2800)
    assert row['id'] == done['edit_id']

    # The picture itself: at the end it is the named part of the film, enlarged, and nothing else.
    from PIL import Image
    after = desk.picture(2800)
    source = Image.fromarray(pattern(70, SIZE))
    part = source.resize(SIZE, Image.Resampling.BILINEAR, box=(left*SIZE[0], top*SIZE[1], right*SIZE[0], bottom*SIZE[1]))
    assert np.abs(after - np.asarray(part).astype(int)).mean() < 2.
    assert np.abs(after - at_rest).mean() > 5.
    for at_ms in (2040, 2200, 2800, 6000):
        shown = desk.picture(at_ms)
        assert min(side.max(axis=-1).min() for side in (shown[0], shown[-1], shown[:, 0], shown[:, -1])) > 20


def test_an_uncovered_edge_is_refused(desk):
    said = desk.refused('camera_move', start_s=2, end_s=3, zoom=1.3, x=.02, centre=True)
    assert '左边' in said and '25 倍' in said
    said = desk.refused('camera_move', start_s=2, end_s=3, zoom=1.2, y=.7, centre=True)
    assert '下边' in said and '1.67 倍' in said
    assert '至少要 1 倍' in desk.refused('camera_move', start_s=2, end_s=3, zoom=.5)
    desk('camera_move', start_s=2, end_s=3, zoom=1.67, y=.7, centre=True)            # the zoom it named does work
    assert desk.spot(3000, .5, .7) == pytest.approx((.5, .5), abs=.002)


def test_an_easing_that_shoots_over_shows_no_edge_either(desk):
    desk('camera_move', start_s=1, end_s=2, zoom=1.2)
    said = desk.refused('camera_move', start_s=3, end_s=4, zoom=1, ease='back-out')  # it dips below 1 on its way home
    assert '露出' in said and '倍' in said
    said = desk.refused('camera_move', start_s=0, end_s=.8, zoom=1.2, ease='anticipation')
    assert 'expo-out' in said                                                        # no zoom helps there: another easing
    desk('camera_move', start_s=3, end_s=4, zoom=1)
    assert [desk.pose(4000)[lane] for lane in LANES] == pytest.approx([.5, .5, 1., 1.])


def test_a_picture_that_did_not_fill_the_frame_may_move_freely(desk, tmp_path):
    clip_id = still(desk, tmp_path/'small.png', (160, 90), scale_x=.3, scale_y=.3, position_x=.8, position_y=.3)
    done = desk('camera_move', start_s=.5, end_s=1, zoom=1.5, x=.8, y=.3, clip_id=clip_id, back_s=.5)
    lane = desk.project.video_tracks[-1]
    assert desk.pose(1000, lane)['scale_x'] == pytest.approx(.45)
    assert (desk.pose(1000, lane)['position_x'], desk.pose(1000, lane)['position_y']) == pytest.approx((.8, .3))
    assert desk.pose(1500, lane)['scale_x'] == pytest.approx(.3) and done['clip_id'] == clip_id


def test_a_picture_that_follows_another_is_moved_from_where_it_is(desk, tmp_path):
    """Its parent carries it: the point named is one of the frame as it looks then, not of the clip's own numbers."""
    clip_id = still(desk, tmp_path/'small.png', (160, 90), length_ms=5000, scale_x=.2, scale_y=.2, position_x=.8, position_y=.3)
    desk('set_parent', clip_id=clip_id, parent_clip_id=desk.main.clips[0].id, at_s=0)
    desk('camera_move', start_s=1, end_s=2, zoom=1.5)                                # carries the small one to .95, .2
    desk('camera_move', start_s=3, end_s=4, zoom=2, x=.95, y=.2, clip_id=clip_id)
    lane, follower = desk.project.video_tracks[-1], desk.clip(clip_id)
    carry = parenting.carry(parenting.Family.of(desk.project).rig(follower.effects[parenting.KEY]), 4000, ASPECT)
    for at_ms, wide in ((3000, .3), (3500, None), (4000, .6)):
        placed = then(placement(ASPECT, desk.pose(at_ms, lane), follower.effects, 160, 90), carry)
        across, down = point(placed, .5, .5)
        assert (across/ASPECT, down) == pytest.approx((.95, .2), abs=.002)
        assert wide is None or placed[0]/ASPECT == pytest.approx(wide)


@pytest.mark.parametrize('size, transform, crop', [
    ((240, 180), dict(fit_mode='cover'), None),
    ((240, 180), dict(fit_mode='contain'), None),
    ((320, 180), dict(scale_x=1.25, scale_y=1.25, position_x=.56), None),
    ((320, 180), {}, dict(left=20., right=10., top=5., bottom=25., feather=0., zoom_to_fill=True)),
    ((400, 180), dict(fit_mode='cover', anchor_x=.3, position_x=.3), None)])
def test_the_visible_part_is_what_the_painter_shows(desk, tmp_path, size, transform, crop):
    """Another shape, a crop, a scale of its own: the answer names the part of the frame that fills the canvas."""
    clip_id = still(desk, tmp_path/'still.png', size, **transform)
    if crop:
        desk.by_hand(lambda working: working.video_tracks[-1].clips[0].effects.update({layer_crop.KEY: crop}))
    before = desk.picture(200)
    done = desk('camera_move', start_s=.5, end_s=1, zoom=1.5, x=.6, y=.4, clip_id=clip_id)
    left, top, right, bottom = done['visible']
    assert right - left == pytest.approx(1/1.5, abs=.001) and bottom - top == pytest.approx(1/1.5, abs=.001)
    from PIL import Image
    part = Image.fromarray(before.astype(np.uint8)).resize(SIZE, Image.Resampling.BILINEAR, box=(
        left*SIZE[0], top*SIZE[1], right*SIZE[0], bottom*SIZE[1]))
    assert np.abs(desk.picture(1200) - np.asarray(part).astype(int))[4:-4, 4:-4].mean() < 4.


def test_a_move_across_a_cut_names_the_cut(desk):
    desk.cut((5, 7))                                                                 # 5.0 s is a cut now, the film 10 s long
    said = desk.refused('camera_move', start_s=4.2, end_s=5.5, zoom=1.3)
    assert '5 秒有剪接点' in said and '0.8 秒' in said and '5 秒' in said.split('之后')[1]
    assert el.KEY not in desk.project.studio_state
    said = desk.refused('camera_move', start_s=4.2, end_s=4.6, zoom=1.3, hold_s=.2, back_s=.5)
    assert '5 秒有剪接点' in said                                                     # the way back counts too
    desk('camera_move', start_s=4.2, end_s=5, zoom=1.3)
    assert desk.pose(5000)['scale_x'] == 1.                                          # the next shot is untouched
    said = desk.refused('camera_move', start_s=9, end_s=11, zoom=1.3)
    assert '10 秒' in said


def test_a_razor_cut_is_not_a_cut(desk):
    """Lowering one shouted line razors the recording: a move runs through it, and a zoom that stays, stays."""
    desk.razor(4000), desk.razor(6000)
    done = desk('camera_move', start_s=3.5, end_s=4.5, zoom=1.4, x=.3, y=.4, ease='sine-inout')
    assert len(desk.rows()) == 1 and len(done['clip_ids']) == 3
    steps = [desk.pose(at_ms) for at_ms in range(3500, 4501, 20)]
    for before, after in zip(steps, steps[1:]):
        assert max(abs(after[lane] - before[lane]) for lane in LANES) < .02
    for at_ms in (4500, 5990, 6010, 11_900):
        assert desk.pose(at_ms)['scale_x'] == pytest.approx(1.4)
        assert desk.spot(at_ms, .3, .4) == pytest.approx((.3, .4), abs=.002)
    desk('camera_move', start_s=5.5, end_s=6.5, zoom=1)
    assert desk.pose(11_000)['scale_x'] == pytest.approx(1.) and desk.pose(5400)['scale_x'] == pytest.approx(1.4)
    desk.stack.push(withdraw_command(desk.project, [row['id'] for row in desk.rows()])[0])
    assert all(MOTION not in clip.effects for clip in desk.main.clips)


def test_moves_after_each_other_join(desk):
    desk('camera_move', start_s=2, end_s=2.6, zoom=1.3, x=.72, y=.69)
    second = desk('camera_move', start_s=4, end_s=5, zoom=1.6, x=.3, y=.4)
    frame = 1000/FPS
    before, after = desk.pose(4000 - frame), desk.pose(4000 + frame)
    assert max(abs(after[lane] - before[lane]) for lane in ('scale_x', 'scale_y')) < .15    # expo-out leaves fast
    assert desk.pose(4000) == pytest.approx(before) and desk.pose(4000)['scale_x'] == pytest.approx(1.3)
    assert desk.pose(5000)['scale_x'] == pytest.approx(1.6) and second['visible'][0] == pytest.approx(.3*(1 - 1/1.6), abs=.001)
    desk('run_edit_plan', steps=[                                                    # and inside one plan
        {'tool': 'camera_move', 'args': dict(start_s=6, end_s=7, zoom=1.2, ease='linear')},
        {'tool': 'camera_move', 'args': dict(start_s=7, end_s=8, zoom=1, ease='linear')}])
    joint = [desk.pose(at) for at in (7000 - frame, 7000, 7000 + frame)]
    assert max(abs(a['scale_x'] - b['scale_x']) for a, b in zip(joint, joint[1:])) < .02
    assert joint[1]['scale_x'] == pytest.approx(1.2) and desk.pose(8000)['scale_x'] == pytest.approx(1.)
    assert [row['what'] for row in desk.rows()] == ['推近到 1.3 倍', '推近到 1.6 倍', '拉远到 1.2 倍', '拉远到 1 倍']


def test_a_move_can_hold_drift_and_come_back(desk):
    done = desk('camera_move', start_s=2, end_s=2.5, zoom=1.3, x=.8, y=.8, hold_s=2, drift=.1, back_s=.5)
    assert desk.pose(2500)['scale_x'] == pytest.approx(1.3) and desk.pose(3500)['scale_x'] == pytest.approx(1.35)
    assert desk.pose(4500)['scale_x'] == pytest.approx(1.4) and done['visible'][0] == pytest.approx(.8*(1 - 1/1.4), abs=.001)
    assert [desk.pose(5000)[lane] for lane in LANES] == pytest.approx([.5, .5, 1., 1.])
    assert (desk.rows()[0]['start_ms'], desk.rows()[0]['end_ms']) == (2000, 5000)
    assert '接不上' in desk.refused('camera_move', start_s=1, end_s=1.5, zoom=1.5)   # it would drift into the next move
    desk('camera_move', start_s=1, end_s=1.2, zoom=1.5, hold_s=.3, back_s=.3)
    assert 'hold_s' in desk.refused('camera_move', start_s=7, end_s=8, zoom=1.2, drift=.1)
    assert '不会动' in desk.refused('camera_move', start_s=7, end_s=8, zoom=1)


def test_moving_without_zooming_says_where_to(desk):
    desk('camera_move', start_s=1, end_s=2, zoom=1.5)
    desk('camera_move', start_s=3, end_s=4, zoom=1.5, x=.9, y=.9)
    assert desk.rows()[1]['what'] == '移到画面右下'


def test_a_persons_keyframes_stay_unless_asked(desk):
    main = desk.main.clips[0].id
    theirs = {'scale_x': [[5000, 1., 'linear'], [5500, 1.8, 'linear'], [6000, 1., 'linear']],
              'scale_y': [[5000, 1., 'linear'], [5500, 1.8, 'linear'], [6000, 1., 'linear']]}
    desk.by_hand(lambda working: working.video_tracks[0].clips[0].effects.update({MOTION: copy.deepcopy(theirs)}))
    said = desk.refused('camera_move', start_s=5.2, end_s=5.8, zoom=1.2)
    assert '5.5 秒' in said and '1.8' in said and 'asked' in said
    desk('camera_move', start_s=1, end_s=1.5, zoom=1.3, back_s=.5)                   # elsewhere on the same clip
    assert [key for key in desk.clip(main).effects[MOTION]['scale_x'] if key[0] >= 5000] == theirs['scale_x']
    assert '5.5 秒' in desk.refused('camera_move', start_s=5.2, end_s=6.2, zoom=1.2)  # still theirs after that
    desk('camera_move', start_s=1, end_s=1.8, zoom=1.4, back_s=.2)                   # its own it may redo
    assert desk.pose(1800)['scale_x'] == pytest.approx(1.4)
    desk('camera_move', start_s=5, end_s=6, zoom=1.2, asked=True)
    assert desk.pose(5500)['scale_x'] < 1.21 and desk.pose(7000)['scale_x'] == pytest.approx(1.2)


def test_a_size_a_person_keyed_all_along_is_the_normal_one(desk):
    held = {lane: [[0, 1.2, 'linear'], [10_000, 1.2, 'linear']] for lane in ('scale_x', 'scale_y')}
    desk.by_hand(lambda working: working.video_tracks[0].clips[0].effects.update({MOTION: copy.deepcopy(held)}))
    desk('camera_move', start_s=2, end_s=3, zoom=1.5, back_s=.5)
    assert desk.pose(3000)['scale_x'] == pytest.approx(1.8) and desk.pose(3500)['scale_x'] == pytest.approx(1.2)
    assert desk.main.clips[0].effects[MOTION]['scale_x'][0] == held['scale_x'][0]


def test_what_the_camera_cannot_move_is_said(desk, tmp_path):
    clip_id = still(desk, tmp_path/'big.png', SIZE, scale_x=3., scale_y=3.)
    assert '0.01–20' in desk.refused('camera_move', start_s=.5, end_s=1, zoom=9, clip_id=clip_id)
    desk.by_hand(lambda working: working.video_tracks[-1].clips[0].effects.update({layer3d.KEY: {'enabled': True}}))
    assert '3D' in desk.refused('camera_move', start_s=.5, end_s=1, zoom=1.2, clip_id=clip_id)
    assert '0–3 秒' in desk.refused('camera_move', start_s=4, end_s=5, zoom=1.2, clip_id=still(desk, tmp_path/'b.png', SIZE))
    assert '没有画面' in desk.refused('camera_move', start_s=SECONDS + 1, end_s=SECONDS + 2, zoom=1.2)


def test_a_move_a_person_took_out_does_not_come_back(desk):
    desk('camera_move', start_s=2, end_s=2.5, zoom=1.3)
    desk.by_hand(lambda working: working.video_tracks[0].clips[0].effects.pop(MOTION))       # 清除关键帧
    assert 'asked' in desk.refused('camera_move', start_s=2, end_s=2.5, zoom=1.3)
    desk('camera_move', start_s=2, end_s=2.5, zoom=1.3, asked=True)


def scale(desk):
    return [key[:2] for key in desk.main.clips[0].effects['video_keyframes']['scale_x']]


def test_a_move_made_again_keeps_its_start_when_a_later_one_goes(desk):
    first = desk('camera_move', start_s=8, end_s=9.3, zoom=1.2)
    assert desk('withdraw_edits', ids=[first['edit_id']])['withdrawn'] == [first['edit_id']]
    desk('camera_move', start_s=8, end_s=9.3, zoom=1.5)
    before = scale(desk)
    last = desk('camera_move', start_s=7, end_s=7.5, zoom=1.3, back_s=2.5)
    assert desk('withdraw_edits', ids=[last['edit_id']])['withdrawn'] == [last['edit_id']]
    assert scale(desk) == before == [[8000, 1.], [9300, 1.5]] and desk.pose(4000)['scale_x'] == 1.
    assert [row['hand'] for row in desk.rows()] == ['', '', '']


def test_a_move_that_ends_inside_an_older_one_is_not_a_persons(desk):
    desk('camera_move', start_s=5, end_s=6.5, zoom=1.2, back_s=2)
    before = scale(desk)
    second = desk('camera_move', start_s=3, end_s=4, zoom=1.4, back_s=3)
    assert [row['hand'] for row in desk.rows()] == ['', '']
    assert desk('withdraw_edits', ids=[second['edit_id']])['withdrawn'] == [second['edit_id']] and scale(desk) == before
    third = desk('camera_move', start_s=3, end_s=4, zoom=1.4, back_s=3)

    def higher(working):                                                # what comes next is a person's now: it stays theirs
        clip = working.video_tracks[0].clips[0]
        for lane in ('scale_x', 'scale_y'):
            clip.effects['video_keyframes'][lane][-1][1] = 1.1
    desk.by_hand(higher)
    assert [row['hand'] for row in desk.rows() if row['id'] == third['edit_id']] == ['运镜']


def test_a_move_under_an_effect_on_one_place_says_that_it_stays(desk):
    """A name covered with a mosaic slides out from under it when the camera goes in."""
    desk('add_effect', effect='mosaic', start_s=2, end_s=8, region=dict(x=.3, y=.3, w=.2, h=.2, shape='rect', feather=0))
    desk('add_effect', effect='saturation', start_s=2, end_s=8)                      # on all of the frame: it cannot slip
    assert 'note' not in desk('camera_move', start_s=1, end_s=1.4, zoom=1.2, back_s=.4)
    done = desk('camera_move', start_s=3, end_s=3.4, zoom=1.5, x=.8, y=.8)
    assert '3–8 秒' in done['note'] and '像素马赛克' in done['note'] and '饱和' not in done['note'] and '重放' in done['note']
    done = desk('camera_move', start_s=4, end_s=4.4, zoom=1.7, back_s=.6)
    assert '4–5 秒' in done['note']                                     # until the picture is back where it was
    desk.by_hand(lambda working: setattr(next(clip for track in working.video_tracks[1:] for clip in track.clips
                                              if (clip.effects or {}).get('object_masks')), 'enabled', False))
    assert 'note' not in desk('camera_move', start_s=6, end_s=6.4, zoom=1.2)


def test_the_camera_moves_the_picture_people_see(desk, tmp_path):
    """Pictures laid over the recording: one that covers it is what moves; a sticker, a frame with a hole, a small
    picture and a title are not."""
    from PIL import Image
    main = desk.main.clips[0].id
    over = still(desk, tmp_path/'replay.png', SIZE, start_ms=4000)
    still(desk, tmp_path/'sticker.png', (60, 60), start_ms=0, length_ms=5000, scale_x=.3, scale_y=.3)
    still(desk, tmp_path/'corner.png', SIZE, start_ms=0, length_ms=5000, scale_x=.5, scale_y=.5, position_x=.7)
    still(desk, tmp_path/'frame.png', SIZE, start_ms=0, length_ms=5000)
    hole = np.dstack([pattern(3, SIZE), np.full(SIZE[::-1], 255, np.uint8)])
    hole[20:-20, 20:-20, 3] = 0
    Image.fromarray(hole).save(tmp_path/'frame.png')
    desk('add_effect', effect='mono', start_s=1, end_s=3)
    done = desk('camera_move', start_s=1, end_s=2, zoom=1.3)
    assert (done['clip_id'], done['track']) == (main, desk.main.name)
    before = desk.picture(4900)
    done = desk('camera_move', start_s=4.2, end_s=4.8, zoom=1.5)
    assert (done['clip_id'], done['track']) == (over, '贴图') and np.abs(desk.picture(4900) - before).mean() > 2.
    desk.by_hand(lambda working: working.video_tracks[1].clips[0].effects.update(blendMode='screen'))
    assert desk('camera_move', start_s=5.2, end_s=5.8, zoom=1.4)['clip_id'] == main  # the recording shows through it
    desk.stack.undo(), desk.stack.undo()
    desk.by_hand(lambda working: setattr(working.video_tracks[1].clips[0], 'enabled', False))
    assert desk('camera_move', start_s=5.2, end_s=5.8, zoom=1.4)['clip_id'] == main
    desk.stack.undo(), desk.stack.undo()
    assert desk('camera_move', start_s=5.2, end_s=5.8, zoom=1.6)['clip_id'] == over
    done = desk('camera_move', start_s=3.5, end_s=5, zoom=1.4)                       # the other one comes in on the way
    assert done['clip_id'] == main and '「贴图」' in done['note']
    assert desk('camera_move', start_s=7.5, end_s=8, zoom=1.2)['clip_id'] == main


def test_a_recording_that_is_only_sound_is_not_moved(desk, tmp_path):
    """A voice-over project: the first track holds the voice, the pictures are above it."""
    desk.by_hand(lambda working: working.media_pool[0].video_metadata.update(has_video=False))
    wide = still(desk, tmp_path/'wide.png', (320, 150), start_ms=1000)
    done = desk('camera_move', start_s=1.5, end_s=2, zoom=1.3)
    assert (done['clip_id'], done['track']) == (wide, '贴图')
    assert '没有画面' in desk.refused('camera_move', start_s=6, end_s=7, zoom=1.3)
    still(desk, tmp_path/'dot.png', (60, 60), start_ms=6000, scale_x=.2, scale_y=.2)
    said = desk.refused('camera_move', start_s=6, end_s=7, zoom=1.3)
    assert '没有画面' in said and 'dot.png' in said and 'clip_id' in said
    assert '只有声音' in desk.refused('camera_move', start_s=6, end_s=7, zoom=1.3, clip_id=desk.main.clips[0].id)


# ---------------------------------------------------------------- effects

def test_an_effect_stays_inside_the_film(desk):
    """Past its end it would make the film longer, with nothing but black in it."""
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    said = desk.refused('add_effect', effect='mono', start_s=SECONDS + 1, end_s=SECONDS + 1.3)
    assert '0–12 秒' in said and '提前' in said
    assert '0–12 秒' in desk.refused('add_effect', effect='mono', start_s=SECONDS, end_s=SECONDS + 1)
    done = desk('add_effect', effect='impact_shake', start_s=11.5, end_s=14)
    assert done['end_s'] == 12 and '12 秒' in done['note'] and desk.rows()[0]['what'] == '震动 0.5 秒'
    assert timeline_duration_ms(desk.project) == SECONDS*1000


def test_an_effect_where_there_is_no_picture_says_so(desk):
    def gap(working):
        clip = working.video_tracks[0].clips[0]
        clip.source_in_ms = clip.timeline_in_ms = 5000
    desk.by_hand(gap)
    assert '没有画面' in desk('add_effect', effect='impact_shake', start_s=2, end_s=3)['note']
    assert 'note' not in desk('add_effect', effect='impact_shake', start_s=4.5, end_s=5.5)


def test_the_same_effect_is_not_piled_up(desk, tmp_path):
    first = desk('add_effect', effect='impact_shake', start_s=3, end_s=3.3)
    said = desk.refused('add_effect', effect='impact_shake', start_s=3, end_s=3.3)
    assert first['edit_id'] in said and '3–3.3 秒' in said and 'withdraw_edits' in said and 'asked' in said
    assert first['edit_id'] in desk.refused('add_effect', effect='impact_shake', start_s=3.5, end_s=3.8)
    desk('add_effect', effect='impact_shake', start_s=3.7, end_s=3.9)                # another hit
    desk('add_effect', effect='mono', start_s=3, end_s=3.3)                          # another effect
    desk('add_effect', effect='impact_shake', start_s=3, end_s=3.3, asked=True)
    said = desk.refused('run_edit_plan', steps=[
        {'tool': 'add_effect', 'args': dict(effect='vignette', start_s=8, end_s=9)},
        {'tool': 'add_effect', 'args': dict(effect='vignette', start_s=8.5, end_s=9)}])
    assert '第 2 步' in said and '第 1 步' in said.split('：', 1)[1]


def test_an_effect_a_person_put_there_is_named_as_theirs(desk, tmp_path):
    def blur(clip):
        return clip.effects.update(fxStack=[dict(id='gaussian_blur', params={}, keyframes={}, instance='mine')])
    sticker = still(desk, tmp_path/'dot.png', (60, 60), start_ms=6000, scale_x=.2, scale_y=.2)
    desk.by_hand(lambda working: blur(working.video_tracks[-1].clips[0]))
    desk('add_effect', effect='gaussian_blur', start_s=7, end_s=8)                   # only the sticker is blurred there
    said = desk.refused('add_effect', effect='gaussian_blur', start_s=6.5, end_s=6.8, clip_id=sticker)
    assert '用户' in said and '6–9 秒' in said and 'withdraw_edits' not in said
    desk.by_hand(lambda working: blur(working.video_tracks[0].clips[0]))
    assert '用户' in desk.refused('add_effect', effect='gaussian_blur', start_s=2, end_s=3)
    moved = desk('add_effect', effect='impact_shake', start_s=1, end_s=1.3)

    def later(working):
        clip = next(c for t in working.video_tracks for c in t.clips if c.id == moved['clip_id'])
        clip.timeline_in_ms, clip.timeline_out_ms = 1500, 1800
    desk.by_hand(later)
    said = desk.refused('add_effect', effect='impact_shake', start_s=1, end_s=1.3)
    assert moved['edit_id'] in said and '1.5–1.8 秒' in said and '用户后来改过：时间' in said and 'withdraw_edits' not in said


def test_an_effect_lasts_only_its_time(desk):
    inside, outside = desk.picture(9720), desk.picture(10_000)
    done = desk('add_effect', effect='impact_shake', start_s=9.6, end_s=9.9, params={'amount': .9}, why='挨打')
    layer = desk.clip(done['clip_id'])
    assert (layer.timeline_in_ms, layer.timeline_out_ms) == (9600, 9900)
    assert np.array_equal(desk.picture(10_000), outside) and np.abs(desk.picture(9720) - inside).mean() > 1.
    assert (desk.rows()[0]['what'], desk.rows()[0]['why']) == ('震动 0.3 秒', '挨打')
    entry, = layer.effects['fxStack']                      # what the effects panel writes and opens
    assert layer.effects['fxLayer'] == 'adjustment' and set(entry) == {'id', 'params', 'keyframes', 'instance'}
    assert entry['params'] == {'mix': 1., 'amount': .9, 'speed': 1.}
    desk.stack.undo()
    assert len(desk.project.video_tracks) == 1 and np.array_equal(desk.picture(9720), inside)


def test_effects_share_a_track_and_stay_above_the_pictures(desk, tmp_path):
    first = desk('add_effect', effect='震动', start_s=1, end_s=1.3)                  # its Chinese name will do
    second = desk('add_effect', effect='vignette', start_s=4, end_s=6)
    assert first['track_id'] == second['track_id']
    third = desk('add_effect', effect='mono', start_s=5, end_s=7)                    # there is one at that time: above it
    tracks = {track.id: track for track in desk.project.video_tracks}
    assert tracks[third['track_id']].z_index > tracks[second['track_id']].z_index
    still(desk, tmp_path/'over.png', SIZE, start_ms=8000)
    fourth = desk('add_effect', effect='mono', start_s=8, end_s=9, params={'amount': 1})
    assert np.ptp(desk.picture(8500), axis=-1).max() <= 2                            # the picture on top is grey as well
    assert max(desk.project.video_tracks, key=lambda track: track.z_index).id == fourth['track_id']


def test_titles_that_come_later_go_under_the_effects(desk, tmp_path):
    """One track of effects serves the whole film, whichever was made first; a person's track stays where it is."""
    from twobyteasr.timeline import cut_compile

    def laid(titles):
        sheet = {'format': '2byteasr-cut/1', 'fps': 30, 'size': list(SIZE), 'media': {'v': desk.project.media.path},
                 'shots': [{'id': 's1', 'at': 'cue:0', 'picture': [], 'layers': [
                     *({'id': f't{at}', 'kind': 'title', 'text': '字', 'at': at, 'dur': 4} for at in titles),
                     {'id': 'i', 'kind': 'image', 'media': 'v', 'at': 1, 'dur': 4, 'scale': .3}]}]}
        cut_compile.apply_on_stack(desk.project, sheet, desk.folder/'film.2byteproj', desk.stack)
        return [track.name for track in sorted(desk.project.video_tracks, key=lambda track: track.z_index)][1:]
    still(desk, tmp_path/'mine.png', (60, 60), scale_x=.2, scale_y=.2)
    first = desk('add_effect', effect='impact_shake', start_s=2, end_s=2.3)
    assert laid([1]) == ['贴图', '图片', '字卡', 'AI 效果']
    assert laid([1, 2]) == ['贴图', '图片', '字卡', '字卡 2', 'AI 效果']               # two at a time
    for start in (4, 8):
        assert desk('add_effect', effect='impact_shake', start_s=start, end_s=start + .3)['track_id'] == first['track_id']
    assert laid([1, 2])[-1] == 'AI 效果' and len(desk.project.video_tracks) == 6


def test_a_title_is_not_put_under_a_persons_picture_above_the_effects(desk, tmp_path):
    from twobyteasr.timeline import cut_compile
    desk('add_effect', effect='impact_shake', start_s=2, end_s=2.3)
    still(desk, tmp_path/'mine.png', SIZE)
    sheet = {'format': '2byteasr-cut/1', 'fps': 30, 'size': list(SIZE), 'media': {'v': desk.project.media.path}, 'shots': [
        {'id': 's1', 'at': 'cue:0', 'picture': [], 'layers': [{'id': 't', 'kind': 'title', 'text': '字', 'at': 1, 'dur': 4}]}]}
    cut_compile.apply_on_stack(desk.project, sheet, desk.folder/'film.2byteproj', desk.stack)
    assert [track.name for track in desk.project.video_tracks][1:] == ['AI 效果', '贴图', '字卡']


def test_fades_are_in_the_clips_own_time(desk):
    desk.cut((3, 5))                                                                 # the second shot starts at 5 s of the film
    shot = desk.main.clips[1]
    assert (shot.timeline_in_ms, shot.source_in_ms) == (3000, 5000)
    desk('add_effect', effect='gaussian_blur', start_s=4, end_s=6, fade_in_s=.3, fade_out_s=.5, params={'mix': .8},
         clip_id=shot.id)

    def mix(at_ms):
        stack = sampled_effects(desk.clip(shot.id).effects, 5000 + at_ms - 3000)['fxStack']
        return stack[0]['params']['mix'] if stack else None
    assert [mix(at) for at in (3990, 6000)] == [None, None]                          # only in its time
    assert [mix(at) for at in (4000, 4150, 4300, 5500, 5750)] == pytest.approx([0., .4, .8, .8, .4])
    assert mix(5999) == pytest.approx(0., abs=.01)
    assert desk.rows()[0]['what'] == '高斯模糊 2 秒'


def test_a_person_can_change_an_effect_that_fades(desk):
    """The effects panel's slider and key button, by the function both call: the picture follows, the fade keeps its times."""
    from twobyteasr.studio import effects_library_ui as library
    plain = desk.picture(5000)
    done = desk('add_effect', effect='mono', start_s=4, end_s=6, fade_in_s=.5, fade_out_s=.5, params={'amount': 1, 'mix': .8})
    page = SimpleNamespace(project=desk.project, undo_stack=desk.stack, timeline=SimpleNamespace(playhead_ms=5000, update=lambda: None),
                           save_state=SimpleNamespace(setText=print), _sync_multitrack_preview_at=lambda _ms: None)
    target = library.Target(done['track_id'], done['clip_id'])
    identity = library.entries(desk.project, target)[0]['instance']

    def mix(*moments):
        layer = desk.clip(done['clip_id'])
        return [sampled_effects(layer.effects, layer.source_in_ms + at - 4000)['fxStack'][0]['params']['mix'] for at in moments]
    fade, strong, count = (4000, 4250, 4500, 5500, 5750), desk.picture(5000), desk.stack.count()
    assert library.edit_entry(page, target, identity, 'mix', .4)
    assert mix(*fade) == pytest.approx([0, .2, .4, .4, .2]) and desk.stack.count() == count + 1
    weak = desk.picture(5000)
    assert np.abs(weak - strong).mean() > 2. and np.abs(weak - plain).mean() > 2.
    library.edit_entry(page, target, identity, 'mix', 0)
    assert np.array_equal(desk.picture(5000), plain)
    library.edit_entry(page, target, identity, 'mix', .6)                            # up from nothing: still a fade
    assert mix(*fade) == pytest.approx([0, .3, .6, .6, .3], abs=.001)
    library.edit_entry(page, target, identity, 'mix', .1, at=.5)                     # a key at the playhead
    assert mix(4500, 5000, 5500) == pytest.approx([.6, .1, .6]) and np.abs(desk.picture(5000) - weak).mean() > 2.
    library.edit_entry(page, target, identity, 'mix', None, at=.5)
    assert mix(*fade, 5000) == pytest.approx([0, .3, .6, .6, .3, .6], abs=.001)
    assert '效果' in desk.rows()[0]['hand']


def test_a_clip_played_faster_keeps_the_effects_time(desk):
    def faster(working):
        clip = working.video_tracks[0].clips[0]
        clip.playback_rate, clip.timeline_out_ms = 2., 6000
    lane = {}

    def replay(working):
        track = create_video_track(working, '快放')
        clip = add_video_clip(working, track.id, working.media_pool[0].asset_id, timeline_in_ms=1000, source_in_ms=2000,
                              source_out_ms=8000, audio_enabled=False)
        clip.playback_rate, clip.timeline_out_ms, lane['id'] = 2., 4000, clip.id
    desk.by_hand(replay)
    desk('add_effect', effect='gaussian_blur', start_s=2, end_s=3, fade_in_s=.5, clip_id=lane['id'])
    entry, = desk.clip(lane['id']).effects['fxStack']
    assert (entry['start_ms'], entry['end_ms'], entry['source_keys']['mix']) == (
        4000, 6000, [[4000, 0., 'linear'], [5000, 1., 'linear']])
    desk('camera_move', start_s=2, end_s=3, zoom=1.5, clip_id=lane['id'])
    assert [key[0] for key in desk.clip(lane['id']).effects[MOTION]['scale_x']] == [4000, 6000]
    said = desk.refused('add_effect', effect='mono', start_s=3.5, end_s=4.5, clip_id=lane['id'])
    assert '1–4 秒' in said


def test_a_moving_effect_on_a_long_clip_says_that_it_hardly_moves(desk):
    done = desk('add_effect', effect='impact_shake', start_s=1, end_s=1.3, clip_id=desk.main.clips[0].id)
    assert 'clip_id' in done['note']
    assert 'note' not in desk('add_effect', effect='mono', start_s=3, end_s=3.3, clip_id=desk.main.clips[0].id)


def test_what_a_person_took_back_is_not_added_again(desk):
    done = desk('add_effect', effect='impact_shake', start_s=9.6, end_s=9.9)
    desk.stack.push(withdraw_command(desk.project, [done['edit_id']])[0])
    assert '震动 0.3 秒' in desk.refused('add_effect', effect='impact_shake', start_s=9.7, end_s=10)
    desk('add_effect', effect='impact_shake', start_s=9.7, end_s=10, asked=True)
    moved = desk('camera_move', start_s=2, end_s=2.5, zoom=1.3)
    desk.stack.push(withdraw_command(desk.project, [moved['edit_id']])[0])
    assert '撤掉过' in desk.refused('camera_move', start_s=2, end_s=2.5, zoom=1.4)


# ---------------------------------------------------------------- transitions

def test_a_transition_goes_on_the_nearest_cut(desk):
    desk.cut((3, 4), (7, 8))                                                         # cuts at 3 s and 6 s
    before = desk.picture(3050)
    done = desk('add_transition', at_s=3.2, look='impact_push', params={'angle': 90}, why='换地方')
    record, = desk.project.studio_state[TRANSITIONS]
    assert (record['start_ms'], record['end_ms'], done['at_s'], done['duration_s']) == (2750, 3250, 3., .5)
    assert record['look'] == {'id': 'impact_push', 'params': {'amount': .72, 'angle': 90.}, 'keyframes': {}}
    row, = desk.rows()
    assert (row['what'], row['start_ms'], row['end_ms']) == ('转场：推镜 0.5 秒', 2750, 3250)
    assert np.abs(desk.picture(3050) - before).mean() > 1.
    desk('add_transition', at_s=3, look='impact_whip', duration_s=.4)                # its own it may change
    assert [item['look']['id'] for item in desk.project.studio_state[TRANSITIONS]] == ['impact_whip']


def test_a_transition_goes_where_the_picture_people_see_changes(desk, tmp_path):
    desk.cut((3, 4), (7, 8))                                                         # cuts at 3 s and 6 s
    still(desk, tmp_path/'one.png', SIZE, start_ms=2500, length_ms=1000)
    assert '贴图' in desk.refused('add_transition', at_s=3, look='impact_push')       # nobody would see it

    def second(working):
        add_video_clip(working, working.video_tracks[-1].id, working.media_pool[0].asset_id, timeline_in_ms=3500,
                       source_in_ms=9000, source_out_ms=10_000, audio_enabled=False)
    desk.by_hand(second)
    before = desk.picture(3500)
    done = desk('add_transition', at_s=3.1, look='impact_push')
    assert (done['at_s'], done['track']) == (3.5, '贴图') and np.abs(desk.picture(3500) - before).mean() > 1.
    done = desk('add_transition', at_s=6, look='impact_push')
    assert (done['track_id'], done['track']) == (desk.main.id, desk.main.name)
    assert desk('add_transition', at_s=3, look='impact_push', track_id=desk.main.id)['at_s'] == 3.


def test_a_persons_transition_is_not_replaced(desk):
    desk.cut((5, 7))
    left, right = [clip.id for clip in desk.main.clips]

    def theirs(working):
        record = set_transition(working, 'video', working.video_tracks[0].id, left, right, duration_ms=800)
        record['look'] = dict(id='impact_flash', params={'amount': .5, 'softness': .1}, keyframes={})
    desk.by_hand(theirs)
    said = desk.refused('add_transition', at_s=5, look='impact_push')
    assert '闪光' in said and '0.8 秒' in said and 'asked' in said
    done = desk('add_transition', at_s=5, look='impact_push', asked=True)
    record, = desk.project.studio_state[TRANSITIONS]
    assert record['look']['id'] == 'impact_push' and record['duration_ms'] == 500
    desk.stack.push(withdraw_command(desk.project, [done['edit_id']])[0])
    assert desk.project.studio_state[TRANSITIONS][0]['look']['id'] == 'impact_flash'


def test_a_transition_a_person_changed_counts_as_theirs(desk):
    desk.cut((5, 7))
    desk('add_transition', at_s=5, look='impact_push')
    desk.by_hand(lambda working: working.studio_state[TRANSITIONS][0].update(duration_ms=300, start_ms=4850, end_ms=5150))
    assert '0.3 秒' in desk.refused('add_transition', at_s=5, look='impact_whip')


def test_a_razor_cut_gets_no_transition(desk):
    desk.razor(3000)
    said = desk.refused('add_transition', at_s=3, look='impact_push')
    assert '同一段' in said
    desk.cut((3.3, 4))                                                               # a real cut a little later
    done = desk('add_transition', at_s=3, look='impact_push')
    assert done['at_s'] == 3.3


def test_a_film_that_was_cut_before_it_came_here_gets_its_transition(desk, tmp_path):
    """Other rushes, one file: the picture changes at 6 s without any cut on the timeline."""
    other = write_movie(tmp_path/'two.mkv', SECONDS*FPS, lambda index: pattern(index, SIZE) if index < 6*FPS else 255 - pattern(index, SIZE)[::-1])
    desk.by_hand(lambda working: setattr(working.media_pool[0], 'canonical_source', str(other)))
    clip = desk.main.clips[0].id
    said = desk.refused('add_transition', at_s=6.2, look='impact_push')
    assert '6 秒换了画面' in said and f'clip_id={clip}' in said and 'at_s=6.000' in said
    desk('split_clip', clip_id=clip, at_s=6)
    assert desk('add_transition', at_s=6.2, look='impact_push')['at_s'] == 6
    desk('split_clip', clip_id=clip, at_s=3)
    assert '同一段' in desk.refused('add_transition', at_s=3, look='impact_push')


def test_a_flash_is_no_other_scene(tmp_path):
    from twobyteasr.media.shot_detection import change_near
    film = write_movie(tmp_path/'flash.mkv', 3*FPS, lambda index: np.full_like(pattern(0, SIZE), 255) if index == FPS else pattern(index, SIZE))
    assert change_near(film, 1.) is None and change_near(tmp_path/'none.mkv', 1.) is None


# ---------------------------------------------------------------- mistakes, lists, plans

def test_wrong_names_list_the_right_ones(desk):
    desk.cut((3, 4), (7, 8))
    said = desk.refused('add_effect', effect='screen_shake', start_s=1, end_s=2)
    assert 'impact_shake' in said and '震动' in said
    said = desk.refused('add_effect', effect='gaussian_blurr', start_s=1, end_s=2)
    assert 'gaussian_blur' in said and 'box_blur' not in said
    assert 'add_transition(look=dip_black)' in desk.refused('add_effect', effect='黑场', start_s=1, end_s=2)
    assert 'apply_looks_preset(preset_id=noir)' in desk.refused('add_effect', effect='noir', start_s=1, end_s=2)
    assert '没有下雨' in desk.refused('add_effect', effect='下雨', start_s=1, end_s=2)
    said = desk.refused('add_effect', effect='impact_shake', start_s=1, end_s=2, params={'power': 1})
    assert 'power' in said and 'amount' in said and '0–1' in said and 'speed' in said and '0.1–4' in said
    said = desk.refused('add_effect', effect='impact_shake', start_s=1, end_s=2, params={'speed': 9})
    assert 'speed' in said and '0.1–4' in said
    assert '#RRGGBB' in desk.refused('add_effect', effect='glow_pro', start_s=1, end_s=2, params={'color': 'gold'})
    said = desk.refused('camera_move', start_s=1, end_s=2, zoom=1.2, ease='bouncy')
    assert 'expo-out' in said and 'linear' in said and 'hold' in said
    assert '-2–3' in desk.refused('camera_move', start_s=1, end_s=2, zoom=1.2, ease=[.2, 5, .3, 1])
    said = desk.refused('add_transition', at_s=4.4, look='impact_push')
    assert '3 秒' in said and '6 秒' in said
    said = desk.refused('add_transition', at_s=3, look='whippy')
    assert 'impact_whip' in said and '甩镜' in said
    assert 'end_s' in desk.refused('add_effect', effect='mono', start_s=2, end_s=2)
    assert '没有参数 power' in desk.refused('run_edit_plan', steps=[
        {'tool': 'camera_move', 'args': dict(start_s=1, end_s=2, zoom=1.2, power=1)}])


def test_a_name_in_other_characters_is_the_same_name(desk):
    desk.cut((3, 4), (7, 8))
    assert desk('add_effect', effect='震動', start_s=1, end_s=2)['effect'] == 'impact_shake'
    assert desk('add_transition', at_s=3, look='甩鏡')['look'] == 'impact_whip'


def test_a_curve_of_ones_own(desk):
    desk('camera_move', start_s=1, end_s=2, zoom=1.2, ease=[.2, .8, .3, 1])
    assert desk.main.clips[0].effects[MOTION]['scale_x'][0][2] == 'bezier:0.2,0.8,0.3,1'


def test_every_step_of_a_plan_is_one_row(desk):
    desk.cut((5, 7))
    count = desk.stack.count()
    done = desk('run_edit_plan', label='高光一刻', steps=[
        {'tool': 'camera_move', 'args': dict(start_s=2, end_s=2.5, zoom=1.3, why='看清血条')},
        {'tool': 'add_effect', 'args': dict(effect='impact_shake', start_s=2.5, end_s=2.8, why='打中了')},
        {'tool': 'add_transition', 'args': dict(at_s=5, look='impact_flash', why='换场')}])
    assert desk.stack.count() == count + 1 and desk.stack.undoText() == '高光一刻'
    assert [(row['what'], row['why']) for row in desk.rows()] == [
        ('推近到 1.3 倍', '看清血条'), ('震动 0.3 秒', '打中了'), ('转场：闪光 0.5 秒', '换场')]
    assert [step['edit_id'] for step in done['steps']] == [row['id'] for row in desk.rows()]
    desk('run_edit_plan', steps=[{'tool': 'add_transition', 'args': dict(at_s=5, look=look)}
                                 for look in ('impact_push', 'impact_whip')])        # its own of a moment ago it may change
    assert len(desk.project.studio_state[TRANSITIONS]) == 1
    desk.stack.undo()
    desk.stack.undo()
    assert desk.rows() == [] and len(desk.project.video_tracks) == 1


def test_the_list_is_short_until_asked(desk):
    listed = desk('list_effects')
    assert listed['effects']['影像动效']['impact_shake'] == '震动' and listed['transitions']['运镜转场']['impact_push'] == '推镜'
    assert {'expo-out', 'linear', 'hold'} <= set(listed['easings'])
    assert set(desk('list_effects', kind='transition')) == {'uses', 'transitions', 'more'}
    found = desk('list_effects', kind='effect', query='震动')['found']
    assert found[0]['id'] == 'impact_shake' and found[0]['uses'][0] == '冲击'
    assert {'key': 'speed', 'name': '节奏', 'type': 'number', 'low': .1, 'high': 4., 'default': 1.} in found[0]['params']
    assert desk('list_effects', query='expo-out')['found'][0]['kind'] == 'easing'
    assert desk('list_effects', kind='effect', query='screen_shake')['found'][0]['id'] == 'impact_shake'
    assert 'transition' in desk.refused('list_effects', kind='sound')
    desk.bridge.settings['allow_edits'] = False
    assert desk('list_effects')['effects']                                           # reading needs no edit permission
    with pytest.raises(BridgeError) as refused:
        desk('add_effect', effect='mono', start_s=1, end_s=2)
    assert refused.value.code == 'not_permitted'


def test_the_tools_are_declared():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production import OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    names = {'camera_move', 'add_effect', 'add_transition', 'list_effects'}
    assert names <= set(tools) and names <= OPERATIONS
    assert [name for name in names if tools[name].annotations.read_only_hint] == ['list_effects']
    for name in names - {'list_effects'}:
        assert {'project_id', 'revision', 'why', 'asked'} <= set(tools[name].input_schema['properties'])


def test_the_window_shows_what_the_tools_did(tmp_path, monkeypatch):
    """On a real Studio page: the new track appears, the effects panel opens the effect, undo takes all of it back."""
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    from twobyteasr.studio import effects_library_ui as library
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    with studio(tmp_path, monkeypatch) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()
        done = bridge._production_call('run_edit_plan', dict(project_id=page.project.project_id, revision=bridge.revision, steps=[
            {'tool': 'camera_move', 'args': dict(start_s=.1, end_s=.4, zoom=1.3)},
            {'tool': 'add_effect', 'args': dict(effect='gaussian_blur', start_s=.5, end_s=.9, fade_in_s=.2)}]))
        layer = done['steps'][1]
        target = library.Target(layer['track_id'], layer['clip_id'])
        entry, = library.entries(page.project, target)
        library.edit_entry(page, target, entry['instance'], 'amount', .3)
        assert library.entries(page.project, target)[0]['params']['amount'] == .3
        assert '效果' in next(row for row in el.rows(page.project) if row['id'] == layer['edit_id'])['hand']
        page.undo_stack.undo(), page.undo_stack.undo()
        assert len(page.project.video_tracks) == 1 and MOTION not in page.project.video_tracks[0].clips[0].effects
        bridge._production.stop('test')


def test_the_layers_tell_which_effects_and_transitions_are_there(desk):
    """What the AI is told to look at before it adds a second one."""
    from twobyteasr.local_mcp.production_layers import inspect
    desk.cut((3, 4), (7, 8))
    desk('add_effect', effect='impact_shake', start_s=1, end_s=1.4, params={'amount': .4})
    desk('add_transition', at_s=3, look='impact_push', params={'angle': 90})
    seen = inspect(desk.project)
    found, = [layer['effects'] for track in seen['video_tracks'] for layer in track['clips'] if layer['effects']]
    assert (found[0]['effect'], found[0]['on']) == ('impact_shake', True) and found[0]['name']
    assert 'amount' in found[0]['params'] or 'amount' in found[0]['animated']
    there, = seen['transitions']
    assert (there['look'], there['start_s'], there['end_s'], there['params']['angle']) == ('impact_push', 2.75, 3.25, 90)
    import json
    json.dumps(seen)


def test_the_undo_history_is_neither_copied_nor_compared(desk):
    """It grows with every step; after some dozens of cuts in an hour each call, reading included, took seconds."""
    from twobyteasr.local_mcp.production import fingerprint
    from twobyteasr.projects.document_read import EDIT_JOURNAL_KEY

    class History(dict):
        def __deepcopy__(self, memo):
            raise AssertionError('the undo history was copied')
    history = desk.project.studio_state[EDIT_JOURNAL_KEY] = History(nodes=[1])
    before = fingerprint(desk.project)
    history['nodes'].append(2)
    assert fingerprint(desk.project) == before
    desk('camera_move', start_s=1, end_s=1.5, zoom=1.2)
    assert desk.project.studio_state[EDIT_JOURNAL_KEY] is history and fingerprint(desk.project) != before
