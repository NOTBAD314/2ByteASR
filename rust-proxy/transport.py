"""Headless software mpv control and playback. Run after bench.py."""
import json, os, subprocess as sp, time, uuid, statistics, psutil
from pathlib import Path
from time import perf_counter as now
def probe(path):
    pipe=r'\\.\pipe\tubai-'+uuid.uuid4().hex
    p=psutil.Popen(['mpv.exe','--no-config','--vo=null','--ao=null','--hwdec=no','--vd-lavc-threads=2','--idle','--pause','--keep-open','--no-terminal','--input-ipc-server='+pipe],creationflags=sp.CREATE_NO_WINDOW|sp.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        import threading
        timer=threading.Timer(16,p.kill)
        timer.start()
        for _ in range(150):
            try:
                f=open(pipe,'r+b',buffering=0)
                break
            except OSError as e:
                if _==149: raise
                time.sleep(.02)
        def cmd(*args):
            f.write((json.dumps(dict(command=args,request_id=1))+'\n').encode())
            while True:
                line=json.loads(f.readline())
                if line.get('request_id')==1:
                    assert line['error']=='success',line
                    return line.get('data')
        def wait():
            while json.loads(f.readline()).get('event')!='playback-restart': pass
        t=now()
        cmd('loadfile',str(path.resolve()))
        wait()
        first=now()-t
        cmd('set_property','pause',False)
        time.sleep(.4)
        t=now()
        cmd('set_property','pause',True)
        assert cmd('get_property','pause')
        pause=now()-t
        t=now()
        cmd('frame-step')
        for _ in range(200):
            if cmd('get_property','pause'): break
            time.sleep(.001)
        step=now()-t
        cmd('set_property','pause',False)
        times=[]
        for pos in (3.93,22.8,9.53,18.74,1.8,28.83):
            t=now()
            cmd('seek',pos,'absolute+exact')
            wait()
            times.append(now()-t)
            time.sleep(.15)
        print(json.dumps(dict(path=path.name,open=round(first*1000,2),pause=round(pause*1000,2),step=round(step*1000,2),edit=round(statistics.median(times)*1000,2),drops=cmd('get_property','frame-drop-count'),decoder=cmd('get_property','decoder-frame-drop-count'))),flush=True)
        f.close()
    finally:
        timer.cancel()
        if p.poll() is None: p.kill()
        p.wait(3)
if __name__=='__main__':
    for name in ['game.mp4','long.mov','short.mov','intra.mov','prores.mov','dnxhr.mov','mjpeg.mov','ffv1.mov']:
        probe(Path(name))
