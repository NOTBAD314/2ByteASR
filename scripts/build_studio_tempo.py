# SPDX-License-Identifier: GPL-3.0-only
"""Build or check only the optional numerical tempo library. No external crates."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'native/tb_tempo/src/lib.rs'
ABI = 0x00010001
HOST = 'x86_64-pc-windows-msvc'


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    output = SOURCE.parents[1] / 'artifacts'
    lib = output / 'tb_tempo.dll'
    meta = lib.with_suffix('.json')
    if args.check:
        record = json.loads(meta.read_bytes())
        if (record.get('abi') != ABI or record.get('host') != HOST
                or record.get('source') != fingerprint(SOURCE) or record.get('binary') != fingerprint(lib)):
            raise SystemExit('Tempo library or source does not match the manifest')
        print(lib, record['binary'])
        return
    rustc = shutil.which('rustc')
    if not rustc or os.name != 'nt':
        raise SystemExit('This optional build needs the existing Windows x64 MSVC Rust toolchain')
    if lib.exists() or meta.exists():
        raise SystemExit('Use --check for existing artifacts or choose a clean build directory')
    host = subprocess.check_output([rustc, '-vV'], timeout=15, text=True)
    if 'host: ' + HOST not in host:
        raise SystemExit('Expected ' + HOST)
    output.mkdir(parents=True, exist_ok=True)
    original = SOURCE.read_bytes()
    initial_sha = hashlib.sha256(original).hexdigest()
    command = [rustc, '--edition=2021', '--crate-name', 'tb_tempo', '--target', HOST,
               '-C', 'opt-level=3', '-C', 'codegen-units=1', '-C', 'panic=unwind',
               '-D', 'warnings']
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        tmp = Path(tmp)
        snapshot = tmp / 'lib.rs'
        snapshot.write_bytes(original)
        command.append(str(snapshot))
        test = tmp / 'tempo_tests.exe'
        subprocess.run([*command, '--test', '-o', str(test)], cwd=tmp, timeout=90, check=True)
        subprocess.run([str(test), '--test-threads=1'], cwd=tmp, timeout=60, check=True)
        binary = tmp / lib.name
        subprocess.run([*command, '--crate-type=cdylib', '-o', str(binary)], cwd=tmp, timeout=90, check=True)
        if fingerprint(SOURCE) != initial_sha or fingerprint(snapshot) != initial_sha:
            raise SystemExit('Tempo source changed during the build')
        record = dict(abi=ABI, host=HOST, compiler=host.splitlines()[0], source=initial_sha,
                      binary=fingerprint(binary))
        index = tmp / meta.name
        index.write_text(json.dumps(record, indent=2) + '\n', 'utf8')
        # On Windows rename refuses an existing destination. Readers reject
        # both incomplete and mismatched pairs, using Python if absent.
        binary.rename(lib)
        index.rename(meta)
        print(lib, record['binary'])


if __name__ == '__main__':
    build()
