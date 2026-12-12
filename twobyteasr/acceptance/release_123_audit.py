"""Real-window check of what 1.2.3 adds on top of the 2026-12-08 14:42 daily.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=release-123`` (isolated data, offline, from
``scripts/verify_release_123_headed.py``; source or frozen). The project has 90 captions and 35
speaker labels. Speaker manager with one-click ignore, Shift+F without the editor, Esc on the
find card in review mode, the source monitor and dragging the three workbench dividers.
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
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    hook = sys.excepthook

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def shot(widget, name):
        widget.grab().save(str(output / name))

    def text_of(page, cue_id):
        from ..projects.document_read import read_cue_by_id
        return read_cue_by_id(page.project, cue_id).text

    def pronoun(page):
        stack, before = page.undo_stack, text_of(page, 'c0')
        page._seek(.3)
        settle(900)
        page.timeline.setFocus()
        index = stack.index()
        QTest.keyClick(page.timeline, Qt.Key.Key_F, Qt.KeyboardModifier.ShiftModifier)
        settle(700)
        after = text_of(page, 'c0')
        check('Shift+F: the caption under the playhead changes without the editor',
              before.startswith('他') and after == '她' + before[1:] and stack.index() == index + 1, (before, after))
        stack.undo()
        settle(500)
        check('Shift+F: one undo brings it back', text_of(page, 'c0') == before)

    def speakers(page):
        from ..studio.studio_speaker_manager import SpeakerManagerDialog
        stack, index, seen = page.undo_stack, page.undo_stack.index(), {}

        def look():
            dialog = next((w for w in app.topLevelWidgets() if isinstance(w, SpeakerManagerDialog) and w.isVisible()), None)
            if dialog is None:
                return
            try:
                seen['board'] = settle(15000, until=lambda: bool(getattr(dialog, 'boxes', None)) and bool(dialog._data))
                settle(900)
                shot(dialog, 'speakers-before.png')
                members = dialog._box_keys('secondary')
                seen['members'] = len(members)
                seen['offered'] = dialog.group_ignore_button.isVisible()
                dialog.group_ignore_button.click()
                settle(1200)
                seen['ignored'] = not dialog._box_keys('secondary') and set(members) <= set(dialog._box_keys('ignore'))
                shot(dialog, 'speakers-after.png')
            except Exception:  # noqa: BLE001
                result['errors'].append('speakers: ' + traceback.format_exc())
            finally:
                dialog.reject()

        QTimer.singleShot(900, look)
        page._open_speaker_manager()
        settle(900)
        check('speakers: the manager opens and fills its board', seen.get('board'), seen)
        check('speakers: one click ignores the whole secondary group',
              seen.get('members') and seen.get('offered') and seen.get('ignored'), seen)
        while stack.index() > index:
            stack.undo()
        settle(500)

    def find_card(page):
        page._open_find_replace()
        opened = settle(15000, until=lambda: getattr(page, '_find_dialog', None) is not None and page._find_dialog.isVisible())
        check('find: the card opens', opened)
        dialog = page._find_dialog
        settle(600)
        shot(dialog, 'find.png')
        page._set_review_mode(True)
        settle(900)
        page.timeline.setFocus()
        import ctypes
        root = int(page.window().winId())
        ctypes.windll.user32.PostMessageW(root, 0x0100, 0x1B, 1)     # Esc as Windows delivers it
        ctypes.windll.user32.PostMessageW(root, 0x0101, 0x1B, 1)
        check('find: Esc in review mode closes the card first', settle(3000, until=lambda: not dialog.isVisible())
              and page._review_mode, dict(visible=dialog.isVisible(), review=page._review_mode))
        if dialog.isVisible():
            dialog.reject()
        page._set_review_mode(False)
        settle(600)

    def review_filter(page):
        """Review started from 全部 gives the whole list back (2026-12-08)."""
        total = len(page.project.cues)
        shown = lambda: dict(filter=page.cue_model.filter_status, rows=page.cue_model.rowCount(),
                             checked=[k for k, b in page.cue_filter_buttons.items() if b.isChecked()],
                             list=page.cue_table.isVisible(), empty=page.cue_empty_state.isVisible())
        page.cue_filter_buttons['all'].click()
        page._review_all_explicit = None     # a fresh project shows 全部 without a click
        page.select_cue('c60')
        settle(600)
        click = lambda: QTest.mouseClick(page.review_entry_button, Qt.MouseButton.LeftButton)
        click()
        entered = settle(15000, until=lambda: page._review_mode)
        settle(900)
        during = shown()
        shot(window, 'review-during.png')
        check('review: starting from all narrows the list to the issues', entered and during['filter'] != 'all', during)
        click()
        settle(900)
        after = shown()
        shot(window, 'review-after.png')
        check('review: leaving gives the whole list back', not page._review_mode and after == dict(
            filter='all', rows=total, checked=['all'], list=True, empty=False), after)
        row = page.cue_model.row_for_cue_id(page.selected_cue_id)
        box = page.cue_table.visualRect(page.cue_model.index(row, 3))
        check('review: the caption under review is still on screen', row >= 0
              and page.cue_table.viewport().rect().intersects(box), dict(row=row, cue=page.selected_cue_id))

    def source(page):
        from ..studio.studio_source_monitor import open_source_monitor
        monitor = page.source_monitor
        asset = page.project.media_pool[0]
        open_source_monitor(page, asset.asset_id)
        check('source: the monitor opens', settle(10000, until=lambda: monitor.isVisible() and monitor.asset_id == asset.asset_id))
        settle(2500)
        monitor.set_boundary('in_ms', 10_000)
        monitor.set_boundary('out_ms', 30_000)
        settle(700)
        band = monitor.ruler.band_rect()
        check('source: the band runs from the in point to the out point', monitor.ruler.range_is_set()
              and abs(band.left() - monitor.ruler.x_for(10_000)) < 1 and abs(band.right() - monitor.ruler.x_for(30_000)) < 1)
        shot(window, 'source-monitor.png')
        monitor.close_source()
        page.source_tabs.setCurrentIndex(0)
        settle(700)

    def dividers(page):
        for name, splitter, upright in (('list and video', page.upper_splitter, True),
                                        ('video and tools', page.upper_splitter, True),
                                        ('upper and timeline', page.workspace_splitter, False)):
            visible = [i for i in range(1, splitter.count()) if splitter.handle(i).isVisible()]
            handle = splitter.handle(visible[-1] if name == 'video and tools' else visible[0])
            start_sizes, spent, middle = splitter.sizes(), [], handle.rect().center()
            QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=middle)
            travel = 4 if name == 'list and video' else -4
            for step in range(30):
                by = travel if step < 15 else -travel
                began = time.perf_counter()
                QTest.mouseMove(handle, middle + (QPoint(by, 0) if upright else QPoint(0, by)))
                app.processEvents()
                spent.append((time.perf_counter() - began) * 1000)
                if step == 14:
                    moved = splitter.sizes()
            QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=middle)
            settle(900)
            spent.sort()
            result['metrics'][f'divider {name}'] = dict(median_ms=round(spent[len(spent) // 2], 1), worst_ms=round(spent[-1], 1))
            video, host = page.video, page.video.parentWidget()
            check(f'divider {name}: it moves and the picture stays inside its frame', moved != start_sizes
                  and host.rect().adjusted(-1, -1, 1, 1).contains(video.geometry()), (start_sizes, moved))
        shot(window, 'dividers.png')

    def playing(page):
        page.volume_slider.setValue(0)
        page._seek(20.0)
        settle(1200)
        page._toggle_playback()
        check('playback starts', settle(10000, until=lambda: not page.video._paused))
        settle(1200)
        first = page.timeline.playhead_ms
        settle(1500)
        check('the playhead goes forward', page.timeline.playhead_ms > first + 800, (first, page.timeline.playhead_ms))
        page._toggle_playback()
        settle(500)

    def workshop(page):
        from ..local_models import model_workshop
        models = {m.key: m for m in vars(model_workshop).get('MODELS', ()) if hasattr(m, 'recommended')}
        big, small = models.get('cohere_transcribe'), models.get('cohere_transcribe_nano')
        check('workshop: Cohere 2B is recommended, Nano is not', big is not None and small is not None
              and big.recommended and not small.recommended, sorted(models)[:60])

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page = studio()
                settle(4000)
                for step in (pronoun, speakers, find_card, review_filter, source, dividers, playing, workshop):
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    save()
                shot(window, 'studio.png')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
