"""Real-window check of the timeline track-height controls (12-10 feedback: the right-edge grips nobody understood).

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_track_height_headed.py ^
      --output <screenshots folder> --work <new local work folder>

A Studio page from source on a private desktop (the user's desktop and pointer are not touched), theme
cinema by default (``--theme``). Fixture: a generated 30 s film with sound on V1/A1 and a second copy on V2/A2, ten captions on
two speakers. The pointer is driven by Qt mouse events sent to the widget a real pointer would reach
there (``QWidget.childAt``), so a press on the right edge goes to the scroll bar exactly as it would
for a person. The cursor shape and tooltip are read back from the widget; screenshots are grabs of the
real window. Without the new controls (the old source) only the "before" steps run.
"""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FILM_MS = 30_000


def make_project(work):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    film = work / 'film.mp4'
    texts = ('大家好，欢迎回来', '今天我们看一下轨道高度', '拖动轨道下边缘就能调高', '双击边缘恢复默认',
             '工具栏也有轨道高度按钮', '可以一次调整所有视频轨', '音频轨也可以单独调', '字幕轨变高后字更大',
             '调好的高度跟着工程保存', '下次打开还是一样')
    cues = [StudioCue(f'c{i}', i * 2800 + 300, i * 2800 + 2500, text, speaker_id='S00' if i % 2 == 0 else 'S01')
            for i, text in enumerate(texts)]
    project = SubtitleProject(media=StudioMedia(str(film), film.name, FILM_MS, 'track-height-film', width=640, height=360),
                              cues=cues)
    project.validate()
    asset = project.media_pool[0]
    asset.video_metadata.update(has_video=True, width=640, height=360, fps=25)
    asset.audio_metadata.update(has_audio=True)
    SourceInsertCommand(project, SourceSelection(asset.asset_id, 0, FILM_MS, 'av'), 0, 'new', 'new').redo()
    project.validate()
    return save_project(project, work / 'project.2byteproj')


