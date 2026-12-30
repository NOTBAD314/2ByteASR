"""Stable stage units recovered from receipts, independent of final cue numbers.

The original report/evidence are historical. Current operational state lives in
optional generation metadata; validated results are saved before completion.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path

KEY='processing_recovery'
TERMINAL=frozenset({'completed','completed_no_change','proposals_pending','applied','removed'})
WHOLE_STAGE_CUES=40
ACTIVE_KEYS=set()  # GUI ownership only; never persisted as a process identity.


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _evidence(project):
    return [(str(key),row) for key,row in project.asr_evidence.items() if str(key).startswith('segment:') and isinstance(row,dict)]


def _polish_detail(row):
    return (row.get('caption_arbitration') or {}).get('terminology_polish') or {}


def _input_text(row):
    detail=_polish_detail(row)
    return str(detail.get('input_text') or detail.get('original_text') or row.get('text') or '')


def _join_before(project,parts,text):
    if not parts or not parts[-1]['text'] or not text:return ''
    from ..subtitle_rules.correction_risk import SPACED_LANGUAGES
    language=(project.generation_metadata.get('language') or {}).get('code')
    if not language:
        from ..subtitle_rules.language_rules import detect_language
        language=detect_language([cue.text for cue in project.cues])[0]
    return ' ' if language in SPACED_LANGUAGES else ''


def _current_parts(project,refs,start,end):
    parts=[];offset=0
    from ..timeline.caption_frame_time import project_frame_rate
    from ..timeline.clip_time_mapper import frame_tolerance_ms
    tolerance=frame_tolerance_ms(float(project_frame_rate(project) or 0))
    for cue in sorted(project.cues,key=lambda c:(c.start_ms,c.end_ms,c.id)):
        if not set(cue.evidence_refs)&set(refs):continue
        overlap=min(end,cue.end_ms)-max(start,cue.start_ms)
        # Source refs can touch the previous caption by one rounded frame.
        # Such a neighbour is context, not ownership of this failed utterance.
        if overlap<=0:continue
        if (overlap<=tolerance and end-start>50
                and (cue.start_ms<start or cue.end_ms>end)):continue
        separator=_join_before(project,parts,cue.text)
        offset+=len(separator)
        row={'cue_id':cue.id,'start_ms':cue.start_ms,'end_ms':cue.end_ms,'speaker_id':cue.speaker_id,
             'text':cue.text,'evidence_refs':list(cue.evidence_refs),'offset':offset}
        if separator:row['join_before']=separator
        parts.append(row);offset+=len(cue.text)
    return parts


def capture_unit(project,unit):
    if unit.get('capture_by_id'):
        chosen=set(unit.get('cue_ids',()))
        parts=[];offset=0
        for cue in sorted(project.cues,key=lambda c:(c.start_ms,c.end_ms,c.id)):
            if cue.id not in chosen:continue
            separator=_join_before(project,parts,cue.text)
            offset+=len(separator)
            parts.append({'cue_id':cue.id,'start_ms':cue.start_ms,'end_ms':cue.end_ms,'speaker_id':cue.speaker_id,
                'text':cue.text,'evidence_refs':list(cue.evidence_refs),'offset':offset})
            if separator:parts[-1]['join_before']=separator
            offset+=len(cue.text)
    else:parts=_current_parts(project,unit.get('evidence_refs',()),*unit.get('source_range_ms',(0,0)))
    text=''.join(row.get('join_before','')+row['text'] for row in parts)
    from ..subtitle_rules.subtitle_translation import records_of
    return {'parts':parts,'text':text,'version':digest(parts),'project_id':str(project.project_id),
            'job_id':str(project.generation_metadata.get('job_id') or ''),'media_path':project.media.path,
            'translation_version':digest({p['cue_id']:records_of(project).get(p['cue_id']) for p in parts})}


def input_matches(project,captured):
    if str(project.project_id)!=captured.get('project_id'):return False
    if str(project.generation_metadata.get('job_id') or '')!=captured.get('job_id'):return False
    if project.media.path!=captured.get('media_path'):return False
    from ..subtitle_rules.subtitle_translation import records_of
    if digest({p['cue_id']:records_of(project).get(p['cue_id']) for p in captured.get('parts',())})!=captured.get('translation_version'):return False
    by_id={c.id:c for c in project.cues}
    actual=[]
    for row in captured.get('parts',()):
        cue=by_id.get(row['cue_id'])
        if cue is None:return False
        actual.append({'cue_id':cue.id,'start_ms':cue.start_ms,'end_ms':cue.end_ms,'speaker_id':cue.speaker_id,
            'text':cue.text,'evidence_refs':list(cue.evidence_refs),'offset':row['offset']})
        if 'join_before' in row:actual[-1]['join_before']=row['join_before']
    return digest(actual)==captured.get('version')


def without_answers(unit):
    """``unit`` as it belongs in the project: an attempt's own answers are applied or dropped, never kept."""
    return {key:value for key,value in unit.items() if key not in {'translation_result','replacements'}}


