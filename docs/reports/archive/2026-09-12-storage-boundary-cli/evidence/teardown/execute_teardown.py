"""Delete only reviewed tmp leaf files, with exclusive handles and no reparse traversal."""
import argparse,collections,ctypes,gzip,hashlib,json,os,shutil,subprocess,time
from ctypes import wintypes
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];TMP=ROOT/'tmp';OUT=Path(__file__).resolve().parent
REPARSE=0x400;BACKUP=0x02000000;OPEN_REPARSE=0x00200000;INVALID=ctypes.c_void_p(-1).value
kernel=ctypes.WinDLL('kernel32',use_last_error=True)
kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE];kernel.CreateFileW.restype=wintypes.HANDLE
kernel.CloseHandle.argtypes=[wintypes.HANDLE]
kernel.ReadFile.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
kernel.SetFileInformationByHandle.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
kernel.GetFileInformationByHandleEx.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
class Tag(ctypes.Structure):_fields_=[('attributes',wintypes.DWORD),('tag',wintypes.DWORD)]
class Delete(ctypes.Structure):_fields_=[('delete',wintypes.BOOLEAN)]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
plan=json.loads((OUT/'teardown-v3-plan.json').read_text('utf8'))
assert str(ROOT)==r'C:\Users\12\Desktop\2ByteASR' and TMP==ROOT/'tmp'
assert plan['owner']==str(OUT)
allowed=[Path(p) for p in plan['allowed_roots']]
assert all(p.is_relative_to(OUT) for p in allowed)
assert plan['tmp']==str(TMP) and sha(OUT/'teardown-v3-candidates.jsonl.gz')==plan['candidate_manifest_sha256']
assert (OUT/'df50-budget-before.json').is_file() and (OUT/'history-preservation.json').is_file()
for p in (ROOT,TMP,OUT):assert p.resolve(strict=True)==p and not p.lstat().st_file_attributes&REPARSE
parser=argparse.ArgumentParser();parser.add_argument('--execute-reviewed-plan',action='store_true');args=parser.parse_args();assert args.execute_reviewed_plan
rows=[json.loads(line) for line in gzip.open(OUT/'teardown-v3-candidates.jsonl.gz','rt',encoding='utf8')]
bytop=collections.defaultdict(list)
for r in rows:
 assert not Path(r['path']).is_absolute() and '..' not in Path(r['path']).parts
 bytop['/'.join(r['path'].split('/')[:2])].append(r)
def active_processes():
 # Only safe PID/name booleans leave PowerShell; no command lines/credentials.
 script="$r='C:\\Users\\12\\Desktop\\2ByteASR\\tmp'; Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python|ffmpeg|node|mpv|chrome|2Byte|agy|grok' -and $_.ProcessId -ne "+str(os.getpid())+" -and (([string]$_.CommandLine).IndexOf($r,[System.StringComparison]::OrdinalIgnoreCase) -ge 0) } | ForEach-Object { [pscustomobject]@{pid=$_.ProcessId;name=$_.Name} } | ConvertTo-Json -Compress"
 result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True,text=True,creationflags=0x08000000,timeout=20)
 assert result.returncode==0,'Process inspection failed'
 return json.loads(result.stdout) if result.stdout.strip() else []
def locked_parent(path,locks):
 if path in locks:return
 if path!=ROOT:locked_parent(path.parent,locks)
 assert path==ROOT or path.is_relative_to(ROOT)
 st=path.lstat();assert not st.st_file_attributes&REPARSE and path.is_dir(),str(path)
 h=kernel.CreateFileW('\\\\?\\'+str(path),0,3,None,3,BACKUP|OPEN_REPARSE,None)
 if h==INVALID:raise OSError(ctypes.get_last_error(),'Cannot hold parent against rename')
 tag=Tag();ok=kernel.GetFileInformationByHandleEx(h,9,ctypes.byref(tag),ctypes.sizeof(tag))
 if not ok or tag.attributes&REPARSE:kernel.CloseHandle(h);raise AssertionError('Reparse parent refused')
 locks[path]=h
