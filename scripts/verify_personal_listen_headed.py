"""Windows pixel check for Listen Check, personal settings and withdrawal on a private desktop.

Run with --output <new directory under tmp>. The synthetic captions, sample store and tone
are local to this run. An in-memory playback sink replaces the speakers, not the source checks.
"""
import argparse
import json
import os
from pathlib import Path
import sys

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))


def audit(output):
    from twobyteasr.test_isolation import install_pytest_network_guard, require_isolated_paths
    require_isolated_paths('personal-listen')
    install_pytest_network_guard()
    from PIL import ImageChops
    from PySide6.QtCore import QPoint, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    from capture_process_window import print_window, visible_windows
    from tests.test_adaptive_ui import wait
    from tests.test_listen_check_ui import enter, go, settle, text
    from tests.test_listen_clip import _FakeCuePlayer, _identity, _tone
    from tests.test_listen_personal_flow import correction_project, teach
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.glossary import adaptive_ui, listen_learning
    from twobyteasr.glossary.adaptive_service import Engine
    from twobyteasr.playback.listen_clip import ListenPlayer
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio import listen_check_ui, listen_check_widgets
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'windows'
    apply_application_theme(app, 'warm')
    data = Path(os.environ['TWOBYTEASR_TEST_ROOT'])
    sink = _FakeCuePlayer()
    listen_check_ui.make_player = lambda parent: ListenPlayer(parent, player=sink)
    worker = Engine()
    adaptive_ui.engine = lambda: worker
    receipts = dict(platform=app.platformName(), audio='synthetic WAV, in-memory output', screenshots={})

    def capture(window, name, region=None):
        assert QTest.qWaitForWindowExposed(window, 3000)
        settle(240)
        hwnd = int(window.winId())
        bounds = dict(visible_windows({os.getpid()}))[hwnd]
        image = print_window(hwnd, bounds)
        assert image.getcolors(48) is None, 'blank window'
        image.save(output / f'{name}.png')
        entry = receipts['screenshots'][name] = dict(hwnd=hwnd, size=image.size)
        if region is None:
            return image
        assert region.isVisible()
        pt = region.mapToGlobal(QPoint(0, 0))
        scale = window.devicePixelRatioF()
        x, y = round(pt.x()*scale)-bounds[0], round(pt.y()*scale)-bounds[1]
        box = (x, y, x+round(region.width()*scale), y+round(region.height()*scale))
        entry['bounds'] = box
        assert x >= 0 and y >= 0 and box[2] <= image.width and box[3] <= image.height
        pixels = image.crop(box)
        pixels.save(output / f'{name}-region.png')
        return pixels

    def confirm(widget, answer, name=None):
        seen = []

        def respond():
            modal = app.activeModalWidget()
            if isinstance(modal, QMessageBox):
                seen.append(modal.text())
                try:
                    if name:
                        capture(modal, name)
                finally:
                    modal.button(answer).click()

        QTimer.singleShot(150, respond)
        widget.click()
        assert seen
        return seen[0]

    def memory():
        dialog = adaptive_ui.open_memory(page)
        wait(dialog)
        dialog.tabs.setCurrentWidget(dialog.personal)
        settle(160)
        return dialog

    page = SubtitleStudioPage()
    page.video.load = lambda *args, **kwargs: None
    page._generate_waveform = lambda *args, **kwargs: None
    page.resize(1640, 990)
    page.show()
    try:
        for n in range(1, 4):
            teach(n)
        project = correction_project()
        path = _tone(data/'source.wav', [(8, 440)])
        project.media.path = path
        project.generation_metadata['media_identity'] = _identity(path)
        page.open_project(save_project(project, data/'fixture.2byteproj'))
        settle(300)
        dialog = memory()
        panel = dialog.personal
        boxes = panel.switches
        keys = ('recommend_from_edits', 'use_streamer', 'keep_audio', 'auto_apply')
        assert all(boxes[k].isEnabled() and not boxes[k].isChecked() for k in keys)
        before = capture(dialog, '01-default', panel)
        confirm(boxes['auto_apply'], QMessageBox.No, '02-consent')
        assert not boxes['auto_apply'].isChecked() and boxes['suggestions_only'].isChecked()
        for key in keys[:-1]:
            QTest.mouseClick(boxes[key], Qt.LeftButton, pos=QPoint(9, boxes[key].height()//2))
        confirm(boxes['auto_apply'], QMessageBox.Yes)
        panel.save.click()
        assert all(listen_learning.settings()[key] for key in keys)
        after = capture(dialog, '03-enabled', panel)
        for key in keys:
            box = boxes[key]
            pt = box.mapTo(panel, QPoint(0, 0))
            r = (pt.x(), pt.y(), pt.x()+box.width(), pt.y()+box.height())
            delta = ImageChops.difference(before.crop(r), after.crop(r)).convert('L')
            changed = sum(delta.histogram()[20:])
            assert changed > 20, (key, changed)
            receipts[key] = changed
        dialog.close()
        settle(130)
        control, _ = enter(page)
        control.set_option('auto_next', False)
        control.set_option('auto_play', False)
        item = go(control, 'c0', heard=False)
        assert control.panel.listener_notice.isVisible() and 'SenseVoiceSmall' in control.panel.listener_notice.text()
        capture(page, '04-missing-listener', control.panel.listener_notice)
        assert control.strip.apply_after_play.isVisible()
        control.strip.apply_after_play.click()
        assert control._pending_apply
        sink.start_output()
        sink.finish()
        settle(120)
        assert text(page, 'c0') == '今天去白银之城'
        assert len(listen_learning.samples()) == 3
        capture(page, '05-applied', control.strip)
        page.undo_stack.undo()
        settle(110)
        assert text(page, 'c0') == '今天去白银之成'
        control.set_filter('open')
        item = go(control, 'c1', heard=False)
        assert control.play()
        sink.start_output()
        sink.finish()
        settle(50)
        control.strip.buttons['keep_spoken'].click()
        assert listen_learning.stats()['audio']['clips'] == 1
        control.set_filter('done')
        assert control.items.counts()['learned'] == 1
        receipts['learned'] = listen_check_widgets.state_text(control.current_item())[0]
        first = capture(page, '06-learned', control.panel.view)
        dialog = memory()
        dialog.personal.undo.click()
        capture(dialog, '07-withdrawn')
        dialog.close()
        settle(150)
        assert control.items.counts()['learned'] == 0
        receipts['withdrawn'] = listen_check_widgets.state_text(control.current_item())[0]
        second = capture(page, '08-unlearned', control.panel.view)
        assert '已学习' in receipts['learned'] and '未学习' in receipts['withdrawn']
        assert ImageChops.difference(first, second).getbbox()
        page._set_listen_mode(False)
        settle(100)
        page.cue_controller.set_text('c1', '我们回区吧')
        page.cue_controller.commit_manual_term_learning('c1')
        settle(180)
        capture(page, '09-recommendation', page._listen_offer)
        assert len(listen_learning.samples(usable=True)) == 3
        (output/'verified.json').write_text(json.dumps(receipts, ensure_ascii=False, indent=2), encoding='utf8')
    finally:
        if getattr(page, '_adaptive_memory_dialog', None):
            page._adaptive_memory_dialog.close()
        page.close_page()
        page.close()
        worker.close()
        listen_learning.shutdown()
        settle(80)


def main():
    from isolated_windows_desktop import run_on_desktop
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        parser.error('Choose a new output folder under tmp')
    if args.child:
        if Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve() != output/'isolated':
            parser.error('Unexpected data root')
        audit(output)
        return 0
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(output/'isolated'), QT_QPA_PLATFORM='windows',
               QT_SCALE_FACTOR='1', QT_ENABLE_HIGHDPI_SCALING='0')
    return run_on_desktop([sys.executable, '-X', 'utf8', __file__, '--output', output, '--child'],
                          cwd=TREE, env=env, output=output, timeout=160)


if __name__ == '__main__':
    raise SystemExit(main())
