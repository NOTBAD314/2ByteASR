"""A user's bounded visual revision of one authored candidate, with frozen identity."""
import copy,json,re,time,uuid
from .web_theme import _MAX_CSS_CHARS
from pathlib import Path


def preserve_typography(before,proposed):
    """Restore explicitly frozen declarations, retaining exact source ranges."""
    from .authored_repair import css_values
    def fonts(css):
        rows={}
        for d in css_values(css):
            if d['property'].startswith('font') or d['property']=='letter-spacing':
                rows.setdefault((d['selector'],d['property']),[]).append(d)
        return rows
    old,new=fonts(before),fonts(proposed)
    if old.keys()!=new.keys() or any(len(old[k])!=len(new[k]) for k in old):
        raise ValueError('微调新增或移除了冻结字体声明；保留原候选')
    changes=[]
    for key in old:
        for prior,current in zip(old[key],new[key]):
            if prior['value']!=current['value']:
                changes.append(dict(selector=key[0],property=key[1],start=current['start'],end=current['end'],
                    proposed=current['value'],restored=prior['value'],action='restore_frozen_typography'))
    for row in sorted(changes,key=lambda r:r['start'],reverse=True):
        proposed=proposed[:row['start']]+row['restored']+proposed[row['end']:]
    return proposed,changes


def saved_payload(ledger):
    """Reconstruct explicit one-candidate generation without falsifying its raw response."""
    from .caption_creative_pipeline import canonical,digest
    from ..providers.structured_output import response_object
    raw=Path(ledger.value['raw_response']['path']).read_bytes()
    if digest(raw)!=ledger.value['raw_response']['sha256']:raise ValueError('原始响应已改变')
    normalized=ledger.value.get('normalized_response')
    if normalized:
        data=Path(normalized['path']).read_bytes()
        if digest(data)!=normalized['sha256']:raise ValueError('规范化响应已改变')
        parsed=json.loads(data)
    elif ledger.value['raw_response'].get('completed') is False:
        from .authored_partial import retained_candidate_prefix
        parsed=retained_candidate_prefix(raw.decode('utf8'))
    else:parsed=response_object(raw.decode('utf8'))
    resumed=ledger.value.get('resume_assembly')
    if resumed:
        assembled=Path(resumed['path']).read_bytes()
        if digest(assembled)!=resumed['sha256']:raise ValueError('继续生成的候选集合已改变')
        parsed=json.loads(assembled)
    assembly=ledger.value.get('composition_seed')
    if assembly:
        seed=Path(assembly['path']).read_bytes()
        if digest(seed)!=assembly['sha256']:raise ValueError('保留候选集合已改变')
        payload=json.loads(seed)
        row=parsed['candidate'];index=next(i for i,r in enumerate(payload['candidates']) if r['id']==row['id'])
        payload['candidates'][index]=row
        return payload
    return parsed


def normalize_redo_response(value,candidate_id,ledger,*,peer_ids=()):
    """The request owns the candidate slot; the model may name a new theme."""
    from .caption_creative_pipeline import canonical,digest
    if not isinstance(value,dict) or set(value)!={'candidate'}:return value
    row=value['candidate']
    if not isinstance(row,dict) or row.get('id')==candidate_id:return value
    supplied=row.get('id')
    if not supplied or supplied in peer_ids:raise ValueError('重新创作返回了其他候选身份')
    normalized=copy.deepcopy(value);normalized['candidate']['id']=candidate_id
    path=ledger.root/'normalized-response.json';path.write_text(canonical(normalized),'utf8')
    ledger.value['normalized_response']=dict(path=str(path),sha256=digest(path.read_bytes()),
        action='retain_requested_candidate_slot',candidate_id=candidate_id,provider_candidate_id=supplied)
    ledger.save();return normalized


