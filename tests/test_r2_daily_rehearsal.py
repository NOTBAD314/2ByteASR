"""Only tiny, inert Windows samples under the controller's private rehearsal root."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import studio_daily_rehearsal as daily


pytestmark = pytest.mark.skipif(sys.platform != 'win32', reason='Windows rename, cmd and file lock semantics')


def execute_rollback(run, *, success=True):
    result = subprocess.run([os.environ['COMSPEC'], '/d', '/c', 'rollback.cmd'],
                            cwd=run.release, capture_output=True, timeout=20)
    assert (result.returncode == 0) == success, result.stderr


def assert_restored(run, before):
    p = run.paths
    assert daily.manifest(p['live']) == daily.manifest(p['backup']) == before['files']
    assert not p['live'].samefile(p['backup'])
    assert {k: p[k].read_bytes() for k in ('current', 'exe', 'bat')} == before['originals']
    assert json.loads((run.release / 'phase.json').read_bytes())['phase'] == 'restored'


@pytest.fixture
def sample():
    run = daily.synthetic()
    p = run.paths
    return run, dict(files=daily.manifest(p['live']), originals={k: p[k].read_bytes()
                                                               for k in ('current', 'exe', 'bat')})


def test_promote_finalize_then_double_click_rollback_twice(sample):
    run, before = sample
    p = run.paths
    new = daily.manifest(p['stage'])
    seal = run.run()
    assert daily.sha(run.release / 'identity.json') == seal
    assert json.loads((run.release / 'identity.json').read_bytes())['synthetic'] is True
    assert not any((run.release / f'{key}.json').exists() for key in ('exe', 'bat'))
    assert p['current'].read_bytes() == p['candidate'].read_bytes()
    assert daily.manifest(p['live']) == new
    execute_rollback(run)
    assert_restored(run, before)
    assert daily.manifest(p['retired']) == new
    execute_rollback(run)
    assert_restored(run, before)
    with pytest.raises(RuntimeError, match='already used'):
        run.run()


@pytest.mark.parametrize('phase', ['held', 'promoted', 'finalizing', 'finalized', 'retired', 'reinstated'])
def test_real_process_exit_on_both_sides_of_the_renames(sample, phase):
    run, before = sample
    # os._exit skips finally blocks, so the next process must recover the lock and the directories.
    script = """
import os, sys
sys.path.insert(0, sys.argv[1])
from scripts import studio_daily_rehearsal as daily
real_step = daily.Rehearsal.step
def crash(self, phase):
    real_step(self, phase)
    if phase == sys.argv[3]:
        os._exit(73)
daily.Rehearsal.step = crash
run = daily.Rehearsal(sys.argv[2])
run.restore(run.run())
"""
    result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(Path(__file__).resolve().parents[1]),
                             run.token, phase], timeout=30, capture_output=True)
    assert result.returncode == 73, result.stderr
    assert json.loads((run.release / 'phase.json').read_bytes())['phase'] == phase
    execute_rollback(run)
    assert_restored(run, before)


def test_restore_recopies_missing_predecessor_and_retains_backup(sample):
    run, before = sample
    seal = run.run()
    run.paths['held'].rename(run.root / 'tmp/lost-predecessor')
    run.restore(seal)
    run.restore(seal)
    assert_restored(run, before)


@pytest.mark.parametrize('target', ['current', 'exe', 'bat', 'backup', 'identity.json', 'new-files.json',
                                    'old-pointer.json', 'held'])
def test_foreign_changes_cannot_be_overwritten(sample, target):
    run, _ = sample
    seal = run.run()
    p = run.paths
    path = p.get(target, run.release / target)
    if path.is_dir():
        path /= 'native/twobyte-document.exe'
    path.write_bytes(b'foreign change')
    with pytest.raises(RuntimeError):
        run.restore(seal)
    assert path.read_bytes() == b'foreign change'
    assert (p['live'] / daily.GUI).read_bytes() == b'synthetic-stage'
    assert not p['retired'].exists()


def test_no_pointer_copy_fallback_after_replace_failure(sample, monkeypatch):
    run, before = sample
    original = Path.replace

    def refused(path, destination):
        if destination == run.paths['current']:
            raise PermissionError('busy pointer')
        return original(path, destination)

    monkeypatch.setattr(Path, 'replace', refused)
    with pytest.raises(PermissionError, match='busy pointer'):
        run.run()
    assert_restored(run, before)


def test_refuse_foreign_roots_linked_files_and_second_controller(sample, monkeypatch):
    run, before = sample
    for token in [str(run.root), '..', 'dist', '../' + run.token, 'g' * 32]:
        with pytest.raises(RuntimeError):
            daily.Rehearsal(token)
    with run.locked():
        with pytest.raises(OSError):
            run.run()
    p = run.paths
    alias = p['stage'] / 'alias'
    try:
        alias.hardlink_to(p['current'])
    except PermissionError:
        # Some Windows sandboxes deny even an alias between two files in this same mock checkout.
        alias.write_bytes(b'sample')
        original = Path.lstat

        def linked(path):
            info = original(path)
            if path == alias:
                return SimpleNamespace(st_file_attributes=info.st_file_attributes, st_mode=info.st_mode, st_nlink=2)
            return info

        monkeypatch.setattr(Path, 'lstat', linked)
    with pytest.raises(RuntimeError, match='Linked'):
        run.run()
    assert daily.manifest(p['live']) == before['files']


def test_reject_stale_build_and_running_task(sample, monkeypatch):
    run, before = sample
    p = run.paths
    with monkeypatch.context() as patch:
        task = SimpleNamespace(pid=123456, exe=lambda: str(p['stage'] / 'native/twobyte-document.exe'))
        patch.setattr(daily.psutil, 'process_iter', lambda fields: [task])
        with pytest.raises(RuntimeError, match='still running'):
            run.run()
    p['candidate'].write_bytes(p['current'].read_bytes())
    with pytest.raises(RuntimeError, match='mismatch'):
        run.run()
    assert daily.manifest(p['live']) == before['files']
    assert not p['held'].exists()


def test_reject_changed_worker_despite_identical_gui(sample):
    run, before = sample
    p = run.paths
    expected = {k: daily.sha(p[k]) for k in ('current', 'candidate', 'exe', 'bat')}
    expected.update(old=hashlib.sha256(before['files']).hexdigest(),
                    new=hashlib.sha256(daily.manifest(p['stage'])).hexdigest())
    (p['stage'] / 'native/twobyte-document.exe').write_bytes(b'other worker')
    with pytest.raises(RuntimeError, match='Input hashes'):
        run.run(lambda *_: pytest.fail('must not probe'), expected)
    assert daily.manifest(p['live']) == before['files']
    assert not p['held'].exists()


def test_rehearsal_preserves_system_drive_without_inheriting_profile(tmp_path, monkeypatch):
    from scripts.verify_studio_daily_rehearsal import environment
    monkeypatch.delenv('SYSTEMDRIVE', raising=False)
    monkeypatch.setenv('TWOBYTEASR_RC1_AUDIT_ROOT', 'excluded')
    env = environment(tmp_path, tmp_path, 'unified-work')
    assert env['SYSTEMDRIVE'] == Path(env['SYSTEMROOT']).drive
    assert env['SYSTEMDRIVE'] and Path(env['USERPROFILE']).parent == tmp_path
    assert 'TWOBYTEASR_RC1_AUDIT_ROOT' not in env
