"""Create See-through's runtime: ``<runtime root>\\see_through\\see-through-<id>`` (2026-12-14).

User (2026-12-14): 「授權登記」. The runtime of the heavy way of 「AI 拆层」 is downloaded when the user clicks for it:

1. every file in ``scripts/see_through_runtime_packages.json`` (66 wheels, about 2.8 GB, of which torch is 2.6 GB) is
   fetched by the app's own downloader: sources measured first, a download resumes, moves to another source when slow,
   and every file is checked against its locked SHA-256. torch and torchvision come from the PyTorch CUDA 12.8 index or
   its mirrors into the cache the recognition runtimes share (a torch already there is checked, not fetched again), the
   rest from PyPI or a mirror;
2. a venv on the app's private Python 3.12.13, then ``uv pip install`` from those local files only
   (``--no-index --require-hashes``);
3. ``scripts/see_through_worker.py --self-test`` imports what it needs and asks torch for the graphics card;
4. the completion marker ``see-through-runtime.json``.

Started by ``setup_managed_backend.ps1 -Component see-through`` (which first makes sure uv and Python 3.12.13 exist)
under that Python.

usage: python -I -X utf8 scripts/install_see_through_runtime.py --root <program folder> --uv <uv.exe>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8')
    except Exception:  # noqa: BLE001 - a stream without reconfigure keeps its encoding
        pass

SOURCES_EXHAUSTED = 75


def say(text):
    print(text, flush=True)


def phase(name):
    say('[2BYTEASR_PHASE] ' + json.dumps({'phase': name}))


def run(arguments, step, *, env, cwd, timeout):
    result = subprocess.run([str(item) for item in arguments], env=env, cwd=str(cwd), stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f'{step}没有成功：{((result.stderr or "") + (result.stdout or ""))[-1200:].strip()}')
    return result.stdout or ''


def self_test_problem(code, stdout, stderr):
    """What to tell the user when ``see_through_worker.py --self-test`` exited with ``code``.

    On a machine whose NVIDIA driver cannot start CUDA (seen 2026-12-14 on this VM after a restart: ``cuInit`` itself
    faults) the process dies inside ``torch.cuda.is_available()`` with nothing on stderr but the worker's line before it.
    """
    lines = [line for line in (stderr or '').splitlines() if line.strip()]
    crashed = f'0x{code & 0xFFFFFFFF:08X}'
    if lines and lines[-1].startswith('self-test: torch imported'):
        return (f'torch 一用显卡就崩溃了（退出码 {crashed}）：显卡驱动没能启动 CUDA。'
                '请更新或重装 NVIDIA 显卡驱动，重启电脑后再试')
    detail = ' '.join(' '.join(lines[-6:] + (stdout or '').split()[-40:]).split())
    return f'See-through 运行环境自检没有成功（退出码 {crashed}）' + (f'：{detail[-600:]}' if detail else '')


def pytorch_sources(root, tag):
    """The PyTorch index folder for ``tag`` and the mirrors serving the same files (scripts/runtime_sources.json)."""
    try:
        mirrors = json.loads((root/'scripts/runtime_sources.json').read_text('utf8')).get('pytorch_mirrors') or []
    except (OSError, ValueError):
        mirrors = []
    return [dict(label='PyTorch 官方', url=f'https://download.pytorch.org/whl/{tag}', official=True),
            *(dict(label=item['label'], url=item['url'].format(tag=tag).rstrip('/'), official=False) for item in mirrors)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--uv', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if str(root) not in sys.path:
        sys.path.append(str(root))
    from twobyteasr.puppet import see_through_runtime as runtime
    from twobyteasr.system.deployment import managed_environment
    from twobyteasr.system.runtime_package_download import (
        SourcesExhausted, describe_ranking, fetch_files, order_by_preference, pypi_sources, rank_sources,
        runtime_preference)

    if os.name != 'nt':
        raise RuntimeError('See-through 的运行环境目前只为 Windows 准备。')
    if '.'.join(map(str, sys.version_info[:3])) != runtime.PYTHON:
        raise RuntimeError(f'要用 Python {runtime.PYTHON} 运行，现在是 {sys.version.split()[0]}')
    lock = runtime.load_lock(root)
    managed = runtime.runtimes_root()
    target = runtime.runtime_folder(root)
    if runtime.ready(target):
        say(f'[跳过] See-through 的运行环境已就绪：{target}')
        return 0
    if not target.resolve().is_relative_to(managed.resolve()):
        raise RuntimeError('See-through 运行环境的目录越界，未开始安装。')
    env = managed_environment(runtime=managed)
    phase('see_through_downloading')
    started = time.perf_counter()
    preference = runtime_preference()
    torch_items = [dict(name=item['file'], path=quote(item['file'], safe=''), sha256=[item['sha256']], size=int(item['size']))
                   for item in lock['packages'].values() if item['source'] == 'pytorch']
    pypi_items = [dict(name=item['file'], path=item['path'], sha256=[item['sha256']], size=int(item['size']))
                  for item in lock['packages'].values() if item['source'] == 'pypi']
    tags = {item['tag'] for item in lock['packages'].values() if item['source'] == 'pytorch'}
    if len(tags) != 1:
        raise RuntimeError(f'锁定清单的 PyTorch 版本不止一种：{sorted(tags)}')
    wheelhouse, house = managed/runtime.WHEELHOUSE, managed/runtime.HOUSE
    wheelhouse.mkdir(parents=True, exist_ok=True)
    house.mkdir(parents=True, exist_ok=True)

    def missing(folder, items):
        return [item for item in items if not ((folder/item['name']).is_file() and (folder/item['name']).stat().st_size == item['size'])]

    def sources_for(sources, folder, items, family):
        wanted = missing(folder, items)
        if not wanted:
            return order_by_preference(sources, preference)
        ranked, measured = rank_sources(sources, max(wanted, key=lambda item: item['size'])['path'], preference)
        say(f'[运行库] {family} 来源测速（各读同一文件的前 512 KiB）：{describe_ranking(ranked, measured)}')
        return ranked

    try:
        mirrors = json.loads((root/'scripts/runtime_sources.json').read_text('utf8')).get('pypi_mirrors') or []
    except (OSError, ValueError):
        mirrors = []
    try:
        used = sources_for(pytorch_sources(root, tags.pop()), wheelhouse, torch_items, 'PyTorch')
        fetch_files(wheelhouse, torch_items, used, family='See-through', display='See-through PyTorch')
        pypi = sources_for(pypi_sources(mirrors), house, pypi_items, 'PyPI')
        fetch_files(house, pypi_items, pypi, family='See-through', display='See-through PyPI')
    except SourcesExhausted as error:
        say(f'[错误] {error}')
        return SOURCES_EXHAUSTED

    # Built in place; the marker is written last, so a folder without it is an unfinished attempt.
    if target.parent.is_dir():
        for stale in target.parent.iterdir():
            if stale.is_dir() and not runtime.ready(stale):
                say(f'[运行库] 清理上次未完成的 See-through 运行环境：{stale.name}')
                shutil.rmtree(stale, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    phase('see_through_installing')
    say('[运行库] 文件都已在本机并通过 SHA-256 校验，正在安装（不再联网）')
    run([sys.executable, '-I', '-X', 'utf8', '-m', 'venv', '--without-pip', target], '创建运行环境',
        env=env, cwd=managed, timeout=300)
    python = runtime.python_path(target)
    requirements = target/'requirements.txt'
    requirements.write_text(''.join(f"{name}=={item['version']} --hash=sha256:{item['sha256']}\n"
                                    for name, item in lock['packages'].items()), 'utf8')
    # --no-cache: uv copies straight from the wheels, leaving no second unpacked copy of torch in its cache.
    run([args.uv, '--no-config', '--no-cache', 'pip', 'install', '--python', python, '--no-index', '--offline', '--no-deps',
         '--require-hashes', '--only-binary', ':all:', '--find-links', wheelhouse, '--find-links', house, '-r', requirements],
        '安装 See-through 的运行环境', env=env, cwd=managed, timeout=1800)
    phase('see_through_checking')
    say('[运行库] 检查 See-through 的运行环境能否载入并用上显卡')
    result = subprocess.run([str(python), '-I', '-X', 'utf8', '-B', str(root/'scripts/see_through_worker.py'), '--self-test'],
                            env=env, cwd=str(target), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=300)
    if result.returncode != 0:
        raise RuntimeError(self_test_problem(result.returncode, result.stdout, result.stderr))
    checked = result.stdout or ''
    report = json.loads(checked.strip().splitlines()[-1])
    if report.get('torch') != lock['packages']['torch']['version'] or report.get('diffusers') != lock['packages']['diffusers']['version']:
        raise RuntimeError(f'See-through 运行环境自检结果不对：{checked[-400:]}')
    if not report.get('cuda'):
        raise RuntimeError('torch 用不上这张显卡（CUDA 12.8 需要较新的 NVIDIA 驱动）：请更新显卡驱动后再试')
    (target/runtime.MARKER).write_text(json.dumps(dict(
        torch=report['torch'], diffusers=report['diffusers'], transformers=report.get('transformers', ''),
        card=report.get('card', ''), lock=runtime.lock_id(root), installed_at=time.strftime('%Y-%m-%dT%H:%M:%S')),
        ensure_ascii=False, indent=1), 'utf8')
    # Older copies (another lock) are no longer used by this program.
    for other in target.parent.iterdir():
        if other.is_dir() and other != target:
            shutil.rmtree(other, ignore_errors=True)
    # The PyPI wheels are installed and nothing else uses them; torch stays in the shared cache for the recognition
    # runtimes (the storage page can clear that cache).
    for item in pypi_items:
        (house/item['name']).unlink(missing_ok=True)
    say(f'[运行库] See-through 的运行环境就绪：{target}（{time.perf_counter() - started:.0f} 秒）')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        say('[错误] ' + ' '.join(str(exc).split()))   # one line: the app reads the reason from this line
        raise SystemExit(1)
