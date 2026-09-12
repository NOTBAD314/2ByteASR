import json,os,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
env=os.environ.copy();env.update(QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(base/'root-local'),APPDATA=str(base/'root-roaming'),DASHSCOPE_API_KEY='sk-local-test-dummy',PYTEST_ADDOPTS=f'--maxfail=5 --junitxml={base.as_posix()}/root-junit.xml')
started=time.monotonic()
with (base/'root-entry.log').open('w',encoding='utf8') as log:
 p=subprocess.Popen([os.environ['COMSPEC'],'/d','/c','run_tests.bat'],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
 try:code=p.wait(180);timeout=False
 except subprocess.TimeoutExpired:
  subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW);code=p.wait();timeout=True
result=dict(command='run_tests.bat',pytest_addopts=env['PYTEST_ADDOPTS'],exit=code,timed_out=timeout,seconds=time.monotonic()-started)
with (base/'release-hygiene.log').open('w',encoding='utf8') as log:
 result['hygiene_exit']=subprocess.run([sys.executable,'scripts/check_release_hygiene.py'],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW).returncode
(base/'root-checks.json').write_text(json.dumps(result,indent=2),'utf8');print(result)
