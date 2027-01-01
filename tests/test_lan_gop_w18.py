"""Closed-GOP dispatch to actual W14 subprocesses on two ephemeral loopback ports."""
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading
import time

import psutil
import pytest

from tests.test_gop_incremental_render_w18 import _media, _read, _title
from tests.test_lan_offload_w14 import FFMPEG, MODULE, ROOT
from twobyteasr.exports import gop_incremental_render as g
from twobyteasr.system.lan_client import KEY_ENV, LanClient, LanError, LanGopDispatcher, file_digest
from twobyteasr.system.processes import hidden_subprocess_kwargs


@contextmanager
def _server(folder):
    key = secrets.token_urlsafe(32)
    cmd = [sys.executable, "-B", "-X", "utf8", "-m", MODULE, "--root", folder, "--ffmpeg", FFMPEG,
           "--port", "0", "--stop-on-eof", "--job-timeout", "45"]
    node = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env={**os.environ, KEY_ENV: key}, **hidden_subprocess_kwargs())
    ready = queue.Queue()
    threading.Thread(target=lambda: ready.put(node.stdout.readline()), daemon=True).start()
    crashed = False
    descendants = []

    def disconnect():
        nonlocal crashed
        assert node.poll() is None
        descendants.extend(psutil.Process(node.pid).children(recursive=True))
        crashed = True
        node.kill()
        node.wait(timeout=5)

    try:
        response = ready.get(timeout=65)
        assert response and key.encode() not in response
        url = json.loads(response)["url"]
        assert url.startswith("http://127.0.0.1:")
        client = LanClient(url, key, timeout=5, retries=0)
        assert client.capabilities()["gop_engine"] == g._engine()
        yield client, disconnect, key
    finally:
        node.stdin.close()
        try:
            node.wait(timeout=15)
        except subprocess.TimeoutExpired:
            disconnect()
            raise
        finally:
            _, left = psutil.wait_procs(descendants, timeout=4)
            for process in left:
                try:
                    process.kill()
                except psutil.NoSuchProcess:
                    pass
            if left:
                assert not psutil.wait_procs(left, timeout=5)[1]
            node.stdout.close()
            err = node.stderr.read()
            node.stderr.close()
        assert key.encode() not in err
        if not crashed:
            assert node.returncode == 0, err[-1000:]


def _deliver(source, name, dispatcher=None, *, local=False, cache=None, cancelled=None):
    return g.render_incremental(
        source, source.parent / f"{name}.mp4", source.parent / (cache or f"cache-{name}"),
        overlays=[_title("Checked", start=8, stop=22)], settings=g.GopSettings(gop=24, preset="veryfast"),
        dispatch=dispatcher, full=local, cancelled=cancelled)


def _files(dispatcher):
    return {p.stem: (file_digest(p), p.stat().st_mtime_ns) for p in dispatcher.journal.directory.glob("*.mp4")}


def test_two_real_nodes_worker_dies_only_unfinished_gop_reassigned(tmp_path):
    source = _media(tmp_path, duration=10)
    incoming = file_digest(source)
    events, ran, completed = [], set(), set()
    killed = []
    saved = {}
    with _server(tmp_path / "first") as (one, kill, key1), _server(tmp_path / "second") as (two, _, key2):
        def event(row):
            events.append(dict(row, instant=time.monotonic()))
            if row["phase"] == "verified":
                completed.add(row["node"])
            if row["phase"] == "running":
                ran.add(row["node"])
                if not killed and row["node"] == 0 and completed == {0, 1}:
                    saved.update(_files(dispatch))
                    killed.append(row["key"])
                    kill()

        dispatch = LanGopDispatcher([one, two], tmp_path / "jobs", interval=.035, timeout=35, on_event=event)
        try:
            result = _deliver(source, "remote", dispatch)
        except Exception:
            print(events[-10:])
            raise
        assert ran == completed == {0, 1} and len(killed) == 1
        active = set()
        overlapping = False
        for row in events:
            if row["phase"] == "running":
                active.add(row["node"])
            if row["phase"] in ("done", "retired"):
                active.discard(row["node"])
            overlapping |= len(active) == 2
        assert overlapping
        summary = dispatch.last_run
        assert summary["verified"] == len(result.encoded) == 10
        assert summary["reassigned"] == killed and summary["completed_by"][killed[0]] == 1
        assert len(saved) >= 2 and saved.items() <= _files(dispatch).items()
        assert len({r["key"] for r in events if r["phase"] == "verified"}) == 10
        assert len([r for r in events if r["phase"] == "submitted"]) == 11
        assert [r["node"] for r in events if r["key"] == killed[0] and r["phase"] == "submitted"] == [0, 1]
        for receipt in dispatch.journal.directory.glob("*.json"):
            data = receipt.read_text("utf8")
            assert key1 not in data and key2 not in data and str(tmp_path) not in data
        print(json.dumps(dict(overlapping=overlapping, killed=1, verified=summary["verified"],
                              protected_at_crash=len(saved), retransmitted=len(summary["reassigned"]),
                              nodes=[list(summary["completed_by"].values()).count(i) for i in (0, 1)])))
    full = _deliver(source, "reference", local=True)
    assert _read(result.output) == _read(full.output)
    assert file_digest(source) == incoming
    # Even after both daemons exit and all temporary recipes disappear, a
    # fresh coordinator can reconstruct and verify a film without a network.
    offline = LanGopDispatcher([one, two], tmp_path / "jobs", interval=.02)
    restored = _deliver(source, "offline", offline)
    assert offline.last_run["recovered"] == 10 and not offline.last_run["verified"]
    assert _read(result.output) == _read(restored.output)


