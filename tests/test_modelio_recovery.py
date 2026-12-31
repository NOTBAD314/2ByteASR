"""Offline model workshop transport and install fault injection."""
import errno
import hashlib
import json
from contextlib import nullcontext
from pathlib import Path

import pytest
from scripts import download_file_fast as fast
from twobyteasr import repository_download as repo


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Reply:
    def __init__(self, data, tag, offset=0, broken=False):
        self.data = data
        self.broken = broken
        self.status_code = 206 if offset else 200
        self.headers = {"ETag": tag}
        if offset:
            self.headers["Content-Range"] = f"bytes {offset}-5/6"

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield self.data
        if self.broken:
            raise ConnectionResetError("connection reset")


@pytest.mark.parametrize("case", ["changed", "ignored", "restart", "corrupt", "wrong"])
def test_stream_recovery(tmp_path, monkeypatch, case, capsys):
    out = tmp_path / "weights.bin"
    out.write_bytes(b"old")
    part = fast._stream_part_path(out, "modelscope")
    wanted = b"ABCDEF"
    seen = []
    progress = []

    def get(url, headers, **kwargs):
        start = headers.get("Range")
        seen.append(start)
        if start == "bytes=6-":
            raise RuntimeError("416")
        if case == "changed" and len(seen) == 1:
            return nullcontext(Reply(b"abc", '"v1"', broken=True))
        if case == "wrong":
            return nullcontext(Reply(b"xxxxxx", '"v2"'))
        if start and case != "ignored":
            return nullcontext(Reply(wanted[3:], '"v2"', 3))
        return nullcontext(Reply(wanted, '"v2"'))

    monkeypatch.setattr(fast, "_get_with_resolved", get)
    monkeypatch.setattr(fast, "_retry_delay", lambda *a: 0)
    monkeypatch.setattr(fast, "emit_progress", lambda **kw: progress.append(kw))
    monkeypatch.setattr(fast, "_retry_count", 0)
    monkeypatch.setattr(fast, "_last_failure", None)
    monkeypatch.setattr(fast, "_reused_bytes", 0)
    if case == "corrupt":
        part.write_bytes(b"xxxxxx")
    if case in ("restart", "ignored"):
        part.write_bytes(wanted[:3])
    result = fast.stream_download("https://modelscope.cn", out, 6,
                                  None if case == "changed" else digest(wanted), "modelscope")
    if case == "wrong":
        assert result and out.read_bytes() == b"old"
        return
    assert result == 0 and out.read_bytes() == wanted, seen
    assert progress[-1]["downloaded"] == progress[-1]["total"] == 6
    if case in ("restart", "ignored"):
        assert seen == ["bytes=3-"]
        assert fast._reused_bytes == (3 if case == "restart" else 0)
    if case == "changed":
        assert "从头重试" in capsys.readouterr().err
    if case == "corrupt":
        assert seen == [None]


@pytest.mark.parametrize("fault", ["disk", "receipt", "missing", "hash", "ok", "cleanup", "paused", "recovery"])
def test_install_transaction(tmp_path, monkeypatch, fault):
    from twobyteasr.local_models import model_download_cache as cache

    write = cache.write_transaction

    def record(*args, **kwargs):
        if (fault, kwargs["state"]) in {("cleanup", "published"), ("paused", "paused")}:
            raise OSError(errno.ENOSPC, "No space left on device")
        write(*args, **kwargs)

    monkeypatch.setattr(cache, "write_transaction", record)
    dest = tmp_path / "installed"
    dest.mkdir()
    receipt = ".2byteasr-source.json"
    original = {"model.bin": b"old", "engine.bin": b"old2", receipt: b"{}"}
    for name, data in original.items():
        (dest / name).write_bytes(data)
    files = {"model.bin": b"new", "engine.bin": b"new2"}
    spec = dict(modelscope_repository="fixture/model", required_files=list(files),
                sha256={name: digest(data) for name, data in files.items()})
    events = []
    replace = repo.os.replace

    def publish(source, target):
        if fault == "recovery" and target == dest / "model.bin" and Path(source).name == "0":
            raise PermissionError("locked during restoration")
        if (fault in {"disk", "recovery", "paused"} and target == dest / "engine.bin" and Path(source).name == "engine.bin"
                or fault == "receipt" and target == dest / receipt and Path(source).suffix == ".pending"):
            raise OSError(errno.ENOSPC, "No space left on device")
        replace(source, target)

    def transfer(manifest, staging, only_files):
        for name in only_files:
            if name == "engine.bin" and fault == "missing":
                continue
            (staging / name).write_bytes(b"bad" if fault == "hash" else files[name])

    monkeypatch.setattr(repo, "download_source", transfer)
    monkeypatch.setattr(repo.os, "replace", publish)
    monkeypatch.setattr(repo, "_emit", lambda key, row: events.append(row))
    args = dict(model_key="fixture", spec=spec, destination=dest, mode="MODELSCOPE",
                staging_root=tmp_path / "staging")
    if fault in {"ok", "cleanup"}:
        assert repo.download_model(**args) == "MODELSCOPE"
        assert all((dest / k).read_bytes() == v for k, v in files.items())
    else:
        with pytest.raises(RuntimeError):
            repo.download_model(**args)
        if fault == "recovery":
            assert (dest / ".2byteasr-install-pending.json").exists()
            assert next(dest.glob(".install-*/0")).read_bytes() == b"old"
        else:
            assert {p.name: p.read_bytes() for p in dest.iterdir()} == original
    states = [e["status"] for e in events if e.get("mode") == "MODELSCOPE"]
    assert states == ["trying", "selected" if fault in {"ok", "cleanup"} else "failed"]


