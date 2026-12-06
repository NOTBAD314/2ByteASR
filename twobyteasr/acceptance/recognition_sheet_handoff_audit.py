"""Real-window check: the empty subtitle card and the 识别字幕 sheet's model picker (2026-12-04).

User (2026-12-04): the 暂无字幕 card sat low in the subtitle list; pressing 完成 in the model
picker flashed the editor for a frame before 识别字幕 came back.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=recognition-sheet-handoff`` (isolated data, from
``scripts/verify_recognition_sheet_handoff_headed.py``). It opens a project without captions,
measures where the empty card sits, opens 识别字幕, opens the primary model picker from it and
closes the picker, recording every show, hide, resize and paint of the dim and the card.
Offline; no recognition is started.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QObject, QTimer
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid())
    project = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300, until=None):
        from PySide6.QtCore import QEventLoop
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(10)
        poll.timeout.connect(lambda: loop.quit() if until is not None and until() else None)
        QTimer.singleShot(int(ms), loop.quit)
        poll.start()
        if until is None or not until():
            loop.exec()
        poll.stop()
        return until() if until is not None else True

    class Recorder(QObject):
        KINDS = {QEvent.Type.Show: 'show', QEvent.Type.Hide: 'hide', QEvent.Type.Resize: 'resize',
                 QEvent.Type.Paint: 'paint'}

        def __init__(self):
            super().__init__()
            self.rows = []

        def eventFilter(self, watched, event):
            kind = self.KINDS.get(event.type())
            if kind:
                self.rows.append((round(time.perf_counter(), 4), watched.objectName(), kind,
                                  (watched.width(), watched.height())))
            return False

    def after_first_paint(rows, name):
        """Sizes the widget took after its first painted frame."""
        painted, sizes = False, []
        for _, who, kind, size in rows:
            if who != name:
                continue
            if kind == 'paint':
                painted = True
            elif kind == 'resize' and painted:
                sizes.append(size)
        return sizes

    def run_all():
        try:
            app.setProperty('reduceMotion', False)
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(800)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project))
            settle(60000, until=lambda: studio() is not None and studio().project is not None and studio().isVisible()
                   and not window._studio_loading_session.active)
            settle(1500)
            page = studio()

            # 1. the empty card
            zero = page.cue_zero_state
            row = page.cue_table_row.geometry()
            button = page.cue_recognize_button
            middle = button.mapTo(zero, button.rect().center()).y()
            where = dict(card=(zero.y(), zero.height()), list_row=(row.y(), row.height()),
                         button_middle=middle, card_middle=zero.height() / 2)
            result['metrics']['empty_card'] = where
            check('empty card: shown, the list hidden', zero.isVisible() and page.cue_table.isHidden())
            check('empty card: it has the whole list area', row.height() == 0 and zero.y() - row.y() <= 10, where)
            check('empty card: 识别字幕 is near the middle of that area',
                  abs(middle - zero.height() / 2) <= 60, where)
            window.grab().save(str(output / 'empty_card.png'))

            # 2. the sheet's first frame already has its fitted height
            host = window._modal_host
            recorder = Recorder()
            for widget in (host, host.backdrop, host.card):
                widget.installEventFilter(recorder)
            page._open_recognition_sheet()
            settle(900)
            sheet_rows, recorder.rows = recorder.rows, []
            moved = after_first_paint(sheet_rows, host.card.objectName())
            from PySide6.QtWidgets import QScrollArea

            def scrolls():
                area = host._current_content.findChild(QScrollArea, 'studioRecognitionScroll') if host._current_content else None
                return bool(area is not None and area.verticalScrollBar().isVisible())
            # Known, not checked here: the first open after a start can measure its content short
            # and show a scroll bar (docs/KNOWN_ISSUES.md, 2026-12-04).
            result['metrics']['sheet_open'] = dict(card=(host.card.width(), host.card.height()), resized_after_paint=moved,
                                                   scroll_bar=scrolls())
            check('sheet: it opened', host.isVisible() and host.card.isVisible())
            check('sheet: the card does not change size after its first frame', not moved, moved)
            window.grab().save(str(output / 'sheet.png'))
            sheet_size = (host.card.width(), host.card.height())

            # 3. picker from the sheet, then 完成
            page._recognition_controls['rows']['primary'].clicked.emit('primary')
            settle(1500)
            picker_open = host.isVisible() and host._current_content is not None and host._current_content.objectName() != 'studioRecognitionSheet'
            check('picker: it opened over the sheet', picker_open)
            window.grab().save(str(output / 'picker.png'))
            recorder.rows = []
            closing = time.perf_counter()
            host._request_close()
            settle(4000, until=lambda: host._current_content is not None
                   and host._current_content.objectName() == 'studioRecognitionSheet' and host.card.isVisible())
            back_ms = round((time.perf_counter() - closing) * 1000)
            settle(700)
            rows = recorder.rows
            hides = [(who, kind) for _, who, kind, _ in rows if kind == 'hide' and who in (host.objectName(), host.backdrop.objectName())]
            # sizes of the card once the sheet is back and painted
            back_at = next((i for i, row_ in enumerate(rows) if row_[1] == host.card.objectName() and row_[2] == 'show'), 0)
            moved = after_first_paint(rows[back_at:], host.card.objectName())
            result['metrics']['picker_close'] = dict(back_ms=back_ms, dim_hides=hides, resized_after_paint=moved,
                                                     card=(host.card.width(), host.card.height()), events=len(rows))
            check('picker closed: the sheet is back', host.isVisible() and host._current_content is not None
                  and host._current_content.objectName() == 'studioRecognitionSheet')
            check('picker closed: the dim never went away in between', not hides, hides)
            check('picker closed: the sheet is back fitted to its content, no later resize',
                  not moved and not scrolls() and host.card.width() == sheet_size[0],
                  dict(moved=moved, scroll_bar=scrolls(), now=(host.card.width(), host.card.height()), before=sheet_size))
            window.grab().save(str(output / 'sheet_back.png'))
            host._request_close()
            settle(500)
            check('sheet closed: the dim is gone', not host.isVisible())

            # 4. the card that asks before audio is uploaded (draft A), with the user's MAI 2.5 plan
            from ..app import upload_confirm_card as confirm
            from ..recognition.recognition_choices import disclosure_text, run_disclosure
            plan = {'models': {'primary_asr_backend': 'api', 'qwen_asr_api_provider': 'openrouter_word',
                               'qwen_asr_api_model': 'microsoft/mai-transcribe-2.5',
                               'qwen_asr_api_url': 'https://openrouter.ai/api/v1',
                               'firered_asr_backend': 'local', 'qwen_asr_backend': 'off'},
                    'switches': {'enable_ai_polish': True, 'use_ai_grouping': True}}
            info = run_disclosure(plan)
            seen = {}

            def look(press):
                card = window._upload_confirm_card
                layout = card.layout()
                seen[press] = dict(
                    card=(host.card.width(), host.card.height()), inside=window.rect().contains(host.card.geometry()),
                    need=layout.totalHeightForWidth(card.width()), has=card.height(),
                    tags=[tag.text() for _, tag in card.stop_rows], cost=dict(card.cost),
                    titles=[label.text() for label in card.findChildren(QLabel) if label.objectName() == 'uploadConfirmStopTitle'],
                    native_windows=[type(w).__name__ for w in app.topLevelWidgets()
                                    if w.isVisible() and w is not window and type(w).__name__ == 'QMessageBox'])
                window.grab().save(str(output / f'upload_card_{press}.png'))
                getattr(card, press + '_button').click()

            answers = {}
            for press in ('cancel', 'start'):
                QTimer.singleShot(1200, lambda press=press: look(press))
                answers[press] = confirm.confirm_upload(window, info, full_text=disclosure_text(plan), duration_ms=123000,
                                                         settings=plan)
                settle(500)
            result['metrics']['upload_card'] = dict(seen=seen, answers=answers)
            first = seen.get('cancel') or {}
            check('upload card: shown inside the window, no message box', first.get('inside') and not first.get('native_windows'), first)
            check('upload card: fitted to its content', first.get('need', 1) <= first.get('has', 0), first)
            check('upload card: three stops tagged 上传音频 / 留在本机 / 只上传文字',
                  first.get('tags') == ['上传音频', '留在本机', '只上传文字'], first.get('tags'))
            check('upload card: the first stop names the model of this run',
                  (first.get('titles') or [''])[0] == 'MAI-Transcribe 2.5', first.get('titles'))
            check('upload card: the price and an estimate for this length',
                  first.get('cost', {}).get('big') == '$0.10' and '2 分 03 秒' in first.get('cost', {}).get('note', ''), first.get('cost'))
            check('upload card: 取消 answers no, 开始识别 answers yes',
                  answers.get('cancel') == (False, True) and answers.get('start') == (True, True), answers)
            check('upload card: the dim is gone afterwards', not host.isVisible())

            # 5. the step that failed on 2026-12-04 ('SimpleNamespace' has no
            # export_context): render this project's timeline audio the way a
            # recognition run does, in this process (source tree or frozen EXE).
            import wave
            from ..media.media_service import GLOBAL_MEDIA_SERVICE
            from ..recognition.recognition_input import capture_recognition_snapshot, prepare_recognition_input
            snapshot = capture_recognition_snapshot(page.project, str(getattr(page, 'project_path', '') or ''))
            rendered = {}
            try:
                wav_path = prepare_recognition_input(snapshot, output / 'recognition-cache', GLOBAL_MEDIA_SERVICE.ffmpeg_path)
                with wave.open(wav_path, 'rb') as wav:
                    rendered = dict(path=wav_path, rate=wav.getframerate(), frames=wav.getnframes())
            except Exception as exc:  # noqa: BLE001
                rendered = dict(error=f'{type(exc).__name__}: {exc}')
            result['metrics']['recognition_input'] = rendered
            check('recognition input: the timeline audio renders for a run (no export_context error)',
                  rendered.get('rate') == 16000 and rendered.get('frames', 0) > 16000 * 5, rendered)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
