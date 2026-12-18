"""Opt-in, metered official Flash evaluation. Run one batch at a time."""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import sys
import threading
import time

from huazi_cases import CASES, THREADS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT.parents[1] / 'tmp/astra-bunny-huazi/交付'
MODEL = 'deepseek-flash'
LOCK = threading.Lock()
LEDGER = OUT / 'usage.jsonl'


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def ledger():
    events = {}
    if LEDGER.exists():
        for line in LEDGER.read_text('utf8').splitlines():
            event = json.loads(line)
            events[event['id']] = event
    return list(events.values())


def record(event):
    with LEDGER.open('a', encoding='utf8') as file:
        print(dump(event), file=file)


def metered(label):
    import requests
    send = requests.adapters.HTTPAdapter.send

    def charged(adapter, request, **kwargs):
        if request.url not in ('https://api.deepseek.com/v1/chat/completions',
                               'https://api.deepseek.com/chat/completions',
                               'https://api.deepseek.com/beta/chat/completions'):
            raise RuntimeError('unexpected destination')
        body = json.loads(request.body)
        if body['model'] != MODEL or body.get('stream'):
            raise RuntimeError('unexpected model or stream')
        limit = int(body['max_tokens'])
        reserve = (min(len(request.body) + 8192, 1048576) * .3 + limit * 1.2) / 1e6
        now = datetime.datetime.now(datetime.timezone.utc)
        peak = now.weekday() < 5 and now.hour in (1, 2, 3, 6, 7, 8, 9)
        with LOCK:
            prior = ledger()
            if sum(e['usd'] for e in prior) + reserve > 10:
                raise RuntimeError('budget exhausted')
            event = dict(id=len(prior)+1, run=label, utc=now.isoformat(), usd=reserve,
                         status=None, tools=bool(body.get('tools')), strict=any(t.get('function',{}).get('strict') for t in body.get('tools',[])), thinking=body.get('thinking', {}).get('type'),
                         history=[('reasoning_content' in m) for m in body['messages'] if m['role']=='assistant'])
            record(event)
        response = send(adapter, request, **kwargs)
        event['status'] = response.status_code
        packet = response.json()
        usage = packet.get('usage')
        if usage:
            hit = usage.get('prompt_cache_hit_tokens', 0)
            miss = usage['prompt_tokens'] - hit
            completion = usage['completion_tokens']
            event.update(hit=hit, miss=miss, output=completion,
                         usd=(hit*.006+miss*.3+completion*1.2)*(1 if peak else .5)/1e6)
        elif response.status_code in (400, 401, 403, 422):
            event['usd'] = 0
        with LOCK:
            record(event)
        return response

    requests.adapters.HTTPAdapter.send = charged


def setup(label):
    import subtitle_core
    from twobyteasr.storage.settings import load_runtime_settings
    from twobyteasr.providers.llm_config import activate_ai_service
    from twobyteasr.providers.ai_providers import provider_for_stage
    OUT.mkdir(exist_ok=True, parents=True)
    settings = load_runtime_settings()[0]
    activate_ai_service(settings, 'deepseek', unified=True)
    settings['models'].update(polish_model=MODEL, group_model=MODEL, polish_stream=False, group_stream=False)
    provider = provider_for_stage(settings, 'polish')
    if provider.model != MODEL or provider.provider_id != 'deepseek':
        raise RuntimeError('wrong service')
    os.environ['2BYTEASR_USER_DATA_ROOT'] = str(OUT.parent / 'isolated')
    os.environ['LOCALAPPDATA'] = str(OUT.parent / 'isolated')
    metered(label)
    return provider


def question(client, ask, history):
    from twobyteasr.app import bunny_native, bunny_persona, bunny_lore
    session = bunny_native.Session(ask)
    messages = bunny_persona.build_messages(ask, features=(), core=bunny_lore.CORE, history=history,
        hidden_tools=('look_screen',), state=dict(page='字幕工作台', project_open=True), inner={'style':'lively'})
    if any(tag in messages[0]['content'] for tag in ('【小兔纸专属】','给兔白的长期说明】')):
        raise RuntimeError('unexpected personal context')
    diag = {}
    answer = session.complete(client, messages, max_tokens=2048, temperature=.8, timeout=(10, 60),
                              stage='bunny_chat', enable_thinking='high', reasoning_user_override=True,
                              operation_kind='bunny_chat', request_diagnostics=diag)
    calls = [call['function']['name'] for turn, _, _ in session.turns for call in turn['tool_calls']]
    history.extend([dict(role='user', content=ask), dict(role='assistant', content=answer)])
    return dict(calls=calls, fallback=session.disabled, status=diag.get('http_status'))


