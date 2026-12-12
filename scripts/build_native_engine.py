"""构建合成内核的 Python 扩展模块 twobyte_gpu，放进 native/twobyte_engine/artifacts/。

用法（在源码树根目录）::

    python -X utf8 scripts/build_native_engine.py            # 构建并自检
    python -X utf8 scripts/build_native_engine.py --test     # 先跑 cargo test 再构建
    python -X utf8 scripts/build_native_engine.py --check    # 只检查已有产物能不能用
    python -X utf8 scripts/build_native_engine.py --without-adapter   # 构建机没有显卡时（Mac 打包）

需要 Rust 工具链（rustup）和 maturin。没装 maturin 时用 ``uvx maturin``，
不往当前 Python 环境里装东西。扩展模块按 ``--python`` 指定的解释器构建
（默认当前解释器），应用主环境是 CPython 3.10。

Cargo 的中间产物很大（几个 GB），默认放在用户目录下，不放进源码树；
用 ``--target-dir`` 或环境变量 ``CARGO_TARGET_DIR`` 改位置。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "native" / "twobyte_engine"
ARTIFACTS = WORKSPACE / "artifacts"
MODULE = "twobyte_gpu"
SUFFIXES = (".pyd", ".so")
BUILD_MINUTES = 30


def default_target_dir() -> Path:
    configured = os.environ.get("CARGO_TARGET_DIR")
    return Path(configured) if configured else Path.home() / ".twobyteasr-build" / "native-target"


def maturin_command() -> list[str]:
    if shutil.which("maturin"):
        return ["maturin"]
    if shutil.which("uvx"):
        return ["uvx", "maturin"]
    raise SystemExit("找不到 maturin，也找不到 uvx。请先安装其中一个：pip install maturin，或安装 uv。")


def run(command: list[str], *, env: dict[str, str], cwd: Path) -> None:
    print("+", " ".join(command), flush=True)
    try:
        subprocess.run(command, cwd=cwd, env=env, check=True, timeout=BUILD_MINUTES * 60)
    except FileNotFoundError:
        raise SystemExit(f"找不到命令 {command[0]}。构建需要 Rust 工具链（https://rustup.rs）。")
    except subprocess.TimeoutExpired:
        raise SystemExit(f"{command[0]} 超过 {BUILD_MINUTES} 分钟没有结束，已停止。")
    except subprocess.CalledProcessError as error:
        raise SystemExit(f"{command[0]} 失败，退出码 {error.returncode}。")


def built_module() -> Path | None:
    if not ARTIFACTS.is_dir():
        return None
    found = sorted(path for path in ARTIFACTS.iterdir() if path.name.startswith(MODULE) and path.suffix in SUFFIXES)
    return found[0] if found else None


def build(python: Path, target_dir: Path, run_tests: bool) -> Path:
    env = dict(os.environ, CARGO_TARGET_DIR=str(target_dir), PYO3_PYTHON=str(python))
    if run_tests:
        run(["cargo", "test", "--workspace"], env=env, cwd=WORKSPACE)
    wheels = target_dir / "wheels"
    if wheels.exists():
        shutil.rmtree(wheels)
    run(
        [*maturin_command(), "build", "--release", "--locked", "--interpreter", str(python), "--out", str(wheels)],
        env=env,
        cwd=WORKSPACE,
    )
    wheel = next(iter(sorted(wheels.glob("*.whl"))), None)
    if wheel is None:
        raise SystemExit(f"maturin 没有在 {wheels} 里留下 wheel。")

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wheel) as archive:
        member = next(
            (name for name in archive.namelist() if Path(name).name.startswith(MODULE) and Path(name).suffix in SUFFIXES),
            None,
        )
        if member is None:
            raise SystemExit(f"{wheel.name} 里没有 {MODULE} 扩展模块。")
        data = archive.read(member)
    for stale in ARTIFACTS.iterdir():
        if stale.name.startswith(MODULE) and stale.suffix in SUFFIXES:
            try:
                stale.unlink()
            except PermissionError:
                raise SystemExit(f"{stale} 正被占用（有程序加载着它）。关掉从这棵源码树启动的 2ByteASR 再构建。")
    target = ARTIFACTS / Path(member).name
    target.write_bytes(data)
    (ARTIFACTS / "build.json").write_text(
        json.dumps({"module": target.name, "wheel": wheel.name, "python": str(python)}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return target


PROBE = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('twobyte_gpu', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
square = {'paths': [{'type': 'rect', 'cx': 8, 'cy': 8, 'w': 8, 'h': 8}], 'fill': {'color': [1, 0, 0, 1]}}
drawn = bytes(module.render_shapes(json.dumps({'v': 1, 'size': [16, 16], 'items': [square]}), 16, 16))
assert drawn[:4] == bytes(4) and drawn[4 * (16 * 8 + 8):][:4] == bytes((0, 0, 255, 255)), 'the square is not there'
about = {'version': module.__version__, 'ir': module.IR_VERSION, 'adapter': None}
try:
    about['adapter'] = dict(module.Engine().adapter())
except Exception as error:
    about['adapter_error'] = str(error)
print(json.dumps(about, ensure_ascii=False))
"""


def check(python: Path, module: Path, *, adapter: bool = True) -> dict:
    """Loads ``module`` in another process and draws a square on the CPU, which is all that shape, text and paint
    layers need; then opens the graphics adapter for 3D layers, which has to work unless ``adapter`` is False."""
    result = subprocess.run(
        [str(python), "-X", "utf8", "-c", PROBE, str(module)], capture_output=True, text=True, encoding="utf-8", timeout=120
    )
    if result.returncode != 0:
        raise SystemExit(f"{module.name} 导入或画图失败：\n{result.stderr.strip()}")
    about = json.loads(result.stdout.splitlines()[-1])
    if adapter and about["adapter"] is None:
        raise SystemExit(f"{module.name} 打开显卡失败：\n{about['adapter_error']}")
    print("自检通过：", json.dumps(about, ensure_ascii=False))
    return about


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--python", type=Path, default=Path(sys.executable), help="为哪个解释器构建（默认当前解释器）")
    parser.add_argument("--target-dir", type=Path, default=None, help="Cargo 中间产物目录")
    parser.add_argument("--test", action="store_true", help="构建前先跑 cargo test")
    parser.add_argument("--check", action="store_true", help="不构建，只检查已有产物")
    parser.add_argument("--without-adapter", action="store_true", help="打不开显卡也算通过")
    args = parser.parse_args()

    if args.check:
        module = built_module()
        if module is None:
            raise SystemExit(f"{ARTIFACTS} 里还没有构建产物。")
    else:
        module = build(args.python, args.target_dir or default_target_dir(), args.test)
        print("已构建：", module)
    check(args.python, module, adapter=not args.without_adapter)


if __name__ == "__main__":
    main()