buffer=ctypes.create_string_buffer(4*1024*1024);read=wintypes.DWORD();summary=[];failures=[];started=time.monotonic();free_before=shutil.disk_usage(TMP).free
logpath=OUT/'teardown-v3-deleted-files.jsonl';assert not logpath.exists(),'Refuse to overwrite prior deletion receipt'
with logpath.open('x',encoding='utf8') as log:
 for top,items in sorted(bytop.items(),key=lambda kv:sum(r['bytes'] for r in kv[1]),reverse=True):
  active=active_processes();assert not active,('tmp became active',active)
  locks={};batch=dict(directory=top,files=0,bytes=0,allocated=0,failed=0);t0=time.monotonic()
  try:
   for row in items:
    path=TMP/row['path'];h=None
    try:
     assert path!=OUT and path.is_relative_to(OUT) and any(path.is_relative_to(p) for p in allowed)
     assert not any((p/"pyvenv.cfg").is_file() or p.name in (".git",".venv",".venv-main",".venv-moss","venv","models") for p in path.parents if p.is_relative_to(OUT))
     locked_parent(path.parent,locks)
     st=path.lstat();assert not st.st_file_attributes&REPARSE and path.is_file()
     assert st.st_size==row['bytes'] and st.st_mtime_ns==row['mtime_ns'],'File changed since inventory'
     h=kernel.CreateFileW('\\\\?\\'+str(path),0x80010000,0,None,3,OPEN_REPARSE|0x08000000,None)
     if h==INVALID:h=None;raise OSError(ctypes.get_last_error(),'File is in use or unavailable')
     tag=Tag();assert kernel.GetFileInformationByHandleEx(h,9,ctypes.byref(tag),ctypes.sizeof(tag)) and not tag.attributes&REPARSE
     digest=hashlib.sha256();actual=0
     while True:
      if not kernel.ReadFile(h,buffer,len(buffer),ctypes.byref(read),None):raise OSError(ctypes.get_last_error(),'Read failed')
      if read.value==0:break
      digest.update(ctypes.string_at(buffer,read.value));actual+=read.value
     assert actual==row['bytes'];hexhash=digest.hexdigest()
     if row.get('sha256'):assert hexhash==row['sha256']
     # Disposition targets the exclusive, no-reparse file handle, not a new path lookup.
     disposition=Delete(True)
     if not kernel.SetFileInformationByHandle(h,4,ctypes.byref(disposition),ctypes.sizeof(disposition)):raise OSError(ctypes.get_last_error(),'Delete disposition refused')
     kernel.CloseHandle(h);h=None
     receipt={k:row[k] for k in ('path','bytes','unique_allocation','category')};receipt['sha256']=hexhash
     if row.get('preserved_path'):receipt['preserved_path']=row['preserved_path']
     log.write(json.dumps(receipt,ensure_ascii=False,separators=(',',':'))+'\n')
     batch['files']+=1;batch['bytes']+=row['bytes'];batch['allocated']+=row['unique_allocation']
     if batch['files']%128==0:log.flush()
    except (OSError,AssertionError) as exc:
     failures.append(dict(path=row['path'],error=str(exc)));batch['failed']+=1
    finally:
     if h is not None:kernel.CloseHandle(h)
  finally:
   for h in reversed(list(locks.values())):kernel.CloseHandle(h)
  log.flush();os.fsync(log.fileno());batch['seconds']=time.monotonic()-t0;summary.append(batch)
  (OUT/'teardown-v3-batches.json').write_text(json.dumps(dict(batches=summary,failures=failures),ensure_ascii=False,indent=2),'utf8')
  print(json.dumps(batch,ensure_ascii=False),flush=True)
result=dict(before_logical_bytes=plan['before_logical_bytes'],before_allocated_bytes=plan['before_allocated_bytes'],deleted_files=sum(r['files'] for r in summary),deleted_logical_bytes=sum(r['bytes'] for r in summary),deleted_allocated_bytes=sum(r['allocated'] for r in summary),disk_free_before=free_before,disk_free_after=shutil.disk_usage(TMP).free,seconds=time.monotonic()-started,batches=summary,failures=failures,reparse_points_touched=0,directories_deleted=0)
(OUT/'teardown-v3-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
print(json.dumps({k:v for k,v in result.items() if k not in ('batches','failures')},ensure_ascii=False),flush=True)
