"""Object masks of a still picture on the monitor: its clear parts stay clear with the mask tool on, and a mask that
moves is where the export has it, paused and playing."""
from contextlib import nullcontext

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage

from tests.layer_parity import SIZE, assert_same, clip, exported, graph_of, paused, pattern, playing, write_movie, write_picture
from tests.puppet_fakes import Mirror, binding, hooks_may_warn, installed, quiet_hooks  # noqa: F401
from tests.test_puppet_preview_hook import lone, paused_at, playing_at, playing_worker
from tests.studio_layers import select, studio
from tests.test_w2e_object_mask_and_tracking import await_gui
from twobyteasr.timeline import object_masks

PICTURE = 160, 120


def half_clear(path):
    """Orange on the left; on the right nothing, with white in the colours nobody should see; a soft seam of 128 between."""
    pixels = np.zeros((PICTURE[1], PICTURE[0], 4), np.uint8)
    pixels[:, :80] = 220, 120, 60, 255
    pixels[:, 80:] = 255, 255, 255, 0
    pixels[:, 76:80, 3] = 128
    Image.fromarray(pixels, 'RGBA').save(path)
    return path


def mask(use, coords=(0., .25, 1., .75), **values):
    return object_masks.ObjectMask('m', (object_masks.Key(0, object_masks.Shape.box('rect', coords)),), use=use,
                                   end_ms=5000, **values).to_dict()


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The film, and above it a picture whose right half is clear, selected."""
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.projects.studio_project import VideoTrack
    with studio(tmp_path, monkeypatch) as page:
        picture = half_clear(tmp_path/'half.png')

        def above(working):
            still = pool.add_media_asset(working, picture, fingerprint='half', duration_ms=5000, materialize_audio=False,
                                         video_metadata=dict(has_video=True, width=PICTURE[0], height=PICTURE[1], fps=30.),
                                         audio_metadata=dict(has_audio=False))
            working.video_tracks.append(VideoTrack('V2', 'V2', [], z_index=1))
            clip = pool.add_video_clip(working, 'V2', still.asset_id, timeline_in_ms=0, audio_enabled=False)
            clip.source_out_ms = clip.timeline_out_ms = 900
        page.undo_stack.push(media_graph_command(page.project, '上层', above))
        select(page, page.project.video_tracks[1], page.project.video_tracks[1].clips[0])
        yield page


def upper(page):
    return page.project.video_tracks[1].clips[0]


def tool_on(page):
    page.object_mask_button.click()
    control = page.video.object_masks
    await_gui(lambda: control.frame is not None and control.paused and not control.frame_job and len(page.video_compositor._layer_frames) > 0,
              lambda: (control.target_token, control.desired), seconds=20)
    return control


def shown(page):
    """What is on the monitor now, and where the upper clip's picture (0..1) is on it."""
    scene = page.video_compositor
    await_gui(lambda: all(player.image is not None and not player.image.isNull() for player in
                          (scene._players.get(layer['clip_id']) for layer in scene._layers) if player is not None), seconds=20)
    scene._render_composition()
    frame = scene._rendered_frames[0]
    layer = next(layer for layer in scene._layers if layer['clip_id'] == upper(page).id)
    local, matrix = scene._layer_geometry(layer, *PICTURE)
    share = frame.width()/scene.width()

    def colour(u, v):
        at = matrix.map(QPointF(local.left()+u*local.width(), local.top()+v*local.height()))*share
        pixel = frame.pixelColor(round(at.x()), round(at.y()))
        return np.array((pixel.red(), pixel.green(), pixel.blue())), (at.x()/frame.width(), at.y()/frame.height())
    return colour


def film_at(place):
    picture = pattern(0)
    return picture[min(SIZE[1]-1, int(place[1]*SIZE[1])), min(SIZE[0]-1, int(place[0]*SIZE[0]))].astype(int)


def test_the_film_shows_through_the_clear_half_with_the_tool_on(page):
    control = tool_on(page)
    assert control.frame.ms == 0 and control.frame.rgb.shape == (PICTURE[1], PICTURE[0], 3)     # the tracker still gets colours
    colour = shown(page)
    for u, v in ((.8, .1), (.8, .6), (.95, .9)):
        found, place = colour(u, v)
        assert np.abs(found-film_at(place)).max() <= 12, (u, v, found, film_at(place))
    found, _place = colour(.2, .6)
    assert np.abs(found-(220, 120, 60)).max() <= 3