def parse_redo_response(raw,ledger,client,schema,*,timeout,cancel_check=None):
    """One metadata syntax repair, only when the entire artwork parses intact."""
    from ..providers.structured_output import response_object
    from .caption_creative_pipeline import canonical,digest
    try:return response_object(raw)
    except ValueError as exc:
        if getattr(exc,'category','')!='structured_output_invalid_json' or not isinstance(raw,str):raise
        matches=list(re.finditer(r'"generated_source"\s*:\s*',raw))
        if len(matches)!=1:raise
        start=matches[0].end()
        source,length=json.JSONDecoder().raw_decode(raw[start:])
        if not isinstance(source,dict) or not {'cueHtml','cueCss','motionSpec'}<=set(source):raise
        metadata=raw[:start]+'{}'+raw[start+length:]
    repair_schema=copy.deepcopy(schema)
    allowed=['candidate.'+k for k in repair_schema['properties']['candidate']['properties'] if k!='generated_source']
    # Syntax repair must not invent missing design metadata to satisfy the
    # full contract. The usual bounded field repair validates that afterward.
    repair_schema['properties']['candidate']={'type':'object','required':['generated_source'],
        'properties':{'generated_source':{'type':'object','maxProperties':0}}}
    prompt=('只修复以下单候选JSON元数据的语法/引号转义，保持全部说明、材质、颜色、身份和动作语义的值；'
        '不得重新设计。generated_source的完整源码已经独立解析并锁定，本次必须保留为空对象。仅返回修复后的JSON。\n'+metadata)
    (ledger.root/'envelope-repair-input.json').write_text(canonical(dict(prompt=prompt,schema=repair_schema)),'utf8')
    repaired=client.complete([dict(role='user',content=prompt)],json_schema=repair_schema,
        timeout=min(180,max(.1,timeout)),max_tokens=4096,cancel_check=cancel_check,
        enable_thinking=False,  # quoting only, nothing to design
        operation_kind='local_patch',input_scope=dict(kind='one_candidate_metadata_syntax',source_omitted=True,
            allowed_paths=allowed))
    (ledger.root/'envelope-repair-output.txt').write_text(repaired,'utf8')
    value=response_object(repaired)
    import jsonschema
    jsonschema.validate(value,repair_schema)
    value['candidate']['generated_source']=source
    path=ledger.root/'normalized-response.json';path.write_text(canonical(value),'utf8')
    ledger.value['normalized_response']=dict(path=str(path),sha256=digest(path.read_bytes()),
        action='metadata_syntax_repair_source_unchanged',source_sha256=digest(canonical(source)))
    ledger.save();return value


def _explicit_paths(prior, candidate_id, locked_paths):
    paths = list(locked_paths)
    revision = prior.value.get('creative_redo') or prior.value.get('visual_revision') or {}
    if revision.get('candidate_id') == candidate_id:
        paths.extend(lock['path'] for lock in revision.get('user_constraints', ())
                     if lock.get('origin') == 'explicit_lock')
    return paths


def _new_direction(candidate_id, feedback):
    """A new design brief without any of the old candidate's advisory contracts."""
    from .authored_generation import normalize_directions
    from .theme_metadata import NAME_MAX_LENGTH
    name = ' '.join(feedback.split())[:NAME_MAX_LENGTH]
    design = ('按这次的要求重新创作：' + feedback)[:1800]
    row = normalize_directions({'candidates': [dict(name=name, design=design)]})['candidates'][0]
    row['id'] = candidate_id
    return row


def _failure_detail(concept):
    """Show only the validator's path and constraint, never a dump of the submitted artwork."""
    reasons = []
    for issue in concept.get('technical_errors') or ():
        path = issue.get('path', '').partition('.generated_source.')[-1] or issue.get('path', '')
        why = issue.get('constraint') or issue.get('category', '')
        schema = issue.get('replacement_schema') or {}
        if not issue.get('constraint') and 'minimum' in schema and 'maximum' in schema:
            why = f"数值应在 {schema['minimum']} 到 {schema['maximum']} 之间"
        reasons.append(' '.join(filter(None, (path, str(why)[:180]))))
        if len(reasons) >= 3:
            break
    return '；'.join(reasons) or '新稿未通过技术检查'


