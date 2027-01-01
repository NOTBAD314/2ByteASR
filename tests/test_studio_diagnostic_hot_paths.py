"""Regression tests for the recognition launch and playback diagnostic hot paths."""
from copy import deepcopy
import json
from threading import Event
from types import SimpleNamespace as NS
import time

import pytest


def test_lookup_never_spawns_even_with_no_preview_codec(tmp_path, monkeypatch):
    from twobyteasr.system import processes
    from twobyteasr.exports import render_cache_worker as worker
    from twobyteasr.projects import studio_project
    from twobyteasr.studio import studio_prerender
    from .test_render_chunks import fixture
    monkeypatch.setattr(studio_project, "studio_data_root", lambda: tmp_path)
    def forbidden(*args, **kwargs):
        pytest.fail("lookup started a child, probed a codec or rendered a block")
    monkeypatch.setattr(processes, "popen_hidden_subprocess", forbidden)
    monkeypatch.setattr(worker, "select", forbidden)
    monkeypatch.setattr(worker, "write_chunk", forbidden)
    graph = fixture(tmp_path)
    for profile, cancelled in [("preview", False), ("exact", False), ("exact", True)]:
        rows, done, cancel = [], [], Event()
        if cancelled:
            cancel.set()
        request = dict(lookup=True, graph=deepcopy(graph), position=0, range=(0, 400), profile=profile)
        studio_prerender.supervise(request, cancel, Event(), None, rows.append, done.append)
        assert done == [not cancelled]
        assert not any(row.get("error") or "first" in row for row in rows)


def test_mixed_cache_lookup_selects_each_matching_receipt_without_claiming_hardware(tmp_path, monkeypatch):
    from hashlib import sha256
    from twobyteasr.exports import render_cache_worker as worker
    from twobyteasr.exports.render_cache_codec import stated
    from twobyteasr.exports.render_chunks import chunks
    from twobyteasr.projects import studio_project
    from .test_render_chunks import fixture
    monkeypatch.setattr(studio_project, "studio_data_root", lambda: tmp_path)
    graph = fixture(tmp_path)
    # Distinct source windows for these two independently encoded chunks.
    graph["video_tracks"][0]["clips"][1].update(source_in_ms=20, source_out_ms=220)
    root = tmp_path / "render-cache"
    for index, name in enumerate(("libx264", "h264_nvenc")):
        codec = stated(dict(encoder=name, hwdec="d3d11va-copy"))
        renderer = worker.engine() + '|' + json.dumps(codec.identity, sort_keys=True)
        chunk = list(chunks(graph, 0, 400, renderer))[index]
        path = root / chunk.key[:2] / (chunk.key + ".preview.mkv")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test")
        path.with_suffix(".json").write_text(json.dumps(dict(key=chunk.key, frames=chunk.frames,
            version=2, sha256=sha256(path.read_bytes()).hexdigest(),
            bytes=4, media_mtime_ns=path.stat().st_mtime_ns, quality_ok=True, codec=codec.identity)))
    rows = []
    worker.run(dict(lookup=True, graph=graph, range=(0, 400), position=0, profile='preview'),
               rows.append, lambda: False)
    assert [row['encoder'] for row in rows] == ["libx264", "h264_nvenc"]
    assert all(row['path'] and not row['hwdec'] for row in rows)


def test_hot_sampling_retains_failures_and_detailed_records(tmp_path):
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        for _ in range(10):
            store.record("player.ipc", dict(result="submitted"))
        store.record("player.ipc", dict(result="failed", error_code="transport_timeout"))
        store.record("player.ipc", dict(level="WARN"))
        store.set_detailed(60)
        for _ in range(2):
            store.record("player.ipc", dict(result="submitted"))
        assert len([r for r in store.recent if r["kind"] == "player.ipc"]) == 5
        assert store.recent[1]["error_code"] == "transport_timeout"
        assert store.losses["sampled_events"] == 9
    finally:
        store.close_store()


