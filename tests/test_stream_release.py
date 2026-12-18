import gc
import weakref
import requests
from twobyteasr.providers.http_pools import _Adapter, MAX_CONNECTIONS


def test_late_connection_callback_after_raw_finalization(monkeypatch):
    class Raw:
        def release_conn(self):
            assert self is not None
    def reply(*args, **kwargs):
        response = requests.Response()
        response.raw = Raw()
        return response
    monkeypatch.setattr(requests.adapters.HTTPAdapter, 'send', reply)
    adapter = _Adapter()
    response = adapter.send(None)
    late, ref = response.raw.release_conn, weakref.ref(response.raw)
    response.raw = None
    gc.collect()
    assert ref() is None
    late()
    late()
    assert all(adapter.slots.acquire(blocking=False) for _ in range(MAX_CONNECTIONS))
    assert not adapter.slots.acquire(blocking=False)
    adapter.close()