def _repair_callback(callback, budget, candidate_id, constraints, cancel_check):
    def repair(fields, *args):
        from .authored_repair import path_parts
        issues = fields if isinstance(fields, list) else fields['issues']
        for issue in issues:
            path = issue.get('field_path') or issue['path']
            if '.generated_source.' not in path:
                continue
            parts = path_parts(path)[3:]
            for lock in constraints:
                keys = lock['path']
                if parts[:len(keys)] == keys or keys[:len(parts)] == parts:
                    raise ValueError('技术修复涉及锁定字段：' + '.'.join(keys))
        budget.reserve('新稿技术检查', candidate_id=candidate_id, cancel_check=cancel_check)
        response = callback(fields, *args)
        budget.check(cancel_check)
        return response
    return repair


def redesign_candidate(path, candidate_id, feedback, settings, *, ledger_root, request_id, cancel_check=None,
                       stage_callback=None, stage_event_callback=None, revision_kind='redo', current_theme=None,
                       locked_paths=(), subtitle_text=None, task_budget=None):
    """One candidate, one deadline. Only an explicit redo releases the old direction."""
    from dataclasses import replace
    from .caption_creative_pipeline import ThemeLedger, digest, canonical, accept_authored_set, AUTHORED_OUTPUT_SCHEMA
    from .theme_revision_constraints import capture_constraints, enforce_constraints
    from .theme_design_preservation import protect_structure, validate_surface_revision
    from .theme_generation_policy import authored_request_budget
    from .design_task_budget import DesignTaskBudget
    from .authored_prompt import assemble, compose
    from .source_artifact import from_theme, to_theme
    from .authored_repair import provider_callbacks
    from .design_progress import PublicProgress
    from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from . import design_effort

    if revision_kind not in {'redo', 'art_revision', 'scoped_revision'}:
        raise ValueError('不支持的字幕修改范围')
    fresh = revision_kind == 'redo'
    if fresh and not str(feedback or '').strip():
        raise ValueError('请说明这次想换成什么方向')
    prior = ThemeLedger.open(path)
    selection = GLOBAL_PROVIDER_REGISTRY.selection(settings, stage='polish')
    models = settings.get('models', {})
    output_tokens, limits = authored_request_budget(selection.provider, models, candidate_count=1)
    budget = task_budget or DesignTaskBudget(limits.concepts, models.get('ai_design_max_repair_calls', 2))
    budget.check(cancel_check)
    configured = prior.value.get('raw_response')
    if configured:
        payload = saved_payload(prior)
    else:
        # A failed staged implementation never produced source. Replaying its
        # saved direction or reference pictures would defeat an explicit redo.
        if not fresh:
            if current_theme or locked_paths:
                raise ValueError('缺少可核对的改前源码，无法安全保留用户锁')
            from .caption_creative_pipeline import retry_saved_candidate
            return retry_saved_candidate(path, candidate_id, settings, ledger_root=ledger_root, request_id=request_id,
                cancel_check=cancel_check, stage_callback=stage_callback, stage_event_callback=stage_event_callback,
                implementation_feedback=feedback)
        if prior.value.get('candidate_id') != candidate_id or not prior.value.get('parent_ledger'):
            raise ValueError('候选身份与保存的稿件不一致')
        prior = ThemeLedger.open(prior.value['parent_ledger'])
        configured = prior.value['provider']
        payload = {'candidates': [dict(id=candidate_id, generated_source={})]}
    if (selection.provider, selection.model) != (configured['provider'], configured['model']):
        raise ValueError('重做方向须使用原Provider与模型')
    retained = {r['id']: r for r in prior.value['candidates']}
    required = AUTHORED_OUTPUT_SCHEMA['properties']['candidates']['items']['required']
    for i, row in enumerate(payload['candidates']):
        if row['id'] in retained:
            saved = retained[row['id']]
            if digest(canonical(saved['generated_source'])) != saved['generated_source_hash']:
                raise ValueError('保留候选源码已改变')
            payload['candidates'][i] = {k: copy.deepcopy(saved[k]) for k in required}
    index = next((i for i, r in enumerate(payload['candidates']) if r['id'] == candidate_id), None)
    if index is None:
        raise ValueError('候选身份与保存的稿件不一致')
    previous = payload['candidates'][index]
    before = previous.get('generated_source') or {}
    current = current_theme if current_theme is not None else before
    explicit = _explicit_paths(prior, candidate_id, locked_paths)
    constraints = capture_constraints(current, None if fresh else before, explicit)
    if fresh:
        constraints = [lock for lock in constraints if lock['origin'] == 'explicit_lock']
    elif revision_kind == 'art_revision':
        constraints = protect_structure(current, constraints)

    ledger = ThemeLedger(ledger_root, prior.value['raw_user_prompt'])
    context = prior.value.get('creative_context', {})
    if fresh:
        direction = _new_direction(candidate_id, feedback)
        # Keep the immutable caption and host constraints. Never inherit saved
        # research, style/scene images, earlier feedback or the old subject.
        context = {k: context[k] for k in ('subtitle_text', 'font_policy', 'bundled_fonts') if k in context}
        project = prior.value.get('creative_context', {}).get('project_context', {})
        context['project_context'] = {k: project[k] for k in ('width', 'height', 'fps', 'cue_start_ms',
            'cue_end_ms', 'cue_duration_ms', 'preview_duration_ms', 'effect_scope', 'time_contract') if k in project}
        if subtitle_text is not None:
            context['subtitle_text'] = subtitle_text
        context['artwork_brief'] = feedback
        if models.get('ai_design_look_up'):
            from .subject_references import for_design
            found = for_design(feedback, settings, progress=stage_callback or (lambda _: None),
                cancelled=lambda: budget.remaining() <= 0 or bool(cancel_check and cancel_check()))
            context['subject_look'] = {k: found[k] for k in ('subject', 'notes', 'sources') if k in found}
            budget.check(cancel_check)
    else:
        direction = previous
        ledger.value['reference_files'] = copy.deepcopy(prior.value['reference_files'])
    ledger.value.update(visibility_policy='composed-timeline-v2', creative_context=context,
        resumed_from=dict(ledger=str(path), candidate_id=candidate_id))
    seed = ledger.root/'preserved-candidate-set.json'
    seed.write_text(canonical(payload), 'utf8')
    ledger.value['composition_seed'] = dict(path=str(seed), sha256=digest(seed.read_bytes()), replaced_id=candidate_id)
    identity = request_id+'/'+candidate_id+'/redo'
    base, base_receipt = assemble(ledger, direction=direction, artifact_identity=identity, fresh_artwork=fresh)
    parts = dict(current_request=base, user_locks=constraints)
    if fresh:
        parts['revision_scope'] = '本次用户反馈是新的创作方向，优先级最高。只保留显式锁定的字段、字幕正文及宿主时间约束。'
    else:
        parts.update(current_source=from_theme(current, identity), feedback=feedback,
            revision_scope=('保留当前HTML和MotionSpec，只处理反馈点名的外观问题。保留构图与正文对比。'
                            if revision_kind == 'art_revision' else '以当前稿为基础，只调整点名的外观和动作。'))
    prompt, assembly = compose(parts)
    assembly['base_assembly'] = base_receipt
    (ledger.root/'request-components.json').write_text(canonical(assembly), 'utf8')
    ledger.value['creative_redo'] = dict(candidate_id=candidate_id, feedback=feedback, status='requesting',
        budget_kind='generation', revision_kind=revision_kind, before_hash=digest(canonical(current)),
        user_constraints=constraints)
    (ledger.root/'before-theme.json').write_text(canonical(current), 'utf8')
    (ledger.root/'provider-prompt.txt').write_text(prompt, 'utf8')
    label = ('重新创作方向 ' if fresh else '修改当前稿 ') + candidate_id
    if stage_callback:
        stage_callback(label+' · 保留其他候选')
    ledger.value['authorship_budget'] = dict(completion_tokens=output_tokens, total_seconds=limits.concepts,
        includes_reasoning=selection.provider == 'deepseek')
    ledger.save()
    client = design_effort.client(settings)
    budget.max_repairs = min(budget.max_repairs, int(models.get('ai_design_max_repair_calls', 2)),
                             getattr(client.complete, '_acceptance_repair_limit', 2))
    policy = replace(limits.transport_policy(), deadline_monotonic=budget.deadline)
    progress = PublicProgress(request_id+'/redo', label, budget.remaining(), event_callback=stage_event_callback,
        stage_callback=stage_callback, path=ledger.root/'provider-partial.txt')
    try:
        budget.check(cancel_check)
        raw = client.complete([dict(role='user', content=prompt)], json_schema=None,
            timeout=budget.remaining(), max_tokens=output_tokens, cancel_check=cancel_check,
            on_stream_event=progress.stream, _timeout_policy=policy, operation_kind='generate',
            input_scope=dict(kind='one_full_creative_redo' if fresh else revision_kind, candidate_id=candidate_id),
            response_kind='source_artifact')
        progress.finish('complete')
        (ledger.root/'provider-original-source.txt').write_text(raw, 'utf8')
        budget.check(cancel_check)
        theme, ledger.value['artifact_receipt'] = to_theme(raw, identity, direction)
        proposed, restored = enforce_constraints(theme, constraints)
        if revision_kind == 'art_revision':
            validate_surface_revision(current, proposed)
        ledger.value['creative_redo']['restored_user_intent'] = restored
        candidate = dict(direction, generated_source=proposed)
        payload['candidates'][index] = candidate
        ledger.raw_response(canonical({'candidate': candidate}), selection.provider, selection.model)
        ledger.value['raw_response']['kind'] = 'assembled_source_redo'
        ledger.value['stage_original'] = str(ledger.root/'provider-original-source.txt')
        patch, regenerate = provider_callbacks(client, request_id, cancel_check=cancel_check,
            stage_callback=stage_callback, remaining_seconds=budget.remaining, trace_root=ledger.root,
            stage_event_callback=stage_event_callback, transport_policy=policy)
        budget.check(cancel_check)
        result = accept_authored_set(payload, ledger, selection.provider, selection.model,
            technical_repair=_repair_callback(patch, budget, candidate_id, constraints, cancel_check),
            candidate_regenerate=_repair_callback(regenerate, budget, candidate_id, constraints, cancel_check),
            allow_partial=True, repair_indices={index}, cancel_check=cancel_check, request_id=request_id)
        budget.check(cancel_check)
        revised = next(c for c in result.concepts if c['id'] == candidate_id)
        if revised.get('technical_status') == 'failed':
            raise ValueError('新稿技术检查未通过：' + _failure_detail(revised))
        after = revised['authored_theme']
        if revision_kind == 'art_revision':
            validate_surface_revision(current, after)
        changes = enforce_constraints(after, constraints)[1]
        if changes:
            raise ValueError('技术修复改变了用户锁：' + '、'.join('.'.join(c['path']) for c in changes))
        if explicit:
            revised['locked_paths'] = [lock['path'] for lock in constraints if lock['origin'] == 'explicit_lock']
        if context.get('artwork_brief'):
            revised['artwork_brief'] = context['artwork_brief']
        from .motion_spec_repair import changed_paths
        ledger.value['creative_redo'].update(after_hash=digest(canonical(after)),
            changed_paths=changed_paths(current, after), status='generated')
        return result
    except Exception as exc:
        cancelled = getattr(exc, 'category', '') == 'cancelled' or bool(cancel_check and cancel_check())
        progress.finish('cancelled' if cancelled else 'failed')
        ledger.value['creative_redo'].update(status='cancelled' if cancelled else 'failed', error=str(exc)[:600])
        raise
    finally:
        ledger.value['creative_redo'].update(elapsed_seconds=time.monotonic()-budget.started,
            invocation=client.invocation_trace(), task_budget=budget.snapshot())
        ledger.save()


