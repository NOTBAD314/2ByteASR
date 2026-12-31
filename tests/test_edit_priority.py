"""Cooperative waits must preserve real worker ownership, order and quality."""
from types import SimpleNamespace as NS
import threading
import time

import numpy as np
import pytest
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.system.resource_governor import ResourceGovernor, ResourceKind as K
from twobyteasr.studio.studio_cue_controller import StudioCueController
from twobyteasr.studio.video_filmstrip import FilmstripCache, FilmstripView
from twobyteasr.studio.waveform_tiles import WaveformTileWorker
from twobyteasr.studio.studio_performance import StudioPerformanceDialog

APP = QApplication.instance() or QApplication([])


class Clock:
    def __init__(self):
        self.now = 1.
        self.gaps = []
        self.on_wait = lambda: None

    def __call__(self):
        return self.now

    def wait(self, seconds):
        assert 0 < seconds <= .021
        self.gaps.append(seconds)
        self.now += seconds
        self.on_wait()


def virtual():
    clock = Clock()
    g = ResourceGovernor(clock=clock)
    g._condition.wait = clock.wait
    return g, clock


def until(done):
    stop = time.monotonic() + 5
    while not done():
        APP.processEvents()
        time.sleep(.002)
        assert time.monotonic() < stop


def checkpoint(g, kind=None, cancel=lambda: False):
    return g.wait_for_refinement(kind or K.WAVEFORM_TILE, cancelled=cancel)


@pytest.mark.parametrize("activity,expected", [
    ("set_dragging", "拖曳"), ("set_playback", "播放"), ("set_review", "复查")])
def test_held_work_progresses_then_returns_to_idle(activity, expected):
    g, clock = virtual()
    assert checkpoint(g) and not clock.gaps
    enter = getattr(g, activity)
    enter(True)
    assert expected in g.editing_snapshot()["reason"]
    for i in range(12):
        at = clock()
        assert checkpoint(g)
        elapsed = clock() - at
        assert 0 < elapsed <= .081
        if i:
            assert elapsed == pytest.approx(.020)
    enter(False)
    assert g.editing_snapshot()["reason"] == "操作刚结束"
    clock.now += g.EDIT_TAIL_S + .01
    clock.gaps.clear()
    assert checkpoint(g) and not clock.gaps
    assert not g.editing_snapshot()["reason"] and not g.editing_snapshot()["waiting"]


def test_key_storm_cannot_extend_the_current_deadline_or_cancel_a_request():
    g, clock = virtual()
    clock.on_wait = lambda: g.note_trim("end")
    g.note_trim("start")
    start = clock()
    assert checkpoint(g, K.THUMBNAIL_PREFETCH)
    assert clock() - start == pytest.approx(.080)
    assert g.editing_snapshot()["last"]["reason"] == "Q 剪辑"
    assert g.editing_snapshot()["reason"] == "W 剪辑"
    assert checkpoint(g, K.THUMBNAIL_PREFETCH)
    assert clock() - start == pytest.approx(.120)
    assert clock.gaps and max(clock.gaps) <= .020
    clock.now += .150
    clock.gaps.clear()
    assert checkpoint(g, K.THUMBNAIL_PREFETCH) and not clock.gaps


def test_stale_generation_and_bad_clock_return_without_leaking_waiters():
    g, clock = virtual()
    g.set_review(True)
    retired = threading.Event()
    clock.on_wait = retired.set
    assert not checkpoint(g, cancel=retired.is_set)
    assert not g.editing_snapshot()["waiting"] and not g.editing_snapshot()["last"]["resumed"]
    assert not checkpoint(g, cancel=lambda: True)
    g._clock = lambda: float("nan")
    assert checkpoint(g) and g.editing_snapshot()["clock_faults"]
    g._clock = lambda: (_ for _ in ()).throw(OSError("clock"))
    assert checkpoint(g)
    g.note_trim("start")
    g.set_review(False)
    g._clock = clock
    clock.on_wait = lambda: setattr(clock, "now", -1.)
    g.set_dragging(True)
    assert checkpoint(g)
    assert not g.editing_snapshot()["waiting"]


