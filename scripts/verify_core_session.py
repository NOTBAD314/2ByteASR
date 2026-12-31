"""Launch one audible Studio exercise on a private Windows desktop.

python scripts/verify_core_session.py NAME MINUTES       (1 minute = the short trial)
"""
from pathlib import Path
import os
import sys
from isolated_windows_desktop import run_on_desktop
from unified_sandbox import ROOT, TREE

if __name__ == '__main__':
    name, minutes = sys.argv[1], int(sys.argv[2])
    if not 1 <= minutes <= 60:
        raise ValueError(minutes)
    case = ROOT/'tmp/rust10'/f'session-{name}'
    case.mkdir(parents=True, exist_ok=False)
    env=os.environ.copy()
    env.update(TWOBYTEASR_QA_EXTENDED_AUTHORIZED='1' if minutes>1 else '0',
               LOCALAPPDATA=str(case/'local'),APPDATA=str(case/'roaming'),
               PYTHONUTF8='1',TWOBYTE_STUDIO_TRACE='1')
    env['2BYTEASR_USER_DATA_ROOT']=str(case/'data')
    args=[sys.executable,'-B','-X','utf8',TREE/'scripts/unified_sandbox.py',
          TREE/'scripts/verify_studio_continuous.py','--minutes',str(minutes),'--name',name]
    print(case,flush=True)
    sys.exit(run_on_desktop(args,cwd=TREE,env=env,output=case,timeout=minutes*60+(250 if minutes>1 else 100)))