@pytest.mark.parametrize('use', ('cover', 'cutout', 'mosaic'))
def test_a_mask_that_changes_the_picture_leaves_its_clear_half_clear(page, use):
    clip = upper(page)
    clip.effects = dict(clip.effects, object_masks=[mask(use)])
    page._sync_video_compositor(0)
    control = tool_on(page)
    await_gui(lambda: page.video_compositor.prepared_mask_still is not None, seconds=20)
    colour = shown(page)
    for v in (.1, .6):                  # outside and inside the mask
        found, place = colour(.8, v)
        assert np.abs(found-film_at(place)).max() <= 12, (use, v, found, film_at(place))
    inside = colour(.2, .6)[0]
    assert np.abs(inside-((0, 0, 0) if use == 'cover' else (220, 120, 60))).max() <= 3
    if use == 'cutout':                 # all but the mask is gone, down to the film
        found, place = colour(.2, .1)
        assert np.abs(found-film_at(place)).max() <= 12
    assert control.frame is not None


def test_the_part_that_stands_before_the_captions_is_clear_too(page):
    clip = upper(page)
    clip.effects = dict(clip.effects, object_masks=[mask('cutout', above_text=True)])
    page._sync_video_compositor(0)
    control = tool_on(page)
    await_gui(lambda: control.foregrounds, seconds=20)
    patch = control.foregrounds[clip.id]
    assert patch.pixelColor(20, 60).alpha() == 255 and patch.pixelColor(120, 60).alpha() == 0 and patch.pixelColor(20, 10).alpha() == 0


def test_an_opaque_frame_is_shown_from_its_colours_as_before(page):
    """The film itself, and any picture without a clear part: shown from its colours, as before."""
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    control = tool_on(page)
    await_gui(lambda: control.target and control.target[0].id == page.project.video_tracks[0].id and control.frame is not None, seconds=20)
    assert control.frame.alpha is None
    page.video_compositor._render_composition()
    still = page.video_compositor._edit_still
    assert still[0] is control.frame and still[1].format() == QImage.Format.Format_RGB888


def test_a_frame_read_before_the_player_has_it_keeps_its_clear_parts(tmp_path):
    """Scrubbing with the tool on reads the file itself; trackers walk through the same file without that extra work."""
    from twobyteasr.media.smart_object_mask import VideoFrames
    frames = VideoFrames(half_clear(tmp_path/'half.png'))
    frame = frames.preview_window(0, 1)[0]
    assert frame.alpha.shape == frame.rgb.shape[:2] and [int(frame.alpha[60, x]) for x in (20, 78, 120)] == [255, 128, 0]
    assert frames.at(0).alpha is None
    Image.new('RGBA', PICTURE, (220, 120, 60, 255)).save(tmp_path/'whole.png')
    assert VideoFrames(tmp_path/'whole.png').preview_window(0, 1)[0].alpha is None


# ---------------------------------------------------------------- masks that move

TIMES = 40, 320, 600, 880


def moving(use='cutout', **values):
    """A box that goes from the left edge of the picture to its right edge in the first 900 ms."""
    keys = (object_masks.Key(0, object_masks.Shape.box('rect', (0., .2, .4, .8))),
            object_masks.Key(900, object_masks.Shape.box('rect', (.6, .2, 1., .8))))
    return object_masks.ObjectMask('m', keys, use=use, end_ms=5000, **values).to_dict()


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('moving-masks')
    return write_movie(folder/'film.mkv'), write_picture(folder/'picture.png')


def over_film(media, effects, *, film=False):
    movie, picture = media
    upper = clip('u', effects, dict(scale_x=.8, scale_y=.8)) if film else clip('u', effects, asset_id='p')
    return graph_of(movie, [clip('base'), upper], pictures={'p': picture})


@pytest.mark.parametrize('puppet', (False, True), ids=('plain', 'puppet'))
@pytest.mark.parametrize('record', (moving(), moving('mosaic'), mask('cover', start_ms=300, range_locked=True)),
                         ids=('cutout', 'mosaic', 'begins later'))
def test_a_mask_of_a_still_is_where_the_export_has_it(media, record, puppet):
    graph = over_film(media, dict(binding(fps=25) if puppet else {}, object_masks=[record]))
    with installed(lambda purpose: Mirror()) if puppet else nullcontext():
        pictures = [dict(paused=paused(graph, ms, masked=True), playing=playing(graph, ms, masked=True), exported=exported(graph, ms))
                    for ms in TIMES]
    for picture in pictures:
        assert_same(picture)
    assert np.abs(pictures[0]['exported']-pictures[-1]['exported']).mean() > 1        # the mask did something over these times


