"""Real-window check: any subject goes from the AI panel to the video as its author drew it (2026-12-31).

Starts the real app from this tree on a private desktop with a data folder of its own and runs the
``caption-subjects`` scenario (``twobyteasr/acceptance/caption_subjects_audit.py``). The text AI is a stand-in on
127.0.0.1 with the hand-written answers of ``tests/caption_subjects.py``; no provider is called. The tree needs
``native/`` and ``tools/`` beside its sources, as in a package.

    python -X utf8 scripts/verify_caption_subjects_headed.py --output <tree>/tmp/<new folder> [--only minecraft ink]
"""
from __future__ import annotations

import argparse
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]


def stand_in(cases, log):
    """The text AI: which stage is asked is written in the first line, which subject in the data that follows."""
    def answer(prompt):
        stage = re.match(r'\[phase:(\w+)\]', prompt)
        case = next((c for c in cases.values() if json.dumps(c['text'], ensure_ascii=False) in prompt), None)
        if stage is None or case is None:
            return None
        if stage[1] == 'direction':
            count = int(re.search(r'给 (\d) 个', prompt)[1])
            return dict(ideas=[dict(name=f'方案{n + 1}', design=f'{case["subject"]}：画面主角按题意画，字在下方，进场利落，读完安静退场。') for n in range(count)])
        if stage[1] == 'geometry':
            return dict(studies=[dict(name='一稿', layers=case['layers']), dict(name='二稿', layers=case['layers'][:1])])
        return dict(lettering=dict(style=case['style']), motion=dict(score=case['score'])).get(stage[1])

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
            content = body['messages'][-1]['content']
            prompt = content if isinstance(content, str) else ''.join(p.get('text', '') for p in content)
            reply = answer(prompt)
            log.append(dict(path=self.path, stream=bool(body.get('stream')), chars=len(prompt), prompt=prompt, answered=reply is not None))
            text = json.dumps(reply if reply is not None else {}, ensure_ascii=False)
            usage = dict(prompt_tokens=len(prompt), completion_tokens=len(text), total_tokens=len(prompt) + len(text))
            if body.get('stream'):
                rows = [dict(choices=[dict(index=0, delta=dict(content=text), finish_reason=None)]),
                        dict(choices=[dict(index=0, delta={}, finish_reason='stop')], usage=usage)]
                data = ''.join('data: ' + json.dumps(dict(id='x', object='chat.completion.chunk', model='stand-in', **r), ensure_ascii=False) + '\n\n'
                               for r in rows) + 'data: [DONE]\n\n'
                kind = 'text/event-stream'
            else:
                data = json.dumps(dict(id='x', object='chat.completion', model='stand-in', usage=usage,
                                       choices=[dict(index=0, message=dict(role='assistant', content=text), finish_reason='stop')]), ensure_ascii=False)
                kind = 'application/json'
            raw = data.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--only', nargs='*')
    parser.add_argument('--older', type=int, default=4, help='how many designs of before 2026-12-31 to look at')
    parser.add_argument('--timeout', type=int, default=580)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'tmp'):
        raise ValueError('A fresh output directory under the tree\'s tmp/ is required')
    for name in ('local', 'roaming', 'temp', 'config'):
        (out / name).mkdir(parents=True)
    from tests.caption_subjects import ALL
    cases = {k: v for k, v in ALL.items() if not args.only or k in args.only}
    film = out / 'film.mp4'
    lengths = {k: round(v.get('seconds', 3) * 1000) for k, v in cases.items()}
    total = (sum(lengths.values()) + 500 * len(lengths) + 3500 * args.older + 3000) / 1000
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    f'gradients=s=1280x720:r=30:d={total}:c0=0x3b4a5a:c1=0x8a9a86:c2=0xc9b89a:c3=0x4a4458:speed=0.01', '-f', 'lavfi', '-i',
                    f'sine=frequency=330:duration={total}', '-shortest', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                    str(film)], check=True, timeout=180)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out)
    from twobyteasr.test_isolation import install
    install()
    log = []
    server = stand_in(cases, log)
    from twobyteasr.storage import settings as settings_module
    from twobyteasr.providers.llm_config import activate_ai_service, save_api_key_for, update_active_profile
    settings = copy.deepcopy(settings_module.DEFAULT_SETTINGS)
    address = f'http://127.0.0.1:{server.server_port}/v1'
    activate_ai_service(settings, 'custom')
    update_active_profile(settings, base_url=address, model='stand-in')
    settings_module.save_runtime_settings(settings, out / 'config')
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, hydrate_media_contract, save_project
    from twobyteasr.studio.studio_helpers import probe_media_identity
    project = SubtitleProject(media=StudioMedia(str(film), duration_ms=round(total * 1000), width=1280, height=720))
    at, shown = 500, {}
    for ident, length in lengths.items():
        project.cues.append(StudioCue(id=ident, start_ms=at, end_ms=at + length, text=cases[ident]['text'], speaker_id='', style_id=''))
        at += length + 500
    from tests.test_old_caption_designs import SAVED, theme_of
    for n, row in enumerate(SAVED[::max(1, len(SAVED) // args.older)][:args.older] if args.older else ()):
        ident, name, theme = f'older{n}', row['name'], theme_of(row).to_dict()
        project.style_recipes[f'older-style-{n}'] = dict(name=name, webTheme=theme)
        project.cues.append(StudioCue(id=ident, start_ms=at, end_ms=at + 3000, text='这次终于找到出口了', speaker_id='', style_id=f'older-style-{n}'))
        shown[ident] = name
        at += 3500
    hydrate_media_contract(project, probe_media_identity(str(film)))
    save_project(project, out / 'subjects.2byteproj')
    (out / 'subjects.json').write_text(json.dumps(dict(subjects=cases, older=shown), ensure_ascii=False), 'utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTE', 'TUBAI', '2BYTEASR'))}
    env.update(LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'), TEMP=str(out / 'temp'), TMP=str(out / 'temp'),
               TWOBYTEASR_TEST_ROOT=str(out), PYTHONUTF8='1', PYTHONFAULTHANDLER='1', PYTHONDONTWRITEBYTECODE='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', QT_QPA_PLATFORM='windows',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='caption-subjects',
               TWOBYTEASR_STARTUP_PROJECT=str(out / 'subjects.2byteproj'), TWOBYTEASR_STARTUP_OPEN_STUDIO='1',
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_AI_TEXT_ONLY='1',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', NO_PROXY='127.0.0.1,localhost')
    from isolated_windows_desktop import run_on_desktop
    started = time.monotonic()
    try:
        code = run_on_desktop([sys.executable, '-B', str(ROOT / 'quick_start.py')], cwd=ROOT, env=env, output=out / 'process', timeout=args.timeout)
    except TimeoutError as error:
        code = str(error)
    server.shutdown()
    (out / 'requests.json').write_text(json.dumps(log, ensure_ascii=False, indent=1), 'utf-8')
    path = out / 'result.json'
    result = json.loads(path.read_text('utf-8')) if path.exists() else {}
    summary = dict(passed=bool(result.get('passed') and result.get('gui_shutdown')), exit=code, seconds=round(time.monotonic() - started),
                   checked=len(result.get('checks', [])), failed=[c for c in result.get('checks', []) if not c['passed']],
                   requests=len(log), unanswered=sum(not r['answered'] for r in log), dialogs=result.get('dialogs'),
                   errors=[e[-1800:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
