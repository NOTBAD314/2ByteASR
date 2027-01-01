"""Bounded edit snapshots under a deliberately stalled local version writer."""
from concurrent.futures import Future, ThreadPoolExecutor, wait
import json
import os
import time
import weakref
from queue import SimpleQueue
from threading import BoundedSemaphore, Event, enumerate as threads

import pytest

from tests import test_w9_native_linked_cuts as linked
from twobyteasr.projects import version_service as service
from twobyteasr.projects.version_vault import Vault
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio import native_intent

# Register the original W9 fixtures in this independently run test module.
clocks, desk = linked.clocks, linked.desk


@pytest.fixture
def writer(tmp_path, monkeypatch):
    vault = Vault(tmp_path / "versions")
    with ThreadPoolExecutor(1) as thread:
        monkeypatch.setattr(service, "_writer", thread)
        monkeypatch.setattr(service, "_slots", BoundedSemaphore(5))
        monkeypatch.setattr(service, "Vault", lambda: vault)
        monkeypatch.setattr(service, "alerts", SimpleQueue())
        yield vault
        thread.submit(lambda: None).result(30)
        service._replica.submit(lambda: None).result(30)


@pytest.fixture
def pressure_desk(request, monkeypatch):
    # Opt in to W9's original 100k-cue, six-hour bilingual pressure sample.
    # The default fixture exercises the same commands without large media.
    if os.environ.get("TB_W15_FULL_W9") == "1":
        from scripts.w9_native_ui_bench import fixture

        def full(movie):
            path, case = fixture(movie.parent, 100_000, True, True)
            print("W9", json.dumps(case))
            assert case["tracks"] == [5400, 300, 5400, 300]
            return json.loads(path.read_text(encoding="utf8"))

        monkeypatch.setattr(linked, "paired", full)
    return request.getfixturevalue("desk")


def test_sixty_linked_cuts_keep_the_last_frozen_head(pressure_desk, writer, monkeypatch, tmp_path):
    page, doc, _ = pressure_desk
    page._versions_enabled = True
    page.project_path = tmp_path / "synthetic.2byteproj"
    started, release = Event(), Event()
    capture = writer.capture
    snapshot = service.snapshot
    requests = []
    from twobyteasr.projects import unified_background
    freeze = unified_background.capture_background
    held = []
    freeze_ms = []
    refused = []
    existing = set(threads())
    cleanup_counts = []

    def cleanup_threads():
        return sum(th not in existing and th.name == "studio-ticket-cleanup" for th in threads())

    def track_tickets(*args, **kw):
        try:
            result = freeze(*args, **kw)
        except RuntimeError as error:
            if error.args == ("snapshot queue full; retry after saving",):
                refused.append(len(requests))
            raise
        held.append(weakref.ref(result.ticket))
        return result

    monkeypatch.setattr(unified_background, "capture_background", track_tickets)

    def slow_capture(*args):
        started.set()
        assert release.wait(180), "UI waited for a blocked disk"
        return capture(*args)

    def watch(*args, **kw):
        start = time.perf_counter()
        result = snapshot(*args, **kw)
        freeze_ms.append(round((time.perf_counter()-start)*1000, 3))
        requests.append(result)
        assert sum(ref() is not None for ref in held) <= 2
        cleanup_counts.append(cleanup_threads())
        return result

    monkeypatch.setattr(writer, "capture", slow_capture)
    monkeypatch.setattr(service, "snapshot", watch)
    try:
        for i, action in enumerate(("ripple_start", "split", "ripple_end") * 20):
            # W9 measures 100 ms between positioning and selection and
            # 90 ms between selection and the cut. Use its timing only on
            # the full sample; the regular regression is an unpaced burst.
            if os.environ.get("TB_W15_FULL_W9") == "1" and not os.environ.get("TB_W15_UNPACED"):
                from PySide6.QtTest import QTest
                QTest.qWait(100)
                QTest.qWait(90)
            at = 25430 if i == 59 else 2000
            page.timeline.playhead_ms = at
            if i == 59:
                # Keep the previous split for the final freeze, then move
                # the live document away again before the archive can run.
                expected = clocks(page.project)
                head, revision = doc.head, doc.client.revision
                assert head != "root"
            assert native_intent.playhead(page, action, at)
            if not i:
                assert started.wait(4)
            if i != 58:
                page.undo_stack.undo()
        page.undo_stack.undo()
        assert doc.head == "root" and clocks(page.project) != expected
    finally:
        release.set()
    print(f"freeze_ms={freeze_ms}, busy={len(refused)} on {len(set(refused))} requests, "
          f"retained={sum(ref() is not None for ref in held)}")
    print(f"linked cuts={len(requests)}, rejected={requests.count(None)}, "
          f"coalesced={sum(f is not None and f.cancelled() for f in requests)}")
    assert len(requests) == 60 and None not in requests
    assert not wait(requests, timeout=30).not_done
    written = [future.result() for future in requests if not future.cancelled()]
    assert written == [requests[0].result(), requests[-1].result()]
    assert service.alerts.empty()
    latest = written[-1]
    rows = writer.list()
    assert [r["id"] for r in rows] == written[::-1]
    info = json.loads(rows[0]["info"])
    assert (info["head"], info["revision"]) == (head, revision)
    raw, restored = writer.read(latest)
    assert writer.standby().read(latest) == (raw, restored)
    assert clocks(SubtitleProject.from_dict(restored)) == expected
    until = time.monotonic() + 2
    while cleanup_threads() and time.monotonic() < until:
        time.sleep(0.02)
    print(f"ticket cleanup peak={max(cleanup_counts)}, remaining={cleanup_threads()}")
    assert not cleanup_threads()
    print(f"verified primary + standby head={head}, revision={revision}, bytes={len(raw)}")


