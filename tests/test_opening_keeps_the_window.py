"""Opening a project leaves the UI thread to the window: what does not need it runs elsewhere."""
import os
import threading
import time

import pytest

from twobyteasr.projects import unified_document as ud
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject

pytestmark = pytest.mark.skipif(not os.environ.get('TWOBYTE_DOCUMENT_EXE') or os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1',
                                reason='needs the Rust worker and the unified Studio')


def project():
    return SubtitleProject(media=StudioMedia(path='', display_name='x', duration_ms=60000), cues=[
        StudioCue(id=f'c{i}', start_ms=i*1000, end_ms=i*1000+900, text=f'line {i}') for i in range(20)])


@pytest.fixture
def built(monkeypatch):
    where = []
    real = ud.Unified.__init__
    def init(self, *a):
        where.append(threading.get_ident())
        real(self, *a)
        where.append(self)
    monkeypatch.setattr(ud.Unified, '__init__', init)
    return where


def test_the_writer_starts_on_a_thread_of_its_own_and_then_belongs_to_the_window(built):
    p = project()
    for _ in ud.bind_steps(p):
        assert ud.attached(p) is None               # nothing half made is ever visible
        time.sleep(.001)
    session = ud.attached(p)
    try:
        assert built[0] != threading.get_ident() and session is built[1]
        assert session._send('studio_snapshot') is not None
    finally:
        ud.release(p)


def test_a_loading_that_is_given_up_leaves_no_writer(built):
    p = project()
    steps = ud.bind_steps(p)
    next(steps)
    steps.close()
    until = time.monotonic()+20
    while len(built) < 2 or built[1].client.proc.poll() is None:
        assert time.monotonic() < until
        time.sleep(.01)
    assert ud.attached(p) is None


def test_a_writer_that_cannot_start_is_reported_to_the_opening(monkeypatch):
    def broken(self, project):
        raise RuntimeError('no writer')
    monkeypatch.setattr(ud.Unified, '__init__', broken)
    p = project()
    with pytest.raises(RuntimeError, match='no writer'):
        for _ in ud.bind_steps(p):
            time.sleep(.001)
    assert ud.attached(p) is None


def test_leaving_a_project_does_not_wait_for_its_writer_to_end(monkeypatch):
    p = project()
    session = ud.bind(p)
    gate = threading.Event()
    real = session.close
    monkeypatch.setattr(session, 'close', lambda: (gate.wait(20), real()))
    ud.release(p, wait=False)
    assert ud.attached(p) is None and session.client.proc.poll() is None
    folder = session.dir.name
    assert os.path.isdir(folder)
    threading.Timer(.2, gate.set).start()
    ud.wait_for_closed_writers()                # what the program does before it ends its own process
    assert session.client.proc.poll() is not None and not os.path.isdir(folder) and not ud._ending


def test_the_program_waits_for_the_writer_of_a_loading_given_up_as_it_ends(built):
    p = project()
    steps = ud.bind_steps(p)
    next(steps)
    steps.close()
    ud.wait_for_closed_writers()
    assert built[1].client.proc.poll() is not None and not os.path.isdir(built[1].dir.name)


def test_the_starting_point_is_packed_while_the_writer_reads(monkeypatch):
    from twobyteasr.studio import document_client
    order = []
    packing, reading = threading.Event(), threading.Event()
    real_anchor, real_client = ud._anchor, document_client.DocumentClient.__init__
    def anchor(head, content):
        packing.set()
        assert reading.wait(20)                     # would never come if one waited for the other
        order.append('packed')
        return real_anchor(head, content)
    def client(self, *a, **k):
        assert packing.wait(20)
        reading.set()
        real_client(self, *a, **k)
        order.append('read')
    monkeypatch.setattr(ud, '_anchor', anchor)
    monkeypatch.setattr(document_client.DocumentClient, '__init__', client)
    p = project()
    session = ud.bind(p)
    try:
        assert sorted(order) == ['packed', 'read']
        assert session.anchor['head'] == session.head and session.anchor['data']
    finally:
        ud.release(p)
