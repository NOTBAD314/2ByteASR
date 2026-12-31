"""Exercise the real distribution list and worker command, without building anything."""
import hashlib
from pathlib import Path
import sys

from twobyteasr.app import pairing_probe, pairing_guide_panel
from twobyteasr.diagnostics.build_identity import _is_source_file

ROOT = Path(__file__).resolve().parents[1]
RESOURCE = "twobyteasr/app/pairing_sample.wav"


def test_exact_resource_registration():
    from scripts import build_release, check_release_payload
    sha = hashlib.sha256((ROOT / RESOURCE).read_bytes()).hexdigest()
    assert sha == pairing_probe.SAMPLE
    assert _is_source_file(RESOURCE)
    assert build_release.PUBLIC_DIAGNOSTIC_AUDIO[RESOURCE] == sha
    assert check_release_payload.PUBLIC_RENDERER_AUDIO[RESOURCE] == sha
    spec = (ROOT / "packaging/2byteasr_main.spec").read_text(encoding="utf8")
    assert RESOURCE in spec and "twobyteasr/app" in spec


def test_external_interpreter_and_guard(monkeypatch, tmp_path):
    from twobyteasr.system import processes
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(processes, "main_python_executable", lambda *_: sys.executable)
    monkeypatch.setattr(sys, "_MEIPASS", str(ROOT), raising=False)
    # Simulate the registered guard location without executing the interpreter.
    monkeypatch.setenv("TWOBYTE_UNIFIED_HOME", str(tmp_path))
    monkeypatch.setattr(processes, "external_python_environment", lambda: {
        "TWOBYTE_UNIFIED_HOME": str(tmp_path), "PYTHONPATH": str(ROOT/"scripts/unified_guard")})
    command, env = pairing_guide_panel.probe_command(tmp_path, ["sensevoice"])
    expected = Path(sys.executable)
    if sys.platform == "win32":
        expected = expected.with_name("pythonw.exe")
    assert Path(command[0]) == expected and "-I" not in command
    assert "unified_guard" in env["PYTHONPATH"]
    assert command[-3] == "--panel"
    assert Path(command[-4]).samefile(ROOT / "twobyteasr/app/pairing_probe.py")
    assert command[-2:] == [str(tmp_path), "sensevoice"]


def test_probe_missing_runtime_and_unregistered_audio(monkeypatch, tmp_path):
    import pytest
    from scripts import build_release
    from twobyteasr.system import processes
    assert build_release.release_input_allowed(Path(RESOURCE))
    assert not build_release.release_input_allowed(Path("twobyteasr/app/unknown.wav"))
    monkeypatch.setattr(processes, "main_python_executable", lambda: "")
    with pytest.raises(FileNotFoundError):
        pairing_guide_panel.probe_command(tmp_path, ["paraformer"])
    monkeypatch.setattr(processes, "main_python_executable", lambda: sys.executable)
    monkeypatch.setattr(processes, "external_python_environment", lambda: {"TWOBYTE_UNIFIED_HOME": str(tmp_path)})
    with pytest.raises(RuntimeError):
        pairing_guide_panel.probe_command(tmp_path, ["paraformer"])
    monkeypatch.setattr(pairing_probe, "__file__", str(tmp_path / "pairing_probe.py"))
    (tmp_path / "pairing_sample.wav").write_bytes(b"wrong sample")
    with pytest.raises(ValueError, match="sample"):
        pairing_probe.sample()
