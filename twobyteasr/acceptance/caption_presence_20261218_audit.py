"""Real-window check: captions are in the preview from the moment a project opens, and stay through effects and transitions.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=caption-presence-20261218`` (isolated data, offline, from
``scripts/verify_caption_presence_20261218_headed.py``; source or frozen). The user's pointer and keyboard are never used.
2026-12-18 user report: right after opening, captions were missing from the preview for about five seconds, and
adding a transition or an effect sometimes made them vanish.

The preview is read with mpv's own window screenshot (film, captions and every overlay); a caption is there when the
lower part of the dark film has white text pixels.

* O: from the open click, how long until the caption shows (the film is dark, the caption white).
* F: paused on a caption, an effect is added to the clip: the caption stays (sampled for 3 s), and after undo.
* T: paused on the seam, a transition is added: the caption stays; then the film plays through the transition.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

BRIGHT = 400            # white text pixels (luma > 215) in the lower 45 % of a window screenshot


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], samples={}, passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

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

    shots = output / 'shots'
    shots.mkdir(exist_ok=True)
    counter = [0]

    def bright(page, keep=''):
        """White caption pixels in the preview now (None when mpv gave no picture)."""
        import numpy as np
        from PIL import Image
        counter[0] += 1
        path = shots / f'{counter[0]:04d}.png'
        try:
            page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        except Exception as error:  # noqa: BLE001
            return None, f'{type(error).__name__}: {error}'
        if not wait(1500, path.is_file):
            return None, 'no file'
        wait(30)
        try:
            luma = np.asarray(Image.open(path).convert('L'))
        except Exception as error:  # noqa: BLE001
            return None, f'{type(error).__name__}: {error}'
        count = int((luma[int(luma.shape[0] * .55):] > 215).sum())
        if keep:
            path.replace(shots / f'{keep}.png')
        else:
            path.unlink()
        return count, None

    def trace(page):
        try:
            data = page.subtitle_visibility_trace(reason='acceptance-probe')
            return {key: data.get(key) for key in ('owner', 'route', 'native_visible', 'canvas_visible', 'cue_id',
                                                   'compositor_promotion', 'scene_active') if key in data} or data
        except Exception as error:  # noqa: BLE001
            return f'{type(error).__name__}: {error}'

    def sample(page, name, seconds, step_ms=150):
        rows, began = [], time.monotonic()
        while time.monotonic() - began < seconds:
            count, problem = bright(page)
            rows.append(dict(t=round(time.monotonic() - began, 2), bright=count, problem=problem,
                             playhead=int(page.timeline.playhead_ms)))
            wait(step_ms)
        result['samples'][name] = rows
        missing = [row for row in rows if row['bright'] is not None and row['bright'] < BRIGHT]
        return rows, missing

    def studio(path):
        window.showMaximized()
        page = lambda: window.built_page('studio')

        def loading():
            session = getattr(window, '_studio_loading_session', None)
            return bool(session is not None and getattr(session, 'active', False))

        def ready():
            readiness = page().__dict__.get('_readiness') if page() is not None else None
            return (page() is not None and page().project is not None and page().isVisible()
                    and not loading() and getattr(readiness, 'ready', True))

        began = time.monotonic()
        window.open_studio_project(path)
        done = wait(120000, ready)
        revealed = round(time.monotonic() - began, 2)
        result['metrics']['revealed_s'] = revealed
        if not check('O: 工程在工作台里打开', done, dict(seconds=revealed)):
            return None
        rows, seen = [], None
        while time.monotonic() - began < revealed + 25:
            count, problem = bright(page(), keep='open-first' if not rows else '')
            rows.append(dict(t=round(time.monotonic() - began, 2), bright=count, problem=problem,
                             playhead=int(page().timeline.playhead_ms), trace=trace(page()) if len(rows) % 4 == 0 else None))
            if count is not None and count >= BRIGHT:
                seen = rows[-1]['t']
                bright(page(), keep='open-caption')
                break
            wait(120)
        result['samples']['open'] = rows
        result['metrics']['caption_after_reveal_s'] = None if seen is None else round(seen - revealed, 2)
        check('O: 打开后一秒内字幕就在预览里（从工作台出现算起）', seen is not None and seen - revealed <= 1.0,
              dict(revealed_s=revealed, caption_s=seen, samples=len(rows), last=rows[-1] if rows else None))
        page().volume_slider.setValue(0)
        return page()

    def unlock(page):
        from ..timeline.studio_edit_sequence import sequence_of
        page.project.video_tracks[0].locked = False          # the main track opens locked; the user unlocks it to edit
        sequence_of(page.project).video_track_locked = False
        page.timeline.update()

    def seek(page, ms):
        page.timeline.set_playhead(ms)
        page.timeline.seek_requested.emit(ms / 1000)
        wait(900)

    def effect(page):
        from ..playback.video_effects_catalog import CATALOG
        from ..studio.effects_library_ui import Target, apply_preset
        unlock(page)
        seek(page, 4000)
        before, _ = bright(page, keep='effect-before')
        track = page.project.video_tracks[0]
        preset = next(p for p in CATALOG.values() if p.kind == 'effect' and p.id in ('vignette', 'film_grain', 'glow', 'sharpen'))
        identity = apply_preset(page, preset, Target(track.id, track.clips[0].id))
        rows, missing = sample(page, 'effect', 3.0)
        bright(page, keep='effect-after')
        check(f'F: 暂停在字幕上加特效（{preset.title}）后字幕一直在', before is not None and before >= BRIGHT and not missing,
              dict(before=before, missing=missing[:6], samples=len(rows), identity=identity, trace=trace(page)))
        page.undo_stack.undo()
        rows, missing = sample(page, 'effect-undo', 2.0)
        check('F: 撤销特效后字幕一直在', not missing, dict(missing=missing[:6], samples=len(rows)))

    def transition(page):
        from ..playback.video_effects_catalog import CATALOG
        from ..studio.effects_library_ui import Target, apply_preset
        track = page.project.video_tracks[0]
        first, second = track.clips[:2]
        seek(page, first.timeline_out_ms - 100)
        before, _ = bright(page, keep='transition-before')
        events, original = [], page._studio_trace
        removed = page.video.remove_compositor_overlay

        def traced(kind, **fields):
            events.append(dict(t=round(time.monotonic() - began, 3), kind=kind, **{k: str(v)[:120] for k, v in fields.items()}))
            return original(kind, **fields)

        def removal(overlay_id, *args, **kwargs):
            if overlay_id == page.video.ADVANCED_OVERLAY_ID:
                events.append(dict(t=round(time.monotonic() - began, 3), kind='REMOVE_CAPTION_OVERLAY',
                                   stack=' < '.join(f'{f.name}:{f.lineno}' for f in traceback.extract_stack(limit=7)[:-1])))
            return removed(overlay_id, *args, **kwargs)
        page._studio_trace, page.video.remove_compositor_overlay = traced, removal
        began = time.monotonic()
        identity = apply_preset(page, CATALOG['impact_push'], Target(track.id, first.id, second.id))
        rows, missing = sample(page, 'transition', 3.0)
        page._studio_trace, page.video.remove_compositor_overlay = original, removed
        result['samples']['transition-events'] = events[:120]
        bright(page, keep='transition-after')
        check('F: 暂停在剪接点加过渡（推镜）后字幕一直在', before is not None and before >= BRIGHT and not missing,
              dict(before=before, missing=missing[:6], samples=len(rows), identity=identity, trace=trace(page)))
        seek(page, first.timeline_out_ms - 2500)
        page.video.set_paused(False)
        rows, missing = sample(page, 'play-through', 4.0, step_ms=60)
        page.video.set_paused(True)
        check('T: 播放穿过过渡时字幕一直在', not missing, dict(missing=missing[:8], samples=len(rows)))

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(1500)
            page = studio(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
            if page is not None:
                for step in (effect, transition):
                    began = time.monotonic()
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                    save_result()
                page.undo_stack.setClean()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(1000, run_all)
