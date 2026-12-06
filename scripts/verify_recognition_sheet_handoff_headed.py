"""Real-window check: the empty subtitle card and the 识别字幕 sheet's model picker (2026-12-04).

Starts the real app from this source tree on a private desktop with an isolated data folder and
runs the ``recognition-sheet-handoff`` acceptance scenario
(``twobyteasr/acceptance/recognition_sheet_handoff_audit.py``): a project without captions opens,
the 暂无字幕 card is measured, 识别字幕 opens, the primary model picker opens from it and closes.
Offline; no recognition, no AI. Nothing is read from or written to the real user data.

    python -X utf8 scripts/verify_recognition_sheet_handoff_headed.py --output <project>/tmp/<new folder>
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
    "primary_asr_backend": "api", "qwen_asr_api_provider": "openrouter_word",
    "qwen_asr_api_protocol": "openrouter_verbose_json", "qwen_asr_api_model": "microsoft/mai-transcribe-2.5",
    "qwen_asr_api_url": "https://openrouter.ai/api/v1", "firered_asr_backend": "local", "qwen_asr_backend": "off"}}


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
    from twobyteasr.app.sample_project import ensure_sample_project, sample_root
    from twobyteasr.projects.studio_project import project_from_runtime_cues, save_project
    ensure_sample_project()
    fixture = out / 'projects' / 'no-captions' / 'no-captions.2byteproj'
    fixture.parent.mkdir(parents=True)
    fixture = save_project(project_from_runtime_cues(sample_root() / '范例影片.mp4', []), fixture)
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
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='recognition-sheet-handoff',
               TWOBYTEASR_INVOKER_CWD=str(invoker), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    command = [sys.executable, '-B', str(ROOT / 'quick_start.py')]
    cwd = ROOT
    if args.exe is not None:
        exe = args.exe.resolve()
        command, cwd = [str(exe)], exe.parent
        env.pop('TWOBYTEASR_TEST_ROOT', None)          # a package isolates with 2BYTEASR_USER_DATA_ROOT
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
