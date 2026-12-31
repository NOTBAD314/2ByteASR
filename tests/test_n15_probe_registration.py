"""Cold isolated roles use the packaged probe, never an arbitrary Python file."""
import hashlib
from pathlib import Path
import sys

import pytest

from scripts import studio_audit_worker as audit


def test_root_probe_identity_and_fixed_command(tmp_path, monkeypatch):
    from twobyteasr.system import processes
    app = tmp_path / 'app'
    (app/'scripts').mkdir(parents=True)
    runner = app/'scripts/studio_audit_worker.py'
    runner.write_bytes(Path(audit.__file__).read_bytes())
    probe = app/'environment_probe.py'
    source = audit.worker_source(Path(audit.__file__).resolve().parents[1], 'environment_probe')
    assert source.parent.name == 'twobyteasr'
    probe.write_bytes(source.read_bytes())
    info = {'studio_core': {probe.name: hashlib.sha256(source.read_bytes()).hexdigest()}}
    assert audit.target(app, probe, info) == probe
    for bad in (tmp_path/probe.name, app/'workers'/probe.name, app/'unknown.py', probe.with_suffix('.pyw')):
        with pytest.raises(ValueError):
            audit.target(app, bad, info)
    with pytest.raises(ValueError):
        audit.worker_source(app, '../environment_probe')
    with pytest.raises(ValueError):
        audit.target(app, probe, {'studio_core': {}})
    probe.write_bytes(b'changed')
    with pytest.raises(ValueError):
        audit.target(app, probe, info)
    if sys.platform == 'win32':
        cmd = ['python.exe','-I','-X','utf8',str(probe)]
        monkeypatch.setattr(sys,'executable',str(app/'2ByteASR.exe'))
        monkeypatch.setattr(sys,'frozen',True,raising=False)
        monkeypatch.setenv('TWOBYTEASR_RC1_AUDIT_ROOT',str(tmp_path))
        monkeypatch.setenv('TWOBYTE_UNIFIED_HOME',str(tmp_path))
        assert processes.canonical_subprocess_command(cmd) == cmd[:-1]+[str(runner),str(probe)]
        with pytest.raises(PermissionError):
            processes.canonical_subprocess_command(cmd[:-1]+[str(tmp_path/probe.name)])
        monkeypatch.delenv('TWOBYTEASR_RC1_AUDIT_ROOT')
        assert processes.canonical_subprocess_command(cmd) == cmd


def test_daily_build_child_gets_only_fresh_private_models(tmp_path, monkeypatch):
    from scripts import build_unified_candidate as builder
    stage, work = tmp_path/'sources/check', tmp_path/'tmp/rust7/check'
    stage.mkdir(parents=True)
    work.mkdir(parents=True)
    calls = []
    monkeypatch.setattr(builder.subprocess, 'run', lambda *a, **kw: calls.append(kw['env']))
    monkeypatch.setenv('2BYTEASR_MODEL_ROOT',str(tmp_path/'forbidden'))
    monkeypatch.setenv('TWOBYTEASR_MAIN_PYTHON','untrusted')
    with pytest.raises(ValueError):
        builder.prepare(stage, tmp_path/'wrong', {})
    assert not calls
    env = builder.prepare(stage, work, {})
    assert len(calls) == 1 and calls[0] is env
    assert 'TWOBYTEASR_MAIN_PYTHON' not in env
    models = Path(env['2BYTEASR_MODEL_ROOT'])
    assert models.parent == work == Path(env['TWOBYTE_UNIFIED_HOME'])
    assert models.resolve() == models and not list(models.iterdir())
    (models/'retained').write_bytes(b'original')
    with pytest.raises(ValueError):
        builder.prepare(stage, work, {})
    assert len(calls) == 1 and (models/'retained').read_bytes() == b'original'
    assert not (tmp_path/'forbidden').exists()


@pytest.mark.skipif(sys.platform != 'win32',reason='Windows account identity')
def test_role_keeps_same_operator_guard():
    from scripts.unified_sandbox import operator_data
    assert operator_data(isolated_role=True) == operator_data()
