"""Plan teardown of this run's disposable test data; never delete venv/Git/model trees."""
import collections,ctypes,gzip,hashlib,json,os
from ctypes import wintypes
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];RUN=Path(__file__).resolve().parent;TMP=ROOT/'tmp'
assert RUN.parent==TMP and RUN.name=='storage-boundary-cli-20260912'
assert 'passed' in json.loads((RUN/'full-regression-final/result.json').read_text('utf8'))
assert (ROOT/'docs/reports/archive/2026-09-12-storage-boundary-cli/evidence/regression/manifest.json').is_file()
for path in (ROOT,TMP,RUN):assert path.resolve()==path and not path.lstat().st_file_attributes&0x400
kernel=ctypes.WinDLL('kernel32',use_last_error=True)
kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE];kernel.CreateFileW.restype=wintypes.HANDLE
kernel.GetFileInformationByHandleEx.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD];kernel.CloseHandle.argtypes=[wintypes.HANDLE]
class Info(ctypes.Structure):_fields_=[('allocation',ctypes.c_longlong),('end',ctypes.c_longlong),('links',wintypes.DWORD),('pending',wintypes.BOOLEAN),('directory',wintypes.BOOLEAN)]
def allocated(path):
 h=kernel.CreateFileW('\\\\?\\'+str(path),0,7,None,3,0,None)
 if h==ctypes.c_void_p(-1).value:return 0
 try:
  info=Info();return int(info.allocation) if kernel.GetFileInformationByHandleEx(h,1,ctypes.byref(info),ctypes.sizeof(info)) else 0
 finally:kernel.CloseHandle(h)
runs=('full-regression-r1','full-regression-r2','retest-r3','retest-r4','retest-r5','retest-r6','retest-r7','full-regression-final','retest-final-fixtures','retest-final-fixtures-r2')
allowed=[]
for name in runs:
 folder=RUN/name
 assert 'passed' in json.loads((folder/'result.json').read_text('utf8')),name
 for sub in ('temp','local','roaming'):
  if (folder/sub).is_dir():allowed.append(folder/sub)
 for case in folder.iterdir():
  if case.is_dir() and case.name.startswith('test_'):
   for sub in ('temp','local','roaming'):
    if (case/sub).is_dir():allowed.append(case/sub)
# Completed local rendering audits own these isolated settings/font/browser caches.
# Keep their root receipts, screenshots, source fixtures and movies, and keep
# every Provider audit directory outside this additional selection.
for folder in RUN.iterdir():
 if (folder.is_dir() and folder.name.startswith(('boundary-','matrix-','html-packed-','long-layout-','source-final-','native-ghost-probe'))
     and (folder/'result.json').is_file()):
  for sub in ('temp','local','roaming','config'):
   if (folder/sub).is_dir():allowed.append(folder/sub)
rows=[];protected=[];errors=[];seen=set()
for target in allowed:
 assert target.resolve().is_relative_to(RUN) and not target.lstat().st_file_attributes&0x400
 stack=[target]
 while stack:
  folder=stack.pop()
  if folder.name in ('.git','.venv','.venv-main','.venv-moss','venv','models') or (folder/'pyvenv.cfg').is_file():
   protected.append(str(folder.relative_to(TMP)));continue
  try:entries=list(os.scandir(folder))
  except OSError as e:errors.append(dict(path=str(folder),error=str(e)));continue
  for entry in entries:
   p=Path(entry.path)
   try:
    st=os.stat(entry.path,follow_symlinks=False)
    if st.st_file_attributes&0x400:protected.append(str(p.relative_to(TMP)));continue
    if entry.is_dir(follow_symlinks=False):stack.append(p);continue
    if p.suffix.lower() in ('.safetensors','.pt','.pth','.ckpt','.gguf'):
     protected.append(str(p.relative_to(TMP)));continue
    identity=(st.st_dev,st.st_ino);size=allocated(p);unique=size if identity not in seen else 0;seen.add(identity)
    rows.append(dict(path=p.relative_to(TMP).as_posix(),bytes=st.st_size,mtime_ns=st.st_mtime_ns,unique_allocation=unique,links=st.st_nlink,category='archived_pytest_fixture_and_cache'))
   except OSError as e:errors.append(dict(path=str(p),error=str(e)))
manifest=RUN/'teardown-v3-candidates.jsonl.gz';assert not manifest.exists()
with gzip.open(manifest,'wt',encoding='utf8') as f:
 for row in rows:f.write(json.dumps(row,separators=(',',':'))+'\n')
before=json.loads((RUN/'inventory-final-before.json').read_text('utf8'))
byrun=collections.defaultdict(lambda:dict(files=0,bytes=0,allocated=0))
for r in rows:
 x=byrun[r['path'].split('/')[1]];x['files']+=1;x['bytes']+=r['bytes'];x['allocated']+=r['unique_allocation']
plan=dict(tmp=str(TMP),owner=str(RUN),allowed_roots=[str(p) for p in allowed],candidate_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),before_logical_bytes=before['logical_bytes'],before_allocated_bytes=before['allocated_bytes'],files=len(rows),logical_bytes=sum(r['bytes'] for r in rows),allocated=sum(r['unique_allocation'] for r in rows),batches=byrun,protected=protected,errors=errors,note='Only own completed pytest disposable data; complete JUnit/stdout archived. Protect all virtual environments including test-created ones, Git, models and all reparse entries. File hash captured using exclusive handle before each deletion.')
(RUN/'teardown-v3-plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),'utf8');print(json.dumps({k:v for k,v in plan.items() if k not in ('allowed_roots','protected','errors')},ensure_ascii=False))
