"""Sequential frozen checks after successful source verification and build."""
import json,os,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
exe=root/'dist/motion-selection-20260912-r1/2ByteASR/2ByteASR.exe'
assert json.loads((base/'build-r1-result.json').read_text('utf8'))['passed']
resume='--resume' in sys.argv
steps=json.loads((base/'package-steps.json').read_text('utf8')) if resume else []
geometry=[]
def run(name,cmd,timeout=1200):
 started=time.monotonic();print('START',name,flush=True)
 with (base/(name+'-runner.log')).open('w',encoding='utf8') as log:
  p=subprocess.run([str(c) for c in cmd],cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=timeout,creationflags=subprocess.CREATE_NO_WINDOW)
 steps.append(dict(name=name,exit=p.returncode,seconds=time.monotonic()-started,command=[str(c) for c in cmd]));(base/'package-steps.json').write_text(json.dumps(steps,indent=2),'utf8');print(steps[-1],flush=True)
 if p.returncode:raise RuntimeError(name+' failed; retained log')
if not resume:
 run('build-truth',[sys.executable,'scripts/verify_studio_build_truth.py',exe,'--output',base/'build-truth.json'])
 run('package-self-test',[exe,'--caption-provider-self-test',base/'package-self-test'])
for dpi in (1.25,1.5,1.75,2.):
 out=base/f'geometry-package-{round(dpi*100)}'
 run(out.name,[sys.executable,'scripts/verify_selection_geometry.py','--output',out,'--dpi',dpi,'--quick','--media',base/'geometry-background.mp4','--exe',exe])
 data=json.loads((out/'result.json').read_text('utf8'));geometry.append(dict(dpi=dpi,counts=data['counts'],passed=data['passed'],identity=data['identity']))
 (base/'geometry-package-summary.json').write_text(json.dumps(geometry,indent=2),'utf8')
run('geometry-special-package',[sys.executable,base/'verify_special_geometry.py','--output',base/'geometry-special-package','--dpi','1.75','--quick','--media',base/'geometry-background.mp4','--exe',exe])
run('package-delivery',[sys.executable,base/'run_delivery_checks.py','--stage','package','--exe',exe,'p62','native','static','html'])
run('package-cancel',[sys.executable,'scripts/verify_export_cancel.py','--output',base/'package-cancel','--project','tmp/preset-export-20260911/html.2byteproj','--old-output','tmp/name-playhead-receipt-20260912/source-native/verified.mp4','--exe',exe])
run('full-decode-package',[sys.executable,base/'verify_final_media.py','--stage','package','--native',base/'package-native/verified.mp4','--static',base/'package-static/verified.mp4','--html',base/'package-html/verified.mp4'])
