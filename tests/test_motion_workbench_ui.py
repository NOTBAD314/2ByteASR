"""Precision and classic generation share one workbench and isolated job state."""
import time

from tests.test_studio_style_controller import _page, _finish
from tests.test_candidate_generation_stage import window


def test_options_default_one_finished_work_and_preserve_each_mode(tmp_path,monkeypatch):
    app,page=_page(tmp_path,monkeypatch)
    try:
        detail=page.ai_design_detail
        mode=page.ai_candidate_mode
        assert detail.currentData()=='precision' and mode.currentData()=='single'
        assert mode.findData('drafts')<0
        assert page.ai_candidate_concurrency.currentData()==1 and not page.ai_candidate_concurrency.isEnabled()
        mode.setCurrentIndex(mode.findData('full3'))
        page.ai_candidate_concurrency.setCurrentIndex(1)
        detail.setCurrentIndex(detail.findData('classic'))
        assert mode.currentData()=='full3' and mode.findData('drafts')>=0
        assert page.ai_candidate_concurrency.currentData()==3 and page.ai_candidate_concurrency.isEnabled()
        mode.setCurrentIndex(mode.findData('drafts'))
        detail.setCurrentIndex(detail.findData('precision'))
        assert mode.currentData()=='full3' and page.ai_candidate_concurrency.currentData()==2
        page.ai_effect_scope.setCurrentIndex(page.ai_effect_scope.findData('fullscreen'))
        assert not detail.isEnabled() and detail.currentData()=='classic' and mode.currentData()=='drafts'
        page.ai_effect_scope.setCurrentIndex(page.ai_effect_scope.findData('subtitle'))
        assert detail.isEnabled() and detail.currentData()=='precision' and mode.currentData()=='full3'
        monkeypatch.setattr(page,'_commit_ai_design_provider_selection',lambda **kw:None)
        monkeypatch.setattr(page,'_ai_needs_key',lambda *_:True)
        page._request_ai_suggestion()
        detail.setCurrentIndex(detail.findData('classic'))
        assert page._ai_click_options['ai_design_detail']=='precision'
        assert page._ai_click_options['candidate_mode']=='full3'
    finally:
        _finish(page)


def test_first_frame_and_real_coordinator_updates(tmp_path,monkeypatch):
    app,page=_page(tmp_path,monkeypatch)
    try:
        page.ai_prompt.setPlainText('冬日')
        page._ai_request_generation+=1
        c=page._theme_drafts()
        c.begin(page._ai_request_generation,'a',provider='test',model='offline')
        c.settings.setdefault('models',{})['ai_design_detail']='precision'
        c.open_planning(1)
        d=c._concept_dialog
        assert d.isVisible() and len(d.rail.steps.rows.names)==5 and d.rail.steps.rows.step==0
        start=time.monotonic()
        event=dict(name='candidate_progress',status='running',label='字效',request_id='unit',started_monotonic=start,
            brief={'raw_user_prompt':'冬日','theme':'冬日'},partial_concepts=[],
            pending_directions=[dict(id='A',name='轻雪',design='纤细的宋体字形')],
            candidate_states={'A':dict(stage='lettering',status='running',started_monotonic=start,
                activity=dict(output_chars=32,raw_tail='public output',public_summary='霜白笔画'))})
        c._compiler_event(c.operation,event)
        assert d.current_concept()['id']=='A' and d.rail.steps.rows.step==2
        assert '霜白笔画' in d.picture.generation.accessibleName()
        d.reject()
        event['candidate_states']['A']['stage']='motion'
        c._compiler_event(c.operation,event)
        assert not d.isVisible()
        c.reopen_workbench()
        assert d.isVisible() and d.rail.steps.rows.step==3
        c.cancel()
    finally:
        _finish(page)


def test_workbench_phase_rows_repair_and_classic_fallback(window):
    window.update_concepts([dict(id='A',name='轻雪',pending=True),dict(id='B',name='其他',pending=True)],{})
    stages=('direction','geometry','lettering','motion','review','repair')
    for i,phase in enumerate(stages):
        activity=dict(preview=dict(name='轻雪',text='纤细的白字',keywords=['霜花'],colors=['#aabbcc']),
                      public_summary='图形沿字缘展开',raw_tail='sample '+phase,output_chars=i+1,reasoning_content='PRIVATE')
        window.set_task_states(dict(A=dict(stage=phase,status='repairing' if phase=='repair' else 'running',
            repairs=1 if phase=='repair' else 0,activity=activity),B=dict(stage='implementation',status='running')))
        steps=window.rail.steps
        assert steps.rows.step==i and len(steps.rows.names)==(6 if phase=='repair' else 5)
        assert steps.rows.names[i] in steps.rows.accessibleName()
        assert 'PRIVATE' not in window.picture.generation.accessibleName()
        assert steps.stream.latest=='sample '+phase
        if phase=='repair':
            assert '返工' in window.picture.generation.accessibleName()
    window.candidate_list.setCurrentRow(1)
    assert len(window.rail.steps.rows.names)==4 and window.rail.steps.rows.step==1
    assert 'sample repair' not in window.rail.steps.stream.latest