def cut(page, label):
    return service.before_command(page, {"op": "ripple"}, label=label)


def test_critical_requests_and_pending_mirrors_are_barriers(desk, writer, monkeypatch, tmp_path):
    from twobyteasr.projects.unified_background import capture_background
    from twobyteasr.projects.version_vault import FORMAL, external_vault

    monkeypatch.delenv("TWOBYTEASR_NATIVE_TIMELINE")
    monkeypatch.setenv("TWOBYTEASR_MEDIA_RUNTIME", "1")
    monkeypatch.setattr(service, "active", True)
    page, doc, _ = desk
    page._versions_enabled = True
    path = page.project_path = tmp_path / "sample.2byteproj"
    seed = Vault(tmp_path / "seed")
    baseline = capture_background(page, page.project, doc.client.revision, storage=True)
    raw = seed.read(seed.capture(baseline, path, "seed"))[0]
    remote = tmp_path / "volume"
    remote.mkdir()
    writer.options(dict(external=str(remote), count=1))
    hold, copying, release = Event(), Event(), Event()
    mirror = service.mirror
    progress = []

    def slow_mirror(*args):
        copying.set()
        assert release.wait(40)
        return mirror(*args)

    monkeypatch.setattr(service, "mirror", slow_mirror)
    # Stall the executor before its drain starts, fill all five slots and
    # verify that neither publication nor external protection is bypassed.
    service._writer.submit(hold.wait, 30)
    try:
        try:
            obsolete = cut(page, "a")
            before = cut(page, "b")
            manual = service.snapshot(page, "b前", True, "手动")
            after = cut(page, "c")
            service.after_save(path, raw[:8], raw[8:], recovery=False)
            leaving = service.keep_discarded(page, progress.append)
            assert obsolete.cancelled() and all((before, manual, after, leaving))
            assert not service._slots.acquire(blocking=False)
        finally:
            hold.set()
        assert copying.wait(10)
        kept = leaving.result(30)
        assert progress[-1] == "正在核对版本和磁盘占用…"
        rows = writer.list()[::-1]
        assert len(rows) == 5 and rows[3]["kind"] == FORMAL
        assert [rows[i]["id"] for i in (0, 1, 2, 4)] == [
            before.result(), manual.result(), after.result(), kept
        ]
        assert [r["pinned"] for r in rows] == [0, 1, 0, 0, 1]
        assert rows[0]["title"] == rows[1]["title"] == "b前"
        assert writer.pending_mirrors() == {r["id"]: str(remote) for r in rows}
        assert writer.read(kept) == writer.standby().read(kept)
    finally:
        release.set()
    service._replica.submit(lambda: None).result(30)
    assert not writer.pending_mirrors()
    assert external_vault(remote).read(kept) == writer.read(kept)
    assert service.alerts.empty()


