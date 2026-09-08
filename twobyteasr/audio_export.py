"""Freeze track gain and audio routing into an export's timeline-local mix."""
from .studio_track_gain import track_gain_db, gain_amplitude


def capture_audio_mix(project):
    from .audio_playback_graph import AudioPlaybackGraph, solo_track_ids
    from .studio_media_pool import effective_audio_master_track_id
    assets = {a.asset_id: a for a in project.media_pool}
    linked = {g.video_track_id: g.audio_track_id for g in project.av_track_groups}
    audio = {a.id: a for a in project.audio_tracks}
    layers = []
    tracks = list(project.video_tracks) + [t for t in project.audio_tracks if t.id not in linked.values()]
    for track in tracks:
        sound = audio.get(linked.get(track.id), track)
        if sound.muted or not sound.enabled:
            continue
        for clip in track.clips:
            asset = assets.get(clip.asset_id)
            if asset is None or asset.offline or (asset.audio_metadata or {}).get("has_audio") is False:
                continue
            if not getattr(clip, "audio_enabled", clip.enabled):
                continue
            layers.append(dict(track_id=track.id, clip_id=clip.id, source_path=asset.canonical_source,
                timeline_in_ms=clip.timeline_in_ms, timeline_out_ms=clip.timeline_out_ms,
                source_in_ms=clip.source_in_ms, source_out_ms=clip.source_out_ms,
                playback_rate=getattr(clip, "playback_rate", 1.), gain_db=track_gain_db(project, track.id),
                audio_enabled=True, track_muted=False))
    boundaries = sorted({p for x in layers for p in (x['timeline_in_ms'], x['timeline_out_ms'])})
    graph = AudioPlaybackGraph()
    result = []
    for start, end in zip(boundaries, boundaries[1:]):
        active = list({x['track_id']: x for x in layers if x['timeline_in_ms'] <= start < x['timeline_out_ms']}.values())
        master = effective_audio_master_track_id(project, tuple(x['track_id'] for x in active),
            selected_track_id=str(project.studio_state.get('selected_video_track_id') or ''))
        graph.configure(master_track_id=master, solo_track_ids=solo_track_ids(project))
        decision = graph.decide(active)
        ids = decision.mix_track_ids if decision.mix_mode else (decision.audible_track_id,)
        for layer in active:
            if layer['track_id'] not in ids:
                continue
            rate = layer['playback_rate']
            result.append({**layer, 'source_in_ms': layer['source_in_ms']+round((start-layer['timeline_in_ms'])*rate),
                'source_out_ms': min(layer['source_out_ms'], layer['source_in_ms']+round((end-layer['timeline_in_ms'])*rate)),
                'timeline_in_ms': start, 'timeline_out_ms': end})
    return result


def audio_mix_arguments(ffmpeg, job, layers):
    from .audio_engine import _atempo_chain
    from .studio_render import media_has_audio
    start = float(job.start_seconds or 0.)
    duration = float(job.duration_seconds or max(.001, job.video_graph['duration_ms']/1000-start))
    inputs, filters, labels = [], [], []
    checked = {}
    for layer in layers:
        a, b = max(start, layer['timeline_in_ms']/1000), min(start+duration, layer['timeline_out_ms']/1000)
        source = layer['source_path']
        if b <= a:
            continue
        if source not in checked:
            checked[source] = media_has_audio(ffmpeg, source)
        if not checked[source]:
            continue
        rate = layer['playback_rate']
        source_start = layer['source_in_ms']/1000 + (a-layer['timeline_in_ms']/1000)*rate
        index = len(labels)+1  # rawvideo is input zero
        inputs += (['-ss', f'{source_start:.6f}'] if source_start >= .25 else [])
        inputs += ['-t', f'{(b-a)*rate+(source_start if source_start < .25 else 0):.6f}', '-i', source]
        head = f'atrim=start={source_start:.6f},' if 0 < source_start < .25 else ''
        label = f'gain{index}'
        tempo_padding = 'apad=pad_dur=0.1,' if abs(rate-1.) > .001 else ''
        filters.append(f'[{index}:a:0]{head}asetpts=PTS-STARTPTS,{tempo_padding}{_atempo_chain(rate)},'
            f'atrim=duration={b-a:.6f},volume={gain_amplitude(layer["gain_db"]):.9f},aresample=48000,'
            'apad=pad_dur=0.1,'
            f'adelay={round((a-start)*48000)}S:all=1[{label}]')
        labels.append(f'[{label}]')
    if not labels:
        return ['-an']
    filters.append(''.join(labels)+f'amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,'
                   f'apad,atrim=duration={duration:.6f}[audio]')
    return inputs+['-filter_complex_threads','1','-filter_complex',';'.join(filters),'-map','[audio]','-c:a','pcm_s16le']
