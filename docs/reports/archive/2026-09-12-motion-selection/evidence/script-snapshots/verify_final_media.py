import sys,json,math,hashlib,argparse
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--stage',required=True);parser.add_argument('--native',type=Path,required=True);parser.add_argument('--static',type=Path,required=True);parser.add_argument('--html',type=Path,required=True);args=parser.parse_args()
out=base/('full-decode-'+args.stage);out.mkdir(exist_ok=False);sys.path.insert(0,str(root))
import av,numpy as np
from PIL import Image
from twobyteasr.processes import run_hidden_subprocess
p=json.loads((root/'tmp/preset-export-20260911/source/project.2byteproj').read_text('utf8'));ffmpeg=root/'tools/ffmpeg/bin/ffmpeg.exe'
points={0,18,60,84,272,300,393,3450,3451,3452};cues=[]
for c in p['cues']:
 first=math.ceil(c['start_ms']*.06);last=math.ceil(c['end_ms']*.06)-1;hold=round((first+last)/2)
 cues.append({'cue':c['id'],'first':first,'hold':hold,'last':last});points.update((first,hold,last))
source_pixels={};old_html={};source_tail={};rows=[];presence={};equivalence=[]
paths=[('source',Path(p['media']['path'])),('before-html',root/'tmp/preset-export-20260911/release-html/verified.mp4')]+[(n,getattr(args,n)) for n in ('native','static','html')]
for name,path in paths:
 print('DECODE',name,flush=True)
 probe=json.loads(run_hidden_subprocess([ffmpeg.with_name('ffprobe.exe'),'-v','error','-show_format','-show_streams','-of','json',path],capture_output=True,check=True,timeout=20,purpose='final media metadata').stdout)
 pts=[];tail=[];seen={}
 with av.open(str(path)) as container:
  stream=container.streams.video[0];stream.thread_type='AUTO'
  for i,frame in enumerate(container.decode(stream)):
   assert not frame.is_corrupt,(name,i);pts.append(float(frame.pts*frame.time_base))
   if i not in points:continue
   pixels=frame.to_ndarray(format='rgb24');bottom=pixels[550:].copy()
   if name=='source':source_pixels[i]=bottom
   if name=='before-html':old_html[i]=bottom
   if name in ('native','static','html'):
    delta=np.abs(bottom.astype(np.int16)-source_pixels[i].astype(np.int16)).max(axis=2)
    seen[i]={'changed_pixels_gt35':int((delta>35).sum()),'bottom_mae':float(delta.mean())}
   if name=='html':
    delta=np.abs(bottom.astype(np.int16)-old_html[i].astype(np.int16));equivalence.append({'frame':i,'bottom_rgb_mae':float(delta.mean()),'p99_channel_difference':float(np.percentile(delta,99))})
   if i in (60,272,393,3452):Image.fromarray(pixels).save(out/f'{name}-frame-{i}.png')
   if i>=3450:
    if name=='source':source_tail[i]=pixels[:800].copy()
    tail.append({'frame':i,'sha256':hashlib.sha256(pixels.tobytes()).hexdigest(),'source_top800_mae':float(np.abs(pixels[:800].astype(np.int16)-source_tail[i].astype(np.int16)).mean())})
 assert len(pts)==3453 and pts[0]==0 and abs(pts[-1]-57.5333333333)<.00001,(name,len(pts),pts[-1])
 assert all(b>a for a,b in zip(pts,pts[1:])), (name,'non-monotonic decoded PTS')
 assert all(abs(t-i/60)<1e-6 for i,t in enumerate(pts)), (name,'decoded PTS off 60fps grid')
 assert len({t['sha256'] for t in tail})==3
 video=next(s for s in probe['streams'] if s['codec_type']=='video');audio=next(s for s in probe['streams'] if s['codec_type']=='audio')
 assert video['r_frame_rate']==video['avg_frame_rate']=='60/1' and (video['width'],video['height'])==(1920,1080)
 assert abs(float(video['duration'])-float(audio['duration']))<.001
 audio_hash=run_hidden_subprocess([ffmpeg,'-v','error','-i',path,'-map','0:a:0','-f','hash','-hash','sha256','-'],capture_output=True,check=True,timeout=30,purpose='decoded audio equivalence').stdout.decode().strip()
 rows.append({'name':name,'frames':len(pts),'pts_strictly_increasing':True,'all_frames_on_60fps_grid':True,'last_pts':pts[-3:],'last_frames':tail,'audio_hash':audio_hash,'probe':probe,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
 if name in ('native','static','html'):
  presence[name]=[dict(cue=c['cue'],**{k:dict(frame=c[k],**seen[c[k]]) for k in ('first','hold','last')}) for c in cues]
  assert all(r['hold']['changed_pixels_gt35']>1000 for r in presence[name]),(name,presence[name])
 (out/'partial.json').write_text(json.dumps({'rows':rows,'presence':presence,'equivalence':equivalence},ensure_ascii=False,indent=2),encoding='utf8')
assert all(r['audio_hash']==rows[0]['audio_hash'] for r in rows)
result={'passed':True,'rows':rows,'presence':presence,'html_encoded_comparison':equivalence,'method':'Complete independent PyAV decode; bottom 530px source delta >35 and >1000 pixels per hold proves burned pixels, not OCR. Encoded old/new HTML difference is measured, not strict pixel equality. Three unique tail frames; identical decoded audio.'}
(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print('PASS full decode, PTS, 60fps, audio SHA, 3 tails, 20 cue holds per output',flush=True)

