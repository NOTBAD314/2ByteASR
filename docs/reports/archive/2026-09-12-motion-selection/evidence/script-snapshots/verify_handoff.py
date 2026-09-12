"""Final read-only COLLECT/source hashes, protected files and local links."""
import ast,hashlib,json,re,time
from pathlib import Path
root=Path(__file__).resolve().parents[2];base=Path(__file__).resolve().parent
archive=root/'docs/reports/archive/2026-09-12-motion-selection';evidence=archive/'evidence'
manifest=json.loads((evidence/'package-files.json').read_text('utf8'));package=root/manifest['package']
def sha(path):
 d=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(4*1024*1024),b''):d.update(b)
 return d.hexdigest()
started=time.monotonic();rows={r['path'].casefold():r for r in manifest['files']}
actual={p.relative_to(package).as_posix().casefold() for p in package.rglob('*') if p.is_file()}
assert actual==set(rows)
toc=ast.literal_eval((base/'build-work-r1/2byteasr_main/COLLECT-00.toc').read_text('utf8'))[0]
missing=[];changed=[];expected=set()
for name,source,kind in toc:
 name=name.replace('\\','/').casefold();expected.add(name)
 if name not in rows:missing.append(name);continue
 if Path(source).is_file() and sha(Path(source))!=rows[name]['sha256']:changed.append(dict(path=name,type=kind))
assert not missing and not changed,(missing,changed)
runtime_files={
 '2byteasr-startup.log':'Startup log from isolated frozen verification',
 'reports/startup-trace.jsonl':'Startup trace from isolated frozen verification',
 'renderer/node_modules/.cache/webpack/remotion-production-4.0.513/f47622342996c167cf6bbc56067912dd/0.pack':'Remotion webpack cache from frozen HTML export',
 'renderer/node_modules/.cache/webpack/remotion-production-4.0.513/f47622342996c167cf6bbc56067912dd/index.pack':'Remotion webpack cache index from frozen HTML export',
}
assert actual-expected==set(runtime_files),sorted(actual-expected)
package_changed=[name for name,row in rows.items() if sha(package/row['path'])!=row['sha256']]
assert not package_changed,package_changed
summary=json.loads((evidence/'package-summary.json').read_text('utf8'))
assert sha(evidence/'package-files.json')==summary['manifest_sha256']
assert sha(package/'2ByteASR.exe')==summary['exe']['sha256']
for row in summary['protected_files']:assert sha(root/row['path'])==row['before']
links=0;broken=[]
for p in archive.rglob('*.md'):
 text=re.sub(r'```.*?```','',p.read_text('utf8'),flags=re.S)
 for target in re.findall(r'!?\[[^\]]*\]\(([^)]+)\)',text):
  if target.startswith(('http:','https:','#')):continue
  links+=1
  resolved=(p.parent/target.strip('<>').split('#')[0]).resolve()
  if resolved!=evidence/'delivery-verification.json' and not resolved.exists():broken.append(target)
assert not broken,broken
secret_files=[]
for p in evidence.rglob('*'):
 if p.suffix.lower() not in ('.json','.txt','.py','.log'):continue
 if re.search(r'\b(?:sk-[A-Za-z0-9_-]{24,}|hf_[A-Za-z0-9]{24,})\b',p.read_text('utf8',errors='replace')):secret_files.append(p.relative_to(evidence).as_posix())
assert not secret_files,secret_files
settings=json.loads((package/'2byteasr_settings.json').read_text('utf-8-sig'));credential_fields=[]
def scan(value,path=''):
 if isinstance(value,dict):
  for key,item in value.items():
   field=(path+'.'+key).lstrip('.')
   if re.search(r'(api.?key|token|password|secret)$',key,re.I) and isinstance(item,str) and item.strip():credential_fields.append(field)
   scan(item,field)
 elif isinstance(value,list):
  for i,item in enumerate(value):scan(item,f'{path}[{i}]')
scan(settings);assert not credential_fields,credential_fields
result=dict(passed=True,package_files=len(actual),collect_entries=len(toc),source_hash_differences=changed,package_hash_differences=package_changed,missing=missing,extra_files=sorted(runtime_files),runtime_generated_files=runtime_files,unexpected_files=[],links_checked=links,broken_links=broken,protected_unchanged=True,credential_findings=0,seconds=time.monotonic()-started)
(evidence/'delivery-verification.json').write_text(json.dumps(result,indent=2),'utf8')
assert (evidence/'delivery-verification.json').is_file()
print(result,flush=True)