@pytest.fixture
def fake(monkeypatch, writer):
    from types import SimpleNamespace
    from twobyteasr.projects import unified_background, unified_document

    monkeypatch.setenv("TWOBYTEASR_MEDIA_RUNTIME", "1")
    captured = []

    def freeze(page, project, revision, **kw):
        return SimpleNamespace(stamp=SimpleNamespace(session=project.owner),
                               project_id=project.pid, generation=revision)

    def capture(frozen, path, title, *_):
        captured.append((path, title, frozen.generation))
        return title

    def archive(raw, source, kind):
        captured.append((source, kind, raw))
        return raw

    vault = SimpleNamespace(
        capture=capture,
        archive=archive,
        safeguard=lambda key: None,
        options=lambda: {"mib": 32},
        pending_mirrors=lambda: {},
        prune=lambda policy: 0,
    )
    monkeypatch.setattr(service, "Vault", lambda: vault)
    monkeypatch.setattr(unified_document, "attached", lambda project: project.owner)
    monkeypatch.setattr(unified_background, "capture_background", freeze)

    def editor():
        owner = SimpleNamespace(head="root", client=SimpleNamespace(revision=0))
        return SimpleNamespace(_versions_enabled=True, project_path="same",
                               project=SimpleNamespace(owner=owner, pid="A"))

    return editor, captured


def test_no_crossing_other_editor_path_or_project_even_with_same_title(fake):
    editor, calls = fake
    a, b = editor(), editor()
    blocked = Event()
    service._writer.submit(blocked.wait, 10)
    try:
        first = cut(a, "A")
        second = cut(b, "B")
        third = cut(a, "A")
        a.project_path = "changed"
        fourth = cut(a, "A")
        a.project.pid = "fork"
        obsolete = cut(a, "A")
        a.project.owner.client.revision = 8
        newest = cut(a, "A")
        assert obsolete.cancelled()
        assert not service._slots.acquire(blocking=False)
    finally:
        blocked.set()
    for task in (first, second, third, fourth, newest):
        task.result(5)
    assert calls == [
        ("same", "A前", 0), ("same", "B前", 0), ("same", "A前", 0),
        ("changed", "A前", 0), ("changed", "A前", 8),
    ]
    assert service.alerts.empty()


def test_replacement_and_cancellation_do_not_fill_the_executor(fake, monkeypatch):
    editor, calls = fake
    page = editor()
    blocked = Event()
    service._writer.submit(blocked.wait, 10)
    posted = []
    submit = service._writer.submit

    def count(fn):
        posted.append(fn)
        return submit(fn)

    monkeypatch.setattr(service._writer, "submit", count)
    try:
        old = [cut(page, str(i)) for i in range(1000)]
        assert all(f.cancelled() for f in old[:-1])
        assert old[-1].cancel()
        assert not wait(old, timeout=0).not_done
        latest = cut(page, "retained")
        assert len(posted) == 1
        assert len(service._snapshots.pending) == 1
    finally:
        blocked.set()
    assert latest.result(5) == "retained前"
    assert calls == [("same", "retained前", 0)]
    assert all(service._slots.acquire(blocking=False) for _ in range(5))
    assert not service._slots.acquire(blocking=False)


