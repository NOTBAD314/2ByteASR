"""Opt-in RC1 workflow. Called only on the acceptance driver's disposable, open copy."""
from __future__ import annotations

import gc
import hashlib
import json
import time
from pathlib import Path

from .studio_acceptance_audit import require


def exercise(phase, window, p, out, app, wait, pump, log, step, shot, snap):
    from PySide6.QtCore import Qt, QPoint, QPointF, QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea
    from ..projects.document_read import read_cue_by_id, read_records_only
    from ..projects.studio_project import load_project, recoverable_autosave
    from ..projects.persistence_queue import queue_for
    from ..studio import studio_cut_flow as flow
    from ..studio.ai_rough_cut import plan_project_rough_cut, set_cues_cut_marks
    from ..studio.studio_rough_cut_marks import edit_marks
    from ..timeline.object_masks import Shape
    from ..timeline.selection_scope import SelectionScope
    from ..timeline.studio_commands import delete_cues_command, split_cue_command
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    from ..glossary.adaptive_ui import open_memory
    from ..glossary.adaptive_memory import path_for_memory

    doc, stack, tl, ctrl = p.project, p.undo_stack, p.timeline, p.cue_controller
    path = out/'case.2byteproj'
    keys = [c.id for c in read_records_only(doc)]
    require(len(keys) == 1350)
    now = time.perf_counter

    def cue(i):
        return read_cue_by_id(doc, keys[i])

    def drain():
        wait(lambda: p.video._paused and not p.video._playback_clock.exact_seek_pending
             and getattr(getattr(p, '_caption_seek_preparation', None), 'pending', None) is None, 6)
        pump(.14)

    def measure(label, call):
        begin = now()
        cpu = time.thread_time()
        call()
        command = now()
        app.processEvents()
        app.processEvents()
        log('gesture', kind=label, start=begin, command=(command-begin)*1000,
            ms=(now()-begin)*1000, cpu=(time.thread_time()-cpu)*1000,
            managed=not vars(doc)['_formal_owner'].legacy)

    def save():
        receipts=[]
        p.save(on_finished=lambda target,error:receipts.append((target,error)))
        wait(lambda:bool(receipts),30)
        require(receipts[0][0] and not receipts[0][1], str(receipts[0][1]))
        outcome=queue_for(p).last_formal
        require(outcome is not None)
        log("save-phases", **outcome.phases)

    if phase == 'rc1-restore':
        with step('recovery'):
            old_hash=hashlib.sha256(path.read_bytes()).hexdigest()
            ctrl.set_text(keys[450],cue(450).text+'首存')
            p._start_autosave_worker(p._autosave_generation)
            wait(lambda: not queue_for(p).busy,22)
            ctrl.set_text(keys[451],cue(451).text+'退出恢复')
            expected=cue(451).text
            expected_head=stack.index()
            require(expected_head>0 and not stack.isClean())
            probe=now()
            p.begin_close_page()
            wait(lambda:p._close_complete,28)
            profile=dict(p.last_close_profile)
            log("cleanup",ms=(now()-probe)*1000,profile=profile)
            require(profile.get("autosave_status")=="saved")
            target=recoverable_autosave(path)
            require(target is not None and target.resolve().is_relative_to(out))
            recovered=load_project(target, defer_caption_index=True)
            first=read_cue_by_id(recovered,keys[450])
            second=read_cue_by_id(recovered,keys[451])
            require(first.text.endswith("首存") and second.text==expected)
            require(len(read_records_only(recovered))==1350 and recovered.media.path==doc.media.path)
            require((second.start_ms,second.end_ms,second.style_id)==
                    (cue(451).start_ms,cue(451).end_ms,cue(451).style_id))
            require(old_hash==hashlib.sha256(path.read_bytes()).hexdigest())
            log("latest-restored", history=expected_head, rows=1350, original_unchanged=True)
        return
    if phase == 'rc1-perf':
        current = ''
        gc_events=[]
        paints=[]
        from PySide6.QtCore import QObject
        class Probe(QObject):
            def eventFilter(self, obj, ev):
                if current and ev.type()==QEvent.Paint and not paints:
                    paints.append(now())
                return False
        probe=Probe(p)
        p.cue_table.viewport().installEventFilter(probe)
        tl.installEventFilter(probe)
        p.context_drawer.installEventFilter(probe)
        def collection(stage, info):
            gc_events.append((now(), current, stage, info['generation'], info['collected']))
        gc.callbacks.append(collection)
        samples=[]
        def timed(action,call):
            nonlocal current
            current=action
            paints.clear()
            begin=now()
            cpu=time.thread_time()
            active=p._autosave_worker_running
            call()
            cmd=now()
            app.processEvents()
            first=now()
            painted=bool(paints)
            app.processEvents()
            samples.append(dict(action=action, start=begin, end=now(),
                         ms=round((now()-begin)*1000,3), cpu=round((time.thread_time()-cpu)*1000,3),
                         command=round((cmd-begin)*1000,3), first_pump=round((first-begin)*1000,3),
                         first_paint_start=round((paints[0]-begin)*1000,3) if paints else None,
                         paint_return_bound=round(((first if painted else now())-begin)*1000,3) if paints else None,
                         saving=active, compiling=p._ass_worker_running))
            current=''
        try:
            with step('performance'):
                for i in range(450,462):
                    key=keys[i]
                    timed('select',lambda:p.select_cue(key))
                    body=cue(i).text+'改'
                    timed('edit',lambda:ctrl.set_text(key,body))
                    require(cue(i).text==body)
                    timed('delete',lambda:stack.push(delete_cues_command(doc,[key],ctrl.model_changed)))
                    timed('undo',stack.undo)
                    require(cue(i).text==body)
                    row=cue(i)
                    timed('split',lambda:stack.push(split_cue_command(doc,key,(row.start_ms+row.end_ms)//2,
                                                                       body[:-1],body[-1:],ctrl.model_changed)))
                    stack.undo()
                    timed('zoom',lambda:p._zoom_timeline(1.25 if i%2 else .8))
                    timed('scroll',lambda:tl.set_visible_window(tl.visible_start_ms+250,tl.visible_duration_ms))
                    pump(.025)
                p._start_autosave_worker(p._autosave_generation)
                for i in range(22):
                    tab=2 if p.context_drawer.currentIndex()==1 else 1
                    timed('cold' if i<2 else 'hot',lambda:p._toggle_drawer(tab))
                for i in range(4):
                    timed("play",lambda: (p._toggle_playback(),wait(lambda:not p.video._paused,4)))
                    pump(.22)
                    timed("pause",lambda: (p._toggle_playback(),wait(lambda:p.video._paused,4)))
                timed('save',save)
                require(not p.session.runtime.subscriber_errors)
                shot('inspector')
        finally:
            gc.callbacks.remove(collection)
            p.cue_table.viewport().removeEventFilter(probe)
            tl.removeEventFilter(probe)
            p.context_drawer.removeEventFilter(probe)
            (out/'timings.json').write_text(json.dumps(dict(samples=samples,gc=gc_events)))
        return
    require(phase in ('rc1-work','rc1-dpi'))
    if phase == 'rc1-work':
        with step("noncurrent"):
            p.select_cue(keys[450])
            start=stack.index()
            ctrl.set_text(keys[450],cue(450).text+'验证')
            for i in (451,452):
                row=cue(i)
                measure('split',lambda:stack.push(split_cue_command(doc,row.id,(row.start_ms+row.end_ms)//2,
                                                                   row.text[:-1],row.text[-1:],ctrl.model_changed)))
            require(len(read_records_only(doc))==1352)
            require(p.selected_cue_id!=keys[453])
            measure('delete-other',lambda:stack.push(delete_cues_command(doc,[keys[453]],ctrl.model_changed)))
            require(len(read_records_only(doc))==1351)
            measure('undo',stack.undo)
            measure('redo',stack.redo)
            require(len(read_records_only(doc))==1351 and not vars(doc)['_formal_owner'].legacy)
            while stack.index()>start:
                stack.undo()
            pump()
        with step("multi-scrub"):
            ctrl.apply_selection_scope(SelectionScope.explicit(keys[450:453],keys[450]))
            require(set(ctrl.selected_cue_ids())==set(keys[450:453]))
            tl.set_visible_window(cue(450).start_ms-2200,11000)
            pump()
            x=(tl._content_right()+tl.TRACK_HEADER_WIDTH)//2
            y=tl.RULER_HEIGHT//2
            QTest.mousePress(tl, Qt.LeftButton, pos=QPoint(x,y))
            try:
                for dx in range(10,101,10):
                    point=QPointF(x+dx,y)
                    app.sendEvent(tl,QMouseEvent(QEvent.MouseMove,point,tl.mapToGlobal(point),Qt.NoButton,Qt.LeftButton,Qt.NoModifier))
                    pump(.02)
            finally:
                QTest.mouseRelease(tl,Qt.LeftButton,pos=QPoint(x+100,y))
            drain()
            log('scrub',ms=tl.playhead_ms)
        with step("mask"):
            track=next(t for t in doc.video_tracks if t.clips)
            clip=next(c for c in track.clips if c.timeline_in_ms<=tl.playhead_ms<c.timeline_out_ms)
            tl.selected_video_track_id,tl.selected_video_clip_id=track.id,clip.id
            if track.locked:
                p._unlock_selected_video_track()
            require(not track.locked)
            p.object_mask_button.setChecked(True)
            owner=p.video.object_masks
            owner.set_tool("rect")
            wait(lambda:owner.target and owner.frame is not None and owner.paused,7)
            start=stack.index()
            owner.new_mask()
            owner.commit_shape(Shape.box("rect",(.25,.20,.65,.65)))
            require(owner.current() and stack.index()==start+1)
            pump(.3)
            shot('mask')
            p.object_mask_button.setChecked(False)
            stack.undo()
            require(stack.index()==start)
    with step('cut-layout'):
        p._open_clip_assistant()
        p.highlight_panel.set_tool('rough')
        panel=flow.panel_of(p)
        wait(lambda:panel and panel.isVisible())
        shot('assistant')
        ids=keys[455:462:3]
        edit_marks(p,doc,set_cues_cut_marks,ids,marked=True,refresh_ids=ids)
        flow.refresh(p)
        pump(.3)
        require(panel.list.rows)
        area=panel.findChild(QScrollArea,'cutListArea')
        require(area is not None)
        def visible(widget):
            pos=widget.mapTo(panel,QPoint(0,0))
            return widget.isVisible() and panel.rect().contains(widget.rect().translated(pos))
        if phase=='rc1-dpi':
            # A real splitter reseats the actual tool host at short heights.
            sizes=p.workspace_splitter.sizes()
            if len(sizes)==2:
                height=max(160,sizes[0]-max(0,panel.height()-190))
                p.workspace_splitter.setSizes([height,max(1,sum(sizes)-height)])
                pump(.25)
        panel.grab().save(str(out/'list-top.png'))
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
        pump(.2)
        panel.grab().save(str(out/'list-bottom.png'))
        shot('cut')
        log('layout',dpi=panel.devicePixelRatioF(), height=panel.height(),
            scroll=area.verticalScrollBar().maximum(), title=panel.list_title.shown(),
            apply=visible(panel.apply_button), listen=visible(panel.play_button), row_height=panel.list.height())
        require(visible(panel.apply_button) and visible(panel.play_button))
        require(not panel.list_title.is_elided() and panel.list.height()>=56)
    if phase=='rc1-dpi':
        return
    with step('audition-apply'):
        plan=plan_project_rough_cut(doc)
        require(1<len(plan.cut_ranges)<=4 and not plan.blocked,str(plan.blocked))
        row=next(r for r in panel.list.rows if r.cut)
        flow.listen(p,row,'content')
        wait(lambda:not p.video._paused,4)
        pump(.42)
        flow.stop_listening(p)
        drain()
        before=snap()
        idx=stack.index()
        flow.apply(p)
        wait(lambda: not getattr(p,'_rough_cut_request',None),15)
        require(stack.index()==idx+1 and before[0]-timeline_duration_ms(doc)==plan.total_cut_ms)
        log('applied',intervals=len(plan.cut_ranges),ms=plan.total_cut_ms,history=stack.index()-idx)
        pump()
        shot('cut-done')
        stack.undo()
        pump()
        require(snap()==before)
    with step('memory'):
        dialog=open_memory(window)
        pump(.45)
        require(dialog.isVisible() and path_for_memory().resolve().is_relative_to(out))
        dialog.grab().save(str(out/'memory.png'))
        dialog.close()
