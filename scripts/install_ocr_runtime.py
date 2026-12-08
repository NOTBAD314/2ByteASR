"""Create the picture-text scan's RapidOCR runtime: ``<runtime root>\\ocr\\rapidocr-<id>`` (2026-12-08).

User (2026-12-08): most people never open the picture-text scan, so RapidOCR is not sent with
the app; it is downloaded the first time someone uses it.

1. every file in ``scripts/ocr_runtime_packages.json`` (26 wheels, about 106 MB; the PP-OCRv6
   models are inside the rapidocr wheel) is fetched by the app's own downloader: sources are
   measured first, a download resumes, moves to another source when slow, and every file is
   checked against the SHA-256 PyPI publishes;
2. a venv on the app's private Python 3.10, then ``uv pip install`` from those local files only
   (``--no-index --require-hashes``);
3. ``scripts/visual_ocr_worker.py --self-test`` loads the models and reads one picture;
4. the completion marker ``ocr-runtime.json``.

It is its own folder, not a registry role (as the MFA runtime): the recognition runtimes, their
hash table and the update dialog's "runtime changed" check know nothing about it.

Started by ``setup_managed_backend.ps1 -Component ocr`` (which first makes sure uv and the
private Python exist) under that Python.

usage: python -I -X utf8 scripts/install_ocr_runtime.py --root <program folder> --uv <uv.exe>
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8')
    except Exception:  # noqa: BLE001 - a stream without reconfigure keeps its encoding
        pass

SOURCES_EXHAUSTED = 75
HOUSE = Path('download-cache/2byteasr-pypi-files')  # shared with install_managed_backend.py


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--uv', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if str(root) not in sys.path:
        sys.path.append(str(root))
    from twobyteasr.recognition import visual_ocr_runtime as runtime
    from twobyteasr.system.deployment import managed_environment
    from twobyteasr.system.runtime_package_download import (
        SourcesExhausted, describe_ranking, fetch_files, pypi_sources, rank_sources, runtime_preference)

    if os.name != 'nt':
        raise RuntimeError('RapidOCR 识别组件目前只为 Windows 准备。')
    lock = runtime.load_lock(root)
    managed = runtime.runtimes_root()
    target = runtime.runtime_folder(root)
    if runtime.ready(target):
        say(f'[跳过] RapidOCR 识别组件已就绪：{target}')
        return 0
    if not target.resolve().is_relative_to(managed.resolve()):
        raise RuntimeError('RapidOCR 识别组件的目录越界，未开始安装。')
    env = managed_environment(runtime=managed)
    phase('ocr_downloading')
    started = time.perf_counter()
    items = [dict(name=item['file'], path=item['path'], sha256=[item['sha256']], size=int(item['size']))
             for item in lock['packages'].values()]
    house = managed / HOUSE
    house.mkdir(parents=True, exist_ok=True)
    try:
        mirrors = json.loads((root / 'scripts/runtime_sources.json').read_text('utf8')).get('pypi_mirrors') or []
    except (OSError, ValueError):
        mirrors = []
    sources, measured = rank_sources(pypi_sources(mirrors), max(items, key=lambda item: item['size'])['path'],
                                     runtime_preference())
    say(f'[运行库] PyPI 来源测速（各读同一文件的前 512 KiB）：{describe_ranking(sources, measured)}')
    try:
        fetch_files(house, items, sources, family='RapidOCR', display='RapidOCR')
    except SourcesExhausted as error:
        say(f'[错误] {error}')
        return SOURCES_EXHAUSTED

    # Built in place; the marker is written last, so a folder without it is an unfinished attempt.
    if target.parent.is_dir():
        for stale in target.parent.iterdir():
            if stale.is_dir() and not runtime.ready(stale):
                say(f'[运行库] 清理上次未完成的 RapidOCR 识别组件：{stale.name}')
                shutil.rmtree(stale, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    phase('ocr_installing')
    say('[运行库] 文件都已在本机并通过 SHA-256 校验，正在安装（不再联网）')
    run([sys.executable, '-I', '-X', 'utf8', '-m', 'venv', '--without-pip', target], '创建运行环境',
        env=env, cwd=managed, timeout=300)
    python = runtime.python_path(target)
    requirements = target / 'requirements.txt'
    requirements.write_text(''.join(f"{name}=={item['version']} --hash=sha256:{item['sha256']}\n"
                                    for name, item in lock['packages'].items()), 'utf8')
    # --no-cache: uv copies straight from the wheels, leaving no second unpacked copy in its cache.
    run([args.uv, '--no-config', '--no-cache', 'pip', 'install', '--python', python, '--no-index', '--offline', '--no-deps',
         '--require-hashes', '--only-binary', ':all:', '--find-links', house, '-r', requirements],
        '安装 RapidOCR', env=env, cwd=managed, timeout=900)
    phase('ocr_checking')
    say('[运行库] 检查 RapidOCR 能否载入 PP-OCRv6 并识字')
    checked = run([python, '-I', '-X', 'utf8', '-B', root / 'scripts/visual_ocr_worker.py', '--self-test'],
                  'RapidOCR 自检', env=env, cwd=target, timeout=300)
    report = json.loads(checked.strip().splitlines()[-1])
    if not report.get('ready') or report.get('version') != lock['packages']['rapidocr']['version']:
        raise RuntimeError(f'RapidOCR 自检结果不对：{checked[-400:]}')
    (target / runtime.MARKER).write_text(json.dumps(dict(
        rapidocr=report['version'], onnxruntime=report.get('onnxruntime', ''), lock=runtime.lock_id(root),
        sources=[source['label'] for source in sources], installed_at=time.strftime('%Y-%m-%dT%H:%M:%S')),
        ensure_ascii=False, indent=1), 'utf8')
    # Older copies (another lock) are no longer used by this program.
    for other in target.parent.iterdir():
        if other.is_dir() and other != target:
            shutil.rmtree(other, ignore_errors=True)
    # The wheels are installed; nothing else needs these copies.
    for item in items:
        (house / item['name']).unlink(missing_ok=True)
    say(f'[运行库] RapidOCR 识别组件就绪：{target}（{time.perf_counter() - started:.0f} 秒）')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        say(f'[错误] {exc}')
        raise SystemExit(1)
