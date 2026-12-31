"""Windows RC audio benchmark. Use a new scratch directory and two long MP4 inputs at project 61 offsets."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from scipy.signal import correlate

ROOT = Path(__file__).resolve().parents[1]
RATE = 48000
sys.path.insert(0, str(ROOT))


def invoke(cmd, data=None):
    return subprocess.run(cmd, input=data, capture_output=True, timeout=12, check=True).stdout


def compare(ref, decoded, marks):
    size = min(len(ref), len(decoded))
    a, b = ref[:size], decoded[:size]
    noise = np.mean((a-b)**2)
    result = dict(raw_samples=len(decoded), expected=len(ref),
                  correlation=float(np.corrcoef(a.ravel(), b.ravel())[0, 1]),
                  snr_db=float(10*np.log10(np.mean(a*a)/max(noise, 1e-20))),
                  peak=float(np.max(np.abs(b))), windows=[])
    for mark in marks:
        lo, hi = max(0, mark-12000), min(size, mark+12000)
        x, y = a[lo:hi], b[lo:hi]
        score = sum(correlate(u, v, method='fft') for u, v in zip(y.T, x.T))
        result["windows"].append(dict(at=mark, lag=int(score.argmax()+1-len(x))
                                     if np.max(score) > .001 else None,
                                     rms_error=float(np.sqrt(np.mean((x-y)**2)))))
    return result


def signals(ffmpeg):
    voice = invoke([ffmpeg, '-v', 'error', '-i', ROOT/'assets/diagnostics/speech_zh.wav',
                    '-ar', '48000', '-ac', '2', '-f', 'f32le', '-'])
    speech = np.frombuffer(voice, '<f4').reshape(-1, 2)
    piano = []
    t = np.arange(24000)[:, None]/RATE
    for note in [60, 64, 67, 71, 69, 65, 62, 59]*3:
        phase = 2*np.pi*t*440*2**((np.array([note, note-7])-69)/12)
        piano.append(sum(np.sin(i*phase)/i for i in range(1, 8))*.25*np.exp(-5*t))
    tone = np.sin(2*np.pi*np.arange(4*RATE)[:, None]/RATE*[440, 667])*.4
    pulses = np.zeros_like(tone)
    pulses[::8191, 0] = .85
    pulses[71::8191, 1] = -.8
    pieces = [speech, *piano, tone, pulses, np.zeros_like(tone), speech]
    return np.vstack(pieces).astype('<f4'), np.cumsum([len(speech), 12*RATE, len(tone),
                                                        len(tone), len(tone)]).tolist()


def game(ffmpeg, paths, multi=False):
    from twobyteasr.exports.packet_audio import consecutive_audio
    job = SimpleNamespace(start_seconds=0, duration_seconds=120,
                          settings=SimpleNamespace(audio_sample_rate=48000))
    rows = [dict(source_path=p, timeline_in_ms=a, timeline_out_ms=b, playback_rate=1,
                 source_in_ms=first, gain_db=0)
            for p, a, b, first in zip(paths, [0, 60004], [60000, 120000], [4098183, 4199283])]
    if multi:
        rows = [dict(rows[i % 2], timeline_in_ms=i*3711, timeline_out_ms=(i+1)*3711-4,
                     source_in_ms=4098183+i*5519) for i in range(8)]
        job.duration_seconds = rows[-1]['timeline_out_ms']/1000
    inputs, filters, label = consecutive_audio(ffmpeg, job, {'audio_mix': rows}, lambda: False)
    chain = ';'.join(filters)
    for i in range(1, len(rows)+1):
        chain = chain.replace(f'[{i}:a:', f'[{i-1}:a:')
    return [*inputs, '-filter_complex_threads', '1', '-filter_complex', chain, '-map', label]


def measure(ffmpeg, out, tag, args, ref, marks):
    modes = {'twoloop': ['aac'], 'fast': ['aac', '-aac_coder', 'fast'], 'mf': ['aac_mf']}
    results = {}
    for mode, flags in modes.items():
        path = out/f'{tag}-{mode}.mp4'
        cmd = [ffmpeg, '-nostdin', '-hide_banner', '-nostats', '-benchmark', '-xerror', *args,
               '-c:a', *flags, '-b:a', '192k', '-movie_timescale', '720000', path]
        start = perf_counter()
        run = subprocess.run(cmd, capture_output=True, timeout=12)
        wall = perf_counter()-start
        log = run.stderr.decode(errors='replace')
        if run.returncode:
            results[mode] = dict(error=log[-800:], wall=wall)
            continue
        cpu = re.search(r'utime=([.\d]+)s stime=([.\d]+)s rtime=([.\d]+)s', log)
        user, system, real = map(float, cpu.groups())
        stream = probe(ffmpeg, path)
        raw = invoke([ffmpeg, '-v', 'error', '-i', path, '-f', 'f32le', '-'])
        decoded = np.frombuffer(raw, '<f4').reshape(-1, 2)
        length = round(float(stream['duration'])*RATE)
        stats = compare(ref, decoded, [0, *marks, len(ref)])
        stats.update(wall=wall, speed=len(ref)/RATE/wall, stream=stream, bytes=path.stat().st_size,
                     effective=min(length, len(decoded)), cores=(user+system)/real,
                     cpu_percent=100*(user+system)/real/os.cpu_count())
        if tag == 'signals':
            pulses = decoded[marks[2]:marks[3]]
            stats.update(pulse_peak=float(np.max(abs(pulses))),
                         silence_peak=float(np.max(abs(decoded[marks[3]+4096:marks[4]-4096]))))
        results[mode] = stats
    return results


def probe(ffmpeg, path):
    return json.loads(invoke([ffmpeg.with_name('ffprobe.exe'), '-v', 'error', '-select_streams',
                              'a:0', '-show_entries',
                              'stream=start_time,duration,duration_ts,bit_rate,sample_rate,channel_layout,codec_name,profile,time_base',
                              '-of', 'json', path]))['streams'][0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('sources', nargs=2, type=Path)
    parser.add_argument('--ffmpeg', type=Path, default=ROOT.parents[1]/'tools/ffmpeg/bin/ffmpeg.exe')
    opt = parser.parse_args()
    out = opt.out.resolve()
    out.mkdir(exist_ok=False, parents=True)
    os.environ['2BYTEASR_USER_DATA_ROOT'] = str(out/'isolated')
    ffmpeg = opt.ffmpeg.resolve()
    result = dict(version=invoke([ffmpeg, '-version']).decode(), cpu_count=os.cpu_count(),
                  encoders=[line for line in invoke([ffmpeg, '-hide_banner', '-encoders']).decode().splitlines()
                            if 'aac' in line], sources=[probe(ffmpeg, p) for p in opt.sources])
    args = game(ffmpeg, opt.sources)
    result['filters'] = args[args.index('-filter_complex')+1]
    ref = invoke([ffmpeg, '-v', 'error', *args, '-f', 'f32le', '-'])
    pcm = np.frombuffer(ref, '<f4').reshape(-1, 2)
    assert len(pcm) == 120*RATE and not pcm[60*RATE:60*RATE+192].any()
    result['game'] = measure(ffmpeg, out, 'game', args, pcm, [60*RATE])
    args = game(ffmpeg, opt.sources, multi=True)
    ref = invoke([ffmpeg, '-v', 'error', *args, '-f', 'f32le', '-'])
    pcm = np.frombuffer(ref, '<f4').reshape(-1, 2)
    marks = [i*3711*48 for i in range(1, 8)]
    assert len(pcm) == 29684*48 and all(not pcm[m-192:m].any() for m in marks)
    result['multi'] = measure(ffmpeg, out, 'multi', args, pcm, marks)
    data, marks = signals(ffmpeg)
    path = out/'signals.f32'
    data.tofile(path)
    result['signals'] = measure(ffmpeg, out, 'signals',
                                ['-f', 'f32le', '-ar', '48000', '-ac', '2', '-i', path], data, marks)
    path.unlink()
    (out/'results.json').write_text(json.dumps(result, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
