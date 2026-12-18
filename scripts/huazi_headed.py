"""D: drive actual MainWindow, Bunny chat, mpv and the project undo stack on a private fixture."""
import copy
import faulthandler
import os
import sys
import time
from pathlib import Path
from huazi_eval import OUT, setup, dump, ledger
from huazi_visual import runtime
from huazi_cases import ASK


def main(label, timing):
    print('estimate: chat, planning and review <=24 requests at 40k/8k, USD 0.52')
    client = setup(label)
    folder = OUT/label
    folder.mkdir()
    from twobyteasr.runtime_paths import user_data_root
    assert user_data_root().is_relative_to(OUT.parent/'isolated')
    runtime()
    import subtitle_core
    from PySide6.QtCore import Qt,QPoint,QSettings
    from PySide6.QtWidgets import QApplication,QPushButton
    from PySide6.QtGui import QPainter,QInputMethodEvent
    from PySide6.QtTest import QTest
    from twobyteasr.app import bunny_chat, bunny_permissions
    from twobyteasr.app.ui import MainWindow, _register_bundled_fonts, _app_font
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.storage.settings import DEFAULT_SETTINGS
    from twobyteasr.providers.llm_config import activate_ai_service
    from twobyteasr.rendering.renderer_service import GLOBAL_RENDERER_SERVICE
    from huazi_check import project
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(folder/'qt'))
    app=QApplication.instance() or QApplication([])
    _register_bundled_fonts()
    app.setFont(_app_font())
    apply_theme('dark',app)
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    activate_ai_service(settings,'deepseek',unified=True)
    settings['models'].update(polish_model='deepseek-flash',group_model='deepseek-flash')
    subtitle_core.RUNTIME_SETTINGS = settings
    bunny_permissions.save(dict(bunny_permissions.DEFAULTS, keep_chat=False, see_screen=True))
    p = project('200',OUT.parent/'footage/live.mp4')
    p.media_pool[0].video_metadata.update(has_video=True,width=1280,height=720,fps=24)
    path = save_project(p, folder/'review.2byteproj')
    win = MainWindow([],subtitle_core,object(),None)
    win.resize(1550,930)
    win.show()
    stats = {}
    clock=time.monotonic

    def wait(test,seconds=20):
        deadline=clock()+seconds
        while clock()<deadline:
            app.processEvents()
            if test():
                return
            time.sleep(.005)
        raise TimeoutError('GUI timeout')

    def settle(seconds=.4):
        end=clock()+seconds
        wait(lambda:clock()>end,seconds+1)

    def shot(name):
        base=win.grab()
        if chat.isVisible() and chat.isWindow():
            painter=QPainter(base)
            painter.drawPixmap(chat.mapToGlobal(QPoint())-win.mapToGlobal(QPoint()),chat.grab())
            painter.end()
        base.save(str(folder/(name+'.png')))
        if chat.isVisible():
            chat.grab().save(str(folder/(name+'-chat.png')))

    def button(key):
        return next((b for b in chat.thread.findChildren(QPushButton)
                     if b.property('huaziAction')==key and b.isVisible() and b.isEnabled()),None)

    def click(control):
        assert control and control.isVisible()
        chat.thread.scroll.ensureWidgetVisible(control)
        settle(.1)
        QTest.mouseClick(control,Qt.MouseButton.LeftButton)

    def ask(text,key):
        chat.input.setFocus()
        event=QInputMethodEvent()
        event.setCommitString(text)
        app.sendEvent(chat.input,event)
        assert chat.input.text()==text
        settle(.15)
        shot(key+'-type')
        prior=getattr(chat,'_huazi',None)
        start=clock()
        QTest.mouseClick(chat.send_button,Qt.MouseButton.LeftButton)
        did_confirm=False
        seen=set()
        while clock()-start<155:
            app.processEvents()
            if button('confirm') and not did_confirm:
                shot(key+'-confirm')
                click(button('confirm'))
                did_confirm=True
            state = getattr(chat,'_work_status','')
            if state and state[:1] not in seen:
                seen.add(state[:1])
                print(key,round(clock()-start,2),state)
                shot(key+'-work'+str(len(seen)))
            if not chat.busy and not button('confirm') and clock()-start>.5:
                settle(.15)
                if not chat.busy and not button('confirm'):
                    break
            time.sleep(.01)
        stats[key+'_cards_seconds']=clock()-start
        print(key,stats[key+'_cards_seconds'],chat.transcript[-2:])
        settle(.55)
        shot(key+'-result')
        proposal=getattr(chat,'_huazi',None)
        assert proposal and proposal is not prior and proposal['plan']['items'] and button('apply')
        print('ids',[i['id'] for i in proposal['plan']['items']])
        chat.thread.scroll.verticalScrollBar().setValue(360)
        settle()
        shot(key+'-review')
        return proposal

    def play(key):
        page.video.set_paused(True)
        page._seek(0.)
        settle(1.1)
        ctrl=page.video.controller
        def counters():
            return {k:ctrl.observed_property(k,None) for k in ('frame-drop-count','decoder-frame-drop-count')}
        begin=counters()
        started=clock()
        page._toggle_playback()
        pts=set()
        captured=False
        last=0
        while clock()-started<80:
            app.processEvents()
            frame=ctrl.observed_property('video-frame-info',{}) or {}
            stamp=frame.get('pts',frame.get('estimated-smpte-timecode'))
            if stamp is not None:
                pts.add(stamp)
            last=float(ctrl.observed_property('time-pos',0) or 0)
            if 9.4<last<11.4 and not captured:
                shot(key+'-play')
                captured=True
            if last>=60:
                break
            time.sleep(.002)
        elapsed=clock()-started
        page.video.set_paused(True)
        stats[key]=dict(distinct_observed_frames=len(pts),elapsed=elapsed,last=last,
                        fps=len(pts)/elapsed,begin=begin,end=counters())
        print(key,stats[key])
        assert last>=60 and pts

    chat=page=None
    try:
        win.open_studio_project(str(path))
        wait(lambda: win.built_page('studio') is not None and win.built_page('studio').project is not None)
        page=win.built_page('studio')
        settle(2)
        print('project',len(page.project.cues),page.video._startup_state)
        chat=bunny_chat.open_bunny_chat(win)
        settle(.8)
        chat.settings=dict(settings,_request_endpoint=client._settings['_request_endpoint'])
        chat.ready,chat.service=bunny_chat.ai_readiness(chat.settings)
        print('ready',chat.ready,'vision',bunny_chat.vision_state(chat.settings)[0],bunny_chat.current_page(win))
        assert chat.ready and bunny_chat.vision_state(chat.settings)[0]
        original=ask(ASK,'01')
        (folder/'original.json').write_text(dump(original['plan']),'utf8')
        current=ask('把花字方案裡的第 1 句再大一點，其他不動','02')
        assert original['plan']['items'][1:]==current['plan']['items'][1:]
        assert original['plan']['items'][0]['size']!=current['plan']['items'][0]['size']
        (folder/'plan.json').write_text(dump(current['plan']),'utf8')
        for n,data in current['pictures'].items():
            (folder/f'{n}.png').write_bytes(data)
        first=sum(i['id']<=15 for i in current['plan']['items'])
        print('first minute',first)
        stats['first_minute']=first
        if timing and first>=5:
            play('03-before')
        index=page.undo_stack.index()
        click(button('apply'))
        chat.reveal_all()
        settle(1)
        shot('04-apply')
        assert page.undo_stack.index()==index+1
        if timing and first>=5:
            play('05-after')
        else:
            page._seek(9.)
            settle(.8)
            page._toggle_playback()
            settle(1.)
            shot('05-after-play')
            page.video.set_paused(True)
        chat.reveal_all()
        QTest.mouseClick(chat.undo_button,Qt.MouseButton.LeftButton)
        settle(.8)
        shot('06-undo')
        assert page.undo_stack.index()==index
        click(button('apply'))
        settle(1)
        shot('07-reapply')
        assert page.undo_stack.index()==index+1
        save_project(page.project,folder/'applied.2byteproj')
        stats['reapplied']=True
        print('verified',stats)
    finally:
        print('usage including reserves',len(ledger()),sum(i['usd'] for i in ledger()))
        (folder/'metrics.json').write_text(dump(stats),'utf8')
        if chat is not None:
            shot('final')
            chat.close_chat()
        if page is not None:
            page.close_page()
        win.hide()
        GLOBAL_RENDERER_SERVICE.shutdown()
        app.processEvents()


if __name__=='__main__':
    faulthandler.dump_traceback_later(550,exit=True)
    main(sys.argv[1], 'timing' in sys.argv[2:])

