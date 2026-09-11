import os,sys,time,threading,json,hashlib,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root));out=Path(__file__).resolve().parent/'html-cancel-source';out.mkdir(exist_ok=True)
os.environ.update(LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),TEMP=str(out),TMP=str(out),QT_QPA_PLATFORM='offscreen')
from twobyteasr.studio_project import load_project
from twobyteasr.studio_render import RenderJob,RenderSettings
from twobyteasr.video_export import capture_video_graph
from twobyteasr.advanced_renderer import AdvancedRendererBackend
import psutil
p=load_project(root/'tmp/preset-export-20260911/html.2byteproj');target=out/'existing.mp4'
shutil.copy2(root/'tmp/cli-playhead-html-20260911/native-final/native.mp4',target)
digest=lambda:hashlib.sha256(target.read_bytes()).hexdigest()
before=digest();cancel=threading.Event();requested=[];owned=[];events=[]
def request():requested.append(time.perf_counter());cancel.set()
def trace(event,value):
 events.append({'at':time.perf_counter(),'event':event,'value':value})
 if event=='html_renderer_stage' and value.get('type')=='composition':
  for child in psutil.Process().children(recursive=True):
   try:owned.append({'pid':child.pid,'name':child.name(),'created':child.create_time()})
   except psutil.Error:pass
  threading.Timer(.2,request).start()
started=time.perf_counter();result={}
try:
 job=RenderJob(p.media.path,'',str(target),settings=RenderSettings(encoder='h264_nvenc',preset='p4',quality=20),duration_seconds=57.55,overwrite_existing=True,video_graph=capture_video_graph(p))
 AdvancedRendererBackend().render(p,root/'tools/ffmpeg/bin/ffmpeg.exe',job,cancelled=cancel.is_set,trace=trace)
 result['error']='render unexpectedly finished'
except InterruptedError:
 result['cancel_return_ms']=(time.perf_counter()-requested[0])*1000 if requested else None
except Exception:
 import traceback;result['error']=traceback.format_exc()
time.sleep(.4);alive=[]
for child in owned:
 try:
  proc=psutil.Process(child['pid'])
  if proc.create_time()==child['created']:alive.append(child)
 except psutil.Error:pass
result.update(elapsed=time.perf_counter()-started,old_output_preserved=digest()==before,old_sha256=before,owned=owned,alive=alive,temporary_render_dirs=[p.name for p in out.glob('2byteasr-advanced-*')],events=events)
result['passed']='error' not in result and result['old_output_preserved'] and not alive and not result['temporary_render_dirs'] and result['cancel_return_ms']<1500
(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print({k:v for k,v in result.items() if k not in ('owned','events')})
