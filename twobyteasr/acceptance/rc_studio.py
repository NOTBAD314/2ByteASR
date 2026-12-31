"""Opt-in desktop verification, scoped by studio_acceptance_audit.audit_directory."""
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter as now, sleep, time
import traceback
from contextlib import contextmanager

from .studio_acceptance_audit import require


def start(window, out):
    from PySide6.QtWidgets import QApplication, QDialog
    from PySide6.QtCore import QTimer
    app = QApplication.instance()
    p = window.studio_page
    phase = os.environ.get('TWOBYTEASR_RC_CASE', 'edit')
    path = out/'case.2byteproj'
    require(path.is_relative_to(out) and path.is_file() and not path.is_symlink())
    require(Path(os.environ['2BYTEASR_USER_DATA_ROOT']).resolve().is_relative_to(out))
    started = now()
    records = []
    def log(action, **values):
        records.append(dict(action=action, sec=round(now()-started, 4), **values))
        (out/'results.json').write_text(json.dumps(records, ensure_ascii=False, indent=1, default=str), encoding='utf8')
    def shot(name):
        window.screen().grabWindow(int(window.winId())).save(str(out/(name+'.png')))
    def pump(seconds=.18):
        end = now()+seconds
        while now()<end:
            app.processEvents()
            sleep(.004)
    def wait(test, timeout=12):
        end = now()+timeout
        while not test():
            if now()>end:
                raise TimeoutError(str(test))
            app.processEvents()
            sleep(.004)
    @contextmanager
    def step(name):
        t = now()
        try:
            yield
            log(name, ok=True, ms=round((now()-t)*1000, 2))
        except Exception:
            log(name, ok=False, error=traceback.format_exc()[-950:])
            shot('failed-'+name)
    def modal():
        d = app.activeModalWidget()
        if isinstance(d, QDialog) and not d.property('walked'):
            d.grab().save(str(out/'dialog.png'))
            log('modal', title=d.windowTitle())
            d.reject()
    guard = QTimer(window)
    guard.timeout.connect(modal)
    guard.start(500)
    try:
        log('home', exe=sys.executable, frozen=getattr(sys,'frozen',False), dpi=window.devicePixelRatioF(),
            startup_s=time()-float(os.environ['TWOBYTEASR_RC_START']), cwd=Path.cwd(), profile=os.environ['2BYTEASR_USER_DATA_ROOT'])
        shot('home')
        if os.environ.get('TWOBYTEASR_PORTABLE_RC1') == '1':
            from ..test_isolation import require_isolated_paths
            from ..glossary.adaptive_memory import path_for_memory
            from ..local_mcp.mcp_common import pipe_name
            from ..app.single_instance import SingleInstanceGuard
            expected='Rust Studio' if os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1' else 'RC1'
            require(expected in window.windowTitle(), 'isolated title')
            require(path_for_memory().resolve().is_relative_to(out), 'Memory database escaped')
            log('isolation', memory=True, update_disabled=os.environ.get('TWOBYTEASR_DISABLE_UPDATE_CHECK'),
                pipe=pipe_name(), instance=SingleInstanceGuard.application_name(),
                paths={k:str(v) for k,v in require_isolated_paths('RC1',emit=lambda *_:None).items()})
        if phase == 'daily-home':
            with step('settings'):
                # SpringDialog.exec runs a nested event loop with a non-modal
                # window. QApplication.activeModalWidget cannot see it.
                seen=[]
                def dismiss():
                    settings=getattr(window,'_application_settings_dialog',None)
                    if settings is not None and settings.isVisible() and not seen:
                        seen.append(True)
                        settings.grab().save(str(out/'settings.png'))
                        settings.reject()
                closer=QTimer(window)
                closer.timeout.connect(dismiss)
                closer.start(350)
                try:
                    window.app_settings_button.click()
                finally:
                    closer.stop()
                require(seen and getattr(window,'_application_settings_dialog',None) is None)
            with step('blank'):
                window._enter_workbench()
                wait(lambda:p.project is not None and p.timeline.isVisible() and p.project_path,20)
                require(Path(p.project_path).resolve().is_relative_to(out))
                require(not p.project.media.path and p.cue_model.rowCount()==0)
                pump(.45)
                shot('blank')
            return
        if phase == 'rc1-media':
            from .rc_packet import run as packet_run
            from .rc_srt import run as srt_run
            with step('short-packet'):
                result=packet_run(out, app, short_fixture=True)
                require(all(result[k].get("completed") for k in ("sample","single","join","smart","burn","full","cancel")))
                require(result["cancel"]["cancelled_clean"])
                require(result["smart"]["packet"]["strategy"]=="SMART_RENDER")
                require(result["smart"]["packet"]["encoded_frames"] and result["smart"]["packet"]["copied_packets"])
                require(all(result[k]["unchanged"]==dict(video=True,audio=True) for k in ("single","join")))
                require(result["burn"]["subtitle_pixels"]>100 and result["burn"]["upper_pixels"]==0)
            with step('srt'):
                window.subtitle_studio_button.click()
                pump(.4)
                require(p.isVisible())
                srt_run(out, app, page=p)
            return
        if phase == 'packet':
            with step('packet'):
                from .rc_packet import run
                result=run(out, app)
                require(all(result.get(k,{}).get('completed') for k in
                            ('plan61','seam','cancel','sample','single','join','mix','full','burn')))
                require(result['cancel']['cancelled_clean'])
                require(all(result[k]['plan_matches'] for k in ('single','join','mix','seam')))
                require(all(result[k]['unchanged']==dict(video=True,audio=True) for k in ('single','join')))
                require(result['mix']['unchanged']==dict(video=True,audio=False))
                require(result['burn']['subtitle_pixels']>100 and result['burn']['upper_pixels']==0)
                plan=result['plan61']['planned']
                require(plan['copied_packets']==510180 and plan['encoded_frames']==44)
                gap=result['seam']['gap']
                require(gap['expected']==gap['decoded'] and gap['zero_before_encode'] and gap['lag_samples']==[0,0])
            with step('srt'):
                from .rc_srt import run
                run(out, app)
            return
        if phase in ('pages','rc1-pages'):
            from PySide6.QtWidgets import QAbstractButton
            log('buttons', items=[(w.text(),w.toolTip()[:40]) for w in window.findChildren(QAbstractButton) if w.isVisible()][:80])
            for name in (('model_workshop_button','return_recognition_button') if phase == 'rc1-pages'
                         else ('model_workshop_button','return_recognition_button','app_settings_button')):
                with step(name):
                    button = getattr(window,name)
                    require(button.isVisible() and button.isEnabled())
                    button.click()
                    pump(.65)
                    shot(name)
            with step('report'):
                from ..diagnostics.support_dialog import open_support_dialog
                feedback=open_support_dialog(window)
                pump(.3)
                require(feedback.isVisible())
                feedback.grab().save(str(out/'report.png'))
                feedback.close()
            with step('terms'):
                window._manage_terms()
                pump(.6)
                require(window.term_library_page.isVisible())
                shot('terms')
            with step('memory'):
                from ..glossary.adaptive_ui import open_memory
                dialog=open_memory(window)
                pump(.2)
                require(dialog.isVisible())
                dialog.grab().save(str(out/'memory.png'))
                dialog.close()
            return
        from PySide6.QtCore import QEvent,QPoint,QPointF,Qt
        from PySide6.QtGui import QInputMethodEvent,QMouseEvent,QWheelEvent
        from PySide6.QtTest import QTest
        from ..projects.document_read import read_records_only,read_cue_by_id
        from ..projects.project_read_cache import stats
        from ..timeline.studio_edit_sequence import timeline_duration_ms,sequence_of,projected_cues
        from ..studio import studio_cut_flow as flow
        from ..studio.ai_rough_cut import plan_project_rough_cut
        from ..exports.studio_render_queue import get_render_queue
        from ..timeline.studio_commands import delete_cues_command
        from ..projects.project_range import set_range,validated_range
        window.subtitle_studio_button.click()
        pump(.3)
        require(p.isVisible(), 'Studio page not visible')
        flag=[]
        t=now()
        p.open_project(path,on_ready=lambda:flag.append(True))
        wait(lambda:flag and p.cue_model.rowCount() and p.video.controller,75 if phase=='unified-export' else 35)
        info=stats().get('last_large_read') or {}
        require(Path(p.project_path).resolve()==path)
        if os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1':
            from ..projects.unified_document import attached
            authority=attached(p.project)
            require(authority is not None and not authority.broken, 'Rust Document not bound')
            log('rust_owner',status=authority.client.request('studio_status'),pid=authority.client.proc.pid)
        log('open', ms=(now()-t)*1000, rows=p.cue_model.rowCount(), journal=info.get('journal'),
            detached=info.get('detached_nodes'), detached_bytes=info.get('detached_bytes'))
        if phase.startswith('rc1-'):
            require(info.get('journal',{}).get('backend')=='rust' and info.get('detached_nodes',0)>0, 'native read not proven')
        if phase == 'unified-export':
            require(getattr(sys,'frozen',False) and os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1')
            require(Path(os.environ['TWOBYTEASR_RC1_AUDIT_ROOT']).resolve()==out.resolve())
            require(p.cue_model.rowCount()==478 and authority.client.info['counts']['video']==149)
            pump(.6)
            shot('studio')
            began=now()
            p.studio_render_button.click()
            wait(lambda:p.export_workspace is not None and p.export_workspace.isVisible())
            space=p.export_workspace
            require(space.directory.isEnabled() and space.filename.isEnabled())
            log('workspace',ms=(now()-began)*1000)
            wait(lambda:space._preflight.ready or space._preflight.error,50)
            require(space._preflight.ready and space._preflight.checked.advanced, str(space._preflight.error))
            log('preflight',ms=(now()-began)*1000)
            folder=out/'exports'
            folder.mkdir()
            space.directory.setText(str(folder))
            space.filename.setText('S6-Studio-Core')
            space.burn_captions.setChecked(True)
            wait(lambda:space.encoder.findData('h264_nvenc')>=0,25)
            space.encoder.setCurrentIndex(space.encoder.findData('h264_nvenc'))
            done,errors,frames=[],[],[]
            space.render_succeeded.connect(lambda dest:done.append(str(dest)))
            space.render_failed.connect(lambda error:errors.append(str(error)))
            def progress(_generation,payload):
                try:
                    frame=int(payload.get('frame') or 0)
                except (TypeError,ValueError):
                    return
                if frame and (not frames or frame>=frames[-1]+1800):
                    frames.append(frame)
                    log('progress',frame=frame,ms=(now()-sent)*1000)
            sent=now()
            space.progress_updated.connect(progress)
            pump(.45)
            wait(space.export_button.isEnabled,25)
            scope=space._range_seconds()
            destination=Path(space.export_target().full_path)
            require(destination.resolve()==folder/'S6-Studio-Core.mp4' and not destination.exists())
            require(not space.shadow_compat.isChecked() and space.burn_captions.isChecked())
            require(space.delivery_mode.currentData()=='auto' and space.encoder.currentData()=='h264_nvenc')
            require(scope[0]==0 and abs(scope[-1]-1094.06)<.001)
            shot('export')
            sent=now()
            log('export_started',scope=scope,shadow_compat=False,encoder=space.encoder.currentData(),
                route=space.delivery_mode.currentData(),path=str(destination))
            space.export_button.click()
            wait(lambda:done or errors,495)
            require(not errors and Path(done[0]).resolve()==destination and destination.stat().st_size>0, str(errors))
            log('export_done',ms=(now()-sent)*1000,bytes=destination.stat().st_size)
            p._close_export_workspace()
            return
        pump(.45)
        def locks():
            return [x.locked for x in p.project.video_tracks+p.project.audio_tracks]+[sequence_of(p.project).video_track_locked]
        def rows():return read_records_only(p.project)
        def cue(i):return read_cue_by_id(p.project,keys[i])
        def duration():return timeline_duration_ms(p.project)
        def snap():
            lanes=[[(c.timeline_in_ms,c.timeline_out_ms,c.source_in_ms,c.source_out_ms) for c in lane.clips] for lane in p.project.video_tracks+p.project.audio_tracks]
            return [duration(),len(rows()),hashlib.sha256(str((lanes,[(c.id,c.start_ms,c.end_ms,c.text,c.style_id) for c in rows()])).encode()).hexdigest(),
                    locks(),str(p.project.media.path),cue(1).appearance_override.get('font_family')]
        keys=[c.id for c in rows()]
        tl=p.timeline
        stack=p.undo_stack
        shot('studio')
        if phase=='unified-work':
            from ..projects.unified_document import attached,bind,release
            from ..projects.save_ownership import bind_studio_reader
            from ..projects.studio_project import load_project
            from ..studio.native_intent import NativeCursor
            from ..timeline.studio_selection import ClipSelection
            core=attached(p.project)
            require(core is not None and core.head!='')
            baseline=core.head
            source=core.client.request('get',id='video:v0')['source']
            with step('native_cut'):
                tl._publish_clip_selection(ClipSelection())
                p.cue_controller.cancel_selection()
                p._seek(1.)
                pump(.4)
                tl.setFocus()
                tl.set_playhead(1000)
                prior=stack.index()
                QTest.keyClick(tl,Qt.Key_Q)
                pump(.3)
                require(stack.index()==prior+1 and isinstance(stack.command(prior),NativeCursor),
                        'Native keyboard cut was not admitted')
                accepted=core.head
                require(core.client.request('get',id='video:v0')['source']==source+1000)
                stack.undo()
                require(core.head==baseline and core.client.request('get',id='video:v0')['source']==source)
                stack.redo()
                require(core.head==accepted and core.client.request('get',id='video:v0')['source']==source+1000)
                shot('native-cut')
            with step('reopen_accepted'):
                saved=[]
                p.project_controller.save(on_finished=lambda dest,err:saved.append((dest,err)))
                wait(lambda:bool(saved),35)
                require(saved[0][1] is None and Path(saved[0][0]).resolve()==path,str(saved))
                with path.open('rb') as stream:
                    require(stream.read(8)==b'2BYTES01','missing Studio checkpoint')
                log('durable_checkpoint',phases=getattr(p,'_last_save_timeline',{}).get('phases',{}))
                loaded=load_project(path,apply_annotations=False)
                bind_studio_reader(loaded)
                try:
                    disk=bind(loaded)
                    require(disk.head==accepted and disk.client.request('get',id='video:v0')['source']==source+1000)
                    disk.checkout(baseline)
                    require(disk.client.request('get',id='video:v0')['source']==source)
                    log('accepted_revision',head=core.head,revision=core.client.revision)
                finally:
                    release(loaded)
            return
        if phase.startswith('rc1-'):
            from .rc1_studio import exercise
            exercise(phase, window, p, out, app, wait, pump, log, step, shot, snap)
            return
        if phase=='round-two':
            from .round_two import exercise
            exercise(window, p, out, app, wait, pump, log, step, shot)
            return
        if phase=='words-tracks':
            from .words_and_tracks import exercise
            exercise(window, p, out, app, wait, pump, log, step, shot)
            return
        if phase=='smooth-edits':
            from .smooth_edits import exercise
            exercise(window, p, out, app, wait, pump, log, step, shot)
            return
        if phase=='nothing-lost':
            from .nothing_lost import exercise
            exercise(window, p, out, app, wait, pump, log, step, shot)
            return
        if phase=='data-safety':
            from .data_safety import exercise
            exercise(window, p, out, app, wait, pump, log, step, shot)
            return
        if phase=='review-desk':
            from .review_desk import exercise
            exercise(window, p, out, app, wait, pump, log, step, shot)
            return
        if phase=='daily-review':
            with step('cut-panel'):
                p._open_clip_assistant()
                p.highlight_panel.set_tool('rough')
                panel=flow.panel_of(p)
                wait(lambda:panel.isVisible())
                panel.tune_button.click()
                pump(.45)
                require(panel.tune.reading.findData(True)>=0)
                shot('paragraph')
            with step('proofread'):
                window._show_glossary_proofread(path, p.project, studio=p)
                wait(lambda:window._ensure_proofread_surface().isVisible())
                pump(.5)
                shot('proofread')
            return
        if phase=='tools':
            with step('audio'):
                button=p.audio_process_button
                menu=button.menu()
                menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
                pump(.35)
                require(menu.isVisible() and menu.actions())
                menu.grab().save(str(out/'audio.png'))
                menu.close()
            with step('cover'):
                controller=p.cover_controller
                controller.open_blank_from_menu()
                wait(lambda:controller.editor is not None and controller.editor.isVisible(),8)
                pump(.4)
                controller.editor.grab().save(str(out/'cover.png'))
                controller.editor.close()
                pump()
            with step('recognition'):
                p._open_recognition_sheet()
                pump(.65)
                shot('recognition')
                require(p._recognition_sheet.isVisible())
                QTest.keyClick(window,Qt.Key_Escape)
                pump(.3)
            return
        if phase=='reopen':
            require(snap()==json.loads((out/'saved.json').read_text('utf8')))
            require(cue(1).text.endswith('测试') and cue(1).appearance_override.get('font_family'))
            log('reopen',ok=True,locks=locks(),font=cue(1).appearance_override.get('font_family'),undo_stack=stack.count())
            return
        if phase=='bulk':
            with step('cut'):
                from types import SimpleNamespace
                from ..studio.ai_rough_cut import merge_analysis_result,change_selection
                from ..studio.studio_rough_cut_marks import edit_marks
                record=json.loads((out/'plan.json').read_text('utf8'))
                require(all(locks()))
                p._open_clip_assistant()
                p.highlight_panel.set_tool('rough')
                panel=flow.panel_of(p)
                wait(lambda:panel.isVisible())
                edit_marks(p,p.project,merge_analysis_result,SimpleNamespace(intervals=record['data'],suggestions={}))
                edit_marks(p,p.project,change_selection,{x['id']:True for x in record['data']['records'] if x['decision']=='remove'})
                flow.refresh(p)
                pump()
                require(not panel.can_apply)
                panel.grab().save(str(out/'locked.png'))
                p._video_track_action(p.project.video_tracks[0].id,'locked')
                pump(.25)
                flow.refresh(p)
                plan=plan_project_rough_cut(p.project)
                log('plan',count=len(plan.cut_ranges),ms=plan.total_cut_ms,locked=locks())
                require([list(r) for r in plan.cut_ranges]==record['ranges'])
                panel.order.setCurrentIndex(1)
                panel.list.look_at(0,tell=False)
                pump(.14)
                panel.grab().save(str(out/'list.png'))
                before=snap()
                idx=stack.index()
                ticks=[]
                timer=QTimer(p)
                timer.timeout.connect(lambda:ticks.append(now()))
                timer.start(10)
                t=now()
                panel.apply.emit()
                returned=now()
                wait(lambda:stack.index()>idx or not getattr(p,'_rough_cut_request',None),25)
                timer.stop()
                end=now()
                ticks=[t,*ticks,end]
                log('batch',ms=(end-t)*1000,dispatch=(returned-t)*1000,beats=len(ticks)-2,
                    max_gap=max((y-x)*1000 for x,y in zip(ticks,ticks[1:])),
                    inner_gap=max([0]+[(y-x)*1000 for x,y in zip(ticks[1:-1],ticks[2:-1])]))
                require(stack.index()==idx+1)
                after=snap()
                require(after[:2]==[3969988,1258])
                pump()
                stack.undo()
                pump()
                require(snap()==before)
                stack.redo()
                pump()
                require(snap()==after)
                log('roundtrip',before=before,after=after,ok=True)
            return
        if phase=='frames':
            from .rc_frames import exercise
            probe=out/'cadence.exe'
            require(hashlib.sha256(probe.read_bytes()).hexdigest()=='28129d9a7b4e6cc42e6ef96aed9d826c561da81b9a85f90dfe61797c2b539ee5')
            window.showNormal()
            window.resize(1860,1030)
            window.move(0,0)
            window.show()
            window.raise_()
            pump(.65)
            for gesture in ('marquee','zoom','play_zoom'):
                with step(gesture):
                    if gesture=='play_zoom':
                        p._seek(5.3)
                        pump(.35)
                        p._toggle_playback()
                        wait(lambda:not p.video._paused)
                    exercise(p,gesture,out/gesture,probe,3.1)
            if not p.video._paused:p._toggle_playback()
            return
        if phase=='perf':
            samples=[]
            def timed(action, fn):
                t=now()
                fn()
                cmd=now()
                app.processEvents()
                sleep(.004)
                app.processEvents()
                samples.append([action,(cmd-t)*1000,(now()-t)*1000])
            old=stack.index()
            with step('perf'):
                for i in range(450,470):
                    key=keys[i]
                    original=cue(i).text
                    timed('select',lambda:p.select_cue(key))
                    timed('edit',lambda:p.cue_controller.set_text(key, original+'改'))
                    timed('delete',lambda:stack.push(delete_cues_command(p.project,[key],p.cue_controller.model_changed)))
                    require(len(rows())==1349)
                    timed('undo',stack.undo)
                    require(cue(i).text==original+'改')
                    QTest.qWait(25)
                for i in range(22):
                    tab=2 if p.context_drawer.currentIndex()==1 else 1
                    timed('cold' if i<2 else 'hot',lambda:p._toggle_drawer(tab))
            log('samples',values=samples)
            return
        if phase in ('background','cancel-background'):
            with step('background'):
                set_range(p.project,0,10000,stack)
                p._open_render_dialog()
                pump(.45)
                w=p.export_workspace
                w.directory.setText(str(out))
                w.filename.setText('export10')
                w.burn_captions.setChecked(True)
                require(w._range_seconds()==(0.,10.,10.) and Path(w.export_target().full_path).resolve().parent==out)
                shot('export')
                queue=get_render_queue(w.ffmpeg,start=False)
                require(not queue.summaries())
                w._export_in_background()
                wait(lambda:p.export_workspace is None)
                p.select_cue(keys[2])
                pump(.23)
                shot('background')
                if phase == 'cancel-background':
                    wait(lambda: queue.summaries()[0]['status']=='Rendering', 15)
                    row = queue.summaries()[0]
                    start_cancel = now()
                    require(queue.cancel(row['id']))
                    wait(lambda:queue.summaries()[0]['status'] in ('Completed','Failed','Cancelled'),18)
                    log('cancelled',ms=(now()-start_cancel)*1000,status=queue.summaries()[0]['status'])
                    require(queue.summaries()[0]['status']=='Cancelled' and not Path(row['output_path']).exists())
                    return
                with step('loaded'):
                    wait(lambda:queue.summaries()[0]['status'] in ('Rendering','Completed','Failed'),15)
                    for paused in (False,True):
                        if paused:pump(.6)
                        t=now()
                        p.video.set_paused(paused)
                        wait(lambda:p.video._paused==paused)
                        log('transport',paused=paused,ms=(now()-t)*1000,state=queue.summaries()[0]['status'])
                        if not paused:
                            for mult in (1.15,1/1.15,1.15,1/1.15):
                                t=now()
                                p._zoom_timeline(mult)
                                app.processEvents()
                                log('loaded-zoom',ms=(now()-t)*1000,state=queue.summaries()[0]['status'])
                wait(lambda:queue.summaries()[0]['status'] in ('Completed','Failed','Cancelled'),55)
                row=queue.summaries()[0]
                log('queue',state=row['status'],error=str(row.get('error'))[:270])
                require(row['status']=='Completed')
            return
        def back(index):
            while stack.index()>index:stack.undo()
            pump()
        with step('play'):
            p._seek(.6)
            pump(.33)
            a=tl.playhead_ms
            t=now()
            QTest.mouseClick(p.play_button,Qt.LeftButton)
            wait(lambda:not p.video._paused and tl.playhead_ms>a)
            log('playhead',ms=(now()-t)*1000)
            wait(lambda:tl.playhead_ms>a+800)
            shot('play')
            p.video.controller.screenshot_to_file(str(out/'mpv.png'), mode='window', fast=True)
            log('hardware', hwdec=p.video.controller.observed_property('hwdec-current'))
            pump(.25)
            t=now()
            QTest.mouseClick(p.play_button,Qt.LeftButton)
            wait(lambda:p.video._paused)
            log('pause',ms=(now()-t)*1000)
        if not p.video._paused:p._toggle_playback()
        with step('text'):
            from ..studio.cue_list_inline_edit import begin_list_inline_edit
            p.select_cue(keys[1])
            pump()
            begin_list_inline_edit(p,keys[1],'original')
            field=p._list_inline_editor.fields['original']
            require(field.isVisible())
            QTest.keyClick(field,Qt.Key_End,Qt.ControlModifier)
            event=QInputMethodEvent()
            event.setCommitString('测试')
            app.sendEvent(field,event)
            QTest.keyClick(field,Qt.Key_Return)
            pump()
            require(cue(1).text.endswith('测试'))
            p.cue_search.setText('测试')
            pump()
            log('search',count=p.cue_model.rowCount())
            p.cue_search.clear()
            pump()
        old=stack.index()
        with step('split-delete-merge'):
            for i in (2,3,4,6,7,10,12):
                c=cue(i)
                p.select_cue(c.id)
                p._split_at(c.id,(c.start_ms+c.end_ms)//2)
                if len(rows())==1352:break
            require(len(rows())==1352)
            p.select_cue(keys[8])
            p._delete_current()
            require(len(rows())==1351)
            stack.undo()
            require(len(rows())==1352)
            stack.redo()
            require(len(rows())==1351)
            p.select_cue(keys[2])
            p._merge_next()
            require(len(rows())==1350)
        back(old)
        with step('font'):
            p.select_cue(keys[1])
            p._show_context_panel()
            p.context_drawer.setCurrentIndex(1)
            pump(.35)
            p.style_scope.setCurrentIndex(p.style_scope.findData('current'))
            pump()
            family='Microsoft YaHei' if p.style_font.currentText()!='Microsoft YaHei' else 'SimHei'
            p.style_font.commit_family(family)
            p.style_controller.flush_pending_application()
            pump(.5)
            require(cue(1).appearance_override.get('font_family')==family)
            shot('font')
        old=stack.index()
        with step('all-style'):
            p.style_scope.setCurrentIndex(p.style_scope.findData('all'))
            pump()
            from ..caption_style.scoped_style import effective_layer_style
            new_family='SimHei' if family!='SimHei' else 'Microsoft YaHei'
            p.style_font.commit_family(new_family)
            p.style_controller.flush_pending_application()
            wait(lambda:stack.index()>old)
            pump(.35)
            size=p.style_font_size.value()+1
            before_size=stack.index()
            field=p.style_font_size.lineEdit()
            field.setFocus()
            field.selectAll()
            QTest.keyClicks(field,str(int(size)))
            QTest.keyClick(field,Qt.Key_Tab)
            wait(lambda:stack.index()>before_size or getattr(p,'_style_application_busy',False))
            require(p.style_controller.flush_pending_application())
            pump(.5)
            shot('all-style')
            for i in (20,450,900,1300):
                style=effective_layer_style(p.project,cue(i))
                require((style.font_family,style.font_size)==(new_family,size),
                        f'cue {i}: {style.font_family} {style.font_size} vs {new_family} {size}')
        back(old)
        with step('zoom'):
            p.select_cue(keys[4])
            tl.set_visible_window(4400,11000)
            pump(.3)
            span=tl.visible_duration_ms
            point=QPointF((tl._content_right()+tl.TRACK_HEADER_WIDTH)//2,tl.RULER_HEIGHT//2)
            QTest.mouseClick(tl,Qt.LeftButton,pos=point.toPoint())
            pump()
            t=now()
            for i in range(32):
                app.sendEvent(tl,QWheelEvent(point,tl.mapToGlobal(point),QPoint(),QPoint(0,30 if i<18 else -30),Qt.NoButton,Qt.ControlModifier,Qt.ScrollUpdate,False))
                pump(.098)
            log('zoom',before=span,after=tl.visible_duration_ms,seconds=now()-t)
            require(span!=tl.visible_duration_ms)
        old=stack.index()
        with step('drag'):
            target=cue(4)
            p.select_cue(target.id)
            tl.set_visible_window(5300,9200)
            pump(.3)
            x=round(tl._time_to_x((target.start_ms+target.end_ms)//2))
            y=round(tl._cue_band(target,tl._track_layout()[0][target.speaker_id]).center().y())
            hit,mode=tl._cue_at(QPoint(x,y))
            require(hit and hit.id==target.id)
            before=target.start_ms
            QTest.mousePress(tl,Qt.LeftButton,pos=QPoint(x,y))
            try:
                require(tl._drag)
                for i in range(42):
                    point=QPointF(x+2+i*2,y)
                    app.sendEvent(tl,QMouseEvent(QEvent.MouseMove,point,tl.mapToGlobal(point),Qt.NoButton,Qt.LeftButton,Qt.NoModifier))
                    pump(.074)
            finally:QTest.mouseRelease(tl,Qt.LeftButton,pos=QPoint(x+84,y))
            pump(.25)
            require(cue(4).start_ms!=before and stack.index()==old+1)
        back(old)
        with step('save'):
            saved=[]
            p.save(on_finished=lambda target,error:saved.append((target,error)))
            wait(lambda:bool(saved),25)
            require(saved[0][0] and not saved[0][1])
            pump(.38)
            (out/'saved.json').write_text(json.dumps(snap()),encoding='utf8')
        with step('srt'):
            from ..exports.studio_subtitle_export import export_subtitle_artifacts,SubtitleExportOptions
            from ..exports.srt_codec import parse_srt
            artifacts=export_subtitle_artifacts(p.project,out,'short',SubtitleExportOptions())
            file=next(a.path for a in artifacts if a.path.suffix=='.srt')
            items,err=parse_srt(file.read_text('utf-8-sig'))
            require(not err and [(c.start_ms,c.end_ms) for c in items]==[(c.start_ms,c.end_ms) for c in projected_cues(p.project)])
        with step('listen'):
            p._open_clip_assistant()
            p.highlight_panel.set_tool('rough')
            panel=flow.panel_of(p)
            wait(lambda:panel.isVisible())
            p._toggle_rough_cut_cue(keys[2])
            flow.refresh(p)
            pump(.3)
            row=next(r for r in panel.list.rows if r.cut)
            panel.listen.emit(row,'after')
            wait(lambda:bool(p._rough_cut_seam_session) and not p.video._paused)
            a=tl.playhead_ms
            wait(lambda:tl.playhead_ms!=a,4)
            shot('listen')
            flow.stop_listening(p)
    except Exception:
        log('fatal',ok=False,error=traceback.format_exc()[-1200:])
        shot('error')
    finally:
        guard.stop()
        actor = getattr(p, '_ass_actor', None)
        if actor is not None and hasattr(actor, 'telemetry'):
            (out/'ass.json').write_text(json.dumps(actor.telemetry()), encoding='utf8')
        if getattr(p,'undo_stack',None) is not None and p.project and Path(p.project_path).resolve()==path:
            p.undo_stack.setClean()
        bad=any(r.get('ok') is False for r in records)
        log('closing',ok=not bad)
        window.result_exit_code=int(bad)
        window.close()
