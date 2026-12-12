"""Private desktop, disposable studio project, FFV1 receipts, selected mpv track and pause handoff."""
from __future__ import annotations

import argparse
from pathlib import Path
import json
import os
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def fixture(out,kind,seconds):
    from copy import deepcopy
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    film=out/'source.mp4'
    subprocess.run([os.environ['TWOBYTEASR_FFMPEG'],'-v','error','-f','lavfi','-i',
                    f'testsrc2=size=640x360:rate=60:duration={seconds}','-f','lavfi','-i',f'sine=frequency=330:duration={seconds}',
                    '-c:a','aac','-c:v','libx264','-preset','ultrafast',str(film)],check=True,timeout=25)
    if kind=='3d':
        from twobyteasr.acceptance.layer3d_demo import build
        from twobyteasr.projects.studio_project import load_project
        path,_=build(out,film,duration_ms=seconds*1000,size=(640,360))
        project=load_project(path)
    else:
        from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
        project=SubtitleProject(StudioMedia(path=str(film),duration_ms=seconds*1000,width=640,height=360),
                                cues=[StudioCue('subtitle',0,3800,'工作区回放')])
        project.validate()
        for n in range(3):
            track=pool.create_video_track(project)
            clip=deepcopy(project.video_tracks[0].clips[0])
            clip.id='overlay'+str(n)
            clip.transform.position_x=.2+n*.27
            clip.transform.scale_x=clip.transform.scale_y=.38
            clip.effects.update(video_keyframes={'rotation':[[0,0,'linear'],[seconds*1000,40,'linear']]})
            if n==0:
                clip.effects.update(fxStack=[dict(id='vignette',instance='v',enabled=True,params={})])
            elif n==1:
                clip.effects.update(colorGradeV1=dict(version=1,exposure=.3),looksV1=dict(version=1,strength=.6,tools=dict(vignette={})))
            else:
                mask=ObjectMask('cut',(Key(0,Shape.box('ellipse',(.1,.1,.9,.9))),),use='cutout')
                clip.effects.update(object_masks=[mask.to_dict()])
            track.clips.append(clip)
        if kind=='transitions':
            from twobyteasr.timeline.studio_transitions import set_transition
            project.video_tracks=project.video_tracks[:2]
            track=project.video_tracks[1]
            template=track.clips[0]
            track.clips=[]
            for i,offset in enumerate((1000,2000,1000)):
                clip=deepcopy(template)
                clip.id='scene'+str(i)
                clip.timeline_in_ms,clip.timeline_out_ms=i*2000,(i+1)*2000
                clip.source_in_ms,clip.source_out_ms=offset,offset+2000
                track.clips.append(clip)
            for i in (0,1):
                set_transition(project,'video',track.id,track.clips[i].id,track.clips[i+1].id,'seam',600)
        path=out/'effects.2byteproj'
    project.media_pool[0].video_metadata.update(has_video=True,width=640,height=360,fps=60)
    return save_project(project,path)


