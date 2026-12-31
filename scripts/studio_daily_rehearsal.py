"""Windows-only, isolated daily swap rehearsal. No production switch and no GUI launcher.

Run with "synthetic", then run the printed rollback.cmd. For a frozen candidate use new(),
place independent copies under its root (see synthetic), and supply run(probe, expected).
expected pins both package_guard capture manifests, the launchers and both pointer bytes.
The caller must independently exercise both entries with a private profile, observe the
actual child images and await exit. A synthetic run never issues an acceptance receipt.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
from uuid import uuid4

import psutil


BASE = Path(__file__).resolve().parents[3] / 'tmp/studio2-r2/rehearsal'
GUI = '2ByteASR.exe'
BAT = '2ByteASR.bat'
BUILD = '2byteasr_build.json'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def safe(path):
    """Reject even a dangling junction and file aliases before touching a sample."""
    base = BASE.parents[2]
    require(path.is_relative_to(BASE) and '..' not in path.parts, 'Outside rehearsal')
    for part in path.relative_to(base).parts:
        base /= part
        try:
            info = base.lstat()
        except FileNotFoundError:
            continue
        require(not (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                and (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)),
                f'Linked or special path: {base}')
    return path


def sha(path):
    digest = hashlib.sha256()
    with safe(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode('utf8')


def publish(path, data, previous=None):
    """An interrupted replacement leaves either intact version, never a partial pointer."""
    temporary = safe(path.with_name(uuid4().hex + '.tmp'))
    with temporary.open('xb') as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    if previous is not None:
        require(sha(path) == previous, 'Pointer changed before replace')
    temporary.replace(safe(path))
    require(path.read_bytes() == data, 'Atomic write verification failed')


def replace_pointer(destination, template, before, after):
    data = safe(template).read_bytes()
    require(hashlib.sha256(data).hexdigest() == after, 'Pointer template changed')
    publish(destination, data, before)


def manifest(folder):
    """Same serialization as the previous daily's package_guard capture."""
    rows = []

    def visit(directory):
        # Check every directory chain once. Stat each file without following
        # links, then confirm the open handle and the name still agree.
        for path in safe(directory).iterdir():
            before = path.lstat()
            require(not before.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    f'Linked package path: {path}')
            if stat.S_ISDIR(before.st_mode):
                visit(path)
                continue
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, f'Linked or special file: {path}')
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                require(os.path.samestat(before, os.fstat(stream.fileno())), 'Replaced package file')
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            after = path.lstat()
            require(os.path.samestat(before, after) and after.st_nlink == 1
                    and before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns,
                    'Package file changed during verification')
            rows.append(dict(path=path.relative_to(folder).as_posix(), bytes=before.st_size, sha256=digest.hexdigest()))

    visit(folder)
    return encoded(sorted(rows, key=lambda item: item['path'].lower())).replace(b'\n', b'\r\n')


def check_package(folder, pointer):
    info = json.loads(safe(folder / BUILD).read_bytes())
    source = json.loads(safe(pointer).read_bytes())
    require(safe(folder / GUI).is_file() and info['git_dirty'] is False
            and info['git_sha'] == source['product_build_commit'] == source['head'] == source['accepted_source']['head']
            and all(info[key] == source[key] for key in ('source_sha256', 'source_file_count', 'build_channel')),
            'Package and pointer mismatch')
    return info['git_sha']


def idle(root):
    prefix = str(root).casefold() + os.sep
    for process in psutil.process_iter(['pid', 'name']):
        if process.pid == os.getpid():
            continue
        try:
            if (process.exe() or '').casefold().startswith(prefix):
                raise RuntimeError(f'Package still running: {process.pid}')
            if (process.info['name'] or '').lower() in ('python.exe', 'pythonw.exe', 'node.exe', 'ffmpeg.exe',
                                                        'ffprobe.exe', 'mpv.exe', '2byteasr.exe'):
                require(not any(prefix in arg.casefold() for arg in process.cmdline()), 'Package task still running')
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            require((process.info['name'] or '').casefold() != GUI.casefold(), 'Unidentified Studio process')


