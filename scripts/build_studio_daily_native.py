"""Build the native inputs of a Studio daily from a clean detached source snapshot."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]


def git(*args):
    return subprocess.check_output(['git', *args], cwd=TREE, timeout=40).decode().strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--cargo-targets', type=Path, help='Private checkout tmp directory for locked Cargo builds')
    args = parser.parse_args()
    if git('rev-parse', 'HEAD') != args.commit or git('status','--porcelain'):
        raise RuntimeError('The fixed commit must be clean')
    if not args.tag.isascii() or not args.tag.replace('-', '').isalnum():
        raise ValueError('Use an alphanumeric tag')
    work = ROOT/'tmp/studio2-r2/native'/args.tag
    out = ROOT/'artifacts/studio-daily-native'/args.tag
    if work.exists() or out.exists() or work.resolve() != work or out.resolve() != out:
        raise FileExistsError('Choose fresh build directories')
    work.mkdir(parents=True)
    env = dict(os.environ, CARGO_NET_OFFLINE='true', CARGO_BUILD_JOBS='8', PIP_NO_INDEX='1')
    tree = git('rev-parse','HEAD^{tree}')
    env.update(TWOBYTE_BUILD_COMMIT=args.commit, TWOBYTE_BUILD_TREE=tree)
    cache = args.cargo_targets or work
    if cache.resolve() != cache or not cache.is_relative_to(ROOT/'tmp'):
        raise ValueError('Use private, absolute Cargo targets under tmp')
    env['PYO3_PYTHON'] = sys.executable
    for crate in ('rust-document', 'rust-render', 'rust-proxy', 'rust-timeline', 'rust-cut-plan'):
        subprocess.run(['cargo','build','--release','--locked','--offline','--target-dir',cache/'workers'],
                       cwd=TREE/crate,check=True,timeout=420,env=env)
    subprocess.run([sys.executable,'-B','-X','utf8',TREE/'scripts/build_tubai_core.py',
                    '--target-dir',work/'journal','--offline'],cwd=TREE,env=env,check=True,timeout=420)
    # Same cdylib and extension feature as pyproject.toml, without installing
    # a wheel into the operator's interpreter.
    subprocess.run(['cargo','build','--locked','--offline','--release','-p','tb-gpu','-p','tb-py',
                    '--features','pyo3/extension-module','--target-dir',cache/'engine'],
                   cwd=TREE/'native/twobyte_engine',env=env,check=True,timeout=590)
    gpu = work/'twobyte_gpu.cp310-win_amd64.pyd'
    shutil.copyfile(cache/'engine/release/twobyte_gpu.dll', gpu)
    from build_native_engine import check
    check(Path(sys.executable), gpu)
    if git('rev-parse', 'HEAD') != args.commit or git('status','--porcelain'):
        raise RuntimeError('Build input changed')
    out.mkdir(parents=True)
    paths = [cache/'workers/release'/name for name in ('twobyte-render-worker.exe','twobyte-document.exe')]
    paths.append(gpu)
    from studio_worker_identity import CANVAS
    for crate, target, flags in (
            ('tb_playback', 'canvas', ['--features', 'python']),
            ('tb_timeline_canvas', 'canvas', []),
            ('tb_hwencode', 'canvas', []),
            ('tb_caption_fx', 'media', []),
            ('tb_media_runtime', 'media', ['--lib']),
            ('tb_media_runtime', 'media', ['--no-default-features', '--bin', 'tb_media_export'])):
        subprocess.run(['cargo', 'build', '--release', '--locked', '--offline',
                        '--target-dir', cache/target, *flags], cwd=TREE/'native'/crate,
                       env=env, check=True, timeout=900)
    # hwencode is linked into the runtime. cut-plan is a standalone library.
    for target, names in [('workers', ['tubai-proxy.exe', 'twobyte_timeline.dll', 'libtwobyte_cut_plan.rlib']),
                          ('canvas', ['tb_hevc_worker.exe']),
                          ('media', ['tb_media_runtime.dll', 'tb_media_export.exe'])]:
        paths.extend(cache/target/'release'/name for name in names)
    for target, module, name in [('canvas', 'tb_playback', 'tb_playback.pyd'),
                                 ('canvas', 'tb_timeline_canvas', CANVAS),
                                 ('media', 'tb_caption_fx', 'tb_caption_fx.pyd')]:
        shutil.copyfile(cache/target/'release'/(module+'.dll'), work/name)
        paths.append(work/name)
    paths.extend(TREE/'native/tubai_core/artifacts'/name for name in ('tubai_core.dll','tubai_core.json'))
    tempo = TREE/'native/tb_tempo/artifacts'
    command = [sys.executable, '-B', '-X', 'utf8', TREE/'scripts/build_studio_tempo.py']
    if not tempo.exists():
        subprocess.run(command, cwd=TREE, env=env, check=True, timeout=250)
    subprocess.run([*command, '--check'], cwd=TREE, env=env, check=True, timeout=20)
    paths.extend((tempo/'tb_tempo.dll', tempo/'tb_tempo.json'))
    from studio_subsearch import compile_search
    from build_subtitle_search import check as check_search
    program = compile_search(TREE, work/'search', env)
    check_search(program)
    paths.append(program)
    for path in paths:
        shutil.copyfile(path,out/path.name)
    from studio_worker_identity import inspect, verify_roles
    receipt = dict(commit=args.commit, tree=tree, workers=inspect(out, args.commit, tree),
                   files={p.name:digest(p) for p in paths})
    verify_roles(receipt["files"], receipt["workers"])
    if git('rev-parse', 'HEAD') != args.commit or git('status','--porcelain'):
        raise RuntimeError('Source changed during native validation')
    (out/'native.json').write_text(json.dumps(receipt,indent=2),'utf8')
    print(out)


if __name__ == '__main__':
    main()
