# SPDX-License-Identifier: GPL-3.0-only
"""收集 3D 合成内核 twobyte_gpu 链接进去的 Rust crate 的许可原文，改写许可清单。

用法（在源码树根目录；需要 Rust 工具链和已下载的 Cargo 缓存，不联网、不构建）::

    python -X utf8 scripts/collect_native_engine_licenses.py

Cargo.lock 或内核依赖的特性改了就重跑一次；``tests/test_native_engine_licenses.py``
在 Cargo.lock 和清单对不上时会失败。

做的事：

1. 用 ``cargo tree`` 按 maturin 的构建方式（release、``pyo3/extension-module``）对 Windows 和
   Mac 两个目标各列一次，把 Cargo.lock 里的包分成四类：链接进模块的（记下是哪个平台的模块）、
   只在编译时运行的（过程宏、构建脚本和它们的依赖）、只给测试的、两个平台都用不到的（只给别的
   平台，或只在没开的特性里）。列 Mac 的不需要 Mac 的工具链，``cargo fetch`` 过就行。
2. 从 Cargo 缓存里的 crates.io 发行包（``.crate``，SHA-256 先对上 Cargo.lock）原样取出
   许可文件，放到 ``licenses/materials/rust/<名字>-<版本>/``。Rust 标准库也静态链接进模块，
   它的版权声明取自构建用的工具链（``share/doc/rust/COPYRIGHT-library.html``）。
3. 写 ``licenses/native-engine-crates.json``，改写 ``licenses/COMPONENTS.md`` 末尾的内核段落
   和 ``licenses/component-index.json`` 里 ``cargo:`` 开头的条目。
   ``THIRD_PARTY_NOTICES.md`` 的导航行是手写的，crate 增减时照着改。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "native" / "twobyte_engine"
LOCK = WORKSPACE / "Cargo.lock"
ARTIFACTS = WORKSPACE / "artifacts"
MATERIALS = ROOT / "licenses" / "materials" / "rust"
INVENTORY = ROOT / "licenses" / "native-engine-crates.json"
COMPONENTS = ROOT / "licenses" / "COMPONENTS.md"
INDEX = ROOT / "licenses" / "component-index.json"
COMMON_APACHE = "licenses/materials/common/apache-2.0.txt"
# Crates whose package has no license file and whose license is not Apache-2.0: name -> [(file name, the text kept here,
# where it is from)].
OBJC2 = [("LICENSE.md", "licenses/materials/common/objc2-LICENSE.md",
          "https://github.com/madsmtm/objc2/blob/7b1abfd750a2cacaea71d6a56ecfb83cb7de560b/LICENSE.md"),
         ("LICENSE-MIT.txt", "licenses/materials/common/objc2-MIT.txt", "https://spdx.org/licenses/MIT.html")]
UPSTREAM_TEXTS = {
    "i_key_sort": [("LICENSE", "licenses/materials/common/i_key_sort-LICENSE.txt",
                    "https://github.com/iShape-Rust/iKeySort/blob/c9f4e17927a65e89bb7c2c1134677c63d832f6d4/LICENSE")],
    "block2": OBJC2, "objc2": OBJC2, "objc2-encode": OBJC2, "objc2-foundation": OBJC2,
}
# What a repository says about its own license beyond the expression: name prefix -> the note for the catalogue.
CAVEATS = {
    ("objc2", "block2"): "上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；"
                         "只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定",
}

# platform -> (target, where the module is in the package: packaging/2byteasr_main.spec, packaging/macos/2byteasr_macos.spec)
PLATFORMS = {
    "windows": ("x86_64-pc-windows-msvc", "native/twobyte_gpu.cp310-win_amd64.pyd"),
    "macos": ("aarch64-apple-darwin", "native/twobyte_gpu.cpython-310-darwin.so"),
}
PLATFORM_NAMES = {"windows": "Windows", "macos": "Mac"}
FEATURES = "pyo3/extension-module"  # native/twobyte_engine/pyproject.toml [tool.maturin]
MODULE_CRATE = "tb-py"
ID_PREFIX = "cargo:native/twobyte_engine/"
BLOCK_START = "<!-- native-engine-crates:start -->"
BLOCK_END = "<!-- native-engine-crates:end -->"
TODAY = "2026-12-11"

LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|copyright|notice|unlicense)", re.IGNORECASE)
# Copyright lines, not the Apache appendix template or the words inside license terms.
COPYRIGHT_LINE = re.compile(r"^\s*(copyright\s*(\(c\)|©)?\s*(\d{4}|\(c\)|©)|\(c\)\s*\d{4}|©\s*\d{4})", re.IGNORECASE)
GPL_COMPATIBLE = {"MIT", "Apache-2.0", "Zlib", "ISC", "BSD-2-Clause", "BSD-3-Clause", "Unlicense", "Unicode-3.0", "BSL-1.0"}


def run(command: list[str], cwd: Path = WORKSPACE) -> str:
    done = subprocess.run(command, cwd=cwd, capture_output=True, timeout=300)
    if done.returncode:
        raise SystemExit(f"{' '.join(command)} 失败：{done.stderr.decode('utf-8', 'replace')}")
    return done.stdout.decode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ Cargo.lock


def lock_packages(text: str) -> dict[tuple[str, str], str]:
    """Registry packages in Cargo.lock: (name, version) -> checksum. Workspace crates have no source."""
    packages = {}
    for block in text.split("[[package]]")[1:]:
        fields = dict(re.findall(r'^(name|version|source|checksum) = "([^"]*)"', block, re.MULTILINE))
        if fields.get("source", "").startswith("registry+"):
            packages[(fields["name"], fields["version"])] = fields["checksum"]
    return packages


def tree(*args: str) -> dict[tuple[str, str], str]:
    """(name, version) -> license expression, for every package cargo tree prints."""
    output = run(["cargo", "tree", "--locked", "--offline", *args, "--prefix", "none", "--format", "{p}|{l}"])
    found = {}
    for line in output.splitlines():
        # A repeated subtree ends in " (*)" after the whole format, license included.
        match = re.match(r"^(\S+) v(\S+)(?: \((?!proc-macro)[^)]*\))?(?: \(proc-macro\))?\|(.*)$", line.removesuffix(" (*)"))
        if match:
            found[(match[1], match[2])] = match[3].strip()
    return found


def classify(lock: dict[tuple[str, str], str]) -> tuple[dict[str, dict[tuple[str, str], str]], dict[tuple[str, str], list[str]]]:
    """(group -> (name, version) -> license, linked (name, version) -> the platforms whose module has it)."""
    linked, compile_time, every, platforms = {}, {}, {}, {}
    for platform, (target, _path) in PLATFORMS.items():
        module = ["-p", MODULE_CRATE, "--target", target, "--features", FEATURES]
        found = tree(*module, "-e", "normal,no-proc-macro")
        for crate in found:
            platforms.setdefault(crate, []).append(platform)
        linked.update(found)
        compile_time.update(tree(*module, "-e", "normal,build"))
        every.update(tree("--workspace", "--target", target, "--features", FEATURES, "-e", "all"))
    everything = tree("--workspace", "--target", "all", "-e", "all")
    groups = {
        "linked": {k: v for k, v in linked.items() if k in lock},
        "compile_time": {k: v for k, v in compile_time.items() if k in lock and k not in linked},
        "dev_only": {k: v for k, v in every.items() if k in lock and k not in compile_time},
    }
    seen = set().union(*groups.values())
    groups["not_built"] = {k: everything.get(k, "") for k in lock if k not in seen}
    return groups, platforms


def package_paths(platforms: list[str]) -> str:
    return "、".join(f"`{PLATFORMS[platform][1]}`" for platform in platforms)


# ------------------------------------------------------------------ crate files


def cargo_home() -> Path:
    return Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")


def crate_archive(name: str, version: str, checksum: str) -> Path:
    for cache in sorted((cargo_home() / "registry" / "cache").glob("*")):
        candidate = cache / f"{name}-{version}.crate"
        if candidate.is_file():
            if sha256(candidate.read_bytes()) != checksum:
                raise SystemExit(f"{candidate} 的 SHA-256 和 Cargo.lock 不一致")
            return candidate
    raise SystemExit(f"Cargo 缓存里没有 {name}-{version}.crate：在 native/twobyte_engine 里先运行 cargo fetch")


def toml_string(text: str, key: str) -> str:
    match = re.search(rf'^{key} = "([^"]*)"', text, re.MULTILINE)
    return match[1] if match else ""


def toml_authors(text: str) -> list[str]:
    match = re.search(r"^authors = \[(.*?)\]", text, re.MULTILINE | re.DOTALL)
    names = re.findall(r'"([^"]*)"', match[1]) if match else []
    return [re.sub(r"\s*<[^>]*>", "", n).strip() for n in names if n.strip()]


def read_crate(name: str, version: str, checksum: str) -> dict:
    archive = crate_archive(name, version, checksum)
    root = f"{name}-{version}/"
    files, manifest, vcs = {}, "", {}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile() or not member.name.startswith(root):
                continue
            inner = member.name[len(root):]
            parts = inner.split("/")
            wanted = (len(parts) == 1 and LICENSE_FILE.match(parts[0])) or (len(parts) == 2 and parts[0].upper() == "LICENSES")
            if wanted:
                files[inner] = tar.extractfile(member).read()
            elif inner == "Cargo.toml":
                manifest = tar.extractfile(member).read().decode("utf-8", "replace")
            elif inner == ".cargo_vcs_info.json":
                vcs = json.loads(tar.extractfile(member).read())
    taken_from = {}
    for inner, kept, url in UPSTREAM_TEXTS.get(name, ()) if not files else ():
        files[inner] = (ROOT / kept).read_bytes()
        taken_from[inner] = url
    copyright_lines = []
    for data in files.values():
        for line in data.decode("utf-8", "replace").splitlines():
            if COPYRIGHT_LINE.match(line) and line.strip() not in copyright_lines:
                copyright_lines.append(line.strip())
    repository = toml_string(manifest, "repository")
    revision = vcs.get("git", {}).get("sha1", "")
    path_in_vcs = vcs.get("path_in_vcs", "")
    upstream = ""
    if revision and repository.startswith("https://github.com/"):
        upstream = repository.rstrip("/").removesuffix(".git") + f"/tree/{revision}" + (f"/{path_in_vcs}" if path_in_vcs else "")
    return dict(files=files, repository=repository, revision=revision, upstream=upstream,
                authors=toml_authors(manifest), copyright=copyright_lines, taken_from=taken_from)


# ------------------------------------------------------------------ Rust standard library


def rust_std() -> dict:
    info = dict(line.split(": ", 1) for line in run(["rustc", "-vV"]).splitlines() if ": " in line)
    sysroot = Path(run(["rustc", "--print", "sysroot"]).strip())
    notice = sysroot / "share" / "doc" / "rust" / "COPYRIGHT-library.html"
    if not notice.is_file():
        raise SystemExit(f"工具链里没有 {notice}")
    commits = set()
    for module in ARTIFACTS.glob("twobyte_gpu*"):
        commits |= {m.decode() for m in re.findall(rb"/rustc/([0-9a-f]{40})/", module.read_bytes())}
    return dict(version=info["release"], commit=info["commit-hash"], notice=notice.read_bytes(),
                module_commits=sorted(commits))


def observed_in_module() -> set[str]:
    """Crates whose source paths the built module still carries (panic locations): a cross-check only."""
    names = set()
    for module in ARTIFACTS.glob("twobyte_gpu*"):
        names |= {m.decode() for m in re.findall(rb"index\.crates\.io-[0-9a-f]+[\\/]([A-Za-z0-9_.+-]+)", module.read_bytes())}
    return names


# ------------------------------------------------------------------ writing


def license_terms(expression: str) -> list[str]:
    return sorted(set(re.findall(r"[A-Za-z0-9.-]+", expression.replace("/", " OR "))) - {"OR", "AND", "WITH"})


def describe_obligations(expression: str, notices: list[str]) -> str:
    terms = license_terms(expression)
    if " AND " in expression:
        text = f"{expression} 里的许可"
    elif " OR " in expression or "/" in expression:
        text = "、".join(terms) + " 可任选其一，"
    else:
        text = f"{expression} "
    text += "都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。"
    terms = license_terms(expression)
    if notices:
        text += "发行包带 NOTICE 文件（" + "、".join(notices) + "），按 Apache-2.0 第 4(d) 条一并随附。"
    elif "Apache-2.0" in terms:
        text += "发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。"
    return text


def compatibility(expression: str) -> str:
    terms = license_terms(expression)
    unknown = [t for t in terms if t not in GPL_COMPATIBLE]
    if unknown:
        return "许可里有 " + "、".join(unknown) + "，与 GPLv3 的关系待查"
    return "所列许可都与 GPLv3 兼容"


def no_copyright(crate: dict) -> str:
    if crate["authors"]:
        return "许可文件里没有版权行；作者（Cargo.toml）：" + "、".join(crate["authors"])
    return "许可文件里没有版权行，Cargo.toml 也没写作者"


def short(digest: str) -> str:
    return f"{digest[:8]}…{digest[-5:]}"


def write_materials(crates: list[dict], std: dict) -> list[dict]:
    """Copy license texts; return material_files records. Files that are no longer needed are removed."""
    wanted = {}
    for crate in crates:
        for inner, data in crate["files"].items():
            wanted[f"{crate['name']}-{crate['version']}/{inner}"] = (data, dict(
                crate=f"{crate['name']} {crate['version']}", member=f"{crate['name']}-{crate['version']}/{inner}",
                crate_sha256=crate["checksum"]) if not crate["taken_from"] else dict(
                crate=f"{crate['name']} {crate['version']}", url=crate["taken_from"][inner]))
    wanted[f"rust-std-{std['version']}/COPYRIGHT-library.html"] = (std["notice"], dict(
        toolchain=f"rustc {std['version']} ({std['commit']})", member="share/doc/rust/COPYRIGHT-library.html"))
    if MATERIALS.exists():
        for old in sorted(MATERIALS.rglob("*"), reverse=True):
            relative = old.relative_to(MATERIALS).as_posix()
            if old.is_file() and relative not in wanted:
                old.unlink()
            elif old.is_dir() and not any(old.iterdir()):
                old.rmdir()
    records = []
    for relative, (data, source) in sorted(wanted.items()):
        target = MATERIALS / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_bytes() != data:
            target.write_bytes(data)
        records.append(dict(path=f"licenses/materials/rust/{relative}", sha256=sha256(data), bytes=len(data),
                            kind="license_or_notice", source=dict(source, retrieved=TODAY)))
    return records


def caveats(name: str) -> list[str]:
    return [note for prefixes, note in CAVEATS.items() if name.startswith(prefixes)]


def component_record(crate: dict) -> dict:
    local = [f"licenses/materials/rust/{crate['name']}-{crate['version']}/{inner}" for inner in sorted(crate["files"])]
    if not local:
        local = [COMMON_APACHE]
    upstream = [dict(type="crates.io", url=f"https://crates.io/crates/{crate['name']}/{crate['version']}",
                     sha256=crate["checksum"])]
    if crate["upstream"]:
        upstream.append(dict(url=crate["upstream"], revision=crate["revision"]))
    pending = ["版本与发行包 SHA-256 已对上 Cargo.lock；元数据许可证与包内原文对照过，未逐一核验上游各源文件头部的另行声明"]
    if not crate["files"]:
        pending.append("crates.io 发行包里没有许可文件：按 Apache-2.0 使用，原文用通用全文；上游固定提交的许可文件未取回比对")
    if crate["taken_from"]:
        pending.append("crates.io 发行包里没有许可文件：原文取自 " + "、".join(crate["taken_from"].values()))
    pending += caveats(crate["name"])
    return {
        "id": f"{ID_PREFIX}Cargo.lock#{crate['name']}@{crate['version']}",
        "name": crate["name"],
        "version": crate["version"],
        "scopes": ["B"],
        "paths": [PLATFORMS[platform][1] for platform in crate["platforms"]],
        "upstream": upstream,
        "license": crate["license"],
        "copyright": "; ".join(crate["copyright"]) or no_copyright(crate),
        "additional_conditions": [],
        "modification_status": "未修改：crates.io 发行包按 Cargo.lock 锁定的版本与 SHA-256 取得，静态链接进模块",
        "patches": [],
        "integration": "Rust 静态链接进合成内核的 Python 扩展模块 twobyte_gpu（源码 native/twobyte_engine）",
        "required_materials": ["许可全文与版权声明；来源与版本"],
        "author_target_compatibility": "自有代码已采用GPL-3.0-only；" + compatibility(crate["license"]) + "；当前组合/源码缺口见GPL3_ROUTE.md，不自动放行。",
        "evidence_status": "有初步证据",
        "version_evidence": dict(path="native/twobyte_engine/Cargo.lock", checksum=crate["checksum"]),
        "license_evidence": [dict(crate_member=f"{crate['name']}-{crate['version']}/{inner}", sha256=sha256(data),
                                  local=f"licenses/materials/rust/{crate['name']}-{crate['version']}/{inner}")
                             for inner, data in sorted(crate["files"].items())],
        "pending": pending,
        "local_materials": local,
        "copyright_evidence": crate["copyright"],
        "assembly_status": "已附所列原文/材料；兼容性及对应源码状态另列，不自动放行",
        "official_sources": [s for s in (crate["repository"],) if s],
        "version_source": f"https://crates.io/crates/{crate['name']}/{crate['version']}",
    }


def std_record(std: dict) -> dict:
    path = f"licenses/materials/rust/rust-std-{std['version']}/COPYRIGHT-library.html"
    return {
        "id": f"{ID_PREFIX}toolchain#rust-std@{std['version']}",
        "name": "Rust standard library (core, alloc, std, panic_unwind and their dependencies)",
        "version": std["version"],
        "scopes": ["B"],
        "paths": [path for _target, path in PLATFORMS.values()],
        "upstream": [dict(url=f"https://github.com/rust-lang/rust/tree/{std['commit']}/library", revision=std["commit"])],
        "license": "Apache-2.0 OR MIT（个别文件与依赖另见 COPYRIGHT-library.html）",
        "copyright": "The Rust Project Developers (see https://thanks.rust-lang.org)",
        "additional_conditions": ["COPYRIGHT-library.html 列出标准库源码树里另有许可的文件，以及构建标准库用到的第三方 crate 的许可与版权"],
        "modification_status": "未修改：rustc 静态链接",
        "patches": [],
        "integration": "rustc 把标准库静态链接进 twobyte_gpu",
        "required_materials": ["COPYRIGHT-library.html（工具链随附的标准库版权与许可声明）"],
        "author_target_compatibility": "自有代码已采用GPL-3.0-only；Apache-2.0 / MIT 与 GPLv3 兼容；当前组合/源码缺口见GPL3_ROUTE.md，不自动放行。",
        "evidence_status": "有初步证据",
        "version_evidence": dict(rustc=f"{std['version']} ({std['commit']})", module_rustc_commits=std["module_commits"]),
        "license_evidence": [dict(toolchain_member="share/doc/rust/COPYRIGHT-library.html", sha256=sha256(std["notice"]), local=path)],
        "pending": ["COPYRIGHT-library.html 覆盖整个标准库的构建依赖，没有按目标平台再筛"],
        "local_materials": [path],
        "copyright_evidence": ["The Rust Project Developers (see https://thanks.rust-lang.org)"],
        "assembly_status": "已附所列原文/材料；兼容性及对应源码状态另列，不自动放行",
        "official_sources": ["https://github.com/rust-lang/rust"],
        "version_source": f"https://github.com/rust-lang/rust/tree/{std['commit']}",
    }


def markdown_entry(number: int, crate: dict) -> str:
    folder = f"materials/rust/{crate['name']}-{crate['version']}"
    if crate["files"]:
        materials = "；".join(f"[{inner}]({folder}/{inner})" for inner in sorted(crate["files"]))
    else:
        materials = "crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)"
    copyright_text = "；".join(crate["copyright"]) or no_copyright(crate)
    source = f"[crates.io {crate['name']} {crate['version']}](https://crates.io/crates/{crate['name']}/{crate['version']})（发行包 SHA-256 `{short(crate['checksum'])}`，与 Cargo.lock 一致）"
    if crate["upstream"]:
        source += f"；[上游固定提交 {crate['revision'][:8]}]({crate['upstream']})"
    elif crate["repository"]:
        source += f"；[上游仓库]({crate['repository']})（发行包没有记录提交）"
    notices = [inner for inner in crate["files"] if inner.upper().startswith("NOTICE")]
    pending = "版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验"
    if not crate["files"]:
        pending += "；上游固定提交的许可文件未取回比对"
    pending = "；".join([pending, *caveats(crate["name"])])
    return "\n".join([
        f"## {number}. {crate['name']}（Rust crate）— {crate['version']}",
        "",
        f"- 范围/位置：B；静态链接进 {package_paths(crate['platforms'])}（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。{TODAY} 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。",
        f"- 许可：{crate['license']}。组件版权声明：{copyright_text}。版权行不代表穷尽全部权利人。",
        f"- 来源：{source}。版本依据及 SHA 见机器索引 `{ID_PREFIX}Cargo.lock#{crate['name']}@{crate['version']}` 和 [native-engine-crates.json](native-engine-crates.json)。",
        f"- 完整原文及现有材料：{materials}",
        "- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。",
        f"- 源码与配套义务：{describe_obligations(crate['license'], notices)}",
        f"- 证据/兼容性：有初步证据；自有GPL已采用；{compatibility(crate['license'])}；当前组合与源码问题见GPL3_ROUTE.md。待查：{pending}。",
        "",
    ])


def markdown_std(number: int, std: dict) -> str:
    path = f"materials/rust/rust-std-{std['version']}/COPYRIGHT-library.html"
    commits = "、".join(c[:9] for c in std["module_commits"]) or "未找到"
    return "\n".join([
        f"## {number}. Rust 标准库（core、alloc、std、panic_unwind 及其依赖）— {std['version']}",
        "",
        f"- 范围/位置：B；rustc 静态链接进 {package_paths(list(PLATFORMS))}。{TODAY} 列入。",
        "- 许可：Apache-2.0 OR MIT；个别文件与构建标准库用到的第三方 crate 另有许可，逐项列在 COPYRIGHT-library.html。组件版权声明：The Rust Project Developers（见 https://thanks.rust-lang.org）。",
        f"- 来源：工具链 rustc {std['version']}（提交 `{std['commit'][:9]}`）随附的 `share/doc/rust/COPYRIGHT-library.html`；已构建模块里记录的 rustc 提交：{commits}。[上游固定提交](https://github.com/rust-lang/rust/tree/{std['commit']}/library)。",
        f"- 完整原文及现有材料：[COPYRIGHT-library.html]({path})（含各许可全文）",
        "- 用途/集成：rustc 把标准库静态链接进模块。修改/补丁：无。",
        "- 源码与配套义务：Apache-2.0 / MIT 可任选其一，都不要求提供源码；随附这份版权与许可声明即可。",
        "- 证据/兼容性：有初步证据；自有GPL已采用；Apache-2.0 / MIT 与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：这份声明覆盖整个标准库的构建依赖，没有按目标平台再筛。",
        "",
    ])


def write_components(crates: list[dict], std: dict) -> tuple[int, int]:
    raw = COMPONENTS.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8").replace("\r\n", "\n")
    head = text.split(BLOCK_START)[0].rstrip("\n") + "\n\n"
    tail = text.split(BLOCK_END, 1)[1] if BLOCK_END in text else ""
    first = max(int(n) for n in re.findall(r"^## (\d+)\. ", head, re.MULTILINE)) + 1
    entries = [markdown_entry(first + i, crate) for i, crate in enumerate(crates)]
    entries.append(markdown_std(first + len(crates), std))
    intro = (f"以下第 {first}–{first + len(crates)} 条由 `scripts/collect_native_engine_licenses.py` 生成，不要手改："
             f"合成内核 `twobyte_gpu` 静态链接的 {len(crates)} 个 Rust crate（"
             + "、".join(f"{PLATFORM_NAMES[p]} 版 {sum(p in crate['platforms'] for crate in crates)} 个" for p in PLATFORMS) + "）和 Rust 标准库。"
             "只在编译时运行的过程宏、构建脚本，以及只给测试、两个平台都用不到的 crate 不进模块，列在 "
             "[native-engine-crates.json](native-engine-crates.json)。\n")
    body = head + BLOCK_START + "\n\n" + intro + "\n" + "\n".join(entries) + "\n" + BLOCK_END + "\n" + tail.lstrip("\n")
    COMPONENTS.write_bytes(body.replace("\n", newline).encode("utf-8"))
    return first, first + len(crates)


def write_index(crates: list[dict], std: dict, material_records: list[dict]) -> None:
    raw = INDEX.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    data = json.loads(raw)
    dump = lambda value: (json.dumps(value, ensure_ascii=False, indent=2) + "\n").replace("\n", newline).encode("utf-8")
    if dump(data) != raw:
        raise SystemExit(f"{INDEX} 的格式和 json.dumps(indent=2) 不同，为免整份改写，停止")
    data["components"] = [c for c in data["components"] if not c["id"].startswith(ID_PREFIX)]
    data["components"] += [component_record(c) for c in crates] + [std_record(std)]
    data["component_count"] = len(data["components"])
    data["material_files"] = [m for m in data["material_files"] if not m["path"].startswith("licenses/materials/rust/")]
    data["material_files"] += material_records
    INDEX.write_bytes(dump(data))


def write_inventory(groups: dict, crates: list[dict], std: dict, observed: set[str]) -> None:
    def plain(group: str) -> list[dict]:
        return [dict(name=n, version=v, license=lic) for (n, v), lic in sorted(groups[group].items())]
    inventory = {
        "format": "2ByteASR native engine crate licenses",
        "generated_by": "scripts/collect_native_engine_licenses.py",
        "date": TODAY,
        "module": dict(name="twobyte_gpu", crate=MODULE_CRATE, build="maturin build --release --locked", features=[FEATURES],
                       platforms={name: dict(target=target, package_path=path) for name, (target, path) in PLATFORMS.items()}),
        "cargo_lock": dict(path="native/twobyte_engine/Cargo.lock", registry_packages=sum(len(g) for g in groups.values())),
        "rust_std": dict(version=std["version"], commit=std["commit"], module_rustc_commits=std["module_commits"],
                         notice=f"licenses/materials/rust/rust-std-{std['version']}/COPYRIGHT-library.html",
                         notice_sha256=sha256(std["notice"])),
        "linked": [dict(
            name=c["name"], version=c["version"], platforms=c["platforms"], license=c["license"], checksum=c["checksum"],
            repository=c["repository"], revision=c["revision"], copyright=c["copyright"], authors=c["authors"],
            files=[dict(path=f"licenses/materials/rust/{c['name']}-{c['version']}/{inner}", sha256=sha256(data))
                   for inner, data in sorted(c["files"].items())],
            common_text=None if c["files"] else COMMON_APACHE,
            source_paths_in_module=f"{c['name']}-{c['version']}" in observed,
        ) for c in crates],
        "compile_time": plain("compile_time"),
        "dev_only": plain("dev_only"),
        "not_built": plain("not_built"),
        "notes": [
            "linked：cargo tree -p tb-py -e normal,no-proc-macro --target <module.platforms 里的目标> --features pyo3/extension-module；platforms 是链接了它的平台。",
            "compile_time：过程宏、构建脚本和它们的依赖，只在编译时由 rustc 运行，不链接进模块。",
            "dev_only：只给测试。not_built：Cargo.lock 里有，但 Windows 和 Mac 的构建都用不到（只给别的平台，或只在没开的特性里）。",
            "source_paths_in_module：本机已构建的模块（Windows）里还留着这个 crate 的源码路径（panic 位置）；false 不代表没链接，内联或没有 panic 的代码不留路径。",
        ],
    }
    INVENTORY.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    lock = lock_packages(LOCK.read_text(encoding="utf-8"))
    groups, platforms = classify(lock)
    crates = []
    for (name, version), license_expression in sorted(groups["linked"].items()):
        crate = read_crate(name, version, lock[(name, version)])
        if not crate["files"] and "Apache-2.0" not in license_terms(license_expression):
            raise SystemExit(f"{name} {version} 的发行包里没有许可文件，许可又不含 Apache-2.0：要手工取上游原文")
        crates.append(dict(crate, name=name, version=version, platforms=platforms[(name, version)], license=license_expression, checksum=lock[(name, version)]))
    std = rust_std()
    if std["module_commits"] and std["commit"] not in std["module_commits"]:
        print(f"注意：已构建模块用的 rustc 提交 {std['module_commits']} 和当前工具链 {std['commit']} 不同", file=sys.stderr)
    material_records = write_materials(crates, std)
    first, last = write_components(crates, std)
    write_index(crates, std, material_records)
    write_inventory(groups, crates, std, observed_in_module())
    summary = {group: len(items) for group, items in groups.items()}
    print(json.dumps(dict(summary, components=f"{first}-{last}", files=len(material_records)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
