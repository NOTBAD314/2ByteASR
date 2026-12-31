"""Exercise TLS write deadlines separately from the ASR response timeout."""
import base64
import json
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import requests
from urllib3.connection import HTTPSConnection

from twobyteasr.providers import cloud_http_post
from twobyteasr.recognition import asr
from twobyteasr.recognition.asr_request_budget import RequestBudget
from twobyteasr.recognition.service import CancellationToken
from .test_r5_tls import https_server


def _endpoint(url):
    return dict(provider="openrouter_word", protocol="openrouter_verbose_json",
                model="microsoft/mai-transcribe-2.5", url=url, api_key="fixture")


def test_source_transport_uses_same_checkout_when_tools_root_is_older(tmp_path, monkeypatch):
    from pathlib import Path
    from twobyteasr.providers.cloud_api_worker import cloud_worker_command
    (tmp_path / "asr_api_worker.py").write_text("raise RuntimeError('old protocol')")
    monkeypatch.setenv("2BYTEASR_INSTALL_ROOT", str(tmp_path))
    assert Path(cloud_worker_command()[-1]) == Path(__file__).resolve().parents[1] / "asr_api_worker.py"


@pytest.fixture
def mai_audio(monkeypatch):
    # Keep real request preparation, without encoding or allocating long PCM clips.
    monkeypatch.setattr(asr, "_pcm16_wav_bytes", lambda audio: b"wav")
    mp3 = b"mp3" * 393216
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: mp3)
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
    return mp3


@pytest.fixture
def upload_server(https_server, monkeypatch):
    _, cert = https_server
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, cert.with_name("key.pem"))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(cert))
    # Force backpressure even on loopback stacks with multi-MB socket buffers.
    monkeypatch.setattr(HTTPSConnection, "default_socket_options", [
        *HTTPSConnection.default_socket_options, (socket.SOL_SOCKET, socket.SO_SNDBUF, 32768)])
    stop = threading.Event()
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = bytearray()
            received.append((self.headers, body))
            if self.path == "/stall":
                stop.wait(6)
                return
            length = int(self.headers["Content-Length"])
            start = time.monotonic()
            self.connection.settimeout(5)
            try:
                while len(body) < length:
                    block = self.rfile.read(min(16384, length - len(body)))
                    if not block:
                        return
                    body.extend(block)
                    due = start + len(body) / (512 * 1024)
                    if stop.wait(max(0, due - time.monotonic())):
                        return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"text":"ok","segments":[],"words":[]}')
            except OSError:
                # Cancellation and the raw POST control close a partial upload.
                return

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"https://127.0.0.1:{server.server_port}", received
        finally:
            stop.set()
            server.shutdown()
            thread.join(2)


def _received_body(received):
    (headers, body), = received
    assert headers.get_all("Content-Length") == [str(len(body))]
    assert "Transfer-Encoding" not in headers
    return body


def test_openrouter_mai_slow_healthy_tls_upload_exceeding_connect_timeout_succeeds(
        upload_server, mai_audio, monkeypatch):
    url, received = upload_server
    streaming = cloud_http_post.post
    sent = []

    def short_timeout(url, *, timeout, **kwargs):
        sent.append(kwargs["json"])
        return streaming(url, timeout=(0.6, 5), **kwargs)

    monkeypatch.setattr(cloud_http_post, "post", short_timeout)
    result = asr.call_qwen_asr_api(range(60 * 16000), "", endpoint=_endpoint(url))
    assert result["text"] == "ok"
    payload = json.loads(_received_body(received))
    assert sent == [payload]
    assert base64.b64decode(payload["input_audio"]["data"]) == mai_audio
    with pytest.raises(requests.ConnectionError, match="write operation timed out|SSLWantWriteError"):
        requests.post(url, json=payload, timeout=(0.6, 5))


def test_streaming_upload_still_times_out_on_genuine_stall(upload_server):
    url, received = upload_server
    start = time.monotonic()
    with pytest.raises(requests.ConnectionError, match="write operation timed out|SSLWantWriteError"):
        cloud_http_post.post_streaming(url + "/stall", data=b"x" * 2**21, timeout=(0.5, 5))
    assert time.monotonic() - start < 2
    assert len(received) == 1 and not received[0][1]


