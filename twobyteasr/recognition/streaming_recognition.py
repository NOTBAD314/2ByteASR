"""Ready MOSI shards advance locally; only final collection waits for all.

The existing transcript, grouping, timing and translation implementations own
their rules. This coordinator owns bounded admission, stable IDs, immutable
versions, per-shard checkpoints and the final deterministic merge.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from collections import deque
from dataclasses import dataclass, replace, field
from pathlib import Path

from .run_context import ContextExecutor, local_runtime_context
from .alignment_backend import cache_identity
from .service import CancellationToken, CancelledError

VERSION = 'ready-native-shards-v8-recording-evidence'
STRIDE = 1_000_000


class _ShardCancellationToken(CancellationToken):
    """Per-shard token cancelled when either the task is cancelled or a slice is superseded."""

    def __init__(self, parent: CancellationToken | None = None) -> None:
        super().__init__()
        self._parent = parent

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set() or bool(self._parent and self._parent.is_cancelled)

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise CancelledError('分片已被新版本替代或任务已取消。')

    def wait(self, timeout: float) -> None:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            self.raise_if_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self._event.wait(min(0.1, remaining))


def grouping_rule_identity(legacy, context=None):
    from ..subtitle_rules.grouping_editor import PROMPT_VERSION, enabled as editor_enabled
    from ..subtitle_rules.grouping_quality import QUALITY_VERSION, CLOCK_RULE
    from ..glossary.source_review_policy import VERSION as review_policy
    rules = {'logic': getattr(legacy, 'GROUP_LOGIC_VERSION', None), 'quality': QUALITY_VERSION,
             'review_policy': review_policy, 'clock_rule': CLOCK_RULE}
    from .polish_input_windows import MAX_SECONDS, MAX_CHARACTERS
    rules['polish_input_limits'] = [MAX_SECONDS, MAX_CHARACTERS]
    from . import mai_boundaries
    if mai_boundaries.enabled(context, legacy):
        rules['mai_pauses'] = mai_boundaries.PAUSE_VERSION
    if editor_enabled(context):
        rules['grouping_editor'] = PROMPT_VERSION
    if getattr(legacy, 'FIRERED_ASR_BACKEND', None) == 'local':
        from .firered_checkpoints import VERSION
        rules['firered_evidence'] = VERSION
    return rules


def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,default=str).encode('utf-8')).hexdigest()


def eligible(context, legacy, seconds):
    """Native independent request identities are already protected boundaries.

    Full three-ASR arbitration and explicit language-recovery tasks keep their
    owning dependency graph until those recognizers expose per-shard receipts.
    """
    from ..providers.mosi_asr import MODEL
    from ..subtitle_rules.language_rules import EUROPEAN
    endpoint = context.asr_endpoint_snapshot or {}
    if seconds <= 25*60: return False, 'single_native_request'
    from .firered_api_review import requested
    if requested(getattr(context,'asr_settings_snapshot',None) or getattr(legacy,'RUNTIME_SETTINGS',None),getattr(legacy,'PRIMARY_ASR_BACKEND',''),getattr(legacy,'FIRERED_ASR_BACKEND','')):
        return False,'await_primary_and_vad_for_sparse_evidence'
    if endpoint.get('model') != MODEL or str(getattr(legacy,'PRIMARY_ASR_BACKEND','')) != 'api':
        return False, 'different_primary_path'
    if context.requested_language not in {'zh','ja','en','ko',*EUROPEAN}:
        return False, 'language_requires_global_resolution_or_arbitration'
    if context.recognition_purpose != 'final' or context.enable_term_search:
        return False, 'selected_global_analysis'
    if context.recognition_snapshot.get('language_recovery_policy'):
        return False, 'explicit_language_recovery'
    from .language_guard import settings_policy
    guard = settings_policy(context.asr_settings_snapshot, context.requested_language)
    # Ready shards can finish grouping before the task-wide guard runs.
    # This matters even without a configured backup: a primary retry may be
    # adopted with independent acoustic evidence. Keep MOSI request
    # concurrency, but finalize captions only from the guarded task draft.
    if guard['repair']:
        return False, 'language_guard_requires_task_wide_repair_budget'
    if str(getattr(legacy,'QWEN_ASR_BACKEND','off')) != 'off' and getattr(legacy,'USE_QWEN_ASR_REFERENCE',False):
        return False, 'independent_asr_review_not_shard_ready'
    timeline=str(getattr(legacy,'FIRERED_ASR_BACKEND',''))
    if timeline not in {'qwen_aligner','qwen_ultra_aligner','qwen_ultra_head','mlx_qwen_aligner','mfa_aligner','cohere_aligner','cohere_aligner_nano','off','local'}:
        return False, 'selected_timeline_requires_its_own_acoustic_evidence'
    if context.requested_language=='zh':
        import os
        if (timeline!='local' or context.speaker_source not in {'native','single'}
                or context.dialogue_coverage_mode!='all_dialogue' or context.expected_speakers
                or os.environ.get('FIRERED_LLM_ENDPOINT') or not getattr(legacy,'PARALLEL_GPU_ASR',False)):
            return False, 'chinese_global_selection_or_optional_review'
    elif timeline=='local':
        return False, 'local_firered_requires_chinese'
    return True, 'independent_native_requests_with_explicit_language'


def _slice_key(rows, read_only):
    clean = [{key: row.get(key) for key in ('start', 'end', 'text', 'speaker', 'source', 'tokens', 'cloud_gap')}
             for row in (rows or ())]
    return _digest((clean, read_only))


def recording_slices(rows, seconds=720):
    """Keep overlapping turns together. Context is read-only and never emitted."""
    rows = sorted(rows,key=lambda r:(r['start'],r['end']))
    groups = []
    stop = 0.
    for n,row in enumerate(rows):
        if not groups or row['start']>=stop and row['start']-rows[groups[-1][0]]['start']>=seconds:
            groups.append([])
        groups[-1].append(n)
        stop = max(stop,row['end'])
    def readonly(seq):
        return [dict(text=r['text'],speaker=r.get('speaker'),read_only=True) for r in seq]
    return [(rows[g[0]:g[-1]+1],dict(before=readonly(rows[max(0,g[0]-2):g[0]]),
                                     after=readonly(rows[g[-1]+1:g[-1]+3]))) for g in groups]


@dataclass
class ShardResult:
    index: int
    version: str
    primary: list
    segments: list
    cues: list
    translation: dict
    reviews: list
    error: BaseException | None = None
    polishing_summary: dict = field(default_factory=dict)
    grouping_pending: list = field(default_factory=list)


def aggregate_polishing(results):
    """One task summary, not whichever parallel shard happened to finish last."""
    totals={key:0 for key in ('success_batches','fallback_batches','success_cues','fallback_cues')}
    output={'count_scope':'all_shards_processing_records','success_ids':[],'fallback_ids':[],
            'failure_records':{},'failure_categories':{},'term_context':{'accepted_edits':0},'cached_complete_shards':0}
    failed=False
    for result in results:
        summary=result.polishing_summary
        failed=failed or any(r.get('category')=='校对回退' for r in result.reviews)
        if not summary:
            output['cached_complete_shards']+=1
            continue
        for key in totals:totals[key]+=int(summary.get(key) or 0)
        def identity(value):
            try:
                number=int(value)
                return number if number>=STRIDE else (result.index+1)*STRIDE+number
            except (ValueError,TypeError):return f'r{result.index+1:03}:{value}'
        for key in ('success_ids','fallback_ids'):
            output[key].extend(identity(value) for value in summary.get(key,[]))
        for key,value in (summary.get('failure_records') or {}).items():output['failure_records'][str(identity(key))]=value
        for key,value in (summary.get('failure_categories') or {}).items():output['failure_categories'][key]=output['failure_categories'].get(key,0)+int(value)
        if summary.get('scope'):
            output['scope']=summary['scope']
            output['not_sent_cues']=output.get('not_sent_cues',0)+int(summary.get('not_sent_cues') or 0)
        output['term_context']['accepted_edits']+=int((summary.get('term_context') or {}).get('accepted_edits') or 0)
    output.update(totals)
    output['status']='partial' if failed or totals['fallback_batches'] or totals['fallback_cues'] else 'completed'
    return output


class LongMediaPipeline:
    def __init__(self, *, context, legacy, pipeline, media_path, cache_context, audio,
                 seconds, fps, paths, text_plan, recording_mode: bool = False):
        from ..system.task_resources import task_budget
        self.context, self.legacy, self.pipeline = context, legacy, pipeline
        self.media_path, self.cache_context, self.audio = media_path, cache_context, audio
        self.seconds, self.fps, self.paths, self.text_plan = seconds, fps, paths, text_plan
        self.recording_mode = bool(recording_mode)
        self.budget = context.execution_budget or task_budget()
        self.last_budget_at=0.
        if self.recording_mode:
            ai_budget = int(getattr(self.budget, 'ai_requests', self.budget.shard_workers * 2)
                            or (self.budget.shard_workers * 2))
            self._pool_workers = min(8, max(self.budget.shard_workers, ai_budget // 2))
        else:
            self._pool_workers = self.budget.shard_workers
        self.active_shard_limit = self._pool_workers
        context.execution_budget = self.budget
        self.pool = ContextExecutor(max_workers=self._pool_workers, thread_name_prefix='ready-shard')
        self.lock = threading.RLock()
        self.vad_ready = threading.Event()
        self.speech_regions = []
        self.piece_vad=False;self.vad_by_index={};self.vad_events={};self.vad_execution_by_index={};self.vad_execution={}
        self.inputs, self.futures, self.coarse, self.results = {}, {}, {}, {}
        self.settled_names = set()          # one spelling per name over all pieces (one_spelling.py)
        self._shard_tokens = {}
        self.total = 0
        self.extra_nodes = set()
        self.waiting = deque()
        self.closed = False
        self.phase_stats = {}
        self.completed_nodes = set()
        self.timeline_condition=threading.Condition()
        self.timeline_jobs=[]
        self.timeline_rows={}
        self.timeline_done=False
        self.timeline_final=None
        self.root = Path(cache_context['cache_dir'])/'ready-shards'
        self.root.mkdir(parents=True, exist_ok=True)

    def native_recording_ready(self,payload):
        """Admit only sealed slices from contiguous, received primary requests."""
        if self.closed:
            return
        requested_lang = self.context.requested_language
        if requested_lang not in {'zh', 'zh-CN', 'zh-Hans', 'auto'}:
            return  # wait for the task language decision
        index,total=int(payload['request_index']),int(payload['request_total'])
        if not 0<=index<total:
            raise ValueError('在线主稿分片编号无效')
        normalized=[dict(row,start=float(row['start']),end=float(row['end']),
                         speaker=str(row.get('speaker') or 'S00'),text=str(row.get('text') or ''))
                    for row in payload['rows']]
        with self.lock:
            parts=self.__dict__.setdefault('_native_parts',{})
            parts[index]=normalized
            prefix=[]
            contiguous_chunks=0
            for k in range(total):
                if k not in parts:break
                contiguous_chunks+=1
                prefix.extend(parts[k])
            if requested_lang=='auto' and not getattr(self,'recording_language',None):
                total_chars=sum(len(r['text'].strip()) for r in prefix)
                if contiguous_chunks<2 or (len(prefix)<20 and total_chars<400):
                    return
                from ..subtitle_rules.language_rules import ZH, resolve_task_language
                detected, basis = resolve_task_language('auto', [r['text'] for r in prefix])
                if detected != ZH or basis.get('uncertain'):
                    return
                self.recording_language=ZH
            sealed=recording_slices(prefix)
            for i,(body,context) in enumerate(sealed[:-1]):
                if i in self.inputs or len(context['after'])<2:continue
                self.recording_language='zh'
                self.accept(dict(request_index=i,request_total=len(sealed),rows=body,read_only=context))

    def submit_recording(self, rows):
        slices = recording_slices(rows)
        if self.total>len(slices) or any(i>=len(slices) or spec.get('slice_key')!=_slice_key(*slices[i])
                                          for i,spec in self.inputs.items()):
            self.recording_identity=None
            return  # the final acceptance path rebuilds against authoritative rows
        self.recording_identity = _digest(slices)
        for index,(body,context) in enumerate(slices):
            self.accept(dict(request_index=index,request_total=len(slices),rows=body,read_only=context))

    def reconcile_recording(self, rows):
        """Update only slices whose rows/context actually changed; keep unaffected shards running."""
        slices = recording_slices(rows)
        target_total = len(slices)
        with self.lock:
            if self.closed:
                return
            if self.total > target_total:
                for stale in [k for k in self.inputs if k >= target_total]:
                    self.inputs.pop(stale, None)
                    token_entry = self._shard_tokens.pop(stale, None)
                    if token_entry is not None:
                        token_entry[1].cancel()
                    self.futures.pop(stale, None)
                    self.results.pop(stale, None)
                    self.coarse.pop(stale, None)
                self.waiting = deque(item for item in self.waiting if item[0] < target_total)
                self.completed_nodes = {node for node in self.completed_nodes if node[0] < target_total}
                self.extra_nodes = {idx for idx in self.extra_nodes if idx < target_total}
                self.total = target_total
            for index, (body, context) in enumerate(slices):
                new_key = _slice_key(body, context)
                existing = self.inputs.get(index)
                if existing is not None and existing.get('slice_key') == new_key:
                    self.total = max(self.total, target_total)
                    continue
                next_rev = int(existing['revision']) + 1 if existing is not None else 0
                self.accept(dict(request_index=index, request_total=target_total,
                                 rows=body, read_only=context, input_revision=next_rev))
            self.total = target_total
            self.recording_identity = _digest(slices)
            self._dispatch()

    def set_sparse_plan(self,plan):
        with self.timeline_condition:
            self.sparse_windows = plan.windows if plan.mode=='gap_only' else None
            self.timeline_condition.notify_all()
        if getattr(self,"recording_mode",False):self._dispatch()

    def set_timeline_plan(self,jobs):
        with self.timeline_condition:
            self.timeline_jobs=list(jobs)
            self.timeline_condition.notify_all()
        if getattr(self,"recording_mode",False):self._dispatch()

    def add_timeline_rows(self,rows):
        with self.timeline_condition:
            for row in rows:self.timeline_rows[int(row['segment_id'])]=row
            self.timeline_condition.notify_all()
        if getattr(self,"recording_mode",False):self._dispatch()

    def finish_timeline(self,result):
        with self.timeline_condition:
            self.timeline_final=result
            self.timeline_done=True
            self.timeline_condition.notify_all()
        if getattr(self,"recording_mode",False):self._dispatch()

    def sparse_jobs_for(self,bounds):
        left,right=bounds
        jobs=self.timeline_jobs
        if not jobs or not all('piece_map' in j for j in jobs):
            return None
        owned=[j for j in jobs if any(b>=left-2 and a<=right+2 for piece in j['piece_map']
                                       for a,b in piece['targets'])]
        return owned if all(int(j['segment_id']) in self.timeline_rows for j in owned) else None

    def timeline_for(self,bounds):
        from .asr_schema import normalize_firered_worker_result, flatten_segment_tokens
        began=time.perf_counter()
        with self.timeline_condition:
            while True:
                self._check()
                sparse = getattr(self,'sparse_windows',None)
                if sparse is not None and not any(b >= bounds[0]-2 and a <= bounds[1]+2 for a,b in sparse):
                    tokens = []
                    break
                if self.timeline_done:
                    if not self.timeline_final:raise RuntimeError('FireRed 工作进程未交付有效结果；其它分片保留。')
                    tokens=flatten_segment_tokens(self.timeline_final)
                    break
                if sparse is not None:
                    jobs=self.sparse_jobs_for(bounds)
                    if jobs is not None:
                        from .firered_api_review import sparse_result
                        rows=[self.timeline_rows[int(j['segment_id'])] for j in jobs]
                        tokens=flatten_segment_tokens(sparse_result({'results':rows},jobs))
                        break
                    self.timeline_condition.wait(.1)
                    continue
                prefix=[]
                for job in self.timeline_jobs:
                    row=self.timeline_rows.get(int(job['segment_id']))
                    if row is None:break
                    prefix.append(row)
                # Normalize against the full plan: even the last ready window
                # keeps its overlap ownership with the following window.
                covered=(float(self.timeline_jobs[len(prefix)-1]['offset']) if prefix else 0.)
                if sparse is None and prefix and covered >= bounds[1]+2.:
                    tokens=flatten_segment_tokens(normalize_firered_worker_result({'results':prefix},self.timeline_jobs))
                    break
                self.timeline_condition.wait(.1)
        self.legacy.record_run_event('acoustic_dependency_wait', waited_seconds=time.perf_counter()-began,
                                     start=bounds[0],end=bounds[1])
        return [row for row in tokens if float(row['end'])>=bounds[0]-2. and float(row['start'])<=bounds[1]+2.]

    def set_vad(self, regions):
        from .firered_api_review import trusted_vad
        self.full_vad_trusted=trusted_vad(regions,self.seconds)
        self.vad_execution=dict(getattr(regions,'execution',{}))
        self.speech_regions = list(regions or [])
        self.vad_ready.set()
        if getattr(self,"recording_mode",False):self._dispatch()

    def set_piece_vad(self,index,regions,*,execution=None):
        with self.lock:
            self.vad_execution_by_index[index]=dict(execution or {})
            self.vad_by_index[index]=list(regions)
            self.speech_regions=[row for values in self.vad_by_index.values() for row in values]
            self.vad_events.setdefault(index,threading.Event()).set()

    def _check(self):
        from .asr import _raise_if_queue_cancelled
        from .run_context import context_is_current, get_runtime_context
        _raise_if_queue_cancelled()
        token = getattr(get_runtime_context(), 'cancellation_token', None)
        if token is not None:
            token.raise_if_cancelled()
        if self.closed or not context_is_current(self.context):
            raise CancelledError('分片流水线所属的任务已结束。')

    def accept(self, payload):
        """This callback never waits for another cloud request or downstream work."""
        index, total = int(payload['request_index']), int(payload['request_total'])
        if not 0 <= index < total:raise ValueError('分片身份超出清单。')
        revision=int(payload.get('input_revision',0))
        rows = copy.deepcopy(payload.get('rows') or [])
        switches = self.context.asr_settings_snapshot.get('switches')
        if isinstance(switches, dict):
            switches = dict(switches)
            switches.pop('background_lyrics', None)  # classified after all shards are merged
            if switches.get('grouping_ai_editor') is False:
                switches.pop('grouping_ai_editor')
        from .language_guard import settings_policy
        version = _digest(dict(version=VERSION, read_only=payload.get('read_only'), recording=(_digest(rows),getattr(self,"recording_language",None)) if getattr(self,'recording_mode',False) else None,
            media=self.cache_context['identity'], index=index,
            rows=[{key:row.get(key) for key in ('start','end','text','speaker','source','tokens','cloud_gap')}
                  for row in rows], language=self.context.requested_language,
            timeline=str(getattr(self.legacy,'FIRERED_ASR_BACKEND','')),
            fps=self.fps,speaker_source=self.context.speaker_source,
            grouping_prompts=self.context.asr_settings_snapshot.get('grouping_prompts'),
            switches=switches,
            timing_policy=getattr(self.legacy,'TIMING_LOGIC_VERSION',None),
            alignment_identity=cache_identity(self.context.asr_settings_snapshot),
            language_guard=settings_policy(self.context.asr_settings_snapshot, self.context.requested_language),
            vad_mode='owned-shard-v1' if self.piece_vad else 'full-stage-v1',
            game_name=self.context.game_name,
            glossary=getattr(self.context.glossary_snapshot,'digest',None),
            providers={key:value.fingerprint for key,value in self.context.provider_snapshots.items()},
            output=self.context.subtitle_output,target=self.context.translation_script,
            translation_terminology=self.context.translation_terminology,
            grouping=bool(self.text_plan.group),polish=bool(self.text_plan.polish)))
        with self.lock:
            if self.closed:
                return
            self.total = max(total,self.total)
            if self.inputs.get(index,{}).get('version') == version:
                return
            previous=self.inputs.get(index)
            if previous and revision<=previous['revision']:
                self.legacy.record_run_event('ready_shard_late_input_rejected',request_index=index,
                    input_revision=revision,current_revision=previous['revision'])
                return
            if previous:
                self.completed_nodes={node for node in self.completed_nodes if node[0]!=index}
                token_entry=self._shard_tokens.pop(index, None)
                if token_entry is not None:
                    token_entry[1].cancel()
                self.waiting=deque(item for item in self.waiting if item[0]!=index)
            from ..storage.atomic_files import write_text_atomic
            incoming=self.root/f'r{index+1:03}-{version}-input.json'
            write_text_atomic(incoming,json.dumps(rows,ensure_ascii=False))
            spec = self.inputs[index] = dict(version=version,path=str(incoming),revision=revision,read_only=payload.get('read_only'))
            if getattr(self,'recording_mode',False) and rows:
                spec.update(slice_key=_slice_key(rows,payload.get('read_only')),
                            bounds=(max(0.,min(r['start'] for r in rows)-.3),min(self.seconds,max(r['end'] for r in rows)+.3)),
                            primary_rows=rows)
            if any(row.get('cloud_gap') for row in rows):self.extra_nodes.add(index)
            event = self.coarse[index] = threading.Event()
            self.waiting.append((index,version,str(incoming),event))
            self._dispatch()
        self.legacy.record_run_event('ready_shard_queued',shard_id=f'r{index+1:03}', input_version=version,
                                    request_index=index,request_total=total)

    def _recording_ready(self,index):
        """Do not occupy a text worker while a different slice already has its audio evidence."""
        if not getattr(self,'recording_mode',False):
            return True
        if not self.vad_ready.is_set():
            return False
        spec=self.inputs[index]
        left,right=spec['bounds']
        if 'gap_free' not in spec:
            from .firered_api_review import plan_review
            from .vad import VadRegions
            nearby=[r for r in self.speech_regions if r['end']>=left-3 and r['start']<=right+3]
            plan=plan_review(self.context.asr_settings_snapshot or getattr(self.legacy,'RUNTIME_SETTINGS',{}),'api',self.legacy.FIRERED_ASR_BACKEND,
                             spec.pop('primary_rows'),VadRegions(nearby,execution=self.vad_execution),self.seconds)
            spec['gap_free']=getattr(self,'full_vad_trusted',False) and plan.mode=='gap_only' and not any(b>=left-2 and a<=right+2 for a,b in plan.windows)
        if spec['gap_free'] or self.timeline_done:
            return True
        sparse=getattr(self,'sparse_windows',None)
        if sparse is not None:
            return not any(b>=left-2 and a<=right+2 for a,b in sparse)
        for job in self.timeline_jobs:
            if int(job['segment_id']) not in self.timeline_rows:
                break
            if float(job.get('offset',0))>=right+2:
                return True
        return False

    def _dispatch(self,unused=None):
        with self.lock:
            if self.closed:return
            if time.monotonic()-self.last_budget_at>=2.:
                from ..system.task_resources import live_budget
                current=live_budget()
                if getattr(self, 'recording_mode', False) and not (current.memory or {}).get('foreground'):
                    target_limit = max(current.shard_workers, min(8, current.ai_requests // 2))
                else:
                    target_limit = current.shard_workers
                self.active_shard_limit=min(self._pool_workers, target_limit)
                self.last_budget_at=time.monotonic()
            active=sum(not future.done() for future in self.futures.values())
            while self.waiting and active < self.active_shard_limit:
                candidate=next(
                    (
                        item for item in self.waiting
                        if (item[0] not in self.futures or self.futures[item[0]].done())
                        and self._recording_ready(item[0])
                    ),
                    None,
                )
                if candidate is None:break
                self.waiting.remove(candidate)
                index,version,path,event=candidate
                if self.inputs[index]['version']!=version:continue
                future=self.pool.submit(self._run,index,version,path,event)
                self.futures[index]=future
                future.add_done_callback(self._dispatch)
                active+=1

    def _context(self,index,version=None):
        token = _ShardCancellationToken(self.context.cancellation_token)
        with self.lock:
            current = self.inputs.get(index)
            expected_version = current['version'] if current is not None else version
            if version is not None and (current is None or current['version'] != version):
                token.cancel()
            else:
                self._shard_tokens[index] = (expected_version, token)
        child = replace(self.context, shard_id=f'r{index+1:03}', root_context=self.context,
            shard_input_version=expected_version or '',
            cancellation_token=token,
            task_language=self.context.task_language or self.context.requested_language,
            language_evidence=copy.deepcopy(self.context.language_evidence),
            language_decision=copy.deepcopy(self.context.language_decision),
            review_items=[], speaker_recovery={}, polishing_summary={}, transcript_acceptance={},
            japanese_phrases=None, segment_alignment_evidence=None, primary_ready_callback=None,
            long_pipeline=None, translation_ready=None)
        # dataclasses.replace runs __post_init__; restore the already bound task
        # decision as an independent snapshot after that initialisation.
        if getattr(self,"recording_language",None):
            child.task_language=self.recording_language
        child.language_decision=copy.deepcopy(self.context.language_decision)
        return child

    def _step(self,index,phase,label,runner):
        from .pipeline_activity import work
        self._check()
        started=time.perf_counter()
        succeeded=False
        try:
            with work(self.legacy,phase,f'第 {index+1}/{self.total} 片 · {label}'):
                result=runner()
                succeeded=True
                return result
        finally:
            with self.lock:
                stats=self.phase_stats.setdefault(phase,dict(started=started,finished=started,execution_seconds=0.,nodes=0))
                stats['started']=min(stats['started'],started);stats['finished']=max(stats['finished'],time.perf_counter())
                stats['execution_seconds']+=time.perf_counter()-started;stats['nodes']+=1
                if succeeded:self.completed_nodes.add((index,phase))
                completed=len(self.completed_nodes)
            self.legacy.record_run_event('long_pipeline_progress',completed=completed,total=max(1,self.total)*6+len(self.extra_nodes),
                shards=self.total,phase=phase,request_index=index)

    def _load(self,path,version):
        try:
            saved=json.loads(path.read_text(encoding='utf-8'))
            if saved.get('version') != version or saved.get('checksum') != _digest(saved.get('data')):
                return None
            data=saved['data']
            if data.get('incomplete_roles'):return None
            if data.get('grouping_rules') != grouping_rule_identity(self.legacy, self.context):
                return None
            from .vad import ALGORITHM
            execution=data.get('vad_execution') or {}
            if (execution.get('algorithm_version') != ALGORITHM or not execution.get('actual_backend')
                    or execution.get('degraded')):return None
            current=self.vad_execution_by_index.get(data.get('index'),self.vad_execution)
            if current and any(execution.get(key) != current.get(key)
                    for key in ('requested_backend','actual_backend','algorithm_version')):return None
            from .caption_arbitration import placeholder_transcript
            if any(placeholder_transcript(row.get('text')) for row in data['segments']):return None
            cues=self.legacy.deserialize_cues(data['cues'])
            for cue,row in zip(cues,data['cues']):
                if row.get('forced_alignment'):cue.forced_alignment=row['forced_alignment']
                if row.get('grouping_origin'):cue.grouping_origin=row['grouping_origin']
                if row.get('grouping_boundary_receipt'):cue.grouping_boundary_receipt=row['grouping_boundary_receipt']
            result=ShardResult(data['index'],version,data['primary'],self.legacy.deserialize_segments(data['segments']),
                               cues,data['translation'],data['reviews'])
            result.polishing_summary=data.get('polishing_summary') or {}
            return result
        except (OSError,ValueError,KeyError,TypeError):
            return None

    def _save(self,path,result):
        from ..storage.atomic_files import write_text_atomic
        cues=self.legacy.serialize_cues(result.cues)
        for row,cue in zip(cues,result.cues):
            if getattr(cue,'forced_alignment',None):row['forced_alignment']=cue.forced_alignment
            if getattr(cue,'grouping_origin',None):row['grouping_origin']=cue.grouping_origin
            if getattr(cue,'grouping_boundary_receipt',None):row['grouping_boundary_receipt']=cue.grouping_boundary_receipt
        execution=self.vad_execution_by_index.get(result.index,self.vad_execution)
        if execution.get('degraded'):
            self.legacy.record_run_event('ready_shard_cache_skipped',reason='degraded_vad',index=result.index,execution=execution)
            return
        data=dict(vad_execution=execution,index=result.index,primary=result.primary,segments=self.legacy.serialize_segments(result.segments),
                  cues=cues,translation=result.translation,reviews=result.reviews,
                  grouping_rules=grouping_rule_identity(self.legacy, self.context),
                  incomplete_roles=bool(getattr(result,'incomplete_roles',False)),polishing_summary=result.polishing_summary)
        write_text_atomic(path,json.dumps(dict(version=result.version,checksum=_digest(data),data=data),ensure_ascii=False))

    def _run(self,index,version,incoming,coarse_ready):
        local=self._context(index, version)
        result=ShardResult(index,version,[],[],[],{},[])
        with local_runtime_context(local):
            try:
                raw=json.loads(Path(incoming).read_text(encoding='utf-8'))
                result.primary=raw
                with self.legacy.capture_review_items() as reviews:
                    path=self.root/f'r{index+1:03}-{version}.json'
                    with self.lock:
                        ready=self.vad_events.setdefault(index,threading.Event()) if self.piece_vad else self.vad_ready
                    while not ready.wait(.1):self._check()
                    self._check()
                    fresh=any((local.force_refresh_api_cache,local.force_refresh_polish_cache,local.force_refresh_group_cache))
                    execution=self.vad_execution_by_index.get(index,self.vad_execution)
                    if raw and getattr(self,'recording_mode',False):
                        bounds = (max(0.,min(r['start'] for r in raw)-.3),
                                  min(self.seconds,max(r['end'] for r in raw)+.3))
                        local.recording_tokens = [] if self.inputs[index].get('gap_free') else self.timeline_for(bounds)
                        dep = _digest([local.recording_tokens, [v for v in self.speech_regions
                                      if v['end']>=bounds[0]-2 and v['start']<=bounds[1]+2]])
                        path = self.root / f'r{index+1:03}-{version}-{dep}.json'
                    cached=None if fresh or execution.get('degraded') else self._load(path,version)
                    if cached is not None:
                        result=cached
                        with self.lock:
                            if self.inputs[index]['version']!=version:raise ValueError('分片版本已被替换。')
                            self.results[index]=result
                        coarse_ready.set()
                        self.legacy.record_run_event('ready_shard_cache_hit',shard_id=local.shard_id,
                                                     input_version=version,cues=len(result.cues))
                        if str(getattr(self.legacy,'FIRERED_ASR_BACKEND','off'))!='off':
                            self.legacy.record_run_event('MODEL_RESULT_AVAILABLE',
                                model_id=str(self.legacy.FIRERED_ASR_BACKEND),role='timeline_alignment',
                                backend=str(self.legacy.FIRERED_ASR_BACKEND),segment_count=len(result.cues),
                                execution='validated_shard_checkpoint')
                        return result
                    primary=self._prepare_primary(index,raw,local)
                    result.primary=primary
                    with self.lock:
                        if self.inputs[index]['version'] != version:raise ValueError('分片版本已被替换。')
                        self.results[index]=result
                    coarse_ready.set()
                    if raw:
                        result=self._process(index,version,primary,local)
                    else:
                        self.legacy.record_run_event('ready_shard_silent', shard_id=local.shard_id,
                                                     input_version=version, source_rows=0)
                result.reviews=list(reviews)
                result.polishing_summary=copy.deepcopy(local.polishing_summary)
                result.grouping_pending=copy.deepcopy(local.grouping_pending)
                retry_categories={'校对回退','断句回退','断句待重试','字幕待确认','翻译未全部完成','翻译未完成','字级对齐失败','缺少对齐模型'}
                records=(result.translation.get('translation_records') or {}).get('records') or {}
                result.incomplete_roles=(any(row.get('category') in retry_categories for row in result.reviews)
                    or any(row.get('status') in {'failed','untranslated','needs_update'} for row in records.values()))
                self._check()
                with self.lock:
                    if self.inputs[index]['version'] != version:
                        from .service import CancelledError
                        raise CancelledError('旧分片版本迟到，不写入新输入。')
                    self.results[index]=result
                    self._save(path,result)
                self.legacy.record_run_event('ready_shard_completed',shard_id=local.shard_id,input_version=version,
                    cues=len(result.cues),source_rows=len(result.primary))
                return result
            except BaseException as exc:
                result.error=exc
                with self.lock:
                    if self.inputs[index]['version']==version:self.results[index]=result
                self.legacy.record_run_event('ready_shard_failed',shard_id=local.shard_id,input_version=version,
                                            error_type=type(exc).__name__,reason=str(exc)[:300])
                return result
            finally:
                coarse_ready.set()

    def _prepare_primary(self,index,rows,context):
        gaps=[]
        for row in rows:
            if not row.get('cloud_gap'):continue
            gap=dict(row['cloud_gap'])
            for key in ('start','end'):
                if key not in gap:gap[key]=row.get(key)
            if gap.get('start') is None or gap.get('end') is None:
                raise ValueError('被拦分片缺少归属区间，保留回执且不重新上传。')
            gaps.append(gap)
        if not gaps:return rows
        from .cloud_gap_fill import fill_cloud_gaps
        from ..system.task_resources import LOCAL_ALIGNMENT_GATE
        payload=dict(segments=[],references=[],cloud_gaps=gaps)
        delegate=self.legacy
        class LocalStageLegacy:
            def __getattr__(self,name):return getattr(delegate,name)
            def run_timed_stage(self,index,total,label,resource,runner):return runner()
        local_legacy=LocalStageLegacy()
        # A blocked request can be filled while unrelated requests stay remote.
        cache=dict(self.cache_context,cache_dir=str(self.root/f'r{index+1:03}-primary'))
        Path(cache['cache_dir']).mkdir(parents=True,exist_ok=True)
        with LOCAL_ALIGNMENT_GATE.lease(self._check):
            # A different heavy acoustic model gets the device as a whole;
            # retire the idle Qwen instance rather than materializing copies.
            with self.context.media_identity_lock:
                sessions=list(self.context.aligner_sessions.values())
                self.context.aligner_sessions.clear()
            for session in sessions:session.close()
            self._step(index,'local-gap-fill','本地补识别',lambda:fill_cloud_gaps(local_legacy,payload,
                media_path=self.media_path,shared_audio=self.audio,speech_regions=self.speech_regions,
                audio_seconds=self.seconds,cache_context=cache,requested_language=context.requested_language,
                stage_total=11,moss_runner=lambda audio:self.pipeline.transcribe_moss_global(
                    self.media_path,audio,local_legacy,cache)))
        for row in payload['references']:
            row['speaker']=f'G{index+1:03}_'+str(row.get('speaker') or 'S00')
        return payload['references']

    def _dynamic_shard_batch_workers(self):
        if not getattr(self, 'recording_mode', False):
            return None
        with self.lock:
            live_shards = sum(1 for future in self.futures.values() if not future.done())
            active_shards = live_shards if live_shards > 0 else (self.total or 1)
            active_shards = max(1, min(self.total or 1, self.active_shard_limit, active_shards))
        ai_budget = int(getattr(self.budget, 'ai_requests', 16) or 16)
        return max(2, min(8, (ai_budget + active_shards - 1) // active_shards + 1))

    def _process(self,index,version,primary,context):
        from .asr import transcribe_qwen_aligner_reference
        from .language_diagnostics import audit_primary_language
        from .language_guard import audit_cues, protect_fusion, settings_policy, snapshot_text, validate_edits
        from .transcript_acceptance import gate_primary
        from .cue_forced_alignment import align_final_cues
        from .pipeline_runtime import finalize_cues, finalize_english_cues, normalize_delivered_cue_text
        from .translation_overlap import start as start_translation
        from ..subtitle_rules.language_rules import qwen_language_name
        from ..system.task_resources import LOCAL_ALIGNMENT_GATE
        cache=dict(self.cache_context,cache_dir=str(self.root/f'r{index+1:03}-stages'))
        Path(cache['cache_dir']).mkdir(parents=True,exist_ok=True)
        evidence=Path(cache['cache_dir'])/'timing-evidence'
        audit=audit_primary_language(primary,context,self.legacy)
        accepted=gate_primary(dict(segments=primary,references=primary),self.audio,context,self.legacy,cache,audit)
        primary=accepted['references']
        if not primary:
            raise ValueError('此分片原文未通过语言接受检查；保留原始响应和待核对范围。')
        receipts=[row.get('asr_language_receipt') for row in primary if row.get('asr_language_receipt')]
        if receipts and not getattr(self,'recording_mode',False):
            context.shard_bounds=(float(receipts[0]['start']),float(receipts[0]['end']))
        elif primary:
            context.shard_bounds=(max(0.,min(row['start'] for row in primary)-.3),
                                  min(self.seconds,max(row['end'] for row in primary)+.3))
        shard_end=context.shard_bounds[1] if context.shard_bounds else self.seconds
        language=qwen_language_name(context.task_language)
        timeline=str(getattr(self.legacy,'FIRERED_ASR_BACKEND',''))
        def align_initial():
            if timeline=='off':return []
            if timeline=='local':
                if hasattr(context,'recording_tokens'):return context.recording_tokens
                return self.timeline_for(context.shard_bounds)
            return transcribe_qwen_aligner_reference(self.audio,primary,language=language,
                raise_errors=True,evidence_dir=evidence)
        tokens=self._step(index,'initial-alignment','初始字级对齐',align_initial)
        if timeline!='off':
            self.legacy.record_run_event('MODEL_RESULT_AVAILABLE',model_id=timeline,backend=timeline,
                role='timeline_alignment',segment_count=len(tokens),execution='validated_alignment_receipt')
        source = 'paraformer' if getattr(self.legacy,'PRIMARY_ASR_BACKEND','') == 'paraformer' else 'api'
        segments=self.pipeline.build_alternate_primary_segments(primary,tokens,self.legacy,source)
        guard = settings_policy(context.asr_settings_snapshot, context.requested_language)
        if context.task_language=='zh':
            before_fusion = [copy.copy(row) for row in segments] if guard['strict'] else segments
            segments=self.pipeline.apply_alternate_dialogue_coverage(segments,primary,tokens,
                self.speech_regions,self.seconds,self.legacy,source,runtime_context=context)
            segments=self.pipeline.reconcile_firered_moss_qwen(segments,self.legacy,timeline_tokens=tokens)
            segments=protect_fusion(before_fusion, segments, guard, self.legacy.record_run_event)
            from .time_window_index import TimeWindowIndex
            from .word_ownership import acoustic_observations
            observations = TimeWindowIndex(tokens)
            for segment in segments:
                segment.caption_arbitration = dict(segment.caption_arbitration or {})
                segment.caption_arbitration['acoustic_words'] = acoustic_observations(
                    segment, observations.candidates(segment.start, segment.end), 'firered')
        from ..subtitle_rules.cue_cleanup import prepare_effective_sources
        segments=prepare_effective_sources(segments,speech_regions=self.speech_regions)
        if len(segments)>=STRIDE:raise ValueError('分片字幕数量超过稳定ID范围。')
        for segment in segments:
            segment.segment_id=(index+1)*STRIDE+segment.segment_id
            segment.final_text=segment.text;segment.final_start=segment.start;segment.final_end=segment.end
            segment.final_text_owner='Paraformer' if source=='paraformer' else 'API'
            window=(segment.caption_arbitration or {}).get('forced_alignment_window') or {}
            if segment.final_timing_owner == 'MOSS':
                segment.final_timing_owner = ('FireRed' if timeline == 'local' and segment.firered_end > segment.firered_start
                                              else 'Qwen3-ForcedAligner' if window else 'API coarse sentence bounds')
            if timeline=='local' and segment.firered_text:segment.final_text_owner='API+FireRed'
        # VAD/token dependencies are local and immutable; no other chunk's
        # mutation can invalidate all batches of this shard.
        left=min(row['start'] for row in primary)-2.;right=max(row['end'] for row in primary)+2.
        speech=[row for row in self.speech_regions if float(row['end'])>=left and float(row['start'])<=right]
        from ..glossary.multilingual_terms import apply_source_terms
        from ..glossary.source_review_policy import preserve_source_for_delivery
        if self.inputs[index].get('read_only'):
            context.shard_read_only_context = self.inputs[index]['read_only']
        def _supports_kwarg(fn, name):
            try:
                import inspect
                sig = inspect.signature(fn)
                return name in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (TypeError, ValueError):
                return False

        from ..glossary.terminology import runtime_snapshot
        from ..subtitle_rules.one_spelling import unify_segments
        with self.lock:
            heard=[str(row.get('text') or '') for number,other in self.results.items() if number!=index
                   for row in other.primary]
            segments=unify_segments(segments,runtime_snapshot(self.legacy),language=context.task_language,
                record=self.legacy.record_run_event,heard=heard,settled=self.settled_names)
        source_segments = segments
        segments = copy.deepcopy(segments)
        segments=apply_source_terms(segments,self.legacy)
        validate_edits(snapshot_text(source_segments, guard), segments, guard, 'source_glossary', self.legacy.record_run_event)
        if self.text_plan.polish:
            before_polish = snapshot_text(segments, guard)
            polish_workers = self._dynamic_shard_batch_workers()
            polish_kwargs = ({'max_workers': polish_workers}
                             if polish_workers is not None and _supports_kwarg(self.legacy.polish_subtitles, 'max_workers')
                             else {})
            segments=self._step(index,'polished','校对',lambda:self.legacy.polish_subtitles(segments,
                Path(self.media_path).stem,cache,**polish_kwargs))
            validate_edits(before_polish, segments, guard, 'ai_proofread', self.legacy.record_run_event)
        else:
            self._step(index,'polished','保留原文',lambda:None)
        if context.task_language=='zh':
            segments=self.legacy.apply_editorial_segment_rules(segments)
        segments=apply_source_terms(segments,self.legacy)
        segments=preserve_source_for_delivery(source_segments,segments,record=self.legacy.record_run_event,
                                              summary=context.polishing_summary)
        if getattr(self,'recording_mode',False) and context.task_language=='zh' and self.text_plan.group:
            from ..subtitle_rules.pause_marks import mark_pause_spaces
            if context.provider_snapshot is not None:
                segments = mark_pause_spaces(segments,context.provider_snapshot,record=self.legacy.record_run_event,
                    cancel_check=lambda: bool(getattr(context.cancellation_token,'is_cancelled',False)))
        if context.task_language=='ja':
            # 2026-11-25 (Ninja Spy): shards never tagged their texts, so every
            # character gap was offered as a bunsetsu boundary. Same engine as
            # the normal pipeline, installed on this shard's own context.
            from ..subtitle_rules import japanese_morphology
            japanese_morphology.prepare_task_document([segment.text for segment in segments],
                self.legacy.record_run_event,scope=context.shard_id or f'r{index+1:03}')
        group_workers = self._dynamic_shard_batch_workers()
        group_kwargs = ({'max_workers': group_workers}
                        if group_workers is not None and _supports_kwarg(self.legacy.group_subtitles, 'max_workers')
                        else {})
        from . import last_good_result
        # Once more: 五十三 and 五十四 became 53 and 54 since the rows were prepared.
        segments=prepare_effective_sources(segments,speech_regions=self.speech_regions)
        cues=self._step(index,'grouped','断句',lambda:last_good_result.grouped(
            lambda:self.legacy.group_subtitles(segments,
                firered_tokens=tokens,speech_regions=speech,protect_all_source_boundaries=False,
                cache_context=cache,use_ai=self.text_plan.group,provider_snapshot=context.provider_snapshot,
                **group_kwargs),segments,self.legacy,context,self.text_plan.group,tokens))
        from . import mai_boundaries
        if context.task_language == 'zh' and mai_boundaries.enabled(context, self.legacy):
            last_good_result.optional(lambda: mai_boundaries.repair_pauses(cues, segments, self.audio, self.legacy),
                                      cues, self.legacy, step='mai_pauses')
        last_good_result.optional(lambda: audit_cues(
            cues, segments, guard, 'ai_grouping' if self.text_plan.group else 'local_grouping',
            self.legacy.record_run_event), cues, self.legacy, step='speaker_audit')
        if context.task_language in {'zh','ja'}:
            finalize=lambda:finalize_cues(list(cues),segments,tokens,speech,shard_end,self.fps,self.legacy)
        else:
            finalize=lambda:finalize_english_cues(list(cues),segments,speech,shard_end,self.fps,self.legacy)
        grouped_cues=cues
        cues=self._step(index,'text-stable','整理最终原文',lambda:last_good_result.finalized(
            finalize,grouped_cues,segments,self.legacy,audio_seconds=shard_end,fps=self.fps))
        for number,cue in enumerate(cues,1):cue.cue_id=(index+1)*STRIDE+number
        if len(cues)>=STRIDE:raise ValueError('分片字幕数量超过稳定ID范围。')
        normalize_delivered_cue_text(cues,self.legacy)
        self._check()
        translation=start_translation(cues,context,self.legacy)
        try:
            def final_alignment():
                if timeline in {'off','local'}:return
                align_final_cues(cues,self.audio,self.legacy,language=language,
                                 speech_regions=speech,evidence_dir=evidence)
                from .cue_boundary_refine import apply_to_runtime_cues
                apply_to_runtime_cues(cues,self.audio,self.legacy,fps=self.fps)
                self.legacy.relock_display_timing(cues,shard_end,self.fps,stage='ready_shard_word_refinements',bridge=False)
            self._step(index,'final-alignment','最终字级对齐及切点复核',lambda:last_good_result.optional(
                final_alignment,cues,self.legacy,step='final_word_timing',category='字级对齐失败',
                detail='这一段按最终文字重新量时间没有完成，沿用断句时的时间；可以在工作台重新对齐。'))
            meta=self._step(index,'translation','等待本片翻译',lambda:translation.result(cues) if translation else {})
            if meta is None:raise ValueError('稳定原文版本已变化，拒绝旧译文。')
            return ShardResult(index,version,primary,segments,cues,meta,[])
        finally:
            if translation:translation.close()

    def ensure_primary(self,payload):
        """Import cached/native results too; the callback is only an acceleration."""
        refs=payload.get('references') or []
        grouped={}
        for row in refs:
            receipt=row.get('asr_language_receipt') or {}
            speaker=str(row.get('speaker') or '')
            if receipt:
                index=int(receipt['request_index'])
            elif speaker.startswith('R') and speaker[1:4].isdigit():
                index=int(speaker[1:4])-1
            else:
                continue
            grouped.setdefault(index,[]).append(row)
        for gap in payload.get('cloud_gaps') or []:
            grouped[int(gap['segment'][0])-1]=[dict(cloud_gap=gap)]
            self.total=max(self.total,int(gap['segment'][1]))
        self.total=max(self.total,max(grouped,default=-1)+1)
        for index,rows in grouped.items():
            with self.lock:known=index in self.inputs
            if not known:self.accept(dict(request_index=index,request_total=self.total,rows=rows))
        # Wait only for missing primary text, not any shard's correction/grouping.
        for index,event in list(self.coarse.items()):
            while not event.wait(.1):self._check()
            result=self.results[index]
            if result.error and not any(str(row.get('text') or '').strip() for row in result.primary):
                # Complete and checkpoint independent shards before surfacing
                # a missing-primary failure. Downstream failures wait in collect.
                self.collect()
                raise result.error
        all_rows=[row for index in sorted(self.results) for row in self.results[index].primary]
        return dict(payload,references=all_rows,segments=copy.deepcopy(all_rows),cloud_gaps=[])

    def collect(self):
        expected=set(range(self.total))
        if set(self.inputs)!=expected:raise ValueError('分片清单不完整，拒绝无声丢片。')
        while True:
            with self.lock:
                futures_missing = set(self.futures) != expected
                pending_new = any(
                    item[0] in expected and self.inputs.get(item[0], {}).get('version') == item[1]
                    for item in self.waiting
                )
            if not futures_missing and not pending_new:
                break
            self._check();time.sleep(.05)
        failures=[]
        for index in sorted(expected):
            while True:
                with self.lock:
                    future = self.futures[index]
                    expected_version = self.inputs[index]['version']
                result = future.result()
                if result.version == expected_version:
                    break
                self._check();self._dispatch();time.sleep(.02)
            if result.error:failures.append((index,result.error))
        if failures:
            self.legacy.record_run_event('ready_shard_failures_retained',
                failed_shards=[f'r{index+1:03}' for index,_error in failures],
                completed_checkpoints=len(expected)-len(failures))
            raise failures[0][1]
        ordered=[self.results[index] for index in sorted(expected)]
        if self.text_plan.polish:
            self.context.polishing_summary=aggregate_polishing(ordered)
            self.legacy.record_run_event('polishing_summary',**self.context.polishing_summary)
        from .shard_identity import namespace_result
        for result in ordered:
            namespace_result(result)
            self.context.grouping_pending.extend(result.grouping_pending)
        cues=sorted([cue for result in ordered for cue in result.cues],key=lambda c:(c.start,c.end,c.cue_id))
        segments=sorted([segment for result in ordered for segment in result.segments],key=lambda s:(s.start,s.end,s.segment_id))
        if len({s.segment_id for s in segments})!=len(segments):raise ValueError('并行来源段出现重复身份。')
        if len({cue.cue_id for cue in cues})!=len(cues):raise ValueError('并行字幕出现重复身份。')
        metadata={}
        for result in ordered:
            self.legacy.extend_review_items(result.reviews)
            for key,value in result.translation.items():
                if not isinstance(value,dict):raise ValueError('翻译元数据不是映射。')
                target=metadata.setdefault(key,{})
                # Translation records have an outer target-language map.
                for name,items in value.items():
                    if isinstance(items,dict):
                        destination=target.setdefault(name,{})
                        if set(destination)&set(items):raise ValueError('原译关联出现重复字幕身份。')
                        destination.update(items)
                    elif isinstance(items,list):
                        target.setdefault(name,[]).extend(items)
                    else:
                        if name in target and target[name] != items:raise ValueError('译文元数据配置冲突。')
                        target[name]=items
        from .translation_overlap import binding
        self.context.translation_ready=dict(binding=binding(cues,self.context),
                                           metadata=metadata)
        self.legacy.record_run_event('long_pipeline_completed',shards=self.total,cues=len(cues),
            phases={key:dict(value,wall_seconds=value['finished']-value['started']) for key,value in self.phase_stats.items()},
            note='phase spans overlap; execution seconds must not be summed as total wall time')
        return cues,segments

    def close(self):
        self.context.primary_ready_callback=None
        with self.lock:self.closed=True
        with self.timeline_condition:self.timeline_condition.notify_all()
        self.vad_ready.set()
        for event in self.vad_events.values():event.set()
        self.pool.shutdown(wait=True,cancel_futures=True)
