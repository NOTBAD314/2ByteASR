"""Opt-in official Flash transport accounting. Share reservations across isolated batches."""
import datetime
import json
from pathlib import Path
import sqlite3
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
WORK=ROOT.parents[1]/'tmp/astra-bunny-hands'
OUT=WORK/'交付'
DB=OUT/'usage.sqlite'
MODEL='deepseek-flash'
TAG='startup'


def database():
    OUT.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(DB,timeout=20)
    db.execute('CREATE TABLE IF NOT EXISTS costs(id INTEGER PRIMARY KEY,run,task,utc,status,usd,hit,miss,tokens,tools,stream)')
    return db


def total():
    with database() as db:
        return db.execute('SELECT count(*),sum(usd),count(*)-count(tokens) FROM costs').fetchone()


def meter(label):
    import requests
    send=requests.adapters.HTTPAdapter.send

    def charged(adapter,request,**kwargs):
        if request.url not in ('https://api.deepseek.com/chat/completions','https://api.deepseek.com/v1/chat/completions',
                                'https://api.deepseek.com/beta/chat/completions','https://api.deepseek.com/anthropic/v1/messages'):
            raise RuntimeError('evaluation allows only official Flash')
        body=json.loads(request.body)
        if body.get('model')!=MODEL or not body.get('max_tokens'):
            raise RuntimeError('unexpected model or missing output bound')
        # Worst-case UTF-8 bytes plus protocol margin. Keep it if no usage returns.
        reserve=(min(1048576,len(request.body)+16384)*.3+int(body['max_tokens'])*1.2)/1e6
        now=datetime.datetime.now(datetime.timezone.utc)
        peak=now.weekday()<5 and now.hour in (1,2,3,6,7,8,9)
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            if (db.execute('SELECT sum(usd) FROM costs').fetchone()[0] or 0)+reserve>5:
                raise RuntimeError('evaluation budget exhausted')
            rid=db.execute('INSERT INTO costs(run,task,utc,usd,tools,stream) VALUES(?,?,?,?,?,?)',
                (label,TAG,now.isoformat(),reserve,len(body.get('tools',[])),bool(body.get('stream')))).lastrowid
        result=send(adapter,request,**kwargs)
        status=result.status_code
        with database() as db:
            db.execute('UPDATE costs SET status=? WHERE id=?',(status,rid))
        def invoice(usage):
            if not usage:
                return
            hit=usage.get('prompt_cache_hit_tokens',usage.get('cache_read_input_tokens',0))
            miss=usage.get('prompt_tokens',0)-hit if 'prompt_tokens' in usage else usage.get('input_tokens',0)+usage.get('cache_creation_input_tokens',0)
            out=usage.get('completion_tokens',usage.get('output_tokens',0))
            if not hit+miss or not out:
                return
            usd=(hit*.006+miss*.3+out*1.2)*(1 if peak else .5)/1e6
            with database() as db:
                db.execute('UPDATE costs SET usd=?,hit=?,miss=?,tokens=? WHERE id=?',(usd,hit,miss,out,rid))

        if status in (400,401,403,422,429):
            with database() as db:
                db.execute('UPDATE costs SET usd=0,tokens=0 WHERE id=?',(rid,))
        elif not body.get('stream'):
            invoice(result.json().get('usage'))
        else:
            original=result.iter_content
            def measured(*a,**kw):
                pending=b''
                usage={}
                for chunk in original(*a,**kw):
                    pending+=chunk
                    while b'\n' in pending:
                        line,pending=pending.split(b'\n',1)
                        if line.startswith(b'data:') and b'"usage"' in line:
                            try:
                                packet=json.loads(line[5:])
                                usage.update(packet.get('usage') or packet.get('message',{}).get('usage') or {})
                                invoice(usage)
                            except ValueError:
                                pass
                    yield chunk
            result.iter_content=measured
        return result
    requests.adapters.HTTPAdapter.send=charged


def settings():
    from twobyteasr.storage.settings import DEFAULT_SETTINGS,load_runtime_settings
    from twobyteasr.providers.llm_config import activate_ai_service,endpoint_from_settings
    import copy
    s=load_runtime_settings()[0]
    activate_ai_service(s,'deepseek',unified=True)
    s['models'].update(polish_model=MODEL,group_model=MODEL)
    endpoint=endpoint_from_settings(s,'polish')
    if not endpoint.get('api_key') or not endpoint['url'].startswith('https://api.deepseek.com/'):
        raise RuntimeError('official Flash credential unavailable')
    fresh=copy.deepcopy(DEFAULT_SETTINGS)
    activate_ai_service(fresh,'deepseek',unified=True)
    fresh['models'].update(polish_model=MODEL,group_model=MODEL)
    return fresh

