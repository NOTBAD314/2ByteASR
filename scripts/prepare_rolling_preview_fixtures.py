"""Prepare identical-source cut-count cases and real long, translated projects."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def render_source(ffmpeg, output, *, encoder):
    from twobyteasr.system.processes import run_hidden_subprocess

    filters = ['testsrc2=s=1920x1080:r=60:d=107',
        'drawbox=x=96:y=648:w=1290:h=130:color=black:t=fill',
        "drawbox=x=50:y=45:w=170:h=170:color=white:t=fill:enable='eq(mod(n,60),6)'"]
    for bit in range(18):
        enabled = (f'mod(floor(n/{2**bit}),2)' if bit < 14
                   else str((0b1010 >> (bit-14)) & 1))
        filters.append(f"drawbox=x={100+70*bit}:y=650:w=60:h=118:color=white:t=fill:enable='{enabled}'")
    # Positions 4,800, 52,800, ... on the actual 48 kHz source clock.
    tone = "aevalsrc=0.07*sin(2*PI*997*t)+0.5*sin(2*PI*1900*t)*between(mod(n\,48000)\,4800\,5375):s=48000:d=107"
    preset = 'p3' if encoder.endswith('_nvenc') else 'ultrafast'
    run_hidden_subprocess([ffmpeg,'-v','error','-f','lavfi','-i',','.join(filters),
        '-f','lavfi','-i',tone,'-c:v',encoder,'-preset',preset,'-g','240','-pix_fmt','yuv420p',
        '-c:a','pcm_f32le','-ac','2',str(output)], purpose='rolling playback calibration source',
        check=True,timeout=250)


def project(path, duration_ms, keep, cue_count, *, fps=60, width=1920, height=1080, audible=True):
    from twobyteasr.projects.studio_project import (
        MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack)
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence

    asset = MediaAsset('asset', str(path), duration_ms=duration_ms,
        video_metadata={'has_video':True,'width':width,'height':height,'fps':fps},
        audio_metadata={'has_audio':audible,'sample_rate':48000,'channels':2})
    clips, segments = [], []
    cursor = 0
    for number, (source_start, source_end) in enumerate(keep):
        end = cursor+source_end-source_start
        ident = f'clip-{number}'
        clips.append(VideoClip(ident, asset.asset_id, source_start, source_end, cursor, end))
        segments.append(VideoSegment(ident, str(path), source_start, source_end, cursor, end))
        cursor = end
    cues = []
    for number in range(cue_count):
        start = cursor*number//cue_count
        end = cursor*(number+1)//cue_count
        cues.append(StudioCue(f'cue-{number}', start, end, f'长工程字幕 {number}'))
    result = SubtitleProject(media=StudioMedia(str(path),duration_ms=duration_ms,width=width,height=height),
        media_pool=[asset], video_tracks=[VideoTrack('V1','V1',clips=clips)], cues=cues)
    result.studio_state['bilingual'] = {'mode':'bilingual'}
    result.generation_metadata['translations'] = {cue.id:f'Translation {i}' for i,cue in enumerate(cues)}
    result.render_settings['_cue_domain'] = 'timeline'
    store_sequence(result, EditSequence(source_path=str(path),source_duration_ms=duration_ms,segments=segments))
    result.validate()
    return result


def build_matrix(ffmpeg, out, encoder):
    from twobyteasr.projects.studio_project import save_project

    source = out/'calibration.mkv'
    render_source(ffmpeg, source, encoder=encoder)
    manifest = []
    for count in (0,20,100,500):
        pieces=count+1
        intervals=[]
        for i in range(pieces):
            start=1608*i//pieces
            end=1608*(i+1)//pieces
            intervals.append(((start+i)*50,(end+i)*50))
        destination=out/f'cut{count}-mapped.2byteproj'
        save_project(project(source,107000,intervals,40),destination)
        manifest.append({'path':str(destination),'cuts':count,'rates':[1,2,4],'timeline_ms':80400})
    return manifest


def build_long(ffmpeg, out):
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.system.processes import run_hidden_subprocess

    sample=out/'seekable-unit.mp4'
    run_hidden_subprocess([ffmpeg,'-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=2:d=10',
        '-an','-c:v','libx264','-preset','ultrafast','-g','4',str(sample)],
        purpose='long project fixture source unit',check=True,timeout=15)
    manifest=[]
    for seconds,count in ((1800,2000),(7200,5000),(21600,10000)):
        source=out/f'long-{seconds}.mp4'
        run_hidden_subprocess([ffmpeg,'-v','error','-stream_loop','-1','-i',str(sample),'-t',str(seconds),
            '-c','copy',str(source)], purpose='real seekable long media',check=True,timeout=150)
        duration=seconds*1000
        mid=duration//2
        keep=[(0,mid),(mid+1000,duration)]
        destination=out/f'long-{seconds}.2byteproj'
        save_project(project(source,duration,keep,count,fps=2,width=320,height=180,audible=False),destination)
        manifest.append({'path':str(destination),'source_seconds':seconds,'translated_cues':count,
                         'deep_start_ms':duration-16000,'source_has_audio':False})
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--which',choices=('matrix','long'),required=True)
    parser.add_argument('--encoder',default='hevc_nvenc')
    args=parser.parse_args()
    out=args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT/'tmp'):
        parser.error('use a new directory under this checkout tmp')
    out.mkdir(parents=True)
    os.environ['TWOBYTEASR_TEST_ROOT']=str(out/'profile')
    sys.path.insert(0,str(ROOT))
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path

    ffmpeg=str(studio_ffmpeg_path())
    manifest = build_matrix(ffmpeg,out,args.encoder) if args.which=='matrix' else build_long(ffmpeg,out)
    (out/'cases.json').write_text(json.dumps(manifest,indent=2),'utf8')
    print(json.dumps(manifest))


if __name__=='__main__':
    main()