def test_resume_after_complete_outage_bad_segment_and_lost_receipt(tmp_path):
    source = _media(tmp_path, duration=5, tracks=2)
    saved, events = {}, []
    with _server(tmp_path / "lost") as (client, kill, _):
        def break_after_two(event):
            events.append(event)
            if event["phase"] == "running" and len(_files(first)) == 2 and not saved:
                saved.update(_files(first))
                kill()
        first = LanGopDispatcher([client], tmp_path / "session", interval=.04, on_event=break_after_two)
        with pytest.raises(LanError, match="2/5"):
            _deliver(source, "resume", first)
        assert not (tmp_path / "resume.mp4").exists()
        assert _files(first) == saved
    with _server(tmp_path / "replacement") as (new_client, _, _):
        fresh = LanGopDispatcher([new_client], tmp_path / "session", interval=.04, on_event=events.append)
        film = _deliver(source, "resume", fresh)
        assert saved.items() <= _files(fresh).items()
        assert fresh.last_run["recovered"] == 2 and fresh.last_run["verified"] == 3
        keys = list(_files(fresh))
        segment = fresh.journal.segment(keys[0])
        segment.write_bytes(b"damaged")
        segment.with_name(keys[1] + ".json").write_text("{}", encoding="utf8")
        fixed = _deliver(source, "repaired", fresh)
        assert fresh.last_run["recovered"] == 3 and fresh.last_run["verified"] == 2
        assert _read(film.output) == _read(fixed.output)
        print("restarted", len(saved), "verified before outage; corrupt/lost receipts repaired", 2)


@pytest.mark.parametrize("upstream", [False, True])
def test_cancelled_dispatch_preserves_verified_receipts_and_no_partial_movie(tmp_path, upstream):
    source = _media(tmp_path, duration=3)
    stop = threading.Event()
    with _server(tmp_path / "node") as (client, _, _):
        def event(row):
            if row["phase"] == "verified":
                stop.set()
        dispatch = LanGopDispatcher([client], tmp_path / "jobs",
                                    cancelled=None if upstream else stop.is_set, on_event=event)
        with pytest.raises(InterruptedError):
            _deliver(source, "cancelled", dispatch, cancelled=stop.is_set if upstream else None)
        saved = _files(dispatch)
        assert len(saved) == 1 and not (tmp_path / "cancelled.mp4").exists()
        resume = LanGopDispatcher([client], tmp_path / "jobs")
        _deliver(source, "cancelled", resume)
        assert resume.last_run["recovered"] == 1 and saved.items() <= _files(resume).items()


