"""Classify inventoried leaf files; preserve evidence before proposing deletion."""
import collections,gzip,hashlib,json,os,re,shutil,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];TMP=ROOT/'tmp';OUT=Path(__file__).resolve().parent
inv=json.loads((OUT/'inventory.json').read_text('utf8'))
rows=[json.loads(line) for line in gzip.open(OUT/'inventory-files.jsonl.gz','rt',encoding='utf8')]
protected=[r['path'].casefold() for r in inv['protected_locations']]
preserve=('default-exe-20260911/previous-default-8f242df','pipeline-build/20260908-105337/first-verified-build','ui-recovery-exe/run-20260906-223429/previous-build','studio-audio-motion/media')
weights={'.tflite','.safetensors','.pt','.pth','.onnx','.ckpt','.gguf','.ggml','.h5','.hdf5'}
media={'.mp4','.mov','.mkv','.webm','.avi','.wav','.pcm','.f32','.s16le','.rgba','.bgra','.raw','.yuv'}
evidence={'.json','.jsonl','.log','.txt','.xml','.csv','.md','.srt','.ass','.2byteasr','.ini','.toml','.yaml','.yml'}
source={'.py','.js','.mjs','.cjs','.ts','.tsx','.html','.css','.ps1','.bat','.sh'}
archives={'.pkg','.pyz','.toc','.pack','.map','.crdownload','.pma','.pyd','.pyc','.dll','.exe','.zip','.7z'}
fonts={'.ttf','.otf','.woff','.woff2'}
def sha(path):
 d=hashlib.sha256()
 with path.open('rb') as f:
  for block in iter(lambda:f.read(4*1024*1024),b''):d.update(block)
 return d.hexdigest()
image_groups=collections.defaultdict(list)
for r in rows:
 p=Path(r['path'])
 if p.suffix.lower() in ('.png','.jpg','.jpeg','.webp'):image_groups[p.parent.as_posix()].append(r['path'])
keyframes=set()
for folder,names in image_groups.items():
 names.sort()
 # Preserve first/middle/last and every explicitly named failure/receipt image.
 if len(names)<=6:keyframes.update(names)
 else:keyframes.update(names[i] for i in sorted({0,1,len(names)//2,len(names)-2,len(names)-1}))
 keyframes.update(n for n in names if re.search(r'fail|error|contact|sheet|review|receipt',Path(n).name,re.I))
archive_root=ROOT/'docs/reports/archive/2026-09-12-storage-boundary-cli/evidence/cleanup'
archive_root.mkdir(parents=True,exist_ok=True)
compressed_dir=OUT/'preserved-large-evidence';compressed_dir.mkdir(exist_ok=True)
planned=[];kept=[];stats=collections.defaultdict(lambda:dict(files=0,bytes=0,allocated=0));packaged_evidence=[];started=time.monotonic()
for r in rows:
 rel=r['path'];low=rel.casefold();p=TMP/rel;parts=low.split('/');suffix=p.suffix.lower();category=None;reason=None
 if any(low==prefix or low.startswith(prefix+'/') for prefix in protected):reason='Git or virtual environment; excluded'
 elif any(low==prefix or low.startswith(prefix+'/') for prefix in preserve):reason='Existing backup package or media with unproven original source; preserved'
 elif suffix in weights or any(x in ('models','model-weights') for x in parts):reason='Model weights; explicitly protected'
 elif len(parts)==1 and suffix in media|{'.flv'}:reason='Root media of unproven provenance; preserved'
 elif any(x.startswith('puppeteer_dev_chrome_profile') or x in ('node_modules','.cache','cache','pycache','__pycache__') for x in parts):
  category='regenerable_cache'
  if suffix in evidence and r['bytes']<2_000_000 and not any(x.startswith('puppeteer_dev_chrome_profile') or x=='node_modules' for x in parts):category=None;reason='Cache metadata/receipt retained'
 elif any(re.search(r'^(?:build[-_](?:work|cache)|pyinstaller|pyi[-_](?:work|cache))',x) for x in parts):category='completed_build_work_cache'
 elif suffix in media:category='test_video_audio_raster'
 elif suffix in fonts:category='temporary_font_copy'
 elif suffix in evidence:
  if r['bytes']>=2_000_000:category='large_evidence_lossless_compressed'
  else:reason='Small log/JSON/prompt/receipt/project evidence retained'
 elif suffix in ('.png','.jpg','.jpeg','.webp'):
  if rel in keyframes:reason='Representative or failure image retained'
  else:category='duplicate_frame_matrix'
 elif suffix in source:reason='Audit scripts/author source retained'
 elif suffix in archives:category='build_or_download_intermediate'
 else:reason='Unclassified; preserved'
 if category:
  if category=='large_evidence_lossless_compressed':
   digest=sha(p);target=compressed_dir/(digest+'.gz')
   if not target.exists():
    with p.open('rb') as src,gzip.open(target,'wb',compresslevel=6) as dst:shutil.copyfileobj(src,dst)
   d=hashlib.sha256()
   with gzip.open(target,'rb') as f:
    for chunk in iter(lambda:f.read(4*1024*1024),b''):d.update(chunk)
   assert d.hexdigest()==digest
   packaged_evidence.append(dict(source=rel,source_bytes=r['bytes'],sha256=digest,preserved_path=str(target.relative_to(ROOT)),compressed_bytes=target.stat().st_size))
   r=dict(r,sha256=digest,preserved_path=str(target.relative_to(ROOT)))
  planned.append(dict(r,category=category));g=stats[category];g['files']+=1;g['bytes']+=r['bytes'];g['allocated']+=r['unique_allocation']
 else:kept.append(dict(path=rel,bytes=r['bytes'],reason=reason))
bydir=collections.defaultdict(lambda:dict(files=0,bytes=0,allocated=0))
for r in planned:
 g=bydir[r['path'].split('/')[0]];g['files']+=1;g['bytes']+=r['bytes'];g['allocated']+=r['unique_allocation']
with gzip.open(OUT/'delete-candidates.jsonl.gz','wt',encoding='utf8') as f:
 for row in planned:f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
with gzip.open(OUT/'keep-files.jsonl.gz','wt',encoding='utf8') as f:
 for row in kept:f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
summary=dict(root=str(ROOT),tmp=str(TMP),inventory_sha256=sha(OUT/'inventory.json'),candidate_manifest_sha256=sha(OUT/'delete-candidates.jsonl.gz'),before_logical_bytes=inv['logical_bytes'],before_allocated_bytes=inv['allocated_bytes'],delete_files=len(planned),delete_logical_bytes=sum(r['bytes'] for r in planned),delete_allocated_bytes=sum(r['unique_allocation'] for r in planned),keep_files=len(kept),keep_logical_bytes=sum(r['bytes'] for r in kept),compressed_evidence_bytes=sum(p.stat().st_size for p in compressed_dir.glob('*.gz')),categories=stats,directories=bydir,reparse_count=len(inv['reparse_points']),protected_locations=inv['protected_locations'],seconds=time.monotonic()-started)
(OUT/'cleanup-plan.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
(OUT/'preserved-large-evidence.json').write_text(json.dumps(packaged_evidence,ensure_ascii=False,indent=2),'utf8')
print(json.dumps({k:v for k,v in summary.items() if k not in ('directories','protected_locations')},ensure_ascii=False),flush=True)
