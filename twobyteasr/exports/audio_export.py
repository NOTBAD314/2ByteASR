"""Freeze track gain and audio routing into an export's timeline-local mix."""
from ..timeline.studio_track_gain import track_gain_db, gain_amplitude


MIX_SAMPLE_RATE = 48000


def _checked_rate(rate):
    value = float(rate)
    if not .125 <= value <= 8:
        raise ValueError('片段速度必须在 0.125 到 8 倍之间。')
    return value


PITCH = 'playbackPitchV1'


def _pitch_filters(rate, pitch, sample_rate, samples=None, *, ffmpeg=None):
    # Old worktrees and old queue workers may not include the DSP yet.
    try:
        from ..playback.clip_pitch import clip_audio_filter, fit_samples
    except ImportError as exc:
        raise ValueError('当前导出缺少音高处理模块，无法保留片段变调。') from exc
    if ffmpeg is not None and samples is not None:
        from ..playback.audio_engine import bounded_playback_filter
        chain = bounded_playback_filter(ffmpeg, rate, {PITCH: pitch}, sample_rate)
    else:
        chain = clip_audio_filter(rate, {PITCH: pitch}, sample_rate)
    if not chain or chain == 'anull':
        raise ValueError('片段音高处理未生效，已停止导出。')
    if samples is None:
        return chain
    return f'apad=pad_dur=0.5,{chain},{fit_samples(samples, sample_rate)}'


def _bind_pitch(layers):
    """Use the audible graph's owner, even when a linked child's stored settings differ."""
    for row in layers:
        # capture_audio_graph has already selected the owner, validated and
        # copied its pitch. Looking up the waveform again can pick a different
        # clip after a link, detach or split.
        pitch = (row.get('effects') or {}).get(PITCH)
        if not pitch:
            continue
        mode = pitch['mode']
        if not pitch['cents'] and (mode in ('preserve', 'custom')
                                   or (mode == 'natural' and row['playback_rate'] == 1.)):
            continue
        row[PITCH] = dict(pitch)


def require_export_timing(project, layers, begin, end, *, video=False):
    """Check audible owners before any mux, parallel or smart-render shortcut."""
    if video:
        for track in project.video_tracks:
            if track.enabled:
                for clip in track.clips:
                    if clip.enabled and clip.timeline_in_ms < end and clip.timeline_out_ms > begin:
                        _checked_rate(clip.playback_rate)
    else:
        # Audio-only delivery owns a copy of the playback graph.
        _bind_pitch(layers)
    for row in layers:
        if row['timeline_out_ms'] <= begin or row['timeline_in_ms'] >= end:
            continue
        rate = _checked_rate(row['playback_rate'])
        if PITCH in row:
            _pitch_filters(rate, row[PITCH], MIX_SAMPLE_RATE)


def capture_audio_mix(project):
    from ..playback.audio_graph import capture_audio_graph
    layers = capture_audio_graph(project)['segments']
    _bind_pitch(layers)
    return layers


def audio_mix_arguments(ffmpeg, job, layers, *, require_audio=False):
    inputs, filters, label = compile_audio_mix(ffmpeg, job, layers, audio_verified=require_audio,
                                              measure_clips=require_audio)
    if not label:
        return ['-an']
    return inputs+['-filter_complex_threads','1','-filter_complex',';'.join(filters),'-map',label,'-c:a','pcm_s16le']


