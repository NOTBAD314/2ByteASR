"""Headed/frozen acceptance for timing gestures and subtitle foreground races."""
from __future__ import annotations
import json
import sys
import time


def start_live_edit_acceptance(window, output):
    import numpy as np
    from PySide6.QtCore import QObject, QTimer, Qt, QPoint, QPointF, QEvent
    from PySide6.QtGui import QImage, QMouseEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from .build_identity import load_build_identity
    from .studio_project import StudioCue
    from .selection_scope import SelectionScope

    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.page = window.studio_page
            self.results = dict(runtime='frozen' if getattr(sys,'frozen',False) else 'source',
                                build=vars(load_build_identity()), checks={}, timing=[], shadow=[])
            self.sequence = self.scenario()
            self.waiting = 0.
            self.started = time.perf_counter()
            self.timer = QTimer(self)
            self.timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.timer.setInterval(5)
            self.timer.timeout.connect(self.tick)
            self.timer.start()

        def tick(self):
            try:
                now=time.perf_counter()
                if now-self.started>180: raise TimeoutError('live edit audit exceeded 180 seconds')
                if callable(self.waiting):
                    if not self.waiting(): return
                elif now<self.waiting: return
                pending=next(self.sequence)
                self.waiting=pending if callable(pending) else time.perf_counter()+float(pending)
            except StopIteration: self.finish()
            except Exception:
                import traceback
                self.results['error']=traceback.format_exc()
                self.finish()

        def check(self,key,value):
            self.results['checks'][key]=bool(value)

        def mouse(self, widget, kind, point, modifiers=Qt.KeyboardModifier.NoModifier):
            point=QPointF(point)
            QApplication.sendEvent(widget,QMouseEvent(kind,point,QPointF(widget.mapToGlobal(point.toPoint())),
                Qt.MouseButton.NoButton if kind==QEvent.Type.MouseMove else Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,modifiers))

        def native(self,name):
            target=output/f'{name}.png'
            self.page.video.controller.screenshot_to_file(target)
            image=QImage(str(target)).convertToFormat(QImage.Format.Format_RGBA8888)
            arr=np.frombuffer(image.bits(),dtype=np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4]
            rgb=arr.reshape(image.height(),image.width(),4)[:,:,:3].copy()
            return rgb

        def scenario(self):
            page=self.page
            yield lambda: page.project is not None and page.video.controller is not None and page.video._startup_state=='READY'
            for track in page.project.video_tracks[1:]: track.enabled=False
            cue=page.project.cues[0]
            cue.start_ms,cue.end_ms,cue.text=1000,4000,'阴影与时间边界'
            page.project.cues.append(StudioCue('second',4300,5800,'第二条字幕',speaker_id='S02'))
            page.project.validate()
            page.cue_controller.model_changed()
            page._sync_video_compositor(2000)
            page._seek(2)
            yield .8
            page.select_cue('cue')
            tl=page.timeline
            tl.set_visible_window(0,8000); tl.snap_enabled=False
            yield .4
            for mode in ('move','left','right'):
                for zoom in (8000,6000):
                    tl.set_visible_window(300 if zoom==6000 else 0,zoom)
                    cue=page.project.cues[0]
                    times=(cue.start_ms,cue.end_ms)
                    x=tl._time_to_x(cue.start_ms if mode=='left' else cue.end_ms if mode=='right' else sum(times)/2)
                    y=tl._track_layout()[0][cue.speaker_id].center().y()
                    origin=QPointF(x,y)
                    undo=page.undo_stack.index()
                    ass=page._ass_generation
                    save=page._autosave_generation
                    self.mouse(tl,QEvent.Type.MouseButtonPress,origin)
                    yield .15
                    # Exclude preparation from steady pointer-frame timing, and
                    # report it separately rather than hiding setup latency.
                    for i in range(1,21):
                        point=origin+QPointF(i*3,0)
                        self.mouse(tl,QEvent.Type.MouseMove,point)
                        yield .006
                    value=tl._timing_preview.get(cue.id)
                    delta=tl._x_to_time(point.x())-tl._x_to_time(origin.x())
                    prefix=f'{mode}-{zoom}'
                    self.check(prefix+'-project-unchanged',(cue.start_ms,cue.end_ms)==times)
                    self.check(prefix+'-live-boundary',value is not None and
                        (value.end_ms-times[1] if mode=='right' else value.start_ms-times[0])==delta)
                    self.check(prefix+'-no-undo-save-ass',(page.undo_stack.index(),page._autosave_generation,page._ass_generation)==(undo,save,ass))
                    tl.grab().save(str(output/f'{prefix}-during.png'))
                    self.results['timing'].append(dict(case=prefix,frames=tl.timing_preview_metrics))
                    self.mouse(tl,QEvent.Type.MouseButtonRelease,point)
                    yield .35
                    self.check(prefix+'-one-undo',page.undo_stack.index()==undo+1)
                    page.undo_stack.undo()
                    yield .3
                    self.check(prefix+'-undo-restores',(page.project.cues[0].start_ms,page.project.cues[0].end_ms)==times)
            # A right edge crossing the paused playhead must hide the pixels
            # before release. Escape restores both bytes and foreground.
            tl.set_visible_window(0,6000); tl.snap_enabled=False
            cue=page.project.cues[0]
            origin=QPointF(tl._time_to_x(cue.end_ms),tl._track_layout()[0][cue.speaker_id].center().y())
            undo=page.undo_stack.index()
            self.native('timing-visible-before')
            self.mouse(tl,QEvent.Type.MouseButtonPress,origin)
            yield .2
            target=QPointF(tl._time_to_x(1500),origin.y())
            self.mouse(tl,QEvent.Type.MouseMove,target)
            yield .1
            hidden=self.native('timing-hidden-during')
            self.check('boundary-crossing-hides-before-release',int((hidden.min(axis=2)>225).sum())<50)
            QTest.keyClick(tl,Qt.Key.Key_Escape)
            yield .4
            restored=self.native('timing-cancel-restored')
            self.check('cancel-restores-visible-pixels',int((restored.min(axis=2)>225).sum())>100 and page.undo_stack.index()==undo)
            tl.set_selection_scope(SelectionScope.explicit({'cue','second'},'cue'))
            cue=page.project.cues[0]
            origin=QPointF(tl._time_to_x(2500),tl._track_layout()[0][cue.speaker_id].center().y())
            originals=[(c.start_ms,c.end_ms,c.speaker_id) for c in page.project.cues]
            self.mouse(tl,QEvent.Type.MouseButtonPress,origin)
            yield .1
            self.mouse(tl,QEvent.Type.MouseMove,origin+QPointF(30,0))
            yield .1
            self.check('multi-track-preview',len(tl._timing_preview)==2 and
                len({v.speaker_id for v in tl._timing_preview.values()})==2)
            self.mouse(tl,QEvent.Type.MouseButtonRelease,origin+QPointF(30,0))
            yield .3
            page.undo_stack.undo(); yield .3
            self.check('multi-track-undo',[(c.start_ms,c.end_ms,c.speaker_id) for c in page.project.cues]==originals)
            # Visible dark offset shadow over a flat real video makes any old
            # position/renderer alternation observable across complete frames.
            style=page.project.styles[0]
            style.shadow=12.; style.font_size=62.
            page.cue_controller.model_changed()
            page.select_cue('cue'); page._seek(2)
            page.position_edit_button.setChecked(True)
            yield .5
            overlay=page.position_overlay
            for iteration in range(20):
                if iteration==10:
                    for track in page.project.video_tracks[1:]:
                        track.enabled=True
                        for clip in track.clips: clip.transform.opacity=0.
                    page._sync_video_compositor(2000)
                    yield .3
                origin=overlay._subtitle_rect().center().toPoint()
                self.mouse(overlay,QEvent.Type.MouseButtonPress,origin,Qt.KeyboardModifier.AltModifier)
                yield .1
                target=origin+QPoint(22,-10)
                self.mouse(overlay,QEvent.Type.MouseMove,target,Qt.KeyboardModifier.AltModifier)
                yield .08
                self.mouse(overlay,QEvent.Type.MouseButtonRelease,target,Qt.KeyboardModifier.AltModifier)
                transition=[]
                for frame in range(6):
                    self.native(f'handoff-{iteration:02d}-{frame}')
                    transition.append(dict(wall=time.perf_counter(),visibility=page.subtitle_visibility_trace()))
                    yield .016
                self.results.setdefault('handoffs',[]).append(transition)
                frames=[]
                for frame in range(5):
                    frames.append(self.native(f'shadow-{iteration:02d}-{frame}'))
                    yield .025
                diffs=[int(np.count_nonzero(np.max(np.abs(f.astype(int)-frames[0].astype(int)),axis=2)>12)) for f in frames[1:]]
                self.results['shadow'].append(dict(iteration=iteration,differences=diffs,
                    owner=page.subtitle_visibility_trace()['foreground_owner']))
                self.check(f'shadow-{iteration:02d}-stable',max(diffs)<20)
                page.undo_stack.undo(); yield .18
                page.undo_stack.redo(); yield .18
                page.undo_stack.undo(); yield .18
                page._seek(2.2); yield .08
                page.video.set_paused(False)
                for frame in range(6):
                    self.native(f'playing-shadow-{iteration:02d}-{frame}')
                    yield .016
                page.video.set_paused(True); page._seek(2); yield .18
            window.grab().save(str(output/'live-edit-final.png'))

        def finish(self):
            self.timer.stop()
            self.page.close_page()
            (output/'live-edit-acceptance.json').write_text(json.dumps(self.results,ensure_ascii=False,indent=2),encoding='utf-8')
            window.hide()
            QTimer.singleShot(200,QApplication.instance().quit)
    window._acceptance_audit=Audit()
