import os,sys,time,json,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent/'tests';base.mkdir(exist_ok=True)
files=sys.argv[1:]
if not files:files=['test_structured_output_boundary','test_provider_operation_callbacks','test_cli_probe_continuity','test_codex_cli_provider','test_timeline_scrub_scheduler','test_export_completion_receipt','test_playback_clock','test_studio_mpv','test_p8a_clip_time_mapper','test_p8a_multitrack_playback','test_export_pts_contract','test_studio_render_queue','test_studio_export','test_export_field_layout','test_web_theme_pipeline','test_object_caption_motion','test_caption_runtime_contract','test_caption_creative_pipeline']
results=[]
for name in files:
 out=base/name;out.mkdir(exist_ok=True)
 env=os.environ.copy();env.update(LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),QT_QPA_PLATFORM='offscreen',PYTHONIOENCODING='utf-8')
 code="from PySide6.QtCore import QSettings\nQSettings.setDefaultFormat(QSettings.Format.IniFormat)\nQSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,"+repr(str(out/'settings'))+")\nimport pytest\nraise SystemExit(pytest.main("+repr(['-q','tests/'+name+'.py','--basetemp',str(out/('temp-'+str(time.time_ns()))),'--junitxml',str(out/'junit.xml')])+"))"
 started=time.perf_counter()
 with (out/'output.txt').open('w',encoding='utf8') as log:
  try:r=subprocess.run([str(root/'.venv-main/Scripts/python.exe'),'-c',code],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=180);rc=r.returncode
  except subprocess.TimeoutExpired:rc='timeout'
 results.append(dict(name=name,exit=rc,elapsed=time.perf_counter()-started))
 (base/'summary.json').write_text(json.dumps(results,indent=2),encoding='utf8');print(name,rc,flush=True)

raise SystemExit(0 if all(row['exit']==0 for row in results) else 1)