def test_worker_and_submission_errors_release_capacity(fake, monkeypatch):
    editor, calls = fake
    page = editor()
    monkeypatch.setattr(service, "_slots", BoundedSemaphore(1))

    def refused(_):
        raise RuntimeError("writer stopped")

    with monkeypatch.context() as local:
        local.setattr(service._writer, "submit", refused)
        assert service.enqueue(lambda _: "rejected") is None
    assert "writer stopped" in service.alerts.get_nowait()

    def fail(_):
        raise OSError("volume full")

    failed = service.enqueue(fail)
    with pytest.raises(OSError, match="volume full"):
        failed.result(5)
    assert "volume full" in service.alerts.get_nowait()
    assert cut(page, "retry").result(5) == "retry前"
    assert calls == [("same", "retry前", 0)]


def test_default_and_non_exact_flags_keep_five_original_slots(fake, monkeypatch):
    editor, calls = fake
    page = editor()
    monkeypatch.setenv("TWOBYTEASR_MEDIA_RUNTIME", "true")
    monkeypatch.setenv("TWOBYTEASR_NATIVE_TIMELINE", "0")
    blocked = Event()
    service._writer.submit(blocked.wait, 10)
    try:
        jobs = [cut(page, str(i)) for i in range(6)]
        assert jobs[-1] is None
        assert "备份队列已满" in service.alerts.get_nowait()
    finally:
        blocked.set()
    assert [f.result(5) for f in jobs[:5]] == [f"{i}前" for i in range(5)]
    assert len(calls) == 5


def test_cancelled_manual_barrier_does_not_reopen_the_previous_cut(fake):
    editor, calls = fake
    page = editor()
    hold = Event()
    service._writer.submit(hold.wait, 10)
    try:
        first = cut(page, "A")
        cancelled = service.snapshot(page, "手动", True, "手动")
        assert cancelled.cancel()
        latest = cut(page, "B")
        plain = service.snapshot(page, "B前")
        last = cut(page, "C")
    finally:
        hold.set()
    assert [job.result(5) for job in (first, latest, plain, last)] == ["A前", "B前", "B前", "C前"]
    assert [title for _, title, _ in calls] == ["A前", "B前", "B前", "C前"]


def test_only_nonreplaceable_jobs_full_refuses_before_mutation(desk, writer):
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin

    page, doc, _ = desk
    page._versions_enabled = True
    notices = []
    page.save_state.setText = notices.append
    hold = Event()
    service._writer.submit(hold.wait, 10)
    try:
        protected = [service.snapshot(page, str(i), True, "手动") for i in range(5)]
        assert all(protected)
        assert not StudioVideoFlowMixin._commit_playhead_edit(page, "split")
        assert doc.head == "root" and not page.undo_stack.count()
        assert "备份" in notices[-1] and "队列已满" in service.alerts.get_nowait()
        assert not any(f.cancelled() for f in protected)
    finally:
        hold.set()
    saved = [job.result(10) for job in protected]
    assert [r["id"] for r in writer.list()[::-1]] == saved
    assert StudioVideoFlowMixin._commit_playhead_edit(page, "split")
    assert doc.head != "root" and page.undo_stack.count() == 1
    service._writer.submit(lambda: None).result(10)
    assert len(writer.list()) == 6 and service.alerts.empty()


def test_frozen_ticket_failure_refuses_cut_before_mutation(desk, writer, monkeypatch):
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin

    page, doc, _ = desk
    page._versions_enabled = True
    notices = []
    page.save_state.setText = notices.append

    def fail(**_):
        raise RuntimeError("snapshot worker stopped")

    monkeypatch.setattr(doc, "freeze", fail)
    assert not StudioVideoFlowMixin._commit_playhead_edit(page, "ripple_start")
    assert not page.undo_stack.count() and doc.head == "root"
    assert "snapshot worker stopped" in notices[-1]
    assert not writer.file.exists()