def test_strict_recipe_stale_master_and_duplicate_task_refused(tmp_path):
    source = _media(tmp_path, duration=1)
    with _server(tmp_path / "node") as (client, _, _):
        blob = client.upload(source)
        recipe = tmp_path / "bad.json"
        recipe.write_text('{"unsupported":"input"}', encoding="utf8")
        wrong = client.upload(recipe)
        bad = client.submit_gop(blob, wrong)
        assert client.wait(bad, timeout=15, interval=.05)["state"] == "failed"
        with pytest.raises(LanError):
            client.download(bad, tmp_path / "bad.mp4")
        assert not (tmp_path / "bad.mp4").exists()
        with pytest.raises(ValueError):
            LanGopDispatcher([client, client], tmp_path / "badids")
        dispatch = LanGopDispatcher([client], tmp_path / "jobs")

        def probe(tasks):
            task, = tasks
            with pytest.raises(ValueError, match="Duplicate"):
                dispatch([task, task])
            with pytest.raises(ValueError):
                dispatch([replace(task, key="0" * 64)])
            other = tmp_path / "other.mp4"
            other.write_bytes(b"not this master")
            with pytest.raises(ValueError):
                dispatch([replace(task, source=other)])
            dispatch(tasks)
        assert len(_deliver(source, "verified", probe).encoded) == 1

def test_job_id_survives_lost_post_reply_then_invalid_receipt_moves_to_other_node(tmp_path, monkeypatch):
    source = _media(tmp_path, duration=1)
    with _server(tmp_path / "node-a") as (first, _, key):
        submitted = []
        real_submit = first.submit_gop

        def drop_response(*args, **kwargs):
            submitted.append(real_submit(*args, **kwargs))
            raise ConnectionError("lost submission reply")
        monkeypatch.setattr(first, "submit_gop", drop_response)
        directory = tmp_path / "journal"
        with pytest.raises(LanError):
            _deliver(source, "first-try", LanGopDispatcher([first], directory))
        new = LanClient(f"http://{first.host}:{first.port}", key, timeout=6, retries=0)
        recovered = []
        dispatch = LanGopDispatcher([new], directory, on_event=recovered.append)
        finished = _deliver(source, "same-post", dispatch)
        assert [e['job'] for e in recovered if e['phase'] == 'submitted'] == submitted
        assert len(submitted) == 1 and len(finished.encoded) == 1
        with _server(tmp_path / "node-b") as (second, _, _):
            monkeypatch.setattr(new, 'status', lambda job: {"id": job, "state": "done", "kind": "gop",
                                                           "results": {"gop": {}}})
            pair = LanGopDispatcher([new, second], tmp_path / "new-journal")
            moved = _deliver(source, "reassigned", pair)
            assert len(pair.last_run['reassigned']) == 1
            assert list(pair.last_run['completed_by'].values()) == [1]
            assert _read(finished.output) == _read(moved.output)


