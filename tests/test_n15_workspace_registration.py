"""Registration checks only. The actual UI requires a dedicated private desktop."""
import hashlib
import sys
from types import SimpleNamespace

import pytest

from scripts import build_unified_candidate as builder
from scripts.unified_candidate_entry import configure
from twobyteasr.acceptance import studio_acceptance_audit as audit


MODULE = "twobyteasr.acceptance.n15_workspace_audit"


def test_daily_dependency():
    spec = builder.candidate_spec((builder.TREE / builder.SPEC).read_text("utf8"), daily=True)
    compile(spec, "<daily>", "exec", optimize=1)
    assert f'"{MODULE}"' in spec
    payload = builder.TREE / "twobyteasr/acceptance/n15_workspace_audit.py"
    compile(payload.read_bytes(), str(payload), "exec", optimize=1)
    assert hashlib.sha256(payload.read_bytes()).hexdigest() == "ff07f2f2a8e84765a21de203924a01ff0c00b113333de7ae0eb5dc30193925f7"


def test_unmarked_launch_does_not_enable_audit(tmp_path):
    env = {"TWOBYTEASR_ACCEPTANCE_SCENARIO": "n15-workspace", "TWOBYTEASR_ACCEPTANCE_DIR": str(tmp_path)}
    configure(env, tmp_path / "app", tmp_path / "owned")
    assert not any(k.startswith("TWOBYTEASR_ACCEPTANCE_") for k in env)


def test_private_route_rechecks_profile_before_loading(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setitem(sys.modules, MODULE, None)
    monkeypatch.setenv("TWOBYTEASR_ACCEPTANCE_SCENARIO", "n15-workspace")
    monkeypatch.delenv("TWOBYTEASR_ACCEPTANCE_DIR", raising=False)
    for entry in (audit.isolate_acceptance_settings, lambda: audit.start_acceptance(None)):
        with pytest.raises(ValueError):
            entry()
    root = tmp_path / "tmp/rust7/n15-fixture"
    root.mkdir(parents=True)
    project = root / "case.2byteproj"
    project.write_bytes(b"{}")
    monkeypatch.setenv("TWOBYTEASR_INVOKER_CWD", str(tmp_path))
    monkeypatch.setenv("TWOBYTEASR_STARTUP_PROJECT", str(project))
    monkeypatch.setenv("TWOBYTEASR_DISABLE_UPDATE_CHECK", "1")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    for key in ("TWOBYTE_UNIFIED_HOME", "TWOBYTEASR_RC1_AUDIT_ROOT", "TWOBYTEASR_ACCEPTANCE_DIR",
                "TWOBYTEASR_TEST_ROOT", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(root))
    (root / ".rc1-verification").write_bytes(b"isolated")
    with pytest.raises(ValueError):
        audit.isolate_acceptance_settings()
    (root / ".synthetic-n15").write_bytes(b"fixed synthetic Studio acceptance")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    with pytest.raises(ValueError):
        audit.start_acceptance(None)
    monkeypatch.setenv("APPDATA", str(root))
    window = object()
    stub = SimpleNamespace(prepare=lambda output: calls.append(output),
                           start=lambda w, output: calls.append((w, output)))
    monkeypatch.setitem(sys.modules, MODULE, stub)
    audit.isolate_acceptance_settings()
    audit.start_acceptance(window)
    (root / ".rc1-verification").write_bytes(b"invalid")
    with pytest.raises(ValueError):
        audit.start_acceptance(window)
    assert calls == [root, (window, root)]
