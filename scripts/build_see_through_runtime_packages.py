"""Maintainer tool: write scripts/see_through_runtime_packages.json (2026-12-14).

See-through's runtime (the heavy way of 「AI 拆层」) is downloaded when the user asks for it, not sent with the app.
This lists every file of that runtime (Windows x64, CPython 3.12) with its size and SHA-256: the PyPI ones as PyPI's
JSON API publishes them (so a mainland PyPI mirror serves the same bytes), torch and torchvision from the PyTorch CUDA
12.8 index (its links carry the SHA-256; its mirrors serve the same files).

usage: python -X utf8 scripts/build_see_through_runtime_packages.py
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'scripts' / 'see_through_runtime_packages.json'
PYTHON, ABI, PLATFORM, TAG = 'cp312', 'cp312', 'win_amd64', 'cu128'
# The set See-through ran with on 2026-12-14 (Python 3.12, Windows, RTX 5070 Ti): its inference requirements as far as
# scripts/see_through_worker.py reaches, and what they pulled in.
PYTORCH = {'torch': '2.11.0', 'torchvision': '0.26.0'}
PINS = {
    'accelerate': '1.13.0', 'annotated-doc': '0.0.7', 'annotated-types': '0.8.0', 'anyio': '4.16.0', 'attrs': '26.1.0',
    'certifi': '2026.11.20', 'charset-normalizer': '3.5.3', 'colorama': '0.4.6', 'contourpy': '1.4.0',
    'cycler': '0.12.1', 'diffusers': '0.37.0', 'einops': '0.8.2', 'filelock': '4.5.2', 'fonttools': '4.69.1',
    'fsspec': '2026.9.0', 'h11': '0.16.0', 'hf-xet': '1.8.2', 'httpcore': '1.0.9', 'httpx': '0.29.0',
    'huggingface-hub': '1.7.2', 'idna': '3.22', 'importlib-metadata': '10.2.0', 'Jinja2': '3.1.6',
    'kiwisolver': '1.5.1', 'kornia': '0.8.2', 'kornia-rs': '0.2.0', 'lazy-importer': '0.1.0', 'markdown-it-py': '4.3.0',
    'MarkupSafe': '3.0.4', 'matplotlib': '3.9.4', 'mdurl': '0.1.2', 'mpmath': '1.3.0', 'networkx': '3.7',
    'numpy': '2.2.6', 'opencv-python': '4.13.0.92', 'packaging': '26.4', 'pillow': '12.1.1', 'psd-tools': '1.14.2',
    'psutil': '7.2.2', 'pycocotools': '2.0.11', 'pydantic': '2.14.4', 'pydantic-core': '2.50.5', 'Pygments': '2.21.0',
    'pyparsing': '3.3.3', 'python-dateutil': '4.0.0', 'PyYAML': '6.0.3', 'regex': '2026.12.10', 'requests': '2.34.2',
    'rich': '15.0.0', 'safetensors': '0.7.0', 'scipy': '1.15.3', 'setuptools': '81.0.0', 'shellingham': '1.5.4',
    'sympy': '1.14.0', 'tokenizers': '0.22.2', 'tqdm': '4.67.3', 'transformers': '5.0.0', 'typer': '0.29.3',
    'typer-slim': '0.24.0', 'typing-extensions': '4.16.0', 'typing-inspection': '0.4.5', 'tzdata': '2026.6',
    'urllib3': '2.8.0', 'zipp': '4.1.2',
}


def rank(filename):
    """Lower is better; None when this interpreter cannot use the wheel."""
    if not filename.endswith('.whl'):
        return None
    python, abi, platform = filename[:-4].split('-')[-3:]
    pythons, abis, platforms = python.split('.'), abi.split('.'), platform.split('.')
    if PLATFORM in platforms and PYTHON in pythons and ABI in abis:
        return 0
    if PLATFORM in platforms and 'abi3' in abis and any(tag.startswith('cp3') and int(tag[3:]) <= 12 for tag in pythons):
        return 1
    if 'any' in platforms and 'none' in abis and any(tag in ('py3', 'py2.py3', PYTHON) for tag in pythons):
        return 2
    return None


def pypi(name, release):
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/{release}/json', timeout=60) as response:
        rows = json.load(response)['urls']
    usable = sorted((rank(row['filename']), row['filename'], row) for row in rows if rank(row['filename']) is not None)
    if not usable:
        raise SystemExit(f'{name}=={release}: no wheel for {PYTHON} {PLATFORM}')
    row = usable[0][2]
    prefix = 'https://files.pythonhosted.org/'
    if not row['url'].startswith(prefix + 'packages/'):
        raise SystemExit(f'{name}: unexpected URL {row["url"]}')
    return dict(version=release, source='pypi', file=row['filename'], path=row['url'][len(prefix):],
                sha256=row['digests']['sha256'], size=int(row['size']))


def pytorch(name, release):
    file = f'{name}-{release}+{TAG}-{PYTHON}-{ABI}-{PLATFORM}.whl'
    index = f'https://download.pytorch.org/whl/{TAG}/{name}/'
    with urllib.request.urlopen(index, timeout=60) as response:
        page = response.read().decode('utf-8', 'replace')
    found = re.search(re.escape(file.replace('+', '%2B')) + r'#sha256=([0-9a-f]{64})', page) or \
        re.search(re.escape(file) + r'#sha256=([0-9a-f]{64})', page)
    if not found:
        raise SystemExit(f'{file}: not on {index}')
    request = urllib.request.Request(f'https://download.pytorch.org/whl/{TAG}/{file.replace("+", "%2B")}', method='HEAD')
    with urllib.request.urlopen(request, timeout=60) as response:
        size = int(response.headers['Content-Length'])
    return dict(version=f'{release}+{TAG}', source='pytorch', tag=TAG, file=file, sha256=found.group(1), size=size)


def main():
    packages = {}
    for name, release in PYTORCH.items():
        packages[name] = pytorch(name, release)
    for name, release in PINS.items():
        packages[name] = pypi(name, release)
    for name, item in packages.items():
        print(f"{name}=={item['version']}  {item['file']}  {item['size'] / 2**20:.1f} MB")
    data = dict(note='Generated by scripts/build_see_through_runtime_packages.py; do not edit by hand.',
                python='3.12', platform=PLATFORM, packages=dict(sorted(packages.items(), key=lambda item: item[0].lower())))
    TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf8', newline='\n')
    print(f"{len(packages)} files, {sum(item['size'] for item in packages.values()) / 2**20:.0f} MB -> {TARGET}")


if __name__ == '__main__':
    main()
