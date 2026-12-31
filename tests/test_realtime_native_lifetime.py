"""Process lifetime, loader failures and immutable project-reader fallback."""
from concurrent.futures import CancelledError, ThreadPoolExecutor
import ctypes
import hashlib
import json
import subprocess
import sys
import threading
from types import SimpleNamespace
import zipfile

import pytest

from twobyteasr.projects import native_journal as journal, project_read_cache as cache
from twobyteasr.system import resident_worker


def document():
    return json.dumps({"studio_state": {journal.JOURNAL: {"nodes": {
        "id": {"delta": ["字幕" * 20000]}}}}, "number": 2**80}, ensure_ascii=False).encode()


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows DLL")
    monkeypatch.setenv(journal.MODE, "native")
    monkeypatch.setattr(journal, "_loaded", None)
    monkeypatch.setattr(journal, "_failed", None)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    dll = tmp_path / "native" / "tubai_core.dll"
    dll.parent.mkdir()
    assert journal.artifact() == dll
    return dll


@pytest.mark.parametrize("case", ["missing", "bad_version", "abi", "invalid_dll",
                                  "source_hash", "runtime_abi", "hash_mismatch"])
def test_frozen_failure_preserves_project(frozen, tmp_path, monkeypatch, case):
    dll = frozen
    binary = b"not a valid DLL"
    metadata = dict(profile="release", abi=journal.ABI, version=journal.VERSION,
                    arch="x86_64-pc-windows-msvc", source_sha256="a"*64,
                    sha256=hashlib.sha256(binary).hexdigest())
    if case != "missing":
        dll.write_bytes(binary)
    if case == "bad_version":
        metadata["version"] = "0.0.0"
    if case == "abi":
        metadata["abi"] += 1
    if case == "source_hash":
        metadata.pop("source_sha256")
    if case == "hash_mismatch":
        metadata["sha256"] = "b"*64
    dll.with_suffix(".json").write_text(json.dumps(metadata))
    if case == "runtime_abi":
        library = SimpleNamespace(tubai_journal_abi=lambda: journal.ABI + 1)
        monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: library)
    elif case != "invalid_dll":
        monkeypatch.setattr(ctypes, "CDLL", lambda *a, **kw: pytest.fail("unexpected DLL load"))
    path = tmp_path / "工程.2byteproj"
    raw = document()
    path.write_bytes(raw)
    rows, stats = cache.parse_document(path)
    assert stats["journal"]["backend"] == "legacy" and stats["journal"]["fallback"]
    assert cache._thaw(rows) == json.loads(raw) and path.read_bytes() == raw


def test_frozen_layout_loads_actual_release_in_subprocess(tmp_path, monkeypatch):
    source = journal.artifact()
    if sys.platform != "win32" or not source.exists():
        pytest.skip("requires Release DLL")
    dll = tmp_path / "本机资源" / "native" / source.name
    dll.parent.mkdir(parents=True)
    for suffix in (".dll", ".json"):
        dll.with_suffix(suffix).write_bytes(source.with_suffix(suffix).read_bytes())
    path = tmp_path / "工程.2byteproj"
    path.write_bytes(document())
    monkeypatch.setenv(journal.MODE, "native")
    code = """
from twobyteasr.projects import native_journal as nj
import sys
from pathlib import Path
sys.frozen, sys._MEIPASS = True, sys.argv[1]
assert nj.detach(Path(sys.argv[2]).read_bytes())[1]['id']
assert nj.status()['backend'] == 'rust'
"""
    subprocess.run([sys.executable, "-c", code, str(dll.parents[1]), str(path)],
                   check=True, timeout=5)


@pytest.mark.parametrize("raw", [b"", b"[]", b"{", b"["*2000+b"1"+b"]"*2000, b'{"k":'+b"8"*5000+b"}"])
def test_abnormal_input_never_rewritten(tmp_path, raw):
    path = tmp_path / "invalid.2byteproj"
    path.write_bytes(raw)
    with pytest.raises((RecursionError, ValueError)):
        cache.parse_document(path)
    assert path.read_bytes() == raw


