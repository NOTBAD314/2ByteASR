"""Public generation updates must survive queuing and dismissal without cross-talk."""
import time
from types import SimpleNamespace

from twobyteasr.caption_design.candidate_scheduler import run_candidates


def test_nested_concurrent_events_keep_candidate_body_and_skip_cancelled_queue(tmp_path):
    states = []
    calls = []
    rows = [dict(id=key, name=key, design='只用字形', composition_family='thin') for key in 'ABC']
    ledger = SimpleNamespace(root=tmp_path, value=dict(provider=dict(provider='test', model='local'),
        raw_user_prompt='冬日', raw_prompt_hash='fixture', theme='snow'), save=lambda: None)

    def worker(row, progress):
        key = row['id']
        calls.append(key)
        active = dict(status='running', stage='implementation',
                      activity=dict(output_chars=6, preview=dict(text=key), raw_tail=key))
        progress(dict(label='候选独立进行', candidate_states={key: active}))
        terminal = dict(status='ready', stage='ready')
        return (SimpleNamespace(concepts=[dict(row,technical_status='ready')]),
                SimpleNamespace(value={'candidate_states':{key:terminal}}))

    start=time.monotonic()-10
    result=run_candidates(ledger, rows, worker, concurrency=1, cancel_check=lambda:False,
        candidate_cancel_check=lambda ident:ident=='B', request_id='abc', task_started=start,
        event_callback=states.append)
    assert calls == ['A','C']
    assert result.concepts[1]['technical_status']=='failed'
    assert states[-1]['candidate_states']['B']['status']=='cancelled'
    assert all(s['started_monotonic']==start for s in states)
    for key in 'AC':
        assert any(s['candidate_states'][key].get('activity',{}).get('raw_tail')==key for s in states)


def test_planning_dialog_receives_incremental_names_and_stays_closed(tmp_path, monkeypatch):
    from tests.test_studio_style_controller import _page, _finish
    app,page=_page(tmp_path,monkeypatch)
    try:
        page.ai_prompt.setPlainText('冬日')
        page._ai_request_generation += 1
        c=page._theme_drafts()
        c.begin(page._ai_request_generation,'a',provider='test',model='local')
        c.open_planning(3)
        d=c._concept_dialog
        assert d.isVisible() and len(d.concepts)==3 and not c.design
        event=dict(name='design_child',label='构思设计方向',status='running',request_id='sensitive-request',
                   started_monotonic=time.monotonic(),output_chars=12,raw_tail='{"name":"初雪"',preview={},
                   previews=[dict(name='初雪',text='用纤细的字形',colors=['#abcdef'])])
        c._compiler_event(c.operation,event)
        assert d.task_states['planning-1']['activity']['preview'].get('name')=='初雪', (
            c.phase,c.detail,c.operation,c.provider_operation,c._target_current(),c.generation_running,
            c.cancel_event.is_set(),c._planning,c.active_stage)
        assert 'sensitive-request' not in page.ai_confidence.text()
        assert 'raw_tail' not in str(c.diagnostics())
        d.reject()
        c._compiler_event(c.operation, dict(event,partial_concepts=[],brief={},candidate_states={},
            pending_directions=[dict(id='A',name='初雪',composition_family='linear')]))
        assert not d.isVisible() and c.generation_running
        c.reopen_workbench()
        assert d.isVisible() and d.current_concept()['id']=='A'
        c.cancel()
        assert c.cancel_event.is_set()
    finally:
        _finish(page)
