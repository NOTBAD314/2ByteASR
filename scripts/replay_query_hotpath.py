"""Replay real Studio queries and mutations on a synthetic project on an isolated desktop.

Run under devq gui, gpu and heavy. Timing also needs exclusive. No desktop switch.
The caller supplies a fresh output directory under the tree's isolated tmp/rust7,
a matching release document worker, and a private 60s silent test source.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

CLOCK = time.perf_counter_ns


def digest(file):
    return hashlib.sha256(Path(file).read_bytes()).hexdigest()


def script(n, movie, multilingual):
    from verify_document_matched import fixture
    project = fixture(movie, 1, 363)
    # The media graph is identical at each scale. A short lead, then six hours.
    video = project["video_tracks"][0]["clips"]
    audio = project["audio_tracks"][0]["clips"]
    parts = project["edit_sequence"]["segments"]
    for i, group in enumerate(zip(video, audio, parts)):
        at = i*4000 if i < 3 else 12000 + (i-3)*60000
        length = 4000 if i < 3 else 60000
        for clip in group:
            clip.update(timeline_in_ms=at,timeline_out_ms=at+length,
                        source_in_ms=0,source_out_ms=length)
    project['media']['duration_ms'] = 60000
    project['media_pool'][0]['duration_ms'] = 60000
    project['edit_sequence']['source_duration_ms'] = 60000
    project['project_id'] = f'query-{n}'
    project["speakers"].append(dict(id="S01",name="Guest"))
    rows = []
    translations = {}
    for i in range(n):
        # An isolated opening editing area and a denser body. Some equal
        # timestamps in the body exercise chronological tie breaking.
        if i < 20:
            start = 100+1000*i
            dur = 480
        else:
            slot = i-1 if i%41 == 0 else i
            start = 22000 + (slot-20)*21500000//(n-20)
            dur = 1200 if i%37 == 0 else 190
        text = f"今天臺灣字幕第{i:06d}行"
        rows.append(dict(id=f"c{i}",speaker_id="S01" if i%7==6 else "S00",
                         start_ms=start,end_ms=start+dur,text=text,original_text=text))
        if multilingual and i%4==3:
            translations[f'c{i}'] = f"English caption #{i} • テスト"
    project["cues"] = rows
    if translations:
        project['generation_metadata'] = dict(translations=translations)
    return project


def main(args):
    import unified_sandbox
    unified_sandbox.TREE = args.tree
    os.environ.update(TWOBYTE_DOCUMENT_EXE=str(args.worker), TWOBYTE_UNIFIED_STUDIO="1")
    home = unified_sandbox.install(args.out/'profile')
    import faulthandler
    faulthandler.enable()
    from PySide6.QtCore import QEventLoop, QSettings, Qt, QTimer, qVersion
    settings_root = getattr(QSettings, "_twobyte_isolation_root", None)
    assert settings_root and Path(settings_root).resolve().is_relative_to(home.resolve())
    assert Path(QSettings("2ByteASR", "2ByteASR").fileName()).resolve().is_relative_to(home.resolve())
    from PySide6.QtWidgets import QApplication, QMainWindow
    from PySide6.QtTest import QTest
    from twobyteasr.projects.document_read import root_of
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.studio.document_client import DocumentClient
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    from twobyteasr.timeline.caption_revision import TimelineRows
    from twobyteasr.projects.studio_project import StudioCue
    import psutil

    def origins():
        modules = [Path(m.__file__).resolve() for k, m in tuple(sys.modules.items())
                   if (k == "twobyteasr" or k.startswith("twobyteasr.")) and getattr(m, "__file__", None)]
        assert modules and all(path.is_relative_to(args.tree) for path in modules)
        return len(modules)

    origins()
    app = QApplication([])
    assert app.platformName() == 'windows'
    # Match app/ui.py and verify_document_matched.py for a real Studio page.
    # The bare page is retained only to replay the initial diagnostic controls.
    collector = None
    if not args.bare_page:
        from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
        collector = install_gui_thread_collector(app)
        assert collector and collector.active
    app.setQuitOnLastWindowClosed(False)
    n = args.count
    path = home/'bench.2byteproj'
    project = script(n,args.movie,args.bilingual)
    # Recompute every expected chronological row independently. Only the
    # audit mode retains this reference while Studio is running.
    reference = sorted(((c['id'], c['start_ms'], c['end_ms'], c['text'])
                        for c in project['cues']),key=lambda x:(x[1],x[2],x[0])) if args.audit else None
    translated = dict((project.get("generation_metadata") or {}).get("translations", {})) if args.audit else {}
    if args.ordered:
        project['cues'].sort(key=lambda c:(c['start_ms'],c['end_ms'],c['id']))
    path.write_text(json.dumps(project,ensure_ascii=False,separators=(',',':')), encoding='utf8')
    del project
    proc = psutil.Process()
    records = []
    errors = []
    current = None
    started = 0
    report = dict(size=n,repeat=args.repeat,build=str(args.tree),mode=args.mode,
                  revision=args.tree.with_suffix('.commit').read_text().strip(),
                  worker=digest(args.worker),fixture=digest(path),movie=digest(args.movie),
                  driver=digest(__file__),qt=qVersion(),python=sys.version,
                  job=os.environ.get('DEVQ_JOB_ID'),classes=os.environ.get('DEVQ_HELD'),
                  detailed=args.detail,bilingual=args.bilingual,ordered=args.ordered,
                  profile=args.profile,audit=args.audit,phrase=args.phrase,rows=records,errors=errors,
                  desktop_collector=bool(collector), private_settings=True, complete=False)

    def save():
        tmp=args.out/'result.tmp'
        tmp.write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
        tmp.replace(args.out/'result.json')

    def elapsed():
        return (CLOCK()-started)/1e6

    def pump(ms):
        loop=QEventLoop()
        QTimer.singleShot(ms,loop.quit)
        loop.exec()

    def progress(name):
        print('TBPROGRESS gui',len(records)+1,flush=True)
        print(name,flush=True)
        save()

    def add(name,amount=1):
        if current is not None:
            current[name]=current.get(name,0)+amount

    def watch_gc(phase,info):
        if phase=='start':
            watch_gc.at=CLOCK()
        elif hasattr(watch_gc,'at'):
            duration=(CLOCK()-watch_gc.at)/1e6
            add("gc_ms",duration)
            add("gc"+str(info["generation"])+"_ms",duration)
            add("gc"+str(info["generation"])+"_objects",info["collected"])

    def exception(typ,value,tb):
        errors.append(''.join(traceback.format_exception(typ,value,tb)))
        print(errors[-1],file=sys.stderr,flush=True)
    sys.excepthook=exception
    gc.callbacks.append(watch_gc)

    original=DocumentClient.request
    def request(self,op,**kw):
        t=elapsed()
        row=current
        data=original(self,op,**kw)
        if row is not None:
            tr=dict(op=op,begin=t,ack=elapsed(),**self.transport_stats)
            if op=='studio_checkout':
                tr['pinned']='known_order' in kw
            if isinstance(data,dict):
                tr.update(core_us=data.get('core_us'),revision=data.get('revision'))
                if op=='studio_list_query':
                    tr.update(scan=data['size'],check=len(data['verify']))
                if data.get('patch'):
                    patch=data['patch']
                    tr['reuse']='order_from' in patch
                    tr.update(delta=len(patch['rows']),shifted=patch.get('shifted',0),order=len(patch.get('order') or []))
            row.setdefault("ipc",[]).append(tr)
        return data
    DocumentClient.request=request

    def trace(owner,key):
        fn=getattr(owner,key)
        def span(*a,**kw):
            t=CLOCK()
            try:
                return fn(*a,**kw)
            finally:
                add(key+'_ms',(CLOCK()-t)/1e6)
                add(key+'_calls')
        setattr(owner,key,span)

    if args.detail:
        # Not used to certify latency. Counts actual DTO to editable conversions
        # via the constructor rather than extrapolating from the row count.
        init=StudioCue.__init__
        def counted(*a,**kw):
            add('materialized')
            return init(*a,**kw)
        StudioCue.__init__=counted
        from twobyteasr.projects.studio_revisions import RenderCueDTO
        move=RenderCueDTO.with_interval
        def moved(*a,**kw):
            add("dto_moved")
            return move(*a,**kw)
        RenderCueDTO.with_interval=moved
        if hasattr(CaptionTree,"identities_in_order"):
            names=CaptionTree.identities_in_order
            def identity_columns(tree):
                add("scalar_id_rows",len(tree))
                return names(tree)
            CaptionTree.identities_in_order=identity_columns
        for cls,method in ((CaptionTree,'__iter__'),(CaptionTree,'query_range'),(TimelineRows,'__iter__')):
            def wrap(fn,k):
                def track(*a,**kw):
                    values=fn(*a,**kw)
                    def stream():
                        for v in values:
                            add(k)
                            if current and current.get(k)==513:
                                current[k+'_source']=[(Path(e.filename).name,e.name,e.lineno) for e in traceback.extract_stack(limit=14)]
                            yield v
                    return stream()
                return track
            setattr(cls,method,wrap(getattr(cls,method),cls.__name__+method))
        from twobyteasr.studio import native_intent,published_caption_edit,presentation_scope
        normal_scope = presentation_scope.capture_scope
        def scope_probe(*a,**kw):
            t=CLOCK()
            result=normal_scope(*a,**kw)
            if current is not None:
                current.setdefault("scopes",[]).append([result.scope,result.layer,len(result.cue_ids),
                                                      len(result.locked_ids),(CLOCK()-t)/1e6])
            return result
        presentation_scope.capture_scope=scope_probe
        from twobyteasr.studio.studio_cue_controller import StudioCueController
        from twobyteasr.studio.studio_cue_table import CueTableModel
        for cls,key in ((native_intent,'project_patch'),(published_caption_edit,'install_table_root'),
                        (published_caption_edit.AfterCaptionPaint,'finish'),(CueTableModel,'_rebuild_rows'),
                        (StudioCueController,'_select_cue_ui'),(StudioCueController,'_request_style_selection'),
                        (SubtitleStudioPage,'_refresh_cue_list_summary'),(SubtitleStudioPage,'_seek')):
            trace(cls,key)

    p=w=None
    try:
        progress('fixture')
        started=CLOCK()
        current=dict(op='cold',i=-1)
        w=QMainWindow()
        p=SubtitleStudioPage()
        w.setCentralWidget(p)
        p.open_project(path)
        current['open_dispatch']=elapsed()
        m=p.cue_model
        table=p.cue_table
        viewport=table.viewport()
        paint=table.paintEvent
        timeline_paint=p.timeline.paintEvent
        expected=None

        def visible():
            first=max(0,table.rowAt(0))
            last=table.rowAt(viewport.height()-1)
            if last<0:
                last=min(first+32,m.rowCount()-1)
            return [(r.id,r.start_ms,r.end_ms,r.text) for r in
                    (m.record_at(i) for i in range(first,last+1))]

        def table_paint(event):
            t=CLOCK()
            paint(event)
            add('table_ms',(CLOCK()-t)/1e6)
            if current is not None:
                add('paints')
                if 'list_ms' not in current and (expected is None or expected()):
                    current['list_ms']=elapsed()
                    current['shown']=visible()[:8]
        def timeline(event):
            t=CLOCK()
            timeline_paint(event)
            add('timeline_ms',(CLOCK()-t)/1e6)
        table.paintEvent=table_paint
        p.timeline.paintEvent=timeline
        for signal in ('modelReset','dataChanged','layoutChanged','rowsInserted','rowsRemoved'):
            getattr(m,signal).connect(lambda *a,k=signal:add(k))
        w.resize(1440,925)
        w.show()
        w.activateWindow()  # the private desktop only
        pump(1300)
        if not table.isVisible():
            p._toggle_cue_list()
        p._set_cue_list_view('reading',remember=False)
        pump(250)
        owner=attached(p.project)
        assert owner and owner.client.proc.poll() is None and root_of(p.project) is not None
        assert m.rowCount()==n and table.isVisible() and m.cue_at(0).id=='c0'
        assert p.video.controller and p.video.controller.running
        assert p.video.controller.get_property('pause')
        assert Path(p.video.controller.executable).samefile(os.environ['TWOBYTEASR_MPV'])
        report.update(dpr=w.devicePixelRatioF(),mpv=True,tree_owner=owner.client.proc.pid,
                      size_actual=[w.width(),w.height()],rows_type=type(m._view_cues).__name__)
        current.update(gui_rss=proc.memory_info().rss,worker_rss=psutil.Process(owner.client.proc.pid).memory_info().rss)
        records.append(current)
        current=None
        progress('opened')
        if args.capture:
            w.grab().save(str(args.out/'studio.png'))
        if args.bilingual:
            m.set_text_layer('bilingual',explicit=True)
        pump(100)
        log=args.out/'samples.jsonl'
        def measure(op,i,act,valid,delta=0,selection=None):
            nonlocal current,started,expected
            prof=None
            if args.profile and ((i == -1 and op == 'after_query') or
                                 (i == 0 and op in ('edit','query','Q','immediate_Q','after_Q','undo_Q'))):
                import cProfile
                prof=cProfile.Profile()
                prof.enable()
            before=p.undo_stack.index()
            row=current=dict(op=op,i=i)
            expected=valid
            blocks=sys.getallocatedblocks()
            started=CLOCK()
            act()
            row['dispatch']=elapsed()
            limit=started+(45 if args.bilingual else 20)*1_000_000_000
            controller = p.cue_controller
            def ready():
                return (not controller._pending_table_activation and
                        not getattr(getattr(p,'_after_caption_paint',None),'pending',None))
            def selected():
                return selection is None or (p.session.selected_cue_id==selection and
                    table.selectionModel().isRowSelected(m.row_for_cue_id(selection),m.index(0,0).parent()))
            turns=0
            while True:
                if selection is not None and selected():
                    row.setdefault('selection_ms',elapsed())
                if errors or CLOCK()>limit:
                    raise AssertionError((op,i,errors[-1:] or 'deadline',row,
                                          p.selected_cue_id,m.rowCount(),visible()[:3]))
                if turns>=2 and selected() and 'list_ms' in row and ready() and valid():
                    # An input-queue sentinel after the selection handler and after-paint
                    # work. The following real click is separately measured.
                    pump(0)
                    if selected() and ready() and valid():
                        break
                pump(0 if turns<2 else 1)
                if turns==0:
                    row['turn']=elapsed()
                turns+=1
            row.update(ready_ms=elapsed(),turns=turns,blocks=sys.getallocatedblocks()-blocks)
            current=None
            expected=None
            row.update(count=m.rowCount(),selected=p.session.selected_cue_id,stack=p.undo_stack.index())
            assert p.undo_stack.index()==before+delta,(row,before,delta,p.save_state.text())
            assert root_of(p.project) is not None
            if prof is not None:
                prof.disable()
                prof.dump_stats(str(args.out/f'{op}-{len(records)}.prof'))
            records.append(row)
            with log.open('a',encoding='utf8') as stream:
                stream.write(json.dumps(row,ensure_ascii=False)+'\n')
            if len(records)%5==0:
                print('TBPROGRESS gui',len(records)+1,flush=True)
            return row

        def audit_rows(op, *, cut=None, selected=None):
            if reference is None:
                return
            left = 0 if cut=='Q' else 2000
            end = left+2000
            def expected_rows():
                for key,a,b,text in reference:
                    if cut:
                        if left<=a and b<=end:
                            continue
                        assert b<=left or a>=end
                        if a>=end:
                            a,b=a-2000,b-2000
                    yield key,a,b,text
            want=list(expected_rows())
            assert len(want)==m.rowCount()
            for j in range(m.rowCount()):
                r=m.record_at(j)
                assert (r.id,r.start_ms,r.end_ms,r.text)==want[j],(op,j,r.id,want[j])
            # These are independent V1/A1 source intervals, not a projection
            # of the edit command's own deltas.
            source=(2000,4000) if cut=='Q' else (0,2000) if cut=='W' else (0,4000)
            for lanes in (p.project.video_tracks,p.project.audio_tracks):
                first,second=lanes[0].clips[:2]
                assert (first.source_in_ms,first.source_out_ms)==source
                assert (first.timeline_in_ms,first.timeline_out_ms)==(0,source[1]-source[0])
                assert second.timeline_in_ms==first.timeline_out_ms and second.source_in_ms==0
            if selected is not None:
                j=next(j for j,row in enumerate(want) if row[0]==selected)
                assert m.row_for_cue_id(selected)==j and p.session.selected_cue_id==selected
            report.setdefault('full_checks',[]).append([op,len(want),cut,selected])
        def select(i,index,name,cut=None):
            idx=m.index(index,3)
            table.scrollTo(idx)
            pt=table.visualRect(idx).center()
            assert viewport.rect().contains(pt)
            source=index+2 if cut=='Q' or (cut=='W' and index>=2) else index
            key='c'+str(source)
            row=measure(name,i,lambda:QTest.mouseClick(viewport,Qt.LeftButton,pos=pt),
                        lambda:m.record_at(index).id==key and p.session.selected_cue_id==key,selection=key)
            assert not row.get('modelReset')
            audit_rows(name,cut=cut,selected=key)
        def query(i,text,count,key):
            measure('query' if text else 'clear',i,lambda:p.cue_search.setText(text),
                    lambda:m.rowCount()==count and m.record_at(0).id==key)
            if reference is not None:
                # The synthetic needles are wholly inside either the original
                # or translation text; there are no matching speaker names.
                hits=[item for item in reference if text in item[3] or
                      (args.bilingual and text in translated.get(item[0], ""))]
                assert len(hits)==m.rowCount()
                for j, want in enumerate(hits):
                    actual=m.record_at(j)
                    assert (actual.id, actual.start_ms, actual.end_ms, actual.text)==want, (text, j)
                if args.bilingual and hits:
                    for j in {0, len(hits)//2, len(hits)-1}:
                        actual=m.record_at(j)
                        assert m.translation_text(actual, styled=False)==translated.get(actual.id, "")
                report.setdefault("query_checks", []).append([text, len(hits)])
        def type_word(i):
            idx=m.index(1,3)
            table.scrollTo(idx)
            p._begin_list_inline_edit(idx)
            pump(12)
            editor=p._list_inline_editor
            assert editor.is_open and editor.cue_id=='c1'
            f=editor.fields['original']
            old=f.toPlainText()
            f.moveCursor(f.textCursor().MoveOperation.End)
            def enter():
                f.insertPlainText('改')
                QTest.keyClick(f,Qt.Key_Return)
            measure('edit',i,enter,lambda:not editor.is_open and m.rowCount()==n and
                    m.record_at(1).text==old+'改' and m.record_at(1).id=='c1',1)
            if reference is not None:
                reference[1]=(*reference[1][:3],old+'改')
                audit_rows('edit')
        def cut(i,key):
            t=p.timeline
            t._publish_clip_selection(ClipSelection())
            t.setFocus()
            p._seek(2)
            pump(100)
            assert t.playhead_ms==2000
            assert m.rowCount()==n
            def valid():
                return (m.rowCount()==n-2 and m.record_at(2).id=='c4'
                        and m.record_at(2).start_ms==2100
                        and m.record_at(0).id==('c2' if key=='Q' else 'c0'))
            measure(key,i,lambda:QTest.keyClick(t,getattr(Qt,'Key_'+key)),valid,1)
            audit_rows(key,cut=key)
            select(i,1 if key=='Q' else 2,'immediate_'+key,cut=key)
            t.setFocus()
            def original_rows():
                return m.rowCount()==n and m.record_at(2).id=='c2' and m.record_at(2).start_ms==2100
            measure('undo_'+key,i,lambda:QTest.keyClick(t,Qt.Key_Z,Qt.ControlModifier),original_rows,-1)
            audit_rows('undo_'+key)
            if i<0 or args.redo:
                measure('redo_'+key,i,lambda:QTest.keyClick(t,Qt.Key_Y,Qt.ControlModifier),valid,1)
                audit_rows('redo_'+key,cut=key)
                measure('back_'+key,i,lambda:QTest.keyClick(t,Qt.Key_Z,Qt.ControlModifier),original_rows,-1)

        for i in range(-1,args.repeat):
            if not args.bilingual:
                select(i,1,'select')
                type_word(i)
                select(i,2,'after_edit')
            if args.phrase:
                assert args.bilingual
                query(i,'English caption',n//4,'c3')
                k=4*(i+2)+3
                query(i,f'caption #{k} •',1,f'c{k}')
            else:
                query(i,'字',n,'c0')
                query(i,'第%06d行'%(i+30),1,'c'+str(i+30))
            query(i,'',n,'c0')
            select(i,1 if args.bilingual else 0,'after_query')
            if not args.bilingual:
                for action in ('Q','W'):
                    cut(i,action)
                    select(i,1 if action=='Q' else 2,'after_'+action)
            print('iteration',i,'complete',flush=True)
            save()
        report['indexes']=owner.client.request('studio_indexes')
        report['origin_modules'] = origins()
        if collector is not None:
            assert collector.active
        report['complete']=True
        progress('done')
    except Exception:
        errors.append(traceback.format_exc())
        save()
        raise
    finally:
        current=None
        if p and p.project:
            p._wait_for_autosave_worker(6)
            p.close_page()
        if w:
            w.close()
        pump(220)
        if collector is not None:
            collector.stop()


def run():
    parser=argparse.ArgumentParser()
    for key in ('tree','out','worker','movie'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--mode',choices=['old','index','default'],default='default')
    parser.add_argument('--count',type=int,choices=(1000,10000,100000),required=True)
    parser.add_argument('--repeat',type=int,default=2)
    parser.add_argument('--child',action='store_true')
    parser.add_argument('--bare-page', action='store_true',
                        help='diagnostic only: run without the desktop GUI thread collector')
    parser.add_argument('--phrase',action='store_true')
    parser.add_argument('--bilingual',action='store_true')
    parser.add_argument('--profile',action='store_true')
    parser.add_argument('--capture',action='store_true')
    parser.add_argument('--audit',action='store_true')
    parser.add_argument('--ordered',action='store_true')
    parser.add_argument('--redo',action='store_true')
    parser.add_argument('--detail',action='store_true')
    parser.add_argument('--limit',type=int,default=155)
    args=parser.parse_args()
    for key in ('tree','out','worker','movie'):
        setattr(args,key,getattr(args,key).resolve())
    if not os.getenv('DEVQ_JOB_ID'):
        raise RuntimeError('Run on devq only')
    sys.path.insert(0,str(args.tree/'scripts'))
    if args.child:
        main(args)
        return
    from isolated_windows_desktop import run_on_desktop
    from unified_sandbox import BASE
    assert args.out.is_relative_to(BASE) and not args.out.exists()
    args.out.mkdir(parents=True)
    env=dict(os.environ,QT_QPA_PLATFORM='windows',TWOBYTEASR_TEST_ROOT=str(args.out/'isolated'),
             PYTHONDONTWRITEBYTECODE='1',TWOBYTE_LIST_QUERY='1',PYTHONUTF8='1',
             **{'2BYTEASR_INSTALL_ROOT':str(args.tree),'2BYTEASR_DISABLE_DRIVE_SCAN':'1'})
    if args.mode=='default':
        env.pop('TWOBYTE_SUBTITLE_INDEX',None)
    else:
        env['TWOBYTE_SUBTITLE_INDEX']='1' if args.mode=='index' else '0'
    env["TWOBYTE_QUERY_PIN"]="0" if args.mode=="old" else "1"
    print('job',os.environ['DEVQ_JOB_ID'],os.environ.get('DEVQ_HELD'),flush=True)
    rc=run_on_desktop([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),*sys.argv[1:],'--child'],
                      cwd=args.tree,env=env,output=args.out/'private',timeout=args.limit)
    print('desktop exit',rc)
    print((args.out/'private/stderr.log').read_text('utf8',errors='replace')[-1500:])
    return rc


if __name__=='__main__':
    raise SystemExit(run())
