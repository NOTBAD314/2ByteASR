"""Real worker cancellation and project-edit preservation for offline media."""
import copy
import multiprocessing
import os
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.media.media_availability import (apply_availability, export_sources, probe_sources,
                                           require_available, shutdown_probe_worker)
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset
from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject


def test_real_probe_recovers_stale_flags_and_distinguishes_corrupt_media(tmp_path):
    valid = tmp_path/'readable.bin'
    valid.write_bytes(b'not a media stream')
    missing = str(tmp_path/'missing.mp4')
    result = probe_sources([str(valid), missing])
    assert result[str(valid)]['status'] == 'available'
    assert result[missing]['status'] == 'missing'
    decoded = probe_sources([str(valid)], decode=True, timeout=6)
    assert decoded[str(valid)]['status'] == 'decode_failed'


def test_timeout_and_cancel_reap_the_owned_probe_process(tmp_path, monkeypatch):
    source = tmp_path/'readable'
    source.write_bytes(b'a')
    # The worker's own start no longer counts against the file (see the next
    # tests), so a reader that sleeps stands in for a hung path.
    shutdown_probe_worker()
    monkeypatch.setenv('TWOBYTEASR_TEST_MEDIA_DELAY', '3')
    baseline = {p.pid for p in multiprocessing.active_children()}
    result = probe_sources([str(source)], timeout=.05)
    assert result[str(source)]['status'] == 'slow'
    assert result[str(source)]['reason'].startswith('素材读取较慢')
    assert result[str(source)]['probe_elapsed_ms'] < 3000 + 20000
    assert {p.pid for p in multiprocessing.active_children()} == baseline
    monkeypatch.delenv('TWOBYTEASR_TEST_MEDIA_DELAY')
    deadline = time.monotonic() + .03
    with pytest.raises(InterruptedError):
        probe_sources([str(source)], cancel_check=lambda: time.monotonic() > deadline)
    assert {p.pid for p in multiprocessing.active_children()} == baseline


def test_missing_probe_binary_does_not_mark_readable_footage_offline(tmp_path, monkeypatch):
    from twobyteasr.media import media_availability as availability
    from twobyteasr.studio import studio_helpers

    source = tmp_path / 'clip.mkv'
    source.write_bytes(b'fixture')
    requested = iter([(str(source), True, {}), None])
    result = []

    class Connection:
        def recv(self):
            return next(requested)

        def send(self, value):
            result.append(value)

        def close(self):
            pass

    def missing_probe(_):
        raise FileNotFoundError('ffprobe unavailable')

    monkeypatch.setattr(studio_helpers, 'probe_media_identity', missing_probe)
    availability._probe_worker(Connection())
    ready, record = result
    assert ready == availability._READY
    assert record['status'] == 'probe_unavailable'
    assert record['verified_available']
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=2000, width=1920, height=1080))
    project.validate()
    availability.apply_availability(project, {str(source): record})
    assert not project.media_pool[0].offline and availability.media_available(project, str(source))


def test_periodic_checks_reuse_one_worker_until_it_is_discarded(tmp_path):
    source = tmp_path/'readable'
    source.write_bytes(b'a')
    shutdown_probe_worker()
    baseline = {p.pid for p in multiprocessing.active_children()}
    assert probe_sources([str(source)])[str(source)]['status'] == 'available'
    first = {p.pid for p in multiprocessing.active_children()} - baseline
    assert len(first) == 1
    for _ in range(3):
        assert probe_sources([str(source)])[str(source)]['status'] == 'available'
    assert {p.pid for p in multiprocessing.active_children()} - baseline == first
    (tmp_path/'readable').unlink()
    assert probe_sources([str(source)])[str(source)]['status'] == 'missing'
    # A timed-out worker is never reused: a late reply cannot reach a caller.
    assert probe_sources([str(source)], timeout=0)[str(source)]['status'] in {'timeout', 'missing'}
    shutdown_probe_worker()
    assert {p.pid for p in multiprocessing.active_children()} == baseline


class _FakeWorker:
    """A checker whose replies and start-up are scripted; no process."""

    def __init__(self, replies, *, ready=False):
        self.replies, self.ready, self.sent, self.closed = list(replies), ready, [], False
        self.connection = self

    def send(self, request):
        self.sent.append(request)

    def poll(self, timeout):
        if self.replies and callable(self.replies[0]):
            self.replies.pop(0)()
            return False
        return bool(self.replies)

    def recv(self):
        reply = self.replies.pop(0)
        return dict(reply, path=self.sent[-1][0]) if isinstance(reply, dict) else reply

    def alive(self):
        return not self.closed

    def close(self, graceful=False):
        self.closed = True


def _use_fake_worker(monkeypatch, worker):
    import twobyteasr.media.media_availability as availability
    shutdown_probe_worker()
    monkeypatch.setattr(availability, '_shared_worker', worker)
    monkeypatch.setattr(availability, '_recent', {})
    return availability


