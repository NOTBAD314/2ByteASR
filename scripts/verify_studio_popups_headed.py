"""Measure real Windows popup paint and geometry on isolated generated media."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tools', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=root)
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve()))
    output = args.output.resolve()
    if not output.is_relative_to(root / 'tmp'):
        parser.error('output must be under source/tmp')
    output.mkdir(parents=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output / 'profile'), QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_MPV=str(args.tools / 'mpv' / 'mpv.exe'),
                      **{'2BYTEASR_INSTALL_ROOT': str(args.tools.parent)})
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtCore import QObject, QEvent, QEventLoop, Qt, QTimer, QPoint, QRect
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    media = output / 'fixture.mp4'
    subprocess.run([str(args.tools / 'ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=640x360:rate=24:duration=8', '-f', 'lavfi', '-i',
                    'sine=frequency=440:sample_rate=48000:duration=8', '-c:v', 'libx264', '-pix_fmt',
                    'yuv420p', '-c:a', 'aac', '-shortest', str(media)], check=True, timeout=20)
    speakers = [StudioSpeaker(f'S{index}', f'S{index}') for index in range(26)]
    project = SubtitleProject(media=StudioMedia(str(media), duration_ms=8_000), speakers=speakers,
        cues=[StudioCue('first', 0, 7_000, '他看到她和它了', speaker_id='S0')] +
             [StudioCue(f'c{index}', 8_000 + index * 1500, 9_200 + index * 1500,
                        '字幕弹窗测试', speaker_id=speakers[index % len(speakers)].id) for index in range(14_000)])
    path = save_project(project, output / 'fixture.2byteproj')
    app = QApplication([])
    page = SubtitleStudioPage()
    page.resize(1440, 900)
    page.show()
    page.open_project(path)

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def wait(condition, seconds=12):
        deadline = perf_counter() + seconds
        while not condition() and perf_counter() < deadline:
            pump(20)
        assert condition(), 'condition timed out'

    result = {}

    class Probe(QObject):
        name = ''
        started = 0.
        widget = None
        shown = False

        def eventFilter(self, widget, event):
            if not self.name:
                return False
            if self.name == 'findReplaceDialog':
                if widget is not getattr(page, '_find_dialog', None):
                    return False
            elif widget.objectName() != self.name:
                return False
            elapsed = round((perf_counter() - self.started) * 1000, 2)
            record = result[self.name]
            kind = event.type()
            if kind == QEvent.Type.Show:
                self.widget = widget
                self.shown = True
                record['show_ms'] = elapsed
                record['show_geometry'] = widget.geometry().getRect()
            if self.shown and kind in (QEvent.Type.Move, QEvent.Type.Resize):
                record['geometry_events'].append([elapsed, kind.name, widget.geometry().getRect()])
            if self.shown and kind == QEvent.Type.Paint and 'paint_ms' not in record:
                record['paint_ms'] = elapsed
                record['paint_geometry'] = widget.geometry().getRect()
                if self.name in ('speakerManager', 'subtitleExportDialog'):
                    name = self.name
                    def capture_and_close():
                        try:
                            capture(widget, name)
                        finally:
                            widget.reject()
                    QTimer.singleShot(900, widget, capture_and_close)
            if self.shown and kind == QEvent.Type.Paint and self.name in ('speakerManager', 'subtitleExportDialog'):
                if getattr(widget, '_loading_setup', None) is None and getattr(widget, '_loading_board', None) is None:
                    record.setdefault('ready_paint_ms', elapsed)
            return False

    def capture(widget, name):
        pixmap = (page if name == 'findReplaceDialog' else widget).grab()
        if not pixmap.save(str(output / f'{name}.png')):
            print(f'Could not save screenshot: {name}', file=sys.stderr)

    probe = Probe()
    app.installEventFilter(probe)

    def measure(name, trigger, settle=400):
        result[name] = {'geometry_events': []}
        probe.name, probe.shown, probe.widget = name, False, None
        probe.started = perf_counter()
        trigger()
        pump(settle)
        assert 'paint_ms' in result[name], result
        probe.name = ''
        return probe.widget

    try:
        wait(lambda: page._readiness.ready and not page._readiness.active)
        wait(lambda: not page.video._seek_hold_active)
        pump(850)
        page.volume_slider.setValue(0)
        page._toggle_playback()
        wait(lambda: page.timeline.playhead_ms > 300 and not page.video._paused, 3)
        page.timeline.setFocus()
        before_e = page.timeline.playhead_ms
        editor = measure('captionEditorWindow', lambda: QTest.keyClick(page.timeline, Qt.Key.Key_E))
        result['captionEditorWindow']['playing_at_ms'] = before_e
        result['captionEditorWindow']['playing_before'] = True
        result['captionEditorWindow']['paused_after'] = page.video._paused
        capture(editor, 'captionEditorWindow')
        page._cancel_bound_caption_editor()
        measure('subtitleExportDialog', lambda: QTest.mouseClick(page.studio_export_button, Qt.MouseButton.LeftButton))
        measure('speakerManager', lambda: QTest.mouseClick(page.speaker_manager_button, Qt.MouseButton.LeftButton))
        result['findReplaceDialog'] = {'geometry_events': []}
        probe.name, probe.shown, probe.widget = 'findReplaceDialog', False, None
        probe.started = perf_counter()
        QTest.mouseClick(page.studio_find_replace_button, Qt.MouseButton.LeftButton)
        result['findReplaceDialog']['click_return_ms'] = round((perf_counter() - probe.started) * 1000, 2)
        pump(400)
        probe.name = ''
        find = page._find_dialog
        available = QRect(page.screen().availableGeometry())
        available.moveTopLeft(page.mapFromGlobal(available.topLeft()))
        result['findReplaceDialog'].update(panel=find.geometry().getRect(), workspace=page.rect().getRect(),
                                           available=page.rect().intersected(available).getRect())
        capture(find, 'findReplaceDialog')
        find.reject()
    finally:
        (output / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        page.close()


if __name__ == '__main__':
    main()
