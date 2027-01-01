"""Coverage on the final output's half-open frame grid, never on attempted routes."""
from __future__ import annotations


def _union(ranges, count):
    merged = []
    for a, b in sorted(ranges):
        a, b = max(0, int(a)), min(count, int(b))
        if b <= a:
            continue
        if merged and merged[-1][1] >= a:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def _frames(windows):
    return sum(last-first for first, last in windows)


def _output_count(stream, receipt):
    raw = stream.get('nb_frames')
    if raw and str(raw).isdigit() and int(raw) > 0:
        return int(raw), 'validated_stream'
    packet = receipt.get('packet_export')
    if packet:
        return packet['copied_packets'] + packet['encoded_frames'], 'verified_packets'
    # VFR or a container without a verified count must not masquerade as
    # exact measured coverage. Do not invent a frame count from duration.
    return None, 'unavailable'


def published_coverage(job, receipt):
    """Read the *prepared* job synchronously; its stream tokens expire on return."""
    ctx = job.export_context
    video = next((s for s in receipt.get('streams', ()) if s.get('codec_type') == 'video'), {})
    count, basis = _output_count(video, receipt)
    static = ctx.get('static_cuda')
    gop = ctx.get('smart_gop')
    packet = receipt.get('packet_export')
    native = ctx.get('native_windows') or {}
    effect = ctx.get('effect_stream') or {}
    transition = ctx.get('transition_cuda')
    dynamic = receipt.get('moving_caption_intervals', ())
    advanced = [*effect.get('spans', ()), *dynamic]
    black, copied = [], 0
    route = receipt.get('studio_route') or {}
    gpu = False
    if job.settings.output_kind == 'audio':
        engine = 'audio'
    elif 'encoded' in (receipt.get('delta') or {}):
        engine = 'delta_export'
        copied = _frames(receipt['delta']['reused'])
    elif packet:
        engine = packet['strategy']
        copied = packet['copied_packets']
    elif gop:
        engine = 'smart_gop'
        copied = sum(s.stop-s.first for s in gop['spans'] if s.source is not None)
    elif static:
        engine, gpu = 'static_cuda', True
        for cut in static['source_windows']:
            if getattr(cut, 'paint', False):
                advanced.append((cut.first, cut.last))
            elif getattr(cut, 'black', False):
                black.append((cut.first, cut.last))
    elif transition:
        engine, gpu = 'transition_cuda', True
        advanced.append(transition['span'])
    elif ctx.get('static_ffmpeg'):
        engine, gpu = 'static_ffmpeg_cuda', True
    elif ctx.get('cuda_effects_stream'):
        engine, gpu = 'cuda_effects', True
        advanced.append((0, count or 0))
    elif (receipt.get('media_runtime') or {}).get('route') == 'D3D12-NVENC':
        # Only the verified and published native receipt represents this job.
        engine, gpu = 'tb_media_runtime', True
        black = receipt['media_runtime'].get('black_intervals', ())
        advanced.append((0, count or 0))
    elif (ctx.get('raw_video_input') or {}).get('wgpu_format'):
        # A failed attempt can precede an entirely different publication.
        # Only a prepared W8 stream that actually supplied this film counts.
        engine = 'unified_wgpu'
        gpu = (receipt.get('unified_wgpu') or {}).get('device_type') in ('DiscreteGpu', 'IntegratedGpu', 'VirtualGpu')
        advanced.append((0, count or 0))
    elif ctx.get('raw_video_input') or job.composition_resolved:
        engine = 'raster_ffmpeg'
        advanced.append((0, count or 0))
    elif native.get('windows'):
        engine = 'native_windows'
        for window, (kind, _, spec) in native['windows'].items():
            if kind == 'raster':
                advanced.append(window)
            elif kind == 'gap':
                black.append(window)
            elif spec:
                gpu = True
    elif route.get('engine') == 'rust':
        engine = 'rust'
    elif receipt.get('renderer_preparation'):
        engine = 'advanced_ffmpeg'
    elif ctx.get('static_cpu') or receipt.get('caption_assets'):
        engine = 'static_ffmpeg'
    elif native:
        engine, gpu = 'native_gpu', True
    else:
        engine = 'ffmpeg'
    encoder = receipt.get('actual_encoder') or job.settings.encoder
    if packet:
        # The packet copy route may use a different encoder only on edges.
        encoder = 'copy' if not packet['encoded_frames'] else packet.get('encoder')
    if (gop or engine == 'delta_export') and copied == count:
        encoder = 'copy'
    if encoder == 'auto' or engine == 'audio':
        encoder = None
    audio = next((s for s in receipt.get('streams', ()) if s.get('codec_type') == 'audio'), {})
    info = dict(engine=engine, encoder=encoder,
                gpu_encode=encoder.endswith(('_nvenc','_amf','_qsv','_videotoolbox')) if encoder else None,
                gpu_composition=gpu,
                output_frames=count, frame_count_basis=basis, fast_ratio=None, advanced_ratio=None,
                copied_frames=copied, audio_plan=(receipt.get('continuous_audio_mode')
                        or receipt.get('audio_plan') or (packet or {}).get('audio_plan')),
                audio_codec=audio.get('codec_name'), audio_rate=audio.get('sample_rate'),
                first_frame_seconds=receipt.get('first_frame_seconds'),
                first_progress_seconds=receipt.get('first_progress_seconds'),
                source_warmup=ctx.get('source_warmup'),
                first_frame_basis=receipt.get('first_frame_basis'),
                caption_assets=receipt.get('caption_assets'))
    if engine == 'unified_wgpu':
        info['unified_wgpu'] = dict(receipt.get('unified_wgpu') or {})
        info['wgpu_stream'] = dict(receipt.get('wgpu_stream') or {})
    if count:
        painted = _union(advanced, count)
        total = _frames(painted)
        gaps = _union(black, count)
        info.update(advanced_intervals=painted, black_intervals=gaps, black_frames=_frames(gaps),
                    moving_caption_intervals=_union(dynamic, count),
                    fast_frames=count-total, advanced_frames=total, fast_ratio=(count-total)/count,
                    advanced_ratio=total/count, copied_ratio=copied/count)
    return info