def test_a_mask_of_a_film_follows_the_frame_that_is_shown(media):
    graph = over_film(media, dict(object_masks=[moving()]), film=True)
    for ms in TIMES:
        assert_same(dict(paused=paused(graph, ms, masked=True), playing=playing(graph, ms, masked=True), exported=exported(graph, ms)))


def test_one_paused_monitor_moves_the_mask_and_keeps_its_picture_while_nothing_moves(media, monkeypatch):
    """Scrubbing over a still: the same scene, the same decoded picture, another time."""
    from twobyteasr.studio import object_mask_ui
    made, plain = [], object_mask_ui._picture
    monkeypatch.setattr(object_mask_ui, '_picture', lambda image, masks, stamp, **options: made.append(stamp) or plain(image, masks, stamp, **options))
    graph = lone(*media, dict(object_masks=[moving()]))
    for picture, ms in zip(paused_at(graph, TIMES, masked=True), TIMES):
        assert_same(dict(paused=picture, exported=exported(graph, ms)))
    assert len(made) == len(TIMES)
    made.clear()
    paused_at(lone(*media, dict(object_masks=[mask('cutout')])), TIMES, masked=True)
    assert len(made) == 1


def test_a_playing_monitor_of_stills_alone_draws_on_while_a_mask_moves(media):
    """No film frame wakes the painter there: the time does, and only while a mask changes."""
    graph = lone(*media, dict(object_masks=[moving()]))
    for picture, ms in zip(playing_at(graph, TIMES, masked=True)[0], TIMES):
        assert picture is not None, ms
        assert_same(dict(playing=picture, exported=exported(graph, ms)))
    assert [picture is None for picture in playing_at(lone(*media, dict(object_masks=[mask('cutout')])), TIMES, masked=True, wait=.5)[0]] == [False, True, True, True]


def test_a_held_playback_frame_is_not_taken_for_another_moment_of_the_mask():
    """Two layers are kept in RAM by what they are made of: a mask that has moved makes another picture."""
    from types import SimpleNamespace
    from twobyteasr.playback.frame_replay import FrameReplay
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    frame = SimpleNamespace(pts_ms=0, width=4, height=4, pixels=bytes(64))

    def key(record, ms):
        layer = dict(clip_id='u', one_frame=True, source_ms=ms, effects=dict(object_masks=[record]),
                     picture_masks=(object_masks.ObjectMask.from_dict(record),))
        return FrameReplay().key(dict(layers=[layer], base=True, size=SIZE, display_rect=(0, 0, *SIZE)),
                                 [(VideoCompositionWorker._sample(layer, frame), frame)], ms)
    assert key(moving(), 40) != key(moving(), 600) and key(moving(), 40) == key(moving(), 40)
    assert key(mask('cutout'), 40) == key(mask('cutout'), 600) is not None


