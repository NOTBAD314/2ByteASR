import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from twobyteasr import studio_ai
from twobyteasr.studio_project import SubtitleProject,StudioMedia,StudioCue
from twobyteasr.theme_draft import DraftValidationError

FIXTURES=Path(__file__).parent/'fixtures'

def setup(monkeypatch, responses, *, vision=False):
    settings={'models':{'polish':'selected-high'}}
    selection=SimpleNamespace(credential_ready=True,provider='fixture',model='selected-high')
    monkeypatch.setattr(studio_ai.GLOBAL_PROVIDER_REGISTRY,'selection',lambda *_a,**_k:selection)
    monkeypatch.setattr(studio_ai,'available_font_shortlist',lambda **_: {})
    calls=[];traces=[];clock=[100.]
    from twobyteasr import web_theme_compiler
    monkeypatch.setattr(web_theme_compiler,'time',SimpleNamespace(monotonic=lambda:clock[0]))
    class Provider:
        transport='codex_cli'
        def capabilities(self):return SimpleNamespace(vision=vision)
        def complete(self,messages,**kwargs):
            calls.append((copy.deepcopy(messages),kwargs))
            clock[0]+=.1
            result=responses.pop(0)
            if callable(result):return result(kwargs)
            if isinstance(result,Exception):raise result
            return result
    monkeypatch.setattr(studio_ai,'provider_for_stage',lambda *_a,**_k:Provider())
    monkeypatch.setattr(studio_ai,'_persist_ai_design_trace',lambda trace:traces.append(copy.deepcopy(trace)) or 'trace.json')
    project=SubtitleProject(media=StudioMedia(path='fixture.mp4'),cues=[StudioCue('cue',0,3000,'完整中文')])
    return project,settings,calls,traces

def concepts():return (FIXTURES/'death_stranding_concepts.json').read_text(encoding='utf8')
def original():return (FIXTURES/'death_stranding_original.txt').read_text(encoding='utf8')

def test_three_concepts_compile_one_selected_theme_and_preserve_full_raw(monkeypatch):
    project,settings,calls,traces=setup(monkeypatch,[concepts(),original()])
    result=studio_ai.request_web_theme_design(project,'cue','死亡搁浅',settings,request_id='r1',effect_scope='fullscreen')
    assert len(calls)==2 and result.selected_concept_id=='A'
    assert len(result.concepts)==3 and result.source=='ai' and result.model=='selected-high'
    assert 'selected_concept' in calls[1][0][1]['content']
    assert calls[1][1]['timeout']==pytest.approx(900.)
    assert calls[0][1]['timeout']==pytest.approx(300.)
    assert traces[-1]['raw_provider_responses'][-1]['response_text']==original()
    assert traces[-1]['request_id']=='r1'

def test_pixel_quality_gets_only_one_directed_repair_with_original(monkeypatch):
    project,settings,calls,traces=setup(monkeypatch,[concepts(),original(),original()])
    count=[]
    def validate(theme,deadline):
        count.append(theme)
        if len(count)==1:raise DraftValidationError('主字幕位置错误')
        return {'passed':True}
    result=studio_ai.request_web_theme_design(project,'cue','死亡搁浅',settings,render_validator=validate)
    assert len(calls)==3 and result.repair_count==1
    assert original() in calls[-1][0][1]['content']
    assert '主字幕位置错误' in calls[-1][0][1]['content']

def test_renderer_timeout_preserves_theme_and_does_not_call_model_again(monkeypatch):
    project,settings,calls,traces=setup(monkeypatch,[concepts(),original()])
    def validate(*_):raise DraftValidationError('browser timed out','render_timeout')
    with pytest.raises(DraftValidationError) as failed:
        studio_ai.request_web_theme_design(project,'cue','死亡搁浅',settings,render_validator=validate)
    assert failed.value.preview_theme['name']=='冥滩孤立·开罗尔工业重载'
    assert len(calls)==2 and traces[-1]['web_theme_source']=='failed'

