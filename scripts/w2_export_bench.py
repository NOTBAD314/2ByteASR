"""Offline W2 A/B. Use a fresh isolated data root for each invocation and the same --media directory.

Run from the checkout being measured with PYTHONPATH set to that checkout.
Requires TWOBYTE_RENDER_WORKER built from its rust-render/Cargo.lock.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
from unittest.mock import patch


def make_source(root, ffmpeg):
    root.mkdir(parents=True, exist_ok=True)
    source, idle = root / 'pattern.mp4', root / 'idle.mp4'
    if not source.exists():
        subprocess.run([str(ffmpeg), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=640x360:rate=30:duration=6', '-f', 'lavfi', '-i',
                        'sine=frequency=941:sample_rate=48000:duration=6',
                        '-c:v', 'libx264', '-threads', '1', '-g', '60', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-ac', '2', '-b:a', '192k', str(source)], check=True,
                       timeout=45, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if not idle.exists():
        # A second valid MP4 with a 128 MiB ISO Base Media free box.
        shutil.copyfile(source, idle)
        with idle.open('ab') as stream:
            stream.write(struct.pack('>I4s', 128 * 2**20 + 8, b'free'))
            for _ in range(128):
                stream.write(bytes(2**20))
    return source, idle


def make_request(media, output, *, delta=False, text='A', idle=None, encoder='libx264', burn=False):
    from twobyteasr.exports.export_request import ExportRequest
    from twobyteasr.exports.studio_render import RenderSettings
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
    project = SubtitleProject(StudioMedia(str(media), duration_ms=6000, width=640, height=360),
                              cues=[StudioCue('a', 2200, 2800, text)] if delta or burn else [])
    project.validate()
    asset = project.media_pool[0]
    asset.video_metadata.update(fps=30, has_video=True)
    asset.audio_metadata.update(has_audio=True, channels=2, sample_rate=48000)
    if idle:
        project.media_pool.append(replace(asset, asset_id='unused', canonical_source=str(idle)))
    project.validate()
    settings = RenderSettings(encoder=encoder, audio_codec='aac', fps=30, incremental=delta,
                              preset='p4' if encoder == 'h264_nvenc' else 'medium',
                              gop=60 if delta else 0, quality_mode='crf' if delta else 'vbr')
    return ExportRequest(project, output, settings, 0., 6., 6., 'full' if delta else 'auto',
                         False, True, 1, str(output.parent / 'bench.2byteproj'), encoder)


def decoded(path):
    import av
    def digest(kind):
        data, pts = sha256(), []
        with av.open(str(path)) as movie:
            for frame in movie.decode(**{kind: 0}):
                data.update(frame.to_ndarray().tobytes())
                pts.append(str(frame.pts * frame.time_base))
        return dict(count=len(pts), data=data.hexdigest(), pts=sha256(repr(pts).encode()).hexdigest())
    result = {k: digest(k) for k in ('video', 'audio')}
    assert result['video']['count'] == 180 and result['audio']['count'] > 0
    return result


def measure(request, ffmpeg):
    from twobyteasr.exports import delta_export, smart_render
    from twobyteasr.exports.studio_render import run_render_job
    start = time.perf_counter()
    job = request.build()
    built = time.perf_counter()
    clip = job.video_graph['audio_tracks'][0]['clips'][0]
    assert clip['effects'] == {} and job.video_graph['audio_mix']
    calls = []
    identities, transfer = delta_export.SegmentIndex.identities, delta_export.transfer

    def observe(index):
        totals = Counter()
        def count(name, *args, **kwargs):
            value = transfer(name, *args, **kwargs)
            key = ('idle' if Path(name).name == 'idle.mp4' else 'media' if str(name) in index.media_files
                   else 'tool' if str(name) in index.tools else 'font')
            totals[key] += Path(name).stat().st_size
            return value
        with patch.object(delta_export, 'transfer', count):
            t = time.perf_counter()
            result = identities(index)
            calls.append(dict(ms=(time.perf_counter() - t)*1000, bytes=dict(totals), fonts=len(result[1])))
            return result

    with patch.object(delta_export.SegmentIndex, 'identities', observe):
        smart_render.render_studio_job(ffmpeg, job, run_render_job, advanced=request.advanced)
    finished = time.perf_counter()
    receipt = job.completion_metadata
    assert receipt.get('published_monotonic')
    if request.settings.incremental:
        assert len(calls) >= 2 and 'encoded' in receipt['delta'], receipt.get('delta')
    return dict(route=receipt['studio_route'], encoder=receipt.get('actual_encoder'), digest=calls,
                digest_ms=sum(c['ms'] for c in calls), digest_bytes=sum(sum(c['bytes'].values()) for c in calls),
                delta=receipt.get('delta'), build_ms=(built-start)*1000, total_ms=(finished-start)*1000,
                decoded=decoded(job.output_path))


def main():
    from twobyteasr.test_isolation import require_isolated_paths
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.exports.smart_render import worker_path
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFontDatabase
    parser = argparse.ArgumentParser()
    parser.add_argument('json', type=Path)
    parser.add_argument('--media', type=Path, required=True)
    args = parser.parse_args()
    require_isolated_paths('W2 export')
    app = QApplication.instance() or QApplication([])
    assert worker_path().is_file()
    ffmpeg = ffmpeg_tool()
    font = Path.cwd()/'assets/fonts/SourceHanSansSC-Medium.otf'
    assert QFontDatabase.addApplicationFont(str(font)) >= 0
    source, idle = make_source(args.media.resolve(), ffmpeg)
    out = Path(os.environ['TWOBYTEASR_TEST_ROOT'])/'exports'
    out.mkdir(parents=True, exist_ok=False)
    data = dict(source=sha256(source.read_bytes()).hexdigest(), worker=sha256(worker_path().read_bytes()).hexdigest(),
                idle_bytes=idle.stat().st_size, runs={})
    for name, opts in [('single', {}), ('subtitled', dict(burn=True)), ('nvenc', dict(encoder='h264_nvenc')),
                       ('cold', dict(delta=True, idle=idle)), ('edit', dict(delta=True, idle=idle, text='B')),
                       ('remux', dict(delta=True, idle=idle, text='B'))]:
        result = measure(make_request(source, out/(name+'.mp4'), **opts), ffmpeg)
        print(name, result['route'], result['digest'], result['delta'], flush=True)
        data['runs'][name] = result
        args.json.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf8')
    assert data['runs']['edit']['decoded'] == data['runs']['remux']['decoded']
    assert data['runs']['edit']['delta']['encoded'] == [(60, 120)]
    assert not data['runs']['remux']['delta']['encoded']


if __name__ == '__main__':
    main()
