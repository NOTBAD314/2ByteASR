"""Real-window check: playing through a transition, the picture goes from one clip to the other without flashes.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=transition-flicker-20261218`` (isolated data, offline, from
``scripts/verify_transition_flicker_20261218_headed.py``; source or frozen). The user's pointer and keyboard are never used.
2026-12-18 user report: transitions often flickered while playing.

The film is red before the cut and blue after it. While it plays through a 1.5 s transition, mpv's window screenshot
(film and every overlay) is taken as often as it can be; each picture is read as its share of blue among the coloured
pixels. A transition is clean when that share only grows (a step back means an older picture came back) and no
picture is black or empty in the middle of the frame. The compositor's own events (the effect overlay published or
taken away, the size the live effects drew at) are kept with the samples.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

LENGTH_MS = 1500
STEP_BACK = .12         # a share of blue this much below the highest so far: an older picture came back


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], samples={}, events={}, passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)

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
        timer.setInterval(5)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    shots = output / 'shots'
    shots.mkdir(exist_ok=True)
    counter = [0]

    def picture(page):
        """(share of blue, share of dark pixels in the middle, path) of the preview now."""
        import numpy as np
        from PIL import Image
        counter[0] += 1
        path = shots / f'{counter[0]:05d}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        if not wait(1500, path.is_file):
            return None, None, None
        wait(8)
        try:
            pixels = np.asarray(Image.open(path).convert('RGB')).astype(np.int16)
        except Exception:  # noqa: BLE001  (half-written file)
            wait(40)
            pixels = np.asarray(Image.open(path).convert('RGB')).astype(np.int16)
        red = (pixels[..., 0] > pixels[..., 2] + 60).sum()
        blue = (pixels[..., 2] > pixels[..., 0] + 60).sum()
        height, width = pixels.shape[:2]
        middle = pixels[height // 4: height * 3 // 4, width // 4: width * 3 // 4]
        dark = float((middle.max(axis=2) < 28).mean())
        return (float(blue / max(1, red + blue)) if red + blue > 500 else None), round(dark, 3), path

    def studio(path):
        page = lambda: window.built_page('studio')

        def ready():
            session = getattr(window, '_studio_loading_session', None)
            readiness = page().__dict__.get('_readiness') if page() is not None else None
            return (page() is not None and page().project is not None and page().isVisible()
                    and not (session is not None and getattr(session, 'active', False)) and getattr(readiness, 'ready', True))

        window.open_studio_project(path)
        if not check('工程在工作台里打开', wait(120000, ready)):
            return None
        wait(2500)
        page().volume_slider.setValue(0)
        return page()

    def hooks(page, events, began):
        from ..playback import live_effects
        video = page.video
        published, removed, drawn = video.publish_compositor_overlay, video.remove_compositor_overlay, live_effects.LiveEffects.draw

        import threading
        import traceback
        seeking = video.seek

        def where():
            return ' < '.join(f'{Path(f.filename).stem}:{f.lineno}:{f.name}' for f in traceback.extract_stack()[-9:-2][::-1])

        def publish(overlay_id, *args, **kwargs):
            answer = published(overlay_id, *args, **kwargs)
            if int(overlay_id) == video.VIDEO_OVERLAY_ID:
                events.append((round(time.monotonic() - began, 3), 'publish', bool(answer), kwargs.get('phase', ''),
                               where() if threading.current_thread() is threading.main_thread() else 'worker'))
            return answer

        def seek(*args, **kwargs):
            events.append((round(time.monotonic() - began, 3), 'seek', repr(args)[:60], repr(kwargs)[:80], where()))
            return seeking(*args, **kwargs)

        def remove(overlay_id, *args, **kwargs):
            if int(overlay_id) == video.VIDEO_OVERLAY_ID:
                events.append((round(time.monotonic() - began, 3), 'remove', ''))
            return removed(overlay_id, *args, **kwargs)

        def draw(self, image, stage, *args, **kwargs):
            started = time.perf_counter()
            answer = drawn(self, image, stage, *args, **kwargs)
            if stage.get('look'):
                events.append((round(time.monotonic() - began, 3), 'draw', self.playing, self.scale, self.route,
                               round(stage.get('progress', -1), 3), round((time.perf_counter() - started) * 1000, 1)))
            return answer
        video.publish_compositor_overlay, video.remove_compositor_overlay = publish, remove
        video.seek = seek
        live_effects.LiveEffects.draw = draw

        def undo():
            video.publish_compositor_overlay, video.remove_compositor_overlay = published, removed
            video.seek = seeking
            live_effects.LiveEffects.draw = drawn
        return undo

    def play_through(page, preset_id):
        from ..playback.video_effects_catalog import CATALOG
        from ..studio.effects_library_ui import Target, apply_preset
        from ..timeline.studio_edit_sequence import sequence_of
        track = page.project.video_tracks[0]
        track.locked = False
        sequence_of(page.project).video_track_locked = False
        first, second = track.clips[:2]
        seam = first.timeline_out_ms
        title = CATALOG[preset_id].title if preset_id in CATALOG else '没有过渡的剪接点'
        if preset_id in CATALOG:
            apply_preset(page, CATALOG[preset_id], Target(track.id, first.id, second.id), duration_ms=LENGTH_MS)
        wait(800)
        page.timeline.set_playhead(seam - 2600)
        page.timeline.seek_requested.emit((seam - 2600) / 1000)
        wait(1500)
        events, rows = [], []
        began = time.monotonic()
        undo = hooks(page, events, began)
        try:
            page._toggle_playback()             # the Play button / Space, which plays a cut project seamlessly
            while time.monotonic() - began < 5.2:
                playhead = int(page.timeline.playhead_ms)
                share, dark, path = picture(page)
                rows.append(dict(t=round(time.monotonic() - began, 3), playhead=playhead, blue=share, dark=dark,
                                 shot=path.name if path else None))
            if not page.video._paused:
                page._toggle_playback()
        finally:
            undo()
        inside = [row for row in rows if seam - LENGTH_MS / 2 - 200 <= row['playhead'] <= seam + LENGTH_MS / 2 + 200]
        highest, back, flashes = 0., [], []
        card = preset_id in {'flip_motion', 'spin_3d', 'spinback_3d'}
        for row in rows:
            if row['dark'] is not None and row['dark'] > .3 and not card:     # a card on edge shows what is behind
                flashes.append(row)
            if row['blue'] is None:         # a mix of both (a dissolve) or no picture: only darkness counts
                continue
            if row['blue'] < highest - STEP_BACK:
                back.append(dict(row, highest=round(highest, 3)))
            highest = max(highest, row['blue'])
        keep = {row['shot'] for row in back + flashes if row['shot']}
        if os.environ.get('FLICKER_KEEP_SHOTS'):        # every picture inside the transition, to look at
            keep |= {row['shot'] for row in inside if row['shot']}
        for row in rows:
            if row['shot'] and row['shot'] not in keep and not (inside and row is inside[len(inside) // 2]):
                (shots / row['shot']).unlink(missing_ok=True)
        draws = [event for event in events if event[1] == 'draw']
        # the clock: the longest time the playhead stood still while playing near the cut
        still, longest, since = None, 0., None
        for row in rows:
            if abs(row['playhead'] - seam) < 1200:
                if still == row['playhead']:
                    longest = max(longest, row['t'] - since)
                else:
                    still, since = row['playhead'], row['t']
        frames = []
        for event in draws:
            if event[2] and (not frames or frames[-1][1] != event[5]):
                frames.append((event[0], event[5]))
        freeze = max((b[0] - a[0] for a, b in zip(frames, frames[1:])), default=0.)
        scales = sorted({(event[2], event[3], event[4]) for event in draws})
        result['samples'][preset_id] = rows
        result['events'][preset_id] = events[:400]
        result['metrics'][preset_id] = dict(samples=len(rows), inside=len(inside), draws=len(draws), scales=scales,
                                            playhead_still_s=round(longest, 3), longest_frame_gap_s=round(freeze, 3),
                                            draw_ms=[event[6] for event in draws][:60])
        check(f'{title}：播放穿过，画面只往前走（没有旧画面闪回）', len(inside) >= 6 and not back,
              dict(inside=len(inside), back=back[:6]))
        check(f'{title}：播放穿过，没有黑屏或空帧', not flashes, dict(flashes=flashes[:6]))
        if preset_id in CATALOG:
            check(f'{title}：过渡中途预览清晰度不变', len({scale for playing, scale, _ in scales if playing}) <= 1,
                  dict(scales=scales))
            # Windows' clock moves in 15.6 ms steps: 0.078 s is at most five 60 fps frames
            check(f'{title}：过渡画面没有停顿超过 80 毫秒', freeze <= .08, dict(longest_frame_gap_s=round(freeze, 3)))

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(1500)
            page = studio(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
            if page is not None:
                for preset in (os.environ.get('FLICKER_PRESETS') or 'impact_push,impact_zoom,impact_dissolve').split(','):
                    began = time.monotonic()
                    try:
                        play_through(page, preset)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{preset}: ' + traceback.format_exc())
                    result['metrics'][f'{preset}_s'] = round(time.monotonic() - began, 1)
                    save_result()
                page.undo_stack.setClean()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    app.aboutToQuit.connect(lambda: (result.__setitem__('gui_shutdown', True), save_result()))
    QTimer.singleShot(1000, run_all)
