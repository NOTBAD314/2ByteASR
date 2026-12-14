"""Real-window measurement: does memory grow while a video plays? (2026-12-14)

PyAV 17 frames whose side data was read go away only in a cyclic collection (see
``tests/test_export_decoder_frees_frames.py``). This plays a video through the follower decoder (the
video on V2, over a grey main video that mpv plays) in the real app from this source tree, on a
private desktop with isolated data. Every ``--every`` seconds the ``playback-memory`` scenario
(``twobyteasr/acceptance/playback_memory_audit.py``) writes the private memory of the app and of each
decoder process; a probe inside each decoder process counts its live PyAV frames. ``--collect`` adds a
``gc.collect()`` at each sample in the app and in the decoder processes (the control group).

    python -X utf8 scripts/verify_playback_memory_headed.py --media <video> --output <project>/tmp/<task>/<new folder> [--collect]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

PROBE = '''"""Memory probe of scripts/verify_playback_memory_headed.py: a decoder process reports on itself."""
import os
if os.environ.get('MEMPROBE_DIR'):
    import gc, json, sys, threading, time

    def _probe():
        every = float(os.environ.get('MEMPROBE_EVERY', '5'))
        collect = os.environ.get('MEMPROBE_COLLECT') == '1'
        path = os.path.join(os.environ['MEMPROBE_DIR'], 'probe-%d.jsonl' % os.getpid())
        began = time.perf_counter()
        while True:
            time.sleep(every)
            frames = containers = 0
            for item in gc.get_objects():
                name = type(item).__name__
                if name == 'VideoFrame':
                    frames += 1
                elif name == 'SideDataContainer':
                    containers += 1
            item = None
            entry = dict(t_s=round(time.perf_counter() - began, 1), argv=[os.path.basename(a) for a in sys.argv[:3]],
                         live_frames=frames, side_data=containers, gc_counts=gc.get_count(),
                         gc_collections=[row['collections'] for row in gc.get_stats()])
            if collect:
                started = time.perf_counter()
                entry['collected'] = gc.collect()
                entry['collect_ms'] = round((time.perf_counter() - started) * 1000, 2)
            with open(path, 'a', encoding='utf-8') as log:
                log.write(json.dumps(entry) + chr(10))

    threading.Thread(target=_probe, name='memprobe', daemon=True).start()
'''


def run(ffmpeg, *arguments):
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', *arguments], check=True, timeout=600,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def grey_video(ffmpeg: Path, folder: Path, seconds: int) -> Path:
    """A grey 1080p60 main video with sound (local disk), reused between runs."""
    folder.mkdir(parents=True, exist_ok=True)
    main = folder / f'grey-{seconds}s.mp4'
    if not main.is_file():
        partial = main.with_suffix('.partial.mp4')
        run(ffmpeg, '-f', 'lavfi', '-i', f'color=c=0x30343a:s=1920x1080:r=60:d={seconds}',
            '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}', '-c:v', 'libx264', '-preset', 'veryfast',
            '-g', '120', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(partial))
        partial.replace(main)
    return main


def fixture(data: Path, ffmpeg: Path, media: Path, seconds: float, source_start_ms: int, scale: float,
            shared: Path) -> Path:
    import av
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    with av.open(str(media)) as container:
        stream = container.streams.video[0]
        width, height = stream.codec_context.width, stream.codec_context.height
        fps = float(stream.average_rate or 30)
        duration_ms = int(container.duration / 1000)
    total = int((seconds + 30) * 1000)
    grey = grey_video(ffmpeg, shared, total // 1000)
    project = SubtitleProject(StudioMedia(str(grey), duration_ms=total, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '播放内存')])
    project.validate()
    project.video_tracks[0].locked = False
    asset = pool.add_media_asset(project, media, fingerprint='playback-memory-media', duration_ms=duration_ms,
                                 video_metadata=dict(has_video=True, width=width, height=height, fps=fps),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    length = min(total, duration_ms - source_start_ms)
    SourceInsertCommand(project, SourceSelection(asset.asset_id, source_start_ms, source_start_ms + length, 'video'),
                        0, 'new').redo()
    track_id, clip = next((t.id, c) for t in project.video_tracks[1:] for c in t.clips)
    if scale != 1:
        pool.update_video_clip_transform(project, track_id, clip.id, dict(scale_x=scale, scale_y=scale))
    project.validate()
    path = data / 'project' / 'playback-memory.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def launch(data, profile, project, out, tools, ffmpeg, scratch, timeout, collect, every, backend):
    """Start the app on a private desktop with only ``data`` as its user folders and run the scenario;
    copy what it wrote to ``out``, delete ``data``; the app's exit code."""
    from verify_smooth_dialogs_bunny_headed import SETTINGS
    local, roaming = data / 'local', data / 'roaming'
    local.mkdir()
    roaming.mkdir()
    logs = data / 'probe-logs'
    logs.mkdir()
    settings = profile / 'local' / '2ByteASR' / '2byteasr_settings.json'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=2), 'utf-8')
    path = os.pathsep.join([str(tools / 'mpv'), str(ffmpeg.parent), os.environ.get('PATH', '')])
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTEASR_', 'MEMPROBE_'))}
    env.pop('PYTHONPATH', None)
    env.update(LOCALAPPDATA=str(local), APPDATA=str(roaming), **{'2BYTEASR_USER_DATA_ROOT': str(local)},
               PATH=path, TWOBYTEASR_STARTUP_PROJECT=str(project), TWOBYTEASR_TEST_ROOT=str(profile),
               PYTHONUTF8='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONFAULTHANDLER='1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(data), TWOBYTEASR_ACCEPTANCE_SCENARIO='playback-memory',
               TWOBYTEASR_INVOKER_CWD=str(scratch.parent), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               MEMPROBE_DIR=str(logs), MEMPROBE_EVERY=str(every), MEMPROBE_COLLECT='1' if collect else '0',
               NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    if backend != 'auto':
        env['TWOBYTEASR_VIDEO_DECODE_BACKEND'] = backend
    from isolated_windows_desktop import run_on_desktop
    try:
        return run_on_desktop([sys.executable, '-B', str(ROOT / 'quick_start.py')], cwd=ROOT, env=env,
                              output=out / 'process', timeout=timeout)
    finally:
        for item in [*data.iterdir(), *logs.iterdir()]:
            if item.suffix in ('.json', '.jsonl'):
                shutil.copy2(item, out / item.name)
        for events in profile.glob('local/2ByteASR/logs/diagnostic-sessions/*/events.jsonl'):
            shutil.copy2(events, out / 'diagnostic-events.jsonl')
        shutil.rmtree(data, ignore_errors=True)


def slope(points):
    """Least-squares MB per minute of (seconds, MB) points."""
    if len(points) < 3:
        return None
    n = len(points)
    mx, my = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    return round(sum((p[0] - mx) * (p[1] - my) for p in points) / sxx * 60, 1) if sxx else None


def report(out: Path, result: dict, warmup: float):
    samples = result.get('samples') or []
    probes = {}
    for log in out.glob('probe-*.jsonl'):
        rows = [json.loads(line) for line in log.read_text('utf-8').splitlines() if line.strip()]
        probes[int(log.stem.split('-')[1])] = rows
    follower_rows = []
    print(f"{'t s':>6}{'playhead':>10}{'app MB':>9}{'follower MB':>13}  backend / converted")
    for sample in samples:
        followers = [c for c in sample['children'] if c['role'] == 'follower']
        biggest = max(followers, key=lambda c: c['private_mb'], default=None)
        decoder = next(iter(sample['followers']), {})
        print(f"{sample['t_s']:>6}{sample['playhead_ms'] / 1000:>10.1f}{sample['main_private_mb']:>9}"
              f"{biggest['private_mb'] if biggest else '-':>13}  {decoder.get('backend')} {decoder.get('converted')}"
              f"{'  paused' if sample['paused'] else ''}"
              f"{'  gc ' + str(sample.get('main_collect_ms')) + ' ms' if 'main_collect_ms' in sample else ''}")
        if biggest:
            follower_rows.append((sample['t_s'], biggest['private_mb'], biggest['pid']))
    for pid, rows in probes.items():
        print(f'probe pid {pid} ({" ".join(rows[0]["argv"]) if rows else ""}):')
        for row in rows:
            print(f"  t={row['t_s']:>6} live VideoFrame={row['live_frames']:>5} SideDataContainer={row['side_data']:>5}"
                  f" collections={row['gc_collections']}"
                  f"{'  collected ' + str(row['collected']) + ' in ' + str(row['collect_ms']) + ' ms' if 'collected' in row else ''}")
    late = [s for s in samples if s['t_s'] >= warmup]
    summary = dict(
        samples=len(samples), started=result.get('started'), passed=result.get('passed'),
        app_mb=[samples[0]['main_private_mb'], samples[-1]['main_private_mb'],
                max(s['main_private_mb'] for s in samples)] if samples else None,
        app_mb_per_min_after_warmup=slope([(s['t_s'], s['main_private_mb']) for s in late]),
        follower_mb=[follower_rows[0][1], follower_rows[-1][1], max(r[1] for r in follower_rows)] if follower_rows else None,
        follower_mb_per_min_after_warmup=slope([(t, mb) for t, mb, _ in follower_rows if t >= warmup]),
        main_collect_ms=sorted(s['main_collect_ms'] for s in samples if 'main_collect_ms' in s),
        probe_collect_ms=sorted(r['collect_ms'] for rows in probes.values() for r in rows if 'collect_ms' in r),
        errors=[e[-1500:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return summary


def main() -> int:
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--media', type=Path, required=True, help='the video to play on V2 (only read)')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--seconds', type=float, default=150.)
    parser.add_argument('--every', type=float, default=5.)
    parser.add_argument('--source-start-ms', type=int, default=20_000)
    parser.add_argument('--scale', type=float, default=.9, help='size of the V2 layer (1 = full frame)')
    parser.add_argument('--collect', action='store_true', help='control group: gc.collect() at every sample')
    parser.add_argument('--backend', default='cpu', choices=('cpu', 'cuda', 'auto'),
                        help='follower decoder (cpu: NVDEC gives 13 fps of 4K60 on the GPU-partition test VM)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=480)
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    scratch = Path(tempfile.gettempdir()) / '2byteasr-playback-memory' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project = fixture(data, ffmpeg, args.media.resolve(), args.seconds, args.source_start_ms, args.scale, scratch.parent)
    probe = data / 'probe'
    probe.mkdir()
    (probe / 'sitecustomize.py').write_text(PROBE, 'utf-8')
    (data / 'spec.json').write_text(json.dumps(dict(
        project=str(project), start_ms=0, seconds=args.seconds, every_s=args.every, collect=args.collect,
        probe=str(probe), window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch(data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.collect, args.every, args.backend)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'])
    summary = report(out, result, warmup=30.)
    print(json.dumps(dict(exit=code, collect=args.collect, backend=args.backend), ensure_ascii=False))
    return 0 if summary['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
