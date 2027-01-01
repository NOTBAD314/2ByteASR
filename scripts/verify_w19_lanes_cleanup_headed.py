"""On an isolated Windows desktop, measure a real loop helper and linked waveform repaints."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace


def distribution(samples):
    values = sorted(samples)
    return dict(n=len(values), p50_ms=values[math.ceil(.50 * len(values))-1],
                p95_ms=values[math.ceil(.95 * len(values))-1], max_ms=max(values), samples_ms=samples)


def until(predicate, timeout=10):
    from PySide6.QtTest import QTest
    end = time.monotonic() + timeout
    while not predicate() and time.monotonic() < end:
        QTest.qWait(10)
    assert predicate(), "condition timed out"


def bunny(output):
    import ctypes
    import psutil
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app.bunny_loop_player import BunnyAway, enabled
    from twobyteasr.design.bunny_mascot import BunnyMascot

    assert enabled()
    window = QWidget()
    window.setGeometry(160, 140, 440, 360)
    window.show()
    carrier = QWidget(window, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    carrier.setAttribute(Qt.WA_TranslucentBackground)
    carrier.setGeometry(window.geometry())
    mascot = BunnyMascot(carrier, height=150)
    mascot.reduced_motion = False
    mascot.move(120, 90)
    carrier.show()
    mascot.show()
    away = mascot.away = BunnyAway(SimpleNamespace(carrier=carrier, floating=True))
    results, times = [], []
    try:
        until(lambda: mascot._layers() is not None)
        QTest.qWait(300)
        for iteration in range(6):
            away.prepare(mascot)
            until(lambda: away.ready_for(mascot), 20)
            helper = away.helper
            proc = helper.process
            descendants = psutil.Process(proc.pid).children(recursive=True)
            if iteration == 0:
                assert carrier.grab().save(str(output / 'bunny.png'))
            mascot.hold_still(True, 'loading')
            assert mascot.drawn_away
            QTest.qWait(60)
            if iteration == 0:
                user = ctypes.WinDLL("user32")
                user.FindWindowW.restype = ctypes.c_void_p
                hwnd = user.FindWindowW('2ByteASRBunnyLoop', None)
                assert hwnd and user.IsWindowVisible(ctypes.c_void_p(hwnd))
            mascot.hold_still(False, 'loading')
            start = time.perf_counter()
            away.close()
            times.append(round((time.perf_counter() - start)*1000, 3))
            until(lambda: proc.poll() is not None and not Path(helper.folder).exists())
            until(lambda: not any(p.is_running() for p in descendants))
            if iteration == 0:
                assert not user.IsWindow(ctypes.c_void_p(hwnd))
                assert not mascot.drawn_away
                assert carrier.grab().save(str(output / 'bunny-after.png'))
            results.append(dict(pid=proc.pid, code=proc.poll(), children=[p.pid for p in descendants],
                                remaining=sum(p.is_running() for p in descendants), folder_present=Path(helper.folder).exists()))
    finally:
        away.close()
        carrier.close()
        window.close()
    return dict(close=distribution(times), helpers=results)


def timeline(output):
    import numpy as np
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QRegion
    from PySide6.QtTest import QTest
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.playback.waveform_cache import WaveformLevel

    # 21 minutes, 315 distinct linked source intervals. Use the native widget and
    # its tile worker with deterministic 10 ms PCM extrema in lieu of decoding.
    movie = output / 'synthetic.mp4'
    count = 315
    duration = count * 4000
    raw = fixture(movie, 630, count)
    raw['media']['duration_ms'] = raw['media_pool'][0]['duration_ms'] = count * 5000
    raw['edit_sequence']['source_duration_ms'] = count * 5000
    raw['studio_state']['video_thumbnails_visible'] = False
    for clips in (raw['video_tracks'][0]['clips'], raw['audio_tracks'][0]['clips'], raw['edit_sequence']['segments']):
        for index, clip in enumerate(clips):
            clip.update(source_in_ms=index * 5000, source_out_ms=index * 5000 + 4000)
    project = SubtitleProject.from_dict(raw)

    class Peaks:
        metadata = SimpleNamespace(source_path=str(movie), audio_stream=0, incomplete=False,
                                   sample_timeline_origin_ms=0., duration_ms=count*5000)
        reads = 0

        def read_window(self, start, end, pixels):
            self.reads += 1
            edges = np.arange(int(start // 10), math.ceil(end / 10))
            data = (.02 + .6 * np.sin(edges * .015)**4).astype('float32')
            return WaveformLevel(0, len(edges), 10., 'fixture'), np.column_stack((-data, data))

    t = WaveformTimeline()
    cache = Peaks()
    t.resize(1460, 520)
    t.set_project(project)
    t.thumbnail_requests_enabled = False
    t.set_waveform_visible(True)
    t.set_cache(cache)
    t.set_visible_window(0, duration)
    t.set_waveform_state("READY")
    original = t._paint_linked_audio_tracks
    observed = []

    def timed(*args):
        then = time.perf_counter()
        original(*args)
        observed.append(round((time.perf_counter() - then) * 1000, 3))

    t._paint_linked_audio_tracks = timed
    try:
        t.show()
        until(lambda: cache.reads >= count, 12)
        QTest.qWait(800)
        assert t.visible_duration_ms == duration
        assert t.screen().grabWindow(t.winId()).save(str(output / 'timeline.png'))
        t0 = len(observed)
        samples = []
        original_tiles = t._waveform_envelope_tiles
        visits = []

        def record_tiles(*args):
            visits.append(1)
            return original_tiles(*args)

        t._waveform_envelope_tiles = record_tiles
        row = t._audio_track_rects()['A1'].toAlignedRect()
        reads = cache.reads
        amount, jobs = [], []
        for index in range(24):
            x = t.TRACK_HEADER_WIDTH + 16 + index * (t._content_right()-t.TRACK_HEADER_WIDTH-64)//24
            dirty = QRegion(QRect(x, row.top()+1, 12, row.height()-2))
            visits.clear()
            t._wave_patch_region = dirty
            t._wave_patch_all = False
            start = time.perf_counter()
            with t._timeline_paint_pass():
                assert t._patch_waveform_rows(t._static_timeline_cache, t._timeline_palette(), t.devicePixelRatioF())
                jobs.append(len(t._waveform_tile_jobs))
            samples.append(round((time.perf_counter() - start)*1000, 3))
            amount.append(len(visits))
        assert len(observed) > t0
        stats = dict(clips=count, duration_ms=duration, window_ms=t.visible_duration_ms,
                     initial_paints=distribution(observed[:t0]), partial_paints=distribution(observed[t0:]),
                     partial_wall=distribution(samples), partial_clip_visits=amount, partial_queued=sum(jobs),
                     additional_reads=cache.reads-reads, cached=len(t._waveform_tile_cache))
        stats['visible_zoom_ms'] = {}
        for name, start in [('head', 0), ('middle', duration//2), ('end', duration-16000)]:
            then = time.monotonic()
            t.set_visible_window(start, 16000)
            t.update()
            until(lambda: t._static_timeline_cache[3][:2] == (start, 16000) and
                  bool(t._display_wave_rects) and all(k in t._waveform_tile_cache for k in t._display_wave_rects))
            # A worker signal is earlier than the presentation and its crossfade.
            def visible():
                picture = t.screen().grabWindow(t.winId()).toImage()
                ratio = picture.devicePixelRatioF()
                lane = t._audio_track_rects()['A1']
                left = round((t.TRACK_HEADER_WIDTH + 8) * ratio)
                right = round((t._content_right() - 8) * ratio)
                y1 = round((lane.top() + 6) * ratio)
                y2 = round((lane.center().y() - 5) * ratio)
                ink = [abs(picture.pixelColor(x, y1).lightness() - picture.pixelColor(x, y2).lightness())
                       for x in range(left, right, 13)]
                return sum(v > 20 for v in ink) > .90 * len(ink)

            until(lambda: not t._wave_reveals and not t._pending_refinement_scopes and visible())
            stats['visible_zoom_ms'][name] = round((time.monotonic() - then) * 1000, 3)
            QTest.qWait(150)
            assert visible()
            assert t.screen().grabWindow(t.winId()).save(str(output / f'{name}.png'))
        return stats
    finally:
        worker = getattr(t, '_waveform_tile_worker', None)
        if worker is not None:
            worker.close()
            worker.work.thread.join(timeout=3)
            assert not worker.work.thread.is_alive()
        t.close()
        t.deleteLater()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    sys.path.insert(0, str(source))
    if not args.child:
        from scripts.isolated_windows_desktop import run_on_desktop
        env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(output / 'profile'),
                   QT_QPA_PLATFORM='windows', PYTHONDONTWRITEBYTECODE='1')
        return run_on_desktop([sys.executable, '-X', 'utf8', '-u', Path(__file__).resolve(),
                               '--source', source, '--output', output, '--child'],
                              cwd=source, env=env, output=output, timeout=150)
    assert os.environ['TWOBYTEASR_TEST_ROOT'] == str(output / 'profile')
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == 'windows'
    result = {'source': str(source), 'bunny': bunny(output)}
    print(result, flush=True)
    result['timeline'] = timeline(output)
    data = json.dumps(result, indent=2)
    print(data, flush=True)
    (output / 'result.json').write_text(data, 'utf8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
