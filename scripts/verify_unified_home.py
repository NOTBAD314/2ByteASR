"""Drive real quick_start -> main window -> shelf -> full Studio, isolated only."""
import json
import os
from pathlib import Path
import runpy
import sys
import threading
import time
import traceback
import faulthandler

from unified_sandbox import ROOT,TREE
home=Path(os.environ['TWOBYTE_UNIFIED_HOME'])
assert (home/f'roots-{os.getpid()}.json').is_file()
if __name__=='__main__' and os.name=='nt':
    # The harness itself owns the Job handle. The last handle closes on exit,
    # even if quick_start uses TerminateProcess during native shutdown.
    import win32api, win32job
    job=win32job.CreateJobObject(None,'')
    info=win32job.JobObjectExtendedLimitInformation
    limits=win32job.QueryInformationJobObject(job,info)
    limits['BasicLimitInformation']['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job,info,limits)
    win32job.AssignProcessToJobObject(job,win32api.GetCurrentProcess())
faults=(home/'faults.log').open('w')
faulthandler.enable(file=faults)
short='--short' in sys.argv
feature='--s6-full' in sys.argv
interaction='--s6-interaction' in sys.argv
if interaction and (feature or short or '--listen' in sys.argv or '--reopen-run' in sys.argv):
    raise ValueError('Interactive audit cannot start an export or reopen an earlier profile')
if feature:
    if short or '--listen' in sys.argv or '--reopen-run' in sys.argv:
        raise RuntimeError('Incompatible verification options')
    assert Path(os.environ['2BYTEASR_INSTALL_ROOT'],'renderer','prebuilt-export').is_dir()
listening='--listen' in sys.argv
inspect='--wave' in sys.argv
reopen='--reopen-run' in sys.argv
os.environ.update(TWOBYTE_UNIFIED_STUDIO='1',TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                  TWOBYTEASR_MPV=str(ROOT/'tools/mpv/mpv.exe'),TUBAI_JOURNAL_MODE='native')
from twobyteasr.app.settings_profile import configure_gui_settings_profile
configure_gui_settings_profile()
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEventLoop,QTimer,QSettings
from twobyteasr.studio.unified_open import editable_copy
from twobyteasr.projects.unified_document import attached,release

start=time.perf_counter()
def log(event,**args):
    row=dict(event=event,at=round(time.perf_counter()-start,3),**args)
    with (home/'home.jsonl').open('a',encoding='utf8') as f:
        f.write(json.dumps(row,ensure_ascii=False,default=str)+'\n')
    print(row,flush=True)

def pump(ms):
    loop=QEventLoop()
    QTimer.singleShot(ms,loop.quit)
    loop.exec()

def wait(fn,seconds=30):
    stop=time.perf_counter()+seconds
    while not fn():
        if time.perf_counter()>stop:
            raise TimeoutError([w.windowTitle() for w in QApplication.topLevelWidgets() if w.isVisible()])
        pump(40)

def capture(window,name):
    assert window.grab().save(str(home/(name+'.png')))

def drive():
    page=None
    try:
        wins=lambda:[w for w in QApplication.topLevelWidgets() if type(w).__name__=='MainWindow' and w.isVisible()]
        wait(wins,25)
        window=wins()[0]
        assert Path(QSettings('2ByteASR','2ByteASR').fileName()).resolve().is_relative_to(home)
        pump(700)
        capture(window,'home')
        log('home')
        window.open_studio_project(None,mode='hub')
        wait(lambda:window.built_page('studio') is not None)
        page=window.built_page('studio')
        wait(lambda:getattr(page,'_hub_display_records',[]) and page.project_shelf.shelf.rowCount())
        pump(400)
        capture(window,'library')
        records=page._hub_display_records
        target=next(r['path'] for r in records if Path(r['path']).resolve()==project)
        log('shelf',rows=len(records))
        page._shelf_open(target)
        wait(lambda:page.project is not None and getattr(page._readiness,'ready',False),65)
        c=attached(page.project)
        assert c and Path(page.project_path).resolve()==project
        log('ready',status=c.client.request('studio_status'),rows=c.client.info['counts'])
        pump(1400)
        capture(window,'studio')
        wait(lambda:page.video.controller and page.video.controller.running,10)
        def frame():
            try:
                page.video.controller.screenshot_to_file(home/'decoded.png',mode='video',fast=True)
                return True
            except (OSError,RuntimeError,TimeoutError):return False
        wait(frame,8)
        log('frame')
        if inspect:
            wait(lambda:page.timeline.waveform_state in ('READY','ERROR'),15)
            log('waveform',state=page.timeline.waveform_state,detail=page.timeline.waveform_message)
            assert page.timeline.waveform_state=='READY'
            pump(450)
            assert window.screen().grabWindow(int(window.winId())).save(str(home/'full.png'))
            log('wave_ready',rows=c.client.info['counts'])
            rc=0
            return
        from twobyteasr.projects.document_read import read_cues
        from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
        cue=read_cues(page.project)[0]
        key=cue.id
        text=cue.text
        if listening:
            from twobyteasr.timeline.listen_commands import DECISIONS_KEY
            page.listen_entry_chip.click()
            pump(400)
            own=page._listen_check()
            capture(window,'listen')
            log('listen',count=own.panel.model.rowCount())
            assert page._listen_mode and own.panel.model.rowCount()
            assert own.decide('skip')
            def decisions():
                return c.client.request('studio_snapshot')['studio_state'].get(DECISIONS_KEY,{})
            assert len(decisions())==1
            page.undo_stack.undo()
            assert not decisions()
            page.undo_stack.redo()
            assert len(decisions())==1
            log('skip_undo_redo',revision=c.client.revision)
            own.leave()
            pump(300)
            outcomes=[]
            page.project_controller.save(on_finished=lambda path,error:outcomes.append((path,error)))
            wait(lambda:bool(outcomes))
            assert not outcomes[0][1],str(outcomes)
            from twobyteasr.projects.studio_project import load_project
            disk=load_project(project)
            assert disk.studio_state[DECISIONS_KEY]==decisions()
            log('listen_disk_verified')
            rc=0
            return
        if reopen:
            assert text=='兔白字幕。' and c.client.request('get',id='cue:'+key)['text']==text
            assert c.client.info['counts']['audio']==2
            audio=c.client.request('page',kind='audio',limit=5)
            assert {row['track']:row['gain'] for row in audio}=={'A1':0,'A2':-12}
            page.undo_stack.checkout('root')
            assert c.client.request('get',id='cue:'+key)['text']=='兔白字幕'
            page.undo_stack.undo()
            assert c.client.request('get',id='cue:'+key)['text']==text
            log('restart_verified',head=c.head)
            rc=0
            return
        if interaction:
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            from twobyteasr.timeline.studio_selection import ClipSelection
            assert len(read_cues(page.project))==478
            before = c.head
            stamp=time.perf_counter()
            assert page.cue_controller.set_text(key,text+'。')
            log('text_input',ms=(time.perf_counter()-stamp)*1000)
            assert c.client.request('get',id='cue:'+key)['text']==text+'。'
            page.undo_stack.undo()
            assert c.head==before and c.client.request('get',id='cue:'+key)['text']==text
            tl=page.timeline
            tl._publish_clip_selection(ClipSelection())
            page.cue_controller.cancel_selection()
            tl.setFocus()
            for pos in (5, 540, 1085):
                page._seek(pos)
                pump(650)
                wait(frame,5)
                (home/'decoded.png').replace(home/f'seek-{pos}.png')
                for paused in (False, True):
                    stamp=time.perf_counter()
                    QTest.keyClick(tl,Qt.Key_Space)
                    wait(lambda: bool(page.video._paused)==paused, 6)
                    log('transport',paused=paused,position=pos,ms=(time.perf_counter()-stamp)*1000)
                    pump(120 if paused else 900)
            assert c.head==before
            capture(window,'played')
        elif feature:
            # Keep the user's actual final text: exercise the live projection
            # and undo this test-only edit before rendering the original cut.
            assert page.cue_controller.set_text(key,text+'。')
        else:
            page.undo_stack.push(SetCueFieldsCommand(page.project,key,{'text':text+'。'},'隔離改字'))
        if not interaction:
            assert c.client.request('get',id='cue:'+key)['text']==text+'。'
            page.undo_stack.undo()
            assert c.client.request('get',id='cue:'+key)['text']==text
            page.undo_stack.redo()
            assert c.client.request('get',id='cue:'+key)['text']==text+'。'
            log('edited',revision=c.client.revision)
        if feature:
            page.undo_stack.undo()
            assert c.client.request('get',id='cue:'+key)['text']==text
            assert len(read_cues(page.project))==478 and c.client.info['counts']['video']==149
        from twobyteasr.projects.studio_save import capture_manual_save
        pin=capture_manual_save(page,page.project,1)
        log('pinned',cues=len(pin.cues))
        if short:
            outcomes=[]
            page.project_controller.save(on_finished=lambda path,error:outcomes.append((path,error)))
            wait(lambda:bool(outcomes))
            assert not outcomes[0][1],str(outcomes)
            from twobyteasr.projects.studio_project import load_project
            disk=load_project(project)
            assert read_cues(disk)[0].text==text+'。'
            log('disk_verified',path=project)
        if interaction and os.environ.get('TWOBYTE_PROFILE_PANEL')=='1':
            import cProfile
            profile=cProfile.Profile()
            profile.enable()
        else:
            profile=None
        t0=time.perf_counter()
        page.studio_render_button.click()
        if profile:
            profile.disable()
            profile.dump_stats(str(home/'panel.prof'))
        wait(lambda:page.export_workspace is not None and page.export_workspace.isVisible(),10)
        space=page.export_workspace
        assert space.filename.isEnabled() and space.directory.isEnabled()
        pending=getattr(space,'_preflight',None)
        log('workspace',elapsed_ms=round(1000*(time.perf_counter()-t0),3),
            pending=bool(pending and pending.pending))
        if pending:
            wait(lambda:not pending.pending and (pending.checked or pending.error),45)
            log('preflight',elapsed_ms=round(1000*(time.perf_counter()-t0),3),
                ready=pending.ready,enabled=space.export_button.isEnabled(),
                advanced=pending.checked.advanced if pending.checked else None,error=str(pending.error))
            assert pending.ready and not pending.error
        pump(400)
        capture(window,'export')
        assert page.export_workspace is not None
        log('export_clicked')
        if short or feature:
            space=page.export_workspace
            directory=home/'exports'
            directory.mkdir()
            space.directory.setText(str(directory))
            space.filename.setText('S6-Studio-Full' if feature else 'film')
            space.burn_captions.setChecked(True)
            wait(lambda:space.encoder.findData('h264_nvenc')>=0 or space.encoder.findData('libx264')>=0,30)
            space.encoder.setCurrentIndex(max(0,space.encoder.findData('h264_nvenc')))
            finished=[]
            space.render_succeeded.connect(lambda p:finished.append(str(p)))
            errors=[]
            space.render_failed.connect(lambda text:errors.append(str(text)))
            progress={}
            def trace(_generation,payload):
                label=payload.get('step') or payload.get('stage') or ''
                try: frame=int(payload.get('frame') or 0)
                except (TypeError,ValueError): frame=0
                if (progress.get('stage')!=label or time.monotonic()-progress.get('at',0)>10
                        or frame and not progress.get('first')):
                    log('render_progress',stage=label,frame=frame,encoded_time=payload.get('out_time_us'))
                    progress.update(stage=label,at=time.monotonic())
                    if frame: progress['first']=True
            space.progress_updated.connect(trace)
            pump(400)
            wait(space.export_button.isEnabled,30)
            if feature:
                assert not space.shadow_compat.isChecked() and space.burn_captions.isChecked()
                output=space.export_target().full_path
                assert Path(output).resolve().parent==directory.resolve() and not Path(output).exists()
                assert space._range_seconds()[-1]>1000
                log('full_render',destination=output,encoder=space.encoder.currentData(),scope=space._range_seconds(),
                    route=space.delivery_mode.currentData(),shadow_compat=False)
            space.export_button.click()
            wait(lambda:finished or errors,490 if feature else 65)
            if errors:raise RuntimeError(errors[-1])
            log('export_done',file=finished[0])
        page._close_export_workspace()
        pump(300)
        log('PASS')
        rc=0
    except BaseException:
        log('error',message=traceback.format_exc())
        rc=1
    finally:
        if page and page.project:
            release(page.project)
        QApplication.instance().exit(rc)

if __name__=='__main__':
    orig=QApplication.exec
    def execute(*_):
        QApplication.exec=orig
        QTimer.singleShot(300,drive)
        return orig()
    QApplication.exec=execute
    timer=threading.Timer(595 if feature else 155,lambda:os._exit(124))
    timer.daemon=True
    timer.start()
    if reopen:
        import json as _json
        rows=[_json.loads(line) for line in (home/'home.jsonl').read_text(encoding='utf8').splitlines()]
        project=Path(next(row['path'] for row in rows if row['event']=='disk_verified'))
        assert project.resolve().is_relative_to(home)
    elif short or listening:
        from unified_sample import make
        project=editable_copy(make(home/'media',listening=listening),register=True)
    else:
        project=editable_copy(ROOT/'artifacts/rust-document-stage4/S6-未編輯遷移副本.2byteproj',register=True)
    log('seed')
    sys.argv=[str(TREE/'quick_start.py')]
    runpy.run_path(sys.argv[0],run_name='__main__')
