"""Real-window check of the 12-21 daily: the new looks, the library shelf and local translation ship and open.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261221`` (isolated data, offline, from
``scripts/verify_daily_20261221_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module changed since the 12-20 daily (f7120ef29) imports.
* L: the library opens from its loading page; the recent projects are dealt onto the shelf, every project is there.
* S: a project opens in the workbench; its tool panel is painted in a light and a dark theme.
* T: 「翻译字幕」 opens and 「用哪个翻译」 offers the local models and the person's own file; a file that is not a
  translation model is refused. Nothing is downloaded and no model runs.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = (
    'app.application_settings', 'app.application_settings_ui', 'app.ask_bunny_button', 'app.brand_bubble',
    'app.bunny_errands', 'app.bunny_howto', 'app.bunny_lookup', 'app.bunny_lore', 'app.bunny_manual',
    'app.bunny_pairings', 'app.bunny_tips', 'app.bunny_troubleshoot', 'app.home_ai_widgets', 'app.home_content',
    'app.home_content_tiles', 'app.home_language_panel', 'app.home_page', 'app.home_paint', 'app.home_pairing',
    'app.home_rhythm', 'app.home_studio_entry', 'app.home_tour', 'app.home_widgets', 'app.launch_motion',
    'app.launch_picture', 'app.launch_screen', 'app.newbie_tasks', 'app.pairing_book', 'app.pairing_desk',
    'app.pairing_sets', 'app.picture_ground', 'app.settings_recovery_notice', 'app.stage_retry',
    'app.theme_picker', 'app.tutorial_basics', 'app.tutorial_chapters', 'app.ui', 'app.ui_recognition',
    'app.window_chrome_widgets', 'caption_design.studio_theme_draft', 'caption_style.bulk_style_preparation',
    'caption_style.prepared_presentation', 'caption_style.studio_font_combo',
    'caption_style.studio_style_controller', 'caption_style.studio_style_panel',
    'caption_style.studio_style_widgets', 'caption_style.style_tiles', 'design.bunny_button_fx',
    'design.card_info', 'design.combo_items', 'design.combo_popup', 'design.compositor', 'design.home_colours',
    'design.home_qss', 'design.main_ui_theme', 'design.picture_theme', 'design.plate_paint',
    'design.presentation', 'design.shelf_qss', 'design.soft_dialog_qss', 'design.soft_qss',
    'design.soft_widgets', 'design.studio_qss', 'design.surface_qss', 'design.theme_gallery',
    'design.theme_manager', 'design.theme_palettes', 'design.theme_scopes', 'design.tray_colours',
    'design.ui_theme', 'exports.audio_export_ui', 'exports.export_plates', 'exports.export_setup_page',
    'exports.export_setup_widgets', 'exports.export_subtitle_page', 'exports.studio_export_ui',
    'exports.studio_subtitle_export', 'exports.subtitle_file_preview', 'exports.subtitle_text_options',
    'glossary.glossary_harvest_ui', 'glossary.term_library_ui', 'i18n_widgets',
    'local_models.local_translation', 'local_models.model_icons', 'providers.asr_http_transport',
    'providers.endpoint_limits', 'providers.http_pools', 'providers.llm_adapter', 'providers.provider_service',
    'providers.provider_stream', 'recognition.diagnosis_catalog', 'recognition.recognition_history',
    'recognition.recognition_plans', 'recognition.recognition_profiles', 'storage.settings',
    'studio.asset_card_look', 'studio.asset_vault_grid', 'studio.asset_vault_ui', 'studio.color_grading_ui',
    'studio.edged_controls', 'studio.hub_shelf', 'studio.hub_shelf_page', 'studio.library_arrival',
    'studio.loading_faces', 'studio.media_pool_view', 'studio.preview_foot_bar', 'studio.project_range_ui',
    'studio.series_folder_card', 'studio.studio_bunny_entry', 'studio.studio_cue_table',
    'studio.studio_find_replace', 'studio.studio_hub', 'studio.studio_loading', 'studio.studio_media_flow',
    'studio.studio_toolbar_layout', 'studio.studio_translation_dialog', 'studio.studio_workspace',
    'studio.term_strip', 'studio.timeline_bar_jia', 'studio.toolbar_audio_buttons', 'studio.toolbar_more_menu',
    'studio.translation_actions', 'studio.translation_engine_dialog', 'studio.vocal_separation_ui',
    'subtitle_rules.hymt_translation', 'subtitle_rules.polishing', 'subtitle_rules.recognition_translation',
    'subtitle_rules.subtitle_translation', 'system.processes',
)
NAMES = ('周末直播回放', '新歌练习室', '开箱第一弹', '长篇访谈', '旅行记录', '教程第三课', '年终总结')


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook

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
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def library():
        from ..projects.studio_project import StudioCue, StudioMedia, SubtitleProject, project_library_root, save_project
        from ..studio.library_arrival import LibraryArrival
        for n, name in enumerate(NAMES):
            folder = project_library_root() / name
            project = SubtitleProject(media=StudioMedia(path='', display_name=name, duration_ms=60_000),
                                      cues=[StudioCue(f'c{i}', i * 2000, i * 2000 + 1500, f'{name} {i}') for i in range(6)])
            save_project(project, folder / f'{name}.2byteproj')
            cover = QImage(640, 360, QImage.Format.Format_RGB32)
            painter, shade = QPainter(cover), QLinearGradient(0, 0, 640, 360)
            shade.setColorAt(0, QColor.fromHsv(n * 47 % 360, 110, 235))
            shade.setColorAt(1, QColor.fromHsv((n * 47 + 40) % 360, 150, 170))
            painter.fillRect(cover.rect(), shade)
            painter.end()
            (folder / 'preview').mkdir(exist_ok=True)
            cover.save(str(folder / 'preview' / 'project-cover.jpg'))
        left, plain = [], LibraryArrival.leave

        def leave(self):
            left.append(plain(self))
            return left[-1]

        LibraryArrival.leave = leave
        try:
            began = time.monotonic()
            window.open_studio_project(None, library=True)
            session = lambda: getattr(window, '_studio_loading_session', None)
            ready = wait(60000, lambda: session() is not None and session().state in {'failed', 'ready'})
            page = window.built_page('studio')
            here = ready and wait(20000, lambda: page.studio_empty.isVisible() and not page._hub_scan_pending
                                  and page.project_shelf.shelf.rowCount() >= len(NAMES))
            result['metrics']['library_s'] = round(time.monotonic() - began, 2)
            arrival = getattr(session().view, 'arrival', None)
            settled = wait(6000, lambda: arrival is None or not arrival.running())
        finally:
            LibraryArrival.leave = plain
        wait(1200)
        shot('library')
        shown = {str(row.get('path') or '') for row in page._hub_display_records}
        check('L: 工程库打开，七个工程都在书架上', here and sum(any(name in path for path in shown) for name in NAMES) == len(NAMES),
              dict(state=getattr(session(), 'state', None), cards=page.project_shelf.shelf.rowCount(), paths=sorted(shown)))
        check('L: 最近的工程从加载页铺到书架上，动画走完并收掉', left == [True] and settled, dict(left=left, settled=settled))

    def studio():
        from ..design.theme_manager import apply_theme, theme_key
        path = os.environ['TWOBYTEASR_STARTUP_PROJECT']

        def ready():
            page, session = window.built_page('studio'), getattr(window, '_studio_loading_session', None)
            return (page is not None and page.project is not None and page.isVisible()
                    and not bool(session is not None and getattr(session, 'active', False))
                    and getattr(page.__dict__.get('_readiness'), 'ready', True))

        began = time.monotonic()
        window.open_studio_project(path)
        done = wait(120000, ready)
        result['metrics']['studio_s'] = round(time.monotonic() - began, 2)
        if not check('S: 工程在工作台里打开', done):
            return
        page, before = window.built_page('studio'), theme_key()
        page.volume_slider.setValue(0)
        for key in ('bunny_night', 'bunny_day'):
            apply_theme(key)
            wait(2500)
            shot(f'studio-{key}')
            check(f'S: 换成「{key}」主题后工作台照常显示', theme_key() == key and page.isVisible() and page.cue_table.isVisible())
        apply_theme(before)
        wait(800)

    def translation():
        from ..local_models import local_translation as local
        from ..studio.translation_engine_dialog import TranslationEngineDialog
        page = window.built_page('studio')
        page._open_translation_dialog(scope='all')
        opened = wait(8000, lambda: getattr(page, '_translation_dialog', None) is not None
                      and page._translation_dialog.isVisible())
        if not check('T: 「翻译字幕」窗口打开，提供本机翻译', opened and page._translation_dialog.engine_button.isVisible()):
            return
        wait(700)
        dialog, seen = page._translation_dialog, {}
        shot('translation', dialog)

        def look():
            engine = next((w for w in app.topLevelWidgets() if isinstance(w, TranslationEngineDialog) and w.isVisible()), None)
            if engine is None:
                return
            poll.stop()
            try:
                seen['cards'] = {key: dict(shown=card.isVisible(), get=card.get.isVisible(), other=card.other.isVisible())
                                 for key, card in engine.cards.items()}
                wrong = output / 'not-a-model.gguf'
                wrong.write_bytes(b'not a model')
                engine.use_file(str(wrong))
                wait(500)
                seen['refused'], seen['selected'] = engine.message.text(), local.selected()
                shot('translation-engine', engine)
            except Exception:  # noqa: BLE001
                result['errors'].append('look: ' + traceback.format_exc())
            engine.accept()

        poll = QTimer()
        poll.timeout.connect(look)
        poll.start(200)
        QTimer.singleShot(20000, lambda: [w.reject() for w in app.topLevelWidgets() if isinstance(w, TranslationEngineDialog)])
        dialog.engine_button.click()
        poll.stop()
        cards = seen.get('cards') or {}
        models = [model.key for model in local.MODELS]
        check('T: 「用哪个翻译」列出 AI 服务、三个 Hy-MT3 和自己的文件，没下载的可以下载',
              set(cards) == {'', 'file', *models} and len(models) == 3 and all(card['shown'] for card in cards.values())
              and all(cards[key]['get'] for key in models), cards)
        check('T: 不是翻译模型的文件不会被选用，窗口说明原因', bool(seen.get('refused')) and seen.get('selected') == '',
              dict(message=seen.get('refused'), selected=seen.get('selected')))
        dialog.close()
        wait(400)

    def run_all():
        app.setProperty('reduceMotion', False)          # this computer may have its own animations switched off
        window.showNormal()
        window.resize(1640, 980)
        window.activateWindow()
        wait(2000)
        for step in (imports, library, studio, translation):
            began = time.monotonic()
            try:
                step()
            except Exception:  # noqa: BLE001
                result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
            result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
            save_result()
        page = window.built_page('studio')
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
