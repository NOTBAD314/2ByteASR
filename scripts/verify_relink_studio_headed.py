"""Verify Studio's rebind, waveform and Undo at a real Windows mpv window."""
import faulthandler
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from tests.test_wave3_relink_and_renderer import media_pair, project_for, probe_media_identity
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.rendering.advanced_renderer import project_requires_advanced


def wait(check):
    deadline = monotonic() + 12
    while monotonic() < deadline:
        QTest.qWait(35)
        if check():
            return
    raise AssertionError(check.__name__)


def main(root):
    faulthandler.dump_traceback_later(65, exit=True)
    root.mkdir(parents=True, exist_ok=True)
    short, long = media_pair(root)
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'windows'
    page = SubtitleStudioPage()
    page.resize(1480, 900)
    page.show()
    try:
        original = project_for(short)
        page.open_project(save_project(original, root/'short.2byteproj'))
        wait(lambda: page.video.controller and page.video._media_attached)
        p = page.project
        availability = page.media_availability
        def inspect(path, duration, red):
            def playing_source():
                controller = page.video.controller
                try:
                    return controller and Path(controller.get_property('path') or '') == path
                except RuntimeError:
                    return False
            try:
                wait(playing_source)
            except AssertionError:
                print("rebind mismatch", page.video.controller.get_property("path"), page.video._media_path,
                      page._active_video_preview_source_path, page.timeline.playhead_ms,
                      page._multitrack_preview_target(page.timeline.playhead_ms), flush=True)
                raise
            wait(lambda: page.timeline.waveform_cache_for_source(str(path)) is not None)
            assert p.media.duration_ms == duration and page.timeline._project_duration_ms == duration
            shot = root / (path.stem + '-mpv.png')
            def picture():
                try:
                    page.video.controller.screenshot_to_file(shot, mode='video')
                except RuntimeError:
                    return False
                image = QImage(str(shot))
                if image.isNull():
                    return False
                rgb = image.pixelColor(10, 10)
                return (rgb.red() > 200 and rgb.blue() < 50) if red else (rgb.blue() > 200 and rgb.red() < 50)
            wait(picture)
            print(path.name, duration, 'mpv picture and waveform verified', flush=True)
        inspect(short, 1000, False)
        identity = probe_media_identity(long)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            availability.apply_relink(p, p.media_pool[0].asset_id, str(short), availability.relink_generation,
                                      dict(status='available', path=str(long), identity=identity))
        inspect(long, 2000, True)
        page.activateWindow()
        page.timeline.setFocus()
        page.raise_()
        QTest.qWaitForWindowActive(page, 1500)
        QTest.qWait(100)
        undo_index = page.undo_stack.index()
        QTest.keyClick(page.timeline, Qt.Key_Z, Qt.ControlModifier)
        QTest.qWait(200)
        assert page.undo_stack.index() == undo_index - 1
        inspect(short, 1000, False)
        style = p.styles[0]
        recipe = page._style_recipe_for_style(style, None)
        p.style_recipes[p.cues[0].style_id] = recipe
        assert not project_requires_advanced(p), recipe
        page.grab().save(str(root/'studio.png'))
        print('Studio controls native and keyboard Undo verified', flush=True)
    finally:
        page.close_page()
        page.close()


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
