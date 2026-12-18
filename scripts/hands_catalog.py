"""Matched real transport comparison on the frozen single-step and multistep requests.
No writes. Measures discovery only. State-changing behavior is scored by hands_eval.
"""
import concurrent.futures
import json
import os
import re
import sys
import time
import requests
import hands_meter as m

# Accept an appropriate editing function or its necessary first navigation.
GOALS=('shift_timing','rename_speaker','edit_cue|replace_text','merge_cues','apply_style',
       'run_command|ui_press','mcp__apply_cut_sheet|mcp__apply_pause_cuts|run_command|set_in_out',
       'seek','select_cue','set_in_out','show_speaker_names','replace_text|mcp__preview_replace',
       'apply_style|select_cue','shift_timing|rename_speaker','rename_speaker|show_speaker_names',
       'edit_cue|mcp__preview_text_edits','set_in_out|seek','rename_speaker')


def setup(label):
    from twobyteasr.providers.llm_config import endpoint_from_settings
    ep=endpoint_from_settings(m.settings(),'polish')
    os.environ['TWOBYTEASR_TEST_ROOT']=str(m.WORK/'runs'/label/'catalog')
    from twobyteasr.test_isolation import install
    install()
    import subtitle_core
    from twobyteasr.app import bunny_native as bn,bunny_persona as bp,bunny_lore
    from twobyteasr.acceptance.bunny_hands_cases import TASKS
    from twobyteasr.providers.provider_input_budget import prepare_input
    tools=bn.fixed_tools()
    cases=[]
    for task,goal in zip(TASKS,GOALS):
        rows=bn.compact_prompt(bp.build_messages(task.question,features=(),core=bunny_lore.CORE,hidden_tools=('look_screen',),
            state=dict(page='字幕工作台',project_open=True),inner={'style':'lively'}))
        _,budget=prepare_input(rows,schema=tools,max_tokens=3400,operation='bunny_chat')
        cases.append((task.id,goal,rows,budget['input_token_estimate']))
    print('fixed',len(tools),'max estimated tokens',max(c[-1] for c in cases),'estimated USD for 36 requests',.88)
    m.meter(label)
    return ep,tools,cases


def evaluate(mode,label):
    ep,tools,cases=setup(label)
    from twobyteasr.providers.anthropic_messages import request_body,request_headers
    from twobyteasr.providers.llm_config import auth_headers
    available={t['function']['name']:t['function'] for t in tools}
    def submit(case):
        name,goal,messages,_=case
        begin=time.monotonic()
        if mode=='A':
            url=ep['url']
            headers=auth_headers(ep['api_key'])
            body=dict(model=m.MODEL,messages=messages,tools=tools,max_tokens=3400)
        else:
            url='https://api.deepseek.com/anthropic/v1/messages'
            headers=request_headers(ep['api_key'],m.MODEL)
            headers['Accept']='application/json'
            body=request_body(m.MODEL,messages,max_tokens=3400,stream=False)
            catalog=' '.join(available)
            body['tools']=[dict(name='search_tools',description='Load matching functions. Query by name(s) from: '+catalog,
                input_schema=dict(type='object',properties=dict(query=dict(type='string')),required=['query']))]
            body['tools'] += [dict(name=f['name'],description=f['description'],input_schema=f['parameters'],defer_loading=True)
                              for f in available.values()]
        body['thinking']=dict(type='enabled')
        history=[]
        for step in range(2):
            res=requests.post(url,headers=headers,json=body,timeout=(10,65),allow_redirects=False)
            if res.status_code!=200:
                return dict(id=name,status=res.status_code,error=res.json().get('error',{}).get('message','')[:120])
            packet=res.json()
            if mode=='A':
                names=[t['function']['name'] for t in packet['choices'][0]['message'].get('tool_calls',[])]
                history.append(names)
                break
            content=packet['content']
            calls=[b for b in content if b['type']=='tool_use']
            names=[c['name'] for c in calls]
            history.append(names)
            if not calls or names.count('search_tools')!=len(names) or step:
                break
            results=[]
            for c in calls:
                query=c['input'].get('query','')
                terms=set(re.findall(r'[a-z_]+',str(query).lower()))
                def score(key):
                    return (key in terms, len(terms.intersection(key.split('_'))),
                            sum(word in available[key]['description'] for word in terms))
                matches=sorted(available,key=score,reverse=True)[:8]
                results.append(dict(type='tool_result',tool_use_id=c['id'],content=[
                    dict(type='tool_reference',tool_name=key) for key in matches]))
            body['messages'].extend([dict(role='assistant',content=content),dict(role='user',content=results)])
        return dict(id=name,status=200,history=history,hit=any(n in goal.split('|') for n in names),
                    seconds=round(time.monotonic()-begin,3))

    first=submit(cases[0])
    print(first)
    rows=[first]
    if first['status']==200:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            rows.extend(pool.map(submit,cases[1:]))
    print('hits',sum(r.get('hit',False) for r in rows),'of',len(rows),m.total())
    (m.OUT/(label+'.json')).write_text(json.dumps(rows,ensure_ascii=False,indent=1),'utf8')


if __name__=='__main__':
    evaluate(*sys.argv[1:])

