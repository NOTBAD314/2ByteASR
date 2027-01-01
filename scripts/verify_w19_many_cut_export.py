"""Offline H.264 p2 benchmark with a generated 100 s, 1080p60 source and cut identifiers.

Pass --tree to measure the same case on an unmodified checkout. Each run
writes a new private output. No route or hardware feature is forced.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]


def source(ffmpeg, path):
    """Each picture carries the input frame number. A test tone exercises the continuous mix."""
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    command = [str(ffmpeg), '-nostdin', '-v', 'error', '-n', '-f', 'lavfi', '-i',
               'testsrc2=size=1920x1080:rate=60:duration=100', '-f', 'lavfi', '-i',
               'sine=f=887:r=48000:d=100', '-vf',
               r"drawtext=fontfile='C\:/Windows/Fonts/arial.ttf':text='%{n}':x=44:y=80:fontsize=80:fontcolor=white:box=1:boxcolor=black@0.94",
               '-pix_fmt', 'yuv420p', '-c:v', 'h264_nvenc', '-preset', 'p2', '-cq', '20', '-g', '120', '-bf', '3',
               '-c:a', 'aac', '-ac', '2', '-b:a', '192k', '-movflags', '+faststart', str(path)]
    subprocess.run(command, timeout=180, check=True)


def edit(media, cuts, span_ms):
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.studio_project import SubtitleProject
    data = fixture(str(media), cuts, cuts)
    data['media'].update(width=1920, height=1080)
    data['media_pool'][0]['video_metadata'].update(width=1920, height=1080, fps=60, has_video=True)
    for i, cue in enumerate(data['cues']):
        start, offset = i*span_ms, 1000*((i*17 + 3) % 90)
        # One retime is a normal reason why the all-unit-speed cut lane
        # cannot accept this edit. Leave selection to the production planner.
        duration = span_ms*6//5 if i == 0 else span_ms
        for row in (data['video_tracks'][0]['clips'][i], data['audio_tracks'][0]['clips'][i],
                    data['edit_sequence']['segments'][i]):
            row.update(timeline_in_ms=start, timeline_out_ms=start+span_ms, source_in_ms=offset,
                       source_out_ms=offset+duration, playback_rate=duration/span_ms)
        cue.update(text=f'飞越云海 · 第 {i+1} 段', start_ms=start, end_ms=start+span_ms-50)
    return SubtitleProject.from_dict(data)


def run(args):
    sys.path.insert(0, str(args.tree))
    from PySide6.QtWidgets import QApplication
    from twobyteasr.test_isolation import install_pytest_network_guard
    from twobyteasr.exports import studio_render as render, export_run_log
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.studio_export_ui import _StudioExportRequest
    from twobyteasr.exports.export_acceleration import device_observation
    import psutil

    install_pytest_network_guard()
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'offscreen'
    out, ffmpeg = args.output, args.ffmpeg
    duration = args.clips*args.span/1000
    project = edit(args.media, args.clips, args.span)
    project = export_project_snapshot(project, start_ms=0, end_ms=round(duration*1000), render_only=True, burn=True)
    settings = render.RenderSettings(encoder='h264_nvenc', codec='h264', quality_mode='cq', quality=20,
                                    preset='p2', fps=60., audio_codec='aac', audio_bitrate_kbps=192)
    target = out/'film.mp4'
    report = dict(tree=str(args.tree), media=str(args.media), count=args.clips, duration=duration, fps=60,
                  expected_frames=round(duration*60), settings=asdict(settings), timeline=[], probes=[],
                  processes=[], min_available=psutil.virtual_memory().available)
    stage, stop, done = [], threading.Event(), threading.Event()
    process = psutil.Process()
    running, seen = Counter(), set()
    first = monotonic()

    def seconds():
        return round(monotonic()-first, 4)

    def event(name, **data):
        row = dict(seconds=seconds(), event=name, **data)
        report['timeline'].append(row)
        print(json.dumps(row, ensure_ascii=False, default=str)[:450], flush=True)

    def monitor():
        while not done.wait(.25):
            available = psutil.virtual_memory().available
            report['min_available'] = min(report['min_available'], available)
            if available < 3*1024**3 or seconds() > args.limit:
                stop.set()
            busy = Counter()
            for child in process.children(recursive=True):
                try:
                    if child.name().lower() != 'ffmpeg.exe':
                        continue
                    cmd = child.cmdline()
                    part = Path(cmd[-1]).name if cmd else ''
                    if not part.startswith(('mix-', 'segment-')):
                        continue
                    kind = 'video' if part.startswith('segment-') else 'audio'
                    busy[kind] += 1
                    if child.pid not in seen:
                        seen.add(child.pid)
                        report['processes'].append(dict(at=seconds(), args=len(cmd), inputs=cmd.count('-i'), file=part))
                except psutil.Error:
                    continue
            for kind, value in busy.items():
                running[kind] = max(running[kind], value)
            device = device_observation()
            free = device.get('free_vram_bytes')
            if free is not None:
                report['min_vram'] = min(report.get('min_vram', free), free)
                if free < 1024**3:
                    stop.set()

    original_note = export_run_log.note_export
    def note(key, payload):
        if key in ('export_route', 'command_budget', 'audio_batches', 'parallel_selection',
                   'parallel_video_finished', 'parallel_retry', 'export_route_fallback'):
            event(key, value=dict(payload) if isinstance(payload, dict) else str(payload))
        return original_note(key, payload)
    export_run_log.note_export = note
    probe = render._run_probe
    def record(cmd, **kw):
        begin = seconds()
        result = probe(cmd, **kw)
        report['probes'].append(dict(at=begin, end=seconds(), kind=kw.get('purpose', 'ffmpeg capability probe'),
            binary=Path(cmd[0]).name, args=cmd[1:12], status=result.returncode))
        return result
    render._run_probe = record

    def progress(data):
        current = (data.get('stage'), data.get('stage_label'), data.get('step'), data.get('notice'))
        if current == tuple(stage):
            return
        stage[:] = current
        event('progress', status=current)

    def trace(key, value):
        if key in ('export_route', 'parallel_video', 'export_route_fallback', 'output_verified'):
            event('trace', kind=key, value=value)

    monitor_thread = threading.Thread(target=monitor, daemon=True)
    monitor_thread.start()
    job = None
    try:
        request = _StudioExportRequest(project, target, settings, None, None, duration, 'auto',
            False, True, args.parallel, '', 'h264_nvenc', ffmpeg=str(ffmpeg))
        job = request.build(cancelled=stop.is_set)
        job.completion_metadata['requested_started_monotonic'] = first
        event('request', advanced=request.advanced, static=request.static_captions, ass=bool(job.ass_path),
              layers=len(job.video_graph['audio_mix']))
        assert not request.advanced and job.ass_path
        if args.studio:
            from twobyteasr.exports.smart_render import render_studio_job
            render_studio_job(ffmpeg, job, render.run_render_job, progress=progress,
                              cancelled=stop.is_set, trace=trace)
        else:
            render.run_render_job(ffmpeg, job, progress=progress, cancelled=stop.is_set, trace=trace)
        report.update(success=True, bytes=target.stat().st_size)
    finally:
        report.update(wall_s=seconds(), stopped=stop.is_set())
        done.set()
        monitor_thread.join(4)
        report['peak_workers'] = dict(running)
        if job:
            report['completion'] = {k: job.completion_metadata[k] for k in (
                'actual_encoder', 'parallel_selection', 'parallel_segments', 'first_frame_seconds',
                'first_progress_seconds', 'output_path', 'frame_count', 'elapsed_seconds',
                'caption_route', 'cut_overlay', 'delivery') if k in job.completion_metadata}
        (out/'timing.json').write_text(json.dumps(report, default=str, ensure_ascii=False, indent=2), 'utf8')
        print('wall', report['wall_s'], report['peak_workers'], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tree', type=Path, default=ROOT)
    parser.add_argument('--ffmpeg', type=Path, default=ROOT/'tools/ffmpeg/bin/ffmpeg.exe')
    parser.add_argument('--media', type=Path, required=True)
    parser.add_argument('--generate', action='store_true')
    parser.add_argument('--studio', action='store_true', help='include the Studio smart-route wrapper')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--clips', type=int, default=252)
    parser.add_argument('--span', type=int, default=5000)
    parser.add_argument('--parallel', type=int, default=0)
    parser.add_argument('--limit', type=int, default=580)
    args = parser.parse_args()
    args.tree = args.tree.resolve(strict=True)
    args.ffmpeg = args.ffmpeg.resolve(strict=True)
    args.media = args.media.resolve()
    if args.generate:
        return source(args.ffmpeg, args.media)
    if not args.media.is_file():
        raise FileNotFoundError(args.media)
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(args.output/'isolate'), QT_QPA_PLATFORM='offscreen',
                      LOCALAPPDATA=str(args.output/'local'), APPDATA=str(args.output/'roaming'),
                      **{'2BYTEASR_USER_DATA_ROOT': str(args.output/'user')})
    run(args)


if __name__ == '__main__':
    main()
