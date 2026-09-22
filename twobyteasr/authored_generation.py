"""Checkpointed authoring using the existing candidate and WebTheme contracts.

One compact direction set, then independently validated candidate versions.
No successful output is regenerated to recover another candidate.
"""
from __future__ import annotations
import copy
import json
import time
from pathlib import Path

import jsonschema

STAGED_VERSION='authored-stages-2'


def render_repair_message(ledger, direction, theme, evidence, *, receipt=False):
    """Send one source and relevant runtime facts, without repeating ideation."""
    from .caption_creative_pipeline import canonical
    from .authored_prompt import authoring_source,compose
    from .caption_material_direction import MOTION_DELIVERY,TEXT_EMPHASIS_DELIVERY
    context=ledger.value.get('creative_context',{})
    contract=('仅修复当前候选的实际试渲问题，保持已选主题、形体、配色和动作意图。'
        '只返回完整修复后的WebTheme对象，不带candidate包装。原稿已通过结构检查；'
        '不要删框、角色、材质或认可动效来过检查，不重做其他候选。正文不增删，时间和作用范围不变。'
        '长句在安全宽度换行，1920×1080与960×540须同比例；参考像素用'
        '--design-px:calc(100vh / 1080)和calc(N * var(--design-px))。'
        '字体使用var(--wt-font)/var(--wt-size)，静态定位层与动作层分开。'
        '保留HTML白名单与实际class对应，不引入网络/文件/脚本资源；舞台由宿主提供。'
        '错误来自实际渲染，路径仅为证据；未附像素不能声称看过。')
    value=compose(dict(step_contract=contract,user_requirement=ledger.value['raw_user_prompt'],
        caption_and_resources={k:context.get(k) for k in ('subtitle_text','project_context','font_policy','bundled_fonts')},
        diagnostics=evidence,design_direction={k:v for k,v in direction.items() if k!='generated_source'},
        current_source=authoring_source(theme),motion_contract=MOTION_DELIVERY,text_capability=TEXT_EMPHASIS_DELIVERY))
    return value if receipt else value[0]


def candidate_source(parsed, ident, ledger):
    """Accept only unambiguous known envelopes; never choose among peers."""
    from .theme_metadata import normalize_theme_input
    value=parsed
    if isinstance(value,dict) and set(value)=={'candidates'}:
        rows=value['candidates']
        if not isinstance(rows,list) or len(rows)!=1 or rows[0].get('id')!=ident:
            raise ValueError('单稿响应包含多个方向或身份不符；原始响应已保存')
        value=rows[0]
        ledger.value.setdefault('normalization',[]).append(dict(action='unwrap_single_matching_candidate',candidate_id=ident))
    if isinstance(value,dict) and 'generated_source' in value:
        value=value['generated_source']
        ledger.value.setdefault('normalization',[]).append(dict(action='unwrap_generated_source',candidate_id=ident))
    return normalize_theme_input(value,path=ident+'.generated_source')

def direction_schema():
    from .caption_creative_pipeline import AUTHORED_OUTPUT_SCHEMA
    from .caption_material_direction import DESIGN_SPEC_FIELDS
    schema=copy.deepcopy(AUTHORED_OUTPUT_SCHEMA)
    item=schema['properties']['candidates']['items']
    item['required'].remove('generated_source');item['properties'].pop('generated_source')
    item['properties']['design_spec']={'type':'object',
        'required':['theme_identifiers','shape','material','typography','text_region','composition'],
        'properties':{k:{'type':'string','minLength':3,'maxLength':1500,'description':v}
                      for k,v in DESIGN_SPEC_FIELDS.items()}}
    return schema

