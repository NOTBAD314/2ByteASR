"""Clone stamps (motion workbench M4-1): which picture a stroke copies, in every output and wherever the clips go."""
from __future__ import annotations

import json
import math
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np
import pytest

from tests.layer_parity import FILM_PAINTERS, SIZE, all_painters, clip, graph_of, write_movie, write_picture
from twobyteasr.playback import content_layer, gpu_engine, paint_sources as sources, paint_store as store
from twobyteasr.timeline import content_paint as cp

W, H = SIZE
FRAMES = 25                         # one second, 40 ms each


def numbered(index, size=SIZE):
    """Frame ``index`` in one colour that says so."""
    return np.full((size[1], size[0], 3), (40 + 8 * index, 220 - 6 * index, 90), np.uint8)


def frame_of(rgb):
    """Which frame of the numbered film a colour comes from."""
    return round((int(rgb[0]) - 40) / 8)


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'library_root', lambda: tmp_path / 'library')
    store.forget()
    content_layer.forget()
    yield tmp_path / 'library'
    store.forget()
    content_layer.forget()


@pytest.fixture
def kernel():
    if not store.can('clone'):
        pytest.skip('the engine module is not built, or is one from before clone stamps: python -X utf8 scripts/build_native_engine.py')
    return gpu_engine.module()


@pytest.fixture(scope='module')
def film(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('clone') / 'numbered.mkv', FRAMES, numbered)


def dab_line(number=1, y=135, **over):
    samples = [[(80 + index * 8) * 64, y * 64, 900, 0, 0, 0, 8 if index else 0] for index in range(41)]
    start = dict(id=f's{number}', tool='clone', size=60., hardness=1., offset=[0, 0], seed=number, samples=samples)
    return cp.clean_stroke(dict(start, **over))


def following(film, *strokes, shift=0., rate=1.):
    layer, name = cp.with_media(cp.new_layer(W, H), film, 'asset-film')
    source = dict(media=name, rate=rate, shift_ms=shift)
    return store.set_strokes(layer, 'd1', [dict(stroke, source=source) for stroke in strokes or [dab_line(source=source)]])


def locked(film, ms, **over):
    layer, name = cp.with_media(cp.new_layer(W, H), film)
    source = sources.capture(layer['doc']['media'][name], ms, SIZE)
    return store.set_strokes(cp.new_layer(W, H), 'd1', [dab_line(source=source, **over)])


def shown(layer, ms, size=SIZE):
    """The layer alone as an export gets it: BGRA."""
    blank = (*size, bytes(size[0] * size[1] * 4)), {}
    data = content_layer.frame_bytes(blank, {cp.KEY: layer}, ms)[0][2]
    return np.frombuffer(data, np.uint8).reshape(size[1], size[0], 4)


def copied(layer, ms):
    """Which frame of the numbered film the stroke shows."""
    blue, green, red, alpha = (int(value) for value in shown(layer, ms)[135, 240])
    assert alpha == 255 and blue == 90 and green == 220 - 6 * frame_of((red,))
    return frame_of((red,))


# ---------------------------------------------------------------- the document

def test_documents_without_clone_stamps_are_as_they_were():
    layer = store.set_strokes(cp.new_layer(W, H), 'd1', [cp.clean_stroke(dict(samples=[[0] * 7]))])
    assert set(layer['doc']) == {'version', 'size', 'fps', 'drawings', 'sheet', 'trims'}
    assert set(layer['doc']['drawings'][0]) == {'id', 'name', 'strokes', 'count', 'end_ms'}
    assert cp.clean(json.loads(json.dumps(layer))) == layer


def test_a_following_layer_says_so_and_survives_json(film):
    layer = following(film)
    assert cp.is_animated(layer) and cp.clean(json.loads(json.dumps(layer))) == layer
    assert [cp.moment(layer, ms) for ms in (0., 40., 12345.)] == [0., 40., 12345.]
    (name,) = layer['doc']['media']
    assert layer['doc']['drawings'][0]['media'] == [name] and cp.with_media(layer, film, 'asset-film') == (layer, name)
    still = cp.clean_stroke(dict(dab_line(source=dict(still='0' * 64))))
    assert not cp.is_animated(cp.with_strokes(layer, 'd1', 'a' * 64, [still]))
    with pytest.raises(ValueError, match='源素材'):
        cp.with_strokes(cp.new_layer(W, H), 'd1', 'a' * 64, [dab_line(source=dict(media=name))])


