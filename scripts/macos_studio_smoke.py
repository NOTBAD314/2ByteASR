# SPDX-License-Identifier: GPL-3.0-only
"""Frozen Mac entry only. Never consume files from a real project or touch account data."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import traceback

from scripts.macos_studio_core import inspect, require


def check_document(folder):
    from twobyteasr.studio.document_client import DocumentClient
    original = folder / '旧工程.2byteproj'
    output = folder / 'Studio 副本.2byteproj'
    raw = json.dumps(dict(schema_version=1, media={}, cues=[
        dict(id="a", text="原文", start_ms=10, end_ms=200, speaker_id="sp")
    ])).encode('utf-8-sig')
    with original.open('xb') as stream:
        stream.write(raw)
    with DocumentClient(original) as doc:
        require(not doc.info['native'], "Legacy format")
        doc.edit(op='text', id='cue:a', text='校订')
        doc.undo()
        require(doc.request('get', id='cue:a')['text'] == '原文', "Undo failed")
        doc.redo()
        require(doc.request('get', id='cue:a')['text'] == '校订', "Redo failed")
        doc.save(output)
    with DocumentClient(output) as doc:
        require(doc.info['native'] and doc.request('get', id='cue:a')['text'] == '校订', "Reopen failed")
    require(original.read_bytes() == raw, "Original changed")


def check_timeline():
    from twobyteasr.timeline.rust_bridge import RustTimeline
    timeline = RustTimeline.from_env()
    require(timeline is not None, "No native timeline")
    try:
        require(timeline.replace([('a', 'voice', 10, 200, 0)]), "Timeline insert")
        require(timeline.query(199, 200) == ['a'] and timeline.query(200, 201) == [], "Timeline bounds")
    finally:
        timeline.close()


def check_render(root, folder):
    from twobyteasr.exports.smart_render import worker_path, _adapter
    source = folder/'样片.mp4'
    target = folder/'输出.mp4'
    tools = root/'tools/ffmpeg/bin'
    def run(*args):
        return subprocess.check_output(args, cwd=folder, timeout=40)
    run(tools/'ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=1',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=1',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', source)
    stat = source.stat()
    job = dict(version=1, duration_ms=1000, width=320, height=180, fps=30, encoder="libx264",
               bitrate_k=1000, maxrate_k=1500, ass="",
               assets=[dict(path=str(source), sample=_adapter().sample_id(source),
                            mtime_ns=stat.st_mtime_ns, size=stat.st_size)],
               video=[dict(asset=0, start=0, end=1000, source=0, sx=1., sy=1., x=.5, y=.5)],
               audio=[[dict(asset=0, start=0, end=1000, source=0, gain_db=0., fade_in=0, fade_out=0)]])
    spec = folder/'job.json'
    with spec.open('x', encoding='utf8') as stream:
        json.dump(job, stream)
    events = run(worker_path(), spec, target).splitlines()
    require(json.loads(events[-1])['event'] == 'done', "Worker exit receipt")
    streams = json.loads(run(tools/'ffprobe', '-v', 'error', '-show_streams', '-count_frames',
                             '-of', 'json', target))['streams']
    video, = [item for item in streams if item['codec_type'] == 'video']
    audio, = [item for item in streams if item['codec_type'] == 'audio']
    require(int(video['nb_read_frames']) == 30 and abs(float(audio['duration']) - 1) < .025,
            "Invalid rendered frame count or soundtrack")
    run(tools/'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', target,
        '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-')
    return dict(frames=30, audio_seconds=float(audio['duration']))


def main(root, folder):
    from twobyteasr.system import studio_mode
    folder = Path(folder).resolve(strict=True)
    require(sys.platform == 'darwin' and platform.machine() == 'arm64' and getattr(sys, 'frozen', False)
            and 'tmp' in folder.parts and folder == Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve()
            and Path(os.environ['2BYTEASR_USER_DATA_ROOT']).resolve().is_relative_to(folder)
            and studio_mode.released(), "Only the isolated installed Studio may run this check")
    result = dict(passed=False, pid=os.getpid(), executable=str(Path(sys.executable).resolve()))
    try:
        identity = json.loads((root/'2byteasr_build.json').read_bytes())
        record = inspect(root/'native', identity)
        result.update(commit=identity['git_sha'], files=record['files'], workers=record['workers'])
        check_document(folder)
        result['legacy_unchanged_edit_undo_redo_save_reopen'] = True
        check_timeline()
        result['timeline'] = True
        result['export'] = check_render(root, folder)
        result['passed'] = True
    except Exception:
        result['error'] = traceback.format_exc()
    with (folder/'result.json').open('x', encoding='utf8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return 0 if result['passed'] else 1
