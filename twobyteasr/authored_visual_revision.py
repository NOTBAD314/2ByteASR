"""A user's bounded visual revision of one authored candidate, with frozen identity."""
import copy,json,re,time,uuid
from pathlib import Path


def revise_candidate(path,candidate_id,feedback,settings,*,ledger_root,request_id,cancel_check=None,stage_callback=None):
    from .caption_creative_pipeline import ThemeLedger,digest,canonical,accept_authored_set,AUTHORED_OUTPUT_SCHEMA
    from .structured_output import response_object
    from .provider_registry import GLOBAL_PROVIDER_REGISTRY
    from .provider_service import GLOBAL_PROVIDER_SERVICE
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
    payload=response_object(raw.decode('utf8'))
    for i,row in enumerate(payload['candidates']):
        if row['id'] in saved:
            retained=saved[row['id']]
            if digest(canonical(retained['generated_source']))!=retained['generated_source_hash']:raise ValueError('保留候选源码已改变')
            payload['candidates'][i]={k:copy.deepcopy(retained[k]) for k in AUTHORED_OUTPUT_SCHEMA['properties']['candidates']['items']['required']}
    index=next(i for i,r in enumerate(payload['candidates']) if r['id']==candidate_id)
    source=payload['candidates'][index]['generated_source'];before=copy.deepcopy(source)
    ledger=ThemeLedger(ledger_root,prior.value['raw_user_prompt'])
    ledger.value.update(reference_files=copy.deepcopy(prior.value['reference_files']),visual_revision_counts=copy.deepcopy(counts),
        resumed_from=dict(ledger=str(path),candidate_id=candidate_id),visibility_policy='composed-timeline-v2')
    ledger.raw_response(raw.decode('utf8'),selection.provider,selection.model)
    paths=[f'candidates[{index}].generated_source.cueCss',f'candidates[{index}].generated_source.motionSpec']
    schema=dict(type='object',additionalProperties=False,required=['cueCss'],properties={
        'cueCss':dict(type='string',maxLength=32768),'motionSpec':dict(type='object')})
    prompt=('只返回JSON对象，含完整修正后的cueCss，必要时另含完整motionSpec。只微调这一个候选的构图、材质细节和动作。'
        '保持全部HTML、class、正文、主题名称/id、字体族/字重/字号/颜色不变；不要修改其他候选。颜色字面值清单必须保持。'
        '只处理反馈中点名的问题；MotionSpec必须保持受支持属性与有限范围。不得添加animation/transition/外部资源。'
        '\n反馈：'+feedback+'\n当前候选：'+canonical(payload['candidates'][index]))
    client=GLOBAL_PROVIDER_SERVICE.client_for_stage(settings,'polish');started=time.monotonic()
    ledger.value['visual_revision']=dict(feedback=feedback,allowed_paths=paths,status='requesting',before_hash=digest(canonical(source)))
    ledger.save();(ledger.root/'visual-revision-input.json').write_text(canonical(dict(prompt=prompt,schema=schema)),'utf8')
    if stage_callback:stage_callback('局部微调 '+candidate_id+' · 保留字体、配色、身份与其他候选')
    try:
        raw_result=client.complete([dict(role='user',content=prompt)],json_schema=schema,timeout=90,max_tokens=6000,
            cancel_check=cancel_check,operation_kind='visual_feedback',input_scope=dict(kind='one_visual_candidate',allowed_paths=paths))
        (ledger.root/'visual-revision-output.txt').write_text(raw_result,'utf8')
        value=response_object(raw_result)
        import jsonschema
        jsonschema.validate(value,schema)
        def frozen(css):
            return (sorted(re.findall(r'#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)',css)),
                sorted((d['selector'],d['property'],d['value']) for d in css_values(css) if d['property'].startswith('font') or d['property']=='letter-spacing'))
        if frozen(before['cueCss'])!=frozen(value['cueCss']):raise ValueError('微调改变了未授权字体或配色；保留原候选')
        source.update(value)
        errors=[i for i in collect_issues(payload,ledger) if i['candidate_index']==index]
        if errors:raise ValueError('微调仍有技术错误：'+'；'.join(i['path']+': '+str(i.get('constraint',i['category'])) for i in errors))
        if cancel_check and cancel_check():raise ValueError('局部微调已取消')
        from .motion_spec_repair import changed_paths
        ledger.value['visual_revision'].update(status='applied',changed_paths=changed_paths(before,source),after_hash=digest(canonical(source)))
        return accept_authored_set(payload,ledger,selection.provider,selection.model,allow_partial=True,cancel_check=cancel_check,request_id=request_id)
    except Exception as exc:
        ledger.value['visual_revision'].update(status='rejected',error=str(exc)[:600]);raise
    finally:
        ledger.value['visual_revision'].update(elapsed_seconds=time.monotonic()-started,invocation=client.invocation_trace());ledger.save()
