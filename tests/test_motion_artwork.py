import json
import pytest
from tests.test_precision_vector import motifs
from tests.test_precision_score import score
from twobyteasr.caption_design.motion_artwork import create_artwork


class Client:
    def __init__(self, broken=False):
        self.calls=[]
        self.broken=broken

    def complete(self,messages,**kwargs):
        phase=messages[0]['content'].split(']')[0].split(':')[1]
        self.calls.append(phase)
        assert not kwargs['enable_thinking'] and kwargs['timeout'] <= 195
        if phase=='geometry' and self.broken:
            return '{"layers":[]}'
        value=dict(direction=dict(ideas=[dict(name='星轨',design='围绕字幕绘制轨道与光刃并交错合拢'),
                                         dict(name='密锁',design='折线组合成三段机构配合机械开合')]),
                   geometry=dict(layers=motifs()),repair=dict(layers=motifs()),
                   lettering=dict(light='#ffffff',metal='#adcadb',energy='#33eaff',deep='#101012',
                                  accent='#eeaa22',face='slant',layout='bridge'),motion=score())[phase]
        result=json.dumps(value,ensure_ascii=False)
        kwargs['on_stream_event']('delta',result)
        return result


def test_assembly(tmp_path):
    c=Client(True)
    events=[]
    doc=create_artwork(c,'自由主题','序曲',folder=tmp_path,progress=lambda p,data:events.append((p,data)))
    assert doc.motion_spec['version']==3 and c.calls==['direction','geometry','repair','lettering','motion']
    assert events[-1][0]=='review' and events[-1][1]['preview']['name']=='星轨'
    assert (tmp_path/'motion'/'provider-original.txt').exists()


def test_no_request_on_cancel(tmp_path):
    c=Client()
    with pytest.raises(Exception,match='取消'):
        create_artwork(c,'主题','序曲',folder=tmp_path,cancel_check=lambda:True)
    assert not c.calls


def test_workbench_route(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.caption_design.authored_generation import generate_staged
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    ledger=ThemeLedger(tmp_path,'绘制星环')
    ledger.value['creative_context']=dict(subtitle_text='测试文案')
    c=Client()
    events=[]
    result=generate_staged(ledger,c,SimpleNamespace(provider='deepseek',model='deepseek-flash'),
        '测试',dict(models=dict(ai_design_detail='precision')),request_id='test',stage_event_callback=events.append)
    assert c.calls==['direction','geometry','lettering','motion']
    assert result.concepts[0]['authored_theme']['motionSpec']['version']==3
    assert events[0]['stage']=='direction' and 'partial_concepts' not in events[0]
    assert {'geometry','lettering','motion','review'}.issubset({
        e['candidate_states']['A']['stage'] for e in events if e.get('candidate_states',{}).get('A')})


def test_explicit_revision_uses_one_response_and_aliases(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.caption_design.authored_generation import generate_staged
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    motion=score()
    for part in motion['parts']:
        part['layer']=part.pop('i')
    payload=dict(layers=motifs(),score=motion,style=dict(light='#ffffff',metal='#adcadb',
        energy='#33eaff',deep='#101012',accent='#eeaa22',face='serif',layout='crown'))
    calls=[]
    def complete(messages,**kw):
        calls.append(messages)
        return json.dumps(payload)
    retained=dict(precision=True,explicit_recovery=True,directions=dict(candidates=[
        dict(name='星河',design='金色长翎贴合陀螺中心轴的旋转。')]))
    result=generate_staged(ThemeLedger(tmp_path,'星河'),SimpleNamespace(complete=complete),
        SimpleNamespace(provider='deepseek',model='deepseek-flash'),'测试',
        dict(models=dict(ai_design_detail='precision',ai_design_max_repair_calls=0)),request_id='retry',
        only_candidate='A',retained=retained)
    assert len(calls)==1 and calls[0][0]['content'].startswith('[phase:repair]')
    assert result.concepts[0]['authored_theme']['motionSpec']['version']==3
