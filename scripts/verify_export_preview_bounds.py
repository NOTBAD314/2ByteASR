"""Exercise the borrowed mpv HWND through Studio in a private Windows test profile."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root, out = args.install_root.resolve(), args.output.resolve()
    if not out.is_relative_to(root / 'tmp'):
        parser.error('choose a new directory under tmp')
    out.mkdir(parents=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out / 'profile'), QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_MPV=str(root / 'tools/mpv/mpv.exe'),
                      **{'2BYTEASR_INSTALL_ROOT': str(root)})
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.ui import MainWindow, _app_font, _register_bundled_fonts
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    import subtitle_core

    media = out / 'test.mp4'
    subprocess.run([str(root / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-f', 'lavfi',
                    '-i', 'testsrc2=s=640x360:r=30:d=10', '-c:v', 'libx264', '-preset',
                    'ultrafast', str(media)], check=True, timeout=15)
    project = SubtitleProject(media=StudioMedia(str(media), duration_ms=10000, width=640, height=360),
                              cues=[StudioCue('one', 100, 9000, '预览边界', 'S00')])
    target = save_project(project, out / 'fixture.2byteproj')
    app = QApplication([])
    _register_bundled_fonts()
    app.setFont(_app_font())
    apply_theme('grape', app)
    win = MainWindow([], subtitle_core, object(), None)

    def wait(predicate):
        deadline = monotonic() + 10
        while not predicate() and monotonic() < deadline:
            QTest.qWait(25)
        assert predicate(), 'timed out'

    user = ctypes.WinDLL('user32')
    user.GetParent.argtypes = [wintypes.HWND]
    user.GetParent.restype = wintypes.HWND
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

    def bounds(widget):
        box = wintypes.RECT()
        assert user.GetWindowRect(int(widget.winId()), ctypes.byref(box))
        return box.left, box.top, box.right, box.bottom

    samples, states, seeks, stepped = [], [], [], []
    timer = QTimer()
    try:
        win.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        win.setAttribute(Qt.WA_ShowWithoutActivating)
        win.show()
        win.resize(1500, 900)
        win._open_subtitle_studio(str(target))
        wait(lambda: win.built_page('studio') and win.built_page('studio').project
             and win.built_page('studio').timeline.isVisible())
        page = win.built_page('studio')
        video = page.video
        wait(lambda: page._readiness.loading.state == 'ready' and video.controller is not None)
        video.playback_state_changed.connect(states.append)

        def sample():
            # Reproduce late size notifications from the hidden editor.
            page.video_overlay_host.set_video_size(1920, 1080)
            samples.append((video.geometry().getRect(), host.rect().getRect(), bounds(video),
                            bounds(host), scroll.value(), slider.value()))

        timer.timeout.connect(sample)
        for i in range(2):
            page._open_render_dialog(skip_preflight=True)
            ws = page.export_workspace
            host, slider = ws.preview_host, ws.preview_scrub
            slider.seek_requested.connect(seeks.append)
            scroll = ws.preview_scroll.verticalScrollBar()
            wait(lambda: video.isVisible() and host.isVisible())
            assert user.GetParent(int(video.winId())) == int(host.winId())
            panel = ws.preview_scroll.widget()
            viewport = ws.preview_scroll.viewport()
            assert user.GetParent(int(host.winId())) == int(panel.winId())
            assert user.GetParent(int(panel.winId())) == int(viewport.winId())
            timer.start(8)
            states.clear()
            QTest.mouseClick(ws.preview_play_button, Qt.LeftButton)
            wait(lambda: False in states)
            start = slider.value()
            wait(lambda: slider.value() > start + 200)
            for w, h in [(1180, 690), (1650, 950), (1360, 768)]:
                win.resize(w, h)
                QTest.qWait(120)
            QTest.mouseClick(ws.preview_play_button, Qt.LeftButton)
            wait(lambda: states[-1])
            seeks.clear()
            pos = lambda step: QPoint(slider.width() * step // 10, slider.height() // 2)
            QTest.mousePress(slider, Qt.LeftButton, pos=pos(2))
            for step in range(3, 6):
                QTest.mouseMove(slider, pos(step), 25)
            QTest.mouseRelease(slider, Qt.LeftButton, pos=pos(5))
            assert len(seeks) >= 2 and seeks[-1] > seeks[0]
            QTest.qWait(300)
            # Check consecutive decoded frames as well as timer samples.
            player = video.controller
            def frame_number():
                return round(30 * float(player.get_property('time-pos')))
            first = frame_number()
            for n in range(1, 13):
                player.frame_step()
                wait(lambda: frame_number() >= first + n)
                assert frame_number() == first + n
                sample()
                stepped.append((i, first + n, len(samples)-1))
            # Capture the desktop composition in the application bounds.
            # A window-only Qt grab omits the native mpv swap chain.
            from PIL import ImageGrab
            win.raise_()
            QTest.qWait(150)
            def capture():
                left, top, right, bottom = bounds(viewport)
                picture = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
                # Locate the bars independently of native coordinates. A stationary
                # native child can cover controls while its own HWND bounds pass.
                offset = host.mapTo(viewport, QPoint())
                scale = host.devicePixelRatioF()
                x, y = round(offset.x() * scale), round(offset.y() * scale)
                w, h = round(host.width() * scale), round(host.height() * scale)
                for py in range(0, picture.height, 9):
                    for px in range(0, picture.width, 9):
                        color = picture.getpixel((px, py))
                        if max(color) - min(color) > 180:
                            assert x-2 <= px <= x+w+2 and y-2 <= py <= y+h+2, (px, py, x, y, w, h)
                return picture

            picture = capture()
            # The generated test signal has saturated bars, absent in the dark theme.
            assert sum(max(c)-min(c) > 180 for c in picture.resize((80, 50)).get_flattened_data()) > 120
            picture.save(out / f'preview-{i}.png')
            # Force overflow even on displays where the full card normally fits.
            ws.preview_scroll.widget().setMinimumHeight(ws.preview_scroll.height() + 230)
            QTest.qWait(100)
            assert scroll.maximum() > 0
            scroll.setValue(scroll.maximum())
            QTest.qWait(200)
            capture().save(out / f'scrolled-{i}.png')
            scroll.setValue(0)
            QTest.qWait(100)
            timer.stop()
            page._close_export_workspace()
            QTest.qWait(200)
            assert video.parentWidget() is page.video_overlay_host
            assert page.video_overlay_host._video_canvas is video
        assert samples and any(row[4] for row in samples)
        for qt, frame, native, parent, *_ in samples:
            assert qt == frame and native == parent, (qt, frame, native, parent)
        print('PASS', len(samples), 'samples, DPR', win.devicePixelRatioF(), flush=True)
    finally:
        timer.stop()
        (out / 'frames.json').write_text(json.dumps(stepped))
        (out / 'geometry.json').write_text(json.dumps(samples))
        win.close()
        QTest.qWait(150)


if __name__ == '__main__':
    main()
