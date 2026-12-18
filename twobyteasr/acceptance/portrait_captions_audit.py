"""Real-window check of 2026-12-18: portrait captions and the interface faces.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=portrait-captions`` (isolated data, from
``scripts/verify_portrait_captions_headed.py``). Nothing moves the real pointer.

* captions: a 720 × 1280 film opens; its design canvas has its shape; the caption height the
  workbench shows (two captions at once, drawn by the caption scene, and one alone, drawn by the
  player) is the height the export's libass draws on the 720 × 1280 output.
* settings: 设置 → 外观 shows 界面字体 and 点缀字体 and the preview line.
* faces (``TWOBYTEASR_ACCEPTANCE_PARTS=faces``, a start with saved choices): the interface,
  the navigation and the workbench are drawn in the chosen faces.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    import numpy as np
    from PySide6.QtCore import QEventLoop, QPoint, QTimer
    from PySide6.QtGui import QFontInfo, QImage, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    parts = [p for p in (os.environ.get('TWOBYTEASR_ACCEPTANCE_PARTS') or 'captions,settings').split(',') if p]
    page = None

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def seek(ms):
        page._seek(ms / 1000)
        wait(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        wait(1500)

    def text_band(rgb):
        """Height in pixels of the tallest band of rows holding caption white, and all bands."""
        white = (rgb[..., 0] > 200) & (rgb[..., 1] > 200) & (rgb[..., 2] > 200)
        rows = np.flatnonzero(white.sum(axis=1) >= 3)
        bands, begin = [], None
        for index, row in enumerate(rows):
            if begin is None:
                begin = row
            if index + 1 == len(rows) or rows[index + 1] - row > 3:
                bands.append(int(row - begin + 1))
                begin = None
        return (max(bands) if bands else 0), bands

    def as_rgb(picture):
        picture = picture.convertToFormat(QImage.Format.Format_RGB888)
        rows = np.frombuffer(bytes(picture.constBits()), np.uint8).reshape(picture.height(), picture.bytesPerLine())
        return rows[:, :picture.width() * 3].reshape(picture.height(), picture.width(), 3).astype(int)

    def workbench_share(name):
        """The tallest caption line as a share of the picture's height, from what the player shows."""
        path = output / f'{name}-player.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        wait(3000, until=path.is_file)
        wait(200)
        picture = QImage(str(path))
        whole = window.grab()
        painter = QPainter(whole)
        place = page.video.mapTo(window, QPoint(0, 0))
        painter.drawPixmap(place.x(), place.y(), page.video.width(), page.video.height(), QPixmap.fromImage(picture))
        painter.end()
        whole.save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')
        ratio = picture.width() / max(1, page.video.width())
        area = page.position_overlay._content_rect()
        part = picture.copy(round(area.x() * ratio), round(area.y() * ratio), round(area.width() * ratio),
                            round(area.height() * ratio))
        height, bands = text_band(as_rgb(part))
        return height / max(1, part.height()), dict(bands=bands, canvas=[part.width(), part.height()])

    def export_share(at_ms, width, height):
        """The export's ASS drawn by libass (ffmpeg) on the output size."""
        from ..exports.export_timeline import write_export_ass
        ass = output / 'export.ass'
        write_export_ass(page.project, ass, width=width, height=height)
        frame = output / f'export-{at_ms}.png'
        escaped = str(ass).replace('\\', '/').replace(':', '\\:')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=0x203040:s={width}x{height}:d=5:r=30',
                        '-vf', f"ass='{escaped}'", '-ss', f'{at_ms / 1000:.3f}', '-frames:v', '1', str(frame)],
                       check=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        result['shots'].append(frame.name)
        band, bands = text_band(as_rgb(QImage(str(frame))))
        return band / height, dict(bands=bands)

    def captions():
        settings = dict(page.project.render_settings)
        check('竖屏工程打开后字幕设计画布是画面的形状（608×1080）',
              (settings.get('play_res_x'), settings.get('play_res_y')) == (608, 1080), settings)
        page.timeline.set_visible_window(0, 6000)
        for name, at, what in (('two', 1500, '两条同时（字幕场景画）'), ('one', 3300, '一条（播放器画）')):
            seek(at)
            shown, seen = workbench_share(f'captions-{name}')
            made, drawn = export_share(at, 720, 1280)
            ratio = shown / made if made else 0
            result['metrics'][name] = dict(workbench=round(shown, 4), export=round(made, 4), ratio=round(ratio, 3),
                                           workbench_detail=seen, export_detail=drawn)
            check(f'{what}：工作台字高与导出一致（比值 0.8–1.25；改前约 0.32）', .8 <= ratio <= 1.25,
                  result['metrics'][name])

    def appearance():
        from ..app.application_settings import open_application_settings
        from ..app.application_settings_ui import ApplicationSettingsDialog
        seen = {}

        def grab():
            dialog = next((w for w in app.topLevelWidgets() if isinstance(w, ApplicationSettingsDialog) and w.isVisible()), None)
            if dialog is None or seen:
                return
            seen['open'] = True
            wait(800)
            dialog.ensure_section('外观')
            body = dialog.ui_font_choice
            scroll = body
            while scroll is not None and scroll.metaObject().className() != 'QScrollArea':
                scroll = scroll.parentWidget()
            if scroll is not None:
                scroll.ensureWidgetVisible(body, 50, 200)
            wait(600)
            dialog.grab().save(str(output / 'settings-appearance.png'))
            result['shots'].append('settings-appearance.png')
            seen['body'] = [body.itemText(i) for i in range(min(8, body.count()))]
            seen['accent'] = [dialog.accent_font_choice.itemText(i) for i in range(min(8, dialog.accent_font_choice.count()))]
            seen['installed'] = body.count()
            body.showPopup()
            wait(800)
            popup = body.view().window()
            whole = dialog.grab()
            painter = QPainter(whole)
            place = popup.mapToGlobal(QPoint(0, 0)) - dialog.mapToGlobal(QPoint(0, 0))
            painter.drawPixmap(place, popup.grab())
            painter.end()
            whole.save(str(output / 'settings-font-list.png'))
            result['shots'].append('settings-font-list.png')
            body.hidePopup()
            wait(300)
            dialog.reject()
        timer = QTimer(window)
        timer.timeout.connect(grab)
        timer.start(300)
        open_application_settings(window, initial_section='外观')
        timer.stop()
        check('设置 → 外观有「界面字体」「点缀字体」，列出随包字体', seen.get('open') and '猫啃什锦黑' in seen.get('body', [])
              and any('猫啃什锦黑' in item for item in seen.get('accent', [])), seen)

    def faces():
        from ..design import typography
        body = QFontInfo(app.font()).family()
        facts = dict(ui=typography.UI_FONT_FAMILIES[:2], accent=typography.PLAYFUL_FONT_FAMILIES[:2], app_font=body)
        check('重启后界面字体换成所选的猫啃什锦黑、点缀换成思源黑体',
              typography.UI_FONT_FAMILIES[0] == 'MaokenAssortedSans' and body == 'MaokenAssortedSans'
              and typography.PLAYFUL_FONT_FAMILIES[0] == 'Source Han Sans SC Heavy', facts)

    def run_all():
        nonlocal page
        try:
            window.showMaximized()
            wait(2500)
            shot('home')
            if 'faces' in parts:
                faces()
            window.open_studio_project(str(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])))
            studio = lambda: window.built_page('studio')  # noqa: E731
            ready = wait(120000, lambda: studio() is not None and studio().project is not None and studio().isVisible()
                         and not window._studio_loading_session.active and studio()._readiness.ready)
            if check('竖屏工程在工作台里打开', ready):
                page = studio()
                page.volume_slider.setValue(0)
                wait(3000)
                shot('workbench')
                for name, part in (('captions', captions), ('settings', appearance)):
                    if name in parts:
                        try:
                            part()
                        except Exception:  # noqa: BLE001
                            result['errors'].append(traceback.format_exc())
                        save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
