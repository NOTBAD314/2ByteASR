"""Real-window check: 250 captions move at once, and the keyframe card (2026-12-04).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs the ``caption-transform-keyframes`` acceptance scenario
(``twobyteasr/acceptance/caption_transform_keyframes_audit.py``) on a copied sample project
with 250 captions. Offline; no AI. Nothing is read from or written to the real user data.
The output goes under the project's ``tmp/``.

    python -X utf8 scripts/verify_caption_transform_keyframes_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
COUNT = 250


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.app.sample_project import SAMPLE_SECONDS, ensure_sample_project, sample_root
    from twobyteasr.projects.studio_project import project_from_runtime_cues, save_project
    ensure_sample_project()
    media = sample_root() / '范例影片.mp4'
    step = SAMPLE_SECONDS / COUNT
    cues = [SimpleNamespace(cue_id=f'asr-{index}', start=index * step, end=index * step + step * .9,
                            text=f'这是第 {index} 条游戏实况字幕，内容各不相同 {index * 7919 % 1000}', speaker='S00')
            for index in range(COUNT)]
    project = project_from_runtime_cues(media, cues, generation_metadata={'language': {'code': 'zh', 'requested': 'zh'}})
    path = out / 'projects' / 'captions-250' / 'captions-250.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def main(scenario='caption-transform-keyframes', build=_fixture, about=__doc__, *, after_success=None) -> int:
    from verify_smooth_dialogs_bunny_headed import SETTINGS, _project_root
    parser = argparse.ArgumentParser(description=about)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the project tools/)')
    parser.add_argument('--timeout', type=int, default=300)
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
    tools = (args.tools or invoker / 'tools').resolve()
    fixture = build(out, tools)
    local, roaming = out / 'local', out / 'roaming'
    local.mkdir()
    roaming.mkdir()
    settings = profile / 'local' / '2ByteASR' / '2byteasr_settings.json'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=2), 'utf-8')
    if args.exe is not None:                           # the package reads 2BYTEASR_USER_DATA_ROOT (local/)
        (local / '2ByteASR').mkdir()
        (local / '2ByteASR' / settings.name).write_text(settings.read_text('utf-8'), 'utf-8')
    path = os.pathsep.join([str(tools / 'mpv'), str(tools / 'ffmpeg' / 'bin'), str(tools / 'ffmpeg'),
                            os.environ.get('PATH', '')])
    env = {k: v for k, v in os.environ.items() if not k.startswith('TWOBYTEASR_')}
    env.update(LOCALAPPDATA=str(local), APPDATA=str(roaming), **{'2BYTEASR_USER_DATA_ROOT': str(local)},
               PATH=path, TWOBYTEASR_STARTUP_PROJECT=str(fixture), TWOBYTEASR_TEST_ROOT=str(profile),
               PYTHONUTF8='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONFAULTHANDLER='1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO=scenario,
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
                   shutdown=result.get('gui_shutdown'), frozen=result.get('frozen'), executable=result.get('executable'),
                   checks=[(c['name'], c['passed']) for c in result.get('checks', [])],
                   failed=[c for c in result.get('checks', []) if not c['passed']],
                   metrics=result.get('metrics'), errors=[e[-1500:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if summary['passed'] and after_success is not None:
        return after_success(out, result, command, cwd, env, args.timeout)
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
