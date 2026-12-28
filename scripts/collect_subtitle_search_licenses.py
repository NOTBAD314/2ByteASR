# SPDX-License-Identifier: GPL-3.0-only
"""收集字幕查找引擎 subsearch 链接进去的 Rust crate 的许可原文，改写许可清单。

用法（在源码树根目录；需要 Rust 工具链，先在 native/subtitle_search 里 cargo fetch 过）::

    python -X utf8 scripts/collect_subtitle_search_licenses.py

Cargo.lock 或依赖的特性改了就重跑一次；``tests/test_subtitle_search_licenses.py`` 在 Cargo.lock 和清单
对不上时会失败。取原文、核对 SHA-256 的办法和合成内核的 ``collect_native_engine_licenses.py`` 相同；
原文放在 ``licenses/materials/rust-subtitle-search/``。标准库用的是同一个工具链，声明也用内核的那一份，
所以内核换了工具链之后这个也要重跑。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_native_engine_licenses as base

ROOT = base.ROOT
WORKSPACE = ROOT / "native" / "subtitle_search"
LOCK = "native/subtitle_search/Cargo.lock"
MATERIALS = "licenses/materials/rust-subtitle-search"
INVENTORY = ROOT / "licenses" / "subtitle-search-crates.json"
PLATFORMS = {"windows": ("x86_64-pc-windows-msvc", "native/subsearch.exe"), "macos": ("aarch64-apple-darwin", "native/subsearch")}
ID_PREFIX = "cargo:native/subtitle_search/"
BLOCK_START, BLOCK_END = "<!-- subtitle-search-crates:start -->", "<!-- subtitle-search-crates:end -->"
TODAY = "2026-12-27"
PENDING = "版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验"
INTEGRATION = "Rust 静态链接进字幕查找引擎 subsearch，一个单独运行的程序（源码 native/subtitle_search）"


def tree(*arguments: str) -> dict[tuple[str, str], str]:
    """(name, version) -> license expression, for every package cargo tree prints."""
    output = base.run(["cargo", "tree", "--locked", "--offline", *arguments, "--prefix", "none", "--format", "{p}|{l}"], WORKSPACE)
    lines = (re.match(r"^(\S+) v(\S+)(?: \((?!proc-macro)[^)]*\))?(?: \(proc-macro\))?\|(.*)$", line.removesuffix(" (*)"))
             for line in output.splitlines())
    return {(found[1], found[2]): found[3].strip() for found in lines if found}


def collected(lock: dict) -> tuple[list[dict], list[dict]]:
    """The crates inside the program with their texts, and the others of Cargo.lock."""
    platforms: dict[tuple[str, str], list[str]] = {}
    licenses = {}
    for platform, (target, _path) in PLATFORMS.items():
        for crate, terms in tree("-p", "ss-cli", "--target", target, "-e", "normal,no-proc-macro").items():
            if crate in lock:
                licenses[crate] = terms
                platforms.setdefault(crate, []).append(platform)
    linked = []
    for (name, version), terms in sorted(licenses.items()):
        crate = base.read_crate(name, version, lock[name, version])
        if not crate["files"]:
            raise SystemExit(f"{name} {version} 的发行包里没有许可文件：要手工取上游原文")
        linked.append(dict(crate, name=name, version=version, license=terms, checksum=lock[name, version], platforms=platforms[name, version]))
    everything = tree("--workspace", "--target", "all", "-e", "all")
    others = [dict(name=name, version=version, license=everything.get((name, version), ""))
              for name, version in sorted(lock) if (name, version) not in licenses]
    return linked, others


def folder(crate: dict) -> str:
    return f"{MATERIALS}/{crate['name']}-{crate['version']}"


def write_materials(linked: list[dict]) -> list[dict]:
    wanted, records = {}, []
    for crate in linked:
        for inner, data in sorted(crate["files"].items()):
            member = f"{crate['name']}-{crate['version']}/{inner}"
            wanted[f"{folder(crate)}/{inner}"] = data
            records.append(dict(path=f"{folder(crate)}/{inner}", sha256=base.sha256(data), bytes=len(data), kind="license_or_notice",
                                source=dict(crate=f"{crate['name']} {crate['version']}", member=member, crate_sha256=crate["checksum"], retrieved=TODAY)))
    for old in sorted((ROOT / MATERIALS).rglob("*"), reverse=True):
        if old.is_file() and old.relative_to(ROOT).as_posix() not in wanted:
            old.unlink()
        elif old.is_dir() and not any(old.iterdir()):
            old.rmdir()
    for path, data in wanted.items():
        (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / path).write_bytes(data)
    return records


def record(crate: dict) -> dict:
    upstream = [dict(type="crates.io", url=f"https://crates.io/crates/{crate['name']}/{crate['version']}", sha256=crate["checksum"])]
    if crate["upstream"]:
        upstream.append(dict(url=crate["upstream"], revision=crate["revision"]))
    return {
        "id": f"{ID_PREFIX}Cargo.lock#{crate['name']}@{crate['version']}", "name": crate["name"], "version": crate["version"], "scopes": ["B"],
        "paths": [PLATFORMS[platform][1] for platform in crate["platforms"]], "upstream": upstream, "license": crate["license"],
        "copyright": "; ".join(crate["copyright"]) or base.no_copyright(crate), "additional_conditions": [],
        "modification_status": "未修改：crates.io 发行包按 Cargo.lock 锁定的版本与 SHA-256 取得，静态链接进程序", "patches": [],
        "integration": INTEGRATION, "required_materials": ["许可全文与版权声明；来源与版本"],
        "author_target_compatibility": "自有代码已采用GPL-3.0-only；" + base.compatibility(crate["license"]) + "；当前组合/源码缺口见GPL3_ROUTE.md，不自动放行。",
        "evidence_status": "有初步证据", "version_evidence": dict(path=LOCK, checksum=crate["checksum"]),
        "license_evidence": [dict(crate_member=f"{crate['name']}-{crate['version']}/{inner}", sha256=base.sha256(data), local=f"{folder(crate)}/{inner}")
                             for inner, data in sorted(crate["files"].items())],
        "pending": [PENDING], "local_materials": [f"{folder(crate)}/{inner}" for inner in sorted(crate["files"])],
        "copyright_evidence": crate["copyright"], "assembly_status": "已附所列原文/材料；兼容性及对应源码状态另列，不自动放行",
        "official_sources": [source for source in (crate["repository"],) if source],
        "version_source": f"https://crates.io/crates/{crate['name']}/{crate['version']}",
    }


def standard_library() -> tuple[dict, dict]:
    """The Rust version of both programs, and its record: the kernel's own, for the other file."""
    std = json.loads(base.INVENTORY.read_text(encoding="utf-8"))["rust_std"]
    index = json.loads(base.INDEX.read_text(encoding="utf-8"))
    kernel = next(row for row in index["components"] if row["id"] == f"{base.ID_PREFIX}toolchain#rust-std@{std['version']}")
    return std, dict(kernel, id=f"{ID_PREFIX}toolchain#rust-std@{std['version']}", paths=[path for _target, path in PLATFORMS.values()],
                     integration="rustc 把标准库静态链接进 subsearch", version_evidence=dict(rustc=f"{std['version']} ({std['commit']})"))


