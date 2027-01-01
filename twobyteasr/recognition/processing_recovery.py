"""Stable stage units recovered from receipts, independent of final cue numbers.

The original report/evidence are historical. Current operational state lives in
optional generation metadata; validated results are saved before completion.
"""
from __future__ import annotations
import copy
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from functools import cached_property
from pathlib import Path

from ..projects.document_read import (
    evidence_view, read_fields, read_records, read_records_only, read_value,
)

KEY='processing_recovery'
TERMINAL=frozenset({'completed','completed_no_change','proposals_pending','applied','removed'})
WHOLE_STAGE_CUES=40
ACTIVE_KEYS=set()  # GUI ownership only; never persisted as a process identity.


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _evidence(project):
    return [(str(key),row) for key,row in evidence_view(project).asr_evidence.items() if str(key).startswith('segment:') and isinstance(row,dict)]


def _polish_detail(row):
    return (row.get('caption_arbitration') or {}).get('terminology_polish') or {}


def _input_text(row):
    detail=_polish_detail(row)
    return str(detail.get('input_text') or detail.get('original_text') or row.get('text') or '')


def _time_key(cue):
    return cue.start_ms, cue.end_ms, cue.id


class _Index:
    """One read of this particular manuscript. Never reuse after an edit."""

    def __init__(self, project):
        self.project = project

    @cached_property
    def by_id(self):
        return {cue.id: cue for cue in read_records_only(self.project)}

    @cached_property
    def ordered(self):
        return sorted(self.by_id.values(), key=_time_key)

    @cached_property
    def by_reference(self):
        result = defaultdict(list)
        for i, cue in enumerate(self.by_id.values()):
            for ref in cue.evidence_refs:
                result[ref].append((i, cue.id))
        return result

    def referenced(self, refs):
        # Preserve document order for grouping, even when the file isn't in
        # timeline order. One caption can carry several source receipts.
        return [self.by_id[key] for _, key in sorted({
            entry for ref in refs for entry in self.by_reference.get(ref, ())})]

    @cached_property
    def evidence(self):
        return _evidence(self.project)

    @cached_property
    def stamped(self):
        result = defaultdict(list)
        for ref, row in self.evidence:
            identity = (row.get('caption_arbitration', {}).get('processing_identity') or {})
            result[str(identity.get('polish_record_id', ''))].append((ref, row))
        return result

    @cached_property
    def quotes(self):
        result = defaultdict(list)
        for ref, row in self.evidence:
            result[_input_text(row)].append((ref, row))
        return result

    @cached_property
    def quote_times(self):
        return {}

    def matching(self, quote, time_ms):
        entries = self.quotes.get(quote, ())
        if time_ms is None or not entries:
            return entries
        if quote not in self.quote_times:
            rows = sorted(entries, key=lambda pair: int(pair[1].get('start_ms', 0)))
            self.quote_times[quote] = [int(row.get('start_ms', 0)) for _, row in rows], rows
        times, rows = self.quote_times[quote]
        return rows[bisect_left(times, time_ms-50):bisect_right(times, time_ms+50)]

    @cached_property
    def evidence_times(self):
        from .time_window_index import TimeWindowIndex
        return TimeWindowIndex([dict(start=int(row.get('start_ms', 0)), end=int(row.get('end_ms', 0)))
                                for _, row in self.evidence])

    def overlapping(self, start, end):
        windows = self.evidence_times
        return {self.evidence[i][0] for i in windows.indices(start, end)
                if min(end, windows.rows[i]['end']) - max(start, windows.rows[i]['start']) > 10}

    @cached_property
    def gap(self):
        from ..subtitle_rules.correction_risk import SPACED_LANGUAGES
        language = (read_value(self.project, 'generation_metadata', 'language') or {}).get('code')
        if not language:
            from ..subtitle_rules.language_rules import detect_language
            language = detect_language([cue.text for cue in self.by_id.values()])[0]
        return ' ' if language in SPACED_LANGUAGES else ''

    @cached_property
    def tolerance(self):
        from ..timeline.caption_frame_time import project_frame_rate
        from ..timeline.clip_time_mapper import frame_tolerance_ms
        return frame_tolerance_ms(float(project_frame_rate(self.project) or 0))

    @cached_property
    def translations(self):
        return read_records(self.project)

    def targets(self, unit):
        if unit.get('capture_by_id'):
            return [self.by_id[key] for key in set(unit.get('cue_ids', ())) if key in self.by_id]
        start, end = unit.get('source_range_ms', (0, 0))
        cues = self.referenced(unit.get('evidence_refs', ()))
        # A reference may touch a neighbour by one rounded frame. Context
        # alone does not grant ownership of a failed utterance.
        result = []
        for cue in cues:
            overlap = min(end, cue.end_ms) - max(start, cue.start_ms)
            if overlap <= 0 or (overlap <= self.tolerance and end-start > 50
                                and (cue.start_ms < start or cue.end_ms > end)):
                continue
            result.append(cue)
        return result


