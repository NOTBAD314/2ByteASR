"""Freeze track gain and audio routing into an export's timeline-local mix."""
from fractions import Fraction

from ..timeline.studio_track_gain import track_gain_db, gain_amplitude


MIX_SAMPLE_RATE = 48000


def capture_audio_mix(project):
    from ..playback.audio_graph import capture_audio_graph
    return capture_audio_graph(project)['segments']


def audio_mix_arguments(ffmpeg, job, layers, *, require_audio=False):
    inputs, filters, label = compile_audio_mix(ffmpeg, job, layers, audio_verified=require_audio,
                                              measure_clips=require_audio)
    if not label:
        return ['-an']
    # Recognition, speech cuts and repairs of a film with a hundred cuts were too long for a Windows command line.
    from .export_filtergraph import script_long_filtergraph
    return script_long_filtergraph([*inputs,'-filter_complex_threads','1','-filter_complex',';'.join(filters),
                                    '-map',label,'-c:a','pcm_s16le'])


def compile_audio_mix(ffmpeg, job, layers, *, input_offset=1, sample_rate=MIX_SAMPLE_RATE, channels=2,
                      audio_only=False, audio_verified=False, measure_clips=False):
    from .timeline_media import resolve_audio_layers
    if not audio_only:
        layers, _ = resolve_audio_layers(layers, ffmpeg)
    from ..playback.audio_engine import _atempo_chain
    from .studio_render import media_has_audio
    start = float(job.start_seconds or 0.)
    duration = float(job.duration_seconds or max(.001, job.video_graph['duration_ms']/1000-start))
    from .shared_input import (AudioClip, audio_blocks, audio_lanes, audio_readers, audio_streams, cut_out, fan_out,
                               microseconds, reader_input)
    clips, sources, chains = [], [], []         # clips on the mix clock, their inputs, their filters
    checked = {}
    for layer in layers:
        a, b = max(start, layer['timeline_in_ms']/1000), min(start+duration, layer['timeline_out_ms']/1000)
        source = layer['source_path']
        if b <= a:
            continue
        if source not in checked:
            checked[source] = True if audio_verified else media_has_audio(ffmpeg, source)
        if not checked[source]:
            continue
        rate = layer['playback_rate']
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
        head=(f'asetpts=N/SR/TB,atrim=start={source_start:.6f}:duration={(b-a)*rate:.6f},'
              if content_clock else f'atrim=start={source_start:.6f},' if 0 < source_start < .25 else '')
        if precise_cut and not content_clock:
            head = f'atrim=start={preroll:.6f}:duration={(b-a)*rate:.6f},'
        elif not content_clock and source_start >= .25:
            head = f'atrim=start={seek_preroll:.6f},'
        # 2026-10-24 multi-track: a late further stream keeps its delay (never FLV).
        from ..playback.audio_engine import stream_lead_filter
        lead = '' if content_clock else stream_lead_filter(layer.get('stream_start_ms', 0.), source_start * 1000)
        tempo_padding = 'apad=pad_dur=0.1,' if abs(rate-1.) > .001 else ''
        from ..playback.audio_envelope import envelope_filter
        envelope=envelope_filter(layer.get('audio_envelopes',()),origin_ms=a*1000,end_ms=b*1000,channels=channels)
        measurement = (f'astats@asrclip{len(clips)}=metadata=0:reset=0:'
                       'measure_perchannel=none:measure_overall=Number_of_samples,') if measure_clips else ''
        gain = f'volume={gain_amplitude(layer["gain_db"]):.9f}'
        at, cut = Fraction(0), None
        if not content_clock:
            at = Fraction(seek[1]) if seek else at
            behind = preroll if precise_cut else seek_preroll if source_start >= .25 else source_start
            if rate == 1 and not (lead or envelope or measurement):
                cut = microseconds(at), microseconds(f'{behind:.6f}'), microseconds(f'{b-a:.6f}')
        clips.append(AudioClip(source, int(layer.get('stream_index',0)), at, None if content_clock else Fraction(input_args[input_args.index('-t')+1]),
            Fraction(str(source_start)), Fraction(str(source_start+(b-a)*rate)), a-start, b-start, rate, layer.get('track_id'), cut,
            gain if layer['gain_db'] else ''))
        sources.append(input_args)
        chains.append(f'{head}asetpts=PTS-STARTPTS,{lead}{tempo_padding}{_atempo_chain(rate)},'
            f'asetpts=N/SR/TB,atrim=duration={b-a:.6f},{gain},aresample={sample_rate},'
            f'{measurement}{envelope}')
    # Neighbours of one recording share a reader, and clips that follow each other share a lane of the mix.
    # Both give the samples that one input and one lane per clip give (of Matroska and FLV: see audio_streams).
    sharing = (getattr(job, 'export_context', None) or {}).get('shared_decode') != 'off'
    opened = {}
    for clip, arguments in zip(clips, sources):
        opened.setdefault(clip.path, set()).add(arguments)
    several = len({(clip.path, clip.stream) for clip in clips}) > 1
    streams = {path: audio_streams(path) for path, wanted in opened.items() if several or sharing and len(wanted) > 1}

    def format_of(clip):
        rows = streams.get(clip.path) or ()
        return rows[clip.stream] if clip.stream < len(rows) else None
    # The mix takes the layout of its first clip. One mono voice at the start made a whole stereo film mono.
    widths = {row['channels'] for row in map(format_of, clips) if row}
    layout = f'aformat=channel_layouts={channels if audio_only else max(widths)}c,' if len(widths) > 1 else ''
    readers = []
    if sharing:
        able = [clip if clip.window is not None and (format_of(clip) or {}).get('shared') else None for clip in clips]
        readers = [reader for reader in audio_readers(able) if len({sources[i] for i in reader}) > 1]
    shared = {index: reader for reader in readers for index in reader}
    blocks = audio_blocks(clips, shared, streams, sample_rate)
    chains = [chain + layout for chain in chains]
    inputs, filters, labels, pads, input_indices = [], [], [], {}, {}
    for block in blocks:
        index, clip = block[0], clips[block[0]]
        if index in pads:
            continue
        number = input_offset + len(input_indices)
        if index in shared:
            reader = shared[index]
            origin, window = reader_input([clips[i] for i in reader])
            inputs.extend([*window, '-i', clip.path])
            input_indices[tuple(reader)] = number
            served = [item for item in blocks if shared.get(item[0]) is reader]
            for number_in_file in sorted({clips[i].stream for i in reader}):
                members = [item for item in served if clips[item[0]].stream == number_in_file]
                wanted, joined = [], []
                for item in members:
                    part = [clips[i] for i in item]
                    sound = f'clip{item[0]}sound'
                    pads[item[0]] = f'[{sound}]'
                    if len(part) == 1:
                        wanted.append((sound, part[0].seek, part[0].window, part[0].cut))
                        if part[0].cut:
                            chains[item[0]] = ((f'{part[0].gain},' if part[0].gain else '')
                                + (f'aresample={sample_rate},' if format_of(part[0])['rate'] != sample_rate else '') + layout)
                        continue
                    zero, _ = reader_input(part)
                    begins = Fraction(zero, 1000000)
                    # A little more than the last clip: ending with it could round its last sample away.
                    wanted.append((f'{sound}s', begins, max(c.seek+c.window for c in part)-begins+Fraction(1, 10)))
                    joined += cut_out(f'[{sound}s]', part, zero, streams[clip.path][number_in_file]['rate'],
                                      sample_rate, sound)
                    chains[item[0]] = f'asetpts=N/SR/TB,{layout}'
                filters += fan_out(f'[{number}:a:{number_in_file}]', wanted, origin,
                                   rate=streams[clip.path][number_in_file]['rate'],
                                   tag=f'reader{number}x{number_in_file}x') + joined
        else:
            if sources[index] not in input_indices:
                input_indices[sources[index]] = number
                inputs.extend(sources[index])
            pads[index] = f'[{input_indices[sources[index]]}:a:{clip.stream}]'
    for lane in audio_lanes([(clips[item[0]].track, round(clips[item[0]].begin*sample_rate), round(clips[item[-1]].end*sample_rate))
                             for item in blocks], sample_rate):
        begins = [round(clips[blocks[i][0]].begin*sample_rate) for i in lane]
        parts = []
        for place, index in enumerate(blocks[i][0] for i in lane):
            label = f'gain{index+input_offset}'
            # The first clip waits for its place; every clip lasts until the next one on its lane.
            until = f'apad=whole_len={begins[place+1] - begins[place]},' if place+1 < len(lane) else 'apad=pad_dur=0.1,'
            wait = f'adelay={begins[place]}S:all=1,' if place == 0 else ''
            # The clock comes last: the silence of a clip behind the end of its recording has none.
            filters.append(f'{pads[index]}{chains[index]}{until}{wait}asetpts=N/SR/TB[{label}]')
            parts.append(f'[{label}]')
        if len(parts) > 1:
            joint = f'[lane{len(labels)+input_offset}]'
            filters.append(''.join(parts)+f'concat=n={len(parts)}:v=0:a=1,asetpts=N/SR/TB{joint}')
            parts = [joint]
        labels += parts
    if not labels:
        return [], [], None
    master = next((float(x.get('project_gain_db', 0.)) for x in layers), 0.)
    filters.append(''.join(labels)+f'amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,'
                   f'volume={gain_amplitude(master):.12f},apad,asetpts=N/SR/TB,atrim=duration={duration:.6f}[audio]')
    return inputs, filters, '[audio]'
