"""Aggregate one fixed run. Read-only receipts are not execution evidence."""
from collections import Counter
import json
import statistics
import sys

from hands_meter import OUT, total
from hands_eval import readonly
from twobyteasr.acceptance import bunny_eval, bunny_hands_cases

SUITE=bunny_eval.TASKS[:36]+bunny_hands_cases.TASKS


def load(label):
    rows=[]
    for task in SUITE:
        path=OUT/label/(task.id+'.json')
        if path.exists():
            row=json.loads(path.read_text('utf8'))
            reviewed=path.parent/'plugin_result.json'
            if task.id=='write_plugin' and reviewed.is_file():
                import hashlib
                verdict=json.loads(reviewed.read_text('utf8'))
                assert hashlib.sha256((path.parent/'review.txt').read_bytes()).hexdigest()==verdict['reviewed']
                row.update(passed=verdict['passed'] and row['done'],detail=verdict['detail'])
            row['read_first']=bool(row['calls']) and readonly(row['calls'][0])
            rows.append(row)
    return rows


def report(label):
    rows=load(label)
    original={t.id for t in SUITE[:36]}
    old=[r for r in rows if r['id'] in original]
    new=[r for r in rows if r['id'] not in original]
    all_turns=[a for r in rows for a in [r.get('initial'),r] if a]
    med=lambda data:round(statistics.median(data),3) if data else None
    summary=dict(label=label,old=sum(r['passed'] for r in old),n_old=len(old),
                 new=sum(r['passed'] for r in new),n_new=len(new),
                 first=med([r['first'] for r in rows if r['first'] is not None]),
                 missing_first=sum(r['first'] is None for r in rows),
                 rounds=med([r['rounds'] for r in new if r['id'].startswith('s')]),
                 only_read=sum(r['read_first'] for r in rows),
                 unexpected=[r['id'] for r in rows if r.get('unexpected')],
                 retries=Counter(k for r in all_turns for k in r['retries']),
                 seconds=round(sum(r['elapsed'] for r in all_turns),3))
    print(summary)
    text=[]
    for r in rows:
        if not r['passed']:
            print(r['id'],str(r['detail'])[:88],'/',' '.join(r['said'])[:66])
        if not r['said']:
            continue
        words=[]
        for turn in [r.get('initial'),r]:
            if turn:
                words+=['用戶　'+turn['question'],'兔白　'+'\n　　　'.join(turn['said'])]
        text.append('\n'.join(words))
    if len(rows)==64:
        (OUT/(label+'-summary.json')).write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
        chosen=text[:10]+text[36:46]
        if len(chosen)==20:
            (OUT/(label+'-20段對話.txt')).write_text('\n\n'.join(chosen)+'\n','utf8')
    print('HTTP total, USD incl. holds, pending',total())


if __name__=='__main__':
    report(sys.argv[1])

