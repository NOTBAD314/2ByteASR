"""Measure Studio native burn-in before/after, compare rendered highlights at cue midpoints."""
import faulthandler
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw
from huazi_eval import OUT
from huazi_visual import runtime

os.environ['2BYTEASR_USER_DATA_ROOT'] = str(OUT.parent/'isolated')
from huazi_check import project, command
from twobyteasr.exports.export_timeline import write_export_ass
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job, validate_export_config
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
from twobyteasr.system.platform_media import ffmpeg_tool

FF = Path(ffmpeg_tool())
PROBE = FF.with_name('ffprobe.exe')
SOURCE = OUT.parent/'footage/live.mp4'


def run(p, target, duration):
    start = time.monotonic()
    settings = RenderSettings(width=1280, height=720, fps=24., audio_codec='none')
    settings.validate()
    graph = capture_video_graph(p)
    advanced = project_requires_advanced(p, start_ms=0, end_ms=duration*1000)
    snapshot = write_export_ass(p, target.with_suffix('.ass'), fps=24.)
    job = RenderJob(str(SOURCE), str(target.with_suffix('.ass')), str(target), settings,
                    duration_seconds=duration, video_graph=graph, export_project_data=snapshot.to_dict())
    validate_export_config(job)
    def progress(event):
        msg = event.get('message') or event.get('notice')
        if msg and '渲染高级字幕帧' not in msg:
            print(msg)
    opts = dict(progress=progress, cancelled=lambda: time.monotonic() > start + 215)
    if advanced:
        AdvancedRendererBackend().render(snapshot, FF, job, **opts)
    else:
        run_render_job(FF, job, **opts)
    elapsed = time.monotonic()-start
    stream = json.loads(subprocess.check_output([PROBE, '-v','error','-select_streams','v:0',
        '-show_entries','stream=codec_name,duration,nb_frames,width,height,r_frame_rate',
        '-of','json',target], timeout=10))['streams'][0]
    print(target.name,elapsed,stream)
    assert int(stream['nb_frames'])==duration*24 and stream['r_frame_rate']=='24/1'
    assert (stream['width'], stream['height'])==(1280,720)
    result = dict(seconds=elapsed, stream=stream, advanced=advanced, completion=job.completion_metadata)
    target.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, default=str), encoding='utf8')
    return elapsed


def frame(path, seconds):
    raw = subprocess.check_output([FF, '-v','error','-ss',f'{seconds:.8f}', '-i',path,
         '-frames:v','1','-f','image2pipe','-vcodec','png','-'], timeout=15)
    return Image.open(BytesIO(raw)).convert('RGB')


def compare(source, ref, encoded):
    # Isolate caption pixels on the same background. Avoid false passes from large quiet regions.
    a, b, c = [np.array(im, dtype=np.int16) for im in (source,ref,encoded)]
    left, right = [np.max(np.abs(x-a),axis=2)>65 for x in (b,c)]
    def bounds(mask):
        ys,xs = np.nonzero(mask)
        return [int(q) for q in (xs.min(),ys.min(),xs.max(),ys.max())] if len(xs) else None
    return dict(ref=bounds(left), actual=bounds(right), iou=float((left&right).sum()/max(1,(left|right).sum())),
                mae=float(np.abs(b-c)[left|right].mean()))


def main(label):
    assert label.isalnum()
    folder = OUT/label
    smoke = label=='visual3'
    duration = 12 if smoke else 60
    plan = (json.loads((folder/'live.json').read_text('utf8'))['plan'] if smoke
            else json.loads((folder/'plan.json').read_text('utf8')))
    choices = [i['id'] for i in plan['items'] if 4*(i['id']-1)<duration]
    print('highlights', choices)
    assert len(choices)>=(1 if smoke else 5)
    dest = OUT/'export'/f'{label}-{time.strftime("%H%M%S")}'
    dest.mkdir(parents=True)
    print(dest)
    runtime()
    if smoke:
        p = project('200',SOURCE)
        before = run(p,dest/'before.mp4', duration)
        command(p, plan).redo()
    else:
        from twobyteasr.projects.studio_project import load_project
        plain, p = [load_project(folder/(name+'.2byteproj'), apply_annotations=False)
                    for name in ('review','applied')]
        for source in (plain,p):
            assert Path(source.media.path).resolve()==SOURCE.resolve() and len(source.cues)==200
        def timing(source):
            return [(c.id,c.text,c.start_ms,c.end_ms) for c in source.cues]
        assert timing(plain)==timing(p)
        assert choices==[i+1 for i,c in enumerate(p.cues)
                         if c.start_ms<duration*1000 and c.style_id.startswith('bunny-huazi-')]
        before = run(plain,dest/'before.mp4', duration)
    after = run(p,dest/'after.mp4', duration)
    sheet = Image.new('RGB',(1280,384*len(choices)), '#121923')
    draw = ImageDraw.Draw(sheet)
    checks = {}
    for idx,n in enumerate(choices):
        cue = p.cues[n-1]
        seconds = (cue.start_ms+cue.end_ms)/2000
        reference = Image.open(folder/(f'live-{n}-after.png' if smoke else f'{n}.png')).convert('RGB')
        encoded = frame(dest/'after.mp4',seconds)
        encoded.save(dest/f'{n}.png')
        checks[n] = compare(frame(SOURCE,seconds),reference,encoded)
        print(n, checks[n])
        for x,title,im in [(0,'Preview',reference),(640,'Export',encoded)]:
            draw.text((x+8,384*idx+4),f'#{n}   {seconds:.3f}s   {title}',fill='white')
            sheet.paste(im.resize((640,360),Image.Resampling.LANCZOS),(x,384*idx+24))
    sheet.save(dest/'comparison.png')
    report = dict(run=label,duration=duration,before=before,after=after,checks=checks)
    (dest/'results.json').write_text(json.dumps(report,indent=2),'utf8')


if __name__ == '__main__':
    faulthandler.dump_traceback_later(510,exit=True)
    from PySide6.QtWidgets import QApplication
    from twobyteasr.rendering.renderer_service import GLOBAL_RENDERER_SERVICE
    app = QApplication.instance() or QApplication([])
    try:
        main(sys.argv[1])
    finally:
        GLOBAL_RENDERER_SERVICE.shutdown()