def test_existing_foreground_and_paid_admission_is_unchanged():
    g, clock = virtual()
    g.note_trim("start")
    g.set_review(True)
    for kind in (K.PROXY, K.WAVEFORM, K.ASR, K.EXPORT, K.AI, K.ADVANCED_PREVIEW):
        assert not g.should_yield(kind)
        assert checkpoint(g, kind) and not clock.gaps
    with g.lease(K.AI) as sent:
        assert sent
        g.set_playback(True)
        g.set_dragging(True)
        with g.lease(K.EXPORT, foreground=True) as exporting:
            assert exporting and g.snapshot().active == {"EXPORT": 1, "AI": 1}
            assert g.should_yield(K.PROXY)
            assert g.should_yield(K.WAVEFORM)
            assert not g.should_yield(K.ASR)
            assert not g.should_yield(K.AI, foreground=True)
            assert checkpoint(g) and g.snapshot().active["AI"] == 1
    assert not g.snapshot().active


@pytest.mark.parametrize("edge,key", [("start", "Q"), ("end", "W")])
def test_real_trim_entry_and_ime_exclusion(edge, key):
    g, clock = virtual()
    edited = []
    page = NS(_resource_governor=g, timeline=NS(), _studio_ime_composing=True,
              _trim_audio_to_playhead=lambda e: False,
              _ripple_video_to_playhead=lambda e: edited.append((e, g.editing_snapshot()["reason"])))
    control = NS(session=NS(project=object(), runtime=None), page=page, caption_trim_mode=lambda: False)
    StudioCueController.trim_to_playhead(control, edge)
    assert not edited and not g.editing_snapshot()["reason"]
    page._studio_ime_composing = False
    StudioCueController.trim_to_playhead(control, edge)
    assert edited == [(edge, key+" 剪辑")]
    assert page._ripple_start_owner is None


class Blocks:
    def __init__(self, fail_at=None):
        self.opens = []
        self.fail_at = fail_at
        self.level = NS(index_complete=True, level=0, milliseconds_per_frame=1.)
        self.data = np.tile(np.array([[-.20, .75]], dtype=np.float32), (256, 1))

    def read_window(self, left, right, pixels):
        self.opens.append(left)
        if self.fail_at == left:
            raise OSError("fixture read failure")
        return self.level, self.data

    def jobs(self, n):
        return {i: (self, i*256, (i+1)*256, 256, 256.) for i in range(n)}


@pytest.fixture
def page():
    host = QWidget()
    host._resource_governor = ResourceGovernor()
    host.timeline = QWidget(host)
    host.timeline._fx_page = host
    yield host
    host.deleteLater()
    APP.processEvents()


def test_waveform_yields_without_losing_the_failed_or_later_cells(page):
    g = page._resource_governor
    worker = WaveformTileWorker(page.timeline)
    done = []
    worker.ready.connect(lambda epoch, key, reader, result: done.append((key, result)))
    try:
        g.set_dragging(True)
        source = Blocks(fail_at=2*256)
        worker.submit(source.jobs(9), object())
        until(lambda: bool(g.editing_snapshot()["waiting"]))
        assert source.opens == [0]
        g.set_dragging(False)
        until(lambda: len(done) == 9)
        assert [k for k, _ in done] == list(range(9))
        assert done[2][1] is None
        assert all(row[2] and row[1]["buckets"] == 256 for _, row in done if row is not None)
        assert g.editing_snapshot()["last"]["resumed"]
        assert not g.editing_snapshot()["waiting"]
    finally:
        worker.close()
        worker.work.thread.join(1)
        assert not worker.work.thread.is_alive()


