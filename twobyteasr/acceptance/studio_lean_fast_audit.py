"""Real-window timing: delete a track, speakers, AI glossary review, cut and seek (2026-12-07).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=studio-lean-fast`` (isolated data, from
``scripts/verify_studio_lean_fast_headed.py``; source or frozen). The project has 340 captions of
four speakers that follow each other 50 ms apart, word evidence, and every built-in glossary.

Every step is timed two ways: the call itself, and the longest time the window could not answer
while the step and its follow-up work ran (a 4 ms timer that should tick; ``stall``). The checks
are about what happened; the times are reported for a before / after comparison.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)))
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    beat = dict(last=time.perf_counter(), worst=0.)

    def tick():
        now = time.perf_counter()
        beat['worst'] = max(beat['worst'], now - beat['last'])
        beat['last'] = now

    heart = QTimer(window)
    heart.setTimerType(Qt.TimerType.PreciseTimer)
    heart.timeout.connect(tick)
    heart.start(4)

    hook = sys.excepthook

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(0.002)
        return until() if until is not None else True

    def timed(name, action, after=1500, until=None):
        """``call`` = the action; ``stall`` = longest unanswered stretch until the follow-up work ends."""
        settle(150)
        profile = None
        if os.environ.get('LEAN_FAST_PROFILE') == '1':
            import cProfile
            profile = cProfile.Profile()
        beat.update(last=time.perf_counter(), worst=0.)
        began = time.perf_counter()
        if profile is not None:
            profile.enable()
        value = action()
        call = (time.perf_counter() - began) * 1000
        done = settle(after, until=until)
        if profile is not None:
            # The follow-up work is profiled too: most of an open happens after the call returns.
            import io
            import pstats
            profile.disable()
            text = io.StringIO()
            stats = pstats.Stats(profile, stream=text).sort_stats('cumulative')
            stats.print_stats(70)
            stats.print_callers(r'copy\.py.*\((deepcopy|_deepcopy_list)\)')
            (output / ('profile-' + ''.join(c if c.isalnum() else '-' for c in name) + '.txt')).write_text(
                text.getvalue(), 'utf-8')
        tick()
        result['metrics'][name] = dict(call_ms=round(call, 1), stall_ms=round(beat['worst'] * 1000, 1),
                                       total_ms=round((time.perf_counter() - began) * 1000, 1) if until else None)
        save()
        return value if until is None else done

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def speakers(page):
        return [s.id for s in page.project.speakers]

    def count(page, speaker):
        from ..projects.document_read import read_cues
        return sum(c.speaker_id == speaker for c in read_cues(page.project))

    def header_point(page, speaker, dx=0, dy=0):
        from ..studio.studio_track_header import button_rect
        rects, _translation, _waveform = page.timeline._track_layout()
        box = button_rect('subtitle', 'more', rects[speaker])
        return QPoint(round(box.center().x() + dx), round(box.center().y() + dy)), box

    def delete_track(page):
        victim = speakers(page)[-1]
        had = count(page, victim)
        index = page.undo_stack.index()
        timed('delete track (command)', lambda: page.timeline.track_delete_requested.emit('subtitle', victim))
        check('delete track: the track and its captions are gone in one step',
              victim not in speakers(page) and count(page, victim) == 0 and page.undo_stack.index() == index + 1)
        left = gaps(page)
        result['metrics']['short gaps after deleting the track'] = len(left)
        # The fixture's own blanks are 50 ms; the deleted captions leave 400 ms between their neighbours.
        check('delete track: the blanks it uncovers are closed in the same step', not [g for g in left if g > 50],
              sorted(set(left)))
        timed('delete track (undo)', page.undo_stack.undo)
        check('delete track: undo brings the track and its captions back', count(page, victim) == had and had > 0)
        # Real clicks: the middle of the button, its edge, the gap beside it, just above and below it;
        # then one well above it, which is the track's name area and must not delete.
        clicks = {}
        for label, dx, dy in (('middle', 0, 0), ('left edge', -11, 0), ('gap to the left', -14, 0),
                              ('just above', 0, -14), ('just below', 0, 14), ('far above', 0, -20)):
            point, _box = header_point(page, victim, dx, dy)
            before = page.undo_stack.index()
            QTest.mouseMove(page.timeline, point)
            settle(60)
            timed(f'delete track (click {label})', lambda: QTest.mouseClick(
                page.timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point), after=700)
            clicks[label] = victim not in speakers(page)
            if clicks[label]:
                page.undo_stack.undo()
                settle(500)
            elif page.undo_stack.index() != before:
                page.undo_stack.setIndex(before)
                settle(300)
        result['metrics']['delete track clicks that deleted'] = clicks
        check('delete track: a click on the button deletes', clicks['middle'], clicks)
        check('delete track: a click beside, just above or just below the button deletes too',
              all(clicks[key] for key in ('left edge', 'gap to the left', 'just above', 'just below')), clicks)
        _point, box = header_point(page, victim)
        row = page.timeline._track_layout()[0][victim]
        if box.top() - 8 >= row.top():
            check('delete track: a click well above the button does not delete', not clicks['far above'], clicks)
        window.grab().save(str(output / 'tracks.png'))

    def gaps(page):
        """Blank stretches of 1–500 ms between captions that follow each other on screen."""
        from ..projects.document_read import read_cues
        rows = sorted((c.start_ms, c.end_ms, c.speaker_id) for c in read_cues(page.project))
        found, cover = [], rows[0][1]
        for start, end, _speaker in rows[1:]:
            if 0 < start - cover <= 500:
                found.append(start - cover)
            cover = max(cover, end)
        return found

    def blink(page):
        """「修复字幕闪轴 / 衔接短空隙」: every blank of 500 ms or less, between any two speakers."""
        from ..studio.display_handoff_ui import _apply_gaps
        from ..subtitle_rules.display_continuity import project_gap_plan
        index = page.undo_stack.index()
        timed('close short gaps (whole project)',
              lambda: _apply_gaps(page, page.project, project_gap_plan(page.project)), after=2500)
        left = gaps(page)
        result['metrics']['short gaps after the repair'] = len(left)
        check('short gaps: none of 500 ms or less is left, between speakers too',
              not left and page.undo_stack.index() == index + 1, sorted(set(left)))
        timed('close short gaps (undo)', page.undo_stack.undo, after=2000)
        check('short gaps: undo restores them', len(gaps(page)) == result['metrics']['short gaps in the project'])

    def speaker_manager(page):
        """The manager is a modal dialog: everything happens in one callback inside its ``exec``."""
        from PySide6.QtCore import QMimeData, QPointF
        from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
        from ..studio.studio_speaker_board import SPEAKER_MIME
        from ..studio.studio_speaker_manager import SpeakerManagerDialog
        began = time.perf_counter()
        beat.update(last=began, worst=0.)

        def board():
            dialog = app.activeModalWidget()
            return dialog if isinstance(dialog, SpeakerManagerDialog) else None

        def exercise():
            try:
                ready = settle(20000, until=lambda: board() is not None
                               and set(speakers(page)) <= set(board().tiles) and bool(board()._data))
                tick()
                result['metrics']['speaker manager (open)'] = dict(
                    call_ms=None, stall_ms=round(beat['worst'] * 1000, 1),
                    total_ms=round((time.perf_counter() - began) * 1000, 1))
                check('speakers: the manager opens with every speaker', ready)
                if not ready:
                    return
                dialog = board()
                settle(800)
                dialog.grab().save(str(output / 'speakers.png'))
                source, target = speakers(page)[1], speakers(page)[2]
                total = count(page, source) + count(page, target)
                index = page.undo_stack.index()
                box = dialog.boxes[dialog._box_index[target]]
                tile = dialog.tiles[target]
                point = tile.mapTo(box, tile.rect().center())
                mime = QMimeData()
                mime.setData(SPEAKER_MIME, source.encode('utf-8'))
                buttons, keys, move = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, Qt.DropAction.MoveAction
                app.sendEvent(box, QDragEnterEvent(point, move, mime, buttons, keys))
                hover = QDragMoveEvent(point, move, mime, buttons, keys)
                app.sendEvent(box, hover)
                check('speakers: the card under the dragged one lights up',
                      hover.isAccepted() and bool(tile.property('dropTarget')))
                dialog.grab().save(str(output / 'speakers-drag.png'))
                timed('speakers (drop one on another)',
                      lambda: app.sendEvent(box, QDropEvent(QPointF(point), move, mime, buttons, keys)),
                      after=5000, until=lambda: source not in speakers(page))
                check('speakers: one drop merges, one undo step',
                      source not in speakers(page) and count(page, target) == total
                      and page.undo_stack.index() == index + 1, (speakers(page), page.undo_stack.index() - index))
                settle(600)
                dialog.grab().save(str(output / 'speakers-merged.png'))
                timed('speakers (undo the merge)', page.undo_stack.undo, after=2500,
                      until=lambda: source in speakers(page))
                check('speakers: undo brings both back', source in speakers(page)
                      and count(page, source) + count(page, target) == total)
                settle(600)
                victim = speakers(page)[-1]
                button = getattr(dialog.tiles.get(victim), 'delete_button', None)
                result['metrics']['speakers: delete button on each card'] = button is not None
                if button is not None:
                    had, index = count(page, victim), page.undo_stack.index()
                    timed('speakers (delete button)', lambda: QTest.mouseClick(button, buttons),
                          after=5000, until=lambda: victim not in speakers(page))
                    check('speakers: the delete button removes the speaker and the captions in one step',
                          victim not in speakers(page) and count(page, victim) == 0
                          and page.undo_stack.index() == index + 1, page.undo_stack.index() - index)
                    result['metrics']['short gaps after deleting a speaker'] = len(gaps(page))
                    settle(600)
                    dialog.grab().save(str(output / 'speakers-deleted.png'))
                    timed('speakers (undo the delete)', page.undo_stack.undo, after=2500,
                          until=lambda: victim in speakers(page))
                    check('speakers: undo brings the speaker and the captions back', count(page, victim) == had)
            except Exception:  # noqa: BLE001
                result['errors'].append('speakers: ' + traceback.format_exc())
            finally:
                save()
                if board() is not None:
                    board().reject()

        QTimer.singleShot(0, exercise)
        page._open_speaker_manager()
        settle(500)

    def proofread(page):
        review = lambda: getattr(window, 'glossary_proofread_page', None)  # noqa: E731
        if os.environ.get('LEAN_FAST_PROFILE') == '1':
            # The local match runs on its own thread: profile that thread too.
            import cProfile
            import io
            import pstats
            from ..glossary import glossary_proofread
            run, count = glossary_proofread._ReviewThread.run, []

            def profiled(self):
                profile = cProfile.Profile()
                profile.enable()
                try:
                    run(self)
                finally:
                    profile.disable()
                    count.append(1)
                    text = io.StringIO()
                    pstats.Stats(profile, stream=text).sort_stats('cumulative').print_stats(70)
                    (output / f'profile-review-thread-{len(count)}.txt').write_text(text.getvalue(), 'utf-8')

            glossary_proofread._ReviewThread.run = profiled
        shown = lambda: review() is not None and review().isVisible() and bool(review()._rows)  # noqa: E731
        timed('proofread (open)', window._open_studio_glossary_proofread, after=20000,
              until=lambda: shown() and review().term_list.count() > 0)
        check('proofread: the page shows the captions', shown(), None if review() is None else len(review()._rows))
        if not shown():
            return
        result['metrics']['proofread terms'] = review().term_list.count()
        if os.environ.get('LEAN_FAST_OPEN_ONLY') == '1':
            return
        result['metrics']['proofread rows'] = len(review()._rows)
        if os.environ.get('LEAN_FAST_THREADS') == '1':
            # Which background threads hold the interpreter while the page settles.
            import threading
            names = {thread.ident: thread.name for thread in threading.enumerate()}
            seen = result.setdefault('threads', {})
            for _ in range(40):
                settle(60)
                for ident, frame in sys._current_frames().items():
                    if ident == threading.main_thread().ident:
                        continue
                    stack = []
                    while frame is not None and len(stack) < 4:
                        stack.append(f'{Path(frame.f_code.co_filename).name}:{frame.f_lineno} {frame.f_code.co_name}')
                        frame = frame.f_back
                    key = names.get(ident, str(ident)) + ' | ' + ' < '.join(stack)
                    seen[key] = seen.get(key, 0) + 1
            save()
        timed('proofread (settle after opening)', lambda: None, after=6000)
        timed('proofread (filter terms by typing)', lambda: review().term_filter.setText('迪'), after=800)
        timed('proofread (clear the filter)', lambda: review().term_filter.setText(''), after=800)
        view = review().list

        def scroll(name):
            frames = []
            for step in range(40):
                began = time.perf_counter()
                QTest.mouseMove(view, QPoint(200, 200))
                event = QWheelEvent(QPointF(200, 200), view.mapToGlobal(QPoint(200, 200)).toPointF(), QPoint(0, 0),
                                    QPoint(0, -120 if step < 30 else 360), Qt.MouseButton.NoButton,
                                    Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
                app.sendEvent(view, event)
                view.repaint()
                app.processEvents()
                frames.append((time.perf_counter() - began) * 1000)
            frames.sort()
            result['metrics'][name] = dict(p50=round(frames[len(frames) // 2], 2), p95=round(frames[int(len(frames) * .95)], 2),
                                           max=round(frames[-1], 2))

        from PySide6.QtGui import QWheelEvent
        from PySide6.QtCore import QPointF
        result['metrics']['proofread checks still running at the first scroll'] = bool(review().checks_running())
        scroll('proofread scroll frame ms (checks running)')

        def unit(name):
            """The window's own work next to a check: freezing 12,000 small records, as a save does."""
            from ..projects.studio_revisions import freeze_json
            sample = {str(i): {'a': [i, str(i), {'b': i}], 'c': 'x' * 8} for i in range(12000)}
            start = time.perf_counter()
            freeze_json(sample)
            result['metrics'][name] = round((time.perf_counter() - start) * 1000, 1)

        settle(600)
        result['metrics']['proofread checks still running at the work unit'] = bool(review().checks_running())
        unit('window work unit ms (checks running)')
        began = time.perf_counter()
        settle(90000, until=lambda: not review().checks_running())
        result['metrics']['proofread checks finished after s'] = round(time.perf_counter() - began, 1)
        settle(500)
        scroll('proofread scroll frame ms')
        unit('window work unit ms')
        pending = [(row, issue) for row in review()._rows for issue in row['issues']
                   if not issue.get('checked') and not issue.get('stale')]
        result['metrics']['proofread proposals'] = len(pending)
        if pending:
            row, issue = pending[0]
            index = page.undo_stack.index()
            text = row['base']
            timed('proofread (adopt one proposal)',
                  lambda: review()._toggle_issue(row['cue_id'], row['issues'].index(issue)), after=2500)
            check('proofread: adopting changes the caption in one undo step',
                  page.undo_stack.index() == index + 1 and row['base'] != text, (text, row['base']))
            timed('proofread (undo the adoption)', page.undo_stack.undo, after=1500)
        window.grab().save(str(output / 'proofread.png'))
        timed('proofread (back to the editor)', review()._back, after=4000, until=lambda: page.isVisible())

    def cutting(page):
        page.volume_slider.setValue(0)
        page._seek(30.0)
        settle(1200)
        from ..projects.document_read import read_cues
        target = next(c for c in read_cues(page.project) if c.start_ms >= 31_000)
        middle = (target.start_ms + target.end_ms) // 2
        index = page.undo_stack.index()
        timed('cut a caption', lambda: page._split_at(target.id, middle), after=3500)
        check('cut: one undo step', page.undo_stack.index() == index + 1)
        timed('cut a caption (undo)', page.undo_stack.undo, after=2500)
        timed('seek while paused', lambda: page._seek(120.0), after=1200)
        page._toggle_playback()
        settle(5000, until=lambda: not page.video._paused)
        settle(1500)
        def audio_state():
            engine, decision = page.audio_engine, getattr(page, '_audio_playback_decision', None)
            seen = dict(getattr(engine, '_telemetry', None) or {})
            keep = ('state', 'buffer_bytes', 'decoded_bytes', 'decoder_backend', 'decoder_error', 'decoder_eof',
                    'decoder_startup_pending', 'source_path', 'transport_generation', 'session_generation',
                    'effective_rate', 'sink_error', 'decoder_returncode', 'decoder_command', 'sink_state')
            sent = dict(getattr(engine, '_last_payload', None) or {})
            ready = getattr(engine, 'playback_readiness', lambda: None)()
            return dict(paused=bool(page.video._paused), decision=str(decision)[:400], readiness=str(ready),
                        seen={k: str(seen.get(k))[:300] for k in keep if k in seen},
                        sent={k: str(v)[:200] for k, v in sent.items() if k != 'mix_layers'})
        result['metrics']['cut audio state'] = audio_state()
        playing = next(c for c in read_cues(page.project) if c.start_ms >= page.timeline.playhead_ms + 1500)
        timed('cut a caption while playing', lambda: page._split_at(playing.id, (playing.start_ms + playing.end_ms) // 2),
              after=3000)
        before = page.timeline.playhead_ms
        settle(1000)
        check('cut while playing: playback goes on', not page.video._paused and page.timeline.playhead_ms > before,
              (before, page.timeline.playhead_ms))
        timed('seek while playing', lambda: page._seek(200.0), after=2500)
        page._toggle_playback()
        settle(500)
        page.undo_stack.undo()
        settle(800)

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(90000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page = studio()
                settle(6000)
                result['metrics']['short gaps in the project'] = len(gaps(page))
                only = [name for name in os.environ.get('LEAN_FAST_STEPS', '').split(',') if name]
                for name, step in (('delete', delete_track), ('blink', blink), ('speakers', speaker_manager),
                                   ('cut', cutting), ('proofread', proofread)):
                    if only and name not in only:
                        continue
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{name}: ' + traceback.format_exc())
                    save()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
