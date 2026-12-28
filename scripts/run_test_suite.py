"""Complete, per-file Qt regression run. Never stops after N failures."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import psutil

ROOT=Path(__file__).resolve().parents[1]
# With --jobs these run after the others, one at a time, for the reason given.
ALONE={
    'test_studio_state_freeze_sharing':'takes 300 to 580 s of its 600 s on GitHub\'s Windows machines with nothing beside it',
    'test_cloud_preflight_and_fusion_speed':'fails when its own work takes 5 s or more',
    'test_eyedropper_session':'waits for ever when its dialog needs more than 50 ms to open',
    'test_long_recording_delivery':'fails when its own work takes 2 s or more',
    'test_shape_pen_editor':'fails when a step of a drag takes more than 10 ms',
    'test_w3d_playback_seek_glossary_fluidity':'fails when one step of scrolling takes longer than a picture at 60 per second',
}


def stop_test_process(child):
    """Bound cleanup even when Windows taskkill cannot open a test process."""
    descendants = []
    try:
        descendants = psutil.Process(child.pid).children(recursive=True)
    except psutil.Error:
        pass
    for process in reversed(descendants):
        try:
            process.kill()
        except psutil.Error:
            continue
    try:
        child.kill()
        return child.wait(timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return child.poll()


def shard_of(files, shard):
    """Every Nth file from the Kth, for 'K/N'. The N shards together hold each file once."""
    match=re.fullmatch(r'(\d+)/(\d+)',shard)
    index,total=map(int,match.groups()) if match else (0,0)
    if not 1<=index<=total:raise ValueError('--shard needs K/N with 1 <= K <= N')
    return files[index-1::total]


def run_all(files,jobs,run):
    """(place in files, run(file)) of every file, as they end: up to `jobs` at a time, then the ALONE ones."""
    alone=lambda file:jobs>1 and Path(file.split('::',1)[0]).stem in ALONE
    for workers,part in ((jobs,[n for n,file in enumerate(files) if not alone(file)]),(1,[n for n,file in enumerate(files) if alone(file)])):
        pool=ThreadPoolExecutor(workers)
        try:
            places={pool.submit(run,files[n]):n for n in part}
            for done in as_completed(places):yield places[done],done.result()
        finally:
            pool.shutdown(cancel_futures=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path)
    parser.add_argument('--timeout',type=int,default=300)
    parser.add_argument('--hang-timeout',type=int,help='the limit for the files that --known lists as "hangs"')
    parser.add_argument('--known',type=Path,help='list of known failures, for --hang-timeout')
    parser.add_argument('--jobs',type=int,default=1,help='how many test files run at the same time')
    parser.add_argument('--files',nargs='+')
    parser.add_argument('--shard',metavar='K/N',help='run only the Kth of N equal parts of the test files')
    parser.add_argument('--skip-hygiene',action='store_true',help='leave out the release hygiene check, for CI, which runs it as its own step')
    args=parser.parse_args()
    if args.jobs<1:parser.error('--jobs needs 1 or more')
    if (args.hang_timeout is None)!=(args.known is None):parser.error('--hang-timeout and --known go together')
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
    files=args.files or sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'tests').glob('test_*.py'))
    if args.shard:files=shard_of(files,args.shard)
    sys.path.insert(0,str(ROOT))
    from twobyteasr.diagnostics.build_identity import source_snapshot_sha256
    hanging=set()
    if args.known:
        from scripts.report_test_suite import known_failures
        hanging={file for file,kind in known_failures(args.known).items() if kind=='hangs'}
    def identity():
        source_sha,source_count=source_snapshot_sha256(ROOT)
        digest=hashlib.sha256()
        discovered=files if args.files else sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'tests').glob('test_*.py'))
        inputs=sorted({file.split('::',1)[0] for file in discovered}
            |{path.relative_to(ROOT).as_posix() for path in (ROOT/'tests').rglob('*.py')}
            |{path.relative_to(ROOT).as_posix() for path in (ROOT/'tests'/'fixtures').rglob('*') if path.is_file()}
            |{'scripts/run_test_suite.py','scripts/isolated_pytest.py'})
        for name in inputs:
            digest.update(name.encode('utf8'));digest.update(b'\0')
            path=ROOT/name
            digest.update(hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b'MISSING')
        if (ROOT/'.git').exists():
            head=subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,text=True,creationflags=flags).stdout.strip()
        else:
            marker=ROOT/'frozen-commit.txt'
            head=marker.read_text('ascii').strip() if marker.is_file() else ''
        if not re.fullmatch(r'[0-9a-f]{40}', head):
            head=''
        return dict(head=head,source_sha256=source_sha,source_inputs=source_count,
                    test_inputs_sha256=digest.hexdigest(),test_files=len(files),python=sys.executable)
    result['identity_start']=identity()
    def save():
        (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    for label,argv in [('compile',['-m','compileall','-q','twobyteasr']),('entry_compile',['-m','py_compile','auto_asr.py','moss_firered_pipeline.py','subtitle_core.py','moss_worker.py','firered_llm_worker.py','register_host_voiceprint.py'])]:
        process=subprocess.run([sys.executable,*argv],cwd=ROOT,env=env,capture_output=True,creationflags=flags)
        result['checks'].append(dict(name=label,exit_code=process.returncode))
        (out/(label+'.log')).write_bytes(process.stdout+process.stderr)
    def run_file(file):
        test_file_name=Path(file.split('::',1)[0]).stem
        name=test_file_name+('-'+hashlib.sha256(file.encode()).hexdigest()[:8] if '::' in file else '')
        folder=out/name;folder.mkdir()
        file_env=dict(env,LOCALAPPDATA=str(folder/'local'),APPDATA=str(folder/'roaming'),
            TEMP=str(folder/'temp'),TMP=str(folder/'temp'))
        (folder/'temp').mkdir()
        # This integration file installs multiple real offline venvs;
        # individual pip operations already have a 600 s bound.
        file_timeout=max(args.timeout,1800) if test_file_name=='test_environment_preflight' else args.timeout
        options=[]
        if file in hanging:
            file_timeout=min(file_timeout,args.hang_timeout)
            # Its log still shows where it is stuck.
            options=['-o',f'faulthandler_timeout={file_timeout//2}']
        began=time.monotonic();xml=folder/'junit.xml'
        with (folder/'output.log').open('wb') as log:
            child=subprocess.Popen([sys.executable,str(ROOT/'scripts/isolated_pytest.py'),file,'--junitxml='+str(xml),*options],cwd=ROOT,env=file_env,stdout=log,stderr=subprocess.STDOUT,creationflags=flags)
            try:code=child.wait(file_timeout);timeout=False
            except subprocess.TimeoutExpired:
                timeout=True
                stop_test_process(child)
                code=124
        counts=dict(passed=0,failed=0,errors=0,skipped=0)
        receipt_error = ''
        if xml.exists():
            try:
                tree=ET.parse(xml)
            except (OSError, ET.ParseError) as exc:
                receipt_error = type(exc).__name__
            else:
                for case in tree.findall('.//testcase'):
                    key='failed' if case.find('failure') is not None else 'errors' if case.find('error') is not None else 'skipped' if case.find('skipped') is not None else 'passed'
                    counts[key]+=1
        elif not code:
            receipt_error = 'MissingJUnit'
        if receipt_error and not code:
            code = 125
        # A file that skips itself on import has no tests left; pytest then exits 5, not 0.
        if code==5 and counts['skipped'] and not (counts['passed'] or counts['failed'] or counts['errors']):
            code = 0
        row=dict(file=file,artifact_dir=str(folder),exit_code=code,timed_out=timeout,seconds=round(time.monotonic()-began,3),counts=counts)
        if receipt_error:
            row['receipt_error'] = receipt_error
        return row
    ended={}
    for place,row in run_all(files,args.jobs,run_file):
        ended[place]=row
        result['files']=[ended[n] for n in sorted(ended)]
        for key,value in row['counts'].items():result['counts'][key]+=value
        save();print(json.dumps(dict(progress=f'{len(ended)}/{len(files)}',**row)),flush=True)
    if not args.skip_hygiene:
        with (out/'hygiene.log').open('wb') as log:
            check=subprocess.run([sys.executable,'scripts/check_release_hygiene.py'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=flags)
        result['checks'].append(dict(name='release_hygiene',exit_code=check.returncode))
    result['identity_end']=identity()
    # A documentation-only commit can change HEAD; runtime and test bytes
    # must remain identical for this to count as one final-version run.
    unchanged=all(result['identity_start'][key]==result['identity_end'][key]
                  for key in ('source_sha256','source_inputs','test_inputs_sha256','python'))
    result['checks'].append(dict(name='source_and_tests_unchanged',exit_code=0 if unchanged else 1))
    result['passed']=all(row['exit_code']==0 for row in result['files']+result['checks'])
    save();print(json.dumps(dict(passed=result['passed'],counts=result['counts'],output=str(out))))
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