def test_export_preparation_skips_live_session(tmp_path):
    from twobyteasr.diagnostics.support_bundle import collect
    instance = NS(root=tmp_path, directory=tmp_path / "current", sanitizer=None,
                  snapshot=lambda: pytest.fail("redundant live scan"))
    assert collect(tmp_path, instance=instance, reuse_scans=True, warm_ended_only=True) is None


def test_heartbeat_trusts_only_fresh_events_from_current_generation():
    from twobyteasr.playback.studio_mpv import _MpvCommandActor
    sent = []
    obs = dict(source="property_change", source_generation=7, position=0.,
               observed_monotonic_ts=time.monotonic())
    actor = NS(controller=NS(running=True, _send=lambda cmd, **kw: sent.append(cmd)),
               _pipe=object(), _source_generation=7, _degraded=False, recovery_exhausted=lambda: False,
               position_observation=lambda: obs, seconds_since_exchange=lambda: .04)
    _MpvCommandActor._heartbeat(actor)
    assert not sent
    obs["source_generation"] = 6
    _MpvCommandActor._heartbeat(actor)
    obs["source_generation"] = 7
    obs["observed_monotonic_ts"] -= 1
    _MpvCommandActor._heartbeat(actor)
    assert sent == [["get_property", "time-pos"]] * 2


def test_launch_uses_one_secret_snapshot_and_cached_model_status(monkeypatch):
    from twobyteasr.app import ui
    from twobyteasr.local_models import model_status_cache
    from twobyteasr.providers import llm_config
    reads = []
    monkeypatch.setattr(llm_config, "_read_secret_file", lambda path: reads.append(1) or {})
    monkeypatch.setattr(llm_config, "session_credentials_enabled", lambda: False)
    monkeypatch.setattr(llm_config, "keychain_storage_enabled", lambda: False)
    monkeypatch.setattr(ui, "installed_model_keys", lambda p: pytest.fail("synchronous scan"))
    monkeypatch.setattr(model_status_cache, "cached_registry", lambda p: NS(installed_keys=lambda: {"firered_aed"}, pending_keys={"moss"}))
    monkeypatch.setattr(model_status_cache, "registry_is_current", lambda *args: True)
    def launch(**kwargs):
        for _ in range(4):
            llm_config._read_secrets()
        assert ui.missing_selected_local_models(dict(primary_asr_backend="api",
            firered_asr_backend="local"), models={}) == ()
    for _ in range(2):
        ui.MainWindow._start_run(NS(_prepare_recognition_run=launch))
    assert len(reads) == 2

def test_receipts_restart_and_different_commands_survive_sampling(tmp_path):
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        for phase in ("property-change", "playback-restart"):
            store.record("player.state", dict(phase=phase))
        for cmd in ("seek", "set_property"):
            store.record("player.ipc", dict(command_id=cmd, result="submitted"))
            store.record("player.ipc", dict(command_id=cmd, result="completed"))
            store.record("player.ipc", dict(command_id=cmd, result="completed"))
        assert len(store.recent) == 8
    finally:
        store.close_store()


