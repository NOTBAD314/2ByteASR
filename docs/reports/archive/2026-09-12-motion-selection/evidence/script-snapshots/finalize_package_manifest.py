"""Hash the complete isolated bundle only after the performance window is released."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

root = Path(__file__).resolve().parents[2]
base = Path(__file__).resolve().parent
archive = root / 'docs/reports/archive/2026-09-12-motion-selection/evidence'
package = (root / 'dist/motion-selection-20260912-r1/2ByteASR').resolve(strict=True)
expected = (root / 'dist/motion-selection-20260912-r1').resolve(strict=True)
assert package.parent == expected and package.name == '2ByteASR'

def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()

rows = []
for path in sorted(package.rglob('*')):
    if not path.is_file():
        continue
    path.resolve(strict=True).relative_to(package)
    rows.append({'path': path.relative_to(package).as_posix(), 'bytes': path.stat().st_size,
                 'sha256': sha256(path)})
manifest = {'generated_utc': datetime.now(timezone.utc).isoformat(),
            'package': package.relative_to(root).as_posix(), 'file_count': len(rows),
            'total_bytes': sum(row['bytes'] for row in rows), 'files': rows}
manifest_path = archive / 'package-files.json'
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8')
build = json.loads((base / 'build-r1-result.json').read_text('utf8'))
protected = [{'path': Path(path).relative_to(root).as_posix(), 'before': old,
              'after': sha256(Path(path))} for path, old in build['protected_before'].items()]
assert all(row['before'] == row['after'] for row in protected)
exe_row = next(row for row in rows if row['path'] == '2ByteASR.exe')
assert exe_row['sha256'] == build['exe_sha256']
summary = {key: manifest[key] for key in ('generated_utc','package','file_count','total_bytes')}
summary.update({'manifest_file': manifest_path.name, 'manifest_sha256': sha256(manifest_path),
                'exe': exe_row, 'protected_files': protected, 'protected_unchanged': True,
                'default_launcher_replaced': False, 'push_performed': False})
(archive / 'package-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf8')
print(json.dumps(summary, ensure_ascii=True), flush=True)
