"""Real-window pictures of menus, open lists and controls in several themes (2026-12-23).

User: the home page looks designed, then the workbench shows default white dropdowns and menus. This opens
a workbench page from ``--source`` (this tree, or an untouched one for the "before" pictures) on a private
desktop at 175 %, and keeps, per theme, the window with each popup laid where it stands: 「音频处理」, 「标点」,
the playback speed list, the menu of a caption on the timeline, a menu of two-line commands with the
keyboard on a row, a dialog with one of each control, and a long English menu taller than the screen.

  python -X utf8 scripts/verify_control_look_headed.py --output tmp/control-look --name after --theme matcha,taro,plum
"""
from pathlib import Path
import argparse
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]


def make_media(path):
    import subprocess
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(ROOT/'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'testsrc2=size=640x360:rate=24:duration=6', '-f', 'lavfi', '-i',
                        'sine=frequency=330:sample_rate=48000:duration=6', '-c:v', 'libx264', '-preset', 'ultrafast',
                        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(path)], check=True, timeout=20,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    return path


def run_window(output, name, themes, media, brief):
    import time
    from PySide6.QtCore import QPoint, QRect, Qt, QTimer
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QGridLayout, QLineEdit,
                                   QPushButton, QSpinBox)
    from twobyteasr.design.presentation import button_role
    from twobyteasr.design.studio_theme import apply_secondary_surface_theme, create_studio_menu
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    started = time.monotonic()
    app = QApplication.instance() or QApplication([])
    result = dict(name=name, popups={}, errors=[])

    def wait(ready, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not ready():
            QTest.qWait(25)
        return bool(ready())

    def keep(label, popup, anchor, window):
        first = popup.grab().toImage()            # before the event loop turned: what the first frame shows
        QTest.qWait(60)
        shown = popup.grab().toImage()
        ratio = shown.devicePixelRatio()
        base = window.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        base.setDevicePixelRatio(1); shown.setDevicePixelRatio(1)
        spot = popup.mapToGlobal(QPoint(0, 0)) - window.mapToGlobal(QPoint(0, 0))
        at = QPoint(round(spot.x()*ratio), round(spot.y()*ratio))
        bounds = base.rect().united(QRect(at, shown.size()))
        picture = QImage(bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
        picture.fill(0xff808080)
        painter = QPainter(picture)
        painter.drawImage(-bounds.topLeft(), base)
        painter.drawImage(at - bounds.topLeft(), shown)
        painter.end()
        corner = anchor.mapTo(window, QPoint(0, 0)) if anchor is not None else spot
        size = anchor.size() if anchor is not None else popup.size()
        area = QRect(at, shown.size()).united(QRect(QPoint(round(corner.x()*ratio), round(corner.y()*ratio)), size*ratio))
        area.translate(-bounds.topLeft())
        picture.copy(area.adjusted(-70, -40, 70, 40).intersected(picture.rect())).save(str(output/f'{name}-{label}.png'))
        spot = (shown.width()//2, round(4*ratio))
        screen = popup.screen().geometry()          # Windows menus may stand over the taskbar
        result['popups'][label] = dict(sheet=shown.pixelColor(*spot).name(), first_frame=first.pixelColor(*spot).name(),
            size=[popup.width(), popup.height()], on_screen=screen.contains(popup.frameGeometry()), screen=[screen.width(), screen.height()])

    project = SubtitleProject(media=StudioMedia(str(media), media.name, 6_000, 'main', width=640, height=360),
        cues=[StudioCue('a', 0, 2500, '标点和音频菜单，换上主题颜色'), StudioCue('b', 2700, 5200, '第二句')])
    path = save_project(project, output/f'{name}.2byteproj')
    apply_theme(themes[0], app)
    page = SubtitleStudioPage()
    page.resize(1500, 900)
    page.show()
    ready = []
    page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
    if not wait(lambda: ready and page.project is not None, 20):
        raise RuntimeError('the project did not open')
    page.video.set_paused(True)
    QTest.qWait(300)
    result['ready_s'] = round(time.monotonic() - started, 1)
    window = page.window()

    def controls():
        dialog = QDialog(page)
        dialog.setWindowTitle('controls')
        grid = QGridLayout(dialog)
        for row, enabled in enumerate((True, False)):
            box = QComboBox(); box.addItems(['自动选择', '云端', '本机'])
            words = QLineEdit('一行文字'); number = QSpinBox(); number.setValue(12)
            for column, item in enumerate((box, words, number, QCheckBox('开着'), QPushButton('取消'))):
                item.setEnabled(enabled); grid.addWidget(item, row, column)
            for column, (words_, role) in enumerate((('保存设置', 'primary'), ('重新测试', 'secondary'), ('删除', 'danger')), 5):
                button = QPushButton(words_); button_role(button, role); button.setEnabled(enabled); grid.addWidget(button, row, column)
        apply_secondary_surface_theme(dialog)
        return dialog

    for theme in themes:
        apply_theme(theme, app)
        QTest.qWait(150)
        page.raise_()
        for label, button in (('audio', getattr(page, 'audio_process_button', None)), ('punctuation', page.punctuation_button)):
            if button is None:
                from twobyteasr.studio.toolbar_audio_buttons import AudioProcessButton
                button = page.findChild(AudioProcessButton)
            menu = button.menu()
            at = button if button.isVisible() else page.speed_box
            menu.popup(at.mapToGlobal(QPoint(0, at.height())))
            if label == 'punctuation':
                QTest.keyClick(menu, Qt.Key.Key_Down); QTest.keyClick(menu, Qt.Key.Key_Down)
            keep(f'{theme}-{label}', menu, at, window)
            menu.close()
        page.speed_box.showPopup()
        keep(f'{theme}-speed', page.speed_box.view().window(), page.speed_box, window)
        page.speed_box.hidePopup()

        def timeline():
            menu = app.activePopupWidget()
            try:
                QTest.keyClick(menu, Qt.Key.Key_Down)
                keep(f'{theme}-timeline', menu, None, window)
            finally:
                menu.close()
        QTimer.singleShot(60, timeline)
        page._show_timeline_menu('a', page.timeline.mapToGlobal(QPoint(260, 60)))
        if brief and theme != themes[0]:
            continue
        from twobyteasr.design.rich_menu import add_header, add_rich
        from twobyteasr.studio.studio_widgets import _icon
        rich = create_studio_menu(page)
        add_header(rich, 'AI')
        add_rich(rich, _icon('fa5s.broom'), 'Remove filler words, repeats and stray punctuation', 'You confirm every change before it is applied', None)
        add_rich(rich, _icon('fa5s.language'), 'フィラーと重複を取り除いて句読点を整える', '一つずつ確認してから反映します', None)
        rich.addSeparator(); rich.addAction(_icon('fa5s.cut'), 'Split here'); rich.addAction('Not now').setEnabled(False)
        rich.popup(window.mapToGlobal(QPoint(300, 200)))
        QTest.keyClick(rich, Qt.Key.Key_Down)
        keep(f'{theme}-rich', rich, None, window)
        rich.close()
        dialog = controls()
        dialog.show(); QTest.qWait(120)
        dialog.grab().save(str(output/f'{name}-{theme}-controls.png'))
        dialog.close()
    long = create_studio_menu(page)
    for index in range(60):
        long.addAction(f'{index + 1:02d}  Copy every caption attribute from this clip to the selected clips')
    long.popup(window.mapToGlobal(QPoint(300, 100)))
    keep(f'{themes[-1]}-long', long, None, window)
    long.close()
    result['seconds'] = round(time.monotonic() - started, 1)
    result['passed'] = all(row['on_screen'] and row['sheet'] == row['first_frame'] for row in result['popups'].values())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--name', default='after')
    parser.add_argument('--theme', default='matcha,taro,plum')
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--brief', action='store_true', help='the two extra pictures in the first theme only')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        parser.error('--output must be under a tmp folder')
    output.mkdir(parents=True, exist_ok=True)
    if args.child:
        import faulthandler
        faulthandler.enable(open(output/f'{args.name}-fault.log', 'w', encoding='utf-8'), all_threads=True)
        sys.path[0] = str(args.source.resolve())
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, args.name, args.theme.split(','), make_media(output/'media.mp4'), args.brief)
        except BaseException as error:  # noqa: BLE001 - written to the result, then the process ends
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output/f'{args.name}.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), 0 if result.get('passed') else 1)
    from isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1.75', PYTHONUTF8='1',
               TWOBYTEASR_TEST_ROOT=str(output/f'{args.name}-data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(output), '--name',
                           args.name, '--theme', args.theme, '--source', str(args.source), '--child', *(['--brief'] if args.brief else [])],
                          cwd=args.source, env=env, output=output/f'{args.name}-process', timeout=60)
    print((output/f'{args.name}.json').read_text('utf-8') if (output/f'{args.name}.json').exists() else 'No result')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