def generate_staged(ledger,client,selection,prompt,settings,*,request_id,cancel_check=None,
                    stage_callback=None,stage_event_callback=None,on_stream_text=None,deadline_seconds=None,
                    retained=None,image_parts=None,render_candidate=None,only_candidate=None):
    from .caption_creative_pipeline import canonical,digest,ThemeLedger,accept_authored_set,AUTHORED_OUTPUT_SCHEMA
    from .theme_generation_policy import authored_request_budget
    from .structured_output import response_object
    from .theme_metadata import normalize_theme_input
    from .provider_diagnostics import redact_diagnostics
    from .design_progress import PublicProgress
    from .ai_providers import AIProviderError
    from .authored_repair import provider_callbacks
    tokens,limits=authored_request_budget(selection.provider,settings.get('models',{}),deadline_seconds,candidate_count=1)
    started=time.monotonic();deadline=started+limits.concepts
    ledger.value.update(pipeline=STAGED_VERSION,provider=dict(provider=selection.provider,model=selection.model),
        authorship_budget=dict(total_seconds=limits.concepts,implementation_tokens=tokens,repair_calls_per_candidate=2),
        candidate_states={},remote_request_resumable=False)
    ledger.save()
    def check():
        if cancel_check and cancel_check():raise AIProviderError('字幕生成已取消；已完成产物可继续',category='cancelled')
        if time.monotonic()>=deadline:raise AIProviderError('本次设计达到整体时限；已完成稿件已保存',category='provider_total_timeout')
    def call(label,folder,schema,message,*,max_tokens,operation_kind='generate',scope=None,assembly=None):
        check();folder.mkdir(parents=True,exist_ok=True)
        remaining=max(.1,deadline-time.monotonic())
        (folder/'request-schema.json').write_text(canonical(schema),'utf8')
        (folder/'provider-prompt.txt').write_text(message,'utf8')
        if assembly is not None:
            if 'schema' not in assembly.get('components',{}):
                from .authored_prompt import compose
                assembly['schema_argument']=compose({'schema':schema})[1]['components']['schema']
            (folder/'request-components.json').write_text(canonical(assembly),'utf8')
        progress=PublicProgress(request_id+'/'+folder.relative_to(ledger.root).as_posix(),label,remaining,event_callback=stage_event_callback,
            stage_callback=stage_callback,path=folder/'provider-partial.txt')
        def stream(kind,detail):
            progress.stream(kind,detail)
            if kind=='delta' and on_stream_text:on_stream_text(str(detail))
        local_trace=None
        try:
            content=[{'type':'text','text':message},*image_parts] if image_parts else message
            raw=client.complete([{'role':'user','content':content}],timeout=remaining,max_tokens=max_tokens,
                json_schema=schema,cancel_check=lambda:bool(cancel_check and cancel_check()),on_stream_event=stream,
                operation_kind=operation_kind,input_scope=scope or {'kind':'design_directions'},
                _timeout_policy=limits.transport_policy())
            original=raw if isinstance(raw,str) else canonical(raw)
            (folder/'provider-original.txt').write_text(original,'utf8')
            if folder.name=='directions':
                ledger.value['direction_response']=dict(path=str(folder/'provider-original.txt'),sha256=digest(original),
                    provider=selection.provider,model=selection.model,completed=True)
                ledger.save()
            check();parsed=response_object(raw)
            (folder/'parsed.json').write_text(canonical(parsed),'utf8')
            progress.finish('complete')
            return parsed
        except Exception as exc:
            if getattr(exc,'category','')=='request_too_large':
                local_trace=dict(provider=selection.provider,model=selection.model,
                    failure_stage='local_budget',failure_category='request_too_large',dispatched=False,
                    request_budget=getattr(exc,'report',None),assembly=assembly)
            progress.finish('cancelled' if cancel_check and cancel_check() else 'failed');raise
        finally:
            trace=redact_diagnostics(local_trace if local_trace is not None else getattr(client,'invocation_trace',lambda:{})())
            (folder/'invocation.json').write_text(json.dumps(trace,ensure_ascii=False,indent=2),'utf8')
            ledger.value.setdefault('invocations',[]).append(dict(stage=label,path=str(folder/'invocation.json'),
                elapsed_seconds=time.monotonic()-progress.phase['started_monotonic'],provider=selection.provider,model=selection.model))
            ledger.save()
    if retained:
        directions=copy.deepcopy(retained['directions'])
    else:
        from .authored_prompt import assemble
        message, assembly = assemble(ledger, schema=direction_schema())
        directions=call('构思三个方向',ledger.root/'directions',direction_schema(),message,
            max_tokens=16000 if selection.provider=='deepseek' else 8000, assembly=assembly)
    jsonschema.validate(directions,direction_schema())
    rows=copy.deepcopy(directions['candidates'])
    if len({r['id'] for r in rows})!=3:raise ValueError('方向ID必须互不相同')
    # Persist validated design decisions before any long source request.
    ledger.value['directions']=copy.deepcopy(directions)
    ledger.value['status']='implementing';ledger.save()
    for row in rows:row['generated_source']={}
    concepts=[]
    for index,row in enumerate(rows):
        ident=row['id'];check()
        if only_candidate is not None and ident!=only_candidate:continue
        child=ThemeLedger(ledger.root/'candidates'/ident/'v1',ledger.value['raw_user_prompt'])
        child.value.update(reference_files=copy.deepcopy(ledger.value.get('reference_files',[])),
            creative_context=copy.deepcopy(ledger.value.get('creative_context',{})),parent_ledger=str(ledger.root/'ledger.json'),
            candidate_id=ident,candidate_version=1,pipeline=STAGED_VERSION)
        state=dict(candidate_id=ident,version=1,stage='implementation',status='running',
            started_at=time.time(),repairs=0,ledger_path=str(child.root/'ledger.json'))
        ledger.value['candidate_states'][ident]=state;ledger.save()
        try:
            kept=(retained or {}).get('candidates',{}).get(ident)
            if kept:
                row['generated_source']=copy.deepcopy(kept['generated_source'])
                state['reused_source_hash']=digest(canonical(row['generated_source']))
            else:
                source_schema=AUTHORED_OUTPUT_SCHEMA['properties']['candidates']['items']['properties']['generated_source']
                from .authored_prompt import assemble
                message, assembly = assemble(ledger, direction=row, schema=source_schema)
                parsed=call('实现方向 '+ident,child.root,source_schema,message,max_tokens=tokens,
                    scope={'kind':'one_candidate','candidate_ids':[ident]}, assembly=assembly)
                row['generated_source']=candidate_source(parsed,ident,child)
                if not row['generated_source'].get('name'):
                    row['generated_source']['name']=row['name']
                    child.value.setdefault('normalization',[]).append(dict(path='generated_source.name',
                        action='inherit_validated_direction_name',value=row['name']))
            state.update(stage='technical_validation',status='running')
            assembly=child.root/'provider-assembled.json';assembly.write_text(canonical({'candidates':rows}),'utf8')
            child.value['raw_response']=dict(path=str(assembly),sha256=digest(assembly.read_bytes()),
                provider=selection.provider,model=selection.model,completed=True,kind='assembled_direction_and_sources')
            child.value['stage_original']=str(child.root/'provider-original.txt') if not kept else None
            budget_calls=[0]
            patch,regenerate=provider_callbacks(client,request_id+'/'+ident,cancel_check=cancel_check,
                stage_callback=stage_callback,stage_event_callback=stage_event_callback,
                remaining_seconds=lambda:max(0.,deadline-time.monotonic()),trace_root=child.root)
            def bounded(fn):
                def run(*args):
                    check()
                    if budget_calls[0]>=2:raise ValueError('此稿已达到本轮两次技术修复上限')
                    budget_calls[0]+=1;state['repairs']=budget_calls[0];ledger.save()
                    return fn(*args)
                return run
            partial=accept_authored_set({'candidates':rows},child,selection.provider,selection.model,
                technical_repair=bounded(patch),candidate_regenerate=bounded(regenerate),
                allow_partial=True,repair_indices={index},cancel_check=cancel_check,request_id=request_id+'/'+ident)
            concept=next(c for c in partial.concepts if c['id']==ident)
            if concept.get('technical_status')!='failed':
                rows[index]=copy.deepcopy(next(c for c in child.value['candidates'] if c['id']==ident))
                state.update(stage='render_pending',status='complete',source_hash=rows[index]['generated_source_hash'])
                if render_candidate:
                    state.update(stage='rendering',status='running');ledger.save()
                    try:
                        preview=render_candidate(concept,child.root/'preview',
                            ledger.value.get('creative_context',{}).get('subtitle_text','字幕'),
                            cancel_check=lambda:bool(cancel_check and cancel_check()),
                            progress=stage_callback or (lambda value:None))
                        concept.update(motion_preview=preview['motion'],preview_picture=preview['picture'],
                            full_frame_preview=preview['full_frame'],preview_receipt=preview,
                            semantic_review=preview.get('semantic_review','not_run'))
                        state.update(stage='ready',status='complete',preview_seconds=preview['elapsed_seconds'])
                    except Exception as exc:
                        if cancel_check and cancel_check():check()
                        # Shared browser failures are not authoring failures.
                        # Only diagnosed content/geometry gets one new version.
                        if (getattr(exc,'category','')=='render_validation'
                                and deadline-time.monotonic()>45 and budget_calls[0]<2):
                            budget_calls[0]+=1
                            state.update(stage='render_repair',render_repairs=1,repairs=budget_calls[0]);ledger.save()
                            evidence=getattr(exc,'render_evidence',{})
                            repair_context={'errors':evidence.get('errors',[str(exc)]),
                                'alpha_coverage':evidence.get('alpha_coverage'),
                                'failed_text_cases':[{k:c.get(k) for k in ('duration_ms','text','invalid_runs','composed_text')}
                                    for c in evidence.get('text_cases',[]) if not c.get('passed')],
                                'actual_frame_paths':evidence.get('review_images',[])}
                            version=ThemeLedger(ledger.root/'candidates'/ident/'v2',ledger.value['raw_user_prompt'])
                            version.value.update(reference_files=copy.deepcopy(child.value['reference_files']),
                                creative_context=copy.deepcopy(child.value.get('creative_context',{})),candidate_id=ident,
                                candidate_version=2,parent_ledger=str(child.root/'ledger.json'),repair_context=repair_context)
                            version.save()
                            schema=AUTHORED_OUTPUT_SCHEMA['properties']['candidates']['items']['properties']['generated_source']
                            repair_message,repair_assembly=render_repair_message(ledger,row,concept['authored_theme'],repair_context,receipt=True)
                            fixed=call('修复方向 '+ident+' 的真实渲染',version.root,schema,
                                repair_message,max_tokens=tokens,assembly=repair_assembly,
                                scope={'kind':'render_repair','candidate_ids':[ident],'version':2})
                            proposed=copy.deepcopy(rows)
                            proposed[index]['generated_source']=candidate_source(fixed,ident,version)
                            state.update(version=2,ledger_path=str(version.root/'ledger.json'))
                            assembly=version.root/'provider-assembled.json';assembly.write_text(canonical({'candidates':proposed}),'utf8')
                            version.value['raw_response']=dict(path=str(assembly),sha256=digest(assembly.read_bytes()),
                                provider=selection.provider,model=selection.model,completed=True,kind='assembled_render_repair')
                            patch2,regenerate2=provider_callbacks(client,request_id+'/'+ident+'/v2',cancel_check=cancel_check,
                                stage_callback=stage_callback,stage_event_callback=stage_event_callback,
                                remaining_seconds=lambda:max(0.,deadline-time.monotonic()),trace_root=version.root)
                            candidate_set=accept_authored_set({'candidates':proposed},version,selection.provider,selection.model,
                                allow_partial=True,repair_indices={index},technical_repair=bounded(patch2),
                                candidate_regenerate=bounded(regenerate2),cancel_check=cancel_check,request_id=request_id+'/'+ident+'/v2')
                            revised=next(c for c in candidate_set.concepts if c['id']==ident)
                            if revised.get('technical_status')!='failed':
                                try:
                                    preview=render_candidate(revised,version.root/'preview',
                                        ledger.value.get('creative_context',{}).get('subtitle_text','字幕'),
                                        cancel_check=lambda:bool(cancel_check and cancel_check()),progress=stage_callback or (lambda _:None))
                                    revised.update(motion_preview=preview['motion'],preview_picture=preview['picture'],
                                        full_frame_preview=preview['full_frame'],preview_receipt=preview,semantic_review=preview.get('semantic_review','not_run'))
                                    concept=revised;child=version
                                    rows[index]=copy.deepcopy(next(c for c in version.value['candidates'] if c['id']==ident))
                                    state.update(stage='ready',status='complete',version=2,ledger_path=str(version.root/'ledger.json'),
                                        preview_seconds=preview['elapsed_seconds'],source_hash=rows[index]['generated_source_hash'])
                                    exc=None
                                except Exception as retry_error:exc=retry_error;concept=revised;child=version
                            else:
                                concept=revised;child=version
                                exc=ValueError('修复稿仍未通过技术检查：'+canonical(revised.get('technical_errors',[]))[:800])
                                exc.category='technical_validation'
                        if exc is None:
                            concepts.append(concept)
                            # Fall through to the common checkpoint/event below.
                        else:
                            errors=[dict(candidate_id=ident,stage='render_validation',version=state.get('version',1),blocking=True,
                                category=getattr(exc,'category','runtime_render'),path='rendered_preview',constraint=str(exc)[:1000],
                                expected='根据已保存真实错误帧局部修复，再复验相同案例')]
                            concept.update(technical_status='failed',preview_failed=True,technical_errors=errors)
                            state.update(stage='render_validation',status='failed',errors=errors)
                            latest=ThemeLedger.open(child.root/'ledger.json')
                            latest.value['candidate_failures']=[dict(id=ident,errors=errors)];latest.save()
            else:state.update(stage='technical_validation',status='failed',errors=concept['technical_errors'])
            if not any(c['id']==ident for c in concepts):concepts.append(concept)
        except Exception as exc:
            if getattr(exc,'category','')=='cancelled':raise
            category=getattr(exc,'category','implementation_error')
            if category=='request_too_large':state['stage']='local_budget'
            elif category in {'output_truncated','reasoning_only','provider_no_body',
                    'structured_output_truncated','structured_output_reasoning_exhausted'}:state['stage']='output_incomplete'
            state.update(status='failed',category=category,error=str(exc)[:600])
            concepts.append(dict(id=ident,name=row['name'],composition=(
                '设计说明已保存；实现请求被输入预算阻断' if state['stage']=='local_budget' else
                '模型已响应但实现正文不完整；原响应与设计说明已保存' if state['stage']=='output_incomplete' else
                '此方向未完成，设计说明已保存'),
                technical_status='failed',technical_errors=[dict(candidate_id=ident,stage=state['stage'],version=1,
                    category=state['category'],constraint=state['error'],path='generated_source',blocking=True,
                    expected='继续已保存的设计说明，仅重试此方向')],creative_version='caption-creative-source-9',
                ledger_path=str(child.root/'ledger.json'),provider=selection.provider))
            child.value.update(status='failed',error=str(exc)[:600],candidate_failures=[copy.deepcopy(concepts[-1])]);child.save()
        state['finished_at']=time.time();ledger.save()
        assembled={'candidates':[{k:v for k,v in r.items() if k in AUTHORED_OUTPUT_SCHEMA['properties']['candidates']['items']['required']} for r in rows]}
        path=ledger.root/'provider-assembled.json';path.write_text(canonical(assembled),'utf8')
        ledger.value['raw_response']=dict(path=str(path),sha256=digest(path.read_bytes()),provider=selection.provider,
            model=selection.model,completed=len(concepts)==(1 if only_candidate else 3),kind='assembled_stages')
        ledger.value['candidates']=[copy.deepcopy(r) for r in rows if r.get('generated_source_hash')]
        ledger.value['partial_concepts']=copy.deepcopy(concepts);ledger.save()
        if stage_event_callback:
            stage_event_callback(dict(name='candidate_complete',label='方向 '+ident+' 已保存',request_id=request_id+'/'+ident,
                status='complete',started_monotonic=started,last_output_monotonic=time.monotonic(),
                candidate_id=ident,completed_candidates=len(concepts),candidate_states=copy.deepcopy(ledger.value['candidate_states']),
                partial_concepts=copy.deepcopy(concepts),brief={'raw_user_prompt':ledger.value['raw_user_prompt'],
                'raw_prompt_hash':ledger.value['raw_prompt_hash'],'theme':ledger.value['theme']},
                pending_directions=[{k:v for k,v in r.items() if k!='generated_source'} for r in rows[len(concepts):]]))
    from .studio_ai import AIWebThemeSuggestion
    ready=sum(c.get('technical_status')!='failed' for c in concepts)
    usable=sum(bool(c.get('motion_preview')) and c.get('technical_status')!='failed' for c in concepts)
    ledger.value.update(status=('ready' if usable else 'render_pending') if ready else 'failed',elapsed_seconds=time.monotonic()-started);ledger.save()
    total=1 if only_candidate else 3
    return AIWebThemeSuggestion(theme={},source='concepts',message=f'{usable}/{total}稿有完整动画，{total-ready}稿尚未完成（各稿显示具体阶段）',
        request_id=request_id,provider=selection.provider,model=selection.model,
        brief={'raw_user_prompt':ledger.value['raw_user_prompt'],'raw_prompt_hash':ledger.value['raw_prompt_hash'],
               'theme':ledger.value['theme']},concepts=concepts,selected_concept_id='',
        quality={'design_version':4,'creative_version':'caption-creative-source-9','ledger_path':str(ledger.root/'ledger.json')})