def revise_candidate(path,candidate_id,feedback,settings,*,ledger_root,request_id,cancel_check=None,
                     stage_callback=None,locked_paths=(),current_theme=None):
    from .caption_creative_pipeline import ThemeLedger,digest,canonical,accept_authored_set,AUTHORED_OUTPUT_SCHEMA
    from ..providers.structured_output import response_object
    from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from . import design_effort
    from .authored_repair import css_values,collect_issues
    prior=ThemeLedger.open(path);raw=Path(prior.value['raw_response']['path']).read_bytes()
    if digest(raw)!=prior.value['raw_response']['sha256']:raise ValueError('原始响应已改变')
    selection=GLOBAL_PROVIDER_REGISTRY.selection(settings,stage='polish')
    if (selection.provider,selection.model)!=(prior.value['raw_response']['provider'],prior.value['raw_response']['model']):
        raise ValueError('局部微调须使用原Provider与模型')
    saved={r['id']:r for r in prior.value['candidates']}
    if candidate_id not in saved:raise ValueError('请先修复此候选的技术错误')
    counts=prior.value.setdefault('visual_revision_counts',{})
    if counts.get(candidate_id,0)>=2:raise ValueError('此候选已达两次视觉微调上限')
    counts[candidate_id]=counts.get(candidate_id,0)+1;prior.save()
    payload=saved_payload(prior)
    for i,row in enumerate(payload['candidates']):
        if row['id'] in saved:
            retained=saved[row['id']]
            if digest(canonical(retained['generated_source']))!=retained['generated_source_hash']:raise ValueError('保留候选源码已改变')
            payload['candidates'][i]={k:copy.deepcopy(retained[k]) for k in AUTHORED_OUTPUT_SCHEMA['properties']['candidates']['items']['required']}
    index=next(i for i,r in enumerate(payload['candidates']) if r['id']==candidate_id)
    source=payload['candidates'][index]['generated_source'];before=copy.deepcopy(source)
    from .theme_revision_constraints import capture_constraints,enforce_constraints
    explicit = _explicit_paths(prior, candidate_id, locked_paths)
    constraints = capture_constraints(current_theme if current_theme is not None else before, None, explicit)
    ledger=ThemeLedger(ledger_root,prior.value['raw_user_prompt'])
    ledger.value.update(reference_files=copy.deepcopy(prior.value['reference_files']),visual_revision_counts=copy.deepcopy(counts),
        resumed_from=dict(ledger=str(path),candidate_id=candidate_id),visibility_policy='composed-timeline-v2',
        creative_context=copy.deepcopy(prior.value.get('creative_context',{})))
    if prior.value.get('composition_seed'):ledger.value['composition_seed']=copy.deepcopy(prior.value['composition_seed'])
    ledger.raw_response(raw.decode('utf8'),selection.provider,selection.model,
        completed=prior.value['raw_response'].get('completed',True))
    paths=[f'candidates[{index}].generated_source.cueCss',f'candidates[{index}].generated_source.motionSpec']
    schema=dict(type='object',additionalProperties=False,required=['cueCss'],properties={
        'cueCss':dict(type='string',maxLength=_MAX_CSS_CHARS),'motionSpec':dict(type='object')})
    contract=('只返回JSON对象，含完整修正后的cueCss，必要时另含完整motionSpec。只微调这一个候选的构图、材质细节和动作。'
        '保持全部HTML、class、正文、主题名称/id、字体族/字重/字号/颜色不变；不要修改其他候选。颜色字面值清单必须保持。'
        '只处理反馈中点名的问题；MotionSpec必须保持受支持属性与有限范围。不得添加animation/transition/外部资源。')
    from .theme_design_preservation import PRESERVATION_DIRECTION
    from .theme_generation_policy import ThemeGenerationLimits
    from .authored_prompt import compose,authoring_source
    editable=copy.deepcopy(payload['candidates'][index])
    editable['generated_source']=authoring_source(editable['generated_source'])
    prompt,assembly=compose(dict(step_contract=contract,feedback=feedback,current_candidate=editable,
        user_requirement=prior.value.get('creative_context',{}).get('artwork_brief') or prior.value['raw_user_prompt'],
        preservation=PRESERVATION_DIRECTION,user_locks=constraints),schema=schema)
    (ledger.root/'request-components.json').write_text(canonical(assembly),'utf8')
    client=design_effort.client(settings);started=time.monotonic()
    ledger.value['visual_revision']=dict(candidate_id=candidate_id,user_constraints=constraints,
        feedback=feedback,allowed_paths=paths,status='requesting',before_hash=digest(canonical(source)))
    ledger.save();(ledger.root/'visual-revision-input.json').write_text(canonical(dict(prompt=prompt,schema=schema)),'utf8')
    if stage_callback:stage_callback('局部微调 '+candidate_id+' · 保留字体、配色、身份与其他候选')
    try:
        raw_result=client.complete([dict(role='user',content=prompt)],json_schema=schema,max_tokens=6000,
            timeout=ThemeGenerationLimits.from_settings(settings.get('models',{})).concepts if design_effort.sent(settings) else 90,
            cancel_check=cancel_check,operation_kind='visual_feedback',input_scope=dict(kind='one_visual_candidate',allowed_paths=paths))
        (ledger.root/'visual-revision-output.txt').write_text(raw_result,'utf8')
        value=response_object(raw_result)
        import jsonschema
        jsonschema.validate(value,schema)
        value['cueCss'],restored=preserve_typography(before['cueCss'],value['cueCss'])
        ledger.value['visual_revision']['normalization']=restored
        def frozen(css):
            return (sorted(re.findall(r'#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)',css)),
                sorted((d['selector'],d['property'],d['value']) for d in css_values(css) if d['property'].startswith('font') or d['property']=='letter-spacing'))
        if frozen(before['cueCss'])!=frozen(value['cueCss']):raise ValueError('微调改变了未授权字体或配色；保留原候选')
        source.update(value)
        if constraints and enforce_constraints(source, constraints)[1]:
            raise ValueError('微调改变了用户锁；保留原候选')
        errors=[i for i in collect_issues(payload,ledger) if i['candidate_index']==index]
        if errors:raise ValueError('微调仍有技术错误：'+'；'.join(i['path']+': '+str(i.get('constraint',i['category'])) for i in errors))
        if cancel_check and cancel_check():raise ValueError('局部微调已取消')
        from .motion_spec_repair import changed_paths
        ledger.value['visual_revision'].update(status='applied',changed_paths=changed_paths(before,source),after_hash=digest(canonical(source)))
        result=accept_authored_set(payload,ledger,selection.provider,selection.model,allow_partial=True,cancel_check=cancel_check,request_id=request_id)
        revised = next(c for c in result.concepts if c['id'] == candidate_id)
        if explicit:
            revised['locked_paths'] = [r['path'] for r in constraints if r['origin'] == 'explicit_lock']
        if brief := ledger.value['creative_context'].get('artwork_brief'):
            revised['artwork_brief'] = brief
        return result
    except Exception as exc:
        ledger.value['visual_revision'].update(status='rejected',error=str(exc)[:600]);raise
    finally:
        ledger.value['visual_revision'].update(elapsed_seconds=time.monotonic()-started,invocation=client.invocation_trace());ledger.save()