@pytest.mark.parametrize('broken', [
    dict(media=[]), dict(media={'m1': {}}), dict(media={'m 1': dict(path='x')}), dict(media={'m1': dict(path=3)}),
    dict(drawings=[dict(id='d1', strokes='a' * 64, media=['gone'])]), dict(drawings=[dict(id='d1', strokes='a' * 64, media=5)])])
def test_broken_documents_are_no_layer(broken):
    value = cp.new_layer(W, H)
    value = dict(value, doc=dict(value['doc'], **broken))
    assert cp.layer_of({cp.KEY: value}) is None or not broken.get('media')


@pytest.mark.parametrize('broken', [dict(source=None), dict(source={}), dict(source=dict(still='x')), dict(offset=[1]), dict(offset=[.5, 0]),
                                    dict(offset=[0, 9_000_000]), dict(blend='erase'), dict(preset='x'), dict(source=dict(media='a b'))])
def test_broken_strokes_are_refused(broken):
    with pytest.raises(ValueError):
        dab_line(**dict(dict(source=dict(still='0' * 64)), **broken))


def test_the_moment_follows_both_clips():
    """What the source clip shows at the same project time, whatever the two were cut and stretched to."""
    paint = SimpleNamespace(source_in_ms=500, timeline_in_ms=2000, playback_rate=2.)
    film_clip = SimpleNamespace(source_in_ms=10_000, timeline_in_ms=1000, playback_rate=.5)
    source = cp.follow('m1', paint, film_clip, offset_ms=-40)
    for project_ms in (2000, 2750, 9000):
        paint_source = 500 + (project_ms - 2000) * 2.
        assert math.isclose(cp.media_ms(source, paint_source), 10_000 + (project_ms - 1000) * .5 - 40, abs_tol=1e-3)


def test_an_old_kernel_says_so(monkeypatch):
    class Old:
        render_paint = begin_stroke = brush_registered = stroke_registered = staticmethod(lambda *_: False)
    monkeypatch.setattr(gpu_engine, 'module', lambda: Old)
    stroke = dab_line(source=dict(still='0' * 64))
    with pytest.raises(RuntimeError, match='仿制图章'):
        store.stroke_key(stroke)
    with pytest.raises(RuntimeError, match='仿制图章'):
        store.begin_stroke(cp.new_layer(W, H), 0, dict(stroke, samples=[]))


# ---------------------------------------------------------------- pixels

def test_a_locked_stroke_shows_one_frame_and_a_following_one_the_film(kernel, film):
    assert [copied(locked(film, 400.), ms) for ms in (0, 400, 900)] == [10, 10, 10]
    layer = following(film)
    assert [copied(layer, ms) for ms in (0, 40, 39, 400, 960, 80, 399.6, 5000)] == [0, 1, 0, 10, 24, 2, 10, 24]
    assert [copied(following(film, shift=200., rate=2.), ms) for ms in (0, 100, 300)] == [5, 10, 20]
    assert [copied(following(film, shift=-400.), ms) for ms in (0, 400, 480)] == [0, 0, 2]
    # A time rounded to a millisecond is the frame it was rounded from.
    assert copied(following(film, rate=1 / 3), 119.7) == 1


def test_a_film_with_long_groups_is_read_exactly_in_any_order(kernel, film, tmp_path):
    """H.264 with B-frames and one keyframe: every frame must come from decoding on from far before."""
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess
    packed = tmp_path / 'packed.mp4'
    run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-y', '-i', str(film), '-c:v', 'libx264', '-preset', 'veryfast', '-bf', '3',
                           '-g', '250', '-crf', '6', '-pix_fmt', 'yuv420p', str(packed)], purpose='clone fixture', check=True, timeout=60)
    layer = following(packed)
    order = [7, 8, 9, 3, 24, 0, 23, 12, 11, 10, 24, 1]
    found = [frame_of((int(shown(layer, index * 40)[135, 240, 2]),)) for index in order]
    assert found == order


