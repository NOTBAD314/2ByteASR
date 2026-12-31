"""Does a film that was renamed, moved or recognised again cost anything? The program itself, services that only count.

    python -X utf8 scripts/verify_paid_answers.py --out tmp/<folder> [--exe <2ByteASR.exe>]

Every step starts the program anew (``--paid-answers-audit``) on an isolated profile. Decoding, speech detection, the
cloud worker process, proofreading, punctuation, grouping and saving are the program's own; the recognition service and
the text model are stand-ins on 127.0.0.1, so nothing leaves this computer and nothing is paid. The speech is made with
the Windows voices once and kept in ``<out>/../paid-answers-speech``. ``report.json`` in the output folder has the counts.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
SAID = ['大家好，今天我们继续打排位，先看一下这把的阵容。', '这个英雄现在很强，大家要小心一点。', '我们先拿第一条龙，再去中路。', '我没有闪现，等我一下。',
        '刚才好险，差一点就团灭了。', '现在的钱够买下一件装备，可以推进了。', '记得在墙后面放一个眼。', '很好，再打一波这样的团战就结束了。']
# The text of the captions comes from the stand-in; the voice only has to be speech, in a language Windows always has.
SPOKEN = ['Hello everyone, today we go on playing ranked, let us look at the line up first.', 'This hero is strong now, everybody should be careful.',
          'We take the first dragon and then we go to the middle lane.', 'I have no flash, please wait for me a little.',
          'That was close, we nearly lost the whole team there.', 'Now we have the money for the next item, so we can push.',
          'Remember to put a ward behind the wall.', 'Good, one more fight like this and the game is over.']
SPEAK = '''Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$i = 0
foreach ($line in [IO.File]::ReadAllLines("$PWD\\lines.txt")) { $voice.SetOutputToWaveFile("$PWD\\u$i.wav", $format); $voice.Speak($line); $i++ }
$voice.Dispose()'''


def speech(folder):
    import numpy as np
    import wave
    if not (folder / 'film.mp4').is_file():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'lines.txt').write_text('\n'.join(SPOKEN), 'utf-8')
        subprocess.run(['powershell', '-NoProfile', '-Command', SPEAK], cwd=folder, check=True)
        rng, pieces, rows, at = np.random.default_rng(1), [], [], 0
        for part in range(5):
            for i, text in enumerate(SAID):
                with wave.open(str(folder / f'u{i}.wav')) as f:
                    one = np.frombuffer(f.readframes(f.getnframes()), '<i2').astype(np.float32)
                gap = np.zeros(int(16000 * rng.uniform(.5, 1.3)), np.float32)
                rows.append(dict(start_s=(at + len(gap)) / 16000, end_s=(at + len(gap) + len(one)) / 16000, text=f'第{part + 1}局，' + text))
                pieces += [gap, one]
                at += len(gap) + len(one)
        whole = np.concatenate(pieces)
        whole = np.clip(whole + rng.normal(0, 40, len(whole)), -32000, 32000).astype('<i2')
        with wave.open(str(folder / 'long.wav'), 'wb') as f:
            f.setnchannels(1), f.setsampwidth(2), f.setframerate(16000), f.writeframes(whole.tobytes())
        (folder / 'rows.json').write_text(json.dumps(rows, ensure_ascii=False), 'utf-8')
        subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x33445a:s=320x180:r=30',
                        '-i', str(folder / 'long.wav'), '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', '-b:a', '128k',
                        str(folder / 'film.mp4')], check=True)
    with wave.open(str(folder / 'long.wav')) as f:
        sound = np.frombuffer(f.readframes(f.getnframes()), '<i2').astype(np.float32)
    return json.loads((folder / 'rows.json').read_text('utf-8')), sound


class Services:
    """Both cloud services. ``count`` is what they were asked since ``clear``."""
    def __init__(self, rows, sound, port=0):
        self.rows, self.sound = rows, sound
        self.count, self.proofread, self.refuse, self.seen = {}, [], 0, None          # refuse: with this HTTP status
        services = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                status, answer = services.transcribe(body) if 'transcriptions' in self.path else services.chat(json.loads(body))
                if services.seen:
                    services.seen()
                data = json.dumps(answer, ensure_ascii=False).encode()
                try:
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:                                   # the program was ended meanwhile
                    pass
        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def clear(self):
        self.count = dict.fromkeys(('recognition', 'proofreading', 'punctuation', 'grouping', 'lyrics', 'other'), 0)
        self.proofread = []

    def transcribe(self, body):
        import numpy as np
        self.count['recognition'] += 1
        at = body.index(b'data', body.index(b'RIFF')) + 8
        piece = np.frombuffer(body[at:at + int.from_bytes(body[at - 4:at], 'little')], '<i2').astype(np.float32)
        size = 1 << int(np.ceil(np.log2(len(self.sound) + len(piece))))      # where in the film this piece comes from
        match = np.fft.irfft(np.fft.rfft(self.sound, size) * np.conj(np.fft.rfft(piece, size)), size)[:len(self.sound)]
        start, length = int(match.argmax()) / 16000, len(piece) / 16000
        rows = [dict(start=max(0, r['start_s'] - start), end=min(length, r['end_s'] - start), text=r['text'])
                for r in self.rows if r['start_s'] < start + length - .3 and r['end_s'] > start + .3]
        return 200, dict(text=''.join(r['text'] for r in rows), segments=rows, duration=length, language='zh')

    def chat(self, asked):
        said = asked['messages'][-1]['content']
        user = json.loads(said) if said[:1] == '{' else {}
        version = str(user.get('prompt_version', ''))
        if 'cues' in user:
            kind, reply = 'proofreading', dict(checked_ids=[c['id'] for c in user['cues']], cues=[])
            self.proofread.append(json.dumps(asked, ensure_ascii=False))
        elif version.startswith('zh-pause'):
            kind, reply = 'punctuation', dict(lines=user['lines'])
        elif version.startswith('background-lyrics'):
            kind, reply = 'lyrics', dict(lyrics=[])
        elif 'max_chars' in user:
            kind = 'grouping'
            reply = dict(lines=[p for row in user['text'].split('\n') for p in re.findall('.{1,%d}' % user['max_chars'], row)])
        elif 'groups' in user:
            kind, reply = 'grouping', dict(groups=user['groups'])
        else:
            kind, reply = 'other', {}
        self.count[kind] += 1
        if self.refuse and kind != 'lyrics':
            time.sleep(.5 * (self.count[kind] - 1))              # one after the other, while the rest still waits
            return self.refuse, dict(error=dict(message='refused', code='refused'))
        return 200, dict(id='x', object='chat.completion', model='m', usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2),
                         choices=[dict(index=0, finish_reason='stop', message=dict(role='assistant', content=json.dumps(reply, ensure_ascii=False)))])


class Program:
    def __init__(self, out, services, exe=''):
        self.out, self.services, self.runs = out, services, []
        self.command = [str(exe)] if exe else [sys.executable, '-X', 'utf8', '-B', str(ROOT / 'quick_start.py')]
        profile = out / 'user-data'
        profile.mkdir(parents=True, exist_ok=True)
        clean = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTEASR_', '2BYTEASR_'))}
        self.env = dict(clean, TWOBYTEASR_TEST_ROOT=str(out), LOCALAPPDATA=str(profile), APPDATA=str(profile), QT_QPA_PLATFORM='offscreen',
                        CUDA_VISIBLE_DEVICES='-1', TWOBYTEASR_ALIGNER_DEVICE='cpu', PYTHONUTF8='1', HF_HUB_OFFLINE='1', NO_PROXY='127.0.0.1,localhost',
                        HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', **{'2BYTEASR_USER_DATA_ROOT': str(profile)})
        text = dict(model='stand-in-text', base_url=services.base + '/v1', protocol='openai_compatible_chat')
        self.models = dict(primary_asr_backend='api', qwen_asr_backend='off', firered_asr_backend='off', qwen_asr_api_provider='custom',
                           qwen_asr_api_protocol='openai_transcription', qwen_asr_api_model='stand-in',
                           qwen_asr_api_url=services.base + '/v1/audio/transcriptions', ai_service='custom', provider_profiles=dict(custom=text))
        for role in ('polish', 'group'):
            self.models.update({role + '_provider': 'custom', role + '_model': text['model'], role + '_transport': 'openai_compatible',
                                role + '_base_url': text['base_url'], role + '_protocol': text['protocol']})
        self.switches = dict(enable_ai_polish=True, use_ai_grouping=True, unified_glm_processing=False, enable_qwen_asr_reference=False)

    def recognize(self, label, film, stop=None, **more):
        """One start of the program. ``stop(count)`` true: end it, and every process it started, there and then."""
        import psutil
        self.services.clear()
        path = self.out / f'{len(self.runs):02d}.json'
        path.write_text(json.dumps(dict(film=str(film), models=self.models, switches=self.switches, language='zh', **more), ensure_ascii=False), 'utf-8')
        now = threading.Event()
        self.services.seen = (lambda: stop(self.services.count) and now.set()) if stop else None
        began = time.monotonic()
        process = subprocess.Popen([*self.command, '--paid-answers-audit', str(path)], env=self.env, cwd=self.out, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while process.poll() is None and not now.is_set() and time.monotonic() - began < 300:
            time.sleep(.05)
        ended = process.poll() is None
        if ended:
            whole = psutil.Process(process.pid)
            for one in [*whole.children(recursive=True), whole]:
                one.kill()
            process.wait(30)
        self.services.seen = None
        answer = path.with_suffix('.result.json')
        result = json.loads(answer.read_text('utf-8')) if answer.is_file() else {}
        run = dict(label=label, asked=dict(self.services.count), ended_by_us=ended, seconds=round(time.monotonic() - began, 1),
                   **{k: result.get(k) for k in ('passed', 'status', 'error', 'frozen', 'executable', 'build')}, cues=result.get('cues') or [])
        self.runs.append(run)
        print(f"{label:<44}", run['asked'], len(run['cues']), 'captions', run['seconds'], 's', run['error'] or '', flush=True)
        return run


def walk(program, services, film):
    films = program.out / 'films'
    films.mkdir()
    checks = {}

    def paid(run):
        return sum(v for k, v in run['asked'].items() if k != 'lyrics')          # the question about sung background is never kept

    def words(run):
        return re.sub(r'\W', '', ''.join(cue[2] for cue in run['cues']))
    one = films / 'OBS 2026-12-24 直播.mp4'
    shutil.copyfile(film, one)
    first = program.recognize('first', one)
    checks['the first time everything is asked'] = first['asked']['recognition'] > 5 and first['asked']['proofreading'] > 0 and first['asked']['punctuation'] > 0
    again = program.recognize('again', one)
    one = one.rename(films / '抽卡.mp4')
    renamed = program.recognize('renamed', one)
    (films / '整理好').mkdir()
    one = Path(shutil.move(one, films / '整理好' / one.name))
    os.utime(one, (1.7e9, 1.7e9))
    moved = program.recognize('moved, another time of change', one)
    for run in (again, renamed, moved):
        checks[f"{run['label']}: nothing is paid"] = run['passed'] and paid(run) == 0
        checks[f"{run['label']}: the same captions"] = run['cues'] == first['cues']

    two = films / 'OBS 中断.mp4'
    two.write_bytes(film.read_bytes() + b'\0' * 64)
    cut = program.recognize('ended while proofreading', two, stop=lambda count: count['proofreading'] >= 3)
    two = two.rename(films / '中断后改名.mp4')
    rest = program.recognize('renamed, the rest', two)
    checks['ended half way: the recognition is not paid again'] = cut['ended_by_us'] and rest['passed'] and rest['asked']['recognition'] == 0
    checks['ended half way: the rest is asked'] = rest['asked']['proofreading'] > 0

    three = films / '密钥失效.mp4'
    three.write_bytes(film.read_bytes() + b'\0' * 128)
    for services.refuse, label in ((402, 'the balance is empty'), (401, 'the key is refused')):
        refused = program.recognize(label, three)
        checks[f'{label}: every word is there'] = refused['passed'] and words(refused) == words(first)
    services.refuse = 0
    mended = program.recognize('the key is in order again', three)
    checks['a refused key: asked again once it works'] = mended['asked']['proofreading'] > 0 and mended['asked']['punctuation'] > 0 and mended['asked']['recognition'] == 0
    checks['a refused key: and then kept'] = paid(program.recognize('once more', three)) == 0

    def told(word):
        return sum(word in asked for asked in services.proofread)
    four = films / '录像 0001.mp4'
    four.write_bytes(film.read_bytes() + b'\0' * 192)
    program.recognize('before there are notes', four)
    four = four.rename(films / '小云直播 排位.mp4')
    noted = program.recognize('renamed so that the notes apply', four, streamer='小云直播', summary='主播小云，阿白是她的猫。')
    checks['notes: the proofreader is asked again with them'] = 0 < told('阿白') == noted['asked']['proofreading'] and noted['asked']['recognition'] == 0
    notes = [p for p in program.out.rglob('knowledge/**/*.md') if '阿白' in p.read_text('utf-8')]
    if len(notes) == 1:
        notes[0].write_text(notes[0].read_text('utf-8').replace('## 名称', '## 名称\n- 鎖暝 — 新角色'), 'utf-8')      # 备注 is never sent
        edited = program.recognize('the notes were edited', four)
        checks['notes: and again after an edit'] = 0 < told('鎖暝') == edited['asked']['proofreading'] and edited['asked']['recognition'] == 0
        checks['notes: and then kept'] = paid(program.recognize('the same notes', four)) == 0
    else:
        checks['notes: and again after an edit'] = False
    checks['every other run finished'] = all(run['passed'] for run in program.runs if run is not cut)
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--exe', default='')
    args = parser.parse_args()
    out = args.out.resolve()
    if 'tmp' not in out.parts or out.exists():
        parser.error('--out is a new folder under tmp')
    out.mkdir(parents=True)
    ready = out.parent / 'paid-answers-speech'
    services = Services(*speech(ready))
    program = Program(out, services, args.exe)
    checks = walk(program, services, ready / 'film.mp4')
    services.server.shutdown()
    report = dict(passed=all(checks.values()), checks=checks, runs=[{**r, 'cues': len(r['cues'])} for r in program.runs])
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), 'utf-8')
    for name, ok in checks.items():
        print('ok  ' if ok else 'FAIL', name)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
