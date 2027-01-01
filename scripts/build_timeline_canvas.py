"""Build the opt-in Studio HWND extension in its own locked Cargo workspace."""
from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig

WORKSPACE = Path(__file__).resolve().parents[1] / 'native' / 'tb_timeline_canvas'
MODULE = 'tb_timeline_canvas'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--test', action='store_true')
    cli.add_argument('--target-dir', type=Path, default=Path(os.environ.get('CARGO_TARGET_DIR', WORKSPACE / 'target')))
    args = cli.parse_args()
    if sys.platform != 'win32':
        cli.error('The native timeline host currently requires Windows.')
    target = args.target_dir.resolve()
    env = dict(os.environ, CARGO_TARGET_DIR=str(target), PYO3_PYTHON=sys.executable)
    for step in (['test', 'build'] if args.test else ['build']):
        subprocess.run(['cargo', step, '--release', '--locked', '--offline'], env=env,
                       cwd=WORKSPACE, check=True, timeout=900)
    output = WORKSPACE / 'artifacts' / (MODULE + sysconfig.get_config_var('EXT_SUFFIX'))
    output.parent.mkdir(exist_ok=True)
    # Avoid partially replacing a module that a running Studio has loaded.
    pending = output.with_suffix('.pending')
    try:
        shutil.copyfile(target / 'release' / (MODULE + '.dll'), pending)
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)
    spec = importlib.util.spec_from_file_location(MODULE, output)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.API_VERSION != 2 or module.Canvas().counters()[0]:
        raise RuntimeError('unexpected canvas API or initial scene')
    print(output)


if __name__ == '__main__':
    main()
