"""Bounded Windows source check: launch handoff, export-save and tool/preset pixels.

Uses a short generated video and an isolated profile.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic


def main():
    source = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(source))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--install-root', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    install_root = args.install_root.resolve()
    if not (output.is_relative_to(install_root / 'tmp') or
            output.is_relative_to(Path(tempfile.gettempdir()).resolve()) and
            'tmp' in (part.lower() for part in output.parts)):
        parser.error('use a tmp directory under the install root or the temporary directory')
    output.mkdir(parents=True, exist_ok=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output / 'profile'), QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_MPV=str(install_root / 'tools/mpv/mpv.exe'),
                      **{'2BYTEASR_INSTALL_ROOT': str(install_root)})
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    os.environ['TWOBYTEASR_LAUNCH_PICTURE'] = '1'
    from PySide6.QtCore import QSettings, QTimer, Qt
    from PySide6.QtGui import QColor, QFontMetrics, QUndoCommand
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(output / 'qsettings'))
    app = QApplication([])
    assert app.platformName() == 'windows'
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.app import launch_picture
    from twobyteasr.app.startup_window import StartupWindow, window_state
    apply_theme('grape', app)
    shell = launch_picture.show(app)
    assert shell is not None, 'real launch cover must be present'
    import subtitle_core
    from twobyteasr.app.ui import MainWindow, _app_font, _register_bundled_fonts
    _register_bundled_fonts()
    app.setFont(_app_font())
    window = MainWindow([], subtitle_core, object(), None)
    states = {}
    interactive = []

    def wait(predicate, timeout=12):
        deadline = monotonic() + timeout
        while not predicate() and monotonic() < deadline:
            QTest.qWait(20)
        assert predicate(), 'condition timed out'

    def healthy():
        state = window_state(window)
        return (state['visible'] and state.get('native_visible') and not state['minimized']
                and not state.get('native_minimized') and not state.get('native_cloaked'))

    def retire_after_slow_warmup(done):
        def finish():
            ctypes.windll.user32.ShowWindow(wintypes.HWND(int(window.winId())), 0)
            states['hidden_before_retirement'] = window_state(window)
            done('controlled_slow_warmup')
        # Exercise the former five-second validation cutoff.
        QTimer.singleShot(5500, window, finish)

    startup = StartupWindow(window, lambda: interactive.append(True), warmup=retire_after_slow_warmup)
    startup.present()
    wait(lambda: startup.cover_released and healthy(), timeout=10)
    QTest.qWait(300)
    states['after_cover_retired'] = window_state(window)
    assert interactive and not states['hidden_before_retirement']['native_visible']
    def cover_gone():
        from shiboken6 import isValid
        return not isValid(shell) or not shell.isVisible()
    wait(cover_gone, timeout=3)
    assert window.grab().save(str(output / 'startup.png'))
    # DWM cloaking is independent of Qt's visible flag.
    handle = wintypes.HWND(int(window.winId()))
    cloak = wintypes.DWORD(1)
    status = ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 13, ctypes.byref(cloak), ctypes.sizeof(cloak))
    assert status == 0, f'DWM cloak failed: {status}'
    states['cloaked'] = window_state(window)
    assert states['cloaked']['native_cloaked']
    startup.recovery_available = True
    startup._validate_native_visibility()
    wait(healthy, timeout=2)
    states['after_cloak_recovery'] = window_state(window)
    window.showMinimized()
    QTest.qWait(80)
    startup._validate_native_visibility()
    assert window.isMinimized(), 'explicit user minimization must be respected'
    window.showNormal()
    startup._end_startup_validation()

    media = output / 'fixture.mp4'
    subprocess.run([str(install_root / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-y',
                    '-f', 'lavfi', '-i', 'color=c=0x353142:s=640x360:r=24:d=2',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(media)], check=True, timeout=20)
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, load_project
    project = SubtitleProject(media=StudioMedia(str(media), duration_ms=2000, width=640, height=360),
        cues=[StudioCue('one', 100, 1800, '字幕工作台检查', 'S00')],
        speakers=[StudioSpeaker('S00', '主播')])
    target = save_project(project, output / 'fixture.2byteproj')
    window.resize(1440, 900)
    window._open_subtitle_studio(str(target))
    wait(lambda: window.built_page('studio') is not None
         and window.built_page('studio').project is not None
         and window.built_page('studio').timeline.isVisible())
    page = window.built_page('studio')
    wait(lambda: not getattr(page, '_opening_project', False))
    first_tool = page.context_tools.buttons[0]
    wait(lambda: first_tool.isVisible() and first_tool.isEnabled()
         and window.childAt(first_tool.mapTo(window, first_tool.rect().center())) is first_tool)
    from twobyteasr.caption_style.style_presets import StylePresetStore
    from twobyteasr.projects.studio_project import SubtitleStyle
    store = StylePresetStore()
    for key, label in [('bear', '北极熊正式'), ('rice', '大饭包 景'), ('rice2', '大饭包2'), ('ninai', '尼奈')]:
        store.upsert(SubtitleStyle(key, label))
    page._refresh_style_presets()
    visuals = {}
    for theme in ('grape', 'warm'):
        apply_theme(theme, app)
        QTest.qWait(300)
        selector = page.context_tools
        from twobyteasr.design.ui_theme import blend_hex, theme_definition
        palette = theme_definition(theme)
        track = QColor(blend_hex(palette.panel, palette.text, 0.07 if palette.is_light else 0.10))
        assert selector.geometry().left() == page.context_panel.contentsRect().left()
        assert selector.geometry().right() == page.context_panel.contentsRect().right()
        if selector.sizeHint().width() <= selector.width():
            assert max(b.geometry().top() for b in selector.buttons) < min(b.geometry().bottom() for b in selector.buttons)
        checks = []
        for index, button in enumerate(selector.buttons):
            QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton,
                             pos=button.mapTo(window, button.rect().center()))
            QTest.qWait(40)
            assert page.context_drawer.currentIndex() == index, (index, button.text(),
                button.isEnabled(), page.context_drawer.currentIndex())
            assert button.isVisible() and selector.rect().contains(button.geometry())
            assert button.width() >= QFontMetrics(button.font()).horizontalAdvance(button.text()) + 6
            checks.append(dict(text=button.text(), geometry=button.geometry().getRect()))
        image = selector.grab().toImage()
        for x in (0, image.width() - 1):
            for y in (0, image.height() - 1):
                assert image.pixelColor(x, y) == track
        parent_image = page.context_panel.grab().toImage()
        assert parent_image.save(str(output / f'panel-{theme}.png'))
        dpr = parent_image.devicePixelRatio()
        # Sample the centre of the first/last logical pixels. At fractional
        # DPR their outer boundaries can round into the neighboring widget.
        for x in (selector.x(), selector.geometry().right()):
            point = (int((x + .5) * dpr), int((selector.y() + .5) * dpr))
            color = parent_image.pixelColor(*point)
            assert color == track, (theme, point, selector.geometry().getRect(), dpr,
                                    color.name(), track.name())
        assert selector.grab().save(str(output / f'tools-{theme}.png'))
        page.context_drawer.setCurrentIndex(1)
        QTest.qWait(100)
        assert window.grab().save(str(output / f'editor-{theme}.png'))
        page._open_style_preset_manager()
        tree = page._style_preset_manager_tree
        tree.setCurrentItem(tree.topLevelItem(tree.topLevelItemCount() - 1))
        up = page._style_preset_manager.findChild(QPushButton, 'stylePresetMoveUp')
        QTest.mouseClick(up, Qt.MouseButton.LeftButton)
        QTest.qWait(150)
        order = list(StylePresetStore().all())
        assert [page.style_preset.itemData(i) for i in range(page.style_preset.count())] == order
        assert page._style_preset_manager.grab().save(str(output / f'presets-{theme}.png'))
        visuals[theme] = dict(tools=checks, preset_order=order)
        window._modal_host.hide_content()
        QTest.qWait(100)

    page.undo_stack.push(QUndoCommand('controlled export edit'))
    page.project.cues[0].text = '视频成功后自动保存'
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    # Keep the real entry and completion signal wiring; suppress only the OS notification.
    StudioExportWorkspace._notify_completed = lambda *_args: None
    page._open_render_dialog(skip_preflight=True)
    workspace = page.export_workspace
    assert workspace is not None
    workspace.directory.setText(str(output / 'export'))
    cpu = workspace.encoder.findData('libx264')
    if cpu >= 0:
        workspace.encoder.setCurrentIndex(cpu)
    workspace.export_button.click()
    wait(lambda: not workspace._running, timeout=40)
    assert workspace.pages.currentWidget() is workspace.success_page, workspace._last_failure
    assert workspace._success_output.is_file() and workspace._success_output != media
    wait(lambda: page.undo_stack.isClean() and not getattr(page, '_manual_save_in_progress', False))
    assert load_project(target).cues[0].text == '视频成功后自动保存'
    from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard
    assert ProjectDirtyGuard(page).confirm('关闭', choice_provider=lambda _: (_ for _ in ()).throw(
        AssertionError('unexpected unsaved prompt')))
    assert QApplication.activeModalWidget() is None
    assert window.grab().save(str(output / 'export-saved.png'))
    page._close_export_workspace()
    result = dict(native_states=states, visuals=visuals, export_formally_saved=True,
                  exported_video=str(workspace._success_output),
                  limitations='source windows; generated media, controlled slow warmup and native faults')
    (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    startup.shutdown()
    window.close()
    QTest.qWait(100)
    print(json.dumps(dict(passed=True, evidence=str(output)), ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
