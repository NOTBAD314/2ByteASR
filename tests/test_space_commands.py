"""The undoable edits behind the 3D switch, the 3D values and the cameras: one history entry each."""
import pytest

from twobyteasr.playback import adjustment_transform
from twobyteasr.timeline import camera3d, layer3d, parenting, space_commands
from twobyteasr.timeline.video_keyframes import sample

from .studio_layers import planted, save_page, studio


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page


def film(page):
    return page.project.video_tracks[0].clips[0]


def effects(page, clip_id):
    return space_commands.place(page.project, clip_id)[1].effects or {}


def push(page, command):
    assert command is not None
    page.undo_stack.push(command)


def camera(page, tmp_path, **options):
    return space_commands.new_camera(page.undo_stack, page.project, 0, 1000, directory=tmp_path, **options)


def test_the_switch_makes_a_layer_3d_and_flat_again_one_step_each(page):
    clip = film(page).id
    count = page.undo_stack.count()
    push(page, space_commands.set_layer_3d(page.project, clip, True))
    assert effects(page, clip)[layer3d.KEY] == layer3d.cleaned(dict(enabled=True))
    assert page.undo_stack.count() == count+1
    assert space_commands.set_layer_3d(page.project, clip, True) is None          # already 3D: nothing to undo
    push(page, space_commands.edit_layer(page.project, clip, dict(position_z=.4, rotation_y=24)))
    push(page, space_commands.set_layer_3d(page.project, clip, False))
    assert layer3d.KEY not in effects(page, clip)
    assert space_commands.set_layer_3d(page.project, clip, False) is None
    page.undo_stack.undo()
    assert effects(page, clip)[layer3d.KEY]['rotation_y'] == 24                   # undo brings the tilt back
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert layer3d.KEY not in effects(page, clip)
    page.undo_stack.redo()
    assert layer3d.enabled(effects(page, clip))


def test_3d_values_are_clamped_and_keep_the_keys(page):
    clip = film(page).id
    push(page, space_commands.set_layer_3d(page.project, clip, True))
    push(page, space_commands.key_layer(page.project, clip, 'rotation_x', 0, 0.))
    push(page, space_commands.edit_layer(page.project, clip, dict(position_z=1e9, orientation=[0, 2, 0, 0])))
    stored = effects(page, clip)[layer3d.KEY]
    assert stored['position_z'] == layer3d.SCALARS['position_z'][1]
    assert stored['orientation'] == pytest.approx([0, 1, 0, 0])
    assert stored['keys'] == dict(rotation_x=[[0., 0., 'linear']])
    assert space_commands.edit_layer(page.project, clip, dict(position_z=1e9)) is None
    with pytest.raises(ValueError):
        space_commands.edit_layer(page.project, clip, dict(depth=1))


def test_keys_are_added_replaced_and_removed(page):
    clip = film(page).id
    push(page, space_commands.set_layer_3d(page.project, clip, True))
    push(page, space_commands.key_layer(page.project, clip, 'rotation_y', 400, 90.))
    push(page, space_commands.key_layer(page.project, clip, 'rotation_y', 0, 0.))
    keys = effects(page, clip)[layer3d.KEY]['keys']['rotation_y']
    assert [point[0] for point in keys] == [0., 400.] and sample(keys, 200, 0.) == pytest.approx(45)
    push(page, space_commands.key_layer(page.project, clip, 'rotation_y', 400, 180., 'ease_in_out'))
    assert effects(page, clip)[layer3d.KEY]['keys']['rotation_y'][1] == [400., 180., 'ease_in_out']
    push(page, space_commands.key_layer(page.project, clip, 'orientation', 0, [0, 0, 1, 1]))
    assert effects(page, clip)[layer3d.KEY]['keys']['orientation'][0][1] == pytest.approx([0, 0, .70710678, .70710678])
    push(page, space_commands.key_layer(page.project, clip, 'rotation_y', 0, None))
    push(page, space_commands.key_layer(page.project, clip, 'rotation_y', 400, None))
    assert 'rotation_y' not in effects(page, clip)[layer3d.KEY]['keys']
    assert space_commands.key_layer(page.project, clip, 'rotation_y', 400, None) is None
    page.undo_stack.undo()
    assert len(effects(page, clip)[layer3d.KEY]['keys']['rotation_y']) == 1
    with pytest.raises(ValueError):
        space_commands.key_layer(page.project, clip, 'scale', 0, 1.)


