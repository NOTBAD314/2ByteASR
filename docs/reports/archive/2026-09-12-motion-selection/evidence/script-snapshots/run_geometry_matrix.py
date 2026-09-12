import json,subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
rows=[]
for dpi in (1.25,1.5,1.75,2.):
 out=base/f'geometry-source-matrix2-{round(dpi*100)}'
 cmd=[sys.executable,'scripts/verify_selection_geometry.py','--output',str(out),'--dpi',str(dpi),'--media',str(base/'geometry-background.mp4')]
 with (base/(out.name+'-runner.log')).open('w',encoding='utf8') as log:
  code=subprocess.run(cmd,cwd=root,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW).returncode
 result=json.loads((out/'result.json').read_text('utf8')) if (out/'result.json').exists() else {}
 rows.append(dict(dpi=dpi,exit=code,counts=result.get('counts'),passed=result.get('passed'),output=str(out),command=cmd))
 (base/'geometry-source-matrix2-summary.json').write_text(json.dumps(rows,indent=2),'utf8');print(rows[-1],flush=True)
 if code:break
