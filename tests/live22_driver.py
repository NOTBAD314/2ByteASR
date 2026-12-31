"""Private Windows acceptance for actual local inference and writer reattachment."""
import os,sys,time,subprocess,json,wave,traceback
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QTimer,QEvent,QObject
from PySide6.QtTest import QTest
from twobyteasr.app.ui import MainWindow
from twobyteasr.studio import live_edit
from twobyteasr.projects.studio_project import SubtitleProject,save_project,load_project
from twobyteasr.projects.unified_document import attached
from twobyteasr.projects.document_read import read_cues
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand,SetCueTranslationCommand
from twobyteasr.recognition.task_journal import TaskJournal,read_record
from tests.live22_real import source
from scripts.verify_document_matched import fixture


def run(home,log,headed=True):
    import shutil
    model_path=Path(os.environ['2BYTEASR_MODEL_ROOT'])/'Paraformer-zh'
    assert model_path.resolve().is_relative_to(home)
    shutil.copytree(home.parents[2]/'model',model_path)
    os.environ['2BYTEASR_PARAFORMER_DIR']=str(model_path)
    import subtitle_core as legacy
    import moss_firered_pipeline as pipeline
    app=QApplication.instance() or QApplication([])
    audio=source()
    media=home/'speech26.wav'
    with wave.open(str(media),'wb') as dst:
        dst.setparams((1,2,16000,0,'NONE',''))
        dst.writeframes((audio*32768).astype('<i2').tobytes())
    movie=home/'lecture.mp4'
    subprocess.run([os.environ['TWOBYTEASR_FFMPEG'],'-v','error','-nostdin','-f','lavfi','-i','color=c=teal:s=320x180:r=25:d=1560',
        '-i',str(media),'-c:v','libx264','-threads','2','-preset','ultrafast','-c:a','aac',str(movie)],
        check=True,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
    data=fixture(str(movie),1,1)
    data['cues']=[]
    length=1560000
    data['media']['duration_ms']=data['media_pool'][0]['duration_ms']=data['edit_sequence']['source_duration_ms']=length
    for item in [data['edit_sequence']['segments'][0],data['audio_tracks'][0]['clips'][0],data['video_tracks'][0]['clips'][0]]:
        item.update(timeline_out_ms=length,source_out_ms=length)
    data['audio_tracks'].append(dict(id='A2',name='BGM',clips=[dict(id='bed',asset_id='src',timeline_in_ms=0,timeline_out_ms=length,
                                source_in_ms=0,source_out_ms=length,gain_db=-18.)]))
    target=Path(save_project(SubtitleProject.from_dict(data),home/'live26.2byteproj'))
    errors=[]
    def hook(*args):
        errors.append(''.join(traceback.format_exception(*args)))
        print(errors[-1],file=sys.stderr,flush=True)
    sys.excepthook=hook
    class Window(MainWindow):
        def _start_run(self,**kw):
            self.snap=self._studio_recognition_context['snapshot']
            assert self.snap['live_edit']
            chosen=page.recognition_request_options()
            log('chosen',models=chosen['models'],lang=chosen['recognition_language'])
            assert chosen['models']['primary']=='paraformer' and chosen['recognition_language']=='zh'
            self._run_in_progress=True
            (home/'snapshot.json').write_text(json.dumps(self.snap,ensure_ascii=False),encoding='utf8')
            live_edit.begin(page,'local26',self.snap)
            spawn('initial')
    w=Window([],legacy,pipeline,None)
    page=w.studio_page
    page.audio_engine.set_output_suppressed(True)
    unload=page.audio_engine.unload
    def silent():
        unload()
        page.audio_engine.set_output_suppressed(True)
    page.audio_engine.unload=silent
    w.resize(1460,900)
    w.show()
    proc=None
    windows=[]
    pending=[]
    first=None
    def spawn(mode):
        nonlocal proc
        file=home/(mode+'.log')
        with file.open('wb') as f:
            proc=subprocess.Popen([sys.executable,'-B','-X','utf8',str(home.parents[2]/'worker22.py'),mode],
                cwd=home,stdout=f,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        log('spawned',mode=mode,child=proc.pid)
        return proc
    def pump(ms=8):
        QTest.qWait(ms)
        assert not errors,errors
        assert not (home/'denied.log').exists()
    def until(fn,limit=30):
        end=time.monotonic()+limit
        while not fn():
            pump()
            if time.monotonic()>end:raise TimeoutError((page.save_state.text(),len(read_cues(page.project))))
    def shot(name):
        image=(w.screen().grabWindow(int(w.winId())) if headed else w.grab()).toImage()
        assert not image.isNull() and image.save(str(home/(name+'.png')))
    def openit():
        flag=[]
        page.open_project(target,on_ready=lambda *x:flag.append(1))
        until(lambda:flag and attached(page.project),50)
        pump(300)
        assert len(page.project.audio_tracks)>=2
    def drain(mode):
        nonlocal first
        f=home/(mode+'.jsonl')
        if not f.exists():return
        lines=f.read_bytes().split(b'\n')[:-1]
        for raw in lines[offset[mode]:]:
            e=json.loads(raw)
            offset[mode]+=1
            if e['kind']=='local_primary_window':
                windows.append((mode,e['payload']['request_index'],e['payload']['reused']))
                continue
            if e['kind']=='ready_shard_failed':raise AssertionError(e)
            if 'rows' in e['payload'].get('studio_shard',{}):
                if first is None:first=e
            if mode=='initial' and first is not None and e is not first:
                pending.append(e)
                continue
            page._record_recognition_task_event(e['kind'],dict(e['payload'],job_id='local26'))
    offset={'initial':0,'resume':0}
    def save():
        results=[]
        page.save(on_finished=lambda path,error:results.append(error))
        until(lambda:results)
        assert results==[None],results
    try:
        ready=[]
        w.open_studio_project(str(target),on_ready=lambda *x:ready.append(1))
        until(lambda:ready and attached(page.project) and page.cue_recognize_button.isVisible(),50)
        from twobyteasr.app.ui import populate_available_asr_choices
        from twobyteasr.local_models.model_workshop import installed_model_keys
        keys=installed_model_keys(Path(legacy.__file__).parent)
        log('installed',keys=sorted(keys))
        assert 'paraformer' in keys
        populate_available_asr_choices(w.primary_asr_backend,w.qwen_asr_backend,w.firered_asr_backend,
             dict(models=dict(primary_asr_backend='paraformer',qwen_asr_backend='off',firered_asr_backend='off')),installed=keys)
        QTest.mouseClick(page.cue_recognize_button,Qt.LeftButton)
        until(lambda:getattr(page,'_recognition_sheet',None) and page._recognition_sheet.isVisible())
        controls=page._recognition_controls
        combo=controls['primary']
        for control,value in [('source_language','zh'),('primary','paraformer'),('timeline','off'),('review','off')]:
            widget=controls[control]
            widget.setCurrentIndex(widget.findData(value))
            assert widget.currentData()==value,(control,value)
        pump(220)
        QTest.mouseClick(controls['live_edit'],Qt.LeftButton)
        assert controls['live_edit'].isChecked()
        shot('01-start')
        QTest.mouseClick(controls['start'],Qt.LeftButton)
        until(lambda:proc is not None)
        def started():
            drain('initial')
            assert proc.poll() is None,proc.returncode
            return bool(read_cues(page.project))
        try:
            until(started,130)
        except BaseException:
            task=getattr(page,'_live_edit_task',None)
            live=task.pump.live if task and task.pump else None
            log('initial-failure',problem=getattr(task,'problem',None),fault=getattr(live,'fault',None),
                states=getattr(live,'states',None),busy=task.busy() if task else None)
            raise
        firstrow=max(read_cues(page.project),key=lambda c:len(c.text))
        page.select_cue(firstrow.id)
        pump(150)
        shot('02-first')
        n=len(read_cues(page.project))
        page._split_at(firstrow.id,(firstrow.start_ms+firstrow.end_ms)//2)
        until(lambda:len(read_cues(page.project))==n+1)
        key=firstrow.id
        page.select_cue(key)
        pump(120)
        table=page.cue_table
        model=page.cue_model
        def visible():
            row=model.row_for_cue_id(key)
            return model.index(row,3).data(model.OriginalTextRole)
        def sample(i,command,wanted):
            assert proc.poll() is None
            box=table.viewport()
            paints=[]
            class Witness(QObject):
                def eventFilter(self,obj,event):
                    if event.type()==QEvent.Type.Paint and visible()==wanted:
                        row=model.row_for_cue_id(key)
                        if table.visualRect(model.index(row,3)).intersects(event.rect()):
                            paints.append(time.perf_counter())
                    return False
            witness=Witness()
            box.installEventFilter(witness)
            before=box.screen().grabWindow(int(w.winId()),box.mapTo(w,box.rect().topLeft()).x(),box.mapTo(w,box.rect().topLeft()).y(),box.width(),box.height()).toImage()
            if not headed:before=box.grab().toImage()
            start=time.perf_counter()
            try:
                images=[]
                command()
                def painted():
                    if not paints or visible()!=wanted:return False
                    pos=box.mapTo(w,box.rect().topLeft())
                    after=box.screen().grabWindow(int(w.winId()),pos.x(),pos.y(),box.width(),box.height()).toImage()
                    if not headed:after=box.grab().toImage()
                    if after.isNull() or after==before:return False
                    images.append(after)
                    return True
                until(painted,5)
                done=[]
                QTimer.singleShot(0,lambda:done.append(time.perf_counter()))
                until(lambda:done,3)
                box.removeEventFilter(witness)
                assert images[0].save(str(home/f'input-{i}.png'))
                log('latency',sample=i,ms=(done[0]-start)*1000,paint_ms=(paints[-1]-start)*1000,text=wanted,ok=True)
            except BaseException as e:
                log('latency',sample=i,ms=(time.perf_counter()-start)*1000,ok=False,error=str(e))
                raise
        original=visible()
        cut_index=page.undo_stack.index()
        for j in range(4):
            pump(850)
            text=f'人工保留第{j+1}句'
            sample(str(j),lambda:page.undo_stack.push(SetCueFieldsCommand(page.project,key,{'text':text},'改字')),text)
        assert page.undo_stack.index()==cut_index+1
        sample('undo',page.undo_stack.undo,original)
        assert page.undo_stack.index()==cut_index
        sample('redo',page.undo_stack.redo,text)
        page.undo_stack.push(SetCueTranslationCommand(page.project,key,'Keep my translation'))
        save()
        shot('03-before-crash')
        (home/'crash.signal').touch()
        until(lambda:proc.poll() is not None,40)
        assert proc.returncode==77
        drain('initial')
        live_edit.detach(page)
        openit()
        live_edit.begin(page,'local26',w.snap)
        spawn('resume')
        def final():
            drain('resume')
            if proc.poll() is None:return False
            assert proc.returncode==0,proc.returncode
            drain('resume')
            return not page._live_edit_pump.live.pending
        until(final,340)
        for e in [first,first,*pending]:
            page._record_recognition_task_event(e['kind'],dict(e['payload'],job_id='local26'))
        pump(300)
        assert visible()==text
        assert page.project.generation_metadata['translations'][key]=='Keep my translation'
        assert any(r and i==0 for mode,i,r in windows if mode=='resume')
        assert max(c.end_ms for c in read_cues(page.project))>1500000
        live_edit.finish(page,w.snap)
        save()
        final_doc=load_project(target)
        assert next(c.text for c in final_doc.cues if c.id==key)==text
        assert final_doc.generation_metadata['translations'][key]=='Keep my translation'
        assert len(final_doc.audio_tracks)>=2
        result=json.loads((home/'recognized.json').read_text(encoding='utf8'))
        assert len(final_doc.cues)==len(result)+1,(len(final_doc.cues),len(result))
        by_id={c.id:c for c in final_doc.cues}
        checked=0
        for raw in (home/'resume.jsonl').read_text(encoding='utf8').splitlines():
            meta=json.loads(raw)['payload'].get('studio_shard',{})
            for start,end,body,speaker,uid in meta.get('rows',[]):
                k=f"live-local26-{meta['index']}-{uid}"
                if k!=key:
                    assert by_id[k].text==body,(k,by_id[k].text,body)
                    checked+=1
        assert checked==len(result)-1
        log('all-rows',checked=checked,original_count=len(result),after_cut=len(final_doc.cues))
        shot('04-restored')
        log('verified',windows=windows,manual=text,translation=final_doc.generation_metadata['translations'][key],count=len(final_doc.cues))
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        page.close_page()
        w.hide()