@pytest.mark.parametrize("stale", [False, True])
def test_retry_is_bounded_and_bound_to_the_same_edit(fake, monkeypatch, stale):
    from twobyteasr.projects import unified_background

    editor, calls = fake
    page = editor()
    attempts = []

    def refuse(*args, **kw):
        attempts.append(1)
        if stale:
            page.project.owner.client.revision += 1
        raise RuntimeError("snapshot queue full; retry after saving")

    monkeypatch.setattr(unified_background, "capture_background", refuse)
    monkeypatch.setattr(service, "_FREEZE_RETRY_SECONDS", 0.04)
    start = time.perf_counter()
    with pytest.raises(ValueError, match="已变化" if stale else "写入繁忙"):
        cut(page, "refuse")
    elapsed = time.perf_counter() - start
    print(f"persistent refusal: stale={stale}, attempts={len(attempts)}, elapsed_ms={elapsed*1000:.2f}")
    assert elapsed < 0.5 and not calls
    if stale:
        assert len(attempts) == 1
    else:
        assert len(attempts) >= 2


def test_explicit_rust_refusal_retries_but_unknown_receipt_does_not(fake, monkeypatch):
    from twobyteasr.projects import unified_background

    editor, calls = fake
    page = editor()
    original = unified_background.capture_background
    attempts = []

    def freeze(*args, **kw):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("snapshot queue full; retry after saving")
        if len(attempts) == 2:
            return original(*args, **kw)
        raise RuntimeError("document closed before receipt")

    monkeypatch.setattr(unified_background, "capture_background", freeze)
    assert cut(page, "queued").result(5) == "queued前"
    with pytest.raises(ValueError, match="document closed"):
        cut(page, "uncertain")
    assert len(attempts) == 3
    assert calls == [("same", "queued前", 0)]


def test_executor_cancellation_releases_waiting_snapshots(fake, monkeypatch):
    editor, calls = fake
    drain = Future()
    with monkeypatch.context() as local:
        local.setattr(service._writer, "submit", lambda fn: drain)
        page = editor()
        jobs = [cut(page, "first"), service.snapshot(page, "manual", True), cut(page, "last")]
        assert drain.cancel()
        assert all(task.cancelled() for task in jobs)
        assert not wait(jobs, timeout=0).not_done
    assert service.alerts.get_nowait()
    assert cut(page, "next").result(5) == "next前"
    assert calls == [("same", "next前", 0)]


def test_other_protected_commands_are_not_timeline_cuts(fake):
    editor, calls = fake
    page = editor()
    hold = Event()
    service._writer.submit(hold.wait, 10)
    try:
        edits = [
            cut(page, "Q"),
            service.before_command(page, type("ReviewCommand", (), {})(), label="review"),
            service.before_command(page, type("RoughCutApplyCommand", (), {})(), label="rough"),
            cut(page, "W"),
        ]
    finally:
        hold.set()
    assert [job.result(5) for job in edits] == ["Q前", "review前", "rough前", "W前"]
    assert len(calls) == 4