def test_a_slow_start_of_the_checker_is_not_a_slow_file(monkeypatch):
    # 2026-12-08: the checker took 8 s to start against a 6 s limit and the export failed.
    clock = [0.]
    worker = _FakeWorker([lambda: clock.__setitem__(0, clock[0] + 8), 'ready', dict(status='available', reason='', signature=[1, 2])])
    availability = _use_fake_worker(monkeypatch, worker)
    monkeypatch.setattr(availability.time, 'monotonic', lambda: clock[0])
    result = availability.probe_sources(['clip.mp4'], timeout=6)
    assert result['clip.mp4']['status'] == 'available' and worker.ready


def test_a_file_that_stays_silent_after_the_start_is_still_reported_slow(monkeypatch):
    clock = [0.]
    worker = _FakeWorker(['ready'] + [lambda: clock.__setitem__(0, clock[0] + 2)] * 5)
    availability = _use_fake_worker(monkeypatch, worker)
    monkeypatch.setattr(availability.time, 'monotonic', lambda: clock[0])
    result = availability.probe_sources(['clip.mp4'], timeout=6)['clip.mp4']
    assert result['status'] == 'slow' and result['reason'].startswith('素材读取较慢') and worker.closed


def test_a_checker_that_never_starts_is_reported_within_its_own_limit(monkeypatch):
    clock = [0.]
    worker = _FakeWorker([lambda: clock.__setitem__(0, clock[0] + 7)] * 5)
    availability = _use_fake_worker(monkeypatch, worker)
    monkeypatch.setattr(availability.time, 'monotonic', lambda: clock[0])
    result = availability.probe_sources(['clip.mp4'], timeout=6)['clip.mp4']
    assert result['status'] == 'slow' and '启动较慢' in result['reason'] and worker.closed


def test_a_checker_still_exiting_after_its_kill_does_not_replace_the_result(monkeypatch):
    # 2026-12-08: the failure page showed "Cannot close a process while it is still running".
    import twobyteasr.media.media_availability as availability

    class Process:
        pid = 0
        def is_alive(self): return False
        def join(self, timeout=None): pass
        def close(self): raise ValueError('Cannot close a process while it is still running')

    class Pipe:
        def close(self): pass

    worker = object.__new__(availability._ProbeProcess)
    worker.connection, worker.process, worker.ready = Pipe(), Process(), True
    worker.close()
    assert worker.process is None


def test_export_reuses_a_fresh_check_and_spares_the_probe_of_an_unchanged_file(monkeypatch):
    clock = [100.]
    identity = dict(has_video=True, duration_ms=3000)
    worker = _FakeWorker([dict(status='available', reason='', signature=[1, 2], identity=identity, ffprobe_count=1)], ready=True)
    availability = _use_fake_worker(monkeypatch, worker)
    monkeypatch.setattr(availability.time, 'monotonic', lambda: clock[0])
    first = availability.probe_sources(['clip.mp4'], decode=True)
    assert availability.recent_results(['clip.mp4', 'other.mp4'], decode=True) == first
    # Within the renewal time nothing is asked at all.
    clock[0] += 5
    again = availability.probe_sources(['clip.mp4'], decode=True, previous=availability.recent_results(['clip.mp4']))
    assert again == first and len(worker.sent) == 1
    # Later the file is looked at again, and the worker is told what is already known about it.
    clock[0] += 60
    worker.replies.append(dict(status='available', reason='', signature=[1, 2], identity=identity, ffprobe_count=0))
    availability.probe_sources(['clip.mp4'], decode=True, previous=availability.recent_results(['clip.mp4']))
    assert worker.sent[1][2]['identity'] == identity and worker.sent[1][2]['signature'] == [1, 2]
    # A failed check is not hidden by the older good answer.
    clock[0] += 60
    worker.replies.append(dict(status='missing', reason='文件不存在'))
    availability.probe_sources(['clip.mp4'], decode=True, previous=availability.recent_results(['clip.mp4']))
    assert availability.recent_results(['clip.mp4']) == {}
    # A check that only found the file does not stand in for reading its media.
    clock[0] += 60
    worker.replies.append(dict(status='available', reason='', signature=[1, 2]))
    availability.probe_sources(['clip.mp4'])
    assert availability.recent_results(['clip.mp4']) and availability.recent_results(['clip.mp4'], decode=True) == {}


def test_idle_worker_exit_is_not_reported_as_offline_media(tmp_path, monkeypatch):
    import twobyteasr.media.media_availability as availability
    source = tmp_path/'readable'
    source.write_bytes(b'a')
    shutdown_probe_worker()
    monkeypatch.setattr(availability, '_WORKER_IDLE_SECONDS', .05)
    assert probe_sources([str(source)])[str(source)]['status'] == 'available'
    time.sleep(.6)  # the reusable worker has exited on its idle limit
    assert probe_sources([str(source)])[str(source)]['status'] == 'available'
    shutdown_probe_worker()


