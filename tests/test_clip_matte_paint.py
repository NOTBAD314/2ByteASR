"""One layer cut by another (轨道遮罩) through every painter: the paused monitor, the playback thread, the
colour snapshot and both export decoders. What the picture should be is worked out here in numpy."""
from fractions import Fraction

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from tests import layer_parity as lp
from twobyteasr.timeline import clip_matte
from twobyteasr.timeline import content_shapes as cs

W, H = lp.SIZE


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return lp.write_movie(tmp_path_factory.mktemp('matte')/'a.mkv')


@pytest.fixture(scope='module')
def clear(tmp_path_factory):
    """The transparent picture a content layer is drawn over, as ``media_generators`` makes it."""
    from PIL import Image
    path = tmp_path_factory.mktemp('clear')/'clear.png'
    Image.new('RGBA', (W, H), (0, 0, 0, 0)).save(path)
    return path


@pytest.fixture(autouse=True)
def marks(monkeypatch):
    """The preview layers with the marks Studio gives them (``_multitrack_preview_layers``)."""
    plain = lp.preview_layers

    def preview_layers(graph, ms):
        links = clip_matte.links(graph['video_tracks'])
        shown = []
        tracks = []
        for track in graph['video_tracks']:
            clips = [dict(clip, effects=clip_matte.marked(links, clip['id'], clip['effects'])
                          if clip_matte.any_in(clip['effects']) else clip['effects']) for clip in track['clips']
                     if track.get('enabled', True) and clip.get('enabled', True) or links is not None and links.behind(clip['id'])]
            tracks.append(dict(track, clips=clips))
        return plain(dict(graph, video_tracks=tracks), ms)
    monkeypatch.setattr(lp, 'preview_layers', preview_layers)


def uses(token, use='alpha', invert=False, **more):
    return dict({'trackMatte': dict(v=1, source=token, use=use, invert=invert)}, **more)


def gives(token, show=False, **more):
    return dict({'matteSource': dict(v=1, id=token, show=show)}, **more)


def shape(*sources, fill='#ffffff', opacity=1., keys=None):
    item = cs.new_item(sources[0])
    item['paths'] = [cs.clean_source(source) for source in sources]
    item['fill'].update(color=fill, opacity=opacity)
    return {'contentLayer': cs.clean(dict(kind='shape', doc=dict(version=1, size=[W, H], items=[item])))}


def still(graph, ms):
    """``lp.exported`` with only the clips of the moment in the graph, as ``resolve_frame_graph`` leaves them."""
    from copy import deepcopy
    from twobyteasr.exports.frame_export import effect_still
    from twobyteasr.exports.video_export import export_tracks
    tracks = export_tracks(deepcopy(graph['video_tracks']), graph['media_pool'])
    tracks = [dict(track, clips=[clip for clip in track['clips'] if clip['timeline_in_ms'] <= ms < clip['timeline_out_ms']])
              for track in tracks]
    graph = dict(graph, video_tracks=tracks)
    return lp.rgb_of(effect_still(graph, graph, {}, Fraction(ms), *lp.SIZE)[0])


def painters(graph, ms=400):
    found = lp.all_painters(graph, ms, dict(lp.FILM_PAINTERS, exported=still))
    lp.assert_same(found)
    assert np.array_equal(found['paused'], found['exported'])          # the same frame size: the same bytes
    assert np.array_equal(found['playing'], found['exported'])
    return found['exported']


def graph(movie, clear, clips, **extra):
    return lp.graph_of(movie, clips, pictures=dict(clear=clear), **extra)


def rect(x, y, w, h):
    return dict(type='rect', cx=x+w/2, cy=y+h/2, w=w, h=h, r=0.)


def base_frame(movie, ms=400):
    return lp.exported(lp.graph_of(movie, [lp.clip('base')]), ms)


BOX = (100, 60, 200, 120)


def inside(box=BOX):
    mask = np.zeros((H, W), bool)
    x, y, w, h = box
    mask[y:y+h, x:x+w] = True
    return mask


def test_a_shape_cuts_a_video(movie, clear):
    picture = painters(graph(movie, clear, [
        lp.clip('film', uses('m')), lp.clip('cut', gives('m', **shape(rect(*BOX))), asset_id='clear')]))
    expected = np.where(inside()[..., None], base_frame(movie), 0)
    assert np.array_equal(picture, expected)