def test_published_save_waits_behind_four_barriers_and_cut_before_later_cut(desk, writer, monkeypatch, tmp_path):
    from twobyteasr.projects.unified_background import capture_background
    from twobyteasr.projects.version_vault import FORMAL

    page, doc, _ = desk
    page._versions_enabled = True
    path = page.project_path = tmp_path / "published.2byteproj"
    seed = Vault(tmp_path / "seed")
    frozen = capture_background(page, page.project, doc.client.revision, storage=True)
    raw = seed.read(seed.capture(frozen, path, "seed"))[0]
    path.write_bytes(raw)
    monkeypatch.setattr(service, "active", True)
    hold, full = Event(), Event()
    acquire = service._slots.acquire

    def observe(*args, **kwargs):
        accepted = acquire(*args, **kwargs)
        if not accepted:
            full.set()
        return accepted

    monkeypatch.setattr(service._slots, "acquire", observe)
    service._writer.submit(hold.wait, 15)
    with ThreadPoolExecutor(1) as publisher:
        try:
            manual = [service.snapshot(page, str(i), True, "手动") for i in range(4)]
            first = cut(page, "A")
            job = publisher.submit(service.after_save, path, raw[:8], raw[8:], False)
            assert full.wait(3)
            try:
                second = cut(page, "B")
            except ValueError as error:
                assert "备份" in str(error)
                second = None
            print(f"first_cancelled={first.cancelled()}, second_accepted={second is not None}, "
                  f"pending={len(service._snapshots.pending)}, save_returned={job.done()}")
            assert not first.cancelled() and second is None and not job.done()
        finally:
            hold.set()
        job.result(10)
    service._writer.submit(lambda: None).result(20)
    rows = writer.list()[::-1]
    assert [r["id"] for r in rows[:-1]] == [f.result() for f in (*manual, first)]
    assert len(rows) == 6 and rows[-1]["kind"] == FORMAL
    assert writer.read(rows[-1]["id"])[1] == writer.standby().read(rows[-1]["id"])[1]
    assert path.read_bytes() == raw
    assert cut(page, "B").result(10) == writer.list()[0]["id"]


def test_refused_discard_also_closes_the_automatic_tail(fake):
    editor, calls = fake
    page = editor()
    hold = Event()
    service._writer.submit(hold.wait, 10)
    try:
        manual = [service.snapshot(page, str(i), True, "手动") for i in range(4)]
        first = cut(page, "A")
        assert service.keep_discarded(page) is False
        with pytest.raises(ValueError, match="备份"):
            cut(page, "B")
        assert not first.cancelled()
    finally:
        hold.set()
    assert [f.result(5) for f in (*manual, first)] == ["0", "1", "2", "3", "A前"]
    assert len(calls) == 5


def test_two_publications_get_fifo_admission_on_cancel_and_completion(fake, monkeypatch):
    editor, calls = fake
    monkeypatch.setattr(service, "active", True)
    monkeypatch.setattr(service, "_slots", BoundedSemaphore(1))
    hold = Event()
    service._writer.submit(hold.wait, 10)

    def waiting(count):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            with service._snapshots.lock:
                if len(service._snapshots.publishers) == count:
                    return
            time.sleep(0.002)
        pytest.fail("publisher did not wait")

    with ThreadPoolExecutor(2) as publisher:
        try:
            active = cut(editor(), "A")
            one = publisher.submit(service.after_save, "one", b"p", b"1", False)
            waiting(1)
            two = publisher.submit(service.after_save, "two", b"p", b"2", True)
            waiting(2)
            assert active.cancel()
            first = one.result(1)
            assert first is not None and not first.done() and not two.done()
        finally:
            hold.set()
        second = two.result(3)
    assert first.result(5) == b"p1" and second.result(5) == b"p2"
    assert calls == [("one", service.FORMAL, b"p1"), ("two", service.AUTO, b"p2")]
    assert service.alerts.empty()


