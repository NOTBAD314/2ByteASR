"""Real-window check: drawing a nested sequence (2026-12-09).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=nested-render`` (isolated data, started by
``scripts/verify_nested_render_headed.py``). Reported with the 12-09 daily: drawing a nest was very
slow, its files were very large, and the window that says so was a plain Windows dialog.

Two nests are made through the menu's own function: a full-frame 1080p60 video with a picture on it
(nothing shows through) and the picture alone (mostly empty canvas). For each: how long it took, the
file's codec and size, and a picture of the screen while the progress window was up.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(nests=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)))
    page = None

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def make(name, clip_ids):
        import av
        from ..app.busy_dialog import BusyDialog
        from ..studio.nested_sequence_ui import nest_selection
        seen = {}

        def look():
            box = next((b for b in page.findChildren(BusyDialog) if b.isVisible()), None)
            if box is None:
                return
            seen.setdefault('frameless', bool(box.windowFlags() & box.windowFlags().FramelessWindowHint))
            seen['label'], seen['title'] = box.labelText(), box.shell.title_label.text()
            if 'shot' not in seen and box.value() >= 30:
                seen['shot'] = box.value()
                # The private desktop cannot be photographed as a whole: the app window, and the progress
                # window drawn onto it where it stands.
                from PySide6.QtGui import QPainter
                whole = window.grab()
                with QPainter(whole) as painter:
                    painter.drawPixmap(window.mapFromGlobal(box.mapToGlobal(box.rect().topLeft())), box.grab())
                whole.save(str(output / f'{name}-progress.png'))
                box.grab().save(str(output / f'{name}-dialog.png'))

        watch = QTimer()
        watch.setInterval(60)
        watch.timeout.connect(look)
        watch.start()
        began = time.perf_counter()
        info = nest_selection(page, set(clip_ids), name=name)
        took = time.perf_counter() - began
        watch.stop()
        if info is None:
            raise RuntimeError(f'{name}: no nest was made ({page.save_state.text()})')
        clip = next(c for t in page.project.video_tracks for c in t.clips if c.id == info['clip_id'])
        asset = next(a for a in page.project.media_pool if a.asset_id == clip.asset_id)
        with av.open(asset.canonical_source) as container:
            stream = container.streams.video[0]
            codec, pixels = stream.codec_context.name, stream.codec_context.pix_fmt
            frames = sum(1 for _ in container.demux(stream)) - 1
        seconds = (clip.timeline_out_ms - clip.timeline_in_ms) / 1000
        row = dict(name=name, seconds=seconds, frames=frames, took_s=round(took, 2),
                   frames_per_s=round(frames / max(.001, took), 1), codec=codec, pixels=pixels,
                   megabytes=round(os.path.getsize(asset.canonical_source) / 1e6, 2), dialog=seen)
        row['megabytes_per_s'] = round(row['megabytes'] / max(.001, seconds), 2)
        result['nests'].append(row)
        settle(800)
        window.grab().save(str(output / f'{name}-after.png'))
        return row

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
            settle(3000)
            film = make('full-frame', spec['full_frame'])
            if film['codec'] != 'h264' or not film['dialog'].get('frameless'):
                result['errors'].append(f'full-frame nest: {film}')
            alone = make('picture-alone', spec['picture_alone'])
            if (alone['codec'], alone['pixels']) != ('ffv1', 'bgra'):
                result['errors'].append(f'picture nest: {alone}')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = len(result['nests']) == 2 and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
