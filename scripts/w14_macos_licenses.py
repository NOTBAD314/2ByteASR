# SPDX-License-Identifier: GPL-3.0-only
"""Audit the six W14 Cargo.lock files without publishing or updating release notices.

Run after cargo fetch --locked for each workspace. Default: compare the draft.
--write replaces only docs/deployment/macos-3.0-crates.csv. Standard library, Python 3.10+.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
from collections import defaultdict

if __package__:
    from . import collect_native_engine_licenses as engine
else:
    import collect_native_engine_licenses as engine

OUTPUT = engine.ROOT / "docs/deployment/macos-3.0-crates.csv"
WORKSPACES = {
    "document": engine.ROOT / "rust-document",
    "render": engine.ROOT / "rust-render",
    "proxy": engine.ROOT / "rust-proxy",
    "timeline": engine.ROOT / "rust-timeline",
    "cut-plan": engine.ROOT / "rust-cut-plan",
    "engine": engine.WORKSPACE,
}
ROLES = ("normal", "build", "test")
Key = tuple[str, str]


def tree(workspace: str, target: str, edges: str) -> set[Key]:
    """Select the Python module's features, including the entire workspace for tests."""
    args = ["cargo", "tree", "--offline", "--locked", "--prefix", "none", "--format", "{p}",
            "--target", target, "-e", edges]
    if workspace == "engine":
        args += ["--features", engine.FEATURES]
        if edges != "normal,build,dev":
            args += ["-p", engine.MODULE_CRATE]
    output = engine.run(args, cwd=WORKSPACES[workspace])
    packages = set()
    for line in output.splitlines():
        if not line:  # Cargo separates workspace roots with a blank line.
            continue
        match = re.fullmatch(r"(\S+) v(\S+)(?: \(.+\))?", line.removesuffix(" (*)"))
        if not match:
            raise SystemExit(f"Unknown Cargo package: {line}")
        packages.add((match[1], match[2]))
    return packages


def collect():
    locks = {}
    scopes = defaultdict(lambda: defaultdict(list))
    licenses = {}
    for name, path in WORKSPACES.items():
        raw = (path / "Cargo.lock").read_text(encoding="utf-8")
        lock = engine.lock_packages(raw)
        sources = re.findall(r'^source = "(.+)"', raw, re.MULTILINE)
        if len(lock) != len(sources) or any(s != "registry+https://github.com/rust-lang/crates.io-index"
                                             for s in sources):
            raise SystemExit(f"Review new source or ambiguous package in {path}/Cargo.lock")
        for key, digest in lock.items():
            if locks.setdefault(key, digest) != digest:
                raise SystemExit(f"Different checksums for {key}")
            scopes[key]["locks"].append(name)
        # Cargo.lock also records optional dependencies disabled on every
        # target. Even 'cargo tree --target all' can omit their licenses.
        metadata = json.loads(engine.run(
            ["cargo", "metadata", "--offline", "--locked", "--format-version", "1"], cwd=path))
        all_targets = {(p["name"], p["version"]): p["license"] for p in metadata["packages"] if p["source"]}
        for key in lock:
            if not all_targets.get(key) or licenses.setdefault(key, all_targets[key]) != all_targets[key]:
                raise SystemExit(f"Missing or ambiguous license in {name}: {key}")
        for system, (target, _) in engine.PLATFORMS.items():
            seen = set()
            for role, edges in zip(ROLES, ("normal,no-proc-macro", "normal,build", "normal,build,dev")):
                selected = tree(name, target, edges) & lock.keys()
                for key in selected - seen:
                    scopes[key][f"{system}_{role}"].append(name)
                seen.update(selected)
    return locks, scopes, licenses


def render() -> str:
    locks, scopes, licenses = collect()
    previous = json.loads(engine.INVENTORY.read_text(encoding="utf-8"))
    catalog = {(c["name"], c["version"]): (group if c["license"] else f"{group}:license-missing")
               for group in ("linked", "compile_time", "dev_only", "not_built")
               for c in previous[group]}
    common = {(c["name"], c["version"]): c["common_text"]
              for c in previous["linked"] if c["common_text"]}
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    columns = ["locks", *(f"{system}_{role}" for system in engine.PLATFORMS for role in ROLES)]
    writer.writerow(["crate", "version", "license", *columns, "engine_catalog", "sha256",
                     "license_source", "license_files", "registry", "source_revision", "source_tree"])
    for key, digest in sorted(locks.items()):
        name, version = key
        # The collector checks each archive against Cargo.lock before reading it.
        package = engine.read_crate(name, version, digest)
        files = sorted(package["files"])
        if files:
            source = "upstream" if package["taken_from"] else "archive"
        elif key in common and (engine.ROOT / common[key]).is_file():
            source, files = "common", [common[key]]
        else:
            source = "review"
        writer.writerow([name, version, licenses[key], *(" ".join(scopes[key][k]) for k in columns),
                         catalog.get(key, ""), digest, source, "|".join(files),
                         f"https://crates.io/crates/{name}/{version}", package["revision"], package["upstream"]])
    return stream.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate the W14 draft only")
    args = parser.parse_args()
    data = render()
    if args.write:
        OUTPUT.write_text(data, encoding="utf-8", newline="\n")
    elif not OUTPUT.is_file() or OUTPUT.read_text(encoding="utf-8") != data:
        raise SystemExit("W14 license draft differs. Review the dependencies and rerun with --write.")
    print(f"{len(data.splitlines()) - 1} registry packages verified: {OUTPUT.name}")


if __name__ == "__main__":
    main()
