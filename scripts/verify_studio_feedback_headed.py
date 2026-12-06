"""Exercise a loaded Studio window with native Qt input on Cocoa or Windows.
Run with the development Python and --output pointing to a QA directory.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
import wave

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QNativeGestureEvent, QPointingDevice
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def test_hosted_workbench(tmp_path):
    import subtitle_core
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.subtitle_rules.punctuation_style import MODE_NONE, state_value
    app = QApplication.instance() or QApplication([])
    assert app.platformName() in {'cocoa', 'windows'}, app.platformName()
    apply_application_theme(app)
    clip = tmp_path / 'sample.wav'
    with wave.open(str(clip), 'wb') as f:
        f.setparams((1, 2, 16000, 0, 'NONE', ''))
        f.writeframes(b'\x00\x00' * 16000 * 3)
    project = SubtitleProject(StudioMedia(str(clip), duration_ms=3000),
                              cues=[StudioCue('one', 150, 1300, '这是，字幕。', 'S00'),
                                    StudioCue('two', 1500, 2400, '第二句，12:30！', 'S01')],
                              speakers=[StudioSpeaker('S00', 'S00'), StudioSpeaker('S01', 'S01')])
    project.studio_state['punctuation'] = state_value(MODE_NONE)
    path = save_project(project, tmp_path / 'sample.2byteproj')
    win = MainWindow([], subtitle_core, object(), None)
    output = Path(os.environ['STUDIO_FEEDBACK_SCREENSHOTS'])
    output.mkdir(parents=True, exist_ok=True)
    win.show()
    try:
        win.setFixedSize(1280, 800)
        win._open_subtitle_studio(str(path))
        for _ in range(260):
            QTest.qWait(100)
            page = win.built_page('studio')
            if page is not None and page.project and page.timeline.isVisible():
                first = page.cue_more_button
                if win.childAt(first.mapTo(win, first.rect().center())) is first:
                    break
        assert page is not None and page.project and page.timeline.isVisible()
        first = page.cue_more_button
        assert win.childAt(first.mapTo(win, first.rect().center())) is first, 'editor still covered'
        def click(button):
            QTest.mouseClick(win.windowHandle(), Qt.LeftButton, pos=button.mapTo(win, button.rect().center()))

        rows = []
        for width, height in ((1280, 800), (1440, 900)):
            win.setFixedSize(width, height)
            QTest.qWait(300)
            bar = page._timeline_command_bar
            slider = page.timeline_zoom_slider
            center = slider.mapTo(win, slider.rect().center())
            row = dict(width=win.width(), height=win.height(), bar_width=bar.width(),
                       visible=slider.isVisible(), group_hidden=slider.parentWidget().isHidden(),
                       hit=win.childAt(center) is slider)
            rows.append(row)
            print('live', json.dumps(row), flush=True)
            assert (win.width(), win.height()) == (width, height)
            assert bar.grab().save(str(output / f'bar-{width}.png'))
            assert win.grab().save(str(output / f'editor-{width}.png'))
            assert row['visible'] and row['hit']
            for button in (page.timeline_zoom_out_button, page.timeline_zoom_in_button, page.timeline_fit_button):
                assert win.childAt(button.mapTo(win, button.rect().center())) is button
            click(page.timeline_fit_button)
            fit = page.timeline.visible_duration_ms
            click(page.timeline_zoom_in_button)
            assert page.timeline.visible_duration_ms < fit
            click(page.timeline_zoom_out_button)
            assert abs(page.timeline.visible_duration_ms - fit) <= 1
            from PySide6.QtWidgets import QStyle, QStyleOptionSlider
            option = QStyleOptionSlider()
            slider.initStyleOption(option)
            handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider).center()
            target = slider.mapTo(win, QPoint(slider.width()-7, handle.y()))
            QTest.mousePress(win.windowHandle(), Qt.LeftButton, pos=slider.mapTo(win, handle))
            QTest.mouseMove(win.windowHandle(), target)
            QTest.mouseRelease(win.windowHandle(), Qt.LeftButton, pos=target)
            assert page.timeline.visible_duration_ms < fit
            click(page.timeline_fit_button)
            point = QPointF(page.timeline.TRACK_HEADER_WIDTH + 120, 60)
            gesture = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(),
                                          2, point, point, point, .30, QPointF())
            QApplication.sendEvent(page.timeline, gesture)
            assert gesture.isAccepted() and page.timeline.visible_duration_ms < fit
        if not page.cue_list_more_button.isVisible():
            page.cue_list_toggle_button.click()
            QTest.qWait(350)
        for button in (page.workspace_more_button, page.cue_more_button, page.timeline_options_button,
                       page.secondary_group_button, page.timeline_add_track_button, page.cue_list_more_button,
                       page.cue_ai_button, page.bilingual_toggle_button):
            click(button)
            QTest.qWait(180)
            menu = button.menu()
            assert menu.isVisible() and menu.actions(), button.toolTip()
            QTest.keyClick(menu.windowHandle(), Qt.Key_Escape)
            assert not menu.isVisible()
        punctuation = page.punctuation_button
        if punctuation.isVisible():
            click(punctuation)
        else:
            click(page.workspace_more_button)
            overflow = page.workspace_more_button.menu()
            item = next(a for a in overflow.actions() if a.menu() is punctuation.menu())
            QTest.mouseMove(overflow.windowHandle(), overflow.actionGeometry(item).center())
            QTest.qWait(400)
        assert punctuation.menu().isVisible() and page.punctuation_mode_actions[MODE_NONE].isChecked()
        QTest.keyClick(punctuation.menu().windowHandle(), Qt.Key_Escape)
        if page.workspace_more_button.menu().isVisible():
            QTest.keyClick(page.workspace_more_button.menu().windowHandle(), Qt.Key_Escape)
        button = page.cue_more_button
        click(button)
        menu = button.menu()
        action = next(a for a in menu.actions() if a.menu())
        QTest.mouseMove(menu.windowHandle(), menu.actionGeometry(action).center())
        QTest.qWait(420)
        assert menu.isVisible() and action.menu().isVisible()
        assert menu.grab().save(str(output/'menu.png'))
        QTest.keyClick(action.menu().windowHandle(), Qt.Key_Escape)
        QTest.mouseClick(menu.windowHandle(), Qt.LeftButton, pos=menu.mapFromGlobal(button.mapToGlobal(button.rect().center())))
        assert not menu.isVisible()
        click(page.timeline_options_button)
        menu = page.timeline_options_button.menu()
        action = next(a for a in menu.actions() if a.text() == page.snap_toggle.accessibleName())
        checked = page.snap_toggle.isChecked()
        QTest.mouseClick(menu.windowHandle(), Qt.LeftButton, pos=menu.actionGeometry(action).center())
        assert page.snap_toggle.isChecked() != checked and not menu.isVisible()
        from twobyteasr.exports.studio_export_ui import SubtitleExportDialog
        dialog = SubtitleExportDialog(page.project, path, parent=win, export_on_accept=True)
        dialog.show()
        dialog.format_checks['srt'].setChecked(True)
        dialog.format_checks['txt'].setChecked(True)
        dialog.text_options.labels.setChecked(True)
        assert dialog.text_options.plain.isChecked()
        expected = '说话人 1：这是 字幕\n说话人 2：第二句 12:30'
        assert dialog.text_options.preview.text() == expected
        QTest.qWait(100)
        assert dialog.grab().save(str(output / 'export-preview.png'))
        QTest.mouseClick(dialog.export_button, Qt.LeftButton)
        for _ in range(100):
            QTest.qWait(100)
            if dialog.artifacts:
                break
        txt = next(a for a in dialog.artifacts if a.format == 'txt')
        assert txt.labeled_txt and txt.path.read_text(encoding='utf8') == expected + '\n'
        assert '这是 字幕' in next(a.path for a in dialog.artifacts if a.format == 'srt').read_text(encoding='utf8')
        (output / '合并示例.txt').write_bytes(txt.path.read_bytes())
        dialog.accept()
        (output / 'geometry.json').write_text(json.dumps(rows), encoding='utf8')
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    repo = Path(__file__).resolve().parents[1]
    platform = {'darwin': 'cocoa', 'win32': 'windows'}.get(sys.platform)
    if platform is None:
        parser.error('This check requires a logged-in macOS or Windows desktop.')
    # pytest installs the repository's isolated user-data boundary before
    # constructing any widgets. All test state stays below a tmp directory.
    env = dict(os.environ, QT_QPA_PLATFORM=platform, STUDIO_FEEDBACK_SCREENSHOTS=str(output),
               TWOBYTEASR_TEST_ROOT=str(output / 'tmp' / 'user'), PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run([sys.executable, '-B', '-m', 'pytest', '-p', 'no:cacheprovider', '-p',
                             'tests.conftest', '-q', '-s', __file__], cwd=repo, env=env, timeout=90)
    sys.exit(result.returncode)
