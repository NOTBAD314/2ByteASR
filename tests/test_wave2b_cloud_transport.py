from concurrent.futures import CancelledError
import threading
import time

import pytest
import requests

from twobyteasr.providers import adaptive_chunks, http_pools


def test_scope_retirement_and_private_session_cookies(tmp_path):
    def acquire(url,token,proxy,ca):
        prepared = requests.Request("POST",url,headers={"Authorization":"Bearer "+token}).prepare()
        return http_pools._acquire(prepared,dict(verify=ca,proxies=proxy))
    ca = tmp_path/"ca.pem"
    ca.write_text("first")
    url = "https://127.0.0.1/one"
    a=acquire(url,"one",{},ca)
    b=acquire(url[:-3]+"two","one",{},ca)
    other=acquire(url,"two",{},ca)
    proxy=acquire(url,"one",{"https":"http://localhost:9"},ca)
    assert a is b and a is not other and proxy is not a and a.retired
    ca.write_text("rotated trust anchor")
    replacement=acquire(url,"one",{"https":"http://localhost:9"},ca)
    assert replacement is not proxy and proxy.retired
    for pooled in (a,b,other,proxy,replacement):
        http_pools._release(pooled)
    http_pools.close_pools()
    assert not http_pools._pools


def test_cancel_interrupts_retry_after_without_late_dispatch():
    waiting = threading.Event()
    stop = threading.Event()
    starts = []
    def check():
        if stop.is_set():
            raise CancelledError()
    def load(job,check):
        starts.append(job[0])
        error=RuntimeError("refused")
        error.retryable=True
        error.retry_after=4
        waiting.set()
        return job[0],None,"failed",error
    def run():
        with pytest.raises(CancelledError):
            adaptive_chunks.dispatch(enumerate([0]),1,load,lambda c:None,check,lambda:None,lambda *_:None)
    thread=threading.Thread(target=run)
    thread.start()
    assert waiting.wait(1)
    time.sleep(.03)
    t=time.perf_counter()
    stop.set();thread.join(.09)
    assert not thread.is_alive() and time.perf_counter()-t < .1
    assert starts==[0]


def test_saturated_pool_checks_cancellation_before_another_post(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from twobyteasr.providers import network_policy
    monkeypatch.setenv("NO_PROXY","*")
    seen = []
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def do_POST(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length","1")
            self.end_headers()
            self.wfile.write(b"x")
        def log_message(self,*args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1",0),Handler)
    serving = threading.Thread(target=server.serve_forever,daemon=True)
    serving.start()
    url = f"http://127.0.0.1:{server.server_port}/slice"
    held = []
    cancel = threading.Event()
    entered = threading.Event()
    refused = []
    def check():
        entered.set()
        if cancel.is_set():
            raise CancelledError()
    def wait_for_slot():
        try:
            with http_pools.check_admission(check):
                with network_policy.post(url,timeout=2):pass
        except CancelledError as exc:
            refused.append(exc.transport_not_dispatched)
    try:
        for _ in range(http_pools.MAX_CONNECTIONS):
            held.append(network_policy.post(url,timeout=2,stream=True))
        waiter=threading.Thread(target=wait_for_slot)
        waiter.start()
        assert entered.wait(.5)
        cancel.set()
        waiter.join(.09)
        assert not waiter.is_alive() and refused==[True] and len(seen)==http_pools.MAX_CONNECTIONS
        assert held[0].content==b"x"
        with network_policy.post(url,timeout=1) as response:
            assert response.content==b"x"
        assert len(seen)==http_pools.MAX_CONNECTIONS+1
    finally:
        for response in held:response.close()
        http_pools.close_pools()
        server.shutdown();server.server_close();serving.join(1)