def test_an_animation_is_followed_too(kernel, tmp_path):
    from PIL import Image
    images = [Image.new('RGB', (W // 2, H // 2), (40 + 8 * index, 10, 90)) for index in range(6)]
    images[0].save(tmp_path / 'six.gif', save_all=True, append_images=images[1:], duration=100, loop=0)
    layer = following(tmp_path / 'six.gif')
    assert [frame_of((int(shown(layer, ms)[135, 240, 2]),)) for ms in (0, 99, 100, 250, 599, 600)] == [0, 0, 1, 2, 5, 0]


def test_locked_and_following_have_the_same_bytes(kernel, film):
    assert (shown(locked(film, 400.), 0) == shown(following(film), 400)).all()


def test_the_offset_and_what_lies_outside(kernel, tmp_path):
    picture = write_picture(tmp_path / 'source.png', SIZE, transform=lambda rgba: np.dstack([
        np.tile(np.arange(W) % 256, (H, 1)), np.tile(np.arange(H)[:, None] % 256, (1, W)), np.full((H, W), 7), np.full((H, W), 255)]).astype(np.uint8))
    for point, start in (((100., 40.), (80., 135.)), ((12.5, 200.), (80., 135.))):
        offset = cp.clone_offset(point, start)
        drawn = shown(locked(picture, 0, offset=offset), 0)
        blue, green, red, alpha = drawn[135, 200].astype(int)
        expected = 200 + (point[0] - 80), 135 + (point[1] - 135)
        assert (alpha, blue) == (255, 7) and abs(red - expected[0]) <= 1 and abs(green - expected[1]) <= 1
    assert shown(locked(picture, 0, offset=cp.clone_offset((400., 135.), (80., 135.))), 0)[135, 300, 3] == 0


def test_the_source_is_fitted_to_the_layer_and_keeps_its_proportions(kernel, tmp_path):
    tall = write_movie(tmp_path / 'tall.mkv', 3, lambda index: numbered(index, (64, 128)))
    drawn = shown(locked(tall, 0), 0)                       # 64 × 128 in 480 × 270: 135 wide, in the middle
    assert drawn[135, 240, 3] == 255 and drawn[135, 120, 3] == 0 and drawn[135, 360, 3] == 0
    assert 130 <= (drawn[135, :, 3] > 128).sum() <= 137


def test_opacity_build_up_locked_alpha_and_a_brush_tip(kernel, film):
    whole = shown(locked(film, 0), 0)[135, 240]
    assert abs(int(shown(locked(film, 0, opacity=.5), 0)[135, 240, 3]) - 128) <= 1 and whole[3] == 255
    chalk = next(entry['preset'] for entry in store.bundled_brushes() if entry['id'] == 'chalk')
    textured = shown(locked(film, 0, preset=chalk, size=30.), 0)
    assert len(np.unique(textured[..., 3])) > 30 and abs(int(textured[textured[..., 3] > 250][0][2]) - 40) <= 1
    layer = locked(film, 0)
    sha = layer['doc']['drawings'][0]['strokes']
    over = cp.clean_stroke(dict(store.get_strokes(sha)[0], id='s2', blend='lock_alpha', offset=[0, 0]))
    assert (shown(store.set_strokes(layer, 'd1', [over]), 0) == 0).all()


def test_it_is_written_on_like_any_stroke(kernel, film):
    layer = following(film, dab_line(source=dict(media='m'), duration='write_on', t0=0.))
    early, late = shown(layer, 160), shown(layer, 900)
    assert early[135, 100, 3] == 255 and early[135, 350, 3] == 0 and late[135, 350, 3] == 255
    assert [frame_of((int(picture[135, 100, 2]),)) for picture in (early, late)] == [4, 22]


def test_threads_and_a_cleared_cache_get_the_same_bytes(kernel, film):
    layer = following(film, *(dab_line(number, 40 + number * 40, source=dict(media='m')) for number in range(5)))
    moments = [0, 200, 520, 880]
    expected = {ms: shown(layer, ms).tobytes() for ms in moments}
    store.forget()
    kernel.forget_strokes()
    content_layer.forget()
    good, wrong = [], []

    def work(index):
        for turn in range(4):
            ms = moments[(index + turn) % 4]
            (good if shown(layer, ms).tobytes() == expected[ms] else wrong).append(ms)
    threads = [threading.Thread(target=work, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(good) == 16 and not wrong


def test_under_the_pen_it_is_the_stored_stroke(kernel, film):
    base = following(film, dab_line(source=dict(media='m'), offset=[640, 0]))
    (name,) = base['doc']['media']
    brush = dict(tool='clone', size=44., hardness=.3, offset=[-1000, 330], source=dict(media=name, rate=1., shift_ms=80.), opacity=.8, seed=4)
    for target, media in ((base, None), (cp.new_layer(W, H), base['doc']['media'])):
        live = store.begin_stroke(target, 400, brush, layout='bgra_straight', media=media)
        for at in range(0, 60, 3):
            live.add([(60 + (at + k) * 5., 120 + 50 * math.sin((at + k) / 8), .6, 0., 0., 0., (at + k) * 8.) for k in range(3)])
        _box, stroke = live.finish()
        whole = target if media is None else dict(target, doc=dict(target['doc'], media=media))
        assert shown(store.add_stroke(whole, 'd1', stroke), 400).tobytes() == bytes(live.picture)


def test_at_most_so_much_memory_and_still_right(kernel, film, monkeypatch):
    monkeypatch.setattr(sources, 'BUDGET', 3 * W * H * 4)
    layer = following(film)
    for index in (0, 5, 9, 1, 20, 5, 24, 0):
        assert copied(layer, index * 40) == index
        assert kernel.paint_stats()['picture_bytes'] <= sources.BUDGET
    # One picture may need more than that at once: each stroke its own moment.
    many, name = cp.with_media(cp.new_layer(W, H), film)
    many = store.set_strokes(many, 'd1', [dab_line(number, 20 + number * 40, source=dict(media=name, rate=1., shift_ms=number * 120.))
                                          for number in range(6)])
    drawn = shown(many, 0)
    assert [frame_of((int(drawn[20 + number * 40, 240, 2]),)) for number in range(6)] == [0, 3, 6, 9, 12, 15]


# ---------------------------------------------------------------- all outputs

@pytest.fixture
def stack(tmp_path, film):
    """The numbered film below, a clear picture with the layer above it."""
    clear = write_picture(tmp_path / 'clear.png', SIZE, transform=lambda rgba: rgba * 0)
    other = write_movie(tmp_path / 'plain.mkv', FRAMES, lambda index: np.full((H, W, 3), 12, np.uint8))

    def graph(layer, **values):
        return graph_of(other, [clip('film'), clip('drawn', {cp.KEY: layer}, asset_id='clear', **values)], pictures={'clear': clear})
    return graph


@pytest.mark.parametrize('how', ['locked', 'following'])
def test_every_output_copies_the_same_frame(kernel, film, stack, how):
    layer = locked(film, 520.) if how == 'locked' else following(film, shift=80.)
    for ms in (0, 200, 440, 680, 840):
        pictures = all_painters(stack(layer), ms, FILM_PAINTERS)
        wanted = 13 if how == 'locked' else ms // 40 + 2
        for name, picture in pictures.items():
            assert frame_of(picture[135, 240]) == wanted, (name, ms)
            assert (picture == pictures['exported']).all(), (name, ms)
            assert tuple(picture[20, 20]) == (12, 12, 12)


def test_a_real_export_has_the_right_frame_at_five_times(kernel, film, stack, tmp_path):
    """M4-1: a file on disk, one locked and one following stroke."""
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.system.platform_media import ffmpeg_tool
    layer, name = cp.with_media(cp.new_layer(W, H), film)
    still = sources.capture(layer['doc']['media'][name], 280., SIZE)
    layer = store.set_strokes(layer, 'd1', [dab_line(1, 60, source=still), dab_line(2, 200, source=dict(media=name, rate=1., shift_ms=40.))])
    graph = stack(layer)
    output = tmp_path / 'out.mkv'
    job = RenderJob(graph['media_pool'][0]['canonical_source'], '', str(output),
                    RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=25, quality=0,
                                   pixel_format='yuv444p'), start_seconds=0., duration_seconds=1., video_graph=graph)
    run_render_job(ffmpeg_tool(), job)
    with av.open(str(output)) as container:
        frames = [frame.to_ndarray(format='rgb24') for frame in container.decode(video=0)]
    assert len(frames) == 25
    paused = {ms: all_painters(graph, ms, dict(paused=FILM_PAINTERS['paused']))['paused'] for ms in (0, 200, 480, 720, 920)}
    for ms, preview in paused.items():
        picture = frames[ms // 40].astype(int)
        assert frame_of(picture[60, 240]) == 7 and frame_of(picture[200, 240]) == ms // 40 + 1, ms
        assert np.abs(picture - preview).max() <= 4, ms             # the file's own Y'CbCr rounding


# ---------------------------------------------------------------- where the clips go

def test_moving_trimming_and_deleting_the_source_clip_change_nothing(kernel, film, stack):
    """The stroke names the file and the moments, not the clip."""
    layer = following(film)
    with_film = stack(layer)
    without = dict(with_film, video_tracks=[with_film['video_tracks'][1]])
    moved = json.loads(json.dumps(with_film))
    moved['video_tracks'][0]['clips'][0].update(source_in_ms=200, timeline_out_ms=700)
    for graph in (with_film, without, moved):
        assert frame_of(FILM_PAINTERS['exported'](graph, 400)[135, 240]) == 10


def test_both_halves_of_a_split_go_on(kernel, film, stack):
    layer = following(film)
    graph = stack(layer, source_in_ms=600, source_out_ms=1000, timeline_in_ms=600, timeline_out_ms=1000)     # the second half
    for ms in (600, 800):
        assert {frame_of(picture[135, 240]) for picture in all_painters(graph, ms, FILM_PAINTERS).values()} == {ms // 40}


def test_a_nest_shows_it_and_is_drawn_anew_when_the_file_is_another(kernel, film, stack, tmp_path, monkeypatch):
    from twobyteasr.exports import nested_render
    monkeypatch.setattr(nested_render, 'renders_root', lambda: tmp_path / 'nests')
    graph = dict(stack(following(film)), transparent=True)
    record = nested_render.render_graph(graph)
    with av.open(record['path']) as container:
        frames = [frame.to_ndarray(format='rgb24') for frame in container.decode(video=0)]
    assert [frame_of(frames[index][135, 240]) for index in (0, 7, 20)] == [0, 7, 20]
    copy = shutil.copyfile(film, tmp_path / 'other.mkv')
    assert nested_render.picture_path(dict(stack(following(copy)), transparent=True)) != nested_render.picture_path(graph)


# ---------------------------------------------------------------- files

def test_a_missing_film_leaves_the_stroke_out_and_stops_an_export(kernel, film, tmp_path, stack):
    gone = tmp_path / 'gone.mkv'
    shutil.copyfile(film, gone)
    layer = following(gone, dab_line(1, 60, source=dict(media='m')))
    (name,) = layer['doc']['media']
    plain = cp.clean_stroke(dict(id='ink', color='#ffffff', size=20., samples=[[640 * k, 200 * 64, 900, 0, 0, 0, 8] for k in range(20)]))
    layer = store.add_stroke(layer, 'd1', plain)
    still = store.add_stroke(layer, 'd1', dab_line(3, 235, source=sources.capture(layer['doc']['media'][name], 0, SIZE), size=20.))
    assert not sources.missing(still)
    store.forget()                                          # closes the decoder
    content_layer.forget()
    gone.unlink()
    for painter in ('paused', 'playing', 'snapshot'):
        picture = FILM_PAINTERS[painter](stack(still), 200)
        assert tuple(picture[60, 240]) == (12, 12, 12) and picture[200, 100].min() > 240, painter
        assert frame_of(picture[235, 240]) == 0, painter                         # the locked one does not need the file
    assert content_layer.frame_key({cp.KEY: still}, 200)[0] == 'failed'          # nothing incomplete is kept
    with pytest.raises(content_layer.Unavailable, match='gone.mkv'):
        shown(still, 200)
    assert sources.missing(still) == [str(gone)]
    moved = shutil.copyfile(film, tmp_path / 'elsewhere.mkv')
    sources.know([dict(asset_id='asset-film', canonical_source=str(moved))])     # relinked in the project
    assert shown(still, 200)[60, 240, 3] == 255 and not sources.missing(still)
    # linked to another file while the old one is still there: the stamp follows its asset, as the clips do
    shutil.copyfile(film, gone)
    sources.know([dict(asset_id='asset-film', canonical_source=str(gone))])
    assert sources.locate(still['doc']['media'][name]).path == str(gone)
    sources.know([dict(asset_id='asset-film', canonical_source=str(moved))])
    assert sources.locate(still['doc']['media'][name]).path == str(moved)


def test_a_file_that_is_no_film_is_said_once(kernel, tmp_path):
    broken = tmp_path / 'broken.mkv'
    broken.write_bytes(b'not a film' * 100)
    with pytest.raises(content_layer.Unavailable, match='broken.mkv'):
        shown(following(broken), 0)


def test_locked_pictures_go_along_with_the_project(kernel, film, library, tmp_path, monkeypatch):
    layer = locked(film, 400.)
    for number in range(20):                                # the clone stroke is in a block by now
        layer = store.add_stroke(layer, 'd1', cp.clean_stroke(dict(id=f'i{number}', samples=[[0] * 7])))
    sha = layer['doc']['drawings'][0]['strokes']
    assert [name for name in store.files_of(sha) if name.endswith('.png')]
    payload = {'video_tracks': [{'clips': [{'effects': {cp.KEY: layer}}]}], 'media_pool': []}
    target = tmp_path / 'project' / 'p.2byteproj'
    target.parent.mkdir()
    assert store.export_for_save(payload, target) == []
    before = shown(layer, 0).tobytes()
    monkeypatch.setattr(store, 'library_root', lambda: tmp_path / 'second-computer')
    store.forget()
    content_layer.forget()
    store.adopt_for_open(payload, target)
    shutil.rmtree(target.parent)
    assert shown(layer, 0).tobytes() == before


def test_a_damaged_locked_picture_is_not_drawn(kernel, film, library):
    layer = locked(film, 400.)
    (path,) = library.glob('*.png')
    path.write_bytes(path.read_bytes()[:-20] + b'x' * 20)
    store.forget()
    content_layer.forget()
    with pytest.raises(content_layer.Unavailable, match='损坏'):
        shown(layer, 0)


def test_a_drawn_layer_can_be_a_locked_source(kernel):
    ink = cp.clean_stroke(dict(id='ink', color='#20c060', size=80., samples=[[640 * k, 135 * 64, 1000, 0, 0, 0, 8] for k in range(48)]))
    drawn = {cp.KEY: store.set_strokes(cp.new_layer(W, H), 'd1', [ink])}
    layer = store.set_strokes(cp.new_layer(W, H), 'd1', [dab_line(source=sources.capture_layer(drawn, 0, SIZE))])
    assert tuple(shown(layer, 0)[135, 240]) == (0x60, 0xc0, 0x20, 255)


# ---------------------------------------------------------------- the GUI thread

class Watcher:
    def __init__(self):
        self.told = threading.Event()

    def ready(self):
        self.told.set()


def test_the_gui_thread_never_decodes_and_corrects_itself(kernel, film, monkeypatch):
    from PySide6.QtGui import QImage
    layer, watcher, here = following(film), Watcher(), threading.get_ident()
    real, decoded_on = sources._load, []

    def slow(*asked):
        decoded_on.append(threading.get_ident())
        time.sleep(.15)
        return real(*asked)
    monkeypatch.setattr(sources, '_load', slow)
    clear = QImage(W, H, QImage.Format.Format_ARGB32)
    clear.fill(0)
    effects = {cp.KEY: layer}

    def look(ms):
        picture = content_layer.layer_picture(clear, effects, ms)
        colour = picture.pixelColor(240, 135)
        return frame_of((colour.red(),)) if colour.alpha() else None
    sources.watch(watcher.ready)
    try:
        started = time.perf_counter()
        assert look(400) is None and time.perf_counter() - started < .12         # nothing yet
        assert content_layer.frame_key(effects, 400)[0] == 'failed'
        assert watcher.told.wait(5) and look(400) == 10
        assert content_layer.frame_key(effects, 400)[0] != 'failed'
        watcher.told.clear()
        for ms in (440, 480, 520, 800):                                          # a drag: the last good one meanwhile
            assert look(ms) == 10
        deadline = time.monotonic() + 5
        while look(800) != 20 and time.monotonic() < deadline:
            time.sleep(.02)
        assert look(800) == 20 and len(decoded_on) <= 4 and here not in decoded_on
        assert copied(layer, 120) == 3                                           # an export on this very thread waits
        assert decoded_on[-1] == here
    finally:
        sources.unwatch(watcher.ready)
    assert look(160) == 4


def test_decoders_are_closed_when_nobody_needs_them(kernel, film, tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'IDLE_SECONDS', .2)
    own = Path(shutil.copyfile(film, tmp_path / 'own.mkv'))
    assert copied(following(own), 200) == 5 and sources._idle
    deadline = time.monotonic() + 5
    while sources._idle and time.monotonic() < deadline:
        time.sleep(.05)
    assert not sources._idle
    own.unlink()                                            # Windows refuses this while a file is open
