"""Headed long-source audit; invoked only by the guarded tmp acceptance entry."""
from __future__ import annotations
import json
import os
import time
import traceback
import threading
from collections import defaultdict
from pathlib import Path


def distribution(values):
    values=sorted(values)
    return {'n':len(values),'p50':values[len(values)//2] if values else None,
        'p95':values[min(len(values)-1,int(len(values)*.95))] if values else None,
        'max':max(values) if values else None}


def start_long_project_acceptance(window, output):
    from PySide6.QtCore import QObject, QTimer, Qt, QPoint, QPointF, QEvent
    from PySide6.QtGui import QMouseEvent, QWheelEvent, QCursor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import psutil
    from .build_identity import load_build_identity

    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.page=window.studio_page
            self.phase='settle';self.rows=[];self.operations=[];self.paints=[];self.events=[];self.seeks=[]
            self.frames=[];self.publications=[];self.connected=set();self.resources=[];self.resource_stop=threading.Event()
            self.pending=0;self.last=time.perf_counter();self.phase_start=self.last
            self.started=self.last;self.process=psutil.Process();self.process.cpu_percent()
            self.result={'checks':{},'summary':{},'build':str(load_build_identity()),'real_user_click':False}
            self.page.timeline.installEventFilter(self)
            original=self.page.timeline._paint_timeline
            def paint(event):
                start=time.perf_counter();original(event)
                self.paints.append({'phase':self.phase,'at':start,'ms':(time.perf_counter()-start)*1000,
                    'visible_cues':len(self.page.timeline.visible_cues())})
            self.page.timeline._paint_timeline=paint
            seek=self.page.video.seek
            def measured_seek(*args,**kwargs):
                start=time.perf_counter();result=seek(*args,**kwargs)
                self.seeks.append({'phase':self.phase,'at':start,'ms':(time.perf_counter()-start)*1000,
                    'args':args,'kwargs':kwargs})
                return result
            self.page.video.seek=measured_seek
            publish=self.page.video.publish_compositor_overlay
            def published(slot,*args,**kwargs):
                kwargs['context'] = {**kwargs.get('context',{}), 'audit_phase':self.phase,
                    'followers':{key:dict(pts=p.pts_ms,requested=p.requested_ms,generation=p.generation,
                        epoch=p._epoch) for key,p in self.page.video_compositor._players.items() if not p._suspended}}
                result=publish(slot,*args,**kwargs)
                if slot==0:self.publications.append({'phase':self.phase,'at':time.perf_counter(),
                    'pts':{key:p.pts_ms for key,p in self.page.video_compositor._players.items() if not p._suspended}})
                return result
            self.page.video.publish_compositor_overlay=published
            threading.Thread(target=self.resources_loop,name='audit-resources',daemon=True).start()
            self.sequence=self.run()
            self.timer=QTimer(self);self.timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.timer.timeout.connect(self.tick);self.timer.start(10)

        def resources_loop(self):
            from .processes import run_hidden_subprocess
            processes={}
            while not self.resource_stop.wait(1):
                row={'phase':self.phase,'at':time.perf_counter(),'cpu':[]}
                try:
                    for proc in [self.process,*self.process.children(recursive=True)]:
                        tracked=processes.setdefault(proc.pid,proc)
                        row['cpu'].append({'pid':proc.pid,'name':tracked.name(),'percent':tracked.cpu_percent(),
                            'rss':tracked.memory_info().rss})
                    gpu=run_hidden_subprocess(['nvidia-smi','--query-gpu=utilization.gpu,utilization.decoder,memory.used',
                        '--format=csv,noheader,nounits'],purpose='read-only audit GPU telemetry',timeout=2,capture_output=True)
                    row['gpu']=gpu.stdout.decode(errors='replace').strip()
                except Exception as exc:row['error']=str(exc)
                self.resources.append(row)

        def eventFilter(self, watched, event):
            if event.type() in (QEvent.Type.MouseMove,QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonRelease,QEvent.Type.Wheel):
                self.events.append({'phase':self.phase,'at':time.perf_counter(),'type':int(event.type())})
            return False

        def tick(self):
            now=time.perf_counter();page=self.page
            for key,source in page.video_compositor._players.items():
                if id(source) not in self.connected:
                    self.connected.add(id(source))
                    def received(key=key,source=source):
                        self.frames.append({'phase':self.phase,'clip_id':key,'at':time.perf_counter(),
                            'pts':source.pts_ms,'requested':source.requested_ms,'generation':source.generation,
                            'epoch':source._epoch,'presentation_ms':page.video.visual_position()*1000})
                    source.frame_updated.connect(received)
            self.rows.append({'phase':self.phase,'at':now,'gap_ms':(now-self.last)*1000,
                'presentation_ms':page.video.visual_position()*1000,
                'followers':{k:v.performance_snapshot() for k,v in page.video_compositor._players.items()}
                if len(self.rows)%100==0 else None})
            self.last=now
            if len(self.rows)%100==0:
                children=self.process.children(recursive=True)
                (output/'progress.json').write_text(json.dumps({'phase':self.phase,'seconds':now-self.started,
                    'cpu_percent':self.process.cpu_percent(),'children':len(children),
                    'child_names':[p.name() for p in children if p.is_running()]}),encoding='utf8')
            try:
                if now-self.started>max(580,float(os.environ.get('TWOBYTEASR_LONG_SECONDS','300'))+220):
                    raise TimeoutError('long-project audit timeout')
                if callable(self.pending):
                    if not self.pending():return
                elif now<self.pending:return
                value=next(self.sequence)
                self.pending=value if callable(value) else time.perf_counter()+value
            except StopIteration:self.finish()
            except Exception:self.result['error']=traceback.format_exc();self.finish()

        def set_phase(self,name):
            self.phase=name;self.phase_start=time.perf_counter()
            print('LONG_PHASE',name,flush=True)

        def mouse(self, kind, x, y, button, buttons, modifier=Qt.KeyboardModifier.NoModifier):
            widget=self.page.timeline;point=QPointF(x,y)
            global_point=widget.mapToGlobal(point.toPoint());QCursor.setPos(global_point)
            QApplication.sendEvent(widget,QMouseEvent(kind,point,QPointF(global_point),button,buttons,modifier))

        def run(self):
            page=self.page;timeline=page.timeline
            page.video.set_paused(True)
            # Wait for the existing waveform job; this is excluded from gesture timing.
            yield 5.
            mode=os.environ.get('TWOBYTEASR_LONG_MODE','timeline')
            if mode=='timeline':
                timeline.set_visible_window(600_000,600_000)
                yield 1.
                for phase in ('pan','scrub','wheel','shift-wheel','zoom-pan'):
                    self.set_phase(phase)
                    timeline.set_visible_window(600_000,60_000 if phase=='zoom-pan' else 600_000)
                    for operation in range(60):
                        width=timeline._content_right()-timeline.TRACK_HEADER_WIDTH
                        left=timeline.TRACK_HEADER_WIDTH+width*.08;right=timeline._content_right()-width*.08
                        x0,x1=(left,right) if operation%2 else (right,left)
                        if 'wheel' in phase:
                            modifier=Qt.KeyboardModifier.ShiftModifier if phase=='shift-wheel' else Qt.KeyboardModifier.NoModifier
                            point=QPointF((left+right)/2,10)
                            QApplication.sendEvent(timeline,QWheelEvent(point,QPointF(timeline.mapToGlobal(point.toPoint())),
                                QPoint(),QPoint(0,120 if operation%2 else -120),Qt.MouseButton.NoButton,
                                modifier,Qt.ScrollPhase.ScrollUpdate,False))
                            yield .03;continue
                        modifier=Qt.KeyboardModifier.NoModifier if phase=='scrub' else Qt.KeyboardModifier.ShiftModifier
                        self.mouse(QEvent.Type.MouseButtonPress,x0,10,Qt.MouseButton.LeftButton,Qt.MouseButton.LeftButton,modifier)
                        for step in range(1,9):
                            self.mouse(QEvent.Type.MouseMove,x0+(x1-x0)*step/8,10,Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton,modifier)
                            yield .016
                        released=time.perf_counter()
                        self.mouse(QEvent.Type.MouseButtonRelease,x1,10,Qt.MouseButton.LeftButton,Qt.MouseButton.NoButton,modifier)
                        self.operations.append({'phase':phase,'released':released,'target_ms':timeline.playhead_ms})
                        yield .025
                    yield .3
                self.set_phase('release-play')
                page._toggle_playback();start=time.perf_counter();target=page.video.visual_position()
                yield lambda:page.video.visual_position()>target+.1 or time.perf_counter()-start>5
                self.result['resume_ms']=(time.perf_counter()-start)*1000
                yield 1.
            else:
                cases=[('v1',(0,)),('v2',(1,)),('v3',(2,)),('v1-v2',(0,1)),('v1-v2-v3',(0,1,2))]
                if mode=='endurance':cases=cases[-1:]
                for name,enabled in cases:
                    for i,track in enumerate(page.project.video_tracks):track.enabled=i in enabled
                    for rate in ((4.,) if mode=='endurance' else (1.,2.,3.,4.)):
                        self.set_phase(f'{name}-{rate:g}x')
                        page.video.set_paused(True);page._seek(0.);page._shuttle_speed=rate;page.video.set_speed(rate)
                        start=time.perf_counter()
                        yield lambda:page._playback_buffers_ready() or time.perf_counter()-start>3
                        self.operations.append({'phase':self.phase,'ready_ms':(time.perf_counter()-start)*1000})
                        page.video.set_paused(False)
                        yield float(os.environ.get('TWOBYTEASR_LONG_SECONDS','300')) if mode=='endurance' else 5.
                        # Native screenshot is the media evidence; Qt grab only documents controls.
                        measured_phase = self.phase
                        self.set_phase('capture-'+measured_phase)
                        page.video.controller.screenshot_to_file(output/f'{measured_phase}.png',mode='window')
                        page.video.set_paused(True)
                        yield .1
            self.set_phase('finish');page.video.set_paused(True)

        def finish(self):
            self.timer.stop()
            self.resource_stop.set()
            self.result.update(samples=self.rows,paints=self.paints,events=self.events,seeks=self.seeks,operations=self.operations,
                decoded_frames=self.frames,publications=self.publications,resources=self.resources,
                upload_ack=list(self.page.video._video_upload_samples),
                stalls={k:list(v.stall_events) for k,v in self.page.video_compositor._players.items()},
                followers={k:list(v.samples) for k,v in self.page.video_compositor._players.items()})
            for phase in dict.fromkeys(r['phase'] for r in self.rows):
                paints=[r['ms'] for r in self.paints if r['phase']==phase]
                gaps=[r['gap_ms'] for r in self.rows if r['phase']==phase]
                seeks=[r for r in self.seeks if r['phase']==phase]
                self.result['summary'][phase]={'paint_ms':distribution(paints),'gui_gap_ms':distribution(gaps),'seeks':len(seeks)}
                per_clip={}
                for key in {f['clip_id'] for f in self.frames if f['phase']==phase}:
                    frames=[f for f in self.frames if f['phase']==phase and f['clip_id']==key]
                    intervals=[(b['at']-a['at'])*1000 for a,b in zip(frames,frames[1:])]
                    per_clip[key]={'fps':(len(frames)-1)/(frames[-1]['at']-frames[0]['at']) if len(frames)>1 else 0,
                        'interval_ms':distribution(intervals),'lag_ms':distribution([f['requested']-f['pts'] for f in frames])}
                self.result['summary'][phase]['followers']=per_clip
                uploads=[r for r in self.page.video._video_upload_samples if r.get('audit_phase')==phase
                         and r['overlay_id']==0 and r.get('accepted') and r.get('applied_at')]
                intervals=[(b['applied_at']-a['applied_at'])*1000 for a,b in zip(uploads,uploads[1:])]
                self.result['summary'][phase]['upload_ack']={
                    'fps':(len(uploads)-1)/(uploads[-1]['applied_at']-uploads[0]['applied_at']) if len(uploads)>1 else 0,
                    'interval_ms':distribution(intervals),'total_ms':distribution([r['total_ms'] for r in uploads])}
                independent = {}
                for upload in uploads:
                    for clip,frame in upload.get('followers',{}).items():
                        identity=(frame.get('generation'),frame.get('epoch'),frame.get('pts'))
                        records=independent.setdefault(clip,[])
                        if not records or records[-1][1]!=identity:
                            records.append((upload['applied_at'],identity))
                self.result['summary'][phase]['distinct_pts_ack']={clip:{
                    'fps':(len(records)-1)/(records[-1][0]-records[0][0]) if len(records)>1 else 0,
                    'interval_ms':distribution([(b[0]-a[0])*1000 for a,b in zip(records,records[1:])])}
                    for clip,records in independent.items()}
            self.result['checks']['pan_no_seek']=not any(r['phase'] in ('pan','wheel','shift-wheel','zoom-pan') for r in self.seeks)
            (output/'long-project-acceptance.json').write_text(json.dumps(self.result,ensure_ascii=False,indent=2),encoding='utf8')
            window.close();QApplication.instance().quit()
    window._long_project_audit=Audit()