def test_retiring_a_waiting_generation_never_reads_another_old_tile(page):
    worker = WaveformTileWorker(page.timeline)
    g = page._resource_governor
    origin, next_epoch = object(), object()
    old, other = Blocks(), Blocks()
    rows = []
    worker.ready.connect(lambda e, k, _, r: rows.append((e, k)))
    try:
        g.set_playback(True)
        worker.submit(old.jobs(17), origin)
        until(lambda: bool(g.editing_snapshot()["waiting"]))
        worker.retire_project()
        g.set_playback(False)
        worker.submit(other.jobs(2), next_epoch)
        until(lambda: (next_epoch, 1) in rows)
        assert old.opens == [0] and other.opens == [0, 256]
        assert not any(e is origin and key != 0 for e, key in rows)
        assert not g.editing_snapshot()["waiting"]
    finally:
        worker.close()
        worker.work.thread.join(1)


def test_thumbnails_only_prefetch_waits_and_keeps_original_size(page, tmp_path):
    src = tmp_path / "still.png"
    picture = QImage(640, 360, QImage.Format_RGB32)
    picture.fill(QColor(32, 64, 128))
    assert picture.save(str(src))
    film = FilmstripCache(page.timeline, cache_root=tmp_path/"cache")
    g = page._resource_governor
    try:
        g.set_review(True)
        film.set_view([FilmstripView(str(src), (0, 1000, 2000), (3000, 4000))])
        until(lambda: g.editing_snapshot()["waiting"].get("THUMBNAIL_PREFETCH"))
        assert film.metrics["decoded"] == 3
        g.set_review(False)
        until(lambda: len(film.completed)==5 and len(film.memory)==5)
        assert film.metrics["decoded"] == 5 and not film.metrics["errors"]
        assert len({(p.width(),p.height()) for p in film.memory.values()}) == 1
    finally:
        film.close()
        film.thread.join(2)
        assert not film.thread.is_alive()


def test_performance_panel_has_real_waiting_reason_and_release(page):
    g = page._resource_governor
    dialog = StudioPerformanceDialog(page)
    rows = []
    clock = Clock()
    def observed(seconds):
        if not rows:
            dialog.refresh()
            rows.append((dialog.priority.text(), dialog._snapshot["editing_priority"]["waiting"]))
        clock.wait(seconds)
    g._clock, g._condition.wait = clock, observed
    g.note_trim("end")
    try:
        assert checkpoint(g)
        assert rows[0][1] == {"WAVEFORM_TILE": 1}
        assert all(k in rows[0][0] for k in ("波形", "W", "自动续接"))
        dialog.refresh()
        assert "续接" in dialog.priority.text()
    finally:
        dialog.close()


def test_condition_failure_fails_open_for_only_the_background_unit():
    g, clock = virtual()
    g.set_playback(True)
    g._condition.wait = lambda delay: (_ for _ in ()).throw(OSError("waiting interrupted"))
    assert checkpoint(g)
    report = g.editing_snapshot()
    assert report["clock_faults"] == 1 and not report["waiting"]
    assert g.snapshot().playback and g.should_yield(K.PROXY)
    assert g.snapshot().active == {}


def test_frozen_clock_has_a_real_wall_bound_and_cancellation_still_wins():
    g = ResourceGovernor(clock=lambda: 100.)
    g.set_review(True)
    t0 = time.monotonic()
    assert checkpoint(g)
    assert time.monotonic() - t0 < .9
    assert not checkpoint(g, cancel=lambda: True)


def test_resume_signal_during_yield_does_not_restart_the_same_unit():
    g, clock = virtual()
    g.set_playback(True)
    clock.on_wait = lambda: g.set_playback(False)
    assert checkpoint(g)
    assert g.editing_snapshot()["yields"]["WAVEFORM_TILE"] == 1
    assert g.editing_snapshot()["last"]["reason"] == "播放"
    clock.now += .15
    clock.gaps.clear()
    assert checkpoint(g) and not clock.gaps
