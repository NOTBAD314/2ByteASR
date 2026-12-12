"""Draw one layer stack with each of the four painters and hand back RGB arrays.

Paused monitor, playback thread, colour snapshot and film export each paint on their own. The
media is lossless and the canvas has the snapshot's size, so the four can be compared pixel by
pixel.
"""
import threading
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

SIZE = 480, 270
FPS = 25


def pattern(index=0, size=SIZE):
    """Smooth colour with hard blocks: shows shifts, mirrored sides and blur."""
    width, height = size
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    rgb = np.stack([40+170*x, 40+170*y, 200-120*x*y], -1)
    rgb[height//5:height//3, width//6:width//3] = (250, 240, 60)
    rgb[height//2:height*3//4, width*3//5:width*4//5] = (20, 60+index*2 % 120, 30)
    return rgb.astype(np.uint8)


def write_movie(path, frames=25, picture=pattern):
    with av.open(str(path), 'w') as output:
        stream = output.add_stream('ffv1', rate=FPS)
        first = picture(0)
        stream.width, stream.height = first.shape[1], first.shape[0]
        stream.pix_fmt = 'bgr0'
        for index in range(frames):
            output.mux(stream.encode(av.VideoFrame.from_ndarray(picture(index), format='rgb24')))
        output.mux(stream.encode())
    return path


def write_picture(path, size=(160, 120), *, transform=None):
    """An RGBA PNG: an 8-pixel transparent margin, an asymmetric block top left (a mirror or a shift
    moves it), a pure green (0, 255, 0) block bottom right. ``transform`` (RGBA array -> RGBA array)
    writes the same picture already changed, as a reference."""
    from PIL import Image
    width, height = size
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    rgba = np.stack([60+150*x, 30+70*y, 210-150*x*y, np.full_like(x, 255)], -1).astype(np.uint8)
    rgba[height//8:height*3//8, width//8:width*3//8] = (250, 230, 40, 255)
    rgba[height//8:height//4, width//8:width//5] = (200, 30, 160, 255)
    rgba[height*5//8:height*7//8, width*5//8:width*7//8] = (0, 255, 0, 255)
    rgba[:8], rgba[-8:], rgba[:, :8], rgba[:, -8:] = 0, 0, 0, 0
    if transform is not None:
        rgba = transform(rgba)
    Image.fromarray(np.ascontiguousarray(rgba)).save(path)
    return Path(path)


def rgb_of(image):
    image = image.convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[
        :, :image.width()*3].reshape(image.height(), image.width(), 3).astype(np.int16)


def clip(identity, effects=None, transform=None, **values):
    return dict(dict(id=identity, asset_id='a', source_in_ms=0, source_out_ms=1000, timeline_in_ms=0, timeline_out_ms=1000,
                     enabled=True, playback_rate=1., effects=effects or {}, transform=transform or {}), **values)


def graph_of(movie, clips, *, pictures=None, **extra):
    """``pictures``: {asset id: PNG path}, pooled after the movie as Studio pools a still picture."""
    from twobyteasr.exports.timeline_media import TIME_CONTRACT
    width, height = extra.pop('size', SIZE)
    pool = [dict(asset_id='a', canonical_source=str(movie), video_metadata=dict(width=width, height=height, fps=FPS))]
    for asset_id, path in (pictures or {}).items():
        from PIL import Image
        with Image.open(path) as image:
            size = image.size
        pool.append(dict(asset_id=asset_id, canonical_source=str(path), duration_ms=5000,
                         video_metadata=dict(width=size[0], height=size[1], fps=30., has_video=True)))
    return dict(dict(media_time_contract=TIME_CONTRACT, width=width, height=height, duration_ms=1000, fps=FPS, audio_mix=[],
                     media_pool=pool,
                     video_tracks=[dict(id=f'V{number}', z_index=number, enabled=True, clips=[item])
                                   for number, item in enumerate(clips, 1)]), **extra)


def preview_layers(graph, ms):
    """The layers Studio would hand its monitors, through the same decorators."""
    from twobyteasr.media.animated_gif import is_one_picture
    from twobyteasr.playback import adjustment_transform, color_grading_engine as color, layer_shutter
    from twobyteasr.playback.video_effects_engine import stage_effects
    from twobyteasr.studio.video_keyframe_editor import sample_layer
    from twobyteasr.timeline import camera3d, layer3d, parenting
    color.install_preview_painter()
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    layers = []
    cameras = []
    family = parenting.Family(graph['video_tracks'], graph['media_pool'])
    # Each clip reads its own media; a track may hold several clips, or none at ``ms``.
    for track, item in [(track, item) for track in sorted(graph['video_tracks'], key=lambda row: row.get('z_index', 0))
                        for item in track['clips'] if item['timeline_in_ms'] <= ms < item['timeline_out_ms']]:
        asset = assets.get(item['asset_id'], graph['media_pool'][0])
        path = asset['canonical_source']
        effects = item['effects']
        if adjustment_transform.is_control(effects):
            if camera3d.enabled(effects):
                cameras.insert(0, camera3d.link(
                    parenting.carried(dict(dict(opacity=1.), **item['transform']), family.rig(effects.get(parenting.KEY)), ms),
                    effects, item['timeline_in_ms'], item['timeline_out_ms'], item['source_in_ms'], item['playback_rate']))
            continue
        rate = item['playback_rate']
        metadata = asset.get('video_metadata') or {}
        layer = dict(track_id=track['id'], clip_id=item['id'], source_path=path, path=path, generation=1, decode_epoch=1,
                     source_ms=int(item['source_in_ms']+(ms-item['timeline_in_ms'])*rate), timeline_in_ms=item['timeline_in_ms'],
                     timeline_out_ms=item['timeline_out_ms'], playback_rate=rate, fps=metadata.get('fps') or FPS,
                     source_w=metadata.get('width') or graph['width'], source_h=metadata.get('height') or graph['height'],
                     effects=effects, transform=parenting.carried(
                         dict(dict(opacity=1.), **item['transform']), family.rig(effects.get(parenting.KEY)), ms),
                     transition_active=False, transition_fx=None, **item.get('layer', {}))
        if is_one_picture(path, asset.get('duration_ms'), metadata.get('fps')):
            layer.setdefault('one_frame', True)     # as Studio marks it: one frame for the whole clip
        if (adjustment_transform.settings(effects)['shutter_angle'] if adjustment_transform.is_adjustment(effects)
                else layer_shutter.angle_of(effects)):
            layer.update(frame_ms=1000/FPS, canvas_aspect=graph['width']/graph['height'])
        stage = stage_effects(effects, (item['timeline_in_ms'], item['timeline_out_ms']), (), {}, ms, source=path,
                              source_ms=layer['source_ms'], fps=layer['fps'], transform=layer['transform'])
        if stage:
            layer.update(transition_active=True, transition_fx=stage)
        layers.append(layer)
    for layer in layers:
        if cameras and layer3d.enabled(layer['effects']):
            layer['transform'] = camera3d.seen_through(layer['transform'], cameras, ms)
    return [sample_layer(layer) for layer in color.decorate_layers(layers, ms)]


def decoded(graph, layer):
    return _frame(layer)[0]


def _frame(layer):
    """The picture the preview decoder hands over for ``layer``, and its stamp. A picture comes from the
    GIF reader, stamped with its frame's start (0 for a still); a movie frame with the source time."""
    from twobyteasr.media.animated_gif import GifFrames, is_frame_image
    if is_frame_image(layer['source_path']):
        frames = GifFrames(layer['source_path'])
        try:
            (width, height, pixels), start, _end, _index = frames.frame_at(layer['source_ms'])
        finally:
            frames.close()
        return QImage(pixels, width, height, width*4, QImage.Format_ARGB32).copy(), int(start)
    from twobyteasr.exports.frame_export import decode_frame
    return decode_frame(layer['source_path'], Fraction(layer['source_ms'], 1000))[0], layer['source_ms']


def paused(graph, ms, *, masked=False):
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    QApplication.instance() or QApplication([])
    layers = preview_layers(graph, ms)
    if masked:
        from twobyteasr.studio.object_mask_ui import MaskCompositionScene
        scene = MaskCompositionScene(None)
    else:
        scene = VideoCompositionScene()
    scene.resize(*SIZE)
    scene._layers, scene._composes_base = layers, True
    frames = {layer['clip_id']: _frame(layer) for layer in layers}
    scene._players = {key: SimpleNamespace(image=image, pts_ms=pts, generation=1, frame_age_ms=0)
                      for key, (image, pts) in frames.items()}
    scene._render_composition()
    result = rgb_of(scene._rendered_frames[0])
    scene._players = {}
    scene.close()
    return result


def playing(graph, ms, *, masked=False):
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    layers = preview_layers(graph, ms)
    delivered, ready = [], threading.Event()

    def publish(image, rect, context):
        if len(context['layers']) == len(layers):
            delivered.append(image.copy())
            ready.set()
    if masked:
        from twobyteasr.studio.object_mask_ui import MaskFrameWorker
        worker = MaskFrameWorker(publish)
    else:
        worker = VideoCompositionWorker(publish)
    try:
        worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=True, project_ms=ms, layers=layers))
        for layer in layers:
            image, pts = _frame(layer)
            image = image.convertToFormat(QImage.Format_ARGB32)
            worker.receive(layer['clip_id'], PipeFrame(1, 1, layer['path'], layer['source_ms'], pts,
                                                       image.width(), image.height(), memoryview(bytes(image.constBits()))))
        assert ready.wait(5)
    finally:
        worker.close()
        worker.thread.join(2)
    return rgb_of(delivered[-1])


def snapshot(graph, ms):
    from twobyteasr.studio.color_grading_ui import preview_snapshot
    return rgb_of(preview_snapshot(preview_layers(graph, ms), '', {}, ms, SIZE[0]/SIZE[1])[0])


def exported(graph, ms):
    from twobyteasr.exports.frame_export import effect_still
    from twobyteasr.exports.video_export import export_tracks
    from copy import deepcopy
    graph = dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']))
    return rgb_of(effect_still(graph, graph, {}, Fraction(ms), *SIZE)[0])


def exported_film(graph, ms):
    """``exported``, with pictures read as the film export reads them (``effect_stream``: the indexed
    GIF reader) instead of ``effect_still``'s PyAV window decoder."""
    from contextlib import closing
    from copy import deepcopy
    from twobyteasr.exports.effect_frames import keyed_frames
    from twobyteasr.exports.export_media import probe_media
    from twobyteasr.exports.video_export import export_tracks
    from twobyteasr.media.animated_gif import is_frame_image
    graph = dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']))
    # effect_still's plan (frame_export.py) ...
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    clips = [dict(item, track_id=track['id'])
             for track in sorted(graph['video_tracks'], key=lambda track: (track.get('z_index', 0), track['id']))
             for item in track['clips']]
    plan = dict(width=SIZE[0], height=SIZE[1], fps=Fraction(str(graph.get('fps') or 30)), start=Fraction(ms)/1000,
                clips=clips, assets=assets, indexes={})
    # ... with the indexes the film export adds for pictures (effect_stream.py).
    for item in clips:
        path = str(Path(assets[item['asset_id']]['canonical_source']).resolve())
        if is_frame_image(path):
            plan['indexes'][path] = probe_media(None, path)
    with closing(keyed_frames(plan, graph, False, None, range(1))) as frames:
        return rgb_of(next(frames)[0])


PAINTERS = dict(paused=paused, playing=playing, snapshot=snapshot, exported=exported)
FILM_PAINTERS = dict(PAINTERS, exported_film=exported_film)


def all_painters(graph, ms, painters=PAINTERS):
    return {name: paint(graph, ms) for name, paint in painters.items()}


def assert_same(pictures, *, mean=.35, worst=None):
    reference = pictures['exported']
    for name, picture in pictures.items():
        difference = np.abs(picture-reference)
        assert difference.mean() <= mean, (name, float(difference.mean()))
        if worst is not None:
            assert difference.max() <= worst, (name, int(difference.max()))