def run_window(output, work, theme='cinema'):
    import time
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.acceptance.blank_project_audit import _capture
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    apply_application_theme(app, theme)
    result = dict(passed=False, checks=[], screenshots=[], evidence={}, scope=(
        'Standalone Studio page from source on a private desktop, real window; generated film; pointer = Qt '
        'mouse events sent to the widget under the point (childAt), never the real cursor.'))

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def pump(seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(15)

    def wait(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(20)
        return bool(predicate())

    def shot_window(name):
        pump(.35)
        target = output / f'{name}.png'
        _capture(page.window(), target)
        result['screenshots'].append(str(target))

    def shot_widget(widget, name, crop=None, scale=1):
        pump(.35)
        picture = widget.grab()
        if crop is not None:
            ratio = picture.devicePixelRatio() or 1.0
            x, y, w, h = crop
            picture = picture.copy(round(x * ratio), round(y * ratio), round(w * ratio), round(h * ratio))
        if scale != 1:
            picture = picture.scaled(picture.width() * scale, picture.height() * scale,
                                     Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        target = output / f'{name}.png'
        picture.save(str(target))
        result['screenshots'].append(str(target))

    page = SubtitleStudioPage()
    page.resize(1520, 960)
    page.show()
    ready = []
    page.open_project(work / 'project.2byteproj', skip_dirty_guard=True, on_ready=lambda: ready.append(True))
    check('project opened', wait(lambda: bool(ready), 60))
    page.video.set_paused(True)
    page.undo_stack.clear()
    timeline = page.timeline
    wait(lambda: bool(timeline._thumbnails.memory), 25)
    pump(2.5)
    timeline.set_visible_window(0, FILM_MS)
    pump(1.0)

    def route(x, y):
        local = QPoint(round(x), round(y))
        child = timeline.childAt(local)
        target = child if child is not None else timeline
        return target, (target.mapFrom(timeline, local) if target is not timeline else local), local

    def mouse(kind, x, y, buttons=Qt.MouseButton.NoButton, button=Qt.MouseButton.NoButton, screen=None):
        """``screen``: a fixed screen point (a person's hand), for drags that grow the timeline under it."""
        if screen is not None:
            local = timeline.mapFromGlobal(screen)
            x, y = local.x(), local.y()
        target, position, local = route(x, y)
        glob = QPointF(screen if screen is not None else timeline.mapToGlobal(local))
        event = QMouseEvent(kind, QPointF(position), glob, button, buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target, event)
        app.processEvents()
        return target

    left = Qt.MouseButton.LeftButton

    def hover(x, y):
        target = mouse(QEvent.Type.MouseMove, x, y)
        return dict(receiver=type(target).__name__ + (f'#{target.objectName()}' if target.objectName() else ''),
                    cursor=str(target.cursor().shape()).split('.')[-1], tooltip=target.toolTip())

    def heights():
        return dict(video=timeline._video_track_height(), audio=timeline._audio_track_height(),
                    subtitle=timeline._speaker_track_height(), saved=timeline.track_heights())

    def v1_bottom():
        return timeline._video_track_rects()['V1'].bottom()

    new_controls = hasattr(timeline, '_track_resize_target_at') and hasattr(page, 'track_height_button')
    result['evidence']['new_controls'] = new_controls
    result['evidence']['start_heights'] = heights()
    shot_window('01-window')
    shot_widget(timeline, '02-timeline')
    strip = 44
    shot_widget(timeline, '03-right-edge-zoom-x3', crop=(timeline.width() - strip, 0, strip, timeline.height()), scale=3)
    edge_x = timeline.width() - max(2, timeline.vertical_scrollbar.width() // 2)
    result['evidence']['right_edge'] = dict(
        scrollbar_width=timeline.vertical_scrollbar.width(), scrollbar_range=[timeline.vertical_scrollbar.minimum(),
                                                                              timeline.vertical_scrollbar.maximum()],
        hover_at_v1_bottom=hover(edge_x, v1_bottom()))
    mouse(QEvent.Type.MouseMove, 700, 30)
    canvas_x = timeline.TRACK_HEADER_WIDTH + 420
    result['evidence']['hover_canvas_edge'] = hover(canvas_x, v1_bottom())
    shot_widget(timeline, '04-hover-canvas-edge')
    if not new_controls:
        # Old source: a press where the right-edge grip is drawn reaches the scroll bar, not the timeline.
        target = mouse(QEvent.Type.MouseButtonPress, edge_x, v1_bottom(), left, left)
        before = heights()
        mouse(QEvent.Type.MouseMove, edge_x, v1_bottom() + 40, left, left)
        mouse(QEvent.Type.MouseButtonRelease, edge_x, v1_bottom() + 40, Qt.MouseButton.NoButton, left)
        result['evidence']['press_on_right_grip'] = dict(receiver=type(target).__name__, before=before, after=heights())
        result['passed'] = all(item['passed'] for item in result['checks'])
        page.undo_stack.setClean(); page.project_dirty = False
        page.close_page(); page.close(); pump(.3)
        return result

    # ---- after: the strip is gone, the edge says what it does ----
    check('no grips painted in the scroll-bar column', not hasattr(timeline, '_paint_track_height_grips'))
    canvas = result['evidence']['hover_canvas_edge']
    check('canvas edge hover shows the up/down resize cursor', canvas['cursor'] == 'SizeVerCursor', canvas)
    check('canvas edge hover explains itself in the tooltip', '视频轨' in canvas['tooltip'] and '双击' in canvas['tooltip'],
          canvas['tooltip'])
    mouse(QEvent.Type.MouseMove, 700, 30)
    header_x = 70
    header = hover(header_x, v1_bottom())
    result['evidence']['hover_header_edge'] = header
    check('track-header edge hover shows the resize cursor', header['cursor'] == 'SizeVerCursor', header)
    check('hovered edge is remembered for the highlight', bool(timeline._track_resize_hover_target), timeline._track_resize_hover_target)
    shot_widget(timeline, '05-hover-header-edge')
    first_row = next(((key, rect) for kind, key, rect in timeline._row_layout()[3] if kind == 'speaker'), None)
    viewport = timeline._track_viewport()
    if first_row is not None and viewport.top() + 2 < first_row[1].bottom() < viewport.bottom() - 2:
        row_hover = hover(header_x, first_row[1].bottom())
        result['evidence']['hover_subtitle_row_edge'] = dict(row=first_row[0], target=timeline._track_resize_hover_target,
                                                             **row_hover)
        check('a subtitle row edge in the header is a handle too', row_hover['cursor'] == 'SizeVerCursor'
              and timeline._track_resize_hover_target == 'subtitle:' + first_row[0], result['evidence']['hover_subtitle_row_edge'])
        shot_widget(timeline, '05b-hover-subtitle-row-edge')
        mouse(QEvent.Type.MouseMove, 700, 30)

    # Drag the V1 lower edge down by 60 px from the track header (a fixed screen path).
    start = heights()
    y0 = v1_bottom()
    grip = timeline.mapToGlobal(QPoint(header_x, round(y0)))
    mouse(QEvent.Type.MouseMove, header_x, y0)
    mouse(QEvent.Type.MouseButtonPress, header_x, y0, left, left)
    for step in (15, 30, 45, 60):
        mouse(QEvent.Type.MouseMove, 0, 0, left, left, screen=grip + QPoint(0, step))
    during = heights()
    shot_widget(timeline, '06-dragging-header-edge')
    shot_window('06b-dragging-window')
    mouse(QEvent.Type.MouseButtonRelease, 0, 0, Qt.MouseButton.NoButton, left, screen=grip + QPoint(0, 60))
    after_drag = heights()
    result['evidence']['drag'] = dict(start=start, during=during, after=after_drag)
    check('dragging the header edge resizes every video track live', during['video'] == start['video'] + 60, during)
    check('release keeps the height and saves it as an override', after_drag['saved'].get('video') == start['video'] + 60,
          after_drag)
    mouse(QEvent.Type.MouseMove, 700, 30)
    shot_widget(timeline, '07-after-drag')

    # Double-click the same edge: back to the default.
    y1 = v1_bottom()
    mouse(QEvent.Type.MouseButtonPress, header_x, y1, left, left)
    mouse(QEvent.Type.MouseButtonRelease, header_x, y1, Qt.MouseButton.NoButton, left)
    mouse(QEvent.Type.MouseButtonDblClick, header_x, y1, left, left)
    mouse(QEvent.Type.MouseButtonRelease, header_x, y1, Qt.MouseButton.NoButton, left)
    reset = heights()
    result['evidence']['double_click'] = reset
    check('double-click on the edge restores the default video height', reset['video'] == start['video']
          and 'video' not in reset['saved'], reset)
    mouse(QEvent.Type.MouseMove, 700, 30)
    shot_widget(timeline, '08-after-double-click')

    # The 轨道高度 button above the track names.
    button = page.track_height_button
    result['evidence']['button'] = dict(text=button.text(), tooltip=button.toolTip(), visible=button.isVisible(),
                                        geometry=[button.x(), button.y(), button.width(), button.height()])
    check('track height button is visible with words', button.isVisible() and bool(button.text()), result['evidence']['button'])
    shot_widget(timeline, '09-header-corner-x2', crop=(0, 0, timeline.TRACK_HEADER_WIDTH, timeline.RULER_HEIGHT + 60), scale=2)
    button.click()
    menu = button.menu()
    check('the button opens the track height panel', wait(lambda: menu.isVisible(), 5))
    panel = page.track_height_panel
    shot_widget(menu, '10-panel')
    sizes = []
    for kind, size in (('video', 'small'), ('audio', 'medium'), ('subtitle', 'medium')):
        QTest.mouseClick(panel.size_buttons[kind][size], left)
        pump(.3)
        sizes.append((kind, size, heights()))
    shot_widget(menu, '11-panel-after-choices')
    menu.close()
    pump(.3)
    shot_window('11b-window-after-choices')
    shot_widget(timeline, '11c-timeline-after-choices')
    after_panel = heights()
    from twobyteasr.studio.timeline_track_height import PRESETS
    result['evidence']['panel'] = dict(steps=sizes, after=after_panel)
    check('panel 小 sets every video track', after_panel['video'] == PRESETS['video']['small']
          and {r.height() for r in timeline._video_track_rects().values()} == {PRESETS['video']['small']}, after_panel)
    check('panel 中 sets every audio track', after_panel['audio'] == PRESETS['audio']['medium']
          and {r.height() for r in timeline._audio_track_rects().values()} == {PRESETS['audio']['medium']}, after_panel)
    check('panel 中 sets every subtitle track', after_panel['subtitle'] == PRESETS['subtitle']['medium'], after_panel)
    check('the panel marks the chosen sizes', all(panel.size_buttons[kind][size].isChecked() for kind, size, _ in sizes))
    page._capture_studio_view_fields()
    stored = dict(page.project.studio_state.get('timeline_track_heights') or {})
    result['evidence']['stored'] = stored
    check('heights are kept in the project view state as before', stored == after_panel['saved'], stored)
    button.click()
    wait(lambda: menu.isVisible(), 5)
    QTest.mouseClick(panel.reset_button, left)
    pump(.3)
    shot_widget(menu, '12-panel-after-reset')
    menu.close()
    pump(.3)
    after_reset = heights()
    check('全部恢复默认 clears every override', after_reset['saved'] == {} and after_reset['video'] == start['video'], after_reset)
    shot_widget(timeline, '12b-timeline-after-reset')
    shot_window('13-window-final')
    result['passed'] = all(item['passed'] for item in result['checks'])
    page.undo_stack.setClean(); page.project_dirty = False
    page.close_page(); page.close(); pump(.3)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='screenshots and result.json')
    parser.add_argument('--work', type=Path, required=True, help='fresh local folder: film, project, isolated data')
    parser.add_argument('--theme', default='cinema')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output, work = args.output.resolve(), args.work.resolve()
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(work / 'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                      TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(ROOT))
    if args.child:
        from twobyteasr.test_isolation import install
        install()
        try:
            make_project(work)
            result = run_window(output, work, args.theme)
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        import ctypes
        from ctypes import wintypes
        code = 0 if result.get('passed') else 1
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
        os._exit(code)
    if work.exists():
        parser.error('--work must be a new folder')
    work.mkdir(parents=True)
    output.mkdir(parents=True, exist_ok=True)
    ffmpeg = ROOT / 'tools' / 'ffmpeg' / 'bin' / 'ffmpeg.exe'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=25',
                    '-f', 'lavfi', '-i', 'sine=frequency=330:sample_rate=48000', '-t', str(FILM_MS // 1000),
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(work / 'film.mp4')],
                   check=True, timeout=120)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(output),
               '--work', str(work), '--theme', args.theme, '--child']
    code = run_on_desktop(command, cwd=ROOT, env=env, output=work / 'process', timeout=300)
    path = output / 'result.json'
    print(path.read_text('utf-8') if path.exists() else 'No result')
    return 0 if code == 0 and path.exists() and json.loads(path.read_text('utf-8')).get('passed') else 1


if __name__ == '__main__':
    raise SystemExit(main())
