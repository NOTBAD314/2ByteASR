import os,sys,json,subprocess,time
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root));base=Path(__file__).resolve().parent
from twobyteasr.processes import popen_hidden_subprocess
import psutil
for n in (2,3,4):
 out=base/f'profile-tail-isolated-{n}';out.mkdir(exist_ok=True)
 env=os.environ.copy();env['TWOBYTE_PROFILE_BROWSER']=str(root/'renderer/node_modules/.remotion/chrome-headless-shell/win64/chrome-headless-shell-win64/chrome-headless-shell.exe')
 with (out/'gpu.csv').open('w') as gpu,(out/'process.log').open('w') as log:
  monitor=popen_hidden_subprocess(['nvidia-smi','--query-gpu=timestamp,memory.used,utilization.gpu,utilization.encoder,utilization.decoder','--format=csv,nounits','-lms','200'],stdout=gpu,stderr=subprocess.DEVNULL,purpose='bounded renderer profile GPU sample')
  child=popen_hidden_subprocess([str(root/'tools/node/node.exe'),'profile-overlay.mjs',str(base/'css-matrix-props.json'),str(out),str(n)],cwd=root/'renderer',env=env,stdout=log,stderr=subprocess.STDOUT,purpose='bounded renderer page profile')
  process=psutil.Process(child.pid);known={};rows=[]
  while child.poll() is None:
   cpu=rss=read=write=0
   try:children=[process,*process.children(recursive=True)]
   except psutil.Error:children=[]
   for c in children:
    try:
     c=known.setdefault(c.pid,c);cpu+=c.cpu_percent();rss+=c.memory_info().rss;io=c.io_counters();read+=io.read_bytes;write+=io.write_bytes
    except psutil.Error:pass
   rows.append(dict(at=time.perf_counter(),cpu_machine=cpu/psutil.cpu_count(),rss=rss,read=read,write=write));time.sleep(.2)
  monitor.terminate();monitor.wait()
 (out/'resources.json').write_text(json.dumps(rows),encoding='utf8');print(n,child.returncode,flush=True)
