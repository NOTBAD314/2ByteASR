"""Reuse verified static caption pixels across their full cue lifetime.

Only time-independent text graphs qualify. HTML, animation, decorations and
effect layers retain the full authored production renderer.
"""
from pathlib import Path
import re
import subprocess
import time
from .export_validation import record_completion, publish_output, notify_after_publication
from .export_failure import ExportFailure, ffmpeg_failure
from .export_scratch import scratch_folder
from .static_caption_timeline import build_caption_timeline, caption_input, caption_filter
from ..rendering.caption_asset_identity import renderer_identity_scope


def _run_static_command(command, folder, runner, **kwargs):
    """Keep filters and all caption inputs out of the Windows command line.

    Called after the preview transport appends its output branch. All external
    file inputs remain absolute when the child's working directory changes.
    """
    folder = Path(folder).resolve()
    command = [str(value) for value in command]
    command[0] = str(Path(command[0]).resolve())
    from .ffmpeg_paths import filter_value
    sources, labels, removed = [], {}, set()
    input_count = 0
    kept_count = 0
    for index, option in enumerate(command[:-1]):
        if option == '-i':
            if command[index + 1] == 'pipe:0':
                labels[input_count] = str(kept_count)
                kept_count += 1
                input_count += 1
                continue
            path = Path(command[index + 1]).resolve()
            if path.parent == folder and path.suffix.lower() == '.png':
                label = f'staticinput{input_count}'
                sources.append(f'movie=filename={filter_value(path.name)}:dec_threads=1[{label}]')
                labels[input_count] = label
                removed.update((index, index + 1))
            else:
                # concat resolves child URLs; an absolute list path containing
                # '#' can change its base URL. Owned inputs use a safe basename.
                command[index + 1] = path.name if path.parent == folder else str(path)
                labels[input_count] = str(kept_count)
                kept_count += 1
            input_count += 1
    command = [value for index, value in enumerate(command) if index not in removed]
    graph_at = command.index('-filter_complex')
    graph = folder / 'captions.ffgraph'
    def relabel(match):
        original = int(match[1])
        if original not in labels:
            return match[0]
        label = labels[original]
        return f'[{label}{match[2] or ""}]' if label.isdigit() else f'[{label}]'
    filters = re.sub(r'\[(\d+)(:[^\[\]]+)?\]', relabel, command[graph_at + 1])
    from .caption_composite_region import EXACT_GRAPH, exact_graph     # what a graph says about itself comes first
    graph.write_text(exact_graph(';'.join([*sources, filters.removeprefix(EXACT_GRAPH)])), encoding='utf-8')
    command[graph_at:graph_at + 2] = ['-/filter_complex', graph.name]
    for index, option in enumerate(command[:-1]):
        if option == '-map':
            value = command[index + 1]
            match = re.fullmatch(r'(\d+)(:[^\[\]]+)?', value)
            if match and int(match[1]) in labels:
                mapped = relabel(match)
                command[index + 1] = mapped[1:-1] if labels[int(match[1])].isdigit() else mapped
    return runner(command, cwd=folder, **kwargs)


def static_graph_project(project, *, start_ms=None, end_ms=None):
    from ..rendering.advanced_renderer import split_renderer_cues
    from .static_caption_contract import shared_static_cue
    _, advanced=split_renderer_cues(project)
    hidden=project.hidden_speaker_ids()
    from ..caption_style.collision_layout import visible_subtitle_cues
    advanced=[c for c in visible_subtitle_cues(project,advanced) if c.speaker_id not in hidden
              and (start_ms is None or c.end_ms>start_ms) and (end_ms is None or c.start_ms<end_ms)]
    if not advanced: return False
    for cue in advanced:
        if not shared_static_cue(project,cue):return False
    return True


