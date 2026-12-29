"""斷句做到一半程序沒了，重跑時：只問沒答完的句子，而且問的是使用者為斷句選的那個服務。

校對選 CLI 帳號、斷句選本機服務（和 ``test_line_breaking_goes_to_the_service_chosen_for_it.py`` 同一種設定）。
設定由設定頁自己的存檔函式產生、存成真的設定檔；程序、工作台頁面、HTTP 連線都是真的，收件的兩邊是替身，字幕是合成的。

``python -m tests.test_unfinished_line_breaks_go_to_the_chosen_service <page|film> <資料夾> <設定檔>`` 是被強制結束的那個程序。
"""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from tests import line_break_child as lab
from tests.test_line_breaking_goes_to_the_service_chosen_for_it import FAKE, role, saved

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'local-model'


class LocalService:
    """OpenAI 相容的本機服務。記下每次收到的句子；``dies_at``：收到第幾次請求時，把送出的程序強制結束。"""

    def __init__(self):
        self.asked, self.dies_at, self.client = [], 0, None
        service, turn = self, threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                asked = json.loads(request['messages'][-1]['content'])
                with turn:
                    service.asked.append([row['text'] if 'text' in row else ' '.join(row['words'].values())
                                          for row in asked.get('cues') or asked['utterances']])
                    if len(service.asked) == service.dies_at:
                        service.client.kill()
                        return
                reply = ({'results': [{'cue_id': cue['cue_id'], 'action': 'split', 'split_after_chars': [5]} for cue in asked['cues']]}
                         if 'cues' in asked else {'breaks': {row['id']: lab.breaks_of(row, 'en') for row in asked['utterances']}})
                body = json.dumps({'id': 'x', 'object': 'chat.completion', 'model': MODEL, 'choices': [{
                    'index': 0, 'finish_reason': 'stop',
                    'message': {'role': 'assistant', 'content': json.dumps(reply)}}]}).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}/v1'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def services():
    pair = LocalService(), LocalService()
    yield pair
    for service in pair:
        service.server.shutdown()
        service.server.server_close()


@pytest.fixture(params=['page', 'film'])
def run(request, tmp_path):
    """``run(服務, 第幾次請求時被強制結束)``：斷句選這個服務，開一個新程序斷句。"""
    log = tmp_path / 'cli.jsonl'
    lab.make_project(tmp_path)

    def start(service, dies_at=0):
        settings = tmp_path / 'settings.json'
        settings.write_text(json.dumps(saved(correction=role('claude_code_cli', model='sonnet'),
                                             line_breaking=role('custom', base_url=service.base, model=MODEL))), encoding='utf-8')
        service.asked.clear()
        env = dict(os.environ, PYTHONIOENCODING='utf-8', NO_PROXY='127.0.0.1', no_proxy='127.0.0.1', FAKE_LOG=str(log),
                   FAKE_FLAVOR='claude', FAKE_REPLY='ok', TWOBYTEASR_CLAUDE_CODE_EXECUTABLE=str(FAKE))
        service.client = subprocess.Popen([sys.executable, '-m', __spec__.name, request.param, str(tmp_path), str(settings)],
                                          cwd=ROOT, env=env, text=True, encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        service.dies_at = dies_at
        out, err = service.client.communicate(timeout=90)
        assert (service.client.returncode != 0) == bool(dies_at), err[-2000:]
        told = [json.loads(line)['stdin'] for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
        assert not any('今天很热' in text or 'office' in text for text in told), '字幕被交給了校對用的 CLI 帳號'
        return [list(batch) for batch in service.asked]
    return start


def test_only_the_unanswered_captions_go_to_the_service_chosen_for_line_breaking(run, services):
    first = run(services[0], 3)
    assert [len(batch) for batch in first] == [40, 40, 20]
    assert run(services[0]) == [first[2]]               # 沒答完的那 20 句，一句不多


def test_a_service_chosen_after_the_crash_is_asked_everything_even_under_the_same_model_name(run, services):
    """舊服務的回答不能冒充新服務的：兩個自訂服務常常用同一個模型名，只有地址不同。"""
    run(services[0], 3)
    services[0].asked.clear()
    assert sum(len(batch) for batch in run(services[1])) == lab.LINES
    assert services[0].asked == []


def main(entry, folder, settings):
    from twobyteasr.providers import agent_cli_providers as agents
    from twobyteasr.storage.settings import save_runtime_settings
    save_runtime_settings(json.loads(Path(settings).read_text(encoding='utf-8')))
    with mock.patch.object(agents.ClaudeCodeCLIProvider, '_launch_prefix', lambda _self: [sys.executable, str(FAKE)]):
        if entry == 'page':
            with lab.studio_page(Path(folder) / 'main.2byteproj') as page, \
                    mock.patch('twobyteasr.studio.studio_realign.measure', lab.measured):
                lab.break_all(page)
                lab.save(page)
        else:
            lab.film('en', Path(folder), SimpleNamespace())
    print('ok', flush=True)
    lab.leave()


if __name__ == '__main__':
    from twobyteasr.test_isolation import install
    install()
    main(*sys.argv[1:])
