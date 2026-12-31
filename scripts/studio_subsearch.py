"""Build just the three shipping crates, using the locked registry closure offline."""
from pathlib import Path
import re
import shutil
import subprocess


def compile_search(tree, work, env, cargo="cargo"):
    source = tree / "native/subtitle_search"
    stage = work / "workspace"
    if work.resolve() != work or work.exists():
        raise ValueError("Expected a fresh, unredirected search build directory")
    stage.mkdir(parents=True)
    for folder in (".cargo", "crates/ss-cli", "crates/ss-core", "crates/ss-files"):
        shutil.copytree(source / folder, stage / folder)
    manifest = (source / "Cargo.toml").read_text("utf8")
    omit = ', "crates/ss-bench", "crates/ss-wasm"'
    if manifest.count(omit) != 1:
        raise ValueError("Review the subtitle search workspace")
    (stage / "Cargo.toml").write_text(manifest.replace(omit, ""), encoding="utf8")
    # The wasm and benchmark dependency indexes need not be installed.
    # Keep each shipping record verbatim, including version and checksum.
    header, *blocks = (source / "Cargo.lock").read_text("utf8").split("[[package]]")
    items, names = {}, {}
    for block in blocks:
        ident, version = (re.search(r'^' + field + r' = "([^"]+)"', block, re.M).group(1)
                          for field in ("name", "version"))
        key = ident + " " + version
        items[key] = block
        names.setdefault(ident, []).append(key)
    included = set()
    pending = ["ss-cli"]
    while pending:
        key = pending.pop()
        if key not in items:
            key, = names[key]
        if key not in included:
            included.add(key)
            pending.extend(re.findall(r'^ "([^"]+)",$', items[key], re.M))
    locked = header + "".join("[[package]]" + block for key, block in items.items() if key in included)
    (stage / "Cargo.lock").write_text(locked, encoding="utf8")
    subprocess.run([cargo, "build", "--locked", "--offline", "--frozen", "-p", "ss-cli",
                    "--profile", "ship", "--target-dir", work / "target", "--jobs", "2"],
                   cwd=stage, env=env, check=True, timeout=350)
    return work / "target/ship/subsearch.exe"