@record_completion
@renderer_identity_scope
def render_static_graph(project, ffmpeg, job, *, progress=None, cancelled=None, trace=None):
    from ..caption_style.bilingual_layout import materialize_display_project
    project = materialize_display_project(project)
    from ..rendering.advanced_renderer import split_renderer_cues, _run_streaming_process, _ffmpeg_filter_path, native_captions
    from ..rendering.ass_compiler import compile_ass
    from .studio_render import CAPTION_PICTURE, select_encoder, _quality_arguments, encoder_preset, export_progress, STAGE_ADVANCED_RENDER, STAGE_ENCODE, STAGE_MUX, STAGE_VALIDATE
    from .export_validation import validate_output, output_validation_options
    output=Path(job.output_path).resolve()
    if output.exists() and not job.overwrite_existing:raise FileExistsError(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    started=time.perf_counter();timings={};start=float(job.start_seconds or 0)
    duration=float(job.duration_seconds or project.media.duration_ms/1000-start)
    canvas=(job.export_context or {}).get('caption_canvas') or getattr(project,'_output_canvas',{})
    output_size=canvas.get('output') or (0,0)
    width=int(job.settings.width or output_size[0] or project.media.width or project.render_settings.get('play_res_x') or 1920)
    height=int(job.settings.height or output_size[1] or project.media.height or project.render_settings.get('play_res_y') or 1080)
    fps=job.settings.fps or getattr(project.media,'fps',0) or 30
    with scratch_folder('.static-captions-', output.parent) as folder:
        temp=Path(folder);partial=temp/('output'+output.suffix)
        # The Qt still path needs one canonical snapshot per cue, not the
        # normalized browser payload followed by a second identical snapshot.
        native_cues, advanced = split_renderer_cues(project)
        from ..caption_style.collision_layout import visible_subtitle_cues
        advanced = visible_subtitle_cues(project,advanced)
        hidden = project.hidden_speaker_ids()
        origin_ms, end_ms = round(start*1000), round((start+duration)*1000)
        from ..caption_style.collision_layout import project_layout_schedule
        schedule = project_layout_schedule(project)
        props = dict(cues=[dict(id=c.id, layoutOffsetY=offset,
                               startMs=max(0, a-origin_ms), endMs=min(round(duration*1000), b-origin_ms))
                           for c in advanced if c.speaker_id not in hidden
                           for a, b, offset in schedule.get(c.id, [(c.start_ms, c.end_ms, 0.)])
                           if b>origin_ms and a<end_ms])
        from ..caption_style.visual_snapshot import build_visual_cue_snapshot
        from ..caption_style.collision_layout import shifted_snapshot
        from ..rendering.advanced_live_renderer import render_live_snapshot
        from ..caption_style.caption_parents import Carriers
        from ..rendering.caption_pose import carried_still
        carriers=Carriers(project).among(advanced)
        timings['layout_and_route_seconds'] = time.perf_counter()-started
        layers=[]; raster_cache={}
        by_id={cue.id:cue for cue in project.cues}
        from .static_caption_preparation import StaticCaptionPreparation, retain_static_failure
        from .static_caption_contract import intentional_empty_reason
        from ..rendering.alpha_geometry import alpha_metrics
        from ..subtitle_rules.current_issues import digest
        from PySide6.QtCore import QRect
        invisible_count=0;persistent_hits=0;rasterized=0
        from concurrent.futures import ThreadPoolExecutor

        def raster_jobs(pool, order, stream):
            # Keep at most four detached QImages alive. Scheduling may be
            # lane-local, while the original row index still owns z-order.
            rows = props['cues']
            offset = 0
            while offset < len(rows):
                batch = []
                submitted = {}
                slots = max(1, min(4, (96*1024**2)//(width*height*4)))
                count = 1 if offset == 0 else min(slots, len(rows)-offset)
                for i in order[offset:offset+count]:
                    if (stream and stream.stop.is_set()) or (cancelled and cancelled()):
                        raise InterruptedError('render cancelled')
                    cue = rows[i]
                    try:
                        began = time.perf_counter()
                        snapshot = build_visual_cue_snapshot(project, cue['id'], width=width,
                            height=height, fps=fps, resolved_cue=by_id[cue['id']])
                        carrier, authored = carriers.get(cue['id']), snapshot
                        snapshot = shifted_snapshot(snapshot, cue.get('layoutOffsetY', 0.))
                        timings['visual_snapshot_seconds'] += time.perf_counter()-began
                        began = time.perf_counter()
                        from ..rendering.static_export_cache import cache_key, restore
                        persistent = None if carrier else cache_key(snapshot, width, height)
                        key = persistent or snapshot.pixel_hash(renderer_version='qt-static-v1',
                            resolution=(width,height), device_pixel_ratio=1.)
                        if stream and not persistent:
                            # Lane-local preparation can encounter a later cue
                            # first. Include graph/panel inputs for in-job hits
                            # just as we do for the persistent PNG cache.
                            import hashlib
                            import json
                            extra = [snapshot.style_recipe, getattr(snapshot, 'word_animation', {}),
                                     getattr(snapshot.resolved_caption, 'font_face_json', '')]
                            key += ':'+hashlib.sha256(json.dumps(extra, sort_keys=True).encode()).hexdigest()
                        if carrier:
                            key += ':'+repr(carrier.key)
                        cached = raster_cache.get(key)
                        timings['font_and_pixel_key_seconds'] += time.perf_counter()-began
                        if key not in submitted and cached is None:
                            cached = restore(persistent, temp/f'caption-{i}.png', width, height)
                            if cached is None:
                                geometry = {}
                                future = pool.submit(measured_still, carried_still, authored, cue.get('layoutOffsetY', 0.), carrier,
                                    origin_ms+cue['startMs'], width=width, height=height, diagnostics=geometry
                                    ) if carrier else pool.submit(measured_still, render_live_snapshot, snapshot,
                                    width=width, height=height, diagnostics=geometry)
                                submitted[key] = (future, geometry)
                        batch.append((i, cue, (snapshot, persistent, key, cached, submitted.get(key)), None))
                    except Exception as exc:
                        batch.append((i, cue, None, exc))
                        break
                yield from batch
                offset += count

        def measured_still(render, *args, **kwargs):
            began = time.perf_counter()
            image = render(*args, **kwargs)
            return image, time.perf_counter()-began

        def raster_progress(payload):
            data=dict(payload)
            if data.get('percent') is not None:data['percent']=float(data['percent'])*.7
            if progress:progress(data)
        def prepare(order, stream=None):
            nonlocal invisible_count, persistent_hits, rasterized
            raster_start = time.perf_counter()
            timings.update(visual_snapshot_seconds=0., font_and_pixel_key_seconds=0.,
                           glyph_effects_worker_seconds=0.)
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix='caption-raster') as pool, StaticCaptionPreparation(len(props['cues']),raster_progress if progress and not stream else None,trace,identity=dict(
                    job_id=(job.export_context or {}).get('job_id'),project_id=project.project_id,
                    project_revision=(job.export_context or {}).get('project_revision'))) as preparation:
                for i, cue, task, preparation_error in raster_jobs(pool, order, stream):
                    if cancelled and cancelled():raise InterruptedError('render cancelled')
                    preparation.task(i,cue['id'])
                    snapshot=None
                    detail=dict(task_index=i,cue_id=cue['id'],output=[width,height],dpr=1,
                                stable_cue_id=cue['id'].removesuffix('#tr'),
                                layer='translation' if cue['id'].endswith('#tr') else 'original',
                                start_ms=cue['startMs'],end_ms=cue['endMs'],renderer='render_static_graph/qt-static',
                                requested_size=[job.settings.width,job.settings.height],
                                media_size=[project.media.width,project.media.height])
                    try:
                        if preparation_error is not None:
                            raise preparation_error
                        snapshot, persistent_key, key, restored, rendering = task
                        from ..rendering.static_export_cache import store
                        detail.update(snapshot_hash=snapshot.stable_hash(),cache_identity=key,
                            text_length=len(snapshot.text),text_digest=digest(snapshot.text),
                            display_summary=dict(length=len(snapshot.text),digest=digest(snapshot.text)),
                            font_family=snapshot.font_family,font_size=snapshot.font_size,
                            font_weight=snapshot.font_weight,italic=snapshot.italic,
                            resolved_style_hash=getattr(snapshot.resolved_caption,'style_hash',None),
                            playres=[snapshot.playres_x,snapshot.playres_y],position=[snapshot.position_x,snapshot.position_y],
                            scale=[snapshot.scale_x,snapshot.scale_y],rotation=snapshot.rotation,
                            sample='time_independent',appearance_generation=snapshot.appearance_generation)
                        import json
                        detail['resolved_font']=json.loads(getattr(snapshot.resolved_caption,'font_face_json','{}'))
                        layout=json.loads(getattr(snapshot.resolved_caption,'layout_json','{}'))
                        detail['layout']={name:value for name,value in layout.items() if name in
                                          {'line_widths','line_heights','line_ascents','ink_bounds','max_width'}}
                        cached=raster_cache.get(key)
                        reused=cached is not None
                        if cached is None:
                            cached=restored
                            reused=cached is not None
                            if reused:persistent_hits+=1
                            if reused and trace:trace('static_caption_asset_cache',dict(cue_id=cue['id'],hit=True))
                        if cached is None:
                            preparation.step('raster')
                            rasterized+=1
                            future, geometry = rendering
                            image, elapsed = future.result()
                            timings['glyph_effects_worker_seconds'] += elapsed
                            detail['raster_geometry']=geometry
                            preparation.step('alpha')
                            bounds,nonzero=alpha_metrics(image)
                            detail.update(image_mode=str(image.format()),image_size=[image.width(),image.height()],
                                          alpha_nonzero=nonzero,alpha_bounds=bounds)
                            empty_reason=intentional_empty_reason(snapshot) if bounds is None else None
                            if bounds is None and cue['id'] in carriers and not geometry.get('glyph_path_empty'):
                                empty_reason=empty_reason or 'carried_out_of_the_picture'
                            if bounds is None:
                                detail['reason_code']=empty_reason or 'unexpected_empty_raster'
                                if trace:trace('static_caption_empty',detail)
                                from ..diagnostics.event_log import emit
                                emit('video.export.caption_pixels',level='INFO' if empty_reason else 'ERROR',
                                     result='intentionally_invisible' if empty_reason else 'failed',**detail)
                                if not empty_reason:
                                    detail['first_empty_stage']=('glyph_layout' if geometry.get('glyph_path_empty') else
                                        'transform_or_clip' if geometry.get('glyph_intersects_canvas') is False else 'paint_or_composite')
                                    raise RuntimeError(f"静态字幕 {i}（ID {cue['id']}）的生产像素为空；"
                                                       f"原因 unexpected_empty_raster，画布 {width}×{height}。")
                                cached=(None,None,empty_reason)
                            else:
                                preparation.step('save')
                                path=temp/f'caption-{i}.png'
                                # Crop once in memory, preserving canonical full-canvas
                                # coordinates. Avoid writing and decoding a full PNG
                                # for every cue before discovering the first failure.
                                if not image.copy(QRect(*bounds)).save(str(path)):
                                    raise OSError('Cannot write static caption raster')
                                x,y,w,h=bounds
                                cached=(path,(x,y,x+w,y+h),None)
                                store(persistent_key,path,cached[1],width,height)
                            raster_cache[key]=cached
                        if cancelled and cancelled():raise InterruptedError('render cancelled')
                        path,box,empty_reason=cached
                        layer = None
                        if empty_reason:
                            invisible_count+=1
                            if reused and trace:trace('static_caption_empty',dict(detail,reason_code=empty_reason))
                        else:
                            layer = dict(path=path, bounds=box, start=max(0, cue['startMs']/1000),
                                         end=min(duration, cue['endMs']/1000), raster_detail=detail)
                        if stream:
                            stream.publish(i, layer)
                        elif layer is not None:
                            layers.append(layer)
                        preparation.done(reused=reused)
                    except InterruptedError:
                        raise
                    except Exception as exc:
                        preparation.failed+=1
                        detail.update(failed_step=preparation.stage,task_elapsed_ms=(time.perf_counter()-preparation.task_started)*1000)
                        preparation.step('failed');preparation.report(force=True)
                        try:
                            folder=retain_static_failure(project,props,job,i,snapshot,detail,exc)
                            if trace:trace('static_caption_failure_artifact',dict(detail,local_artifact=str(folder)))
                        except Exception as artifact_error:
                            if trace:trace('static_caption_evidence_failed',dict(task_index=i,error_type=type(artifact_error).__name__))
                        raise ExportFailure(str(exc),stage=STAGE_ADVANCED_RENDER,
                            category='output_io' if isinstance(exc,OSError) else 'subtitle_render',
                            cue_id=cue['id'],cue_index=i,cue_time_ms=cue['startMs']) from exc
            timings['subtitle_stills']=time.perf_counter()-raster_start
            if stream:
                stream.write_index(temp, fps)
            began = time.perf_counter()
            from ..rendering.advanced_renderer import _trim_overlay_cache
            _trim_overlay_cache()
            timings['cache_trim_seconds'] = time.perf_counter()-began
            job.completion_metadata['caption_assets']=dict(static=dict(total=len(props['cues']),
                rendered=rasterized,hits=persistent_hits))

        encoder = None
        stream = None
        # A resolved raster composition cannot use the direct-transition route.
        # Its CUDA lane can consume the exact Qt stills as they become available.
        if (job.composition_resolved and job.export_context.get('raw_video_input')
                and not native_cues and not job.direct_video_graph and len(props['cues']) >= 16
                and job.settings.encoder in ('h264_nvenc', 'hevc_nvenc')):
            from .static_caption_stream import CaptionStream
            from .static_caption_cuda import attempt
            from .export_run_log import note_export
            from .export_performance import export_phase
            with export_phase('static_encoder_selection'):
                encoder = select_encoder(ffmpeg, job.settings)
            with export_phase('static_scene_schedule'):
                stream = CaptionStream(props['cues'], fps, duration, width, height, prepare, origin_ms/1000)
            try:
                if progress:
                    progress(export_progress(STAGE_ADVANCED_RENDER, message='按画面顺序准备静态字幕…'))
                result = attempt(job, ffmpeg, stream.sparse, encoder, width, height, fps, duration,
                                 progress, cancelled, trace)
                if stream.future is not None:
                    stream.finish()
                    layers.extend(stream.layers[i] for i in range(len(props['cues'])) if stream.layers[i])
                if result is not None:
                    timings.update(wall=time.perf_counter()-started, encoder=encoder, streamed=True,
                                   sparse_scenes=len(stream.sparse['spans']), source_captions=len(layers))
                    note_export('static_caption_timings', timings)
                    notify_after_publication(job, trace, 'static_caption_timings', timings)
                    return result
            finally:
                stream.close()
        if stream is None or stream.future is None:
            prepare(range(len(props['cues'])))
        filters=[];inputs=[];native_filter=None
        # Building a native segment deep-copies the source project. The
        # all-static path has no ASS layer to compile.
        native = native_captions(project, origin_ms, end_ms) if native_cues else None
        base='[staticfps]'
        from .native_frame_windows import painter_yuv
        convert = painter_yuv(job) + 'format=yuv444p,' if job.export_context.get('raw_video_input') else ''
        filters.append(f'[0:v]{convert}fps={fps:.12g}:round=near:start_time=0[staticfps]')
        # The source was proved identical by prepared_video_job; non-identity
        # graphs arrive as the existing composition at the requested range.
        filters.append(f'{base}scale={width}:{height}[scaled]');base='[scaled]'
        if native and native.cues:
            ass=temp/'native.ass';ass.write_text(compile_ass(native),encoding='utf-8-sig')
            fonts = Path(__file__).resolve().parents[2]/'assets/fonts'
            ass_filter=f'ass=filename={_ffmpeg_filter_path(ass)}:fontsdir={_ffmpeg_filter_path(fonts)}'
            native_filter=f'{CAPTION_PICTURE},{ass_filter}'
            from fractions import Fraction
            from .cut_frames import HALF
            from .native_frame_windows import _caption_clock
            rate = Fraction(str(fps)).limit_denominator(100100)
            filters.append(f'{base}{_caption_clock(Fraction(str(start)) + HALF, rate)},{native_filter},setpts=PTS-STARTPTS,settb=1/({rate})[native]')
            base = '[native]'
        total_png=sum(path.stat().st_size for path in {layer['path'] for layer in layers})
        schedule_start=time.perf_counter()
        if progress:progress(export_progress(STAGE_ADVANCED_RENDER,message='合成静态字幕变化场景…',percent=70))
        def scheduled(done,total):
            if progress:progress(export_progress(STAGE_ADVANCED_RENDER,
                message=f'合成字幕场景 {done}/{total}…',percent=70+30*done/total))
        sparse=build_caption_timeline(layers,temp,fps=fps,duration=duration,origin=origin_ms/1000,cancelled=cancelled,progress=scheduled)
        if progress:progress(export_progress(STAGE_ADVANCED_RENDER,message='静态字幕准备完成',percent=100))
        timings.update(caption_schedule=time.perf_counter()-schedule_start,
                       sparse_scenes=sparse['scenes'],caption_cache_peak_bytes=sparse['cache_peak_bytes'],
                       source_captions=len(layers))
        encoder=encoder or select_encoder(ffmpeg,job.settings)
        if job.settings.incremental and job.direct_video_graph:
            from .delta_export import render_stills
            result = render_stills(job, ffmpeg, sparse, native_filter, temp/'native.ass', encoder,
                                   width, height, fps, duration, progress, cancelled, trace)
            if result is not None:
                return result
        device_timeline = sparse
        if native_filter:
            from .gpu_caption_layers import CROP_FILTERS, enabled
            from .mixed_static_layers import mixed_timeline
            from .native_frame_windows import NativeRouteUnavailable
            from .export_run_log import note_export
            device_timeline = None
            code = 'off' if not enabled(job) else 'encoder' if encoder not in CROP_FILTERS else ''
            if not code:
                try:
                    device_timeline = mixed_timeline(ffmpeg, ass, ass_filter, layers, temp, width,
                                                     height, fps, start, duration, cancelled)
                except InterruptedError:
                    raise
                except (NativeRouteUnavailable, OSError, ValueError, subprocess.SubprocessError) as exc:
                    code = 'layout' if isinstance(exc, NativeRouteUnavailable) else 'error'
                    note_export('mixed_caption_fallback', dict(reason=str(exc)[:400]))
            if code:
                job.completion_metadata['caption_route'] = dict(route='cpu', reason=code)
        def record_mixed(on_card):
            from .export_run_log import note_export
            receipt = job.completion_metadata
            route = receipt.get('caption_route') or {}
            if on_card and route.get('route') != 'card':
                route = dict(route='card', static=True, segments=receipt.get('parallel_segments') or 1)
            if not on_card and route.get('route') != 'cpu':
                route = dict(route='cpu', reason='static_failed')
            receipt['caption_route'] = route
            reason = route.get('reason', '')
            data = dict(engine=route['route'], fallback=not on_card and reason not in ('off', 'encoder'),
                        reason=reason, combined=on_card)
            job.completion_metadata['mixed_captions'] = data
            note_export('mixed_captions', data)

        if device_timeline is not None and (stream is None or stream.future is None):
            from .static_caption_cuda import attempt
            result = None
            if job.direct_video_graph:
                from dataclasses import replace
                from .transition_cuda import attempt as try_device
                proposed = replace(job, ass_path='', settings=replace(job.settings,width=width,height=height,fps=fps,encoder=encoder))
                result = try_device(ffmpeg,proposed,progress=progress,cancelled=cancelled,trace=trace,sparse=device_timeline)
            if result is None:
                result = attempt(job, ffmpeg, device_timeline, encoder, width, height, fps, duration, progress, cancelled, trace)
            if result is not None:
                from .export_run_log import note_export
                if native_filter:
                    record_mixed(True)
                    timings['sparse_scenes'] = device_timeline['scenes']
                timings.update(wall=time.perf_counter()-started, encoder=encoder, temporary_png_bytes=total_png)
                note_export('static_caption_timings', timings)
                notify_after_publication(job, trace, 'static_caption_timings', timings)
                return result
        if native_filter:
            record_mixed(False)
        from dataclasses import replace
        from .static_caption_fallback import attempt as parallel_cpu, thread_budget
        effective = replace(job, settings=replace(job.settings, width=width, height=height,
                            fps=fps, encoder=encoder), duration_seconds=duration)
        encode_start = time.perf_counter()
        result = parallel_cpu(effective, ffmpeg, sparse, native_filter, progress, cancelled, trace)
        if result is not None:
            from .export_run_log import note_export
            timings.update(wall=time.perf_counter()-started, encoder=encoder,
                           parallel_total=time.perf_counter()-encode_start, temporary_png_bytes=total_png)
            note_export('static_caption_timings', timings)
            notify_after_publication(job, trace, 'static_caption_timings', timings)
            return result
        layers=[sparse]
        box=sparse['bounds']
        inputs=caption_input(sparse)
        pre,label=caption_filter(sparse,'[1:v]',fps)
        if pre:filters.append(pre.rstrip(';'))
        from .caption_composite_region import append_region_overlay
        base=append_region_overlay(filters,base,label,bounds=box,width=width,height=height,
            pixel_format=job.settings.pixel_format,tag='captioned')
        command=[str(ffmpeg),'-hide_banner','-loglevel','level+info','-xerror','-y','-benchmark']
        if job.direct_video_graph:
            from .export_filtergraph import compile_video_filtergraph
            command+=compile_video_filtergraph(ffmpeg,effective,'null',caption_overlays=layers,caption_filter=native_filter)
        else:
            filters_n, decoder_n = thread_budget()
            command += ['-filter_complex_threads', str(filters_n), '-threads', str(decoder_n)]
            if start>0 and not job.composition_resolved:command+=['-ss',f'{start:.9f}']
            from .video_export import composed_input_args
            media_args, audio_map = composed_input_args(job, inputs)
            from .caption_composite_region import exact_graph
            command += [*media_args, '-t',f'{duration:.9f}','-filter_complex',exact_graph(';'.join(filters)),'-map',base]
            if audio_map:
                command += ['-map', audio_map]
        command+=['-c:v',encoder,*_quality_arguments(encoder,job.settings),'-pix_fmt',job.settings.pixel_format,'-r',f'{fps:.12g}']
        preset=encoder_preset(encoder,job.settings.preset)
        if preset:command+=['-preset',preset]
        if job.settings.profile:command+=['-profile:v',job.settings.profile]
        if job.settings.level:command+=['-level:v',job.settings.level]
        if job.settings.gop>0:command+=['-g',str(job.settings.gop)]
        if job.settings.b_frames>=0:command+=['-bf',str(job.settings.b_frames)]
        if job.settings.audio_codec=='none':command+=['-an']
        elif job.settings.audio_codec=='copy' and not job.direct_video_graph:command+=['-c:a','copy']
        else:
            command+=['-c:a','libopus' if job.settings.audio_codec=='opus' else 'aac','-b:a',f'{job.settings.audio_bitrate_kbps}k']
            if job.settings.audio_sample_rate:command+=['-ar',str(job.settings.audio_sample_rate)]
            if job.settings.audio_channels:command+=['-ac',str(job.settings.audio_channels)]
        if job.composition_resolved:
            from .video_export import composed_video_frame_count
            frames=composed_video_frame_count(job)
            if frames is not None:command+=['-frames:v',str(frames)]
        if job.settings.container in {'mp4','mov'}:command+=['-movflags','+faststart']
        command+=['-progress','pipe:1','-nostats',str(partial)]
        if trace:trace('static_caption_command',command)
        if progress:progress(export_progress(STAGE_ENCODE,message='连续合成字幕与视频并编码…',duration_seconds=duration))
        current={}
        def line(value):
            key,separator,val=value.partition('=')
            if separator:current[key]=val
            if key=='progress':
                if progress:
                    progress(export_progress(STAGE_ENCODE,message='连续合成字幕与视频并编码…',
                        out_time_us=current.get('out_time_us'),frame=current.get('frame',''),
                        fps=current.get('fps',''),speed=current.get('speed',''),
                        video_time_seconds=int(current.get('frame') or 0)/fps,duration_seconds=duration))
                current.clear()
        from .export_preview import run_streaming_with_preview
        encode_start=time.perf_counter()
        def run_static(command, **kwargs):
            return _run_static_command(command, temp, _run_streaming_process, **kwargs)
        code,log=run_streaming_with_preview(command,job,run_static,on_line=line,cancelled=cancelled,
            warning=(lambda text:progress({'notice':text})) if progress else None)
        timings['encode']=time.perf_counter()-encode_start
        if code:raise ffmpeg_failure(code,log,encoder=encoder,fps=fps)
        if progress:progress(export_progress('validate',message='检查成片…'))
        validate_start=time.perf_counter();metadata=validate_output(ffmpeg,partial,duration=duration,fps=fps,cancelled=cancelled,preview_path=job.completion_preview_path, **output_validation_options(job))
        timings['validate']=time.perf_counter()-validate_start
        publish_output(partial, output, job, metadata, cancelled=cancelled)
        timings.update(wall=time.perf_counter()-started,static_images=len(layers),intentionally_invisible=invisible_count,temporary_png_bytes=total_png,encoder=encoder)
        from .export_run_log import note_export
        note_export('static_caption_timings', timings)
        notify_after_publication(job, trace, 'static_caption_timings', timings)
        notify_after_publication(job, trace, 'validated_output', metadata)
        notify_after_publication(job, progress, export_progress(STAGE_VALIDATE,message='导出完成',percent=100))
    return output
