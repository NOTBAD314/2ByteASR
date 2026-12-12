"""Real-window check for milestone 6, picture text (2026-12-09).

On a private Windows desktop, with a real Studio page and a generated video (two pieces of
on-screen text over coloured backgrounds and a burned-in subtitle at the bottom): the picture
evidence window shows the area chip and opens 「框选区域与花字」; a region is dragged on the frame
under the playhead; 「试跑 1 分钟」 reads with the real Windows OCR and draws the boxes over the
preview without changing the project; 「生成花字轨」 adds one track whose cues sit on the words with
a plate in the background's median colour; the bottom subtitle is skipped; undo removes the track;
the LaMa row offers a download instead of running. Screenshots and a JSON of the checks are saved.

With ``--lama-model`` (the downloaded ``lama_fp32.onnx``) and ``--lama-python`` (a Python with ONNX
Runtime, NumPy and Pillow, standing in for the RapidOCR runtime), the LaMa row is ready instead and
its button erases the words for real: the saved video is checked frame by frame (words gone on
their flat backgrounds, the bottom subtitle and frames without words untouched).

    python -X utf8 scripts/verify_onscreen_text_headed.py --output <dir> [--lama-model <onnx> --lama-python <exe>]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOP = (30, 70, 140)       # behind 「LEVEL ONE 第一关」
SIDE = (150, 40, 60)      # behind 「BOSS 来了」


def make_video(out: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    frames = out / 'frames'
    frames.mkdir(parents=True, exist_ok=True)
    font = ImageFont.truetype(r'C:\Windows\Fonts\msyh.ttc', 44)
    for number in range(40):                     # 2 frames a second, 20 seconds
        second = number / 2
        image = Image.new('RGB', (1280, 720), (60, 60, 64))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 1280, 200), fill=TOP)
        draw.rectangle((700, 300, 1280, 480), fill=SIDE)
        if 2 <= second < 10:
            draw.text((120, 70), 'LEVEL ONE 第一关', font=font, fill=(255, 255, 255))
        if 5 <= second < 13:
            draw.text((780, 360), 'BOSS 来了', font=font, fill=(255, 230, 120))
        draw.text((380, 640), 'Main subtitle line', font=font, fill=(255, 255, 0))
        image.save(frames / f'f{number:03d}.png')
    from twobyteasr.recognition.lama_inpaint import _ffmpeg
    video = out / 'onscreen.mp4'
    subprocess.run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-framerate', '2', '-i', str(frames / 'f%03d.png'),
                    '-r', '25', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-y', str(video)], check=True, timeout=120)
    return video


def _child(out: Path, lama_model: str = '', lama_python: str = '') -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    apply_theme(theme_key(), app)
    checks = []

    def check(name, ok, **detail):
        checks.append(dict(name=name, passed=bool(ok), **detail))

    def wait(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.01)

    def wait_for(predicate, ms=60000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not predicate():
            app.processEvents()
            time.sleep(0.02)
        return predicate()

    def top(name):
        return next((w for w in QApplication.topLevelWidgets() if w.objectName() == name and w.isVisible()), None)

    page = None
    try:
        from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        from twobyteasr.studio import onscreen_text_ui as ui
        from twobyteasr.studio.visual_context_ui import open_visual_panel
        if lama_model:
            from twobyteasr.recognition import lama_inpaint as lama
            lama.model_path = lambda: Path(lama_model)
            lama.runtime_python = lambda: lama_python
        video = make_video(out)
        project = SubtitleProject(media=StudioMedia(path=str(video), duration_ms=20_000, width=1280, height=720),
                                  cues=[StudioCue('c1', 0, 20_000, 'Main subtitle line')])
        project.validate()
        path = save_project(project, out / 'm6.2byteproj')
        page = SubtitleStudioPage()
        page._generate_waveform = lambda *_a, **_k: None
        page.resize(1500, 900)
        page.open_project(path)
        page.show()
        wait(2500)
        project = page.project

        # 1. the area chip in the picture evidence window, and the 花字 dialog it opens
        panel = open_visual_panel(page)
        wait(600)
        check('evidence window shows the area chip', panel.area_chip.text().startswith('整个画面'),
              chip=panel.area_chip.text())
        panel.grab().save(str(out / '01-evidence-window.png'))
        panel.area_open.click()
        wait(600)
        dialog = top('onscreenTextDialog')
        check('area chip opens the 花字 dialog', dialog is not None)
        check('the 花字 dialog skips the subtitle band by default', dialog.skip.isChecked(), band=dialog.band.value())

        # 2. drag a region over the frame under the playhead
        page._seek(6.0)
        wait(800)
        picked = {}

        def drive_picker():
            picker = next((w for w in QApplication.topLevelWidgets()
                           if isinstance(w, ui.RegionPicker) and w.isVisible()), None)
            if picker is None:
                QTimer.singleShot(200, drive_picker)
                return
            QTest.qWait(400)
            canvas = picker.canvas
            rect = canvas.frame()
            start = QPoint(int(rect.x() + rect.width()*.02), int(rect.y() + rect.height()*.02))
            end = QPoint(int(rect.x() + rect.width()*.98), int(rect.y() + rect.height()*.80))
            QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
            for step in range(1, 11):
                QTest.mouseMove(canvas, start + (end - start) * step / 10)
                QTest.qWait(15)
            QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
            QTest.qWait(200)
            picked['region'] = canvas.region
            picked['frame'] = not canvas.picture.isNull()
            picker.grab().save(str(out / '02-region-picker.png'))
            picker.accept_button.click()

        QTimer.singleShot(300, drive_picker)
        dialog.pick.click()
        wait(300)
        region = dialog.region
        check('frame under the playhead shown for picking', picked.get('frame'))
        check('dragged region is used', region is not None and region[0] < .05 and region[2] > .9 and .7 < region[3] < .85,
              region=region)
        remembered = ui.area_for(page)
        check('region remembered for the evidence scan', remembered[0] is not None and remembered[1] > 0 and
              max(abs(a - b) for a, b in zip(remembered[0], region)) < 1e-4, area=remembered)
        panel._update_chips()
        check('evidence chip names the region', panel.area_chip.text().startswith('框选区域'), chip=panel.area_chip.text())

        # 3. trial: one minute from the playhead with the real Windows OCR, drawn over the preview
        page._seek(1.0)
        wait(500)
        before = len(project.cues)
        dialog.trial.click()
        wait_for(lambda: dialog.job is None, 120000)
        wait(300)
        items = list(dialog.items)
        texts = [item.text for item in items]
        check('trial read the two on-screen texts', any('LEVEL' in t for t in texts) and any('BOSS' in t for t in texts),
              texts=texts, status=dialog.status.text())
        check('bottom subtitle band skipped', not any('subtitle' in t.casefold() for t in texts), texts=texts)
        check('trial did not change the project', len(project.cues) == before and dialog.overlay is not None)
        page._seek(6.0)
        wait(1500)
        shown = [item.text for item in dialog.overlay.shown()] if dialog.overlay else []
        check('overlay shows both texts at 6 s', len(shown) == 2, shown=shown)
        page.grab().save(str(out / '03-trial-window.png'))
        # The preview itself is mpv's native window (black in a grab); lay the overlay over the real frame.
        from PIL import Image
        from twobyteasr.studio.onscreen_text_ui import grab_frame
        overlay = dialog.overlay
        overlay.grab().save(str(out / '03-overlay-only.png'))
        frame6 = grab_frame(page, 6000, out)
        with Image.open(frame6) as base, Image.open(out / '03-overlay-only.png') as layer:
            rect = overlay.picture_rect()
            layer = layer.convert('RGBA').crop((int(rect.x()), int(rect.y()), int(rect.right()), int(rect.bottom())))
            base = base.convert('RGBA').resize(layer.size)
            Image.alpha_composite(base, layer).convert('RGB').save(out / '03-trial-overlay-on-frame.png')
        dialog.grab().save(str(out / '04-dialog-after-trial.png'))

        # 4. generate the track over the whole timeline, with plates
        dialog.close_trial()
        dialog.generate.click()
        wait_for(lambda: dialog.job is None, 180000)
        wait(800)
        track = getattr(dialog, 'last_track', '')
        cues = [cue for cue in project.cues if cue.speaker_id == track]
        level = next((cue for cue in cues if 'LEVEL' in cue.text), None)
        boss = next((cue for cue in cues if 'BOSS' in cue.text), None)
        check('track added with positioned cues', level is not None and boss is not None,
              cues=[(c.text, c.start_ms, c.end_ms) for c in cues], status=dialog.status.text())
        if level is not None and boss is not None:
            check('cue times follow the words on screen', 1500 <= level.start_ms <= 2600 and 9500 <= level.end_ms <= 11500
                  and 4500 <= boss.start_ms <= 5600, level=(level.start_ms, level.end_ms), boss=(boss.start_ms, boss.end_ms))
            x, y = level.transform['position_x'], level.transform['position_y']
            width = int(project.render_settings.get('play_res_x', 1920) or 1920)
            height = int(project.render_settings.get('play_res_y', 1080) or 1080)
            check('cue sits on its words', .1 < x / width < .55 and .1 < y / height < .2, position=(x, y),
                  fraction=(round(x / width, 3), round(y / height, 3)))
            plate = level.transform['onscreen_text'].get('plate_color', '')
            expected = '#%02X%02X%02X' % TOP
            check('plate is the background median colour', bool(plate) and
                  max(abs(int(plate[i:i+2], 16) - int(expected[i:i+2], 16)) for i in (1, 3, 5)) <= 12,
                  plate=plate, expected=expected, boss=boss.transform['onscreen_text'].get('plate_color'))
        check('bottom subtitle not in the track', not any('subtitle' in c.text.casefold() for c in cues))
        # Render the track with the app's own ASS and libass on the real frame: with the text changed to
        # 「1」 the plate must hide the original words around it.
        if level is not None:
            from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
            from twobyteasr.rendering.ass_compiler import compile_ass
            from twobyteasr.recognition.lama_inpaint import _ffmpeg
            page.undo_stack.push(SetCueFieldsCommand(project, level.id, {'text': '1'}, '改字'))
            wait(300)
            (out / 'render').mkdir(exist_ok=True)
            (out / 'render' / 'track.ass').write_text(compile_ass(project), encoding='utf-8')
            # Seek after the filter: with -ss before -i the ass filter would see the frame at t = 0.
            subprocess.run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-i', str(video), '-vf',
                            'ass=track.ass', '-ss', '6', '-frames:v', '1', '-y', 'rendered-6s.png'],
                           cwd=out / 'render', check=True, timeout=60)
            from PIL import Image
            with Image.open(out / 'render' / 'rendered-6s.png') as shot:
                shot = shot.convert('RGB')
                box = level.transform['onscreen_text']['box']
                w, h = shot.size
                # the right half of where 「LEVEL ONE 第一关」 was: the 「1」 is centred, so this is plate only
                samples = [shot.getpixel((int((box[0] + box[2]*(0.62 + 0.3*i/9))*w), int((box[1] + box[3]*j/4)*h)))
                           for i in range(10) for j in range(1, 4)]
                plate_rgb = tuple(int(level.transform['onscreen_text']['plate_color'][k:k+2], 16) for k in (1, 3, 5))
                close = sum(max(abs(a - b) for a, b in zip(px, plate_rgb)) <= 25 for px in samples)
                white = sum(min(px) > 220 for px in samples)
            check('plate covers the original words in the rendered frame', close >= len(samples)*.9 and white == 0,
                  plate_pixels=close, white_pixels=white, samples=len(samples))
            page.undo_stack.undo()
            wait(300)
        page._seek(6.0)
        wait(2500)
        page.grab().save(str(out / '05-track-on-preview.png'))

        if not lama_model:
            # 5. LaMa is offered as a download, not run
            check('LaMa row offers a download', dialog.lama_status in ('no-runtime', 'no-model') and
                  dialog.lama_button.text() in ('先下载识别组件', '下载 LaMa 模型（约 208 MB）'),
                  state=dialog.lama_status, button=dialog.lama_button.text(), text=dialog.lama_state.text())
            dialog.grab().save(str(out / '06-dialog-after-track.png'))
        else:
            # 5. the real model: the button asks where to save (answered here), erases, writes a new video
            dialog._refresh_lama()
            check('LaMa row is ready with the model', dialog.lama_status == 'ready' and dialog.lama_button.isEnabled(),
                  state=dialog.lama_status, button=dialog.lama_button.text(), text=dialog.lama_state.text())
            dialog.grab().save(str(out / '06-dialog-lama-ready.png'))
            target = out / 'erased.mp4'
            from PySide6.QtWidgets import QFileDialog
            asked = []
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (asked.append(a[2] if len(a) > 2 else '') or str(target), ''))
            seen = []
            started = time.monotonic()
            dialog.lama_button.click()
            wait(200)
            while dialog.job is not None and time.monotonic() - started < 300:
                text = dialog.status.text()
                if not seen or seen[-1] != text:
                    seen.append(text)
                    if 'LaMa 已抹除' in text and not (out / '06b-dialog-erasing.png').exists():
                        dialog.grab().save(str(out / '06b-dialog-erasing.png'))
                wait(100)
            seconds = round(time.monotonic() - started, 1)
            check('erase writes the new video and says so', target.is_file() and '已写出' in dialog.status.text(),
                  status=dialog.status.text(), seconds=seconds, progress=seen, suggested=asked)
            check('erase shows its steps while it runs', any('LaMa 已抹除' in text for text in seen), progress=seen)
            dialog.grab().save(str(out / '06c-dialog-after-erase.png'))
            if target.is_file():
                from PIL import Image
                from twobyteasr.recognition.lama_inpaint import _ffmpeg

                def shot(path, at):
                    frame = out / f'{Path(path).stem}-{at}.png'
                    subprocess.run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-ss', str(at), '-i', str(path),
                                    '-frames:v', '1', '-y', str(frame)], check=True, timeout=60)
                    return Image.open(frame).convert('RGB')

                def far(image, box, colour):
                    """Share of pixels in ``box`` (pixels) more than 40 away from ``colour``."""
                    crop = image.crop(box)
                    pixels = list(crop.getdata())
                    return round(sum(max(abs(a - b) for a, b in zip(px, colour)) > 40 for px in pixels) / len(pixels), 4)
                after, before = shot(target, 7), shot(video, 7)
                level_box, boss_box, sub_box = (110, 60, 520, 135), (770, 350, 1000, 425), (370, 630, 900, 705)
                words = dict(level=far(after, level_box, TOP), boss=far(after, boss_box, SIDE),
                             level_before=far(before, level_box, TOP), boss_before=far(before, boss_box, SIDE))
                check('both words are gone at 7 s (both on screen then)', words['level'] < .01 and words['boss'] < .01
                      and words['level_before'] > .05 and words['boss_before'] > .05, **words)
                yellow = lambda image: sum(px[0] > 200 and px[1] > 200 and px[2] < 90 for px in image.crop(sub_box).getdata())
                check('bottom subtitle untouched', yellow(after) > .8*yellow(before) > 0,
                      after=yellow(after), before=yellow(before))
                quiet = shot(target, 15)
                check('frames without on-screen words untouched', far(quiet, level_box, TOP) < .01 and far(quiet, boss_box, SIDE) < .01)
                side = Image.new('RGB', (2*1280 + 10, 720), (255, 255, 255))
                side.paste(before, (0, 0))
                side.paste(after, (1290, 0))
                side.save(out / '07-before-after-7s.png')
                check('source video untouched', video.stat().st_size > 0 and target != video)

        # 6. undo removes the whole track; redo brings it back
        page.undo_stack.undo()
        wait(500)
        check('undo removes the track', not any(c.speaker_id == track for c in project.cues)
              and all(s.id != track for s in project.speakers))
        page.undo_stack.redo()
        wait(500)
        check('redo restores it', len([c for c in project.cues if c.speaker_id == track]) == len(cues))
        dialog.close()
        panel.close()
        wait(300)
    except Exception as exc:  # noqa: BLE001
        import traceback
        check('no exception', False, error=repr(exc), trace=traceback.format_exc())
    finally:
        if page is not None:
            try:
                page.close_page()
            except Exception:
                pass
        wait(300)
    passed = all(row['passed'] for row in checks)
    (out / 'result.json').write_text(json.dumps(dict(passed=passed, checks=checks), ensure_ascii=False, indent=2), 'utf-8')
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--lama-model', default='')
    parser.add_argument('--lama-python', default='')
    args = parser.parse_args()
    out = args.output.resolve()
    if args.child:
        return _child(out, args.lama_model, args.lama_python)
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM='windows', PYTHONUTF8='1')
    extra = ['--lama-model', args.lama_model, '--lama-python', args.lama_python or sys.executable] if args.lama_model else []
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--output', str(out),
                           *extra], cwd=ROOT, env=env, output=out / 'process', timeout=600)
    result = out / 'result.json'
    print(result.read_text('utf-8') if result.exists() else f'no result, exit code {code}')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
