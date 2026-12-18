"""Bounded independent candidates. Only this coordinator writes the parent ledger."""
import copy
from queue import Empty, SimpleQueue
import time
from concurrent.futures import ThreadPoolExecutor


def run_candidates(ledger,rows,worker,*,concurrency,cancel_check,event_callback,request_id,
                   candidate_cancel_check=None, task_started=None):
    from .caption_creative_pipeline import ThemeLedger,canonical,digest
    from .studio_ai import AIWebThemeSuggestion
    started = time.monotonic() if task_started is None else task_started
    concepts, states = {}, {}
    updates = SimpleQueue()
    concurrency=max(1,min(3,int(concurrency)))
    ledger.value['scheduling']=dict(requested_candidates=len(rows),configured_concurrency=concurrency,
        actual_peak_candidates=0,provider_limit='provider broker also applies its configured limits')
    for row in rows:states[row['id']]=dict(status='queued',stage='application_queue',queued_at=time.time())
    def publish(*, checkpoint=False):
        from .design_progress import aggregate_activity
        ordered = [concepts[r['id']] for r in rows if r['id'] in concepts]
        if checkpoint:
            ledger.value.update(candidate_states=copy.deepcopy(states), partial_concepts=copy.deepcopy(ordered))
            ledger.save()
        if event_callback:
            event_callback(dict(name='candidate_progress', request_id=request_id+'/candidates',
                label='候选独立进行', status='running', started_monotonic=started,
                **aggregate_activity(states), partial_concepts=copy.deepcopy(ordered),
                candidate_states=copy.deepcopy(states),
                brief={k:ledger.value[k] for k in ('raw_user_prompt','raw_prompt_hash','theme')},
                pending_directions=[{k:v for k,v in r.items() if k!='generated_source'}
                                    for r in rows if r['id'] not in concepts]))

    def cancelled(key):
        return bool((cancel_check and cancel_check()) or (candidate_cancel_check and candidate_cancel_check(key)))

    def run(row):
        ident = row['id']
        if cancelled(ident):
            raise InterruptedError('此候选已取消')
        updates.put((ident, 'started', time.monotonic()))

        def progress(event):
            # Each child publishes a one-candidate envelope. Forward the actual
            # activity, not the parent summary which lacks the reply and stage.
            detail = (event.get('candidate_states') or {}).get(ident)
            if detail is None:
                detail = dict(stage=event.get('label', 'implementation'), activity=event)
            updates.put((ident, 'progress', copy.deepcopy(detail)))
        return worker(row,progress)

    def complete(ident, future):
        try:
            result, child = future.result()
            concept = copy.deepcopy(result.concepts[0])
            state = copy.deepcopy(child.value['candidate_states'][ident])
            ledger.value.setdefault('invocations', []).extend(child.value.get('invocations', []))
            ledger.value.setdefault('candidates', []).extend(child.value.get('candidates', []))
        except Exception as exc:
            stopped = future.cancelled() or cancelled(ident) or isinstance(exc, InterruptedError)
            concept = dict(id=ident, name=by_id[ident]['name'], composition='此方向未完成', technical_status='failed',
                           technical_errors=[dict(category='cancelled' if stopped else getattr(exc, 'category','implementation_error'),
                                                  constraint=str(exc))])
            state = dict(status='cancelled' if stopped else 'failed', stage='terminal')
            if stopped:
                folder = ledger.root / 'jobs' / ident
                path = folder / 'ledger.json'
                if not path.exists():
                    child = ThemeLedger(folder, ledger.value['raw_user_prompt'])
                    child.value.update(status='cancelled', provider=ledger.value['provider'],
                                       candidate_states={ident:state}, directions={'candidates':[by_id[ident]]})
                    child.save()
                concept.update(ledger_path=str(path), design=by_id[ident].get('design', ''))
        concepts[ident] = concept
        states[ident].update(state, finished_at=time.time())

    # Worker threads never wait for disk writes, UI signals or their peers.
    by_id = {row['id']:row for row in rows}
    publish(checkpoint=True)
    with ThreadPoolExecutor(max_workers=concurrency,thread_name_prefix='caption-candidate') as pool:
        futures = {}
        for row in rows:
            key = row['id']
            future = pool.submit(run, row)
            futures[key] = future
            future.add_done_callback(lambda f, k=key: updates.put((k, 'done', f)))
        while futures:
            for key, future in tuple(futures.items()):
                if not future.running() and cancelled(key):
                    future.cancel()
            try:
                ident, kind, value = updates.get(timeout=.1)
            except Empty:
                continue
            if kind == 'started':
                states[ident].update(status='running', stage='implementation', started_at=time.time(),
                                     started_monotonic=value)
                peak=sum(s['status'] in {'running','repairing'} for s in states.values())
                scheduling = ledger.value['scheduling']
                scheduling['actual_peak_candidates'] = max(peak, scheduling['actual_peak_candidates'])
            elif kind == 'done':
                futures.pop(ident)
                complete(ident, value)
            else:
                states[ident].update(value)
            publish(checkpoint=kind != 'progress')
    ordered=[concepts[r['id']] for r in rows]
    usable=sum(c.get('technical_status')!='failed' for c in ordered)
    ledger.value.update(status='ready' if usable else 'failed',elapsed_seconds=time.monotonic()-started)
    # Recovery owns the same complete source definitions, never a new generation.
    payload={'candidates':[dict(r,generated_source=next((c['generated_source'] for c in ledger.value['candidates'] if c['id']==r['id']),{})) for r in rows]}
    path=ledger.root/'provider-assembled.json';path.write_text(canonical(payload),'utf8')
    ledger.value['raw_response']=dict(path=str(path),sha256=digest(path.read_bytes()),completed=True,kind='assembled_stages')
    ledger.save()
    return AIWebThemeSuggestion(theme={},source='concepts',message=f'{usable}/{len(rows)}稿可用',request_id=request_id,
        provider=ledger.value['provider']['provider'],model=ledger.value['provider']['model'],
        brief={k:ledger.value[k] for k in ('raw_user_prompt','raw_prompt_hash','theme')},concepts=ordered,
        selected_concept_id='',quality={'design_version':4,'creative_version':'caption-creative-source-9','ledger_path':str(ledger.root/'ledger.json')})
