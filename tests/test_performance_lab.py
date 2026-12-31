import json
import time
import threading
import zipfile

import pytest

from scripts.performance_lab.recorder import Recorder, export
from scripts.performance_lab.data import exclusive, trace_archive


def test_recorder(tmp_path):
    r = Recorder(tmp_path).start()
    try:
        with r.span('input',7) as trace:
            with r.span('ipc'):
                r.emit('cache', hits=2, text='private subtitle', path='C:/users/private', bytes='private')
            t = threading.Thread(target=r.wrap(lambda: r.emit('save')))
            t.start()
            t.join(1)
            time.sleep(.13)
        r.beat()
        r.emit('frame')
    finally:
        r.close()
    with zipfile.ZipFile(next(tmp_path.glob('gap*.zip'))) as z:
        assert all(b'private' not in z.read(n) for n in z.namelist())
        rows = json.loads(z.read('events.json'))
    assert {'stack','frame','stall','input','cache','background','save'} <= {e['stage'] for e in rows}
    assert any(e['threshold']>=100 for e in rows if e['stage']=='stall')
    child = next(e for e in rows if e['stage']=='save')
    assert child['trace']==trace and child['rev']==7 and child['lane']!=1
    assert any(e['id']==child['parent'] and e['stage']=='background' for e in rows)


def test_bounded_and_allowlist(tmp_path):
    r = Recorder(tmp_path,capacity=3)
    for _ in range(7):
        r.emit('paint')
    assert len(r.ring)==3
    r.emit('secret')
    with pytest.raises(ValueError):
        export(r.ring,tmp_path/'bad.zip')


from scripts.performance_lab.compare import compare, exit_code, locate, summary
from scripts.performance_lab.report import write


def batch(a=30,b=30,turns=6):
    return [dict(group='test',arm=arm,env=dict(dpr=1.25,cues=50),size='A',turn=i,rows=[
        dict(op='split',i=j,ms=ms,seq=j,trace=j,start=1000000*j) for j in range(20)],
        load=dict(cpu=dict(mean=15),free_mb=dict(low=5600)),samples=[],gaps=[])
        for i in range(turns) for arm,ms in ([('A',a),('B',b)] if i%2==0 else [('B',b),('A',a)])]


@pytest.mark.parametrize('a,b,status,code',[(30,38,'regression',1),(36,30,'improved',0),(30,31,'noise',0)])
def test_paired(a,b,status,code):
    rows=compare(batch(a,b))
    assert rows[0]['status']==status and exit_code(rows)==code
    assert rows[0]['interval']=='95%'
    assert summary([1]*19+[3])['p95']==1


def test_noise_tail_and_load():
    runs=batch()
    def state():
        return compare(runs)[0]['status']
    runs[1]['rows'][0]['ms']=2000
    assert state()=='review-tail'
    runs[2]['rows'][0]['ms']=2000
    assert state()=='new-tail'
    runs[0]['rows'][0]['ms']=1001
    assert state()=='existing-tail'
    runs[0]['load']['cpu']['mean']=80
    assert state()=='load'
    runs[0]['env']['dpr']=1.75
    assert state()=='environment'
    assert compare(batch(turns=2))[0]['status']=='insufficient'
    assert exit_code(compare(batch()[:-1]))==2
    assert exit_code([])==2


def test_history_hole_and_exact(tmp_path):
    import subprocess
    def git(*cmd):
        return subprocess.check_output(['git','-C',str(tmp_path),*cmd],text=True,timeout=10).strip()
    git('init','-q')
    ids=[]
    for i in range(4):
        git('-c','user.name=Lab','-c','user.email=test@localhost','commit','--allow-empty','-qm',str(i))
        ids.append(git('rev-parse','HEAD'))
    receipt={ids[1]:dict(status='noise'),ids[3]:dict(status='regression')}
    result=locate(tmp_path,ids[0],ids[-1],receipt)
    assert not result['exact'] and result['missing']==[ids[2]]
    receipt[ids[2]]=dict(status='regression')
    result=locate(tmp_path,ids[0],ids[-1],receipt)
    assert result['first_bad']==ids[2] and result['exact']
    assert git('rev-parse','HEAD')==ids[-1]


def test_offline(tmp_path):
    runs=batch()
    runs[0]['env']['foo']='</script><img src=x>'
    assert write(tmp_path,runs)==2
    html=(tmp_path/'index.html').read_text('utf8')
    assert '</script><img' not in html and '__PAYLOAD__' not in html and 'https://' not in html
    assert json.loads((tmp_path/'ci.json').read_text('utf8'))['code']==2


def test_parallel_time_and_anonymous_replay(tmp_path):
    r=Recorder(tmp_path)
    for name,lane,a,b in [('operation',1,10,110),('ipc',1,20,80),('reply',1,70,80),
                          ('worker',2,22,78),('core',2,30,70)]:
        r.emit(name,a*1000000,b*1000000,lane=lane)
    assert exclusive(r.ring)=={'1.operation':40,'1.ipc':50,'1.reply':10,'2.worker':16,'2.core':40}
    export(r.ring,tmp_path/'trace.zip')
    run=trace_archive(tmp_path/'trace.zip')[0]
    assert run['rows'][0]['ms']==100 and run['rows'][0]['cost']['2.core']==40


def test_watchdog_gil_recovery(tmp_path):
    r=Recorder(tmp_path).start()
    try:
        r.last-=505000000
        r.beat()
        r.last-=255000000
        r.beat()
    finally:
        r.close()
    with zipfile.ZipFile(next(tmp_path.glob('gap*.zip'))) as z:
        rows=json.loads(z.read('events.json'))
    assert {x['threshold'] for x in rows if x['stage']=='stall'}=={250,500}
