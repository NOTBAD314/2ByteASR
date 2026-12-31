# SPDX-License-Identifier: GPL-3.0-only
"""收集 2.0 两个 Rust 程序（工程核心和导出）链接进去的 crate 的许可原文，改写许可清单。

用法（在源码树根目录；需要 Rust 工具链，先在 rust-document 和 rust-render 里 cargo fetch 过）::

    python -X utf8 scripts/collect_studio_core_licenses.py

两个 Cargo.lock 或依赖的特性改了就重跑一次；``tests/test_studio_core_licenses.py`` 在它们和清单对不上时会失败。
取原文、核对 SHA-256 的办法和合成内核的 ``collect_native_engine_licenses.py`` 相同；原文放在
``licenses/materials/rust-studio-core/``。标准库用同一个工具链，声明也用内核的那一份，所以内核换了工具链之后
这个也要重跑。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_native_engine_licenses as base

ROOT = base.ROOT
TARGET = "x86_64-pc-windows-msvc"
PROGRAMS = {"rust-document": "native/twobyte-document.exe", "rust-render": "native/twobyte-render-worker.exe"}
MATERIALS = "licenses/materials/rust-studio-core"
INVENTORY = ROOT / "licenses" / "studio-core-crates.json"
ID_PREFIX = "cargo:studio-core/"
BLOCK_START, BLOCK_END = "<!-- studio-core-crates:start -->", "<!-- studio-core-crates:end -->"
TODAY = "2027-01-01"
PENDING = "版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验"
INTEGRATION = "Rust 静态链接进工程核心 twobyte-document 或导出程序 twobyte-render-worker，都是单独运行的程序"


def tree(folder: str, *arguments: str) -> dict[tuple[str, str], str]:
    """(name, version) -> license expression, for every package cargo tree prints."""
    output = base.run(["cargo", "tree", "--locked", "--offline", *arguments, "--prefix", "none", "--format", "{p}|{l}"], ROOT / folder)
    lines = (re.match(r"^(\S+) v(\S+)(?: \((?!proc-macro)[^)]*\))?(?: \(proc-macro\))?\|(.*)$", line.removesuffix(" (*)"))
             for line in output.splitlines())
    return {(found[1], found[2]): found[3].strip() for found in lines if found}


def collected() -> tuple[list[dict], list[dict]]:
    """The crates inside the programs with their texts, and the others of the two Cargo.lock files."""
    lock, licenses, programs, everything = {}, {}, {}, {}
    for folder in PROGRAMS:
        own = base.lock_packages((ROOT / folder / "Cargo.lock").read_text(encoding="utf-8"))
        for crate, checksum in own.items():
            if lock.setdefault(crate, checksum) != checksum:
                raise SystemExit(f"{crate} 在两个 Cargo.lock 里的校验和不同")
        for crate, terms in tree(folder, "--target", TARGET, "-e", "normal,no-proc-macro").items():
            if crate in own:
                licenses[crate] = terms
                programs.setdefault(crate, []).append(folder)
        everything.update(tree(folder, "--target", "all", "-e", "all"))
    linked = []
    for (name, version), terms in sorted(licenses.items()):
        crate = base.read_crate(name, version, lock[name, version])
        if not crate["files"]:
            raise SystemExit(f"{name} {version} 的发行包里没有许可文件：要手工取上游原文")
        linked.append(dict(crate, name=name, version=version, license=terms, checksum=lock[name, version],
                           programs=programs[name, version]))
    others = [dict(name=name, version=version, license=everything.get((name, version), ""))
              for name, version in sorted(lock) if (name, version) not in licenses]
    return linked, others


def folder_of(crate: dict) -> str:
    return f"{MATERIALS}/{crate['name']}-{crate['version']}"


def write_materials(linked: list[dict]) -> list[dict]:
    wanted, records = {}, []
    for crate in linked:
        for inner, data in sorted(crate["files"].items()):
            path, member = f"{folder_of(crate)}/{inner}", f"{crate['name']}-{crate['version']}/{inner}"
            wanted[path] = data
            records.append(dict(path=path, sha256=base.sha256(data), bytes=len(data), kind="license_or_notice",
                                source=dict(crate=f"{crate['name']} {crate['version']}", member=member,
                                            crate_sha256=crate["checksum"], retrieved=TODAY)))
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
        "paths": [PROGRAMS[program] for program in crate["programs"]], "upstream": upstream, "license": crate["license"],
        "copyright": "; ".join(crate["copyright"]) or base.no_copyright(crate), "additional_conditions": [],
        "modification_status": "未修改：crates.io 发行包按 Cargo.lock 锁定的版本与 SHA-256 取得，静态链接进程序", "patches": [],
        "integration": INTEGRATION, "required_materials": ["许可全文与版权声明；来源与版本"],
        "author_target_compatibility": "自有代码已采用GPL-3.0-only；" + base.compatibility(crate["license"]) + "；当前组合/源码缺口见GPL3_ROUTE.md，不自动放行。",
        "evidence_status": "有初步证据", "version_evidence": dict(path=f"{crate['programs'][0]}/Cargo.lock", checksum=crate["checksum"]),
        "license_evidence": [dict(crate_member=f"{crate['name']}-{crate['version']}/{inner}", sha256=base.sha256(data), local=f"{folder_of(crate)}/{inner}")
                             for inner, data in sorted(crate["files"].items())],
        "pending": [PENDING], "local_materials": [f"{folder_of(crate)}/{inner}" for inner in sorted(crate["files"])],
        "copyright_evidence": crate["copyright"], "assembly_status": "已附所列原文/材料；兼容性及对应源码状态另列，不自动放行",
        "official_sources": [source for source in (crate["repository"],) if source],
        "version_source": f"https://crates.io/crates/{crate['name']}/{crate['version']}",
    }


def standard_library() -> tuple[dict, dict]:
    """The Rust version of the programs, and its record: the kernel's own, for the other files."""
    std = json.loads(base.INVENTORY.read_text(encoding="utf-8"))["rust_std"]
    index = json.loads(base.INDEX.read_text(encoding="utf-8"))
    kernel = next(row for row in index["components"] if row["id"] == f"{base.ID_PREFIX}toolchain#rust-std@{std['version']}")
    return std, dict(kernel, id=f"{ID_PREFIX}toolchain#rust-std@{std['version']}", paths=[*PROGRAMS.values(), "native/tb_tempo/artifacts/tb_tempo.dll"],
                     integration="rustc 把标准库静态链接进工程核心、导出程序和变速模块 tb_tempo", version_evidence=dict(rustc=f"{std['version']} ({std['commit']})"))