def entry(number: int, crate: dict) -> str:
    where = "、".join(f"`{PLATFORMS[platform][1]}`" for platform in crate["platforms"])
    notices = [inner for inner in crate["files"] if inner.upper().startswith("NOTICE")]
    texts = "；".join(f"[{inner}]({folder(crate).removeprefix('licenses/')}/{inner})" for inner in sorted(crate["files"]))
    source = f"[crates.io {crate['name']} {crate['version']}](https://crates.io/crates/{crate['name']}/{crate['version']})（发行包 SHA-256 `{base.short(crate['checksum'])}`，与 Cargo.lock 一致）"
    if crate["upstream"]:
        source += f"；[上游固定提交 {crate['revision'][:8]}]({crate['upstream']})"
    return "\n".join([
        f"## {number}. {crate['name']}（字幕查找引擎的 Rust crate）— {crate['version']}", "",
        f"- 范围/位置：B；静态链接进 {where}（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。{TODAY} 列入。",
        f"- 许可：{crate['license']}。组件版权声明：{'；'.join(crate['copyright']) or base.no_copyright(crate)}。版权行不代表穷尽全部权利人。",
        f"- 来源：{source}。版本依据及 SHA 见机器索引 `{ID_PREFIX}Cargo.lock#{crate['name']}@{crate['version']}` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。",
        f"- 完整原文及现有材料：{texts}",
        "- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。",
        f"- 源码与配套义务：{base.describe_obligations(crate['license'], notices)}",
        f"- 证据/兼容性：有初步证据；自有GPL已采用；{base.compatibility(crate['license'])}；当前组合与源码问题见GPL3_ROUTE.md。待查：{PENDING}。", ""])