def capture_unit(project, unit, *, _index=None):
    index = _index or _Index(project)
    parts, offset = [], 0
    for cue in sorted(index.targets(unit), key=_time_key):
        separator = index.gap if parts and parts[-1]['text'] and cue.text else ''
        offset += len(separator)
        row = dict(cue_id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms, speaker_id=cue.speaker_id,
                   text=cue.text, evidence_refs=list(cue.evidence_refs), offset=offset)
        if separator:
            row['join_before'] = separator
        parts.append(row)
        offset += len(cue.text)
    text = ''.join(row.get('join_before', '')+row['text'] for row in parts)
    return {'parts': parts, 'text': text, 'version': digest(parts), 'project_id': str(project.project_id),
            'job_id': str(read_value(project, 'generation_metadata', 'job_id') or ''), 'media_path': project.media.path,
            'translation_version': digest({p['cue_id']: index.translations.get(p['cue_id']) for p in parts})}


def input_matches(project,captured, *, _index=None):
    if str(project.project_id)!=captured.get('project_id'):return False
    if str(read_value(project,'generation_metadata','job_id') or '')!=captured.get('job_id'):return False
    if project.media.path!=captured.get('media_path'):return False
    index = _index or _Index(project)
    if digest({p['cue_id']:index.translations.get(p['cue_id']) for p in captured.get('parts',())})!=captured.get('translation_version'):return False
    by_id = index.by_id
    actual=[]
    for row in captured.get('parts',()):
        cue=by_id.get(row['cue_id'])
        if cue is None:return False
        actual.append({'cue_id':cue.id,'start_ms':cue.start_ms,'end_ms':cue.end_ms,'speaker_id':cue.speaker_id,
            'text':cue.text,'evidence_refs':list(cue.evidence_refs),'offset':row['offset']})
        if 'join_before' in row:actual[-1]['join_before']=row['join_before']
    return digest(actual)==captured.get('version')


def _pending_grouping(project, report, index):
    """(batch, caption ids, reason) of every range delivered without AI line breaking."""
    metadata=read_fields(project,'generation_metadata')
    pending=(report.get('result') or {}).get('grouping_pending') or metadata.get('grouping_pending') or ()
    if not pending:return
    spans=(metadata.get('segmentation_source_spans') or {}).get('cues') or {}
    owners = defaultdict(list)
    for rank, cue in enumerate(index.ordered):
        info = spans.get(cue.id) or {}
        owned = {str(part.get('source_id')) for part in info.get('parts') or ()}
        if owned and info.get('origin') not in {'ai_accepted', 'ai_targeted_correction'}:
            owners[next(iter(owned))].append((rank, cue.id, owned))
    for row in pending:
        if not isinstance(row, dict):
            continue
        sources = {str(key) for key in row.get('source_segment_ids') or ()}
        ids = [key for _, key in sorted((rank, key) for source in sources
                                       for rank, key, owned in owners.get(source, ()) if owned <= sources)]
        if ids:yield str(row.get('batch_id')),ids,'断句没有完成，目前按识别出的原句分条'


def _failed_translation_target(project,report):
    """The language of a translation that failed as a whole, or ''."""
    last=next((e for e in reversed(report.get('events') or ()) if e.get('event') in
               {'subtitle_translation','subtitle_translation_failed','subtitle_translation_skipped'}),None)
    if not last or last['event']!='subtitle_translation_failed':return ''
    from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET,normalize_target
    chosen=(read_fields(project,'generation_metadata').get('subtitle_output') or {}).get('translation_script') or DEFAULT_TARGET
    try:return normalize_target(chosen)
    except ValueError:return DEFAULT_TARGET


