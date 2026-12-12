"""Build the puppet core pack: the separately downloaded engine for puppet animation.

    python -X utf8 scripts/build_puppet_pack.py --out <folder>

Writes two files into <folder>:
  puppet-core-pack-<version>.zip   manifest.json, package.json, every file of puppet/engine/ (the
                                   engine's .ts, the vendored packages' .js / .mjs, their LICENSE
                                   files, vendor/README.md), and LICENSES/: GPL-3.0.txt (the
                                   repository's LICENSE), delaunator.txt, constrainautor.txt and
                                   robust-predicates.txt (copies of the vendored LICENSE files) and
                                   fdlibm.txt (the notice engine/det.ts carries for its sin / cos)
  optional_components.local.json   a lock override for puppet-core-pack only, pointing at that zip

A file under puppet/engine/ of any other kind, another Markdown file included, stops the build, so
nothing the engine imports can be left out silently and no stray note ships; puppet/tests/ (tests and
fixtures) is never packed.

The version comes from puppet/engine/version.ts and must be three numbers
(1.2.3).  Files are packed byte for byte as they are on disk; package.json
({"license", "name", "private", "type": "module", "version"}) is generated so the
engine never depends on Node's module-type detection or on a package.json above
the install folder.  Members are in path order with a fixed 1980-01-01 time and
fixed attributes, stored without compression, so the same sources give the same
zip whichever Python (and zlib) builds it.  The lock's entry_sha256 is the hash
of the entry bytes that were packed.  The last line on stdout is {"archive",
"size", "sha256"} as JSON.  The pack never ships inside the installer.  No
dependencies.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'puppet' / 'engine'
COMPONENT_ID = 'puppet-core-pack'
TITLE = '木偶动画核心包'
SUMMARY = '给立绘放图钉、让头发和衣摆摆动，以及骨骼与参数变形用的引擎和编辑器'
LICENSE_ID = 'GPL-3.0-only'
ENTRY = 'engine/index.ts'
LOCK_NAME = 'optional_components.local.json'
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
UNIX_SYSTEM = 3
FILE_ATTRIBUTES = 0o100644 << 16  # a regular rw-r--r-- file on every build machine
_VERSION = re.compile(r"^export const ENGINE_VERSION = '([^']+)';", re.M)
PACKED_SUFFIXES = ('.ts', '.js', '.mjs')  # and files named LICENSE
PACKED_DOCUMENTS = ('vendor/README.md',)   # the only Markdown packed: what is vendored, from where
THIRD_PARTY_LICENSES = {'delaunator': 'vendor/delaunator/LICENSE', 'constrainautor': 'vendor/constrainautor/LICENSE',
                        'robust-predicates': 'vendor/robust-predicates/LICENSE'}
FDLIBM_FIRST = 'Copyright (C) 1993 by Sun Microsystems, Inc.'
FDLIBM_LAST = 'this notice is preserved.'
_THREE_NUMBERS = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')  # it names the zip and the install folder


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def engine_version() -> str:
    found = _VERSION.search((ENGINE / 'version.ts').read_text(encoding='utf-8'))
    if not found:
        raise SystemExit("puppet/engine/version.ts 里找不到 export const ENGINE_VERSION = '…';")
    if not _THREE_NUMBERS.fullmatch(found.group(1)):
        raise SystemExit(f'puppet/engine/version.ts 的 ENGINE_VERSION 要写成三段数字（如 0.1.0），现在是 {found.group(1)!r}')
    return found.group(1)


def package_json(version: str) -> bytes:
    """The pack's own package.json: the engine loads as ES modules whatever sits above the install folder."""
    package = {'license': LICENSE_ID, 'name': COMPONENT_ID, 'private': True, 'type': 'module', 'version': version}
    return (json.dumps(package, indent=2, sort_keys=True) + '\n').encode('utf-8')


def fdlibm_notice() -> bytes:
    """The fdlibm copyright notice from the header comment of engine/det.ts, without the comment marks."""
    lines = [line.lstrip('/').strip() for line in (ENGINE / 'det.ts').read_text(encoding='utf-8').splitlines()]
    first = next((i for i, line in enumerate(lines) if line.startswith(FDLIBM_FIRST)), None)
    last = next((i for i, line in enumerate(lines) if first is not None and i >= first and line.endswith(FDLIBM_LAST)), None)
    if first is None or last is None:
        raise SystemExit(f'puppet/engine/det.ts 的开头注释里找不到 fdlibm 的版权声明（{FDLIBM_FIRST} … {FDLIBM_LAST}）')
    return ('\n'.join(lines[first:last + 1]) + '\n').encode('utf-8')


def engine_files() -> dict[str, bytes]:
    """Every file of puppet/engine/, by its path inside the zip; another kind of file stops the build."""
    members, strange = {}, []
    for path in sorted(ENGINE.rglob('*')):
        if not path.is_file():
            continue
        name = path.relative_to(ENGINE).as_posix()
        if path.suffix in PACKED_SUFFIXES or path.name == 'LICENSE' or name in PACKED_DOCUMENTS:
            members['engine/' + name] = path.read_bytes()
        else:
            strange.append(name)
    if strange:
        raise SystemExit('puppet/engine/ 里有核心包不认识的文件，请移走或在 build_puppet_pack.py 里登记：'
                         + ', '.join(strange))
    return members


def pack_members(version: str) -> dict[str, bytes]:
    """Path inside the zip -> bytes, everything except manifest.json."""
    members = engine_files()
    members['LICENSES/GPL-3.0.txt'] = (ROOT / 'LICENSE').read_bytes()
    for name, vendored in THIRD_PARTY_LICENSES.items():
        members[f'LICENSES/{name}.txt'] = (ENGINE / vendored).read_bytes()
    members['LICENSES/fdlibm.txt'] = fdlibm_notice()
    members['package.json'] = package_json(version)
    return members


def archive_bytes(version: str, members: dict[str, bytes]) -> bytes:
    manifest = {'id': COMPONENT_ID, 'version': version,
                'files': [{'path': path, 'sha256': sha256(data), 'size': len(data)}
                          for path, data in sorted(members.items())]}
    entries = {**members, 'manifest.json': (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as pack:
        for path in sorted(entries):
            info = zipfile.ZipInfo(path, FIXED_TIME)
            info.create_system = UNIX_SYSTEM
            info.external_attr = FILE_ATTRIBUTES
            info.compress_type = zipfile.ZIP_STORED
            pack.writestr(info, entries[path], compress_type=zipfile.ZIP_STORED)
    return buffer.getvalue()


def build(out: Path) -> dict:
    version = engine_version()
    members = pack_members(version)
    data = archive_bytes(version, members)
    out = Path(os.path.abspath(out))
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f'{COMPONENT_ID}-{version}.zip'
    archive.write_bytes(data)
    lock = {COMPONENT_ID: {
        'title': TITLE,
        'summary': SUMMARY,
        'version': version,
        'license': LICENSE_ID,
        'entry': ENTRY,
        'entry_sha256': sha256(members[ENTRY]),
        'archive': {'file': archive.name, 'sha256': sha256(data), 'size': len(data), 'sources': [str(archive)]},
    }}
    lock_path = out / LOCK_NAME
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    return {'archive': str(archive), 'size': len(data), 'sha256': sha256(data), 'lock': str(lock_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', required=True, type=Path, help='folder for the zip and the lock override')
    args = parser.parse_args(argv)
    result = build(args.out)
    print(f"lock override: {result['lock']}")
    print(json.dumps({key: result[key] for key in ('archive', 'size', 'sha256')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
