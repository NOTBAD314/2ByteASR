"""Real-window check of 2026-12-18: the timeline waveform sits where its sound plays and exports.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=waveform-sound-alignment`` (isolated data, from
``scripts/verify_waveform_sound_alignment_headed.py``). Nothing moves the real pointer.

For each span in ``waveform-plan.json`` (next to the project):

* drawn: the timeline shows the span and the waveform is read from the lane's pixels;
* heard: playback from the span's start is recorded where the audio process hands PCM to the
  sound card (the endpoint's acceptance recorder); sample n plays at start + n / rate, the time
  the playhead shows then;
* exported: the export's audio mixer renders the same span of the project to a WAV.

Click spans: each drawn spike is matched with the nearest heard and exported click.
Every span: the lag that best lines up the drawn outline with the heard and the exported sound.
Both within one frame at 60 fps (16.7 ms). A span with ``old_origin_ms`` first rewrites the cache
on disk the way versions before 2026-12-18 wrote it and checks it is repaired when it loads.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

FRAME_MS = 1000 / 60


def start(window, output: Path):
    import numpy as np
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    plan = json.loads((project_path.parent / 'waveform-plan.json').read_text('utf-8'))
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable, plan=plan)
    page = None
    telemetry_format = {}

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def seek(ms):
        page._seek(ms / 1000)
        wait(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        wait(600)

    # ---- drawn: the lane's pixels ------------------------------------------------------------
    def asset_for(span):
        source = Path(span['source']).resolve()
        return next(a for a in page.project.media_pool if Path(a.canonical_source).resolve() == source)

    def cache_for(span):
        return page.timeline.waveform_cache_for_source(asset_for(span).canonical_source, int(span.get('stream', 0)))

    def complete(span):
        """The full-resolution waveform, not the coarse first picture (0.5 s a bucket) shown while it is made."""
        from ..playback.waveform_cache import SAMPLE_RATE
        cache = cache_for(span)
        return (cache is not None and not bool(getattr(cache.metadata, 'incomplete', False))
                and cache.metadata.sample_rate == SAMPLE_RATE)

    def drawn(span, name):
        timeline = page.timeline
        seek(int(span['from_ms']) + int(span['span_ms']) + 400)      # the playhead line out of the picture
        timeline.set_visible_window(int(span['from_ms']), int(span['span_ms']))
        wait(60000, until=lambda: complete(span))
        previous = picture = rgb = None
        for _ in range(12):                       # tiles arrive asynchronously: wait for two equal pictures
            timeline.update()
            wait(500)
            picture = timeline.grab()
            image = picture.toImage().convertToFormat(QImage.Format.Format_RGB888)
            rows = np.frombuffer(bytes(image.constBits()), np.uint8).reshape(image.height(), image.bytesPerLine())
            rgb = rows[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)
            if previous is not None and previous.shape == rgb.shape and np.array_equal(previous, rgb):
                break
            previous = rgb
        picture.save(str(output / f'{name}-timeline.png'))
        result['shots'].append(f'{name}-timeline.png')
        ratio = picture.devicePixelRatio() or 1.
        rect = timeline._audio_track_rects()[span['track']]
        # A sound of its own has its name across the top 14 px of the card; one that follows its picture has none.
        top, bottom = int((rect.top() + (15 if span.get('named') else 1)) * ratio), int((rect.bottom() - 1) * ratio)
        left, right = int(timeline.TRACK_HEADER_WIDTH * ratio) + 1, int(timeline._content_right() * ratio) - 1
        area = rgb[top:bottom, left:right]
        # The card colour, from the band's top and bottom rows (a loud passage fills most of the middle).
        edges = np.concatenate([area[:2], area[-2:]]).reshape(-1, 3)
        colours, counts = np.unique(edges, axis=0, return_counts=True)
        ink = np.abs(area - colours[counts.argmax()]).max(axis=2) > 40
        extent = ink.sum(axis=0).astype(float)
        extent = np.clip(extent - np.median(extent), 0, None)
        content = max(1, timeline._content_right() - timeline.TRACK_HEADER_WIDTH)
        times = (timeline.visible_start_ms + ((np.arange(left, right) + .5) / ratio - timeline.TRACK_HEADER_WIDTH)
                 * timeline.visible_duration_ms / content)
        # Only columns on the lane's own clips: the empty lane beside a card is not waveform.
        margin = 4 * timeline.visible_duration_ms / content
        track = next(t for t in page.project.audio_tracks if t.id == span['track'])
        covered = np.zeros(len(times), bool)
        for clip in track.clips:
            covered |= (times >= clip.timeline_in_ms + margin) & (times <= clip.timeline_out_ms - margin)
        extent = np.where(covered, extent, 0.)
        return times, extent, dict(lane=[rect.left(), rect.top(), rect.width(), rect.height()], ratio=ratio,
                                   window=[timeline.visible_start_ms, timeline.visible_duration_ms], content_px=content)

    def spikes(times, extent):
        peak = float(extent.max()) if len(extent) else 0.
        if peak < 3:
            return []
        high = np.flatnonzero(extent >= peak * .5)
        found, run = [], [high[0]]
        for index in high[1:]:
            if index - run[-1] > 2:
                found.append(run)
                run = []
            run.append(index)
        found.append(run)
        apexes = []
        for run in found:
            values = extent[run]
            top = np.asarray(run)[values >= values.max() * .9]
            apexes.append(round(float(times[top].mean()), 2))
        return apexes

    # ---- heard and exported: sound ------------------------------------------------------------
    def clicks(mono, rate, origin_ms):
        """Centre (energy centroid) of each burst, in project ms."""
        magnitude = np.abs(mono)
        if not len(magnitude) or magnitude.max() <= 1e-4:
            return []
        loud = np.flatnonzero(magnitude >= magnitude.max() * .25)
        found, begin, last = [], None, None
        gap = int(rate * .05)
        for index in loud:
            if begin is None:
                begin = index
            elif index - last > gap:
                found.append((begin, last))
                begin = index
            last = index
        found.append((begin, last))
        centres = []
        for begin, end in found:
            lead = max(0, begin - 16)
            part = magnitude[lead:end + 16] ** 2
            centroid = (np.arange(len(part)) * part).sum() / part.sum() + lead
            centres.append(round(origin_ms + centroid * 1000 / rate, 2))
        return centres

    def scaled(values):
        values = np.asarray(values, float)
        return values / values.max() if values.max() > 0 else values

    def sound_profile(mono, rate, origin_ms, grid):
        """Per 1 ms grid point: the dB-scaled peak of the 16 ms around it (the waveform's own shape)."""
        step = max(1, int(rate / 1000))
        frames = len(mono) // step
        if not frames:
            return np.zeros(len(grid))
        peaks = np.abs(mono[:frames * step]).reshape(frames, step).max(axis=1)
        local = np.array([peaks[max(0, i - 8):i + 8].max() for i in range(frames)])
        heights = np.clip(1 + 20 * np.log10(np.maximum(local, 1e-6)) / 60, 0, 1)
        return np.interp(grid, origin_ms + np.arange(frames), heights, left=0, right=0)

    def best_lag(first, second, limit=400):
        """ms to add to ``second``'s times to line it up with ``first`` (parabolic sub-ms), and the match."""
        a = first - first.mean()
        b = second - second.mean()
        lags = np.arange(-limit, limit + 1)
        scores = np.array([np.dot(a[max(0, k):len(a) + min(0, k)], b[max(0, -k):len(b) - max(0, k)]) for k in lags])
        best = int(scores.argmax())
        shift = float(lags[best])
        if 0 < best < len(scores) - 1:
            left, middle, right = scores[best - 1], scores[best], scores[best + 1]
            denominator = left - 2 * middle + right
            if denominator:
                shift += .5 * (left - right) / denominator
        norm = float(np.linalg.norm(a) * np.linalg.norm(b)) or 1.
        return round(shift, 2), round(float(scores[best]) / norm, 3)

    def as_mono(data, fmt):
        kind = fmt.get('ffmpeg_format') or 's16le'
        dtype, scale = {'s16le': ('<i2', 32768.), 's32le': ('<i4', 2. ** 31), 'f32le': ('<f4', 1.), 'u8': ('u1', 128.)}[kind]
        size = np.dtype(dtype).itemsize
        values = np.frombuffer(data[:len(data) - len(data) % size], dtype).astype(np.float64)
        if kind == 'u8':
            values -= 128.
        channels = max(1, int(fmt.get('channels') or 2))
        values = values[:len(values) - len(values) % channels].reshape(-1, channels).mean(axis=1)
        return values / scale

    def remember_format():
        snapshot = page.audio_engine.telemetry_snapshot()
        if snapshot.get('output_format'):
            telemetry_format.update(snapshot['output_format'])
        return snapshot

    def heard(span, name):
        from .audio_pcm_audit import read_capture
        begin = int(span['from_ms'])
        page.video.set_paused(True)
        seek(begin)
        page.audio_engine.capture_pcm(name, True)
        wait(8000, until=lambda: (output / f'{name}.started').is_file())
        clock = []
        page._toggle_playback()
        wait(8000, until=lambda: not page.video._paused)
        end = time.monotonic() + span['span_ms'] / 1000 + .8
        states = {}
        while time.monotonic() < end:
            snapshot = remember_format()
            states[str(snapshot.get('state'))] = states.get(str(snapshot.get('state')), 0) + 1
            stamp = snapshot.get('clock_perf_counter_ts')
            if snapshot.get('processed_us') is not None and stamp:
                # The sink's own count of samples it has played, carried to this moment (one clock:
                # perf_counter is machine-wide on Windows); the playhead the user sees at the same moment.
                age = (time.perf_counter() - float(stamp)) * 1000
                processed = float(snapshot['processed_us']) / 1000
                if 0 <= age < 120 and processed > 300:
                    clock.append(float(page.timeline.playhead_ms) - (begin + processed + age))
            wait(25)
        page.video.set_paused(True)
        wait(300)
        remember_format()
        page.audio_engine.capture_pcm(name, False)
        wait(10000, until=lambda: (output / f'{name}.json').is_file())
        chunks = read_capture(output, name)
        generations = []
        for _wall, generation, _data in chunks:
            if generation not in generations:
                generations.append(generation)
        first = generations[0] if generations else None
        data = b''.join(d for _w, g, d in chunks if g == first)
        fmt = dict(telemetry_format)
        rate = int(fmt.get('sample_rate') or 48000)
        mono = as_mono(data, fmt)
        detail = dict(generations=generations, seconds=round(len(mono) / rate, 3), format=fmt,
                      clock_offset_ms=round(float(np.median(clock)), 2) if clock else None, clock_samples=len(clock),
                      clock_spread_ms=[round(float(v), 2) for v in np.percentile(clock, [10, 90])] if clock else None,
                      states=states)
        return mono, rate, begin, detail

    def exported(span, name):
        from ..exports.audio_export import capture_audio_mix, compile_audio_mix
        begin, length = int(span['from_ms']), int(span['span_ms'])
        ffmpeg = str(Path(plan['ffmpeg']))
        duration = max(int(c.timeline_out_ms) for t in page.project.audio_tracks for c in t.clips)
        job = SimpleNamespace(start_seconds=begin / 1000, duration_seconds=length / 1000,
                              video_graph={'duration_ms': duration})
        inputs, filters, label = compile_audio_mix(ffmpeg, job, capture_audio_mix(page.project), input_offset=0,
                                                   audio_verified=True)
        target = output / f'{name}-export.wav'
        subprocess.run([ffmpeg, '-v', 'error', '-y', *inputs, '-filter_complex', ';'.join(filters), '-map', label,
                        '-ac', '1', '-c:a', 'pcm_s16le', str(target)], check=True, timeout=120,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        import wave
        with wave.open(str(target), 'rb') as stream:
            rate = stream.getframerate()
            mono = np.frombuffer(stream.readframes(stream.getnframes()), '<i2').astype(np.float64) / 32768
        return mono, rate, begin

    def nearest(values, target):
        return min(values, key=lambda value: abs(value - target)) if values else None

    def measure(span):
        name = span['name']
        times, extent, geometry = drawn(span, name)
        grid = np.arange(int(span['from_ms']), int(span['from_ms']) + int(span['span_ms']))
        outline = scaled(np.interp(grid, times, extent, left=0, right=0))
        heard_mono, heard_rate, heard_origin, heard_detail = heard(span, name)
        export_mono, export_rate, export_origin = exported(span, name)
        row = dict(drawn=geometry, heard=heard_detail)
        heard_lag, heard_score = best_lag(sound_profile(heard_mono, heard_rate, heard_origin, grid), outline)
        export_lag, export_score = best_lag(sound_profile(export_mono, export_rate, export_origin, grid), outline)
        # Positive: the drawn outline is later than the sound.
        row.update(outline_vs_heard_ms=-heard_lag, outline_vs_heard_score=heard_score,
                   outline_vs_export_ms=-export_lag, outline_vs_export_score=export_score)
        if span.get('clicks'):
            apexes = spikes(times, extent)
            last = int(span['from_ms']) + int(span['span_ms'])       # playback ran a little past the span
            heard_clicks = [c for c in clicks(heard_mono, heard_rate, heard_origin) if c <= last]
            export_clicks = [c for c in clicks(export_mono, export_rate, export_origin) if c <= last]
            pairs = []
            for apex in apexes:
                hit, out = nearest(heard_clicks, apex), nearest(export_clicks, apex)
                pairs.append(dict(drawn=apex, heard=hit, exported=out, made_at=nearest(span['clicks'], apex),
                                  drawn_minus_heard=None if hit is None else round(apex - hit, 2),
                                  drawn_minus_exported=None if out is None else round(apex - out, 2)))
            inside = [c for c in span['clicks'] if span['from_ms'] + 30 <= c <= span['from_ms'] + span['span_ms'] - 30]
            worst_heard = max((abs(p['drawn_minus_heard']) for p in pairs if p['drawn_minus_heard'] is not None), default=None)
            worst_export = max((abs(p['drawn_minus_exported']) for p in pairs if p['drawn_minus_exported'] is not None),
                               default=None)
            row.update(drawn_spikes=apexes, heard_clicks=heard_clicks, exported_clicks=export_clicks, pairs=pairs,
                       worst_drawn_minus_heard=worst_heard, worst_drawn_minus_exported=worst_export)
            check(f'{span["label"]}：画出 {len(apexes)} 个尖峰、听到 {len(heard_clicks)} 下、导出 {len(export_clicks)} 下'
                  f'（应各 {len(inside)}）', len(apexes) == len(heard_clicks) == len(export_clicks) == len(inside), row)
            check(f'{span["label"]}：每个尖峰与听到的声音差不超过一帧（最大 {worst_heard} ms，≤ 16.7 ms）',
                  worst_heard is not None and worst_heard <= FRAME_MS, pairs)
            check(f'{span["label"]}：每个尖峰与导出的声音差不超过一帧（最大 {worst_export} ms，≤ 16.7 ms）',
                  worst_export is not None and worst_export <= FRAME_MS, pairs)
        else:
            check(f'{span["label"]}：波形轮廓与听到的声音对齐（差 {row["outline_vs_heard_ms"]} ms，≤ 16.7 ms）',
                  abs(row['outline_vs_heard_ms']) <= FRAME_MS and heard_score >= .3, row)
            check(f'{span["label"]}：波形轮廓与导出的声音对齐（差 {row["outline_vs_export_ms"]} ms，≤ 16.7 ms）',
                  abs(row['outline_vs_export_ms']) <= FRAME_MS and export_score >= .3, row)
        result['metrics'][name] = row
        save_result()

    def make_cache_old(span):
        """Write the cache's metadata the way versions before 2026-12-18 did (absolute stream start, no basis)."""
        from ..studio.timeline_waveform_lanes import waveform_cache_slot
        wait(60000, until=lambda: complete(span))
        cache = cache_for(span)
        source = Path(span['source']).resolve()
        written = []
        for path in Path(cache.root).parent.rglob('metadata.json'):
            data = json.loads(path.read_text('utf-8'))
            if Path(data.get('source_path', '')).resolve() != source:
                continue
            data.pop('origin_basis', None)
            data['sample_timeline_origin_ms'] = float(span['old_origin_ms'])
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf-8')
            written.append(str(path))
        page.timeline.waveform_caches.pop(waveform_cache_slot(asset_for(span).asset_id, int(span.get('stream', 0))), None)
        if page.timeline.cache is not None and Path(page.timeline.cache.metadata.source_path).resolve() == source:
            page.timeline.set_cache(None)
        page._generate_project_waveforms()
        ready = wait(60000, until=lambda: complete(span))
        wait(1500)
        loaded = cache_for(span)
        # The coarse first picture beside it is read only while the full cache is missing, and is
        # corrected then (tests/test_waveform_sound_alignment.py); here the full one is what shows.
        on_disk = {str(Path(p).resolve()): json.loads(Path(p).read_text('utf-8')) for p in written}
        facts = dict(after={p: (d.get('origin_basis'), d.get('sample_timeline_origin_ms')) for p, d in on_disk.items()},
                     loaded=None if loaded is None else (str(loaded.root), getattr(loaded.metadata, 'origin_basis', ''),
                                                         loaded.metadata.sample_timeline_origin_ms))
        shown = on_disk.get(str((Path(loaded.root) / 'metadata.json').resolve())) if loaded is not None else None
        check(f'旧版缓存（起点 {span["old_origin_ms"]} ms、没有基准）载入时改成相对容器起点 {span["origin_ms"]} ms，'
              f'不重新解码', bool(ready) and shown is not None and shown.get('origin_basis') == 'container'
              and abs(float(shown['sample_timeline_origin_ms']) - float(span['origin_ms'])) < 1
              and getattr(loaded.metadata, 'origin_basis', '') == 'container', facts)

    def run_all():
        nonlocal page
        try:
            window.showMaximized()
            wait(2500)
            window.open_studio_project(str(project_path))
            studio = lambda: window.built_page('studio')  # noqa: E731
            ready = wait(120000, lambda: studio() is not None and studio().project is not None and studio().isVisible()
                         and not window._studio_loading_session.active and studio()._readiness.ready)
            if check('工程在工作台里打开', ready):
                page = studio()
                page.volume_slider.setValue(80)
                wait(3000)
                for span in plan['spans']:
                    try:
                        if span.get('old_origin_ms') is not None:
                            make_cache_old(span)
                        measure(span)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(traceback.format_exc())
                    save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.video.set_paused(True)
            page.undo_stack.setClean()
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
