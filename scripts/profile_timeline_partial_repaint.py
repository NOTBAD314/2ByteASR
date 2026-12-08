"""Timeline repaint cost on a 10,000-cue bilingual project (offscreen or headed).

Opens a disposable project through the real Studio page (caption revision
path), then measures the synchronous timeline paint that follows each
operation, at three zoom levels (1 minute, 10 minutes, whole project): a full
static redraw, selection switches, wheel zoom steps, horizontal pans, a local
text edit and a ripple delete with its undo. "paint" is the time spent inside
the timeline's paintEvent; "full_static_renders" counts whole-picture redraws.

Usage (from a source tree, with the dev Python):
    python -X utf8 scripts/profile_timeline_partial_repaint.py <source> <output> <media> [--count 10000]
        [--headed] [--profile] [--skip-edits] [--samples N] [--ripples N] [--size WxH]

Writes <output>/timeline-repaint.json with median/p95 per operation and the
paint statistics of the last sample. Each child step has its own timeout via
--deadline (seconds, default 300).
"""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import threading
import time


def percentile(values, share):
    ordered = sorted(values)
    if not ordered:
        return None
    index = min(len(ordered) - 1, max(0, round(share * (len(ordered) - 1))))
    return round(ordered[index], 3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('media', type=Path)
    parser.add_argument('--count', type=int, default=10_000)
    parser.add_argument('--headed', action='store_true')
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--deadline', type=float, default=300.0)
    parser.add_argument('--samples', type=int, default=15)
    parser.add_argument('--ripples', type=int, default=3)
    parser.add_argument('--skip-edits', action='store_true')
    parser.add_argument('--size', default='1920x1080')
    parser.add_argument('--only', default='', help='comma separated zoom labels: 1min,10min,all')
    parser.add_argument('--verify', action='store_true',
                        help='after each patched paint, compare the picture with a full redraw (slower)')
    args = parser.parse_args()
    if not args.headed:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    # Hard stop: never leave a hung Qt process behind.
    threading.Timer(args.deadline, lambda: os._exit(3)).start()
    sys.path.insert(0, str(args.source.resolve()))
    out = args.output.resolve()
    out.mkdir(exist_ok=True, parents=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out / 'profile'), LOCALAPPDATA=str(out / 'local'),
                      APPDATA=str(out / 'roam'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1')
    os.environ['2BYTEASR_USER_DATA_ROOT'] = str(out / 'local')
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import (
        SubtitleProject, StudioMedia, StudioCue, StudioSpeaker, save_project,
    )
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

    began = time.monotonic()
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    page.resize(*(int(v) for v in args.size.split('x')))
    page.show()
    count = args.count
    step = 2400
    speakers = ('S00', 'S01')
    cues = [StudioCue(f'c{i}', i * step, i * step + 2100, f'第{i}条测试字幕，这是一句中等长度的台词',
                      speakers[i % 3 == 2]) for i in range(count)]
    project = SubtitleProject(StudioMedia(str(args.media), duration_ms=count * step + 5000),
                              speakers=[StudioSpeaker('S00', '主播'), StudioSpeaker('S01', '嘉宾')],
                              cues=cues)
    project.generation_metadata['translations'] = {
        cue.id: f'Translated line number {i} for the bilingual timeline' for i, cue in enumerate(cues)}
    project.studio_state['punctuation'] = {'mode': 'none'}
    project.validate()
    path = save_project(project, out / 'fixture.2byteproj')
    ready = []
    page.open_project(path, on_ready=lambda: ready.append(True))

    def wait(ms, check=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if check and check():
                return True
            time.sleep(.004)
        return False

    # A real window may never report "ready" (no decodable first frame for
    # the fixture); the loaded caption index is enough for paint timing.
    loaded = lambda: bool(ready) or (page.project is not None and len(page.timeline._cues_by_start) >= count)
    assert wait(120000, loaded), 'open timeout'
    wait(1500 if not ready else 0)
    print(f'[{time.monotonic() - began:7.1f}s] opened', flush=True)
    wait(600)
    timeline = page.timeline
    if args.headed:
        page.showNormal()
        page.raise_()
        page.activateWindow()
        handle = page.windowHandle()
        wait(3000, lambda: handle is not None and handle.isExposed())
        print('exposed:', bool(handle is not None and handle.isExposed()), 'dpr:', timeline.devicePixelRatioF(), flush=True)
    timeline.set_bilingual(True)
    timeline.thumbnail_requests_enabled = False
    wait(200)
    tree_path = getattr(timeline, '_caption_tree', None) is not None
    timeline.set_visible_window(30_000, 60_000)
    wait(400, lambda: bool(getattr(timeline, '_waveform_tile_shown', {})))
    wait(300)

    # Real paint cost: time spent inside the widget's paintEvent after each
    # action (the queued update is delivered by the event loop, as in use).
    widget_class = type(timeline)
    paint_log, render_log = [], []
    original_paint, original_render = widget_class.paintEvent, widget_class._render_static

    profiler = None
    if args.profile:
        # Only the timeline's own paints are profiled.
        import cProfile
        profiler = cProfile.Profile()

    def timed_paint(self, event):
        started = time.perf_counter()
        if profiler is not None:
            profiler.enable()
        original_paint(self, event)
        if profiler is not None:
            profiler.disable()
        paint_log.append((time.perf_counter() - started) * 1000)

    def counted_render(self, *a, **k):
        render_log.append('patch' if k.get('patch') is not None else (k.get('media_partition') or 'full'))
        return original_render(self, *a, **k)

    widget_class.paintEvent = timed_paint
    widget_class._render_static = counted_render

    frame_log = []

    def paint_once():
        # Returns the timeline's paint time; frame_log gets the whole turn of
        # the event loop (every widget the action made repaint).
        del paint_log[:]
        started = time.perf_counter()
        end = time.monotonic() + .25
        while not paint_log and time.monotonic() < end:
            app.processEvents()
        frame_log.append((time.perf_counter() - started) * 1000)
        app.processEvents()
        return sum(paint_log)

    results = {'count': count, 'tree_path': tree_path, 'widget': [timeline.width(), timeline.height()],
               'dpr': timeline.devicePixelRatioF(), 'operations': {}}

    mismatches = []

    def verify(name):
        stats = getattr(timeline, '_last_paint_stats', {}) or {}
        if not args.verify or not stats.get('static_damage_patch'):
            return
        # Filmstrip cells may arrive between the two pictures (their own
        # refinement repaints them); compare everything else.
        from PySide6.QtGui import QPainter
        def masked(image):
            image = image.copy()
            with QPainter(image) as painter:
                for rect in timeline._video_track_rects().values():
                    painter.fillRect(rect, 0)
            return image
        patched = masked(timeline._static_timeline_cache[1].toImage())
        timeline.update()
        timeline.repaint()
        if masked(timeline._static_timeline_cache[1].toImage()) != patched:
            mismatches.append(name)
            patched.save(str(out / f'mismatch-{len(mismatches)}-patched.png'))
            timeline._static_timeline_cache[1].save(str(out / f'mismatch-{len(mismatches)}-full.png'))

    def record(name, handler_ms, paint_ms, renders):
        stats = dict(getattr(timeline, '_last_paint_stats', {}) or {})
        flags = {key: stats[key] for key in stats if isinstance(stats[key], bool)}
        results['operations'][name] = dict(
            handler_p50=percentile(handler_ms, .5), handler_p95=percentile(handler_ms, .95),
            paint_p50=percentile(paint_ms, .5), paint_p95=percentile(paint_ms, .95),
            paint_max=round(max(paint_ms), 3), samples=len(paint_ms), full_static_renders=renders,
            patches=render_log.count('patch'),
            loop_p50=percentile(frame_log[:len(paint_ms)], .5), loop_p95=percentile(frame_log[:len(paint_ms)], .95),
            last_flags=flags, cue_items=stats.get('cue_items'), dense_spans=stats.get('dense_cue_spans'))

    def run(name, action, samples=args.samples):
        handlers, paints = [], []
        paint_once()
        del render_log[:]
        del frame_log[:]
        for index in range(samples):
            started = time.perf_counter()
            action(index)
            handlers.append((time.perf_counter() - started) * 1000)
            paints.append(paint_once())
            count = len(render_log)
            verify(name)
            del render_log[count:]
        record(name, handlers, paints, render_log.count('full'))
        print(f'[{time.monotonic() - began:7.1f}s] {name}', results['operations'][name], flush=True)

    x = timeline.TRACK_HEADER_WIDTH + (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) / 2
    # Three zoom levels: 1 minute (a few wide cues), 10 minutes (hundreds of
    # labelled cues) and the whole project (dense overview spans).
    for label, window_start, window_length in (('1min', 30_000, 60_000), ('10min', 600_000, 600_000),
                                               ('all', 0, timeline._duration_ms())):
        if args.only and label not in args.only.split(','):
            continue
        timeline.set_visible_window(window_start, window_length)
        wait(300)
        window_start, window_length = timeline.visible_start_ms, timeline.visible_duration_ms
        run(f'{label}/full_redraw', lambda index: timeline.update())
        visible = [cue.id for cue in timeline.visible_cues()]
        middle = visible[len(visible) // 3: len(visible) // 3 + args.samples + 2]
        run(f'{label}/select_switch', lambda index: page.select_cue(middle[index % len(middle)]))
        run(f'{label}/timeline_select', lambda index: timeline.set_selected(middle[index % len(middle)]))
        run(f'{label}/wheel_zoom', lambda index: timeline._zoom_at(x, 1.12 if index % 2 else 1 / 1.12))
        timeline.set_visible_window(window_start, window_length)
        step = max(1, round(window_length * .015))
        def pan(index):
            delta = step if (index // 5) % 2 == 0 else -step
            timeline.set_visible_window(timeline.visible_start_ms + delta, timeline.visible_duration_ms)
        run(f'{label}/pan', pan, samples=max(args.samples, 20))
        timeline.set_visible_window(window_start, window_length)
        if args.skip_edits:
            continue
        def edit_text(index):
            timeline.text_edit_committed.emit(middle[index % len(middle)], False, f'改过的字幕 {index}')
        run(f'{label}/text_edit', edit_text, samples=min(args.samples, 6))
        def ripple(index):
            start = window_start + window_length // 2 + index * 40
            page.undo_stack.push(ripple_ranges_command(page.project, [(start, start + 600)], page=page))
        run(f'{label}/ripple_delete', ripple, samples=args.ripples)
        run(f'{label}/ripple_undo', lambda index: page.undo_stack.undo(), samples=args.ripples)

    if profiler is not None:
        profiler.dump_stats(str(out / 'timeline-repaint.prof'))

    results['verify_mismatches'] = mismatches if args.verify else None
    results['paint_stats_last'] = {key: value for key, value in (getattr(timeline, '_last_paint_stats', {}) or {}).items()
                                   if isinstance(value, (int, float, bool, str))}
    (out / 'timeline-repaint.json').write_text(json.dumps(results, indent=2, ensure_ascii=False), 'utf8')
    timeline.grab().save(str(out / 'timeline.png'))
    print(json.dumps(results['operations'], indent=1, ensure_ascii=False))
    page.undo_stack.setClean()
    try:
        page.close_page()
    except Exception:
        pass
    os._exit(0)


if __name__ == '__main__':
    main()
