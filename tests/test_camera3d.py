"""Camera layers: stored values, which camera is in use, and what the composer draws through it."""
import math

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage

from twobyteasr.timeline import camera3d, layer3d, parenting

from .test_space_composer import HEIGHT, WIDTH, app, blank, composed, difference, engine, fresh, layer  # noqa: F401 (fixtures)

ASPECT = WIDTH/HEIGHT
STANDS = camera3d.distance(ASPECT)                  # where a 50 mm camera stands, in canvas heights
PIXELS = STANDS*HEIGHT


def red(size=(160, 90)):
    image = QImage(*size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(255, 0, 0))
    return image


def camera(lens=None, space=None, at=(0, 10000), **transform):
    """One camera as the painters carry it. ``lens``: changes to camera3d, ``space``: to its layer3d."""
    effects = camera3d.new_effects(ASPECT)
    effects[camera3d.KEY] = camera3d.cleaned(dict(effects[camera3d.KEY], **(lens or {})))
    effects[layer3d.KEY] = layer3d.cleaned(dict(effects[layer3d.KEY], **(space or {})))
    values = dict(dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1.), **transform)
    return camera3d.link(values, effects, at[0], at[1], 0)


def through(cameras, ms=0, **card):
    """A frame with one red 3D card half the canvas wide, seen through ``cameras``; its box (left, right, top, bottom)."""
    item = layer('card', red(), space=card.pop('space', {}), **dict(dict(scale_x=.5, scale_y=.5), **card))
    item = dict(item, transform=camera3d.seen_through(item['transform'], cameras, ms))
    target, report, _frame = composed([item])
    pixels = np.frombuffer(bytes(target.constBits()), np.uint8).reshape(HEIGHT, target.bytesPerLine())[:, :WIDTH*4]
    pixels = pixels.reshape(HEIGHT, WIDTH, 4)
    found = (pixels[..., 2] > 128) & (pixels[..., 1] < 80)
    columns, rows = found.any(axis=0).nonzero()[0], found.any(axis=1).nonzero()[0]
    box = (int(columns.min()), int(columns.max())+1, int(rows.min()), int(rows.max())+1) if len(columns) else None
    return target, report, box, found


# ---- stored values

def test_cleaning_keeps_a_camera_and_drops_what_is_not_one():
    assert camera3d.cleaned(None) is None and camera3d.cleaned(dict(enabled=False, focal_length=85)) is None
    plain = camera3d.cleaned(dict(enabled=True))
    assert plain == dict(enabled=True, mode='two_node', focal_length=50., film_width=36., point_of_interest=[.5, .5, 0.],
                         near=None, far=None, dof=dict(enabled=False, focus_distance=0., aperture=0., blur_level=0.))
    odd = camera3d.cleaned(dict(enabled=True, mode='fisheye', focal_length='nan', film_width=-3, point_of_interest=[1, 'x'],
                                near=-1, far=float('inf'), dof='yes',
                                keys=dict(focal_length=[[500, 85.], [0, 1e9, 'easeIn'], ['x', 3]], poi_x=[], other=[[0, 1]])))
    assert odd['mode'] == 'two_node' and odd['focal_length'] == 50. and odd['film_width'] == 1.
    assert odd['point_of_interest'] == [.5, .5, 0.] and odd['near'] is None and odd['far'] is None
    assert odd['keys'] == dict(focal_length=[[0., 2000., 'easeIn'], [500., 85., 'linear']])


def test_a_new_camera_is_a_control_layer_at_the_default_distance():
    from twobyteasr.playback import adjustment_transform
    effects = camera3d.new_effects(16/9)
    assert adjustment_transform.is_control(effects) and camera3d.enabled(effects) and layer3d.enabled(effects)
    assert effects[layer3d.KEY]['position_z'] == pytest.approx(-50/36*16/9)
    assert camera3d.new_effects(16/9, 85.)[layer3d.KEY]['position_z'] == pytest.approx(-85/36*16/9)


