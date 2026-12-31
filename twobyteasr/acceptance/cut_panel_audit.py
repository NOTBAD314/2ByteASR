"""Real-window check: 「剪掉多余的」 with a one-hour film and hundreds of places (2026-12-31).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=cut-panel`` (isolated data;
``scripts/verify_cut_panel_headed.py``, which makes the film and the project). What the search hears and what the AI
answers are made up here, everything after that is the program: every press goes through ``QTest`` to the widget that
is under it.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import traceback
from pathlib import Path

SECOND = 1000


def made_up_sound(cues, duration):
    """What the voice check and the long stretches would have said about the blanks between ``cues``: a game with
    music, characters that talk, and pauses, in about the numbers of the film the user sent a picture of."""
    dice = random.Random(9)
    voices, candidates, stretches = [], [], []
    ends = [0, *(c.end_ms for c in cues)]
    starts = [*(c.start_ms for c in cues), duration]
    for a, b in zip(ends, starts):
        long, what = b - a, dice.random()
        if long < 700:
            continue
        if long >= 5 * SECOND and what < .5:
            kind, doubts = ("music", []) if what < .32 else ("empty", []) if what < .4 else ("ask", ["voice"])
            stretches.append(dict(start_ms=a, end_ms=b, kind=kind, talk=False, ticked=not doubts, doubts=doubts,
                                  why="可能有人在说话" if doubts else "只有配乐，没人说话", cuts=[[a + 1200, b - 1200]],
                                  shape="ends", seconds=3, edge_ms=1200, sure=.8, keep=[], vad=0., stem="",
                                  sound="疑似背景音乐" if kind == "music" else "环境声"))
        elif what < .62:                                    # a character in the game says something
            at = a + 200
            while at < b - 500:
                end = min(b - 200, at + dice.randint(300, 2500))
                voices.append((at, end))
                at = end + dice.randint(300, 900)
        elif long >= 1000:
            candidates.append(dict(start_ms=a + 200, end_ms=b - 200, pause_ms=long, review=what > .85, has_voice=False,
                                   audio_type="疑似背景音乐" if what > .85 else "近静音", reason="没有持续人声"))
    return dict(mode="smart", duration_ms=duration, voices=voices, candidates=candidates, stretches=stretches)


def start(window, output: Path):
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QScrollArea
    from ..studio import ai_rough_cut, cut_list as cuts, studio_cut_flow as flow
    from ..system.studio_mode import daily
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    app = QApplication.instance()
    config = json.loads(os.environ['TWOBYTEASR_CUT_PANEL'])
    result = dict(checks=[], metrics={}, errors=[], passed=False, daily=daily(), executable=sys.executable)
    hook = sys.excepthook

    def unhandled(kind, error, trace):
        result['errors'].append(''.join(traceback.format_exception(kind, error, trace)))
        hook(kind, error, trace)
    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def measure(name, value):
        result['metrics'][name] = value
        save_result()

    def settle(ms=300):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.005)

    def wait_for(predicate, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(.01)
        return False

    def grab(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))

    def page():
        return window.built_page('studio')

    def panel():
        return flow.panel_of(page())

    def press(widget, point=None):
        """A press where the person would press: on whatever is really there."""
        point = widget.rect().center() if point is None else point
        there = widget.window().childAt(widget.mapTo(widget.window(), point))
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=point)
        return there is widget

    def made_up(messages):
        rows = json.loads(messages[-1]["content"])["candidates"]
        dice = random.Random(4)
        said = []
        for row in rows:
            roll = dice.random() if row["cue_id"] else 1
            decision, reason = (("remove", "口癖水话") if roll < .025 else ("remove", "重录废稿 · 后面重说了") if roll < .032 else
                                ("remove", "冷场过渡") if roll < .037 else ("keep", "完整"))
            said.append(dict(candidate_id=row["candidate_id"], decision=decision, importance=.2, reason=reason,
                             context_required=False))
        return dict(decisions=said)

    real_search = cuts.search

    def search(snapshot, project, wanted, work, **options):
        def ask(shot, **more):
            more.pop('runtime_settings', None)
            return ai_rough_cut.analyze_cues_with_ai(shot, provider=made_up, runtime_settings={}, **more)

        from ..timeline.studio_edit_sequence import projected_cues
        return real_search(snapshot, project, wanted, work, ask=ask, listen=lambda film, *_a, **_k: made_up_sound(
            sorted(projected_cues(film), key=lambda c: c.start_ms), timeline_duration_ms(film)), **{
                **options, 'has_key': True})
    cuts.search = search
    cuts.voice_check_ready = lambda: True

    def find(tag):
        """The first page, everything ticked, 开始找."""
        from ..studio.cut_panel import LIST
        its = panel()
        for row in its.kinds.values():
            if row.isVisible() and not row.isChecked():
                press(row)
        began = time.monotonic()
        press(its.find_button)
        done = wait_for(lambda: its.pages.currentIndex() == LIST and page()._rough_cut_request is None, 120)
        counts = {}
        for row in its.list.rows:
            counts[row.kind] = counts.get(row.kind, 0) + 1
        measure(f'{tag}: found', dict(places=len(its.list.rows), kinds=counts, seconds=round(time.monotonic() - began, 1)))
        settle(400)
        grab(f'{tag}-list')
        grab(f'{tag}-panel', its)
        return check(f'{tag}: the list is there', done and len(its.list.rows) >= (100 if tag == 'first' else 1), len(its.list.rows))

    def every_kind(tag):
        """留 and 剪 on the first, the middle and the last row of every kind: does the row do it, and how soon."""
        its, slow, missed, tried = panel(), [], [], 0
        kinds = []
        for row in its.list.rows:
            if row.kind not in kinds:
                kinds.append(row.kind)
        for kind in kinds:
            keys = [row.key for row in its.list.rows if row.kind == kind]
            for key in dict.fromkeys((keys[0], keys[len(keys) // 2], keys[-1])):
                for _ in range(2):
                    index = next((i for i, row in enumerate(its.list.rows) if row.key == key), -1)
                    if index < 0:
                        missed.append((kind, key, 'gone'))
                        break
                    its.pages.currentWidget().findChild(QScrollArea).ensureWidgetVisible(its.list)
                    its.list.ensure_visible(index)
                    app.processEvents()
                    row = its.list.rows[index]
                    name = 'keep' if row.cut else 'cut'
                    spot = its.list._parts(index)[name].center().toPoint()
                    began = time.perf_counter()
                    under = press(its.list.viewport(), spot)
                    app.processEvents()
                    slow.append(round((time.perf_counter() - began) * 1000))
                    now = next((r for r in its.list.rows if r.key == key), None)
                    tried += 1
                    if not under or now is None or now.cut == row.cut:
                        missed.append((kind, key, name, under, its.list_notice.words.text()))
        measure(f'{tag}: 剪/留', dict(presses=tried, missed=missed[:12], median_ms=sorted(slow)[len(slow) // 2],
                                     slowest_ms=max(slow)))
        grab(f'{tag}-pressed', its)
        return check(f'{tag}: 剪 / 留 answers on every kind', tried and not missed, (tried, len(missed)))

    def cut(tag, limit=60):
        """The button at the bottom, and what the person sees until it is over."""
        its, studio = panel(), page()
        before, expected = timeline_duration_ms(studio.project), its.apply_button.text()
        plan = ai_rough_cut.plan_project_rough_cut(studio.project)
        ranges, left = len(plan.cut_ranges), before - plan.total_cut_ms
        seen, last, longest = [], time.perf_counter(), 0.
        began = time.perf_counter()
        under = press(its.apply_button)
        end = time.monotonic() + limit
        while time.monotonic() < end:
            app.processEvents()
            now = time.perf_counter()
            longest, last = max(longest, now - last), now
            shown = (its.pages.currentIndex(), its.apply_button.text(), its.finding_title.text(), its.finding_step.text())
            if not seen or seen[-1][1:] != shown:
                seen.append((round(now - began, 2), *shown))
                if len(seen) == 2:
                    grab(f'{tag}-cutting', its)
            if its.shows_done() or (now - began > .5 and studio._rough_cut_request is None and its.apply_button.isEnabled()):
                break
            time.sleep(.004)
        seconds = round(time.perf_counter() - began, 2)
        settle(700)
        after = timeline_duration_ms(studio.project)
        grab(f'{tag}-after')
        measure(f'{tag}: cut', dict(ranges=ranges, button=expected, seconds=seconds, longest_freeze_s=round(longest, 2),
                                    before_ms=before, after_ms=after, promised_ms=left, seen=seen[:40], done=its.shows_done(),
                                    notice=its.list_notice.words.text() if its.list_notice.isVisible() else '',
                                    page=its.pages.currentIndex(), button_after=its.apply_button.text(),
                                    searching=studio._rough_cut_request is not None))
        return check(f'{tag}: the cut is made and the panel says so', under and its.shows_done() and after < before,
                     result['metrics'][f'{tag}: cut'])

    def open_project():
        ready = []
        window.open_studio_project(config['project'], mode='edit', source='startup_audit', on_ready=lambda *a, **k: ready.append(1))
        check('the project is open', wait_for(lambda: ready and page() is not None and page().project is not None
                                              and len(page().project.cues) > 300, 120))
        settle(2500)
        page()._open_clip_assistant()
        settle(300)
        page().highlight_panel.set_tool('rough')
        settle(700)
        check('the panel is seen', panel().isVisible(), (panel().width(), panel().height()))

    def play(on):
        page().video.set_paused(not on)
        settle(900)

    def profile():
        import cProfile
        import io
        import pstats
        its = panel()

        def told(name, act):
            watch = cProfile.Profile()
            watch.enable()
            act()
            watch.disable()
            text = io.StringIO()
            pstats.Stats(watch, stream=text).sort_stats('cumulative').print_stats(70)
            (output / f'profile-{name}.txt').write_text(text.getvalue(), 'utf-8')

        def presses():
            for index in range(20, 26):
                its.list.ensure_visible(index)
                row = its.list.rows[index]
                press(its.list.viewport(), its.list._parts(index)['keep' if row.cut else 'cut'].center().toPoint())
                app.processEvents()
        presses()
        told('press', presses)
        told('cut', lambda: cut('profiled'))

    def run():
        window._switch_page(window.pages.indexOf(window.studio_page))
        open_project()
        measure('film', dict(ms=timeline_duration_ms(page().project), captions=len(page().project.cues)))
        find('first')
        if config.get('profile'):
            profile()
            return
        every_kind('first')
        play(True)
        measure('playing', dict(paused=bool(page().video._paused), at=page().timeline.playhead_ms))
        every_kind('playing')
        new = hasattr(panel(), 'only_lines')            # the same script also runs in the version before 2026-12-31
        if new:
            at_once()
            keep_the_lines()
        cut('playing')
        if new:
            measure('after the cut', dict(plays_on=not page().video._paused, at=page().timeline.playhead_ms))
            check('it plays on after the cut', not page().video._paused)
        play(False)
        if not panel().shows_done():
            cut('paused')
        old_list()
        find('second')
        every_kind('second')
        cut('second')

    def at_once():
        """批量 and one kind shown alone."""
        its, studio = panel(), page()
        play(False)
        press(its.batch_button)
        settle(300)
        said = [action.text() for action in its.batch_menu.actions() if action.text()]
        its.batch_menu.grab().save(str(output / 'batch-menu.png'))
        grab('batch-open')
        its.batch_menu.close()
        check('批量 names its rows and has 全部剪掉', '全部剪掉' in said and '批量' not in said and str(len(its.list.rows)) in said[0], said)
        steps, everything = studio.undo_stack.index(), len(its.list.rows)
        press(its.chips.chips['voice'])
        settle(300)
        shown = len(its.list.rows)
        check('one kind is shown alone', {row.kind for row in its.list.rows} == {'voice'} and its.scope.isVisible(), shown)
        grab('voice-alone', its)
        began = time.perf_counter()
        press(its.scope_buttons['take'])
        app.processEvents()
        seconds = round(time.perf_counter() - began, 2)
        settle(300)
        grab('voice-taken')
        check('全部剪掉 takes every row of it in one step', all(row.cut for row in its.list.rows)
              and studio.undo_stack.index() == steps + 1, dict(rows=shown, seconds=seconds, button=its.apply_button.text()))
        press(its.scope_buttons['leave'])
        settle(200)
        check('全部保留 leaves every row of it', not any(row.cut for row in its.list.rows))
        press(its.scope_buttons[''])
        settle(200)
        check('看全部 shows the rest again', len(its.list.rows) == everything and not its.scope.isVisible())
        its.batch('take')
        settle(300)
        grab('all-taken', its)
        check('全部剪掉 takes everything', all(row.cut for row in its.list.rows), its.apply_button.text())
        studio.undo_stack.undo()
        settle(300)
        play(True)

    def keep_the_lines():
        its, studio = panel(), page()
        grab('only-lines-offered', its)
        check('只留主播说话 is offered on the list', its.only_here.isVisible(), its.only_here.text())
        began = time.perf_counter()
        its.pages.currentWidget().findChild(QScrollArea).ensureWidgetVisible(its.only_here)
        app.processEvents()
        press(its.only_here)
        app.processEvents()
        seconds = round(time.perf_counter() - began, 2)
        settle(400)
        grab('only-lines-list')
        grab('only-lines-panel', its)
        plan = ai_rough_cut.plan_project_rough_cut(studio.project)
        touched = [cue.id for cue in studio.project.cues if any(a < cue.end_ms and b > cue.start_ms for a, b in plan.cut_ranges)]
        check('the list says how long the film will be, and no caption is touched', its.can_apply and not touched,
              dict(seconds=seconds, places=len(plan.cut_ranges), note=its.duration_note.text(), offered=its.only_notice.words.text(),
                   touched=touched[:5]))

    def old_list():
        """9.webp: 再找一次, 回到清单, and the list that was cut is there again with 「正在剪…」 and dead rows."""
        its = panel()
        press(its.once_more_button)
        settle(300)
        back = its.back_button.isVisible()
        state = dict(back=back)
        if back:
            press(its.back_button)
            settle(300)
            row = its.list.rows[0] if its.list.rows else None
            if row is not None:
                its.list.ensure_visible(0)
                press(its.list.viewport(), its.list._parts(0)['keep' if row.cut else 'cut'].center().toPoint())
                settle(300)
                state.update(rows=len(its.list.rows), button=its.apply_button.text(), enabled=its.apply_button.isEnabled(),
                             answered=its.list.rows[0].cut != row.cut)
            grab('old-list-back')
            press(its.again_button)
            settle(300)
        check('the list that was cut does not come back', not back, state)

    def run_all():
        try:
            for dialog in [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]:
                dialog.done(0)
            window.showNormal()
            window.resize(*config.get('size', (1600, 940)))
            settle(800)
            run()
        except Exception:  # noqa: BLE001 - recorded as evidence
            result['errors'].append(traceback.format_exc())
            grab('error')
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        page().save()                       # a window with unsaved work asks before it closes
        settle(3000)

        def answer():
            for box in app.topLevelWidgets():
                if isinstance(box, QDialog) and box.isVisible():
                    result.setdefault('dialogs', []).append((box.windowTitle(), getattr(box, 'text', str)()))
                    save_result()
                    box.done(QMessageBox.StandardButton.Discard if isinstance(box, QMessageBox) else 0)
        watchdog = QTimer(app)
        watchdog.timeout.connect(answer)
        watchdog.start(500)
        window.close()
        QTimer.singleShot(1500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(2500, run_all)
