"""2026-12-24: a film that is encoded and checked is never thrown away because another program had it open."""
import ctypes
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import export_validation as receipts, finished_film
from twobyteasr.exports.export_failure import ExportFailure, can_retry_render_route

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='sharing locks are a Windows thing')
READ, READ_WRITE = 1, 3          # what the other program lets others do; none of them allows a rename or a delete


class Held:
    """Another program has the file open; ``seconds`` later it lets go."""
    def __init__(self, path, seconds=None, share=READ_WRITE):
        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.CreateFileW.restype = ctypes.c_void_p
        self.close = lambda: api.CloseHandle(ctypes.c_void_p(handle))
        handle = api.CreateFileW(str(path), 0x80000000, share, None, 3, 0, None)
        assert handle not in (None, ctypes.c_void_p(-1).value)
        if seconds is not None:
            threading.Timer(seconds, self.close).start()


def job(output, *, overwrite=False):
    return SimpleNamespace(output_path=str(output), completion_metadata={}, overwrite_existing=overwrite)


@pytest.fixture
def film(tmp_path, monkeypatch):
    monkeypatch.setattr(finished_film, 'OWN_NAME_SECONDS', .3)
    monkeypatch.setattr(finished_film, 'ANY_NAME_SECONDS', .8)
    staged = tmp_path / '.final.partial.mp4'
    staged.write_bytes(b'hours of encoding')
    return staged, tmp_path / 'final.mp4'


def render(staged, final, current):
    """What each route does: stage, publish, clean up whatever is left."""
    @receipts.record_completion
    def run(job):
        try:
            receipts.publish_output(staged, final, job, {'format': {'duration': '2'}})
        finally:
            finished_film.drop(staged)
        return final
    return run(current)


def test_a_short_look_at_the_new_film_only_costs_a_moment(film):
    staged, final = film
    Held(staged, seconds=.15)
    assert render(staged, final, job(final)) == final
    assert final.read_bytes() == b'hours of encoding' and not staged.exists()


@pytest.mark.parametrize('taken', [False, True])
def test_the_old_film_is_open_in_a_player(film, taken):
    staged, final = film
    final.write_bytes(b'old film')
    if taken:
        final.with_name('final (2).mp4').write_bytes(b'mine')
    player = Held(final)
    current = job(final, overwrite=True)
    with pytest.raises(ExportFailure) as caught:
        render(staged, final, current)
    player.close()
    kept = final.with_name('final (3).mp4' if taken else 'final (2).mp4')
    assert kept.read_bytes() == b'hours of encoding' and final.read_bytes() == b'old film'
    assert 'final.mp4' in str(caught.value) and kept.name in str(caught.value) and '可以直接用' in str(caught.value)
    assert not can_retry_render_route(caught.value)          # nothing to encode again
    assert not taken or final.with_name('final (2).mp4').read_bytes() == b'mine'
    assert current.completion_metadata == {}


def test_a_program_that_never_lets_go_of_the_new_film_gets_a_copy_made(film):
    staged, final = film
    scanner = Held(staged)
    with pytest.raises(ExportFailure) as caught:
        render(staged, final, job(final))
    assert final.with_name('final (2).mp4').read_bytes() == b'hours of encoding'
    assert 'final (2).mp4' in str(caught.value) and not final.exists()
    scanner.close()
    finished_film.drop()                                     # what was left is deleted the next time round
    assert not staged.exists()


def test_the_message_survives_a_folder_that_cannot_be_cleaned_up(film):
    staged, final = film
    final.write_bytes(b'old film')
    player = Held(final)
    @receipts.record_completion
    def inner(job):
        try:
            receipts.publish_output(staged, final, job, {'format': {'duration': '2'}})
        finally:
            raise PermissionError(13, 'the staging folder is in use')
    @receipts.record_completion
    def outer(job):
        return inner(job)
    with pytest.raises(ExportFailure, match='final \\(2\\)'):
        outer(job(final, overwrite=True))
    player.close()


