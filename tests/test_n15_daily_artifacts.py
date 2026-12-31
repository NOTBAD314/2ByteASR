"""Prepare only data fixtures. No builder, Node or frozen application is invoked."""
from pathlib import Path
import json
import os
import shutil

import pytest

from scripts import build_unified_candidate as b
from scripts import studio_worker_identity as w


def test_search_sources_and_missing_input(tmp_path):
    source = "native/subtitle_search"
    locations = sorted(f.relative_to(b.TREE) for f in (b.TREE/source).rglob("*") if f.is_file()
                       and b.identity._is_source_file(f.relative_to(b.TREE).as_posix()))
    assert len(locations) == len(w.SEARCH_SOURCES) == 44
    spec = b.candidate_spec((b.TREE / b.SPEC).read_text("utf8"), daily=True)
    for rel in locations:
        assert f'datas.append((str(ROOT / "{rel.as_posix()}"), "{rel.parent.as_posix()}"))' in spec
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(b.TREE / rel, tmp_path / rel)
    b.check_search_inputs(tmp_path, locations)
    with pytest.raises(ValueError, match="inventory"):
        b.check_search_inputs(tmp_path, locations[:-1])
    (tmp_path / locations[0]).unlink()
    with pytest.raises(ValueError, match="Missing"):
        b.check_search_inputs(tmp_path, locations)


def test_private_prebuilt_fonts_only(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "ROOT", tmp_path)
    home = tmp_path / "tmp/rust7/runs" / ("7"*32)
    home.mkdir(parents=True)
    (home / f"roots-{os.getpid()}.json").write_text("[]")
    _, _, stage = b.build_paths(home, "t15")
    root = Path("renderer/prebuilt-export")
    data = json.loads((b.TREE / root / "bundle.json").read_bytes())
    assert (len(data["assets"]), len(data["files"])) == (30, 48)
    for rel in (root, Path("renderer/public")):
        shutil.copytree(b.TREE / rel, stage / rel)
    with pytest.raises(ValueError, match="private"):
        b.complete_renderer_inputs(b.TREE, home)
    work = stage / root
    font = b._BUNDLE_FONT_GAPS[0]
    source = stage / "renderer" / font
    digest = b.release.digest(source)
    assert digest == data["files"][font] == data["assets"][font.removeprefix("public/")]
    saved = source.read_bytes()
    source.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="renderer input"):
        b.complete_renderer_inputs(stage, home)
    assert not (work / font).exists()
    source.write_bytes(saved)
    out = work / "bundle.js"
    body = out.read_bytes()
    out.unlink()
    with pytest.raises(ValueError, match="Unapproved"):
        b.complete_renderer_inputs(stage, home)
    assert not out.exists() and not (work / font).exists()
    out.write_bytes(body)
    assert sorted(b.complete_renderer_inputs(stage, home)) == sorted(b._BUNDLE_FONT_GAPS)
    assert len(b._BUNDLE_FONT_GAPS) == 6
    for name, expected in data["files"].items():
        assert b.release.digest(work / name) == expected
    stamp = (work / font).stat().st_mtime_ns
    assert b.complete_renderer_inputs(stage, home) == ()
    assert (work / font).stat().st_mtime_ns == stamp
    (work / font).write_bytes(b"changed")
    with pytest.raises(ValueError, match="differs"):
        b.complete_renderer_inputs(stage, home)
    assert (work / font).read_bytes() == b"changed" and b.release.digest(source) == digest
