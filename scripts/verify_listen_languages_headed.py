"""Real-window look at 智能听校 in 简体中文, 繁體中文, English and 日本語.

Builds the same project as ``verify_listen_check_headed.py`` from one recognised recording kept
outside the tree, starts the real app on a private desktop with an isolated data folder, and runs
the ``listen-languages`` scenario (``twobyteasr/acceptance/listen_languages_audit.py``): per
language a picture of the list and strip, the details, both menus, the 「修改」 editor, the key
settings and the personal learning panel, and a list of interface text left in another language
or wider than its widget. The pointer is not moved; the workbench volume is zero.

    python -X utf8 scripts/verify_listen_languages_headed.py --output <folder> --recording <folder with clip.wav ...>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


def main() -> int:
    from verify_listen_check_headed import fixture, movie
    from verify_overlay_playback_headed import launch
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='a new folder for result.json and the pictures')
    parser.add_argument('--recording', type=Path, required=True,
                        help='a folder with clip.wav, bench-base.json, fire.json and vad.json of one recognised recording')
    parser.add_argument('--data', type=Path, help='where the isolated user folders and the media copy go (default: the temp folder)')
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s tools/)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--theme', default='plum')
    parser.add_argument('--languages', default='zh,zh-Hant,en,ja')
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise ValueError('A fresh output directory is required')
    recording = args.recording.resolve()
    sound = recording / 'clip.wav'
    if not sound.is_file():
        raise ValueError(f'{sound} is missing')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    base = (args.data or Path(tempfile.gettempdir()) / '2byteasr-listen-check').resolve()
    scratch = base / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='lang-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    with wave.open(str(sound), 'rb') as handle:
        seconds = handle.getnframes()/handle.getframerate()
    media = movie(ffmpeg, sound, base / 'media')
    project, cases = fixture(recording, media, seconds, data / 'project' / 'listen-languages.2byteproj')
    spec = dict(project=str(project), media=str(media), cases=cases, window=[int(v) for v in args.window.split('x')],
                theme=args.theme, languages=[name for name in args.languages.split(',') if name])
    (data / 'cases.json').write_text(json.dumps(spec, ensure_ascii=False, indent=1), 'utf-8')
    code = launch('listen-languages', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FIND'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False)}' if facts else ''))
    print(json.dumps(dict(exit=code, passed=result.get('passed'), findings=result.get('findings'), shots=len(result.get('shots') or []),
                          errors=[e[-3000:] for e in result.get('errors') or []]), ensure_ascii=False, indent=1))
    return 0 if result.get('passed') and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
