"""Release ABI and differential journal tests. Use --require via TUBAI_TEST_NATIVE=1 on Windows."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import random

import pytest
from twobyteasr.projects import native_journal as nj


def encoded(seed=0):
    rng = random.Random(seed)
    nodes = {}
    for idx in range(5):
        text = ("中🙂/英あ[]\\\"delta\"" * (2300 if idx % 2 else 3)) + str(rng.random())
        nodes["节点"+str(idx)] = {"delta":[[["cues",idx,"text"],[text],["a"]]],"parent":str(idx)}
    return json.dumps({"studio_state":{nj.JOURNAL:{"nodes":nodes,"head":"节点4"}},
                       "unrelated":"not a journal","meta": [2**75, -2**76]},
                      ensure_ascii=False, indent=seed % 3).encode()


def require_native():
    if nj._library() is None and not os.environ.get("TUBAI_TEST_NATIVE"):
        pytest.skip("build with scripts/build_tubai_core.py to run the Release checks")
    assert nj._library() is not None


def test_roundtrip_calls_release_with_borrowed_bytes(monkeypatch):
    require_native()
    monkeypatch.setenv(nj.MODE,"native")
    def check(i):
        data=encoded(i)
        before=json.loads(data)
        small,arrays=nj.detach(data)
        assert nj.status()["backend"]=="rust" and nj.status()["calls"]==1
        assert (small,arrays)==nj._reference(data)
        assert len(arrays)==2 and len(small)<len(data)//3
        actual=json.loads(small)
        for key,value in arrays.items():
            node=actual["studio_state"][nj.JOURNAL]["nodes"][key]
            assert node["delta"]==[]
            node["delta"]=json.loads(value)
        assert actual==before
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check,range(12)))


@pytest.mark.parametrize("mode",["native","python"])
def test_unsafe_documents_are_left_intact(monkeypatch,mode):
    if mode=="native":require_native()
    monkeypatch.setenv(nj.MODE,mode)
    data=encoded()
    for candidate in (b'',b'{}',data[:-1],data+b'{}',data.replace(b'"studio_state"',b'"studio_state":{},"studio_state"'),
                      data.replace(b'0.8444218515250481',b'x')[:-7],data[:500]+b'\xff'+data[501:]):
        assert nj.detach(candidate) is None
    with pytest.raises(TypeError):nj.detach(bytearray(data))


def test_deferred_data_obeys_interpreter_limits(monkeypatch):
    require_native()
    monkeypatch.setenv(nj.MODE,"native")
    prefix=b'{"studio_state":{"editor_branch_journal_v1":{"nodes":{"id":{"delta":'
    for item in (b"["*1500+b"1"+b"]"*1500,b"9"*5000):
        data=prefix+b"["+item+b',"'+b"x"*40000+b'"]}}}}}'
        assert nj.detach(data) is None
        with pytest.raises((ValueError,RecursionError)):
            json.loads(data)
    string=prefix+b'["'+b"["*40000+b'"]}}}}}'
    assert nj.detach(string)[1]["id"]==b'["'+b"["*40000+b'"]'


def test_incompatible_library_or_missing_dependency_keeps_reader(tmp_path,monkeypatch):
    path=tmp_path/"中文位置"/"other.dll"
    path.parent.mkdir()
    path.write_bytes(b"not a DLL")
    for manifest in [{"profile":"debug"}, {"abi":-1}, {}]:
        path.with_suffix(".json").write_text(json.dumps(manifest))
        with pytest.raises((ValueError,OSError)):nj._open(path)
    monkeypatch.setattr(nj,"_loaded",None)
    monkeypatch.setattr(nj,"_failed",None)
    monkeypatch.setattr(nj,"artifact",lambda:path)
    monkeypatch.setenv(nj.MODE,"native")
    assert nj.detach(encoded()) is None and nj.status()["backend"]=="legacy"
    assert nj.status()["fallback"]


def test_legacy_identity_and_compact_wire_have_same_contents(tmp_path,monkeypatch):
    from twobyteasr.projects import project_read_cache as cache
    from twobyteasr.projects.edit_journal import plain_graph
    path=tmp_path/"工程.2byteproj"
    path.write_bytes(encoded(2))
    expected=json.loads(path.read_bytes())
    for mode in ("legacy","python","native"):
        monkeypatch.setenv(nj.MODE,mode)
        frozen,stats=cache.parse_document(path)
        assert cache._thaw(frozen)==expected
        view=cache._thaw(frozen,defer_journal=True)
        graph=view["studio_state"][nj.JOURNAL]
        assert plain_graph(graph)==expected["studio_state"][nj.JOURNAL]
        if mode=="legacy":assert not stats["detached_bytes"]


def test_frozen_manifest_requires_source_identity_before_loading(tmp_path, monkeypatch):
    require_native()
    path = tmp_path / "native" / "tubai_core.dll"
    path.parent.mkdir()
    path.write_bytes(nj.artifact().read_bytes())
    manifest = json.loads(nj.artifact().with_suffix(".json").read_bytes())
    monkeypatch.setattr(nj.sys, "frozen", True, raising=False)
    monkeypatch.setattr(nj.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert nj.artifact() == path
    del manifest["source_sha256"]
    for value in (manifest, dict(manifest, source_sha256=""), []):
        path.with_suffix(".json").write_text(json.dumps(value))
        with pytest.raises(ValueError):
            nj._open(path)


def test_release_abi_rejects_invalid_buffers_without_partial_output():
    require_native()
    import ctypes

    raw = encoded()
    scan = nj._library().tubai_journal_scan
    assert ctypes.sizeof(nj._Span) == 32
    table = (nj._Span * 2)()
    table[0].stop = 123
    untouched = bytes(table)
    assert scan(None, len(raw), table, 2) == -1
    assert scan(raw, 0, table, 2) == -1
    assert scan(raw, len(raw), None, 2) == -1
    assert scan(raw, len(raw), table, nj.LIMIT + 1) == -1
    assert scan(raw, len(raw), table, 1) == -2
    assert scan(raw, len(raw)-1, table, 2) == -3
    assert bytes(table) == untouched
    assert scan(raw, len(raw), table, 2) == 2


def test_packaging_has_locked_inputs():
    from twobyteasr.diagnostics.build_identity import _is_source_file
    root=Path(__file__).resolve().parents[1]
    for leaf in ("Cargo.toml","Cargo.lock","src/lib.rs"):
        assert _is_source_file("native/tubai_core/"+leaf)
    assert not _is_source_file("native/tubai_core/artifacts/tubai_core.dll")
    spec=(root/"packaging/2byteasr_main.spec").read_text("utf8")
    compile(spec,"2byteasr_main.spec","exec")
    assert "tubai_core.dll" in spec and "native/tubai_core." in spec
