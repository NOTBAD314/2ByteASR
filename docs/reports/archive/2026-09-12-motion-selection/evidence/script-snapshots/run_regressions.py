import json,os,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[2];out=Path(__file__).resolve().parent/'regressions';out.mkdir(exist_ok=False)
env=os.environ.copy();env.update(QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),DASHSCOPE_API_KEY='sk-local-test-dummy')
files=['motion_spec_repair','selection_geometry_contract','theme_metadata_contract','authored_delivery_contract','motion_delivery_contract','theme_motion','web_theme_identity','round19_live_web_preview','round27_web_live_fast_publish','studio_geometry','p24b_overlay_geometry','studio_mpv','advanced_export_cancellation','export_publication_ownership','autosave_media_integrity','cue_boundary_ownership']
rows=[]
for name in files:
 command=[sys.executable,'-m','pytest','-q',f'tests/test_{name}.py'];started=time.monotonic()
 with (out/(name+'.log')).open('w',encoding='utf8') as log:
  try:code=subprocess.run(command,cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=180,creationflags=subprocess.CREATE_NO_WINDOW).returncode
  except subprocess.TimeoutExpired:code=-1
 rows.append(dict(file=name,exit=code,seconds=time.monotonic()-started,command=command));(out/'result.json').write_text(json.dumps(rows,indent=2),'utf8');print(name,code,flush=True)