@pytest.mark.parametrize("synchronous", [True, False])
def test_only_one_emergency_publication_when_writer_stays_blocked(fake, monkeypatch, synchronous):
    editor, calls = fake
    monkeypatch.setattr(service, "active", True)
    monkeypatch.setattr(service, "_PUBLISHED_WAIT_SECONDS", 0.05)
    hold = Event()
    service._writer.submit(hold.wait, 10)
    page = editor()
    try:
        tasks = [service.snapshot(page, str(i), True, "手动") for i in range(4)]
        first = cut(page, "A")
        start = time.monotonic()
        if synchronous:
            saved = service.after_save("saved", b"prefix", b"frame", False)
        else:
            with ThreadPoolExecutor(1) as publisher:
                saved = publisher.submit(service.after_save, "saved", b"prefix", b"frame", False).result(1)
        elapsed = time.monotonic() - start
        assert elapsed < 0.5 and saved is not None
        if not synchronous:
            assert elapsed >= 0.045
        assert len(service._snapshots.pending) == 6
        assert service.after_save("overflow", b"p", b"2", True) is None
        assert "文件已保存" in service.alerts.get_nowait()
        with pytest.raises(ValueError, match="备份"):
            cut(page, "B")
        assert not first.cancelled() and all(not f.cancelled() for f in tasks)
        assert len(service._snapshots.pending) == 6
    finally:
        hold.set()
    assert saved.result(5) == b"prefixframe"
    assert calls[-2:] == [("same", "A前", 0), ("saved", service.FORMAL, b"prefixframe")]
    assert service._snapshots.reserve.acquire(blocking=False)
    service._snapshots.reserve.release()


def test_failed_freeze_is_a_barrier_even_without_enqueue(fake, monkeypatch):
    from twobyteasr.projects import unified_background

    editor, calls = fake
    page = editor()
    hold = Event()
    service._writer.submit(hold.wait, 10)

    def rejected(*args, **kw):
        raise RuntimeError("freeze unavailable")

    try:
        first = cut(page, "A")
        with monkeypatch.context() as local:
            local.setattr(unified_background, "capture_background", rejected)
            assert service.snapshot(page, "manual", True, "手动") is None
        second = cut(page, "B")
    finally:
        hold.set()
    assert first.result(5) == "A前" and second.result(5) == "B前"
    assert len(calls) == 2
    assert service.alerts.get_nowait() == "freeze unavailable"


def test_published_file_is_not_reported_as_a_failed_save(fake, monkeypatch):
    monkeypatch.setattr(service, "active", True)

    def stopped(*args, **kw):
        raise OSError("backup thread unavailable")

    with monkeypatch.context() as local:
        local.setattr(service._writer, "submit", stopped)
        assert service.after_save("published", b"p", b"1", False) is None
    assert "文件已保存" in service.alerts.get_nowait()
    assert not service._snapshots.pending
    assert all(service._slots.acquire(blocking=False) for _ in range(5))


@pytest.mark.parametrize("failure_type", ["WorkerLost", "WorkerBusy"])
def test_lost_freeze_receipt_never_restarts_or_resends_through_session(desk, writer, monkeypatch, failure_type):
    """Inject uncertainty after a real, successful Rust request, inside _send."""
    from twobyteasr.projects import worker_errors

    page, doc, _ = desk
    page._versions_enabled = True
    attempts, restarts = [], []
    request = doc.client.request

    def after_acceptance(op, **options):
        result = request(op, **options)
        if op == "studio_freeze":
            attempts.append(options.get("within"))
            # Even if the worker's diagnostic text happens to be the usual
            # explicit refusal, transport loss is still ambiguous.
            raise getattr(worker_errors, failure_type)("snapshot queue full; retry after saving")
        return result

    monkeypatch.setattr(doc.client, "request", after_acceptance)
    monkeypatch.setattr(doc, "_restart", lambda: restarts.append(True))
    with pytest.raises(ValueError):
        cut(page, "Q")
    print(f"{failure_type}: freeze attempts={len(attempts)}, within={attempts[:3]}, restart={len(restarts)}")
    assert not restarts and len(attempts) == 1
    assert 0 < attempts[0] <= service._FREEZE_RETRY_SECONDS
    assert not writer.file.exists() and doc.head == "root"


def test_each_definite_refusal_uses_only_the_remaining_budget(fake, monkeypatch):
    from twobyteasr.projects import unified_background

    editor, _ = fake
    original = unified_background.capture_background
    budgets = []

    def refuse_twice(*args, **kw):
        budgets.append(kw.get("freeze_timeout"))
        if len(budgets) <= 2:
            raise RuntimeError("snapshot queue full; retry after saving")
        return original(*args, **kw)

    monkeypatch.setattr(unified_background, "capture_background", refuse_twice)
    assert cut(editor(), "Q").result(5) == "Q前"
    assert len(budgets) == 3 and None not in budgets
    assert 0 < budgets[2] < budgets[1] < budgets[0] <= service._FREEZE_RETRY_SECONDS