@pytest.mark.parametrize("outcome", ["ready", "stale", "cancel"])
def test_pending_model_wait_resumes_once_and_only_for_same_request(monkeypatch, outcome):
    from twobyteasr.app import ui
    from twobyteasr.local_models import model_status_cache as cache
    queued, starts, releases = [], [], []
    registry = NS(installed_keys=lambda: {"firered_aed"}, pending_keys={"firered_aed"})
    values = dict(primary_asr_backend="api", firered_asr_backend="local")
    monkeypatch.setattr(cache, "cached_registry", lambda root: registry)
    monkeypatch.setattr(cache, "request_registry", lambda root: None)
    monkeypatch.setattr(cache, "registry_is_current", lambda *a: False)
    assert ui.missing_selected_local_models(values, models={}) is None
    monkeypatch.setattr(cache, "registry_is_current", lambda *a: True)
    assert ui.missing_selected_local_models(values, models={}) is None
    monkeypatch.setattr(ui, "QTimer", NS(singleShot=lambda ms, host, callback: queued.append(callback)))
    monkeypatch.setattr(ui, "bind_text", lambda *args: None)
    class Window:
        _model_wait_identity = ui.MainWindow._model_wait_identity
        _end_model_wait = ui.MainWindow._end_model_wait
        _wait_for_selected_models = ui.MainWindow._wait_for_selected_models
        _cancel_run = ui.MainWindow._cancel_run
        media_paths = ["a.mp4"]
        current_project_profile = None
        legacy = NS(RUNTIME_SETTINGS={})
        start_button = NS(setText=lambda text: None)
        cancel_run_button = NS(setEnabled=lambda value: None)
        asr_save_status = None
        def _asr_values(self):
            return values.copy()
        def _subtitle_language_options(self):
            return {}
        def _release_run_state(self):
            releases.append(1)
        def _start_run(self):
            starts.append(1)
    win = Window()
    win._wait_for_selected_models(values, "start")
    queued.pop()()
    assert not starts
    if outcome == "cancel":
        win._cancel_run()
    elif outcome == "stale":
        win.media_paths = ["b.mp4"]
    registry.pending_keys = {"moss"}
    callback = queued.pop()
    callback()
    callback()
    assert starts == ([1] if outcome == "ready" else [])
    assert releases == [1]


def test_mcp_pending_returns_not_ready_and_never_resumes(monkeypatch):
    from twobyteasr.app import ui
    from twobyteasr.local_models import model_status_cache
    warm, releases = [], []
    monkeypatch.setattr(model_status_cache, "request_registry", lambda root: warm.append(root))
    monkeypatch.setattr(ui, "missing_selected_local_models", lambda *args, **kwargs: None)
    monkeypatch.setattr(ui, "_language_preflight_values", lambda *args: {})
    host = NS(start_button=NS(text=lambda: "start", setText=lambda text: None,
                             repaint=lambda: None, setEnabled=lambda enabled: None),
              media_paths=["a.mp4"], _run_in_progress=False, legacy=NS(RUNTIME_SETTINGS={}),
              _asr_values=lambda: {}, _subtitle_language_options=lambda: dict(recognition_language="zh"),
              _release_run_state=lambda: releases.append(1), primary_asr_backend=NS(currentData=lambda: "moss"),
              _wait_for_selected_models=lambda *a: pytest.fail("MCP request must not auto-start"))
    ui.MainWindow._prepare_recognition_run(host, noninteractive=True)
    assert host._run_block_code == "not_ready"
    assert warm == [ui.APP_ROOT] and releases == [1]


def test_windows_sync_call_queues_native_actions(monkeypatch):
    import ctypes
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows OLE")
    from PySide6.QtCore import QTimer
    from twobyteasr.system.qt_threads import native_action as _native_action
    pending, calls = [], []
    monkeypatch.setattr(ctypes.windll.user32, "InSendMessageEx", lambda arg: 1)
    monkeypatch.setattr(QTimer, "singleShot", lambda delay, host, callback: pending.append(callback))
    _native_action(None, lambda: calls.append("copy"))
    assert not calls
    pending.pop()()
    assert calls == ["copy"]


def test_routine_positions_are_sampled_but_unexpected_jumps_survive(tmp_path):
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        for reason in ("cached_video_frame", "heartbeat", "local_pause_state", "property_change", "optimistic_seek"):
            store.record("POSITION_MUTATION", dict(reason=reason, delta=16))
        store.record("POSITION_MUTATION", dict(reason="heartbeat", delta=-9000))
        store.record("POSITION_MUTATION", dict(reason="unknown_mapping", delta_ms=1))
        store.record("POSITION_MUTATION", dict(reason="heartbeat", delta="invalid"))
        store.record("POSITION_MUTATION", dict(reason="heartbeat", delta=1, level="ERROR"))
        assert store.losses["sampled_events"] == 3
        assert len(store.recent) == 6
        assert any(r.get("reason") == "optimistic_seek" for r in store.recent)
        assert not store.losses["format_failed"]
    finally:
        store.close_store()


