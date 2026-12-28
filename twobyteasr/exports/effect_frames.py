"""Paint active effect frames with the same geometry and style as the Studio monitor."""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from ..timeline.object_masks import EFFECT_KEY, ObjectMask
from ..playback.masked_picture import masked_picture

# A frame's fallback is a bit set. True: a layer or pass drew with a fallback. PUPPET: a puppet the installed core pack
# should have drawn shows its plain picture (the engine was starting, failed, resting or too slow); with
# ``plan['puppet_fallback']`` such frames are counted there, else with ``plan['picture_fallback']`` like the rest.
PUPPET = 2


def drawn_flat(report):
    return bool(report and (report.get("reason") or report.get("missing")
                            or report.get("space") and not report.get("engine")))


def keyed_frames(plan, graph, protect, cancelled, indices):
    from bisect import bisect_right
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack, closing
    from threading import Event
    from fractions import Fraction
    from pathlib import Path
    from ..exports.export_media import SequentialExportDecoder, probe_media
    from ..media.animated_gif import is_frame_image
    from ..exports.video_export import _redacted_read, paint_layer
    from . import frame_crew
    from ..playback.video_effects_engine import _recover_opaque_edge, _portrait_stack, known_seams, stage_effects
    from ..playback import adjustment_transform, layer_crop
    from ..playback import puppet_layer
    from ..playback import content_layer, layer_shutter
    from ..playback import color_grading_engine as color
    from ..playback.playback_plan import frame_duration_ms
    from ..playback.video_compositor import layer_geometry
    from ..timeline.clip_time_mapper import project_to_source_exact
    from ..timeline import parenting
    from ..timeline.studio_transitions import transition_effect, transition_fx_active
    from ..timeline.video_keyframes import sampled_transform, sampled_effects
    width, height = plan['width'], plan['height']
    # PySide 6.9 looks up ``os.PathLike`` at the first ``QImage(picture)``. Two threads doing that at once wait for
    # each other for ever, so it is done here, before there is more than one.
    QImage(QImage())
    def blank(color):
        image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        image.fill(color)
        return image
    # The reader can retain returned frames. Separate Qt wrappers preserve COW
    # when an encoder still owns a slot on the next rotation.
    slots = max(1, min(4, (64*1024**2)//(width*height*(8 if protect else 4))))
    pictures = {}
    guards = {}
    coverage = {}
    seams = known_seams(graph.get('clip_transitions', ()))
    bounds = {(track['id'], clip['id']):(clip['timeline_in_ms'], clip['timeline_out_ms'])
              for track in graph['video_tracks'] for clip in track['clips']}
    masks, decoders = {}, {}
    puppet_scales = {}      # (track, clip) -> how much of its picture's size a puppet is drawn at, all through the clip
    if any(color.has_look(clip.get('effects')) for clip in plan['clips']):
        from ..playback import effect_gpu
        effect_gpu.shared().wait()      # so one export is not drawn half by the CPU and half by the GPU
    from ..playback.canvas_background import for_graph
    backdrop = for_graph(graph)         # 画布背景 (2026-12-04 merge), as in the plain compositor route
    from ..playback import chapter_progress_bar
    chapters = chapter_progress_bar.for_graph(graph)
    from ..playback import space_composer
    from ..playback import matte_paint
    from ..timeline import clip_matte, layer3d
    # Frames with a 3D layer are drawn by the shared composer; all other frames exactly as before.
    spatial = [clip for clip in plan['clips'] if layer3d.enabled(clip.get('effects'))]
    composer = space_composer.Composer('export-effects') if spatial else None
    cutting = matte_paint.Mattes('export-effects') if matte_paint.marked(plan['clips']) else None       # 轨道遮罩
    # The 3D composer and the mattes keep their surfaces from frame to frame: one painter then.
    painters = 1 if composer or cutting else frame_crew.painters(plan, frame_crew.busiest(plan['clips']))
    slots = max(slots, painters+1)      # frames on their way never share a picture
    hands = None                        # then at least the layers of a frame are drawn side by side
    # The shutter is open for part of a project frame, whatever rate is being exported.
    frame_ms = frame_duration_ms(graph.get('fps'))
    rate = Fraction(str(plan['fps']))
    start = Fraction(str(plan['start']))
    paths = {key: str(Path(asset['canonical_source']).resolve()) for key, asset in plan['assets'].items()}

    over = Event()          # nobody wants the frames still on their way

    def stopped():
        return over.is_set() or (cancelled and cancelled())

    def there(stamp):
        return [clip for clip in plan['clips'] if clip['timeline_in_ms'] <= stamp < clip['timeline_out_ms']]

    def decode(index):
        """The pictures of the files, in order. What a layer itself draws waits for ``draw`` and the frame's painter,
        but for the kinds that read films of their own or grow from frame to frame."""
        clock = start + index / rate
        decoded = {}
        wanted = matte_paint.needed_at(there(clock * 1000)) if cutting is not None else None
        for clip in plan['clips']:
            if cancelled and cancelled():
                raise InterruptedError('已取消画面合成')
            if not clip['timeline_in_ms'] <= clock * 1000 < clip['timeline_out_ms']:
                continue
            effects = clip.get('effects') or {}
            if effects.get(color.ADJUSTMENT) or effects.get('fxLayer') == 'adjustment':
                continue
            if wanted is not None and clip_matte.hidden(effects) and clip['id'] not in wanted:
                continue        # a matte nothing needs now
            key = clip['track_id'], clip['id']
            path = paths[clip['asset_id']]
            source = project_to_source_exact(clip, clock)
            if key not in decoders:
                from .effect_stream import WindowDecoder
                known = plan['indexes'].get(path)
                if known is None and is_frame_image(path):
                    known = probe_media(None, path, cancelled=cancelled)    # FFmpeg cannot seek in most JPG files
                decoder = (SequentialExportDecoder(known, cancelled=cancelled) if known is not None
                           else WindowDecoder(path, cancelled, plan.get('window_decode_backend','cpu')))
                lease = stack.enter_context(ExitStack())
                lease.callback(decoder.close)
                decoders[key] = decoder, lease
                masks[key] = tuple(ObjectMask.from_dict(row) for row in effects.get(EFFECT_KEY, ()))
            decoder, lease = decoders[key]
            # A seam extends both clips beyond their visible cut. Keep the
            # same MP4 sample indices as the surrounding NVDEC intervals.
            cut = (plan.get('source_clocks') or {}).get(clip['id']) or (plan.get('cut_clocks') or {}).get(key)
            stamp = cut.stamp(index) if cut else source
            result = decoder.read(stamp, context=dict(clip_id=clip['id'], timeline_frame_index=index,
                        timeline_pts=str(clock), clip_in=clip['source_in_ms'], clip_out=clip['source_out_ms']))
            result = _recover_opaque_edge(result, decoder)
            decoded[key] = layer = [clip, source, result]
            if puppet_layer.has_puppet(effects) or content_layer.reads_films(effects) or painters == 1 and hands is None:
                layer.append(draw(*layer, clock))
            elif hands is not None:
                layer.append(hands.submit(draw, *layer, clock).result)
            if (clock + 1/rate)*1000 >= clip['timeline_out_ms']:
                lease.close()
                decoders.pop(key)
        return index, clock, decoded

    def draw(clip, source, result, clock):
        """One layer's picture with what the layer itself draws, its receipt, and whether that failed."""
        effects, key, fallback = clip.get('effects') or {}, (clip['track_id'], clip['id']), False
        before_content = result
        view = None
        if content_layer.vector(effects):
            sampled = sampled_effects(effects, source*1000)
            pose = parenting.at(sampled_transform(clip.get('transform') or {}, sampled, source*1000), clock*1000)
            geometry = layer_geometry(width, height, dict(clip, transform=pose, effects=sampled), *result[0][:2])
            view = content_layer.viewport(sampled, *geometry, width, height)
        result = content_layer.frame_bytes(result, effects, float(source*1000), view=view,
                                           frame_ms=frame_ms*float(clip.get('playback_rate') or 1.))
        fallback |= result is before_content and content_layer.has_content(effects)
        whole = puppet_layer.sheet_size(effects, *result[0][:2])
        if puppet_layer.has_puppet(effects) and key not in puppet_scales:
            from ..playback.puppet_size import export_scale
            puppet_scales[key] = export_scale(clip, *whole, width, height, backdrop and backdrop.setting)
        pictured = puppet_layer.frame_bytes(result, effects, float(source*1000), cancelled=cancelled,
                                            scale=puppet_scales.get(key, 1.))
        if pictured[0][:2] != whole:        # drawn smaller: it stands where the whole picture would
            pictured = pictured[0], dict(pictured[1], picture_size=whole)
        if (plan.get('picture_fallback') or plan.get('puppet_fallback') or plan.get('strict_preview')) and puppet_layer.has_puppet(effects) and not puppet_layer.video_texture(effects):
            if puppet_layer.picture_key(effects, float(source*1000), result, pictured) is puppet_layer.UNCACHED:
                from ..puppet import picture as puppet_picture
                fallback |= PUPPET if puppet_picture.can_draw() else True
        return (*_redacted_read(pictured, clip, plan['assets'][clip['asset_id']], float(source*1000)), fallback)

    def paint(number, frame):
        index, clock, layers = frame
        decoded, fallback = {}, False
        for key, layer in layers.items():
            if stopped():
                raise InterruptedError('已取消画面合成')
            made = layer[3] if len(layer) > 3 else draw(*layer, clock)
            *decoded[key], failed = made() if callable(made) else made
            fallback |= failed
        color_errors = color.paint_failures()
        stamp = clock * 1000
        visible_text = protect
        if protect and 'caption_ranges' in plan:
            intervals = plan['caption_ranges']
            current = bisect_right(intervals, clock * 100, key=lambda span: span[0]) - 1
            visible_text = current >= 0 and clock * 100 < intervals[current][1]
        slot = number % slots
        if slot not in pictures:
            pictures[slot] = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        picture = pictures[slot]
        picture.fill(Qt.transparent if plan.get('transparent') else Qt.black)   # transparent: a nest (nested_render)
        guard = None
        under = backdrop.frame() if backdrop is not None else None
        space = (composer.frame(width, height, opaque=not plan.get('transparent'))
                 if any(clip['timeline_in_ms'] <= stamp < clip['timeline_out_ms'] for clip in spatial) else None)
        mattes = cutting.frame(there(stamp), (width, height), (width, height), float(stamp)) if cutting is not None else None
        with QPainter(picture) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)

            def settle():
                """Draw the layers handed to the composer so far; what follows reads or covers them."""
                nonlocal fallback
                if space is not None:
                    painter.end()
                    report = space.finish(picture)
                    fallback |= drawn_flat(report)
                    painter.begin(picture)
                    painter.setRenderHint(QPainter.SmoothPixmapTransform)
            # With mattes: first the layers that cut others, then the stack (``matte_paint``).
            for clip, as_matte in (mattes.passes(there(stamp)) if mattes is not None else ((clip, False) for clip in plan['clips'])):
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
                transform = parenting.at(sampled_transform(clip.get('transform') or {}, effects, source_ms), stamp)
                envelopes = clip.get('envelopes', ())
                fx = stage_effects(effects, bounds[key], envelopes, seams, stamp, source=path,
                    source_ms=source_ms, fps=(asset.get('video_metadata') or {}).get('fps'), transform=transform)
                if fx and fx['catalog']['adjustment'] and 0 < graph['width'] < graph['height'] and _portrait_stack(fx['catalog']['stack']):
                    fx['catalog']['portrait_aspect'] = graph['width']/graph['height']
                fx = fx or transition_effect(envelopes, stamp)
                layer = dict(clip, effects=effects, transform=dict(transform, opacity=transform.get('opacity',1.)*fx['opacity']))
                style = fx if 'catalog' in fx or transition_fx_active(fx) else None
                local_ms = max(0., float(stamp-bounds[key][0]))
                speed = float(clip.get('playback_rate') or 1.)
                def pose(offset):
                    return dict(transform=parenting.at(sampled_transform(
                        clip.get('transform') or {}, effects, float(source_ms)+offset*speed), float(stamp)+offset))
                if adjustment_transform.is_adjustment(effects):
                    motion = adjustment_transform.motion_samples(pose, effects, frame_ms, graph['width']/graph['height'])
                    geometry = layer_geometry(width, height, layer, width, height)
                    settle()            # an adjustment layer works on the finished picture under it
                    if guard is not None:
                        placed = adjustment_transform.placements(geometry, motion, width, height)
                        if placed is not None:
                            moved = adjustment_transform.warp(guard, placed, opaque=False)
                            with QPainter(guard) as matte:
                                matte.setCompositionMode(QPainter.CompositionMode_Source)
                                matte.drawImage(0, 0, moved)
                    if effects.get('fxLayer') == 'adjustment':
                        paint_layer(painter, width, height, blank(Qt.transparent), layer,
                                    dict(style, motion=motion) if motion else style, mattes=mattes)
                    elif mattes is not None and matte_paint.is_user(layer):
                        mattes.limit(painter, layer, lambda: color.adjustment(
                            painter, effects, local_ms, layer['transform']['opacity'], source_ms=source_ms, geometry=geometry,
                            motion=motion))
                    else:
                        color.adjustment(painter,effects,local_ms,layer['transform']['opacity'], source_ms=source_ms,
                                         geometry=geometry, motion=motion)
                    continue
                if layer_shutter.angle_of(effects) > 0:
                    motion = layer_shutter.samples(pose, effects, frame_ms, graph['width']/graph['height'])
                    style = layer_shutter.with_motion(style, motion, effects) or None
                (fw, fh, pixels), receipt = decoded[key]
                image = QImage(pixels,fw,fh,fw*4,QImage.Format_ARGB32)
                whole = receipt.get('picture_size')     # a puppet drawn smaller than its picture
                if whole:
                    layer = dict(layer, picture_size=whole)
                if receipt.get('vector_view') is not None:
                    layer = dict(layer, vector_view=receipt['vector_view'])
                video = puppet_layer.video_texture(effects)
                if video and (effects.get('chromaKey') or {}).get('enabled'):
                    # paint_layer and the coverage pass must not key the already deformed foreground again.
                    effects = dict(effects, chromaKey={})
                    layer = dict(layer, effects=effects)
                if masks[key]:
                    # A converted PyAV plane belongs exclusively to this frame.
                    # Indexed sources and immutable buffers retain copy-on-write isolation.
                    writable = receipt.get('exclusive_bgra', False) and not memoryview(pixels).readonly and not as_matte
                    image = masked_picture(image, [mask for mask in masks[key] if mask.use != 'foreground'
                                                   and not (video and mask.use == 'cutout')],
                                           source_ms, owned=writable, source_size=whole)
                if under is not None and not as_matte:
                    # As in the monitor: the backdrop comes from the picture before keying, crop and grade.
                    under.lay(painter, width, height, puppet_layer.backdrop_picture(image, effects))
                    under = None
                    if space is not None:
                        space.backdrop_painted()
                if color.has_color(effects):
                    from ..playback.video_compositor import apply_chroma_key
                    chroma = effects.get('chromaKey') or {}
                    if chroma.get('enabled'):
                        image = apply_chroma_key(image,chroma)
                        layer = dict(layer,effects=dict(effects,chromaKey={}))
                    image = layer_crop.picture(image, layer)
                    layer = dict(layer, crop_applied=True)
                    image = color.color_image(image,effects,local_ms,source_ms)
                paint_layer(painter, width, height, image, layer, style, space=space, source_ms=float(source_ms), mattes=mattes,
                            as_matte=as_matte)
                if as_matte:
                    fallback |= bool(mattes.flat)
                    continue
                raised = [mask for mask in masks[key] if mask.shields_text and mask.active_at(source_ms)] if visible_text else ()
                if raised or guard is not None:
                    if guard is None:
                        guard = guards.get(slot)
                        if guard is None:
                            guards[slot] = guard = blank(Qt.transparent)
                        else:
                            guard.fill(Qt.transparent)
                    if slot not in coverage:
                        coverage[slot] = blank(Qt.transparent)
                    else:
                        coverage[slot].fill(Qt.transparent)
                    ordinary = dict(layer, effects=dict(layer['effects'], blendMode='normal'))
                    with QPainter(coverage[slot]) as cover:
                        cover.setRenderHint(QPainter.SmoothPixmapTransform)
                        paint_layer(cover, width, height, image, ordinary, style, mattes=mattes)
                    with QPainter(guard) as matte:
                        matte.setCompositionMode(QPainter.CompositionMode_DestinationOut)
                        matte.drawImage(0,0,coverage[slot])
                        if not raised:
                            continue
                        matte.setCompositionMode(QPainter.CompositionMode_SourceOver)
                        if any(mask.use=='cutout' for mask in raised):
                            matte.drawImage(0,0,coverage[slot])
                        else:
                            if whole:
                                from ..playback.puppet_size import mask_at
                                raised = [mask_at(mask, fw/whole[0]) for mask in raised]
                            combined = np.maximum.reduce([mask.alpha(source_ms,(fw,fh)) for mask in raised])
                            protected = image.copy()
                            protected.setAlphaChannel(QImage(combined.data,fw,fh,combined.strides[0],QImage.Format_Grayscale8))
                            paint_layer(matte,width,height,protected,ordinary,style,mattes=mattes)
            settle()
            fallback |= bool(mattes is not None and mattes.flat) or color.paint_failures() != color_errors
        if fallback and plan.get("strict_preview"):
            raise ValueError("画面使用回退画法，不写入预渲染缓存")
        if chapters is not None:
            chapter_progress_bar.paint_on(picture, chapters, float(stamp - plan.get('late', 0)*1000))
        return QImage(picture), QImage(guard) if guard is not None else None, fallback

    # The decoder owns its containers; every frame on its way has Qt surfaces of its own.
    with ExitStack() as stack:
        if painters == 1 and plan.get('crew'):
            hands = stack.enter_context(ThreadPoolExecutor(frame_crew.HANDS, thread_name_prefix='effect-layers'))
        with closing(frame_crew.ordered(indices, decode, paint, painters, over)) as frames:
            for picture, guard, fallback in frames:
                if fallback & PUPPET and plan.get("puppet_fallback"):
                    plan["puppet_fallback"]()  # once per output picture, however many puppets fell back
                    fallback &= ~PUPPET
                if fallback and plan.get("picture_fallback"):
                    plan["picture_fallback"]()  # once per output picture, however many layers or passes failed
                yield picture, guard