def test_cancelling_while_it_waits_still_cancels(film):
    staged, final = film
    scanner = Held(staged)
    calls = []
    def cancelled():
        calls.append(1)
        return len(calls) > 2
    with pytest.raises(InterruptedError):
        finished_film.put_in_place(staged, final, overwrite=False, receipt={}, cancelled=cancelled)
    scanner.close()
    assert not final.exists() and not list(final.parent.glob('final*'))


def test_a_check_log_that_cannot_be_deleted_does_not_fail_the_check(tmp_path):
    import sys
    checked, held = tmp_path / 'final.mp4', []
    checked.write_bytes(b'film')
    code = 'import sys, time; print("frame=5", flush=True); time.sleep(.6)'
    def scan():
        while not held:
            for log in tmp_path.glob('*.log'):
                held.append(Held(log))
            time.sleep(.005)
    thread = threading.Thread(target=scan)
    thread.start()
    assert receipts._checked_decode([sys.executable, '-c', code], checked, cancelled=None, timeout=20, purpose='test') == 5
    thread.join()
    assert list(tmp_path.glob('*.log'))
    held[0].close()
    finished_film.drop()
    assert not list(tmp_path.glob('*.validation-*'))


@pytest.mark.parametrize('held', ['the name', 'the film'])
def test_the_fast_route_of_studio_2_keeps_the_film_too(tmp_path, monkeypatch, held):
    """It stages the film inside a folder of its own, which must neither take the film along nor hide the message."""
    from twobyteasr.exports import smart_render
    monkeypatch.setattr(finished_film, 'OWN_NAME_SECONDS', .3)
    monkeypatch.setattr(finished_film, 'ANY_NAME_SECONDS', .8)
    final, held_files = tmp_path/'final.mp4', []
    if held == 'the name':
        final.write_bytes(b'last week')
        held_files.append(Held(final))

    def encode(ffmpeg, payload, work, progress, cancelled):
        staged = work/'film.mp4'
        staged.write_bytes(b'hours of encoding')
        if held == 'the film':
            held_files.append(Held(staged))
        return staged

    monkeypatch.setattr(smart_render, '_execute', encode)
    monkeypatch.setattr(receipts, 'validate_output', lambda *a, **k: {'format': {'duration': '2'}})
    monkeypatch.setattr(receipts, 'output_validation_options', lambda job: {})
    current = job(final, overwrite=held == 'the name')
    current.duration_seconds, current.completion_preview_path = 2, None
    run = receipts.record_completion(lambda job: smart_render._render_worker('ffmpeg', job, dict(fps=30, audio=None, encoder='x'), None, None))
    try:
        with pytest.raises(ExportFailure) as failure:
            run(current)
    finally:
        for each in held_files:
            each.close()
    kept = tmp_path/'final (2).mp4'
    assert kept.read_bytes() == b'hours of encoding' and kept.name in str(failure.value)
    assert not can_retry_render_route(failure.value)


@pytest.mark.parametrize("stop", ["first", "released", "rename", "copy"])
def test_cancel_precedes_every_commit_and_fallback(film, monkeypatch, stop):
    staged, final = film
    final.write_bytes(b"old film")
    locks = [Held(final)]
    if stop == "copy":
        locks.append(Held(staged))
    if stop in ("rename", "copy"):
        monkeypatch.setattr(finished_film, "OWN_NAME_SECONDS", 0)
        monkeypatch.setattr(finished_film, "ANY_NAME_SECONDS", 0)
    cancelled = stop == "first"

    def release(wait):
        nonlocal cancelled
        locks.pop().close()
        cancelled = True

    def check():
        return cancelled

    check_held = finished_film._held

    def held(error):
        nonlocal cancelled
        if stop == "rename" or (stop == "copy" and error.filename == str(staged) and
                                error.filename2 != str(final)):
            cancelled = True
        return check_held(error)

    monkeypatch.setattr(finished_film, "_held", held)
    monkeypatch.setattr(finished_film.time, "sleep", release)
    try:
        with pytest.raises(InterruptedError):
            finished_film.put_in_place(staged, final, overwrite=True, receipt={}, cancelled=check)
    finally:
        for lock in locks:
            lock.close()
    assert final.read_bytes() == b"old film" and staged.read_bytes() == b"hours of encoding"
    assert not list(final.parent.glob("final (*)*"))