def test_the_lens_follows_its_keys():
    effects = {camera3d.KEY: dict(enabled=True, focal_length=24., point_of_interest=[.1, .2, .3],
                                  keys=dict(focal_length=[[0, 50., 'linear'], [1000, 100., 'linear']], poi_z=[[0, 0., 'linear'], [1000, 2., 'linear']]))}
    lens = camera3d.lens(effects, 500)
    assert lens['focal_length'] == pytest.approx(75.) and lens['point_of_interest'] == pytest.approx((.1, .2, 1.))
    assert camera3d.lens({}, 0)['focal_length'] == 50.


def test_a_project_file_keeps_its_cameras(tmp_path):
    from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack,
                                                     load_project, save_project)
    effects = camera3d.new_effects(16/9, 85.)
    effects[camera3d.KEY]['keys'] = dict(focal_length=[[0, 85., 'linear'], [900, 24., 'easeOut']])
    film = SubtitleProject(
        media=StudioMedia(path='D:/video/game.mp4', duration_ms=12000),
        cues=[StudioCue(id='cue-1', start_ms=100, end_ms=2200, text='one', speaker_id='S01')],
        media_pool=[MediaAsset(asset_id='a', canonical_source='D:/video/game.mp4', duration_ms=12000)],
        video_tracks=[VideoTrack(id='V1', name='V1', clips=[
            VideoClip(id='camera', asset_id='a', source_in_ms=0, source_out_ms=5000, timeline_in_ms=0, timeline_out_ms=5000, effects=effects),
            VideoClip(id='off', asset_id='a', source_in_ms=0, source_out_ms=5000, timeline_in_ms=5000, timeline_out_ms=9000,
                      effects={camera3d.KEY: dict(enabled=False, focal_length=24.)})])])
    loaded = {item.id: item.effects for item in load_project(save_project(film, tmp_path/'film')).video_tracks[0].clips}
    assert loaded['camera'][camera3d.KEY]['focal_length'] == 85.
    assert loaded['camera'][camera3d.KEY]['keys'] == dict(focal_length=[[0., 85., 'linear'], [900., 24., 'easeOut']])
    assert loaded['camera'][layer3d.KEY]['position_z'] == pytest.approx(-85/36*16/9)
    assert camera3d.KEY not in loaded['off']


# ---- which camera

def test_the_topmost_camera_covering_the_moment_is_in_use():
    close, far = camera(dict(focal_length=100.), at=(0, 1000)), camera(dict(focal_length=24.), at=(0, 5000))
    ride = camera3d.seen_through(dict(position_x=.5), [close, far], 0)
    assert camera3d.in_use(ride)[1]['focal_length'] == 100.
    assert camera3d.in_use(ride, 1000)[1]['focal_length'] == 24.            # the upper clip has ended
    assert camera3d.in_use(parenting.at(ride, 4999.))[1]['focal_length'] == 24.
    assert camera3d.in_use(parenting.later(ride, 5000)) is None             # none left: the default camera
    assert camera3d.in_use(dict(position_x=.5)) is None and camera3d.seen_through(ride, [], 0) is ride


def test_a_carried_camera_is_not_stored_with_the_layer():
    ride = camera3d.seen_through(dict(position_x=.4, space=dict(layer3d.FLAT)), [camera()], 0)
    assert parenting.own(ride) == dict(position_x=.4)
    flat = dict(position_x=.4)
    assert parenting.at(flat, 5) is flat and parenting.later(flat, 5) is flat