def narrow_translation(project,unit):
    """Leave in ``unit`` only the lines that still have no translation; returns them.

    The records say who owns a line: one that is translated, or that a person wrote or cleared,
    is not sent (and paid for) again and does not make the rest of its range look edited."""
    from ..subtitle_rules.subtitle_translation import records_of
    records=records_of(project);present={cue.id for cue in project.cues};left=[];done=set(unit.get('completed_cue_ids') or ())
    for cue_id in unit.get('cue_ids') or ():
        record=records.get(cue_id)
        if record and record.get('status')!='failed' and (record.get('origin')=='manual' or str(record.get('text') or '').strip()):
            done.add(cue_id)
        elif cue_id in present:left.append(cue_id)
    if left:
        unit.update(cue_ids=left,completed_cue_ids=sorted(done),capture_by_id=True)
        unit['input']=capture_unit(project,unit)
    return left


def _pending_grouping(project,report):
    """(batch, caption ids, reason) of every range delivered without AI line breaking."""
    metadata=project.generation_metadata
    pending=(report.get('result') or {}).get('grouping_pending') or metadata.get('grouping_pending') or ()
    if not pending:return
    spans=(metadata.get('segmentation_source_spans') or {}).get('cues') or {}
    for row in pending:
        if not isinstance(row,dict):continue
        sources={str(key) for key in row.get('source_segment_ids') or ()}
        ids=[]
        for cue in sorted(project.cues,key=lambda c:(c.start_ms,c.end_ms,c.id)):
            info=spans.get(cue.id) or {}
            owned={str(part.get('source_id')) for part in info.get('parts') or ()}
            if owned and owned<=sources and info.get('origin') not in {'ai_accepted','ai_targeted_correction'}:
                ids.append(cue.id)
        if ids:yield str(row.get('batch_id')),ids,'断句没有完成，目前按识别出的原句分条'


def _keep_word_changes(project,unit):
    """Saved suggestions with only what the model changed.

    Up to 1.3.3 a retry also saved the removal of the punctuation, spaces and
    line breaks a person had typed (the proofreading service answers without
    them). Such a project still offers it for adoption when it is opened."""
    from ..glossary.studio_glossary_review import transplant_model_edits
    from ..subtitle_rules.language_rules import language_scope,project_language
    saved=unit.get('proposals')
    if not saved:return
    rows=[]
    with language_scope(project_language(project)):
        for row in saved:
            original=str(row.get('original') or '')
            text=transplant_model_edits(original,row.get('replacement') or '')
            if text!=original:rows.append(row if text is None else {**row,'replacement':text})
    if rows==saved:return
    unit['proposals']=rows
    if not rows and not unit.get('pending_projection'):
        unit.update(status='completed_no_change',reason='文字校对已完成，无需修改当前文字')


def _failed_translation_target(project,report):
    """The language of a translation that failed as a whole, or ''."""
    last=next((e for e in reversed(report.get('events') or ()) if e.get('event') in
               {'subtitle_translation','subtitle_translation_failed','subtitle_translation_skipped'}),None)
    if not last or last['event']!='subtitle_translation_failed':return ''
    from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET,normalize_target
    chosen=(project.generation_metadata.get('subtitle_output') or {}).get('translation_script') or DEFAULT_TARGET
    try:return normalize_target(chosen)
    except ValueError:return DEFAULT_TARGET


