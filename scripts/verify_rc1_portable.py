"""Bounded, off-network RC1 acceptance on an owned, non-switching Windows desktop."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

from isolated_windows_desktop import run_on_desktop

ROOT=Path(__file__).resolve().parents[1]


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):
            h.update(b)
    return h.hexdigest()


def monitor(out, stop, report):
    import psutil
    record = out/'process/desktop.json'
    while not record.is_file():
        if stop.wait(.05):
            return
    try:
        gui = psutil.Process(json.loads(record.read_bytes())['pid'])
    except (ValueError, psutil.Error):
        return
    seen = {}
    scanned = {}
    while not stop.wait(.15):
        try:
            family=[gui,*gui.children(recursive=True)]
        except psutil.Error:
            break
        for proc in family:
            try:
                name=proc.name().lower()
                seen[proc.pid]=proc
                report['children'][str(proc.pid)]=name
                if name not in ('python.exe','2byteasr.exe'):
                    continue
                if time.monotonic()-scanned.get(proc.pid,0)<1:
                    continue
                scanned[proc.pid]=time.monotonic()
                if not os.name=='nt':
                    continue
                modules=loaded(proc.pid)
                if modules:
                    report['modules'][str(proc.pid)] = modules
            except (OSError,psutil.Error):
                continue
    for p in seen.values():
        try:
            if p.is_running():
                p.wait(timeout=1)
        except psutil.TimeoutExpired:
            report['alive'].append(p.pid)
        except psutil.Error:
            pass


def loaded(pid):
    import ctypes as c
    from ctypes import wintypes as w
    kernel=c.WinDLL('kernel32', use_last_error=True)
    ps=c.WinDLL('psapi', use_last_error=True)
    kernel.OpenProcess.restype=w.HANDLE
    kernel.CloseHandle.argtypes=[w.HANDLE]
    ps.EnumProcessModules.argtypes=[w.HANDLE,c.POINTER(w.HMODULE),w.DWORD,c.POINTER(w.DWORD)]
    ps.GetModuleFileNameExW.argtypes=[w.HANDLE,w.HMODULE,w.LPWSTR,w.DWORD]
    handle=kernel.OpenProcess(0x410,False,pid)
    if not handle:
        return []
    try:
        mods=(w.HMODULE*1600)()
        needed=w.DWORD()
        result=[]
        if ps.EnumProcessModules(handle,mods,c.sizeof(mods),c.byref(needed)):
            buf=c.create_unicode_buffer(4096)
            for mod in mods[:needed.value//c.sizeof(w.HMODULE)]:
                if ps.GetModuleFileNameExW(handle,mod,buf,len(buf)) and Path(buf.value).name.lower() in (
                        'qt6widgets.dll','qt6core.dll','qt6gui.dll','qwindows.dll','tubai_core.dll',
                        'vcruntime140.dll','python310.dll','pyside6.abi3.dll'):
                    result.append(buf.value)
        return result
    finally:
        kernel.CloseHandle(handle)


def main(args):
    out=args.output.resolve()
    base=args.workspace.resolve()
    source=args.project.resolve()
    if not out.is_relative_to((base/'tmp').resolve()) or out.exists():
        raise ValueError("use a fresh workspace/tmp output")
    out.mkdir(parents=True)
    (out/'.rc1-verification').write_text('isolated')
    path=out/'case.2byteproj'
    original=sha(source)
    shutil.copyfile(source,path)
    for sibling in source.parent.glob('recognition_evidence.*.json.gz'):
        shutil.copyfile(sibling,out/sibling.name)
    if args.case=='reopen':
        shutil.copyfile(source.parent/'saved.json',out/'saved.json')
    if args.case=='rc1-media':
        first=Path(json.loads(source.read_bytes())['media']['path'])
        if not first.is_file():
            raise FileNotFoundError('recording missing')
        (out/'inputs.json').write_text(json.dumps({'first':str(first)}))
    env={k:v for k,v in os.environ.items() if not k.startswith(('TWOBYTEASR_', '2BYTEASR_', 'PYTHON','QT_','PYSIDE','_PYI_'))}
    env.update(LOCALAPPDATA=str(out/'local'), APPDATA=str(out/'roaming'), PYTHONUTF8='1',
               TWOBYTEASR_TEST_ROOT=str(out), TWOBYTEASR_RC1_AUDIT_ROOT=str(out),
               TWOBYTEASR_PORTABLE_RC1='1', TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_STARTUP_RAISE='1', TWOBYTEASR_STARTUP_PROJECT=str(path),
               TWOBYTEASR_DISABLE_UPDATE_CHECK='1', TWOBYTEASR_ACCEPTANCE_DIR=str(out),
               TWOBYTEASR_ACCEPTANCE_SCENARIO='studio-candidate', TWOBYTEASR_RC_CASE=args.case,
               TWOBYTEASR_INVOKER_CWD=str(base), QT_QPA_PLATFORM='windows',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HTTP_PROXY='http://127.0.0.1:9',
               HTTPS_PROXY='http://127.0.0.1:9',NO_PROXY='127.0.0.1,localhost',
               **{'2BYTEASR_USER_DATA_ROOT':str(out/'local')})
    if args.scale:
        env.update(QT_ENABLE_HIGHDPI_SCALING='0', QT_SCALE_FACTOR=str(args.scale))
    if args.exe:
        exe=args.exe.resolve()
        command=[exe]
        cwd=out if args.external_cwd else exe.parent
    else:
        exe=Path(sys.executable)
        command=[exe,'-B',ROOT/'quick_start.py']
        cwd=ROOT
        env['TWOBYTEASR_MPV']=str(base/'dist/2ByteASR/tools/mpv/mpv.exe')
    report=dict(case=args.case,sha256=sha(exe),frozen=bool(args.exe),external_cwd=args.external_cwd,
                original=original,children={},modules={},alive=[])
    stop=threading.Event()
    observer=threading.Thread(target=monitor,args=(out,stop,report),daemon=True)
    observer.start()
    start=time.time()
    env['TWOBYTEASR_RC_START']=str(start)
    try:
        report['exit']=run_on_desktop(command,cwd=cwd,env=env,output=out/'process',timeout=args.timeout)
    finally:
        stop.set()
        observer.join(timeout=5)
        report.update(elapsed=time.time()-start,original_unchanged=sha(source)==original,
                      observation_complete=not observer.is_alive())
        (out/'observed.json').write_text(json.dumps(report,indent=1))
    records=json.loads((out/'results.json').read_bytes())
    print(args.case, report['exit'], round(report['elapsed'],3),report['alive'],
          [x['action'] for x in records if x.get("ok") is False])
    passed=(report['exit']==0 and report['original_unchanged'] and not report['alive']
            and report['observation_complete'] and records[-1].get('action')=='closing'
            and records[-1].get('ok') and records[0]['frozen']==bool(args.exe))
    if args.exe:
        passed=passed and Path(records[0]['exe']).samefile(exe) and any(r['action']=='isolation' for r in records)
        for row in records:
            if row['action']=='open' and args.case not in ('unified-work','unified-export'):
                info=row.get('journal') or {}
                passed=passed and info.get('backend')=='rust' and info.get('abi')==65537 and info.get('profile')=='release'
                passed=passed and Path(info['path']).samefile(exe.parent/'native/tubai_core.dll')
        if args.case=='unified-work':
            passed=passed and all(any(r['action']==key for r in records)
                                  for key in ('rust_owner','native_cut','reopen_accepted'))
        if args.case=='unified-export':
            passed=passed and all(any(r['action']==key for r in records)
                                  for key in ('rust_owner','export_started','export_done'))
    return 0 if passed else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('workspace','project','output'):
        p.add_argument('--'+arg,type=Path,required=True)
    p.add_argument('--exe',type=Path)
    p.add_argument('--case',default='rc1-perf',choices=('unified-work','unified-export','rc1-perf','rc1-work','rc1-dpi','rc1-restore','rc1-pages',
                                                        'rc1-media','tools','edit','reopen','background','cancel-background'))
    p.add_argument('--scale',type=float)
    p.add_argument('--external-cwd',action='store_true')
    p.add_argument('--timeout',type=int,default=75)
    raise SystemExit(main(p.parse_args()))