def entry(number: int, crate: dict) -> str:
    where = "、".join(f"`{PROGRAMS[program]}`" for program in crate["programs"])
    notices = [inner for inner in crate["files"] if inner.upper().startswith("NOTICE")]
    texts = "；".join(f"[{inner}]({folder_of(crate).removeprefix('licenses/')}/{inner})" for inner in sorted(crate["files"]))
    source = f"[crates.io {crate['name']} {crate['version']}](https://crates.io/crates/{crate['name']}/{crate['version']})（发行包 SHA-256 `{base.short(crate['checksum'])}`，与 Cargo.lock 一致）"
    if crate["upstream"]:
        source += f"；[上游固定提交 {crate['revision'][:8]}]({crate['upstream']})"
    return "\n".join([
        f"## {number}. {crate['name']}（工程核心和导出程序的 Rust crate）— {crate['version']}", "",
        f"- 范围/位置：B；静态链接进 {where}（源码 `{'`、`'.join(crate['programs'])}`）。{TODAY} 列入。",
        f"- 许可：{crate['license']}。组件版权声明：{'；'.join(crate['copyright']) or base.no_copyright(crate)}。版权行不代表穷尽全部权利人。",
        f"- 来源：{source}。版本依据及 SHA 见机器索引 `{ID_PREFIX}Cargo.lock#{crate['name']}@{crate['version']}` 和 [studio-core-crates.json](studio-core-crates.json)。",
        f"- 完整原文及现有材料：{texts}",
        "- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。",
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
    counts = "、".join(f"`{PROGRAMS[program].rsplit('/', 1)[1]}` {sum(program in crate['programs'] for crate in linked)} 个" for program in PROGRAMS)
    intro = (f"以下第 {first}–{last} 条由 `scripts/collect_studio_core_licenses.py` 生成，不要手改：2.0 的工程核心和导出程序静态链接的 "
             f"{len(linked)} 个 Rust crate（{counts}）。它们也静态链接 Rust 标准库 {std['version']}，和合成内核用同一个工具链，许可声明见 "
             f"[COPYRIGHT-library.html]({std['notice'].removeprefix('licenses/')})；同时静态链接 Visual C++ 运行库（系统库）。\n")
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
    linked, others = collected()
    std, std_record = standard_library()
    first, last = write_components(linked, std)
    write_index(linked, std_record, write_materials(linked))
    inventory = {
        "format": "2ByteASR studio core crate licenses", "generated_by": "scripts/collect_studio_core_licenses.py", "date": TODAY,
        "programs": {folder: dict(cargo_lock=f"{folder}/Cargo.lock", target=TARGET, package_path=path) for folder, path in PROGRAMS.items()},
        "rust_std": {key: std[key] for key in ("version", "commit", "notice", "notice_sha256")},
        "linked": [dict({key: crate[key] for key in ("name", "version", "programs", "license", "checksum", "repository", "revision", "copyright", "authors")},
                        files=[dict(path=f"{folder_of(crate)}/{inner}", sha256=base.sha256(data)) for inner, data in sorted(crate["files"].items())])
                   for crate in linked],
        "not_in_the_programs": others,
        "notes": ["linked：在 rust-document、rust-render 里各跑一次 cargo tree -e normal,no-proc-macro --target x86_64-pc-windows-msvc；programs 是链接了它的程序。",
                  "变速模块 tb_tempo（native/tb_tempo/src/lib.rs）只用标准库，没有别的 crate。"],
    }
    INVENTORY.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(dict(linked=len(linked), others=len(others), components=f"{first}-{last}"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