def test_lightweight_command_receipts_keep_failure_context_and_detailed_snapshots(tmp_path):
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        for op in ("success", "failed", "detailed"):
            args = dict(operation_id=op, action="player.seek")
            if op == "detailed":
                store.set_detailed(60)
            store.record("operation.start", dict(**args, result="started"))
            before = dict(project_playhead_ms=15, mapping=dict(active=True))
            store.record("command.received", dict(**args, before=before))
            before["project_playhead_ms"] = 999
            if op != "failed":
                store.record("command.result", dict(**args, result="completed", after=dict(project_playhead_ms=120)))
            store.record("operation.end", dict(**args, result="failed" if op == "failed" else "completed"))
        rows = {(row["operation_id"], row["kind"]): row for row in store.recent}
        assert rows["success", "command.result"]["before"] == {"project_playhead_ms": 15}
        assert rows["success", "command.result"]["after"]["project_playhead_ms"] == 120
        assert rows["failed", "operation.end"]["before"]["project_playhead_ms"] == 15
        assert rows["detailed", "command.received"]["before"]["mapping"] == {"active": True}
        assert store.losses["coalesced_snapshots"] == 2
    finally:
        store.close_store()


@pytest.mark.parametrize("fallback", [True, False])
def test_search_index_is_built_from_sanitized_rows_in_display_order(tmp_path, monkeypatch, fallback):
    from twobyteasr.diagnostics import support_bundle as bundle
    from twobyteasr.diagnostics.event_log import EventStore
    if fallback:
        monkeypatch.setattr(bundle, "orjson", None)
    store = EventStore(tmp_path)
    try:
        store.record("player.ipc", dict(request_id=987654321098765432109, api_key="DoNotExpose"))
        store.record("player.ipc", dict(request_id=42, result="completed"))
        index = []
        data = bundle.collect(tmp_path, instance=store, scope="session", search=index)
        assert len(index) == len(data["events"]) == 2
        assert json.loads(index[0])["request_id"] == 987654321098765432109
        for row, value in zip(data["events"], index):
            assert "donotexpose" not in value
            assert f'"sequence":{row["sequence"]}' in value
    finally:
        store.close_store()


@pytest.mark.parametrize("kind,key,extra", [
    ("AUDIO_SYNC_FORWARD", "paused", {}),
    ("player.intent", "requested_paused", {}),
    ("player.command", "value", {"command_id": "set_property", "property_id": "pause"}),
    ("player.state", "value", {"phase": "property-change", "property": "pause"}),
])
def test_repeated_state_only_is_sampled(tmp_path, kind, key, extra):
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        for state, generation in [(False, 1), (False, 1), (True, 1), (False, 1), (False, 2), (False, 2)]:
            store.record(kind, {key: state, "transport_generation": [generation, 1], **extra})
        assert [(row[key], row["transport_generation"][0]) for row in store.recent] == [
            (False, 1), (True, 1), (False, 1), (False, 2)]
        assert store.losses["sampled_events"] == 2
    finally:
        store.close_store()


def test_sampled_kinds_cannot_hide_or_evict_errors_and_stalls(tmp_path, monkeypatch):
    from twobyteasr.diagnostics.event_log import EventStore
    gate = Event()
    original = EventStore._write
    monkeypatch.setattr(EventStore, "_write", lambda self: (gate.wait(5), original(self)))
    store = EventStore(tmp_path, capacity=8)
    try:
        store.record("INPUT_PAINT", dict(total_ms=2))
        store.record("INPUT_PAINT", dict(level="ERROR", total_ms=900))
        store.record("INPUT_PAINT", dict(level="WARN", total_ms=3))
        store.record("INPUT_PAINT", dict(total_ms=800))
        assert store._queued_low == 1
        for i in range(8):
            store.record("OTHER", dict(index=i))
        store.record("OTHER", dict(level="ERROR"))
        assert store._queued_low == 0 and store._queued_info == 4
        rows = store.recent
        assert [row["total_ms"] for row in rows if row["kind"] == "INPUT_PAINT"] == [900, 3, 800]
        assert store._queued_low == store._queued_info == 0
    finally:
        gate.set()
        store.close_store()


