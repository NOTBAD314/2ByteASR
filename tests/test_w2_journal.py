"""A stalled writer must not stall the GUI or silently lose its accepted requests."""
import json
import threading
from types import SimpleNamespace

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.projects.timing_journal import TimingJournal, journal_path


def recording(tmp_path):
    cue = StudioCue("a", 0, 800, "字")
    project = SubtitleProject(media=StudioMedia(path="mock", duration_ms=2000), cues=[cue])
    target = tmp_path / "recording.2byteproj"
    state_for(project)
    writer = TimingJournal(project, target)

    def publish(n):
        cue.end_ms = 800 + n
        return writer.consume(SimpleNamespace(action_id="move", revision=n, dirty=DirtyDomain.CUE_TIMING,
                                              affected_cue_ids=frozenset({'a'})))

    return writer, journal_path(target), publish


def test_overflow_keeps_fifo_and_mutable_values_without_waiting(tmp_path, monkeypatch):
    writer, path, publish = recording(tmp_path)
    release = threading.Event()
    original = writer._prepare
    monkeypatch.setattr(writer, '_prepare', lambda *args: (release.wait(2), original(*args)))
    try:
        for n in range(1, 41):
            assert publish(n)
        assert not path.exists()
    finally:
        release.set()
        writer.close()
    rows = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
    assert [(r['revision'], r['before'][1], r['after'][1]) for r in rows] == [
        (n, 799 + n, 800 + n) for n in range(1, 41)]
    assert writer.last_error is None


def test_writer_reports_backpressure_and_preserves_accepted_rows(tmp_path, monkeypatch, caplog):
    writer, path, publish = recording(tmp_path)
    release = threading.Event()
    original = writer._prepare
    monkeypatch.setattr(writer, '_prepare', lambda *args: (release.wait(2), original(*args)))
    monkeypatch.setattr(writer, '_overflow_limit', 0)
    try:
        for n in range(1, 17):
            assert publish(n)
        assert publish(17) is False
        assert writer.last_error and '17' in writer.last_error
    finally:
        release.set()
        assert writer.close() is None
    assert writer.last_error in caplog.text
    assert len(path.read_text(encoding='utf8').splitlines()) == 16
    assert not publish(18)  # no producer may silently queue behind a stop marker


def test_temporary_write_failure_retries_without_reordering(tmp_path, monkeypatch):
    writer, path, publish = recording(tmp_path)
    persist = writer._persist

    def fail(_):
        raise OSError('disk full')

    try:
        monkeypatch.setattr(writer, '_persist', fail)
        assert publish(1)
        assert writer.flush() is None
        assert 'disk full' in writer.last_error
        monkeypatch.setattr(writer, '_persist', persist)
        assert publish(2)
        writer.flush()
        assert writer.last_error is None
    finally:
        writer.close()
    rows = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
    assert [row['revision'] for row in rows] == [1, 2]


def test_prepare_error_is_observable_and_barriers_still_finish(tmp_path, monkeypatch):
    writer, _, publish = recording(tmp_path)

    def fail(*args):
        raise ValueError('bad clock')

    monkeypatch.setattr(writer, '_prepare', fail)
    assert publish(1)
    assert writer.flush() is None
    assert 'bad clock' in writer.last_error and '1' in writer.last_error
    assert writer.close() is None


def test_close_before_first_edit_seals_the_writer(tmp_path):
    writer, path, publish = recording(tmp_path)
    writer.close()
    assert publish(1) is False and writer._writer is None and not path.exists()


def test_repeated_close_waits_for_helper_exit(tmp_path):
    writer, _, publish = recording(tmp_path)
    entered = threading.Event()
    release = threading.Event()

    def close():
        entered.set()
        release.wait(2)

    assert publish(1)
    writer.flush()
    writer._process = SimpleNamespace(close=close)
    try:
        writer.close(timeout=.03)
        assert entered.wait(.5) and writer.last_error
        assert not writer._stop_request.done.is_set() and not publish(2)
    finally:
        release.set()
        writer.close()
    assert writer.last_error is None and writer._process is None and writer._stop_request.done.is_set()


def test_capacity_error_is_logged_only_by_the_background_writer(tmp_path, monkeypatch):
    from twobyteasr.projects import timing_journal

    writer, _, publish = recording(tmp_path)
    monkeypatch.setattr(writer, '_overflow_limit', 0)
    monkeypatch.setattr(writer._snapshot_slots, 'acquire', lambda blocking: False)
    reporters = []
    monkeypatch.setattr(timing_journal._LOG, 'error', lambda msg: reporters.append(threading.current_thread()))
    assert publish(1) is False and writer.last_error
    writer.close()
    assert reporters == [writer._writer]