def test_relink_undo_keeps_trims_tracks_cues_and_rebinds_primary_paths(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'old.mp4'
    p = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=5000, width=1920, height=1080),
                        cues=[StudioCue('cue', 1000, 2000, '编辑后的字幕')])
    p.validate()
    seq = sequence_of(p)
    seq.segments[0].source_in_ms = 1000
    seq.segments[0].source_out_ms = 4000
    before_tracks = copy.deepcopy((p.video_tracks, p.audio_tracks, p.cues))
    asset_id = p.media_pool[0].asset_id
    apply_availability(p, {str(source):dict(path=str(source), status='missing', reason='文件不存在')})
    stack = QUndoStack()
    replacement = str(tmp_path/'new.mp4')
    stack.push(media_graph_command(p, '重新链接', lambda w: relink_media_asset(w, asset_id, replacement)))
    assert p.media.path == replacement and seq.source_path == replacement
    assert seq.segments[0].source_path == replacement
    assert (seq.segments[0].source_in_ms, seq.segments[0].source_out_ms) == (1000, 4000)
    assert (p.video_tracks, p.audio_tracks, p.cues) == before_tracks
    assert not p.media_pool[0].offline
    # Late results for the old path cannot mark the replacement offline.
    apply_availability(p, {str(source):dict(path=str(source), status='missing', reason='文件不存在')})
    assert not p.media_pool[0].offline
    stack.undo()
    assert p.media.path == str(source) and seq.segments[0].source_path == str(source)
    assert p.media_pool[0].offline
    stack.redo()
    assert p.media.path == replacement


def test_export_rejects_missing_asset_in_range_with_relink_message():
    graph = dict(media_pool=[dict(asset_id='a', canonical_source='missing.mp4')],
                 video_tracks=[dict(clips=[dict(asset_id='a', timeline_in_ms=500, timeline_out_ms=1500)])])
    assert export_sources(graph, 0, 500) == []
    assert export_sources(graph, 500, 1000) == ['missing.mp4']
    with pytest.raises(ValueError, match='重新链接'):
        require_available({'missing.mp4':dict(path='missing.mp4', status='missing', reason='文件不存在')})


def test_gap_clock_advances_after_seek_and_rejects_late_decoder():
    from twobyteasr.playback.playback_clock import PlaybackClock
    clock = PlaybackClock()
    old = clock.begin_seek(5000).playback_generation
    snapshot = clock.begin_unattached_position(6000, paused=False)
    assert not snapshot.exact_seek_pending and not snapshot.seeking
    assert clock.presentation_position_ms(elapsed_ms=500) >= 6500
    _, accepted, _ = clock.observe(5000, source_generation=old, actor_sequence=100,
                                  observed_monotonic_ts=time.monotonic(), playback_rate=1,
                                  paused=True, seeking=False)
    assert not accepted


def test_relink_updates_probe_metadata_but_keeps_clip_edits_and_undo(tmp_path):
    app=QApplication.instance() or QApplication([])
    p=SubtitleProject(media=StudioMedia(str(tmp_path/'old.mp4'),duration_ms=5000,width=1920,height=1080));p.validate()
    clip=p.video_tracks[0].clips[0];clip.source_in_ms=100;clip.source_out_ms=4100;clip.playback_rate=2
    clip.transform.rotation=17
    clip.timeline_out_ms=2000
    from twobyteasr.projects.studio_project import sync_linked_av_contract
    sync_linked_av_contract(p)
    before=copy.deepcopy((p.media_pool,p.video_tracks,p.audio_tracks));asset=p.media_pool[0]
    stack=QUndoStack();stack.push(media_graph_command(p,'relink',lambda w:relink_media_asset(w,asset.asset_id,str(tmp_path/'new.mp4'),
        identity=dict(duration_ms=5500,width=1280,height=720,has_video=True,has_audio=True,video_codec='h264',audio_codec='aac'))))
    assert p.media.width==1280 and p.media.height==720 and p.media_pool[0].duration_ms==5500
    assert p.video_tracks==before[1] and p.audio_tracks==before[2]
    stack.undo();assert (p.media_pool,p.video_tracks,p.audio_tracks)==before


def test_primary_lane_marks_only_offline_segments_and_skips_their_thumbnails():
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    from twobyteasr.studio.studio_video_track import paint_video_track
    from twobyteasr.design.timeline_theme import timeline_palette
    app=QApplication.instance() or QApplication([])
    image=QImage(1000,80,QImage.Format_ARGB32_Premultiplied);image.fill(0)
    labels=[];painted_sources=[]
    class Painter(QPainter):
        def drawText(self,*args):
            labels.append(str(args[-1]))
            return super().drawText(*args)
    class Filmstrip:
        def paint(self,painter,rect,path,*args):painted_sources.append(path)
    sequence=EditSequence(source_path='missing.mp4',source_duration_ms=2000,segments=[
        VideoSegment('missing','missing.mp4',0,1000,0,1000),
        VideoSegment('healthy','healthy.mp4',0,1000,1000,2000)])
    painter=Painter(image)
    try:
        paint_video_track(painter,sequence,timeline_palette(),QRectF(0,0,1000,70),230,1000,
            lambda ms:230+ms*.38,'',Filmstrip(),False,offline_sources={'missing.mp4'})
    finally:painter.end()
    assert '媒体脱机 · missing.mp4' in labels
    assert 'healthy.mp4' in labels and '媒体脱机 · healthy.mp4' not in labels
    assert painted_sources==['healthy.mp4']