def test_report_hash_query_matches_only_top_level_sequence():
    from twobyteasr.diagnostics.support_dialog import _matches_search
    for sequence, expected in ((12, True), (120, False), (None, False)):
        row = dict(sequence=sequence, nested={"sequence": 12}, name="example")
        encoded = json.dumps(row, separators=(",", ":"))
        assert _matches_search(row, encoded, "#12") is expected
        assert _matches_search(row, encoded, "example")


def test_seek_request_ids_pair_and_missing_metadata_round_trips(tmp_path):
    from twobyteasr.diagnostics import support_bundle
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        for request_id in (41, 42):
            for result in ("submitted", "completed"):
                store.record("player.ipc", dict(command_id="seek", result=result, request_id=request_id))
        events = support_bundle.collect(tmp_path, instance=store, scope="session")["events"]
        assert [(row["request_id"], row["result"]) for row in events] == [
            (41, "submitted"), (41, "completed"), (42, "submitted"), (42, "completed")]
        assert all(row["project_id"] is None and row["operation_id"] is None for row in events)
    finally:
        store.close_store()


def test_private_journal_expands_before_report_and_never_changes_legacy_fields(tmp_path):
    import zipfile
    from twobyteasr.diagnostics import support_bundle
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path / "journal")
    try:
        store.record("PLAYBACK_HEALTH", dict(project_id="project-0123456789abcdef", phase="ok",
            audio={"stats": [{"peak": n, "sample_rate": 48000} for n in range(48)]},
            api_key="not-in-report", operation_id="op-1", request_id=7))
        assert store.flush_pending()
        canonical = store.recent[-1]
        line = (store.directory / "events.jsonl").read_bytes()
        disk = json.loads(line)
        assert "@j1" in disk and "@z1" in disk
        for name in ("kind", "level", "time", "event_name", "sequence", "request_id", "operation_id"):
            assert disk[name] == canonical[name]
        assert support_bundle._Pending.parse(line, store.session_id) == canonical
        legacy = json.dumps(canonical).encode() + b"\n"
        assert support_bundle._Pending.parse(legacy, store.session_id) == canonical
        result = support_bundle.export_report(tmp_path / "report.zip", root=store.root, instance=store, scope="session")
        with zipfile.ZipFile(result["target"]) as archive:
            rows = archive.read("events.jsonl")
        assert b"not-in-report" not in rows
        assert json.loads(rows.splitlines()[0]) == canonical
    finally:
        store.close_store()


@pytest.mark.parametrize("bad", ["oversize", "truncated", "duplicate", "trailing"])
def test_private_journal_inflate_is_bounded_and_cannot_replace_identity(bad):
    import base64
    import zlib
    from twobyteasr.diagnostics import event_log, support_bundle
    raw = {"sequence": 6} if bad == "duplicate" else {"body": "x" * (
        event_log.MAX_EVENT_BYTES + 1 if bad == "oversize" else 800)}
    packed = zlib.compress(json.dumps(raw).encode())
    if bad == "truncated":
        packed = packed[:-1]
    if bad == "trailing":
        packed += b"trailing"
    line = json.dumps({"@j1": [1] + [None] * (len(event_log._JOURNAL_V1) - 1),
                       "@z1": base64.b64encode(packed).decode(), "sequence": 5}).encode() + b"\n"
    with pytest.raises(ValueError):
        support_bundle._Pending.parse(line, "session")


def test_private_journal_preserves_both_adapter_and_authoritative_envelopes(tmp_path):
    from twobyteasr.diagnostics import support_bundle
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path)
    try:
        store.record("player.intent", dict(time="old", kind="player.intent", sequence=77,
            requested_paused=True, caller_frames=[dict(module="app.py", line=i) for i in range(28)]))
        assert store.flush_pending()
        line = (store.directory / "events.jsonl").read_bytes()
        assert "@r1" in json.loads(line)
        expanded = support_bundle._Pending.parse(line, store.session_id)
        assert expanded == store.recent[-1]
        assert expanded["reported_sequence"] == 77 and expanded["reported_kind"] == expanded["kind"]
    finally:
        store.close_store()
