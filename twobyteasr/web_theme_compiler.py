"""Bounded same-model design compilation; no provider or theme fallback."""
from __future__ import annotations
import copy
import base64
import hashlib
import json
import re
import time
import uuid
from pathlib import Path
from typing import Mapping

from .ai_providers import AIProviderError
from .theme_draft import canonical_theme, theme_structure
from .web_theme import WebThemeDocument, parse_web_theme_sections, validate_generated_theme
from .theme_generation_policy import ThemeGenerationLimits, SUBTITLE_CODE_SYSTEM


BRIEF_FIELDS = ('style','mood','scope','anchor','foreground','midground','background',
                'materials','palette_ratio','typography','entrance','hold','exit',
                'forbidden_patterns','performance_level','transparent','allow_vignette')
CONCEPT_SYSTEM = '''你是字幕美术总监。把输入整理成视觉brief，并提出三个不同的轻量方向。
只返回JSON对象 {"brief":{...},"concepts":[...恰好三项]}，不要HTML或CSS。
brief必须包含 style,mood,scope,anchor,foreground,midground,background,materials,
palette_ratio,typography,entrance,hold,exit,forbidden_patterns,performance_level,
transparent,allow_vignette。用户原要求和范围优先，默认底部安全区、透明背景。
每方向必须有id,name,subject,composition,palette,materials,motion（entrance/hold/exit），
signature_elements（3到8个具象物件），risks（数组），estimated_performance（low/medium/high）。
各短文本不超过120字。构图和材质贴合用户原要求，字体支持中文，主字幕清晰；
禁止三份同构换色、普通圆角黑条、无主题关系的emoji、随机装饰、满屏霓虹。
scope=fullscreen必须设计背景stage与底部cue的联动，其他范围集中字幕附近。
70/25/5主辅点缀配色，动作有入场、持续、出场，优先transform/opacity。'''
REPAIR_SYSTEM = '''修复提供的完整字幕主题，只修改列出的缺陷。保留名称、视觉主体、
语义class、场景物件、配色与三段动画。输出完整原格式，禁止删段、省略、脚本、
网络资源、自动重播。{{text}}或{{words}}必须保留；--wt-dur为cue时长；
舞台透明，主字幕在指定安全区。CONCEPT点名物件必须对应实际HTML/CSS。'''


def parse_object(raw):
    text = str(raw).strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    value = json.loads(text)
    if not isinstance(value,dict): raise ValueError('必须返回JSON对象')
    return value


def parse_critique(raw):
    try:
        value=parse_object(raw)
        if not isinstance(value.get('passed'),bool) or not isinstance(value.get('defects'),list):
            raise ValueError('需要passed布尔值和defects数组')
        if not value['passed'] and not value['defects']:
            raise ValueError('拒收必须列出具体缺陷')
        return value
    except (ValueError,TypeError) as exc:
        raise AIProviderError('视觉复核格式无效，已保留可渲染主题：'+str(exc),category='visual_review_error') from exc


def choose_concept(payload, scope):
    brief = payload.get('brief')
    concepts = payload.get('concepts')
    if not isinstance(brief,dict) or any(key not in brief for key in BRIEF_FIELDS):
        raise ValueError('设计brief字段不完整')
    if not isinstance(concepts,list) or len(concepts)!=3:
        raise ValueError('需要恰好三个轻量概念方向')
    seen = set()
    for index, concept in enumerate(concepts):
        if not isinstance(concept,dict): raise ValueError('概念必须为结构化对象')
        for key in ('id','name','subject','composition','palette','materials','motion',
                    'signature_elements','risks','estimated_performance'):
            if key not in concept: raise ValueError('概念缺少字段：'+key)
        if not isinstance(concept['motion'],dict) or any(not concept['motion'].get(p) for p in ('entrance','hold','exit')):
            raise ValueError('概念需有入场、持续和出场动作')
        if len(str(concept)) > 6000: raise ValueError('概念应为轻量说明，不能包含完整主题')
        elements = concept['signature_elements']
        if not isinstance(elements,list) or not (1 if payload.get('schema_version')==2 else 3)<=len(elements)<=8:
            raise ValueError('概念需有3至8个具象物件')
        identity = (str(concept['subject']),str(concept['composition']))
        if identity in seen: raise ValueError('三个概念的主体与构图不能重复')
        seen.add(identity)
        concept['id'] = str(concept['id'] or chr(65+index))
        if not isinstance(concept['risks'],list): raise ValueError('风险必须是数组')
        cost = str(concept['estimated_performance']).lower()
        if cost not in ('low','medium','high'): raise ValueError('性能开销须为low/medium/high')
        text = json.dumps(concept,ensure_ascii=False).lower()
        criteria = dict(motion=20,identity=min(20,len(set(map(str,elements)))*4),
            readability=15 if re.search('中文|可读|清晰|安全区|safe|legib',text) else 5,
            palette=15 if re.search('70|25|5%|材质|哑光|matte|steel',text) else 8,
            performance={'low':20,'medium':13,'high':4}[cost],
            obstruction=max(0,10-len(concept['risks'])*2))
        concept['rule_score'] = sum(criteria.values())
        concept['score_details'] = criteria
    if len(set(c['id'] for c in concepts)) != 3: raise ValueError('概念id必须不同')
    brief['scope'] = scope
    brief['transparent'] = True
    return brief,concepts,max(concepts,key=lambda c:c['rule_score'])