def test_streaming_upload_cancels_mid_body_without_retrying(upload_server, mai_audio, monkeypatch):
    url, received = upload_server
    token = CancellationToken()
    monkeypatch.setattr(asr.get_runtime_context(), "cancellation_token", token)
    read = cloud_http_post._StreamingBytesBody.read
    offsets = []

    def cancel_after_first_read(body, size=-1):
        offsets.append(body.tell())
        block = read(body, size)
        token.cancel()
        return block

    monkeypatch.setattr(cloud_http_post._StreamingBytesBody, "read", cancel_after_first_read)
    with pytest.raises(asr.CancelledError):
        cloud_http_post.post_streaming(url, data=mai_audio, check=token.raise_if_cancelled, timeout=(.6,5))
    assert len(offsets) == 2 and offsets[0] == 0 and 0 < offsets[1] <= 65536


def test_mai_real_worker_cancels_in_flight_without_replay(upload_server, mai_audio, monkeypatch):
    url, received = upload_server
    token = CancellationToken()
    monkeypatch.setattr(asr.get_runtime_context(), "cancellation_token", token)
    original = token.raise_if_cancelled
    def check():
        if received:
            token.cancel()
        original()
    monkeypatch.setattr(token, "raise_if_cancelled", check)
    with pytest.raises(asr.CancelledError):
        asr.call_qwen_asr_api(range(60 * 16000), "", endpoint=_endpoint(url + "/stall"))
    assert len(received) == 1


def test_bounded_pipe_memory_and_exact_multipart(upload_server):
    import io
    import tracemalloc
    chunk = b"x" * (8 * 1024 * 1024)
    source = io.BytesIO(chunk)
    tracemalloc.start()
    try:
        pipe = cloud_http_post._PipeBody(source, len(chunk))
        sizes = [len(part) for part in iter(pipe.read, b"")]
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print("8 MiB helper read peak bytes", peak)
    assert max(sizes) <= 65536 and sum(sizes) == len(chunk)
    assert peak < 512 * 1024
    url, received = upload_server
    audio = b"RIFF" + chunk[:80000]
    cloud_http_post.post(url, files={"file": ("test.wav", audio, "audio/wav")},
                         data={"language":"zh"}, budget=RequestBudget(seconds=8),
                         check=lambda: None, timeout=(2, 4))
    body = _received_body(received)
    assert body.count(audio) == 1 and b'name="language"' in body
    assert received[0][0]["Content-Type"].startswith("multipart/form-data; boundary=")


def test_direct_streaming_preserves_proxy_and_rewind_without_sse(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("NO_PROXY", "")
    def send(session, prepared, **kwargs):
        assert kwargs['proxies']['https'] == "http://127.0.0.1:9999"
        assert not kwargs['stream'] and not kwargs['allow_redirects']
        assert 'Transfer-Encoding' not in prepared.headers
        body = prepared.body
        first = b''.join(iter(body.read, b''))
        body.seek(0)
        assert first == b''.join(iter(body.read, b''))
        assert len(first) == int(prepared.headers['Content-Length'])
        assert 'stream' not in json.loads(first)
    monkeypatch.setattr(requests.Session, "send", send)
    cloud_http_post.post_streaming("https://upload.invalid", json={"audio": "a" * 150000})


def test_cloud_http_post_streams_slow_healthy_tls_upload(upload_server):
    url, received = upload_server
    data = b"audio" * 262144
    response = cloud_http_post.post(url, data=data, budget=RequestBudget(seconds=12),
                                    check=lambda: None, timeout=(0.6, 5))
    assert response.status_code == 200
    assert _received_body(received) == data


@pytest.mark.parametrize("vercel, minimum", [(False, 100), (True, 120)])
def test_gateway_fast_mai_read_timeout_scales_with_duration(mai_audio, vercel, minimum):
    endpoint = _endpoint("https://127.0.0.1")
    if vercel:
        endpoint.update(provider="vercel_ai_gateway", protocol="vercel_gateway_transcription")
    timeouts = []

    def post(url, *, timeout, **kwargs):
        timeouts.append(timeout)
        return SimpleNamespace(status_code=200, json=lambda: {"text": "ok", "segments": []})

    for seconds in (60, 800, 2100):
        asr.call_qwen_asr_api(range(seconds * 16000), "", endpoint=endpoint,
                              requests_module=SimpleNamespace(post=post))
    assert timeouts == [(15, minimum), (15, 160), (15, 240)]
