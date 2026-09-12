"""Build a complete, new onedir without touching the default launcher."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import time

root = Path(__file__).resolve().parents[2]
base = Path(__file__).resolve().parent
dist = root / 'dist/motion-selection-20260912-r1'
work = base / 'build-work-r1'
metadata = base / 'build-metadata-r1/2byteasr_build.json'
if dist.exists() or work.exists():
    raise RuntimeError('A new build directory is required; existing output is preserved')
sys.path.insert(0, str(root))
from twobyteasr.build_identity import write_build_metadata
identity = write_build_metadata(root, metadata, channel='acceptance-motion-selection')
protected = [p for p in (root/'2ByteASR.exe', root/'dist/2ByteASR/2ByteASR.exe',
    root/'docs/reports/archive/2026-09-12-cli-playhead-html/README.md') if p.is_file()]
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
before = {str(p): digest(p) for p in protected}
env = os.environ.copy()
env['TWOBYTEASR_BUILD_METADATA'] = str(metadata)
env['PYINSTALLER_CONFIG_DIR'] = str(base/'pyinstaller-cache-r1')
command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--distpath', str(dist),
    '--workpath', str(work), str(root/'packaging/2byteasr_main.spec')]
print(json.dumps({'building': str(dist), 'identity': identity}, ensure_ascii=False), flush=True)
started = time.perf_counter()
with (base/'build-r1.log').open('w', encoding='utf8') as log:
    completed = subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
exe = dist/'2ByteASR/2ByteASR.exe'
unchanged = {path: Path(path).is_file() and digest(Path(path)) == value for path, value in before.items()}
result = {'command': command, 'exit_code': completed.returncode, 'seconds': time.perf_counter()-started,
    'exe': str(exe), 'identity': identity, 'protected_before': before, 'protected_unchanged': unchanged,
    'passed': completed.returncode == 0 and exe.is_file() and all(unchanged.values())}
if exe.is_file():
    result.update(exe_sha256=digest(exe), exe_bytes=exe.stat().st_size)
(base/'build-r1-result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
print(json.dumps(result, ensure_ascii=False), flush=True)
raise SystemExit(0 if result['passed'] else 1)
