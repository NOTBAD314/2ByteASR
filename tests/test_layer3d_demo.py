"""The 3D demo scene (five cards in depth, a camera on a turning null): every painter draws it alike,
and the project the script writes holds what the scene says."""
import sys

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.acceptance import layer3d_demo
from twobyteasr.playback import gpu_engine, space_composer
from twobyteasr.timeline import camera3d, layer3d, parenting

from .layer_parity import SIZE, all_painters, assert_same, clip, exported, graph_of, write_movie


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication(sys.argv[:1])


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('demo')/'film.mkv')


@pytest.fixture
def engine(monkeypatch):
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    if space_composer._engine(True) is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")


def film(movie, *, camera=True):
    """The scene over one second of the test film (every layer shows the film's picture)."""
    layers = [layer for layer in layer3d_demo.scene(SIZE[0]/SIZE[1], 1000) if camera or layer['kind'] != 'camera']
    graph = graph_of(movie, [clip('base'), *(clip(layer['kind'] if layer['kind'] in ('null', 'camera') else layer['name'],
                                                  layer['effects'], dict(layer['transform'])) for layer in layers)])
    if camera:
        family = parenting.Family(graph['video_tracks'], graph['media_pool'])
        family.clips['camera']['effects'][parenting.KEY] = family.reference('null', 500, SIZE[0]/SIZE[1])
    return graph


@pytest.mark.parametrize('ms', (80, 500, 920))
def test_the_demo_scene_is_the_same_in_every_painter(engine, movie, ms):
    pictures = all_painters(film(movie), ms)
    assert_same(pictures, mean=.35, worst=70)
    if ms != 500:           # in the middle the null faces ahead; elsewhere the camera has gone round and zoomed
        assert np.abs(pictures['exported']-exported(film(movie, camera=False), ms)).mean() > 2, 'the camera is not in use'


def test_the_scene_has_five_cards_in_depth_a_flat_title_and_a_camera_on_a_null():
    layers = layer3d_demo.scene(16/9)
    kinds = [layer['kind'] for layer in layers]
    assert kinds == ['card']*5+['title', 'null', 'camera']
    depths = [layer3d.cleaned(layer['effects'][layer3d.KEY])['position_z'] for layer in layers[:5]]
    assert depths == [.9, .45, 0., .45, .9] and not layers[5]['effects']
    spin = layer3d.cleaned(layers[2]['effects'][layer3d.KEY])['keys']['rotation_y']
    assert [point[:2] for point in spin] == [[0., 0.], [12000., 360.]]
    lens = camera3d.cleaned(layers[7]['effects'][camera3d.KEY])
    assert lens['mode'] == 'two_node' and [point[1] for point in lens['keys']['focal_length']] == [35., 50.]


def test_the_script_builds_a_project_that_opens_again(tmp_path, movie):
    from twobyteasr.projects.studio_project import load_project
    path, made = layer3d_demo.build(tmp_path/'demo', movie, duration_ms=1000, size=SIZE)
    project = load_project(path)
    clips = {item.id: item for track in project.video_tracks for item in track.clips}
    assert len(project.video_tracks) == 9, 'the film and one track for each of the eight layers'
    cards = [clips[made[name]] for name, *_rest in layer3d_demo.CARDS]
    assert all(layer3d.enabled(card.effects) and card.transform.scale_x == pytest.approx(.26) for card in cards)
    assert not layer3d.enabled(clips[made['标题']].effects) and clips[made['标题']].transform.opacity == pytest.approx(.9)
    camera, null = clips[made['camera']], clips[made['null']]
    assert camera3d.enabled(camera.effects) and layer3d.enabled(null.effects) and not camera3d.enabled(null.effects)
    assert parenting.ref_of(camera.effects.get(parenting.KEY))['clip_id'] == null.id
    # The stacking order is the scene's: the cards under the title, the camera on top.
    order = [track.clips[0].id for track in project.video_tracks[1:]]
    assert order == [made[name] for name in ('左后', '左', '中', '右', '右后', '标题', 'null', 'camera')]