def write_components(linked: list[dict], std: dict) -> tuple[int, int]:
    raw = base.COMPONENTS.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n")
    head = text.split(BLOCK_START)[0].rstrip("\n") + "\n\n"
    tail = text.split(BLOCK_END, 1)[1] if BLOCK_END in text else ""
    first = max(int(number) for number in re.findall(r"^## (\d+)\. ", head, re.MULTILINE)) + 1
    last = first + len(linked) - 1
    intro = (f"以下第 {first}–{last} 条由 `scripts/collect_subtitle_search_licenses.py` 生成，不要手改：字幕查找引擎 `subsearch`（「智能查找」用）"
             f"静态链接的 {len(linked)} 个 Rust crate（" + "、".join(
                 f"{base.PLATFORM_NAMES[platform]} 版 {sum(platform in crate['platforms'] for crate in linked)} 个" for platform in PLATFORMS)
             + f"）。它也静态链接 Rust 标准库 {std['version']}，和合成内核用同一个工具链，许可声明见 "
               f"[COPYRIGHT-library.html]({std['notice'].removeprefix('licenses/')})；Windows 版还静态链接 Visual C++ 运行库（系统库）。"
               "程序里的拼音、繁简和常见词数据的来源见 THIRD_PARTY_NOTICES.md。\n")
    body = head + BLOCK_START + "\n\n" + intro + "\n" + "\n".join(entry(first + place, crate) for place, crate in enumerate(linked)) + "\n" + BLOCK_END + "\n" + tail.lstrip("\n")
    base.COMPONENTS.write_bytes(body.replace("\n", newline).encode("utf-8"))
    return first, last


def write_index(linked: list[dict], std_record: dict, materials: list[dict]) -> None:
    raw = base.INDEX.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    data = json.loads(raw)
    dump = lambda value: (json.dumps(value, ensure_ascii=False, indent=2) + "\n").replace("\n", newline).encode("utf-8")
    if dump(data) != raw:
        raise SystemExit(f"{base.INDEX} 的格式和 json.dumps(indent=2) 不同，为免整份改写，停止")
    data["components"] = [row for row in data["components"] if not row["id"].startswith(ID_PREFIX)] + [record(crate) for crate in linked] + [std_record]
    data["component_count"] = len(data["components"])
    data["material_files"] = [row for row in data["material_files"] if not row["path"].startswith(MATERIALS + "/")] + materials
    base.INDEX.write_bytes(dump(data))


def main() -> int:
    lock = base.lock_packages((ROOT / LOCK).read_text(encoding="utf-8"))
    linked, others = collected(lock)
    std, std_record = standard_library()
    first, last = write_components(linked, std)
    write_index(linked, std_record, write_materials(linked))
    inventory = {
        "format": "2ByteASR subtitle search crate licenses", "generated_by": "scripts/collect_subtitle_search_licenses.py", "date": TODAY,
        "program": dict(name="subsearch", crate="ss-cli", build="cargo build --profile ship --locked -p ss-cli",
                        platforms={name: dict(target=target, package_path=path) for name, (target, path) in PLATFORMS.items()}),
        "cargo_lock": dict(path=LOCK, registry_packages=len(lock)),
        "rust_std": {key: std[key] for key in ("version", "commit", "notice", "notice_sha256")},
        "linked": [dict({key: crate[key] for key in ("name", "version", "platforms", "license", "checksum", "repository", "revision", "copyright", "authors")},
                        files=[dict(path=f"{folder(crate)}/{inner}", sha256=base.sha256(data)) for inner, data in sorted(crate["files"].items())])
                   for crate in linked],
        "not_in_the_program": others,
        "notes": ["linked：cargo tree -p ss-cli -e normal,no-proc-macro --target <program.platforms 里的目标>；platforms 是链接了它的平台。",
                  "not_in_the_program：Cargo.lock 里其余的包：过程宏、构建脚本、测试、效能比较（ss-bench）、网页示范（ss-wasm）和别的平台用的。"],
    }
    INVENTORY.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(dict(linked=len(linked), others=len(others), components=f"{first}-{last}"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
