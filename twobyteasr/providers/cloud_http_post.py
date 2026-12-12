"""One cancellable requests POST. HTTP credentials and audio use anonymous pipes only.

The caller's throttle, retry budget and response parser still own the request.
The short-lived transport process owns the socket, including DNS, upload,
headers and response body. Killing and reaping it does not leave a blocked
network thread in the recognition process.
"""
import json
import os
import subprocess
import threading
import time

ROLE = 'TWOBYTEASR_SINGLE_HTTP_POST'


def serve(source, target):
    import requests
    from .provider_diagnostics import redact_diagnostics
    if os.environ.get('TWOBYTEASR_TEST_ROOT'):
        from .. import test_isolation
        test_isolation.install_pytest_network_guard()
    meta = json.loads(source.readline())
    remaining = meta['deadline'] - time.monotonic()
    if remaining <= 0:
        return 124
    # Also bound the helper after an unexpected death of its parent.
    watchdog = threading.Timer(remaining, os._exit, args=(124,))
    watchdog.daemon = True
    watchdog.start()
    try:
        with requests.post(meta['url'], headers=meta['headers'], data=source.read(),
                           timeout=tuple(meta['timeout'])) as reply:
            head = dict(status=reply.status_code, reason=reply.reason, encoding=reply.encoding,
                        retry_after=reply.headers.get('Retry-After'))
            target.write(json.dumps(head).encode('ascii') + b'\n')
            target.write(reply.content)
    except requests.RequestException as exc:
        target.write(json.dumps(dict(error=type(exc).__name__,
                                     detail=redact_diagnostics(str(exc))[:350])).encode('ascii') + b'\n')
    finally:
        watchdog.cancel()
    target.flush()
    return 0


def post(url, *, budget, check, timeout, **kwargs):
    import requests
    from requests.structures import CaseInsensitiveDict
    from ..recognition.asr_request_budget import Exhausted
    from ..system.processes import popen_hidden_subprocess
    from .cloud_api_worker import cloud_worker_command
    wire = requests.Request('POST', url, **kwargs).prepare()
    body = wire.body or b''
    if isinstance(body, str):
        body = body.encode('utf-8')
    meta = json.dumps(dict(url=wire.url, headers=dict(wire.headers), deadline=budget.deadline,
                           timeout=timeout)).encode('ascii') + b'\n'
    env = dict(os.environ)
    env[ROLE] = '1'
    budget.check_time()
    check()
    proc = popen_hidden_subprocess(cloud_worker_command(), purpose='bounded ASR HTTP POST',
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=env, own_process_tree=True)
    replies, errors = [], []
    def exchange():
        try:
            proc.stdin.write(meta)
            replies.append(proc.communicate(input=body)[0])
        except Exception as exc:
            errors.append(exc)
    # Pipe writes can block on Windows. Own this single I/O thread until exit,
    # closing the child first so both ends of a blocked transfer are released.
    io = threading.Thread(target=exchange, name='asr-http-pipes')
    try:
        io.start()
        while io.is_alive():
            budget.check_time()
            check()
            io.join(max(.001, min(.05, budget.deadline-time.monotonic())))
        if proc.returncode == 124 or time.monotonic() >= budget.deadline:
            raise Exhausted('该段转写达到总时限')
        if errors:
            raise RuntimeError('传输进程未能收发数据') from errors[0]
        if proc.returncode != 0 or not replies:
            raise RuntimeError('转写 HTTP 传输进程异常退出')
        head, _, data = replies[0].partition(b'\n')
        info = json.loads(head)
        if 'error' in info:
            classes = {name:getattr(requests.exceptions,name) for name in
                       ('ConnectionError','SSLError','ReadTimeout','ConnectTimeout','Timeout','ChunkedEncodingError')}
            raise classes.get(info['error'],requests.RequestException)(info['detail'])
        response = requests.Response()
        response.status_code, response.reason = info['status'], info['reason']
        response.headers = CaseInsensitiveDict({'Retry-After':info['retry_after']} if info.get('retry_after') else {})
        response.encoding, response._content, response._content_consumed = info['encoding'], data, True
        return response
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        job = getattr(proc, '_request_job', None)
        if job is not None:
            job.close()
        if io.ident is not None:
            io.join()
        for stream in (proc.stdin, proc.stdout):
            if stream and not stream.closed:
                stream.close()