class CoverageLog:
    """Collect bounded diagnostics, including retries, without retaining media."""
    def __init__(self):
        self.reasons = []
        self.timings = {}
        self.process = {}

    def observe(self, event, payload):
        if event == 'studio_route' and payload.get('status') not in ('native', 'accepted_soft_shadow_ass'):
            reason = payload.get('reason')
        elif event == 'unified_wgpu' and payload.get('route') == 'legacy':
            reason = payload.get('reason')
        elif event.endswith(('_fallback', '_failure', '_retry')) or event in ('packet_table_distrusted','caption_layers_skipped'):
            reason = payload.get('error') or payload.get('reason') or payload.get('condition')
        else:
            reason = None
        if reason and len(self.reasons) < 24:
            entry = dict(stage=event, reason=str(reason)[:500])
            if entry not in self.reasons:
                self.reasons.append(entry)
        if event == 'process_started' and payload.get('purpose') in (
                'ffmpeg studio render','advanced preview/render child', 'parallel export final mux'):
            self.process[payload.get('process_id')] = payload['purpose']
        elif event == 'process_exited':
            purpose = self.process.pop(payload.get('process_id'), None)
            if purpose:
                self._add(purpose, payload.get('elapsed_seconds'))
        elif event == 'phase_finished' and isinstance(payload.get('name'), str):
            self._add(payload['name'], payload.get('seconds'))
        elif event in ('raster_pcm','timestamp_index','validation_finished'):
            self._add(event, payload.get('seconds'))
        elif event in ('static_caption_timings', 'advanced_timings', 'static_cuda', 'video_composition_timings'):
            for key, value in payload.items():
                if key.endswith('_seconds') or key in ('wall','encode','validate','subtitle_stills',
                        'caption_schedule','remotion','ffmpeg_composite','mux','decode_wait'):
                    self._add(event+'.'+key, value)

    def _add(self, name, seconds):
        if isinstance(seconds, (float,int)) and not isinstance(seconds,bool):
            self.timings[name] = self.timings.get(name, 0.) + seconds

    def finish(self, receipt, failure):
        self._add('publication', receipt.get('publication_seconds'))
        info = receipt.get('render_coverage') or dict(engine=None, fast_ratio=None, advanced_ratio=None)
        info.update(published=bool(receipt.get('output_path')), fallback_reasons=self.reasons,
                    stage_seconds=self.timings, stages_may_overlap=True,
                    elapsed_seconds=receipt.get('elapsed_seconds'))
        if failure:
            info['failure_stage'] = failure.get('stage')
        return info
