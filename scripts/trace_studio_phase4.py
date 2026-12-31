"""Opt-in Windows attribution. The normal benchmark never imports this module.

    python scripts/trace_studio_phase4.py COPY.2byteproj NEW_TMP_DIR --source TREE

Every suppression is confined to this disposable process. Never use this
diagnostic as the product speed result. The measured stack partitions elapsed
time into mutually exclusive intervals, including reentrant Qt deliveries.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import cProfile
import gc
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from unittest.mock import patch

clock = time.perf_counter_ns


class Trace:
    def __init__(self):
        self.row = None
        self.group = "unassigned"
        self.main = threading.get_ident()
        self.skip = ""
        self.regions = {}

    @contextmanager
    def part(self, group, name):
        if self.row is None or threading.get_ident() != self.main:
            yield
            return
        old = self.group
        self.tick(group)
        self.row["calls"][name] += 1
        self.row["first_ms"].setdefault(name, round((self.at-self.begin)/1e6, 3))
        try:
            yield
        finally:
            self.tick(old)

    def tick(self, group):
        now = clock()
        self.row["exclusive_ms"][self.group] += (now-self.at)/1e6
        self.at = now
        self.group = group

    def hook(self, target, name, group, *, isolate=False):
        if not hasattr(target, "__dict__"):
            target = type(target)
        original = getattr(target, name, None)
        if not callable(original):
            return
        def wrapper(*args, **kw):
            if self.row is None or threading.get_ident()!=self.main:
                return original(*args, **kw)
            if isolate and self.skip in (group,"views" if group in ("inspector","preview","style") else group):
                self.row["skipped"][name] += 1
                return False
            if name=="update":
                caller=sys._getframe(1)
                action="full" if not args else "patch"
                self.row["calls"][f"update_{action}:{caller.f_code.co_name}"]+=1
            with self.part(group,name):
                return original(*args, **kw)
        try:
            setattr(target, name, wrapper)
        except (TypeError, AttributeError):
            if not isinstance(target,type):
                self.hook(type(target),name,group,isolate=isolate)

    def observe(self, page):
        from twobyteasr.projects import studio_runtime_state as state
        from twobyteasr.studio import published_caption_edit as published
        from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
        from twobyteasr.projects.studio_revisions import StudioRevisionStore
        from twobyteasr.studio.history_drawer_ui import HistoryStack
        from twobyteasr.studio.adaptive_capture import Observer
        for target, names, group in (
            (SetCueFieldsCommand,"_apply redo undo","mutation"),
            (HistoryStack,"_finish _publish _moved push","history"),
            (state.StateTransaction,"_validate_and_commit","validation"),
            (state.ProjectStateRuntime,"reindex_cues adopt_caption_root committed_caption_index","index"),
            (state.ProjectStateRuntime,"_emit","notifications"),
            (StudioRevisionStore,"consume _capture_render _capture_persistence","snapshot"),
            (Observer,"prepare move commit","memory"),
            (page,"_consume_state_delta _dispatch_state_delta","notifications"),
            (page.cue_controller,"consume_state_delta _select_cue_ui _select_cue_transaction","selection"),
            (page.cue_controller,"set_text","command"),
            (published,"publish publish_fields","publish"),
            (published,"install_table_root","list"),
            (page.timeline,"_paint_timeline _static_picture _paint_timeline_present","timeline"),
            (page.timeline,"_render_static _paint_timeline_contents _paint_subtitle_rows","static"),
            (page.timeline,"_paint_video_lanes _paint_linked_audio_tracks","media_lanes"),
            (page.timeline,"_waveform_envelope_tiles _build_waveform_envelope","waveform"),
            (page.timeline,"invalidate_cue set_visible_window set_project update","timeline_notify"),
            (page.timeline,"_patch_damaged_region _paint_static_rects","patch"),
            (page.timeline,"_thumbnail_refinement_ready _waveform_tile_ready","refinement"),
            (page,"_ass_preview_revision _prepare_caption_window _queue_caption_presentation","preview_stage"),
            (page,"_refresh_edit_playback_state _refresh_video_transform_panel","video_controls"),
            (page.video,"play pause seek","mpv"),
            (page,"_seek _toggle_playback","transport"),
            (page,"_autosave _start_autosave_worker","autosave"),
        ):
            for name in names.split():
                self.hook(target,name,group)
        for obj,names,group in (
            (page,"_schedule_autosave","autosave"),
            (page,"_sync_video_compositor _start_ass_worker","mpv_sync"),
            (page.video,"reload_subtitle","mpv_sync"),
            (page,"_refresh_selected_cue_properties _refresh_current_review_context _load_style_inspector","inspector"),
            (page.cue_controller,"_request_style_selection _load_selected_style","style"),
            (page,"_sync_transform_visual_overlay _schedule_render_refresh","preview"),
            (page.cue_controller,"_sync_selection_overlay","preview"),
            (page,"_refresh_cue_list_summary _refresh_ai_design_target _refresh_shortcut_tooltips","secondary"),
        ):
            for name in names.split():self.hook(obj,name,group,isolate=True)
        self.regions={page.timeline:"timeline",page.cue_table:"list",page.video:"preview",
                      page.context_drawer:"inspector"}
        def count(name):
            def note(*_):
                if self.row is not None:self.row["signals"][name]+=1
            return note
        for obj,names in [(page.undo_stack,("indexChanged","cleanChanged")),
                          (page.cue_model,("dataChanged","modelReset","layoutChanged","rowsInserted","rowsRemoved")),
                          (page.cue_table.selectionModel(),("currentChanged","selectionChanged"))]:
            for name in names:getattr(obj,name).connect(count(name))
        self.regions[page.cue_table.viewport()]="list"

    def region(self,obj):
        while obj is not None:
            if obj in self.regions:return self.regions[obj]
            obj=obj.parentWidget()
        return "other"

    def begin_row(self,key):
        self.begin = self.at = clock()
        self.cpu = time.thread_time_ns()
        self.blocks = sys.getallocatedblocks()
        self.row = dict(action=key,case=self.skip or "full",calls=Counter(),signals=Counter(),
                        exclusive_ms=Counter(),first_ms={},skipped=Counter())
        self.group="unassigned"

    def end_row(self):
        self.tick(None)
        row,self.row=self.row,None
        row.update(wall_ms=round((self.at-self.begin)/1e6,3),
                   cpu_ms=round((time.thread_time_ns()-self.cpu)/1e6,3),
                   net_blocks=sys.getallocatedblocks()-self.blocks)
        row["exclusive_ms"]={k:round(v,3) for k,v in row["exclusive_ms"].items()}
        return row


def main(args):
    import faulthandler
    faulthandler.enable()
    src=args.source.resolve()
    out=args.output.resolve()
    if "tmp" not in out.parts:raise ValueError("use an isolated tmp folder")
    out.mkdir(parents=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out), LOCALAPPDATA=str(out),
                      **{"2BYTEASR_USER_DATA_ROOT":str(out)})
    sys.path.insert(0,str(src))
    path=out/"case.2byteproj"
    shutil.copyfile(args.project,path)
    for f in args.project.parent.glob("recognition_evidence.*.json.gz"):shutil.copyfile(f,out/f.name)
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtCore import QEvent,QTimer
    from PySide6.QtTest import QTest
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.app.ui import apply_application_theme
    from twobyteasr.projects.document_read import read_cues,read_cue_by_id
    from twobyteasr.timeline.studio_commands import split_cue_command,merge_cues_command,delete_cues_command
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.diagnostics.editor_diagnostics import install_gui
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.glossary.adaptive_service import engine
    from twobyteasr.projects.persistence_queue import queue_for
    from twobyteasr.projects.project_read_cache import stats
    import psutil
    trace=Trace()
    from PySide6.QtCore import QObject
    class Probe(QObject):
        def eventFilter(self,obj,event):
            if trace.row is not None and event.type() in (QEvent.Paint,QEvent.LayoutRequest):
                label=event.type().name+"_"+trace.regions.get(obj,"other")
                trace.row["signals"][label]+=1
                trace.row["first_ms"].setdefault(label,round((clock()-trace.begin)/1e6,3))
            return False
    app=QApplication.instance() or QApplication([])
    assert app.platformName()=="windows"
    if not args.no_diagnostics:install_gui(app)
    gc_owner=install_gui_thread_collector(app)
    apply_application_theme(app)
    class TracedStudio(SubtitleStudioPage):
        def event(self,event):
            if trace.row is not None and event.type() in (QEvent.UpdateRequest,QEvent.LayoutRequest):
                with trace.part("qt_backing_store",event.type().name):
                    return super().event(event)
            return super().event(event)
    page=TracedStudio()
    page.resize(1450,900)
    page.show()
    def wait(check,limit=5):
        end=time.monotonic()+limit
        while not check():
            if time.monotonic()>end:raise TimeoutError("stage")
            app.processEvents()
            time.sleep(.002)
    ready=[]
    t=clock()
    page.open_project(path,on_ready=lambda:ready.append(True))
    wait(lambda:ready and page.cue_model.rowCount(),50)
    result={"source":src.name,"open_ms":(clock()-t)/1e6,"read":stats().get("last_large_read"),
            "operations":[],"diagnostics":not args.no_diagnostics}
    QTest.qWait(450)
    project=page.project
    rows=read_cues(project)
    index=len(rows)//3
    targets=[(c.id,c.text,c.start_ms,c.end_ms) for c in rows[index:index+10]]
    key,text,a,b=targets[0]
    page.select_cue(key)
    QTest.qWait(180)
    trace.observe(page)
    probe=Probe(page)
    for widget in trace.regions:widget.installEventFilter(probe)
    trace.hook(type(page.cue_table.itemDelegate()),"paint","paint_list")
    stack=page.undo_stack
    service=engine()
    def save():
        result["peak_bytes"]=psutil.Process().memory_info().peak_wset
        (out/"trace.json").write_text(json.dumps(result,ensure_ascii=False),encoding="utf8")
    gc_spans=[]
    def collect(phase,info):
        if trace.row is None:return
        if phase=="start":gc_spans.append((clock(),info["generation"]))
        elif gc_spans:
            stamp,gen=gc_spans.pop()
            trace.row.setdefault("gc",[]).append([gen,round((clock()-stamp)/1e6,3),info["collected"]])
    gc.callbacks.append(collect)
    def drive(name,fn):
        # Enqueue a zero-delay GUI event and time through the following
        # dispatch and repaint. No synthetic sleeps in the latency sample.
        entered=[]
        def enter():
            trace.row["event_ms"]=(clock()-trace.begin)/1e6
            try:
                fn()
                trace.row["handler_ms"]=(clock()-trace.begin)/1e6
            except BaseException as e:entered.append(e)
            else:entered.append(None)
        trace.begin_row(name)
        QTimer.singleShot(0,enter)
        app.processEvents()
        if not entered:wait(lambda:entered)
        if entered[0]:raise entered[0]
        app.processEvents()
        done=[]
        QTimer.singleShot(0,lambda:done.append(True))
        app.processEvents()
        if not done:wait(lambda:done)
        row=trace.end_row()
        result["operations"].append(row)
        return row
    def profile(key,fn):
        if not args.profile:
            return
        c=cProfile.Profile()
        c.enable()
        fn()
        app.processEvents()
        app.processEvents()
        c.disable()
        c.dump_stats(out/(key+".prof"))
    try:
        changed=page.cue_controller.model_changed
        def edit():page.cue_controller.set_text(key,text+"改")
        def split():stack.push(split_cue_command(project,key,(a+b)//2,text[:1],text[1:],changed))
        cases=args.cases.split(",")
        for case in cases:
            trace.skip="" if case=="full" else case
            if case=="history":stack.recording=True
            if case=="gc":
                from twobyteasr.playback.playback_gc_budget import hold_full_collections
                hold_full_collections("phase-four-ablation")
            if case=="memory":service.submit("configure",{"mode":"off"}).result(3)
            widgets=[obj for obj,group in trace.regions.items() if case==group or case=="views"]
            for obj in widgets:obj.setUpdatesEnabled(False)
            try:
                for i in range(args.samples):
                    drive("select",lambda:page.select_cue(targets[1+i%5][0]))
                    page.select_cue(key)
                    app.processEvents()
                    drive("edit",edit)
                    assert read_cue_by_id(project,key).text==text+"改"
                    drive("undo",stack.undo)
                    assert read_cue_by_id(project,key).text==text
                    drive("split",split)
                    stack.undo()
                    app.processEvents()
                    drive("zoom",lambda:page._zoom_timeline(1.25 if i%2==0 else .8))
                    drive("play",page._toggle_playback)
                    wait(lambda:not page.video._paused,2)
                    QTest.qWait(100)
                    drive("pause",page._toggle_playback)
                    wait(lambda:page.video._paused,2)
                    QTest.qWait(60)
            finally:
                if case=="gc":
                    from twobyteasr.playback.playback_gc_budget import release_full_collections
                    release_full_collections("phase-four-ablation")
                if case=="history":stack.recording=False
                if case=="memory":service.submit("configure",{"mode":"observe"}).result(3)
                for obj in widgets:obj.setUpdatesEnabled(True)
                trace.skip=""
                app.processEvents()
                print(case,len(result["operations"]),flush=True)
                save()
        if args.profile or args.extra:
            page.select_cue(key)
            app.processEvents()
            profile("edit",edit)
            profile("undo",stack.undo)
            profile("select",lambda:page.select_cue(targets[2][0]))
            profile("zoom",lambda:page._zoom_timeline(1.25))
            profile("scroll",lambda:page.timeline.set_visible_window(page.timeline.visible_start_ms+250,page.timeline.visible_duration_ms))
            page.select_cue(key)
            app.processEvents()
            drive("scroll",lambda:page.timeline.set_visible_window(page.timeline.visible_start_ms+250,page.timeline.visible_duration_ms))
            drive("seek",lambda:page._seek(a/1000))
            drive("merge",lambda:stack.push(merge_cues_command(project,[key,targets[1][0]],changed)))
            stack.undo()
            drive("delete",lambda:stack.push(delete_cues_command(project,[key],changed)))
            stack.undo()
            for i in range(4):
                drive("typing",lambda:page.cue_controller.set_text(key,text+"连续输入"[:i+1]))
            drive("undo",stack.undo)
            drive("redo",stack.redo)
            # The supplied project has a locked video track. Use a real
            # command on the disposable copy, outside the ripple sample.
            if all(track.locked for track in project.video_tracks):
                from twobyteasr.timeline.studio_media_commands import media_graph_command
                from twobyteasr.timeline.studio_media_pool import set_video_track_state
                track_id=project.video_tracks[0].id
                stack.push(media_graph_command(project,"解锁视频轨",
                     lambda work:set_video_track_state(work,track_id,locked=False)))
                app.processEvents()
            save()
            drive("ripple",lambda:stack.push(ripple_ranges_command(project,[(a,a+100)],page=page)))
            stack.undo()
            assert read_cue_by_id(project,key).text==text+"连续输入"
            t=clock()
            drive("save",page.save)
            wait(lambda:not queue_for(page).busy,40)
            result["save_wall_ms"]=(clock()-t)/1e6
            if queue_for(page).last_formal:result["save_phases"]=queue_for(page).last_formal.phases
            save()
    finally:
        gc.callbacks.remove(collect)
        save()
        page.begin_close_page()
        worker=getattr(page,"_close_thread",None)
        if worker:wait(lambda:not worker.is_alive(),20)
        gc_owner.stop()
        page.hide()
        app.processEvents()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("project",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--source",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--samples",type=int,default=2)
    parser.add_argument("--cases",default="full,inspector,list,timeline,preview,style,secondary,autosave,memory,history,mpv_sync,gc,views")
    parser.add_argument("--profile",action="store_true")
    parser.add_argument("--extra",action="store_true")
    parser.add_argument("--no-diagnostics",action="store_true")
    main(parser.parse_args())
