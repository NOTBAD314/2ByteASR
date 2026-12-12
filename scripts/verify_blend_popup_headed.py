"""Real-window check of the blend-mode list and of how dropdown popups stand out (2026-12-10).

User, 12-10 (screenshots 3 and 5): the 不透明度 row offers too few blend modes, and an opened dropdown
has nearly the colour of the panel under it, so it does not read as a layer of its own.

A Studio page from this source tree on a private desktop (the user's desktop and mouse are never
touched) opens a project with a moving main picture and a full-frame colour picture on V2. For a dark
(plum) and a light (warm) theme it opens, one at a time: the 「正常 ▾」 blend chip menu of the V2 clip,
the 术语库 dropdown of 专名与方案's 「给这个系列建一份方案」 card (it replaced the 常用方案 picker of the
user's screenshot, 2026-12-10 系列档案夹), the playback
speed and the preview size dropdowns. Each picture is the window (``widget.grab``) with the open popup
(its own ``grab``, with its transparency) laid where it stands on screen, plus a crop around the
popup. With ``--phase after`` it also sets a few of the new blend modes on V2 and keeps the paused
preview's picture next to the same frame drawn by the export's painter (``effect_still``).

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_blend_popup_headed.py \
      --output <a tmp folder> --phase before|after [--shots <folder for the screenshots>]
"""
from pathlib import Path
import argparse
import json
import os
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
THEMES = (('plum', 'dark'), ('warm', 'light'))
DEMO_MODES = ('colorBurn', 'linearLight', 'hardMix', 'difference', 'hue', 'luminosity')


