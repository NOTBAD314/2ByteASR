"""Real-window check: smooth dialogs and a still 兔白 while a project loads (2026-12-03).

Starts the real app from this source tree on a private desktop with an isolated data folder and
runs the ``smooth-dialogs-bunny`` acceptance scenario
(``twobyteasr/acceptance/smooth_dialogs_bunny_audit.py``): AI 文字服务设置 and the primary model
picker open (motion frames, black edges, the held picture under the dim), then the project
library and a copied sample project open with 兔白 folded on Home (the loading starts at once;
she and the card's bunny stand still, she where she was, while it loads). Offline; no AI. Nothing is read
from or written to the real user data. The output goes under the project's ``tmp/``.

    python -X utf8 scripts/verify_smooth_dialogs_bunny_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SETTINGS = {"schema_version": 1, "models": {
    "primary_asr_backend": "api", "qwen_asr_api_provider": "mosi_moss_pro",
    "qwen_asr_api_protocol": "mosi_transcriptions", "qwen_asr_api_model": "moss-transcribe-diarize-pro",
    "qwen_asr_api_url": "https://api.mosi.cn/v1", "firered_asr_backend": "qwen_aligner", "qwen_asr_backend": "off"}}


def _project_root() -> Path:
    """The project root whose tmp/ takes the output (a tree under sources/ uses the project's)."""
    return ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--zoom', type=int, default=120)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the project tools/)')
    parser.add_argument('--timeout', type=int, default=420)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    parser.add_argument('--visible', action='store_true',
                        help="on the current desktop (screen pictures of the bunny's own window; a private desktop grabs black)")
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    profile = out / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.app import ui_zoom
    ui_zoom.set_zoom_percent(args.zoom)
    from verify_ui_polish_headed import _fixture
    fixture = _fixture(out)
    local, roaming = out / 'local', out / 'roaming'
    local.mkdir()
    roaming.mkdir()
    settings = profile / 'local' / '2ByteASR' / '2byteasr_settings.json'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=2), 'utf-8')
    if args.exe is not None:                           # the package reads 2BYTEASR_USER_DATA_ROOT (local/)
        (local / '2ByteASR').mkdir()
        (local / '2ByteASR' / settings.name).write_text(settings.read_text('utf-8'), 'utf-8')
    tools = (args.tools or invoker / 'tools').resolve()
    path = os.pathsep.join([str(tools / 'mpv'), str(tools / 'ffmpeg' / 'bin'), str(tools / 'ffmpeg'),
                            os.environ.get('PATH', '')])
    env = {k: v for k, v in os.environ.items() if not k.startswith('TWOBYTEASR_')}
    env.update(LOCALAPPDATA=str(local), APPDATA=str(roaming), **{'2BYTEASR_USER_DATA_ROOT': str(local)},
               PATH=path, TWOBYTEASR_STARTUP_PROJECT=str(fixture), TWOBYTEASR_TEST_ROOT=str(profile),
               PYTHONUTF8='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONFAULTHANDLER='1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='smooth-dialogs-bunny',
               TWOBYTEASR_INVOKER_CWD=str(invoker), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    command = [sys.executable, '-B', str(ROOT / 'quick_start.py')]
    cwd = ROOT
    if args.exe is not None:
        exe = args.exe.resolve()
        command, cwd = [str(exe)], exe.parent
        env.pop('TWOBYTEASR_TEST_ROOT', None)          # a package isolates with 2BYTEASR_USER_DATA_ROOT
    if args.visible:
        import subprocess
        (out / 'process').mkdir()
        try:
            code = subprocess.run(command, cwd=cwd, env=env, timeout=args.timeout,
                                  stdout=open(out / 'process' / 'stdout.log', 'wb'),
                                  stderr=open(out / 'process' / 'stderr.log', 'wb')).returncode
        except subprocess.TimeoutExpired:
            code = -1
    else:
        from isolated_windows_desktop import run_on_desktop
        code = run_on_desktop(command, cwd=cwd, env=env, output=out / 'process', timeout=args.timeout)
    path = out / 'result.json'
    result = json.loads(path.read_text('utf-8')) if path.exists() else dict(passed=False, error='no result')
    summary = dict(passed=bool(result.get('passed')) and code == 0 and bool(result.get('gui_shutdown')), exit=code,
                   shutdown=result.get('gui_shutdown'),
                   checks=[(c['name'], c['passed']) for c in result.get('checks', [])],
                   failed=[c for c in result.get('checks', []) if not c['passed']],
                   metrics=result.get('metrics'), errors=[e[-1500:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
