"""Bounded, offline delivery checks called by the internal candidate harness."""
import hashlib
import json
from pathlib import Path
from time import monotonic
import traceback

from ..exports.precise_export import inspect_plan
from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
from ..system.platform_media import ffmpeg_tool
from ..system.processes import run_hidden_subprocess


def make_job(target, spans, mode, *, gap=0, ass='', audio='copy'):
    assets, clips, layers = [], [], []
    cursor = 0
    for i, (path, a, b) in enumerate(spans):
        if i:
            cursor += gap
        assets.append(dict(asset_id=str(i), canonical_source=str(path),
                           video_metadata=dict(width=1280, height=720)))
        times = dict(timeline_in_ms=cursor, timeline_out_ms=cursor+b-a,
                     source_in_ms=a, source_out_ms=b, playback_rate=1.)
        clips.append(dict(id=str(i), asset_id=str(i), **times))
        layers.append(dict(source_path=str(path), stream_index=0, gain_db=0, **times))
        cursor += b-a
    graph = dict(width=1280, height=720, fps=60, duration_ms=cursor, media_pool=assets,
                 video_tracks=[dict(id='v', clips=clips)], audio_mix=layers)
    settings = RenderSettings(encoder='h264_nvenc', quality_mode='cq', quality=27,
                              preset='p3', audio_codec=audio)
    return RenderJob(str(spans[0][0]), str(ass), str(target), settings,
                     start_seconds=0, duration_seconds=cursor/1000, video_graph=graph,
                     export_context=dict(delivery_mode=mode, parallel_segments=1))


def _sample(ffmpeg, source, out, *, part_seconds=1.6):
    """Split once-encoded real footage exactly at both an IDR and an AAC frame."""
    import av
    movie = out/'rc_sample.mp4'
    command = [str(ffmpeg), '-nostdin', '-v', 'error', '-ss', '60', '-i', str(source),
               '-t', str(part_seconds*2), '-map', '0:v:0', '-map', '0:a:0', '-vf', 'scale=1280:720,fps=60',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
               '-g', '96', '-sc_threshold', '0', '-bf', '0', '-ar', '48000',
               '-c:a', 'aac', '-b:a', '192k', str(movie)]
    run_hidden_subprocess(command, purpose='RC packet sample', capture_output=True,
                          timeout=12, check=True)
    for i in range(2):
        part = out/f'rc_part{i}.mp4'
        if part.exists():
            raise FileExistsError(part)
        with av.open(str(movie)) as src, av.open(str(part), 'w') as dest:
            streams = [dest.add_stream_from_template(s) for s in src.streams]
            for packet in src.demux():
                if not packet.size:
                    continue
                offset = round(part_seconds/packet.time_base)
                if (packet.pts >= offset) != bool(i):
                    continue
                packet.pts -= i*offset
                packet.dts -= i*offset
                packet.stream = streams[packet.stream.index]
                dest.mux(packet)


def _payloads(path):
    import av
    data = {'video': [], 'audio': []}
    with av.open(str(path)) as src:
        for packet in src.demux():
            if packet.size:
                data[packet.stream.type].append(hashlib.sha256(packet).digest())
    return data


def _inspect(path, row):
    import av
    with av.open(str(path)) as src:
        row['streams'] = [dict(kind=s.type, codec=s.codec_context.name, start=s.start_time,
                               duration=s.duration, time_base=str(s.time_base), frames=s.frames)
                          for s in src.streams]
        row['decoded_audio_samples'] = sum(frame.samples for frame in src.decode(audio=0))


def _gap_check(ffmpeg, job, result):
    """Compare decoded delivery against pre-AAC PCM from the production lane."""
    import numpy as np
    from ..exports.packet_audio import consecutive_audio
    inputs, filters, label = consecutive_audio(ffmpeg, job, job.video_graph, lambda: False)
    chain = ';'.join(filters).replace('[1:a:', '[0:a:').replace('[2:a:', '[1:a:')

    def pcm(*args):
        cmd = [str(ffmpeg), '-nostdin', '-v', 'error', *args, '-f', 'f32le', '-']
        data = run_hidden_subprocess(cmd, purpose='RC seam PCM', capture_output=True,
                                     check=True, timeout=8).stdout
        return np.frombuffer(data, '<f4').reshape(-1, 2)

    expected = pcm(*inputs, '-filter_complex_threads', '1', '-filter_complex', chain, '-map', label)
    actual = pcm('-i', str(result), '-map', '0:a:0')
    lo, hi = 8183*48, 8187*48
    lags, correlations = [], []
    for start in (lo-12000, hi+1024):
        ref = expected[start:start+9600]
        region = actual[start-1024:start+9600+1024]
        score = sum(np.correlate(y, x, 'valid') for x, y in zip(ref.T, region.T))
        energy = np.r_[0, np.cumsum(np.sum(region**2, axis=1), dtype=float)]
        norm = np.sqrt(np.sum(ref**2)*(energy[len(ref):]-energy[:-len(ref)]))
        score = score/np.maximum(norm, 1.e-10)
        correlations.append(float(score[1024]))
        lags.append(int(score.argmax())-1024 if np.max(score) > .001 else None)
    return dict(expected=len(expected), decoded=len(actual), gap_samples=hi-lo,
                zero_before_encode=bool(not expected[lo:hi].any()),
                decoded_gap_rms=float(np.sqrt(np.mean(actual[lo:hi]**2))),
                lag_samples=lags, zero_lag_correlation=correlations)


