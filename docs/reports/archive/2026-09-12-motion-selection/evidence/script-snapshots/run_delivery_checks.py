import argparse,json,os,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from twobyteasr.processes import run_hidden_subprocess
parser=argparse.ArgumentParser();parser.add_argument('--exe',type=Path);parser.add_argument('--stage',required=True);parser.add_argument('tasks',nargs='+');args=parser.parse_args()
python=str(root/'.venv-main/Scripts/python.exe')
project=str(root/'tmp/preset-export-20260911/source/project.2byteproj')
presets=str(root/'tmp/preset-export-20260911/source/style-presets.json')
progress=base/(args.stage+'-checks.json');rows=json.loads(progress.read_text('utf8')) if progress.exists() else []
for name in args.tasks:
 out=base/(args.stage+'-'+name)
 if out.exists():raise RuntimeError('Refuse to overwrite '+str(out))
 if name=='p62':
  cmd=[python,str(root/'scripts/verify_p62_normal_entry.py'),'--output',str(out),'--project',project];timeout=160
 elif name in ('native','static','html') or name.startswith('dpi'):
  mode={'native':'native','static':'advanced','html':'html'}.get(name,'native')
  cmd=[python,str(root/'scripts/verify_preset_export.py'),'--project',project,'--presets',presets,'--output',str(out),'--export-mode',mode];timeout=600
  if mode=='html':cmd+=['--html-project',str(root/'tmp/preset-export-20260911/html.2byteproj')]
  if name.startswith('dpi'):cmd+=['--completion-dpr',str(int(name[3:])/100)]
 elif name in ('seek-native','seek-web'):
  cmd=[python,str(root/'scripts/verify_cue_boundary.py'),'--output',str(out),'--count','112','--audit','seek-pointer'];timeout=240
  if name=='seek-web':cmd+=['--tracks','2','--theme',str(root/'examples/web-themes/balatro-object-motion-20260911/A/theme.json')]
 else:raise ValueError(name)
 if args.exe:cmd+=['--exe',str(args.exe.resolve())]
 print('START',name,flush=True);started=time.perf_counter()
 with (base/('launch-'+args.stage+'-'+name+'.log')).open('w',encoding='utf8') as log:
  try:
   p=run_hidden_subprocess(cmd,cwd=root,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,timeout=timeout,purpose='Sequential '+args.stage+' '+name+' acceptance');code=p.returncode;error=None
  except Exception as e:code=-1;error=str(e)
 result=json.loads((out/'result.json').read_text('utf8')) if (out/'result.json').exists() else {}
 row=dict(name=name,exit=code,wall_seconds=time.perf_counter()-started,passed=result.get('passed'),error=error or result.get('error'),export_seconds=result.get('export',{}).get('elapsed'),output=result.get('output_path'),checks=result.get('checks'))
 rows.append(row);progress.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(row,ensure_ascii=False),flush=True)
raise SystemExit(0 if all(r['exit']==0 for r in rows) else 1)