def audit(out,scene, memory=False,seconds=1.4):
    import faulthandler
    faulthandler.enable()
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app=QApplication([])
    import math,statistics
    path=fixture(out,scene,max(4,math.ceil(seconds)+1))
    def until(fn,seconds):
        end=time.perf_counter()+seconds
        while time.perf_counter()<end:
            app.processEvents()
            value=fn()
            if value:return value
            time.sleep(.002)
        return None
    if memory:
        from twobyteasr.playback.frame_replay import FrameReplay
        original_key=FrameReplay.key
        trace=[[],[]]
        lap=[0]
        def record_key(ring,state,current,stamp):
            key=original_key(ring,state,current,stamp)
            if len(trace[lap[0]])<200:
                trace[lap[0]].append(dict(key=str(hash(key)) if key else '',clocked=bool(state.get('still_clock')),
                    at=stamp,values=[(l['clip_id'],f.pts_ms,l['source_ms'],l.get('one_frame'),l.get('transform'))
                                    for l,f in current]))
            return key
        FrameReplay.key=record_key
    page=SubtitleStudioPage()
    page.resize(1100,700)
    page.show()
    report=dict(scene=scene,memory_only=memory)
    try:
        page.open_project(str(path),skip_dirty_guard=True)
        assert until(lambda:page.project and not page._readiness.active and page.video._startup_state=='READY',25),'open'
        area=page._render_work_area
        if memory:
            area.invalidate()
            area.timer.stop()
        else:
            area.action.trigger()
            assert until(lambda:area.complete or area.error,65),('render timeout',area.starts)
            assert area.layer(500),(area.error,area.rows)
            report['green']=sum(bool(r['path']) for r in area.rows.values())
        page.grab().save(str(out/'ready.png'))
        rounds=[]
        from PySide6.QtCore import Qt,QTimer
        beats=[]
        timer=QTimer(page)
        timer.setTimerType(Qt.PreciseTimer)
        timer.setInterval(4)
        timer.timeout.connect(lambda:beats.append((time.perf_counter(),page.timeline.playhead_ms)))
        timer.start()
        durations=[]
        apply=page._apply_project_playhead_frame
        def measure(*args,**kwargs):
            began=time.perf_counter()
            try:return apply(*args,**kwargs)
            finally:durations.append((time.perf_counter()-began)*1000)
        page._apply_project_playhead_frame=measure
        for i in range(2 if memory else 1):
            if memory:lap[0]=i
            page.video.set_paused(True)
            page._seek(.2)
            until(lambda:not page.video._seek_hold_active and not page.video.playback_position_snapshot().exact_seek_pending,2)
            ctl=page.video.controller
            page.video.set_paused(False)
            if not memory:
                assert until(lambda:area.native.binding and area.native.binding[4].is_set(),3),('mpv',area.error)
                tracks=ctl.get_property('track-list')
                assert any(t.get('selected') and t.get('external') and t['type']=='video' for t in tracks)
                report['selected']=[(t['type'],t['id'],t.get('external',False)) for t in tracks if t['selected']]
            t=time.perf_counter()
            durations.clear()
            beats.clear()
            stats=[(t,ctl.get_property('estimated-frame-number'),ctl.get_property('frame-drop-count'))]
            until(lambda:time.perf_counter()-t>=seconds,seconds+.6)
            stats.append((time.perf_counter(),ctl.get_property('estimated-frame-number'),ctl.get_property('frame-drop-count')))
            worker=getattr(page.video_compositor,'_async_compositor',None)
            samples=[] if not worker else [s for s in list(worker.samples) if s['submitted_at']>=t]
            stamps=[s['submitted_at'] for s in samples]
            seam_gaps=[1000*(right[0]-left[0]) for left,right in zip(beats,beats[1:])
                       if scene=='transitions' and any(left[1]-100<=edge<=right[1]+100 for edge in (2000,4000))]
            rounds.append(dict(seam_heartbeat_samples=len(seam_gaps),seam_heartbeat_max_ms=max(seam_gaps,default=None),
                               gui_samples=len(durations),gui_median_ms=statistics.median(durations) if durations else None,
                               gui_max_ms=max(durations,default=None),estimated_fps=(stats[1][1]-stats[0][1])/(stats[1][0]-stats[0][0]),
                               drops=stats[1][2]-stats[0][2],worker_submissions=len(samples),
                               replay_hits=sum(bool(s.get('frame_replay')) for s in samples),
                               worker_max_gap_ms=max(((b-a)*1000 for a,b in zip(stamps,stamps[1:])),default=None)))
            if not memory and area.native.binding and area.native.binding[4].is_set():
                # Capture mpv's actual selected video plane (QWidget.grab omits the native child).
                ctl._send(['set_property','pause',True])
                ctl._send(['screenshot-to-file',str(out/'mpv-cached.png'),'video'])
                report['picture_ms']=1000*float(ctl.get_property('time-pos'))
                report['picture_vid']=ctl.get_property('vid')
            page.video.set_paused(True)
            assert until(lambda:ctl.get_property('vid')==1,3),'failed to restore original video track'
        if memory:
            (out/'key-trace.json').write_text(json.dumps(trace,default=str),encoding='utf8')
        report.update(rounds=rounds,restored=True)
        page.grab().save(str(out/'paused.png'))
        return 0
    finally:
        (out/'result.json').write_text(json.dumps(report,indent=2),encoding='utf8')
        page.close_page();page.close();app.processEvents()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tools',type=Path,required=True)
    parser.add_argument('--scene',choices=['effects','3d','transitions'],required=True)
    parser.add_argument('--memory-only',action='store_true')
    parser.add_argument('--seconds',type=float,default=1.4)
    parser.add_argument('--inside',action='store_true')
    args=parser.parse_args()
    out=args.output.resolve()
    sys.path.insert(0,str(ROOT))
    if args.inside:
        return audit(out,args.scene,args.memory_only,args.seconds)
    from isolated_windows_desktop import run_on_desktop
    if 'tmp' not in out.parts:raise ValueError('use a new directory under tmp')
    out.mkdir(parents=True,exist_ok=False)
    tools=args.tools.resolve()
    env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str(out/'data'),QT_QPA_PLATFORM='windows',QT_SCALE_FACTOR='1.75',
             TWOBYTEASR_MPV=str(next((tools/'mpv').rglob('mpv.exe'))),
             TWOBYTEASR_FFMPEG=str(next((tools/'ffmpeg').rglob('ffmpeg.exe'))))
    code=run_on_desktop([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:],'--inside'],
                          cwd=ROOT,env=env,output=out/'process',timeout=115)
    print(f'private desktop exit: {code:#x}', flush=True)
    return 0 if code==0 else 1


if __name__=='__main__':
    raise SystemExit(main())
