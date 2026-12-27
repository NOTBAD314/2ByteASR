"""R3: the container release (0.8.1-docker) must be able to start and to keep its key store.

The next release snapshot, 0.8.2, was written over these edits: the container package stayed, the hooks it needs
in the desktop code went. Nothing here needs Docker. Replay with --no-compat: the module aliases of the replay
runner would hide a module that moved away underneath the launcher.
"""
import importlib
import json

import pytest


def container(name):
    try:
        return importlib.import_module(f"twobyteasr.container.{name}")
    except ModuleNotFoundError as error:
        if (error.name or "").startswith("twobyteasr.container"):
            pytest.skip("HRM: 此版沒有容器支援")
        raise


def test_first_launch_writes_its_settings(tmp_path):
    target = tmp_path / "2byteasr_settings.json"
    container("launch").seed_settings(target)
    assert json.loads(target.read_text("utf8"))["models"]["primary_asr_backend"] == "api"


def test_the_key_store_of_a_container_can_be_written_and_read(tmp_path, monkeypatch):
    container("secrets")
    try:
        config = importlib.import_module("twobyteasr.llm_config")
    except ModuleNotFoundError:
        config = importlib.import_module("twobyteasr.providers.llm_config")
    monkeypatch.setenv("TWOBYTEASR_CONTAINER", "1")
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("TWOBYTEASR_CONTAINER_SECRETS", str(tmp_path / "secrets.dat"))
    kept = config._dpapi("protect", b"not-a-real-key")
    assert b"not-a-real-key" not in kept
    assert config._dpapi("unprotect", kept) == b"not-a-real-key"
