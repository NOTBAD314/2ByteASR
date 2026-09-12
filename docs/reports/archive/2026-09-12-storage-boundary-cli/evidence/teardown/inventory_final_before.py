"""Read-only no-reparse inventory; writes compact evidence in this run only."""
import collections,ctypes,gzip,json,os,re,shutil,time
from ctypes import wintypes
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; TMP=ROOT/'tmp'; OUT=Path(__file__).resolve().parent
assert str(ROOT)==r'C:\Users\12\Desktop\2ByteASR' and TMP.parent==ROOT and TMP.name=='tmp'
REPARSE=0x400
for p in (ROOT,TMP):
 assert not p.is_symlink() and not p.lstat().st_file_attributes&REPARSE
kernel=ctypes.WinDLL('kernel32',use_last_error=True)
kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
kernel.CreateFileW.restype=wintypes.HANDLE
kernel.GetFileInformationByHandleEx.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
kernel.CloseHandle.argtypes=[wintypes.HANDLE]
class Standard(ctypes.Structure):
 _fields_=[('allocation',ctypes.c_longlong),('end',ctypes.c_longlong),('links',wintypes.DWORD),('pending',wintypes.BOOLEAN),('directory',wintypes.BOOLEAN)]
def allocation(path):
 h=kernel.CreateFileW('\\\\?\\'+str(path),0,7,None,3,0,None)
 if h==ctypes.c_void_p(-1).value:return None
 try:
  info=Standard()
  return int(info.allocation) if kernel.GetFileInformationByHandleEx(h,1,ctypes.byref(info),ctypes.sizeof(info)) else None
 finally:kernel.CloseHandle(h)
docs=[ROOT/'README.md',ROOT/'docs/PROJECT_STATE.md',*sorted((ROOT/'docs/exec-plans/active').glob('*.md')),*sorted((ROOT/'docs/reports/archive').rglob('README.md')),*sorted((ROOT/'docs/reports/archive').rglob('INDEX.md'))]
refs=collections.defaultdict(set)
for doc in docs:
 if not doc.is_file():continue
 for match in re.findall(r'(?i)tmp[/\\]([^\s`"<>\]\[)\}]+)',doc.read_text('utf8',errors='replace')):
  key=match.replace('\\','/').rstrip('.,;，。；')
  refs[key.split('/')[0]].add(doc.relative_to(ROOT).as_posix())
groups={}; links=[];errors=[];matches=[];protected=[];count=0;seen=set();started=time.monotonic();free=shutil.disk_usage(TMP).free
ids=('df50dee3b9534e348cdfb5949401ec12','cfd03cec2bc546fe9dd13dd5acd1589a','fbbc674ba397498e8d0d0c91ba017d81')
stack=[TMP]
with gzip.open(OUT/'inventory-final-before-files.jsonl.gz','wt',encoding='utf8') as stream:
 while stack:
  folder=stack.pop()
  try:entries=list(os.scandir(folder))
  except OSError as exc:errors.append({'path':str(folder.relative_to(TMP)),'error':type(exc).__name__});continue
  for entry in entries:
   p=Path(entry.path);rel=p.relative_to(TMP).as_posix()
   if p.name in ('inventory-final-before-files.jsonl.gz','inventory-final-before.json','inventory-final-before.log') and p.parent==OUT:continue
   try:st=os.stat(entry.path,follow_symlinks=False)
   except OSError as exc:errors.append({'path':rel,'error':type(exc).__name__});continue
   if st.st_file_attributes&REPARSE:links.append({'path':rel,'attributes':st.st_file_attributes});continue
   if any(i in rel for i in ids):matches.append(rel)
   if entry.is_dir(follow_symlinks=False):
    if p.name in ('.git','.venv','venv','.venv-main') or (p/'pyvenv.cfg').is_file():protected.append({'path':rel,'reason':'Git or virtual environment'})
    stack.append(p);continue
   size=st.st_size;alloc=allocation(p);identity=(st.st_dev,st.st_ino)
   unique=identity not in seen;seen.add(identity)
   row={'path':rel,'bytes':size,'allocated':alloc,'unique_allocation':(alloc or 0) if unique else 0,'mtime_ns':st.st_mtime_ns,'attributes':st.st_file_attributes,'links':st.st_nlink}
   stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n');count+=1
   if count%100000==0:print(json.dumps({'scanned':count,'seconds':round(time.monotonic()-started,1)}),flush=True)
   parts=rel.split('/'); keys=[parts[0]] if len(parts)<2 else [parts[0],'/'.join(parts[:2])]
   for key in dict.fromkeys(keys):
    g=groups.setdefault(key,dict(files=0,bytes=0,allocated=0,unknown_allocation=0,mtime_ns=0,types=collections.Counter(),references=sorted(refs.get(parts[0],()))))
    g['files']+=1;g['bytes']+=size;g['allocated']+=row['unique_allocation'];g['unknown_allocation']+=alloc is None;g['mtime_ns']=max(g['mtime_ns'],st.st_mtime_ns);g['types'][p.suffix.lower() or '[none]']+=1
top={k:v for k,v in groups.items() if '/' not in k}
result=dict(root=str(ROOT),tmp=str(TMP),own_run_excluded=False,generated_unix=time.time(),seconds=time.monotonic()-started,file_count=count,logical_bytes=sum(g['bytes'] for g in top.values()),allocated_bytes=sum(g['allocated'] for g in top.values()),disk_free_before=free,reparse_points=links,errors=errors,protected_locations=protected,request_paths=matches,groups=groups)
(OUT/'inventory-final-before.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
print(json.dumps({k:v for k,v in result.items() if k not in ('groups','reparse_points','protected_locations','request_paths')},ensure_ascii=False),flush=True)
print(json.dumps({'reparse_count':len(links),'protected_locations':protected,'request_paths':matches},ensure_ascii=False),flush=True)
print(json.dumps(sorted(((k,v['bytes'],v['allocated'],v['files']) for k,v in top.items()),key=lambda r:r[1],reverse=True)[:40]),flush=True)