def recover_units(project,report):
    """Never use final caption index or a bare segment:N as a failed identity."""
    report=report or {};meta=project.generation_metadata
    job=str(report.get('job_id') or meta.get('job_id') or project.project_id)
    stored={key:without_answers(unit) for key,unit in copy.deepcopy((meta.get(KEY) or {}).get('units') or {}).items()}
    summary=report.get('polishing_summary') or meta.get('polishing_summary') or {}
    failed=list(dict.fromkeys(summary.get('fallback_ids') or ()))
    if not failed:
        failed=[str((row.get('caption_arbitration',{}).get('processing_identity') or {}).get('polish_record_id') or ref.partition(':')[2])
            for ref,row in _evidence(project) if _polish_detail(row).get('response_state')=='fallback']
    review={str(r.get('cue_id')):r for r in report.get('review_items',())
            if r.get('category')=='校对回退' and r.get('cue_id') is not None}
    evidence=_evidence(project);rows=[]
    for original in failed:
        key=f'{job}:polish:{original}'
        if key in stored and stored[key].get('status') in TERMINAL:
            rows.append(stored[key]);continue
        hint=review.get(str(original),{})
        quote=str(hint.get('text') or '')
        time_ms=round(float(hint.get('timestamp') or 0)*1000) if hint.get('timestamp') is not None else None
        stamped=[(ref,row) for ref,row in evidence if str((row.get('caption_arbitration',{}).get('processing_identity') or {}).get('polish_record_id',''))==str(original)]
        matches=stamped or [(ref,row) for ref,row in evidence if quote and _input_text(row)==quote
            and (time_ms is None or abs(int(row.get('start_ms',0))-time_ms)<=50)]
        if not matches and len(failed)==1:
            matches=[(ref,row) for ref,row in evidence if _polish_detail(row).get('response_state')=='fallback']
        unit=copy.deepcopy(stored.get(key) or {})
        unit.update(key=key,job_id=job,project_id=str(project.project_id),stage='polish',original_ids=[original],
            reason=(summary.get('failure_records') or {}).get(str(original),'polish_failed'),retryable=False)
        if len(matches)==1:
            ref,row=matches[0];detail=_polish_detail(row)
            unit.update(evidence_refs=[ref],source_range_ms=[int(row.get('start_ms',0)),int(row.get('end_ms',0))],
                source_text_sha256=digest(_input_text(row)),failure_detail=copy.deepcopy(detail.get('validation_failure') or {}))
            captured=capture_unit(project,unit)
            unit.update(input=captured,cue_ids=[p['cue_id'] for p in captured['parts']],
                status=unit.get('status','failed'),retryable=bool(captured['parts']))
            if detail.get('validation_failure', {}).get('reason') == 'source_quote_not_found':
                unit.update(status='completed_no_change', retryable=False, classification='protection_rejection',
                    reason='AI建议引用的原文不存在，已拒绝建议并保留原字幕；属于保护警告')
            if not captured['parts']:unit.update(status='blocked',reason='失败处理记录仍在，但当前字幕缺少可确认的对应范围')
        else:unit.update(status='blocked',reason='原失败输入关联缺失或不唯一，不能按同号字幕猜测重试范围',evidence_refs=[],cue_ids=[])
        rows.append(unit)
    missing=max(0,int(summary.get('fallback_cues',0) or 0)-len(failed))
    for index in range(missing):
        key=f'{job}:polish:missing-{index}'
        rows.append(stored.get(key) or {'key':key,'job_id':job,'project_id':str(project.project_id),'stage':'polish',
            'status':'blocked','retryable':False,'reason':'历史摘要有失败计数，但未保存任务ID与输入范围','original_ids':[],
            'evidence_refs':[],'cue_ids':[]})
    def add_stage(stage,identity,ids,reason,**extra):
        key=f'{job}:{stage}:{identity}'
        prior=stored.get(key)
        if prior and prior.get('status') in TERMINAL:
            rows.append(prior);return
        if prior and prior.get('completed_cue_ids'):
            ids=[key for key in ids if key not in prior['completed_cue_ids']]
        unit={**copy.deepcopy(prior or {}),'key':key,'job_id':job,'project_id':str(project.project_id),'stage':stage,
              'status':'failed','retryable':bool(ids),'cue_ids':list(ids),'capture_by_id':True,'reason':reason,**extra}
        unit['input']=capture_unit(project,unit)
        if not unit['input']['parts']:unit.update(status='blocked',retryable=False,reason='原失败字幕已移除；缺少可确认的当前输入')
        rows.append(unit)
    refine=(project.studio_state or {}).get('ai_sentence_refine') or {}
    for cue_id in refine.get('failed_cue_ids') or ():
        add_stage('grouping','refine-'+str(cue_id),[cue_id],refine.get('last_error') or '断句校验未通过')
    # 2026-11-16: batches the thinking-escalation retry rescued are not failed units, and that
    # retry's own fallbacks (batch E*) repeat the original batch's record.
    rescued={str(index) for event in report.get('events') or () if event.get('event')=='ai_escalation_round'
             and event.get('state')=='completed' and event.get('stage')=='grouped'
             for index in event.get('resolved_batches') or ()}
    for event in report.get('events') or ():
        if event.get('event')!='grouping_api_fallback':continue
        batch=str(event.get('batch_index',''))
        if batch.startswith('E') or batch.split('.')[0] in rescued:continue
        start=round(float(event.get('segment_start',0))*1000);end=round(float(event.get('segment_end',0))*1000)
        source_ids=event.get('source_processing_ids') or ()
        refs={'segment:'+str(key) for key in source_ids} if source_ids else {
            ref for ref,row in evidence if min(end,int(row.get('end_ms',0)))-max(start,int(row.get('start_ms',0)))>10}
        ids=[c.id for c in project.cues if refs.intersection(c.evidence_refs)]
        add_stage('grouping','batch-'+str(event.get('batch_index')),ids,event.get('category') or '断句回退',diagnostic=event)
    # 2026-12-12: ranges delivered without AI line breaking. They were only named
    # in the status line, so neither 重试 nor 兔白处理 could finish them.
    covered={cue_id for unit in rows if unit['stage']=='grouping' for cue_id in unit.get('cue_ids') or ()}
    for batch,ids,reason in _pending_grouping(project,report):
        ids=[key for key in ids if key not in covered]
        if ids:add_stage('grouping','batch-'+batch,ids,reason)
    from ..subtitle_rules.subtitle_translation import records_of,container_target
    translation_records=records_of(project)
    for cue_id,record in translation_records.items():
        if record.get('status')=='failed':
            # A retry that once finished this line says nothing about a failure with other text.
            finished=stored.get(f'{job}:translation:{cue_id}') or {}
            if finished.get('status') in TERMINAL and finished.get('input') and not input_matches(project,finished['input']):
                del stored[f'{job}:translation:{cue_id}']
            add_stage('translation',cue_id,[cue_id],record.get('error') or '翻译未完成',target=container_target(project))
    translation_events=[e for e in report.get('events',()) if e.get('event')=='subtitle_translation']
    old_translation_failed=int(translation_events[-1].get('failed',0) or 0) if translation_events else 0
    unfinished=_failed_translation_target(project,report)
    if unfinished and not translation_records:
        # The whole stage failed before one answer was stored: small ranges, as in the original run.
        ids=[c.id for c in sorted(project.cues,key=lambda c:(c.start_ms,c.end_ms,c.id)) if str(c.text or '').strip()]
        for index in range(0,len(ids),WHOLE_STAGE_CUES):
            add_stage('translation',f'whole-{index//WHOLE_STAGE_CUES+1}',ids[index:index+WHOLE_STAGE_CUES],
                      '翻译这一步没有完成',target=unfinished)
    elif old_translation_failed and not translation_records:
        add_stage('translation','missing-input',[],'原报告记有翻译失败，但工程没有保存译文记录及输入ID；请在双语面板明确选择字幕重新翻译')
    # New stage units retain their persisted identities.
    known={u['key'] for u in rows}
    # A line that failed by itself has its own unit; its old range must not send it a second time.
    alone={cue_id for cue_id,record in translation_records.items() if record.get('status')=='failed'}
    for key,unit in stored.items():
        if key in known:continue
        # A workbench caption that is no longer listed as failed was finished there meanwhile.
        if ':grouping:refine-' in key and unit.get('status') not in TERMINAL:continue
        if unit.get('stage')=='translation' and unit.get('status') not in TERMINAL and key not in ACTIVE_KEYS:
            whole=unit.get('cue_ids') or ()
            left=narrow_translation(project,unit)
            if left and alone.intersection(left):
                left=[cue_id for cue_id in left if cue_id not in alone]
                if not left:continue
                unit.update(cue_ids=left);unit['input']=capture_unit(project,unit)
            if left:unit.update(retryable=True,status='failed' if unit.get('status')=='blocked' else unit.get('status'))
            elif whole:unit.update(status='completed',retryable=False,reason='这些字幕都已有译文，或已由你处理')
        rows.append(unit)
    for unit in rows:
        if unit.get('status')=='running' and unit['key'] not in ACTIVE_KEYS:
            unit.update(status='failed',reason='上次重试已中断或窗口已关闭；保留当前文字，可继续重试')
        elif unit.get('status')=='proposals_pending':_keep_word_changes(project,unit)
    # Multiple callbacks/events of one stable stage unit remain one task.
    return list({row['key']: row for row in rows}.values())


