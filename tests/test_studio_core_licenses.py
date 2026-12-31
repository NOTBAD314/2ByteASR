# SPDX-License-Identifier: GPL-3.0-only
"""2.0 的工程核心和导出程序链接的 Rust crate 都列进了许可清单，原文都在包会收进去的 licenses/ 里。

两个 Cargo.lock 变了这里会失败：在源码树根目录运行
``python -X utf8 scripts/collect_studio_core_licenses.py`` 重新收集（需要 Rust 工具链）。
"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATERIALS = ROOT / "licenses" / "materials" / "rust-studio-core"
FIX = "在源码树根目录运行 python -X utf8 scripts/collect_studio_core_licenses.py 重新收集"
INVENTORY = json.loads((ROOT / "licenses" / "studio-core-crates.json").read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock_packages():
    packages = {}
    for program in INVENTORY["programs"].values():
        for block in (ROOT / program["cargo_lock"]).read_text(encoding="utf-8").split("[[package]]")[1:]:
            fields = dict(re.findall(r'^(name|version|source|checksum) = "([^"]*)"', block, re.MULTILINE))
            if fields.get("source", "").startswith("registry+"):
                packages[fields["name"], fields["version"]] = fields["checksum"]
    return packages


def test_every_locked_crate_is_listed_once():
    lock = lock_packages()
    listed = [(crate["name"], crate["version"]) for crate in INVENTORY["linked"] + INVENTORY["not_in_the_programs"]]
    assert sorted(listed) == sorted(lock), FIX
    assert all(crate["checksum"] == lock[crate["name"], crate["version"]] for crate in INVENTORY["linked"]), FIX


def test_the_texts_of_the_linked_crates_are_there_and_nothing_else():
    texts = {item["path"]: item["sha256"] for crate in INVENTORY["linked"] for item in crate["files"]}
    assert all(crate["files"] for crate in INVENTORY["linked"])
    assert {path.relative_to(ROOT).as_posix(): digest(path) for path in MATERIALS.rglob("*") if path.is_file()} == texts, FIX


def test_the_catalogs_and_the_notice_list_them():
    catalog = (ROOT / "licenses/COMPONENTS.md").read_text(encoding="utf-8")
    index = json.loads((ROOT / "licenses/component-index.json").read_text(encoding="utf-8"))
    ids = [component["id"] for component in index["components"]]
    for crate in INVENTORY["linked"]:
        assert re.search(rf"^## \d+\. {re.escape(crate['name'])}（工程核心和导出程序的 Rust crate）— {re.escape(crate['version'])}$",
                         catalog, re.MULTILINE), FIX
        assert f"cargo:studio-core/Cargo.lock#{crate['name']}@{crate['version']}" in ids, FIX
    assert index["component_count"] == len(ids) == len(set(ids))
    numbers = [int(number) for number in re.findall(r"^## (\d+)\. ", catalog, re.MULTILINE)]
    assert len(numbers) == len(set(numbers)), FIX
    assert "licenses/studio-core-crates.json" in (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")


def test_the_standard_library_is_the_one_whose_notice_is_shipped():
    kernel = json.loads((ROOT / "licenses/native-engine-crates.json").read_text(encoding="utf-8"))["rust_std"]
    assert {key: kernel[key] for key in INVENTORY["rust_std"]} == INVENTORY["rust_std"], FIX


def test_the_shipped_programs_are_these():
    from scripts import studio_worker_identity as workers
    assert {Path(program["package_path"]).name for program in INVENTORY["programs"].values()} == set(workers.ROLES)
