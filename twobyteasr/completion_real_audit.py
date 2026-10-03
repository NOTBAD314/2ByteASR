"""Retained real terminal replay in the normally launched production window.

The actual real task report is never edited. Other outcome shapes are marked
as UI state coverage and cannot count as recognition or model evidence.
"""
from __future__ import annotations
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import time
import traceback


def start(window, output):
    from PySide6.QtCore import QObject, QPoint, QTimer, Qt, QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from .blank_project_audit import _capture
    from .build_identity import load_build_identity
    from .completion_export import CompletionExportDialog
    from .service import MediaResult, QueueResult
    from .studio_edit_sequence import projected_cues
    from .theme_manager import apply_theme

    output = Path(output)
    inputs = json.loads((output/'input.json').read_text('utf8'))
    report_path, project_path = Path(inputs['report']), Path(inputs['project'])
    report = json.loads(report_path.read_text('utf8'))
    actual = MediaResult(media_path=report['media']['path'], status=report['status'],
        project_path=str(project_path), report_json_path=str(report_path),
        report_text_path=str(report_path.with_suffix('.txt')),
        elapsed_seconds=float(report['result'].get('elapsed_seconds', 0)))
    retained = QueueResult((actual,), actual.elapsed_seconds)

    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.page = window.studio_page
            self.started = time.monotonic()
            self.result = dict(passed=False, checks=[], screenshots=[], inputs=inputs,
                scope=inputs['verification_scope'], terminal_origin='persisted real task result; replay, not a new ASR run',
                identity=load_build_identity().to_dict(), executable=sys.executable, pid=os.getpid(),
                dpr=window.devicePixelRatioF(), pixel_source='Native PrintWindow of normal production app',
                entry='frozen' if getattr(sys, 'frozen', False) else 'quick_start.main')
            self.steps = self.run()
            self.waiting = 0.
            self.deadline = self.started + 50
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(60)

        def check(self, name, value, detail=None):
            self.result['checks'].append(dict(name=name, passed=bool(value), detail=detail))
            if not value:
                raise AssertionError(name + ': ' + str(detail))

        def tick(self):
            try:
                modal = QApplication.activeModalWidget()
                if isinstance(modal, QMessageBox):
                    error = modal.text() + ' ' + modal.informativeText()
                    modal.reject()
                    raise RuntimeError(error)
                now = time.monotonic()
                if callable(self.waiting):
                    if not self.waiting():
                        if now > self.deadline:
                            raise TimeoutError('Completion GUI readiness timed out')
                        return
                elif now < self.waiting:
                    return
                step = next(self.steps)
                self.waiting = step if callable(step) else now + float(step)
                self.deadline = now + 50
            except StopIteration:
                self.result['passed'] = True
                self.finish()
            except Exception:
                self.result['error'] = traceback.format_exc()
                try:
                    self.shot('failure')
                except Exception:
                    self.result['capture_error'] = traceback.format_exc()
                self.finish()

        def shot(self, name, surface=None):
            name += '.png'
            _capture(surface or window, output/name)
            self.result['screenshots'].append(name)

        def click(self, button):
            self.check('visible enabled action ' + button.text(), button.isVisible() and button.isEnabled())
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)

        def complete(self, result):
            window._handle_result(result)
            dialog = getattr(window, '_completion_dialog', None)
            if dialog:
                dialog.close()
            QApplication.processEvents()

        def ready(self):
            return bool(self.page.project is not None and self.page._readiness.ready
                        and not self.page._readiness.active and self.page._project_view_state == 'open')

        def layout_checks(self, phase):
            cards = window.result_action_grid.cards
            self.check(phase + ': all primary cards present', all(c.isVisible() for c in cards))
            self.check(phase + ': equal card heights', {c.height() for c in cards} == {124})
            self.check(phase + ': equal widths', max(c.width() for c in cards)-min(c.width() for c in cards) <= 1)
            self.check(phase + ': no horizontal scrolling', window.pages.widget(2).horizontalScrollBar().maximum() == 0)
            self.check(phase + ': independent details initially collapsed', not window.result_files_toggle.isChecked()
                and not window.result_log_toggle.isChecked() and window.result_files.isHidden() and window.result_console.isHidden())
            for c in cards:
                image = c.grab().toImage()
                point = image.pixelColor(round((c.width()-25)*c.devicePixelRatioF()), round((c.height()-25)*c.devicePixelRatioF()))
                from PySide6.QtGui import QColor
                colors = (c._theme.accent, c._theme.accent_hover, c._theme.accent_pressed)
                self.check(phase + ': accent fill ' + c.text(), point in [QColor(color) for color in colors], point.name())

        def run(self):
            window.resize(1320, 880)
            apply_theme('grape')
            log_path = report_path.parent/'retained-run.log'
            if log_path.is_file():
                for line in log_path.read_text('utf8', errors='replace').splitlines():
                    window._append_console_line(line)
            else:
                window._append_console_line('保留真实任务终态回放；本轮未执行新的 ASR，原完整日志未随报告提供。')
            self.complete(retained)
            yield .8
            self.layout_checks('real retained result')
            self.check('real web failure visible outside collapsed log', '联网核验未完成' in window.result_title.text()
                and '未核验 31' in window.result_exception_summary.text() and window.result_exception_summary.isVisible())
            self.check('actual 31 input vs 32 output explained', '31 条输入记录' in window.result_files.toPlainText()
                and '32 条' in window.result_task_summary.text())
            self.check('unsupported search retry is labeled and disabled', window.retry_failed_button.text() == '重试联网核验'
                and window.retry_failed_button.isVisible() and not window.retry_failed_button.isEnabled())
            self.shot('01-retained-real-completion')
            window.resize(740, 920)
            yield .25
            self.layout_checks('narrow real retained result')
            self.check('narrow cards stack with readable width', window.result_action_grid.columns == 1
                and all(c.width() > 600 for c in window.result_action_grid.cards))
            self.shot('02-retained-real-narrow')
            window.resize(1320, 880)
            yield .2
            self.click(window.result_files_toggle)
            yield .15
            self.check('task output expands independently with bounded height', window.result_files.isVisible()
                and window.result_files.height() <= 190 and window.result_console.isHidden())
            self.click(window.result_log_toggle)
            yield .3
            self.check('log expands bounded and preserves record', window.result_console.isVisible()
                and window.result_console.height() <= 210 and bool(window.result_console.toPlainText()))
            self.shot('03-retained-real-details')
            self.click(window.result_files_toggle)
            self.click(window.result_log_toggle)
            self.check('more menu retains low frequency actions', all(any(action.text() == name for action in window.result_more_menu.actions())
                for name in ('打开报告目录', '恢复已有识别结果…', '复制输出路径', '复制完整运行日志')))
            copy = next(a for a in window.result_more_menu.actions() if a.text() == '复制输出路径')
            copy.trigger()
            self.check('copy paths uses selected real result', str(project_path) in QApplication.clipboard().text())
            # This opens the actual exporter and writes real production artifacts.
            directory = output/'exports'
            directory.mkdir()
            old_picker = QFileDialog.getExistingDirectory
            QFileDialog.getExistingDirectory = lambda *a, **kw: str(directory)
            def export_modal():
                dialog = QApplication.activeModalWidget()
                self.check('primary export opens real dialog with real project', isinstance(dialog, CompletionExportDialog)
                    and len(dialog.project.cues) == 32)
                dialog.mode.setCurrentIndex(dialog.mode.findData('both'))
                dialog._export()
            self.timer.stop()
            QTimer.singleShot(220, export_modal)
            try:
                self.click(window.export_result_button)
            finally:
                QFileDialog.getExistingDirectory = old_picker
                self.timer.start(60)
            yield .15
            self.check('primary exporter created combined and all speaker SRTs', len(list(directory.glob('*.srt'))) == 5,
                       [p.name for p in directory.glob('*.srt')])
            self.check('export preserves complete dotted media name', (directory/(Path(actual.media_path).stem+'.srt')).is_file())
            self.click(window.open_studio_result_button)
            yield self.ready
            self.check('primary studio opens selected real project', Path(self.page.project_path) == project_path.resolve()
                and len(projected_cues(self.page.project)) == 32)
            self.shot('04-real-project-opened-from-card')
            window._switch_page(2)
            yield .7
            self.click(window.burn_subtitle_result_button)
            yield lambda: self.ready() and self.page.export_workspace is not None
            self.check('primary render enters real export workspace', self.page.export_workspace.isVisible())
            self.shot('05-real-project-render-workspace')
            self.page._close_export_workspace()
            window._switch_page(2)
            yield .25
            # Structural outcome shapes are separate from the retained real task.
            fixture_dir = output/'ui-state-coverage'
            fixture_dir.mkdir()
            for name, statuses in (('all-success', ('success',)), ('failure', ('failed',)),
                                   ('cancelled', ('cancelled',)), ('multi-file-partial', ('success', 'failed'))):
                state_report = json.loads(json.dumps(report))
                state_report['polishing_summary']['terminology'] = {'status': 'success', 'verified_count': 31, 'unverified_count': 0}
                state_report['terminology_summary'] = state_report['polishing_summary']['terminology']
                state_path = fixture_dir/(name+'.json')
                state_path.write_text(json.dumps(state_report, ensure_ascii=False), 'utf8')
                items = tuple(replace(actual, status=status, report_json_path=str(state_path),
                    project_path=str(project_path) if status == 'success' else '',
                    error='UI state coverage: task failed' if status == 'failed' else '') for status in statuses)
                self.complete(QueueResult(items, actual.elapsed_seconds))
                yield .2
                self.check('UI state coverage ' + name + ': details remain collapsed', not window.result_files_toggle.isChecked()
                           and not window.result_log_toggle.isChecked())
                self.check('UI state coverage ' + name + ': selected project availability', window.export_result_button.isEnabled() == (statuses[0] == 'success'))
                self.shot('coverage-'+name)
            self.complete(retained)
            yield .3
            self.click(window.result_return_button)
            self.check('right return button returns to actual Home', window.pages.currentIndex() == 0)

        def finish(self):
            self.timer.stop()
            self.result['elapsed_seconds'] = round(time.monotonic()-self.started, 3)
            from .blank_project_audit import _provider_calls, _blocked_external_connections
            self.result['provider_calls'] = _provider_calls
            self.result['external_connections_blocked'] = list(_blocked_external_connections)
            window.result_exit_code = 0 if self.result['passed'] else 1
            self.write()
            def stopped():
                self.result['gui_shutdown'] = True
                self.write()
            QApplication.instance().aboutToQuit.connect(stopped)
            window.close()

        def write(self):
            (output/'result.json').write_text(json.dumps(self.result, ensure_ascii=False, indent=2), 'utf8')

    window._completion_real_audit = Audit()
