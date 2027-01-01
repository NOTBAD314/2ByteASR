"""The preview worker must retire a damaged address before reserving a second segment."""
import hashlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import threading

import pytest
from twobyteasr.studio import proxy_engine as proxy


@pytest.mark.parametrize('receipt', [
    {'complete': False},
    {'complete': True, 'verified': 0, 'completed': 1, 'scheduled': 1},
    {'complete': True, 'verified': 1, 'completed': 1, 'scheduled': 1},
    {'complete': True, 'verified': 1, 'completed': 1, 'scheduled': 1, 'repaired': 1},
])
def test_only_a_verified_build_is_ready(monkeypatch, tmp_path, receipt):
    class Child:
        stdin = io.BytesIO()
        stdout = io.BytesIO(json.dumps(receipt).encode())
        returncode = 0
        def poll(self): return self.returncode
        def __enter__(self): return self
        def __exit__(self, *_): self.stdout.close()
    monkeypatch.setattr(proxy.subprocess, 'Popen', lambda *_a, **_k: Child())
    monkeypatch.setattr(proxy.shutil, 'disk_usage', lambda _path: SimpleNamespace(free=4 << 30))
    engine = object.__new__(proxy.Engine)
    notes = []
    engine.cache, engine.cap, engine.exe = tmp_path, 4 << 30, 'unused'
    engine.notify, engine.version, engine.stop = notes.append, 2, False
    if receipt.get('verified') == 0:
        with pytest.raises(OSError, match='完整性'):
            engine.run_segment({}, 0, False, 2)
    else:
        assert engine.run_segment({}, 0, False, 2) is receipt['complete']
    assert bool(notes) == bool(receipt.get('repaired'))
    assert engine.job is None


@pytest.mark.skipif(os.name != 'nt' or not os.environ.get('TUBAI_PROXY_EXE'),
                    reason='needs a matching Windows rust-proxy worker')
def test_real_proxy_recovers_at_a_one_segment_budget_and_redecodes(tmp_path, monkeypatch):
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess
    exe = os.environ['TUBAI_PROXY_EXE']
    source, cache = tmp_path / 'original.mp4', tmp_path / 'cache'
    run_hidden_subprocess([str(ffmpeg_tool()), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                           'testsrc2=size=160x90:rate=30:duration=2', '-c:v', 'libx264', '-preset', 'ultrafast',
                           str(source)], purpose='proxy repair fixture', timeout=20, check=True, capture_output=True)
    original = source.read_bytes()
    # The one-segment cap selects the small profile in Engine.source_plan.
    binding = proxy.invoke(exe, op='plan', source=str(source), mode='small', strong=True,
                           segment_us=proxy.SEG)['binding']
    task = dict(cache=str(cache), binding=binding)
    proxy.invoke(exe, op='build', source_us=0, limit=1, **task)
    row, = proxy.invoke(exe, op='list', cache=str(cache))
    old = Path(row['video'])
    junk = old.with_name('keep.mov')
    junk.write_bytes(b'not a proxy')
    old.write_bytes(b'x' * row['bytes'])
    assert proxy.invoke(exe, op='preview', row={'source_us': 300000}, **task)['kind'] == 'original'
    pixels, messages, got = [], [], threading.Event()
    def deliver(token, rgb, pts, _sent):
        pixels.append((token, rgb, pts))
        got.set()
    monkeypatch.setattr(proxy, 'busy', lambda: False)
    engine = proxy.Engine(exe, cache, deliver, messages.append, cap=row['bytes'] * 3 // 2, mode='fast')
    try:
        engine.request('only', str(source), 300000, 0, 2_000_000, False)
        assert got.wait(24), messages
        assert pixels[0][0] == 'only' and pixels[0][2] == 300000
        assert pixels[0][1][0:2] == (160, 90)
        assert any('损坏' in note for note in messages)
        assert (str(source), 0) in engine.ready
    finally:
        engine.close()
    assert not any(t.is_alive() for t in engine.threads)
    new, = proxy.invoke(exe, op='list', cache=str(cache))
    assert new['valid'] and junk.read_bytes() == b'not a proxy'
    repaired = Path(new['video'])
    assert hashlib.sha256(repaired.read_bytes()).hexdigest() == repaired.stem.split('-')[-1]
    assert not old.exists() or old == repaired
    assert not list(old.parent.glob('.damaged-*')) and not list(old.parent.glob('partial-*'))
    assert source.read_bytes() == original
    assert os.path.samefile(source, proxy.invoke(exe, op='export', binding=binding)['source'])
    reuse = proxy.invoke(exe, op='build', source_us=0, limit=1, **task)
    assert reuse['created'] == 0 and reuse['verified'] == 1 and not reuse['repaired']


@pytest.mark.parametrize('outcome', ['no_frame', 'incomplete', 'invalid', 'cancel', 'blocked_cache'])
def test_one_attempt_per_request_and_no_retired_notifications(monkeypatch, tmp_path, outcome):
    from collections import deque
    from contextlib import nullcontext
    from time import perf_counter
    engine = object.__new__(proxy.Engine)
    req = ('token', 'source', 310000, 305000, 1000000, False, perf_counter()-2)
    engine.intent = req
    engine.pending = None
    engine.ops, engine.ready = deque(), set()
    engine.seeks = {}
    engine.cache = tmp_path / 'proxy'
    if outcome == 'blocked_cache':
        engine.cache.write_bytes(b'not a directory')
    engine.background, engine.fill, engine.stop, engine.paused = True, False, False, True
    engine.mode, engine.version, engine.plans = 'fast', 1, {'source': {'duration_us': 1_000_000}}
    calls, notes = [], []
    engine.notify = notes.append
    class Events:
        ticks = 0
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def notify_all(self): pass
        def wait(self, seconds):
            if engine.pending is not None:
                # A boundary landed between frames and the verified segment can't supply a picture.
                engine.ready.clear()
                engine.pending = None
            self.ticks += 1
            if self.ticks == 7:
                engine.stop = True
    engine.cv = Events()
    monkeypatch.setattr(proxy, 'busy', lambda: False)
    monkeypatch.setattr(proxy.governor, 'lease', lambda *_a, **_kw: nullcontext(True))
    def segment(*_args, **_kw):
        calls.append(1)
        if outcome == 'invalid':
            raise OSError('unverified')
        if outcome == 'cancel':
            engine.intent = None
        return outcome != 'incomplete'
    engine.run_segment = segment
    engine.build()
    assert len(calls) == (0 if outcome == 'blocked_cache' else 1)
    assert sum('准备代理' in note for note in notes) == 1
    if outcome == 'cancel':
        assert not engine.ready and engine.background and not any('代理可用' in note for note in notes)
