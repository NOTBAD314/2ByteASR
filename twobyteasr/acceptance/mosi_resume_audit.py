"""Real-window audit: 安全取消 and starting the same file again never pays MOSI twice (2026-12-21).

User report: after 安全取消 and a new start the MOSS cloud transcript was
billed again. Runs inside the real application on a private desktop with an
isolated profile (``scripts/verify_mosi_failure_headed.py --scenario
mosi-resume``). MOSI and the proofreading service are loopback stand-ins: no
key, no network, no paid call.

Each case is its own audio file (6 minutes and a little: MOSI gets it as two
requests), cancelled at another moment and started again:

* ``sending``: half of a request's body has reached MOSI;
* ``uploading``: MOSI has the whole body and has not answered yet;
* ``waiting``: MOSI has both requests and is working on them;
* ``proofreading``: the transcript is back, proofreading hangs;
* ``language``: as ``proofreading``, then 识别语言 is changed (MOSI is never
  told a language, so the request would be byte for byte the same).

A second start must reach the hanging proofreading step without one new
upload, and the step card must not say that audio is being uploaded.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

CASES = ('sending', 'uploading', 'waiting', 'proofreading', 'language')


def start_standin(port):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    state = {'posts': [], 'polls': 0, 'chats': 0, 'hold_reply': 0.0, 'hold_task': False, 'open_posts': 0,
             'slow': False, 'receiving': 0, 'unfinished': 0}
    lock = threading.Lock()
    rows = [{'speaker': 'S01', 'text': '大家好，今天继续。', 'start': 1.0, 'end': 2.6},
            {'speaker': 'S01', 'text': '这一段是同一份录音。', 'start': 3.0, 'end': 4.8}]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body):
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            try:
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the app already left

        def do_GET(self):
            if self.path == '/v1/models':
                return self._send(200, {'object': 'list', 'data': [{'id': 'moss-transcribe-diarize-pro'}, {'id': 'fixture'}]})
            state['polls'] += 1
            task = self.path.rsplit('/', 1)[-1]
            if state['hold_task']:
                return self._send(200, {'id': task, 'status': 'PROCESSING', 'retry_after': 2})
            return self._send(200, {'id': task, 'status': 'SUCCESS', 'text': ''.join(r['text'] for r in rows),
                                    'segments': rows})

        def do_POST(self):
            length = int(self.headers.get('Content-Length') or 0)
            chunks, received = [], 0
            while received < length:
                try:
                    block = self.rfile.read(min(1 << 16 if state['slow'] else 1 << 20, length - received))
                except OSError:
                    break
                if not block:
                    break
                state['receiving'] += len(block)
                time.sleep(.05 if state['slow'] else 0)
                chunks.append(block)
                received += len(block)
            body = b''.join(chunks)
            if 'chat/completions' in self.path or 'responses' in self.path:
                state['chats'] += 1
                time.sleep(600)  # proofreading hangs until the run is cancelled
                return
            if received < length:
                state['unfinished'] += 1  # no complete request: nothing to accept or bill
                return
            audio = body[body.find(b'RIFF'):]
            with lock:
                task = f'job-{len(state["posts"]) + 1}'
                state['posts'].append(dict(task=task, bytes=received,
                                           audio=hashlib.sha256(audio[:audio.rfind(b'\r\n--')]).hexdigest()[:16],
                                           at=time.time()))
                state['open_posts'] += 1
            time.sleep(state['hold_reply'])
            self._send(200, {'id': task, 'task_id': task, 'status': 'PENDING', 'retry_after': 2})
            with lock:
                state['open_posts'] -= 1

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    server = Server(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name='mosi-standin').start()
    return server, state


def start(window, out):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox
    from ..diagnostics.build_identity import load_build_identity

    out = Path(out)
    delivery = json.loads((out / 'delivery.json').read_text('utf8'))
    server, standin = start_standin(int(delivery['port']))
    wanted = [case for case in CASES if case in (delivery.get('cases') or CASES)]
    result = dict(passed=False, checks=[], cases={}, screenshots=[], dialogs=[], pid=os.getpid(),
                  executable=sys.executable, build=load_build_identity().to_dict(), delivery=delivery)

    def save():
        result['standin'] = standin
        (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf8')

    def check(name, ok, detail=None):
        # Every case is reported, so one failure does not hide the next.
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()
        return bool(ok)

    def need(name, ok, detail=None):
        if not check(name, ok, detail):
            raise AssertionError(name)

    def pump(seconds=.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(.005)

    def until(condition, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            pump(.1)
            if condition():
                return True
        return False

    def shot(name):
        path = out / f'{len(result["screenshots"]) + 1:02d}-{name}.png'
        window.grab().save(str(path))
        result['screenshots'].append(path.name)

    def modal_guard():
        modal = QApplication.activeModalWidget()
        if not isinstance(modal, QMessageBox):
            return
        text = modal.windowTitle() + ' | ' + modal.text()
        result['dialogs'].append(text)
        accept = next((b for b in modal.buttons() if modal.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole), None)
        if accept is not None and '上传' in text and '重新提交' not in text:
            accept.click()  # the first-run notice that audio leaves this computer
        else:
            modal.reject()

    def idle():
        return not (getattr(window, '_run_in_progress', False) or (window.worker is not None and window.worker.isRunning()))

    def close_dialogs():
        for dialog in QApplication.topLevelWidgets():
            if isinstance(dialog, QDialog) and dialog.isVisible():
                dialog.close()
        pump(.3)

    def begin(case, attempt):
        window._return_to_settings()
        pump(.3)
        until(window.start_button.isEnabled, 40)
        lines.clear()
        QTest.mouseClick(window.start_button, Qt.LeftButton)
        pump(.3)
        need(f'{case}: run {attempt} started', window.worker is not None)

    def cancel(case):
        clicked = time.monotonic()
        QTest.mouseClick(window.cancel_run_button, Qt.LeftButton)
        ended = until(idle, 90)
        waited = round(time.monotonic() - clicked, 1)
        need(f'{case}: 安全取消 ends the run', ended, waited)
        pump(.5)
        close_dialogs()
        return waited

    lines = []
    guard = QTimer(window)

    def sample():
        text = window.progress_stage.text()
        if text and (not lines or lines[-1] != text):
            lines.append(text)

    sampler = QTimer(window)

    def run_case(case):
        media = str(Path(delivery['media'][case]).resolve())
        standin.update(hold_reply=0.0, hold_task=False, slow=case == 'sending', receiving=0)
        window.recognition_language.setCurrentIndex(window.recognition_language.findData('auto'))
        window.import_media([media], replace=True)
        need(f'{case}: media imported', until(lambda: window.media_paths == [media] and window.start_button.isEnabled(), 60))
        before, chats = len(standin['posts']), standin['chats']
        record = result['cases'][case] = {}
        if case == 'uploading':
            standin['hold_reply'] = 7.0
        elif case == 'waiting':
            standin['hold_task'] = True
        begin(case, 1)
        moment = {'sending': lambda: standin['receiving'] >= 1 << 19,
                  'uploading': lambda: standin['open_posts'] >= 1,
                  'waiting': lambda: len(standin['posts']) - before == 2 and standin['open_posts'] == 0
                  }.get(case, lambda: standin['chats'] > chats)
        until(lambda: moment() or idle(), 180)
        need(f'{case}: the moment to cancel was reached', moment(), lines[-5:])
        pump(3 if case == 'waiting' else 0)
        record['first_steps'] = list(lines)
        record['cancel_seconds'] = cancel(case)
        record['first_uploads'] = standin['posts'][before:]
        shot(f'{case}-cancelled')
        until(lambda: standin['open_posts'] == 0, 20)
        standin.update(hold_reply=0.0, hold_task=False, slow=False)
        record['unfinished_uploads'] = standin['unfinished']
        if case == 'language':
            window.recognition_language.setCurrentIndex(window.recognition_language.findData('zh'))
            pump(.3)
        chats = standin['chats']
        begin(case, 2)
        reached = until(lambda: standin['chats'] > chats or idle(), 180) and standin['chats'] > chats
        shot(f'{case}-second-run')
        record['second_steps'] = list(lines)
        if not idle():
            cancel(case)
        uploads = standin['posts'][before:]
        record['uploads'] = uploads
        audio = [row['audio'] for row in uploads]
        repeated = len(audio) - len(set(audio))
        record['paid_twice'] = repeated
        tasks = getattr(window, '_completion_tasks', [])
        record['second_error'] = '' if reached or not tasks else str(getattr(tasks[0][0], 'error', ''))[:600]
        check(f'{case}: the second start reaches proofreading', reached, record['second_error'] or lines[-5:])
        check(f'{case}: no audio was sent to MOSI twice', repeated == 0, uploads)
        if case not in {'sending'}:
            log = window.event_log
            cards = [log.itemWidget(log.item(row)) for row in range(log.count())]
            told = [label.text() for card in cards if card is not None for label in card.findChildren(QLabel)]
            check(f'{case}: the task record says the cloud transcript was reused',
                  sum('没有重新上传' in text for text in told) == 1, [text for text in told if '云端' in text])
        if case in {'proofreading', 'language'}:
            check(f'{case}: the second start does not claim to upload', not any('上传' in line for line in record['second_steps']),
                  record['second_steps'])

    def run():
        try:
            guard.timeout.connect(modal_guard)
            guard.start(200)
            sampler.timeout.connect(sample)
            sampler.start(30)
            window.showNormal()
            window.resize(1440, 900)
            window._return_to_settings()
            pump(.5)
            window.qwen_asr_api_provider.setCurrentIndex(window.qwen_asr_api_provider.findData('mosi_moss_pro'))
            window.qwen_asr_api_model.setText('moss-transcribe-diarize-pro')
            window.qwen_asr_api_url.setText(f'http://127.0.0.1:{delivery["port"]}/v1')
            window.qwen_asr_api_key.setText('sk-loopback-test')
            for name, value in dict(primary_asr_backend='api', qwen_asr_backend='off', firered_asr_backend='off').items():
                combo = getattr(window, name)
                combo.setCurrentIndex(combo.findData(value))
            window.ai_polish.setChecked(True)
            window.ai_grouping.setChecked(False)
            window.legacy.RUNTIME_SETTINGS['glossary']['enabled_glossary_ids'] = []
            window.legacy.RUNTIME_SETTINGS['models']['speaker_source'] = 'single'
            need('save cloud ASR configuration', window._save_asr_configuration(show_feedback=False))
            models = window.legacy.RUNTIME_SETTINGS['models']
            need('MOSS cloud transcript, no local timeline or review', (models['primary_asr_backend'], models['firered_asr_backend'],
                 models['qwen_asr_backend']) == ('api', 'off', 'off'), models)
            for case in wanted:
                try:
                    run_case(case)
                except AssertionError:
                    result['cases'].setdefault(case, {})['error'] = traceback.format_exc()
                    if not idle():
                        window._cancel_run()
                        until(idle, 60)
            result['passed'] = all(item['passed'] for item in result['checks'])
        except Exception:
            result['error'] = traceback.format_exc()
            try:
                shot('failure')
            except Exception:
                pass
        finally:
            guard.stop()
            sampler.stop()
            server.shutdown()
            save()
            QTimer.singleShot(300, close)

    def close():
        result['gui_shutdown'] = True
        save()
        window.result_exit_code = 0  # cancelled tasks are the scenario, not this run
        window.close()
        QApplication.instance().quit()

    QTimer.singleShot(2500, run)