def _still(path):
    import av
    with av.open(str(path)) as src:
        return next(src.decode(video=0)).to_ndarray(format='gray').astype('int16')


def run(out: Path, app, *, short_fixture=False):
    ffmpeg = ffmpeg_tool()
    results = {'ffmpeg': str(ffmpeg)}
    report = out/'packet.json'

    def check(name, action):
        row = results[name] = {}
        start = monotonic()
        try:
            action(row)
            row['completed'] = True
        except Exception:
            row.update(completed=False, error=traceback.format_exc()[-1600:])
        row['elapsed'] = monotonic()-start
        report.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        if app is not None:
            app.processEvents()

    def deliver(row, job, *, plan_only=False, stop=False):
        deadline = monotonic()+25
        messages = row['messages'] = []

        def progress(item):
            msg = str(item.get('message', ''))
            if msg and msg not in messages and len(messages) < 30:
                messages.append(msg)

        def cancelled():
            return monotonic() > deadline or (stop and '正在处理剪切边界' in messages)

        def trace(event, value):
            if event == 'command_created':
                row.setdefault('commands', []).append(value)

        row['planned'] = inspect_plan(ffmpeg, job, job.video_graph, cancelled)
        if plan_only:
            return
        if not 0 < job.duration_seconds <= (25 if short_fixture else 20):
            raise ValueError('短片时长越界')
        try:
            result = run_render_job(ffmpeg, job, progress=progress, cancelled=cancelled, trace=trace)
        except InterruptedError:
            if not stop or monotonic() > deadline:
                raise
            row['cancelled_clean'] = not Path(job.output_path).exists() and not list(out.glob('*.partial.mp4'))
            return
        if stop:
            raise AssertionError('未能在边界处理阶段取消')
        row['packet'] = job.completion_metadata.get('packet_export')
        row['bytes'] = result.stat().st_size
        _inspect(result, row)
        if result.stem == 'rc_seam':
            row['gap'] = _gap_check(ffmpeg, job, result)
        if row['packet']:
            row['plan_matches'] = row['planned']['strategy'] == row['packet']['strategy']
        if result.stem in ('rc_single', 'rc_join', 'rc_mix'):
            actual = _payloads(result)
            expected = [_payloads(Path(a['canonical_source'])) for a in job.video_graph['media_pool']]
            row['unchanged'] = {kind: actual[kind] == sum((p[kind] for p in expected), [])
                                for kind in actual}

    try:
        paths = json.loads((out/'inputs.json').read_text(encoding='utf-8-sig'))
        if not paths.get('first'):
            raise ValueError('缺少测试素材')
    except Exception:
        results['input_error'] = traceback.format_exc()[-600:]
        report.write_text(json.dumps(results), encoding='utf8')
        return results
    first = Path(paths['first'])
    second = Path(paths.get('second') or first)
    results['same_source'] = first.resolve() == second.resolve()
    long = [(first, 0, 4158183), (second, 4199283, 8544817)]
    short = [(first, 4150000, 4158183), (second, 4199283, 4204096)]
    if short_fixture:
        # Each 11.2s half starts at a joint 96-frame IDR / AAC boundary.
        check('sample', lambda row: _sample(ffmpeg, first, out, part_seconds=11.2))
        both = [(out/f'rc_part{i}.mp4', 0, 11200) for i in range(2)]
        pieces = [(both[0][0], 220, 6400), (both[1][0], 3450, 9450)]
        check('smart', lambda row: deliver(row, make_job(out/'rc_smart.mp4', pieces, 'smart')))
        check('cancel', lambda row: deliver(row, make_job(out/'rc_cancel.mp4', pieces, 'smart'), stop=True))
    else:
        check('plan61', lambda row: deliver(row, make_job(out/'plan.mp4', long, 'smart', gap=4),
                                            plan_only=True))
        check('seam', lambda row: deliver(row, make_job(out/'rc_seam.mp4', short, 'smart', gap=4)))
        check('cancel', lambda row: deliver(row, make_job(out/'rc_cancel.mp4', short, 'smart', gap=4), stop=True))
        check('sample', lambda row: _sample(ffmpeg, first, out))
        both = [(out/f'rc_part{i}.mp4', 0, 1600) for i in range(2)]
    one = both[:1]
    check('single', lambda row: deliver(row, make_job(out/'rc_single.mp4', one, 'lossless')))
    check('join', lambda row: deliver(row, make_job(out/'rc_join.mp4', both, 'lossless')))
    check('mix', lambda row: deliver(row, make_job(out/'rc_mix.mp4', both, 'auto', audio='aac')))
    check('full', lambda row: deliver(row, make_job(out/'rc_full.mp4', one, 'full')))

    def burn(row):
        ass = out/'rc_burn.ass'
        if ass.exists():
            raise FileExistsError(ass)
        ass.write_text('[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n'
                       '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
                       'Dialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,{\\fs64}RC Subtitle 61\n',
                       encoding='utf8')
        target = out/'rc_burn.mp4'
        deliver(row, make_job(target, one, 'full', ass=ass))
        diff = abs(_still(target)-_still(out/'rc_full.mp4'))
        row['subtitle_pixels'] = int((diff[-180:] > 50).sum())
        row['upper_pixels'] = int((diff[:-180] > 50).sum())

    check('burn', burn)
    return results
