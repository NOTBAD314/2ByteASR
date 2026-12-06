"""Verify a product executable or one of its real launchers on a private Windows desktop."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--entry',type=Path,required=True)
    parser.add_argument('--gui',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--owner',action='store_true')
    parser.add_argument('--source',action='store_true')
    parser.add_argument('--roughcut',action='store_true')
    a=parser.parse_args()
    workspace,entry,gui,out=[p.resolve() for p in (a.workspace,a.entry,a.gui,a.output)]
    if not (workspace/'sources/CURRENT.json').is_file() or not out.is_relative_to(workspace/'tmp') or not entry.is_file():
        parser.error('Expected an owned temporary folder and an existing application entry')
    if a.owner:
        import psutil
        command=([os.environ['ComSpec'],'/d','/c',entry.name] if entry.suffix.lower()=='.bat' else [str(entry)])
        if a.source:
            command=[str(entry),'-B',str(Path(__file__).resolve().parents[1]/'quick_start.py')]
        child=subprocess.Popen(command,cwd=workspace)
        until=time.monotonic()+85
        while time.monotonic()<until:
            try:
                result=json.loads((out/'result.json').read_text(encoding='utf8'))
            except (ValueError,OSError):
                result={}
            if result.get('gui_shutdown') and not psutil.pid_exists(result['pid']):
                return int(not(result.get('passed') and child.wait(timeout=5)==0))
            if child.poll() not in (0,None):
                return 1
            time.sleep(.08)
        return 2
    out.mkdir(parents=True,exist_ok=False)
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    os.environ['TWOBYTEASR_TEST_ROOT']=str(out/'profile')
    os.environ['2BYTEASR_INSTALL_ROOT']=str(workspace)
    from twobyteasr.test_isolation import install
    install()
    from dataclasses import replace
    from twobyteasr.projects.studio_project import StudioMedia,SubtitleProject,StudioCue,default_style,save_project
    from twobyteasr.timeline.object_masks import ObjectMask,Shape
    media=out/'mask-fixture.mp4'
    subprocess.run([str(workspace/'tools/ffmpeg/bin/ffmpeg.exe'),'-v','error','-f','lavfi',
        '-i','color=black:s=640x360:r=30:d=60',
        *(['-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=60','-c:a','aac'] if a.roughcut else []),
        '-c:v','libx264','-preset','ultrafast','-g','30',
        '-pix_fmt','yuv420p',str(media)],check=True,timeout=25)
    project=SubtitleProject(media=StudioMedia(path=str(media),duration_ms=60000,width=640,height=360),
        styles=[default_style()],cues=[StudioCue('caption',0,60000,'SUBJECT')])
    project.validate()
    project.media_pool[0].video_metadata.update(width=640,height=360,has_video=True,fps=30)
    project.media_pool[0].audio_metadata={'has_audio':a.roughcut}
    mask=replace(ObjectMask.new(1000,Shape.box('rect',(0,0,1,1)),2000),use='foreground')
    for t in project.video_tracks:
        for clip in t.clips:
            clip.effects={'object_masks':[mask.to_dict()]}
    if a.roughcut:
        from copy import deepcopy
        for track in project.video_tracks:
            template=track.clips[0]
            track.clips=[]
            for i,(start,end,source) in enumerate(((0,1000,4000),(1000,2000,1000),(2000,60000,2000))):
                clip=deepcopy(template)
                clip.id=f'roughcut-{i}'
                clip.timeline_in_ms,clip.timeline_out_ms=start,end
                clip.source_in_ms,clip.source_out_ms=source,source+end-start
                if i!=1:
                    clip.effects={}
                track.clips.append(clip)
        project.validate()
    fixture=save_project(project,out/'fixture.2byteproj')
    env=dict(os.environ,TWOBYTEASR_ACCEPTANCE_DIR=str(out),TWOBYTEASR_ACCEPTANCE_SCENARIO='daily-export',
             TWOBYTEASR_MASK_DAILY_AUDIT='1',TWOBYTEASR_INVOKER_CWD=str(workspace),TWOBYTEASR_STARTUP_PROJECT=str(fixture),
             TWOBYTEASR_STARTUP_OPEN_STUDIO='1',TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
             QT_QPA_PLATFORM='windows',HF_HUB_OFFLINE='1',PYTHONUTF8='1')
    if a.roughcut:
        env['TWOBYTEASR_ROUGHCUT_DAILY_AUDIT']='1'
    # The frozen GUI locates components relative to itself.
    if a.source:
        env['TWOBYTEASR_MPV']=str(workspace/'dist/2ByteASR/tools/mpv/mpv.exe')
    else:
        env.pop('2BYTEASR_INSTALL_ROOT',None)
    from isolated_windows_desktop import run_on_desktop
    owner=[sys.executable,'-B',str(Path(__file__).resolve()),'--workspace',str(workspace),
           '--entry',str(entry),'--gui',str(gui),'--output',str(out),'--owner']
    if a.source:owner.append('--source')
    code=run_on_desktop(owner,
        cwd=workspace,env=env,output=out/'desktop',timeout=95)
    result=json.loads((out/'result.json').read_text(encoding='utf8')) if (out/'result.json').is_file() else {}
    import hashlib
    passed=(not code and result.get('passed') and result.get('gui_shutdown') and bool(result.get('frozen'))!=a.source
            and Path(result['executable']).resolve()==gui and result.get('sha256')==hashlib.sha256(gui.read_bytes()).hexdigest())
    print(json.dumps(dict(passed=bool(passed),code=code,receipt=str(out/'result.json'),
                          error=result.get('error','')),ensure_ascii=False))
    return int(not passed)


if __name__=='__main__':
    raise SystemExit(main())
