"""Complete, per-file Qt regression run. Never stops after N failures."""
import argparse
import datetime
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path)
    parser.add_argument('--timeout',type=int,default=300)
    parser.add_argument('--files',nargs='+')
    args=parser.parse_args()
    out=(args.output or ROOT/'tmp'/('tests-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))).resolve()
    if not out.is_relative_to(ROOT/'tmp') or out.exists():raise ValueError('fresh repository tmp directory required')
    out.mkdir(parents=True)
    env=os.environ.copy()
    # PowerShell 7's module path is not valid for tests launching Windows
    # PowerShell 5.1. Let that shell construct its own standard module path.
    for name in list(env):
        if name.upper()=='PSMODULEPATH':env.pop(name)
    for name in list(env):
        if name.endswith(('_API_KEY','_ACCESS_TOKEN','_REFRESH_TOKEN')):env.pop(name)
    env.update(PYTHONUTF8='1',PYTHONIOENCODING='utf-8',QT_QPA_PLATFORM='offscreen',DASHSCOPE_API_KEY='sk-local-test-dummy',
        LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),TEMP=str(out/'temp'),TMP=str(out/'temp'))
    (out/'temp').mkdir()
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    result={'files':[],'checks':[],'counts':dict(passed=0,failed=0,errors=0,skipped=0),'out':str(out)}
    def save():
        (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    for label,argv in [('compile',['-m','compileall','-q','twobyteasr']),('entry_compile',['-m','py_compile','auto_asr.py','moss_firered_pipeline.py','subtitle_core.py','moss_worker.py','firered_llm_worker.py','register_host_voiceprint.py'])]:
        process=subprocess.run([sys.executable,*argv],cwd=ROOT,env=env,capture_output=True,creationflags=flags)
        result['checks'].append(dict(name=label,exit_code=process.returncode))
        (out/(label+'.log')).write_bytes(process.stdout+process.stderr)
    files=args.files or sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'tests').glob('test_*.py'))
    for index,file in enumerate(files):
        test_file_name=Path(file.split('::',1)[0]).stem
        name=test_file_name+('-'+hashlib.sha256(file.encode()).hexdigest()[:8] if '::' in file else '')
        folder=out/name;folder.mkdir()
        file_env=dict(env,LOCALAPPDATA=str(folder/'local'),APPDATA=str(folder/'roaming'),
            TEMP=str(folder/'temp'),TMP=str(folder/'temp'))
        (folder/'temp').mkdir()
        began=time.monotonic();xml=folder/'junit.xml'
        with (folder/'output.log').open('wb') as log:
            child=subprocess.Popen([sys.executable,str(ROOT/'scripts/isolated_pytest.py'),file,'--junitxml='+str(xml)],cwd=ROOT,env=file_env,stdout=log,stderr=subprocess.STDOUT,creationflags=flags)
            # This integration file installs multiple real offline venvs;
            # individual pip operations already have a 600 s bound.
            file_timeout=max(args.timeout,1800) if test_file_name=='test_environment_preflight' else args.timeout
            try:code=child.wait(file_timeout);timeout=False
            except subprocess.TimeoutExpired:
                timeout=True
                if os.name=='nt':subprocess.run(['taskkill','/pid',str(child.pid),'/t','/f'],capture_output=True,creationflags=flags)
                else:child.kill()
                code=child.wait()
        counts=dict(passed=0,failed=0,errors=0,skipped=0)
        if xml.exists():
            tree=ET.parse(xml)
            for case in tree.findall('.//testcase'):
                key='failed' if case.find('failure') is not None else 'errors' if case.find('error') is not None else 'skipped' if case.find('skipped') is not None else 'passed'
                counts[key]+=1
        row=dict(file=file,artifact_dir=str(folder),exit_code=code,timed_out=timeout,seconds=round(time.monotonic()-began,3),counts=counts)
        result['files'].append(row)
        for key,value in counts.items():result['counts'][key]+=value
        save();print(json.dumps(dict(progress=f'{index+1}/{len(files)}',**row)),flush=True)
    with (out/'hygiene.log').open('wb') as log:
        check=subprocess.run([sys.executable,'scripts/check_release_hygiene.py'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=flags)
    result['checks'].append(dict(name='release_hygiene',exit_code=check.returncode))
    result['passed']=all(row['exit_code']==0 for row in result['files']+result['checks'])
    save();print(json.dumps(dict(passed=result['passed'],counts=result['counts'],output=str(out))))
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