def code_gate(raw, instruction, scope, design_version=1):
    parsed = parse_object(raw) if str(raw).lstrip().startswith('{') else parse_web_theme_sections(raw)
    doc = WebThemeDocument.from_dict(parsed)
    validate_generated_theme(doc,instruction=instruction,design_version=design_version)
    normalized = doc.to_dict()
    warnings = []
    for key in ('stageHtml','stageCss','cueHtml','cueCss'):
        if str(parsed.get(key,'')) != str(normalized.get(key,'')):
            warnings.append(key+'经安全清理；已记录前后结构')
    css = normalized['cueCss']
    if not re.search(r'--wt-dur',css): raise ValueError('出场必须使用--wt-dur')
    if scope=='fullscreen' and (not normalized['stageHtml'].strip() or not re.search(r'animation\s*:',normalized['stageCss'])):
        raise ValueError('全画面方向必须含有效stage动效和cue字幕层')
    if len(re.findall(r'filter\s*:|box-shadow\s*:',css+normalized['stageCss']))>12:
        warnings.append('较多filter/阴影，需检查实时帧率')
    return normalized,dict(parsed=theme_structure(parsed),sanitized=theme_structure(normalized),
                           sanitizer_changes=warnings)


def compile_theme(project,cue_id,instruction,runtime_settings=None,*,deadline_seconds=None,
                  cancel_check=None,stage_callback=None,on_stream_text=None,effect_scope='subtitle',
                  request_id='',render_validator=None,stage_event_callback=None,resume_design=None,
                  concepts_only=False,reference_frames=()):
    from . import studio_ai as api
    GLOBAL_PROVIDER_REGISTRY = api.GLOBAL_PROVIDER_REGISTRY
    from .studio_commands import cue_by_id
    from .theme_draft import digest
    started=time.monotonic()
    settings=copy.deepcopy(runtime_settings or GLOBAL_PROVIDER_REGISTRY.settings())
    models=settings.get('models',{})
    limits=ThemeGenerationLimits.from_settings(models,deadline_seconds)
    budget=limits.concepts
    deadline=started+budget
    selection=GLOBAL_PROVIDER_REGISTRY.selection(settings,stage='polish')
    provider=api.provider_for_stage(settings,'polish')
    request_id=request_id or uuid.uuid4().hex
    cue=cue_by_id(project,cue_id)
    speaker=next((s.name for s in project.speakers if s.id==cue.speaker_id),'')
    trace=dict(schema_version=2,stage='studio_web_theme_compiler',request_id=request_id,
        cue_id=cue_id,instruction=instruction,scope=effect_scope,raw_provider_responses=[],
        validation_errors=[],provider=dict(provider=selection.provider,model=selection.model),
        web_theme_source='failed',repair_count=0,phases=[])
    beat=time.monotonic()
    active_phase=None
    def progress(value):
        if stage_callback: stage_callback(value)
    def publish_phase(**fields):
        if active_phase is None:return
        active_phase.update(fields)
        if stage_event_callback:stage_event_callback(copy.deepcopy(active_phase))
    def begin_phase(name, label, seconds):
        nonlocal deadline,beat,active_phase
        if cancel_check and cancel_check():raise AIProviderError('当前设计已取消',category='cancelled')
        beat=time.monotonic();deadline=beat+seconds
        active_phase=dict(name=name,label=label,request_id=request_id+'/'+name+'/'+uuid.uuid4().hex,
            started_monotonic=beat,last_output_monotonic=beat,status='running',timeout_seconds=seconds,
            inactivity_seconds=limits.inactivity,provider_state='starting',output_chars=0,
            stage_kind={'concepts':'brief_concepts','theme_code':'theme_recipe_or_code','validation':'parse_validate',
                'render':'render_preview'}.get(name,name))
        trace['phases'].append(active_phase)
        publish_phase();progress(label)
    def finish_phase(**fields):
        publish_phase(status='complete',finished_monotonic=time.monotonic(),**fields)
    def provider_diagnostics():
        getter=getattr(provider,'invocation_trace',None)
        return getter() if callable(getter) else getattr(provider,'last_invocation_trace',{})
    def cancelled():
        if cancel_check and cancel_check():return True
        now=time.monotonic()
        if now>deadline:
            raise AIProviderError('当前阶段达到总时限，可单独重试主题代码',category='provider_total_timeout')
        if now-beat>limits.inactivity:
            raise AIProviderError(f'Provider 已连续 {limits.inactivity:g} 秒没有输出活动，可单独重试主题代码',category='provider_inactivity_timeout')
        return False
    def remaining():
        if cancel_check and cancel_check(): raise AIProviderError('当前设计已取消',category='cancelled')
        left=deadline-time.monotonic()
        if left<=0: raise AIProviderError('当前阶段超过时限，可单独重试',category=(active_phase or {}).get('name','provider')+'_timeout')
        return left
    def call(phase,system,prompt,tokens,images=()):
        nonlocal beat
        name={'理解字幕与画面':'art_direction','生成三个概念':'concepts','编写选定主题':'theme_code'}.get(phase,'theme_repair' if '修复' in phase else 'visual_review')
        begin_phase(name,phase,limits.theme if name in ('theme_code','theme_repair') else budget)
        transport=str(getattr(getattr(provider,'transport',None),'value',getattr(provider,'transport','')))
        from .ai_providers import _messages_prompt
        prompt_chars=len(_messages_prompt([dict(role='system',content=system),dict(role='user',content=prompt)]).encode('utf-16-le'))//2
        if transport in ('antigravity_cli','grok_cli') and prompt_chars>30000:
            raise AIProviderError('当前CLI无法容纳完整修复原文；已保留草稿，请缩小修改范围',category='payload_too_large')
        pending=[];partial=[];last_flush=time.monotonic();call_started=last_flush
        def event(kind,detail):
            nonlocal beat,last_flush
            beat=time.monotonic()
            active_phase['last_output_monotonic']=beat
            active_phase['provider_state']={'thinking':'thinking','thinking_end':'awaiting_body','delta':'streaming',
                'final':'complete','stderr':'stderr'}.get(kind,'active')
            if kind=='delta':
                partial.append(str(detail))
                active_phase['output_chars']+=len(str(detail))
                pending.append(str(detail))
                if on_stream_text and beat-last_flush>=.25:
                    on_stream_text(''.join(pending));pending.clear();last_flush=beat
            if beat-last_flush>=1. or kind in ('thinking_end','final'):
                labels={'thinking':'Provider 正在思考','thinking_end':'Provider 已结束思考，等待主题正文',
                    'delta':'正在接收主题正文','final':'主题正文已返回'}
                progress(phase+' · '+labels.get(kind,'Provider 有输出活动'));publish_phase();last_flush=beat
        try:
            content = prompt
            if images:
                content = [dict(type='text',text=prompt)] + [dict(type='image_url',
                    image_url=dict(url='data:image/png;base64,'+base64.b64encode(Path(p).read_bytes()).decode('ascii')))
                    for p in images]
            raw=provider.complete([dict(role='system',content=system),dict(role='user',content=content)],
                max_tokens=tokens,temperature=.8,timeout=remaining(),cancel_check=cancelled,
                stage='studio_web_theme_'+phase,on_stream_event=event,
                complete_json_early=True)
        except Exception as exc:
            value=''.join(partial)
            trace['raw_provider_responses'].append(dict(phase=phase,partial_response_text=value,
                chars=len(value),sha256=digest(value),elapsed_seconds=time.monotonic()-call_started,
                completed=False,error=str(exc),category=getattr(exc,'category','provider_error')))
            publish_phase(status='failed',error=str(exc),category=getattr(exc,'category','provider_error'),
                provider_diagnostics=provider_diagnostics())
            if getattr(exc,'category','') in {'cancelled','timeout'} and not (cancel_check and cancel_check()):
                message=phase+'（Provider）超时；已完成的候选方案保留，可单独重试主题代码'
                publish_phase(status='failed',error=message,category=name+'_timeout')
                raise AIProviderError(message,category=name+'_timeout') from exc
            raise
        if pending and on_stream_text:on_stream_text(''.join(pending))
        trace['raw_provider_responses'].append(dict(phase=phase,response_text=str(raw),chars=len(str(raw)),
            sha256=digest(str(raw)),elapsed_seconds=time.monotonic()-call_started,
            request_id=active_phase['request_id'],completed=True))
        if cancel_check and cancel_check():raise AIProviderError('当前设计已取消',category='cancelled')
        finish_phase(provider_state='complete',provider_diagnostics=provider_diagnostics())
        return str(raw)
    try:
        if not selection.credential_ready:
            raise AIProviderError('当前Provider尚未配置凭据',category='authentication_required')
        source=dict(instruction=instruction,scope=effect_scope,text=cue.text,speaker=speaker,
            viewport=[1920,1080],default_anchor='bottom safe lower third',transparent=True,
            fonts=['Microsoft YaHei UI','Source Han Sans SC'] if concepts_only or (resume_design or {}).get('schema_version')==2 else api.available_font_shortlist(limit=10))
        design_version=2 if concepts_only or (resume_design or {}).get('schema_version')==2 else 1
        if design_version==2:source.pop('speaker',None)
        if design_version==2:
            from .web_placement import cue_placement
            source.update(duration_seconds=max(.1,(cue.end_ms-cue.start_ms)/1000),
                placement=cue_placement(project,cue),safe_area=dict(left=.05,right=.95,top=.75,bottom=.95),performance_level='balanced')
        if resume_design and resume_design.get('concepts'):
            if design_version==2 and not any(c.get('id')==resume_design.get('selected_concept_id') for c in resume_design['concepts']):
                raise AIProviderError('请先选择一个视觉方向，再生成完整主题',category='selection_required')
            brief,concepts,chosen=choose_concept(copy.deepcopy(resume_design),effect_scope)
            chosen=next((c for c in concepts if c['id']==resume_design.get('selected_concept_id')),chosen)
            trace['resumed_concepts']=True
        elif concepts_only:
            from .theme_art_direction_v2 import ART_DIRECTION_SYSTEM,V2_OPTIONS_SYSTEM,validate_art_direction
            capability=getattr(provider,'capabilities',None)
            supplied_frames=reference_frames if callable(capability) and getattr(capability(),'vision',False) else ()
            art={'brief':copy.deepcopy(resume_design['brief'])} if resume_design and resume_design.get('brief') else parse_object(call('理解字幕与画面',ART_DIRECTION_SYSTEM,json.dumps(source,ensure_ascii=False),1800,supplied_frames))
            if not isinstance(art.get('brief'),dict) or any(k not in art['brief'] for k in BRIEF_FIELDS):raise ValueError('ArtDirectionSpec字段不完整')
            trace['art_direction']=art['brief'];api._persist_ai_design_trace(copy.deepcopy(trace))
            publish_phase(design=dict(schema_version=2,brief=art['brief'],concepts=[],selected_concept_id=''))
            raw=call('生成三个概念',V2_OPTIONS_SYSTEM,json.dumps(dict(brief=art['brief'],text=cue.text),ensure_ascii=False),3200)
            options=parse_object(raw);options['brief']=art['brief'];validate_art_direction(options)
            brief,concepts,chosen=choose_concept(options,effect_scope)
        else:
            raw=call('生成三个概念',CONCEPT_SYSTEM,json.dumps(source,ensure_ascii=False),3200)
            brief,concepts,chosen=choose_concept(parse_object(raw),effect_scope)
        trace.update(brief=brief,concepts=concepts,selected_concept_id=chosen['id'])
        design=dict(brief=brief,concepts=concepts,selected_concept_id=chosen['id'],schema_version=design_version)
        if concepts_only:design['selected_concept_id']=''
        if not resume_design:publish_phase(design=design)
        # Durable checkpoint exists even if the following model never emits a byte.
        api._persist_ai_design_trace(copy.deepcopy(trace))
        if concepts_only:
            return api.AIWebThemeSuggestion(theme={},source='concepts',message='三个方向已生成，请看预览后选择',
                request_id=request_id,model=selection.model,provider=selection.provider,brief=brief,concepts=concepts,
                selected_concept_id='',quality={'design_version':2},elapsed_seconds=time.monotonic()-started)
        if design_version==2 and not resume_design.get('selected_concept_id'):
            raise AIProviderError('请先选择一个可见方案',category='selection_required')
        code_input=dict(brief=brief,selected_concept={k:v for k,v in chosen.items() if k not in ('rule_score','score_details','risks')},
            text=cue.text,duration_seconds=max(.1,(cue.end_ms-cue.start_ms)/1000),viewport=[1920,1080],
            safe_area=dict(left=.05,right=.95,top=.75,bottom=.95),speaker=speaker)
        if design_version==2:code_input.pop('speaker',None)
        prompt=json.dumps(code_input,ensure_ascii=False)
        from .theme_art_direction_v2 import V2_CODE_SYSTEM
        raw=call('编写选定主题',V2_CODE_SYSTEM if design_version==2 else SUBTITLE_CODE_SYSTEM if effect_scope=='subtitle' else api._WEB_THEME_CONTRACT_SYSTEM,prompt,8000)
        evidence=None;quality={};visual_images=()
        capabilities=getattr(provider,'capabilities',None)
        transport=str(getattr(getattr(provider,'transport',None),'value',getattr(provider,'transport','')))
        can_review=bool(render_validator and callable(capabilities) and
            transport != 'antigravity_cli' and getattr(capabilities(),'vision',False))
        for attempt in range(2):
            try:
                begin_phase('validation','解析与安全校验',10.)
                theme,quality=code_gate(raw,instruction,effect_scope,design_version)
                quality['design_version']=design_version
                remaining();finish_phase()
                if render_validator:
                    begin_phase('render','预览渲染与像素校验',40.)
                    evidence=render_validator(theme,35.)
                    remaining();finish_phase()
                    if can_review:
                        visual_images=tuple(evidence.get('review_images') or (f['path'] for f in evidence.get('frames',[])))
                        from .theme_art_direction_v2 import AESTHETIC_REVIEW_SYSTEM,validate_aesthetic_scores
                        critique=parse_critique(call('复核实际故事板',
                            AESTHETIC_REVIEW_SYSTEM if design_version==2 else '你是字幕视觉审查员。依次检查六帧入场、保持与退场，核对用户风格、辨识度、材质、'
                            '中文可读性、下部安全区、遮挡和动作逻辑。只返回JSON {"passed":true或false,'
                            '"defects":[具体可修复缺陷],"rationale":"简短依据"}。无明确缺陷就通过，禁止空泛打分。',
                            json.dumps(dict(instruction=instruction,concept=chosen,
                                times=[f['seconds'] for f in evidence.get('frames',[])]),ensure_ascii=False),
                            1200,visual_images))
                        if design_version==2:critique=validate_aesthetic_scores(critique)
                        if not isinstance(critique.get('passed'),bool) or not isinstance(critique.get('defects'),list):
                            raise AIProviderError('视觉复核格式无效，已保留可渲染主题',category='visual_review_error')
                        quality['visual_review']=critique
                        evidence['visual_review']=f'已由当前模型 {selection.model} 复核'
                        if not critique['passed']:
                            raise ValueError('实际故事板视觉缺陷：'+'；'.join(map(str,critique['defects'])))
                remaining()
                break
            except (ValueError,RuntimeError) as exc:
                failed_evidence=getattr(exc,'render_evidence',None)
                if failed_evidence and can_review:
                    visual_images=tuple(failed_evidence.get('review_images') or (f['path'] for f in failed_evidence.get('frames',[])))
                if active_phase is not None and active_phase['status']=='running':
                    publish_phase(status='failed',error=str(exc),category=getattr(exc,'category','validation_error'))
                category=getattr(exc,'category','')
                if category and category not in ('render_validation',):
                    if 'theme' in locals():exc.preview_theme=theme
                    raise
                trace['validation_errors'].append(str(exc))
                if attempt: raise AIProviderError('定向修复后仍未通过：'+str(exc),category='quality_validation') from exc
                trace['repair_count']=1
                raw=call('定向修复',REPAIR_SYSTEM,
                    '选定方向：'+json.dumps(chosen,ensure_ascii=False)+'\n具体缺陷：'+str(exc)+
                    '\n上一版完整原文：\n'+raw,12000,visual_images)
        trace.update(web_theme_source='ai',theme_name=theme['name'],quality=quality,content_hash=digest(canonical_theme(theme)))
        trace_path=api._persist_ai_design_trace(trace)
        return api.AIWebThemeSuggestion(theme=theme,source='ai',message='三方向已评分，当前主题通过校验',
            trace_path=trace_path,provider=selection.provider,elapsed_seconds=time.monotonic()-started,
            request_id=request_id,model=selection.model,brief=brief,concepts=concepts,
            selected_concept_id=chosen['id'],quality=quality,render_evidence=evidence,repair_count=trace['repair_count'])
    except Exception as exc:
        if 'theme' in locals():exc.preview_theme=theme
        if 'design' in locals():exc.design_checkpoint=copy.deepcopy(design)
        if active_phase is not None and active_phase['status']=='running':
            publish_phase(status='failed',error=str(exc),category=getattr(exc,'category','design_error'))
        trace.update(error=str(exc),category=getattr(exc,'category','design_error'))
        exc.trace_path=api._persist_ai_design_trace(trace)
        raise