def test_generic_clip_operations_do_not_coalesce_with_verified_cuts(fake):
    from PySide6.QtGui import QUndoCommand
    from twobyteasr.timeline.razor_splice import RazorSplice
    from twobyteasr.timeline.studio_clip_edit import ClipEditCommand

    editor, calls = fake
    page = editor()
    hold = Event()
    service._writer.submit(hold.wait, 10)
    try:
        first = cut(page, "Q")
        clip = ClipEditCommand.__new__(ClipEditCommand)
        QUndoCommand.__init__(clip, "Q")
        generic = service.before_command(page, clip)
        unsupported = service.before_command(page, {"op": "move"}, operation="cut", label="move")
        split = service.before_command(page, {"op": "split"}, operation="cut", label="Ctrl+K")
        razor = RazorSplice.__new__(RazorSplice)
        QUndoCommand.__init__(razor, "razor")
        last = service.before_command(page, razor)
        assert not first.cancelled() and not generic.cancelled() and not unsupported.cancelled()
        assert split.cancelled()
    finally:
        hold.set()
    assert [f.result(5) for f in (first, generic, unsupported, last)] == [
        "Q前", "Q前", "move前", "razor前",
    ]
    assert len(calls) == 4


def test_confirmed_full_empty_ticket_is_released_without_cleanup_thread(desk, monkeypatch):
    from pathlib import Path
    import threading

    _, doc, _ = desk
    request = doc.client.request
    refused = []

    def reject(op, **kw):
        if op == "studio_freeze":
            refused.append(Path(kw["path"]))
            raise RuntimeError("snapshot queue full; retry after saving")
        return request(op, **kw)

    monkeypatch.setattr(doc.client, "request", reject)
    previous = set(threading.enumerate())
    for _ in range(4):
        with pytest.raises(RuntimeError, match="snapshot queue full"):
            doc.freeze(storage=True, within=0.1)
    cleanup = [t for t in threading.enumerate() if t not in previous and t.name == "studio-ticket-cleanup"]
    print(f"rejected={len(refused)}, directories={sum(p.exists() for p in refused)}, cleanup threads={len(cleanup)}")
    assert len(refused) == 4 and not cleanup and not any(p.exists() for p in refused)


@pytest.mark.parametrize("state", ["nonempty", "unknown", "lost", "timeout"])
def test_ambiguous_ticket_always_keeps_original_abandonment(desk, monkeypatch, state):
    from pathlib import Path
    from twobyteasr.projects import unified_document, worker_errors

    _, doc, _ = desk
    request = doc.client.request
    held = []

    def reject(op, **kw):
        if op == "studio_freeze":
            path = Path(kw["path"])
            if state == "nonempty":
                (path / "in-progress").write_bytes(b"worker")
            if state == "unknown":
                raise RuntimeError("unknown receipt")
            error = {"nonempty": RuntimeError, "lost": worker_errors.WorkerLost,
                     "timeout": worker_errors.WorkerBusy}[state]
            raise error("snapshot queue full; retry after saving")
        return request(op, **kw)

    monkeypatch.setattr(doc.client, "request", reject)
    monkeypatch.setattr(unified_document, "_abandon_ticket", lambda directory, proc: held.append((directory, proc)))
    with pytest.raises(RuntimeError):
        doc.freeze(storage=True, within=0.1)
    assert len(held) == 1 and held[0][1] is doc.client.proc
    directory = held[0][0]
    assert Path(directory.name).exists()
    if state == "nonempty":
        assert (Path(directory.name) / "in-progress").read_bytes() == b"worker"
    directory.cleanup()
