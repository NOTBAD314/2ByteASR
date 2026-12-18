"""2026-12-06: recording a diagnostic event costs the calling thread no redaction
pattern and no JSON; the writer thread does that work, and only events.jsonl is
written while the app runs (readable.log is made when a report is exported)."""
import json
import re
import sys
import threading
import zipfile

from twobyteasr.diagnostics import editor_diagnostics, event_log
from twobyteasr.diagnostics.event_log import EventStore
from twobyteasr.diagnostics.runtime_trace import RuntimeTraceWriter
from twobyteasr.diagnostics.support_bundle import export_report


class CallerWork:
    """Counts pattern matching and JSON encoding done by the thread that enters it."""

    def __enter__(self):
        self.patterns = self.json = 0
        self.names = set()
        self._previous = sys.getprofile()
        sys.setprofile(self._profile)
        return self

    def __exit__(self, *_exc):
        sys.setprofile(self._previous)

    def _profile(self, frame, event, arg):
        if event == 'c_call':
            owner = getattr(arg, '__self__', None)
            module = getattr(arg, '__module__', None) or ''
            if isinstance(owner, re.Pattern) or module in {'_sre', 're'}:
                self.patterns += 1; self.names.add(getattr(arg, '__name__', '?'))
            elif module == '_json':
                self.json += 1; self.names.add(getattr(arg, '__name__', '?'))
        elif event == 'call':
            name = frame.f_code.co_filename.replace('\\', '/')
            if '/json/' in name:
                self.json += 1; self.names.add(frame.f_code.co_name)
            elif name.endswith(('/re.py', '/re/__init__.py', '/sre_compile.py', '/sre_parse.py')):
                self.patterns += 1; self.names.add(frame.f_code.co_name)


PLAYBACK = (
    ('COMPOSITOR_OVERLAY_LIFECYCLE', dict(caller='video_compositor', project_ms=81234, action='REMOVE',
        operation='REMOVE', overlay_id=0, time_monotonic=5123.25, paused=False, playing=True,
        project_id='D:/Private Person/Secret Movie.2byteasr', revision=42)),
    ('MEDIA_CLOCK_POSITION', dict(owner='mpv', position_ms=81234.567, media_generation=3, seek_generation=9,
        source='PLAYBACK', project_id='D:/Private Person/Secret Movie.2byteasr', revision=42)),
    ('MEDIA_CLOCK_OWNER', dict(owner='mpv', has_video=True, source_path='D:/Private Person/Secret Movie.mp4',
        project_id='D:/Private Person/Secret Movie.2byteasr', revision=42)),
    ('POSITION_MUTATION', dict(old_ms=81200.0, new_ms=81234.567, delta_ms=34.567, source='PLAYBACK',
        paused=False, seeking=False, generation=3, project_id='D:/Private Person/Secret Movie.2byteasr', revision=42)),
)


def _rows(store):
    snapshot = store.snapshot()
    return [json.loads(line) for name, body in sorted(snapshot['files'].items())
            if name.endswith('.jsonl') for line in body.splitlines()]


def test_record_runs_no_pattern_and_no_json_on_the_caller(tmp_path):
    store = EventStore(tmp_path/'logs')
    try:
        store.set_detailed(60)  # Exercise full-rate enqueue/rotation without normal playback sampling.
        store.record('warm', dict(value=1))
        with CallerWork() as work:
            for index in range(400):
                kind, fields = PLAYBACK[index % len(PLAYBACK)]
                store.record(kind, fields)
        assert (work.patterns, work.json) == (0, 0), work.names
        rows = [r for r in _rows(store) if r['kind'] not in ('warm', 'diagnostics.mode')]
        assert len(rows) == 400 and [r['sequence'] for r in rows] == sorted(r['sequence'] for r in rows)
        blob = json.dumps(rows)
        assert 'Secret Movie' not in blob and 'Private Person' not in blob
        owner = next(r for r in rows if r['kind'] == 'MEDIA_CLOCK_OWNER')
        assert owner['source_path'].startswith('path-') and owner['project_id'].startswith('project-')
        assert owner['thread'] == threading.current_thread().name and owner['thread_id'] == threading.get_ident()
    finally:
        store.close_store(clean=True)


