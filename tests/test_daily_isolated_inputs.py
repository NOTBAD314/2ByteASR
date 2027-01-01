"""Daily build and runtime contracts on synthetic trees, without starting a build."""
import hashlib
import json
import os
from types import SimpleNamespace
from pathlib import Path

import pytest
from tests.test_r2_daily_entry import daily as private_daily

from scripts import build_unified_candidate as builder
from scripts import studio_daily_entry as daily
from scripts import studio_worker_identity as workers


def test_daily_spec_dependencies_and_fenced_child(tmp_path, monkeypatch):
    text = (builder.TREE / builder.SPEC).read_text("utf8")
    spec = builder.candidate_spec(text, daily=True)
    compile(spec, "<daily-spec>", "exec")
    for path in [workers.TEMPO_SOURCE, *map(workers.bundled, workers.TEMPO),
                 "regex._regex", "sensevoice_worker.py", "quick_start.py"]:
        assert path in spec
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    home = tmp_path / "tmp/rust7/runs" / ("c" * 32)
    home.mkdir(parents=True)
    with pytest.raises(ValueError):
        builder.build_paths(home, "daily")
    (home / f"roots-{os.getpid()}.json").write_text("[]")
    target, work, stage = builder.build_paths(home, "daily")
    assert target.parents[2] == home and stage.parents[1] == home
    assert work == stage.parents[1] / "tmp/rust7" / work.name
    for name in ("pyi", "out", "build", "temp"):
        assert (work / name).resolve().is_relative_to(home)
    with pytest.raises(ValueError):
        builder.build_paths(home, "../dist")
    with pytest.raises(ValueError):
        builder.build_paths(tmp_path, "daily")
    assert "json.dumps(DEFAULT_SETTINGS" in spec
    assert "defaults_dir = defaults_path(ROOT," in spec
    assert "defaults_dir = ROOT / 'tmp'" not in spec
    with pytest.raises(ValueError):
        builder.defaults_path(stage, home)
    work.mkdir(parents=True)
    with pytest.raises(ValueError):
        builder.defaults_path(stage, work)
    (work / f"roots-{os.getpid()}.json").write_text("[]")
    assert builder.defaults_path(stage, work) == work / "frozen-defaults"
    with pytest.raises(FileExistsError):
        builder.build_paths(home, "daily")


def _folder(root):
    app = root / "dist/2ByteASR"
    commit, tree = "b" * 40, "c" * 40
    hashes = {}
    for name in [*map(workers.bundled, workers.NATIVE), workers.TEMPO_SOURCE,
                 "twobyteasr/projects/project_fields.json", "sensevoice_worker.py", "rust-render/snapshot.py",
                 "scripts/studio_audit_worker.py", "scripts/candidate_guard/sitecustomize.py", "scripts/studio_daily_entry.py",
                 "scripts/unified_sandbox.py", "scripts/unified_candidate_entry.py"]:
        path = app / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(name.encode())
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    pins = {name: dict(commit=commit, tree=tree, role=role, version="1") for name, role in workers.ROLES.items()}
    body = json.dumps(dict(build_channel="studio-2-daily-rc", git_dirty=False, studio_core=hashes,
                           studio_workers=pins, git_sha=commit, studio_tree=tree)).encode()
    (app / "2byteasr_build.json").write_bytes(body)
    (root / "sources").mkdir()
    (root / "sources/CURRENT.json").write_text("{}")
    return app, (commit, tree, hashlib.sha256(body).hexdigest())


@pytest.mark.parametrize("changed", ["commit", "directory", "unmarked", "stamp", "audit", "regular",
                                      *map(workers.bundled, workers.NATIVE), workers.TEMPO_SOURCE, "sensevoice_worker.py"])
