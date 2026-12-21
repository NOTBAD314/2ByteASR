"""Opt-in tutorial acceptance through the normal production MainWindow."""
import json, os, time
from pathlib import Path


def run(window, output, check):
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QTimer, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    from ..app import onboarding, newbie_tasks, tutorial_chapters
    from ..app.help_menu import CuteMenu
    from ..app.home_tour import GuidedTour, TourStep
    from ..app import film_recipes
    from ..app.film_parts import AskCard
    from ..design.theme_manager import apply_theme
    from ..i18n import save_language as set_language
    app=QApplication.instance(); output=Path(output)
    records=[]
    def settle(seconds=.12):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);time.sleep(.005)
    def until(predicate, seconds=45):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            app.processEvents();time.sleep(.005)
        raise TimeoutError('tutorial audit wait')
    def active():
        return next((t for t in window.findChildren(GuidedTour) if t.mode!='closed'),None)
    def shot(widget,name):
        if isinstance(widget,GuidedTour) and widget.bubble.isVisible():
            until(lambda:not widget._typer.running,12)
        check('screenshot '+name,widget.grab().save(str(output/(name+'.png'))))
    def wheel_rows(timeline):
        bar = timeline.vertical_scrollbar
        check('tutorial track rows overflow', bar.maximum() > bar.minimum())
        start = timeline.visible_start_ms
        for name, x, delta, modifiers in (
            ('track names', timeline.TRACK_HEADER_WIDTH // 2, 120, Qt.NoModifier),
            ('time area with Shift', timeline.TRACK_HEADER_WIDTH + 40, -120, Qt.ShiftModifier),
        ):
            local = QPointF(x, timeline._track_viewport().center().y())
            global_pos = QPointF(timeline.mapToGlobal(local.toPoint()))
            previous = bar.value()
            event = QWheelEvent(local, global_pos, QPoint(), QPoint(0, delta),
                                Qt.NoButton, modifiers, Qt.NoScrollPhase, False)
            app.sendEvent(timeline, event)
            check('vertical wheel over ' + name, event.isAccepted()
                  and (previous - bar.value()) * delta > 0
                  and timeline.visible_start_ms == start)
        bar.setValue(bar.minimum())
    # All files and settings belong to the launcher's isolated acceptance profile.
    state=onboarding.load_state();onboarding.save_state(dict(state,chapters_done=[],tasks_done=[]))
    window._first_run_downloads=None;window._tutorial_plan_chosen=True
    set_language('zh')
    entry = {}
    def film_page():
        """2026-12-21: 新手教学 is a page of the window, no longer a dialog over it."""
        page = window.built_page('film')
        return page if page is not None and window.pages.currentWidget() is page else None
    def visit_help():
        menu = next((popup for popup in window.findChildren(CuteMenu) if popup.isVisible()), None)
        if menu is None:
            return
        action = next((item for item in menu.actions() if item.text() == '新手教学'), None)
        entry['caption'] = getattr(action, 'caption', '')
        if action is not None:
            action.trigger()
        menu.close()
        entry_timer.stop()
    entry_timer = QTimer(window)
    entry_timer.timeout.connect(visit_help)
    entry_timer.start(50)
    window.help_button.click()
    check('Help describes the tutorial page', entry.get('caption') == '照着你手上这支片，一步一步做')
    until(lambda: film_page() is not None, 10)
    entry_timer.deleteLater()
    page = film_page()
    until(lambda: page.kind_cards or page.cards, 10)

    for theme in ('sand', 'midnight'):
        apply_theme(theme, app)
        settle(.35)
        page.show_now()
        until(lambda: page.kind_cards or page.cards, 10)
        if page.cards:
            shot(window, 'film-' + theme)
            check('a film shows its five steps ' + theme, len(page.cards) == 5)
            page.ask_kind()
            settle(.2)
        check('six kinds of film ' + theme, [card.text() for card in page.kind_cards] == [kind.name for kind in film_recipes.KINDS])
        for at, kind in enumerate(film_recipes.KINDS):
            QTest.mouseClick(page.kind_cards[at], Qt.LeftButton, pos=page.kind_cards[at].rect().center())
            settle(.12)
            check('kind shows its steps ' + theme + ' ' + kind.key, page.kind == kind.key
                  and [cell.text() for cell in page.cells] == [step.title for step in kind.steps])
        shot(window, 'kinds-' + theme)
        page.find.setFocus()
        page._find()
        settle(.2)
        check('every demonstration is listed ' + theme,
              len([card for card in page.findChildren(AskCard) if card.isVisible()]) == len(tutorial_chapters.CATALOG))
        page.find.setText('红线')
        page._find()
        settle(.2)
        check('search finds by everyday words ' + theme, page.found == ['timeline'])
        shot(window, 'search-' + theme)
        page.close_button.click()
        settle(.2)
        check('back to the page after a search ' + theme, not page.finding and film_page() is page)
    set_language('en')
    settle(.5)
    shot(window, 'film-english')
    set_language('zh')
    settle(.3)
    page.close_button.click()
    settle(.2)
    check('closing leads home', film_page() is None)
    # A missing step returns the window; the real escape route works for required teaching.
    t=GuidedTour(window,[TourStep('等待一张不会出现的页面',lambda:None,ready=lambda:False)])
    t.set_required(True);t.start();until(lambda:t.mode=='away',8)
    check('missing page releases shaded window',t._stuck and t.chip_end.isVisible() and t.chip_next.isVisible() and not t.bubble.isVisible())
    shot(window,'missing-page-released');t.chip_end.click();settle()
    check('required stuck tutorial can end',t.mode=='closed' and GuidedTour.live==0)
    t=GuidedTour(window,[TourStep('Esc可以退出')])
    t.set_required(True);t.start();until(lambda:t.mode=='shown')
    QApplication.setActiveWindow(window);window.setFocus();QTest.keyClick(window,Qt.Key_Escape);settle()
    check('required visible tutorial Escape exits',t.mode=='closed' and GuidedTour.live==0)
    def observe():
        page=window.built_page('studio');editor=getattr(page,'subtitle_edit_input',None);draft=getattr(page,'_caption_draft',None)
        current=active()
        state=dict(mode=getattr(current,'mode',None),index=getattr(current,'index',None),
            windows=[dict(type=type(w).__name__,title=w.windowTitle(),name=w.objectName()) for w in app.topLevelWidgets() if w.isVisible()],
            cue_ids=[c.id for c in getattr(getattr(page,'project',None),'cues',())],text=editor.toPlainText() if editor else None,
            cursor=editor.textCursor().position() if editor else None,draft_id=getattr(getattr(draft,'target',None),'cue_id',None))
        if current is not None:
            target=current._raw_target(current.index);widget=target[0] if isinstance(target,tuple) else target
            state.update(stuck=current._stuck,floating=current.floating,ready=current._is_ready(current.index),covered=current._covered(current.index),
                target_type=type(widget).__name__,target_visible=widget.isVisible() if widget is not None else None,
                project_path=str(getattr(page,'project_path','')),current_page=type(window.pages.currentWidget()).__name__)
            if widget is not None:
                point=target[1].center().toPoint() if isinstance(target,tuple) else widget.rect().center()
                top=widget.window();hit=top.childAt(top.mapFromGlobal(widget.mapToGlobal(point)))
                state.update(target_rect=str(target[1] if isinstance(target,tuple) else widget.rect()),hit_type=type(hit).__name__,hit_name=hit.objectName() if hit else None)
            if os.environ.get('TWOBYTEASR_TUTORIAL_DEBUG')=='1':
                window.grab().save(str(output/'tutorial-current-window.png'))
                current.grab().save(str(output/'tutorial-current-overlay.png'))
        (output/'tutorial-state.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),'utf8')
    observer=QTimer(window);observer.timeout.connect(observe);observer.start(1000)
    for chapter in tutorial_chapters.CATALOG:
        key=chapter.id
        if os.environ.get('TWOBYTEASR_TUTORIAL_ONLY') and key!=os.environ['TWOBYTEASR_TUTORIAL_ONLY']:continue
        if key=='first':
            # Completion shows the page of 新手教学 (checked below).
            pass
        window._start_home_tour(key);until(lambda:active() is not None)
        tour=active();tour.voice.set_muted(True) if hasattr(tour.voice,'set_muted') else None
        seen=set();actions=set();deadline=time.monotonic()+200
        while tour.mode!='closed' and time.monotonic()<deadline:
            app.processEvents();time.sleep(.008)
            if tour.mode=='away' and getattr(tour,'_stuck',False):
                step=tour._step()
                if step.optional:
                    records.append(dict(chapter=key,index=tour.index,optional_unavailable=True));tour.chip_next.click();continue
                raise AssertionError(f'{key} step {tour.index}: page did not appear')
            if tour.mode!='shown' or not tour.bubble.isVisible() or not tour.skip.isVisible():continue
            index=tour.index;step=tour._step()
            if index not in seen:
                seen.add(index);records.append(dict(chapter=key,index=index,text=tour._text_source))
                if key=='speakers' and index==2 and not tour.floating:
                    manager=window.__dict__.get('_tutorial_speakers')
                    target=tour._raw_target(index)
                    widget=target[0] if isinstance(target,tuple) else target
                    check('speaker practice shares the child overlay window',manager is not None
                          and not manager.isWindow() and widget is not None and widget.window() is window)
                (output/'tutorial-steps.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),'utf8')
                if index in (0,len(tour.steps)//2,len(tour.steps)-1):
                    shot(window,f'chapter-{key}-{index:02}-target');shot(tour,f'chapter-{key}-{index:02}')
                check(f'chapter {key} step {index} bubble',tour.bubble.isVisible() and tour.skip.isVisible())
                check(f'chapter {key} practice excluded {index}',not newbie_tasks.mark('cut'))
                if key == 'timeline' and '往上滑==看看' in tour._text_source:
                    wheel_rows(window.built_page('studio').timeline)
                    continue
            if step.show_next:
                QTest.mouseClick(tour.next,Qt.LeftButton);settle(.05)
            elif index not in actions and tour.action_buttons:
                actions.add(index);settle(.25)
                button=next((b for b in tour.action_buttons if any(label in b.text() for label in ('先不设置','先不开','先跳过'))),tour.action_buttons[0])
                QTest.mouseClick(button,Qt.LeftButton);settle(.15)
                page=window.built_page('studio');editor=getattr(page,'subtitle_edit_input',None);draft=getattr(page,'_caption_draft',None)
                records.append(dict(chapter=key,action=index,cue_ids=[c.id for c in getattr(getattr(page,'project',None),'cues',())],
                    text=editor.toPlainText() if editor is not None else None,cursor=editor.textCursor().position() if editor is not None else None,
                    draft_id=getattr(getattr(draft,'target',None),'cue_id',None),split_status=getattr(getattr(page,'subtitle_edit_card',None),'split_status',None).text() if getattr(page,'subtitle_edit_card',None) is not None else None))
                (output/'tutorial-steps.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),'utf8')
        check('chapter finished '+key,tour.mode=='closed')
        check('chapter completion recorded '+key,key in onboarding.load_state().get('chapters_done',[]))
        check('tutorial live count released '+key,GuidedTour.live==0)
        settle(.9)
        if key == 'first':
            check('the first tutorial ends on the page of 新手教学', film_page() is not None)
            shot(window, 'after-first-page')
        settle()
    observer.stop();observer.deleteLater()
    expected={os.environ['TWOBYTEASR_TUTORIAL_ONLY']} if os.environ.get('TWOBYTEASR_TUTORIAL_ONLY') else set(tutorial_chapters.BY_ID)
    check('requested chapter completions persisted',set(onboarding.load_state().get('chapters_done',[]))==expected)
    check('practice did not tick tasks',onboarding.load_state().get('tasks_done',[])==[])
    check('throwaway glossary removed','_tutorial_terms_library' not in window.__dict__)
    check('demo chat removed','_tutorial_bunny' not in window.__dict__)
    check('real action records once',newbie_tasks.mark('review') and not newbie_tasks.mark('review'))
    (output/'tutorial-steps.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),'utf8')
