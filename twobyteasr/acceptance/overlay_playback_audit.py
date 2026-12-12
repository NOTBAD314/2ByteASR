"""Real-window check: layers above the main video are drawn and move while it plays (2026-12-09).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=overlay-playback`` (isolated data, started by
``scripts/verify_overlay_playback_headed.py``). The main video is one flat grey; every layer above it
is flat magenta, so the layer is found in what mpv shows by its colour. Each case is sought to and
played; while it plays, mpv saves its window a few times. Written down per case:

* ``seen`` / ``shots``   pictures in which the layer was found,
* ``moved``              for a keyframed layer: it was somewhere else in every later picture,
* ``worst_px``           largest distance between where it was and where its keyframes put it at that
  moment (the moment is the playback clock read just before and after mpv saved the picture),
* ``uploads_per_s`` / ``compose_ms``  pictures the app composed and mpv accepted, and what one cost.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def spread(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    pick = lambda q: round(values[min(len(values) - 1, int(q * len(values)))], 2)  # noqa: E731
    return dict(p50=pick(.5), p95=pick(.95), max=round(values[-1], 2), n=len(values))


def marks(path, colour):
    """Boxes of the layer's colour in a saved picture, one per row band (the layers never share rows)."""
    from PIL import Image
    import numpy as np
    with Image.open(path) as image:
        pixels = np.asarray(image.convert('RGB')).astype(int)
    wanted = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    # A half-transparent or resampled layer is still far nearer to magenta than to the grey below it.
    near = ((pixels[..., 0] - pixels[..., 1] > 50) & (pixels[..., 2] - pixels[..., 1] > 50)
            & (abs(pixels[..., 0] - pixels[..., 2]) < 60))
    del wanted
    rows = near.any(axis=1)
    boxes, top = [], None
    for y, filled in enumerate(list(rows) + [False]):
        if filled and top is None:
            top = y
        elif not filled and top is not None:
            if y - top >= 8:
                columns = near[top:y].any(axis=0).nonzero()[0]
                boxes.append(dict(x=float(columns.min() + columns.max() + 1) / 2, y=(top + y) / 2,
                                  w=int(columns.max() - columns.min() + 1), h=y - top))
            top = None
    return boxes, pixels.shape[1], pixels.shape[0]


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(cases=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)))
    page = None

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def now_ms():
        return float(page.video._playback_clock.presentation_position_ms())

    def play(case):
        page._seek(case['start_ms'] / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(1500)
        name = case['name']
        page.video.controller.screenshot_to_file(str(output / f'{name}-paused.png'), mode='window', fast=True)
        entered = case['start_ms'] < case['case_ms']
        page._toggle_playback()
        going = settle(8000, until=lambda: not page.video._paused and now_ms() > case['start_ms'] + 200)
        if case['start_ms'] < case['case_ms']:      # playback runs into the layer
            settle(4000, until=lambda: now_ms() > case['case_ms'] + 150)
        began = time.perf_counter()
        shots = []
        count = max(3, int((case['seconds'] - (1.8 if entered else 0.)) / .7))
        for number in range(count):
            settle(700 if number else 250)
            before = now_ms()
            path = output / f'{name}-{number}.png'
            page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
            shots.append(dict(file=path.name, before_ms=before, after_ms=now_ms()))
        ended = time.perf_counter()
        if not page.video._paused:
            page._toggle_playback()
        settle(600)
        page.video.controller.screenshot_to_file(str(output / f'{name}-after.png'), mode='window', fast=True)
        uploads = [r for r in list(page.video._video_upload_samples.copy())
                   if began <= (r.get('applied_at') or 0) <= ended and r.get('accepted')]
        scene = page.video_compositor
        rect, ratio = scene.geometry(), page.video.devicePixelRatioF()
        keys = (case.get('keys') or {}).get('position_x')
        problems, worst, centres = [], 0., []
        for shot in shots:
            boxes, width, height = marks(output / shot['file'], spec['mark'])
            shot.update(found=len(boxes), boxes=boxes, picture=[width, height])
            if len(boxes) < case['count']:
                continue
            centres.append(round(boxes[0]['x'], 1))
            if keys:
                # mpv's window is the canvas widget; the composition sits at ``rect`` inside it.
                scale = width / max(1., page.video.width() * ratio)
                places = [(rect.x() + (keys[0][1] + (keys[-1][1] - keys[0][1])
                                       * max(0., min(1., (ms - case['case_ms']) / case['clip_ms']))) * rect.width())
                          * ratio * scale for ms in (shot['before_ms'], shot['after_ms'])]
                low, high = min(places), max(places)
                for box in boxes:
                    off = 0. if low <= box['x'] <= high else min(abs(box['x'] - low), abs(box['x'] - high))
                    shot['off_px'] = max(shot.get('off_px', 0.), round(off, 1))
                    worst = max(worst, off)
        seen = sum(1 for shot in shots if shot['found'] >= case['count'])
        if not going:
            problems.append('playback did not start')
        if seen < len(shots):
            problems.append(f'layer missing in {len(shots) - seen} of {len(shots)} pictures')
        row = dict(name=name, started=going, entered=entered, shots=len(shots), seen=seen, pictures=shots,
                   uploads_per_s=round(len(uploads) / max(.001, ended - began), 1),
                   compose_ms=spread([r.get('composition_ms') for r in uploads]),
                   total_ms=spread([r.get('total_ms') for r in uploads]),
                   one_frame=[bool(layer.get('one_frame')) for layer in scene._layers])
        if keys:
            row['moved'] = len(centres) >= 3 and all(b > a + 2 for a, b in zip(centres, centres[1:]))
            row['worst_px'] = round(worst, 1)
            row['centres'] = centres
            if not row['moved']:
                problems.append('keyframed layer did not move between pictures')
            # One playback tick of travel plus the layer's own edge softness.
            allowed = max(12., rect.width() * ratio * .012)
            if worst > allowed:
                problems.append(f'{worst:.0f} px from its keyframes (allowed {allowed:.0f})')
        row['problems'] = problems
        result['cases'].append(row)
        (output / 'partial.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def run_all():
        nonlocal page
        try:
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            settle(4000)
            result['canvas'] = [page.video.width(), page.video.height(), page.video.devicePixelRatioF()]
            for case in spec['cases']:
                try:
                    play(case)
                except Exception:  # noqa: BLE001 - keep checking the rest
                    result['errors'].append(f"{case['name']}\n{traceback.format_exc()}")
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['cases']) and not result['errors'] and not any(
            row['problems'] for row in result['cases'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