def recover_units(project,report, *, _index=None):
    """Never use final caption index or a bare segment:N as a failed identity."""
    lookup = _index or _Index(project)
    report=report or {};meta=read_fields(project,'generation_metadata')
    job=str(report.get('job_id') or meta.get('job_id') or project.project_id)
    stored=copy.deepcopy((meta.get(KEY) or {}).get('units') or {})
    summary=report.get('polishing_summary') or meta.get('polishing_summary') or {}
    failed=list(dict.fromkeys(summary.get('fallback_ids') or ()))
    if not failed:
        failed=[str((row.get('caption_arbitration',{}).get('processing_identity') or {}).get('polish_record_id') or ref.partition(':')[2])
            for ref,row in lookup.evidence if _polish_detail(row).get('response_state')=='fallback']
    review={str(r.get('cue_id')):r for r in report.get('review_items',())
            if r.get('category')=='校对回退' and r.get('cue_id') is not None}
    rows=[]
    for original in failed:
        key=f'{job}:polish:{original}'
        if key in stored and stored[key].get('status') in TERMINAL:
            rows.append(stored[key]);continue
        hint=review.get(str(original),{})
        quote=str(hint.get('text') or '')
        time_ms=round(float(hint.get('timestamp') or 0)*1000) if hint.get('timestamp') is not None else None
        matches = lookup.stamped.get(str(original))
        if not matches and quote:
            matches = lookup.matching(quote, time_ms)
        if not matches and len(failed) == 1:
            matches = [(ref, row) for ref, row in lookup.evidence if _polish_detail(row).get('response_state') == 'fallback']
        matches = matches or ()
        unit=copy.deepcopy(stored.get(key) or {})
        unit.update(key=key,job_id=job,project_id=str(project.project_id),stage='polish',original_ids=[original],
            reason=(summary.get('failure_records') or {}).get(str(original),'polish_failed'),retryable=False)
        if len(matches)==1:
            ref,row=matches[0];detail=_polish_detail(row)
            unit.update(evidence_refs=[ref],source_range_ms=[int(row.get('start_ms',0)),int(row.get('end_ms',0))],
                source_text_sha256=digest(_input_text(row)),failure_detail=copy.deepcopy(detail.get('validation_failure') or {}))
            captured=capture_unit(project,unit,_index=lookup)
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
            completed = set(prior['completed_cue_ids'])
            ids=[key for key in ids if key not in completed]
        unit={**copy.deepcopy(prior or {}),'key':key,'job_id':job,'project_id':str(project.project_id),'stage':stage,
              'status':'failed','retryable':bool(ids),'cue_ids':list(ids),'capture_by_id':True,'reason':reason,**extra}
        unit['input']=capture_unit(project,unit,_index=lookup)
        if not unit['input']['parts']:unit.update(status='blocked',retryable=False,reason='原失败字幕已移除；缺少可确认的当前输入')
        rows.append(unit)
    refine=(read_fields(project,'studio_state') or {}).get('ai_sentence_refine') or {}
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
        refs = {'segment:'+str(key) for key in source_ids} if source_ids else lookup.overlapping(start, end)
        ids = [cue.id for cue in lookup.referenced(refs)]
        add_stage('grouping','batch-'+str(event.get('batch_index')),ids,event.get('category') or '断句回退',diagnostic=event)
    # 2026-12-12: ranges delivered without AI line breaking. They were only named
    # in the status line, so neither 重试 nor 兔白处理 could finish them.
    covered={cue_id for unit in rows if unit['stage']=='grouping' for cue_id in unit.get('cue_ids') or ()}
    for batch,ids,reason in _pending_grouping(project,report,lookup):
        ids=[key for key in ids if key not in covered]
        if ids:add_stage('grouping','batch-'+batch,ids,reason)
    from ..subtitle_rules.subtitle_translation import container_target
    translation_records=lookup.translations
    for cue_id,record in translation_records.items():
        if record.get('status')=='failed':
            add_stage('translation',cue_id,[cue_id],record.get('error') or '翻译未完成',target=container_target(project))
    translation_events=[e for e in report.get('events',()) if e.get('event')=='subtitle_translation']
    old_translation_failed=int(translation_events[-1].get('failed',0) or 0) if translation_events else 0
    unfinished=_failed_translation_target(project,report)
    if unfinished and not translation_records:
        # The whole stage failed before one answer was stored: small ranges, as in the original run.
        ids=[c.id for c in lookup.ordered if str(c.text or '').strip()]
        for index in range(0,len(ids),WHOLE_STAGE_CUES):
            add_stage('translation',f'whole-{index//WHOLE_STAGE_CUES+1}',ids[index:index+WHOLE_STAGE_CUES],
                      '翻译这一步没有完成',target=unfinished)
    elif old_translation_failed and not translation_records:
        add_stage('translation','missing-input',[],'原报告记有翻译失败，但工程没有保存译文记录及输入ID；请在双语面板明确选择字幕重新翻译')
    # New stage units retain their persisted identities.
    known={u['key'] for u in rows}
    # A workbench caption that is no longer listed as failed was finished there meanwhile.
    rows.extend(v for k,v in stored.items() if k not in known
                and not (':grouping:refine-' in k and v.get('status') not in TERMINAL))
    for unit in rows:
        if unit.get('status')=='running' and unit['key'] not in ACTIVE_KEYS:
            unit.update(status='failed',reason='上次重试已中断或窗口已关闭；保留当前文字，可继续重试')
        if unit.get("stage") == "translation" and unit.get("status") not in TERMINAL:
            reasons = [unit.get("reason")] + [translation_records.get(cid, {}).get(field)
                      for cid in unit.get("cue_ids", ()) for field in ("error", "last_error")]
            if any(str(reason).startswith("provider_error:charge_unknown:") for reason in reasons):
                unit.update(status="blocked", retryable=False,
                            reason="provider_error:charge_unknown: 请先核对服务记录，暂勿重发。")
    # Multiple callbacks/events of one stable stage unit remain one task.
    return list({row['key']: row for row in rows}.values())