def test_trace_emit_runs_no_pattern_and_no_json_on_the_caller(tmp_path, monkeypatch):
    store = EventStore(tmp_path/'logs')
    monkeypatch.setattr(editor_diagnostics, '_INSTANCE', store)
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path/'local'))
    trace = RuntimeTraceWriter()
    try:
        trace.emit('WARM', {'value': 1})
        with CallerWork() as work:
            for index in range(400):
                kind, fields = PLAYBACK[index % len(PLAYBACK)]
                trace.emit(kind, fields)
            trace.emit('EXPORT_FAILED', {'error': 'cannot read D:/Private Person/Secret Movie.mp4',
                                         'message': 'PRIVATE_SUBTITLE', 'level': 'ERROR'})
        assert (work.patterns, work.json) == (0, 0), work.names
        recent = trace.recent()
        assert len(recent) == 402 and 'Secret Movie' not in json.dumps(recent)
        failed = recent[-1]
        assert failed['event'] == 'EXPORT_FAILED' and failed['error'].startswith('cannot read path-')
        assert failed['message'] == '<omitted>'
        rows = _rows(store)
        row = next(r for r in rows if r['kind'] == 'EXPORT_FAILED')
        assert row['level'] == 'ERROR' and row['module'] == 'studio.trace' and row['message'] == '<omitted>'
        assert row['error'] == '<omitted>' and row['failure_reason'].startswith('cannot read path-')
        assert 'PRIVATE_SUBTITLE' not in json.dumps(rows) and 'Secret Movie' not in json.dumps(rows)
        position = next(r for r in rows if r['kind'] == 'MEDIA_CLOCK_POSITION')
        assert position['result'] == 'observed' and position['position_ms'] == 81234.567
        assert trace.flush(3)
        assert 'Secret Movie' not in (tmp_path/'local'/'2ByteASR'/'logs'/'studio-open.log').read_text('utf8')
    finally:
        store.close_store(clean=True)


def test_fields_changed_after_the_call_do_not_change_the_row(tmp_path, monkeypatch):
    gate = threading.Event()
    original = EventStore._write
    monkeypatch.setattr(EventStore, '_write', lambda self: (gate.wait(5), original(self)))
    store = EventStore(tmp_path/'logs')
    try:
        fields = dict(index=1, items=[1, 2], nested={'inner': {'deep': ['a']}}, pair=({'k': 1}, 2))
        store.record('caller.reuses', fields)
        fields['index'] = 2; fields['added'] = True
        fields['items'].append(3); fields['nested']['inner']['deep'].append('b'); fields['pair'][0]['k'] = 9
        gate.set()
        row = next(r for r in _rows(store) if r['kind'] == 'caller.reuses')
        assert row['index'] == 1 and 'added' not in row
        assert row['items'] == [1, 2] and row['nested'] == {'inner': {'deep': ['a']}} and row['pair'] == [{'k': 1}, 2]
    finally:
        gate.set()
        store.close_store(clean=True)


def test_only_events_jsonl_is_written_and_the_report_still_has_a_readable_log(tmp_path):
    store = EventStore(tmp_path/'logs', file_bytes=4000)
    store.set_detailed(60)  # Exercise full-rate enqueue/rotation without normal playback sampling.
    for index in range(120):
        store.record('MEDIA_CLOCK_POSITION', dict(owner='mpv', position_ms=index*16.7))
    store.record('data.commit', dict(action='cue.edit', operation_id='op-one', duration_ms=12, result='completed'))
    assert store.flush_pending()
    names = sorted(p.name for p in store.directory.iterdir())
    assert not [n for n in names if n.startswith('readable')], names
    assert 'events.jsonl' in names and 'events.1.jsonl' in names
    result = export_report(tmp_path/'report.zip', root=store.root, instance=store, scope='session')
    store.close_store(clean=True)
    with zipfile.ZipFile(result['target']) as archive:
        rows = [json.loads(line) for line in archive.read('events.jsonl').splitlines()]
        readable = archive.read('readable.log').decode('utf8')
    commit = next(r for r in rows if r['event_name'] == 'data.commit')
    assert f"{commit['time']} [INFO] 工程資料已提交 · 修改字幕 · 完成 · op-one · 12 ms" in readable
    assert readable.count('\n') == 2*len(rows)


def test_errors_reach_the_file_without_waiting_for_a_full_batch(tmp_path):
    store = EventStore(tmp_path/'logs')
    try:
        store.record('playback.sample', dict(index=1))
        store.record('python.exception', dict(level='ERROR', error_code='boom', result='failed'))
        target = store.directory/'events.jsonl'
        deadline = event_log.time.monotonic()+2
        while event_log.time.monotonic() < deadline and not (target.exists() and b'boom' in target.read_bytes()):
            event_log.time.sleep(.01)
        body = target.read_bytes()
        assert b'boom' in body and b'playback.sample' in body and body.endswith(b'\n')
    finally:
        store.close_store(clean=True)
