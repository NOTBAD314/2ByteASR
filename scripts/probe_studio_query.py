"""Small Document IPC probe. No UI time or performance gates are inferred from it.

Usage: supply the same synthetic project as the GUI driver. Keep a separate
input and directory per run. Use --counts only with the instrumented worker.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def run(args):
    assert os.environ.get("DEVQ_JOB_ID")
    project = args.input
    records = []
    child = subprocess.Popen([args.exe, project], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    rev = 0
    phase = 'open'
    def issue(operation, tag=None, **data):
        nonlocal rev
        ask = len(records)
        message = json.dumps(dict(op=operation,ask=ask,revision=rev,**data),
                             ensure_ascii=False,separators=(',',':')).encode()+b'\n'
        t = time.perf_counter_ns()
        child.stdin.write(message)
        child.stdin.flush()
        raw = child.stdout.readline()
        delta = (time.perf_counter_ns()-t)/1e6
        reply = json.loads(raw)
        assert reply.get('ask')==ask and reply['ok'], str(reply)[:350]
        rev = reply['revision']
        result = reply['result']
        row=dict(phase=phase,op=tag or operation,rev=rev,request=len(message),response=len(raw),ms=delta)
        if isinstance(result,dict):
            row.update({k:result[k] for k in ('core_us','live_bytes','shifted') if k in result})
            patch=result.get('patch',{})
            row.update(order=len(patch.get('order',())),changed=len(patch.get('rows',())))
        if args.counts:
            row.update(reply['counts'])
        records.append(row)
        return result
    def search(term):
        offset=0
        while True:
            got=issue('studio_list_query',head=head,offset=offset,layer='original',text=term,names={})
            offset+=got['size']
            if offset==got['total']:
                break
    try:
        info=issue('info')
        head='base'
        issue('studio_bind',head=head)
        if args.search:
            cases = [('original', '字'), ('original', '第000030行'), ('original', 's01'),
                     ('bilingual', 'English caption'), ('bilingual', 'caption #7 •'),
                     ('translation', 'テスト'), ('bilingual', '第000031行')]
            for i in range(args.steps):
                phase = 'first' if i == 0 else 'hot'
                for layer, term in cases:
                    offset = 0
                    while True:
                        got = issue('studio_list_query', layer+':'+term, head=head,
                                    offset=offset, layer=layer, text=term.casefold(),
                                    smart=False, only=False, names={'S01': 'Guest'},
                                    imported={}, literal_display=True)
                        assert got['offset'] == offset and got['total'] == info['counts']['cue']
                        raw = bytes.fromhex(got['bits'])
                        records[-1].update(first=offset, size=got['size'], verify=len(got['verify']),
                                           hits=int.from_bytes(raw, 'little').bit_count(),
                                           bits=hashlib.sha256(raw).hexdigest())
                        offset += got['size']
                        if offset == got['total']:
                            break
                        assert got['size']
                print("TBPROGRESS testing", i+1, flush=True)
            status = issue('studio_indexes')
            args.output.write_text(json.dumps(dict(rows=records,indexes=status,job=os.environ['DEVQ_JOB_ID'])),encoding='utf8')
            print("status", status)
            return
        issue('playback',at=1100)
        search('字幕')
        count=info['counts']['cue']
        assert len(issue('page',offset=count-5,limit=8))==5
        issue('range',start=0,end=2000)
        current=issue('page',offset=1,limit=1)[0]
        assert current['id']=='c1'
        for i in range(args.steps):
            phase='first' if i==0 else 'hot'
            next_head=f'type{i}'
            issue('studio_native','type',parent=head,target=next_head,
                  command=dict(op='manual_text',id='cue:c1',text=current['text']+'改',
                               original=current['text'],epoch=0))
            issue('studio_checkout','untype',parent=next_head,target=head)
            issue('playback','typed_playback',at=1100)
            next_head=f'cut{i}'
            issue('studio_native','cut',parent=head,target=next_head,command=dict(op='ripple',start=0,end=2000))
            assert issue('page','page_after_cut',offset=0,limit=1)[0]['id']=='c2'
            issue('studio_checkout','undo',parent=next_head,target=head,
                  **({'known_order':head} if args.pin else {}))
            assert issue('page','page_after_undo',offset=0,limit=1)[0]['id']=='c0'
            print("TBPROGRESS testing",i+1,flush=True)
        phase='structural'
        first = json.loads(project.read_bytes())['cues'][0]
        assert first['id']=='c0'
        second=dict(first,id='split-off',start_ms=350,text='乙')
        block=[dict(first,end_ms=350,text='甲'),second]
        issue('studio_edit','split',parent=head,target='split',delta=[[['cues'],[first],block,0]])
        assert issue('page','page_after_split',offset=1,limit=1)[0]['id']=='split-off'
        # Measure the very next keystroke too. A deferred overlay scan
        # would be invisible in split and page timings alone.
        issue('studio_native','type_after_split',parent='split',target='split-typed',
              command=dict(op='manual_text',id='cue:c1',text=current['text']+'改',
                           original=current['text'],epoch=0))
        issue('studio_checkout','undo_type_after_split',parent='split-typed',target='split')
        issue('studio_edit','merge',parent='split',target='merge',delta=[[['cues'],block,[first],0]])
        assert issue('page','page_after_merge',offset=1,limit=1)[0]['id']=='c1'
        issue('studio_checkout','undo_merge',parent='merge',target='split')
        assert issue('page','page_after_undo_merge',offset=1,limit=1)[0]['id']=='split-off'
        issue('studio_checkout','undo_split',parent='split',target=head)
        assert issue('page','page_after_undo_split',offset=1,limit=1)[0]['id']=='c1'
        status=issue('studio_indexes')
        print("status",status)
        args.output.write_text(json.dumps(dict(rows=records,indexes=status,job=os.environ['DEVQ_JOB_ID'])),encoding='utf8')
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


if __name__=='__main__':
    a=argparse.ArgumentParser()
    for name in ('exe','input','output'):
        a.add_argument('--'+name,type=Path,required=True)
    a.add_argument('--steps',type=int,default=3)
    a.add_argument('--counts',action='store_true')
    a.add_argument('--pin',action='store_true')
    a.add_argument('--search', action='store_true')
    run(a.parse_args())