@dataclass(frozen=True)
class Rehearsal:
    token: str

    def __post_init__(self):
        require(os.name == 'nt' and re.fullmatch('[0-9a-f]{32}', self.token), 'Invalid rehearsal id')

    @property
    def root(self):
        return safe(BASE / self.token)

    @property
    def release(self):
        return safe(self.root / 'releases/rehearsal')

    @property
    def paths(self):
        return {k: safe(self.root / v) for k, v in dict(
            live='dist/2ByteASR', stage='tmp/stage/2ByteASR', held='tmp/direct-predecessor',
            backup='releases/rehearsal/previous-daily/2ByteASR', retired='releases/rehearsal/retired-candidate',
            current='sources/CURRENT.json', candidate='sources/candidate.json', exe=GUI, bat=BAT).items()}

    @classmethod
    def new(cls):
        run = cls(uuid4().hex)
        run.root.mkdir(parents=True, exist_ok=False)
        run.release.mkdir(parents=True)
        (run.root / 'sources').mkdir()
        (run.root / 'tmp').mkdir()
        (run.root / '.rehearsal').write_text(run.token, encoding='ascii')
        return run

    @contextmanager
    def locked(self):
        import msvcrt
        require(safe(self.root / '.rehearsal').read_text('ascii') == self.token, 'Not a rehearsal')
        with safe(self.root / '.daily.lock').open('a+b') as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    def step(self, phase):
        publish(self.release / 'phase.json', encoded(dict(run=self.token, phase=phase)))

    def _prepare(self, expected):
        p = self.paths
        require(not any(p[name].exists() for name in ('backup', 'retired', 'held'))
                and not (self.release / 'identity.json').exists(), 'Run already used')
        idle(self.root)
        pins = {name: sha(p[name]) for name in ('current', 'candidate', 'exe', 'bat')}
        for role, pointer, key in [('live', 'current', 'old'), ('stage', 'candidate', 'new')]:
            check_package(p[role], p[pointer])
            data = manifest(p[role])
            pins[key] = hashlib.sha256(data).hexdigest()
            publish(self.release / (key + '-files.json'), data)
            publish(self.release / (key + '-pointer.json'), p[pointer].read_bytes())
        require(pins['old'] != pins['new'] and pins['current'] != pins['candidate'], 'Identical inputs')
        if expected is not None:
            require(pins == expected, 'Input hashes differ from frozen samples')
        for key in ('live', 'stage'):
            with safe(p[key] / GUI).open('rb') as stream:
                if expected is None:
                    require(stream.read(32) == b'synthetic-' + key.encode(), 'Unpinned candidate')
                else:
                    require(stream.read(2) == b'MZ', 'Expected copied Windows executable')
        shutil.copytree(p['live'], p['backup'])
        self._check(p['backup'], pins['old'])
        pins.update(run=self.token, synthetic=expected is None, gui=sha(p['stage'] / GUI), live_id=p['live'].stat().st_ino,
                    stage_id=p['stage'].stat().st_ino)
        identity = self.release / 'identity.json'
        publish(identity, encoded(pins))
        seal = sha(identity)
        python, script = (str(Path(path).absolute()).replace('%', '%%') for path in (sys.executable, __file__))
        command = ('@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                   f'"{python}" -I -B -X utf8 "{script}" restore {self.token} {seal}\r\n'
                   'exit /b %errorlevel%\r\n')
        publish(self.release / 'rollback.cmd', command.encode('mbcs', errors='strict'))
        self.step('prepared')
        return seal

    @staticmethod
    def _check(folder, expected):
        require(hashlib.sha256(manifest(folder)).hexdigest() == expected, f'Package changed: {folder}')

    def _verify(self, seal):
        p = self.paths
        identity = self.release / 'identity.json'
        require(sha(identity) == seal, 'Identity changed')
        pins = json.loads(identity.read_bytes())
        require(pins['run'] == self.token, 'Wrong run')
        for key in ('exe', 'bat'):
            require(sha(p[key]) == pins[key], 'Root entry changed')
        for key, pointer in [('old', 'current'), ('new', 'candidate')]:
            require(sha(self.release / (key + '-pointer.json')) == pins[pointer]
                    and sha(self.release / (key + '-files.json')) == pins[key], 'Release records changed')
        self._check(p['backup'], pins['old'])
        return pins

    def run(self, probe=None, expected=None):
        """probe(entry, live_gui) must verify both real launch routes, including the observed image."""
        require((expected is None) == (probe is None), 'Both frozen hashes and entry probe are required')
        with self.locked():
            seal = self._prepare(expected)
            p = self.paths
            pins = self._verify(seal)
            self._check(p['live'], pins['old'])
            self._check(p['stage'], pins['new'])
            require(sha(p['current']) == pins['current'], 'Current pointer changed')
            idle(self.root)
            self.step('promoting')
            p['live'].rename(p['held'])
            try:
                self.step('held')
                p['stage'].rename(p['live'])
                self.step('promoted')
                self._check(p['live'], pins['new'])
                if probe is not None:
                    image = p['live'] / GUI
                    for key in ('exe', 'bat'):
                        result = probe(p[key], image)
                        require(result['entry'] == str(p[key]) and result['image'] == str(image)
                                and result['pid'] > 0 and result['sha256'] == pins['gui'] == sha(image)
                                and result['exit_code'] == 0 and result['edit_save_reopen'] is True,
                                f'Failed entry probe: {key}')
                        publish(self.release / (key + '.json'), encoded(result))
                self._verify(seal)
                self._check(p['live'], pins['new'])
                self._check(p['held'], pins['old'])
                idle(self.root)
                self.step('finalizing')
                replace_pointer(p['current'], self.release / 'new-pointer.json', pins['current'], pins['candidate'])
                self.step('finalized')
            except Exception:
                self._restore(seal)
                raise
            return seal

    def restore(self, seal):
        with self.locked():
            self._restore(seal)

    def _restore(self, seal):
        """Use physical directory identities to resume on either side of each interrupted rename."""
        p = self.paths
        pins = self._verify(seal)
        pointer = sha(p['current'])
        require(pointer in (pins['current'], pins['candidate']), 'Foreign pointer')
        live = p['live'].stat().st_ino if p['live'].exists() else None
        # A missing holding directory must not force us to move away the sole full backup.
        recovered = safe(self.release / 'recovery-id.json')
        old_ids = {pins['live_id']}
        if recovered.exists():
            old_ids.add(json.loads(recovered.read_bytes())['id'])
        require(live in old_ids or live in (None, pins['stage_id']), 'Foreign live directory')
        predecessor = p['held']
        if live not in old_ids:
            if predecessor.exists():
                require(predecessor.stat().st_ino == pins['live_id'], 'Foreign predecessor')
            else:
                predecessor = safe(self.root / 'tmp' / ('recovery-' + uuid4().hex))
                shutil.copytree(p['backup'], predecessor)
                publish(recovered, encoded(dict(id=predecessor.stat().st_ino)))
            self._check(predecessor, pins['old'])
        idle(self.root)
        require(sha(p['current']) == pointer, 'Pointer changed during recovery')
        if live == pins['stage_id']:
            require(not p['retired'].exists(), 'Retired slot occupied')
            self.step('retiring')
            p['live'].rename(p['retired'])
            self.step('retired')
        if live not in old_ids:
            predecessor.rename(p['live'])
            self.step('reinstated')
        self._check(p['live'], pins['old'])
        if pointer != pins['current']:
            replace_pointer(p['current'], self.release / 'old-pointer.json', pointer, pins['current'])
        require(sha(p['current']) == pins['current'], 'Restored pointer mismatch')
        self.step('restored')


