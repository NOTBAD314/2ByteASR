"""Check the real Studio title row and review dialogs on a private Windows desktop."""
import argparse
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))


def audit(output, theme_key, language):
    from twobyteasr.test_isolation import require_isolated_paths, install_pytest_network_guard
    require_isolated_paths('studio-choices')
    install_pytest_network_guard()
    from PIL import ImageChops
    from PySide6.QtCore import QPoint, QRect, QTimer, Qt
    from PySide6.QtGui import QColor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QAbstractButton, QInputDialog, QLabel
    from capture_process_window import print_window, visible_windows
    from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.i18n import save_language
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.karaoke_editor_ui import open_karaoke_editor
    from twobyteasr.studio.language_recovery_dialog import show_candidates
    from twobyteasr.studio.onscreen_text_ui import OnscreenTextDialog
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'windows'
    save_language(language)
    theme = apply_application_theme(app, theme_key)
    accent = QColor(theme.accent).getRgb()[:3]
    report = dict(theme=theme_key, language=language, light=theme.is_light, accent=accent,
                  platform=app.platformName(), capture='PrintWindow', captures={}, choices={})

    def save():
        (output / 'verified.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf8')

    def capture(window, name):
        assert QTest.qWaitForWindowExposed(window, 3000)
        QTest.qWait(140)
        hwnd = int(window.winId())
        bounds = dict(visible_windows({os.getpid()}))[hwnd]
        image = print_window(hwnd, bounds).convert('RGB')
        assert image.getcolors(48) is None
        image.save(output / (name + '.png'))
        report['captures'][name] = dict(hwnd=hwnd, size=image.size)
        save()

        def crop(widget):
            position = widget.mapToGlobal(QPoint())
            scale = window.devicePixelRatioF()
            x, y = round(position.x() * scale) - bounds[0], round(position.y() * scale) - bounds[1]
            area = (x, y, x + round(widget.width() * scale), y + round(widget.height() * scale))
            assert area[0] >= 0 and area[1] >= 0 and area[2] <= image.width and area[3] <= image.height, area
            return image.crop(area)
        return crop

    def title_row():
        bar = page.studio_toolbar
        assert page.width() == 1640 and bar.isVisible()
        crop = capture(page, 'studio-1640')
        assert report['captures']['studio-1640']['size'][0] == 1640 and crop(bar).width == 1640
        crop(bar).save(output / 'title-row.png')
        controls = [page.filename, page.save_state] + bar.findChildren(QAbstractButton)
        visible = [widget for widget in controls if widget.isVisibleTo(bar)]
        assert all(control in visible for control in [page.filename, page.save_state, page.studio_close_button,
                                                       page.studio_minimize_button, page.studio_maximize_button])
        regions = [QRect(control.mapTo(bar, QPoint()), control.size()) for control in visible]
        report['title'] = dict(width=page.width(), toolbar=bar.rect().getRect(), controls=[
            dict(name=widget.objectName(), label=widget.text() or widget.toolTip(), area=rect.getRect())
            for widget, rect in zip(visible, regions)])
        save()
        assert all(bar.rect().contains(rect) and not rect.isEmpty() for rect in regions)
        for left, right in itertools.combinations(regions, 2):
            assert not left.intersects(right), (left, right)

    def check_choice(dialog, control, model, name):
        dialog.show()
        QTest.qWait(300)
        assert len(control.buttons) == model.count()
        samples = []
        for index, button in enumerate(control.buttons):
            assert button.isVisible() and not model.isVisible(), (name, model.isVisible(), control.width())
            if index:
                QTest.mouseClick(button, Qt.LeftButton)
                QTest.mouseMove(dialog, QPoint(6, 6))
            key = model.itemData(index)
            assert model.currentData() == key
            assert [b.isChecked() for b in control.buttons] == [b is button for b in control.buttons]
            if name == 'karaoke':
                assert dialog.timing['split'] == key
            shot = f'{name}-{key}'
            crop = capture(dialog, shot)
            track = crop(control)
            track.save(output / (shot + '-selection.png'))
            if samples:
                assert ImageChops.difference(samples[-1], track).getbbox()
            samples.append(track)
            hits = []
            for item in control.buttons:
                pixels = crop(item)
                count = pixels.width * pixels.height
                hits.append(round(sum(n for n, rgb in pixels.getcolors(count)
                                      if max(abs(x-y) for x, y in zip(rgb, accent)) <= 3) / count, 3))
            report['choices'][shot] = dict(selected=index, accent_fraction=hits)
            save()
            assert hits[index] > .45 and all(value < .1 for n, value in enumerate(hits) if n != index), hits
        dialog.reject()
        QTest.qWait(100)

    def sync_prompt():
        messages, problems = [], []

        def read():
            current = app.activeModalWidget()
            try:
                assert isinstance(current, QInputDialog)
                messages.append(current.labelText())
                capture(current, 'flv-sync')
            except Exception as error:
                problems.append(repr(error))
            finally:
                if current:
                    current.reject()

        QTimer.singleShot(160, read)
        page._av_sync_manual_correction()
        assert not problems and messages and '+100' in messages[0] and '-100' in messages[0], (problems, messages)
        report['sync'] = messages[0]
        save()

    def auditions():
        # Real dialog, clicks, rows and Qt timers. Observe the player commands
        # without outputting audio on the operator's speakers.
        calls = []
        page._seek = lambda seconds: calls.append(['seek', seconds])
        page.video.set_paused = lambda value: calls.append(['pause', value])
        region = dict(id='synthetic', start=0., end=8., status='observation', raw_rows=[
            dict(start=0., end=.6, text='第一段'), dict(start=2., end=4., text='第二段')])
        show_candidates(page, region, 'auto')
        dialog = page._language_candidate_dialog
        controls = page._language_candidate_controls
        listing = controls['rows']
        capture(dialog, 'review-first')
        QTest.mouseClick(controls['listen'], Qt.LeftButton)
        QTest.qWait(50)
        QTest.mouseClick(listing.viewport(), Qt.LeftButton, pos=listing.visualItemRect(listing.item(1)).center())
        QTest.mouseClick(controls['listen'], Qt.LeftButton)
        QTest.qWait(750)
        capture(dialog, 'review-second')
        assert calls == [['seek', 0.], ['pause', False], ['seek', 2.], ['pause', False]], calls
        assert page._language_audition.timer.isActive()
        QTest.qWait(1300)
        assert calls[-1] == ['pause', True] and len(calls) == 5, calls
        QTest.mouseClick(controls['listen'], Qt.LeftButton)
        dialog.reject()
        page.video.set_paused(False)
        after = list(calls)
        QTest.qWait(2100)
        assert calls == after
        show_candidates(page, region, 'auto')
        dialog = page._language_candidate_dialog
        original = page.project
        QTest.qWait(180)
        try:
            QTest.mouseClick(page._language_candidate_controls['listen'], Qt.LeftButton)
            page.project = SubtitleProject(StudioMedia('different.flv', duration_ms=8000))
            page.video.set_paused(False)
            playing = list(calls)
            QTest.qWait(750)
            assert calls == playing and page._language_audition is None, calls
            page._language_candidate_controls['listen'].click()
            assert calls == playing
            capture(dialog, 'review-project-changed')
        finally:
            dialog.reject()
            page.project = original
        report['auditions'] = dict(commands=calls, sink='instrumented seek and pause',
                                   old_timer_ignored=True, close_safe=True, project_change_safe=True)
        save()

    root = Path(os.environ['TWOBYTEASR_TEST_ROOT'])
    source = root / 'synthetic.flv'
    subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=8',
                    '-f', 'lavfi', '-i', 'sine=r=48000:d=8', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-c:a', 'aac', str(source)], check=True, timeout=20)
    project = SubtitleProject(StudioMedia(str(source), duration_ms=8000, width=320, height=180),
                              cues=[StudioCue('c0', 1000, 3500, 'きょうはいい天気')])
    project.validate()
    project.studio_state['project_name'] = '演示用长工程名称 ' + ('录播字幕工作台 ' * 8)
    page = SubtitleStudioPage()
    page.setWindowFlag(Qt.FramelessWindowHint, True)
    page.video.load = lambda *args, **kwargs: None
    page._generate_waveform = lambda *args, **kwargs: None
    page.resize(1640, 990)
    page.show()
    try:
        ready = []
        page.open_project(save_project(project, root / 'fixture.2byteproj'), on_ready=lambda *args: ready.append(True))
        for _ in range(200):
            QTest.qWait(60)
            if ready and page.project is not None:
                break
        assert page.project is not None and page.studio_export_button.isVisible(), (ready, page.save_state.text())
        QTest.qWait(650)
        title_row()
        check = OnscreenTextDialog(page)
        check_choice(check, check.plate_segments, check.plate, 'plate')
        editor = open_karaoke_editor(page, 'c0', exec_dialog=False)
        editor.resize(800, 370)
        check_choice(editor, editor.split_segments, editor.split, 'karaoke')
        sync_prompt()
        auditions()
        report['ok'] = True
        save()
    finally:
        page.close_page()
        page.close()
        QTest.qWait(100)


def main():
    from isolated_windows_desktop import run_on_desktop
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--theme', choices=['warm', 'plum'], required=True)
    parser.add_argument('--language', choices=['zh', 'en', 'ja'], default='zh')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        parser.error('Use a new output directory under tmp')
    if args.child:
        if Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve() != output / 'isolated':
            parser.error('Unexpected data root')
        audit(output, args.theme, args.language)
        return 0
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(output / 'isolated'), QT_QPA_PLATFORM='windows',
               QT_SCALE_FACTOR='1', QT_ENABLE_HIGHDPI_SCALING='0')
    return run_on_desktop([sys.executable, '-X', 'utf8', __file__, '--output', output, '--theme', args.theme,
                           '--language', args.language, '--child'], cwd=TREE, env=env, output=output, timeout=100)


if __name__ == '__main__':
    raise SystemExit(main())