def test_workshop_distinguishes_weights_from_runtime(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.local_models import model_workshop as workshop
    from twobyteasr.recognition import cohere_backend

    model = SimpleNamespace(key="cohere_transcribe", download_key="cohere_transcribe",
                            install_keys=("weights",), available=True, api_preset="", platforms=())
    page = SimpleNamespace(_active_haas_variant=lambda m: m, runtime_settings={},
                           _active_download_dialog=lambda k: None, _async_status=False, _installed=set())
    monkeypatch.setattr(workshop, "model_platform_available", lambda m: True)
    monkeypatch.setattr(cohere_backend, "runtime_python", lambda: None)
    state = workshop.ModelWorkshopPage._compute_model_state
    assert state(page, model, "primary") == "missing"
    page._installed.add("weights")
    assert state(page, model, "primary") == "runtime_missing"


def test_bad_transfer_keeps_previous_output(tmp_path, monkeypatch):
    out = tmp_path / "weights.bin"
    out.write_bytes(b"old")
    monkeypatch.setattr(fast, "_get_with_resolved", lambda *a, **kw: nullcontext(Reply(b"xxxxxx", '"B"')))
    monkeypatch.setattr(fast, "_retry_delay", lambda *a: 0)
    monkeypatch.setattr(fast, "_retry_count", 0)
    monkeypatch.setattr(fast, "_last_failure", None)
    monkeypatch.setattr(fast, "_reused_bytes", 0)
    assert fast.download_from_source("https://modelscope.cn", out, 6, False, 1,
                                     digest(b"ABCDEF"), 10, 1, "modelscope.cn", "MODELSCOPE")
    assert out.read_bytes() == b"old"


def test_mismatched_source_never_weakens_product_digest():
    spec = dict(sha256={"model.bin": digest(b"A")}, source_manifests={
        "modelscope": dict(repository="fixture/model", revision="v2", sha256={"model.bin": digest(b"B")})})
    with pytest.raises(ValueError, match="model.bin"):
        repo.planned_sources(spec, "AUTO")


def test_disconnect_reopen_through_source(tmp_path, monkeypatch):
    data = b"ABCDEF"
    out = tmp_path / "model.bin"
    seen = []
    monkeypatch.setattr(fast, "_retry_count", 0)
    monkeypatch.setattr(fast, "_last_failure", None)
    monkeypatch.setattr(fast, "_reused_bytes", 0)
    monkeypatch.setattr(fast, "retryable", lambda exc: False)

    def transfer(url, headers, **kwargs):
        seen.append(headers.get("Range"))
        if len(seen) == 1:
            return nullcontext(Reply(data[:3], '"v1"', broken=True))
        return nullcontext(Reply(data[3:], '"v2"', 3))

    monkeypatch.setattr(fast, "_get_with_resolved", transfer)
    args = ("https://modelscope.cn", out, 6, True, 1, digest(data), 10, 1, "modelscope.cn", "MODELSCOPE")
    assert fast.download_from_source(*args) != 0
    assert not out.exists()
    assert fast.download_from_source(*args) == 0
    assert seen == [None, "bytes=3-"]
    assert out.read_bytes() == data
    meta = json.loads((tmp_path / "model.bin.download.json").read_text("utf8"))
    assert (meta["source_mode"], meta["reused_bytes"]) == ("MODELSCOPE", 3)


def test_no_disk_space_before_network(tmp_path, monkeypatch):
    from types import SimpleNamespace
    out = tmp_path / "model.bin"
    out.write_bytes(b"old")
    monkeypatch.setattr(fast.shutil, "disk_usage", lambda p: SimpleNamespace(free=0))
    monkeypatch.setattr(fast, "_get_with_resolved", lambda *a, **kw: pytest.fail("network"))
    with pytest.raises(OSError, match="磁盘空间不足"):
        fast.download_from_source("https://modelscope.cn", out, 6, True, 1, digest(b"ABCDEF"), 10, 1)
    assert out.read_bytes() == b"old"