def test_lost_resident_process_retries_in_fresh_compatibility_reader(tmp_path, monkeypatch):
    path = tmp_path / "工程.2byteproj"
    path.write_bytes(document())
    worker = resident_worker.ResidentWorker()
    worker._process = SimpleNamespace(pid=7, exitcode=-1073741819, is_alive=lambda: False,
                                     join=lambda timeout: None)
    worker._connection = SimpleNamespace(poll=lambda timeout: True, close=lambda: None,
                                        recv_bytes=lambda: (_ for _ in ()).throw(EOFError()))
    monkeypatch.setattr(worker, "_send", lambda *args: None)
    monkeypatch.setattr(worker, "_ensure_process", lambda: True)
    monkeypatch.setattr(resident_worker, "shared_worker", lambda: worker)
    rows, phases = cache._read_large(path)
    info = phases["journal"]
    assert info["backend"] == "legacy" and info["calls"] == 0
    assert info["exit_status"] == "0xC0000005" and info["fallback"] == "worker_lost"
    assert cache._thaw(rows) == json.loads(document()) and path.read_bytes() == document()


def test_retired_read_is_not_retried_and_reopen_works(tmp_path, monkeypatch):
    path = tmp_path / "工程.2byteproj"
    raw = b" " * 4194304 + document()
    path.write_bytes(raw)
    worker = resident_worker.ResidentWorker()
    monkeypatch.setattr(resident_worker, "shared_worker", lambda: worker)
    cancelled = threading.Event()
    def cancel_after_start():
        if worker.running:
            cancelled.set()
        return cancelled.is_set()
    try:
        with pytest.raises(CancelledError):
            cache.read_payload(path, cancel_check=cancel_after_start)
        assert not cache.stats()["inflight"] and worker.calls == 0
        for _ in range(2):
            assert cache.read_payload(path) == json.loads(document())
            cache.release_open_bytes(path)
        assert worker.calls == 2 and path.read_bytes() == raw
    finally:
        worker.close()
    assert not worker.running


def test_cancelled_owner_does_not_poison_joined_read(tmp_path, monkeypatch):
    path = tmp_path / "工程.2byteproj"
    path.write_bytes(b" " * 4194304 + document())
    entered, joined = threading.Event(), threading.Event()
    class Flight(cache.Future):
        def result(self, *args, **kwargs):
            joined.set()
            return super().result(*args, **kwargs)
    def read(target, cancel_check=None):
        if cancel_check:
            entered.set()
            assert joined.wait(2)
            raise CancelledError()
        return cache.parse_document(target)
    monkeypatch.setattr(cache, "_read_large", read)
    monkeypatch.setattr(cache, "Future", Flight)
    with ThreadPoolExecutor(max_workers=2) as pool:
        owner = pool.submit(cache.read_payload, path, cancel_check=lambda: False)
        assert entered.wait(2)
        other = pool.submit(cache.read_payload, path)
        with pytest.raises(CancelledError):
            owner.result(timeout=3)
        assert other.result(timeout=3) == json.loads(document())
    cache.release_open_bytes(path)


def test_closed_worker_is_not_replaced_during_exit(tmp_path, monkeypatch):
    worker = resident_worker.ResidentWorker()
    worker.close()
    monkeypatch.setattr(resident_worker, "shared_worker", lambda: worker)
    monkeypatch.setattr(cache, "_spawn_reader", lambda *a: pytest.fail("spawned during exit"))
    with pytest.raises(CancelledError):
        cache._read_large(tmp_path / "unused")


def test_worker_fault_export_uses_existing_session_and_redaction(tmp_path):
    from twobyteasr.diagnostics.event_log import EventStore
    from twobyteasr.diagnostics.support_bundle import export_report
    store = EventStore(tmp_path / "logs" / "diagnostic-sessions")
    try:
        store.record("problem.marked", {})
        target = store.directory / "worker-fault.txt"
        # Isolated interpreter, no injected crash or change to pytest's handler.
        code = """
import sys, faulthandler
from twobyteasr.diagnostics import worker_faults as faults
faults.enable_worker_faults(sys.argv[1])
assert faulthandler.is_enabled()
faulthandler.dump_traceback(file=faults._fault_stream)
"""
        subprocess.run([sys.executable, "-E", "-c", code, str(target)], check=True, timeout=5)
        assert target.stat().st_size
        with target.open("a", encoding="utf8") as stream:
            stream.write('  File "C:/PrivateData/reader.py", line 37 in parse\nsecret=PRIVATE\n')
        info = export_report(tmp_path / "report.zip", root=store.root, instance=store, scope="session")
        with zipfile.ZipFile(info["target"]) as archive:
            trace = archive.read(next(n for n in archive.namelist() if n.endswith("-worker.txt")))
        assert b"reader.py" in trace and b"PrivateData" not in trace and b"PRIVATE" not in trace
    finally:
        store.close_store(clean=True)