def test_a_flat_layer_has_no_3d_values_to_edit(page):
    clip = film(page).id
    with pytest.raises(ValueError):
        space_commands.edit_layer(page.project, clip, dict(position_z=1))
    with pytest.raises(ValueError):
        space_commands.key_layer(page.project, clip, 'position_z', 0, 1.)
    with pytest.raises(ValueError):
        space_commands.edit_camera(page.project, clip, dict(focal_length=24))
    with pytest.raises(KeyError):
        space_commands.set_layer_3d(page.project, 'nobody', True)


def test_a_locked_track_is_left_alone(page):
    clip = film(page).id
    page.project.video_tracks[0].locked = True
    with pytest.raises(ValueError):
        space_commands.set_layer_3d(page.project, clip, True)
    assert layer3d.KEY not in effects(page, clip)
    planted(page)


def test_a_new_camera_is_one_step_and_stands_where_the_default_camera_does(page, tmp_path):
    project = page.project
    count, tracks, assets = page.undo_stack.count(), len(project.video_tracks), len(project.media_pool)
    track_id, clip_id = camera(page, tmp_path)
    track, clip = space_commands.place(project, clip_id)
    assert track.id == track_id and track.name == '摄像机'
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (0, 1000)
    assert adjustment_transform.is_control(clip.effects) and camera3d.enabled(clip.effects)
    assert clip.effects[camera3d.KEY]['focal_length'] == 50 and clip.effects[camera3d.KEY]['mode'] == 'two_node'
    assert clip.effects[layer3d.KEY]['position_z'] == pytest.approx(-camera3d.distance(parenting.canvas_aspect(project)))
    assert page.undo_stack.count() == count+1 and len(project.video_tracks) == tracks+1
    page.undo_stack.undo()
    assert len(project.video_tracks) == tracks and len(project.media_pool) == assets
    page.undo_stack.redo()
    assert camera3d.enabled(effects(page, clip_id))


def test_a_camera_of_another_lens_and_kind(page, tmp_path):
    _track, clip_id = camera(page, tmp_path, focal_length=24, mode='one_node')
    stored = effects(page, clip_id)
    assert stored[camera3d.KEY]['focal_length'] == 24 and stored[camera3d.KEY]['mode'] == 'one_node'
    assert stored[layer3d.KEY]['position_z'] == pytest.approx(-camera3d.distance(parenting.canvas_aspect(page.project), 24))
    with pytest.raises(ValueError):
        space_commands.new_camera(page.undo_stack, page.project, 500, 500, directory=tmp_path)
    with pytest.raises(ValueError):
        camera(page, tmp_path, mode='fisheye')


def test_the_lens_is_edited_and_keyed(page, tmp_path):
    _track, clip_id = camera(page, tmp_path)
    count = page.undo_stack.count()
    push(page, space_commands.edit_camera(page.project, clip_id, dict(focal_length=85, mode='one_node',
                                                                    point_of_interest=[.25, .5, 1.], dof=dict(enabled=True))))
    stored = effects(page, clip_id)[camera3d.KEY]
    assert (stored['focal_length'], stored['mode'], stored['point_of_interest']) == (85, 'one_node', [.25, .5, 1.])
    assert stored['dof'] == dict(enabled=True, focus_distance=0., aperture=0., blur_level=0.)
    assert page.undo_stack.count() == count+1
    push(page, space_commands.key_camera(page.project, clip_id, 'focal_length', 0, 24.))
    push(page, space_commands.key_camera(page.project, clip_id, 'focal_length', 1000, 135.))
    assert camera3d.lens(effects(page, clip_id), 500)['focal_length'] == pytest.approx(79.5)
    push(page, space_commands.key_camera(page.project, clip_id, 'poi_x', 0, .75))
    assert camera3d.lens(effects(page, clip_id), 0)['point_of_interest'][0] == .75
    push(page, space_commands.key_camera(page.project, clip_id, 'focal_length', 1000, None))
    assert len(effects(page, clip_id)[camera3d.KEY]['keys']['focal_length']) == 1
    page.undo_stack.undo()
    assert camera3d.lens(effects(page, clip_id), 500)['focal_length'] == pytest.approx(79.5)
    with pytest.raises(ValueError):
        space_commands.edit_camera(page.project, clip_id, dict(mode='fisheye'))
    with pytest.raises(ValueError):
        space_commands.edit_camera(page.project, clip_id, dict(zoom=2))
    with pytest.raises(ValueError):
        space_commands.key_camera(page.project, clip_id, 'near', 0, 1.)


def test_a_camera_cannot_be_made_flat_but_its_stance_is_a_3d_layers(page, tmp_path):
    _track, clip_id = camera(page, tmp_path)
    with pytest.raises(ValueError):
        space_commands.set_layer_3d(page.project, clip_id, False)
    push(page, space_commands.edit_layer(page.project, clip_id, dict(rotation_y=15)))
    assert effects(page, clip_id)[layer3d.KEY]['rotation_y'] == 15
    assert camera3d.enabled(effects(page, clip_id))


