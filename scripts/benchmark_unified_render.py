"""Controlled W8 comparison on Windows. Only generated media and fresh per-run data.

Run with the Studio Python interpreter. Each case has a fresh process and
the same two tracks, inset crop, feather, keyframes, blend, ASS and AAC.
Hardware choice is explicit; a missing device or a renderer fallback fails
the measurement. No timing is extrapolated from the device name.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes as c
from ctypes import wintypes as w
from dataclasses import replace
from fractions import Fraction
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FPS = 60
FRAMES = 120
MIB = 1024**2
ADAPTERS = {'cpu': '', 'nvidia': 'NVIDIA', 'amd': 'AMD Radeon', 'intel': 'Intel'}
ENCODERS = {'software': ('libx264', 'ultrafast'), 'nvenc': ('h264_nvenc', 'p4'),
            'amf': ('h264_amf', ''), 'qsv': ('h264_qsv', 'medium')}


class CounterValue(c.Structure):
    _fields_ = [('status', w.DWORD), ('value', c.c_double)]


class CounterItem(c.Structure):
    _fields_ = [('name', w.LPWSTR), ('result', CounterValue)]


class Counters:
    """Windows PDH, process-level memory and engine time. Load is not board-wide."""

    def __init__(self):
        pdh = self.pdh = c.WinDLL('pdh.dll')
        handle, dword = w.HANDLE, w.DWORD
        for name, args in [
            ('PdhOpenQueryW', [w.LPCWSTR, c.c_size_t, c.POINTER(handle)]),
            ('PdhAddEnglishCounterW', [handle, w.LPCWSTR, c.c_size_t, c.POINTER(handle)]),
            ('PdhCollectQueryData', [handle]),
            ('PdhGetFormattedCounterArrayW', [handle, dword, c.POINTER(dword), c.POINTER(dword), c.c_void_p]),
            ('PdhCloseQuery', [handle]),
        ]:
            func = getattr(pdh, name)
            func.argtypes, func.restype = args, dword
        self.query = handle()
        if pdh.PdhOpenQueryW(None, 0, c.byref(self.query)):
            raise RuntimeError('PDH query unavailable')
        self.counters = {}
        for key, expression in [('dedicated', r'\GPU Process Memory(*)\Dedicated Usage'),
                                ('shared', r'\GPU Process Memory(*)\Shared Usage'),
                                ('gpu', r'\GPU Engine(*)\Utilization Percentage')]:
            counter = handle()
            status = pdh.PdhAddEnglishCounterW(self.query, expression, 0, c.byref(counter))
            if status:
                self.close()
                raise RuntimeError(f'{expression}: PDH {status:#x}')
            self.counters[key] = counter
        pdh.PdhCollectQueryData(self.query)

    def values(self, handle):
        # PDH_FMT_DOUBLE. The process list may change between the two calls.
        get = self.pdh.PdhGetFormattedCounterArrayW
        for _ in range(3):
            length, count = w.DWORD(), w.DWORD()
            get(handle, 0x200, c.byref(length), c.byref(count), None)
            if not length.value:
                continue
            buf = c.create_string_buffer(length.value)
            if not get(handle, 0x200, c.byref(length), c.byref(count), buf) and count.value:
                break
        else:
            raise OSError('PDH process list changed during collection')
        items = c.cast(buf, c.POINTER(CounterItem))
        for i in range(count.value):
            if items[i].result.status in (0, 1):
                yield items[i].name, items[i].result.value

    def read(self, pids):
        if self.pdh.PdhCollectQueryData(self.query):
            return None
        result = {}
        for key, handle in self.counters.items():
            groups = {}
            valid = False
            for name, value in self.values(handle):
                valid = True
                owner, sep, node = name.partition('_luid_')
                if sep and owner in pids:
                    groups[node] = groups.get(node, 0.) + value
            if not valid:
                return None
            result[key] = (max(groups.values(), default=0.) if key == 'gpu' else sum(groups.values())/MIB)
        return result

    def close(self):
        self.pdh.PdhCloseQuery(self.query)


def make_input(ffmpeg, path, width):
    from twobyteasr.system.processes import run_hidden_subprocess
    height = width*9//16
    run_hidden_subprocess([str(ffmpeg), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        f'testsrc2=size={width}x{height}:rate={FPS}:duration=2.25',
        '-f', 'lavfi', '-i', 'sine=frequency=880:sample_rate=48000:duration=2.25',
        '-pix_fmt', 'yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709',
        '-color_trc', 'bt709', '-color_range', 'tv', '-c:v', 'libx264', '-crf', '15',
        '-g', '60', '-preset', 'ultrafast', '-threads', '8', '-c:a', 'aac', '-ac', '2', str(path)],
        timeout=120, purpose='W8 two-track test source', check=True, capture_output=True)


def build_job(path, width, output, encoder):
    from twobyteasr.exports.export_request import ExportRequest
    from twobyteasr.exports.studio_render import RenderSettings
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack, VideoTransform
    height = width*9//16
    project = SubtitleProject(StudioMedia(str(path), duration_ms=2250, width=width, height=height))
    project.validate()
    asset = project.media_pool[0]
    asset.video_metadata.update(has_video=True, fps=FPS, width=width, height=height)
    asset.audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    project.cues = [StudioCue('static', 200, 1800, '双轨合成与静态字幕')]
    keys = [[0, .54, 'linear'], [1100, .83, 'linear'], [2250, .54, 'linear']]
    effects = dict(blendMode='screen', crop=dict(left=8, top=7, right=9, bottom=5, feather=8),
                   video_keyframes=dict(scale_x=keys, scale_y=keys))
    inset = VideoClip('inset', asset.asset_id, 250, 2250, 0, 2000, audio_enabled=False, effects=effects,
                      transform=VideoTransform(position_x=.53, position_y=.52, rotation=3., opacity=.82))
    project.video_tracks.append(VideoTrack('upper', 'V2', clips=[inset], z_index=2))
    project.validate()
    codec, preset = ENCODERS[encoder]
    settings = RenderSettings(encoder=codec, preset=preset, quality=18, pixel_format='yuv420p',
                              width=width, height=height, fps=FPS, audio_codec='aac', audio_sample_rate=48000)
    job = ExportRequest(project, output, settings, 0., FRAMES/FPS, FRAMES/FPS, 'full',
                        False, True, 1, '', codec).build()
    job.export_context.update(decode_backend='software')
    return job


def compose_only(ffmpeg, job, gpu, expected_adapter):
    """Decoder through a complete BGRA host frame. No ASS, audio, pipe, mux or encoder."""
    from twobyteasr.exports import cut_frames, effect_stream, video_export, unified_export
    # 4:4:4 asks the host for unconverted BGRA. No encode happens in this measurement.
    job = replace(job, ass_path='', settings=replace(job.settings, pixel_format='yuv444p'), completion_metadata={})
    plan = video_export._composition_plan(ffmpeg, job)
    count = 0
    expected = plan['width']*plan['height']*4
    if gpu:
        feed = unified_export.stream_feeder(ffmpeg, job, plan)
        if any(feed.details[key] != expected_adapter[key] for key in ('adapter', 'backend', 'device_type')):
            raise RuntimeError('composition sampler opened a different adapter')
    else:
        plan = dict(cut_frames.painted_by_cut(plan, job.video_graph), crew=1)

    class Host:
        @staticmethod
        def write(pixels):
            nonlocal count
            if len(pixels) != expected:
                raise RuntimeError('bad raw frame size')
            count += 1
            return expected

    start = time.perf_counter()
    if gpu:
        feed(Host())
    else:
        with contextlib.closing(effect_stream.ordered_frames(plan, job.video_graph, False, None, [(0, FRAMES)])) as frames:
            for picture, _ in frames:
                Host.write(picture.constBits())
    elapsed = time.perf_counter()-start
    if count != FRAMES:
        raise RuntimeError('incomplete composition')
    return dict(frames=count, seconds=elapsed, fps=count/elapsed, adapter=feed.details if gpu else None)


def measure(args):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.exports import studio_render, smart_render, effect_stream
    from twobyteasr.system.processes import run_hidden_subprocess
    app = QApplication.instance() or QApplication([])
    ffmpeg = ffmpeg_tool()
    gpu = args.backend != 'cpu'
    build_started = time.perf_counter()
    job = build_job(args.source, args.width, args.out/'finished.mp4', args.encoder)
    observed = []
    original = effect_stream.ordered_frames

    def witness(*values, **kwargs):
        for pair in original(*values, **kwargs):
            observed.append(time.perf_counter())
            yield pair

    effect_stream.ordered_frames = witness
    started = time.perf_counter()
    try:
        dest = smart_render.render_studio_job(ffmpeg, job, studio_render.run_render_job)
    finally:
        effect_stream.ordered_frames = original
    finished = time.perf_counter()
    meta = job.completion_metadata
    choice = meta.get('unified_wgpu', {})
    coverage = meta['render_coverage']
    manifest = json.loads((Path(meta['diagnostics_path'])/'manifest.json').read_text('utf8'))
    actual = manifest['last_encoding']['actual_encoder']
    bypass = choice.get('route') == 'legacy' and choice.get('reason') == 'short clip'
    if (actual != job.settings.encoder or coverage.get('encoder') != actual
            or bool(coverage.get('gpu_composition')) != (gpu and not bypass)):
        raise RuntimeError(f'invalid delivery route {coverage}')
    if gpu and not bypass:
        if (choice.get('route') != 'wgpu' or ADAPTERS[args.backend] not in choice.get('adapter', '')
                or meta.get('wgpu_stream', {}).get('frames') != FRAMES):
            raise RuntimeError(f'unexpected route {choice}')
    elif len(observed) != FRAMES:
        raise RuntimeError(f'only {len(observed)} CPU frames')
    probe = run_hidden_subprocess([str(ffmpeg_tool('ffprobe')), '-v', 'error', '-show_streams',
                                   '-of', 'json', str(dest)], capture_output=True, timeout=30,
                                  purpose='W8 output count', check=True)
    streams = json.loads(probe.stdout)['streams']
    video = next(s for s in streams if s['codec_type'] == 'video')
    audio = next(s for s in streams if s['codec_type'] == 'audio')
    if (int(video['nb_frames']) != FRAMES or Fraction(video['avg_frame_rate']) != FPS
            or (video['width'], video['height']) != (args.width, args.width*9//16)
            or abs(float(audio['duration'])-FRAMES/FPS) > .022 or not meta.get('published_monotonic')):
        raise RuntimeError('invalid delivery')
    result = dict(backend=args.backend, width=args.width, encoder=args.encoder,
                  actual_encoder=coverage['encoder'], engine=coverage['engine'],
                  count=FRAMES, fps=FPS, audio_seconds=float(audio['duration']), bytes=dest.stat().st_size,
                  start=build_started, stop=finished, total=finished-build_started, render_seconds=finished-started,
                  route=choice or {'cpu_frames': len(observed)},
                  stream=meta.get('wgpu_stream'))
    if args.compose:
        result['compose'] = compose_only(ffmpeg, job, gpu, choice)
    (args.out/'timing.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8', newline='\n')
    del app


def case(args, counters, source, width, route, encoder, number):
    import psutil
    out = args.out/f'{width}-{route}-{encoder}-{number}'
    out.mkdir()
    cmd = [sys.executable, '-B', str(Path(__file__).resolve()), '--out', str(out), '--source', str(source),
           '--backend', route, '--encoder', encoder, '--width', str(width), '--frames', str(FRAMES)]
    if encoder == 'software' and FRAMES == 120:
        cmd.append('--compose')
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(out/'data'), TWOBYTEASR_UNIFIED_WGPU=str(int(route != 'cpu')),
               TWOBYTEASR_COMPOSITOR='off' if route == 'cpu' else 'auto', TWOBYTEASR_CUDA_EFFECTS='0',
               TWOBYTEASR_GPU_ADAPTER=ADAPTERS[route], TWOBYTEASR_VIDEO_DECODE_BACKEND='cpu',
               QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1')
    samples, rejected = [], []
    with (out/'run.log').open('wb') as log:
        child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        parent = psutil.Process(child.pid)
        seen = {}
        end = time.perf_counter()+200
        try:
            while child.poll() is None:
                now = time.perf_counter()
                if now > end:
                    raise TimeoutError(out.name)
                try:
                    children = [parent, *parent.children(recursive=True)]
                except psutil.Error:
                    children = [parent]
                for proc in children:
                    try:
                        cpu = proc.cpu_times()
                        seen[proc.pid, proc.create_time()] = cpu.user + cpu.system
                    except psutil.Error:
                        pass
                try:
                    values = counters.read({f'pid_{p.pid}' for p in children})
                except OSError:
                    values = None
                if values is not None:
                    samples.append(dict(at=now, cpu_seconds=sum(seen.values()), **values))
                else:
                    rejected.append(now)
                time.sleep(.08)
        finally:
            if child.poll() is None:
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(child.pid)], capture_output=True,
                               timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                child.wait(timeout=5)
    if child.returncode:
        print((out/'run.log').read_text('utf8', errors='replace')[-1600:], flush=True)
        raise RuntimeError(f'{out.name} exit {child.returncode}')
    result = json.loads((out/'timing.json').read_text('utf8'))
    window = [row for row in samples if result['start'] <= row['at'] <= result['stop']]
    if len(window) < 2:
        raise RuntimeError('not enough samples to classify this run')
    left, right = window[0], window[-1]
    cpu = 100*(right['cpu_seconds']-left['cpu_seconds'])/((right['at']-left['at'])*os.cpu_count())
    result.update(samples=len(window), cpu=cpu, gpu=statistics.mean(row['gpu'] for row in window),
                  rejected=sum(result['start'] <= at <= result['stop'] for at in rejected),
                  vram=max(row['dedicated'] for row in window), shared=max(row['shared'] for row in window))
    (out/'samples.json').write_text(json.dumps(window, indent=2), 'utf8', newline='\n')
    speed = round(result['compose']['fps'], 2) if result.get('compose') else '-'
    print(out.name, result['engine'], 'seconds', round(result['total'], 3), 'compose fps', speed,
          'CPU/GPU', round(cpu, 1), round(result['gpu'], 1), 'MiB', round(result['vram']), round(result['shared']), flush=True)
    return result


def main():
    global FRAMES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--backend', choices=ADAPTERS)
    parser.add_argument('--encoder', choices=ENCODERS)
    parser.add_argument('--width', type=int, choices=(1920, 3840))
    parser.add_argument('--compose', action='store_true')
    parser.add_argument('--frames', type=int, default=120, choices=(12, 30, 60, 120))
    parser.add_argument('--rounds', type=int, default=2, choices=(1, 2))
    parser.add_argument('--routes', default='cpu/software,nvidia/software,amd/software,cpu/nvenc,nvidia/nvenc,cpu/amf,amd/amf')
    args = parser.parse_args()
    FRAMES = args.frames
    args.out = args.out.resolve()
    sys.path.insert(0, str(ROOT))
    if args.source:
        measure(args)
        return
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(args.out/'prep')
    from twobyteasr.system.platform_media import ffmpeg_tool
    routes = [tuple(pair.split('/')) for pair in args.routes.split(',')]
    cases = []
    with contextlib.closing(Counters()) as counters:
        for width in [args.width] if args.width else (1920, 3840):
            source = args.out/f'input-{width}.mp4'
            make_input(ffmpeg_tool(), source, width)
            for number in range(args.rounds):
                for route, encoder in (routes if number == 0 else reversed(routes)):
                    cases.append(case(args, counters, source, width, route, encoder, number))
                    (args.out/'cases.json').write_text(json.dumps(cases, ensure_ascii=False, indent=2), 'utf8', newline='\n')


if __name__ == '__main__':
    main()
