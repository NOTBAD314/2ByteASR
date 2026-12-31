"""Offscreen control replay. No media or elapsed-time assertions."""
import json
import os
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects.save_ownership import own_loaded_project,bind_studio_reader
from twobyteasr.projects.unified_document import bind,release
from twobyteasr.studio.published_caption_edit import AfterCaptionPaint
from twobyteasr.caption_style.studio_style_controller import _VisibleRefresh
from twobyteasr.timeline.studio_selection import ClipSelection
from scripts.replay_query_hotpath import script

@pytest.mark.parametrize("tab, animated", [('style',False), ('motion',False), ('style',True)])
def test_selection_after_ripple(tmp_path,monkeypatch,tab,animated):
    app=QApplication.instance() or QApplication([])
    assert app.platformName()=='offscreen'
    monkeypatch.syspath_prepend(str(Path.cwd()/'scripts'))
    count=int(os.getenv('TAIL8_CUES','1000'))
    assert count in (1000,100000)
    print('fixture',count,flush=True)
    raw=script(count,tmp_path/'silent.mp4',False)
    if animated:
        raw['cues'][2]['transform'] = {'language_layers': {'original': {
            'keyframes': {'position_x': [[0,444,'linear'],[400,844,'linear']]}}}}
    project=SubtitleProject.from_dict(raw)
    own_loaded_project(project)
    bind_studio_reader(project)
    print('parsed',count,flush=True)
    p=SubtitleStudioPage()
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    p.resize(1440,920)
    p.project_path=tmp_path/'only.2byteproj'
    p._defer_clip_edit_seek=True
    p.project=project
    t=p.timeline
    t.thumbnail_requests_enabled=False
    t._thumbnails.set_paused(True)
    p.cue_model.set_project(project)
    t.set_project(project)
    t.set_tool_mode('selection')
    from twobyteasr.projects.document_read import read_lookup
    assert not p._cue_lookup or p._cue_lookup.get('c1') is not None
    p._cue_lookup=read_lookup(project)
    p._populate_speakers()
    core=bind(project)
    p._cue_lookup=read_lookup(project)
    assert p._cue_lookup.get('c1').text==p.cue_model.record_at(1).text
    print('bound',count,flush=True)
    assert core and p.video.controller is None
    events=[]
    stages={}
    def record(label,*args):
        events.append((label,p.selected_cue_id,*args))
    def watch(cls,name):
        orig=getattr(cls,name)
        def call(self,*args,**kw):
            details=[]
            if cls is _VisibleRefresh:
                details=[next((k for k in ['style','motion','appearance'] if self is getattr(p,'_'+k+'_selection_refresh',None)),'other'),self.pending,self.shown()]
            elif name=='flush_table_activation':
                details=[bool(self._pending_table_activation),kw.get('settle_panels',False)]
            elif name=='_bind_controls':details=[args[0]]
            if name=='set_video_position':details=list(args)
            record(name,*details)
            return orig(self,*args,**kw)
        monkeypatch.setattr(cls,name,call)
    for cls,fields in [(type(p.caption_transform_panel),'sync_overlay current_values'),(type(p.position_overlay),'set_video_position set_font_spec'),(type(p.cue_controller),'flush_table_activation select_cue _request_style_selection _load_selected_style _sync_selection_overlay'),(type(p.style_controller),'_load_style_inspector'),(type(p.style_controller._motion_workflow),'_bind_controls'),(_VisibleRefresh,'request settle'),(AfterCaptionPaint,'schedule finish'),(type(t),'paintEvent')]:
        for name in fields.split():watch(cls,name)
    def seek(pos):
        record('seek',pos)
        t.set_playhead(round(pos*1000))
    monkeypatch.setattr(p,'_seek',seek)
    p.workspace_layers.setCurrentWidget(p.workspace_splitter)
    table=p.cue_table
    original_paint=table.paintEvent
    def painted(event):
        original_paint(event)
        record('list-painted')
    monkeypatch.setattr(table,'paintEvent',painted)
    def drain(stage):
        for i in range(60):
            QTest.qWait(2)
            if not (p.cue_controller._pending_table_activation or getattr(getattr(p,'_after_caption_paint',None),'pending',None)
                    or any(x and x.shown() and x.pending for x in (getattr(p,'_style_selection_refresh',None),getattr(p,'_motion_selection_refresh',None)))):
                record('available')
                break
        else:pytest.fail('pending')
        # Separate the initial control gate from the appearance summary.
        for _ in range(60):
            QTest.qWait(2)
            if not any(x and x.shown() and x.pending for x in (
                    getattr(p,'_'+k+'_selection_refresh',None) for k in ['style','motion','appearance'])):
                record('panels-settled')
                break
        else:
            pytest.fail('appearance still pending')
        QTest.qWait(36)
        print('FLOW',stage,json.dumps(events),flush=True)
        stages[stage]=list(events)
        events.clear()
    def click(i,stage):
        ix=p.cue_model.index(i,3)
        table.scrollTo(ix)
        pt=table.visualRect(ix).center()
        assert table.viewport().rect().contains(pt)
        QTest.mouseClick(table.viewport(),Qt.LeftButton,pos=pt)
        drain(stage)
        assert p.selected_cue_id=='c'+str(i)
        assert p.cue_text.toPlainText()==p.cue_model.record_at(i).text
    try:
        p.show()
        if not table.isVisible():p._toggle_cue_list()
        p._set_cue_list_view('reading',remember=False)
        show_tool_panel(p,tab)
        QTest.qWait(80)
        print('TAB',tab,animated,flush=True)
        events.clear()
        click(1,'select')
        show_tool_panel(p,tab)
        drain('shown')
        p.cue_search.setText('第000030行')
        QTest.qWait(30)
        assert p.cue_model.rowCount()==1
        p.cue_search.clear()
        QTest.qWait(30)
        assert p.cue_model.rowCount()==count
        click(0,'cleared')
        for op in ['end','start']:
            show_tool_panel(p,tab)
            t._publish_clip_selection(ClipSelection())
            t.setFocus()
            seek(2)
            QTest.qWait(30)
            events.clear()
            old=core.head
            p._trim_to_playhead(op)
            drain(op)
            assert core.head!=old,p.save_state.text()
            assert p.cue_model.record_at(2).id=='c4'
            p.undo_stack.undo()
            drain('undo-'+op)
            assert core.head==old
            assert p.cue_model.record_at(2).id=='c2'
            show_tool_panel(p,tab)
            click(2,'next-'+op)
        show_tool_panel(p,tab)
        QTest.qWait(40)
        events.clear()
        ctrl=p.cue_controller
        ctrl._request_style_selection()
        ctrl._request_style_selection()
        drain('repeat')
        show_tool_panel(p,'style')
        QTest.qWait(60)
        p.style_controller._control_baseline=None
        events.clear()
        ctrl._request_style_selection()
        p._style_selection_refresh.timer.stop()
        p._style_selection_refresh.settle()
        drain('immediate')
        recomputes={}
        if tab=='style':
            for mode in ('seek','decode','move','fresh'):
                from types import SimpleNamespace
                events.clear()
                p.style_controller._control_baseline=None
                ctrl._request_style_selection()
                p._style_selection_refresh.timer.stop()
                ctrl._sync_selection_overlay()
                if mode=='move':
                    t.set_playhead(2345)
                elif mode!='fresh':
                    p._caption_seek_preparation=SimpleNamespace(pending={'phase':mode})
                try:
                    p._style_selection_refresh.settle()
                finally:
                    p._caption_seek_preparation=None
                drain(mode)
                calls=sum(x[0]=='current_values' for x in stages[mode])
                recomputes[mode]=calls
                if animated and mode=='move':
                    assert p.position_overlay.position_x==689
        show_tool_panel(p,tab)
        QTest.qWait(40)
        events.clear()
        ctrl._request_style_selection()
        ctrl.table_activated(p.cue_model.index(0,3))
        other=SubtitleProject.from_dict(script(50,tmp_path/'second.mp4',False))
        own_loaded_project(other)
        bind_studio_reader(other)
        p.project=other
        p.cue_model.set_project(other)
        t.set_project(other)
        p._cue_lookup=read_lookup(other)
        p.session.choose('c2')
        record('switched')
        drain('switch')
        # No delayed selection of the old same-ID row or old controller refresh.
        retired=stages['switch']
        retired=retired[next(i for i,r in enumerate(retired) if r[0]=='switched')+1:]
        stale=[r for r in retired if r[0] in ('_sync_selection_overlay','_load_selected_style','_bind_controls','seek','select_cue','settle')]
        counts={}
        for op in ('end','start'):
            assert sum(x[0]=='finish' for x in stages['undo-'+op])==1
            log=stages['next-'+op]
            assert [x for x in log if x[0]=='seek']==[('seek','c2',2.1)]
            assert sum(x[0]=='select_cue' for x in log)==1
            assert any(x[0]=='available' and x[1]=='c2' for x in log)
            counts[op]=sum(x[0]=='current_values' for x in log)
        counts['immediate']=sum(x[0]=='current_values' for x in stages['immediate'])
        print('RESULT',tab,counts,stale,flush=True)
        if tab=='style':
            print('INVALIDATION',recomputes,flush=True)
        assert p.video.controller is None
        ctrl._request_style_selection()
        drain('new-owner')
        assert any(r[0]=='settle' and r[2]==tab for r in stages['new-owner'])
        for which in ['select','cleared','next-end','next-start']:
            assert any(x[0]=='list-painted' for x in stages[which])
        for which in ['next-end','next-start']:
            entries=[r for r in stages[which] if r[0]=='set_video_position']
            assert entries and entries[-1][2:]==(444 if animated else 960,1026,1920,1080)
        assert not stale
        assert set(counts.values())=={1}
        if tab=='style':
            assert recomputes==dict(seek=2,decode=2,move=2,fresh=1)
    finally:
        assert p.video.controller is None
        p.close_page()
        release(project)
        p.close()
        p.deleteLater()
        app.processEvents()
