import json
import subprocess
import sys
import time
import zipfile

from scripts.performance_lab.flight import Journal, recover, SLOT, HEADER
from scripts.performance_lab.recorder import Recorder, export
from scripts.performance_lab.clocks import check


def test_dead_process_torn_slot_and_wrap(tmp_path):
    path=tmp_path/'journal'
    script="""import os,sys
from scripts.performance_lab.recorder import Recorder
r=Recorder(sys.argv[1],journal=True)
with r.span('operation',12):
    r.emit('command',path='private/subtitle',text='private')
    os._exit(77)
"""
    p=subprocess.run([sys.executable,'-B','-c',script,str(tmp_path)],timeout=10)
    assert p.returncode==77
    path=next(tmp_path.glob('flight-*.bin'))
    rows=recover(path)
    assert rows[0]['stage']=='operation' and rows[0]['partial']==1 and rows[0]['rev']==12
    assert rows[0]['trace']==rows[1]['trace'] and rows[1]['stage']=='command'
    assert b'private' not in path.read_bytes()
    export(rows,tmp_path/'partial.zip')
    with zipfile.ZipFile(tmp_path/'partial.zip') as z:
        assert len(json.loads(z.read('events.json')))==2
    file=tmp_path/'wrap'
    j=Journal(file,capacity=3)
    for i in range(7):
        j.append('ipc',i,i+1,2,3,1,i,0)
    j.close()
    assert [x['id'] for x in recover(file)]==[4,5,6]
    with file.open('r+b') as f:
        f.seek(HEADER.size+SLOT.size-8)
        f.write(bytes(8))
    assert [x['id'] for x in recover(file)]==[4,5]


def test_no_start_no_journal_and_adaptive_sampling(tmp_path, monkeypatch):
    assert not list(tmp_path.iterdir())
    wakes=[]
    recorder=Recorder(tmp_path,adaptive=True,journal=True)
    monkeypatch.setattr(recorder,'_start_resources',lambda:wakes.append(1))
    recorder.start()
    try:
        time.sleep(.04)
        recorder.beat()
        assert not wakes
        with recorder.span('operation',22):
            time.sleep(.30)
            recorder.beat()
    finally:
        recorder.close()
    assert wakes==[1]
    rows=recover(recorder.journal_path)
    assert any(r['stage']=='operation' and r['rev']==22 for r in rows)
    assert any(r['stage']=='stall' for r in rows)
    assert any(r.get('frames') for r in rows if r['stage']=='stack')
    assert not any(r.get('partial') for r in rows)


def test_cross_process_clock_bracket():
    result=check()
    assert result['shared_clock'] and result['uncertainty_ns']>=0
