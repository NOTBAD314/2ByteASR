"""Real-window check of agent handoff (2026-12-14): a project made only by ``--ai-cut new / style / overlay`` stays
editable in the Studio.

Builds the project with the command line's own functions (a test clip, its SRT, a web theme, an FFV1 overlay with
alpha and a ProRes 4444 one), then starts the real app (this source tree, or a packaged ``--exe``) on a private
desktop with an isolated data folder and runs ``twobyteasr/acceptance/agent_handoff_audit.py``. Offline; the
pointer and the user's desktop are not touched. ``TWOBYTEASR_HANDOFF_ASSETS`` may name a folder with
``clip.mp4``, ``clip.srt``, ``hud-theme.json``, ``overlay.mkv`` and ``overlay-4444.mov`` (say, Remotion renders) to
use instead of the generated ones.

    python -X utf8 scripts/verify_agent_handoff_headed.py --output <project>/tmp/<new folder> --timeout 300
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter

THEME = {'schema': '2byte.web-visual-theme', 'version': 1, 'name': '交接验收字幕条',
         'palette': {'primary': '#36E2FF', 'text': '#FFFFFF'},
         'cueHtml': '<div class="bar"><span class="txt">{{words}}</span></div>',
         'cueCss': '.wt-cue { position: absolute; inset: 0; width: 100%; height: 100%; }\n'
                   '.bar { position: absolute; left: 50%; bottom: 7%; transform: translateX(-50%); padding: 0.4em 1em; '
                   'background: rgba(10,18,28,0.82); border: 2px solid #36E2FF; '
                   'animation: bar-in .3s ease-out both, bar-out .3s ease-in both; '
                   'animation-delay: 0s, calc(var(--wt-dur) - .3s); }\n'
                   '.txt { font-family: var(--wt-font); font-size: var(--wt-size); color: #FFFFFF; }\n'
                   '@keyframes bar-in { from { opacity: 0; } to { opacity: 1; } }\n'
                   '@keyframes bar-out { from { opacity: 1; } to { opacity: 0; } }'}
SRT = ('1\n00:00:00,500 --> 00:00:03,000\n又又又和美少女携手拯救世界了\n\n'
       '2\n00:00:03,500 --> 00:00:06,500\n这次分配到的身份是车队领队\n\n'
       '3\n00:00:07,000 --> 00:00:11,000\n在天灾肆虐的近未来\n')


def _assets(out: Path, tools: Path) -> Path:
    given = os.environ.get('TWOBYTEASR_HANDOFF_ASSETS')
    if given:
        return Path(given)
    folder = out / 'assets'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    run = lambda *args: subprocess.run([str(ffmpeg), '-v', 'error', '-y', *args], check=True, timeout=120)
    run('-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=12', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=12',
        '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(folder / 'clip.mp4'))
    ring = 'color=c=black@0.0:s=640x360:r=30:d=4,format=rgba,drawbox=x=180:y=90:w=160:h=160:color=0x36E2FF@1:t=8'
    run('-f', 'lavfi', '-i', ring, '-c:v', 'ffv1', '-pix_fmt', 'bgra', str(folder / 'overlay.mkv'))
    run('-f', 'lavfi', '-i', ring, '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p10le',
        str(folder / 'overlay-4444.mov'))
    (folder / 'clip.srt').write_text(SRT, encoding='utf-8')
    (folder / 'hud-theme.json').write_text(json.dumps(THEME, ensure_ascii=False), encoding='utf-8')
    return folder


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.timeline.cut_cli import main as ai_cut
    assets = _assets(out, tools)
    project = out / 'projects' / 'agent-handoff' / 'agent-handoff.2byteproj'
    steps = (['new', str(assets / 'clip.mp4'), '--out', str(project), '--subtitles', str(assets / 'clip.srt'),
              '--size', '54', '--align', '2', '--margin-v', '60'],
             ['style', '--project', str(project), '--theme', str(assets / 'hud-theme.json')],
             ['overlay', str(assets / 'overlay.mkv'), '--project', str(project), '--at', '3'],
             ['overlay', str(assets / 'overlay-4444.mov'), '--project', str(project), '--at', '8', '--dur', '3',
              '--pos', '0.75,0.3', '--scale', '0.5'])
    for step in steps:
        if ai_cut(step) != 0:
            raise RuntimeError(f'--ai-cut {step[0]} failed')
    return project


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('agent-handoff', _fixture, __doc__))
