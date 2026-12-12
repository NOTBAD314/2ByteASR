"""Several frames of an export painted side by side (motion workbench M5-2): the bytes of one painter, in order."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from contextlib import closing  # noqa: E402
from fractions import Fraction  # noqa: E402
from pathlib import Path  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import FPS, SIZE, clip, graph_of, write_movie, write_picture  # noqa: E402
from tests.test_clip_matte_paint import gives, uses  # noqa: E402
from twobyteasr.exports import effect_frames, frame_crew  # noqa: E402
from twobyteasr.playback import content_layer  # noqa: E402
from twobyteasr.timeline import content_shapes as shapes, content_text as text, layer3d  # noqa: E402

needs_kernel = pytest.mark.skipif(content_layer.module() is None, reason='the kernel is not built here')


# ---------------------------------------------------------------- the order of things

def run(count, indices, read=lambda index: index, paint=lambda number, frame: (number, frame), over=None):
    return frame_crew.ordered(indices, read, paint, count, over or threading.Event())


@pytest.mark.parametrize('count', [1, 2, 5])
def test_frames_come_back_in_order_whatever_takes_longest(count):
    busy, most, lock = [0], [0], threading.Lock()
    readers, read = set(), []

    def reading(index):
        readers.add(threading.get_ident())
        read.append(index)
        return index

    def painting(number, frame):
        with lock:
            busy[0] += 1
            most[0] = max(most[0], busy[0])
        time.sleep(.02 if number % 3 == 0 else .001)
        with lock:
            busy[0] -= 1
        return number, frame
    indices = [7, 3, 11, 12, 13, 40, 41, 2, 90, 91, 92, 93]
    assert list(run(count, indices, reading, painting)) == list(enumerate(indices))
    assert read == indices and len(readers) == 1, 'a film is read in order by one thread'
    assert most[0] <= count and (count == 1 or most[0] > 1)
    assert list(run(count, [])) == []


@pytest.mark.parametrize('count', [1, 3])
@pytest.mark.parametrize('where', ['read', 'paint'])
def test_what_goes_wrong_is_raised_in_its_turn(count, where):
    def fails(value):
        if value == 4:
            raise ValueError('four')
        return value
    made = run(count, range(9), fails if where == 'read' else lambda index: index,
               (lambda number, frame: fails(number)) if where == 'paint' else lambda number, frame: number)
    got = []
    with pytest.raises(ValueError, match='four'):
        for value in made:
            got.append(value)
    assert got == [0, 1, 2, 3]


def test_frames_nobody_wants_are_not_painted():
    over, painted = threading.Event(), []

    def painting(number, frame):
        for _ in range(200):
            if over.is_set():
                raise InterruptedError
            time.sleep(.005 if number else 0)
        painted.append(number)
        return number
    frames = run(3, range(1000), paint=painting, over=over)
    assert next(frames) == 0
    began = time.perf_counter()
    frames.close()
    assert over.is_set() and time.perf_counter()-began < 1. and painted == [0]


def test_how_many_painters(monkeypatch):
    from twobyteasr.system import memory_budget
    status = dict(available=64*1024**3)
    monkeypatch.setattr(memory_budget, 'memory_status', lambda: status)
    monkeypatch.setattr(frame_crew.os, 'cpu_count', lambda: 10)
    hd = dict(width=1920, height=1080)
    assert frame_crew.painters(hd, 3) == 1, 'a cache or a nest drawn while somebody edits'
    assert frame_crew.painters(dict(hd, crew=1), 3) == 5
    assert frame_crew.painters(dict(hd, crew=3), 3) == 1, 'three exports share the computer'
    monkeypatch.setattr(frame_crew.os, 'cpu_count', lambda: 32)
    assert frame_crew.painters(dict(hd, crew=1), 3) == frame_crew.MOST
    assert frame_crew.painters(dict(hd, crew=1), 60) < frame_crew.MOST, 'every layer is a picture in memory'
    status['available'] = 1024**3
    assert frame_crew.painters(dict(width=3840, height=2160, crew=1), 3) == 1
    assert frame_crew.busiest([]) == 0
    rows = [(0, 100), (50, 150), (100, 200), (60, 70)]
    assert frame_crew.busiest([dict(timeline_in_ms=a, timeline_out_ms=b) for a, b in rows]) == 3


# ---------------------------------------------------------------- the same bytes

@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('crew')
    blank = folder/'blank.png'
    Image.new('RGBA', SIZE, (0, 0, 0, 0)).save(blank)
    return write_movie(folder/'film.mkv'), dict(s=blank, p=write_picture(folder/'picture.png'))


def key(*rows):
    return [[ms, value, 'ease-in-out'] for ms, value in rows]


def star(shutter=0., **item):
    layer = shapes.clean(dict(kind='shape', doc=dict(version=1, size=list(SIZE), shutter=shutter, items=[
        dict(dict(id='a', paths=[dict(type='ellipse', cx=200, cy=120, rx=60, ry=40)], fill=dict(color='#ff7a3c'),
                  stroke=dict(on=True, color='#ffffff', width=6., glow=8.),
                  keys={'trim.end': key((0, 0.), (900, 1.))}), **item)])))
    return {content_layer.KEY: layer}


def title():
    layer = text.new_layer(*SIZE, '画面 Motion')
    mover = text.clean_animator(dict(id='a', on=True, range={}, props=dict(y=0), keys=dict(y=key((0, 60.), (800, 0.)))), 1)
    return {content_layer.KEY: text.clean(dict(layer, doc=dict(layer['doc'], animators=[mover])))}


def moving(**effects):
    return dict(effects, video_keyframes=dict(position_x=key((0, .3), (900, .7)), rotation=key((0, 0.), (900, 40.))))


def cut(use, **more):
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    mask = ObjectMask.new(0, Shape.box('ellipse', (.2, .15, .8, .85)), 5000)
    from dataclasses import replace
    return replace(mask, use=use, **more).to_dict()


GRADE = dict(version=1, exposure=.3, contrast=.2, saturation=.4)
GLOW = dict(id='glow_pro', instance='g', enabled=True, params={})
BLUR = dict(id='gaussian_blur', instance='b', enabled=True, params={})


def dense(movie):
    """What the painters of a film meet: films, stills, drawings, masks, grades, effects, blends, adjustments."""
    return [
        clip('film', dict(object_masks=[cut('mosaic'), cut('foreground')], colorGradeV1=GRADE)),
        clip('late', moving(fxStack=[dict(id='datamosh', instance='d', enabled=True, params={})], object_masks=[cut('cutout', above_text=True)]),
             dict(scale_x=.5, scale_y=.5), timeline_in_ms=200, timeline_out_ms=800, source_in_ms=100, source_out_ms=700),
        clip('still', dict(chromaKey=dict(enabled=True, color='#00FF00', similarity=.3, smoothness=.1), crop=dict(left=10, top=5)), dict(scale_x=.4, scale_y=.4),
             asset_id='p', source_out_ms=1000),
        clip('star', moving(**star(), fxStack=[GLOW]), asset_id='s'),
        clip('fast', dict(star(180.), blendMode='screen', video_keyframes=dict(position_x=key((0, .2), (500, .9)))), asset_id='s',
             playback_rate=2., source_out_ms=2000),
        clip('title', dict(title(), fxStack=[BLUR], colorGradeV1=GRADE), asset_id='s'),
        clip('over', dict(fxLayer='adjustment', colorAdjustment=True, colorGradeV1=dict(version=1, exposure=-.2), fxStack=[BLUR]),
             dict(opacity=.6), asset_id='s'),
    ]


def painted(graph, *, crew, indices, protect=True, **plan):
    from copy import deepcopy
    from twobyteasr.exports.export_media import probe_media
    from twobyteasr.exports.video_export import export_tracks
    from twobyteasr.media.animated_gif import is_frame_image
    graph = dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']))
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    clips = [dict(item, track_id=track['id']) for track in graph['video_tracks'] for item in track['clips']]
    plan = dict(dict(width=SIZE[0], height=SIZE[1], fps=Fraction(FPS), start=Fraction(0), clips=clips, assets=assets, indexes={},
                     crew=crew), **plan)
    for item in clips:
        path = str(Path(assets[item['asset_id']]['canonical_source']).resolve())
        if is_frame_image(path):
            plan['indexes'][path] = probe_media(None, path)
    made = []
    with closing(effect_frames.keyed_frames(plan, graph, protect, None, indices)) as frames:
        for picture, guard in frames:
            made.append((bytes(picture.constBits()), guard and bytes(guard.constBits())))
            if len(made) % 5 == 1:          # the encoder may still hold a picture, or write its guard into it
                np.frombuffer(picture.bits(), np.uint8)[...] = 7
    return made


@pytest.fixture
def three(monkeypatch):
    """Three painters on any computer."""
    used = []

    def painters(plan, layers):
        used.append(3 if plan.get('crew') else 1)
        return used[-1]
    monkeypatch.setattr(frame_crew, 'painters', painters)
    return used


@needs_kernel
def test_a_dense_film_has_the_bytes_of_one_painter(media, three):
    movie, pictures = media
    graph = graph_of(movie, dense(movie), pictures=pictures, canvas_background=dict(mode='blur'))
    indices = [*range(0, 14), 17, 20, 21, 24]
    alone, together = (painted(graph, crew=crew, indices=indices) for crew in (0, 1))
    assert three == [1, 3] and len(alone) == len(indices)
    for index, one, other in zip(indices, alone, together):
        assert one[0] == other[0], ('picture', index)
        assert (one[1] is None) == (other[1] is None) and one[1] == other[1], ('guard', index)
    assert len({picture for picture, _ in alone}) == len(set(indices)), 'every frame is another picture'
    assert any(guard for _, guard in alone)


@needs_kernel
@pytest.mark.parametrize('kind', ['3D', 'matte'])
def test_frames_with_3d_layers_or_mattes_keep_to_one_painter(media, kind, monkeypatch):
    """Their layers are drawn side by side instead."""
    movie, pictures = media
    if kind == '3D':
        rows = [clip('film'), clip('a', dict(star(), **{layer3d.KEY: dict(enabled=True, rotate_y=30.)}), asset_id='s'), clip('b', title(), asset_id='s')]
    else:
        rows = [clip('film'), clip('a', dict(star(), **uses('m')), asset_id='s'), clip('b', dict(title(), **gives('m')), asset_id='s')]
    graph = graph_of(movie, rows, pictures=pictures)
    counts, real = [], frame_crew.ordered
    monkeypatch.setattr(frame_crew, 'ordered', lambda *values: counts.append(values[3]) or real(*values))
    drawers, frame_bytes = set(), content_layer.frame_bytes

    def noted(*values, **named):
        drawers.add(threading.current_thread().name.rsplit('_', 1)[0])
        return frame_bytes(*values, **named)
    monkeypatch.setattr(content_layer, 'frame_bytes', noted)
    alone = painted(graph, crew=0, indices=range(6))
    assert drawers == {'effect-decode'}
    drawers.clear()
    together = painted(graph, crew=1, indices=range(6))
    assert drawers == {'effect-layers'} and counts == [1, 1]
    assert alone == together and len({picture for picture, _ in alone}) == 6


@needs_kernel
def test_layers_that_read_films_are_drawn_in_order(media, three, monkeypatch):
    movie, pictures = media
    graph = graph_of(movie, [clip('film'), clip('a', star(), asset_id='s')], pictures=pictures)
    seen, frame_bytes = [], content_layer.frame_bytes

    def noted(result, effects, source_ms, **named):
        if content_layer.has_content(effects):
            seen.append((threading.current_thread().name, source_ms))
        return frame_bytes(result, effects, source_ms, **named)
    monkeypatch.setattr(content_layer, 'frame_bytes', noted)
    monkeypatch.setattr(content_layer, 'reads_films', content_layer.has_content)
    painted(graph, crew=1, indices=range(8))
    assert {name for name, _ in seen} == {'effect-decode_0'} and [ms for _, ms in seen] == [index*1000/FPS for index in range(8)]


def test_only_a_paint_layer_reads_films():
    assert not content_layer.reads_films({}) and not content_layer.reads_films(star()) and not content_layer.reads_films(title())
    assert content_layer.reads_films({content_layer.KEY: dict(kind='paint')})


@needs_kernel
def test_frames_drawn_without_a_layer_are_counted_in_their_turn(media, three, monkeypatch):
    movie, pictures = media
    graph = graph_of(movie, [clip('film'), clip('a', star(), asset_id='s')], pictures=pictures)
    frame_bytes = content_layer.frame_bytes
    monkeypatch.setattr(content_layer, 'frame_bytes', lambda result, effects, source_ms, **named: (
        result if round(source_ms*FPS/1000) in (2, 5) else frame_bytes(result, effects, source_ms, **named)))
    threads = []
    made = painted(graph, crew=1, indices=range(8), picture_fallback=lambda: threads.append(threading.get_ident()))
    assert len(made) == 8 and threads == [threading.get_ident()]*2


@needs_kernel
def test_a_film_left_early_or_cancelled_lets_go(media, three):
    movie, pictures = media
    graph = graph_of(movie, dense(movie), pictures=pictures)
    stop = threading.Event()
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    clips = [dict(item, track_id=track['id']) for track in graph['video_tracks'] for item in track['clips']]
    plan = dict(width=SIZE[0], height=SIZE[1], fps=Fraction(FPS), start=Fraction(0), clips=clips, assets=assets, indexes={}, crew=1)
    frames = effect_frames.keyed_frames(plan, graph, False, stop.is_set, range(25))
    next(frames)
    frames.close()
    assert not [thread.name for thread in threading.enumerate() if thread.name.startswith('effect-')]
    frames = effect_frames.keyed_frames(plan, graph, False, stop.is_set, range(25))
    next(frames)
    stop.set()
    with pytest.raises(InterruptedError):
        list(frames)
    assert not [thread.name for thread in threading.enumerate() if thread.name.startswith('effect-')]


CHILD = '''
import builtins, sys, time
sys.path.insert(0, {root!r})
from fractions import Fraction
from twobyteasr.exports import effect_frames, frame_crew
frame_crew.painters = lambda plan, layers: 6
from tests.layer_parity import SIZE, clip, graph_of
graph = graph_of({movie!r}, [clip('one'), clip('two', dict(), dict(scale_x=.5, scale_y=.5))])
clips = [dict(item, track_id=track['id']) for track in graph['video_tracks'] for item in track['clips']]
plan = dict(width=SIZE[0], height=SIZE[1], fps=Fraction(25), start=Fraction(0), clips=clips,
            assets={{row['asset_id']: row for row in graph['media_pool']}}, indexes={{}}, crew=1)
found = builtins.__import__


def slowly(name, *values):
    if name == 'os':                # PySide's own look-up is one of them
        time.sleep(.4)
    return found(name, *values)


builtins.__import__ = slowly
print(sum(1 for _ in effect_frames.keyed_frames(plan, graph, False, None, range(24))))
'''


def test_painters_in_a_fresh_process_do_not_wait_for_each_other(media):
    """PySide looks up ``os.PathLike`` at the first ``QImage(picture)``: two threads at once never came back."""
    root = str(Path(__file__).resolve().parents[1])
    child = subprocess.Popen([sys.executable, '-X', 'utf8', '-c', CHILD.format(root=root, movie=str(media[0]))], text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'))
    try:
        said, wrong = child.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        import psutil
        for process in [*psutil.Process(child.pid).children(recursive=True), child]:
            process.kill()
        pytest.fail('the painters wait for each other')
    assert said.split() == ['24'], wrong[-2000:]
