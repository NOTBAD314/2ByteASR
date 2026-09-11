"""Separate correctness run: observe the frozen app's own mpv, capture video pixels.
No timing results from this instrumented run are used as performance benchmarks.
"""
import os,sys,json,time,ctypes,msvcrt,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent;sys.path.insert(0,str(root))
import psutil
from twobyteasr.processes import popen_hidden_subprocess,stop_process_tree
out=base/'frozen-r5-seek-pixels'
if out.exists():raise RuntimeError('evidence already exists')
out.mkdir();shots=out/'shots';shots.mkdir()
exe=root/'dist/cli-playhead-html-20260912-r5/2ByteASR/2ByteASR.exe'
cmd=[sys.executable,str(root/'scripts/verify_cue_boundary.py'),'--exe',str(exe),'--output',str(out),'--count','112','--audit','seek-pointer']
log=(out/'launch.log').open('w',encoding='utf8');child=popen_hidden_subprocess(cmd,cwd=root,stdout=log,stderr=subprocess.STDOUT,purpose='frozen seek pixel correctness, separate from benchmark')
pipe=None;buffer=b'';serial=0;records=[];errors=[];deadline=time.monotonic()+150
def exchange(command):
 global serial,buffer
 serial+=1;pipe.write((json.dumps({'command':command,'request_id':serial})+'\n').encode());end=time.monotonic()+1
 while time.monotonic()<end:
  if b'\n' in buffer:
   line,buffer=buffer.split(b'\n',1);result=json.loads(line)
   if result.get('request_id')==serial:return result
   continue
  available=ctypes.c_ulong();handle=msvcrt.get_osfhandle(pipe.fileno())
  ok=ctypes.windll.kernel32.PeekNamedPipe(ctypes.c_void_p(handle),None,0,None,ctypes.byref(available),None)
  if not ok:raise OSError('owned mpv pipe closed')
  if available.value:buffer+=os.read(pipe.fileno(),available.value)
  else:time.sleep(.001)
 raise TimeoutError('owned mpv read timed out')
def prop(key):return exchange(['get_property',key]).get('data')
try:
 while child.poll() is None and time.monotonic()<deadline:
  if pipe is None:
   for process in psutil.Process(child.pid).children(recursive=True):
    try:
     if process.name().lower()!='mpv.exe':continue
     ipc=next((a.split('=',1)[1] for a in process.cmdline() if a.startswith('--input-ipc-server=')),None)
     if ipc:pipe=open(ipc,'r+b',buffering=0);break
    except (psutil.Error,OSError):continue
   time.sleep(.01);continue
  try:
   paused=prop('pause');seeking=prop('seeking');position=prop('time-pos')
   if paused and not seeking and position is not None:
    path=shots/f'{len(records):04d}.png';started=time.perf_counter()
    frame_info=prop('video-frame-info')
    captured=exchange(['screenshot-to-file',str(path),'video'])
    after=prop('time-pos');finished=time.perf_counter()
    if captured.get('error')=='success' and path.exists():records.append({'path':path.name,'start':started,'end':finished,'position_before':position,'position_after':after,'frame_info':frame_info})
   time.sleep(.008)
  except (OSError,TimeoutError) as exc:
   errors.append(str(exc));break
 if child.poll() is None:child.wait(timeout=max(1,deadline-time.monotonic()))
finally:
 if pipe is not None:pipe.close()
 if child.poll() is None:stop_process_tree(child)
 log.close()
(out/'captures.json').write_text(json.dumps({'records':records,'errors':errors},ensure_ascii=False,indent=2),encoding='utf8')

# Actual screenshot pixels are matched to independently decoded source frames.
import av,numpy as np
from PIL import Image
video=root/'tmp/visible-playback-v2/media/subtitle-safe/V1-30s.mp4'
frames=[]
with av.open(str(video)) as container:
 for frame in container.decode(video=0):frames.append(frame.to_ndarray(format='rgb24')[::8,::8].copy())
audit=json.loads((out/'result.json').read_text('utf8'));operations=audit['operations'];matches=[]
for i,op in enumerate(operations):
 if op['playing']:continue
 ready=op['at']+op['state_ready_ms']/1000;end=operations[i+1]['at'] if i+1<len(operations) else float('inf')
 valid=[r for r in records if ready<=r['start'] and r['end']<end and abs(r['position_before']-r['position_after'])<.001]
 if not valid:
  matches.append({'kind':op['kind'],'target_ms':op['target_ms'],'captured':False});continue
 r=valid[0];pixels=np.asarray(Image.open(shots/r['path']).convert('RGB'))[::8,::8].astype(np.int16)
 expected=op['target_ms']*.06;lo=max(0,round(expected)-30);hi=min(len(frames),round(expected)+31)
 candidates=[(float(np.abs(pixels-f.astype(np.int16)).mean()),n) for n,f in enumerate(frames[lo:hi],lo)]
 mae,index=min(candidates)
 matches.append({'kind':op['kind'],'target_ms':op['target_ms'],'captured':True,'screenshot':r['path'],'best_source_frame':index,'error_frames':abs(index-expected),'sampled_rgb_mae':mae,'within_one_frame':abs(index-expected)<=1.06 and mae<4})
successful=[r for r in matches if r.get('captured')]
result={'passed':len(successful)>=20 and all(r['within_one_frame'] for r in successful),'capture_count':len(records),'matched_operations':len(successful),'paused_operations':len(matches),'matches':matches,'method':'Read-only additional mpv IPC client; screenshot video mode excludes subtitle/OSD. Match sampled RGB pixels to independently decoded source, +/-30-frame search. Separate correctness run, not performance. Does not measure physical scanout.','errors':errors}
(out/'pixel-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=False),flush=True)
raise SystemExit(0 if result['passed'] else 1)
