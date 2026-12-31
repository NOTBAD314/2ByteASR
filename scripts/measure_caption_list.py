"""Bounded Windows Studio benchmark. Uses synthetic data and a private desktop."""
import gc
import json
import os
from pathlib import Path
import sys
from time import perf_counter as clock

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]
BASE = ROOT / "tmp/rust7/list-stage2"


def child(out, n, exe):
    import unified_sandbox
    unified_sandbox.TREE = TREE
    unified_sandbox.install(out / "profile")
    os.environ.update(TWOBYTE_DOCUMENT_EXE=str(exe), TWOBYTE_UNIFIED_STUDIO="1")
    import psutil
    from verify_document_matched import fixture, media
    from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.document_client import DocumentClient
    from twobyteasr.studio.studio_find_replace import replace_all
    from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.projects.document_read import root_of
    project = fixture(media(), n, min(5000, max(25,n//2)))
    for i,c in enumerate(project['cues']):
        c['text'] = f"臺灣字幕 第{i}行 " + ("待改" if i%100==0 else "今天出門")
    path=out/'profile/test.2byteproj'
    path.write_text(json.dumps(project,ensure_ascii=False),encoding='utf8')
    del project
    records=[]
    current=None
    viewport=None
    start=clock()
    def add(name,v):
        if current is not None:
            current[name]=current.get(name,0)+v
    def ms():
        return (clock()-start)*1000
    import faulthandler
    faulthandler.enable()
    app=QApplication([])
    from PySide6.QtCore import QObject
    class Census(QObject):
        def eventFilter(self,obj,event):
            if current is not None and event.type()==QEvent.LayoutRequest:
                add("layouts",1)
            return False
    observer=Census()
    assert app.platformName()=="windows"
    app.setQuitOnLastWindowClosed(False)
    def pump(delay):
        loop=QEventLoop()
        QTimer.singleShot(delay,loop.quit)
        loop.exec()
    real=DocumentClient.request
    def request(self,op,**kw):
        result=real(self,op,**kw)
        if current is not None:
            current.setdefault("ipc",[]).append(dict(op=op,core=result.get('core_us') if isinstance(result,dict) else None,**self.transport_stats))
        return result
    DocumentClient.request=request
    def collect(phase,info):
        if phase=="start":
            collect.t=clock()
        elif hasattr(collect,'t'):
            add("gc",(clock()-collect.t)*1000)
    gc.callbacks.append(collect)
    proc=psutil.Process()
    def flush():
        (out/"metrics.json").write_text(json.dumps(records,ensure_ascii=False),encoding="utf8")
    def measure(name,action):
        nonlocal start,current
        current=dict(name=name)
        before=sys.getallocatedblocks()
        start=clock()
        result=action()
        current['dispatch']=ms()
        pump(0)
        pump(0)
        current.update(ms=ms(),blocks=sys.getallocatedblocks()-before,rows=m.rowCount(),stack=p.undo_stack.index())
        records.append(current)
        current=None
        return result
    current=dict(name='open')
    start=clock()
    w=QMainWindow()
    p=SubtitleStudioPage()
    w.setCentralWidget(p)
    p.open_project(path)
    m=p.cue_model
    table=p.cue_table
    viewport=table.viewport()
    w.installEventFilter(observer)
    table.installEventFilter(observer)
    for widget,key in [(table,"list_paint"),(p.timeline,"timeline_paint"),(w,"window_paint")]:
        original=widget.paintEvent
        def paint(e,fn=original,k=key):
            begin=clock()
            fn(e)
            add(k,(clock()-begin)*1000)
            if current is not None and k=="list_paint":
                current.setdefault("first_list",ms())
        widget.paintEvent=paint
    for name in ('dataChanged','modelReset','layoutChanged','rowsInserted','rowsRemoved'):
        getattr(m,name).connect(lambda *a,k=name:add(k,1))
    for obj,key in [(p.cue_controller,'_request_style_selection'),(p.cue_controller,'_select_cue_ui'),
                    (p.cue_controller,'sync_playhead_target'),(p,'_refresh_current_review_context'),
                    (p,'_refresh_ass_preview'),(m,'_rebuild_rows'),(p,'_refresh_cue_list_summary'),(p,'select_cue'),(p,'_changed')]:
        method=getattr(obj,key)
        def span(*a,fn=method,k=key,**kw):
            t=clock()
            try:
                return fn(*a,**kw)
            finally:
                add(k,(clock()-t)*1000)
        if obj is p.cue_controller:
            setattr(type(obj),key,lambda self,*a,call=span,**kw:call(*a,**kw))
        else:
            setattr(obj,key,span)
    w.resize(1440,925)
    w.show()
    w.activateWindow()
    current['dispatch']=ms()
    pump(1200)
    if not table.isVisible():
        p._toggle_cue_list()
        pump(150)
    p._set_cue_list_view('reading',remember=False)
    pump(200)
    current.update(rows=m.rowCount(),root=bool(root_of(p.project)),rss=proc.memory_info().rss,
                   objects=len(gc.get_objects()),scale=w.devicePixelRatioF(),mpv=bool(p.video.controller and p.video.controller.running))
    records.append(current)
    current=None
    flush()
    assert table.isVisible() and m.rowCount()==n
    w.grab().save(str(out/'studio.png'))
    bar=table.verticalScrollBar()
    repeat=20 if n==10000 else 5
    for i in range(repeat):
        measure('drag',lambda:bar.setValue(int(bar.maximum()*((i*37+17)%100)/100)))
        measure('scroll',lambda:bar.setValue(bar.value()+bar.singleStep()))
        pump(12)
    bar.setValue(0)
    pump(80)
    for i in range(repeat):
        idx=m.index(1+i%3,3)
        table.scrollTo(idx)
        point=table.visualRect(idx).center()
        measure('click',lambda:QTest.mouseClick(viewport,Qt.LeftButton,pos=point))
        records[-1]['selected']=p.selected_cue_id
        pump(40)
    flush()
    for i in range(repeat):
        idx=m.index(1+i%3,3)
        p._begin_list_inline_edit(idx)
        pump(20)
        editor=p._list_inline_editor
        assert editor.is_open
        field=editor.fields['original']
        field.moveCursor(field.textCursor().MoveOperation.End)
        field.insertPlainText('字')
        measure('edit',lambda:QTest.keyClick(field,Qt.Key_Return))
        assert not editor.is_open
        assert m.cue_at(1+i%3).text.endswith('字')
        pump(30)
    flush()
    for op in ('undo','redo'):
        measure(op,getattr(p.undo_stack,op))
        pump(80)
    for q in ('字','字幕','第17行',''):
        measure('query:'+q,lambda:p.cue_search.setText(q))
        pump(100)
        records[-1]['settled']=m.rowCount()
    flush()
    if (TREE/'twobyteasr/studio/caption_list_provider.py').exists():
        for q in ('~台湾 今天','@Narrator','原:第17行','跨:出門臺灣',''):
            measure('extra:'+q,lambda:p.cue_search.setText(q))
            pump(35)
            if q.startswith('@'):
                assert m.rowCount()==n
            if q.startswith('~'):
                assert m.rowCount()==n-(n+99)//100
        flush()
    def change(name,call):
        pos=p.undo_stack.index()
        measure(name,call)
        pump(60)
        assert p.undo_stack.index()==pos+1, (name, pos, p.undo_stack.index())
        measure(name+'_undo',p.undo_stack.undo)
        pump(60)
        assert p.undo_stack.index()==pos and m.rowCount()==n
    for key in ('Q','W'):
        p.timeline._publish_clip_selection(ClipSelection())
        p._seek(2)
        p.timeline.setFocus()
        pump(160)
        change(key,lambda:QTest.keyClick(p.timeline,getattr(Qt,'Key_'+key)))
    flush()
    c=m.cue_at(5)
    change('split',lambda:p._split_at(c.id,(c.start_ms+c.end_ms)//2))
    change('merge',lambda:p._merge_pair_clicked(m.cue_at(5).id,m.cue_at(6).id))
    p.select_cue(m.cue_at(5).id)
    table.setFocus()
    pump(80)
    change('delete',p._delete_current)
    flush()
    def replace():
        result=replace_all(p,needle='待改',replacement='改好',scope='all')
        assert result==((n+99)//100,)*2 and m.cue_at(0).text.endswith('改好'), result
    change('replace',replace)
    assert m.cue_at(0).text.endswith('待改')
    measure('save_dispatch',p._autosave)
    flush()
    p._wait_for_autosave_worker(5)
    if n==10000 and (TREE/'twobyteasr/studio/caption_list_provider.py').exists():
        from PySide6.QtGui import QInputMethodEvent
        p._begin_list_inline_edit(m.index(2,3))
        e=p._list_inline_editor
        f=e.fields['original']
        before=p.undo_stack.index()
        f.moveCursor(f.textCursor().MoveOperation.End)
        QApplication.sendEvent(f,QInputMethodEvent("拼",[]))
        QTest.keyClick(f,Qt.Key_Return)
        assert e.is_open and f.composing and p.undo_stack.index()==before
        ime=QInputMethodEvent()
        ime.setCommitString("拼字")
        QApplication.sendEvent(f,ime)
        QTest.keyClicks(f,"qw")
        QTest.keyClick(f,Qt.Key_Z,Qt.ControlModifier)
        QTest.keyClick(f,Qt.Key_Y,Qt.ControlModifier)
        assert p.undo_stack.index()==before and f.toPlainText().endswith("拼字qw")
        QTest.keyClick(f,Qt.Key_Return,Qt.ShiftModifier)
        f.insertPlainText('多行長文字'*18)
        pump(80)
        assert p.undo_stack.index()==before and e.is_open
        w.grab().save(str(out/'draft.png'))
        for j in range(5):
            measure('follow',lambda:p.cue_controller.sync_playhead_target(6000+j*2000))
        assert e.cue_id=='c2' and f.toPlainText().endswith('多行長文字'*18)
        QTest.keyClick(f,Qt.Key_Return)
        pump(80)
        assert p.undo_stack.index()==before+1 and m.cue_at(2).text.endswith('多行長文字'*18)
        p.undo_stack.undo()
        pump(80)
        assert '拼字qw' not in m.cue_at(2).text
        p.cue_search.setText('字幕')
        pump(40)
        assert m.rowCount()==n
        measure('filtered_edit',lambda:p.cue_controller.set_text('c2','不同文字'))
        assert m.rowCount()==n-1 and m.row_for_cue_id('c2')==-1
        measure('filtered_undo',p.undo_stack.undo)
        assert m.rowCount()==n and m.row_for_cue_id('c2')==2
        p.cue_search.clear()
        records.append(dict(name='ime_passed',ms=0,rows=m.rowCount(),stack=p.undo_stack.index()))
        flush()
    p.close_page()
    w.close()
    pump(200)


if __name__=="__main__":
    label,worker,*sizes=sys.argv[1:]
    assert label.isalnum()
    if "--tree" in sizes:
        i=sizes.index("--tree")
        TREE=Path(sizes[i+1]).resolve(strict=True)
        del sizes[i:i+2]
    if sizes[-1]=='child':
        n=int(sizes[0])
        child(BASE/label/str(n),n,Path(worker))
    else:
        from isolated_windows_desktop import run_on_desktop
        for size in sizes:
            out=BASE/label/str(int(size))
            out.mkdir(parents=True)
            env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str(out/'env'),QT_QPA_PLATFORM='windows',TWOBYTEASR_MPV=str(ROOT/'tools/mpv/mpv.exe'),
                     PYTHONDONTWRITEBYTECODE='1',**{'2BYTEASR_DISABLE_DRIVE_SCAN':'1','2BYTEASR_INSTALL_ROOT':str(TREE)})
            code=run_on_desktop([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),label,
                                 str(Path(worker).resolve()),size,'--tree',str(TREE),'child'],cwd=TREE,env=env,output=out/'process',timeout=160)
            print(size,code,flush=True)
            if code:
                print((out/'process/stderr.log').read_text('utf8',errors='replace')[-1300:])
                sys.exit(1)