def test_daily_bootstrap_preserves_separate_profiles(tmp_path, monkeypatch, changed):
    from scripts import unified_sandbox as sandbox
    from twobyteasr.system import studio_mode
    app, expected = _folder(tmp_path)
    env = {}
    monkeypatch.setattr(daily, "os", SimpleNamespace(environ=env, pathsep=os.pathsep))
    monkeypatch.setattr(daily, "sys", SimpleNamespace(frozen=True, executable=str(app / "2ByteASR.exe")))
    called = []
    monkeypatch.setattr(studio_mode, "activate_daily", lambda path: called.append(("daily", path)))
    for key in ("ROOT", "TREE", "BASE", "TRIAL"):
        monkeypatch.setattr(sandbox, key, getattr(sandbox, key))
    monkeypatch.setattr(sandbox, "install", lambda path: called.append(("trial", path)))
    if changed == "directory":
        (tmp_path / "sources/CURRENT.json").unlink()
    elif changed == "commit":
        expected = ("d" * 40, *expected[1:])
    elif changed == "stamp":
        path = app / "2byteasr_build.json"
        path.write_bytes(path.read_bytes() + b" ")
    elif changed in ("audit", "unmarked"):
        home = tmp_path / "tmp/rust7/check"
        home.mkdir(parents=True)
        env["TWOBYTEASR_RC1_AUDIT_ROOT"] = str(home)
        if changed == "audit":
            (home / ".rc1-verification").write_bytes(b"isolated")
            daily.activate(expected=expected)
            assert called == [("trial", home)]
            daily.install_worker(app)
            assert called == [("trial", home)] * 2
            assert env["PYTHONPATH"].split(os.pathsep)[0] == str(app / "scripts/candidate_guard")
            env["TWOBYTE_UNIFIED_HOME"] = str(tmp_path)
            with pytest.raises((RuntimeError, ValueError)):
                daily.install_worker(app)
            env["TWOBYTE_UNIFIED_HOME"] = str(home)
            assert Path(env["TWOBYTE_UNIFIED_HOME"]) == home
            return
    elif changed == "regular":
        daily.activate(expected=expected)
        assert called == [("daily", app)]
        assert "TWOBYTE_UNIFIED_HOME" not in env
        return
    else:
        (app / changed).write_bytes(b"wrong file")
    with pytest.raises((RuntimeError, ValueError)):
        daily.activate(expected=expected)
    assert not called


def test_private_worker_command_and_identity(tmp_path, monkeypatch):
    from scripts import studio_audit_worker
    from twobyteasr.system import processes

    app = tmp_path / "2ByteASR"
    runner = app / "scripts/studio_audit_worker.py"
    runner.parent.mkdir(parents=True)
    runner.write_bytes(b"# fixture")
    worker = app / "sensevoice_worker.py"
    worker.write_bytes(b"# fixture worker")
    info = {"studio_core": {worker.name: hashlib.sha256(worker.read_bytes()).hexdigest()}}
    assert studio_audit_worker.target(app, worker, info) == worker
    with pytest.raises(ValueError):
        studio_audit_worker.target(app, tmp_path / worker.name, info)
    worker.write_bytes(b"changed")
    with pytest.raises(ValueError):
        studio_audit_worker.target(app, worker, info)
    monkeypatch.setattr(processes, "sys", SimpleNamespace(frozen=True, executable=str(app / "2ByteASR.exe")))
    monkeypatch.setenv("TWOBYTEASR_RC1_AUDIT_ROOT", str(tmp_path))
    command = ["python.exe", "-I", "-B", "-X", "utf8", str(worker)]
    # The audit bootstrap only runs in a marked, unified profile. Neither
    # marker by itself should redirect a normal daily Python worker.
    monkeypatch.delenv("TWOBYTE_UNIFIED_HOME", raising=False)
    assert processes.canonical_subprocess_command(command) == command
    monkeypatch.setenv("TWOBYTE_UNIFIED_HOME", str(tmp_path))
    assert processes.canonical_subprocess_command(command) == [*command[:-1], str(runner), str(worker)]
    with pytest.raises(PermissionError):
        processes.canonical_subprocess_command([*command[:-1], str(tmp_path / worker.name)])
    monkeypatch.delenv("TWOBYTEASR_RC1_AUDIT_ROOT")
    assert processes.canonical_subprocess_command(command) == command


def test_rust_migration_in_private_daily(private_daily, tmp_path, monkeypatch):
    daily = private_daily
    # The daily bootstrap must begin without a trial mode. Once it has
    # selected the test profile, keep the child fence for the real worker.
    from tests.test_r2_daily_entry import test_legacy_opens_as_a_copy_and_only_that_copy_can_be_saved
    from twobyteasr.system import studio_mode
    assert studio_mode.daily() and not studio_mode.isolated()
    home = next(p for p in tmp_path.parents if (p / f"roots-{os.getpid()}.json").is_file())
    assert daily.resolve().is_relative_to(home)
    monkeypatch.setenv("TWOBYTE_UNIFIED_HOME", str(home))
    assert studio_mode.daily() and not studio_mode.isolated()
    test_legacy_opens_as_a_copy_and_only_that_copy_can_be_saved(tmp_path, monkeypatch, daily)



def test_source_probe_and_external_daily_worker_select_their_own_fences(tmp_path):
    from twobyteasr.system import processes
    tree = Path(processes.__file__).resolve().parents[2]
    env = dict(TWOBYTE_UNIFIED_HOME=str(tmp_path), TWOBYTEASR_RC1_AUDIT_ROOT=str(tmp_path))
    source = processes.sanitized_child_environment(env)
    assert Path(source["PYTHONPATH"].split(os.pathsep)[0]) == tree/"scripts/unified_guard"
    with pytest.raises(PermissionError, match="Missing private audit guard"):
        processes.sanitized_child_environment(dict(env, TWOBYTE_STUDIO_AUDIT_APP=str(tmp_path)))
