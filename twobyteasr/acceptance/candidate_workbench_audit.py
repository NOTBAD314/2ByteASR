"""Real-window check of 「字幕候选作品工作台」 (``caption_design/theme_concept_dialog.py``), without any AI request.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=candidate-workbench`` (isolated data, made-up candidates from
``scripts/verify_candidate_workbench_headed.py``). The window is opened by the app's own controller; only the two
revision routes and the renderer are stand-ins. Keys and clicks go to the window; the pointer is not moved.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRect, Qt, QTimer
    from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QMouseEvent, QMovie
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook
    page = dialog = None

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
        timer.setInterval(10)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def shot(name):
        wait(120)
        dialog.grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def key(code, text='', kinds=(QEvent.Type.KeyPress, QEvent.Type.KeyRelease)):
        target = dialog.focusWidget() or dialog
        for kind in kinds:
            app.sendEvent(target, QKeyEvent(kind, code, Qt.KeyboardModifier.NoModifier, text))

    def click(widget):
        centre = QPointF(widget.rect().center())
        for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
            app.sendEvent(widget, QMouseEvent(kind, centre, QPointF(widget.mapToGlobal(centre)), Qt.MouseButton.LeftButton, buttons,
                                              Qt.KeyboardModifier.NoModifier))

    def chips():
        row = dialog.rail.change.chips_row
        return [row.itemAt(index).widget() for index in range(row.count())]

    def in_window(widget):
        return dialog.rect().contains(QRect(widget.mapTo(dialog, QPoint(0, 0)), widget.size()))

    def cut_off():
        """Buttons whose words do not fit, and buttons of the same column that lie on each other."""
        found, places = [], []
        for button in dialog.findChildren(QPushButton):
            if not button.isVisible() or not button.text():
                continue
            room = button.width() - (button.iconSize().width() + 4 if not button.icon().isNull() else 0)
            if button.fontMetrics().horizontalAdvance(button.text()) > room:
                found.append(button.text())
            seen = button.visibleRegion().boundingRect()            # a scrolled column shows only a part of it
            if seen.isEmpty():
                continue
            if seen.width() < button.width():
                found.append(button.text() + ' …')
            place = seen.translated(button.mapTo(dialog, QPoint(0, 0)))
            found += [f'{button.text()} / {other}' for other, taken in places if taken.adjusted(1, 1, -1, -1).intersects(place.adjusted(1, 1, -1, -1))]
            places.append((button.text(), place))
        return found

    # ---- what stands in for the AI and for the renderer
    made, asked, answer = {}, [], SimpleNamespace(with_=None, seconds=2.5)

    def stand_in(route):
        def work(_ledger, candidate_id, feedback, _settings, *, stage_callback=None, revision_kind='', cancel_check=None, **_options):
            asked.append(dict(route=revision_kind or route, candidate=candidate_id, feedback=feedback))
            end = time.monotonic() + answer.seconds
            while time.monotonic() < end:
                if cancel_check and cancel_check():
                    raise ValueError('已取消')
                time.sleep(.05)
            if isinstance(answer.with_, Exception):
                raise answer.with_
            return SimpleNamespace(source='concepts', concepts=[copy.deepcopy(answer.with_)], quality={}, brief={})
        return work

    def open_window():
        nonlocal dialog
        from ..caption_design import authored_preview, authored_visual_revision
        authored_visual_revision.redesign_candidate = stand_in('redo')
        authored_visual_revision.revise_candidate = stand_in('move')
        authored_preview.render_candidate_preview = lambda concept, *_, **__: dict(motion=concept['motion_preview'], picture='', full_frame='')
        made.update(json.loads((output / 'candidates' / 'candidates.json').read_text('utf-8')))
        page.ai_prompt.setPlainText('泰拉瑞亚风格')
        drafts = page._theme_drafts()
        drafts.begin(page._ai_request_generation, page.project.cues[0].id)
        drafts.generation_running = False
        drafts.design = dict(concepts=[copy.deepcopy(made[name]) for name in 'ABC'])
        began = time.perf_counter()
        drafts._concepts_ready(drafts.operation, {})
        dialog = drafts._concept_dialog
        result['metrics']['open_ms'] = round((time.perf_counter() - began) * 1000)
        wait(600)
        return drafts

    def ready():
        frameless = bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        check('窗口用软件自己的外框，由工坊的控制器打开', dialog.isVisible() and frameless and dialog.window_buttons.isVisible())
        began = time.monotonic()
        from ..caption_design.candidate_stage import MINE
        check('字幕下面铺的是自己的画面', wait(60000, lambda: not dialog.picture.scene.isNull()) and dialog.picture.ground == MINE,
              dict(ground=dialog.picture.ground, size=dialog.picture.scene.size().toTuple()))
        check('现在的字幕也取到了，旁边多一张卡片', wait(60000, lambda: not dialog.picture.present.isNull()) and dialog.present_card.isVisible())
        result['metrics']['scene_and_present_s'] = round(time.monotonic() - began, 1)
        check('三个都能用，主按钮是采用', dialog.overview.text() == '3 个都能用了' and dialog.primary.text() == '采用这个字幕', dialog.overview.text())
        dialog.seek_frame(70)
        shot('1-ready')
        check('没有放不下的字，也没有叠在一起的按钮', not cut_off(), cut_off())

    def switching():
        dialog.toggle_play()
        wait(400)
        rows, spent = [], []
        for code, row in ((Qt.Key.Key_2, 1), (Qt.Key.Key_3, 2), (Qt.Key.Key_1, 0)):
            before, began = dialog.movie.currentFrameNumber(), time.perf_counter()
            key(code)
            spent.append(round((time.perf_counter() - began) * 1000, 1))
            after = dialog.movie.currentFrameNumber()
            rows.append(dict(to=dialog.current_concept()['id'], before=before, after=after, running=dialog.movie.state() == QMovie.MovieState.Running,
                             right=dialog.candidate_list.currentRow() == row))
            if row == 1:
                shot('2-switched-while-playing')
            if row == 2:
                shot('2-hard-to-read-note')
                check('底板偏大的那稿说了出来，第一条建议就是收小它', dialog.rail.notes.isVisible() and chips()[0].suggestion.key == 'plate-size', dialog.rail.notes.text())
            wait(250)
        check('播放中按 1/2/3 换稿，接着同一刻往下放', all(row['right'] and row['running'] and abs(row['after'] - row['before']) <= 2 for row in rows), rows)
        result['metrics']['switch_ms'] = spent
        key(Qt.Key.Key_Space, ' ', (QEvent.Type.KeyPress,))
        held = dialog.picture.show_present
        shot('3-space-held')
        key(Qt.Key.Key_Space, ' ', (QEvent.Type.KeyRelease,))
        check('按住空格看现在的字幕，松开就回来', held and not dialog.picture.show_present)
        click(dialog.rail.moves[0])
        frames = []
        dialog.movie.frameChanged.connect(frames.append)
        wait(260)
        shot('4-entrance-playing')
        wait(1300)
        check('点「入场」只反复播入场', dialog.part == 0 and frames and max(frames) <= 14 and sum(b < a for a, b in zip(frames, frames[1:])) >= 1, frames[:60])
        click(dialog.rail.moves[0])
        dialog.seek_frame(70)

    def writing():
        change = dialog.rail.change
        offered = [chip.suggestion for chip in chips()]
        click(chips()[0])
        check('点一下建议，输入框里写好一句', change.text.toPlainText() == offered[0].sentence and change.send_button.isEnabled(), change.text.toPlainText())
        wait(200)
        event = QInputMethodEvent()
        event.setCommitString('再粗一点，金色的 1 2')
        change.text.setFocus()
        app.sendEvent(change.text, event)
        key(Qt.Key.Key_Space, ' ')
        key(Qt.Key.Key_2, '2')
        text = change.text.toPlainText()
        check('中文接着打；输入时空格和数字只是字', text.endswith('金色的 1 2 2') and dialog.current_concept()['id'] == 'A' and not dialog.picture.show_present, text)
        shot('5-suggestion-and-typed')
        return [dict(label=row.label, sentence=row.sentence) for row in offered]

    def changing(drafts):
        others = copy.deepcopy(drafts.design['concepts'][1:])
        answer.with_ = made['A-gold']
        wanted = dialog.rail.change.text.toPlainText()
        click(dialog.rail.change.send_button)
        check('点「改这一稿」马上有回应，主按钮变成停止', dialog.primary.text() == '停止这一稿' and bool(dialog.action_feedback.text()),
              [dialog.primary.text(), dialog.action_feedback.text()])
        wait(1300)
        check('改的时候原来那稿照样能看', dialog.movie is not None and dialog.status.text() == '正在改' and dialog.notice.isVisible(), dialog.notice_text.text())
        shot('6-changing')
        dialog.hide()
        wait(100)
        dialog.show()
        done = wait(15000, lambda: not drafts.generation_running and dialog.current_concept()['authored_theme'] == made['A-gold']['authored_theme'])
        wait(400)
        check('改好的换上来；另外两稿一个字没变', done and drafts.design['concepts'][1:] == others and [row['candidate'] for row in asked] == ['A'])
        check('写的话原样交出去，走只改外观的路', asked and asked[0]['route'] == 'art_revision' and asked[0]['feedback'] == wanted.strip(), asked)
        check('说一声做好了，输入框清空', '做好了' in dialog.action_feedback.text() and not dialog.rail.change.text.toPlainText(), dialog.action_feedback.text())
        dialog.seek_frame(70)
        shot('7-changed')
        answer.with_, answer.seconds = ValueError('材质增强改变了保护的结构或动作：motionSpec'), .6
        dialog.rail.change.text.setPlainText('底框再实一点，动作别动')
        click(dialog.rail.change.send_button)
        wait(15000, lambda: not drafts.generation_running)
        wait(300)
        check('没改成时原来那稿照样能用，原因是白话，写的话还在', dialog.primary.text() == '采用这个字幕' and '没有换上去' in dialog.action_feedback.text()
              and dialog.rail.change.text.toPlainText() and dialog.rail.change.send_button.isEnabled(), dialog.action_feedback.text())
        shot('8-change-failed')
        answer.seconds = 8
        click(dialog.rail.change.send_button)
        wait(700)
        click(dialog.primary)
        check('停得下来', wait(6000, lambda: dialog.primary.text() == '采用这个字幕') and not drafts.generation_running,
              [dialog.primary.text(), dialog.action_feedback.text(), drafts.phase])
        shot('9-stopped')
        dialog.rail.change.text.clear()

    def unfinished():
        """One still being made and one that failed, as the first generation leaves them."""
        a, b, c = (copy.deepcopy(made[name]) for name in 'ABC')
        for concept in (b, c):
            for name in ('authored_theme', 'motion_preview', 'preview_integrity_verified', 'technical_status'):
                concept.pop(name)
        b.update(pending=True, technical_status='pending')
        c.update(technical_status='failed', technical_errors=[dict(category='motion_structure', actual='transformOrigin at track level')])
        dialog.update_concepts([a, b, c], {})
        dialog.set_task_states({'B': dict(status='running', started_monotonic=time.monotonic() - 41, activity=dict(output_chars=900, production_state='正在写字面和材质')),
                                'C': dict(status='failed', error='transformOrigin at track level', category='motion_structure')})
        key(Qt.Key.Key_2)
        wait(1200)
        check('正在做的说到了哪一步、多久了', dialog.rail.steps.isVisible() and '41' in dialog.rail.steps.spent.text() or '42' in dialog.rail.steps.spent.text(),
              dialog.rail.steps.spent.text())
        shot('10-being-made')
        key(Qt.Key.Key_3)
        wait(200)
        check('没做完的说清原因和能做什么，技术原文在「源码与诊断」', '动不起来' in dialog.note.text.text() and dialog.rail.ways_card.isVisible()
              and 'transformOrigin' in dialog.details['源码与诊断'].toPlainText(), dialog.note.text.text())
        shot('11-failed')
        click(next(way for way in dialog.rail.ways if way.mode == 'redo'))
        wait(300)
        check('「换个方向重做」在同一个窗口里写', dialog.rail.change.isVisible() and dialog.rail.change.redo and dialog.focusWidget() is dialog.rail.change.text)
        shot('12-redo')
        key(Qt.Key.Key_Escape)
        dialog._set_redo(False)

    def sizes_and_themes():
        from ..design.theme_manager import apply_theme, theme_key
        dialog.update_concepts([copy.deepcopy(made[name]) for name in 'ABC'], {})
        dialog.set_task_states({})
        key(Qt.Key.Key_1)
        usual = dialog.size()
        dialog.resize(dialog.minimumSize())
        wait(400)
        dialog.seek_frame(70)
        check('最小窗口里主按钮和播放都在，没有叠住', in_window(dialog.primary) and in_window(dialog.play_button) and dialog.picture.width() > 300 and not cut_off(),
              dict(size=dialog.size().toTuple(), picture=dialog.picture.size().toTuple(), cut=cut_off()))
        shot('13-narrow')
        dialog.rail.scroll.verticalScrollBar().setValue(9999)
        shot('14-narrow-scrolled')
        dialog.rail.scroll.verticalScrollBar().setValue(0)
        dialog.resize(usual)
        before = theme_key()
        for number, name in ((15, 'warm'), (16, 'frost')):
            apply_theme(name, app)
            wait(400)
            dialog.seek_frame(70)
            dialog.rail.change.text.clear()
            click(chips()[1])
            shot(f'{number}-{name}')
            check(f'{name}：浅色主题下没有放不下的字', not cut_off(), cut_off())
        apply_theme(before, app)
        wait(300)
        dialog.rail.change.text.clear()
        dialog.ground_bar.buttons[1].click()
        dialog.view_bar.buttons[1].click()
        wait(200)
        shot('17-close-up')
        click(dialog.rail.source)
        wait(200)
        shot('18-source')

    def ending(drafts):
        chosen = []
        drafts.render = lambda: chosen.append(copy.deepcopy(drafts.current.theme))      # the browser is not part of this check
        dialog.rail.pages.setCurrentIndex(0)
        drafts.design['concepts'] = [copy.deepcopy(made[name]) for name in 'ABC']
        drafts.phase = 'CHOOSING'
        dialog.update_concepts(drafts.design['concepts'], {})
        told = dialog.action_feedback.text()
        key(Qt.Key.Key_3)
        click(dialog.later)
        wait(200)
        check('停下来以后不再说没通过检查', '没有通过检查' not in told, told)
        check('「先留着」只关窗口，什么都没套用', not dialog.isVisible() and not chosen)
        drafts.cancel_event = threading.Event()                 # what 「检查视觉审核结果」 and a new attempt do after a stop
        drafts._concepts_ready(drafts.operation, {})
        wait(200)
        check('再打开还是那三稿', dialog.isVisible() and dialog.candidate_list.count() == 3)
        click(dialog.primary)
        wait(300)
        picked = dialog.current_concept()['name']
        check('采用的就是正在看的那一稿', chosen and chosen[0]['name'] == picked and not dialog.isVisible(), [picked, [row.get('name') for row in chosen]])

    def run_all():
        nonlocal page
        try:
            from ..playback import mpv_graphics
            if os.environ.get('TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO') == '1':
                mpv_graphics.remembered = lambda identity, *, now=None: 3
            window.showMaximized()
            wait(1500)
            window.open_studio_project(str(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])))
            studio = lambda: window.built_page('studio')  # noqa: E731
            if check('工程在工作台里打开', wait(120000, lambda: studio() is not None and studio().project is not None and studio().isVisible()
                                          and not window._studio_loading_session.active and studio()._readiness.ready)):
                page = studio()
                page.volume_slider.setValue(0)
                wait(1500)
                drafts = open_window()
                for part in (ready, switching, lambda: result['metrics'].update(suggested=writing()), lambda: changing(drafts), unfinished,
                             sizes_and_themes, lambda: ending(drafts)):
                    try:
                        part()
                    except Exception:  # noqa: BLE001
                        result['errors'].append(traceback.format_exc())
                    save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a made project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