def failure_summary(project,report):
    units=recover_units(project,report)
    failed=[u for u in units if u.get('status') not in TERMINAL]
    return {'units':units,'failed_tasks':len(failed),'retryable_tasks':sum(bool(u.get('retryable')) for u in failed),
            'affected_cues':len({c for u in failed for c in u.get('cue_ids',())}),
            'pending_proposals':sum(u.get('status')=='proposals_pending' and input_matches(project,u['input']) for u in units)}


def effective_report(project,report, *, summary=None):
    """Reconcile current completion UI without editing historical diagnostics."""
    result=dict(report);summary=summary if summary is not None else failure_summary(project,report)
    from .speech_recovery_project import project_ranges
    from .speech_coverage import KEY, counts as speech_counts
    if KEY in project.generation_metadata:
        state = copy.deepcopy(project.generation_metadata[KEY])
        active_ids = {r['id'] for r in project_ranges(project)}
        state['gaps'] = [g for g in state.get('gaps', ()) if g['id'] in active_ids]
        result['result'] = copy.deepcopy(report.get('result') or {})
        result['result']['speech_coverage'] = state
        result['result']['transcript_counts'] = dict(result['result'].get('transcript_counts') or {},
                                                     **speech_counts(state))
    result['polishing_summary']=dict(report.get('polishing_summary') or project.generation_metadata.get('polishing_summary') or {})
    units=summary['units'];polish=[u for u in units if u['stage']=='polish']
    pending=[u for u in polish if u.get('status') not in TERMINAL]
    resolved={str(i) for u in polish if u.get('status') in TERMINAL for i in u.get('original_ids',())}
    if polish:
        value=result.setdefault('polishing_summary',copy.deepcopy(project.generation_metadata.get('polishing_summary') or {}))
        result['historical_polishing_summary']=copy.deepcopy(report.get('polishing_summary') or {})
        value['fallback_ids']=[i for u in pending for i in u.get('original_ids',())]
        value['fallback_cues']=len(pending)
        # A retry unit is one processing record; after partial retries it no
        # longer describes the original batch boundaries. Keep those as
        # history, never invent a current "one fallback batch" aggregate.
        value['count_scope']='current_processing_task'
        value['historical_batch_counts']={k:report.get('polishing_summary',{}).get(k) for k in ('success_batches','fallback_batches')}
        value['success_batches']=None;value['fallback_batches']=None
        from collections import Counter
        value['failure_categories']=dict(Counter(u.get('reason','failed') for u in pending))
        value['failure_records']={str(i):u.get('reason','failed') for u in pending for i in u.get('original_ids',())}
        success={str(i) for i in value.get('success_ids') or ()}|resolved
        success_ids=sorted(map(int,success)) if all(i.isdigit() for i in success) else sorted(success)
        value.update(success_ids=success_ids,success_cues=len(success))
        result['review_items']=[row for row in result.get('review_items',()) if not(row.get('category')=='校对回退' and str(row.get('cue_id')) in resolved)]
        if resolved:
            from .recognition_outcome import review_severity
            from collections import Counter
            result['review_severity_counts']=dict(Counter(review_severity(r) for r in result['review_items']))
    result['_stage_recovery']={k:v for k,v in summary.items() if k!='units'}
    remaining={u['stage'] for u in units if u.get('status') not in TERMINAL}
    if 'grouping' not in remaining and any(u['stage']=='grouping' for u in units):
        if (result.get('result') or {}).get('grouping_pending'):
            result['result']={**result['result'],'grouping_pending':[]}
            if result.get('status')=='partial_recovery':result['status']='degraded_success'
        result['events']=[e for e in result.get('events',()) if e.get('event')!='grouping_api_fallback']
        result['review_items']=[r for r in result.get('review_items',()) if r.get('category')!='断句回退']
    if 'translation' not in remaining and any(u['stage']=='translation' for u in units):
        result['review_items']=[r for r in result.get('review_items',()) if r.get('category')!='翻译未全部完成']
        result['events']=[dict(event,failed=0) if event.get('event')=='subtitle_translation' else event
                          for event in result.get('events',())]
    if 'review_items' in result:
        from .recognition_outcome import review_severity
        from collections import Counter
        result['review_severity_counts']=dict(Counter(review_severity(r) for r in result['review_items']))
    from .current_review import current_review
    current=current_review(project,report,units=units)
    result['_current_review']=current
    result['review_items']=[*current['items'],*current['suggestions'],*current['warnings']]
    from .recognition_outcome import review_severity
    from collections import Counter
    result['review_severity_counts']=dict(Counter(review_severity(r) for r in result['review_items']))
    acceptance = project.generation_metadata.get('transcript_acceptance') or {}
    if acceptance.get('range_results'):
        from .transcript_acceptance import pending_ranges
        from .transcript_delivery import terminal_status, report_counts
        counts = dict(acceptance.get('counts') or report_counts(report))
        counts['pending_range_count'] = len(pending_ranges(acceptance))
        counts['final_cue_count'] = len(project.cues)
        result['result'] = {**(result.get('result') or {}), 'cue_count': len(project.cues), 'transcript_counts': counts}
        result['status'] = terminal_status(counts, len(project.cues))
        result['_language_recovery'] = {'original_status': report.get('status'), 'current_project': True}
    return result


