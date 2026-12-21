"""Bounded HTTP connection pools. Each request keeps its own Session state."""
from __future__ import annotations

import atexit
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit
import weakref

import requests

MAX_CONNECTIONS = 24
_lock = threading.RLock()
_pools = OrderedDict()
_admission = ContextVar("provider_http_admission", default=None)


@contextmanager
def check_admission(check):
    token = _admission.set(check)
    try:
        yield
    finally:
        _admission.reset(token)


def check_current_admission():
    callback = _admission.get()
    if callback is not None:
        try:
            callback()
        except Exception as exc:
            exc.transport_not_dispatched = True
            raise



def _fingerprint(value):
    return hashlib.sha256(repr(value).encode("utf8")).digest()


def _file_key(value):
    if not isinstance(value, (str, os.PathLike)):
        return value
    path = Path(value)
    try:
        st = path.stat()
        return str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns
    except OSError:
        return str(path)


class _Adapter(requests.adapters.HTTPAdapter):
    def __init__(self):
        super().__init__(pool_connections=MAX_CONNECTIONS, pool_maxsize=MAX_CONNECTIONS,
                         pool_block=True, max_retries=0)
        self.users = 0
        self.retired = False
        self.proxy_lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def send(self, request, **kwargs):
        timeout = kwargs.get("timeout")
        connect = timeout[0] if isinstance(timeout,tuple) else getattr(timeout,"connect_timeout",timeout)
        deadline = time.monotonic()+connect if isinstance(connect,(float,int)) else None
        while not self.slots.acquire(timeout=.015):
            check_current_admission()
            if deadline is not None and time.monotonic() >= deadline:
                error = requests.exceptions.ConnectTimeout("HTTP connection pool admission timed out")
                error.transport_not_dispatched = True
                raise error
        try:
            check_current_admission()
            response = super().send(request, **kwargs)
        except BaseException:
            self.slots.release()
            raise
        # This wraps one physical response, before Session follows a redirect.
        # Reading to EOF, closing a stream and garbage collection release once.
        raw = response.raw
        release = weakref.finalize(response, self.slots.release)
        if raw is None or getattr(raw, "closed", False):
            release()
        else:
            raw_ref = weakref.ref(raw)
            return_connection = type(raw).release_conn
            def release_conn():
                try:
                    stream = raw_ref()
                    if stream is not None:
                        return_connection(stream)
                finally:
                    release()
            raw.release_conn = release_conn
        return response

    def proxy_manager_for(self, proxy, **kwargs):
        with self.proxy_lock:
            return super().proxy_manager_for(proxy, **kwargs)


def _retire(adapter):
    adapter.retired = True
    if not adapter.users:
        adapter.close()


def _acquire(prepared, settings):
    url = urlsplit(prepared.url)
    origin = url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80)
    # Credentials may arrive via netrc, an auth callback, cookies, a signed
    # URL or a custom provider header. Only a fingerprint enters the index.
    headers = tuple(sorted((k.lower(), v) for k,v in prepared.headers.items()
                           if k.lower() not in {"content-length","content-type","accept","accept-encoding",
                                                "connection","user-agent","x-request-id","traceparent"}))
    cert = settings.get("cert")
    client_cert = tuple(_file_key(p) for p in cert) if isinstance(cert,(list,tuple)) else _file_key(cert)
    credentials = _fingerprint((headers, url.username, url.password, url.query, client_cert))
    proxies = _fingerprint(sorted((settings.get("proxies") or {}).items()))
    key = origin, credentials, proxies, _file_key(settings.get("verify"))
    with _lock:
        adapter = _pools.get(key)
        if adapter is None:
            for previous in list(_pools):
                if previous[:2] == key[:2]:
                    _retire(_pools.pop(previous))
            adapter = _pools[key] = _Adapter()
            if len(_pools) > 32:
                _retire(_pools.popitem(last=False)[1])
        _pools.move_to_end(key)
        adapter.users += 1
        return adapter


def _release(adapter):
    with _lock:
        adapter.users -= 1
        if not adapter.users and adapter.retired:
            adapter.close()


def close_pools():
    with _lock:
        while _pools:
            _retire(_pools.popitem()[1])


def _this_computer(url) -> bool:
    host = (urlsplit(url).hostname or '').lower()
    return host in ('localhost', '::1') or host.startswith('127.')


class _RequestSession(requests.Session):
    # Requests modifies cookie jars and redirect state. Do not share these
    # between callers. send is entered again with the actual redirected origin.
    def get_adapter(self, url):
        return self._current_adapter

    def merge_environment_settings(self, url, proxies, stream, verify, cert):
        direct = not proxies and _this_computer(url)        # requests fills ``proxies`` in place
        settings = super().merge_environment_settings(url, proxies, stream, verify, cert)
        if direct:
            settings['proxies'] = {}        # a proxy elsewhere cannot reach back into this computer
        return settings

    def send(self, request, **kwargs):
        adapter = _acquire(request, kwargs)
        self._current_adapter = adapter
        try:
            response = super().send(request, **kwargs)
        except BaseException:
            _release(adapter)
            raise
        if response.request is request and kwargs.get("stream") and not response._content_consumed:
            release = weakref.finalize(response, _release, adapter)
            close = type(response).close
            ref = weakref.ref(response)
            def close_response():
                try:
                    close(ref())
                finally:
                    release()
            response.close = close_response
        else:
            _release(adapter)
        return response


def request(method, url, **kwargs):
    with _RequestSession() as session:
        return session.request(method, url, **kwargs)


atexit.register(close_pools)
