"""Real-window check: a recognition started inside Studio always reaches its end (2026-12-31).

Starts the real app from this source tree on a private desktop with a data folder of its own, runs the
``studio-recognition`` scenario (``twobyteasr/acceptance/studio_recognition_audit.py``) and plays the cloud
service on 127.0.0.1: no key, no network, no paid call.

It runs in **daily mode**. A package under test runs in the fenced trial mode instead, where an older
project may be replaced; the fault of 2026-12-31 (every recognition of the daily refused its own result)
could therefore only be seen here. The tree needs ``native/`` and ``tools/`` beside its sources, as in a package.

    python -X utf8 scripts/verify_studio_recognition_headed.py --output <tree>/tmp/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
GUARD = '''import os
from pathlib import Path
if os.environ.get('TWOBYTEASR_DAILY_SOURCE'):
    import sys
    sys.path.insert(0, os.environ['TWOBYTEASR_DAILY_SOURCE'])
    from twobyteasr.system.studio_mode import activate_daily
    activate_daily(Path(os.environ['TWOBYTEASR_DAILY_SOURCE']))
'''


def service(segments):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    state = dict(mode='normal', uploads=0, polls=0)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, code=200):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.startswith('/control/'):
                state['mode'] = self.path.rsplit('/', 1)[1]
                return self.reply({})
            if self.path == '/v1/models':
                return self.reply(dict(object='list', data=[dict(id='moss-transcribe-diarize-pro')]))
            state['polls'] += 1
            task = self.path.rsplit('/', 1)[1].split('?')[0]
            if state['mode'] == 'slow':
                return self.reply(dict(id=task, status='PROCESSING', retry_after=2))
            if state['mode'] == 'fail':
                return self.reply(dict(id=task, status='FAILED', error=dict(message='stand-in failure')))
            said = [dict(s, text=s['text'].replace(*WORDS)) if state['mode'] == 'other-words' else s for s in segments]
            self.reply(dict(id=task, status='SUCCESS', text=''.join(s['text'] for s in said), segments=said))

        def do_POST(self):
            left = int(self.headers.get('Content-Length') or 0)
            while left:
                left -= len(self.rfile.read(min(65536, left)))
            state['uploads'] += 1
            self.reply(dict(id=f"loop{state['uploads']}", task_id=f"loop{state['uploads']}", status='PENDING',
                            retry_after=2))

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


WORDS = ('silver castle', 'golden castle')
SENTENCES = ('Good evening everyone, tonight we visit the silver castle.', 'The old gate is still locked, so we walk around.',
             'I can hear somebody singing behind that wall.', 'Please wait here while I look for the key.',
             'There it is, right under the wooden bench.', 'Now we can finally open the door together.')
SPEAK = r'''param([string]$Folder)
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoiceByHints('NotSet', 'NotSet', 0, 'en-US')
$form = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$n = 0
foreach ($line in Get-Content -Encoding UTF8 (Join-Path $Folder 'lines.txt')) {
  $voice.SetOutputToWaveFile((Join-Path $Folder "$n.wav"), $form); $voice.Speak($line); $n++ }
$voice.Dispose()
'''


def film(out):
    """Six sentences read by a Windows voice, four times over, on a plain picture."""
    folder = out / 'sound'
    folder.mkdir()
    (folder / 'lines.txt').write_text('\n'.join(SENTENCES), 'utf-8')
    (folder / 'speak.ps1').write_text(SPEAK, 'utf-8-sig')
    subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(folder / 'speak.ps1'),
                    '-Folder', str(folder)], check=True, timeout=120)
    pause = bytes(2 * 11200)
    pcm, segments = bytearray(pause), []
    for _ in range(4):
        for number, text in enumerate(SENTENCES):
            with wave.open(str(folder / f'{number}.wav'), 'rb') as clip:
                spoken = clip.readframes(clip.getnframes())
            segments.append(dict(speaker='S01', text=text, start=round(len(pcm) / 32000, 3),
                                 end=round((len(pcm) + len(spoken)) / 32000, 3)))
            pcm += spoken + pause
    with wave.open(str(folder / 'speech.wav'), 'wb') as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(16000)
        target.writeframes(bytes(pcm))
    path = out / 'film.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'color=c=0x2b3a4a:s=640x360:r=30', '-i', str(folder / 'speech.wav'), '-shortest', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', str(path)], check=True, timeout=300)
    return path, segments


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=580)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'tmp'):
        raise ValueError('A fresh output directory under the tree\'s tmp/ is required')
    out.mkdir(parents=True)
    media, segments = film(out)
    server, state = service(segments)
    (out / 'guard').mkdir()
    (out / 'guard/sitecustomize.py').write_text(GUARD, 'utf-8')
    for name in ('local', 'roaming', 'user', 'temp'):
        (out / name).mkdir()
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
    first = out / 'projects/first/first.2byteproj'          # an audited window opens with a project of its own
    first.parent.mkdir(parents=True)
    save_project(SubtitleProject(media=StudioMedia(path='', display_name='first', duration_ms=0)), first)
    settings = json.dumps(dict(schema_version=1, models=dict(primary_asr_backend='api', firered_asr_backend='off',
                                                             qwen_asr_backend='off', speaker_source='single')))
    (out / 'config').mkdir()                                # beside local/: where an audited window keeps them
    (out / 'config/2byteasr_settings.json').write_text(settings, 'utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTE', 'TUBAI', '2BYTEASR'))}
    url = f'http://127.0.0.1:{server.server_port}'
    env.update(LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'), TEMP=str(out / 'temp'),
               TMP=str(out / 'temp'), **{'2BYTEASR_USER_DATA_ROOT': str(out / 'local')},
               TWOBYTEASR_TEST_ROOT=str(out / 'profile'), TWOBYTEASR_DAILY_SOURCE=str(ROOT),
               PYTHONPATH=os.pathsep.join((str(out / 'guard'), str(ROOT))), PYTHONUTF8='1', PYTHONFAULTHANDLER='1',
               PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', CUDA_VISIBLE_DEVICES='-1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='studio-recognition',
               TWOBYTEASR_STARTUP_PROJECT=str(first),
               TWOBYTEASR_INVOKER_CWD=str(ROOT), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_RAISE='1',
               QT_QPA_PLATFORM='windows', NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9',
               HTTPS_PROXY='http://127.0.0.1:9',
               TWOBYTEASR_STUDIO_RECOGNITION=json.dumps(dict(url=url, media=str(media), word=WORDS[0], other=WORDS[1])))
    from isolated_windows_desktop import run_on_desktop
    started = time.monotonic()
    try:
        code = run_on_desktop([sys.executable, '-B', str(ROOT / 'quick_start.py')], cwd=ROOT, env=env,
                              output=out / 'process', timeout=args.timeout)
    except TimeoutError as error:
        code = str(error)
    path = out / 'result.json'
    result = json.loads(path.read_text('utf-8')) if path.exists() else {}
    summary = dict(passed=bool(result.get('passed') and result.get('daily') and result.get('gui_shutdown'))
                   and code == 2,                          # the program answers with its last run: cancelled
                   exit=code, seconds=round(time.monotonic() - started), daily=result.get('daily'), service=state,
                   failed=[c for c in result.get('checks', []) if not c['passed']],
                   checked=len(result.get('checks', [])), metrics=result.get('metrics'),
                   dialogs=result.get('dialogs'), errors=[e[-1500:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
