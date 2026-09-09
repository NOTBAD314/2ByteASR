"""Real Qt/mpv/browser evidence for source and the same frozen entry point."""
from pathlib import Path
import time,json,traceback,statistics,os


def start_web_clock_acceptance(window, output: Path):
    from PySide6.QtCore import QObject,QTimer,Qt,QPointF,QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from .build_identity import load_build_identity
    from .web_theme import builtin_web_themes
    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.page=window.studio_page
            self.result={'build':vars(load_build_identity()),'checks':{},'publishes':[],'operations':[]}
            self.start=time.monotonic();self.wait=0;self.sequence=self.run()
            self.timer=QTimer(self);self.timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.timer.timeout.connect(self.tick);self.timer.start(5)
        def tick(self):
            try:
                if time.monotonic()-self.start>150:raise TimeoutError('web clock audit deadline')
                if callable(self.wait):
                    if not self.wait():return
                elif time.monotonic()<self.wait:return
                value=next(self.sequence)
                self.wait=value if callable(value) else time.monotonic()+value
            except StopIteration:self.finish()
            except Exception:self.result['error']=traceback.format_exc();self.finish()
        def check(self,key,value):self.result['checks'][key]=bool(value)
        def run(self):
            page=self.page
            yield lambda: page.project is not None and page.video._startup_state=='READY'
            for track in page.project.video_tracks[1:]:track.enabled=False
            cue=page.project.cues[0];cue.start_ms=500;cue.end_ms=5500
            if os.environ.get('TWOBYTEASR_WEB_CLOCK_ORIGINAL')!='1':
                cue.text='跳过几个条件'
            self.result['continuous_sample_text']=cue.text
            theme=page.project.style_recipes.get(cue.style_id,{}).get('webTheme') or builtin_web_themes()['balatro-joker'].to_dict()
            page.cue_controller.model_changed();page.select_cue(cue.id)
            page._seek(1.7);yield .3
            original=page._publish_web_live_frame
            web_started=False
            def publish(*args,**kwargs):
                nonlocal web_started
                web_started=True
                t=time.perf_counter();original(*args,**kwargs)
                self.result['publishes'].append({'wall':time.perf_counter(),'ms':(time.perf_counter()-t)*1000,
                    'cue_ms':args[1],'owner':page.subtitle_visibility_trace()['foreground_owner']})
            page._publish_web_live_frame=publish
            native_events=[]
            record_applied=page.video.controller._record_visual_applied
            def recorded(target,visible):
                record_applied(target,visible)
                if web_started and target==1 and visible:native_events.append(time.perf_counter())
            page.video.controller._record_visual_applied=recorded
            t=time.perf_counter();page._apply_web_theme(cue.id,theme)
            yield lambda: bool(native_events)
            self.result['cold_first_ms']=(native_events[0]-t)*1000
            yield .25
            self.check('web-owner-paused',page.subtitle_visibility_trace()['foreground_owner']=='advanced_live')
            page.video.controller.screenshot_to_file(output/'web-native-paused.png')
            window.grab().save(str(output/'web-studio-paused.png'))
            # No capture calls during throughput windows: native screenshot
            # synchronization itself changes scheduling and cannot measure FPS.
            self.result['rates']=[]
            for rate in (1.,2.):
                page.video.set_paused(True);page._seek(.6);yield .2
                page.video.set_speed(rate)
                before=len(self.result['publishes']);native_before=len(page.video.web_publication_metrics)
                t=time.perf_counter();page.video.set_paused(False)
                yield 1.7
                page.video.set_paused(True)
                frames=self.result['publishes'][before:]
                intervals=[(b['wall']-a['wall'])*1000 for a,b in zip(frames,frames[1:])]
                self.result['rates'].append({'rate':rate,'frames':len(frames),
                    'first_ms':(frames[0]['wall']-t)*1000 if frames else None,
                    'p95_ms':statistics.quantiles(intervals,n=100)[94] if len(intervals)>1 else None,
                    'max_ms':max(intervals,default=0)})
                applied=[x for x in list(page.video.web_publication_metrics)[native_before:] if x['applied']]
                gaps=[(b['wall']-a['wall'])*1000 for a,b in zip(applied,applied[1:])]
                self.result['rates'][-1]['native_applied']={'frames':len(applied),
                    'p95_ms':statistics.quantiles(gaps,n=100)[94] if len(gaps)>1 else None,
                    'max_ms':max(gaps,default=0)}
                self.check(f'frames-{rate}',len(frames)>=30)
            page.video.set_speed(1.)
            for i in range(30):
                page.video.set_paused(True)
                before=len(self.result['publishes']);t=time.perf_counter()
                if i%5==0:
                    cue.text='第'+str(i)+'次换字与时长';cue.end_ms=5200+(i%2)*300
                    page.cue_controller.model_changed();page._schedule_advanced_preview(page.project.style_recipes[cue.style_id],force=True)
                page._seek(.7+(i*137%3200)/1000)
                yield lambda: len(self.result['publishes'])>before
                self.result['operations'].append({'index':i,'response_ms':(time.perf_counter()-t)*1000,
                    'owner':page.subtitle_visibility_trace()['foreground_owner']})
                if i%5==0:page.video.controller.screenshot_to_file(output/f'web-operation-{i}.png')
                yield .015
            worker=page._web_live_worker
            self.result['worker_metrics']=list(worker.metrics)
            self.result['native_publication_metrics']=list(page.video.web_publication_metrics)
            self.check('same-page-cue-swaps',sum(x['phase']=='page_load' for x in worker.metrics)==1)
            self.check('no-runtime-errors',not any(x['phase']=='error' for x in worker.metrics))
            # A live HTML cue keeps its real page during a timeline resize.
            page._seek(2.);yield .2
            tl=page.timeline;tl.set_visible_window(0,6000);tl.snap_enabled=False
            cue=page.project.cues[0]
            origin=QPointF(tl._time_to_x(cue.end_ms),tl._track_layout()[0][cue.speaker_id].center().y())
            def mouse(kind,point):
                QApplication.sendEvent(tl,QMouseEvent(kind,point,QPointF(tl.mapToGlobal(point.toPoint())),
                    Qt.MouseButton.LeftButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier))
            mouse(QEvent.Type.MouseButtonPress,origin);yield .08
            target=QPointF(tl._time_to_x(1500),origin.y())
            mouse(QEvent.Type.MouseMove,target);yield .15
            self.check('web-timing-hides-at-temporary-boundary',page.subtitle_visibility_trace()['foreground_owner']=='none')
            QTest.keyClick(tl,Qt.Key.Key_Escape);yield .3
            self.check('web-timing-cancel-restores-owner',page.subtitle_visibility_trace()['foreground_owner']=='advanced_live')
            mouse(QEvent.Type.MouseButtonPress,origin);yield .08
            target=QPointF(tl._time_to_x(4500),origin.y())
            mouse(QEvent.Type.MouseMove,target);yield .15
            self.check('web-timing-retains-page',page._web_live_worker is worker and worker._strip_span_ms==4000.)
            QTest.keyClick(tl,Qt.Key.Key_Escape);yield .2
            for track in page.project.video_tracks[1:]:track.enabled=True
            page._sync_video_compositor(page.timeline.playhead_ms);yield .3
            page.video.controller.screenshot_to_file(output/'web-with-4by3-native.png')
            self.result['geometry']={'video_widget':page.video.rect().getRect(),
                'browser_viewport':[worker._width,worker._height],
                'composition':page.video_compositor.geometry().getRect(),
                'theme_canvas':page.advanced_cue_overlay.geometry().getRect()}
            self.check('multi-track-owner',page.subtitle_visibility_trace()['foreground_owner']=='advanced_live')
        def finish(self):
            self.timer.stop();self.page.close_page()
            (output/'web-clock-acceptance.json').write_text(json.dumps(self.result,ensure_ascii=False,indent=2),encoding='utf-8')
            window.hide();QTimer.singleShot(200,QApplication.instance().quit)
    window._acceptance_audit=Audit()
