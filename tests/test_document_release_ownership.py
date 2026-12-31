"""Closed document writers must not follow parked or borrowed projects into another session."""
import json
import os
import weakref

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.unified_document import attached, bind, release, wait_for_closed_writers


@pytest.fixture
def document(tmp_path):
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1':
        pytest.skip('requires isolated Rust Studio document worker')
    p = SubtitleProject(StudioMedia('synthetic.png', duration_ms=5000, width=640, height=360),
                        cues=[StudioCue('one', 0, 900, 'kept')])
    p.validate()
    return save_project(p, tmp_path / 'source.2byteproj')


def _held_process(ref, pid):
    if os.name != 'nt' or ref() is None:
        return False
    import ctypes
    process = ref()
    get_pid = ctypes.windll.kernel32.GetProcessId
    get_pid.argtypes = [ctypes.c_void_p]
    get_pid.restype = ctypes.c_ulong
    return get_pid(int(process._handle)) == pid


@pytest.mark.parametrize('wait', [True, False])
def test_retained_documents_do_not_keep_finished_writers(document, wait):
    writers = []
    processes = []
    retained = []
    curve = []
    try:
        for _ in range(3):
            p = load_project(document)
            retained.append(p)
            current = bind(p)
            assert current is attached(p)
            assert current.client.request('get', id='cue:one')['text'] == 'kept'
            pid = current.client.proc.pid
            writers.append(weakref.ref(current))
            processes.append((weakref.ref(current.client.proc), pid))
            release(p, wait=wait)
            wait_for_closed_writers()
            assert attached(p) is None and current.client.proc.poll() == 0
            assert not current.client._io.is_alive()
            del current
            curve.append(dict(pid=pid, writers=sum(r() is not None for r in writers),
                              process_handles=sum(_held_process(*pair) for pair in processes),
                              stale_owners=sum(getattr(vars(doc)['_formal_owner'], 'rust', None) is not None
                                               for doc in retained)))
        print('document-release', json.dumps(curve))
        assert all(row['writers'] == row['stale_owners'] == row['process_handles'] == 0 for row in curve)
        assert all(doc.cues[0].text == 'kept' for doc in retained)
    finally:
        for p in retained:
            release(p)
        wait_for_closed_writers()


def test_old_close_preserves_pinned_snapshot_and_rebinding(document):
    p = load_project(document)
    old = bind(p)
    ticket = old.freeze()
    try:
        release(p, wait=False)
        current = bind(p)
        wait_for_closed_writers()
        assert old is not current and old.client.lost
        assert current is attached(p) is vars(p)['_formal_owner'].rust
        assert ticket.read()['cues'][0]['text'] == 'kept'
        assert current.client.request('get', id='cue:one')['text'] == 'kept'
    finally:
        release(p)
        wait_for_closed_writers()
