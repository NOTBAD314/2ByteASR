"""Reconnect must retire work even when the path string cycles back to its old value."""
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace as NS

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from twobyteasr.media import media_availability as health
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio import studio_media_flow as flow
from twobyteasr.studio.studio_media_flow import StudioMediaFlowMixin as Flow
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset


def make(path):
    p = SubtitleProject(StudioMedia(str(path), duration_ms=3600, width=96, height=64))
    p.validate()
    p.media_pool[0].audio_metadata.update(has_audio=True, channels=1)
    return p


def test_legacy_open_probe_never_touches_the_volume_in_the_foreground(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    media = tmp_path/'source.mov'
    media.write_bytes(b'fake')
    project = make(media)
    owner = threading.get_ident()
    called, events, replies = [], [], []
    gate = threading.Event()
    real = Path.is_file

    def delayed(path):
        if path == media:
            called.append(threading.get_ident())
            if owner in called:
                gate.wait(.12)
        return real(path)

    def probe(source):
        called.append(threading.get_ident())
        gate.wait(2)
        return {'source_path': source, 'duration_ms': 3600}

    monkeypatch.setattr(Path, 'is_file', delayed)
    monkeypatch.setattr(flow, 'probe_media_identity', probe)
    page = NS(project=project, _project_probe_generation=0, _studio_trace=lambda *a, **k: None,
              project_media_probe_ready_signal=NS(emit=lambda *args: replies.append(args)))
    QTimer.singleShot(0, lambda: events.append(('heartbeat', gate.is_set())))
    start = time.perf_counter()
    Flow._schedule_project_media_probe(page, project, str(tmp_path/'project.2byteproj'))
    ms = round(1000*(time.perf_counter()-start), 3)
    try:
        end = time.monotonic()+2.
        while not events and time.monotonic() < end:
            app.processEvents()
    finally:
        gate.set()
        app.processEvents()
        if getattr(page, '_project_probe_thread', None):
            page._project_probe_thread.join(timeout=2)
    print('foreground checks', called.count(owner), 'submit_ms', ms, 'heartbeat', events)
    assert owner not in called and events == [('heartbeat', False)]
    assert replies and replies[0][2]['identity']['duration_ms'] == 3600


def test_old_metadata_after_a_same_path_change_cannot_rehydrate_the_new_source(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    media = tmp_path/'source.mov'
    media.write_bytes(b'fake')
    p = make(media)
    replies = []
    gate, entered = threading.Event(), threading.Event()
    old = dict(source_path=str(media), fingerprint='A', duration_ms=3600, width=96, height=64,
               has_video=True, has_audio=True, video_start_ms=0)
    new = dict(old, fingerprint='B', video_start_ms=200)
    def probe(path):
        entered.set()
        gate.wait(2.)
        return old
    monkeypatch.setattr(flow, 'probe_media_identity', probe)
    page = NS(project=p, project_path=str(tmp_path/'sample.2byteproj'), _project_probe_generation=0,
              _studio_trace=lambda *a, **k: None, timeline=NS(refresh_media_graph=lambda **kw: None, playhead_ms=700),
              _refresh_edit_playback_state=lambda: None, _sync_multitrack_preview_at=lambda ms: None,
              project_media_probe_ready_signal=NS(emit=lambda *args: replies.append(args)))
    Flow._schedule_project_media_probe(page, p, page.project_path)
    app.processEvents()
    try:
        assert entered.wait(1)
        uid = p.media_pool[0].asset_id
        cmd = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(w, uid, str(media), identity=new))
        cmd.redo()
    finally:
        gate.set()
        page._project_probe_thread.join(timeout=2)
    for args in replies:
        Flow._project_media_probe_ready(page, *args)
    assert p.media.fingerprint == p.media_pool[0].fingerprint == 'B'


def test_lost_source_is_not_submitted_to_waveform_or_probed_on_foreground(tmp_path, monkeypatch):
    media = tmp_path/'source.mov'
    media.write_bytes(b'x')
    p = make(media)
    calls, jobs = [], []
    original_file = Path.is_file
    original_resolve = Path.resolve

    def seen_file(path):
        if path == media:
            calls.append('is_file')
        return original_file(path)

    def seen_resolve(path, *args, **kwargs):
        if path == media:
            calls.append('resolve')
        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'is_file', seen_file)
    monkeypatch.setattr(Path, 'resolve', seen_resolve)
    timeline = NS()
    page = NS(project=p, timeline=timeline, _studio_mark_startup_milestone=lambda *a, **k: None,
              _start_next_project_waveform=lambda: jobs.extend(page._waveform_pending_media))
    health.apply_availability(p, {str(media): dict(path=str(media), status='missing', reason='gone')})
    Flow._generate_project_waveforms(page)
    print('unavailable source lookups', calls, 'jobs', jobs)
    assert not calls and not jobs
    health.apply_availability(p, {str(media): dict(path=str(media), status='available', signature=[1, 2])})
    Flow._generate_project_waveforms(page)
    assert not calls and jobs == [os.path.abspath(media)]


def test_waveform_result_after_cancel_does_not_replace_new_waveform():
    seen = []
    page = NS(timeline=NS(set_cache=seen.append, set_waveform_state=lambda *_: None),
              _waveform_generation=7, _waveform_cancel_event=threading.Event(),
              _waveform_inflight_lock=threading.Lock(), _waveform_pending_media=['old.mov'],
              _studio_mark_startup_milestone=lambda *_a, **_k: None, _start_next_project_waveform=lambda *_: None)
    cancel = page._waveform_cancel_event
    Flow._cancel_waveform_jobs(page)
    Flow._waveform_ready(page, 8, 'new.mov', 'full', 'new')
    Flow._waveform_ready(page, 7, 'old.mov', 'full', 'late')
    assert cancel.is_set() and seen == ['new']


