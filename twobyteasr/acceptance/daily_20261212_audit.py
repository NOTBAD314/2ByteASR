"""Real-window check of the 12-12 daily: motion workbench M5 (effects on see-through layers, motion blur, several frames of
an export at a time, per-character captions that keep ligatures and joined words).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261212`` (isolated data, offline, from
``scripts/verify_daily_20261212_headed.py``; source or frozen). Pointer and keyboard are never used. The project is a still
blue-grey film of 12 s with per-character captions next to the same words without motion.

* imports: every module changed since the 12-11 22:58 daily (747d9f50) imports.
* K: the kernel this build runs has the shape, text and paint functions.
* C: a moving caption at rest looks like the same words without motion (``ffi``, Arabic), and moves at its start.
* E: a blurred shape has a soft edge and no dark rim; a glowing one lights the film around it.
* B: 「运动模糊」 is dragged on the shape card, one undo step; the moving square is smeared in the player.
* P: the layers and captions play for 3 s.
* X: the export paints several frames at a time, frame for frame the film of one painter, and shows what the player shows.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = ('caption_style.font_metadata', 'caption_style.glyph_sheet', 'caption_style.letter_motion',
           'caption_style.motion_catalog', 'caption_style.visual_snapshot', 'caption_style.word_animation',
           'exports.effect_frames', 'exports.effect_stream', 'exports.frame_crew', 'exports.roughcut_windows',
           'playback.adjustment_transform', 'playback.color_grading_engine', 'playback.content_layer',
           'playback.effect_shaders', 'playback.layer_shutter', 'playback.transition_looks',
           'playback.video_composition_worker', 'playback.video_compositor', 'playback.video_effects_engine',
           'rendering.advanced_live_renderer', 'rendering.ass_compiler', 'rendering.letter_motion_ass',
           'rendering.marked_glyphs', 'studio.color_grading_ui', 'studio.object_mask_ui', 'studio.shape_card',
           'studio.shape_card_parts', 'studio.studio_video_flow', 'studio.text_card', 'studio.video_keyframe_editor',
           'timeline.content_shapes', 'timeline.content_text', 'timeline.lottie_export', 'timeline.lottie_import',
           'timeline.text_to_shape')
KERNEL = ('render_shapes', 'shape_outlines', 'layout_text', 'render_text', 'PaintSession', 'render_paint')
FILM, DOT, SQUARE = (0x60, 0x70, 0x90), (0xe8, 0x50, 0x3c), (0xff, 0xd2, 0x5a)
SIZE = 1280, 720
#: (words, font, start of the moving one, start of the still one)
PAIRS = (('office ffi waffle', 'Calibri', 0, 2000), ('مرحبا بالعالم', 'Arial', 4000, 6000))
LAST = '一起去爬山'


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, opened_studio = sys.excepthook, []
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.002)

    def wait(ms, until):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not until():
            app.processEvents()
            time.sleep(.002)
        return bool(until())

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def kernel():
        from ..playback import gpu_engine
        engine = gpu_engine.module()
        file = getattr(engine, '__file__', None)
        bundle = str(getattr(sys, '_MEIPASS', '') or '')
        inside = not result['frozen'] or bool(file and bundle) and Path(file).resolve().is_relative_to(Path(bundle).resolve())
        missing = [name for name in KERNEL if not hasattr(engine, name)]
        check('K: 合成内核（冻结时在包内）带形状、文字和画笔', engine is not None and inside and not missing,
              dict(file=file, missing=missing))

    def studio():
        import shutil
        import threading
        import cv2
        import numpy as np
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QImage
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QScrollArea, QSplitter
        from ..exports import frame_crew
        from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
        from ..exports.video_export import capture_video_graph
        from ..rendering.ass_compiler import compile_ass
        from ..studio.tool_panel_pages import show_tool_panel
        from ..system.processes import run_hidden_subprocess
        from ..timeline import content_shapes as shapes
        from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
        from ..timeline.studio_media_commands import media_graph_command
        built = lambda: window.built_page('studio')  # noqa: E731
        window.showMaximized()
        window.open_studio_project(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        opened = wait(120000, lambda: built() is not None and built().project is not None and built().isVisible()
                      and not window._studio_loading_session.active and built()._readiness.ready)
        check('工程在工作台里打开', opened)
        if not opened:
            return
        page = built()
        page.volume_slider.setValue(0)
        settle(3000)
        opened_studio.append(page)
        for splitter in page.findChildren(QSplitter):               # the small screen of a private desktop: a larger monitor
            if splitter.orientation() == Qt.Orientation.Vertical and splitter.isAncestorOf(page.video) and splitter.isAncestorOf(page.timeline):
                splitter.setSizes([700, 250])
        settle(1200)
        clips = lambda: {clip.id: (track, clip) for track in page.project.video_tracks for clip in track.clips}  # noqa: E731

        def seek(ms):
            page.video.set_paused(True)
            page._seek(ms / 1000)
            wait(8000, lambda: not page.video._playback_clock.exact_seek_pending)
            settle(900)

        def array(image):
            image = image.convertToFormat(QImage.Format.Format_RGB888)
            row = image.bytesPerLine()
            data = np.frombuffer(image.constBits(), np.uint8)[:row * image.height()].reshape(image.height(), row)
            return data[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)

        def canvas(name):
            """mpv's picture of the film, nothing selected, at the project's size."""
            page.video_compositor.set_selected_clip('')
            settle(700)
            path = output / f'{name}.png'
            page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
            wait(4000, path.is_file)
            settle(250)
            ratio = page.video.devicePixelRatioF()
            shown = QImage(str(path)).copy(*(round(v * ratio) for v in page.video_compositor.geometry().getRect()))
            canvas.scale = shown.width() / SIZE[0]
            shown = shown.scaled(*SIZE, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            shown.save(str(path))
            result['shots'].append(path.name)
            return array(shown)

        def words(picture):
            """Where the captions are drawn: the lower part, brighter than the film by a good deal."""
            return picture[440:].min(axis=2) > 175

        def apart(one, other):
            """The share of the ink that has none of the other within 3 pixels (the two ways of drawing a row round its
            width differently; letters in their isolated forms are much further apart)."""
            def wide(ink):
                return cv2.dilate(ink.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
            return float(((one & ~wide(other)).sum() + (other & ~wide(one)).sum()) / max(1, other.sum()))

        # ---- captions: the moving one and the same words without motion
        for number, (text, font, moving, still) in enumerate(PAIRS):
            seek(moving + 90)
            early = words(canvas(f'c{number}-start'))
            seek(moving + 1500)
            rest = words(canvas(f'c{number}-rest'))
            seek(still + 1500)
            plain = words(canvas(f'c{number}-plain'))
            ink = int(plain.sum())
            off, moved = apart(rest, plain), apart(early, plain)
            check(f'C: 「{text}」逐字动画停稳后和不带动画的同一句一样，开头在动', ink > 1500 and off < .05 and moved > .4,
                  dict(font=font, ink=ink, off_at_rest=round(off, 3), off_at_start=round(moved, 3)))
        seek(8000 + 150)
        window.grab().save(str(output / 'c2-window.png'))
        early = words(canvas('c2-start'))
        seek(9500)
        check('C: 中文逐字字幕开头在动，停稳后完整', words(canvas('c2-rest')).sum() > early.sum() + 200)

        # ---- a still dot with effects
        def add(doc):
            had = set(clips())
            page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec(
                'shape', shape='star', width=SIZE[0], height=SIZE[1], duration_ms=10000), 0, ''))
            made = next(key for key in clips() if key not in had)
            effects(made, **{shapes.KEY: shapes.clean(dict(kind='shape', doc=dict(version=1, size=list(SIZE), **doc)))})
            return made

        def effects(key, **values):
            def change(working):
                clip = next(clip for track in working.video_tracks for clip in track.clips if clip.id == key)
                clip.effects = {name: value for name, value in {**(clip.effects or {}), **values}.items() if value is not None}
            page.undo_stack.push(media_graph_command(page.project, '验收', change))
            page.timeline.refresh_media_graph()
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            settle(500)

        first = page.undo_stack.index()
        seek(1000)
        plain = canvas('e-film')
        dot = add(dict(items=[dict(id='dot', paths=[dict(type='ellipse', cx=300, cy=200, rx=90, ry=90)], fill=dict(color='#e8503c'))]))
        seek(1000)
        hard = canvas('e-dot')
        across, down = np.meshgrid(np.arange(SIZE[0]), np.arange(SIZE[1]))
        away = np.hypot(across - 300, down - 200)
        near = away < 190
        floor = np.minimum(FILM, DOT) - 14

        def between(picture):
            return int(((np.abs(picture - FILM).max(axis=2) > 30) & (np.abs(picture - DOT).max(axis=2) > 30) & near).sum())

        def darker(picture):
            return int(((picture < floor).any(axis=2) & near).sum())
        centre = [int(v) for v in hard[200, 300]]
        effects(dot, fxStack=[dict(id='gaussian_blur', params=dict(amount=.7))])
        seek(1000)
        soft = canvas('e-dot-blur')
        check('E: 形状挂高斯模糊：边缘变软，没有发黑的一圈', np.abs(np.subtract(centre, DOT)).max() < 12 and between(soft) > 3 * max(400, between(hard))
              and darker(soft) < 30, dict(centre=centre, edge_before=between(hard), edge_after=between(soft), dark=darker(soft)))
        effects(dot, fxStack=[dict(id='glow_pro', params=dict(amount=.9, threshold=.05, radius=.5, color='#ffd27a'))])
        seek(1000)
        lit = canvas('e-dot-glow')
        ring = (away > 98) & (away < 120)
        light = float((lit - plain)[ring].max(axis=1).mean())
        check('E: 形状挂发光：光照到形状外面，没有发黑的一圈', light > 12 and darker(lit) < 30, dict(light_outside=round(light, 1), dark=darker(lit)))

        # ---- a square that moves, and the slider of the shape card
        def square(x):
            return dict(closed=True, pts=[[x + a * 60, 330 + b * 60] * 3 for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))])
        path = dict(square(100), type='path')
        for ms, x in ((0, 100), (2000, 1100)):
            path = shapes.set_path_key(path, ms, square(x))
        mover = add(dict(items=[dict(id='box', paths=[path], fill=dict(color='#ffd25a'))]))
        seek(1000)
        sharp = canvas('b-sharp')
        page._video_clip_selected(clips()[mover][0].id, mover)
        show_tool_panel(page, 'video')
        settle(900)
        card = page.shape_card
        card.tabs[2].click()
        settle(400)
        bar = card.shutter.slider
        area = bar.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(bar)
            settle(300)
        steps, end = page.undo_stack.index(), bar.rect().center() + QPoint(bar.width(), 0)
        QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=bar.rect().center())
        for point in (end - QPoint(30, 0), end):
            QTest.mouseMove(bar, point)
            settle(60)
        QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=end)
        settle(600)
        window.grab().save(str(output / 'b-window.png'))
        angle = (clips()[mover][1].effects[shapes.KEY]['doc']).get('shutter')
        check('B: 形状卡「动画」页的「运动模糊」拖到底是 360°，一步撤销', angle == 360 and page.undo_stack.index() == steps + 1,
              dict(angle=angle, steps=page.undo_stack.index() - steps))
        seek(1000)
        smeared = canvas('b-blurred')

        def edges(picture):
            """Columns of the square's band that are neither the film nor the square."""
            band = picture[345:375].mean(axis=0)
            return int(((np.abs(band - FILM).max(axis=1) > 25) & (np.abs(band - SQUARE).max(axis=1) > 25)).sum())
        check('B: 播放器里移动的方块拖出模糊', edges(smeared) >= edges(sharp) + 12 and edges(sharp) < 12,
              dict(sharp=edges(sharp), blurred=edges(smeared)))

        # ---- playing
        clock = lambda: float(page.video._playback_clock.presentation_position_ms())  # noqa: E731
        seek(200)
        began = clock()
        page._toggle_playback()
        going = wait(8000, lambda: not page.video._paused and clock() > began + 100)
        settle(3000)
        played = clock() - began
        if not page.video._paused:
            page._toggle_playback()
        settle(800)
        check('P: 效果、运动模糊和逐字字幕一起播放 3 秒照常前进', going and played > 2400, dict(started=going, played_ms=round(played)))

        # ---- the export: several painters, one painter, and the player
        seek(1000)
        monitor = canvas('x-player')
        ffmpeg = shutil.which('ffmpeg')
        ass = output / 'x.ass'
        ass.write_text(compile_ass(page.project), encoding='utf-8-sig')
        graph = capture_video_graph(page.project)
        choose, films, taken = frame_crew.painters, {}, {}

        def export(name, most):
            used = []

            def painters(*args):
                used.append(min(choose(*args), most))
                return used[-1]
            frame_crew.painters = painters
            film, failed, done = output / f'x-{name}.mkv', [], threading.Event()

            def work():
                try:
                    run_render_job(ffmpeg, RenderJob(page.project.media.path, str(ass), str(film), RenderSettings(
                        container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=30, quality=0,
                        pixel_format='yuv444p'), start_seconds=1., duration_seconds=2., video_graph=graph))
                    run_hidden_subprocess([ffmpeg, '-v', 'error', '-y', '-i', str(film), '-f', 'framemd5', str(film.with_suffix('.md5'))],
                                          purpose='acceptance frames', check=True, timeout=60)
                except Exception:  # noqa: BLE001
                    failed.append(traceback.format_exc())
                done.set()
            clocked = time.monotonic()
            threading.Thread(target=work, name='acceptance-export', daemon=True).start()
            finished = wait(240000, done.is_set)
            frame_crew.painters = choose
            sums = film.with_suffix('.md5')
            films[name] = [line for line in sums.read_text('utf-8').splitlines() if line and line[0] != '#'] if sums.is_file() else []
            taken[name] = dict(seconds=round(time.monotonic() - clocked, 1), painters=used, frames=len(films[name]),
                               failed=failed or None, finished=finished)
        export('crew', 99)
        export('one', 1)
        several = max(taken['crew']['painters'] or [0])
        check('X: 导出时几帧同时画，成片逐帧和一帧一帧画的相同', films['crew'] and films['crew'] == films['one'] and len(films['one']) == 60
              and taken['one']['painters'] and (several > 1 or (os.cpu_count() or 2) < 4), taken)
        still = output / 'x-export.png'
        run_hidden_subprocess([ffmpeg, '-v', 'error', '-y', '-i', str(output / 'x-crew.mkv'), '-frames:v', '1', str(still)],
                              purpose='acceptance frame', check=True, timeout=60)
        # The player's picture was made at the size of the monitor: bring the film there and back as well.
        small = round(SIZE[0] * canvas.scale), round(SIZE[1] * canvas.scale)
        smooth = Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        away = np.abs(array(QImage(str(still)).scaled(*small, *smooth).scaled(*SIZE, *smooth)) - monitor)
        gap = dict(mean=round(float(away.mean()), 2), share_over_40=round(float((away.max(axis=2) > 40).mean()), 4))
        check('X: 导出的那一帧和播放器里看到的一样', gap['mean'] < 3 and gap['share_over_40'] < .02, gap)
        while page.undo_stack.index() > first:
            page.undo_stack.undo()
        settle(500)

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            settle(2000)
            for step in (imports, kernel, studio):
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        page = opened_studio[-1] if opened_studio else None
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
