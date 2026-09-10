"""Opt-in normal-app verification of toolbar routes and transient shuttle state."""
from __future__ import annotations
import json
import time
import traceback
from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def start(window, out):
    page = window.studio_page
    result = {'passed': False, 'checks': [], 'snapshots': [], 'playback_limit_seconds': 15, 'audio': 'silent source and volume=0'}
    def check(name, condition, detail=None):
        result['checks'].append({'name':name,'passed':bool(condition),'detail':detail})
        if not condition:
            raise AssertionError(name)
    def wait_for(predicate, seconds=4):
        deadline = time.monotonic()+seconds
        while not predicate() and time.monotonic()<deadline:
            QTest.qWait(20)
        return bool(predicate())
    def snapshot(name):
        clock = page.video.playback_position_snapshot()
        value = dict(name=name, paused=page.video._paused, shuttle=getattr(page,'_shuttle_rate',None),
            effective=getattr(page,'_shuttle_speed',1), ui=page.speed_box.currentData(), video=clock.playback_rate,
            startup=page.video._startup_state, buffered=page.video._buffered_play_pending,
            buffer_ready=page._playback_buffers_ready(), source_dead=page.video.playback_source_dead,
            compositor=page.video_compositor.performance_snapshot(),
            audio_request=dict(page.audio_engine._last_payload), audio=page.audio_engine.telemetry_snapshot())
        result['snapshots'].append(value)
        return value
    def rate_is(value):
        state = page.video.playback_position_snapshot()
        return (abs(float(state.playback_rate)-value)<.001 and page.speed_box.currentData()==value
                and abs(float(page.audio_engine._last_payload.get('transport_rate',1))-value)<.001)
    def focus():
        window.raise_(); window.activateWindow(); page.timeline.setFocus()
        QTest.qWait(30)
    def key(value):
        focus(); QTest.keyClick(page.timeline, value); QTest.qWait(50)
    def play_button():
        QTest.mouseClick(page.play_button, Qt.MouseButton.LeftButton); QTest.qWait(50)
    def dialog_action(button, kind, operation):
        errors = []
        def inspect():
            dialog = QApplication.activeModalWidget()
            try:
                check('existing '+kind.__name__+' opened', isinstance(dialog,kind))
                operation(dialog)
            except Exception:
                errors.append(traceback.format_exc())
            finally:
                if dialog is not None and dialog.isVisible(): dialog.reject()
        QTimer.singleShot(200, inspect)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        if errors: raise AssertionError(errors[0])
    def run():
        try:
            from .studio_find_replace import FindReplaceDialog
            from .studio_shortcuts import ShortcutSettingsDialog
            check('startup media ready', wait_for(lambda: page.project is not None and page.video._startup_state=='READY',8))
            page.volume_slider.setValue(0)
            page.video.set_paused(True)
            check('replacement entry visible', page.studio_find_replace_button.isVisible())
            check('shortcut entry visible', page.studio_shortcut_entry_button.isVisible())
            check('review and assistant retained in overflow', page.review_mode_button in page._studio_toolbar_overflow_widgets and page.studio_clip_assistant_button in page._studio_toolbar_overflow_widgets)
            check('new entries use library icons', not page.studio_find_replace_button.icon().isNull() and not page.studio_shortcut_entry_button.icon().isNull())
            result['toolbar_geometry'] = {button.text(): {'width': button.width(), 'size_hint': button.sizeHint().width(),
                'height': button.height(), 'font': button.font().toString(), 'focus_policy': int(button.focusPolicy())}
                for button in (page.studio_find_replace_button,page.studio_shortcut_entry_button,page.studio_export_button)}
            check('new toolbar labels fit', all(button.width()>=button.sizeHint().width()
                for button in (page.studio_find_replace_button,page.studio_shortcut_entry_button)))
            check('toolbar height font and focus match',all(button.height()==page.studio_export_button.height()
                and button.font()==page.studio_export_button.font() and button.focusPolicy()==page.studio_export_button.focusPolicy()
                for button in (page.studio_find_replace_button,page.studio_shortcut_entry_button)))
            toolbar_buttons=(page.studio_find_replace_button,page.studio_shortcut_entry_button,page.studio_export_button)
            check('adjacent toolbar buttons do not overlap', all(
                left.mapTo(page,QPoint(0,0)).x()+left.width()<=right.mapTo(page,QPoint(0,0)).x()
                for left,right in zip(toolbar_buttons,toolbar_buttons[1:])))
            page.grab().save(str(out/'toolbar.png'))
            def replace(dialog):
                dialog.find_edit.setFocus(); QTest.keyClicks(dialog.find_edit,'alpha')
                dialog.replace_edit.setFocus(); QTest.keyClicks(dialog.replace_edit,'beta')
                QTest.mouseClick(dialog.preview_button,Qt.MouseButton.LeftButton)
                QTest.mouseClick(dialog.all_button,Qt.MouseButton.LeftButton)
                check('existing batch replacement works', page.project.cues[0].text=='beta 回归字幕')
                dialog.grab().save(str(out/'batch-replace.png'))
            dialog_action(page.studio_find_replace_button,FindReplaceDialog,replace)
            page.undo_stack.undo()
            check('replacement undo',page.project.cues[0].text=='alpha 回归字幕')
            def shortcuts(dialog):
                check('same shortcut source',dialog.values()['forward']==page._shortcut_values['forward'])
                dialog.grab().save(str(out/'shortcut-settings.png'))
            dialog_action(page.studio_shortcut_entry_button,ShortcutSettingsDialog,shortcuts)
            for lanes in (1,2):
                if lanes==2:
                    page.undo_stack.setClean()
                    page.open_project(out/'v2.2byteproj',skip_dirty_guard=True)
                    check('V2 project ready',wait_for(lambda:page.project_path==out/'v2.2byteproj' and page.video._startup_state=='READY'
                          and not getattr(getattr(page,'_readiness',None),'active',False),8))
                page.volume_slider.setValue(0)
                check(f'{lanes} video tracks loaded',len(page.project.video_tracks)==lanes)
                for scenario in ('buttons','space','repeat_L','eof','seek'):
                    page.video.set_paused(True)
                    page._set_speed(1.)
                    page._seek(29.6 if scenario=='eof' else 1.)
                    QTest.qWait(180)
                    check(f'V{lanes}/{scenario} paused buffers ready',wait_for(page._playback_buffers_ready,6))
                    began=time.monotonic()
                    key(Qt.Key.Key_L)
                    if scenario!='eof': key(Qt.Key.Key_L)
                    if scenario=='repeat_L': key(Qt.Key.Key_L);key(Qt.Key.Key_L)
                    check(f'V{lanes}/{scenario} started',wait_for(lambda:not page.video._paused,4))
                    expected_rate = 1. if scenario=='eof' else 8. if scenario=='repeat_L' else 2.
                    check(f'V{lanes}/{scenario} actual shuttle rate',wait_for(lambda:
                        rate_is(expected_rate) and getattr(page,'_shuttle_rate',None)==expected_rate and
                        abs(float(page.audio_engine.telemetry_snapshot().get('effective_rate',0))-expected_rate)<.001,2))
                    snapshot(f'V{lanes}/{scenario}/shuttle')
                    if scenario=='eof':
                        check(f'V{lanes}/eof reached',wait_for(lambda:page.video.at_eof,3))
                    elif scenario=='space': key(Qt.Key.Key_Space)
                    else: play_button()
                    check(f'V{lanes}/{scenario} pause reset',wait_for(lambda:page.video._paused and rate_is(1.)))
                    check(f'V{lanes}/{scenario} transient cleared',getattr(page,'_shuttle_rate',None) is None)
                    ack_started=time.monotonic()
                    check(f'V{lanes}/{scenario} audio process acknowledged 1x',wait_for(lambda:
                        abs(float(page.audio_engine.telemetry_snapshot().get('effective_rate',0))-1.)<.001,1))
                    result.setdefault('audio_rate_ack_ms',{})[f'V{lanes}/{scenario}']=round((time.monotonic()-ack_started)*1000,3)
                    snapshot(f'V{lanes}/{scenario}/paused')
                    if scenario=='seek':
                        page._seek(8.); QTest.qWait(100)
                    if scenario=='space': key(Qt.Key.Key_Space)
                    else: play_button()
                    check(f'V{lanes}/{scenario} normal replay at 1x',wait_for(lambda:not page.video._paused and rate_is(1.),2))
                    QTest.qWait(120)
                    snapshot(f'V{lanes}/{scenario}/replayed')
                    play_button()
                    elapsed = time.monotonic()-began
                    check(f'V{lanes}/{scenario} short silent test',elapsed<15 and page.volume_slider.value()==0,round(elapsed,3))
                for speed in (2.,4.):
                    page.video.set_paused(True)
                    page._seek(1.)
                    box=page.speed_box
                    QTest.mouseClick(box,Qt.MouseButton.LeftButton);QTest.qWait(40)
                    view=box.view()
                    QTest.keyClick(view,Qt.Key.Key_Home)
                    for _ in range(box.findData(speed)):QTest.keyClick(view,Qt.Key.Key_Down)
                    QTest.keyClick(view,Qt.Key.Key_Return)
                    check(f'V{lanes}/manual {speed}x selected',wait_for(lambda:rate_is(speed)))
                    play_button();QTest.qWait(100);play_button()
                    check(f'V{lanes}/manual {speed}x persists on pause',wait_for(lambda:page.video._paused and rate_is(speed)))
            result['passed']=True
        except Exception:
            result['error']=traceback.format_exc()
            try: page.grab().save(str(out/'failure.png'));snapshot('failure')
            except Exception: pass
        finally:
            page.video.set_paused(True)
            page.undo_stack.setClean()
            (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf8')
            QTimer.singleShot(200,window.close)
    QTimer.singleShot(150,run)
