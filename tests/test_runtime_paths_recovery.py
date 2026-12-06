"""Tests for runtime_paths.json auto-recovery, cross-drive discovery, and interactive recovery UI."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from twobyteasr import runtime_paths as rp


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    monkeypatch.delenv("TWOBYTEASR_TEST_ROOT", raising=False)
    monkeypatch.delenv(rp.MODEL_ROOT_ENV, raising=False)
    monkeypatch.delenv(rp.RUNTIME_ROOT_ENV, raising=False)
    monkeypatch.delenv(rp.INSTALL_ROOT_ENV, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv(rp.USER_DATA_ENV, str(tmp_path / "local" / "2ByteASR"))
    rp.reset_runtime_paths()
    yield
    rp.reset_runtime_paths()


def _write_lock(install_root: Path) -> None:
    install_root.mkdir(parents=True, exist_ok=True)
    lock = {
        "schema_version": 1,
        "models": {
            "moss": {"path": "models/MOSS-Transcribe-Diarize", "required_files": ["a.bin"]},
            "firered_aed": {"path": "models/FireRedASR2-AED", "required_files": ["b.bin"]},
        },
    }
    (install_root / "dependencies.lock.json").write_text(json.dumps(lock), encoding="utf-8")


def _populate_model(models_root: Path, folder: str, filename: str) -> Path:
    dest = models_root / folder
    dest.mkdir(parents=True, exist_ok=True)
    (dest / filename).write_bytes(b"weights")
    return dest


@pytest.mark.skipif(os.name != "nt", reason="program-folder default is Windows only")
def test_default_program_reinstall_falls_back_automatically(tmp_path):
    old_install = tmp_path / "DriveD" / "2ByteASR"
    new_install = tmp_path / "DriveE" / "2ByteASR"
    _write_lock(old_install)
    _write_lock(new_install)

    paths1 = rp.bootstrap_runtime_paths(install_root=old_install, persist=True)
    assert paths1.model_root == (old_install / "models").resolve()
    assert paths1.model_root_source == "default_program"

    # Simulate second launch: source must stay default_program, not become "persisted".
    os.environ.pop(rp.MODEL_ROOT_ENV, None)
    rp.reset_runtime_paths()
    paths2 = rp.bootstrap_runtime_paths(install_root=old_install, persist=True)
    assert paths2.model_root_source == "default_program"

    # Simulate removing old installation and reinstalling to DriveE.
    import shutil
    shutil.rmtree(old_install)
    os.environ.pop(rp.MODEL_ROOT_ENV, None)
    rp.reset_runtime_paths()

    recovered = rp.bootstrap_runtime_paths(install_root=new_install, persist=True)
    assert recovered.model_root == (new_install / "models").resolve()
    assert recovered.model_root_source == "default_program"
    assert "自动切换" in rp.consume_path_recovery_notice()


@pytest.mark.skipif(os.name != "nt", reason="program-folder default is Windows only")
def test_legacy_persisted_program_default_recovers_on_reinstall(tmp_path):
    old_install = tmp_path / "OldDrive" / "2ByteASR"
    new_install = tmp_path / "NewDrive" / "2ByteASR"
    _write_lock(new_install)

    data_root = rp.user_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / rp.RUNTIME_PATHS_FILENAME).write_text(
        json.dumps({
            "schema_version": 1,
            "install_root": str(old_install),
            "model_root": str(old_install / "models"),
            "model_root_source": "persisted",
            "runtime_root": str(old_install / "runtimes"),
            "runtime_root_source": "persisted",
        }),
        encoding="utf-8",
    )

    recovered = rp.bootstrap_runtime_paths(install_root=new_install, persist=True)
    assert recovered.model_root == (new_install / "models").resolve()
    assert recovered.model_root_source == "default_program"


def test_cross_drive_letter_shift_auto_recovers_models(tmp_path, monkeypatch):
    drive_e = tmp_path / "DriveE"
    drive_e.mkdir()
    new_install = tmp_path / "Program" / "2ByteASR"
    _write_lock(new_install)

    # User's models now live on DriveE under 2ByteASR/models.
    relocated_models = drive_e / "2ByteASR" / "models"
    _populate_model(relocated_models, "MOSS-Transcribe-Diarize", "a.bin")

    monkeypatch.setattr(rp, "_iter_local_drive_roots", lambda: [drive_e])

    data_root = rp.user_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    old_missing = Path(r"D:\2ByteASR\models") if os.name == "nt" else (tmp_path / "MissingD" / "2ByteASR" / "models")
    (data_root / rp.RUNTIME_PATHS_FILENAME).write_text(
        json.dumps({
            "schema_version": 1,
            "install_root": str(new_install),
            "model_root": str(old_missing),
            "model_root_source": "user_selected",
        }),
        encoding="utf-8",
    )

    paths = rp.bootstrap_runtime_paths(install_root=new_install, persist=True)
    assert paths.model_root == relocated_models.resolve()
    assert paths.model_root_source == "auto_recovered"
    assert str(old_missing) in paths.discovered_model_roots or len(paths.discovered_model_roots) >= 1
    notice = rp.consume_path_recovery_notice()
    assert str(relocated_models.resolve()) in notice
    assert "自动找回" in notice
    assert rp.consume_path_recovery_notice() == ""


def test_fresh_reinstall_discovers_models_on_other_drive(tmp_path, monkeypatch):
    drive_d = tmp_path / "DriveD"
    models = drive_d / "2ByteASR" / "models"
    _populate_model(models, "FireRedASR2-AED", "b.bin")
    new_install = tmp_path / "Program" / "2ByteASR"
    _write_lock(new_install)

    monkeypatch.setattr(rp, "_iter_local_drive_roots", lambda: [drive_d])
    paths = rp.bootstrap_runtime_paths(install_root=new_install, persist=True)
    assert paths.model_root == models.resolve()
    assert paths.model_root_source == "legacy_discovered"


def test_explicit_missing_root_raises_structured_error_and_preserves_file(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "_iter_local_drive_roots", lambda: [])
    install = tmp_path / "Program" / "2ByteASR"
    _write_lock(install)
    data_root = rp.user_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    cfg = data_root / rp.RUNTIME_PATHS_FILENAME
    missing = tmp_path / "UnpluggedDrive" / "MyModels"
    original = json.dumps({
        "schema_version": 1,
        "install_root": str(install),
        "model_root": str(missing),
        "model_root_source": "user_selected",
    }).encode("utf-8")
    cfg.write_bytes(original)

    with pytest.raises(rp.MissingModelRootError) as exc_info:
        rp.bootstrap_runtime_paths(install_root=install, persist=True)

    err = exc_info.value
    assert isinstance(err, rp.RuntimePathsError)
    assert err.config_path == cfg
    assert err.registered_model_root == missing
    assert str(cfg) in str(err)
    assert "不会重新下载" in str(err)
    assert cfg.read_bytes() == original


def test_corrupt_runtime_paths_backup_and_rebuild(tmp_path):
    install = tmp_path / "Program" / "2ByteASR"
    _write_lock(install)
    data_root = rp.user_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    cfg = data_root / rp.RUNTIME_PATHS_FILENAME
    cfg.write_text("{corrupt-json", encoding="utf-8")

    with pytest.raises(rp.CorruptRuntimePathsError) as exc_info:
        rp.bootstrap_runtime_paths(install_root=install, persist=True)
    assert exc_info.value.config_path == cfg
    assert cfg.read_text(encoding="utf-8") == "{corrupt-json"

    paths, backup = rp.backup_and_rebuild_runtime_paths(install_root=install, persist=True)
    assert backup is not None and backup.is_file()
    assert backup.read_text(encoding="utf-8") == "{corrupt-json"
    assert cfg.is_file()
    assert paths.model_root.is_dir()


def test_deep_scan_finds_nested_models_and_skips_system_dirs(tmp_path, monkeypatch):
    drive_f = tmp_path / "DriveF"
    nested = drive_f / "Games" / "CustomFolder" / "Weights"
    _populate_model(nested, "MOSS-Transcribe-Diarize", "a.bin")
    _populate_model(drive_f / "Windows" / "System32", "MOSS-Transcribe-Diarize", "a.bin")

    install = tmp_path / "Program" / "2ByteASR"
    _write_lock(install)
    monkeypatch.setattr(rp, "_iter_local_drive_roots", lambda: [drive_f])

    found = rp.scan_model_roots_deep(install, rp.user_data_root(), max_depth=3)
    found_paths = [item[0] for item in found]
    assert nested.resolve() in found_paths
    assert (drive_f / "Windows" / "System32").resolve() not in found_paths

    # Cancellation stops promptly.
    cancelled = rp.scan_model_roots_deep(install, rp.user_data_root(), max_depth=3, cancel=lambda: True)
    assert isinstance(cancelled, list)


def test_recover_missing_model_root_to_default_retains_history(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "_iter_local_drive_roots", lambda: [])
    install = tmp_path / "Program" / "2ByteASR"
    _write_lock(install)
    data_root = rp.user_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    missing = tmp_path / "GoneDrive" / "CustomModels"
    (data_root / rp.RUNTIME_PATHS_FILENAME).write_text(
        json.dumps({
            "schema_version": 1,
            "install_root": str(install),
            "model_root": str(missing),
            "model_root_source": "user_selected",
        }),
        encoding="utf-8",
    )

    recovered = rp.recover_missing_model_root_to_default(install_root=install, persist=True)
    assert recovered.model_root.is_dir()
    assert str(missing.resolve()) in recovered.discovered_model_roots


def test_path_recovery_dialog_missing_and_corrupt_offscreen(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.path_recovery_dialog import ModelRootScanDialog, PathRecoveryDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    install = tmp_path / "Program" / "2ByteASR"
    _write_lock(install)
    data_root = rp.user_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    cfg = data_root / rp.RUNTIME_PATHS_FILENAME

    candidate = tmp_path / "FoundDrive" / "Models"
    _populate_model(candidate, "MOSS-Transcribe-Diarize", "a.bin")

    err = rp.MissingModelRootError(
        "missing",
        config_path=cfg,
        registered_model_root=tmp_path / "Gone" / "Models",
        discovered_candidates=((candidate, 1),),
        reason="missing_model_root",
    )
    dialog = PathRecoveryDialog(err, install_root=install)
    assert dialog.config_path_edit.text() == str(cfg)
    assert dialog.candidate_list.count() == 1
    dialog.use_selected_button.click()
    assert dialog.recovered_paths is not None
    assert dialog.recovered_paths.model_root == candidate.resolve()
    assert dialog.recovered_paths.model_root_source == "user_selected"

    # Corrupt mode backup + rebuild
    os.environ.pop(rp.MODEL_ROOT_ENV, None)
    rp.reset_runtime_paths()
    cfg.write_text("{bad", encoding="utf-8")
    corrupt_err = rp.CorruptRuntimePathsError("bad", config_path=cfg, reason="corrupt_runtime_paths")
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda *a, **kw: None)
    corrupt_dialog = PathRecoveryDialog(corrupt_err, install_root=install)
    corrupt_dialog.backup_rebuild_button.click()
    assert corrupt_dialog.recovered_paths is not None
    assert list(data_root.glob("runtime_paths.json.corrupt-*.bak"))

    # ModelRootScanDialog lists discovered folder and returns selection
    monkeypatch.setattr(rp, "_iter_local_drive_roots", lambda: [tmp_path / "FoundDrive"])
    scan_dialog = ModelRootScanDialog(install_root=install)
    assert scan_dialog.candidate_list.count() >= 1
    scan_dialog.use_selected_button.click()
    assert scan_dialog.selected_path is not None


def test_quick_start_releases_instance_guard_before_error_dialog():
    import quick_start

    src = Path(quick_start.__file__).read_text(encoding="utf-8")
    assert "0x10 | 0x10000 | 0x40000" in src
    assert "recover_runtime_paths_interactively" in src
    main_idx = src.index("def main() -> int:")
    run_idx = src.index("run_desktop_app(", main_idx)
    except_idx = src.index("except Exception as exc:", run_idx)
    release_idx = src.index("instance_guard.release()", except_idx)
    show_idx = src.index("_show_error(", except_idx)
    assert release_idx < show_idx
