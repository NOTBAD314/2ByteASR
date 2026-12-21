"""Real-window check: open projects again and again in one reused Studio (2026-12-08).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=open-reuse`` (isolated data,
offline). User report: after the workbench had been used once (a project was
open, or the library / export page / Home had been visited), opening a
bilingual project or one with review items stopped at 「建立时间轴失败：
Internal C++ object (PySide6.QtWidgets.QFrame) already deleted.」

The fixture has project A (one language) and project B (bilingual, with
glossary review items). Every step opens one of them through the normal entry
after another kind of reuse and waits for the readiness gate; a failed open is
recorded with its stage, message and stack. Writes ``result.json`` and
screenshots into the output directory.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output):
    from PySide6.QtCore import QObject, QTimer
    from PySide6.QtWidgets import QApplication
    from ..diagnostics.build_identity import load_build_identity

    output = Path(output)
    fixture = json.loads((output / 'fixture.json').read_text('utf8'))
    paths = {'A': fixture['mono'], 'B': fixture['bilingual']}

    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.result = {'passed': False, 'identity': load_build_identity().to_dict(), 'checks': [],
                           'pid': os.getpid(), 'executable': sys.executable, 'screenshots': [], 'opens': []}
            self.steps = self.run()
            self.wait_until = 0
            self.stepping = False
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(40)

        def check(self, name, value, detail=None):
            self.result['checks'].append({'name': name, 'passed': bool(value), 'detail': detail})

        def tick(self):
            if self.stepping or time.monotonic() < self.wait_until:
                return  # a step that shows a dialog runs its own event loop
            self.stepping = True
            try:
                self.wait_until = time.monotonic() + next(self.steps)
            except StopIteration:
                self.finish()
            except Exception:
                self.result['error'] = traceback.format_exc()
                self.finish()
            finally:
                self.stepping = False

        def shot(self, name):
            path = output / f'{name}.png'
            window.grab().save(str(path))
            self.result['screenshots'].append(str(path))

        def page(self):
            return window.built_page('studio')

        def opened(self, which, label, timeout=45.0):
            """Wait for the gate of the open that was just requested; record its outcome."""
            target = str(Path(paths[which]).resolve())
            started = time.monotonic()
            outcome = 'timeout'
            row = {'label': label, 'project': which}
            while time.monotonic() - started < timeout:
                page = self.page()
                gate = getattr(page, '_readiness', None) if page is not None else None
                loading = getattr(gate, 'loading', None)
                if gate is not None and getattr(loading, 'state', '') == 'failed':
                    outcome = 'failed'
                    row['error'] = dict(gate.profile.get('error') or {})
                    row['card'] = gate.label.text()
                    row['copied'] = gate.overlay.error_report()
                    break
                if (gate is not None and gate.ready and not gate.active and page.project is not None
                        and str(Path(str(page.project_path)).resolve()) == target
                        and getattr(loading, 'state', '') != 'preparing'):
                    outcome = 'ready'
                    break
                yield .1
            row.update(outcome=outcome, seconds=round(time.monotonic() - started, 2))
            page = self.page()
            if outcome == 'ready' and which == 'B':
                from ..studio.studio_cue_table import project_has_translations
                button = getattr(page, 'bilingual_button', None)
                row['bilingual'] = bool(project_has_translations(page.project)
                                        and (button is None or button.isChecked()))
                self.check(f'{label}: 双语显示已恢复', row['bilingual'])
            self.result['opens'].append(row)
            if outcome != 'ready':
                self.shot(f'failed-{len(self.result["opens"])}')
            self.check(f'{label}: 工程 {which} 打开完成', outcome == 'ready', row)
            if outcome == 'failed':
                # Leave the failed card the way a user does, so later steps still run.
                gate.back.click()
                yield .8

        def hub(self):
            self.page().show_project_hub(skip_dirty_guard=True)
            yield 1.0

        def home(self):
            window._return_to_settings()
            yield 1.0

        # ---------------------------------------------------------------- run
        def run(self):
            yield 1.0
            window.showMaximized()
            window.open_studio_project(paths['A'])
            yield from self.opened('A', '启动后第一次进工作台')
            page = self.page()
            if page is None:
                return
            page.volume_slider.setValue(0)
            yield .5

            window.open_studio_project(paths['B'])
            yield from self.opened('B', '工程 A 开着直接换开')
            self.shot('bilingual-open')
            window.open_studio_project(paths['A'])
            yield from self.opened('A', '双语工程开着直接换开')

            yield from self.hub()
            self.shot('library')
            self.page()._open_recent_project_card(paths['B'])
            yield from self.opened('B', '工程库卡片')
            yield from self.hub()
            self.page()._open_recent_project_card(paths['A'])
            yield from self.opened('A', '工程库卡片（上一个是双语）')
            yield from self.hub()
            self.page()._open_recent_project_card(paths['B'])
            yield from self.opened('B', '工程库卡片（第二轮）')

            yield from self.home()
            window.open_studio_project(paths['A'])
            yield from self.opened('A', '回首页后开另一个工程')
            yield from self.home()
            window.open_studio_project(paths['B'])
            yield from self.opened('B', '回首页后开双语工程')

            # The export page was open, then closed.
            page = self.page()
            try:
                page._open_render_dialog(skip_preflight=True)
                yield 2.5
                self.shot('export-page')
                self.result['export_page_opened'] = page.export_workspace is not None
                page._close_export_workspace()
                yield 1.0
            except Exception:  # noqa: BLE001 - the reuse path is what is checked
                self.result['export_page_error'] = traceback.format_exc()
            window.open_studio_project(paths['A'])
            yield from self.opened('A', '进过压制页后换开')
            try:
                if self.page().project is not None:   # without a project the entry shows a modal notice
                    self.page()._open_render_dialog(skip_preflight=True)
                    yield 2.0
            except Exception:  # noqa: BLE001
                self.result['export_page_error'] = traceback.format_exc()
            yield from self.hub()
            self.page()._open_recent_project_card(paths['B'])
            yield from self.opened('B', '压制页开着回工程库再开双语工程')

            # The source monitor showed a clip.
            page = self.page()
            try:
                from ..studio.studio_source_monitor import open_source_monitor
                asset = page.project.media_pool[0].asset_id if page.project.media_pool else ''
                self.result['source_monitor_asset'] = asset
                if asset:
                    open_source_monitor(page, asset)
                    yield 2.0
                    self.shot('source-monitor')
            except Exception:  # noqa: BLE001
                self.result['source_monitor_error'] = traceback.format_exc()
            window.open_studio_project(paths['A'])
            yield from self.opened('A', '源监视器开着换开')
            try:
                page = self.page()
                asset = page.project.media_pool[0].asset_id if page.project and page.project.media_pool else ''
                if asset:
                    open_source_monitor(page, asset)
                    yield 1.5
            except Exception:  # noqa: BLE001
                self.result['source_monitor_error'] = traceback.format_exc()
            window.open_studio_project(paths['B'])
            yield from self.opened('B', '源监视器开着换开双语工程')

            # Quick changes of mind while a project is still loading.
            window.open_studio_project(paths['A'])
            yield .15
            window.open_studio_project(paths['B'])
            yield from self.opened('B', '载入中途改开双语工程')
            window.open_studio_project(paths['A'])
            yield .4
            yield from self.hub()
            self.page()._open_recent_project_card(paths['B'])
            yield from self.opened('B', '载入中途回工程库再开')
            for index in range(3):
                window.open_studio_project(paths['A'])
                yield from self.opened('A', f'连续换开 {index + 1}')
                window.open_studio_project(paths['B'])
                yield from self.opened('B', f'连续换开双语 {index + 1}')
            self.shot('final')
            yield from self.home_entries()
            yield from self.covers()
            yield from self.media_row_buttons()

        # ------------------------------------------- Home → workbench → library
        def in_library(self):
            page = self.page()
            return bool(page is not None and page.project is None and not window._home_page_active()
                        and getattr(page, '_project_view_state', '') == 'hub')

        def home_entries(self):
            """Home's 「字幕工作台」 goes to the library; a named project still opens."""
            page = self.page()
            page.undo_stack.setClean()
            yield from self.home()
            window.subtitle_studio_button.click()
            yield 2.5
            self.check('回首页后点顶栏「字幕工作台」进工程库', self.in_library(),
                       dict(view=getattr(self.page(), '_project_view_state', ''), project=self.page().project is not None))
            self.shot('home-entry-library')
            yield from self.home()
            window.open_studio_project(paths['B'])
            yield from self.opened('B', '首页最近工程（指定工程）')

            # Unsaved changes: the entry asks first; 取消 keeps the project.
            self.page().undo_stack.resetClean()
            yield from self.home()
            seen = {}

            def answer():
                dialog = QApplication.activeModalWidget()
                seen['dialog'] = type(dialog).__name__ if dialog is not None else ''
                if dialog is not None:
                    path = output / 'unsaved-prompt.png'
                    window.grab().save(str(path))
                    self.result['screenshots'].append(str(path))
                    dialog.reject()
            QTimer.singleShot(1500, answer)
            window.subtitle_studio_button.click()   # returns after the prompt was answered
            yield 1.0
            page = self.page()
            self.check('有未保存改动时先询问', bool(seen.get('dialog')), seen)
            self.check('选取消后工程仍在、没有进工程库',
                       page.project is not None and getattr(page, '_project_view_state', '') != 'hub')
            page.undo_stack.setClean()
            window.studio_entry_open.click()
            yield 2.5
            self.check('左侧「进入工程库」进工程库', self.in_library())

        # ------------------------------------------------------------- covers
        def covers(self):
            """Every fixture project gets a cover: opened ones at once, the rest from the queue."""
            wanted = {name: Path(path).parent / 'preview' / 'project-cover.jpg'
                      for name, path in {**paths, **fixture.get('uncovered', {})}.items()}
            yield from self.home()
            started = time.monotonic()
            while time.monotonic() - started < 40 and not all(path.is_file() for path in wanted.values()):
                yield .5
            from PySide6.QtGui import QImage
            state = {name: path.is_file() and not QImage(str(path)).isNull() for name, path in wanted.items()}
            self.result['covers'] = dict(state=state, seconds=round(time.monotonic() - started, 1))
            self.check(f'{len(wanted)} 个工程都有封面（其中 {len(fixture.get("uncovered", {}))} 个由首页补抽）',
                       all(state.values()), state)
            window._studio_recent_key = None
            window._refresh_studio_entry_card()
            yield 1.0
            entries = list(getattr(window, '_studio_recent_entries', []) or [])
            missing = [entry['name'] for entry in entries if not entry.get('cover') or not Path(entry['cover']).is_file()]
            self.check('首页最近工程都带封面', bool(entries) and not missing, dict(count=len(entries), missing=missing))
            self.shot('home-recent-covers')

        # ------------------------------------------------- loaded-source buttons
        def media_row_buttons(self):
            from ..app import ui_zoom
            from ..design.theme_manager import apply_theme, theme_key
            app = QApplication.instance()
            original_theme, original_zoom = theme_key(), ui_zoom.zoom_percent()
            video = str(Path(paths['A']).with_suffix('.mp4'))
            window.import_media([video], replace=True)
            yield 1.5
            buttons = dict(choose=window.choose_media_button, studio=window.media_studio_button,
                           link=window.link_download_button)
            rows = {}
            try:
                for theme_name in ('warm', 'midnight'):
                    apply_theme(theme_name, app)
                    for zoom in (100, 150):
                        ui_zoom.set_zoom_percent(zoom)
                        ui_zoom.apply_to(window)
                        yield 1.5
                        tag = f'{theme_name}-{zoom}'
                        rows[tag] = {name: [button.width(), button.height(), button.isVisible()]
                                     for name, button in buttons.items()}
                        # As high as the page gives them (home_rhythm), but all three alike and large enough to hit.
                        self.check(f'{tag}: 三个按钮可见而且一样高',
                                   all(seen for _w, _h, seen in rows[tag].values())
                                   and len({high for _w, high, _seen in rows[tag].values()}) == 1
                                   and min(high for _w, high, _seen in rows[tag].values()) >= 36, rows[tag])
                        self.check(f'{tag}: 按钮没有超出素材行',
                                   all(button.geometry().bottom() <= window.media_frame.height()
                                       and button.geometry().top() >= 0 for button in buttons.values()))
                        path = output / f'media-row-{tag}.png'
                        window.media_frame.grab().save(str(path))
                        self.result['screenshots'].append(str(path))
                        if zoom == 100:
                            self.shot(f'home-loaded-{theme_name}')
                # The empty drop zone keeps its large button.
                ui_zoom.set_zoom_percent(100)
                ui_zoom.apply_to(window)
                window._clear_media_paths()
                yield 1.5
                rows['empty'] = [window.choose_media_button.width(), window.choose_media_button.height()]
                self.check('空状态大投放区的按钮不小于 44px', window.choose_media_button.height() >= 44, rows['empty'])
                path = output / 'media-row-empty.png'
                window.media_frame.grab().save(str(path))
                self.result['screenshots'].append(str(path))
            finally:
                self.result['media_row'] = rows
                ui_zoom.set_zoom_percent(original_zoom)
                ui_zoom.apply_to(window)
                apply_theme(original_theme, app)
            yield 1.0

        def finish(self):
            self.timer.stop()
            self.result['passed'] = bool(self.result['checks']) and all(
                row['passed'] for row in self.result['checks']) and not self.result.get('error')
            (output / 'result.json').write_text(json.dumps(self.result, ensure_ascii=False, indent=2, default=str), 'utf8')
            page = self.page()
            if page is not None:
                page.undo_stack.setClean()
            window.close()
            QTimer.singleShot(1500, QApplication.instance().quit)

    audit = Audit()
    window._open_reuse_audit = audit

    def shutdown():
        audit.result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(audit.result, ensure_ascii=False, indent=2, default=str), 'utf8')
    QApplication.instance().aboutToQuit.connect(shutdown)
