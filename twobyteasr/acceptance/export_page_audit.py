"""Real-window screenshots of the 导出 page (design round 10, version 一, 2026-12-20).

User: 「照现在的位置，全部摊开：左边设定、右边画面」. This scenario opens the sample
project in Studio, enters the export page and records it in the given themes:
影片 as it opens, then with every number in use (quality 自定义, own size and
frame rate, AAC, 解码等级 and 关键帧间隔, an in / out range), 音频 and 只要字幕,
then other interface languages. It also exports subtitle files into the
project's exports folder.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=export-page`` (isolated data,
from ``scripts/verify_export_page_headed.py``; source or frozen). Offline; no AI.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QObject, QPoint, QTimer
    from PySide6.QtWidgets import QAbstractButton, QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], skipped=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  executable=os.path.realpath(sys.executable))

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def wait(fn, label, seconds=60):
        end = time.monotonic() + seconds
        while not fn():
            if time.monotonic() > end:
                raise TimeoutError(label)
            settle(50)

    def grab(widget, name):
        try:
            widget.grab().save(str(output / f'{name}.png'))
        except Exception as exc:  # noqa: BLE001
            result['errors'].append(f'grab {name}: {exc!r}')

    def clipped_buttons(workspace):
        """Visible buttons whose words need more room than they got."""
        from ..exports.export_plates import ExportSwitch, _Choice
        found = []
        for button in workspace.setup_page.findChildren(QAbstractButton):
            if not button.isVisible() or len(button.text()) < 2:
                continue
            # Tiles and tracks write a long word a little smaller (15 down to 12 px) before they cut it.
            least = button.sizeHint().width() * (0.8 if isinstance(button, (_Choice, ExportSwitch)) else 1)
            if button.width() + 1 < least:
                found.append([type(button).__name__, button.objectName(), button.text(),
                              button.width(), button.sizeHint().width()])
        return found

    def layout_facts(workspace):
        return dict(
            left_scroll=workspace.settings_scroll.verticalScrollBar().maximum(),
            left_overflow=workspace.settings_scroll.horizontalScrollBar().maximum(),
            right_scroll=workspace.preview_scroll.verticalScrollBar().maximum(),
            right_overflow=workspace.preview_scroll.horizontalScrollBar().maximum(),
            range_stacked=getattr(workspace, '_range_stacked', None),
            size=[workspace.width(), workspace.height()],
            left=[workspace.settings_scroll.width(), workspace.settings_scroll.height()])

    def capture(name, workspace):
        settle(500)
        grab(window, f'{name}_window')
        facts = layout_facts(workspace)
        facts['clipped'] = clipped_buttons(workspace)
        result['metrics'][name] = facts
        return facts

    def show_kind(workspace, kind):
        workspace.output_kind.setCurrentIndex(workspace.output_kind.findData(kind))

    def open_everything(workspace, page):
        workspace.resolution.setCurrentIndex(workspace.resolution.count() - 1)
        workspace.fps.setCurrentIndex(workspace.fps.count() - 1)
        workspace.quality.setCurrentIndex(workspace.quality.findData('custom'))
        workspace.expert_button.setChecked(True)
        workspace.audio.setCurrentIndex(workspace.audio.findData('aac'))
        duration = workspace._duration_ms()
        workspace.preview_scrub.setValue(int(duration * 0.3))
        workspace._set_in()
        workspace.preview_scrub.setValue(int(duration * 0.7))
        workspace._set_out()
        workspace.preview_scrub.setValue(int(duration * 0.4))

    def close_everything(workspace):
        workspace._clear_range()
        workspace.expert_button.setChecked(False)
        workspace.resolution.setCurrentIndex(0)
        workspace.fps.setCurrentIndex(0)
        workspace.audio.setCurrentIndex(workspace.audio.findData('copy'))
        workspace.preset.setCurrentIndex(workspace.preset.findData('recommended'))
        workspace.quality.setCurrentIndex(workspace.quality.findData('recommended'))

    def other_kinds(workspace, name):
        """音频 and 只要字幕 in the same window; back to 影片 at the end."""
        show_kind(workspace, 'audio')
        wait(lambda: workspace.audio_delivery.capabilities is not None, 'audio encoders')
        facts = capture(f'{name}_audio', workspace)
        check(f'{name} audio: nothing wider than its column', facts['left_overflow'] == 0, facts)
        check(f'{name} audio: no button cut short', not facts['clipped'], facts['clipped'])
        show_kind(workspace, 'subtitles')
        for key in ('srt', 'jianying', 'ass'):
            workspace.subtitle_format_checks[key].setChecked(True)
        page_ = workspace.page.subtitles
        wait(lambda: page_.text.toPlainText().strip(), 'the preview of the first file', seconds=10)
        facts = capture(f'{name}_subtitles', workspace)
        facts['scroll'] = [page_.scroll.verticalScrollBar().maximum(), page_.scroll.horizontalScrollBar().maximum()]
        check(f'{name} subtitles: nothing wider than its column', facts['scroll'][1] == 0, facts)
        check(f'{name} subtitles: no button cut short', not facts['clipped'], facts['clipped'])
        check(f'{name} subtitles: the file is shown', '-->' in page_.text.toPlainText(), page_.text.toPlainText()[:200])
        for key in ('jianying', 'ass'):
            workspace.subtitle_format_checks[key].setChecked(False)
        show_kind(workspace, 'video')
        settle(200)

    def smoke_popups(page):
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QDialog

        class PopupTrace(QObject):
            def eventFilter(self, widget, event):
                if widget.objectName() == self.target and event.type() == QEvent.Type.Show:
                    self.shown = widget
                    if isinstance(widget, QDialog):
                        QTimer.singleShot(220, lambda: self.capture_dialog(widget))
                return False

            def capture_dialog(self, widget):
                self.captured = widget.isVisible()
                grab(widget, self.target)
                widget.reject()

        trace = PopupTrace()
        trace.target, trace.shown, trace.captured = 'captionEditorWindow', None, False
        app.installEventFilter(trace)
        try:
            page.volume_slider.setValue(0)
            if page.video._paused:
                page._toggle_playback()
            wait(lambda: 550 <= page.timeline.playhead_ms < 3000 and not page.video._paused,
                 'playing within first cue', seconds=5)
            page.timeline.setFocus()
            QTest.keyClick(page.timeline, Qt.Key.Key_E)
            wait(lambda: trace.shown is not None, 'caption editor shown', seconds=4)
            settle(260)
            check('E: caption editor visible and playback paused', trace.shown.isVisible() and page.video._paused)
            grab(trace.shown, trace.target)
            page._cancel_bound_caption_editor()
            for name, button in [('subtitleExportDialog', page.studio_export_button),
                                 ('speakerManager', page.speaker_manager_button)]:
                trace.target, trace.shown, trace.captured = name, None, False
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                settle(300)
                check(name + ': visible real dialog', trace.captured)
            QTest.mouseClick(page.studio_find_replace_button, Qt.MouseButton.LeftButton)
            settle(260)
            panel = page._find_dialog
            available = QRect(page.screen().availableGeometry())
            available.moveTopLeft(page.mapFromGlobal(available.topLeft()))
            center = page.rect().intersected(available).center()
            delta = panel.geometry().center() - center
            check('Find/replace: centered in visible work area', panel.isVisible() and
                  abs(delta.x()) <= 2 and abs(delta.y()) <= 2, [delta.x(), delta.y()])
            grab(panel, 'findReplaceDialog')
            panel.reject()
        finally:
            app.removeEventFilter(trace)

    def run_all():
        try:
            from ..design.theme_manager import apply_theme
            page = window.studio_page
            project = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
            width, height = (int(v) for v in os.environ.get('TWOBYTEASR_EXPORT_PAGE_SIZE', '1600x830').split('x'))
            window.showNormal()
            window.resize(width, height)
            smoke = os.environ.get('TWOBYTEASR_DAILY_UX_SMOKE') == '1'
            if smoke:
                check('Home: main window visible before opening fixture', window.isVisible() and not page.isVisible())
                grab(window, 'home')
            window.open_studio_project(str(project), mode='edit', source='export_page_audit')
            if smoke:
                overlay = window._studio_loading_session.view
                check('Loading: Studio loading overlay visible', overlay.isVisible())
                wait(lambda: not overlay.cover.cover.isNull(), 'project cover on the loading view')
                check('Loading: project cover available', not overlay.cover.cover.isNull())
                grab(overlay, 'loading')
            wait(lambda: getattr(page, 'project', None) is not None and page._readiness.ready, 'project readiness')
            settle(1500)
            if not page.video._paused:   # opening a project starts playback
                page._toggle_playback()
            settle(500)
            wait(lambda: page._preview_path is not None, 'preview subtitles')
            if smoke:
                check('Studio: visible and ready', page.isVisible() and page._readiness.ready)
                grab(page, 'studio')
                smoke_popups(page)
            started = time.perf_counter()
            events = []
            kinds = {QEvent.Type.Hide, QEvent.Type.Show, QEvent.Type.ParentChange,
                     QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Paint}

            import ctypes
            from ctypes import wintypes
            from ..studio.native_video_region import Win32RegionApi
            api = Win32RegionApi()
            api.user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            api.user.IsWindowVisible.argtypes = [wintypes.HWND]
            player = page.video
            process = getattr(player.controller, '_process', None)
            hwnd = int(player.internalWinId() or 0)
            pid = getattr(process, 'pid', None)

            def native():
                child = api.find_child(hwnd, pid) if hwnd and pid else 0
                rect = wintypes.RECT()
                visible = bool(child and api.user.IsWindowVisible(child))
                if child and api.user.GetWindowRect(child, ctypes.byref(rect)):
                    return dict(child=child, rect=[rect.left, rect.top, rect.right, rect.bottom],
                                visible=visible, blocked=player.presentation_blocked)
                return dict(child=child, visible=False, blocked=player.presentation_blocked)

            class EntryTrace(QObject):
                def eventFilter(self, widget, event):
                    if event.type() in kinds:
                        origin = widget.mapToGlobal(QPoint())
                        events.append(dict(ms=round((time.perf_counter()-started)*1000, 2),
                            widget='video' if widget is page.video else 'editor', event=event.type().name,
                            rect=[origin.x(), origin.y(), widget.width(), widget.height()],
                            visible=widget.isVisible(), editor_visible=page.workspace_host.isVisible(),
                            native=native()))
                    return False

            trace = EntryTrace()
            before = native()
            page.video.installEventFilter(trace)
            page.workspace_host.installEventFilter(trace)
            try:
                page.studio_render_button.click()
                opened_ms = round((time.perf_counter()-started)*1000, 2)
                settle(350)
            finally:
                page.video.removeEventFilter(trace)
                page.workspace_host.removeEventFilter(trace)
                after = native()
                result['metrics']['entry_transition'] = dict(events=events, before=before, after=after,
                                                              opened_ms=locals().get('opened_ms'))
            changes = [entry for entry in events if entry['widget'] == 'video' and entry['event'] == 'ParentChange']
            check('entry: canvas reparented once after editor hide', len(changes) == 1 and
                  not changes[0]['visible'] and not changes[0]['editor_visible'], changes)
            check('entry: same visible native player, navigation gate clear', bool(before['child']) and
                  before['child'] == after['child'] and after['visible'] and not after['blocked'], after)
            paints = [entry['native'] for entry in events if entry['widget'] == 'video' and
                      entry['event'] == 'Paint' and entry['native']['visible'] and
                      not entry['native']['blocked']]
            check('entry: native geometry stable from first visible paint', bool(paints) and
                  all(paint.get('rect') == after.get('rect') for paint in paints), paints)
            wait(lambda: page.export_workspace is not None and page.export_workspace.isVisible(), 'export page')
            workspace = page.export_workspace
            settle(1200)
            themes = os.environ.get('TWOBYTEASR_EXPORT_PAGE_THEME', 'sand,grape').split(',')
            for key in dict.fromkeys(themes):
                apply_theme(key, app)
                facts = capture(f'{key}_default', workspace)
                if smoke:
                    result['metrics']['default_left_scroll'] = facts['left_scroll']
                else:
                    # A small window keeps the buttons and the picture; its settings scroll.
                    check(f'{key}: left column fits without scrolling',
                          facts['left_scroll'] == 0 or workspace._compact_layout, facts)
                check(f'{key}: nothing wider than its column',
                      facts['left_overflow'] == 0 and facts['right_overflow'] == 0, facts)
                check(f'{key}: no button cut short', not facts['clipped'], facts['clipped'])
                open_everything(workspace, page)
                facts = capture(f'{key}_open', workspace)
                grab(workspace.settings_scroll.widget(), f'{key}_open_left_full')
                check(f'{key} open: nothing wider than its column',
                      facts['left_overflow'] == 0 and facts['right_overflow'] == 0, facts)
                check(f'{key} open: range drawn on the timeline',
                      workspace.export_range.currentData() == 'in_out'
                      and workspace.preview_scrub._range_start > 0, workspace.export_range.currentData())
                check(f'{key} open: advanced encoding shown',
                      workspace.encoding_card.isVisible() and workspace.expert_panel.isVisible())
                close_everything(workspace)
                settle(300)
                other_kinds(workspace, key)
            # The narrow window the old layout was tested at.
            window.resize(1024, 700)
            facts = capture(f'{themes[-1]}_narrow', workspace)
            check('narrow window: nothing wider than its column',
                  facts['left_overflow'] == 0 and facts['right_overflow'] == 0, facts)
            check('narrow window: range choice above the points', facts['range_stacked'] is True, facts)
            window.resize(width, height)
            settle(500)
            # Subtitle files, into the project exports folder.
            show_kind(workspace, 'subtitles')
            workspace.subtitle_destination_modes['project'].setChecked(True)
            workspace.subtitle_format_checks['ass'].setChecked(True)
            settle(200)
            workspace.subtitle_export_button.click()
            wait(lambda: workspace._subtitle_task is None, 'subtitle files written')
            settle(400)
            written = [str(item.path) for item in workspace._last_subtitle_artifacts]
            grab(window, f'{themes[-1]}_subtitle_exported_window')
            check('subtitles: the button exports and the folder can be opened',
                  len(written) >= 2 and workspace.subtitle_open_folder.isVisible(),
                  dict(files=written, status=workspace.subtitle_export_status.text()))
            result['metrics']['subtitle_names'] = workspace.page.subtitles.names.text()
            show_kind(workspace, 'video')
            # Other interface languages: longer words in the same controls.
            for code in [c for c in os.environ.get('TWOBYTEASR_EXPORT_PAGE_LANGS', '').split(',') if c]:
                index = window.language_combo.findData(code)
                if index < 0:
                    result['skipped'].append(f'language {code}')
                    continue
                window.language_combo.setCurrentIndex(index)
                settle(2500)
                facts = capture(f'{themes[-1]}_{code}', workspace)
                check(f'{code}: nothing wider than its column',
                      facts['left_overflow'] == 0 and facts['right_overflow'] == 0, facts)
                check(f'{code}: no button cut short', not facts['clipped'], facts['clipped'])
                open_everything(workspace, page)
                facts = capture(f'{themes[-1]}_{code}_open', workspace)
                grab(workspace.settings_scroll.widget(), f'{themes[-1]}_{code}_open_left_full')
                check(f'{code} open: no button cut short', not facts['clipped'], facts['clipped'])
                close_everything(workspace)
                other_kinds(workspace, f'{themes[-1]}_{code}')
            if os.environ.get('TWOBYTEASR_EXPORT_PAGE_LANGS'):
                window.language_combo.setCurrentIndex(max(0, window.language_combo.findData('zh')))
                settle(1500)
            page._close_export_workspace()
            settle(500)
            page.save()   # the range edits marked the copied project; close without a prompt
            settle(500)
            result['passed'] = not result['errors'] and all(c['passed'] for c in result['checks'])
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def stopped():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
    app.aboutToQuit.connect(stopped)
    QTimer.singleShot(2500, run_all)