def test_return_package_to_delivery_queue_real_remote_increment(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.delivery_graph import DeliveryGraph, DeliveryTarget
    from twobyteasr.projects.studio_project import (
        StudioCue, StudioMedia, SubtitleProject, load_project, save_project,
    )
    from twobyteasr.projects.team_handoff import merge_handoff, pack_handoff, unpack_handoff
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    app = QApplication.instance() or QApplication([])
    source = _media(tmp_path, duration=60)
    p = SubtitleProject(StudioMedia(str(source), width=256, height=144, duration_ms=60000),
                        cues=[StudioCue('lead', 25200, 26300, 'Draft')])
    p.validate()
    graph = DeliveryGraph(p, [DeliveryTarget("web", width=256, height=144),
                              DeliveryTarget("clean", "clean", width=256, height=144)])
    SetCueFieldsCommand(p, 'lead', {'text': 'Alice'}, 'Edit').redo()
    job = graph.enqueue(p, tmp_path, clean_masters={"web": source})
    initial, = job.run()["items"]
    assert initial["state"] == "done", initial["error"]
    master = save_project(p, tmp_path / "master.2byteproj")
    graph = graph.rebased(p)
    sent = pack_handoff(master, tmp_path / "first.2bytehandoff", member='A')
    entry = unpack_handoff(sent, tmp_path / "editor", current=p, available_fonts=())
    other = load_project(entry.project_path)
    SetCueFieldsCommand(other, 'lead', {'text': 'Alison'}, 'Edit').redo()
    save_project(other, entry.project_path)
    returned = pack_handoff(entry.project_path, tmp_path / "return.2bytehandoff", member='B')
    receipt = unpack_handoff(returned, tmp_path / "received", current=p, available_fonts=())
    current = merge_handoff(master, receipt).resolve()
    assert current.cues[0].text == "Alison" and p.cues[0].text == 'Alice'
    job = graph.enqueue(current, tmp_path, clean_masters={"web": source})
    assert job.impacts["web"].ranges_ms == ((25200, 26300),) and not job.impacts["clean"].affected
    with _server(tmp_path / "node") as (node, _, _):
        dispatch = LanGopDispatcher([node], tmp_path / "delivery-journal")
        final, = job.run(dispatch=dispatch)["items"]
    assert final["state"] == "done", final["error"]
    movie = Path(final["outputs"]["video"])
    info = json.loads(movie.with_suffix(".delivery.json").read_text("utf8"))["gop"]
    assert dispatch.last_run['verified'] == 1 and info["encoded"] == [[600, 660]]
    assert len(info['reused']) == 23 and info['reuse_ratio'] >= .95
    reference = g.render_incremental(source, tmp_path / "reference.mp4", tmp_path / "full",
                                     project=load_project(final['outputs']['project']), full=True)
    assert _read(movie) == _read(reference.output)
    assert _read(movie)[0] != _read(initial["outputs"]["video"])[0]
    print("handoff -> W6 -> LAN", info["reuse_ratio"], "match full", True)
    assert app

def test_qt_queue_buttons_and_paired_node_resume(tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog, QWidget
    from twobyteasr.studio.handoff_merge_ui import HandoffMergeDialog
    from twobyteasr.projects.delivery_graph import DeliveryGraph, DeliveryTarget
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    app = QApplication.instance() or QApplication([])

    def wait_ui():
        stop = time.monotonic() + 45
        while dialog.busy and time.monotonic() < stop:
            app.processEvents()
            time.sleep(.004)
        assert not dialog.busy, dialog.status.text()

    source = _media(tmp_path, duration=3)
    p = SubtitleProject(StudioMedia(str(source), width=256, height=144, duration_ms=3000),
                        cues=[StudioCue('first', 800, 1900, 'Before')])
    p.validate()
    graph = DeliveryGraph(p, [DeliveryTarget("web", width=256, height=144),
                              DeliveryTarget("clean", "clean", width=256, height=144)])
    graph_file = graph.save(tmp_path / 'master.delivery.json')
    SetCueFieldsCommand(p, 'first', {'text': 'After'}, 'Edit').redo()
    page = QWidget()
    page.project, page.project_path = p, tmp_path / 'main.2byteproj'
    dialog = HandoffMergeDialog(page)
    dialog.show()
    dialog.tabs.setCurrentIndex(2)
    dialog._set_graph(graph_file)
    dialog.scan_button.click()
    wait_ui()
    assert dialog.table.rowCount() == 2, dialog.status.text()
    dialog.table.setCurrentCell(0, 0)
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: (str(source), ''))
    dialog.bind_button.click()
    assert dialog.clean_masters == {'web': source}
    with _server(tmp_path / 'paired') as (client, _, key):
        def enter_node():
            panel = app.activeModalWidget()
            panel.address.setText(f'http://{client.host}:{client.port}')
            panel.key.setText(key)
            panel._add()
            panel.accept()
        QTimer.singleShot(50, enter_node)
        dialog.nodes_button.click()
        assert len(dialog.clients) == 1
        output = tmp_path / 'deliveries'
        monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_: str(output))
        dialog.deliver_button.click()
        wait_ui()
        assert '1 / 1' in dialog.status.text(), dialog.status.text()
        folder, = (output / '.delivery').iterdir()
        state = folder / 'segments/gop-v1'
        assert len(list(state.glob('*.mp4'))) == 2
        report = json.loads((folder / 'batch-report.json').read_text('utf8'))
        assert report['counts']['done'] == 1 and report['counts']['failed'] == 0
        movie = Path(report['items'][0]['outputs']['video'])
        version = file_digest(movie), movie.stat().st_mtime_ns
        assert all(key not in f.read_text('utf8') for f in folder.rglob('*.json'))
    # A completed W6 item must remain valid even after the server exits.
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_: str(folder))
    dialog.resume_button.click()
    wait_ui()
    assert '1 / 1' in dialog.status.text() and (file_digest(movie), movie.stat().st_mtime_ns) == version
    dialog.reject()
    page.close()
    page.deleteLater()
    app.processEvents()