def refresh_completion_evidence(project,evidence):
    """Completion page and retry button read the same reconciled units."""
    if project is None or not evidence.get('display_payload'):return
    runtime=getattr(project,'_studio_state_runtime',None)
    stamp=(id(project),getattr(runtime,'revision',0),id(project.cues),len(project.cues),
           id(project.generation_metadata.get(KEY)),id(project.studio_state.get('recognition_review_decisions')))
    if evidence.get('_current_review_stamp')==stamp:return
    original=evidence.setdefault('historical_payload',evidence['display_payload'])
    summary=failure_summary(project,original)
    display=effective_report(project,original,summary=summary)
    from .recognition_outcome import normalize_recognition_outcome
    evidence['display_payload']=display
    evidence['outcome']=normalize_recognition_outcome(display,delivery_witness=evidence.get('delivery_witness'))
    evidence['stage_recovery']=summary
    evidence['_current_review_stamp']=stamp


def save_unit_states(project,report,updates,*,path):
    """Successful states become visible only after the current project saves."""
    metadata=copy.deepcopy(project.generation_metadata)
    ledger=copy.deepcopy(metadata.get(KEY) or {'version':1,'units':{}})
    ledger['units']={key:without_answers(unit) for key,unit in (ledger.get('units') or {}).items()}
    for unit in updates:
        if unit.get('project_id')!=str(project.project_id):raise ValueError('重试工程已改变')
        if unit.get('input') and not input_matches(project,unit['input']):raise ValueError('重试范围已被编辑；结果未覆盖新修改')
        ledger['units'][unit['key']]=copy.deepcopy(without_answers(unit))
    metadata[KEY]=ledger
    candidate=copy.copy(project);candidate.generation_metadata=metadata
    from ..projects.project_disk import save_candidate
    save_candidate(project,candidate,Path(path))
    from .task_journal import record_optional_result
    for unit in updates:record_optional_result(candidate,report,unit,path)
    from ..projects.studio_runtime_state import state_for,DirtyDomain
    with state_for(project).transaction(project,action_id='保存阶段重试状态',dirty=DirtyDomain.AUTOSAVE,
            affected_cue_ids=tuple({c for u in updates for c in u.get('cue_ids',())})):
        project.generation_metadata=metadata
    return ledger