def make_media(folder):
    import numpy as np
    from PIL import Image
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg = ROOT/'tools/ffmpeg/bin/ffmpeg.exe'
    folder.mkdir(parents=True, exist_ok=True)
    main = folder/'main.mp4'
    if not main.is_file():
        run_hidden_subprocess([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y',
                               '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=25:d=10',
                               '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000:duration=10',
                               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                               str(main)], purpose='blend popup fixture', check=True, timeout=180)
    picture = folder/'colours.png'
    if not picture.is_file():
        width, height = 1280, 720
        x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
        rgb = np.stack([255*x, 255*(1-y), 255*(0.5+0.5*np.sin(6*x*y))], -1)
        rgb[height//6:height//3] = (128, 128, 128)          # mid grey band: lights and darkens nothing in some modes
        rgb[:, width*2//3:width*2//3+80] = (255, 255, 255)
        rgb[:, width//4:width//4+80] = (0, 0, 0)
        Image.fromarray(rgb.astype(np.uint8)).save(picture)
    return main, picture


def run_window(output, shots, phase, media):
    import time
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QComboBox, QWidget
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    from twobyteasr.timeline import studio_media_pool as pool

    app = QApplication.instance() or QApplication([])
    result = dict(phase=phase, checks=[], screenshots=[], popups={}, blend={})

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def wait(predicate, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(50)
        return bool(predicate())

    def keep(path):
        result['screenshots'].append(str(path))
        if shots is not None:
            shutil.copy2(path, shots/path.name)

    def with_popup(name, popup, anchor):
        """The window with ``popup`` laid over it where it stands, and a crop around the popup and ``anchor``."""
        app.processEvents(); QTest.qWait(350); app.processEvents()
        window = page.window()
        grabbed = window.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        shown = popup.grab().toImage()
        at = popup.mapToGlobal(QPoint(0, 0)) - window.mapToGlobal(QPoint(0, 0))
        # A long menu may run past the window's bottom edge: the canvas grows to hold all of it.
        bounds = grabbed.rect().united(QRect(at, shown.size()))
        picture = QImage(bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
        picture.fill(0xff202020)
        painter = QPainter(picture)
        painter.drawImage(-bounds.topLeft(), grabbed)
        at -= bounds.topLeft()
        painter.drawImage(at, shown)
        painter.end()
        whole = output/f'{phase}-{name}-window.png'
        picture.save(str(whole))
        corner = anchor.mapTo(window, QPoint(0, 0)) - bounds.topLeft()
        area = QRect(at, shown.size()).united(QRect(corner, anchor.size())).adjusted(-60, -40, 60, 40)
        area = area.intersected(picture.rect())
        crop = output/f'{phase}-{name}.png'
        picture.copy(area).save(str(crop))
        keep(crop)
        # What the popup is made of, for the report: its sheet colour against the panel under it.
        inner = shown.pixelColor(shown.width()//2, min(shown.height()-1, 12)).name()
        under = picture.pixelColor(max(0, area.left()+4), max(0, area.top()+4)).name()
        result['popups'][name] = dict(size=[shown.width(), shown.height()], popup_colour=inner, panel_colour=under)

    main, colours = media
    project = SubtitleProject(media=StudioMedia(str(main), main.name, 10_000, 'main', width=1280, height=720),
                              cues=[StudioCue('cue', 0, 4000, '混合模式与下拉框')])
    project.validate()
    project.video_tracks[0].locked = False
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720, fps=25.)
    asset = pool.add_media_asset(project, colours, fingerprint='colours', duration_ms=10_000,
                                 video_metadata={'width': 1280, 'height': 720, 'has_video': True},
                                 audio_metadata={'has_audio': False})
    track = pool.create_video_track(project, 'V2')
    overlay = pool.add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=0)
    overlay.timeline_out_ms = 10_000
    project.validate()
    path = save_project(project, output/'blend-popup.2byteproj')
    page = SubtitleStudioPage()
    page.resize(1600, 1000)
    page.show()
    ready = []
    page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
    if not wait(lambda: ready and page.project is not None, 60):
        raise RuntimeError('the project did not open')
    page.video.set_paused(True)
    page.undo_stack.clear()
    QTest.qWait(800)
    v2 = page.project.video_tracks[1]
    clip_id = v2.clips[0].id

    def open_card():
        page._video_clip_selected(v2.id, clip_id)
        show_tool_panel(page, 'video')
        return wait(lambda: page.video_blend_chip.isVisible(), 10)

    def scheme_picker():
        panel = page.finish_checklist_panel
        page.source_tabs.setCurrentIndex(page.finish_checklist_tab_index)
        wait(lambda: panel.isVisible(), 5)
        QTest.qWait(400)
        from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
        refresh_finish_checklist(page)
        QTest.qWait(1200)               # the panel rebuilds its cards on the next turns of the loop
        wait(lambda: panel.findChild(QComboBox, 'finishNewSchemeGlossary') is not None, 5)
        return panel.findChild(QComboBox, 'finishNewSchemeGlossary')

    for key, label in THEMES:
        apply_theme(key, app)
        QTest.qWait(1200)
        check(f'{label}: the transform card shows the blend chip', open_card())
        chip = page.video_blend_chip
        menu = chip.menu()
        menu.popup(chip.mapToGlobal(chip.rect().bottomLeft()))
        wait(lambda: menu.isVisible(), 3)
        names = [action.text() for action in menu.actions() if action.text() and not action.isSeparator()]
        result.setdefault('blend_menu', {})[label] = names
        with_popup(f'{label}-blend-menu', menu, chip)
        menu.hide()
        QTest.qWait(200)

        picker = scheme_picker()
        check(f'{label}: the 术语库 dropdown of the new scheme card is there', picker is not None)
        if picker is not None:
            picker.showPopup()
            container = picker.view().window()
            wait(lambda: container.isVisible(), 3)
            with_popup(f'{label}-scheme-picker', container, picker)
            picker.hidePopup()
            QTest.qWait(200)
        page.source_tabs.setCurrentIndex(0)

        for name, box in (('speed', page.speed_box), ('preview-size', page.preview_scale_box)):
            if not box.isVisible():
                check(f'{label}: the {name} dropdown is visible', False)
                continue
            box.showPopup()
            container = box.view().window()
            wait(lambda: container.isVisible(), 3)
            with_popup(f'{label}-{name}', container, box)
            box.hidePopup()
            QTest.qWait(200)

    if phase == 'after':
        apply_theme('plum', app)
        QTest.qWait(800)
        open_card()
        from twobyteasr.exports.frame_export import effect_still
        from twobyteasr.exports.video_export import capture_video_graph, export_tracks
        import numpy as np
        compositor = page.video_compositor
        page._seek(2.0)
        QTest.qWait(1200)
        combo = page.video_blend_mode
        pictures = {}

        def rgb(image):
            image = image.convertToFormat(QImage.Format.Format_RGB888)
            data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            return data[:, :image.width()*3].reshape(image.height(), image.width(), 3).astype(np.int16)
        # Normal first: the baseline of preview against export at this window's preview size (the
        # monitor scales the 1280x720 media down its own way, whatever the mode), and time for the
        # base video's frame to arrive (a burn over a frame not decoded yet is black).
        for mode in ('normal', *DEMO_MODES):
            # What a pick in the chip's menu does (video_motion_list.blend_chip).
            combo.setCurrentIndex(combo.findData(mode))
            page._video_effects_control_committed()
            QTest.qWait(3000 if mode == 'normal' else 1500)
            compositor._render_composition()
            app.processEvents()
            compositor._render_composition()
            frames = compositor._rendered_frames or []
            preview = frames[0].copy() if frames else QImage()
            shown = output/f'after-preview-{mode}.png'
            preview.save(str(shown))
            keep(shown)
            graph = capture_video_graph(page.project)
            graph = dict(graph, video_tracks=export_tracks(graph['video_tracks'], graph['media_pool']))
            still = effect_still(graph, graph, {}, 2000, preview.width() or 1280, preview.height() or 720)[0]
            exported = output/f'after-export-{mode}.png'
            still.save(str(exported))
            keep(exported)
            same_size = preview.size() == still.size() and not preview.isNull()
            difference = np.abs(rgb(preview) - rgb(still)) if same_size else None
            result['blend'][mode] = dict(
                preview_size=[preview.width(), preview.height()], export_size=[still.width(), still.height()],
                stored=page.project.video_tracks[1].clips[0].effects.get('blendMode'),
                mean_difference=None if difference is None else round(float(difference.mean()), 3),
                worst_difference=None if difference is None else int(difference.max()))
            pictures[mode] = (preview, still)
        check('every demo mode is stored on the clip', all(row['stored'] == mode for mode, row in result['blend'].items()),
              {mode: row['stored'] for mode, row in result['blend'].items()})
        # Where preview and export part: the layer at 0 % shows each one's base (the H.264 main video,
        # decoded and scaled by each its own way). Each path's blend is then checked against the formula
        # on its own base and its own layer (Normal over an opaque layer is the layer alone).
        page.video_opacity.setValue(0.)
        page._video_transform_control_committed()
        QTest.qWait(1500)
        compositor._render_composition()
        app.processEvents()
        compositor._render_composition()
        base_preview = compositor._rendered_frames[0].copy()
        graph = capture_video_graph(page.project)
        graph = dict(graph, video_tracks=export_tracks(graph['video_tracks'], graph['media_pool']))
        base_export = effect_still(graph, graph, {}, 2000, base_preview.width(), base_preview.height())[0]
        for name, image in (('preview', base_preview), ('export', base_export)):
            image.save(str(output/f'after-base-{name}.png'))
            keep(output/f'after-base-{name}.png')
        from twobyteasr.playback import blend_modes

        def bgra(image):
            image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            return data[:, :image.width()*4].reshape(image.height(), image.width(), 4).copy()
        gap = np.abs(rgb(base_preview) - rgb(base_export))
        result['base_gap'] = dict(mean=round(float(gap.mean()), 3), worst=int(gap.max()),
                                  share_over_2=round(float((gap.max(-1) > 2).mean()), 4))
        for mode in DEMO_MODES:
            for index, (name, base) in enumerate((('preview', base_preview), ('export', base_export))):
                formula = blend_modes.blend_arrays(bgra(base), bgra(pictures['normal'][index]), mode)
                drawn = bgra(pictures[mode][index])
                off = np.abs(formula[..., :3].astype(np.int16) - drawn[..., :3])
                result['blend'][mode][f'{name}_against_formula'] = dict(mean=round(float(off.mean()), 3),
                                                                        worst=int(off.max()))
        # The menu again, with the mode in use checked.
        chip = page.video_blend_chip
        menu = chip.menu()
        menu.popup(chip.mapToGlobal(chip.rect().bottomLeft()))
        wait(lambda: menu.isVisible(), 3)
        checked = [action.data() for action in menu.actions() if action.isChecked()]
        check('the menu checks the mode in use', checked == [DEMO_MODES[-1]], checked)
        with_popup('dark-blend-menu-checked', menu, chip)
        menu.hide()
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--phase', choices=('before', 'after'), required=True)
    parser.add_argument('--shots', type=Path)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        raise ValueError('Output must be under a tmp/ folder')
    output.mkdir(parents=True, exist_ok=True)
    shots = args.shots.resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output/'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                      TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(ROOT))
    if args.child:
        import faulthandler
        fault = open(output/'fault.log', 'w', encoding='utf-8')
        faulthandler.enable(fault, all_threads=True)
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, shots, args.phase, make_media(output.parent/'media'))
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        import ctypes
        from ctypes import wintypes
        code = 0 if result.get('passed') else 1
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
        os._exit(code)
    sys.path.insert(0, str(ROOT/'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(output),
               '--phase', args.phase, '--child']
    if shots is not None:
        command += ['--shots', str(shots)]
    code = run_on_desktop(command, cwd=ROOT, env=env, output=output/'process', timeout=420)
    path = output/'result.json'
    print(path.read_text('utf-8') if path.exists() else 'No result')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