def test_opt_in_proxy_selection_retires_old_request_during_a_disconnect(tmp_path, monkeypatch):
    """The Qt selection and target are real. The decoder boundary records requests only."""
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import proxy_preview
    from twobyteasr.playback.playback_plan import invalidate_playback_plan
    app = QApplication.instance() or QApplication([])

    class Page(QWidget):
        navigation_preview = Signal(int, str)

    class Engine:
        def __init__(self, *_):
            self.mode, self.fill = 'auto', False
            self.requests = []

        def control(self, op):
            self.mode = op

        def request(self, *args):
            self.requests.append(args)

        def cancel(self):
            pass

        def close(self):
            pass

    monkeypatch.setenv('TUBAI_PROXY_EXE', str(tmp_path/'test-double'))
    monkeypatch.setenv('TUBAI_PROXY_CACHE', str(tmp_path/'segments'))
    monkeypatch.setattr(proxy_preview, 'Engine', Engine)
    media = tmp_path/'source.mov'
    media.write_bytes(b'synthetic proxy request')
    p = make(media)
    assert not p.media_pool[0].offline
    page = Page()
    page.project = p
    page.session = NS(runtime=None)
    page.timeline = NS(playhead_ms=1250)
    page.video = NS(_paused=True, _frame_step_pending=False, controller=object())
    page.isVisible = lambda: True
    preview = proxy_preview.Preview(page)
    preview.idle.stop()
    try:
        menu = {action.text(): action for action in preview.menu.actions()}
        menu['优先建立当前区段'].trigger()
        token = preview.current
        assert preview.engine.mode == 'fast' and preview.valid(token)
        assert preview.engine.requests[-1][1:3] == (p.media.path, 1250000)
        path = p.media.path
        health.apply_availability(p, {path: dict(path=path, status='missing', reason='gone')})
        invalidate_playback_plan(p, 'media_availability')
        assert not preview.valid(token)
        preview.request(1250, 'seek')
        assert not preview.current and len(preview.engine.requests) == 1
        health.apply_availability(p, {path: dict(path=path, status='available', signature=[1, 2])})
        invalidate_playback_plan(p, 'media_availability')
        preview.request(1250, 'seek')
        assert preview.valid(preview.current) and not preview.valid(token)
        assert len(preview.engine.requests) == 2
        menu['禁止使用'].trigger()
        assert not preview.current and preview.engine.mode == 'off'
    finally:
        preview.reset()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_publishing_metadata_for_the_existing_binding_does_not_resolve_slow_paths(tmp_path, monkeypatch):
    source = tmp_path/'exact.mov'
    source.write_bytes(b'fake')
    p = make(source)
    calls = []
    original = Path.resolve

    def counted(path, *args, **kwargs):
        if path == source:
            calls.append(threading.get_ident())
        return original(path, *args, **kwargs)

    identity = dict(source_path=str(source), duration_ms=3600, width=96, height=64, has_audio=True,
                    has_video=True, sample_rate=44100, fingerprint='complete')
    page = NS(project=p, project_path='owned.2byteproj', _project_probe_generation=3,
              _studio_trace=lambda *_a, **_k: None, timeline=NS(refresh_media_graph=lambda **kw: None, playhead_ms=700),
              _refresh_edit_playback_state=lambda: None, _sync_multitrack_preview_at=lambda ms: None)
    monkeypatch.setattr(Path, 'resolve', counted)
    Flow._project_media_probe_ready(page, 3, page.project_path, dict(source=str(source), identity=identity))
    assert p.media_pool[0].audio_metadata['sample_rate'] == 44100
    assert p.media.path == str(source) and not calls, 'publishing a completed worker answer resolved the volume again'


def test_second_audio_waveform_does_not_resolve_a_disconnected_neighbour(tmp_path, monkeypatch):
    from twobyteasr.timeline.audio_stream_lanes import stream_time_mapping
    dead = tmp_path/'detached.mov'
    live = tmp_path/'active.mov'
    p = NS(studio_state={'media_time_mapping': {'audio_start_ms': 15.}},
           media_pool=[NS(canonical_source=str(dead), offline=True, audio_metadata={}),
                       NS(canonical_source=str(live), offline=False, audio_metadata={
                           'streams': [{'ordinal': 0, 'index': 1, 'start_ms': 15.}, {'ordinal': 1, 'index': 2, 'start_ms': 3015.}]})])
    calls = []
    original = Path.resolve
    def record(path, *args, **kwargs):
        if path in (live, dead):
            calls.append(path.name)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'resolve', record)
    mapping = stream_time_mapping(p, str(live), 1)
    print('second stream origin, foreground lookups', mapping, calls)
    assert mapping['sample_timeline_origin_ms'] == 3015. and not calls


def test_second_audio_mapping_accepts_only_current_reader_aliases(tmp_path):
    from twobyteasr.timeline.audio_stream_lanes import stream_time_mapping
    saved, resolved = str(tmp_path/'original.mov'), str(tmp_path/'relocated.mov')
    clip = NS(canonical_source=saved, audio_metadata={'streams': [
        {'index': 1, 'ordinal': 0, 'start_ms': 0}, {'index': 2, 'ordinal': 1, 'start_ms': 250}]})
    answer = dict(status='available', identity={'source_path': resolved})
    p = NS(media_pool=[clip], studio_state={'media_time_mapping': {'sample_timeline_origin_ms': 80}},
           _media_availability={saved: answer})
    assert stream_time_mapping(p, resolved, 1)['sample_timeline_origin_ms'] == 330
    answer['status'] = 'offline'
    assert stream_time_mapping(p, resolved, 1)['sample_timeline_origin_ms'] == 80
