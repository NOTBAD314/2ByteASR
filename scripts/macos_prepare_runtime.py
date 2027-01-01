# SPDX-License-Identifier: GPL-3.0-only
"""Prepare a new isolated arm64 CPU model venv without touching other roles."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import venv
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--runtime",type=Path,required=True)
    parser.add_argument("--receipt",type=Path,required=True)
    parser.add_argument("--register",action="store_true")
    args=parser.parse_args(argv)
    if sys.platform!="darwin" or platform.machine()!="arm64" or sys.version_info[:2]!=(3,10):
        raise SystemExit("Use native Apple Silicon Python 3.10; this is not a cross-build.")
    from twobyteasr.system.macos_compatibility import require_compatible, MINIMUM_MACOS
    require_compatible('main')
    os.environ['MACOSX_DEPLOYMENT_TARGET']=MINIMUM_MACOS
    target=args.runtime.expanduser().resolve()
    if target.exists(): raise SystemExit("Runtime target exists; choose a new path. No existing runtime was changed.")
    venv.EnvBuilder(with_pip=True).create(target)
    interpreter=target/"bin/python"
    report=args.receipt.with_suffix(".pip-install.json")
    report.parent.mkdir(parents=True,exist_ok=True)
    from scripts.macos_build_wheels import build_wheelhouse
    wheelhouse=build_wheelhouse(interpreter,args.receipt.parent/'cpu-wheelhouse')
    # These two packages go into the frozen GUI and the test runner. Keep the
    # independently pinned downloadable model runtime and its wheel index intact.
    subprocess.run([str(interpreter), "-m", "pip", "install", "--only-binary=:all:",
                    "--find-links", str(wheelhouse), "--report", str(report),
                    "-r", str(ROOT/"packaging/macos/requirements-cpu.txt"),
                    "orjson==3.11.9", "regex==2026.9.29"], check=True)
    subprocess.run([str(interpreter),'-m','pip','check'],check=True)
    from scripts.macos_binary_audit import audit_tree
    native_audit=audit_tree(target,arch='arm64',target=MINIMUM_MACOS,allow_external=True)
    args.receipt.with_suffix('.binary-compatibility.json').write_text(json.dumps(native_audit,indent=2)+'\n','utf8')
    if not native_audit['passed']:
        raise RuntimeError('Downloaded Python dependencies exceed the supported macOS target; see binary-compatibility receipt')
    from scripts.macos_dependency_contract import verify_native_wheels
    native_lock=ROOT/'packaging/macos/native-dependencies.lock.json'
    verified=verify_native_wheels(json.loads(report.read_text('utf8')),json.loads(native_lock.read_text('utf8')))
    wheel_proof={'native_wheels_verified':verified,'lock_sha256':hashlib.sha256(native_lock.read_bytes()).hexdigest(),
                 'install_report':str(report.resolve())}
    (target/'mac-native-wheels.json').write_text(json.dumps(wheel_proof,indent=2)+'\n',encoding='utf8')
    probe=subprocess.run([str(interpreter),"-c","import torch,funasr; assert (torch.ones(1)+1).item()==2; print(torch.__version__)"],check=True,text=True,capture_output=True)
    installed=subprocess.run([str(interpreter),"-m","pip","freeze","--all"],check=True,text=True,capture_output=True).stdout
    payload={"platform":"darwin","architecture":"arm64","python":str(interpreter),
             "torch":probe.stdout.strip(),"cpu_tensor_probe_passed":True,"model_inference_verified":False,
             "resolved_packages":installed.splitlines(),"install_report":str(report),"registered":False}
    payload['native_wheels_verified']=verified
    if args.register:
        from twobyteasr.system.platform_macos import configure_macos_paths
        configure_macos_paths(ROOT)
        from twobyteasr.system.runtime_registry import register_runtime
        register_runtime("main",str(interpreter),source="macos-cpu-experimental")
        payload["registered"]=True
    args.receipt.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("CPU runtime prepared:",interpreter)
    return 0


if __name__=="__main__": raise SystemExit(main())
