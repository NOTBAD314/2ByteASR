"""Real-window check of the 2026-12-09 daily: what it adds on top of the 1.2.3 daily of 12-08.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261209`` (isolated data, offline, from
``scripts/verify_daily_20261209_headed.py``; source or frozen). A generated project of 60 captions on a
two-minute 720p clip.

* 兔白 keeps moving in the editor, also after a dialog had the focus; three of her new things to hold.
* 框选屏幕并翻译: the menu entry, a selection, the pin with its card, the text really read from the
  picture, a stand-in translation, the card following and closing with the pin. A private desktop
  cannot be screen-grabbed, so the frozen frame is a picture drawn here.
* 压制: a resized output takes the plain two-session route and the page shows the first segment.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

LINES = ('The quick brown fox jumps over the lazy dog.', 'Subtitles are burned into the picture.')
TRANSLATION = '（占位译文，不是真实服务的结果）\n敏捷的棕色狐狸跳过了懒狗。\n字幕被压进了画面。'


class _StandIn:
    """Answers like a text service, so the card's translated state can be seen offline."""

    def __init__(self):
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append(json.loads(messages[1]['content'])['lines'])
        return json.dumps({'source': '\n'.join(self.calls[-1]), 'translation': TRANSLATION}, ensure_ascii=False)


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QTimer, Qt
    from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QMouseEvent, QPainter
    from PySide6.QtWidgets import QApplication, QMenu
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

    # ------------------------------------------------------------------ 兔白
    def bunny(page):
        from ..app.bunny_chat import show_bunny
        chat = show_bunny(window)
        check('bunny: she is on the editor page', chat is not None)
        if chat is None:
            return
        errands, mascot, puck = chat.errands, chat.mascot, chat.puck
        state = lambda: dict(context=errands.context(), look_round=errands._check.isActive(),  # noqa: E731
                             pointer_watch=errands._watcher.isActive(), front=window.isActiveWindow(),
                             still=bool(mascot.held_still))
        alive = settle(20000, until=lambda: errands.context() == 'editor' and errands._check.isActive()
                       and not mascot.held_still)
        check('bunny: with a project open her look-round runs and she is not held still', alive, state())
        page._open_find_replace()
        opened = settle(15000, until=lambda: getattr(page, '_find_dialog', None) is not None and page._find_dialog.isVisible())
        settle(1500)
        if opened:
            page._find_dialog.reject()
        window.activateWindow()
        back = settle(8000, until=lambda: errands._check.isActive() and not mascot.held_still)
        check('bunny: after a dialog had the focus she goes on', opened and back, state())
        errands._check.stop()                 # she is driven from here; no errand of her own in between
        errands._watcher.stop()
        try:
            rested = settle(20000, until=lambda: not errands.busy() and puck.mode == 'rest')
            mascot.stop_move()
            held = {}
            for name, prop in (('ed_tea', 'teacup'), ('ed_notes', 'notes'), ('ed_listen', 'headphones')):
                seen, began = set(), time.monotonic()
                started = rested and errands.start(name, puck.pos)

                def look(prop=prop, seen=seen):
                    seen.add((mascot.held, mascot.current_move))
                    if mascot.held == prop and prop not in held and mascot.prop and mascot.clock() - mascot.prop[1] > .5:
                        held[prop] = mascot.grab().save(str(output / f'bunny-{prop}.png'))
                    return not errands.busy()

                ended = settle(30000, until=look) if started else False
                check(f'bunny: {name} — she holds the {prop}, then her paws are empty again',
                      started and prop in held and ended and mascot.prop is None,
                      dict(started=started, seconds=round(time.monotonic() - began, 1), seen=sorted(map(str, seen))))
                settle(400)
        finally:
            errands._sync_activity()
        shot(window, 'bunny-editor.png')

    # ------------------------------------------------------------------ 框选屏幕并翻译
    def translate(page):
        from ..studio import screen_pin_tool, screen_translate_tool as tool
        from ..studio.quick_command_palette import add_tools_menu
        from ..studio.shortcut_registry import BY_ID
        holder = QMenu(window)
        menu = add_tools_menu(page, holder)
        entries = [a for a in menu.actions() if not a.isSeparator()]
        labels = [a.text().split('\t')[0] for a in entries]
        wanted = BY_ID['screen_translate'].label
        place = labels.index(wanted) if wanted in labels else -1
        check('translate: the menu has it right under 框选屏幕并贴图, with Ctrl+Shift+T',
              place > 0 and labels[place - 1] == BY_ID['screen_pin'].label
              and entries[place].text().endswith('\tCtrl+Shift+T'), labels[:8])
        if place < 0:
            return
        try:
            grabbed = [(tuple(area.getRect()), not image.isNull()) for area, image in screen_pin_tool._screen_frames()]
        except Exception as exc:  # noqa: BLE001 - a private desktop gives nothing
            grabbed = str(exc)
        result['metrics']['real screen grab on this desktop'] = grabbed

        def frames():
            made = []
            for screen in QGuiApplication.screens():
                area = screen.geometry()
                image = QImage(area.size(), QImage.Format.Format_ARGB32)
                image.fill(QColor('#f4f1ea'))
                with QPainter(image) as painter:
                    painter.setPen(QColor('#1c1c1c'))
                    painter.setFont(QFont('Segoe UI', 26))
                    for row, line in enumerate(LINES):
                        painter.drawText(140, 190 + row * 70, line)
                made.append((area, image))
            return made

        stand_in, real_frames, real_provider = _StandIn(), screen_pin_tool._screen_frames, tool.text_provider
        screen_pin_tool._screen_frames = frames
        session = None
        try:
            entries[place].trigger()
            session = getattr(page, '_screen_pin_session', None)
            shown = settle(8000, until=lambda: session is not None and bool(session.overlays))
            check('translate: the selection layer opens', shown and session.overlays[0].windowTitle() == '框选屏幕翻译')
            if not shown:
                return
            overlay = session.overlays[0]
            settle(600)
            origin = overlay.area.topLeft()

            def mouse(kind, local):
                buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
                button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
                app.sendEvent(overlay, QMouseEvent(kind, QPointF(local), QPointF(origin + local), button, buttons,
                                                   Qt.KeyboardModifier.NoModifier))

            mouse(QEvent.Type.MouseButtonPress, QPoint(100, 120))
            mouse(QEvent.Type.MouseMove, QPoint(960, 330))
            settle(300)
            shot(overlay, 'translate-selecting.png')
            began = time.monotonic()
            mouse(QEvent.Type.MouseButtonRelease, QPoint(960, 330))
            pinned = settle(8000, until=lambda: len(session.pins) == 1 and next(iter(session.pins)).companion is not None
                            and not session.overlays)
            check('translate: the region is pinned where it was and a card hangs under it', pinned)
            if not pinned:
                return
            pin = next(iter(session.pins))
            card = pin.companion
            under = lambda: (card.isVisible() and card.geometry().top() >= pin.geometry().bottom()  # noqa: E731
                             and abs(card.geometry().left() - pin.geometry().left()) <= 2)
            first = under()
            # The reading: RapidOCR is not in an isolated profile, so this is Windows' own (slow to start).
            read = settle(90000, until=lambda: bool(card.source.text()) or card.note.isVisible())
            text = card.source.text()
            result['metrics']['translate'] = dict(seconds_to_text=round(time.monotonic() - began, 1), engine=card.engine,
                                                  status=card.status.text(), note=card.note.text(), source=text,
                                                  download_offer=card.download.text() if card.download.isVisible() else '')
            check('translate: the text in the picture is read', read and 'quick brown fox' in text.lower(),
                  result['metrics']['translate'])
            settle(1500, until=lambda: card.again.isEnabled())
            check('translate: without a text AI service the card says so and keeps the text to copy',
                  card.note.isVisible() and bool(card.note.text()) and card.copy_source.isEnabled()
                  and not card.copy_result.isEnabled(), dict(status=card.status.text(), note=card.note.text()))
            shot(card, 'translate-no-service.png')
            tool.text_provider = lambda: (stand_in, '')
            card.again.click()
            done = settle(15000, until=lambda: card.result.text() == TRANSLATION)
            check('translate: with a service the translation is shown and can be copied',
                  done and stand_in.calls and card.copy_result.isEnabled() and '简体中文' in card.status.text(),
                  dict(status=card.status.text(), asked=stand_in.calls[-1:] if stand_in.calls else None))
            settle(500)
            both = QImage(pin.width() + 40, card.geometry().bottom() - pin.geometry().top() + 40, QImage.Format.Format_ARGB32)
            both.fill(QColor('#30343c'))
            with QPainter(both) as painter:
                painter.drawPixmap(20, 20, pin.grab())
                painter.drawPixmap(20 + card.x() - pin.x(), 20 + card.y() - pin.y(), card.grab())
            both.save(str(output / 'translate-card.png'))
            pin.move(pin.pos() + QPoint(60, 40))
            settle(600)
            check('translate: the card stays under the pin when the pin moves', first and under(),
                  dict(pin=tuple(pin.geometry().getRect()), card=tuple(card.geometry().getRect())))
            pin.close()

            def card_gone():
                try:
                    return not card.isVisible()
                except RuntimeError:        # deleted with the pin
                    return True

            gone = settle(4000, until=lambda: not session.pins and card_gone())
            check('translate: closing the pin closes the card', gone)
        finally:
            screen_pin_tool._screen_frames, tool.text_provider = real_frames, real_provider
            if session is not None:
                session.end_selection()
                for pin in list(session.pins):
                    pin.close()
                reader = getattr(session, 'text_reader', None)
                if reader is not None:
                    reader.close()
            holder.deleteLater()
            settle(500)

    # ------------------------------------------------------------------ 压制
    def export(page):
        from threading import Thread
        from ..exports import studio_render
        from ..system.platform_media import ffmpeg_tool
        folder = output / 'export'
        folder.mkdir()
        # The page reads which encoders work once, when it opens. A fresh profile learns that from a scan
        # the app starts in the background; wait for one here so the page does not open before it is done.
        ffmpeg, scan, began = ffmpeg_tool(), {}, time.monotonic()
        cached = studio_render.load_encoder_capabilities(ffmpeg) is not None

        def probe():
            try:
                studio_render.scan_encoder_capabilities(ffmpeg)
            except BaseException as exc:  # noqa: BLE001 - reported below
                scan['error'] = repr(exc)[:600]

        if not cached:
            worker = Thread(target=probe, name='audit-encoder-scan', daemon=True)
            worker.start()
            settle(150000, until=lambda: not worker.is_alive())
        result['metrics']['encoder scan'] = dict(ffmpeg=str(ffmpeg), cached_before=cached, error=scan.get('error'),
                                                 seconds=round(time.monotonic() - began, 1),
                                                 stored=studio_render.load_encoder_capabilities(ffmpeg) is not None)
        save()
        page._open_render_dialog(skip_preflight=True)
        opened = settle(30000, until=lambda: page.export_workspace is not None and page.export_workspace.isVisible())
        check('export: the page opens', opened)
        if not opened:
            return
        ui = page.export_workspace
        nvenc = settle(20000, until=lambda: ui.encoder.findData('h264_nvenc') >= 0)
        larger = next((i for i in range(ui.resolution.count()) if tuple(ui.resolution.itemData(i) or ()) == (1920, 1080)), -1)
        two = ui.parallel_segments.findData(2)
        check('export: NVENC, a 1080p output and two segments can be chosen', nvenc and larger >= 0 and two >= 0,
              dict(nvenc=nvenc, resolution=larger, parallel=two, scan=result['metrics']['encoder scan'],
                   encoders=[str(ui.encoder.itemData(i)) for i in range(ui.encoder.count())]))
        if not (nvenc and larger >= 0 and two >= 0):
            page._close_export_workspace()
            return
        ui.directory.setText(str(folder))
        ui.filename.setText('result')
        ui.filename_prefix.setText('')
        ui.filename_suffix.setText('')
        ui.extension.setCurrentIndex(ui.extension.findData('mp4'))
        ui.encoder.setCurrentIndex(ui.encoder.findData('h264_nvenc'))
        ui.resolution.setCurrentIndex(larger)                 # 720p source: not the GPU window route
        ui.parallel_segments.setCurrentIndex(two)
        settle(400)
        seen = dict(waiting='', labels=[], notices=set(), percents=[])
        # Two sessions are refused below 3 GB of free memory. The machine this runs on is shared and often has
        # less; two 1080p sessions of a two-minute clip need a fraction of that, so the budget is lowered here.
        from ..exports import parallel_export_policy as policy
        real_estimate = policy.temporary_space_estimate

        def estimate(job):
            data = real_estimate(job)
            result['metrics']['memory budget'] = dict(product_bytes=data['required_memory_bytes'], scenario_bytes=512 * 1024 ** 2)
            data['required_memory_bytes'] = 512 * 1024 ** 2
            return data

        policy.temporary_space_estimate = estimate        # read by the export's worker: kept until it is done
        ui._start()

        def look():
            label, picture = ui.render_preview_time.text(), ui.render_preview.pixmap()
            seen['notices'].add(ui.processing_info.text())
            if picture is None or picture.isNull():
                seen['waiting'] = seen['waiting'] or ui.render_preview.text()
            elif '第 1 段画面' in label and label not in seen['labels']:
                if len(seen['labels']) in (0, 6):
                    shot(ui, 'export-picture.png' if seen['labels'] else 'export-first-picture.png')
                seen['labels'].append(label)
                seen['percents'].append(int(ui._progress_target))
            return not ui._running

        try:
            finished = settle(240000, until=look)
        finally:
            policy.temporary_space_estimate = real_estimate
        settle(800)
        job = ui._last_job
        facts = dict(finished=finished, failure=str(getattr(ui, '_last_failure', '') or ''), pictures=len(seen['labels']),
                     first_label=seen['labels'][:1], waiting=seen['waiting'], percents=seen['percents'][:1] + seen['percents'][-1:],
                     notices=sorted(n for n in seen['notices'] if '并行' in n),
                     segments=job.completion_metadata.get('parallel_segments'),
                     gpu_windows='native_windows' in job.export_context,
                     decision={k: v for k, v in (job.export_context.get('parallel_decision') or {}).items()
                               if k in ('mode', 'requested_segments', 'segments', 'reason', 'available_memory_bytes',
                                        'required_memory_bytes', 'free_disk_bytes', 'required_bytes')},
                     seconds=job.completion_metadata.get('elapsed_seconds'))
        result['metrics']['export'] = facts
        check('export: two segments at once on the plain route', finished and facts['segments'] == 2 and not facts['gpu_windows'], facts)
        check('export: the page shows the first segment while it runs, and says so',
              facts['pictures'] >= 3 and any('画面显示的是第一段' in n for n in facts['notices'])
              and not any('完成后显示成片预览' in n for n in facts['notices']), facts)
        written = Path(job.output_path)
        check('export: the film is written', written.is_file() and written.stat().st_size > 200_000,
              dict(path=str(written), bytes=written.stat().st_size if written.is_file() else 0))
        shot(ui, 'export-finished.png')
        page._close_export_workspace()
        settle(1200)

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
                for step in (bunny, translate, playing, export):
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
