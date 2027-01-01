"""Real-window check of the 12-14 daily: the AI 剪辑 window's new look, Heavy emphasis everywhere, and Codex's round.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261214`` (isolated data, offline, from
``scripts/verify_daily_20261214_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module changed since the 12-13 daily (f8f6c7b3) imports.
* H: a widget sheet asking for weight 800 draws in the bundled Heavy face (the start installs the hook).
* A: the AI 剪辑 window opens on the generated project: 猫啃 title, darker panels than the window, a hand-written sheet
  becomes cards with real thumbnails (the packaged ffmpeg), 「应用到时间轴」 is one undo step and undo takes the
  sheet file back.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = ('app.bunny_errands', 'app.bunny_loop_player', 'app.bunny_puck', 'app.idle_prepare', 'app.modal_host_widgets',
           'app.ui', 'app.ui_recognition', 'caption_style.caption_transform_panel', 'caption_style.layer_geometry',
           'design.bunny_loop', 'design.dialog_surface_motion', 'design.frame_clock', 'design.press_motion',
           'design.transitions', 'design.typography', 'exports.cut_interchange', 'exports.effect_stream',
           'glossary.glossary_proofread', 'glossary.proofread_caption_list', 'glossary.proofread_decisions',
           'local_mcp.mcp_stdio', 'local_mcp.production', 'local_mcp.production_cut', 'local_mcp.production_cut_tools',
           'local_models.bundle_summary', 'local_models.model_icons', 'local_models.model_loading_surface',
           'local_models.model_workshop', 'local_models.optional_components_ui', 'media.footage_index',
           'media.smart_object_mask', 'playback.playback_gc_budget', 'playback.rolling_preview',
           'playback.video_decode_worker', 'projects.studio_revisions', 'providers.provider_input_budget',
           'studio.ai_actions', 'studio.ai_cut_ui', 'studio.ai_rough_cut', 'studio.chapter_bar_ui', 'studio.parenting_ui',
           'studio.rough_cut_timeline', 'studio.cut_panel', 'studio.studio_cut_flow', 'studio.studio_autocut', 'studio.studio_loading',
           'studio.studio_rough_cut_marks', 'studio.studio_ui', 'studio.studio_video_flow', 'studio.studio_workspace',
           'studio.tool_tab_bar', 'timeline.cut_ai', 'timeline.cut_board', 'timeline.cut_cli', 'timeline.cut_compile',
           'timeline.cut_sheet', 'timeline.studio_commands')
LINES = ('又又又和美少女携手拯救世界了', '这次分配到的身份是车队领队', '在天灾肆虐', '机骸横行的近未来')


def sheet_for(project):
    from ..timeline import cut_sheet as cs
    cues = sorted(project.cues, key=lambda cue: cue.start_ms)
    return {'format': cs.FORMAT, 'title': '验收', 'fps': 24, 'size': [640, 360],
            'media': {'film': {'path': project.media.path, 'note': '测试片'}},
            'shots': [{'id': 's1', 'picture': [{'media': 'film', 'in': 0, 'audio': 'off'}], 'reason': '脚本1：开场',
                       'quote': cues[0].text},
                      {'id': 's2', 'at': {'cue': cues[3].id}, 'picture': [{'media': 'film', 'in': 6, 'audio': 'off'}],
                       'layers': [{'kind': 'title', 'text': '字卡', 'at': 0, 'dur': 'shot'}],
                       'reason': '脚本2：字卡', 'quote': cues[3].text}],
            'end': {'cue': cues[6].id, 'edge': 'end', 'offset': 0.2}}


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, opened_studio = sys.excepthook, []
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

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

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def heavy():
        from PySide6.QtGui import QFontInfo
        from PySide6.QtWidgets import QLabel
        label = QLabel('章节向导', window)
        label.setStyleSheet('font-size: 15px; font-weight: 800;')
        label.ensurePolished()
        family = QFontInfo(label.font()).family()
        check('H: 控件样式表写 800 字重就用随包思源黑体 Heavy', 'Heavy' in family,
              dict(sheet=label.styleSheet()[:160], family=family))
        label.deleteLater()

    def ai_cut():
        from PySide6.QtGui import QColor, QFontInfo
        from PySide6.QtWidgets import QFrame, QLabel
        from ..studio.ai_cut_ui import open_ai_cut
        from ..timeline import cut_compile as cc
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        page = window.studio_page
        window.open_studio_project(str(path))
        opened = wait(120000, lambda: page.project is not None and page.isVisible()
                      and not window._studio_loading_session.active and page._readiness.ready)
        check('A: 工程在工作台里打开', opened)
        if not opened:
            return
        opened_studio.append(page)
        page.volume_slider.setValue(0)
        dialog = open_ai_cut(page)
        check('A: 「AI 剪辑」窗口打开', dialog is not None and wait(5000, dialog.isVisible))
        if dialog is None:
            return
        title = dialog.findChild(QLabel, 'aiCutTitle')
        family = QFontInfo(title.font()).family() if title else ''
        check('A: 窗口标题用猫啃什锦黑', 'Maoken' in family, family)
        panels = dialog.findChildren(QFrame, 'aiCutPanel')
        picture = dialog.grab().toImage()
        if len(panels) == 2:
            window_tone = QColor(picture.pixel(6, dialog.height() // 2)).lightness()
            board = panels[1]                                  # still empty: its own colour at the left margin
            spot = board.mapTo(dialog, board.rect().topLeft())
            panel_tone = QColor(picture.pixel(spot.x() + 6, spot.y() + board.height() // 2)).lightness()
            check('A: 两块面板和窗口底色分得开', abs(window_tone - panel_tone) >= 6,
                  dict(window=window_tone, panel=panel_tone))
        else:
            check('A: 两块面板和窗口底色分得开', False, f'{len(panels)} panels')
        began = time.monotonic()
        shown = dialog.show_sheet(sheet_for(page.project))
        cards = dialog.board.cards
        check('A: 手写剪辑稿排成两张镜头卡片', shown and [card.id for card in cards] == ['s1', 's2'],
              [card.id for card in cards])
        got = wait(60000, lambda: len(dialog.board.pictures) + len(dialog.board.failed) >= 2)
        result['metrics']['thumbnails_s'] = round(time.monotonic() - began, 1)
        check('A: 卡片缩图用包里的 ffmpeg 取到了', got and len(dialog.board.pictures) >= 2,
              dict(pictures=len(dialog.board.pictures), failed=sorted(dialog.board.failed)))
        wait(600)
        shot('a-ai-cut', dialog)
        sidecar = cc.sidecar_path(path)
        steps = page.undo_stack.count()
        dialog.apply()
        check('A: 应用到时间轴是一步撤销，剪辑稿存在工程旁边',
              page.undo_stack.count() == steps + 1 and sidecar.is_file(),
              dict(before=steps, after=page.undo_stack.count(), sheet=sidecar.is_file()))
        wait(400)
        shot('a-applied', dialog)
        page.undo_stack.undo()
        check('A: 撤销后剪辑稿文件也退回（原来没有就删掉）', not sidecar.exists())
        dialog.close()

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(2000)
            for step in (imports, heavy, ai_cut):
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        page = opened_studio[-1] if opened_studio else None
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