def test_the_part_that_stands_before_the_captions_moves_with_the_mask(page, media):
    """Paused it is read beside the picture, playing the worker hands it over: both at the clip's time."""
    record = moving(above_text=True)
    clip_now = upper(page)
    clip_now.effects = dict(clip_now.effects, object_masks=[record])
    editor = page.video_compositor.mask_editor
    for ms, left in ((40, 255), (600, 0)):          # the box has left the picture's left edge
        page._sync_video_compositor(ms)
        await_gui(lambda: editor.desired and dict(editor.desired[1]).get(clip_now.id) == ms and not editor.frame_job and editor.foregrounds,
                  lambda: (editor.desired, editor.foregrounds), seconds=20)
        patch = editor.foregrounds[clip_now.id]
        assert (patch.pixelColor(20, 60).alpha(), patch.pixelColor(74, 60).alpha()) == (left, 255-left)

    rasters = []
    with playing_worker(lone(*media, dict(object_masks=[record])), masked=True, sink=rasters.append) as draw:
        edges = []
        for ms in (40, 600):
            draw(ms)
            await_gui(lambda: len(rasters) > len(edges), seconds=5)
            columns = [x for x in range(SIZE[0]) if rasters[-1].pixelColor(x, SIZE[1]//2).alpha() > 200]
            edges.append(columns[0])
    assert edges[1]-edges[0] > SIZE[0]//6


# ---------------------------------------------------------------- redaction boxes that move

def boxes(*frames, **values):
    return dict(redactions=[dict(id='r', kind='solid', start_ms=frames[0][0], end_ms=5000,
                                 keyframes=[dict(t=ms, x=x, y=.2, w=.4, h=.6) for ms, x in frames], **values)])


@pytest.mark.parametrize('puppet', (False, True), ids=('plain', 'puppet'))
@pytest.mark.parametrize('effects', (boxes((0, 0.), (900, .6)), boxes((300, .3)), dict(boxes((0, 0.), (900, .6)), chromaKey=dict(
    enabled=True, color='#00ff00'))), ids=('moving', 'begins later', 'moving, with a key colour'))
def test_a_redaction_box_of_a_still_is_where_the_export_has_it(media, effects, puppet):
    graph = over_film(media, dict(binding(fps=25) if puppet else {}, **effects))
    with installed(lambda purpose: Mirror()) if puppet else nullcontext():
        pictures = [dict(paused=paused(graph, ms, masked=True), playing=playing(graph, ms, masked=True), exported=exported(graph, ms))
                    for ms in TIMES]
    for picture in pictures:
        assert_same(picture)
    assert np.abs(pictures[0]['exported']-pictures[-1]['exported']).mean() > 1


@pytest.mark.parametrize('effects', (boxes((0, 0.), (900, .6)), dict(boxes((0, 0.), (900, .6)), chromaKey=dict(enabled=True, color='#00ff00'))),
                         ids=('box', 'box and key colour'))
def test_one_monitor_of_a_still_moves_its_redaction_box(media, effects):
    """The same scene and the same decoded picture at another time: scrubbing, and playing with nothing to wake the painter."""
    graph = lone(*media, effects)
    for pictures in (paused_at(graph, TIMES, masked=True), playing_at(graph, TIMES, masked=True)[0]):
        for picture, ms in zip(pictures, TIMES):
            assert picture is not None, ms
            assert_same(dict(shown=picture, exported=exported(graph, ms)))


def test_a_box_that_rests_wakes_nobody_and_a_moved_one_is_another_held_picture(media):
    from types import SimpleNamespace
    from twobyteasr.playback.frame_replay import FrameReplay
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    assert [picture is None for picture in playing_at(lone(*media, boxes((0, .3))), TIMES, masked=True, wait=.5)[0]] == [False, True, True, True]
    frame = SimpleNamespace(pts_ms=0, width=4, height=4, pixels=bytes(64))

    def key(effects, ms):
        layer = dict(clip_id='u', one_frame=True, source_ms=ms, effects=effects)
        return FrameReplay().key(dict(layers=[layer], base=True, size=SIZE, display_rect=(0, 0, *SIZE)),
                                 [(VideoCompositionWorker._sample(layer, frame), frame)], ms)
    moves = boxes((0, 0.), (900, .6))
    assert key(moves, 40) != key(moves, 600) and key(moves, 40) == key(moves, 40) is not None
    assert key(boxes((0, .3)), 40) == key(boxes((0, .3)), 600)


def test_static_png_never_tracks_and_freezes_only_the_selected_part(page):
    from twobyteasr.timeline.freeze_frame import is_freeze
    from twobyteasr.timeline.object_masks import Shape
    control = tool_on(page)
    assert control.on_still()
    control.set_tool('rect')
    assert control.commit_shape(Shape.box('rect', (.1,.25,.9,.75)))
    control.track('both')
    assert control.tracking is None
    assert page._freeze_frame_at_playhead()
    await_gui(lambda: len(page.project.video_tracks) == 3, lambda: control.panel.status.text())
    layer = page.project.video_tracks[-1].clips[0]
    picture = next(a for a in page.project.media_pool if a.asset_id == layer.asset_id)
    # One picture, laid down three seconds long and pulled out at will (2026-12-23, ``still_length``); it was one frame.
    from twobyteasr.timeline.still_length import DEFAULT_STILL_MS
    assert is_freeze(picture) and layer.timeline_out_ms - layer.timeline_in_ms == DEFAULT_STILL_MS == 3000
    assert not control.scene.solo_clip
    matte = object_masks.ObjectMask.from_dict(layer.effects[object_masks.EFFECT_KEY][0])
    from twobyteasr.exports.frame_export import decode_frame
    from twobyteasr.playback.masked_picture import masked_picture
    pixels = masked_picture(decode_frame(picture.canonical_source, 0)[0], [matte], 300_000)
    assert pixels.pixelColor(20,60).alpha() == 255
    assert pixels.pixelColor(20,5).alpha() == pixels.pixelColor(120,60).alpha() == 0