def test_the_edits_survive_saving_and_opening(page, tmp_path):
    from twobyteasr.projects.studio_project import SubtitleProject
    _track, clip_id = camera(page, tmp_path, focal_length=35)
    film_id = film(page).id
    push(page, space_commands.set_layer_3d(page.project, film_id, True))
    push(page, space_commands.key_layer(page.project, film_id, 'position_z', 0, .5))
    again = SubtitleProject.from_dict(page.project.to_dict())
    assert space_commands.place(again, clip_id)[1].effects[camera3d.KEY] == effects(page, clip_id)[camera3d.KEY]
    assert space_commands.place(again, film_id)[1].effects[layer3d.KEY] == effects(page, film_id)[layer3d.KEY]


def test_local_edit_matches_graph_history_and_replay(page):
    from copy import deepcopy
    from twobyteasr.projects.edit_journal import changes
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import set_clip_effect_keys
    from twobyteasr.playback.playback_plan import playback_plan
    project = page.project
    clip = film(page)
    push(page, space_commands.set_layer_3d(project, clip.id, True))
    track, clip = space_commands.place(project, clip.id)
    old = deepcopy(project.video_tracks)
    value = space_commands.layer_edited(project, clip.id, {'position_z': -.25})
    legacy = media_graph_command(project, '深度', lambda graph:
        set_clip_effect_keys(graph, track.id, clip.id, {layer3d.KEY: value}))
    plan = playback_plan(project)
    plan._catalog_index = object()
    local = space_commands.edit_layer(project, clip.id, {'position_z': -.25})
    local.redo()
    assert playback_plan(project) is plan and not hasattr(plan, '_catalog_index')
    assert project.video_tracks == legacy.after_tracks
    assert local.journal_delta(project, changes) == legacy.journal_delta(project, changes)
    from .layer_parity import exported_film
    from twobyteasr.exports.video_export import capture_video_graph
    import numpy as np
    after_pixels=exported_film(capture_video_graph(project),300)
    local.undo()
    assert project.video_tracks == old
    legacy.redo()
    assert np.array_equal(after_pixels,exported_film(capture_video_graph(project),300))
    legacy.undo()
    local.redo()
    assert project.video_tracks == legacy.after_tracks
    planted(page)


def test_effect_stack_edit_is_scoped_and_undoable(page):
    from twobyteasr.studio import effects_library_ui as ui
    from twobyteasr.playback.video_effects_catalog import CATALOG
    clip=film(page)
    track=page.project.video_tracks[0]
    target=ui.Target(track.id,clip.id)
    pool=page.project.media_pool
    clip_id=clip.id
    identity=ui.apply_preset(page,CATALOG['vignette'],target)
    assert page.project.media_pool is pool and ui.entries(page.project,target)[0]['instance']==identity
    assert ui.toggle_entry(page,target,identity,False)
    assert not ui.entries(page.project,target)[0]['enabled']
    page.undo_stack.undo()
    assert ui.entries(page.project,target)[0].get('enabled',True)
    page.undo_stack.undo()
    assert not ui.entries(page.project,target) and film(page).id==clip_id


def test_a_direction_stays_the_same_number_however_often_it_is_read():
    """A unit turn divided by its length once more was another number in its last place: every third direction."""
    import random
    from twobyteasr.timeline import space_math
    random = random.Random(20261225)
    for _ in range(2000):
        turn = space_math.normalised([random.uniform(-1, 1) for _ in range(4)])
        assert space_math.normalised(turn) == turn
        assert sum(value*value for value in turn) == pytest.approx(1, abs=1e-12)


def test_a_film_with_a_turned_layer_is_saved(page, tmp_path):
    from twobyteasr.projects.studio_project import load_project
    clip = film(page).id
    push(page, space_commands.set_layer_3d(page.project, clip, True))
    for step, turn in enumerate(([0, 0, 1, 1], [.1, .2, .3, .4], [-.7, .1, .9, .2], [.31, -.5, .07, .8])):
        push(page, space_commands.key_layer(page.project, clip, 'orientation', step*100, turn))
        page.project.validate()                                          # what an export or a look at the project does
    keys = effects(page, clip)[layer3d.KEY]['keys']['orientation']
    path = save_page(page, tmp_path/'turned.2byteproj')
    saved = load_project(path)
    assert saved.video_tracks[0].clips[0].effects[layer3d.KEY]['keys']['orientation'] == keys and len(keys) == 4
