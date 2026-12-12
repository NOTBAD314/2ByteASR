# SPDX-License-Identifier: GPL-3.0-only
"""3D 合成内核 twobyte_gpu 链接的 Rust crate 都列进了许可清单，原文都在包会收进去的 licenses/ 里。

Cargo.lock 变了这里会失败：在源码树根目录运行
``python -X utf8 scripts/collect_native_engine_licenses.py`` 重新收集（需要 Rust 工具链）。
"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "native" / "twobyte_engine" / "Cargo.lock"
INVENTORY = ROOT / "licenses" / "native-engine-crates.json"
MATERIALS = ROOT / "licenses" / "materials" / "rust"
GROUPS = ("linked", "compile_time", "dev_only", "not_built")
FIX = "在源码树根目录运行 python -X utf8 scripts/collect_native_engine_licenses.py 重新收集"


def lock_packages():
    packages = {}
    for block in LOCK.read_text(encoding="utf-8").split("[[package]]")[1:]:
        fields = dict(re.findall(r'^(name|version|source|checksum) = "([^"]*)"', block, re.MULTILINE))
        if fields.get("source", "").startswith("registry+"):
            packages[(fields["name"], fields["version"])] = fields["checksum"]
    return packages


def inventory():
    return json.loads(INVENTORY.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_every_locked_crate_is_classified_once():
    data = inventory()
    listed = [(c["name"], c["version"]) for group in GROUPS for c in data[group]]
    assert len(listed) == len(set(listed)), "有 crate 同时归在两类里：" + FIX
    lock = lock_packages()
    missing, stale = sorted(set(lock) - set(listed)), sorted(set(listed) - set(lock))
    assert not missing and not stale, f"Cargo.lock 和许可清单对不上（清单缺 {missing[:5]}，多出 {stale[:5]}）：{FIX}"
    for crate in data["linked"]:
        assert crate["checksum"] == lock[(crate["name"], crate["version"])], \
            f"{crate['name']} {crate['version']} 的 SHA-256 和 Cargo.lock 不同：{FIX}"


def test_linked_crates_have_their_license_texts_in_licenses():
    data = inventory()
    expected = set()
    for crate in data["linked"]:
        assert crate["files"] or crate["common_text"], f"{crate['name']} {crate['version']} 没有许可原文"
        for item in crate["files"]:
            path = ROOT / item["path"]
            assert path.is_file() and digest(path) == item["sha256"], f"{item['path']} 不在或被改过：{FIX}"
            expected.add(item["path"])
        if crate["common_text"]:
            # Only a crate that may be used under Apache-2.0 can rely on the generic text.
            assert "Apache-2.0" in crate["license"] and (ROOT / crate["common_text"]).is_file()
    std = data["rust_std"]
    assert digest(ROOT / std["notice"]) == std["notice_sha256"]
    expected.add(std["notice"])
    present = {p.relative_to(ROOT).as_posix() for p in MATERIALS.rglob("*") if p.is_file()}
    assert present == expected, f"licenses/materials/rust/ 多出 {sorted(present - expected)[:5]}，缺少 {sorted(expected - present)[:5]}：{FIX}"


def test_catalogs_list_every_linked_crate():
    data = inventory()
    catalog = (ROOT / "licenses" / "COMPONENTS.md").read_text(encoding="utf-8")
    index = json.loads((ROOT / "licenses" / "component-index.json").read_text(encoding="utf-8"))
    ids = {c["id"] for c in index["components"]}
    for crate in data["linked"]:
        heading = rf"^## \d+\. {re.escape(crate['name'])}（Rust crate）— {re.escape(crate['version'])}\r?$"
        assert re.search(heading, catalog, re.MULTILINE), f"组件目录缺 {crate['name']} {crate['version']}：{FIX}"
        assert f"cargo:native/twobyte_engine/Cargo.lock#{crate['name']}@{crate['version']}" in ids, FIX
    assert f"cargo:native/twobyte_engine/toolchain#rust-std@{data['rust_std']['version']}" in ids, FIX
    assert index["component_count"] == len(index["components"])
    assert "licenses/native-engine-crates.json" in (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")


def test_the_package_carries_the_licenses_folder_and_the_module():
    spec = (ROOT / "packaging" / "2byteasr_main.spec").read_text(encoding="utf-8")
    assert '("licenses", "licenses")' in spec
    assert "glob('twobyte_gpu*.pyd')" in spec and "(str(_engine), 'native')" in spec
    mac = (ROOT / "packaging" / "macos" / "2byteasr_macos.spec").read_text(encoding="utf-8")
    assert "'licenses'" in mac and "glob('twobyte_gpu*.so')" in mac and "(str(path),'native')" in mac
    platforms = inventory()["module"]["platforms"]
    assert {name: (row["target"], row["package_path"]) for name, row in platforms.items()} == {
        "windows": ("x86_64-pc-windows-msvc", "native/twobyte_gpu.cp310-win_amd64.pyd"),
        "macos": ("aarch64-apple-darwin", "native/twobyte_gpu.cpython-310-darwin.so")}


def test_every_linked_crate_names_the_platforms_that_have_it():
    linked = {crate["name"]: crate for crate in inventory()["linked"]}
    assert all(crate["platforms"] and set(crate["platforms"]) <= {"windows", "macos"} for crate in linked.values())
    assert linked["windows"]["platforms"] == ["windows"] and linked["objc2-metal"]["platforms"] == ["macos"]
    assert linked["kurbo"]["platforms"] == linked["wgpu"]["platforms"] == ["windows", "macos"]
    index = json.loads((ROOT / "licenses" / "component-index.json").read_text(encoding="utf-8"))
    records = {c["id"].rpartition("#")[2].partition("@")[0]: c for c in index["components"]
               if c["id"].startswith("cargo:native/twobyte_engine/Cargo.lock#")}
    assert records["objc2-metal"]["paths"] == ["native/twobyte_gpu.cpython-310-darwin.so"]
    # What upstream says about Apple's SDK stays in front of whoever releases a Mac package.
    assert all(any("Xcode SDK" in note for note in records[name]["pending"])
               for name in records if name.startswith(("objc2", "block2")))