def run_a(client, label, mode):
    from twobyteasr.app import bunny_mcp
    bunny_mcp.catalog()
    tasks = [(f'q{i+1}-{rep}', [q], expected) for rep in (1,2) for i,(q,expected) in enumerate(CASES)]
    tasks += [(f't{i+1}', chain, None) for i,chain in enumerate(THREADS)]
    if mode == 'probe':
        tasks = [('probe', THREADS[0][:2], None)]
    path = OUT / (label+'.jsonl')
    if path.exists():
        raise FileExistsError(path)

    def evaluate(task):
        key, questions, expected = task
        history, answers = [], []
        for ask in questions:
            try:
                result = question(client.concurrent_client(), ask, history)
            except Exception as exc:
                result = dict(error=type(exc).__name__, category=getattr(exc, 'category', ''))
            answers.append(result)
            if 'error' in result:
                break
        row = dict(case=key, expected=expected, answers=answers)
        with LOCK:
            with path.open('a', encoding='utf8') as out:
                print(dump(row), file=out)
            print(dump(row), flush=True)
        return row

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(evaluate, tasks))
    print('positive, false triggers:', [sum('huazi' in a.get('calls', []) for r in results
          if r['expected'] is value for a in r['answers']) for value in (True,False)])
    print('threads:', sum(r['expected'] is None and len(r['answers']) == 3 and all(
        a.get('status') == 200 and not a.get('fallback') for a in r['answers']) for r in results))


def run_b(client, label):
    from huazi_cases import ASK, EDIT
    from huazi_fixtures import rows, score
    from twobyteasr.caption_design.huazi import plan, revise, cap
    for kind in ('live','tutorial','long'):
        source = rows(kind)
        before = len(ledger())
        started = time.monotonic()
        try:
            result = plan(client, source, ASK)
            ids = [i['id'] for i in result['items']]
            stats = score(kind, ids)
            stats.update(seconds=time.monotonic()-started, requests=len(ledger())-before)
            assert len(ids)<=cap(source, ASK) and len(set(result['looks']))<=3
            for item in result['items']:
                row = source[item['id']-1]
                assert item['word'] in row['text'] and row['end']-row['start']>=1.2
            print(kind, stats, ids)
            (OUT/f'{label}-{kind}.json').write_text(dump(dict(plan=result,stats=stats)), 'utf8')
            if kind=='live':
                changed = revise(client, source, result, EDIT)
                (OUT/f'{label}-edit.json').write_text(dump(changed),'utf8')
                print('changes', [i['id'] for i in result['items'] if i not in changed['items']])
        except Exception as error:
            print(kind, type(error).__name__, getattr(error,'category',''), str(error)[:160] if isinstance(error,ValueError) else '')
            if not len(ledger())-before:
                raise


def controls(client):
    from twobyteasr.app.bunny_native import function
    tools = [function('read_test_count', '查询自写测试字幕条数', dict(type='object', properties={}))]
    start = [dict(role='user', content='请调用 read_test_count，告诉我测试字幕有几条。')]
    native = {}

    def ask(messages):
        diag = {}
        try:
            client.complete(messages, native_reply=native, extra_body=dict(tools=tools), max_tokens=2048,
                            timeout=(10,60), stage='bunny_chat', operation_kind='bunny_chat',
                            enable_thinking='high', reasoning_user_override=True, request_diagnostics=diag)
        except Exception as error:
            print(type(error).__name__, getattr(error, 'category', ''))
        print('HTTP', diag.get('http_status'))

    ask(start)
    assistant = dict(role='assistant', **native)
    from huazi_fixtures import rows
    results = [dict(role='tool', tool_call_id=item['id'], content=str(len(rows('live'))))
               for item in assistant['tool_calls']]
    for mode in ('missing', 'empty', 'original'):
        row = assistant.copy()
        if mode == 'missing':
            row.pop('reasoning_content', None)
        elif mode == 'empty':
            row['reasoning_content'] = ''
        print(mode)
        ask([*start, row, *results])


if __name__ == '__main__':
    import faulthandler
    faulthandler.dump_traceback_later(560, exit=True)
    mode, label = sys.argv[1:]
    if mode not in ('probe','A','control','B') or not label.isalnum():
        raise ValueError('probe or A and a fresh batch label required')
    print('estimate at 40k input/2048 output per question (USD)', .01446*(2 if mode=='probe' else 66))
    if mode == 'B':
        print('B estimate at 250k input and 90k output USD 0.183')
        run_b(setup(label), label)
    elif mode == 'control':
        controls(setup(label))
    else:
        run_a(setup(label), label, mode)
    events = ledger()
    print(len(events), 'requests, USD including reserves', sum(r['usd'] for r in events))

