"""Compare ten repeatable sentence starts on a private Windows desktop. Report VO and overlay timing separately."""
import argparse,json,os,random,statistics,sys,time
from pathlib import Path
from copy import deepcopy
from verify_prerender_1080_headed import fixture,ROOT


def audit(a):
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt,QTimer,QPoint
    from PySide6.QtTest import QTest
    from twobyteasr.playback import studio_mpv
    from twobyteasr.projects.studio_project import load_project,save_project
    from twobyteasr.timeline import layer3d,studio_media_pool
    from twobyteasr.projects.project_range import set_range
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.diagnostics import gui_stall_watchdog as wd
    from twobyteasr.playback.render_cache_settings import configure
    configure(dict(render_cache_auto=True))  # this script measures the opt-in automatic route
    app=QApplication([]);out=a.output.resolve();project=(a.reuse.resolve()/'1080p.2byteproj') if a.reuse else fixture(a.source.resolve(),out)
    if a.case=='B' and not a.reuse:
        model=load_project(project)
        for n in range(3):
            track=studio_media_pool.create_video_track(model)
            clip=deepcopy(model.video_tracks[3].clips[0]);clip.id='heavy-'+str(n)
            clip.transform.position_y=.25+.2*n
            clip.effects[layer3d.KEY]=layer3d.cleaned(dict(enabled=True,position_z=.15+.1*n,rotation_y=21+n))
            clip.effects['fxStack']=[dict(id='vignette',enabled=True,instance='v'+str(n),params={})]
            track.clips.append(clip)
        set_range(model,0,6000);save_project(model,project)
    lua=out/'trace.lua';mark=out/'markers';trace=out/'flips'
    lua.write_text("local f=assert(io.open("+json.dumps(mark.as_posix())+",'w')); local function log(n,v) f:write(n,' ',string.format('%.9f',mp.get_time()),' ',tostring(v),'\\n');f:flush() end; local active=false; local last=nil; local function frame() return mp.get_property_number('estimated-frame-number',-1) end; mp.register_script_message('audit',function(n) last=frame(); log(n,last);active=n:sub(-3)=='-on' end); mp.add_periodic_timer(0.008,function() if active then local v=frame(); if v~=last then log('pts',v);last=v end end end)")
    orig=studio_mpv.mpv_startup_arguments
    studio_mpv.mpv_startup_arguments=lambda *x,**kw:[*orig(*x,**kw),'--dump-stats='+str(trace),'--script='+str(lua)]
    page=SubtitleStudioPage();page.resize(1100,700);page.show()
    result={'case':a.case,'loops':[]}
    def save(): (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    def wait(pred,sec):
        until=time.perf_counter()+sec
        while time.perf_counter()<until:
            app.processEvents()
            if pred():return True
            time.sleep(.001)
        return False
    try:
        page.open_project(str(project),skip_dirty_guard=True)
        assert wait(lambda:page.project and not page._readiness.active and page.video._startup_state=='READY',35)
        area=page._render_work_area;area.invalidate();area.timer.stop();area.project=page.project
        ctl=page.video.controller
        rng=random.Random(528);points=[rng.randrange(130,3600 if a.case=='B' else 27000) for _ in range(10)]
        lengths=[rng.uniform(1.15,1.85) for _ in points]
        def play(prefix):
            for i,(pos,length) in enumerate(zip(points,lengths)):
                page._seek(pos/1000)
                assert wait(lambda:not page.video._seek_hold_active and not page.video.playback_position_snapshot().exact_seek_pending,4)
                tag=prefix+str(i);drop=ctl.get_property('frame-drop-count')
                # Wait for the paused seek picture to stop changing before marking a genuine start.
                wait(lambda:False,.18)
                ctl._send(['script-message','audit',tag+'-on'])
                t=time.perf_counter();page._toggle_playback()
                wait(lambda:False,length)
                ctl._send(['script-message','audit',tag+'-off']);end=time.perf_counter()
                delta=ctl.get_property('frame-drop-count')-drop
                uploads=[x for x in tuple(page.video._video_upload_samples) if x.get('accepted') and t<=(x.get('applied_at') or 0)<=end]
                vid=ctl.get_property('vid')
                if not page.video._paused:page._toggle_playback()
                assert wait(lambda:page.video._paused,4)
                cached=[x for x in uploads if x.get('render_chunk')]
                def timing(rows):
                    stamp=[x['applied_at'] for x in rows]
                    if len(stamp)<2:return None
                    return dict(count=len(stamp),fps=(len(stamp)-1)/(stamp[-1]-stamp[0]),max_ms=max(1000*(b-a) for a,b in zip(stamp,stamp[1:])))
                result['loops'].append(dict(tag=tag,pos=pos,vid=vid,drops=delta,first_overlay_ms=next((1000*(r['applied_at']-t) for r in uploads if any(v.get('pts_ms',0)>pos+4 for v in r.get('layers',()))),None),overlay=timing(uploads),cache=timing(cached),cached=len(cached)))
                save()
        if not a.reuse and not a.edit_sample:play('live')
        # Collect filmstrip and waveform refinements as well as progress callbacks.
        wd.BEAT_MS=6;wd.STALL_MS=30
        def sink(kind,row):
            with (out/'watch.jsonl').open('a') as f:print(json.dumps(row),file=f)
        guard=wd.GuiStallWatchdog(page,sink=sink);guard.start()
        beats=[];timer=QTimer(page);timer.setInterval(4);timer.setTimerType(Qt.PreciseTimer)
        timer.timeout.connect(lambda:beats.append(time.perf_counter()));timer.start()
        def gaps():return max((1000*(b-a) for a,b in zip(beats,beats[1:])),default=0)
        os.environ['TWOBYTEASR_CACHE_STAGE_LOG']=str(out/'stages.jsonl')
        start=time.perf_counter();area.timer.start()
        if a.edit_sample:
            assert wait(lambda:area.running,10)
            wait(lambda:False,5)
            from twobyteasr.projects.studio_project import studio_data_root
            timeline=page.timeline;cue=page.project.cues[0]
            result['partial_during_input']=any((studio_data_root()/'render-cache').rglob('*.partial'))
            result['worker_active']=area.running
            t=time.perf_counter();timeline._open_inline_editor(cue,False,cue.text)
            edit=timeline._inline_editor
            assert edit is not None
            edit.moveCursor(edit.textCursor().MoveOperation.End);QTest.keyClicks(edit,'x')
            QTest.keyClick(edit,Qt.Key_Return);app.processEvents()
            result.update(edit_ms=1000*(time.perf_counter()-t),edit_saved=page.project.cues[0].text.endswith('x'),
                          background_yielded=area.cancel.is_set())
            x=timeline.TRACK_HEADER_WIDTH+50;t=time.perf_counter()
            initial=timeline.playhead_ms
            targets=[]
            timeline.seek_requested.connect(targets.append)
            x=max(timeline.TRACK_HEADER_WIDTH+2,min(timeline.width()-48,round(timeline._time_to_x(2100))))
            QTest.mousePress(timeline,Qt.LeftButton,pos=QPoint(x,25))
            for dx in (8,16,24,32):QTest.mouseMove(timeline,QPoint(x+dx,25));app.processEvents()
            QTest.mouseRelease(timeline,Qt.LeftButton,pos=QPoint(x+32,25));app.processEvents()
            elapsed=1000*(time.perf_counter()-t)
            wait(lambda:timeline.playhead_ms!=initial,1.5)
            result.update(scrub_ms=elapsed,moved=(initial!=timeline.playhead_ms),requested_positions=targets,
                          initial_ms=initial,end_ms=timeline.playhead_ms,width=timeline.width(),press_x=x)
            wait(lambda:False,.3)
            result['heartbeat_ms']=gaps();guard.stop();timer.stop();save()
            return 0
        assert wait(lambda:area.complete or bool(area.error),190),(area.error,len(area.rows))
        result['auto']=dict(seconds=time.perf_counter()-start,heartbeat_ms=gaps(),ready=sum(bool(r.get('path')) for r in area.rows.values()),
                            needed=sum(bool(r.get('wanted')) for r in area.rows.values()),error=area.error)
        save()
        if a.case=='A' and not a.auto_only:
            beats.clear();start=time.perf_counter();area.request()
            assert wait(lambda:area.running and bool(area.rows) or area.complete,15)
            # Real inline editor and event-driven scrub in this isolated project.
            cue=page.project.cues[0];timeline=page.timeline
            t=time.perf_counter();timeline._open_inline_editor(cue,False,cue.text)
            editor=timeline._inline_editor
            if editor is not None:
                editor.moveCursor(editor.textCursor().MoveOperation.End);QTest.keyClicks(editor,'x')
                QTest.keyClick(editor,Qt.Key_Return);app.processEvents()
                result['edit_ms']=1000*(time.perf_counter()-t)
                result['edit_saved']=page.project.cues[0].text.endswith('x')
            x=timeline.TRACK_HEADER_WIDTH+50;t=time.perf_counter()
            QTest.mousePress(timeline,Qt.LeftButton,pos=QPoint(x,25))
            for dx in (8,16,24,32):QTest.mouseMove(timeline,QPoint(x+dx,25));app.processEvents()
            QTest.mouseRelease(timeline,Qt.LeftButton,pos=QPoint(x+32,25));app.processEvents()
            result['scrub_ms']=1000*(time.perf_counter()-t)
            assert wait(lambda:area.complete or bool(area.error),275),(area.error,len(area.rows))
            result['manual']=dict(seconds=time.perf_counter()-start,heartbeat_ms=gaps(),ready=sum(bool(r.get('path')) for r in area.rows.values()),error=area.error)
        guard.stop();timer.stop();save()
        page.timeline.grab().save(str(out/'timeline.png'))
        if a.inspect:
            original=area.handoff.stage
            def inspect(scene,layer,token,paused,rate,fps):
                v=original(scene,layer,token,paused,rate,fps)
                rt=scene._players.get(layer['clip_id']) if layer else None
                info=dict(ms=page.timeline.playhead_ms,phase=paused,tag=token,active=bool(v),
                          base=bool((scene._base_layer or {}).get('primary_media')),original=page._original_can_start() if paused else False)
                if rt:
                    info.update(target=layer['source_ms'],pts=rt.pts_ms,end=rt.frame_end_ms,age=round(min(10000,rt.frame_age_ms)),
                                state=rt.state,generation=rt.generation,epoch=rt._epoch,published=rt._published_epoch,
                                audio_ready=page.audio_engine.ready_for_playback(),caption=bool(page._caption_seek_preparation.pending) if getattr(page,'_caption_seek_preparation',None) else False,hold=page.video._seek_hold_active,rt_token=rt._seek_token,project=layer['timeline_in_ms'],output=rt.playback_state)
                debug.append(info)
                return v
            debug=[];area.handoff.stage=inspect
        play('policy')
        if a.inspect:(out/'binding.json').write_text(json.dumps(debug))
    finally:
        page.close_page();page.close();app.processEvents()
        if mark.exists() and trace.exists():
            entries=[(n,float(t),float(v)) for n,t,v in (line.split() for line in mark.read_text().splitlines())]
            marks={n:(t,v) for n,t,v in entries if n!='pts'}
            flips=[int(line.split()[0])/1e9 for line in trace.read_text(errors='replace').splitlines() if line.endswith(' end video-flip')]
            for row in result['loops']:
                tag=row['tag']
                if tag+'-off' not in marks:continue
                start,pts=marks[tag+'-on'];end,_=marks[tag+'-off']
                changed=[t for n,t,v in entries if n=='pts' and start<=t<=end and v>pts+.004]
                # Ignore any present of the old paused image before the content advances.
                row['first_pts_ms']=1000*(changed[0]-start) if changed else None
                stamps=[start,*[t for t in flips if start<t<end],end]
                row['first_vo_ms']=1000*(stamps[1]-start) if len(stamps)>2 else None
                row['vo_max_ms']=max(1000*(b-a) for a,b in zip(stamps,stamps[1:]))
            save()
    return 0


def main():
    p=argparse.ArgumentParser();p.add_argument('--case',choices=['A','B'],required=True)
    for name in ('source','output','tools'):p.add_argument('--'+name,required=True,type=Path)
    p.add_argument('--reuse',type=Path);p.add_argument('--inspect',action='store_true');p.add_argument('--auto-only',action='store_true');p.add_argument('--edit-sample',action='store_true');p.add_argument('--inside',action='store_true');a=p.parse_args();sys.path.insert(0,str(ROOT))
    if a.inside:return audit(a)
    from isolated_windows_desktop import run_on_desktop
    out=a.output.resolve()
    if 'tmp' not in out.parts:raise ValueError('expected new tmp output')
    if a.reuse and ('tmp' not in a.reuse.resolve().parts or not (a.reuse/'result.json').is_file()):raise ValueError('expected isolated previous run')
    out.mkdir(parents=True,exist_ok=False);tools=a.tools.resolve()
    env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str((a.reuse.resolve() if a.reuse else out)/'data'),QT_QPA_PLATFORM='windows',QT_SCALE_FACTOR='1.75',
             TWOBYTEASR_MPV=str(next((tools/'mpv').rglob('mpv.exe'))),TWOBYTEASR_FFMPEG=str(next((tools/'ffmpeg').rglob('ffmpeg.exe'))))
    return run_on_desktop([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:],'--inside'],cwd=ROOT,env=env,output=out/'process',timeout=390)
if __name__=='__main__':raise SystemExit(main())