def compile_audio_mix(ffmpeg, job, layers, *, input_offset=1, sample_rate=MIX_SAMPLE_RATE, channels=2,
                      audio_only=False, audio_verified=False, measure_clips=False):
    from .timeline_media import resolve_audio_layers
    if not audio_only:
        layers, _ = resolve_audio_layers(layers, ffmpeg)
    from ..playback.audio_engine import bounded_playback_filter
    from .studio_render import media_has_audio
    start = float(job.start_seconds or 0.)
    duration = float(job.duration_seconds or max(.001, job.video_graph['duration_ms']/1000-start))
    inputs, filters, labels = [], [], []
    from ..playback.clip_pitch import synchronous_tempo_lanes
    layers = tuple(layers)
    simultaneous = synchronous_tempo_lanes(layers)
    checked = {}
    input_indices = {}
    for layer, aligned in zip(layers, simultaneous):
        a, b = max(start, layer['timeline_in_ms']/1000), min(start+duration, layer['timeline_out_ms']/1000)
        source = layer['source_path']
        if b <= a:
            continue
        if source not in checked:
            checked[source] = True if audio_verified else media_has_audio(ffmpeg, source)
        if not checked[source]:
            continue
        rate = _checked_rate(layer['playback_rate'])
        source_start = layer['source_in_ms']/1000 + (a-layer['timeline_in_ms']/1000)*rate
        # FLV project time is decoded audio-content time. Seeking its packet
        # timestamps can land beyond a recorder gap; trim the continuous PCM
        # clock instead. Reuse one audio decoder per FLV, no video proxy.
        content_clock=audio_only and source.lower().endswith('.flv')
        # Recognition, cue preview, loudness and vocal separation pass a plain
        # start/duration job that has no export context.
        context = getattr(job, 'export_context', None) or {}
        precise_cut = bool((context.get('native_windows') or {}).get('windows')) and not layer.get('stream_start_ms')
        if content_clock:
            input_args = ('-i', source)
        elif precise_cut:
            # Input seeks may return the next AAC packet. Trim by presentation
            # time with a decoded preroll before resetting to the mix clock.
            seek_start = max(0., source_start - 1.)
            preroll = source_start - seek_start
            seek = ('-ss', f'{seek_start:.6f}') if seek_start else ()
            input_args = (*seek, '-t', f'{preroll+(b-a)*rate:.6f}', '-i', source)
        else:
            # Like playback, decode a little before the cut and trim by timestamp: FFmpeg's own seek
            # dropped the AAC frame holding the cut in an M4A (sound 20 ms early, 2026-12-18).
            from ..playback.audio_engine import SEEK_PREROLL_MS
            seek_preroll = min(SEEK_PREROLL_MS / 1000, source_start) if source_start >= .25 else 0.
            seek = ('-ss', f'{source_start - seek_preroll:.6f}') if source_start >= .25 else ()
            span = (b-a)*rate + seek_preroll + (source_start if source_start < .25 else 0) + (.1 if abs(rate-1.) > .001 else 0)
            input_args = (*seek, '-t', f'{span:.6f}', '-i', source)
        if input_args not in input_indices:
            input_indices[input_args] = input_offset + len(input_indices)
            inputs.extend(input_args)
        index = input_indices[input_args]
        head=(f'asetpts=N/SR/TB,atrim=start={source_start:.6f}:duration={(b-a)*rate:.6f},'
              if content_clock else f'atrim=start={source_start:.6f},' if 0 < source_start < .25 else '')
        if precise_cut and not content_clock:
            head = f'atrim=start={preroll:.6f}:duration={(b-a)*rate:.6f},'
        elif not content_clock and source_start >= .25:
            head = f'atrim=start={seek_preroll:.6f},'
        # 2026-10-24 multi-track: a late further stream keeps its delay (never FLV).
        from ..playback.audio_engine import stream_lead_filter
        lead = '' if content_clock else stream_lead_filter(layer.get('stream_start_ms', 0.), source_start * 1000)
        label = f'gain{len(labels)+input_offset}'
        tempo_padding = 'apad=pad_dur=0.1,' if abs(rate-1.) > .001 else ''
        from ..playback.audio_envelope import envelope_filter
        envelope=envelope_filter(layer.get('audio_envelopes',()),origin_ms=a*1000,end_ms=b*1000,channels=channels)
        # Layers summed in groups name their channels (audio_batches.mix_layout); otherwise the first layer decides.
        layout = f'aformat=channel_layouts={layer["channel_layout"]},' if layer.get('channel_layout') else ''
        measurement = (f'astats@asrclip{len(labels)}=metadata=0:reset=0:'
                       'measure_perchannel=none:measure_overall=Number_of_samples,') if measure_clips else ''
        if PITCH in layer:
            # Subtract absolute endpoints to avoid cumulative rounding at 44.1 kHz.
            frames = round((b-start)*sample_rate) - round((a-start)*sample_rate)
            timing = _pitch_filters(rate, layer[PITCH], sample_rate, frames, ffmpeg=ffmpeg)
        else:
            chain = bounded_playback_filter(ffmpeg, rate, None, sample_rate,
                                             synchronous=aligned)
            timing = f'{tempo_padding}{chain},asetpts=N/SR/TB,atrim=duration={b-a:.6f}'
        # Preserve timestamp gaps (e.g. live-stream MP4 packet drops) as silence
        # before asetpts=N/SR/TB flattens timestamps for tempo/trim; FLV audio-only
        # intentionally uses its continuous content clock instead.
        pts_sync = '' if content_clock else 'aresample=async=1:first_pts=0:min_hard_comp=0.001,'
        filters.append(f'[{index}:a:{int(layer.get("stream_index",0))}]{head}asetpts=PTS-STARTPTS,{pts_sync}{lead}{timing},'
            f'volume={gain_amplitude(layer["gain_db"]):.9f},aresample={sample_rate},'
            f'{measurement}{envelope}{layout}apad=pad_dur=0.1,'
            f'adelay={round((a-start)*sample_rate)}S:all=1,asetpts=N/SR/TB[{label}]')
        labels.append(f'[{label}]')
    if not labels:
        return [], [], None
    master = next((float(x.get('project_gain_db', 0.)) for x in layers), 0.)
    # The final trim is still authoritative. Bound the upstream silence
    # too: a sink that stops requesting samples must never feed an infinite pad.
    from math import ceil
    total_samples = max(1, ceil(float(f'{duration:.6f}') * sample_rate))
    filters.append(''.join(labels)+f'amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,'
                   f'volume={gain_amplitude(master):.12f},apad=whole_len={total_samples},asettb=1/{sample_rate},asetpts=N,atrim=duration={duration:.6f}[audio]')
    return inputs, filters, '[audio]'
