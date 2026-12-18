"""Staged subtitle artwork must leave time for preview even after retries."""
import time
from types import SimpleNamespace

import pytest

from tests.test_authored_generation import Client, fixture
from twobyteasr.caption_design import lettering_check
from twobyteasr.caption_design.authored_generation import generate_staged
from twobyteasr.caption_design.authored_repair import provider_callbacks
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
from twobyteasr.caption_design.design_task_budget import DesignTaskBudget
from twobyteasr.caption_design.theme_generation_policy import DesignTransportPolicy
from twobyteasr.providers.ai_providers import AIProviderError


def test_budget_keeps_render_room_on_the_original_clock():
    clock=[20.]
    task=DesignTaskBudget(300,1,clock=lambda:clock[0])
    clock[0]+=100
    child=task.for_candidate()
    assert child.provider_seconds()==140
    assert child.can_repair()
    child.reserve('字面')
    assert not child.can_repair() and task.can_repair()
    clock[0]+=150
    assert child.provider_seconds()==0 and task.remaining()==50


def test_plain_return_and_later_technical_failure_share_one_attempt(tmp_path,monkeypatch):
    from twobyteasr.caption_design.theme_draft import DraftValidationError
    rows,directions=fixture()
    directions['candidates']=directions['candidates'][:1]
    source=rows[0]['generated_source']
    monkeypatch.setattr(lettering_check,'problems',lambda *a,**kw:['字面待复核'])
    client=Client([directions,source,source,source])
    ledger=ThemeLedger(tmp_path,'原神冰之魔神风格')
    def render(*args,**kw):
        raise DraftValidationError('裁切')
    generate_staged(ledger,client,SimpleNamespace(provider='deepseek',model='m'),'',
        {'models':dict(ai_design_max_repair_calls=1)},request_id='unit',
        deadline_seconds=300,render_candidate=render)
    assert len(client.calls)==3
    row=ledger.value['candidate_states']['A']
    assert row['repairs']==row['task_budget']['repairs_used']==1
    assert row['elapsed_seconds']>=0 and row['started_monotonic']<=row['finished_monotonic']


def test_return_deadline_and_failed_second_look_preserve_the_first(tmp_path,monkeypatch):
    rows,directions=fixture()
    directions['candidates']=directions['candidates'][:1]
    source=rows[0]['generated_source']
    monkeypatch.setattr(lettering_check,'problems',lambda *a,**kw:['字面待复核'])
    client=Client([directions,source,AIProviderError('timeout',category='total_timeout')])
    ledger=ThemeLedger(tmp_path,'星光')
    budget=DesignTaskBudget(300,1)
    budget.deadline-=170
    result=generate_staged(ledger,client,SimpleNamespace(provider='deepseek',model='m'),'',
        {'models':dict(ai_design_max_repair_calls=1)},request_id='unit',task_budget=budget,
        render_candidate=lambda *a,**kw:dict(motion='m.gif',picture='p.png',full_frame='f.png',elapsed_seconds=1))
    assert len(client.calls)==3 and result.concepts[0]['motion_preview']=='m.gif'
    assert client.calls[2][1]['_timeout_policy'].deadline_monotonic <= budget.deadline - 60 + .01
    assert ledger.value['candidate_states']['A']['task_budget']['repairs_used']==1


def test_technical_patch_obeys_user_idle_and_deadline():
    captured=[]
    def reply(messages,**kw):
        captured.append(kw['_timeout_policy'])
        return '{}'
    now=time.monotonic()
    patch,_=provider_callbacks(SimpleNamespace(complete=reply),'a',remaining_seconds=lambda:100,
        transport_policy=DesignTransportPolicy(read_idle=12,total=240,deadline_monotonic=now+70))
    patch([dict(path='x',replacement_schema={'type':'number'})],'edit',{})
    assert captured[0].read_idle==12 and captured[0].deadline_monotonic<=now+70


def test_same_stage_events_are_live_without_a_ledger_write_for_every_frame(tmp_path,monkeypatch):
    rows,directions=fixture()
    directions['candidates']=directions['candidates'][:1]
    monkeypatch.setattr(lettering_check,'problems',lambda *a,**kw:[])
    ledger=ThemeLedger(tmp_path,'星光')
    saved=[]
    live=[]
    real=ledger.save
    def save():
        state=ledger.value.get('candidate_states',{}).get('A',{})
        saved.append(state.get('stage'))
        real()
    monkeypatch.setattr(ledger,'save',save)
    def render(*args,progress,**kwargs):
        for frame in range(20):
            progress(f'渲染中 {frame}/20 帧')
        return dict(motion='m.gif',picture='p.png',full_frame='f.png',elapsed_seconds=1)
    generate_staged(ledger,Client([directions,rows[0]['generated_source']]),SimpleNamespace(provider='deepseek',model='m'),
        '',{'models':dict(ai_design_max_repair_calls=0)},request_id='test',
        stage_event_callback=live.append,render_candidate=render)
    assert sum(str(e.get('candidate_states',{}).get('A',{}).get('stage')).startswith('渲染中') for e in live)==20
    assert sum(str(s).startswith('渲染中') for s in saved)==1 and 'ready' in saved


def test_repair_diagnostics_keep_local_frame_paths_off_the_wire(tmp_path):
    from twobyteasr.caption_design.authored_generation import render_repair_message
    rows,directions=fixture()
    private=str(tmp_path/'private-user'/'frame-04.png')
    evidence=dict(actual_frame_paths=[private],errors=['文字太暗'])
    message=render_repair_message(ThemeLedger(tmp_path,'原神冰之魔神风格'),
        directions['candidates'][0],rows[0]['generated_source'],evidence)
    assert 'private-user' not in message and '文字太暗' in message
    assert evidence['actual_frame_paths']==[private]
