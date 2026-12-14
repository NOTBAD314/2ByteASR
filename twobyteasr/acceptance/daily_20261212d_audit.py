"""Real-window check of the fourth 12-12 daily: the term-library window and a batch of known issues, in the workbench.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261212d`` (isolated data, offline, from
``scripts/verify_daily_20261212d_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module changed since the third 12-12 daily (71d12de3) imports.
* F: the keyboard stays with the timeline after a project opens.
* T: 「这次用哪些词库」 shows what the captions use, writes a missing name into the library, and the choice is in the saved file.
* L: failed translations can be reached from the translation dialog one after another.
* R: turning a picture whose scale has keyframes writes no scale keyframe.
* M: the mask tool on a picture shows and edits the playhead's time.
* E: the track menu is in English when the app is.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = ('exports.av_validation', 'glossary.term_usage', 'glossary.term_window', 'glossary.translation_terms_ui',
           'recognition.cue_forced_alignment', 'storage.guarded_publish', 'studio.object_mask_ui',
           'studio.studio_find_replace', 'studio.studio_video_flow', 'timeline.studio_track_delete')
LINES = ('長離さん引けたのが一番うれしい', '最初は漂泊者って呼ばれるの慣れなくて', 'ブラント強すぎない？ブラント欲しい', '今日のコメント早いね')


def start(window, output: Path):
    from PySide6.QtCore import QTimer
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

    def settle(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.002)

    def wait(ms, until):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not until():
            app.processEvents()
            time.sleep(.002)
        return bool(until())

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def libraries():
        """Two libraries made here: one lacks a name the captions use."""
        import subtitle_core as legacy
        from ..glossary import multilingual_terms as terms
        legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, {'schema': 2, 'games': {
            'a1': {'game': '鸣潮', 'library_id': 'a1', 'mappings': []}, 'a2': {'game': '没用到的', 'library_id': 'a2', 'mappings': []}}})
        for library, source, target in (('a1', '長離', '长离'), ('a1', '漂泊者', '漂泊者'), ('a1', 'ブラント', ''), ('a2', '山田', '山田')):
            word = terms.concept(source, 'ja')
            if target:
                word['names']['zh-Hans'] = terms.name_record(target)
            terms.save_concept(legacy, library, word)
        return legacy

    def studio():
        from dataclasses import replace
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage, QPainter
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMenu, QWidget
        from .. import i18n
        from ..glossary.term_window import TermWindow
        from ..glossary.translation_terms import KEY
        from ..glossary.translation_terms_ui import project_widget
        from ..projects import studio_project as sp
        from ..projects.persistence_queue import queue_for
        from ..studio.studio_translation_dialog import SubtitleTranslationDialog
        from ..studio.video_keyframe_editor import MOTION
        from ..subtitle_rules import subtitle_translation as st
        from ..timeline.object_masks import EFFECT_KEY, Key, ObjectMask, Shape
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import create_video_track
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        legacy = libraries()
        page = window.studio_page
        window.showMaximized()
        window.open_studio_project(str(path))
        opened = wait(120000, lambda: page.project is not None and page.isVisible()
                      and not window._studio_loading_session.active and page._readiness.ready)
        check('工程在工作台里打开', opened)
        if not opened:
            return
        opened_studio.append(page)
        page.volume_slider.setValue(0)
        app.setActiveWindow(window)

        def shot(name, widget=None):
            (widget or window).grab().save(str(output / f'{name}.png'))
            result['shots'].append(f'{name}.png')

        # ---- F: cards built in the background leave the keyboard alone
        page.timeline.setFocus()
        settle(6000)
        focus = app.focusWidget()
        check('F: 打开工程 6 秒后键盘仍在时间轴', focus is page.timeline, type(focus).__name__)

        # ---- T: the term-library window
        host = QWidget(window)
        widget = project_widget(page, host)
        seen = {}

        def use():
            dialog = app.activeModalWidget()
            if not isinstance(dialog, TermWindow):
                QTimer.singleShot(100, use)
                return
            try:
                seen['read'] = wait(10000, lambda: dialog.usage is not None and dialog._suggestions_ready)
                seen['frameless'] = bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
                dialog.rows['a1'].translate.setChecked(True)
                wait(10000, lambda: dialog.state_of('長離')[0] == 'ready')
                seen['before'] = dialog.state_of('ブラント')[0]
                row = next(r for r in dialog.name_rows if r.source == 'ブラント')
                row.field.insert('布兰特')
                QTest.keyClick(row.field, Qt.Key.Key_Return)
                seen['marked'] = wait(10000, lambda: dialog.state_of('ブラント') == ('ready', '布兰特'))
                seen['note'] = dialog.note.text() if dialog.note.isVisible() else ''
                settle(300)
                shot('t-window', dialog)
                dialog.use_button.click()
            except Exception:  # noqa: BLE001
                result['errors'].append('term window: ' + traceback.format_exc())
                dialog.reject()
        QTimer.singleShot(200, use)
        widget.manage.click()
        chosen = page.project.generation_metadata.get(KEY) or {}
        check('T: 词库窗口没有系统标题栏，读出字幕里的词；补上的译名马上标色', seen.get('read') and seen.get('frameless')
              and seen.get('before') == 'missing' and seen.get('marked') and not seen.get('note'), seen)
        written = '布兰特' in Path(legacy.LEARNED_TERMS_PATH).read_text('utf-8')
        check('T: 译名写进了词库文件', written)
        queue = queue_for(page)
        before = queue.jobs_started
        page.studio_save_button.click()
        saved = wait(30000, lambda: queue.jobs_started > before and not queue.busy)
        on_disk = sp.load_project(path).generation_metadata.get(KEY) or {}
        check('T: 「就用这些」写进工程并存进文件', saved and chosen.get('concept_library_ids') == ['a1']
              == on_disk.get('concept_library_ids') and chosen.get('enabled'), dict(shown=chosen, disk=on_disk))

        # ---- L: from a failure to its caption
        project = page.project
        st.apply_translation_result(project, st.TranslationResult(target='zh-Hans', model='fixture', provider='fixture',
            failed={'c5': 'missing', 'c2': 'missing'}, sources={cue.id: cue.text for cue in project.cues}))
        dialog = SubtitleTranslationDialog(page)
        dialog.show()
        settle(500)
        offered = dialog.locate_failed_button.isVisible()
        shot('l-failed', dialog)
        places = []
        for _ in range(2):
            dialog.locate_failed_button.click()
            settle(400)
            places.append(page.selected_cue_ids())
        dialog.close()
        dialog.deleteLater()
        check('L: 翻译失败的字幕能一条条定位过去', offered and places == [['c2'], ['c5']], places)

        # ---- R and M: a picture with scale keyframes and a moving mask
        still = path.parent / 'still.png'
        image = QImage(640, 360, QImage.Format.Format_RGB888)
        image.fill(QColor('#c05060'))
        painter = QPainter(image)
        for x in range(16):
            for y in range(9):
                if (x + y) % 2:
                    painter.fillRect(x * 40, y * 40, 40, 40, QColor('#f0d060'))
        painter.end()
        image.save(str(still))
        box = lambda left: Shape.box('rect', (left, .2, left + .25, .8))  # noqa: E731
        moving = replace(ObjectMask.new(0, box(.05), 6000), use='cutout').with_keys([Key(4000, box(.65))])
        scale = {k: [[0, .9, 'linear'], [4000, 1.03457, 'linear']] for k in ('scale_x', 'scale_y')}

        def put(working):
            working.media_pool.append(sp.MediaAsset('still', str(still), duration_ms=5000,
                                                    video_metadata=dict(has_video=True, width=640, height=360)))
            create_video_track(working)
            clip = sp.VideoClip('picture', 'still', source_out_ms=6000, timeline_out_ms=6000)
            clip.effects = {EFFECT_KEY: [moving.to_dict()], MOTION: scale}
            working.video_tracks[-1].clips.append(clip)
        page.undo_stack.push(media_graph_command(page.project, '放图片', put))
        settle(1000)
        live = lambda: next((t, c) for t in page.project.video_tracks for c in t.clips if c.id == 'picture')  # noqa: E731
        track, clip = live()
        page._seek(2.0)
        settle(1000)
        page._video_clip_selected(track.id, clip.id)
        settle(1000)
        page._refresh_video_transform_panel()
        page.video_rotation.setValue(12)
        page.video_rotation.editingFinished.emit()
        settle(500)
        check('R: 缩放有关键帧时改旋转，缩放关键帧不变', live()[1].transform.rotation == 12 and live()[1].effects[MOTION] == scale,
              dict(rotation=live()[1].transform.rotation, keys=live()[1].effects[MOTION]))
        page.object_mask_button.click()
        masks = page.video.object_masks
        ready = wait(15000, lambda: masks.frame is not None and masks.target and masks.target[1].id == 'picture' and masks.frame.ms == 2000)
        shown = masks.frame.ms if masks.frame is not None else None
        settle(800)
        shot('m-mask')
        masks.selected = moving.id
        masks.commit_shape(box(.4))
        settle(500)
        keys = [k['ms'] for k in live()[1].effects[EFFECT_KEY][0]['keys']]
        check('M: 图片上会动的蒙版，开着工具时显示并编辑播放头那一刻', ready and keys == [0, 2000, 4000], dict(frame=shown, keys=keys))

        # ---- E: the menu in another language
        i18n.save_language('en')
        i18n.apply_ui_language(window)
        settle(800)
        words = []

        def read():
            menu = app.activePopupWidget()
            if not isinstance(menu, QMenu):
                QTimer.singleShot(100, read)
                return
            words.extend(a.text() for a in menu.actions() if a.text())
            shot('e-menu', menu)
            menu.close()
        QTimer.singleShot(200, read)
        page._show_video_track_menu(live()[0].id, 'picture', window.mapToGlobal(window.rect().center()))
        check('E: 英文界面的轨道菜单没有中文', words and not [w for w in words if any('\u4e00' <= ch <= '\u9fff' for ch in w)], words)

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            settle(2000)
            for step in (imports, studio):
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