def test_inverted(movie, clear):
    picture = painters(graph(movie, clear, [
        lp.clip('film', uses('m', invert=True)), lp.clip('cut', gives('m', **shape(rect(*BOX))), asset_id='clear')]))
    assert np.array_equal(picture, np.where(inside()[..., None], 0, base_frame(movie)))


@pytest.mark.parametrize('invert', (False, True))
def test_brightness(movie, clear, invert):
    """A grey shape lets through as much as it is bright, whatever its alpha says outside it."""
    picture = painters(graph(movie, clear, [
        lp.clip('film', uses('m', 'luma', invert)),
        lp.clip('cut', gives('m', **shape(rect(*BOX), fill='#808080')), asset_id='clear')]))
    share = np.where(inside(), 128/255, 0.)
    expected = base_frame(movie)*(1-share if invert else share)[..., None]
    assert np.abs(picture-expected).max() <= 1


def test_a_video_as_brightness(movie, clear):
    """Luma of a real picture: Rec. 601 over black."""
    picture = painters(graph(movie, clear, [lp.clip('film', uses('m', 'luma')), lp.clip('cut', gives('m'))]))
    frame = base_frame(movie)
    grey = frame @ np.array([.299, .587, .114])
    assert np.abs(picture-frame*grey[..., None]/255).max() <= 1.5


