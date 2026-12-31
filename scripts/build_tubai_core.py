"""Build the Windows journal scanner from locked sources. No install or toolchain changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT/"native/tubai_core"
ARCH = "x86_64-pc-windows-msvc"


def publish(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--target-dir", type=Path)
    args=parser.parse_args()
    sys.path.insert(0,str(ROOT))
    from twobyteasr.projects import native_journal as module
    artifact=module.artifact()
    if not args.check:
        if sys.platform!="win32":
            raise SystemExit("This build produces the Windows x64 library.")
        target=(args.target_dir or Path(os.environ.get("CARGO_TARGET_DIR",CRATE/"target"))).resolve()
        start=time.perf_counter()
        command=["cargo","build","--release","--locked","--target",ARCH,"--manifest-path",str(CRATE/"Cargo.toml"),
                 "--target-dir",str(target)]
        if args.offline:command.append("--offline")
        host=subprocess.check_output(["rustc","-vV"],text=True)
        if "host: "+ARCH not in host:
            raise RuntimeError("Use the x64 MSVC Rust toolchain")
        subprocess.run(command,cwd=CRATE,check=True)
        print("cargo_seconds",round(time.perf_counter()-start,3),flush=True)
        data=(target/ARCH/"release"/artifact.name).read_bytes()
        meta={"source_sha256":module.source_fingerprint(CRATE),"version":module.VERSION,"abi":module.ABI,"arch":ARCH,"profile":"release",
              "sha256":hashlib.sha256(data).hexdigest(),"rustc":host.splitlines()[0]}
        publish(artifact,data)
        publish(artifact.with_suffix(".json"),json.dumps(meta,indent=2).encode())
    module._open(artifact)
    print(artifact,artifact.with_suffix(".json").read_text(encoding="utf8"))


if __name__=="__main__":
    main()
