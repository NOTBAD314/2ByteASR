"""Paint active effect frames with the same geometry and style as the Studio monitor."""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from ..timeline.object_masks import EFFECT_KEY, ObjectMask
from ..playback.masked_picture import masked_picture


def keyed_frames(plan, graph, protect, cancelled, indices):
    from bisect import bisect_right
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack
    from itertools import chain
    from fractions import Fraction
    from pathlib import Path
    from ..exports.export_media import SequentialExportDecoder
    from ..exports.video_export import _redacted_read, paint_layer
    from ..playback.video_effects_engine import _recover_opaque_edge, _portrait_stack, known_seams, stage_effects
    from ..playback import color_grading_engine as color
    from ..timeline.clip_time_mapper import project_to_source_exact
    from ..timeline.studio_transitions import transition_effect, transition_fx_active
    from ..timeline.video_keyframes import sampled_transform, sampled_effects
    width, height = plan['width'], plan['height']
    def blank(color):
        image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        image.fill(color)
        return image
    # The reader can retain returned frames. Separate Qt wrappers preserve COW
    # when an encoder still owns a slot on the next rotation.
    slots = max(1, min(4, (64*1024**2)//(width*height*(8 if protect else 4))))
    pictures = {}
    guards = {}
    coverage = None
    seams = known_seams(graph.get('clip_transitions', ()))
    bounds = {(track['id'], clip['id']):(clip['timeline_in_ms'], clip['timeline_out_ms'])
              for track in graph['video_tracks'] for clip in track['clips']}
    masks, decoders = {}, {}
    from ..playback.canvas_background import for_graph
    backdrop = for_graph(graph)         # 画布背景 (2026-12-04 merge), as in the plain compositor route
    rate = Fraction(str(plan['fps']))
    start = Fraction(str(plan['start']))
    paths = {key: str(Path(asset['canonical_source']).resolve()) for key, asset in plan['assets'].items()}

    def decode(index):
        clock = start + index / rate
        decoded = {}
        for clip in plan['clips']:
            if cancelled and cancelled():
                raise InterruptedError('已取消画面合成')
            if not clip['timeline_in_ms'] <= clock * 1000 < clip['timeline_out_ms']:
                continue
            effects = clip.get('effects') or {}
            if effects.get(color.ADJUSTMENT) or effects.get('fxLayer') == 'adjustment':
                continue
            key = clip['track_id'], clip['id']
            path = paths[clip['asset_id']]
            source = project_to_source_exact(clip, clock)
            if key not in decoders:
                from .effect_stream import WindowDecoder
                decoder = (SequentialExportDecoder(plan['indexes'][path], cancelled=cancelled)
                                           if path in plan['indexes'] else WindowDecoder(path,cancelled,plan.get('window_decode_backend','cpu')))
                lease = stack.enter_context(ExitStack())
                lease.callback(decoder.close)
                decoders[key] = decoder, lease
                masks[key] = tuple(ObjectMask.from_dict(row) for row in effects.get(EFFECT_KEY, ()))
            decoder, lease = decoders[key]
            result = decoder.read(source, context=dict(clip_id=clip['id'], timeline_frame_index=index,
                        timeline_pts=str(clock), clip_in=clip['source_in_ms'], clip_out=clip['source_out_ms']))
            decoded[key] = _redacted_read(_recover_opaque_edge(result, decoder), clip,
                                          plan['assets'][clip['asset_id']], float(source*1000))
            if (clock + 1/rate)*1000 >= clip['timeline_out_ms']:
                lease.close()
                decoders.pop(key)
        return index, clock, decoded

    def paint(index, clock, decoded):
        nonlocal coverage
        stamp = clock * 1000
        visible_text = protect
        if protect and 'caption_ranges' in plan:
            intervals = plan['caption_ranges']
            current = bisect_right(intervals, clock * 100, key=lambda span: span[0]) - 1
            visible_text = current >= 0 and clock * 100 < intervals[current][1]
        slot = index % slots
        if slot not in pictures:
            pictures[slot] = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        picture = pictures[slot]
        picture.fill(Qt.black)
        guard = None
        under = backdrop.frame() if backdrop is not None else None
        with QPainter(picture) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            for clip in plan['clips']:
                if cancelled and cancelled():
                    raise InterruptedError('已取消画面合成')
                if not clip['timeline_in_ms'] <= stamp < clip['timeline_out_ms']:
                    continue
                asset = plan['assets'][clip['asset_id']]
                key = clip['track_id'], clip['id']
                source = project_to_source_exact(clip, clock)
                source_ms = source * 1000
                path = paths[clip['asset_id']]
                effects = sampled_effects(clip.get('effects') or {}, source_ms)
                transform = sampled_transform(clip.get('transform') or {}, effects, source_ms)
                envelopes = clip.get('envelopes', ())
                fx = stage_effects(effects, bounds[key], envelopes, seams, stamp, source=path,
                    source_ms=source_ms, fps=(asset.get('video_metadata') or {}).get('fps'), transform=transform)
                if fx and fx['catalog']['adjustment'] and 0 < graph['width'] < graph['height'] and _portrait_stack(fx['catalog']['stack']):
                    fx['catalog']['portrait_aspect'] = graph['width']/graph['height']
                fx = fx or transition_effect(envelopes, stamp)
                layer = dict(clip, effects=effects, transform=dict(transform, opacity=transform.get('opacity',1.)*fx['opacity']))
                style = fx if 'catalog' in fx or transition_fx_active(fx) else None
                local_ms = max(0., float(stamp-bounds[key][0]))
                if effects.get(color.ADJUSTMENT) and effects.get('fxLayer') != 'adjustment':
                    color.adjustment(painter,effects,local_ms,layer['transform']['opacity'], source_ms=source_ms)
                    continue
                if effects.get('fxLayer') == 'adjustment':
                    paint_layer(painter, width, height, blank(Qt.transparent), layer, style)
                    continue
                (fw, fh, pixels), receipt = decoded[key]
                image = QImage(pixels,fw,fh,fw*4,QImage.Format_ARGB32)
                if masks[key]:
                    # A converted PyAV plane belongs exclusively to this frame.
                    # Indexed sources and immutable buffers retain copy-on-write isolation.
                    writable = receipt.get('exclusive_bgra', False) and not memoryview(pixels).readonly
                    image = masked_picture(image, [mask for mask in masks[key] if mask.use != 'foreground'],
                                           source_ms, owned=writable)
                if color.has_color(effects):
                    from ..playback.video_compositor import apply_chroma_key
                    chroma = effects.get('chromaKey') or {}
                    if chroma.get('enabled'):
                        image = apply_chroma_key(image,chroma)
                        layer = dict(layer,effects=dict(effects,chromaKey={}))
                    image = color.color_image(image,effects,local_ms)
                paint_layer(painter, width, height, image, layer, style, under=under)
                raised = [mask for mask in masks[key] if mask.shields_text and mask.active_at(source_ms)] if visible_text else ()
                if raised or guard is not None:
                    if guard is None:
                        guard = guards.get(slot)
                        if guard is None:
                            guards[slot] = guard = blank(Qt.transparent)
                        else:
                            guard.fill(Qt.transparent)
                    if coverage is None:
                        coverage = blank(Qt.transparent)
                    else:
                        coverage.fill(Qt.transparent)
                    ordinary = dict(layer, effects=dict(layer['effects'], blendMode='normal'))
                    with QPainter(coverage) as cover:
                        cover.setRenderHint(QPainter.SmoothPixmapTransform)
                        paint_layer(cover, width, height, image, ordinary, style)
                    with QPainter(guard) as matte:
                        matte.setCompositionMode(QPainter.CompositionMode_DestinationOut)
                        matte.drawImage(0,0,coverage)
                        if not raised:
                            continue
                        matte.setCompositionMode(QPainter.CompositionMode_SourceOver)
                        if any(mask.use=='cutout' for mask in raised):
                            matte.drawImage(0,0,coverage)
                        else:
                            combined = np.maximum.reduce([mask.alpha(source_ms,(fw,fh)) for mask in raised])
                            protected = image.copy()
                            protected.setAlphaChannel(QImage(combined.data,fw,fh,combined.strides[0],QImage.Format_Grayscale8))
                            paint_layer(matte,width,height,protected,ordinary,style)
        return QImage(picture), QImage(guard) if guard is not None else None

    # The decoder owns its containers; the painter owns its Qt surfaces.
    # Keep at most one decoded frame ahead of the ordered encoder feed.
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1, thread_name_prefix='effect-decode') as reader:
        sequence = iter(indices)
        first = next(sequence, None)
        if first is None:
            return
        pending = reader.submit(decode, first)
        for following in chain(sequence, (None,)):
            decoded = pending.result()
            if following is not None:
                pending = reader.submit(decode, following)
            yield paint(*decoded)
