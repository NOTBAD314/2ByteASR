import os,sys,json,time,threading,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root));base=Path(__file__).resolve().parent
mode=sys.argv[1];out=(base/sys.argv[2]).resolve();out.mkdir(parents=True,exist_ok=True)
cache=(base/sys.argv[3]).resolve() if len(sys.argv)>3 else out
os.environ.update(LOCALAPPDATA=str(cache/'local'),APPDATA=str(out/'roaming'),QT_QPA_PLATFORM='offscreen')
sys.setswitchinterval(.001)
from twobyteasr.studio_project import load_project
from twobyteasr.studio_render import RenderJob,RenderSettings,run_render_job
from twobyteasr.video_export import capture_video_graph
from twobyteasr.ass_compiler import compile_ass
from twobyteasr.advanced_renderer import AdvancedRendererBackend
from twobyteasr.processes import popen_hidden_subprocess
import psutil
p=load_project(root/('tmp/preset-export-20260911/html.2byteproj' if mode=='html' else 'tmp/preset-export-20260911/source/project.2byteproj'))
if mode=='native':p.style_recipes={}
ass=out/(mode+'.ass');ass.write_text(compile_ass(p),encoding='utf8')
job=RenderJob(p.media.path,str(ass),str(out/(mode+'.mp4')),settings=RenderSettings(encoder='h264_nvenc',preset='p4',quality=20,font_directory=str(root/'assets/fonts')),duration_seconds=57.55,overwrite_existing=True,video_graph=capture_video_graph(p),completion_preview_path=str(out/'completion.jpg'))
gpu=(out/'gpu.csv').open('w');monitor=popen_hidden_subprocess(['nvidia-smi','--query-gpu=timestamp,memory.used,utilization.gpu,utilization.encoder,utilization.decoder','--format=csv,nounits','-lms','200'],stdout=gpu,stderr=subprocess.DEVNULL,purpose='export benchmark resource sample')
stop=threading.Event();rows=[];proc=psutil.Process();known={}
def sample():
 while not stop.wait(.2):
  cpu=rss=read=write=0
  for child in [proc,*proc.children(recursive=True)]:
   try:
    c=known.setdefault(child.pid,child);cpu+=c.cpu_percent();rss+=c.memory_info().rss;io=c.io_counters();read+=io.read_bytes;write+=io.write_bytes
   except psutil.Error:pass
  rows.append(dict(at=time.perf_counter(),cpu_machine=cpu/psutil.cpu_count(),rss=rss,io_read=read,io_write=write))
thread=threading.Thread(target=sample,daemon=True);thread.start();started=time.perf_counter();events=[];error=None
def trace(e,v):
 events.append(dict(at=time.perf_counter()-started,event=e,value=v))
 with (out/'events.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(events[-1],ensure_ascii=False,default=str)+'\n')
try:
 if mode=='native':run_render_job(root/'tools/ffmpeg/bin/ffmpeg.exe',job,trace=trace)
 else:AdvancedRendererBackend().render(p,root/'tools/ffmpeg/bin/ffmpeg.exe',job,trace=trace)
except Exception:
 import traceback;error=traceback.format_exc();print(error)
finally:
 elapsed=time.perf_counter()-started;stop.set();thread.join();monitor.terminate();monitor.wait();gpu.close()
 result=dict(mode=mode,elapsed=elapsed,error=error,events=events,resources=rows)
 (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf8');print(mode,elapsed,error,flush=True)
