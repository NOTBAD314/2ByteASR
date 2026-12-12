import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time

import numpy as np
import pytest
import requests

import subtitle_core
from .test_r5_tls import https_server
from twobyteasr.recognition import asr
from twobyteasr.recognition.asr_request_budget import Exhausted, RequestBudget


def test_accepted_slow_response_cannot_outlast_chunk_deadline(monkeypatch):
    received=[]
    release=threading.Event()
    class Server(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            body=self.rfile.read(int(self.headers['Content-Length']))
            received.append((self.headers.get('Authorization'),len(body)))
            answer=json.dumps({'text':'ok','segments':[],'words':[]}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(answer)));self.end_headers()
            try:
                for b in answer:
                    self.wfile.write(bytes([b]));self.wfile.flush()
                    if release.wait(.09):break
            except (OSError, ConnectionError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Server)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    monkeypatch.setenv('NO_PROXY','127.0.0.1,localhost')
    endpoint=dict(provider='custom',protocol='openai_transcription',model='local-fake',
                  url=f'http://127.0.0.1:{server.server_port}/v1/audio/transcriptions',api_key='test-only')
    try:
        start=time.monotonic()
        budget=RequestBudget(seconds=1.2);endpoint['_chunk_budget']=budget
        with pytest.raises((Exhausted, RuntimeError)):
            asr.call_qwen_asr_api(np.zeros(16000,dtype=np.float32),'',endpoint=endpoint)
        elapsed=time.monotonic()-start
        print('slow response seconds',round(elapsed,3),'posts',len(received))
        assert received and len(received)==1 and received[0][0]=='Bearer test-only' and received[0][1]>32000
        assert elapsed < 1.7 and budget.exhausted()
    finally:
        release.set();server.shutdown();server.server_close();thread.join(2)

@pytest.mark.parametrize(('desktop_entry','copies'),[(False,1),(False,600000),(True,600000)])
def test_transport_preserves_body_headers_and_json(monkeypatch,desktop_entry,copies):
    import hashlib
    from pathlib import Path
    import sys
    from twobyteasr.providers import cloud_api_worker,cloud_http_post
    from twobyteasr.system import processes
    launched, received = [], []
    real = processes.popen_hidden_subprocess
    def remember(argv,**kw):
        assert 'test-token' not in str(argv) and 'test-token' not in str(kw.get('env',{}))
        child=real(argv,**kw);launched.append(child);return child
    monkeypatch.setattr(processes,'popen_hidden_subprocess',remember)
    if desktop_entry:
        # Exercise the dispatch actually used by the desktop EXE, from its source launcher.
        monkeypatch.setattr(cloud_api_worker,'cloud_worker_command',lambda:[
            sys.executable,str(Path(__file__).parents[1]/'quick_start.py'),'--asr-api-worker'])
    content = b'bounded-upload-' * copies
    class Server(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            raw=self.rfile.read(int(self.headers['Content-Length']))
            received.append((self.headers.get('Authorization'),hashlib.sha256(raw).hexdigest()))
            body='{"text":"可读结果"}'.encode()
            self.send_response(201)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Retry-After','3')
            self.send_header('Content-Length',str(len(body)));self.end_headers()
            self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.1',0),Server)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    monkeypatch.setenv('NO_PROXY','127.0.0.1,localhost')
    url=f'http://127.0.0.1:{server.server_port}/fake'
    try:
        start=time.monotonic()
        control=requests.post(url,headers={'Authorization':'Bearer control-fixture'},data=content,timeout=(2,4))
        control.raise_for_status()
        direct=time.monotonic()-start
        start=time.monotonic()
        reply=cloud_http_post.post(url,headers={'Authorization':'Bearer test-token'},data=content,
                                  budget=RequestBudget(seconds=12),check=lambda:None,timeout=(2,4))
        print('worker upload',len(content),'bytes, elapsed',round(time.monotonic()-start,3),'direct',round(direct,3),'desktop entry',desktop_entry)
        digest=hashlib.sha256(content).hexdigest()
        assert received == [('Bearer control-fixture',digest),('Bearer test-token',digest)]
        assert reply.status_code==201 and reply.json()['text']=='可读结果' and reply.headers['Retry-After']=='3'
        assert len(launched)==1 and launched[0].poll()==0
        assert not any(t.name=='asr-http-pipes' for t in threading.enumerate())
    finally:
        server.shutdown();server.server_close();thread.join(2)


def test_cancelling_closes_client_and_reaps_transport_without_resubmitting(monkeypatch):
    from twobyteasr.providers import cloud_http_post
    from twobyteasr.system import processes
    opened=threading.Event()
    count=[]
    disconnected=threading.Event()
    children=[]
    orig=processes.popen_hidden_subprocess
    def popen(*args,**kwargs):
        proc=orig(*args,**kwargs);children.append(proc);return proc
    monkeypatch.setattr(processes,'popen_hidden_subprocess',popen)
    class Server(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            count.append(1);opened.set()
            # The server sees EOF when the cancelled client socket goes away.
            self.connection.settimeout(5)
            try:
                if self.rfile.read(1)==b'':disconnected.set()
            except ConnectionResetError:
                disconnected.set()
    server=ThreadingHTTPServer(('127.0.0.1',0),Server)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    monkeypatch.setenv('NO_PROXY','127.0.0.1,localhost')
    def check():
        if opened.is_set():raise asr.CancelledError('stop')
    try:
        with pytest.raises(asr.CancelledError):
            cloud_http_post.post(f'http://127.0.0.1:{server.server_port}/fake',data=b'x',budget=RequestBudget(seconds=6),
                                 check=check,timeout=(2,4))
        assert disconnected.wait(2) and count==[1] and len(children)==1 and children[0].poll() is not None
        assert not any(t.name=='asr-http-pipes' for t in threading.enumerate())
    finally:
        server.shutdown();server.server_close();thread.join(2)

def test_transport_keeps_tls_verification_and_environment_ca(https_server,monkeypatch):
    from twobyteasr.providers import cloud_http_post
    url, certificate=https_server
    monkeypatch.setenv('NO_PROXY','127.0.0.1,localhost')
    for k in ('SSL_CERT_FILE','SSL_CERT_DIR','REQUESTS_CA_BUNDLE','CURL_CA_BUNDLE'):
        monkeypatch.delenv(k,raising=False)
    def call():
        return cloud_http_post.post(url,data=b'x',budget=RequestBudget(6),check=lambda:None,timeout=(2,3))
    with pytest.raises(requests.exceptions.SSLError):
        call()
    monkeypatch.setenv('REQUESTS_CA_BUNDLE',str(certificate))
    # Fixture has only GET. Seeing its native HTTP 501 proves the POST reached this trusted fixture.
    assert call().status_code==501


def test_transport_obeys_http_proxy_without_resolving_destination(monkeypatch):
    from twobyteasr.providers import cloud_http_post
    paths=[]
    class Proxy(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            paths.append(self.path)
            self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(202);self.end_headers()
    proxy=ThreadingHTTPServer(('127.0.0.1',0),Proxy)
    thread=threading.Thread(target=proxy.serve_forever,daemon=True);thread.start()
    monkeypatch.setenv('HTTP_PROXY',f'http://127.0.0.1:{proxy.server_port}')
    monkeypatch.setenv('NO_PROXY','localhost,127.0.0.1')
    url='http://fixture.invalid/audio/transcriptions'
    try:
        assert cloud_http_post.post(url,data=b'x',budget=RequestBudget(6),check=lambda:None,timeout=(2,3)).status_code==202
        assert paths==[url]
    finally:
        proxy.shutdown();proxy.server_close();thread.join(2)