def test_second_invalid_theme_fails_without_builtin_substitution(monkeypatch):
    project,settings,calls,traces=setup(monkeypatch,[concepts(),'invalid theme','still invalid'])
    with pytest.raises(Exception,match='定向修复后仍未通过'):
        studio_ai.request_web_theme_design(project,'cue','死亡搁浅',settings)
    assert len(calls)==3 and traces[-1]['web_theme_source']=='failed'
    assert traces[-1]['repair_count']==1


def test_failed_stream_preserves_full_partial_output(monkeypatch):
    from twobyteasr.ai_providers import AIProviderError
    def interrupted(kwargs):
        kwargs['on_stream_event']('delta',original())
        raise AIProviderError('broken connection',category='transport_error')
    project,settings,calls,traces=setup(monkeypatch,[concepts(),interrupted])
    with pytest.raises(AIProviderError):
        studio_ai.request_web_theme_design(project,'cue','死亡搁浅',settings)
    row=traces[-1]['raw_provider_responses'][-1]
    assert row['partial_response_text']==original() and row['chars']>27000
    assert row['completed'] is False and len(calls)==2


def test_current_vision_model_reviews_actual_frame_paths(monkeypatch,tmp_path):
    project,settings,calls,traces=setup(monkeypatch,[concepts(),original(),
        json.dumps({'passed':True,'defects':[],'rationale':'字幕与舞台清晰'})],vision=True)
    frame=tmp_path/'frame.png';frame.write_bytes(b'fixture-image-bytes')
    def validate(*_):return {'passed':True,'frames':[{'path':str(frame),'seconds':i*.5} for i in range(6)]}
    result=studio_ai.request_web_theme_design(project,'cue','死亡搁浅',settings,render_validator=validate)
    assert len(calls)==3 and len(calls[2][0][1]['content'])==7
    assert result.quality['visual_review']['passed']
    assert 'selected-high' in result.render_evidence['visual_review']


def v2_design():
    data=json.loads(concepts());data['schema_version']=2;data['selected_concept_id']=''
    for row,identity,layout,font,material in zip(data['concepts'],('a','b','c'),
            ('type-led','emblem-left','framed-right'),('editorial','rounded','condensed'),('paper','frosted-glass','brushed-metal')):
        row['id']=identity;row['preview_spec']=dict(layout=layout,symbol='polar-bear',font_treatment=font,
            material=material,foreground='#FFFFFF',secondary='#DDEEFF',accent='#123456')
    return data


def test_v2_stops_before_theme_and_requires_explicit_selection(monkeypatch):
    design=v2_design()
    project,settings,calls,traces=setup(monkeypatch,[json.dumps({'brief':design['brief']}),json.dumps(design)])
    result=studio_ai.request_web_theme_design(project,'cue','设计字幕',settings,concepts_only=True)
    assert result.source=='concepts' and not result.theme and result.selected_concept_id=='' and len(calls)==2
    context=json.loads(calls[0][0][1]['content'])
    assert context['duration_seconds']==3 and 'placement' in context and 'speaker' not in context
    with pytest.raises(Exception,match='先选择'):
        studio_ai.request_web_theme_design(project,'cue','设计字幕',settings,resume_design=design)
    assert len(calls)==2


def test_v2_selected_code_input_contains_only_one_direction(monkeypatch):
    design=v2_design();design['selected_concept_id']='b'
    project,settings,calls,traces=setup(monkeypatch,[original()])
    result=studio_ai.request_web_theme_design(project,'cue','设计字幕',settings,resume_design=design)
    sent=json.loads(calls[0][0][1]['content'])
    assert len(calls)==1 and result.selected_concept_id=='b'
    assert sent['selected_concept']['id']=='b' and 'concepts' not in sent and 'speaker' not in sent


def test_aesthetic_scores_cannot_pass_missing_or_low_scores():
    from twobyteasr.theme_art_direction_v2 import SCORE_LABELS,validate_aesthetic_scores
    with pytest.raises(ValueError,match='十项'):validate_aesthetic_scores({'passed':True,'scores':{}})
    critique=validate_aesthetic_scores({'passed':True,'scores':{k:6 if k=='typography' else 8 for k in SCORE_LABELS},'defects':[]})
    assert not critique['passed'] and critique['defects']
