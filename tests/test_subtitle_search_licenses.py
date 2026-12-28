# SPDX-License-Identifier: GPL-3.0-only
"""字幕查找引擎 subsearch 链接的 Rust crate 都列进了许可清单，原文都在包会收进去的 licenses/ 里，包也会带上这个程序。

Cargo.lock 变了这里会失败：在源码树根目录运行
``python -X utf8 scripts/collect_subtitle_search_licenses.py`` 重新收集（需要 Rust 工具链）。
"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATERIALS = ROOT / "licenses" / "materials" / "rust-subtitle-search"
FIX = "在源码树根目录运行 python -X utf8 scripts/collect_subtitle_search_licenses.py 重新收集"
INVENTORY = json.loads((ROOT / "licenses" / "subtitle-search-crates.json").read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock_packages():
    packages = {}
    for block in (ROOT / "native/subtitle_search/Cargo.lock").read_text(encoding="utf-8").split("[[package]]")[1:]:
        fields = dict(re.findall(r'^(name|version|source|checksum) = "([^"]*)"', block, re.MULTILINE))
        if fields.get("source", "").startswith("registry+"):
            packages[fields["name"], fields["version"]] = fields["checksum"]
    return packages


def test_every_locked_crate_is_listed_once():
    lock = lock_packages()
    listed = [(crate["name"], crate["version"]) for crate in INVENTORY["linked"] + INVENTORY["not_in_the_program"]]
    assert sorted(listed) == sorted(lock), FIX
    assert all(crate["checksum"] == lock[crate["name"], crate["version"]] for crate in INVENTORY["linked"]), FIX


def test_the_texts_of_the_linked_crates_are_there_and_nothing_else():
    texts = {item["path"]: item["sha256"] for crate in INVENTORY["linked"] for item in crate["files"]}
    assert all(crate["files"] for crate in INVENTORY["linked"])
    assert {path.relative_to(ROOT).as_posix(): digest(path) for path in MATERIALS.rglob("*") if path.is_file()} == texts, FIX


def test_the_standard_library_is_the_one_whose_notice_is_shipped():
    """Both programs are built with one Rust version (ci.yml, macos-experimental.yml)."""
    kernel = json.loads((ROOT / "licenses/native-engine-crates.json").read_text(encoding="utf-8"))["rust_std"]
    std = INVENTORY["rust_std"]
    assert {key: kernel[key] for key in std} == std, FIX
    assert digest(ROOT / std["notice"]) == std["notice_sha256"]


def test_the_catalogs_list_every_linked_crate():
    catalog = (ROOT / "licenses/COMPONENTS.md").read_text(encoding="utf-8")
    index = json.loads((ROOT / "licenses/component-index.json").read_text(encoding="utf-8"))
    ids = [component["id"] for component in index["components"]]
    for crate in INVENTORY["linked"]:
        assert re.search(rf"^## \d+\. {re.escape(crate['name'])}（字幕查找引擎的 Rust crate）— {re.escape(crate['version'])}$", catalog, re.MULTILINE), FIX
        assert f"cargo:native/subtitle_search/Cargo.lock#{crate['name']}@{crate['version']}" in ids, FIX
    assert f"cargo:native/subtitle_search/toolchain#rust-std@{INVENTORY['rust_std']['version']}" in ids, FIX
    assert index["component_count"] == len(ids) == len(set(ids))
    numbers = [int(number) for number in re.findall(r"^## (\d+)\. ", catalog, re.MULTILINE)]
    assert len(numbers) == len(set(numbers)), FIX
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "licenses/subtitle-search-crates.json" in notices
    assert all(name in notices for name in ("OpenCC 1.4.2", "pypinyin 0.55.0", "jieba 0.42.1"))


def test_the_packages_carry_the_program_where_the_app_looks_for_it():
    windows = (ROOT / "packaging/2byteasr_main.spec").read_text(encoding="utf-8")
    assert "'subtitle_search' / 'artifacts' / 'subsearch.exe'" in windows and "binaries.append((str(_subsearch), 'native'))" in windows
    # An older build in the baseline package never takes its place.
    assert "startswith(('native/twobyte_gpu', 'native/subsearch'))" in windows
    mac = (ROOT / "packaging/macos/2byteasr_macos.spec").read_text(encoding="utf-8")
    assert "(ROOT/'native/subtitle_search/artifacts').glob('subsearch')" in mac
    assert {name: row["package_path"] for name, row in INVENTORY["program"]["platforms"].items()} == {
        "windows": "native/subsearch.exe", "macos": "native/subsearch"}


def test_the_release_carries_the_program_and_its_source():
    from scripts import build_release, macos_build, release_public_tree
    release = Path(build_release.__file__).read_text(encoding="utf-8")
    assert "'native/subtitle_search/artifacts'" in release and "('native/twobyte_engine', 'native/subtitle_search')" in release
    assert build_release.release_input_allowed(Path("native/subtitle_search/artifacts/subsearch.exe"))
    source = [path.relative_to(ROOT).as_posix() for path in macos_build.input_paths(ROOT) if "native/subtitle_search/" in path.as_posix()]
    assert {"native/subtitle_search/Cargo.lock", "native/subtitle_search/.cargo/config.toml", "native/subtitle_search/crates/ss-cli/src/main.rs"} <= set(source)
    assert not any("/artifacts/" in path or "/target/" in path for path in source)
    assert release_public_tree.in_scope("native/subtitle_search/crates/ss-core/data/pinyin.txt")
    assert not release_public_tree.in_scope("native/subtitle_search/artifacts/subsearch")


def test_the_mac_build_makes_it_from_the_snapshot_and_checks_the_packaged_one(tmp_path, monkeypatch):
    from scripts import build_subtitle_search, macos_build
    from scripts.macos_ci_status import summarize
    source, output = tmp_path / "source", tmp_path / "build"
    built = source / "native/subtitle_search/artifacts/subsearch"
    built.parent.mkdir(parents=True)
    output.mkdir()
    calls = []

    def run(command, **options):
        calls.append((list(map(str, command)), options))
        built.write_bytes(b"program")
    monkeypatch.setattr(macos_build, "run", run)
    record = macos_build.build_subtitle_search(source, output)
    (command, options), = calls
    assert command[3] == str(source / "scripts/build_subtitle_search.py") and options["cwd"] == source
    assert options["env"]["MACOSX_DEPLOYMENT_TARGET"] == "14.0"
    assert record["passed"] is False, "only the copy inside the app counts"

    app = output / "2ByteASR.app"
    packaged = app / "Contents/Frameworks/native/subsearch"
    assert macos_build.verify_packaged_search(app, record)["passed"] is False
    packaged.parent.mkdir(parents=True)
    packaged.write_bytes(b"signed program")
    monkeypatch.setattr(build_subtitle_search, "check", lambda program: dict(contract="subtitle-search/1"))
    shipped = macos_build.verify_packaged_search(app, record)
    assert shipped["passed"] and shipped["packaged"] == "Contents/Frameworks/native/subsearch"
    (output / "native-build-inputs.json").write_text(json.dumps(dict(subtitle_search=shipped)), encoding="utf-8")
    assert summarize(tmp_path)["subtitle_search"] == "passed"


def test_a_search_that_does_not_build_leaves_the_app_and_says_so(tmp_path, monkeypatch):
    from scripts import macos_build

    def run(*_arguments, **_options):
        raise RuntimeError("no cargo")
    monkeypatch.setattr(macos_build, "run", run)
    record = macos_build.build_subtitle_search(tmp_path, tmp_path)
    assert record == dict(passed=False, error="no cargo", log="subtitle-search.log")
    assert macos_build.verify_packaged_search(tmp_path, record) == record
