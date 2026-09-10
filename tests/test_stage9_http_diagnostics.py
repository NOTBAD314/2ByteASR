"""Short local HTTP fault matrix, never a cloud request or CLI launch."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from twobyteasr.asr_http_transport import complete
from twobyteasr.llm_adapter import LLMRequestError


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length','0')))
            code=int(self.path[1:]) if self.path[1:].isdigit() else 200
            self.send_response(code)
            self.send_header('Content-Type','application/json')
            self.send_header('x-request-id','bounded-test-123')
            self.end_headers()
            try:
                if self.path=='/idle':
                    self.wfile.write(b'{');self.wfile.flush();time.sleep(.3)
                elif self.path in ('/total','/cancel'):
                    for _ in range(100):
                        self.wfile.write(b' ');self.wfile.flush();time.sleep(.01)
                elif self.path=='/empty':
                    pass
                elif self.path=='/invalid':
                    self.wfile.write(b'not-json')
                elif self.path=='/shape':
                    self.wfile.write(b'{}')
                else:
                    self.wfile.write(json.dumps({'choices':[{'message':{'content':'{"boundaries":[4]}'},'finish_reason':'stop'}]}).encode())
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    worker=threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown();server.server_close();worker.join(1)


@pytest.mark.parametrize('path,category',[('/429','rate_limited'),('/503','server_error'),('/idle','read_idle_timeout'),
    ('/total','total_timeout'),('/empty','empty_response'),('/invalid','parse_failure'),('/shape','format_mismatch')])
def test_http_faults_have_precise_categories_and_safe_metadata(server,path,category):
    diag={}
    with pytest.raises(LLMRequestError) as error:
        complete([],model='fixture',api_key='secret-test',url=server+path,max_tokens=10,
            timeout=(.1,.05 if path=='/idle' else .2),request_diagnostics=diag,
            _total_deadline=time.monotonic()+(.08 if path=='/total' else 1))
    assert error.value.category==category
    assert diag.get('http_request_id')=='bounded-test-123'
    assert 'secret-test' not in json.dumps(diag)
    assert 'Authorization' not in json.dumps(diag)


def test_http_cancel_and_first_activity(server):
    cancel=threading.Event()
    timer=threading.Timer(.05,cancel.set);timer.start()
    diag={}
    with pytest.raises(LLMRequestError) as error:
        complete([],model='fixture',api_key='secret',url=server+'/cancel',max_tokens=10,
                 timeout=(.1,.2),request_diagnostics=diag,cancel_check=cancel.is_set,
                 _total_deadline=time.monotonic()+1)
    timer.join()
    assert error.value.category=='cancelled'
    assert diag['first_activity_ms'] >= 0


def test_connect_timeout_is_distinct(monkeypatch):
    import requests
    monkeypatch.setattr(requests,'post',lambda *a,**k: (_ for _ in ()).throw(requests.ConnectTimeout('fixture')))
    with pytest.raises(LLMRequestError) as error:
        complete([],model='fixture',api_key='secret',url='http://127.0.0.1:1',max_tokens=10,request_diagnostics={})
    assert error.value.category=='connect_timeout'