def synthetic():
    run = Rehearsal.new()
    paths = run.paths
    for key in ('exe', 'bat'):
        paths[key].write_bytes(b'inert fixture')
    for folder, pointer in [('live', 'current'), ('stage', 'candidate')]:
        app = paths[folder]
        (app / 'native').mkdir(parents=True)
        (app / GUI).write_bytes(b'synthetic-' + folder.encode())
        (app / 'native/twobyte-document.exe').write_bytes(folder.encode())
        commit = hashlib.sha1(folder.encode()).hexdigest()
        common = dict(source_sha256=sha(app / GUI), source_file_count=2, build_channel='synthetic-' + folder)
        (app / BUILD).write_bytes(encoded(dict(git_sha=commit, git_dirty=False, **common)))
        paths[pointer].write_bytes(encoded(dict(product_build_commit=commit, head=commit,
                                                 accepted_source=dict(head=commit), **common)) + b'\r\n')
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('synthetic')
    restore = actions.add_parser('restore')
    restore.add_argument('token')
    restore.add_argument('seal')
    args = parser.parse_args()
    if args.action == 'synthetic':
        run = synthetic()
        run.run()
        print('Synthetic only. EXE and BAT acceptance pending. Rollback:', run.release / 'rollback.cmd')
    else:
        Rehearsal(args.token).restore(args.seal)
        print('Restored isolated rehearsal', args.token)


if __name__ == '__main__':
    main()
