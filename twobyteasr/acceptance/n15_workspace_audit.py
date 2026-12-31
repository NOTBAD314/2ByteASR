"""Fixed, opt-in N15 workspace verification. The real launcher supplies the window.
No external code, endpoint, path list or command is accepted by this hook.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

from twobyteasr.acceptance.studio_acceptance_audit import audit_directory, require
from twobyteasr.acceptance.n15_product_audit import Session as WindowSession

_FAULT = None
_STEPS = ('recovered', 'vertical', 'smart', 'ranges', 'resumed', 'rough')


def _scope(output):
    from twobyteasr.test_isolation import require_isolated_paths
    path = Path(output)
    require(os.environ.get('TWOBYTEASR_ACCEPTANCE_SCENARIO') == 'n15-workspace')
    require(os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1')
    require(path.is_absolute() and path == path.resolve() == audit_directory())
    require(path.parent.name == 'rust7' and path.parent.parent.name == 'tmp')
    require(path == Path(os.environ['TWOBYTE_UNIFIED_HOME']))
    require(path == Path(os.environ['TWOBYTEASR_RC1_AUDIT_ROOT']))
    require(os.environ.get('TWOBYTEASR_DISABLE_UPDATE_CHECK') == '1')
    require(os.environ.get('TWOBYTEASR_N15_PHASE') in _STEPS)
    require(re.fullmatch(r'n15[a-z0-9-]{1,40}', path.name), 'Unexpected audit profile')
    require(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']) == path / 'case.2byteproj')
    for name in ('.rc1-verification', 'case.2byteproj', 'pulse.mp4', '.synthetic-n15'):
        target = path / name
        require(target.is_file() and target.resolve() == target and target.stat().st_nlink == 1, name)
    require((path / '.rc1-verification').read_bytes() == b'isolated')
    require((path / '.synthetic-n15').read_bytes() == b'fixed synthetic Studio acceptance')
    require(hashlib.sha256((path / 'pulse.mp4').read_bytes()).hexdigest()
            == '1e2452d4d6ddc378241dbcb6d7acb51748dd15f13b19d755c1a4f679fc57863f')
    require(all(p.resolve().is_relative_to(path)
                for p in require_isolated_paths('N15', emit=lambda *_: None).values()))
    user = ctypes.windll.user32
    user.GetThreadDesktop.restype = wintypes.HANDLE
    user.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, wintypes.INT, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD]
    current = ctypes.create_unicode_buffer(160)
    h = user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
    require(user.GetUserObjectInformationW(h, 2, current, ctypes.sizeof(current), None), 'desktop')
    require(current.value == os.environ['DESK_NAME'] and re.fullmatch('N15C-[0-9]+-[a-z0-9-]+', current.value))
    return path


def prepare(output):
    """Keep the actual isolated settings, recent files, backups and recovery state across launches."""
    global _FAULT
    path = _scope(output)
    from twobyteasr.acceptance.blank_project_audit import install_offline_guards
    install_offline_guards()
    _FAULT = (path / ('fault-%d.log' % os.getpid())).open('xb')
    faulthandler.enable(file=_FAULT, all_threads=True)


class Session(WindowSession):
    def __init__(self, window, out):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        self.app, self.w = QApplication.instance(), window
        self.qt, self.test = Qt, QTest
        self.out = _scope(out)
        self.phase = os.environ['TWOBYTEASR_N15_PHASE']
        self.started = time.perf_counter()
        self.result = self.out / ('observed-%s-%d' % (self.phase, os.getpid()))
        self.result.mkdir()
        require(self.app.platformName() == 'windows' and window.isVisible(), 'real window required')
        require(Path(QSettings('2ByteASR', 'studio').fileName()).resolve().is_relative_to(self.out))
        self.log('launch', exe=sys.executable, pid=os.getpid(), title=window.windowTitle(),
                 frozen=bool(getattr(sys, 'frozen', False)), desktop=os.environ['DESK_NAME'],
                 qt=self.app.platformName(), dpi=window.devicePixelRatioF(),
                 to_home_ms=round((time.time() - float(os.environ['TWOBYTEASR_RC_START'])) * 1000, 2))

    def recovered(self):
        from twobyteasr.projects.studio_project import load_project, save_autosave, recovery_points, load_recovery_point
        from twobyteasr.app.application_settings import effective_recovery_policy
        p = self.p
        path = self.out/'case.2byteproj'
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        model = load_project(path)
        base = self.signature(model)
        require(len(base['cues'])==5 and not recovery_points(model.project_id,path),'unrelated recovery point')
        require(effective_recovery_policy(p._studio_preferences())=='auto','use the default real automatic recovery')
        # This private input models a newer recovery point from a previous session.
        model.cues[0].text='自动保存中的合成样本'
        draft=self.signature(model)
        newer=save_autosave(model,path)
        require(newer.resolve()==newer and newer.is_relative_to(self.out))
        require(hashlib.sha256(path.read_bytes()).hexdigest()==before and self.signature(load_recovery_point(newer,path))==draft)
        self.log('seeded_recovery',source=path,source_hash=before,newer=newer,draft=draft)
        self.open_case()
        require(self.signature(p.project)==draft and self.signature(load_project(path))==base,'recovered before explicit save')
        require(hashlib.sha256(path.read_bytes()).hexdigest()==before,'delivery must not silently overwrite')
        self.shot('04-restored')
        first=self.save()
        require(self.signature(first)==draft)
        after_first=hashlib.sha256(path.read_bytes()).hexdigest()
        require(after_first!=before,'formal save')
        p.select_cue('m1')
        p.cue_controller.set_text('m1','继续编辑后保留第二句')
        self.wait(lambda:p.project.cues[1].text=='继续编辑后保留第二句','second edit')
        second=self.signature(p.project)
        def saved_only():
            return '恢复点' in p.save_state.text() and '失败' not in p.save_state.text() and not p._autosave_worker_running
        self.wait(saved_only,'normal UI automatic checkpoint',46)
        points=recovery_points(p.project.project_id,path)
        require(points,'automatic point')
        newest=max(points,key=lambda p:p.stat().st_mtime_ns)
        require(newest.resolve()==newest and newest.is_relative_to(self.out))
        require(self.signature(load_recovery_point(newest,path))==second,'read back fresh recovery')
        require(self.signature(load_project(path))==draft and hashlib.sha256(path.read_bytes()).hexdigest()==after_first,
                'editing an autosave mutated the commit')
        self.shot('05-next-checkpoint')
        self.log('real_recovery_point',recovery=newest,sha256=hashlib.sha256(newest.read_bytes()).hexdigest(),
                 visible=p.save_state.text(),formal=after_first)
        written=self.save()
        require(self.signature(written)==second and len(second['audio'])==2)
        with (self.out/'edit-saved.json').open('x',encoding='utf8')as f:
            json.dump(dict(project=str(path),project_id=written.project_id,signature=second),f,ensure_ascii=False)
        self.log('formal_recovery_save',expected=second)

    def vertical(self):
        import av
        from twobyteasr.studio.project_canvas import canvas_size
        p=self.p
        self.open_case()
        self.seek(1800)
        initial=self.signature(p.project)
        baseline=canvas_size(p.project)
        index=p.undo_stack.index()
        require(baseline and baseline[0]>baseline[1],'landscape starting point')
        self.reveal(p.canvas_layout_button)
        self.shot('04-landscape')
        self.click(p.canvas_layout_button)
        self.wait(lambda:p.undo_stack.index()!=index,'one-click 9:16',8)
        self.settle(450)
        require(p.undo_stack.index()==index+1 and tuple(canvas_size(p.project))==(1080,1920),'vertical canvas')
        require(self.signature(p.project)==initial,'reframe drifted text or timings')
        self.shot('05-portrait')
        self.key(self.qt.Key_Z,self.qt.ControlModifier)
        self.wait(lambda:p.undo_stack.index()==index and canvas_size(p.project)==baseline,'undo reframe')
        self.key(self.qt.Key_Y,self.qt.ControlModifier)
        self.wait(lambda:p.undo_stack.index()==index+1 and tuple(canvas_size(p.project))==(1080,1920),'redo reframe')
        self.settle(230)
        data=self.save()
        require(tuple(canvas_size(data))==(1080,1920)and self.signature(data)==initial,'saved canvas')
        self.log('portrait',original=baseline,export=canvas_size(data),status=p.save_state.text(),
                 fallback_info=p.project.studio_state.get('portrait_canvas'))
        target,_=self.movie('06-portrait',incremental=False)
        with av.open(str(target)) as movie:
            video=movie.streams.video[0]
            shape=video.width,video.height
            count=0
            for i,f in enumerate(movie.decode(video=0)):
                require(f.pts*f.time_base*30==i and (f.width,f.height)==shape,'portrait cadence')
                count+=1
            self.log('portrait_decoded',dimensions=shape,frames=count,audio=len(movie.streams.audio))
            require(count==600 and shape[0]*16==shape[1]*9 and len(movie.streams.audio)==1,'bad portrait export')

    def smart(self):
        from twobyteasr.studio.caption_search import program,shared
        p=self.p
        self.open_case()
        file=program()
        require(file and file.resolve()==file and file.is_file(),'missing search helper')
        if getattr(sys,'frozen',False):
            require(file==Path(sys.executable).parent/'native/subsearch.exe','outside bundle')
        original=self.signature(p.project)
        base=p.undo_stack.index()
        dialog=None
        try:
            self.key(self.qt.Key_F,self.qt.ControlModifier)
            self.wait(lambda:getattr(p,'_find_dialog',None) and p._find_dialog.isVisible(),'Ctrl+F',6)
            dialog=p._find_dialog
            self.settle(400)
            self.reveal(dialog.smart_box)
            require(not dialog.smart_box.isChecked(),'smart mode must be opt-in')
            dialog.find_edit.setText('迪莫')
            dialog.replace_edit.setText('迪摩')
            def hits():
                return [([hit.original for hit in row],dialog.preview.item(i).checkState()==self.qt.Checked)
                        for i,row in enumerate(dialog._preview_row_hits)]
            def ready():
                return not dialog._search_timer.isActive()and not dialog._search_pending
            self.wait(lambda: ready() and len(hits())==2,'two exact hits',14)
            self.settle(180)
            require(hits()==[(['迪莫'],True),(['迪莫'],True)],'exact matches only')
            self.shot('04-exact',dialog)
            self.click(dialog.smart_box)
            self.wait(lambda: ready()and len(hits())==4,'phonetic matches',12)
            values=hits()
            self.log('smart_hits',selected=values,note=dialog.smart_note.text())
            require(sorted(values)==sorted([(['迪莫'],True),(['迪莫'],True),(['底墨'],False),(['底墨'],False)]),
                    'unsafe default selection')
            self.shot('05-smart',dialog)
            client=shared()._client
            require(client and client._process.poll() is None and client.hello['contract']=='subtitle-search/1')
            self.log('lookup_process',exe=file,sha256=hashlib.sha256(file.read_bytes()).hexdigest(),contract=client.hello,pid=client._process.pid)
            require(self.signature(p.project)==original and p.undo_stack.index()==base,'search must not edit')
            self.reveal(dialog.all_button)
            self.click(dialog.all_button)
            self.wait(lambda:p.undo_stack.index()==base+1,'exact replacement accepted')
            self.settle(300)
        finally:
            if dialog and dialog.isVisible():
                dialog.reject()
                self.settle(340)
        edited=self.signature(p.project)
        require([r[3]for r in edited['cues']]==[r[3].replace('迪莫','迪摩')for r in original['cues']],'unchecked hits changed')
        self.roundtrip(original,edited,base,'replace checked exact hits only',retain=True)
        require(self.signature(self.save())==edited)
        self.shot('06-verified')

    def ranges(self, resume):
        """One refused film, retry A, cancel B, then re-open the program and resume B."""
        import av
        from PySide6.QtGui import QImage
        p=self.p
        path=self.open_case()
        if not resume:
            self.save()
        ranges=((0,4000,1000),(8000,20000,10000))
        folder=self.out/'film-deliveries'
        blocked=self.out/'occupied-outbox'
        handover=self.out/'handover.json'
        original=hashlib.sha256(path.read_bytes()).hexdigest()
        if not resume:
            folder.mkdir()
            with blocked.open('xb')as f:
                f.write(b'occupied synthetic destination')
        require(folder.resolve()==folder and blocked.resolve()==blocked and folder.is_dir() and
                blocked.is_file()and blocked.read_bytes()==b'occupied synthetic destination','private paths')
        self.click(p.studio_render_button)
        self.wait(lambda:p.export_workspace is not None and p.export_workspace.isVisible(),'workspace',26)
        w=p.export_workspace
        self.wait(lambda:w._preflight is None or w._preflight.ready or w._preflight.error,'check encoder',35)
        require(w._preflight is None or w._preflight.ready,'engine')
        def select(field,value):
            ix=field.findData(value)
            require(ix>=0,'missing option '+value)
            field.setCurrentIndex(ix)
        select(w.delivery_mode,'full')
        select(w.extension,'mp4')
        select(w.audio,'aac')
        w.fps.setCurrentIndex(next(i for i in range(w.fps.count()) if float(w.fps.itemData(i) or 0)==30.))
        self.wait(lambda:w.encoder.findData('libx264')>=0,'codec',15)
        select(w.encoder,'libx264')
        select(w.encoder_preset,'balanced')
        w.burn_captions.setChecked(True)
        w.incremental.setChecked(True)
        w.gop.setValue(60)
        self.settle(420)
        def enter(directory):
            w.directory.setText(str(directory))
            self.settle(260)
            self.reveal(w.outputs_button)
            self.click(w.outputs_button)
            self.wait(lambda:getattr(w,'outputs_panel',None)and w.outputs_panel.isVisible(),'output list',8)
            panel=w.outputs_panel
            self.settle(380)
            require(Path(panel.options[1])==directory,'not the requested folder')
            return panel
        def close_panel(panel):
            self.click(panel.return_button)
            self.wait(lambda:w.outputs_panel is None,'exit film list')
        def add(panel,i):
            prior=len(panel.book.ids)
            self.click(panel.buttons['新增'])
            self.settle(360)
            require(len(panel.book.ids)==prior+1,'new cut article')
            key=panel.book.active
            for field,value in zip(('start','end','cover'),ranges[i]):
                panel.fields[field].setValue(value)
            self.click(panel.buttons['应用设置'])
            self.settle(260)
            state=panel.book.settings(key)
            require(tuple(state[k]for k in ('start','end','cover'))==ranges[i]and state['audio'] and
                    state['width']==640 and state['height']==360,'source ranges')
            expected=['m0'] if not i else ['m2','m3','m4']
            listed=[panel.cues.itemData(index)for index in range(panel.cues.count())]
            self.log('film_assignment',film=key,settings=state,cues=listed)
            require(listed==expected,'wrong listed captions')
            return key
        def submit(panel,action,stop=None):
            self.reveal(panel.buttons[action])
            self.click(panel.buttons[action])
            self.wait(lambda:panel.worker is not None,'worker',5)
            start=time.monotonic()
            request=None
            while panel.worker is not None:
                if stop and not request:
                    delivery=panel.options[2]
                    jid=delivery.current_job
                    rec=panel.book.receipt(stop)
                    if jid and rec['job_id']==jid and rec['status']=='running':
                        live=next((q for q in delivery.queue.summaries()if q['id']==jid and q['status']=='Rendering'),None)
                        if live:
                            require(Path(live['output_path']).parent.name.startswith(stop+'-'),'wrong film')
                            self.click(panel.cancel_one)
                            request=jid
                            self.log('explicit_stop',film=stop,job=jid)
                if time.monotonic()-start>141:
                    self.click(panel.cancel)
                    self.wait(lambda:panel.worker is None,'cancel entire trial',20)
                    raise TimeoutError('two-range batch')
                tick=time.monotonic()+(.013 if stop and not request else .080)
                while time.monotonic()<tick:
                    self.app.processEvents()
                    time.sleep(.004)
            self.settle(230)
            self.log('range_status',action=action,stop=request,receipts=[panel.book.receipt(k)for k in panel.book.ids])
            require(not stop or request,'cancel missed the active job')
        def proof(panel,key,i):
            item=panel.book.receipt(key)
            require(item['status']=='done',str(item.get('issues'))[:360])
            movie=Path(item['output'])
            image=movie.with_suffix('.cover.png')
            require(movie.parent.name.startswith(key+'-') and movie.is_relative_to(folder) and
                    all(f.resolve()==f and f.is_file() and f.stat().st_size for f in (movie,image)),'film files')
            left,right,moment=ranges[i]
            count=0
            with av.open(str(movie))as stream:
                require(len(stream.streams.audio)==1 and len(stream.streams.video)==1)
                for frame in stream.decode(video=0):
                    require(frame.pts*frame.time_base*30==count and frame.width==640 and frame.height==360,'movie frame')
                    count+=1
            require(count==(right-left)*30//1000,'range duration')
            cover=QImage(str(image))
            require(not cover.isNull()and cover.width()==640 and cover.height()==360)
            mark=sum(int(cover.pixelColor(33+32*k,98).red()>141)<<k for k in range(10))
            require(mark==moment*30//1000,'cover belongs to different source frame')
            return dict(name=key,path=str(movie),movie=hashlib.sha256(movie.read_bytes()).hexdigest(),
                        mtime=movie.stat().st_mtime_ns,cover=hashlib.sha256(image.read_bytes()).hexdigest(),
                        cover_mtime=image.stat().st_mtime_ns,cover_frame=mark,frames=count,attempt=item['attempts'],
                        job=item['job_id'],start=left,end=right)
        if not resume:
            panel=enter(blocked)
            require(not panel.book.ids,'preexisting batch')
            first=add(panel,0)
            submit(panel,'批次交付')
            denied=panel.book.receipt(first)
            require(denied['status']=='failed' and denied['attempts']==1 and not denied['output']and
                    not denied['job_id']and any(e['code']=='delivery' for e in denied['issues']),'safe refusal')
            self.shot('04-contained-failure')
            close_panel(panel)
            panel=enter(folder)
            require(panel.book.active==first and panel.book.receipt(first)==denied,'failure receipt')
            submit(panel,'重试此片')
            kept=proof(panel,first,0)
            require(kept['attempt']==2)
            self.shot('05-repaired-output')
            other=add(panel,1)
            require(first!=other)
            submit(panel,'批次交付',stop=other)
            cancelled=panel.book.receipt(other)
            require(proof(panel,first,0)==kept and cancelled['status']=='cancelled'and
                    cancelled['attempts']==1 and cancelled['job_id'] and not cancelled['output'],'wrong interrupted state')
            self.shot('06-queued-for-resume')
            with handover.open('x',encoding='utf8')as f:
                json.dump(dict(a=kept,b=cancelled,key=other,origin=original,pid=os.getpid()),f,ensure_ascii=False)
            self.log('interrupted',a=kept,b=cancelled)
        else:
            require(handover.resolve()==handover)
            state=json.loads(handover.read_bytes())
            panel=enter(folder)
            first=state['a']['name']
            other=state['key']
            require(state['pid']!=os.getpid()and original==state['origin'],'second process required')
            require(list(panel.book.ids)==[first,other] and panel.book.receipt(other)==state['b'] and
                    proof(panel,first,0)==state['a'],'lost or rewritten member on reopen')
            self.shot('07-reopened-queue')
            panel.films.setCurrentRow(1)
            self.settle(340)
            require(panel.book.active==other)
            submit(panel,'重试此片')
            retained=proof(panel,first,0)
            done=proof(panel,other,1)
            require(retained==state['a'] and done['attempt']==2 and done['job']==state['b']['job_id']
                    and done['movie']!=retained['movie'] and done['cover']!=retained['cover'],'delivery changed')
            self.log('resumed',a=retained,b=done)
            self.shot('08-two-distinct-outputs')
        require(blocked.read_bytes()==b'occupied synthetic destination','occupied path changed')
        close_panel(panel)
        w._back()
        self.settle(350)
        require(hashlib.sha256(path.read_bytes()).hexdigest()==original,'delivery rewrote the source file')

    def rough(self):
        """Offline edit-decision fixture only. Playback and media identity are exercised in other phases."""
        import gc
        from twobyteasr.projects.studio_project import load_project
        from twobyteasr.studio.ai_rough_cut import get_rough_cut_marks
        from twobyteasr.studio import studio_cut_flow as flow
        paths=(self.out/'first.2byteproj',self.out/'second.2byteproj')
        hashes=('8fcc2327f9abce815b037a90472a4b03d04b9f518065a6142b645fff9077716e',
                '871353f405687e5a397cc24af930034ff7890e3fe0f1599c55786867de7bf090')
        def digest(path):
            require(path.is_file() and path.resolve()==path and path.is_relative_to(self.out) and
                    path.stat().st_nlink==1, 'rough-cut fixture')
            return hashlib.sha256(path.read_bytes()).hexdigest()
        require(all(digest(path)==h for path,h in zip(paths,hashes)))
        p=self.p
        def marks(doc):
            return sorted(k for k,r in get_rough_cut_marks(doc).items() if r.get('keep') is False)
        def rows(doc):
            return [(r.id,r.start_ms,r.end_ms,r.text) for r in doc.cues]
        def open_at(slot):
            ready=[]
            file=paths[slot]
            p.open_project(file,on_ready=lambda:ready.append(True))
            self.wait(lambda:ready and p.project and p.project_path and
                      Path(p.project_path)==file,'open notes project',40)
            self.project()
            p._open_clip_assistant()
            panel=p.highlight_panel
            panel.set_tool('rough')
            pane=panel.cut_panel
            flow.refresh(p)
            self.wait(lambda:pane.isVisible()and pane.context_button.isVisible(),'rough-cut panel')
            self.settle(180)
            self.log('rough_project',offline_fixture=True,slot=slot,id=p.project.project_id,
                     marks=marks(p.project),shown=pane.context_button.isVisible())
            return pane
        pane=open_at(0)
        draft=rows(p.project)
        source=p.project.project_id
        initial=marks(p.project)
        require(len(draft)==159 and initial==['c0039','c0056'])
        self.click(pane.context_button)
        box=pane.reminders
        self.wait(lambda:box.isVisible()and box._job is None and len(box.rows)==2,'two reminders')
        require(marks(p.project)==initial and box._ai is None,'no implicit action')
        self.shot('04-reminders')
        first=box.row_widgets[0].keep
        pane.context_scroll.ensureWidgetVisible(first)
        self.settle(180)
        index=p.undo_stack.index()
        self.click(first)
        self.wait(lambda:marks(p.project)==['c0056'],'keep first mark')
        require(p.undo_stack.index()==index+1 and rows(p.project)==draft)
        self.key(self.qt.Key_Z,self.qt.ControlModifier)
        self.wait(lambda:marks(p.project)==initial and p.undo_stack.index()==index,'undo decision')
        self.key(self.qt.Key_Y,self.qt.ControlModifier)
        self.wait(lambda:marks(p.project)==['c0056'] and p.undo_stack.index()==index+1,'redo decision')
        self.shot('05-kept')
        written=self.save()
        require(rows(written)==draft and marks(written)==['c0056'])
        saved=digest(paths[0])
        second=open_at(1)
        require(p.project.project_id!=source and p.project.cues[0].text=='工程乙')
        require(not second.context_button.isChecked(),'stale context')
        self.click(second.context_button)
        self.wait(lambda:second.reminders._job is not None or second.reminders.rows,'new context')
        task=second.reminders._job
        if task is not None:
            task.cancel()
        gc.collect()
        back=open_at(0)
        if task is not None:
            self.wait(lambda:not task.thread.is_alive(),'cancelled analysis',20)
        self.click(back.context_button)
        self.wait(lambda:back.reminders._job is None and len(back.reminders.rows)==1,'first project again')
        gc.collect()
        self.settle(370)
        require(p.project.project_id==source and rows(p.project)==draft and marks(p.project)==['c0056'])
        require(digest(paths[1])==hashes[1] and digest(paths[0])==saved,'cross-document change')
        require(rows(load_project(paths[0]))==draft)
        self.log('rough_reopened',offline_fixture=True,chosen=marks(p.project),count=len(draft),cancel_requested=task is not None,
                 running=bool(task and task.thread.is_alive()),source_sha256=saved,second_sha256=hashes[1])
        require(all(set(row.cue_ids) <= {'c0056'} for row in back.reminders.rows),'cross-project reminders')
        self.shot('06-rough-reopen')

    def work(self):
        self.preview_failures = []
        self.hub()
        self.p._set_volume(0)
        self.p.audio_engine.set_output_suppressed(True)
        if self.phase == 'recovered':
            self.recovered()
        elif self.phase == 'vertical':
            self.vertical()
        elif self.phase == 'smart':
            self.smart()
        elif self.phase == 'rough':
            self.rough()
        elif self.phase in ('ranges','resumed'):
            self.ranges(self.phase=='resumed')
        else:
            raise ValueError('Unregistered operation')


def start(window, output):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    session = Session(window, output)
    dialogs = []
    def monitor():
        widget = QApplication.activeModalWidget()
        if not isinstance(widget, QDialog) or not widget.isVisible() or widget in dialogs:
            return
        if type(widget).__name__ == getattr(session, 'allowed_dialog', None):
            return
        dialogs.append(widget)
        session.log('unexpected_modal', title=widget.windowTitle(), kind=type(widget).__name__,
                    text=widget.text()[:380] if isinstance(widget, QMessageBox) else '')
        widget.grab().save(str(session.result / ('modal-%d.png' % len(dialogs))))
        widget.reject()
    timer = QTimer(window)
    timer.timeout.connect(monitor)
    timer.start(400)
    ok = False
    try:
        session.work()
        require(not dialogs, 'unexpected modal during operation')
        require(not session.preview_failures, 'ASS update failed: ' + str(session.preview_failures))
        session.log('preview_checked', errors=0)
        ok = True
    except Exception:
        session.log('failure', detail=traceback.format_exc()[-2500:])
        try:
            p = getattr(session,'p',None)
            if p is not None and p.project and not p.undo_stack.isClean() and p.save_button.isVisible():
                session.save()
        except Exception:
            session.log('failed_fixture_cleanup',error=traceback.format_exc()[-390:])
        if window.isVisible():
            try:
                session.shot('failed')
            except Exception:
                session.log('capture_failed', detail=traceback.format_exc()[-550:])
    finally:
        if not ok and session.phase in ('ranges','resumed'):
            workspace=getattr(session.p,'export_workspace', None)
            panel=getattr(workspace,'outputs_panel',None)
            if panel is not None and panel.worker is None:
                try:
                    if panel._dirty():
                        panel.buttons['放弃修改'].click()
                    panel.return_button.click()
                    workspace._back()
                    session.settle(360)
                except Exception:
                    session.log('cleanup_report',error=traceback.format_exc()[-320:])
        timer.stop()
        session.log('close_requested', passed=ok)
        window.result_exit_code = 0 if ok else 2
        window.close()

