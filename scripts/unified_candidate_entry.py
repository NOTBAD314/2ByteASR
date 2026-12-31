"""Install the isolated profile before quick_start or a Python worker imports Studio."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys

WORKER = 'twobyte-document.exe'
GPU = 'twobyte_gpu.cp310-win_amd64.pyd'
DEV = Path('artifacts/rust-studio-2-dev')


def directory(root, tag):
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', tag) or tag in {'trials', 'evidence'}:
        raise ValueError('Use a fresh lower-case candidate tag')
    folder = root / DEV / tag
    if folder.resolve() != folder:
        raise ValueError('Redirected candidate path')
    return folder


def profile(root, tag, env):
    request = env.get('TWOBYTEASR_RC1_AUDIT_ROOT')
    if request:
        home = Path(request)
        base = root / 'tmp/rust7'
        marker = home / '.rc1-verification'
        if (not home.is_absolute() or home.resolve() != home or home == base
                or not home.is_relative_to(base) or marker.resolve() != marker
                or not marker.is_file() or marker.read_bytes() != b'isolated'):
            raise ValueError('Unmarked or redirected audit profile')
        for key in ('TWOBYTEASR_ACCEPTANCE_DIR', 'TWOBYTEASR_STARTUP_PROJECT'):
            value = env.get(key)
            if value and not Path(value).resolve().is_relative_to(home):
                raise ValueError('External audit target')
    else:
        home = root / DEV / 'trials' / tag / 'tmp/profile'
    for path in (home, *(home/name for name in ('local', 'roaming', 'config', 'qsettings',
                     'profile', 'models', 'runtimes', 'temp', 'hf-cache', 'torch-cache',
                     'modelscope-cache', 'xdg-cache', 'logs', 'cache'))):
        if path.resolve() != path:
            raise ValueError('Redirected profile')
    return home


def configure(env, app, home):
    # Do not inherit an IDE, developer runtime, test log or previous GUI's profile.
    env.pop('TWOBYTE_DISABLE_RUST_RENDER', None)
    audit = bool(env.get('TWOBYTEASR_RC1_AUDIT_ROOT'))
    for key in tuple(env):
        if (key.startswith(('2BYTEASR_', 'TWOBYTEASR_UPDATE_', 'TWOBYTEASR_ACCEPTANCE_PROFILE'))
                or key.endswith(('_API_KEY', '_ACCESS_TOKEN', '_AUTH_TOKEN'))
                or key in {'TWOBYTEASR_SETTINGS_PATH', 'TWOBYTEASR_MAIN_PYTHON',
                           'TWOBYTEASR_MOSS_PYTHON', 'TWOBYTEASR_DEVELOPER_RUNTIMES',
                           'TWOBYTEASR_STARTUP_TRACE', 'TWOBYTEASR_PROFILE_ROOT',
                           'TWOBYTEASR_CHILD_PROCESS_LOG', 'TWOBYTEASR_EXPORT_LOG_ROOT',
                           'TWOBYTEASR_SEEK_CACHE_ROOT', 'TWOBYTEASR_CACHE_STAGE_LOG',
                           'TWOBYTEASR_NAVIGATION_TRACE_FILE', 'TWOBYTEASR_INTERACTION_LATENCY_PATH',
                           'PYTHONHOME', 'PYTHONPATH', 'HF_TOKEN', 'HUGGINGFACE_HUB_TOKEN'}
                or (not audit and key.startswith(('TWOBYTEASR_STARTUP_PROJECT',
                                                 'TWOBYTEASR_ACCEPTANCE_', 'TWOBYTEASR_INVOKER_CWD')))):
            env.pop(key, None)
    env.update(TWOBYTEASR_PORTABLE_RC1='1', TWOBYTEASR_TEST_ROOT=str(home),
               TWOBYTE_UNIFIED_STUDIO='1', TWOBYTE_UNIFIED_HOME=str(home),
               TWOBYTE_DOCUMENT_EXE=str(app/'native'/WORKER),
               TWOBYTE_RENDER_WORKER=str(app/'native/twobyte-render-worker.exe'),
               TWOBYTEASR_GPU_ENGINE=str(app/'native'/GPU),
               TWOBYTEASR_MPV=str(app/'tools/mpv/mpv.exe'), TUBAI_JOURNAL_MODE='native',
               TWOBYTEASR_DISABLE_UPDATE_CHECK='1', TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_MANAGED_RUNTIME_ONLY='1', TWOBYTEASR_KEEP_OFFICIAL_ALIGNER='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONNOUSERSITE='1',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
               NO_PROXY='127.0.0.1,localhost,::1', PIP_CACHE_DIR=str(home/'pip-cache'),
               UV_CACHE_DIR=str(home/'uv-cache'), CUDA_CACHE_PATH=str(home/'cuda-cache'),
               QT_SHADER_CACHE_DIR=str(home/'shader-cache'), MPLCONFIGDIR=str(home/'mpl'))
    env['2BYTEASR_RUNTIME_ROOT'] = str(home/'runtimes')


def activate():
    app = Path(__file__).resolve().parents[1]
    root = app.parents[3]
    tag = app.parent.name
    if directory(root, tag) / '2ByteASR' != app:
        raise RuntimeError('請從原本的隔離候選目錄啟動')
    info = json.loads((app.parent/'candidate.json').read_bytes())
    if info['tag'] != tag or info['root'] != str(root):
        raise RuntimeError('候選身分或資料位置不符')
    for name in (WORKER, GPU, 'twobyte-render-worker.exe'):
        path = app/'native'/name
        if path.resolve() != path or hashlib.sha256(path.read_bytes()).hexdigest() != info['native'][name]:
            raise RuntimeError(f'候選元件不符：{name}')
    bridge = app/'rust-render/snapshot.py'
    if bridge.resolve() != bridge or hashlib.sha256(bridge.read_bytes()).hexdigest() != info['files']['2ByteASR/rust-render/snapshot.py']:
        raise RuntimeError('候選匯出介面不符')
    home = profile(root, tag, os.environ)
    configure(os.environ, app, home)
    sys.path.insert(0, str(app))
    from scripts import unified_sandbox
    # Rebase the existing source-tree fences for this deeper onedir layout.
    unified_sandbox.TREE = app
    unified_sandbox.ROOT = root
    unified_sandbox.BASE = root / 'tmp/rust7'
    unified_sandbox.TRIAL = root / DEV / 'trials'
    unified_sandbox.install(home)
    os.environ['PYTHONPATH'] = os.pathsep.join((str(app/'scripts/candidate_guard'), str(app)))
    if Path(os.environ['2BYTEASR_USER_DATA_ROOT']) != home/'local':
        raise RuntimeError('未套用候選隔離設定')


if __name__ == '__main__':
    import runpy
    activate()
    sys.argv[0] = str(Path(__file__).resolve().parents[1]/'quick_start.py')
    runpy.run_path(sys.argv[0], run_name='__main__')
