import json
from concurrent.futures import ThreadPoolExecutor

from twobyteasr.diagnostics.event_log import EventStore
from twobyteasr.diagnostics.support_bundle import collect


def test_concurrent_events_are_valid_in_session_bundle(tmp_path):
    store = EventStore(tmp_path / 'logs', file_bytes=65536)

    def produce(worker):
        for index in range(40):
            store.record('playback.short_capture', {
                'seconds': index, 'task_id': worker + 1, 'result': (True, None, {'ok': 1})[index % 3],
                'text': 'line\n\ud800', 'samples': [float('nan'), float('inf'), -float('inf')],
            })

    def reject_constant(value):
        raise AssertionError(value)

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(produce, worker) for worker in range(4)]
            for future in futures:
                future.result(timeout=10)
        store.flush_pending()
        paths = list(store.directory.glob('events*.jsonl'))
        assert len(paths) > 1
        for path in paths:
            raw = path.read_bytes()
            assert raw.endswith(b'\n')
            for line in raw.splitlines():
                json.loads(line.decode('utf-8'), parse_constant=reject_constant)
        bundle = collect(store.root, instance=store, scope='session')
        assert not [item for item in bundle['missing'] if item['reason'] == 'invalid_or_partial_line']
        rows = bundle['events']
        assert sorted(row['sequence'] for row in rows) == list(range(1, 161))
        assert {row['task_id'] for row in rows} == {'1', '2', '3', '4'}
        assert all(row['result'] == 'observed' for row in rows)
    finally:
        store.close_store(clean=True)