def test_an_export_graph_carries_its_cameras_inside_the_3d_clips():
    from twobyteasr.exports.video_export import export_tracks

    def clip(identity, effects, start=0, end=1000):
        return dict(id=identity, asset_id='a', source_in_ms=0, source_out_ms=end-start, timeline_in_ms=start, timeline_out_ms=end,
                    playback_rate=1., enabled=True, transform=dict(position_x=.5, position_y=.5), effects=effects)
    tracks = [dict(id='V1', z_index=1, enabled=True, clips=[clip('flat', {}), clip('deep', {layer3d.KEY: dict(enabled=True, position_z=.2)}, 1000, 2000)]),
              dict(id='V2', z_index=2, enabled=True, clips=[clip('low', camera3d.new_effects(ASPECT, 24.))]),
              dict(id='V3', z_index=3, enabled=True, clips=[clip('high', camera3d.new_effects(ASPECT, 85.), 500, 1500)]),
              dict(id='V4', z_index=4, enabled=False, clips=[clip('unused', camera3d.new_effects(ASPECT, 135.))])]
    alone = tracks[:1]
    assert camera3d.stamped_tracks(alone) is alone                          # no camera: nothing is touched
    kept = {item['id']: item for track in export_tracks(tracks, []) for item in track['clips']}
    assert sorted(kept) == ['deep', 'flat']                                 # cameras are control layers: they paint nothing
    assert layer3d.CAMERA not in kept['flat']['transform']
    seen = kept['deep']['transform']
    assert [link['effects'][camera3d.KEY]['focal_length'] for link in seen[layer3d.CAMERA][0]] == [85., 24.]
    assert camera3d.in_use(seen, 1200)[1]['focal_length'] == 85. and camera3d.in_use(seen, 1700) is None


# ---- through the lens

def test_a_new_camera_shows_what_the_default_camera_shows(engine):
    item = layer('card', red(), space=dict(position_z=.3, rotation_y=35.), scale_x=.5, scale_y=.5, rotation=10.)
    plain, without, _ = composed([item])
    seen, report, _ = composed([dict(item, transform=camera3d.seen_through(item['transform'], [camera()], 0))])
    assert report['engine'] and report['camera'] and not without['camera']
    assert difference(plain, seen)[0] <= 1


def test_a_longer_lens_from_the_same_place_enlarges_the_picture(engine):
    _, _, box, _ = through([camera()])
    assert box[1]-box[0] == pytest.approx(WIDTH/2, abs=2)
    _, report, long, _ = through([camera(dict(focal_length=100.))])
    assert report['camera'] and long[1]-long[0] == pytest.approx(WIDTH, abs=2)
    _, _, keyed, _ = through([camera(dict(keys=dict(focal_length=[[0, 50., 'linear'], [1000, 100., 'linear']])))], 500)
    assert keyed[1]-keyed[0] == pytest.approx(WIDTH*.75, abs=2)


def test_coming_closer_enlarges_and_the_point_of_interest_stays_in_the_middle(engine):
    _, _, near, _ = through([camera(space=dict(position_z=-STANDS/2))])
    assert near[1]-near[0] == pytest.approx(WIDTH, abs=2)
    # A two-node camera moved to the side still looks at the canvas centre, now from an angle.
    _, _, side, found = through([camera(position_x=1.2)])
    assert (side[0]+side[1])/2 == pytest.approx(WIDTH/2, abs=8)             # the nearer half is drawn larger
    heights = [int(found[:, x].sum()) for x in (side[0]+2, side[1]-3)]
    assert abs(heights[0]-heights[1]) >= 4, heights


def test_a_one_node_camera_looks_where_it_is_turned(engine):
    _, _, ahead, _ = through([camera(dict(mode='one_node'))])
    assert (ahead[0]+ahead[1])/2 == pytest.approx(WIDTH/2, abs=1)
    _, _, turned, _ = through([camera(dict(mode='one_node'), dict(rotation_y=5.))])
    shift = (turned[0]+turned[1])/2-WIDTH/2
    assert abs(shift) == pytest.approx(PIXELS*math.tan(math.radians(5.)), abs=3)
    _, _, moved, _ = through([camera(dict(mode='one_node'), position_x=.6)])       # no point of interest pulls it back
    assert (moved[0]+moved[1])/2 == pytest.approx(WIDTH*.4, abs=2)


def test_the_camera_of_the_moment_draws_the_frame(engine):
    cameras = [camera(dict(focal_length=100.), at=(0, 1000)), camera(at=(0, 5000))]
    assert through(cameras, 500)[2][1]-through(cameras, 500)[2][0] == pytest.approx(WIDTH, abs=2)
    late = through(cameras, 2000)[2]
    assert late[1]-late[0] == pytest.approx(WIDTH/2, abs=2)