def test_the_matte_is_taken_as_it_looks(movie, clear):
    """Its own place, size, crop and opacity count, its blend mode does not."""
    half = dict(opacity=.5, scale_x=.5, scale_y=.5, position_x=.25, position_y=.5)
    picture = painters(graph(movie, clear, [
        lp.clip('film', uses('m')), lp.clip('cut', gives('m', blendMode='multiply'), half)]))
    area = inside((0, H//4, W//2, H//2))
    frame = base_frame(movie)
    edge = np.zeros((H, W), bool)
    edge[H//4-1:H*3//4+2, :W//2+2] = True
    core = np.zeros((H, W), bool)
    core[H//4+2:H*3//4-1, 2:W//2-1] = True
    assert (picture[~edge] == 0).all()
    assert np.abs(picture[core]-frame[core]*(127/255)).max() <= 1.5
    assert area.any()


def test_keyframed_matte(movie, clear):
    cut = lp.clip('cut', gives('m', video_keyframes=dict(position_x=[[0, 0., 'linear'], [1000, 1., 'linear']]), **shape(rect(*BOX))),
                  asset_id='clear')
    scene = graph(movie, clear, [lp.clip('film', uses('m')), cut])
    first, later = painters(scene, 200), painters(scene, 800)
    assert first.any() and later.any() and not np.array_equal(first, later)
    xs = np.nonzero(later.any(axis=(0, 2)))[0]
    assert abs(xs.min()-(BOX[0]+.3*W)) <= 1


def test_text_cuts_a_video(movie, clear):
    from twobyteasr.timeline import content_text
    layer = content_text.new_layer(W, H, 'ABC')
    layer['doc']['style']['size'] = 120.
    scene = graph(movie, clear, [lp.clip('film', uses('m')), lp.clip('cut', gives('m', contentLayer=layer), asset_id='clear')])
    picture = painters(scene)
    alone = lp.exported(graph(movie, clear, [lp.clip('cut', dict(contentLayer=layer), asset_id='clear')]), 400)
    assert picture.any() and (picture == 0).all(axis=2).mean() > .5
    assert (picture[(alone > 250).all(axis=2)] == base_frame(movie)[(alone > 250).all(axis=2)]).mean() > .95


def test_two_layers_share_a_matte_and_a_matte_has_a_matte(movie, clear):
    left, right = dict(scale_x=.5, scale_y=.5, position_x=.25), dict(scale_x=.5, scale_y=.5, position_x=.75)
    both = painters(graph(movie, clear, [
        lp.clip('one', uses('m'), left), lp.clip('two', uses('m', invert=True), right),
        lp.clip('cut', gives('m', **shape(rect(60, 100, 60, 60), rect(360, 100, 60, 60))), asset_id='clear')]))
    assert both[130, 90].any() and not both[130, 200].any()
    assert both[90, 390].any() and not both[130, 390].any()
    # The matte's own matte leaves the left half of it.
    chain = painters(graph(movie, clear, [
        lp.clip('film', uses('m')), lp.clip('cut', dict(gives('m', **shape(rect(*BOX))), **uses('n')), asset_id='clear'),
        lp.clip('half', gives('n', **shape(rect(0, 0, W/2-40, H))), asset_id='clear')]))
    assert np.array_equal(chain, np.where((inside() & inside((0, 0, W//2-40, H)))[..., None], base_frame(movie), 0))


def test_a_shown_matte_stays_in_the_stack(movie, clear):
    scene = [lp.clip('back'), lp.clip('film', uses('m'), dict(opacity=.5)),
             lp.clip('cut', gives('m', True, **shape(rect(*BOX), fill='#ff0000', opacity=.5)), asset_id='clear')]
    picture = painters(graph(movie, clear, scene))
    assert picture[120, 200, 0] > 150 and np.array_equal(picture[10, 10], base_frame(movie)[10, 10])


def test_hidden_layers_still_cut(movie, clear):
    cut = lp.clip('cut', gives('m', True, **shape(rect(*BOX), fill='#ff0000')), asset_id='clear', enabled=False)
    scene = graph(movie, clear, [lp.clip('film', uses('m')), cut])
    expected = np.where(inside()[..., None], base_frame(movie), 0)
    assert np.array_equal(painters(scene), expected)
    scene['video_tracks'][1].update(enabled=False)
    scene['video_tracks'][1]['clips'][0]['enabled'] = True
    assert np.array_equal(painters(scene), expected)


def test_a_gap_and_a_missing_matte(movie, clear):
    short = dict(timeline_in_ms=0, timeline_out_ms=300, source_out_ms=300, asset_id='clear')
    for invert, expected in ((False, 0), (True, base_frame(movie))):
        scene = graph(movie, clear, [lp.clip('film', uses('m', invert=invert)), lp.clip('cut', gives('m', **shape(rect(*BOX))), **short)])
        assert np.array_equal(painters(scene), np.broadcast_to(expected, (H, W, 3)))
    gone = graph(movie, clear, [lp.clip('film', uses('deleted'))])
    assert np.array_equal(painters(gone), base_frame(movie))


def test_blend_modes_and_opacity_of_the_cut_layer(movie, clear):
    cut = lp.clip('cut', gives('m', **shape(rect(*BOX))), asset_id='clear')
    for mode in ('multiply', 'screen', 'linearBurn'):
        plain = lp.exported(graph(movie, clear, [lp.clip('back'), lp.clip('film', dict(blendMode=mode), dict(opacity=.6))]), 400)
        picture = painters(graph(movie, clear, [lp.clip('back'), lp.clip('film', uses('m', blendMode=mode), dict(opacity=.6)), cut]))
        assert np.array_equal(picture, np.where(inside()[..., None], plain, base_frame(movie))), mode


def test_an_adjustment_layer_is_limited(movie, clear):
    from twobyteasr.playback import color_grading_engine as color
    grade = {color.GRADE: dict(version=1, exposure=-1.)}
    for effects in ({color.ADJUSTMENT: True, **grade}, {'fxLayer': 'adjustment', **grade}):
        cut = lp.clip('cut', gives('m', **shape(rect(*BOX))), asset_id='clear')
        plain = lp.exported(graph(movie, clear, [lp.clip('back'), lp.clip('grade', effects)]), 400)
        assert not np.array_equal(plain, base_frame(movie))
        picture = painters(graph(movie, clear, [lp.clip('back'), lp.clip('grade', uses('m', **effects)), cut]))
        assert np.array_equal(picture, np.where(inside()[..., None], plain, base_frame(movie)))


def test_effects_of_the_cut_layer_are_cut(movie, clear):
    stack = [dict(id='x', effect='gaussianBlur', enabled=True, params=dict(radius=12))]
    scene = graph(movie, clear, [lp.clip('film', uses('m', fxStack=stack)), lp.clip('cut', gives('m', **shape(rect(*BOX))), asset_id='clear')])
    picture = painters(scene)
    assert not picture[~inside()].any() and picture[inside()].any()


def test_a_canvas_background_comes_from_the_lowest_visible_layer(movie, clear):
    cut = lp.clip('cut', gives('m', **shape(rect(*BOX))), asset_id='clear')
    scene = graph(movie, clear, [cut, lp.clip('film', uses('m'))], canvas_background=dict(kind='color', color='#204060'))
    picture = lp.exported(scene, 400)
    assert picture[inside()].any()


def test_loops_are_cut(movie, clear):
    tracks = graph(movie, clear, [lp.clip('a', dict(uses('b'), **gives('a'))), lp.clip('b', dict(uses('a'), **gives('b')))])['video_tracks']
    links = clip_matte.links(tracks)
    assert list(links.uses) == ['a']