def failure_summary(project,report):
    lookup = _Index(project)
    units=recover_units(project,report,_index=lookup)
    failed=[u for u in units if u.get('status') not in TERMINAL]
    return {'units':units,'failed_tasks':len(failed),'retryable_tasks':sum(bool(u.get('retryable')) for u in failed),
            'affected_cues':len({c for u in failed for c in u.get('cue_ids',())}),
            'pending_proposals':sum(u.get('status')=='proposals_pending' and input_matches(project,u['input'],_index=lookup) for u in units)}


def effective_report(project,report, *, summary=None):
    """Reconcile current completion UI without editing historical diagnostics."""
    result=dict(report);summary=summary if summary is not None else failure_summary(project,report)
    project = evidence_view(project)
    from .speech_recovery_project import project_ranges, current_state
    from .speech_coverage import KEY, counts as speech_counts
    if KEY in project.generation_metadata:
        state = current_state(project)
        places = {}
        for row in project_ranges(project):
            places.setdefault(row['id'], []).append([row['timeline_start_ms']/1000, row['timeline_end_ms']/1000])
        # Places as the timeline shows them: a range run has its own clock, and
        # what the user already wrote is no longer missing.
        state['gaps'] = [dict(g, start=min(a for a, _b in places[g['id']]), end=max(b for _a, b in places[g['id']]),
                              remaining_ranges=places[g['id']])
                         for g in state.get('gaps', ()) if g['id'] in places]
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
    # Reconcile in memory. A manual fix need not leave a retry unit behind.
    from .recognition_outcome import translation_unfinished
    output = project.generation_metadata.get("subtitle_output") or {}
    mode = output.get("mode") if isinstance(output, dict) else output
    if mode == "original":
        result["_translation_unfinished"] = False
    elif "translation" in remaining:
        result["_translation_unfinished"] = True
    elif translation_unfinished(report):
        from ..subtitle_rules.subtitle_translation import (DONE, MANUAL, _source_cue_ids, container_target,
                                                           read_records, status_of)
        target = (output.get("translation_script") if isinstance(output, dict) else None) or container_target(project)
        records, eligible = read_records(project), _source_cue_ids(project)
        result["_translation_unfinished"] = not eligible or any(
            status_of(records.get(c.id), c.text, target=target) not in (DONE, MANUAL)
            for c in project.cues if c.id in eligible)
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
    cues = read_records_only(project)
    meta = read_fields(project, 'generation_metadata')
    stamp = (id(project), getattr(runtime, 'revision', 0), id(cues), len(cues),
             id(meta.get(KEY)), id(meta.get("translations")),
             id(read_value(project, 'studio_state', 'recognition_review_decisions')))
    if evidence.get('_current_review_stamp')==stamp:return
    original=evidence.setdefault('historical_payload',evidence['display_payload'])
    summary=failure_summary(project,original)
    display=effective_report(project,original,summary=summary)
    from .recognition_outcome import normalize_recognition_outcome
    evidence['display_payload']=display
    evidence['outcome']=normalize_recognition_outcome(display,delivery_witness=evidence.get('delivery_witness'))
    evidence['stage_recovery']=summary
    evidence['_current_review_stamp']=stamp


def save_unit_states(project,report,updates,*,path,stack=None):
    """Successful states become visible only after the current project saves."""
    from ..projects.unified_document import attached
    if attached(project):
        from ..projects.durable_proposal import save_progress
        return save_progress(project,report,updates,path,stack=stack)
    metadata=copy.deepcopy(project.generation_metadata)
    ledger=copy.deepcopy(metadata.get(KEY) or {'version':1,'units':{}})
    ledger.setdefault('units',{})
    for unit in updates:
        if unit.get('project_id')!=str(project.project_id):raise ValueError('重试工程已改变')
        if unit.get('input') and not input_matches(project,unit['input']):raise ValueError('重试范围已被编辑；结果未覆盖新修改')
        ledger['units'][unit['key']]=copy.deepcopy(unit)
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
