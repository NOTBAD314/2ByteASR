import os,sys,json,time,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from twobyteasr.processes import run_hidden_subprocess
python=str(root/'.venv-main/Scripts/python.exe');exe=str(root/'dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe')
theme=str(root/'examples/web-themes/balatro-object-motion-20260911/A/theme.json')
results=[]
for name in sys.argv[1:]:
 out=base/('codex-frozen-r6' if name=='cli' else 'frozen-r6-'+name)
 if out.exists():raise RuntimeError('Refuse to overwrite evidence: '+str(out))
 if name=='cli':
  cmd=[exe,'--caption-cli-audit',str(out)];timeout=180
 elif name in ('native','static','html'):
  cmd=[python,str(root/'scripts/verify_preset_export.py'),'--exe',exe,'--project',str(root/'tmp/preset-export-20260911/source/project.2byteproj'),'--presets',str(root/'tmp/preset-export-20260911/source/style-presets.json'),'--output',str(out),'--export-mode',{'native':'native','static':'advanced','html':'html'}[name]]
  if name=='html':cmd+=['--html-project',str(root/'tmp/preset-export-20260911/html.2byteproj')]
  timeout=600
 else:
  cmd=[python,str(root/'scripts/verify_cue_boundary.py'),'--exe',exe,'--output',str(out),'--count','32' if name=='ai-theme' else '112','--audit','boundary' if name=='ai-theme' else ('seek-pointer' if name.startswith('seek') else 'boundary-light')]
  if name.endswith('web'):cmd+=['--tracks','2','--theme',theme]
  if name=='ai-theme':cmd+=['--theme',str(base/'codex-frozen-r6/theme.json'),'--capture']
  if name.startswith('boundary'):cmd+=['--metadata-project',str(root/'tmp/preset-export-20260911/source/project.2byteproj')]
  timeout=180
 started=time.perf_counter();print('START',name,flush=True)
 with (base/('launch-r6-'+name+'.log')).open('w',encoding='utf8') as log:
  try:
   process=run_hidden_subprocess(cmd,cwd=root,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,timeout=timeout,purpose='final isolated packaged '+name+' verification');error=None;rc=process.returncode
  except Exception as exc:rc=-1;error=str(exc)
 result=json.loads((out/'result.json').read_text('utf8')) if (out/'result.json').exists() else {}
 row={'name':name,'exit':rc,'wall':time.perf_counter()-started,'passed':result.get('passed'),'error':error or result.get('error'),'checks':result.get('checks'),'export_seconds':result.get('export',{}).get('elapsed'),'completion_preview':result.get('completion_preview'),'cli_seconds':result.get('elapsed_seconds')}
 results.append(row);(base/'final-suite-progress.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(row,ensure_ascii=False),flush=True)
